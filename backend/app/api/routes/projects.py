import asyncio

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import FileResponse, StreamingResponse

from app.core.storage import SAFE_ID_PATTERN, LocalMediaStorage
from app.db.sqlite import DuplicateJobError, SQLiteProjectStore
from app.schemas.project import (
    ProjectCreateRequest,
    ProjectCreateResponse,
    ProjectKind,
    ProjectListResponse,
    ProjectResponse,
)
from app.services.ingestion_worker import IngestionWorker
from app.services.project_events import (
    ProjectEventBroker,
    format_sse_event,
    is_terminal_project,
    project_state_signature,
)
from app.services.url_validator import (
    InvalidSourceUrlError,
    validate_and_normalize_youtube_url,
)

router = APIRouter()


def get_project_store(request: Request) -> SQLiteProjectStore:
    """Return the application's SQLiteProjectStore instance."""
    return request.app.state.project_store


def get_media_storage(request: Request) -> LocalMediaStorage:
    """Return the application's LocalMediaStorage instance."""
    return request.app.state.media_storage


def get_ingestion_worker(request: Request) -> IngestionWorker | None:
    """Return the active background IngestionWorker if enabled."""
    return getattr(request.app.state, "ingestion_worker", None)


def get_project_events(request: Request) -> ProjectEventBroker:
    """Return the application's ProjectEventBroker instance."""
    return request.app.state.project_events


def _get_existing_project_or_404(
    project_id: str,
    store: SQLiteProjectStore,
) -> ProjectResponse:
    if not SAFE_ID_PATTERN.match(project_id):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Project not found.",
        )
    project = store.get_project(project_id)
    if project is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Project not found.",
        )
    return project


@router.get("", response_model=ProjectListResponse, summary="List projects")
def list_projects(
    store: SQLiteProjectStore = Depends(get_project_store),
) -> ProjectListResponse:
    """Return all projects stored in SQLite ordered newest-first."""
    projects = store.list_projects()
    return ProjectListResponse(
        projects=projects,
        total=len(projects),
    )


@router.post(
    "",
    response_model=ProjectCreateResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create a project",
)
def create_project(
    payload: ProjectCreateRequest,
    store: SQLiteProjectStore = Depends(get_project_store),
    worker: IngestionWorker | None = Depends(get_ingestion_worker),
) -> ProjectCreateResponse:
    """Validate and persist a project in SQLite, queuing Phase 1 ingestion for highlights."""
    normalized_url: str | None = None
    enqueue_ingestion = False

    if payload.kind == ProjectKind.HIGHLIGHTS:
        try:
            normalized_url = validate_and_normalize_youtube_url(str(payload.source_url))
        except InvalidSourceUrlError as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=str(exc),
            ) from exc
        enqueue_ingestion = True

    try:
        project = store.create_project(
            payload,
            normalized_url=normalized_url,
            enqueue_ingestion=enqueue_ingestion,
        )
    except DuplicateJobError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc

    if enqueue_ingestion and worker is not None:
        worker.notify()

    message = (
        "Project saved and queued for source video ingestion."
        if enqueue_ingestion
        else "Project saved in SQLite."
    )
    return ProjectCreateResponse(project=project, message=message)


@router.get("/{project_id}", response_model=ProjectResponse, summary="Get a project")
def get_project(
    project_id: str,
    store: SQLiteProjectStore = Depends(get_project_store),
) -> ProjectResponse:
    """Return a single project and its current job metadata by ID."""
    return _get_existing_project_or_404(project_id, store)


@router.get("/{project_id}/events", summary="Stream real-time project progress via SSE")
async def stream_project_events(
    project_id: str,
    request: Request,
    store: SQLiteProjectStore = Depends(get_project_store),
    broker: ProjectEventBroker = Depends(get_project_events),
) -> StreamingResponse:
    """Stream project status and ingestion progress updates over Server-Sent Events."""
    initial_project = _get_existing_project_or_404(project_id, store)

    async def event_stream():
        if is_terminal_project(initial_project):
            yield format_sse_event(initial_project)
            return

        sub = broker.subscribe(project_id)
        try:
            latest = store.get_project(project_id)
            if latest is None:
                return
            last_sig = project_state_signature(latest)
            yield format_sse_event(latest)
            if is_terminal_project(latest):
                return

            while not await request.is_disconnected():
                try:
                    updated = await asyncio.wait_for(sub.queue.get(), timeout=15.0)
                except asyncio.TimeoutError:
                    yield ": keepalive\n\n"
                    continue

                sig = project_state_signature(updated)
                if sig != last_sig:
                    last_sig = sig
                    yield format_sse_event(updated)
                    if is_terminal_project(updated):
                        return
        finally:
            broker.unsubscribe(sub)

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.get("/{project_id}/poster", summary="Get extracted project poster frame")
def get_project_poster(
    project_id: str,
    store: SQLiteProjectStore = Depends(get_project_store),
    storage: LocalMediaStorage = Depends(get_media_storage),
) -> FileResponse:
    """Serve the extracted real video frame thumbnail when ready."""
    project = _get_existing_project_or_404(project_id, store)
    if project.poster_url is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Project poster thumbnail is not available yet.",
        )
    poster = storage.poster_path(project_id)
    if not poster.is_file():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Poster thumbnail file was not found on disk.",
        )
    return FileResponse(
        path=poster,
        media_type="image/jpeg",
        filename=f"{project_id}-poster.jpg",
    )


@router.get("/{project_id}/source", summary="Stream or download original source video")
def get_project_source(
    project_id: str,
    store: SQLiteProjectStore = Depends(get_project_store),
    storage: LocalMediaStorage = Depends(get_media_storage),
) -> FileResponse:
    """Serve the downloaded source MP4 with HTTP Range support when ready."""
    project = _get_existing_project_or_404(project_id, store)
    if project.source_video_url is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Project source video is not available yet.",
        )
    source = storage.source_path(project_id)
    if not source.is_file():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Source video file was not found on disk.",
        )
    return FileResponse(
        path=source,
        media_type="video/mp4",
        filename=f"{project_id}-source.mp4",
    )
