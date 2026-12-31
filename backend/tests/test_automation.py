"""The meeting.completed event for n8n. All HTTP is mocked and the database is temporary."""

import asyncio
import json
import logging
import threading
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from httpx import ASGITransport, AsyncClient
from pydantic import ValidationError
from sqlalchemy import inspect, text
from sqlalchemy.dialects import postgresql
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from structlog.testing import capture_logs

from app.api.v1 import sessions
from app.config import Settings, settings
from app.db import session as database
from app.db.models import MeetingSession
from app.main import app
from app.services import automation_service

ENV_EXAMPLE = Path(__file__).resolve().parents[2] / ".env.example"
WEBHOOK = "http://n8n.test/webhook/meetingmind-completed"
KEY = "only-for-tests"
RealAsyncClient = httpx.AsyncClient


@pytest.fixture(autouse=True)
async def new_session(tmp_path, monkeypatch):
    """Use a new, empty database and return its session factory."""
    engine = create_async_engine(f"sqlite+aiosqlite:///{(tmp_path / 'test.db').as_posix()}")
    factory = async_sessionmaker(engine, expire_on_commit=False)
    monkeypatch.setattr(database, "engine", engine)
    monkeypatch.setattr(database, "async_session_factory", factory)
    monkeypatch.setattr(automation_service, "async_session_factory", factory)
    await database.init_db()
    yield factory
    await engine.dispose()


@pytest.fixture
def n8n(monkeypatch):
    """Turn n8n on. The fake n8n gives the listed answers in turn and then only HTTP 200."""
    fake = SimpleNamespace(
        answers=[], requests=[], connections=[], threads=[], ready=asyncio.Event()
    )
    fake.ready.set()

    async def answer(request):
        fake.requests.append(request)
        fake.connections.append(database.engine.pool.checkedout())
        await fake.ready.wait()
        result = fake.answers.pop(0) if fake.answers else 200
        if isinstance(result, Exception):
            raise result
        return httpx.Response(result, headers={"Location": "http://elsewhere.test"})

    def create_client(**options):
        fake.threads.append(threading.get_ident())
        return RealAsyncClient(transport=httpx.MockTransport(answer), **options)

    monkeypatch.setattr(httpx, "AsyncClient", create_client)
    monkeypatch.setattr(automation_service, "RETRY_DELAY_SECONDS", 0)
    monkeypatch.setattr(settings, "n8n_webhook_url", WEBHOOK)
    monkeypatch.setattr(settings, "n8n_webhook_secret", KEY)
    return fake


@pytest.fixture
def quick_analysis(tmp_path, monkeypatch):
    """Skip the slow steps of an analysis and keep its files out of the real storage."""
    def extract_audio(video_path, audio_path):
        Path(audio_path).write_bytes(b"audio")
        return True

    async def transcribe(*args, **kwargs):
        return {"text": "Welcome to the weekly sync.", "segments": []}

    video = {"duration_seconds": 8.0, "keyframes": [], "scene_changes": 0, "visual_activity": 0.0}
    for folder in ("upload_dir", "keyframes_dir", "reports_dir"):
        (tmp_path / folder).mkdir()
        monkeypatch.setattr(settings, folder, str(tmp_path / folder))
    monkeypatch.setattr(sessions, "probe_duration_seconds", lambda path: 8.0)
    monkeypatch.setattr(sessions, "analyze_video_opencv", lambda path, session_id: dict(video))
    monkeypatch.setattr(sessions, "extract_audio_from_video", extract_audio)
    monkeypatch.setattr(sessions, "transcribe_audio", transcribe)


def api_client(api=app):
    return AsyncClient(transport=ASGITransport(app=api), base_url="http://test/api/v1/sessions")


async def add_meeting(new_session, **values):
    async with new_session() as db:
        meeting = MeetingSession(**{"title": "Weekly sync", "status": "completed"} | values)
        db.add(meeting)
        await db.commit()
        return meeting.id


async def stored_result(new_session, meeting_id):
    async with new_session() as db:
        meeting = await db.get(MeetingSession, meeting_id)
        return meeting.automation_status, meeting.automation_error


# --- What is sent ---

async def test_the_demo_sends_one_complete_event(n8n, quick_analysis):
    async with api_client() as client:
        meeting = (await client.post("/demo")).json()
        stored = (await client.get(f"/{meeting['id']}")).json()

    [request] = n8n.requests
    assert (request.method, str(request.url)) == ("POST", WEBHOOK)
    assert request.headers["X-MeetingMind-Secret"] == KEY
    assert json.loads(request.content) == {
        "event": "meeting.completed",
        "session_id": meeting["id"],
        "is_demo": True,
        "title": "Faculty Demo: Multimodal Meeting Intelligence Review",
        "created_at": meeting["created_at"] + "+00:00",
        "duration_seconds": 8.0,
        "ai_provider": meeting["ai_provider"],
        "summary": meeting["summary"],
        "decisions": [item["decision"] for item in meeting["decisions"]],
        "action_items": [
            {
                "task": "Prepare the benchmark evaluation report",
                "owner": "Priya Sharma",
                "deadline": "By Tomorrow",
            },
            {
                "task": "Finalize the PDF download and UI layout",
                "owner": "David Chen",
                "deadline": "By Thursday",
            },
        ],
    }
    assert meeting["automation_status"] == "pending"
    assert (stored["automation_status"], stored["automation_error"]) == ("sent", None)


