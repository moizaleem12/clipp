from datetime import datetime
from enum import Enum

from pydantic import BaseModel, Field, HttpUrl, field_validator


class AspectRatio(str, Enum):
    """Supported output aspect ratios for generated clips."""

    PORTRAIT = "9:16"
    LANDSCAPE = "16:9"
    SQUARE = "1:1"


class ContentStyle(str, Enum):
    """Supported highlight / content styles."""

    AUTO = "Auto"
    FUNNY = "Funny"
    EXCITING = "Exciting"
    INSIGHTS = "Insights"
    REACTIONS = "Reactions"


class ProjectStatus(str, Enum):
    """Temporary lifecycle states before background job processing is connected."""

    DRAFT = "draft"
    PENDING = "pending"


class ProjectCreateRequest(BaseModel):
    """Request payload for creating a clipping project."""

    title: str = Field(
        ...,
        min_length=1,
        max_length=160,
        description="Human-readable project title.",
        examples=["Podcast Episode #42 Highlights"],
    )
    source_url: HttpUrl | None = Field(
        default=None,
        description="Optional source video or YouTube URL.",
        examples=["https://www.youtube.com/watch?v=dQw4w9WgXcQ"],
    )
    clip_count: int = Field(
        default=5,
        ge=1,
        le=50,
        description="Target number of clips to generate.",
    )
    clip_duration_seconds: int = Field(
        default=30,
        ge=5,
        le=180,
        description="Target duration in seconds for each clip.",
    )
    aspect_ratio: AspectRatio = Field(
        default=AspectRatio.PORTRAIT,
        description="Target aspect ratio for generated clips.",
    )
    content_style: ContentStyle = Field(
        default=ContentStyle.AUTO,
        description="Preferred content style or mood for highlight selection.",
    )
    prompt: str | None = Field(
        default=None,
        max_length=4000,
        description="Optional guidance describing the moments to look for.",
    )

    @field_validator("title")
    @classmethod
    def validate_title(cls, value: str) -> str:
        """Ensure project title is not blank whitespace."""
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Title cannot be empty or whitespace only.")
        return cleaned

    @field_validator("prompt")
    @classmethod
    def normalize_prompt(cls, value: str | None) -> str | None:
        """Trim optional prompt text and collapse blank strings to None."""
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None


class ProjectResponse(BaseModel):
    """Serialized representation of a project."""

    id: str
    title: str
    source_url: str | None = None
    clip_count: int
    clip_duration_seconds: int
    aspect_ratio: AspectRatio
    content_style: ContentStyle
    prompt: str | None = None
    status: ProjectStatus
    created_at: datetime


class ProjectCreateResponse(BaseModel):
    """Temporary response returned when a project is created in memory."""

    project: ProjectResponse
    message: str


class ProjectListResponse(BaseModel):
    """Response payload for listing projects."""

    projects: list[ProjectResponse]
    total: int
