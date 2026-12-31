"""Slow work runs in worker threads, so the API keeps answering during an analysis."""

import asyncio
import json
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from httpx import ASGITransport, AsyncClient

from app.api.v1 import sessions
from app.main import app
from app.services import demo_generator, nlp_ai_service, transcription_service

DEMO_DATA = Path(__file__).resolve().parents[1] / "demo_data"


def api_client():
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


class OneAtATime:
    """A fake slow job that remembers the most copies of itself seen running together."""

    def __init__(self):
        self.running = 0
        self.peak = 0
        self.guard = threading.Lock()

    def __call__(self, *args):
        with self.guard:
            self.running += 1
            self.peak = max(self.peak, self.running)
        time.sleep(0.05)
        with self.guard:
            self.running -= 1
        return args


@pytest.mark.asyncio
async def test_api_answers_while_a_transcription_runs(monkeypatch):
    finish = threading.Event()

    def transcription(path):
        assert finish.wait(5), "the event loop was blocked"
        return {"text": "done"}

    monkeypatch.setattr(transcription_service, "_transcribe_locally", transcription)
    job = asyncio.create_task(transcription_service.transcribe_audio("audio.wav"))
    async with api_client() as client:
        assert (await client.get("/api/v1/health")).status_code == 200
    assert not job.done()
    finish.set()
    assert (await job)["text"] == "done"


@pytest.mark.asyncio
async def test_local_transcriptions_take_turns(monkeypatch):
    job = OneAtATime()
    monkeypatch.setattr(transcription_service, "_transcribe_locally", job)
    # A lock that had to wait stays tied to this test's event loop, so leave the real one alone.
    monkeypatch.setattr(transcription_service, "_local_transcription_lock", asyncio.Lock())
    paths = [f"{number}.wav" for number in range(4)]
    results = await asyncio.gather(*(transcription_service.transcribe_audio(path) for path in paths))
    assert job.peak == 1
    assert results == [(path,) for path in paths]


@pytest.mark.asyncio
async def test_demo_media_is_never_generated_twice_at_once(monkeypatch):
    job = OneAtATime()
    monkeypatch.setattr(demo_generator, "_create_missing_demo_media", job)
    await asyncio.gather(*(asyncio.to_thread(demo_generator.ensure_demo_media) for _ in range(4)))
    assert job.peak == 1


@pytest.mark.asyncio
async def test_openai_calls_leave_the_event_loop(monkeypatch):
    threads = []

    def complete(**request):
        threads.append(threading.get_ident())
        content = json.dumps({"summary": "Short sync.", "action_items": [{"task": "Send it", "owner": "Priya"}]})
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=content))])

    def find_speech(audio):
        threads.append(threading.get_ident())
        return [{"start": 0, "end": len(audio)}]

    def transcribe(**request):
        threads.append(threading.get_ident())
        return SimpleNamespace(text="Hello team.", languages=[])

    client = SimpleNamespace(
        chat=SimpleNamespace(completions=SimpleNamespace(create=complete)),
        audio=SimpleNamespace(transcriptions=SimpleNamespace(create=transcribe)),
    )
    monkeypatch.setitem(sys.modules, "openai", SimpleNamespace(OpenAI=lambda api_key: client))
    monkeypatch.setattr(transcription_service, "_find_speech", find_speech)

    recording = str(DEMO_DATA / "faculty_demo_meeting.mp4")
    speech = await transcription_service.transcribe_audio(recording, "user-key", "openai")
    report = await nlp_ai_service.analyze_meeting_intelligence(
        speech["text"], "", {"duration_seconds": 5.0}, custom_api_key="user-key", preferred_provider="openai",
    )
    assert speech["provider"].startswith("OpenAI")
    assert report["ai_provider"].startswith("OpenAI")
    assert report["action_items"][0]["assignee"] == "Priya"
    assert len(threads) == 3
    assert threading.get_ident() not in threads


@pytest.mark.asyncio
@pytest.mark.parametrize("endpoint", ["analyze", "demo"])
async def test_slow_steps_leave_the_event_loop(monkeypatch, tmp_path, endpoint):
    threads = {}

    def record(module, name, replacement=None):
        step = replacement or getattr(module, name)
        threads[name] = set()

        def recorded(*args, **kwargs):
            threads[name].add(threading.get_ident())
            return step(*args, **kwargs)

        monkeypatch.setattr(module, name, recorded)

    def fake_audio(video_path, audio_path):
        Path(audio_path).write_bytes(b"audio")
        return True

    for folder in ("upload_dir", "keyframes_dir", "reports_dir"):
        (tmp_path / folder).mkdir()
        monkeypatch.setattr(sessions.settings, folder, str(tmp_path / folder))
    record(sessions, "extract_document_structure")
    record(sessions, "analyze_video_opencv")
    record(sessions, "extract_audio_from_video", fake_audio)
    record(transcription_service, "_transcribe_locally", lambda path: {"text": "Hello team.", "segments": []})
    record(nlp_ai_service, "run_local_ml_pipeline")
    record(sessions, "generate_meeting_pdf_report")
    record(sessions, "generate_meeting_docx_report")

    async with api_client() as client:
        if endpoint == "analyze":
            record(sessions, "probe_duration_seconds", lambda path: 8.0)
            response = await client.post("/api/v1/sessions/analyze", files={
                "file": ("demo.mp4", (DEMO_DATA / "faculty_demo_meeting.mp4").read_bytes(), "video/mp4"),
                "document": ("agenda.txt", (DEMO_DATA / "faculty_demo_agenda.txt").read_bytes(), "text/plain"),
            })
        else:
            record(sessions, "ensure_demo_media")
            response = await client.post("/api/v1/sessions/demo")
        assert response.status_code == 200
        session_url = f"/api/v1/sessions/{response.json()['id']}"

        # Downloads rebuild a missing report, which is slow work too.
        for report in (tmp_path / "reports_dir").iterdir():
            report.unlink()
        assert (await client.get(f"{session_url}/pdf")).content.startswith(b"%PDF")
        assert (await client.get(f"{session_url}/docx")).status_code == 200
        await client.delete(session_url)

    for step, used in threads.items():
        assert used, f"{step} never ran"
        assert threading.get_ident() not in used, f"{step} blocked the event loop"
