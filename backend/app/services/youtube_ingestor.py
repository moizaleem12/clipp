from collections.abc import Callable
import json
from pathlib import Path
import re
import subprocess
import sys

from app.core.config import Settings
from app.core.storage import LocalMediaStorage

PERCENT_PATTERN = re.compile(r"(\d{1,3}(?:\.\d+)?)%")


class IngestionError(RuntimeError):
    """Structured error raised during permitted YouTube ingestion or frame extraction."""

    def __init__(
        self,
        error_code: str,
        message: str,
        *,
        retryable: bool = False,
    ) -> None:
        super().__init__(message)
        self.error_code = error_code
        self.message = message
        self.retryable = retryable


def classify_ytdlp_error(stderr_text: str) -> IngestionError:
    """Map yt-dlp failure output to a structured, non-bypassing IngestionError."""
    lower = stderr_text.lower()

    if "confirm you’re not a bot" in lower or "confirm you're not a bot" in lower or "captcha" in lower:
        return IngestionError(
            "anti_bot_blocked",
            "YouTube requested anti-bot verification. Automated access cannot proceed.",
            retryable=False,
        )
    if "private video" in lower or "this video is private" in lower:
        return IngestionError(
            "video_private",
            "This YouTube video is private and cannot be accessed.",
            retryable=False,
        )
    if "members-only" in lower or "join this channel" in lower:
        return IngestionError(
            "members_only",
            "This video is restricted to channel members and cannot be accessed.",
            retryable=False,
        )
    if "drm" in lower:
        return IngestionError(
            "drm_protected",
            "This video is DRM-protected and cannot be processed.",
            retryable=False,
        )
    if "sign in to confirm your age" in lower or "age-restricted" in lower:
        return IngestionError(
            "age_restricted",
            "This video is age-restricted and cannot be accessed without authentication.",
            retryable=False,
        )
    if "video unavailable" in lower or "has been removed" in lower or "account associated with this video has been terminated" in lower:
        return IngestionError(
            "video_unavailable",
            "This YouTube video is unavailable or has been removed.",
            retryable=False,
        )
    if any(
        token in lower
        for token in (
            "timed out",
            "temporary failure",
            "connection reset",
            "network is unreachable",
            "http error 5",
            "http error 429",
            "unable to download",
        )
    ):
        return IngestionError(
            "transient_download_error",
            "Temporary network error while accessing the video.",
            retryable=True,
        )

    snippet = stderr_text.strip().splitlines()[-1] if stderr_text.strip() else "yt-dlp failed"
    return IngestionError(
        "ytdlp_error",
        f"Could not access video with yt-dlp: {snippet}",
        retryable=False,
    )