async def test_an_upload_is_not_the_demo(n8n, quick_analysis):
    files = {"file": ("faculty_demo_meeting.mp4", b"video", "video/mp4")}
    async with api_client() as client:
        meeting = (await client.post("/analyze", files=files, data={"title": "Weekly"})).json()
        stored = (await client.get(f"/{meeting['id']}")).json()

    [request] = n8n.requests
    event = json.loads(request.content)
    assert event["session_id"] == meeting["id"]
    assert (event["title"], event["is_demo"]) == ("Weekly", False)
    changed = {key for key in stored if stored[key] != meeting[key]}
    assert changed == {"automation_status", "updated_at"}
    assert stored["automation_status"] == "sent"


async def test_transcript_and_file_paths_are_never_sent(n8n, new_session):
    private = {
        "transcript": "PRIVATE", "file_path": "C:/PRIVATE/source.mp4", "document_path": "PRIVATE",
        "pdf_path": "PRIVATE", "docx_path": "PRIVATE", "source_filename": "PRIVATE",
        "video_analysis": {"transcript_segments": ["PRIVATE"], "keyframes": [{"path": "PRIVATE"}]},
        "evidence": [{"quote": "PRIVATE"}], "timeline": [{"evidence": "PRIVATE"}],
        "speakers": [{"name": "PRIVATE"}], "document_analysis": {"pages": ["PRIVATE"]},
    }
    meeting_id = await add_meeting(
        new_session,
        **private,
        decisions=[{"decision": "Keep SQLite", "evidence": "PRIVATE"}, "Move to March"],
        action_items=[
            {"task": "Send it", "assignee": "Priya", "due_date": "Friday", "evidence": "PRIVATE"},
        ],
    )
    await automation_service.send_meeting_completed(meeting_id)

    body = n8n.requests[0].content.decode()
    assert "PRIVATE" not in body
    assert json.loads(body)["decisions"] == ["Keep SQLite", "Move to March"]
    assert json.loads(body)["action_items"] == [
        {"task": "Send it", "owner": "Priya", "deadline": "Friday"}
    ]


@pytest.mark.parametrize("answer", [
    200, 403, 503,
    httpx.ConnectError(KEY), httpx.ReadTimeout(KEY), httpx.LocalProtocolError(f"Illegal {KEY}"),
])
async def test_secret_and_content_are_never_logged(n8n, new_session, caplog, answer):
    meeting_id = await add_meeting(new_session, title="PRIVATE", summary="PRIVATE")
    n8n.answers = [answer] * 3
    caplog.set_level(logging.DEBUG)
    with capture_logs() as logs:
        await automation_service.send_meeting_completed(meeting_id)

    assert [entry["session_id"] for entry in logs] == [meeting_id]
    written = f"{logs} {caplog.text} {await stored_result(new_session, meeting_id)}"
    assert KEY not in written
    assert "PRIVATE" not in written


# --- When n8n is off or has a problem ---

async def test_nothing_is_sent_when_n8n_is_off(n8n, quick_analysis, monkeypatch):
    monkeypatch.setattr(settings, "n8n_webhook_url", "")
    async with api_client() as client:
        meeting = (await client.post("/demo")).json()
        again = await client.post(f"/{meeting['id']}/notify")
        stored = (await client.get(f"/{meeting['id']}")).json()

    assert n8n.requests == []
    assert (stored["automation_status"], stored["automation_error"]) == ("disabled", None)
    assert stored == meeting
    assert again.status_code == 409


async def test_the_analysis_is_answered_before_n8n_is_contacted(n8n, quick_analysis):
    requests_when_answered = []

    async def watched_app(scope, receive, send):
        async def watched_send(message):
            await send(message)
            if message["type"] == "http.response.body" and not message.get("more_body"):
                requests_when_answered.append(len(n8n.requests))

        await app(scope, receive, watched_send)

    n8n.answers = [httpx.ConnectError("")] * 3
    async with api_client(watched_app) as client:
        response = await client.post("/demo")
        stored = (await client.get(f"/{response.json()['id']}")).json()

    assert response.status_code == 200
    assert len(response.json()["action_items"]) == 2
    assert requests_when_answered[0] == 0
    assert len(n8n.requests) == 3
    assert stored["automation_status"] == "failed"


