"""Which cloud provider runs, with whose key, and how that key travels."""

import json

import httpx
import pytest

from app.config import settings
from app.services import nlp_ai_service, transcription_service
from app.services.provider_keys import select_api_key

AUTO_VALUES = ["auto", "AUTO", "", None]
RealAsyncClient = httpx.AsyncClient


@pytest.fixture
def server_keys(monkeypatch):
    monkeypatch.setattr(settings, "openai_api_key", "server-openai")
    monkeypatch.setattr(settings, "assemblyai_api_key", "server-assemblyai")
    monkeypatch.setattr(settings, "google_ai_api_key", "server-google")


def mock_http(monkeypatch, handler):
    """Answer every httpx.AsyncClient request with `handler` instead of the network."""
    monkeypatch.setattr(
        httpx, "AsyncClient",
        lambda **options: RealAsyncClient(transport=httpx.MockTransport(handler), **options),
    )


@pytest.fixture
def transcription_calls(monkeypatch):
    """Record cloud transcription attempts. Each fails, so the next option is tried."""
    calls = []

    def openai(audio_path, api_key):
        calls.append(("openai", api_key))
        raise RuntimeError("provider unavailable")

    def assemblyai(request):
        calls.append(("assemblyai", request.headers["authorization"]))
        return httpx.Response(503)

    monkeypatch.setattr(transcription_service, "_transcribe_with_openai", openai)
    monkeypatch.setattr(transcription_service, "_transcribe_locally", lambda path: {"provider": "local"})
    mock_http(monkeypatch, assemblyai)
    return calls


@pytest.fixture
def analysis_calls(monkeypatch):
    """Record cloud analysis attempts. Each fails, so the next option is tried."""
    calls = []

    def failing(provider):
        async def pipeline(text, metadata, api_key, segments=None):
            calls.append((provider, api_key))
            raise RuntimeError("provider unavailable")
        return pipeline

    monkeypatch.setattr(nlp_ai_service, "run_openai_pipeline", failing("openai"))
    monkeypatch.setattr(nlp_ai_service, "run_gemini_pipeline", failing("gemini"))
    return calls


async def transcribe(tmp_path, provider, user_key):
    audio = tmp_path / "audio.wav"
    audio.write_bytes(b"audio")
    return await transcription_service.transcribe_audio(str(audio), user_key, provider)


async def analyze(provider, user_key):
    return await nlp_ai_service.analyze_meeting_intelligence(
        transcript_text="Priya will send the report by Friday.",
        document_text="",
        video_metadata={"duration_seconds": 5.0},
        custom_api_key=user_key,
        preferred_provider=provider,
    )


@pytest.mark.parametrize("requested, user_key, server_key, expected", [
    ("auto", None, "server", "server"),
    ("auto", "user", "server", "server"),
    ("auto", "user", "", None),
    (None, "user", "", None),
    ("openai", "user", "server", "user"),
    ("openai", "", "server", "server"),
    ("openai", None, "", None),
    ("gemini", "user", "server", None),
    ("local_ml", "user", "server", None),
])
def test_key_selection_rule(requested, user_key, server_key, expected):
    assert select_api_key("openai", requested, user_key, server_key) == expected


@pytest.mark.asyncio
@pytest.mark.parametrize("provider", AUTO_VALUES)
async def test_auto_uses_only_server_keys(server_keys, transcription_calls, analysis_calls, tmp_path, provider):
    assert (await transcribe(tmp_path, provider, "user-key"))["provider"] == "local"
    assert "Local" in (await analyze(provider, "user-key"))["ai_provider"]
    assert transcription_calls == [("openai", "server-openai"), ("assemblyai", "server-assemblyai")]
    assert analysis_calls == [("openai", "server-openai"), ("gemini", "server-google")]


@pytest.mark.asyncio
@pytest.mark.parametrize("provider", AUTO_VALUES)
async def test_auto_without_server_keys_stays_local(transcription_calls, analysis_calls, tmp_path, provider):
    await transcribe(tmp_path, provider, "user-key")
    await analyze(provider, "user-key")
    assert transcription_calls == []
    assert analysis_calls == []


@pytest.mark.asyncio
async def test_local_mode_never_calls_the_cloud(server_keys, transcription_calls, analysis_calls, tmp_path):
    await transcribe(tmp_path, "local_ml", "user-key")
    await analyze("local_ml", "user-key")
    assert transcription_calls == []
    assert analysis_calls == []


@pytest.mark.asyncio
async def test_user_key_goes_only_to_the_named_provider(server_keys, transcription_calls, analysis_calls, tmp_path):
    await transcribe(tmp_path, "openai", "user-key")
    await analyze("gemini", "user-key")
    assert transcription_calls == [("openai", "user-key")]
    assert analysis_calls == [("gemini", "user-key")]


@pytest.mark.asyncio
async def test_gemini_key_travels_in_a_header(monkeypatch, server_keys):
    requests = []
    answer = {
        "session_type": "business_meeting",
        "summary": "Short sync.",
        "action_items": [{"task": "Send the report", "owner": "Priya Sharma", "deadline": "Friday"}],
    }

    def gemini(request):
        requests.append(request)
        return httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": json.dumps(answer)}]}}]})

    mock_http(monkeypatch, gemini)
    result = await analyze("gemini", None)

    [request] = requests
    assert request.headers["x-goog-api-key"] == "server-google"
    assert "server-google" not in str(request.url)
    assert "key=" not in str(request.url)
    assert result["action_items"][0]["assignee"] == "Priya Sharma"
    assert result["action_items"][0]["due_date"] == "Friday"
