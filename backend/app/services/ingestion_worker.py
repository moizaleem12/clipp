import asyncio
from concurrent.futures import ThreadPoolExecutor
import logging

from app.core.config import Settings
from app.core.storage import LocalMediaStorage
from app.db.sqlite import IngestionJobRecord, SQLiteProjectStore
from app.schemas.project import JobStatus
from app.services.media_inspector import MediaInspectionError, inspect_media_file
from app.services.youtube_ingestor import IngestionError, YouTubeIngestor

logger = logging.getLogger(__name__)


class IngestionWorker:
    """Single-concurrency background worker consuming queued SQLite ingestion jobs."""

    def __init__(
        self,
        settings: Settings,
        storage: LocalMediaStorage,
        store: SQLiteProjectStore,
        *,
        ingestor: YouTubeIngestor | None = None,
    ) -> None:
        self.settings = settings
        self.storage = storage
        self.store = store
        self.ingestor = ingestor or YouTubeIngestor(settings, storage)
        self._stop_event = asyncio.Event()
        self._wake_event = asyncio.Event()
        self._task: asyncio.Task[None] | None = None
        self._executor = ThreadPoolExecutor(
            max_workers=max(1, min(1, settings.max_concurrent_jobs)),
            thread_name_prefix="cliploom-ingest",
        )

    def start(self) -> None:
        """Start the background polling loop if not already running."""
        if self._task is None or self._task.done():
            self._stop_event.clear()
            self._task = asyncio.create_task(self._run_loop())

    def notify(self) -> None:
        """Wake the worker immediately when a new job is queued."""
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
            job = await loop.run_in_executor(self._executor, self.store.claim_next_queued_job)
            if job is not None:
                await loop.run_in_executor(self._executor, self.process_job, job)
                continue

            self._wake_event.clear()
            try:
                await asyncio.wait_for(
                    self._wake_event.wait(),
                    timeout=self.settings.job_poll_interval_seconds,
                )
            except asyncio.TimeoutError:
                continue

    def process_job(self, job: IngestionJobRecord) -> None:
        """Execute preflight validation, download, FFprobe inspection, and FFmpeg poster extraction."""
        try:
            self.store.update_job_progress(
                job.id,
                status=JobStatus.VALIDATING,
                stage="Inspecting YouTube video metadata",
                progress=8,
            )
            info = self.ingestor.fetch_video_info(job.normalized_url)
            remote_title = info.get("title")
            if isinstance(remote_title, str) and remote_title.strip():
                self.store.update_project_title_if_untitled(job.project_id, remote_title)

            self.store.update_job_progress(
                job.id,
                status=JobStatus.DOWNLOADING,
                stage="Downloading original video (max 720p)",
                progress=15,
            )

            def on_download_progress(download_pct: int) -> None:
                mapped = 15 + int((download_pct / 100.0) * 65)
                self.store.update_job_progress(
                    job.id,
                    status=JobStatus.DOWNLOADING,
                    stage=f"Downloading video ({download_pct}%)",
                    progress=mapped,
                )

            source_path = self.ingestor.download_video(
                job.project_id,
                job.normalized_url,
                progress_callback=on_download_progress,
            )

            self.store.update_job_progress(
                job.id,
                status=JobStatus.PROBING,
                stage="Inspecting video streams with FFprobe",
                progress=85,
            )
            metadata = inspect_media_file(source_path, self.settings.resolved_ffprobe_path)
            if metadata.duration_seconds > self.settings.max_video_duration_seconds:
                source_path.unlink(missing_ok=True)
                max_minutes = self.settings.max_video_duration_seconds // 60
                raise IngestionError(
                    "duration_limit_exceeded",
                    f"Downloaded video duration ({metadata.duration_seconds:.1f}s) exceeds the {max_minutes}-minute limit.",
                    retryable=False,
                )

            self.store.update_job_progress(
                job.id,
                status=JobStatus.PREPARING,
                stage="Extracting real video thumbnail with FFmpeg",
                progress=92,
            )
            poster_path = self.storage.poster_path(job.project_id)
            self.ingestor.extract_thumbnail(
                source_path,
                poster_path,
                duration_seconds=metadata.duration_seconds,
            )

            self.store.mark_job_ready(
                job.id,
                job.project_id,
                metadata,
                poster_ready=True,
                source_ready=True,
            )
        except IngestionError as exc:
            self.storage.cleanup_temp_files(job.project_id)
            if exc.retryable and self.store.requeue_job_for_retry(
                job.id,
                job.project_id,
                error_code=exc.error_code,
                error_message=exc.message,
            ):
                logger.warning("Re-queued job %s after transient error: %s", job.id, exc.message)
                return
            self.store.mark_job_failed(
                job.id,
                job.project_id,
                error_code=exc.error_code,
                error_message=exc.message,
            )
        except MediaInspectionError as exc:
            self.storage.cleanup_temp_files(job.project_id)
            self.storage.source_path(job.project_id).unlink(missing_ok=True)
            self.store.mark_job_failed(
                job.id,
                job.project_id,
                error_code=exc.error_code,
                error_message=exc.message,
            )
        except Exception as exc:
            logger.exception("Unexpected failure processing ingestion job %s", job.id)
            self.storage.cleanup_temp_files(job.project_id)
            self.store.mark_job_failed(
                job.id,
                job.project_id,
                error_code="unexpected_worker_error",
                error_message=f"Unexpected error during video ingestion: {exc}",
            )