@pytest.mark.parametrize("answers, attempts, problem", [
    ([200], 1, None),
    ([204], 1, None),
    ([httpx.ConnectError(""), httpx.ConnectTimeout(""), 200], 3, None),
    ([500, 503, 200], 3, None),
    ([httpx.ConnectError("")] * 3, 3, "Could not connect"),
    ([500, 502, 503], 3, "HTTP 503"),
    ([httpx.ConnectError(""), 400], 2, "HTTP 400"),
    ([400], 1, "HTTP 400"),
    ([401], 1, "Check N8N_WEBHOOK_SECRET"),
    ([403], 1, "Check N8N_WEBHOOK_SECRET"),
    ([404], 1, "the workflow is published"),
    ([429], 1, "HTTP 429"),
    # Following a redirect would send the secret to another address
    ([307], 1, "HTTP 307"),
    # n8n may have received these, so another attempt could mean a second email
    ([httpx.ReadTimeout("")], 1, "may have received"),
    ([httpx.WriteTimeout("")], 1, "may have received"),
    ([httpx.ReadError("")], 1, "may have received"),
    ([httpx.RemoteProtocolError("")], 1, "may have received"),
    ([httpx.UnsupportedProtocol("")], 1, "not a valid http"),
    ([httpx.InvalidURL("")], 1, "not a valid http"),
    ([ValueError("")], 1, "ValueError"),
])
async def test_which_problems_are_tried_again(n8n, new_session, answers, attempts, problem):
    meeting_id = await add_meeting(new_session, automation_status="pending")
    n8n.answers = answers
    returned = await automation_service.send_meeting_completed(meeting_id)

    status, error = await stored_result(new_session, meeting_id)
    assert len(n8n.requests) == attempts
    assert returned == error
    if problem:
        assert status == "failed"
        assert problem in error
    else:
        assert (status, error) == ("sent", None)


async def test_waiting_time_and_timeout(n8n, new_session, monkeypatch):
    waits = []

    async def sleep(seconds):
        waits.append(seconds)

    fake_asyncio = SimpleNamespace(sleep=sleep, to_thread=asyncio.to_thread)
    monkeypatch.setattr(automation_service, "asyncio", fake_asyncio)
    monkeypatch.setattr(automation_service, "RETRY_DELAY_SECONDS", 1)
    monkeypatch.setattr(settings, "n8n_timeout_seconds", 3.5)
    n8n.answers = [500, 500, 500]
    await automation_service.send_meeting_completed(await add_meeting(new_session))

    assert waits == [0, 1, 2]
    assert set(n8n.requests[0].extensions["timeout"].values()) == {3.5}


async def test_a_slow_n8n_does_not_slow_down_the_api(n8n, quick_analysis):
    async with api_client() as client:
        meeting = (await client.post("/demo")).json()
        await client.post(f"/{meeting['id']}/notify")
    # No database connection is held while n8n answers
    assert n8n.connections == [0, 0]
    # Creating the HTTP client is slow, so it happens in a worker thread
    assert len(n8n.threads) == 2
    assert threading.get_ident() not in n8n.threads


async def test_a_deleted_meeting_is_not_sent(n8n):
    assert "deleted" in await automation_service.send_meeting_completed("unknown")
    assert n8n.requests == []


# --- Sending again ---

async def test_send_again(n8n, new_session):
    meeting_id = await add_meeting(new_session, automation_status="failed", automation_error="Old")
    n8n.answers = [403]
    async with api_client() as client:
        first = await client.post(f"/{meeting_id}/notify")
        stored = await stored_result(new_session, meeting_id)
        second = await client.post(f"/{meeting_id}/notify")

    assert first.status_code == second.status_code == 200
    error = "n8n answered with HTTP 403. Check N8N_WEBHOOK_SECRET."
    assert first.json() == {
        "session_id": meeting_id, "automation_status": "failed", "automation_error": error,
    }
    assert stored == ("failed", error)
    assert second.json()["automation_status"] == "sent"
    assert await stored_result(new_session, meeting_id) == ("sent", None)
    sent = [json.loads(request.content)["session_id"] for request in n8n.requests]
    assert sent == [meeting_id, meeting_id]


async def test_an_unknown_meeting_cannot_be_sent(n8n):
    async with api_client() as client:
        assert (await client.post("/unknown/notify")).status_code == 404
    assert n8n.requests == []