class YouTubeIngestor:
    """Permitted YouTube metadata preflight, download, and real thumbnail extractor."""

    def __init__(self, settings: Settings, storage: LocalMediaStorage) -> None:
        self.settings = settings
        self.storage = storage

    def fetch_video_info(self, normalized_url: str) -> dict:
        """Inspect video metadata via yt-dlp without downloading media."""
        if not self.storage.has_enough_disk_space(self.settings.min_free_disk_mb):
            raise IngestionError(
                "insufficient_disk_space",
                f"Insufficient free disk space (at least {self.settings.min_free_disk_mb} MiB required).",
                retryable=False,
            )

        command = [
            sys.executable,
            "-m",
            "yt_dlp",
            "--dump-single-json",
            "--no-download",
            "--no-playlist",
            "--no-warnings",
            "--socket-timeout",
            "20",
            normalized_url,
        ]
        try:
            result = subprocess.run(
                command,
                capture_output=True,
                text=True,
                timeout=90,
                check=False,
            )
        except subprocess.TimeoutExpired as exc:
            raise IngestionError(
                "metadata_timeout",
                "Timed out while inspecting video metadata.",
                retryable=True,
            ) from exc

        if result.returncode != 0:
            raise classify_ytdlp_error(result.stderr or result.stdout)

        try:
            info = json.loads(result.stdout)
        except json.JSONDecodeError as exc:
            raise IngestionError(
                "invalid_metadata_json",
                "yt-dlp returned invalid metadata JSON.",
                retryable=False,
            ) from exc

        if info.get("is_live") or info.get("live_status") in {"is_live", "is_upcoming"}:
            raise IngestionError(
                "live_stream_unsupported",
                "Live and upcoming streams are not supported.",
                retryable=False,
            )

        duration = info.get("duration")
        if duration is not None:
            try:
                duration_sec = float(duration)
            except (TypeError, ValueError):
                duration_sec = 0.0
            if duration_sec > self.settings.max_video_duration_seconds:
                max_minutes = self.settings.max_video_duration_seconds // 60
                raise IngestionError(
                    "duration_limit_exceeded",
                    f"Video duration exceeds the {max_minutes}-minute local limit.",
                    retryable=False,
                )

        return info

    def download_video(
        self,
        project_id: str,
        normalized_url: str,
        *,
        progress_callback: Callable[[int], None] | None = None,
    ) -> Path:
        """Download permitted video stream directly to disk (max height & filesize enforced)."""
        self.storage.cleanup_temp_files(project_id)
        output_path = self.storage.source_path(project_id)
        output_path.unlink(missing_ok=True)

        max_h = self.settings.ytdlp_max_height
        format_selector = (
            f"bestvideo[height<={max_h}][ext=mp4]+bestaudio[ext=m4a]/"
            f"best[height<={max_h}][ext=mp4]/"
            f"bestvideo[height<={max_h}]+bestaudio/"
            f"best[height<={max_h}]"
        )
        ffmpeg_exe = self.settings.resolved_ffmpeg_path

        command = [
            sys.executable,
            "-m",
            "yt_dlp",
            "--no-playlist",
            "--no-warnings",
            "--newline",
            "--socket-timeout",
            "20",
            "--retries",
            "2",
            "--max-filesize",
            f"{self.settings.max_video_filesize_mb}M",
            "-f",
            format_selector,
            "--merge-output-format",
            "mp4",
            "--ffmpeg-location",
            ffmpeg_exe,
            "--progress-template",
            "download:CLIPLOOM_PROGRESS %(progress._percent_str)s",
            "-o",
            str(output_path),
            normalized_url,
        ]

        stderr_lines: list[str] = []
        last_reported = -1
        proc = subprocess.Popen(
            command,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        assert proc.stdout is not None
        try:
            for line in proc.stdout:
                stripped = line.strip()
                if stripped.startswith("CLIPLOOM_PROGRESS"):
                    match = PERCENT_PATTERN.search(stripped)
                    if match and progress_callback is not None:
                        pct = int(float(match.group(1)))
                        if pct != last_reported:
                            last_reported = pct
                            progress_callback(max(0, min(100, pct)))
                elif stripped:
                    stderr_lines.append(stripped)
                    if len(stderr_lines) > 40:
                        stderr_lines.pop(0)
            returncode = proc.wait(timeout=1800)
        except subprocess.TimeoutExpired as exc:
            proc.kill()
            proc.wait()
            self.storage.cleanup_temp_files(project_id)
            raise IngestionError(
                "download_timeout",
                "Video download timed out.",
                retryable=True,
            ) from exc

        if returncode != 0:
            self.storage.cleanup_temp_files(project_id)
            output_path.unlink(missing_ok=True)
            raise classify_ytdlp_error("\n".join(stderr_lines))

        if not output_path.is_file() or output_path.stat().st_size <= 0:
            self.storage.cleanup_temp_files(project_id)
            raise IngestionError(
                "downloaded_file_missing",
                "Download completed without producing a playable MP4 file (size limit or format mismatch).",
                retryable=False,
            )

        max_bytes = self.settings.max_video_filesize_mb * 1024 * 1024
        if output_path.stat().st_size > max_bytes:
            output_path.unlink(missing_ok=True)
            raise IngestionError(
                "filesize_limit_exceeded",
                f"Downloaded video exceeds the {self.settings.max_video_filesize_mb} MB limit.",
                retryable=False,
            )

        return output_path

    def extract_thumbnail(
        self,
        source_path: Path,
        poster_path: Path,
        *,
        duration_seconds: float,
    ) -> Path:
        """Extract a real video frame thumbnail using FFmpeg."""
        ffmpeg_exe = self.settings.resolved_ffmpeg_path
        seek_seconds = min(5.0, max(0.0, round(duration_seconds * 0.1, 2)))
        candidates = [seek_seconds, 0.0] if seek_seconds > 0 else [0.0]

        for ts in candidates:
            poster_path.unlink(missing_ok=True)
            command = [
                ffmpeg_exe,
                "-y",
                "-ss",
                f"{ts:.2f}",
                "-i",
                str(source_path),
                "-frames:v",
                "1",
                "-q:v",
                "2",
                str(poster_path),
            ]
            try:
                result = subprocess.run(
                    command,
                    capture_output=True,
                    text=True,
                    timeout=60,
                    check=False,
                )
            except FileNotFoundError as exc:
                raise IngestionError(
                    "ffmpeg_not_installed",
                    "FFmpeg executable was not found on the system.",
                    retryable=False,
                ) from exc
            except subprocess.TimeoutExpired as exc:
                raise IngestionError(
                    "thumbnail_timeout",
                    "FFmpeg timed out while extracting video thumbnail.",
                    retryable=False,
                ) from exc

            if result.returncode == 0 and poster_path.is_file() and poster_path.stat().st_size > 0:
                return poster_path

        raise IngestionError(
            "thumbnail_extraction_failed",
            "FFmpeg failed to extract a thumbnail frame from the downloaded video.",
            retryable=False,
        )
