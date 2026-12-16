import asyncio
from concurrent.futures import ThreadPoolExecutor
import logging

from app.core.config import Settings
from app.core.storage import LocalMediaStorage
from app.db.sqlite import SQLiteProjectStore
from app.schemas.project import TranscriptStatus
from app.services.transcriber import (
    TranscriptionError,
    WhisperTranscriber,
    extract_audio_for_transcription,
)

logger = logging.getLogger(__name__)


class TranscriptionWorker:
    """Single-concurrency background worker for local faster-whisper transcription jobs."""

    def __init__(
        self,
        settings: Settings,
        storage: LocalMediaStorage,
        store: SQLiteProjectStore,
        *,
        transcriber: WhisperTranscriber | None = None,
    ) -> None:
        self.settings = settings
        self.storage = storage
        self.store = store
        self.transcriber = transcriber or WhisperTranscriber(settings)
        self._stop_event = asyncio.Event()
        self._wake_event = asyncio.Event()
        self._task: asyncio.Task[None] | None = None
        self._executor = ThreadPoolExecutor(
            max_workers=1,
            thread_name_prefix="cliploom-transcribe",
        )

    def start(self) -> None:
        """Start the background transcription polling loop if not already running."""
        if self._task is None or self._task.done():
            self._stop_event.clear()
            self._task = asyncio.create_task(self._run_loop())

    def notify(self) -> None:
        """Wake the transcription worker immediately when a job is queued."""
        self._wake_event.set()

    async def stop(self) -> None:
        """Stop the polling loop and shut down the worker executor cleanly."""
        self._stop_event.set()
        self._wake_event.set()
        if self._task is not None:
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None
        self._executor.shutdown(wait=True, cancel_futures=False)

    async def _run_loop(self) -> None:
        loop = asyncio.get_running_loop()
        while not self._stop_event.is_set():
            transcript = await loop.run_in_executor(
                self._executor,
                self.store.claim_next_queued_transcript,
            )
            if transcript is not None:
                await loop.run_in_executor(self._executor, self.process_project, transcript.project_id)
                continue

            self._wake_event.clear()
            try:
                await asyncio.wait_for(
                    self._wake_event.wait(),
                    timeout=self.settings.job_poll_interval_seconds,
                )
            except asyncio.TimeoutError:
                continue

    def process_project(self, project_id: str) -> None:
        """Extract audio from the stored source video and transcribe it with faster-whisper."""
        audio_path = self.storage.audio_path(project_id)
        try:
            source_path = self.storage.source_path(project_id)
            self.store.update_transcript_progress(
                project_id,
                status=TranscriptStatus.EXTRACTING_AUDIO,
                stage="Extracting audio track for transcription",
                progress=20,
            )
            extract_audio_for_transcription(
                source_path,
                audio_path,
                self.settings.resolved_ffmpeg_path,
            )

            self.store.update_transcript_progress(
                project_id,
                status=TranscriptStatus.TRANSCRIBING,
                stage=f"Transcribing speech locally ({self.settings.whisper_model_size})",
                progress=55,
            )
            result = self.transcriber.transcribe_audio_file(audio_path)

            self.store.mark_transcript_ready(
                project_id,
                language=result.language,
                language_probability=result.language_probability,
                duration_seconds=result.duration_seconds,
                text=result.text,
                segments=result.segments,
            )
        except TranscriptionError as exc:
            self.store.mark_transcript_failed(
                project_id,
                error_code=exc.error_code,
                error_message=exc.message,
            )
        except Exception as exc:
            logger.exception("Unexpected transcription error for project %s", project_id)
            self.store.mark_transcript_failed(
                project_id,
                error_code="transcription_failed",
                error_message=f"Unexpected transcription error: {exc}",
            )
        finally:
            audio_path.unlink(missing_ok=True)
