from functools import lru_cache
from pathlib import Path
import shutil
from typing import Annotated, Literal

from pydantic import field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

BACKEND_ROOT = Path(__file__).resolve().parents[2]


def _resolve_executable(configured: str) -> str:
    """Resolve an executable from PATH or common Windows WinGet link locations."""
    found = shutil.which(configured)
    if found:
        return found
    winget_candidate = (
        Path.home() / "AppData" / "Local" / "Microsoft" / "WinGet" / "Links" / f"{configured}.exe"
    )
    if winget_candidate.exists():
        return str(winget_candidate)
    return configured


class Settings(BaseSettings):
    """Application settings loaded from environment variables and `.env`."""

    app_name: str = "Cliploom API"
    app_version: str = "0.1.0"
    environment: Literal["development", "staging", "production"] = "development"
    debug: bool = True
    api_v1_prefix: str = "/api/v1"
    cors_origins: Annotated[list[str], NoDecode] = [
        "http://localhost:3000",
        "http://127.0.0.1:3000",
    ]

    # Phase 1 local storage, SQLite, and media processing limits
    storage_dir: str = "storage"
    database_path: str = "storage/cliploom.db"
    ffmpeg_path: str = "ffmpeg"
    ffprobe_path: str = "ffprobe"
    max_video_duration_seconds: int = 3600  # 60 minutes
    max_video_filesize_mb: int = 1024
    min_free_disk_mb: int = 512
    max_concurrent_jobs: int = 1
    ytdlp_max_height: int = 720
    job_poll_interval_seconds: float = 0.5
    enable_ingestion_worker: bool = True
    enable_transcription_worker: bool = True
    whisper_model_size: str = "base"
    whisper_device: str = "cpu"
    whisper_compute_type: str = "int8"
    whisper_local_files_only: bool = False

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    @field_validator("cors_origins", mode="before")
    @classmethod
    def parse_cors_origins(cls, value: str | list[str]) -> list[str]:
        """Allow comma-separated origins or JSON lists in CORS_ORIGINS."""
        if isinstance(value, str):
            stripped = value.strip()
            if not stripped:
                return []
            if stripped.startswith("["):
                import json

                parsed = json.loads(stripped)
                if not isinstance(parsed, list):
                    raise ValueError("CORS_ORIGINS JSON value must be a list of strings")
                return [str(origin).strip() for origin in parsed if str(origin).strip()]
            return [origin.strip() for origin in stripped.split(",") if origin.strip()]
        return [str(origin).strip() for origin in value if str(origin).strip()]

    @property
    def resolved_storage_dir(self) -> Path:
        path = Path(self.storage_dir)
        return path if path.is_absolute() else (BACKEND_ROOT / path).resolve()

    @property
    def resolved_database_path(self) -> Path:
        path = Path(self.database_path)
        return path if path.is_absolute() else (BACKEND_ROOT / path).resolve()

    @property
    def resolved_ffmpeg_path(self) -> str:
        return _resolve_executable(self.ffmpeg_path)

    @property
    def resolved_ffprobe_path(self) -> str:
        return _resolve_executable(self.ffprobe_path)


@lru_cache
def get_settings() -> Settings:
    """Return a cached Settings instance."""
    return Settings()
