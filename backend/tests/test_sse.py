import asyncio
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

from app.schemas.project import JobStatus, MediaMetadata, TranscriptSegment, TranscriptStatus

from app.services.ingestion_worker import IngestionWorker

from app.services.project_events import ProjectEventBroker





def _iter_sse_frames(response):
    """Yield parsed (event_id, event_name, payload_dict) tuples from a streaming response."""
    current_id: str | None = None
    current_event: str | None = None
    data_lines: list[str] = []

    for line in response.iter_lines():
        if line.startswith(":"):
            continue
        if line == "":
            if data_lines:
                payload = json.loads("\n".join(data_lines))
                yield (current_id, current_event or "message", payload)
                current_id = None
                current_event = None
                data_lines = []
            continue
        if line.startswith("id:"):
            current_id = line.split(":", 1)[1].strip()
        elif line.startswith("event:"):
            current_event = line.split(":", 1)[1].strip()
        elif line.startswith("data:"):
            data_lines.append(line.split(":", 1)[1].strip())


def _iter_sse_events(response):
    """Yield parsed (event_name, payload_dict) pairs from a streaming response."""
    for _, event_name, payload in _iter_sse_frames(response):
        yield (event_name, payload)


def _read_sse_frames(
    response,
    *,
    max_events: int | None = None,
    on_first_event: threading.Event | None = None,
) -> list[tuple[str | None, str, dict]]:
    """Collect SSE frames with event IDs from a streaming response."""
    frames: list[tuple[str | None, str, dict]] = []
    for event_id, event_name, payload in _iter_sse_frames(response):
        frames.append((event_id, event_name, payload))
        if on_first_event is not None and len(frames) == 1:
            on_first_event.set()
        if max_events is not None and len(frames) >= max_events:
            break
    return frames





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

    def test_sse_frames_include_stable_event_ids_and_last_event_id_avoids_duplicate(self) -> None:
        project = self._create_highlights_project("G")
        project_id = project["id"]
        store: SQLiteProjectStore = self.app.state.project_store

        with self.client.stream("GET", f"/api/v1/projects/{project_id}/events") as resp:
            first_frames = _read_sse_frames(resp, max_events=1)
        self.assertEqual(len(first_frames), 1)
        first_id, first_event, first_payload = first_frames[0]
        self.assertIsNotNone(first_id)
        self.assertTrue(first_id.startswith(f"project:{project_id}:"))
        self.assertEqual(first_event, "project_update")
        self.assertEqual(first_payload["progress"], 0)

        def advance_after_delay() -> None:
            time.sleep(0.15)
            job = store.claim_next_queued_job()
            assert job is not None
            store.update_job_progress(
                job.id,
                status=JobStatus.DOWNLOADING,
                stage="Downloading video (40%)",
                progress=41,
            )
            store.mark_job_ready(
                job.id,
                project_id,
                MediaMetadata(duration_seconds=30.0, width=1280, height=720, filesize_bytes=256),
                poster_ready=True,
                source_ready=True,
            )

        thread = threading.Thread(target=advance_after_delay, daemon=True)
        thread.start()

        with self.client.stream(
            "GET",
            f"/api/v1/projects/{project_id}/events",
            headers={"Last-Event-ID": first_id},
        ) as resp:
            reconnected_frames = _read_sse_frames(resp)

        thread.join(timeout=5.0)
        self.assertGreaterEqual(len(reconnected_frames), 2)
        self.assertNotIn(first_id, [fid for fid, _, _ in reconnected_frames])
        self.assertIn(41, [p["progress"] for _, _, p in reconnected_frames])
        self.assertEqual(reconnected_frames[-1][1], "project_ready")

    def test_transcription_progress_and_ready_events_streamed_over_project_sse(self) -> None:
        project = self._create_highlights_project("H")
        project_id = project["id"]
        store: SQLiteProjectStore = self.app.state.project_store

        job = store.claim_next_queued_job()
        assert job is not None
        store.mark_job_ready(
            job.id,
            project_id,
            MediaMetadata(duration_seconds=20.0, width=1280, height=720, filesize_bytes=512),
            poster_ready=True,
            source_ready=True,
        )
        store.enqueue_transcription(project_id, "tiny")

        initial_received = threading.Event()

        def simulate_transcription() -> None:
            initial_received.wait(timeout=5.0)
            claimed = store.claim_next_queued_transcript()
            assert claimed is not None
            store.update_transcript_progress(
                project_id,
                status=TranscriptStatus.TRANSCRIBING,
                stage="Transcribing speech locally (tiny)",
                progress=55,
            )
            store.mark_transcript_ready(
                project_id,
                language="en",
                language_probability=0.99,
                duration_seconds=20.0,
                text="Cliploom transcription streamed.",
                segments=[TranscriptSegment(id=0, start=0.0, end=2.0, text="Cliploom transcription streamed.")],
            )

        thread = threading.Thread(target=simulate_transcription, daemon=True)
        thread.start()

        with self.client.stream("GET", f"/api/v1/projects/{project_id}/events") as resp:
            self.assertEqual(resp.status_code, 200)
            frames = _read_sse_frames(resp, on_first_event=initial_received)

        thread.join(timeout=5.0)

        event_names = [ev for _, ev, _ in frames]
        self.assertIn("project_ready", event_names)
        self.assertIn("transcript_update", event_names)
        self.assertEqual(frames[-1][1], "transcript_ready")
        self.assertEqual(frames[-1][2]["project_id"], project_id)
        self.assertEqual(frames[-1][2]["status"], "ready")
        self.assertEqual(frames[-1][2]["progress"], 100)
        self.assertEqual(frames[-1][2]["text"], "Cliploom transcription streamed.")

    def test_transcription_failed_event_streamed_over_project_sse(self) -> None:
        project = self._create_highlights_project("I")
        project_id = project["id"]
        store: SQLiteProjectStore = self.app.state.project_store

        job = store.claim_next_queued_job()
        assert job is not None
        store.mark_job_ready(
            job.id,
            project_id,
            MediaMetadata(duration_seconds=15.0, width=1280, height=720, filesize_bytes=256),
            poster_ready=True,
            source_ready=True,
        )
        store.enqueue_transcription(project_id, "tiny")

        initial_received = threading.Event()

        def fail_transcription() -> None:
            initial_received.wait(timeout=5.0)
            claimed = store.claim_next_queued_transcript()
            assert claimed is not None
            store.mark_transcript_failed(
                project_id,
                error_code="model_unavailable",
                error_message="Whisper model 'tiny' is not available locally.",
            )

        thread = threading.Thread(target=fail_transcription, daemon=True)
        thread.start()

        with self.client.stream("GET", f"/api/v1/projects/{project_id}/events") as resp:
            self.assertEqual(resp.status_code, 200)
            frames = _read_sse_frames(resp, on_first_event=initial_received)

        thread.join(timeout=5.0)
        self.assertEqual(frames[-1][1], "transcript_failed")
        self.assertEqual(frames[-1][2]["status"], "failed")
        self.assertEqual(frames[-1][2]["error_code"], "model_unavailable")
        self.assertIn("not available", frames[-1][2]["error_message"])

    def test_cross_project_isolation_between_concurrent_streams(self) -> None:
        project_a = self._create_highlights_project("J")
        project_b = self._create_highlights_project("K")
        id_a = project_a["id"]
        id_b = project_b["id"]
        store: SQLiteProjectStore = self.app.state.project_store

        a_ready = threading.Event()
        b_ready = threading.Event()
        frames_a: list[tuple[str | None, str, dict]] = []
        frames_b: list[tuple[str | None, str, dict]] = []

        def stream_a() -> None:
            with self.client.stream("GET", f"/api/v1/projects/{id_a}/events") as resp:
                frames_a.extend(_read_sse_frames(resp, on_first_event=a_ready))

        def stream_b() -> None:
            with self.client.stream("GET", f"/api/v1/projects/{id_b}/events") as resp:
                frames_b.extend(_read_sse_frames(resp, on_first_event=b_ready))

        t_a = threading.Thread(target=stream_a, daemon=True)
        t_b = threading.Thread(target=stream_b, daemon=True)
        t_a.start()
        t_b.start()

        self.assertTrue(a_ready.wait(timeout=5.0))
        self.assertTrue(b_ready.wait(timeout=5.0))

        job_a = store.claim_next_queued_job()
        assert job_a is not None
        store.update_job_progress(
            job_a.id,
            status=JobStatus.DOWNLOADING,
            stage="Downloading A",
            progress=44,
        )
        job_b = store.claim_next_queued_job()
        assert job_b is not None
        store.update_job_progress(
            job_b.id,
            status=JobStatus.DOWNLOADING,
            stage="Downloading B",
            progress=77,
        )
        store.mark_job_ready(
            job_a.id,
            id_a,
            MediaMetadata(duration_seconds=10.0, width=1280, height=720, filesize_bytes=128),
            poster_ready=True,
            source_ready=True,
        )
        store.mark_job_ready(
            job_b.id,
            id_b,
            MediaMetadata(duration_seconds=12.0, width=1280, height=720, filesize_bytes=256),
            poster_ready=True,
            source_ready=True,
        )

        t_a.join(timeout=5.0)
        t_b.join(timeout=5.0)

        self.assertTrue(all(p["project_id"] == id_a for _, _, p in frames_a))
        self.assertTrue(all(p["project_id"] == id_b for _, _, p in frames_b))
        self.assertIn(44, [p["progress"] for _, _, p in frames_a])
        self.assertNotIn(77, [p["progress"] for _, _, p in frames_a])
        self.assertIn(77, [p["progress"] for _, _, p in frames_b])
        self.assertNotIn(44, [p["progress"] for _, _, p in frames_b])

    def test_last_event_id_recovers_missed_updates_after_disconnect(self) -> None:
        project = self._create_highlights_project("L")
        project_id = project["id"]
        store: SQLiteProjectStore = self.app.state.project_store

        with self.client.stream("GET", f"/api/v1/projects/{project_id}/events") as resp:
            initial_frames = _read_sse_frames(resp, max_events=1)
        older_id = initial_frames[0][0]
        self.assertIsNotNone(older_id)

        # Advance state while client is disconnected
        job = store.claim_next_queued_job()
        assert job is not None
        store.update_job_progress(
            job.id,
            status=JobStatus.DOWNLOADING,
            stage="Downloading video (66%)",
            progress=66,
        )

        first_reconnected = threading.Event()

        def finish_after_reconnect() -> None:
            first_reconnected.wait(timeout=5.0)
            store.mark_job_ready(
                job.id,
                project_id,
                MediaMetadata(duration_seconds=25.0, width=1280, height=720, filesize_bytes=512),
                poster_ready=True,
                source_ready=True,
            )

        thread = threading.Thread(target=finish_after_reconnect, daemon=True)
        thread.start()

        with self.client.stream(
            "GET",
            f"/api/v1/projects/{project_id}/events",
            headers={"Last-Event-ID": older_id},
        ) as resp:
            reconnected_frames = _read_sse_frames(resp, on_first_event=first_reconnected)

        thread.join(timeout=5.0)
        self.assertEqual(reconnected_frames[0][1], "project_update")
        self.assertEqual(reconnected_frames[0][2]["progress"], 66)
        self.assertEqual(reconnected_frames[0][2]["job_stage"], "Downloading video (66%)")
        self.assertEqual(reconnected_frames[-1][1], "project_ready")

    def test_keepalive_comment_emitted_on_idle_timeout(self) -> None:
        project = self._create_highlights_project("M")
        project_id = project["id"]
        store: SQLiteProjectStore = self.app.state.project_store

        real_wait_for = asyncio.wait_for
        timed_out_once = False

        async def wait_for_with_one_timeout(awaitable, timeout=None):
            nonlocal timed_out_once
            if not timed_out_once:
                timed_out_once = True
                close = getattr(awaitable, "close", None)
                if callable(close):
                    close()
                raise asyncio.TimeoutError
            return await real_wait_for(awaitable, timeout=timeout)

        keepalive_seen = threading.Event()
        raw_lines: list[str] = []

        def finish_after_keepalive() -> None:
            keepalive_seen.wait(timeout=5.0)
            before = store.get_project(project_id)
            assert before is not None
            self.assertEqual(before.progress, 0)
            job = store.claim_next_queued_job()
            assert job is not None
            store.mark_job_ready(
                job.id,
                project_id,
                MediaMetadata(duration_seconds=18.0, width=1280, height=720, filesize_bytes=256),
                poster_ready=True,
                source_ready=True,
            )

        thread = threading.Thread(target=finish_after_keepalive, daemon=True)
        thread.start()

        with (
            patch("app.api.routes.projects.asyncio.wait_for", side_effect=wait_for_with_one_timeout),
            self.client.stream("GET", f"/api/v1/projects/{project_id}/events") as resp,
        ):
            self.assertEqual(resp.status_code, 200)
            for line in resp.iter_lines():
                raw_lines.append(line)
                if line == ": keepalive":
                    keepalive_seen.set()

        thread.join(timeout=5.0)
        self.assertIn(": keepalive", raw_lines)

