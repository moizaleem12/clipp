from dataclasses import dataclass
from pathlib import Path
import subprocess
import tempfile
import time
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.core.config import Settings
from app.core.storage import LocalMediaStorage
from app.db.sqlite import SQLiteProjectStore
from app.main import create_app
from app.schemas.project import MediaMetadata, TranscriptStatus
from app.services.transcriber import WhisperTranscriber, extract_audio_for_transcription
from app.services.transcription_worker import TranscriptionWorker


def _generate_sample_mp4(output_path: Path, ffmpeg_path: str, duration_sec: int = 2) -> None:
    """Create a small playable MP4 video fixture locally using FFmpeg."""
    cmd = [
        ffmpeg_path,
        "-y",
        "-f",
        "lavfi",
        "-i",
        f"testsrc=size=320x180:rate=15:duration={duration_sec}",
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
        str(output_path),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, timeout=60, check=False)
    if res.returncode != 0:
        raise RuntimeError(f"FFmpeg fixture generation failed: {res.stderr}")


@dataclass
class _FakeSegment:
    id: int
    start: float
    end: float
    text: str


@dataclass
class _FakeInfo:
    language: str
    language_probability: float
    duration: float


class TranscriptionTests(unittest.TestCase):
    def setUp(self) -> None:
        self._temp_dir = tempfile.TemporaryDirectory()
        root = Path(self._temp_dir.name)
        self.settings = Settings(
            storage_dir=str(root / "storage"),
            database_path=str(root / "storage" / "transcribe_test.db"),
            enable_ingestion_worker=False,
            enable_transcription_worker=False,
            whisper_model_size="tiny",
            whisper_local_files_only=True,
        )
        self.app = create_app(self.settings)
        self._client_cm = TestClient(self.app)
        self.client = self._client_cm.__enter__()

    def tearDown(self) -> None:
        self._client_cm.__exit__(None, None, None)
        self._temp_dir.cleanup()

    def _create_ready_project(self) -> tuple[str, Path]:
        res = self.client.post(
            "/api/v1/projects",
            json={
                "title": "Transcription Test Project",
                "kind": "highlights",
                "source_url": "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
                "rights_confirmed": True,
            },
        )
        self.assertEqual(res.status_code, 201)
        project_id = res.json()["project"]["id"]

        store: SQLiteProjectStore = self.app.state.project_store
        storage: LocalMediaStorage = self.app.state.media_storage
        source_path = storage.source_path(project_id)
        _generate_sample_mp4(source_path, self.settings.resolved_ffmpeg_path, duration_sec=2)

        job = store.claim_next_queued_job()
        assert job is not None
        store.mark_job_ready(
            job.id,
            project_id,
            MediaMetadata(duration_seconds=2.0, width=320, height=180, filesize_bytes=source_path.stat().st_size),
            poster_ready=False,
            source_ready=True,
        )
        return project_id, source_path

    def test_transcribe_requires_ready_source_video(self) -> None:
        res = self.client.post(
            "/api/v1/projects",
            json={
                "title": "Pending Video",
                "kind": "highlights",
                "source_url": "https://www.youtube.com/watch?v=aqz-KE-bpKQ",
                "rights_confirmed": True,
            },
        )
        self.assertEqual(res.status_code, 201)
        project_id = res.json()["project"]["id"]

        transcribe_res = self.client.post(f"/api/v1/projects/{project_id}/transcribe")
        self.assertEqual(transcribe_res.status_code, 409)

        missing_res = self.client.get(f"/api/v1/projects/{project_id}/transcript")
        self.assertEqual(missing_res.status_code, 404)

    def test_audio_extraction_and_background_transcription_with_fixture(self) -> None:
        project_id, source_path = self._create_ready_project()
        store: SQLiteProjectStore = self.app.state.project_store
        storage: LocalMediaStorage = self.app.state.media_storage

        # Verify FFmpeg stream-extracts 16kHz mono WAV without loading video into memory
        wav_check = Path(self._temp_dir.name) / "check.wav"
        extract_audio_for_transcription(source_path, wav_check, self.settings.resolved_ffmpeg_path)
        self.assertTrue(wav_check.is_file())
        self.assertGreater(wav_check.stat().st_size, 1000)

        class FakeWhisperModel:
            def __init__(self, *args, **kwargs) -> None:
                pass

            def transcribe(self, audio_file: str, beam_size: int = 5):
                self.last_audio = audio_file
                segments = iter([
                    _FakeSegment(id=0, start=0.0, end=1.2, text="Hello Cliploom"),
                    _FakeSegment(id=1, start=1.2, end=2.0, text="local transcription."),
                ])
                return segments, _FakeInfo(language="en", language_probability=0.985, duration=2.0)

        queue_res = self.client.post(f"/api/v1/projects/{project_id}/transcribe")
        self.assertEqual(queue_res.status_code, 202)
        self.assertEqual(queue_res.json()["status"], "queued")

        worker = TranscriptionWorker(self.settings, storage, store)
        with patch("app.services.transcriber._import_whisper_model_cls", return_value=FakeWhisperModel):
            claimed = store.claim_next_queued_transcript()
            assert claimed is not None
            worker.process_project(claimed.project_id)

        transcript_res = self.client.get(f"/api/v1/projects/{project_id}/transcript")
        self.assertEqual(transcript_res.status_code, 200)
        body = transcript_res.json()
        self.assertEqual(body["status"], "ready")
        self.assertEqual(body["progress"], 100)
        self.assertEqual(body["language"], "en")
        self.assertEqual(body["text"], "Hello Cliploom local transcription.")
        self.assertEqual(len(body["segments"]), 2)
        self.assertEqual(body["segments"][0]["text"], "Hello Cliploom")
        self.assertFalse(storage.audio_path(project_id).exists())

    def test_missing_whisper_model_fails_cleanly(self) -> None:
        project_id, _ = self._create_ready_project()
        store: SQLiteProjectStore = self.app.state.project_store
        storage: LocalMediaStorage = self.app.state.media_storage

        bad_settings = self.settings.model_copy(
            update={
                "whisper_model_size": "nonexistent-local-whisper-model",
                "whisper_local_files_only": True,
            }
        )
        worker = TranscriptionWorker(bad_settings, storage, store, transcriber=WhisperTranscriber(bad_settings))

        self.client.post(f"/api/v1/projects/{project_id}/transcribe")
        claimed = store.claim_next_queued_transcript()
        assert claimed is not None
        worker.process_project(claimed.project_id)

        transcript_res = self.client.get(f"/api/v1/projects/{project_id}/transcript")
        self.assertEqual(transcript_res.status_code, 200)
        body = transcript_res.json()
        self.assertEqual(body["status"], "failed")
        self.assertEqual(body["error_code"], "model_unavailable")
        self.assertIn("nonexistent-local-whisper-model", body["error_message"])
        self.assertFalse(storage.audio_path(project_id).exists())

    def test_missing_faster_whisper_dependency_reports_clear_error(self) -> None:
        project_id, _ = self._create_ready_project()
        store: SQLiteProjectStore = self.app.state.project_store
        storage: LocalMediaStorage = self.app.state.media_storage

        worker = TranscriptionWorker(self.settings, storage, store)
        self.client.post(f"/api/v1/projects/{project_id}/transcribe")
        claimed = store.claim_next_queued_transcript()
        assert claimed is not None

        with patch("app.services.transcriber.importlib.import_module", side_effect=ImportError("no faster_whisper")):
            worker.process_project(claimed.project_id)

        body = self.client.get(f"/api/v1/projects/{project_id}/transcript").json()
        self.assertEqual(body["status"], "failed")
        self.assertEqual(body["error_code"], "dependency_unavailable")
        self.assertIn("faster-whisper", body["error_message"])

    def test_background_transcription_worker_processes_without_blocking_api(self) -> None:
        async_settings = self.settings.model_copy(
            update={"enable_transcription_worker": True, "job_poll_interval_seconds": 0.1}
        )
        app = create_app(async_settings)

        class FakeWhisperModel:
            def __init__(self, *args, **kwargs) -> None:
                pass

            def transcribe(self, audio_file: str, beam_size: int = 5):
                return iter([_FakeSegment(id=0, start=0.0, end=1.5, text="Background OK")]), _FakeInfo(
                    language="en", language_probability=0.99, duration=1.5
                )

        with (
            patch("app.services.transcriber._import_whisper_model_cls", return_value=FakeWhisperModel),
            TestClient(app) as client,
        ):
            res = client.post(
                "/api/v1/projects",
                json={
                    "title": "Async Worker Test",
                    "kind": "highlights",
                    "source_url": "https://www.youtube.com/watch?v=jNQXAC9IVRw",
                    "rights_confirmed": True,
                },
            )
            project_id = res.json()["project"]["id"]
            store: SQLiteProjectStore = app.state.project_store
            storage: LocalMediaStorage = app.state.media_storage
            _generate_sample_mp4(storage.source_path(project_id), async_settings.resolved_ffmpeg_path, duration_sec=2)
            job = store.claim_next_queued_job()
            assert job is not None
            store.mark_job_ready(
                job.id,
                project_id,
                MediaMetadata(duration_seconds=2.0, width=320, height=180, filesize_bytes=1024),
                poster_ready=False,
                source_ready=True,
            )

            post_res = client.post(f"/api/v1/projects/{project_id}/transcribe")
            self.assertEqual(post_res.status_code, 202)

            deadline = time.monotonic() + 10.0
            final_status = None
            while time.monotonic() < deadline:
                poll_res = client.get(f"/api/v1/projects/{project_id}/transcript")
                if poll_res.status_code == 200 and poll_res.json()["status"] in (
                    TranscriptStatus.READY.value,
                    TranscriptStatus.FAILED.value,
                ):
                    final_status = poll_res.json()
                    break
                time.sleep(0.1)

            assert final_status is not None
            self.assertEqual(final_status["status"], "ready")
            self.assertEqual(final_status["text"], "Background OK")

    def test_duplicate_transcribe_does_not_reset_active_job_and_recovery_cleans_audio(self) -> None:
        project_id, _ = self._create_ready_project()
        store: SQLiteProjectStore = self.app.state.project_store
        storage: LocalMediaStorage = self.app.state.media_storage

        first = self.client.post(f"/api/v1/projects/{project_id}/transcribe")
        self.assertEqual(first.status_code, 202)
        store.update_transcript_progress(
            project_id,
            status=TranscriptStatus.TRANSCRIBING,
            stage="Transcribing speech locally (tiny)",
            progress=55,
        )

        # Second POST while active must return the in-progress state without resetting progress
        second = self.client.post(f"/api/v1/projects/{project_id}/transcribe")
        self.assertEqual(second.status_code, 202)
        self.assertEqual(second.json()["status"], "transcribing")
        self.assertEqual(second.json()["progress"], 55)

        # Simulate interrupted audio file on disk before restart recovery
        stale_audio = storage.audio_path(project_id)
        stale_audio.write_bytes(b"stale-wav")
        recovered = store.recover_interrupted_transcripts(storage)
        self.assertEqual(recovered, 1)
        self.assertFalse(stale_audio.exists())
        requeued = store.get_transcript(project_id)
        assert requeued is not None
        self.assertEqual(requeued.status, TranscriptStatus.QUEUED)
