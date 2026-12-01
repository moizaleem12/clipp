from pathlib import Path
import tempfile
import unittest

from fastapi.testclient import TestClient

from app.core.config import Settings
from app.core.storage import LocalMediaStorage
from app.db.sqlite import SQLiteProjectStore
from app.main import create_app
from app.schemas.project import JobStatus, MediaMetadata


class HealthAndProjectsApiTests(unittest.TestCase):
    def setUp(self) -> None:
        self._temp_dir = tempfile.TemporaryDirectory()
        root = Path(self._temp_dir.name)
        self.settings = Settings(
            storage_dir=str(root / "storage"),
            database_path=str(root / "storage" / "test.db"),
            enable_ingestion_worker=False,
        )
        self.app = create_app(self.settings)
        self._client_cm = TestClient(self.app)
        self.client = self._client_cm.__enter__()

    def tearDown(self) -> None:
        self._client_cm.__exit__(None, None, None)
        self._temp_dir.cleanup()

    def test_root_returns_api_metadata(self) -> None:
        response = self.client.get("/")
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data["name"], "Cliploom API")
        self.assertEqual(data["version"], "0.1.0")
        self.assertEqual(data["status"], "ok")
        self.assertEqual(data["docs_url"], "/docs")
        self.assertEqual(data["health_url"], "/api/v1/health")

    def test_health_endpoint_returns_ok(self) -> None:
        response = self.client.get("/api/v1/health")
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data["status"], "ok")
        self.assertEqual(data["service"], "Cliploom API")
        self.assertIn("timestamp", data)

    def test_docs_and_openapi_are_available(self) -> None:
        docs_response = self.client.get("/docs")
        openapi_response = self.client.get("/openapi.json")
        self.assertEqual(docs_response.status_code, 200)
        self.assertEqual(openapi_response.status_code, 200)
        paths = openapi_response.json()["paths"]
        self.assertIn("/api/v1/health", paths)
        self.assertIn("/api/v1/projects", paths)
        self.assertIn("/api/v1/projects/{project_id}", paths)
        self.assertIn("/api/v1/projects/{project_id}/poster", paths)
        self.assertIn("/api/v1/projects/{project_id}/source", paths)

    def test_projects_list_is_empty_initially(self) -> None:
        response = self.client.get("/api/v1/projects")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"projects": [], "total": 0})

    def test_create_highlights_project_queues_sqlite_job(self) -> None:
        payload = {
            "title": "Founder Interview Highlights",
            "kind": "highlights",
            "source_url": "https://youtu.be/dQw4w9WgXcQ?si=tracking123",
            "rights_confirmed": True,
            "clip_count": 5,
            "clip_duration_seconds": 45,
            "aspect_ratio": "9:16",
            "content_style": "Insights",
            "prompt": "Find key product strategy insights.",
        }
        create_response = self.client.post("/api/v1/projects", json=payload)
        self.assertEqual(create_response.status_code, 201)
        body = create_response.json()
        self.assertIn("project", body)
        project = body["project"]
        self.assertEqual(project["title"], payload["title"])
        self.assertEqual(project["kind"], "highlights")
        self.assertTrue(project["rights_confirmed"])
        self.assertEqual(project["status"], "pending")
        self.assertEqual(project["job_status"], "queued")
        self.assertEqual(project["progress"], 0)
        self.assertIsNone(project["poster_url"])
        self.assertIsNone(project["source_video_url"])

        list_response = self.client.get("/api/v1/projects")
        self.assertEqual(list_response.status_code, 200)
        self.assertEqual(list_response.json()["total"], 1)

        detail_response = self.client.get(f"/api/v1/projects/{project['id']}")
        self.assertEqual(detail_response.status_code, 200)
        self.assertEqual(detail_response.json()["id"], project["id"])

    def test_create_project_supports_generate_kind(self) -> None:
        payload = {
            "title": "Nordic Fjord Drone Scene",
            "kind": "generate",
            "aspect_ratio": "16:9",
            "content_style": "Auto",
            "prompt": "Sweeping aerial shot of a Nordic fjord at sunrise.",
        }
        create_response = self.client.post("/api/v1/projects", json=payload)
        self.assertEqual(create_response.status_code, 201)
        project = create_response.json()["project"]
        self.assertEqual(project["kind"], "generate")
        self.assertEqual(project["status"], "draft")
        self.assertIsNone(project["job_status"])
        self.assertIsNone(project["source_url"])

    def test_projects_persist_across_app_restart(self) -> None:
        create_response = self.client.post(
            "/api/v1/projects",
            json={
                "title": "Persistent Project",
                "kind": "generate",
                "prompt": "Sunset timelapse",
            },
        )
        self.assertEqual(create_response.status_code, 201)
        created_id = create_response.json()["project"]["id"]

        restarted_app = create_app(self.settings)
        with TestClient(restarted_app) as restarted_client:
            list_response = restarted_client.get("/api/v1/projects")
            self.assertEqual(list_response.status_code, 200)
            self.assertEqual(list_response.json()["total"], 1)
            self.assertEqual(list_response.json()["projects"][0]["id"], created_id)

    def test_highlights_requires_rights_confirmation_and_source_url(self) -> None:
        no_rights = self.client.post(
            "/api/v1/projects",
            json={
                "title": "Missing Rights",
                "kind": "highlights",
                "source_url": "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
                "rights_confirmed": False,
            },
        )
        self.assertEqual(no_rights.status_code, 422)
        self.assertEqual(no_rights.json()["error"]["code"], "validation_error")

        no_url = self.client.post(
            "/api/v1/projects",
            json={
                "title": "Missing URL",
                "kind": "highlights",
                "rights_confirmed": True,
            },
        )
        self.assertEqual(no_url.status_code, 422)

    def test_highlights_rejects_non_youtube_and_playlist_urls(self) -> None:
        non_youtube = self.client.post(
            "/api/v1/projects",
            json={
                "title": "Vimeo Video",
                "kind": "highlights",
                "source_url": "https://vimeo.com/12345678",
                "rights_confirmed": True,
            },
        )
        self.assertEqual(non_youtube.status_code, 422)

        playlist = self.client.post(
            "/api/v1/projects",
            json={
                "title": "Playlist URL",
                "kind": "highlights",
                "source_url": "https://www.youtube.com/playlist?list=PL1234567890",
                "rights_confirmed": True,
            },
        )
        self.assertEqual(playlist.status_code, 422)

    def test_duplicate_active_youtube_url_returns_409(self) -> None:
        first = self.client.post(
            "/api/v1/projects",
            json={
                "title": "First Submission",
                "kind": "highlights",
                "source_url": "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
                "rights_confirmed": True,
            },
        )
        self.assertEqual(first.status_code, 201)

        duplicate = self.client.post(
            "/api/v1/projects",
            json={
                "title": "Duplicate via short URL",
                "kind": "highlights",
                "source_url": "https://youtu.be/dQw4w9WgXcQ",
                "rights_confirmed": True,
            },
        )
        self.assertEqual(duplicate.status_code, 409)
        self.assertEqual(duplicate.json()["error"]["code"], "http_error")

    def test_startup_recovers_interrupted_jobs(self) -> None:
        create_response = self.client.post(
            "/api/v1/projects",
            json={
                "title": "Interrupted Job",
                "kind": "highlights",
                "source_url": "https://www.youtube.com/watch?v=jNQXAC9IVRw",
                "rights_confirmed": True,
            },
        )
        self.assertEqual(create_response.status_code, 201)
        project_id = create_response.json()["project"]["id"]

        store: SQLiteProjectStore = self.app.state.project_store
        storage: LocalMediaStorage = self.app.state.media_storage
        claimed = store.claim_next_queued_job()
        self.assertIsNotNone(claimed)
        assert claimed is not None
        store.update_job_progress(
            claimed.id,
            status=JobStatus.DOWNLOADING,
            stage="Downloading video",
            progress=40,
        )
        part_file = storage.project_dir(project_id) / "source.mp4.part"
        part_file.write_bytes(b"partial")

        restarted_app = create_app(self.settings)
        with TestClient(restarted_app) as restarted_client:
            recovered = restarted_client.get(f"/api/v1/projects/{project_id}")
            self.assertEqual(recovered.status_code, 200)
            body = recovered.json()
            self.assertEqual(body["status"], "pending")
            self.assertEqual(body["job_status"], "queued")
            self.assertEqual(body["progress"], 0)
            self.assertFalse(part_file.exists())

    def test_media_routes_return_404_before_ready_and_support_range_when_ready(self) -> None:
        create_response = self.client.post(
            "/api/v1/projects",
            json={
                "title": "Range Test Video",
                "kind": "highlights",
                "source_url": "https://www.youtube.com/watch?v=aqz-KE-bpKQ",
                "rights_confirmed": True,
            },
        )
        self.assertEqual(create_response.status_code, 201)
        project_id = create_response.json()["project"]["id"]

        self.assertEqual(
            self.client.get(f"/api/v1/projects/{project_id}/poster").status_code,
            404,
        )
        self.assertEqual(
            self.client.get(f"/api/v1/projects/{project_id}/source").status_code,
            404,
        )
        self.assertEqual(
            self.client.get("/api/v1/projects/nonexistent-id").status_code,
            404,
        )

        store: SQLiteProjectStore = self.app.state.project_store
        storage: LocalMediaStorage = self.app.state.media_storage
        claimed = store.claim_next_queued_job()
        assert claimed is not None

        sample_video = b"0123456789abcdefghijklmnopqrstuvwxyz"
        sample_poster = b"\xff\xd8\xff\xe0TESTJPEG"
        storage.source_path(project_id).write_bytes(sample_video)
        storage.poster_path(project_id).write_bytes(sample_poster)
        store.mark_job_ready(
            claimed.id,
            project_id,
            MediaMetadata(
                duration_seconds=10.5,
                width=1280,
                height=720,
                fps=30.0,
                video_codec="h264",
                audio_codec="aac",
                has_audio=True,
                filesize_bytes=len(sample_video),
                format_name="mp4",
            ),
            poster_ready=True,
            source_ready=True,
        )

        poster_res = self.client.get(f"/api/v1/projects/{project_id}/poster")
        self.assertEqual(poster_res.status_code, 200)
        self.assertEqual(poster_res.headers["content-type"], "image/jpeg")
        self.assertEqual(poster_res.content, sample_poster)

        range_res = self.client.get(
            f"/api/v1/projects/{project_id}/source",
            headers={"Range": "bytes=0-9"},
        )
        self.assertEqual(range_res.status_code, 206)
        self.assertEqual(range_res.headers["accept-ranges"], "bytes")
        self.assertEqual(
            range_res.headers["content-range"],
            f"bytes 0-9/{len(sample_video)}",
        )
        self.assertEqual(range_res.content, b"0123456789")

    def test_create_project_validation_error_format(self) -> None:
        response = self.client.post(
            "/api/v1/projects",
            json={"title": "   ", "kind": "generate", "clip_count": 0},
        )
        self.assertEqual(response.status_code, 422)
        body = response.json()
        self.assertEqual(body["error"]["code"], "validation_error")
        self.assertTrue(len(body["error"]["details"]) >= 1)

    def test_cors_allows_nextjs_localhost_3000(self) -> None:
        response = self.client.options(
            "/api/v1/health",
            headers={
                "Origin": "http://localhost:3000",
                "Access-Control-Request-Method": "GET",
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.headers.get("access-control-allow-origin"),
            "http://localhost:3000",
        )


if __name__ == "__main__":
    unittest.main()
