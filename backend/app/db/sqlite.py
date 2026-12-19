from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3
import threading
from typing import TYPE_CHECKING
from uuid import uuid4

from app.core.storage import LocalMediaStorage
from app.schemas.project import (
    AspectRatio,
    ContentStyle,
    JobStatus,
    MediaMetadata,
    ProjectCreateRequest,
    ProjectKind,
    ProjectResponse,
    ProjectStatus,
    TranscriptResponse,
    TranscriptSegment,
    TranscriptStatus,
)

if TYPE_CHECKING:
    from app.services.project_events import ProjectEventBroker


class DuplicateJobError(Exception):
    """Raised when an active ingestion job already exists for a project or URL."""


@dataclass(slots=True)
class IngestionJobRecord:
    """Internal representation of a queued or running ingestion job."""

    id: str
    project_id: str
    normalized_url: str
    status: JobStatus
    stage: str
    progress: int
    attempts: int
    max_attempts: int
    error_code: str | None
    error_message: str | None


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class SQLiteProjectStore:
    """Thread-safe SQLite store for projects and persistent ingestion jobs."""

    ACTIVE_JOB_STATUSES = (
        JobStatus.QUEUED.value,
        JobStatus.VALIDATING.value,
        JobStatus.DOWNLOADING.value,
        JobStatus.PROBING.value,
        JobStatus.PREPARING.value,
    )

    def __init__(
        self,
        db_path: Path,
        api_v1_prefix: str = "/api/v1",
        event_broker: "ProjectEventBroker | None" = None,
    ) -> None:
        self.db_path = db_path.resolve()
        self.api_v1_prefix = api_v1_prefix.rstrip("/")
        self._lock = threading.Lock()
        self._event_broker = event_broker

    def _notify_project_updated(self, project_id: str) -> None:
        """Publish the latest project snapshot to active SSE subscribers, if configured."""
        if self._event_broker is None:
            return
        project = self.get_project(project_id)
        if project is not None:
            self._event_broker.publish(project)

    def _notify_transcript_updated(self, project_id: str) -> None:
        """Publish the latest transcript snapshot to active SSE subscribers, if configured."""
        if self._event_broker is None:
            return
        transcript = self.get_transcript(project_id)
        if transcript is not None:
            self._event_broker.publish_transcript(transcript)

    def _connect(self) -> sqlite3.Connection:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(
            self.db_path,
            timeout=15.0,
            check_same_thread=False,
        )
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA foreign_keys=ON;")
        return conn

    @contextmanager
    def _connection(self) -> Iterator[sqlite3.Connection]:
        conn = self._connect()
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    def init_schema(self) -> None:
        """Create tables and indexes if they do not exist."""
        with self._lock, self._connection() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS projects (
                    id TEXT PRIMARY KEY,
                    title TEXT NOT NULL,
                    kind TEXT NOT NULL,
                    source_url TEXT,
                    normalized_source_url TEXT,
                    rights_confirmed INTEGER NOT NULL DEFAULT 0,
                    clip_count INTEGER NOT NULL,
                    clip_duration_seconds INTEGER NOT NULL,
                    aspect_ratio TEXT NOT NULL,
                    content_style TEXT NOT NULL,
                    prompt TEXT,
                    status TEXT NOT NULL,
                    media_metadata_json TEXT,
                    poster_ready INTEGER NOT NULL DEFAULT 0,
                    source_ready INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS ingestion_jobs (
                    id TEXT PRIMARY KEY,
                    project_id TEXT NOT NULL UNIQUE REFERENCES projects(id) ON DELETE CASCADE,
                    normalized_url TEXT NOT NULL,
                    status TEXT NOT NULL,
                    stage TEXT NOT NULL,
                    progress INTEGER NOT NULL DEFAULT 0,
                    attempts INTEGER NOT NULL DEFAULT 0,
                    max_attempts INTEGER NOT NULL DEFAULT 2,
                    error_code TEXT,
                    error_message TEXT,
                    created_at TEXT NOT NULL,
                    started_at TEXT,
                    finished_at TEXT,
                    updated_at TEXT NOT NULL
                );

                CREATE UNIQUE INDEX IF NOT EXISTS uq_active_ingestion_url
                ON ingestion_jobs(normalized_url)
                WHERE status IN ('queued', 'validating', 'downloading', 'probing', 'preparing');

                CREATE TABLE IF NOT EXISTS transcripts (
                    id TEXT PRIMARY KEY,
                    project_id TEXT NOT NULL UNIQUE REFERENCES projects(id) ON DELETE CASCADE,
                    status TEXT NOT NULL,
                    stage TEXT NOT NULL,
                    progress INTEGER NOT NULL DEFAULT 0,
                    language TEXT,
                    language_probability REAL,
                    duration_seconds REAL,
                    model_name TEXT NOT NULL,
                    text TEXT,
                    segments_json TEXT,
                    error_code TEXT,
                    error_message TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                """
            )

    def create_project(
        self,
        payload: ProjectCreateRequest,
        *,
        normalized_url: str | None = None,
        enqueue_ingestion: bool = False,
    ) -> ProjectResponse:
        """Persist a new project and optionally enqueue a Phase 1 ingestion job."""
        project_id = str(uuid4())
        now = _utc_now_iso()
        initial_status = (
            ProjectStatus.PENDING.value if enqueue_ingestion else ProjectStatus.DRAFT.value
        )

        with self._lock, self._connection() as conn:
            try:
                conn.execute("BEGIN IMMEDIATE;")
                conn.execute(
                    """
                    INSERT INTO projects (
                        id, title, kind, source_url, normalized_source_url,
                        rights_confirmed, clip_count, clip_duration_seconds,
                        aspect_ratio, content_style, prompt, status,
                        media_metadata_json, poster_ready, source_ready,
                        created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, 0, 0, ?, ?)
                    """,
                    (
                        project_id,
                        payload.title,
                        payload.kind.value,
                        str(payload.source_url) if payload.source_url else None,
                        normalized_url,
                        1 if payload.rights_confirmed else 0,
                        payload.clip_count,
                        payload.clip_duration_seconds,
                        payload.aspect_ratio.value,
                        payload.content_style.value,
                        payload.prompt,
                        initial_status,
                        now,
                        now,
                    ),
                )

                if enqueue_ingestion:
                    if not normalized_url:
                        raise ValueError("normalized_url is required when enqueueing ingestion.")
                    conn.execute(
                        """
                        INSERT INTO ingestion_jobs (
                            id, project_id, normalized_url, status, stage, progress,
                            attempts, max_attempts, error_code, error_message,
                            created_at, started_at, finished_at, updated_at
                        ) VALUES (?, ?, ?, ?, ?, 0, 0, 2, NULL, NULL, ?, NULL, NULL, ?)
                        """,
                        (
                            str(uuid4()),
                            project_id,
                            normalized_url,
                            JobStatus.QUEUED.value,
                            "Queued for validation",
                            now,
                            now,
                        ),
                    )
                conn.commit()
            except sqlite3.IntegrityError as exc:
                conn.rollback()
                if "uq_active_ingestion_url" in str(exc) or "UNIQUE constraint failed" in str(exc):
                    raise DuplicateJobError(
                        "An active ingestion job for this video URL is already queued or running."
                    ) from exc
                raise

        project = self.get_project(project_id)
        assert project is not None
        if self._event_broker is not None:
            self._event_broker.publish(project)
        return project

    def list_projects(self) -> list[ProjectResponse]:
        """Return all projects ordered newest-first with current job state."""
        with self._lock, self._connection() as conn:
            rows = conn.execute(
                """
                SELECT p.*, j.status AS job_status, j.stage AS job_stage,
                       j.progress AS job_progress, j.error_code AS job_error_code,
                       j.error_message AS job_error_message
                FROM projects p
                LEFT JOIN ingestion_jobs j ON j.project_id = p.id
                ORDER BY p.created_at DESC
                """
            ).fetchall()
        return [self._row_to_project(row) for row in rows]

    def get_project(self, project_id: str) -> ProjectResponse | None:
        """Return a single project by ID, or None if not found."""
        with self._lock, self._connection() as conn:
            row = conn.execute(
                """
                SELECT p.*, j.status AS job_status, j.stage AS job_stage,
                       j.progress AS job_progress, j.error_code AS job_error_code,
                       j.error_message AS job_error_message
                FROM projects p
                LEFT JOIN ingestion_jobs j ON j.project_id = p.id
                WHERE p.id = ?
                """,
                (project_id,),
            ).fetchone()
        return self._row_to_project(row) if row is not None else None

    def claim_next_queued_job(self) -> IngestionJobRecord | None:
        """Atomically claim the oldest queued job for processing."""
        now = _utc_now_iso()
        with self._lock, self._connection() as conn:
            conn.execute("BEGIN IMMEDIATE;")
            row = conn.execute(
                """
                SELECT * FROM ingestion_jobs
                WHERE status = ?
                ORDER BY created_at ASC
                LIMIT 1
                """,
                (JobStatus.QUEUED.value,),
            ).fetchone()
            if row is None:
                conn.rollback()
                return None

            updated = conn.execute(
                """
                UPDATE ingestion_jobs
                SET status = ?, stage = ?, progress = 5,
                    attempts = attempts + 1,
                    started_at = COALESCE(started_at, ?),
                    updated_at = ?
                WHERE id = ? AND status = ?
                """,
                (
                    JobStatus.VALIDATING.value,
                    "Validating permitted video URL",
                    now,
                    now,
                    row["id"],
                    JobStatus.QUEUED.value,
                ),
            )
            if updated.rowcount != 1:
                conn.rollback()
                return None

            conn.execute(
                "UPDATE projects SET status = ?, updated_at = ? WHERE id = ?",
                (ProjectStatus.PROCESSING.value, now, row["project_id"]),
            )
            conn.commit()

            claimed = conn.execute(
                "SELECT * FROM ingestion_jobs WHERE id = ?",
                (row["id"],),
            ).fetchone()

        assert claimed is not None
        self._notify_project_updated(claimed["project_id"])
        return self._row_to_job(claimed)

    def update_job_progress(
        self,
        job_id: str,
        *,
        status: JobStatus,
        stage: str,
        progress: int,
    ) -> None:
        """Update job status, stage label, and bounded progress percentage."""
        clamped = max(0, min(100, int(progress)))
        now = _utc_now_iso()
        with self._lock, self._connection() as conn:
            conn.execute(
                """
                UPDATE ingestion_jobs
                SET status = ?, stage = ?, progress = ?, updated_at = ?
                WHERE id = ?
                """,
                (status.value, stage, clamped, now, job_id),
            )
            row = conn.execute(
                "SELECT project_id FROM ingestion_jobs WHERE id = ?",
                (job_id,),
            ).fetchone()
            conn.commit()
        if row is not None:
            self._notify_project_updated(row["project_id"])

    def mark_job_ready(
        self,
        job_id: str,
        project_id: str,
        metadata: MediaMetadata,
        *,
        poster_ready: bool,
        source_ready: bool,
    ) -> None:
        """Mark an ingestion job and project ready with probed FFprobe metadata."""
        now = _utc_now_iso()
        metadata_json = metadata.model_dump_json()
        with self._lock, self._connection() as conn:
            conn.execute("BEGIN IMMEDIATE;")
            conn.execute(
                """
                UPDATE ingestion_jobs
                SET status = ?, stage = ?, progress = 100,
                    error_code = NULL, error_message = NULL,
                    finished_at = ?, updated_at = ?
                WHERE id = ?
                """,
                (
                    JobStatus.READY.value,
                    "Source video inspected and ready for clip extraction",
                    now,
                    now,
                    job_id,
                ),
            )
            conn.execute(
                """
                UPDATE projects
                SET status = ?, media_metadata_json = ?,
                    poster_ready = ?, source_ready = ?, updated_at = ?
                WHERE id = ?
                """,
                (
                    ProjectStatus.READY.value,
                    metadata_json,
                    1 if poster_ready else 0,
                    1 if source_ready else 0,
                    now,
                    project_id,
                ),
            )
            conn.commit()
        self._notify_project_updated(project_id)

    def update_project_title_if_untitled(self, project_id: str, title: str) -> None:
        """Replace placeholder 'Untitled highlights' title with actual video title."""
        cleaned = " ".join(title.split()).strip()[:160]
        if not cleaned:
            return
        now = _utc_now_iso()
        with self._lock, self._connection() as conn:
            conn.execute(
                """
                UPDATE projects
                SET title = ?, updated_at = ?
                WHERE id = ? AND title = 'Untitled highlights'
                """,
                (cleaned, now, project_id),
            )

    def requeue_job_for_retry(
        self,
        job_id: str,
        project_id: str,
        *,
        error_code: str,
        error_message: str,
    ) -> bool:
        """Re-queue a job after a transient failure if attempts remain."""
        now = _utc_now_iso()
        with self._lock, self._connection() as conn:
            conn.execute("BEGIN IMMEDIATE;")
            row = conn.execute(
                "SELECT attempts, max_attempts FROM ingestion_jobs WHERE id = ?",
                (job_id,),
            ).fetchone()
            if row is None or int(row["attempts"]) >= int(row["max_attempts"]):
                conn.rollback()
                return False

            conn.execute(
                """
                UPDATE ingestion_jobs
                SET status = ?, stage = ?, progress = 0,
                    error_code = ?, error_message = ?, updated_at = ?
                WHERE id = ?
                """,
                (
                    JobStatus.QUEUED.value,
                    "Retrying after transient download error",
                    error_code,
                    error_message,
                    now,
                    job_id,
                ),
            )
            conn.execute(
                "UPDATE projects SET status = ?, updated_at = ? WHERE id = ?",
                (ProjectStatus.PENDING.value, now, project_id),
            )
            conn.commit()
        self._notify_project_updated(project_id)
        return True

    def mark_job_failed(
        self,
        job_id: str,
        project_id: str,
        *,
        error_code: str,
        error_message: str,
    ) -> None:
        """Mark an ingestion job and project failed with structured error info."""
        now = _utc_now_iso()
        with self._lock, self._connection() as conn:
            conn.execute("BEGIN IMMEDIATE;")
            conn.execute(
                """
                UPDATE ingestion_jobs
                SET status = ?, stage = ?, error_code = ?, error_message = ?,
                    finished_at = ?, updated_at = ?
                WHERE id = ?
                """,
                (
                    JobStatus.FAILED.value,
                    "Ingestion failed",
                    error_code,
                    error_message,
                    now,
                    now,
                    job_id,
                ),
            )
            conn.execute(
                "UPDATE projects SET status = ?, updated_at = ? WHERE id = ?",
                (ProjectStatus.FAILED.value, now, project_id),
            )
            conn.commit()
        self._notify_project_updated(project_id)

    def recover_interrupted_jobs(self, storage: LocalMediaStorage) -> dict[str, int]:
        """Recover in-flight jobs left behind by an unexpected server shutdown."""
        in_flight = (
            JobStatus.VALIDATING.value,
            JobStatus.DOWNLOADING.value,
            JobStatus.PROBING.value,
            JobStatus.PREPARING.value,
        )
        now = _utc_now_iso()
        requeued = 0
        failed = 0

        with self._lock, self._connection() as conn:
            conn.execute("BEGIN IMMEDIATE;")
            rows = conn.execute(
                """
                SELECT * FROM ingestion_jobs
                WHERE status IN (?, ?, ?, ?)
                """,
                in_flight,
            ).fetchall()

            for row in rows:
                storage.cleanup_temp_files(row["project_id"])
                if int(row["attempts"]) < int(row["max_attempts"]):
                    conn.execute(
                        """
                        UPDATE ingestion_jobs
                        SET status = ?, stage = ?, progress = 0,
                            error_code = NULL, error_message = NULL, updated_at = ?
                        WHERE id = ?
                        """,
                        (
                            JobStatus.QUEUED.value,
                            "Recovered after restart; re-queued",
                            now,
                            row["id"],
                        ),
                    )
                    conn.execute(
                        "UPDATE projects SET status = ?, updated_at = ? WHERE id = ?",
                        (ProjectStatus.PENDING.value, now, row["project_id"]),
                    )
                    requeued += 1
                else:
                    conn.execute(
                        """
                        UPDATE ingestion_jobs
                        SET status = ?, stage = ?, error_code = ?, error_message = ?,
                            finished_at = ?, updated_at = ?
                        WHERE id = ?
                        """,
                        (
                            JobStatus.FAILED.value,
                            "Ingestion interrupted",
                            "interrupted_by_restart",
                            "Processing was interrupted repeatedly by server restarts. Please resubmit.",
                            now,
                            now,
                            row["id"],
                        ),
                    )
                    conn.execute(
                        "UPDATE projects SET status = ?, updated_at = ? WHERE id = ?",
                        (ProjectStatus.FAILED.value, now, row["project_id"]),
                    )
                    failed += 1
            conn.commit()

        return {"requeued": requeued, "failed": failed}

    def _row_to_job(self, row: sqlite3.Row) -> IngestionJobRecord:
        return IngestionJobRecord(
            id=row["id"],
            project_id=row["project_id"],
            normalized_url=row["normalized_url"],
            status=JobStatus(row["status"]),
            stage=row["stage"],
            progress=int(row["progress"]),
            attempts=int(row["attempts"]),
            max_attempts=int(row["max_attempts"]),
            error_code=row["error_code"],
            error_message=row["error_message"],
        )

    def _row_to_project(self, row: sqlite3.Row) -> ProjectResponse:
        metadata: MediaMetadata | None = None
        if row["media_metadata_json"]:
            metadata = MediaMetadata.model_validate(json.loads(row["media_metadata_json"]))

        project_id = row["id"]
        poster_url = (
            f"{self.api_v1_prefix}/projects/{project_id}/poster"
            if row["poster_ready"]
            else None
        )
        source_video_url = (
            f"{self.api_v1_prefix}/projects/{project_id}/source"
            if row["source_ready"]
            else None
        )

        return ProjectResponse(
            id=project_id,
            title=row["title"],
            kind=ProjectKind(row["kind"]),
            source_url=row["source_url"],
            rights_confirmed=bool(row["rights_confirmed"]),
            clip_count=int(row["clip_count"]),
            clip_duration_seconds=int(row["clip_duration_seconds"]),
            aspect_ratio=AspectRatio(row["aspect_ratio"]),
            content_style=ContentStyle(row["content_style"]),
            prompt=row["prompt"],
            status=ProjectStatus(row["status"]),
            job_status=JobStatus(row["job_status"]) if row["job_status"] else None,
            job_stage=row["job_stage"],
            progress=int(row["job_progress"]) if row["job_progress"] is not None else 0,
            error_code=row["job_error_code"],
            error_message=row["job_error_message"],
            media_metadata=metadata,
            poster_url=poster_url,
            source_video_url=source_video_url,
            created_at=datetime.fromisoformat(row["created_at"]),
        )

    def enqueue_transcription(
        self,
        project_id: str,
        model_name: str,
    ) -> tuple[TranscriptResponse, bool]:
        """Atomically queue a transcription job unless one is already active.

        Returns (transcript, newly_enqueued).
        """
        now = _utc_now_iso()
        active_statuses = (
            TranscriptStatus.QUEUED.value,
            TranscriptStatus.EXTRACTING_AUDIO.value,
            TranscriptStatus.TRANSCRIBING.value,
        )
        with self._lock, self._connection() as conn:
            conn.execute("BEGIN IMMEDIATE;")
            existing = conn.execute(
                "SELECT * FROM transcripts WHERE project_id = ?",
                (project_id,),
            ).fetchone()
            if existing is not None and existing["status"] in active_statuses:
                conn.rollback()
                return self._row_to_transcript(existing), False

            if existing is None:
                conn.execute(
                    """
                    INSERT INTO transcripts (
                        id, project_id, status, stage, progress, model_name,
                        created_at, updated_at
                    ) VALUES (?, ?, ?, ?, 0, ?, ?, ?)
                    """,
                    (
                        str(uuid4()),
                        project_id,
                        TranscriptStatus.QUEUED.value,
                        "Queued for local transcription",
                        model_name,
                        now,
                        now,
                    ),
                )
            else:
                conn.execute(
                    """
                    UPDATE transcripts
                    SET status = ?, stage = ?, progress = 0,
                        language = NULL, language_probability = NULL, duration_seconds = NULL,
                        model_name = ?, text = NULL, segments_json = NULL,
                        error_code = NULL, error_message = NULL, updated_at = ?
                    WHERE project_id = ?
                    """,
                    (
                        TranscriptStatus.QUEUED.value,
                        "Queued for local transcription",
                        model_name,
                        now,
                        project_id,
                    ),
                )
            conn.commit()
            row = conn.execute(
                "SELECT * FROM transcripts WHERE project_id = ?",
                (project_id,),
            ).fetchone()
        assert row is not None
        transcript = self._row_to_transcript(row)
        if self._event_broker is not None:
            self._event_broker.publish_transcript(transcript)
        return transcript, True

    def get_transcript(self, project_id: str) -> TranscriptResponse | None:
        """Return the stored transcript record for a project, if any."""
        with self._lock, self._connection() as conn:
            row = conn.execute(
                "SELECT * FROM transcripts WHERE project_id = ?",
                (project_id,),
            ).fetchone()
        if row is None:
            return None
        return self._row_to_transcript(row)

    def claim_next_queued_transcript(self) -> TranscriptResponse | None:
        """Atomically claim the oldest queued transcription job."""
        now = _utc_now_iso()
        with self._lock, self._connection() as conn:
            conn.execute("BEGIN IMMEDIATE;")
            row = conn.execute(
                """
                SELECT * FROM transcripts
                WHERE status = ?
                ORDER BY updated_at ASC
                LIMIT 1
                """,
                (TranscriptStatus.QUEUED.value,),
            ).fetchone()
            if row is None:
                conn.rollback()
                return None

            updated = conn.execute(
                """
                UPDATE transcripts
                SET status = ?, stage = ?, progress = 5, updated_at = ?
                WHERE id = ? AND status = ?
                """,
                (
                    TranscriptStatus.EXTRACTING_AUDIO.value,
                    "Preparing audio for transcription",
                    now,
                    row["id"],
                    TranscriptStatus.QUEUED.value,
                ),
            )
            if updated.rowcount != 1:
                conn.rollback()
                return None
            conn.commit()

            claimed = conn.execute(
                "SELECT * FROM transcripts WHERE id = ?",
                (row["id"],),
            ).fetchone()
        assert claimed is not None
        transcript = self._row_to_transcript(claimed)
        if self._event_broker is not None:
            self._event_broker.publish_transcript(transcript)
        return transcript

    def update_transcript_progress(
        self,
        project_id: str,
        *,
        status: TranscriptStatus,
        stage: str,
        progress: int,
    ) -> None:
        """Update transcription status, stage, and bounded progress percentage."""
        clamped = max(0, min(100, int(progress)))
        now = _utc_now_iso()
        with self._lock, self._connection() as conn:
            conn.execute(
                """
                UPDATE transcripts
                SET status = ?, stage = ?, progress = ?, updated_at = ?
                WHERE project_id = ?
                """,
                (status.value, stage, clamped, now, project_id),
            )
            conn.commit()
        self._notify_transcript_updated(project_id)

    def mark_transcript_ready(
        self,
        project_id: str,
        *,
        language: str | None,
        language_probability: float | None,
        duration_seconds: float | None,
        text: str,
        segments: list[TranscriptSegment],
    ) -> None:
        """Persist completed faster-whisper transcript and segments."""
        now = _utc_now_iso()
        segments_json = json.dumps([seg.model_dump() for seg in segments])
        with self._lock, self._connection() as conn:
            conn.execute(
                """
                UPDATE transcripts
                SET status = ?, stage = ?, progress = 100,
                    language = ?, language_probability = ?, duration_seconds = ?,
                    text = ?, segments_json = ?,
                    error_code = NULL, error_message = NULL, updated_at = ?
                WHERE project_id = ?
                """,
                (
                    TranscriptStatus.READY.value,
                    "Transcription complete",
                    language,
                    language_probability,
                    duration_seconds,
                    text,
                    segments_json,
                    now,
                    project_id,
                ),
            )
            conn.commit()
        self._notify_transcript_updated(project_id)

    def mark_transcript_failed(
        self,
        project_id: str,
        *,
        error_code: str,
        error_message: str,
    ) -> None:
        """Persist transcription failure details cleanly."""
        now = _utc_now_iso()
        with self._lock, self._connection() as conn:
            conn.execute(
                """
                UPDATE transcripts
                SET status = ?, stage = ?, error_code = ?, error_message = ?, updated_at = ?
                WHERE project_id = ?
                """,
                (
                    TranscriptStatus.FAILED.value,
                    "Transcription failed",
                    error_code,
                    error_message,
                    now,
                    project_id,
                ),
            )
            conn.commit()
        self._notify_transcript_updated(project_id)

    def recover_interrupted_transcripts(
        self,
        storage: LocalMediaStorage | None = None,
    ) -> int:
        """Re-queue any transcription jobs interrupted by a server restart."""
        now = _utc_now_iso()
        with self._lock, self._connection() as conn:
            conn.execute("BEGIN IMMEDIATE;")
            rows = conn.execute(
                """
                SELECT project_id FROM transcripts
                WHERE status IN (?, ?)
                """,
                (
                    TranscriptStatus.EXTRACTING_AUDIO.value,
                    TranscriptStatus.TRANSCRIBING.value,
                ),
            ).fetchall()
            if not rows:
                conn.rollback()
                return 0

            res = conn.execute(
                """
                UPDATE transcripts
                SET status = ?, stage = ?, progress = 0, updated_at = ?
                WHERE status IN (?, ?)
                """,
                (
                    TranscriptStatus.QUEUED.value,
                    "Re-queued after server restart",
                    now,
                    TranscriptStatus.EXTRACTING_AUDIO.value,
                    TranscriptStatus.TRANSCRIBING.value,
                ),
            )
            conn.commit()

        if storage is not None:
            for row in rows:
                storage.audio_path(row["project_id"]).unlink(missing_ok=True)
        for row in rows:
            self._notify_transcript_updated(row["project_id"])
        return int(res.rowcount)

    def _row_to_transcript(self, row: sqlite3.Row) -> TranscriptResponse:
        segments: list[TranscriptSegment] = []
        if row["segments_json"]:
            raw_segments = json.loads(row["segments_json"])
            segments = [TranscriptSegment.model_validate(item) for item in raw_segments]

        return TranscriptResponse(
            project_id=row["project_id"],
            status=TranscriptStatus(row["status"]),
            stage=row["stage"],
            progress=int(row["progress"]),
            language=row["language"],
            language_probability=row["language_probability"],
            duration_seconds=row["duration_seconds"],
            model_name=row["model_name"],
            text=row["text"],
            segments=segments,
            error_code=row["error_code"],
            error_message=row["error_message"],
            created_at=datetime.fromisoformat(row["created_at"]),
            updated_at=datetime.fromisoformat(row["updated_at"]),
        )
