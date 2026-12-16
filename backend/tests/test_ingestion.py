from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.core.config import Settings
from app.core.storage import LocalMediaStorage
from app.db.sqlite import SQLiteProjectStore
from app.main import create_app
from app.schemas.project import JobStatus, MediaMetadata, ProjectCreateRequest, ProjectKind
from app.services.ingestion_worker import IngestionWorker
from app.services.media_inspector import inspect_media_file
from app.services.youtube_ingestor import (
    IngestionError,
    YouTubeIngestor,
    classify_ytdlp_error,
)


def _generate_sample_mp4(output_path: Path, ffmpeg_path: str, duration_sec: int = 2) -> None:
    """Create a real playable MP4 video locally using FFmpeg lavfi sources."""
    cmd = [
        ffmpeg_path,
        "-y",
        "-f",
        "lavfi",
        "-i",
        f"testsrc=size=640x360:rate=24:duration={duration_sec}",
        "-f",
        "lavfi",
        "-i",
        f"sine=frequency=440:duration={duration_sec}",
        "-c:v",
        "libx264",
        "-pix_fmt",
        "yuv420p",
        "-c:a",
        "aac",
        "-movflags",
        "+faststart",
        str(output_path),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, timeout=60, check=False)
    if res.returncode != 0:
        raise RuntimeError(f"FFmpeg fixture generation failed: {res.stderr}")


