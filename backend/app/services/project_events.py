import asyncio
from dataclasses import dataclass
import hashlib
import json
import threading
from typing import Union

from app.schemas.project import (
    JobStatus,
    ProjectResponse,
    ProjectStatus,
    TranscriptResponse,
    TranscriptStatus,
)

StreamEventPayload = Union[ProjectResponse, TranscriptResponse]


@dataclass(eq=False)
class ProjectSubscription:
    """Active asyncio subscriber handle for a single SSE client connection."""

    project_id: str
    loop: asyncio.AbstractEventLoop
    queue: asyncio.Queue[StreamEventPayload]


class ProjectEventBroker:
    """Thread-safe in-process pub/sub broker for project and transcript SSE streams."""

    def __init__(self, max_queue_size: int = 64) -> None:
        self._lock = threading.Lock()
        self._subscribers: dict[str, set[ProjectSubscription]] = {}
        self._max_queue_size = max_queue_size

    def subscribe(self, project_id: str) -> ProjectSubscription:
        """Register an asyncio queue subscriber for the given project ID."""
        loop = asyncio.get_running_loop()
        sub = ProjectSubscription(
            project_id=project_id,
            loop=loop,
            queue=asyncio.Queue(maxsize=self._max_queue_size),
        )
        with self._lock:
            self._subscribers.setdefault(project_id, set()).add(sub)
        return sub

    def unsubscribe(self, sub: ProjectSubscription) -> None:
        """Remove a subscriber when its SSE stream closes or disconnects."""
        with self._lock:
            subs = self._subscribers.get(sub.project_id)
            if subs is None:
                return
            subs.discard(sub)
            if not subs:
                self._subscribers.pop(sub.project_id, None)

    def subscriber_count(self, project_id: str) -> int:
        """Return the number of active subscribers for a project (for testing/diagnostics)."""
        with self._lock:
            return len(self._subscribers.get(project_id, ()))

    def _broadcast(self, project_id: str, payload: StreamEventPayload) -> None:
        with self._lock:
            subs = list(self._subscribers.get(project_id, ()))

        for sub in subs:
            if sub.loop.is_closed():
                self.unsubscribe(sub)
                continue
            try:
                sub.loop.call_soon_threadsafe(self._enqueue_latest, sub.queue, payload)
            except RuntimeError:
                self.unsubscribe(sub)

    def publish(self, project: ProjectResponse) -> None:
        """Broadcast a project state snapshot to all active subscribers for that project."""
        self._broadcast(project.id, project)

    def publish_transcript(self, transcript: TranscriptResponse) -> None:
        """Broadcast a transcription state snapshot to all active subscribers for that project."""
        self._broadcast(transcript.project_id, transcript)

    @staticmethod
    def _enqueue_latest(queue: asyncio.Queue[StreamEventPayload], item: StreamEventPayload) -> None:
        if queue.full():
            try:
                queue.get_nowait()
            except asyncio.QueueEmpty:
                pass
        try:
            queue.put_nowait(item)
        except asyncio.QueueFull:
            pass


def is_terminal_project(project: ProjectResponse) -> bool:
    """Return True when the project has reached a terminal state (ready or failed)."""
    return (
        project.status in (ProjectStatus.READY, ProjectStatus.FAILED)
        or project.job_status in (JobStatus.READY, JobStatus.FAILED)
    )


def is_terminal_transcript(transcript: TranscriptResponse) -> bool:
    """Return True when transcription has reached a terminal state (ready or failed)."""
    return transcript.status in (TranscriptStatus.READY, TranscriptStatus.FAILED)


def is_active_transcript(transcript: TranscriptResponse | None) -> bool:
    """Return True when transcription is currently queued or running."""
    return transcript is not None and not is_terminal_transcript(transcript)


def project_state_signature(project: ProjectResponse) -> tuple[object, ...]:
    """Return a comparable tuple of fields that trigger an SSE event when changed."""
    return (
        project.status.value,
        project.job_status.value if project.job_status is not None else None,
        project.job_stage,
        project.progress,
        project.error_code,
        project.error_message,
        project.poster_url,
        project.source_video_url,
    )


def transcript_state_signature(transcript: TranscriptResponse) -> tuple[object, ...]:
    """Return a comparable tuple of transcript fields that trigger an SSE event when changed."""
    return (
        transcript.status.value,
        transcript.stage,
        transcript.progress,
        transcript.model_name,
        transcript.language,
        transcript.text,
        transcript.error_code,
        transcript.error_message,
    )


def _stable_digest(parts: tuple[object, ...]) -> str:
    encoded = json.dumps(parts, separators=(",", ":"), default=str).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()[:12]


def project_event_id(project: ProjectResponse) -> str:
    """Return a deterministic, stable SSE event ID for a project state snapshot."""
    return f"project:{project.id}:{_stable_digest(project_state_signature(project))}"


def transcript_event_id(transcript: TranscriptResponse) -> str:
    """Return a deterministic, stable SSE event ID for a transcript state snapshot."""
    return f"transcript:{transcript.project_id}:{_stable_digest(transcript_state_signature(transcript))}"


def sse_event_name(project: ProjectResponse) -> str:
    """Return the SSE event name corresponding to the project's current state."""
    if project.status == ProjectStatus.READY or project.job_status == JobStatus.READY:
        return "project_ready"
    if project.status == ProjectStatus.FAILED or project.job_status == JobStatus.FAILED:
        return "project_failed"
    return "project_update"


def transcript_sse_event_name(transcript: TranscriptResponse) -> str:
    """Return the SSE event name corresponding to the transcript's current state."""
    if transcript.status == TranscriptStatus.READY:
        return "transcript_ready"
    if transcript.status == TranscriptStatus.FAILED:
        return "transcript_failed"
    return "transcript_update"


def format_sse_event(project: ProjectResponse) -> str:
    """Serialize a ProjectResponse into a wire-format Server-Sent Event frame with stable ID."""
    payload = project.model_dump(mode="json")
    payload["project_id"] = project.id
    event_id = project_event_id(project)
    event_name = sse_event_name(project)
    return f"id: {event_id}\nevent: {event_name}\ndata: {json.dumps(payload)}\n\n"


def format_transcript_sse_event(transcript: TranscriptResponse) -> str:
    """Serialize a TranscriptResponse into a wire-format Server-Sent Event frame with stable ID."""
    payload = transcript.model_dump(mode="json")
    event_id = transcript_event_id(transcript)
    event_name = transcript_sse_event_name(transcript)
    return f"id: {event_id}\nevent: {event_name}\ndata: {json.dumps(payload)}\n\n"
