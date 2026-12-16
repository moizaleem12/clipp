import asyncio

from dataclasses import dataclass

import json

import threading



from app.schemas.project import JobStatus, ProjectResponse, ProjectStatus





@dataclass(eq=False)

class ProjectSubscription:

    """Active asyncio subscriber handle for a single SSE client connection."""



    project_id: str

    loop: asyncio.AbstractEventLoop

    queue: asyncio.Queue[ProjectResponse]





class ProjectEventBroker:

    """Thread-safe in-process pub/sub broker for project progress SSE streams."""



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



    def publish(self, project: ProjectResponse) -> None:

        """Broadcast a project state snapshot to all active subscribers for that project."""

        with self._lock:

            subs = list(self._subscribers.get(project.id, ()))



        for sub in subs:

            if sub.loop.is_closed():

                self.unsubscribe(sub)

                continue

            try:

                sub.loop.call_soon_threadsafe(self._enqueue_latest, sub.queue, project)

            except RuntimeError:

                self.unsubscribe(sub)



    @staticmethod

    def _enqueue_latest(queue: asyncio.Queue[ProjectResponse], project: ProjectResponse) -> None:

        if queue.full():

            try:

                queue.get_nowait()

            except asyncio.QueueEmpty:

                pass

        try:

            queue.put_nowait(project)

        except asyncio.QueueFull:

            pass





def is_terminal_project(project: ProjectResponse) -> bool:

    """Return True when the project has reached a terminal state (ready or failed)."""

    return (

        project.status in (ProjectStatus.READY, ProjectStatus.FAILED)

        or project.job_status in (JobStatus.READY, JobStatus.FAILED)

    )





def project_state_signature(project: ProjectResponse) -> tuple[object, ...]:

    """Return a comparable tuple of fields that trigger an SSE event when changed."""

    return (

        project.status,

        project.job_status,

        project.job_stage,

        project.progress,

        project.error_code,

        project.error_message,

        project.poster_url,

        project.source_video_url,

    )





def sse_event_name(project: ProjectResponse) -> str:

    """Return the SSE event name corresponding to the project's current state."""

    if project.status == ProjectStatus.READY or project.job_status == JobStatus.READY:

        return "project_ready"

    if project.status == ProjectStatus.FAILED or project.job_status == JobStatus.FAILED:

        return "project_failed"

    return "project_update"





def format_sse_event(project: ProjectResponse) -> str:

    """Serialize a ProjectResponse into a wire-format Server-Sent Event frame."""

    payload = project.model_dump(mode="json")

    payload["project_id"] = project.id

    event_name = sse_event_name(project)

    return f"event: {event_name}\ndata: {json.dumps(payload)}\n\n"

