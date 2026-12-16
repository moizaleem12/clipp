from contextlib import closing

import json

from pathlib import Path

import sqlite3

import tempfile

import threading

import time

import unittest

from unittest.mock import patch



from fastapi.testclient import TestClient



from app.core.config import Settings

from app.core.storage import LocalMediaStorage

from app.db.sqlite import SQLiteProjectStore

from app.main import create_app

from app.schemas.project import JobStatus, MediaMetadata

from app.services.ingestion_worker import IngestionWorker

from app.services.project_events import ProjectEventBroker





def _iter_sse_events(response):

    """Yield parsed (event_name, payload_dict) pairs from a streaming response."""

    current_event: str | None = None

    data_lines: list[str] = []



    for line in response.iter_lines():

        if line.startswith(":"):

            continue

        if line == "":

            if data_lines:

                payload = json.loads("\n".join(data_lines))

                yield (current_event or "message", payload)

                current_event = None

                data_lines = []

            continue

        if line.startswith("event:"):

            current_event = line.split(":", 1)[1].strip()

        elif line.startswith("data:"):

            data_lines.append(line.split(":", 1)[1].strip())





def _read_sse_events(

    response,

    *,

    max_events: int | None = None,

    on_first_event: threading.Event | None = None,

) -> list[tuple[str, dict]]:

    """Collect SSE frames from a streaming response with an optional first-event signal."""

    events: list[tuple[str, dict]] = []

    for event_name, payload in _iter_sse_events(response):

        events.append((event_name, payload))

        if on_first_event is not None and len(events) == 1:

            on_first_event.set()

        if max_events is not None and len(events) >= max_events:

            break

    return events





