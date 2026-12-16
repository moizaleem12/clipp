from dataclasses import dataclass
import importlib
from pathlib import Path
import subprocess
import threading
from typing import Any

from app.core.config import Settings
from app.schemas.project import TranscriptSegment


class TranscriptionError(Exception):
    """Structured transcription error with a machine-readable error_code."""

    def __init__(self, error_code: str, message: str) -> None:
        super().__init__(message)
        self.error_code = error_code
        self.message = message


@dataclass
class TranscriptionResult:
    """Structured speech-to-text output produced from a source video."""

    language: str | None
    language_probability: float | None
    duration_seconds: float | None
    text: str
    segments: list[TranscriptSegment]


def extract_audio_for_transcription(
    source_path: Path,
    audio_path: Path,
    ffmpeg_path: str,
) -> None:
    """Stream-extract 16kHz mono WAV audio from source_path using FFmpeg."""
    if not source_path.is_file():
        raise TranscriptionError(
            "source_video_missing",
            "Prepared source video file was not found on disk.",
        )

    audio_path.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        ffmpeg_path,
        "-y",
        "-i",
        str(source_path),
        "-vn",
        "-ac",
        "1",
        "-ar",
        "16000",
        "-c:a",
        "pcm_s16le",
        str(audio_path),
    ]
    try:
        res = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=600,
            check=False,
        )
    except FileNotFoundError as exc:
        raise TranscriptionError(
            "dependency_unavailable",
            f"FFmpeg executable not found ({ffmpeg_path}).",
        ) from exc
    except subprocess.TimeoutExpired as exc:
        raise TranscriptionError(
            "audio_extraction_timeout",
            "Audio extraction timed out.",
        ) from exc

    if res.returncode != 0 or not audio_path.is_file() or audio_path.stat().st_size == 0:
        detail = (res.stderr or "").strip().splitlines()
        hint = detail[-1] if detail else f"exit code {res.returncode}"
        raise TranscriptionError(
            "audio_extraction_failed",
            f"Failed to extract audio for transcription: {hint}",
        )


def _import_whisper_model_cls() -> Any:
    """Import WhisperModel lazily so missing faster-whisper reports a clear error."""
    try:
        module = importlib.import_module("faster_whisper")
        return getattr(module, "WhisperModel")
    except (ImportError, AttributeError) as exc:
        raise TranscriptionError(
            "dependency_unavailable",
            "faster-whisper dependency is not installed or unavailable.",
        ) from exc


class WhisperTranscriber:
    """Local speech-to-text transcriber backed by faster-whisper."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self._model_lock = threading.Lock()
        self._model: Any = None
        self._model_key: tuple[str, str, str, bool] | None = None

    def _get_model(self) -> Any:
        key = (
            self.settings.whisper_model_size,
            self.settings.whisper_device,
            self.settings.whisper_compute_type,
            self.settings.whisper_local_files_only,
        )
        with self._model_lock:
            if self._model is not None and self._model_key == key:
                return self._model

            whisper_model_cls = _import_whisper_model_cls()
            try:
                model = whisper_model_cls(
                    self.settings.whisper_model_size,
                    device=self.settings.whisper_device,
                    compute_type=self.settings.whisper_compute_type,
                    local_files_only=self.settings.whisper_local_files_only,
                )
            except TranscriptionError:
                raise
            except Exception as exc:
                raise TranscriptionError(
                    "model_unavailable",
                    f"Unable to load faster-whisper model '{self.settings.whisper_model_size}': {exc}",
                ) from exc

            self._model = model
            self._model_key = key
            return model

    def transcribe_audio_file(self, audio_path: Path) -> TranscriptionResult:
        """Transcribe a 16kHz mono WAV file on disk without loading video into memory."""
        model = self._get_model()
        try:
            segments_iter, info = model.transcribe(str(audio_path), beam_size=5)
            segments: list[TranscriptSegment] = []
            text_parts: list[str] = []
            for idx, seg in enumerate(segments_iter):
                cleaned = str(getattr(seg, "text", "")).strip()
                segments.append(
                    TranscriptSegment(
                        id=int(getattr(seg, "id", idx)),
                        start=round(float(getattr(seg, "start", 0.0)), 3),
                        end=round(float(getattr(seg, "end", 0.0)), 3),
                        text=cleaned,
                    )
                )
                if cleaned:
                    text_parts.append(cleaned)
        except TranscriptionError:
            raise
        except Exception as exc:
            raise TranscriptionError(
                "transcription_failed",
                f"Speech-to-text transcription failed: {exc}",
            ) from exc

        language = getattr(info, "language", None)
        raw_prob = getattr(info, "language_probability", None)
        raw_dur = getattr(info, "duration", None)
        return TranscriptionResult(
            language=str(language) if language is not None else None,
            language_probability=round(float(raw_prob), 4) if raw_prob is not None else None,
            duration_seconds=round(float(raw_dur), 3) if raw_dur is not None else None,
            text=" ".join(text_parts).strip(),
            segments=segments,
        )