class IngestionPipelineTests(unittest.TestCase):
    def setUp(self) -> None:
        self._temp_dir = tempfile.TemporaryDirectory()
        root = Path(self._temp_dir.name)
        self.settings = Settings(
            storage_dir=str(root / "storage"),
            database_path=str(root / "storage" / "ingestion_test.db"),
            enable_ingestion_worker=False,
            max_video_duration_seconds=3600,
            max_video_filesize_mb=1024,
            ytdlp_max_height=720,
            max_concurrent_jobs=1,
        )
        self.storage = LocalMediaStorage(self.settings.resolved_storage_dir)
        self.storage.ensure_initialized()
        self.store = SQLiteProjectStore(self.settings.resolved_database_path)
        self.store.init_schema()

    def tearDown(self) -> None:
        self._temp_dir.cleanup()

    def test_real_ffprobe_and_ffmpeg_thumbnail_and_http_range_playback(self) -> None:
        sample_file = Path(self._temp_dir.name) / "fixture.mp4"
        _generate_sample_mp4(sample_file, self.settings.resolved_ffmpeg_path, duration_sec=2)

        metadata = inspect_media_file(sample_file, self.settings.resolved_ffprobe_path)
        self.assertGreaterEqual(metadata.duration_seconds, 1.8)
        self.assertEqual(metadata.width, 640)
        self.assertEqual(metadata.height, 360)
        self.assertTrue(metadata.has_audio)
        self.assertEqual(metadata.video_codec, "h264")
        self.assertGreater(metadata.filesize_bytes, 0)

        ingestor = YouTubeIngestor(self.settings, self.storage)

        def fake_download(project_id: str, normalized_url: str, *, progress_callback=None):
            if progress_callback:
                progress_callback(50)
                progress_callback(100)
            target = self.storage.source_path(project_id)
            target.write_bytes(sample_file.read_bytes())
            return target

        app = create_app(self.settings)
        with TestClient(app) as client:
            res = client.post(
                "/api/v1/projects",
                json={
                    "title": "Untitled highlights",
                    "kind": "highlights",
                    "source_url": "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
                    "rights_confirmed": True,
                },
            )
            self.assertEqual(res.status_code, 201)
            project_id = res.json()["project"]["id"]

            store: SQLiteProjectStore = app.state.project_store
            storage: LocalMediaStorage = app.state.media_storage
            worker = IngestionWorker(
                self.settings,
                storage,
                store,
                ingestor=ingestor,
            )

            with (
                patch.object(ingestor, "fetch_video_info", return_value={"title": "Real Drama Clip", "duration": 2}),
                patch.object(ingestor, "download_video", side_effect=fake_download),
            ):
                job = store.claim_next_queued_job()
                assert job is not None
                worker.process_job(job)

            updated = client.get(f"/api/v1/projects/{project_id}").json()
            self.assertEqual(updated["title"], "Real Drama Clip")
            self.assertEqual(updated["status"], "ready")
            self.assertEqual(updated["job_status"], "ready")
            self.assertEqual(updated["progress"], 100)
            self.assertEqual(updated["media_metadata"]["width"], 640)
            self.assertEqual(updated["media_metadata"]["height"], 360)
            self.assertEqual(updated["poster_url"], f"/api/v1/projects/{project_id}/poster")
            self.assertEqual(updated["source_video_url"], f"/api/v1/projects/{project_id}/source")

            poster_res = client.get(updated["poster_url"])
            self.assertEqual(poster_res.status_code, 200)
            self.assertEqual(poster_res.headers["content-type"], "image/jpeg")
            self.assertTrue(poster_res.content.startswith(b"\xff\xd8\xff"))

            range_res = client.get(
                updated["source_video_url"],
                headers={"Range": "bytes=0-1023"},
            )
            self.assertEqual(range_res.status_code, 206)
            self.assertEqual(range_res.headers["accept-ranges"], "bytes")
            self.assertEqual(len(range_res.content), 1024)

    def test_duration_validation_accepts_up_to_60_minutes_and_rejects_over(self) -> None:
        ingestor = YouTubeIngestor(self.settings, self.storage)

        for duration in (2400, 3600):
            with patch("app.services.youtube_ingestor.subprocess.run") as mock_run:
                mock_run.return_value.returncode = 0
                mock_run.return_value.stdout = (
                    f'{{"title": "Valid {duration}s Video", "duration": {duration}, "is_live": false}}'
                )
                mock_run.return_value.stderr = ""
                info = ingestor.fetch_video_info("https://www.youtube.com/watch?v=jNQXAC9IVRw")
                self.assertEqual(info["duration"], duration)

        with patch("app.services.youtube_ingestor.subprocess.run") as mock_run:
            mock_run.return_value.returncode = 0
            mock_run.return_value.stdout = (
                '{"title": "61 Min Video", "duration": 3601, "is_live": false}'
            )
            mock_run.return_value.stderr = ""
            with self.assertRaises(IngestionError) as ctx:
                ingestor.fetch_video_info("https://www.youtube.com/watch?v=jNQXAC9IVRw")

        self.assertEqual(ctx.exception.error_code, "duration_limit_exceeded")
        self.assertIn("60-minute", str(ctx.exception))

    def test_worker_rejects_over_60_min_duration_and_live_streams(self) -> None:
        ingestor = YouTubeIngestor(self.settings, self.storage)
        worker = IngestionWorker(self.settings, self.storage, self.store, ingestor=ingestor)

        long_project = self.store.create_project(
            ProjectCreateRequest(
                title="Too Long Video",
                kind=ProjectKind.HIGHLIGHTS,
                source_url="https://www.youtube.com/watch?v=jNQXAC9IVRw",
                rights_confirmed=True,
            ),
            normalized_url="https://www.youtube.com/watch?v=jNQXAC9IVRw",
            enqueue_ingestion=True,
        )
        job = self.store.claim_next_queued_job()
        assert job is not None

        with patch("app.services.youtube_ingestor.subprocess.run") as mock_run:
            mock_run.return_value.returncode = 0
            mock_run.return_value.stdout = '{"title": "4 Hour Stream", "duration": 7200, "is_live": false}'
            mock_run.return_value.stderr = ""
            worker.process_job(job)

        failed = self.store.get_project(long_project.id)
        assert failed is not None
        self.assertEqual(failed.status.value, "failed")
        self.assertEqual(failed.job_status, JobStatus.FAILED)
        self.assertEqual(failed.error_code, "duration_limit_exceeded")
        self.assertIn("60-minute", failed.error_message or "")

    def test_worker_post_download_ffprobe_duration_limits(self) -> None:
        ingestor = YouTubeIngestor(self.settings, self.storage)
        worker = IngestionWorker(self.settings, self.storage, self.store, ingestor=ingestor)

        for idx, duration in enumerate((2400.0, 3600.0, 3601.0)):
            url = f"https://www.youtube.com/watch?v=dQw4w9WgXc{idx}"
            project = self.store.create_project(
                ProjectCreateRequest(
                    title=f"Probe {duration}s",
                    kind=ProjectKind.HIGHLIGHTS,
                    source_url=url,
                    rights_confirmed=True,
                ),
                normalized_url=url,
                enqueue_ingestion=True,
            )
            job = self.store.claim_next_queued_job()
            assert job is not None
            source_path = self.storage.source_path(project.id)

            def fake_download(project_id: str, normalized_url: str, *, progress_callback=None, _path=source_path):
                _path.parent.mkdir(parents=True, exist_ok=True)
                _path.write_bytes(b"fake-mp4-bytes")
                return _path

            def fake_thumbnail(src: Path, poster_path: Path, *, duration_seconds: float | None = None):
                poster_path.parent.mkdir(parents=True, exist_ok=True)
                poster_path.write_bytes(b"\xff\xd8\xff\xe0")

            probed = MediaMetadata(
                duration_seconds=duration,
                width=1280,
                height=720,
                filesize_bytes=14,
            )

            with (
                patch.object(ingestor, "fetch_video_info", return_value={"title": f"Video {duration}s", "duration": int(duration)}),
                patch.object(ingestor, "download_video", side_effect=fake_download),
                patch("app.services.ingestion_worker.inspect_media_file", return_value=probed),
                patch.object(ingestor, "extract_thumbnail", side_effect=fake_thumbnail),
            ):
                worker.process_job(job)

            updated = self.store.get_project(project.id)
            assert updated is not None
            if duration <= 3600.0:
                self.assertEqual(updated.job_status, JobStatus.READY)
                self.assertTrue(source_path.exists())
            else:
                self.assertEqual(updated.job_status, JobStatus.FAILED)
                self.assertEqual(updated.error_code, "duration_limit_exceeded")
                self.assertIn("60-minute limit", updated.error_message or "")
                self.assertFalse(source_path.exists())

    def test_worker_retries_transient_error_then_fails_after_max_attempts(self) -> None:
        ingestor = YouTubeIngestor(self.settings, self.storage)
        worker = IngestionWorker(self.settings, self.storage, self.store, ingestor=ingestor)

        created = self.store.create_project(
            ProjectCreateRequest(
                title="Flaky Network Video",
                kind=ProjectKind.HIGHLIGHTS,
                source_url="https://www.youtube.com/watch?v=aqz-KE-bpKQ",
                rights_confirmed=True,
            ),
            normalized_url="https://www.youtube.com/watch?v=aqz-KE-bpKQ",
            enqueue_ingestion=True,
        )

        with (
            patch.object(ingestor, "fetch_video_info", return_value={"title": "Flaky", "duration": 10}),
            patch.object(
                ingestor,
                "download_video",
                side_effect=IngestionError("transient_download_error", "HTTP 503", retryable=True),
            ),
        ):
            first_claim = self.store.claim_next_queued_job()
            assert first_claim is not None
            worker.process_job(first_claim)
            mid = self.store.get_project(created.id)
            assert mid is not None
            self.assertEqual(mid.job_status, JobStatus.QUEUED)

            second_claim = self.store.claim_next_queued_job()
            assert second_claim is not None
            worker.process_job(second_claim)
            final = self.store.get_project(created.id)
            assert final is not None
            self.assertEqual(final.job_status, JobStatus.FAILED)
            self.assertEqual(final.error_code, "transient_download_error")

    def test_classify_ytdlp_access_restrictions_never_bypassed(self) -> None:
        cases = [
            ("ERROR: Sign in to confirm you're not a bot", "anti_bot_blocked"),
            ("ERROR: Private video. Sign in if you've been granted access", "video_private"),
            ("ERROR: Join this channel to get access to members-only content", "members_only"),
            ("ERROR: This video is DRM protected", "drm_protected"),
            ("ERROR: Sign in to confirm your age", "age_restricted"),
            ("ERROR: Video unavailable", "video_unavailable"),
        ]
        for stderr, expected_code in cases:
            err = classify_ytdlp_error(stderr)
            self.assertEqual(err.error_code, expected_code)
            self.assertFalse(err.retryable)


if __name__ == "__main__":
    unittest.main()