class ProjectEventsSseTests(unittest.TestCase):

    def setUp(self) -> None:

        self._temp_dir = tempfile.TemporaryDirectory()

        root = Path(self._temp_dir.name)

        self.settings = Settings(

            storage_dir=str(root / "storage"),

            database_path=str(root / "storage" / "sse_test.db"),

            enable_ingestion_worker=False,

        )

        self.app = create_app(self.settings)

        self._client_cm = TestClient(self.app)

        self.client = self._client_cm.__enter__()



    def tearDown(self) -> None:

        self._client_cm.__exit__(None, None, None)

        self._temp_dir.cleanup()



    def _create_highlights_project(self, suffix: str = "1") -> dict:

        res = self.client.post(

            "/api/v1/projects",

            json={

                "title": f"SSE Test Project {suffix}",

                "kind": "highlights",

                "source_url": f"https://www.youtube.com/watch?v=dQw4w9WgXc{suffix}",

                "rights_confirmed": True,

            },

        )

        self.assertEqual(res.status_code, 201)

        return res.json()["project"]



    def test_unknown_project_returns_404(self) -> None:

        res = self.client.get("/api/v1/projects/nonexistent-project-id/events")

        self.assertEqual(res.status_code, 404)



    def test_initial_state_and_progress_updates_and_ready_event_streamed(self) -> None:

        project = self._create_highlights_project("A")

        project_id = project["id"]

        store: SQLiteProjectStore = self.app.state.project_store



        initial_received = threading.Event()



        def simulate_worker() -> None:

            initial_received.wait(timeout=5.0)

            job = store.claim_next_queued_job()

            assert job is not None

            store.update_job_progress(

                job.id,

                status=JobStatus.DOWNLOADING,

                stage="Downloading video (50%)",

                progress=47,

            )

            store.mark_job_ready(

                job.id,

                project_id,

                MediaMetadata(

                    duration_seconds=120.5,

                    width=1280,

                    height=720,

                    filesize_bytes=2048,

                ),

                poster_ready=True,

                source_ready=True,

            )



        thread = threading.Thread(target=simulate_worker, daemon=True)

        thread.start()



        with self.client.stream("GET", f"/api/v1/projects/{project_id}/events") as resp:

            self.assertEqual(resp.status_code, 200)

            self.assertTrue(resp.headers["content-type"].startswith("text/event-stream"))

            received = _read_sse_events(resp, on_first_event=initial_received)



        thread.join(timeout=5.0)



        self.assertEqual(received[0][0], "project_update")

        self.assertEqual(received[0][1]["id"], project_id)

        self.assertEqual(received[0][1]["project_id"], project_id)

        self.assertEqual(received[0][1]["progress"], 0)



        progress_values = [p["progress"] for _, p in received]

        self.assertIn(47, progress_values)

        self.assertEqual(received[-1][0], "project_ready")

        self.assertEqual(received[-1][1]["status"], "ready")

        self.assertEqual(received[-1][1]["progress"], 100)

        self.assertEqual(received[-1][1]["poster_url"], f"/api/v1/projects/{project_id}/poster")

        self.assertEqual(received[-1][1]["source_video_url"], f"/api/v1/projects/{project_id}/source")

        self.assertEqual(received[-1][1]["media_metadata"]["width"], 1280)



    def test_failed_ingestion_sends_error_details_and_closes(self) -> None:

        project = self._create_highlights_project("B")

        project_id = project["id"]

        store: SQLiteProjectStore = self.app.state.project_store



        initial_received = threading.Event()



        def fail_worker() -> None:

            initial_received.wait(timeout=5.0)

            job = store.claim_next_queued_job()

            assert job is not None

            store.mark_job_failed(

                job.id,

                project_id,

                error_code="duration_limit_exceeded",

                error_message="Video duration exceeds the 60-minute local limit.",

            )



        thread = threading.Thread(target=fail_worker, daemon=True)

        thread.start()



        with self.client.stream("GET", f"/api/v1/projects/{project_id}/events") as resp:

            self.assertEqual(resp.status_code, 200)

            received = _read_sse_events(resp, on_first_event=initial_received)



        thread.join(timeout=5.0)



        self.assertEqual(received[-1][0], "project_failed")

        self.assertEqual(received[-1][1]["project_id"], project_id)

        self.assertEqual(received[-1][1]["status"], "failed")

        self.assertEqual(received[-1][1]["error_code"], "duration_limit_exceeded")

        self.assertIn("60-minute", received[-1][1]["error_message"])



    def test_already_completed_project_receives_final_state_immediately(self) -> None:

        project = self._create_highlights_project("C")

        project_id = project["id"]

        store: SQLiteProjectStore = self.app.state.project_store

        job = store.claim_next_queued_job()

        assert job is not None

        store.mark_job_ready(

            job.id,

            project_id,

            MediaMetadata(duration_seconds=30.0, width=1280, height=720, filesize_bytes=100),

            poster_ready=True,

            source_ready=True,

        )



        with self.client.stream("GET", f"/api/v1/projects/{project_id}/events") as resp:

            self.assertEqual(resp.status_code, 200)

            events = _read_sse_events(resp)



        self.assertEqual(len(events), 1)

        self.assertEqual(events[0][0], "project_ready")

        self.assertEqual(events[0][1]["id"], project_id)

        self.assertEqual(events[0][1]["poster_url"], f"/api/v1/projects/{project_id}/poster")



    def test_reconnection_sends_latest_saved_state_and_single_job_only(self) -> None:

        project = self._create_highlights_project("D")

        project_id = project["id"]

        store: SQLiteProjectStore = self.app.state.project_store



        with self.client.stream("GET", f"/api/v1/projects/{project_id}/events") as resp:

            first = _read_sse_events(resp, max_events=1)

        self.assertEqual(first[0][1]["progress"], 0)



        job = store.claim_next_queued_job()

        assert job is not None

        store.update_job_progress(

            job.id,

            status=JobStatus.DOWNLOADING,

            stage="Downloading video (75%)",

            progress=63,

        )



        with self.client.stream("GET", f"/api/v1/projects/{project_id}/events") as resp:

            reconnected = _read_sse_events(resp, max_events=1)

        self.assertEqual(reconnected[0][0], "project_update")

        self.assertEqual(reconnected[0][1]["progress"], 63)

        self.assertEqual(reconnected[0][1]["job_stage"], "Downloading video (75%)")



        with closing(sqlite3.connect(self.settings.resolved_database_path)) as conn:

            job_count = conn.execute(

                "SELECT COUNT(*) FROM ingestion_jobs WHERE project_id = ?",

                (project_id,),

            ).fetchone()[0]

        self.assertEqual(job_count, 1)



    def test_disconnecting_client_cleans_up_and_does_not_stop_ingestion(self) -> None:

        project = self._create_highlights_project("E")

        project_id = project["id"]

        store: SQLiteProjectStore = self.app.state.project_store

        storage: LocalMediaStorage = self.app.state.media_storage

        broker: ProjectEventBroker = self.app.state.project_events



        worker = IngestionWorker(self.settings, storage, store)

        download_started = threading.Event()

        allow_finish = threading.Event()



        def slow_download(pid: str, url: str, *, progress_callback=None):

            download_started.set()

            allow_finish.wait(timeout=5.0)

            target = storage.source_path(pid)

            target.write_bytes(b"mp4-data")

            return target



        def run_worker() -> None:

            job = store.claim_next_queued_job()

            assert job is not None

            with (

                patch.object(worker.ingestor, "fetch_video_info", return_value={"title": "Resilient", "duration": 20}),

                patch.object(worker.ingestor, "download_video", side_effect=slow_download),

                patch(

                    "app.services.ingestion_worker.inspect_media_file",

                    return_value=MediaMetadata(duration_seconds=20.0, width=1280, height=720, filesize_bytes=8),

                ),

                patch.object(worker.ingestor, "extract_thumbnail"),

            ):

                worker.process_job(job)



        worker_thread = threading.Thread(target=run_worker, daemon=True)

        worker_thread.start()

        self.assertTrue(download_started.wait(timeout=5.0))



        with self.client.stream("GET", f"/api/v1/projects/{project_id}/events") as resp:

            first = _read_sse_events(resp, max_events=1)

        self.assertEqual(first[0][0], "project_update")



        # Allow a brief moment for stream cleanup after client closes, then finish ingestion

        for _ in range(20):

            if broker.subscriber_count(project_id) == 0:

                break

            time.sleep(0.05)

        self.assertEqual(broker.subscriber_count(project_id), 0)



        allow_finish.set()

        worker_thread.join(timeout=5.0)



        final_project = store.get_project(project_id)

        assert final_project is not None

        self.assertEqual(final_project.status.value, "ready")

        self.assertEqual(final_project.job_status, JobStatus.READY)



    def test_multiple_subscribers_receive_updates_and_disconnect_independently(self) -> None:

        project = self._create_highlights_project("F")

        project_id = project["id"]

        store: SQLiteProjectStore = self.app.state.project_store

        broker: ProjectEventBroker = self.app.state.project_events



        both_connected = threading.Event()

        client1_done = threading.Event()

        results: dict[str, list[tuple[str, dict]]] = {"c1": [], "c2": []}



        def run_client1() -> None:

            with self.client.stream("GET", f"/api/v1/projects/{project_id}/events") as resp:

                results["c1"] = _read_sse_events(resp, max_events=1)

            client1_done.set()



        def run_client2() -> None:

            with self.client.stream("GET", f"/api/v1/projects/{project_id}/events") as resp:

                results["c2"] = _read_sse_events(resp, on_first_event=both_connected)



        t1 = threading.Thread(target=run_client1, daemon=True)

        t2 = threading.Thread(target=run_client2, daemon=True)

        t1.start()

        t2.start()



        self.assertTrue(both_connected.wait(timeout=5.0))

        self.assertTrue(client1_done.wait(timeout=5.0))



        # Wait for client 1 to unsubscribe while client 2 remains connected

        for _ in range(20):

            if broker.subscriber_count(project_id) == 1:

                break

            time.sleep(0.05)

        self.assertEqual(broker.subscriber_count(project_id), 1)



        job = store.claim_next_queued_job()

        assert job is not None

        store.update_job_progress(

            job.id,

            status=JobStatus.DOWNLOADING,

            stage="Downloading video (60%)",

            progress=54,

        )

        store.mark_job_ready(

            job.id,

            project_id,

            MediaMetadata(duration_seconds=45.0, width=1280, height=720, filesize_bytes=512),

            poster_ready=True,

            source_ready=True,

        )



        t1.join(timeout=5.0)

        t2.join(timeout=5.0)



        self.assertEqual(len(results["c1"]), 1)

        self.assertEqual(results["c1"][0][0], "project_update")

        self.assertIn(54, [p["progress"] for _, p in results["c2"]])

        self.assertEqual(results["c2"][-1][0], "project_ready")

        self.assertEqual(broker.subscriber_count(project_id), 0)

