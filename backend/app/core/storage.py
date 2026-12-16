from pathlib import Path
import re
import shutil

SAFE_ID_PATTERN = re.compile(r"^[a-zA-Z0-9_-]{1,64}$")


class LocalMediaStorage:
    """Manages local per-project media directories safely on disk."""

    def __init__(self, base_dir: Path) -> None:
        self.base_dir = base_dir.resolve()
        self.projects_dir = self.base_dir / "projects"

    def ensure_initialized(self) -> None:
        """Create base and projects storage directories if missing."""
        self.projects_dir.mkdir(parents=True, exist_ok=True)

    def project_dir(self, project_id: str) -> Path:
        """Return a validated per-project directory path."""
        if not SAFE_ID_PATTERN.match(project_id):
            raise ValueError(f"Invalid project ID for storage path: {project_id!r}")
        target = (self.projects_dir / project_id).resolve()
        if target.parent != self.projects_dir:
            raise ValueError("Resolved project storage path escapes storage root.")
        target.mkdir(parents=True, exist_ok=True)
        return target

    def source_path(self, project_id: str) -> Path:
        """Return the canonical source video path for a project."""
        return self.project_dir(project_id) / "source.mp4"

    def poster_path(self, project_id: str) -> Path:
        """Return the canonical extracted frame thumbnail path for a project."""
        return self.project_dir(project_id) / "poster.jpg"

    def audio_path(self, project_id: str) -> Path:
        """Return the temporary 16kHz mono WAV path used for transcription."""
        return self.project_dir(project_id) / "audio.wav"

    def cleanup_temp_files(self, project_id: str) -> None:
        """Remove partial downloads or temporary files before retry/recovery."""
        directory = self.projects_dir / project_id
        if not directory.exists():
            return
        for item in directory.iterdir():
            if item.is_file() and (
                item.name.endswith(".part")
                or item.name.endswith(".ytdl")
                or ".temp" in item.name
            ):
                item.unlink(missing_ok=True)

    def delete_project_media(self, project_id: str) -> None:
        """Delete all local media files for a project if present."""
        if not SAFE_ID_PATTERN.match(project_id):
            return
        directory = (self.projects_dir / project_id).resolve()
        if directory.parent == self.projects_dir and directory.exists():
            shutil.rmtree(directory, ignore_errors=True)

    def free_disk_mb(self) -> float:
        """Return available free disk space in MiB for the storage volume."""
        self.ensure_initialized()
        usage = shutil.disk_usage(self.projects_dir)
        return usage.free / (1024 * 1024)

    def has_enough_disk_space(self, min_free_mb: int) -> bool:
        """Check whether free disk space meets the configured safety floor."""
        return self.free_disk_mb() >= float(min_free_mb)
