from datetime import datetime
from enum import Enum

from pydantic import BaseModel, Field, HttpUrl, field_validator, model_validator


class ProjectKind(str, Enum):
    """Supported project creation workflows."""

    HIGHLIGHTS = "highlights"
    GENERATE = "generate"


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
    """Lifecycle states for a project."""

    DRAFT = "draft"
    PENDING = "pending"
    PROCESSING = "processing"
    READY = "ready"
    FAILED = "failed"


class JobStatus(str, Enum):
    """Persistent ingestion job states."""

    QUEUED = "queued"
    VALIDATING = "validating"
    DOWNLOADING = "downloading"
    PROBING = "probing"
    PREPARING = "preparing"
    READY = "ready"
    FAILED = "failed"


class MediaMetadata(BaseModel):
    """Technical metadata probed from the downloaded source video via FFprobe."""

    duration_seconds: float
    width: int
    height: int
    fps: float | None = None
    video_codec: str | None = None
    audio_codec: str | None = None
    has_audio: bool = False
    filesize_bytes: int
    format_name: str | None = None


class ProjectCreateRequest(BaseModel):
    """Request payload for creating a clipping project."""

    title: str = Field(
        ...,
        min_length=1,
        max_length=160,
        description="Human-readable project title.",
        examples=["Podcast Episode #42 Highlights"],
    )
    kind: ProjectKind = Field(
        default=ProjectKind.HIGHLIGHTS,
        description="Project creation mode ('highlights' or 'generate').",
    )
    source_url: HttpUrl | None = Field(
        default=None,
        description="Permitted YouTube video URL for highlights ingestion.",
        examples=["https://www.youtube.com/watch?v=dQw4w9WgXcQ"],
    )
    rights_confirmed: bool = Field(
        default=False,
        description="Explicit confirmation that the user has permission to process this video.",
    )
    clip_count: int = Field(
        default=5,
        ge=1,
        le=50,
        description="Target number of clips to generate in future phases.",
    )
    clip_duration_seconds: int = Field(
        default=30,
        ge=5,
        le=180,
        description="Target duration in seconds for each clip.",
    )
    aspect_ratio: AspectRatio = Field(
        default=AspectRatio.PORTRAIT,
        description="Target aspect ratio for clips.",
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

    @model_validator(mode="after")
    def validate_highlights_requirements(self) -> "ProjectCreateRequest":
        """Enforce permitted URL and explicit rights confirmation for highlights."""
        if self.kind == ProjectKind.HIGHLIGHTS:
            if self.source_url is None:
                raise ValueError(
                    "A permitted YouTube video URL is required for Highlights projects."
                )
            if not self.rights_confirmed:
                raise ValueError(
                    "You must confirm that you have permission to access and process this video."
                )
        return self


class ProjectResponse(BaseModel):
    """Serialized representation of a project and its Phase 1 ingestion status."""

    id: str
    title: str
    kind: ProjectKind
    source_url: str | None = None
    rights_confirmed: bool = False
    clip_count: int
    clip_duration_seconds: int
    aspect_ratio: AspectRatio
    content_style: ContentStyle
    prompt: str | None = None
    status: ProjectStatus
    job_status: JobStatus | None = None
    job_stage: str | None = None
    progress: int = 0
    error_code: str | None = None
    error_message: str | None = None
    media_metadata: MediaMetadata | None = None
    poster_url: str | None = None
    source_video_url: str | None = None
    created_at: datetime


class ProjectCreateResponse(BaseModel):
    """Response returned when a project is created."""

    project: ProjectResponse
    message: str


class ProjectListResponse(BaseModel):
    """Response payload for listing projects."""

    projects: list[ProjectResponse]
    total: int


class TranscriptStatus(str, Enum):
    """Persistent local speech-to-text transcription job states."""

    QUEUED = "queued"
    EXTRACTING_AUDIO = "extracting_audio"
    TRANSCRIBING = "transcribing"
    READY = "ready"
    FAILED = "failed"


class TranscriptSegment(BaseModel):
    """Single timestamped speech segment produced by faster-whisper."""

    id: int
    start: float
    end: float
    text: str


class TranscriptResponse(BaseModel):
    """Serialized transcript and job status for a project's source video."""

    project_id: str
    status: TranscriptStatus
    stage: str
    progress: int = 0
    language: str | None = None
    language_probability: float | None = None
    duration_seconds: float | None = None
    model_name: str
    text: str | None = None
    segments: list[TranscriptSegment] = Field(default_factory=list)
    error_code: str | None = None
    error_message: str | None = None
    created_at: datetime
    updated_at: datetime
