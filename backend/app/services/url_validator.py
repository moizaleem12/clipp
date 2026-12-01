import re
from urllib.parse import parse_qs, urlparse

ALLOWED_YOUTUBE_HOSTS = frozenset(
    {
        "youtube.com",
        "www.youtube.com",
        "m.youtube.com",
        "youtu.be",
    }
)
YOUTUBE_VIDEO_ID_RE = re.compile(r"^[A-Za-z0-9_-]{11}$")


class InvalidSourceUrlError(ValueError):
    """Raised when a submitted source URL is not a permitted single YouTube video URL."""


def validate_and_normalize_youtube_url(raw_url: str) -> str:
    """Validate a permitted YouTube video URL and return its canonical watch URL."""
    parsed = urlparse(raw_url.strip())
    if parsed.scheme not in {"http", "https"}:
        raise InvalidSourceUrlError("Only http:// or https:// YouTube URLs are supported.")

    hostname = (parsed.hostname or "").lower()
    if hostname not in ALLOWED_YOUTUBE_HOSTS:
        raise InvalidSourceUrlError(
            "Only standard YouTube video URLs (youtube.com or youtu.be) are supported."
        )

    if parsed.port is not None:
        raise InvalidSourceUrlError("Custom ports are not allowed in YouTube URLs.")

    path_parts = [part for part in parsed.path.split("/") if part]
    query = parse_qs(parsed.query)
    video_id: str | None = None

    if hostname == "youtu.be":
        if len(path_parts) == 1:
            video_id = path_parts[0]
    else:
        if parsed.path == "/watch":
            values = query.get("v")
            if values and len(values) == 1:
                video_id = values[0]
        elif len(path_parts) == 2 and path_parts[0] == "shorts":
            video_id = path_parts[1]
        elif parsed.path == "/playlist":
            raise InvalidSourceUrlError(
                "YouTube playlists are not supported. Provide a single video URL."
            )

    if not video_id or not YOUTUBE_VIDEO_ID_RE.match(video_id):
        raise InvalidSourceUrlError(
            "Could not find a valid single YouTube video ID in the provided URL."
        )

    return f"https://www.youtube.com/watch?v={video_id}"
