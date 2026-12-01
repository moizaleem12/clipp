import json
from pathlib import Path
import subprocess

from app.schemas.project import MediaMetadata


class MediaInspectionError(RuntimeError):
    """Raised when FFprobe fails or a media file lacks a valid video stream."""

    def __init__(self, error_code: str, message: str) -> None:
        super().__init__(message)
        self.error_code = error_code
        self.message = message


def _parse_frame_rate(raw_rate: str | None) -> float | None:
    if not raw_rate or raw_rate in {"0/0", "0"}:
        return None
    if "/" in raw_rate:
        num_str, den_str = raw_rate.split("/", 1)
        try:
            num = float(num_str)
            den = float(den_str)
        except ValueError:
            return None
        if den <= 0:
            return None
        return round(num / den, 3)
    try:
        parsed = float(raw_rate)
    except ValueError:
        return None
    return round(parsed, 3) if parsed > 0 else None


def parse_ffprobe_output(payload: dict, *, filesize_bytes: int) -> MediaMetadata:
    """Parse raw FFprobe JSON output into structured MediaMetadata."""
    streams = payload.get("streams") or []
    fmt = payload.get("format") or {}

    video_stream = next(
        (s for s in streams if s.get("codec_type") == "video"),
        None,
    )
    audio_stream = next(
        (s for s in streams if s.get("codec_type") == "audio"),
        None,
    )

    if video_stream is None:
        raise MediaInspectionError(
            "missing_video_stream",
            "Downloaded media does not contain a valid video stream.",
        )

    width = int(video_stream.get("width") or 0)
    height = int(video_stream.get("height") or 0)
    if width <= 0 or height <= 0:
        raise MediaInspectionError(
            "invalid_video_dimensions",
            "Could not determine valid video dimensions from FFprobe output.",
        )

    raw_duration = fmt.get("duration") or video_stream.get("duration") or 0
    try:
        duration_seconds = float(raw_duration)
    except (TypeError, ValueError):
        duration_seconds = 0.0

    if duration_seconds <= 0:
        raise MediaInspectionError(
            "invalid_video_duration",
            "Could not determine a positive video duration from FFprobe output.",
        )

    fps = _parse_frame_rate(video_stream.get("avg_frame_rate")) or _parse_frame_rate(
        video_stream.get("r_frame_rate")
    )

    resolved_size = filesize_bytes
    if resolved_size <= 0 and fmt.get("size") is not None:
        try:
            resolved_size = int(fmt["size"])
        except (TypeError, ValueError):
            resolved_size = 0

    return MediaMetadata(
        duration_seconds=round(duration_seconds, 3),
        width=width,
        height=height,
        fps=fps,
        video_codec=video_stream.get("codec_name"),
        audio_codec=audio_stream.get("codec_name") if audio_stream else None,
        has_audio=audio_stream is not None,
        filesize_bytes=resolved_size,
        format_name=fmt.get("format_name"),
    )


def inspect_media_file(file_path: Path, ffprobe_path: str) -> MediaMetadata:
    """Run FFprobe on a downloaded media file and return structured metadata."""
    if not file_path.is_file():
        raise MediaInspectionError(
            "media_file_missing",
            "Downloaded video file was not found on disk for inspection.",
        )

    command = [
        ffprobe_path,
        "-v",
        "quiet",
        "-print_format",
        "json",
        "-show_format",
        "-show_streams",
        str(file_path),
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
        raise MediaInspectionError(
            "ffprobe_not_installed",
            "FFprobe executable was not found on the system.",
        ) from exc
    except subprocess.TimeoutExpired as exc:
        raise MediaInspectionError(
            "ffprobe_timeout",
            "FFprobe timed out while inspecting the video file.",
        ) from exc

    if result.returncode != 0:
        raise MediaInspectionError(
            "ffprobe_failed",
            f"FFprobe failed while inspecting the downloaded video: {result.stderr.strip() or 'unknown error'}",
        )

    try:
        parsed = json.loads(result.stdout)
    except json.JSONDecodeError as exc:
        raise MediaInspectionError(
            "ffprobe_invalid_output",
            "FFprobe returned invalid JSON output.",
        ) from exc

    return parse_ffprobe_output(parsed, filesize_bytes=file_path.stat().st_size)
