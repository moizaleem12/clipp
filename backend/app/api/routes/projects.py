from datetime import datetime, timezone
from uuid import uuid4

from fastapi import APIRouter, status

from app.schemas.project import (
    ProjectCreateRequest,
    ProjectCreateResponse,
    ProjectListResponse,
    ProjectResponse,
    ProjectStatus,
)

router = APIRouter()

# Temporary in-memory store until PostgreSQL persistence is introduced.
IN_MEMORY_PROJECTS: list[ProjectResponse] = []


@router.get("", response_model=ProjectListResponse, summary="List projects")
def list_projects() -> ProjectListResponse:
    """Return projects stored in memory (empty by default)."""
    return ProjectListResponse(
        projects=list(IN_MEMORY_PROJECTS),
        total=len(IN_MEMORY_PROJECTS),
    )


@router.post(
    "",
    response_model=ProjectCreateResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create a project",
)
def create_project(payload: ProjectCreateRequest) -> ProjectCreateResponse:
    """Validate project details and store a temporary in-memory project record."""
    project = ProjectResponse(
        id=str(uuid4()),
        title=payload.title,
        source_url=str(payload.source_url) if payload.source_url else None,
        clip_count=payload.clip_count,
        clip_duration_seconds=payload.clip_duration_seconds,
        aspect_ratio=payload.aspect_ratio,
        content_style=payload.content_style,
        prompt=payload.prompt,
        status=ProjectStatus.DRAFT,
        created_at=datetime.now(timezone.utc),
    )
    IN_MEMORY_PROJECTS.append(project)
    return ProjectCreateResponse(
        project=project,
        message="Project accepted in temporary in-memory store. AI processing is not enabled yet.",
    )