async def test_a_double_click_sends_one_event(n8n, new_session):
    meeting_id = await add_meeting(new_session, automation_status="failed", automation_error="Old")
    n8n.ready.clear()
    async with api_client() as client:
        clicks = [asyncio.create_task(client.post(f"/{meeting_id}/notify")) for _ in range(2)]
        # While n8n still thinks about one of them, the other must be refused
        done, waiting = await asyncio.wait(clicks, timeout=10, return_when=asyncio.FIRST_COMPLETED)
        assert await stored_result(new_session, meeting_id) == ("pending", None)
        n8n.ready.set()
        assert [click.result().status_code for click in done] == [409]
        assert [(await click).json()["automation_status"] for click in waiting] == ["sent"]
    assert len(n8n.requests) == 1


async def test_a_restart_ends_interrupted_sends(new_session):
    interrupted = await add_meeting(new_session, automation_status="pending")
    others = {
        status: await add_meeting(new_session, automation_status=status)
        for status in ("disabled", "sent", "failed")
    }
    async with app.router.lifespan_context(app):
        pass

    assert await stored_result(new_session, interrupted) == (
        "failed", "The server stopped while sending the event to n8n."
    )
    for status, meeting_id in others.items():
        assert await stored_result(new_session, meeting_id) == (status, None)


# --- Settings and older databases ---

def test_n8n_is_off_until_it_is_configured(monkeypatch):
    for name in ("N8N_WEBHOOK_URL", "N8N_WEBHOOK_SECRET", "N8N_TIMEOUT_SECONDS"):
        monkeypatch.delenv(name, raising=False)
    for env_file in (None, ENV_EXAMPLE):
        fresh = Settings(_env_file=env_file)
        assert (fresh.n8n_webhook_url, fresh.n8n_webhook_secret) == ("", "")
        assert fresh.n8n_timeout_seconds == 10

    monkeypatch.setenv("N8N_TIMEOUT_SECONDS", "0")
    with pytest.raises(ValidationError, match="n8n_timeout_seconds"):
        Settings(_env_file=None)


async def test_the_dashboard_can_see_whether_n8n_is_on(n8n, monkeypatch):
    health = "http://test/api/v1/health"
    async with api_client() as client:
        assert (await client.get(health)).json()["automation_enabled"] is True
        monkeypatch.setattr(settings, "n8n_webhook_url", "")
        assert (await client.get(health)).json()["automation_enabled"] is False


@pytest.mark.parametrize("older", [
    [],  # a database from the version before n8n
    ["questions_answers", "timeline", "document_analysis", "evidence", "docx_path"],
])
async def test_an_older_database_gets_the_missing_columns(new_session, older):
    meeting_id = await add_meeting(new_session, transcript="Hello team.")
    async with new_session() as db:
        for name in [*older, "automation_status", "automation_error"]:
            await db.execute(text(f"ALTER TABLE meeting_sessions DROP COLUMN {name}"))
        await db.commit()

    await database.init_db()
    await database.init_db()  # the next start has nothing to add

    def column_names(sync):
        table = inspect(sync.connection()).get_columns("meeting_sessions")
        return {column["name"] for column in table}

    async with new_session() as db:
        columns = await db.run_sync(column_names)
        # An earlier version does not know the new columns and must still be able to save
        await db.execute(text(
            "INSERT INTO meeting_sessions (id, title, status, created_at, updated_at)"
            " VALUES ('old', 'Old', 'completed', '2026-01-01 10:00:00', '2026-01-01 10:00:00')"
        ))
        await db.commit()
        meeting = await db.get(MeetingSession, meeting_id)
    assert columns == set(MeetingSession.__table__.columns.keys())
    assert meeting.transcript == "Hello team."
    assert await stored_result(new_session, meeting_id) == ("disabled", None)
    assert await stored_result(new_session, "old") == ("disabled", None)


async def test_dates_are_utc_without_a_time_zone(new_session):
    """The PostgreSQL driver refuses dates with a time zone for these columns."""
    new = MeetingSession(title="New")
    changed = MeetingSession(title="Old", updated_at=datetime(2026, 1, 1))
    async with new_session() as db:
        db.add_all([new, changed])
        await db.commit()
        changed.title = "Changed"
        await db.commit()
    now = datetime.now(UTC).replace(tzinfo=None)
    for date in (new.created_at, new.updated_at, changed.updated_at):
        assert timedelta(0) <= now - date < timedelta(minutes=1)


def test_statements_for_postgresql(monkeypatch):
    before = [{"name": column.name} for column in MeetingSession.__table__.columns
              if not column.name.startswith("automation")]
    monkeypatch.setattr(
        database, "inspect", lambda conn: SimpleNamespace(get_columns=lambda table: before)
    )
    statements = []
    database._add_missing_columns(SimpleNamespace(
        dialect=postgresql.dialect(), execute=lambda statement: statements.append(str(statement)),
    ))
    add = "ALTER TABLE meeting_sessions ADD COLUMN IF NOT EXISTS"
    assert statements == [
        f"{add} automation_status VARCHAR(20) NOT NULL DEFAULT 'disabled'",
        f"{add} automation_error TEXT",
    ]
