"""Requests to OpenAI and Gemini follow the rules of the models in use."""

import io
import json
import sys
import time
from types import SimpleNamespace

import httpx
import numpy as np
import pytest
from scipy.io import wavfile

from app.services import nlp_ai_service, transcription_service

RATE = transcription_service.SAMPLE_RATE
REPORT = {"summary": "Short sync.", "action_items": [{"task": "Send it", "owner": "Priya"}]}


def use_openai(monkeypatch, transcribe=None, complete=None):
    """Replace the OpenAI package, which is an optional install."""
    client = SimpleNamespace(
        audio=SimpleNamespace(transcriptions=SimpleNamespace(create=transcribe)),
        chat=SimpleNamespace(completions=SimpleNamespace(create=complete)),
    )
    monkeypatch.setitem(sys.modules, "openai", SimpleNamespace(OpenAI=lambda api_key: client))


def use_speech(monkeypatch, *parts):
    """Pretend that speech was found at these times, given in seconds."""
    found = [{"start": int(start * RATE), "end": int(end * RATE)} for start, end in parts]
    monkeypatch.setattr("faster_whisper.vad.get_speech_timestamps", lambda audio, **options: found)


@pytest.fixture
def recording(tmp_path):
    """Twenty seconds of noise, so every cut can be compared with the original samples."""
    samples = np.random.default_rng(1).integers(-32768, 32767, 20 * RATE, dtype=np.int16)
    path = tmp_path / "meeting.wav"
    wavfile.write(path, RATE, samples)
    return str(path), samples


def test_openai_transcript_keeps_its_timestamps(monkeypatch, recording):
    path, samples = recording
    requests = []

    def transcribe(**request):
        requests.append(request)
        rate, sent = wavfile.read(io.BytesIO(request["file"][1]))
        assert rate == RATE
        first = len(sent) > 5 * RATE
        time.sleep(0.1 if first else 0)  # the first piece is answered last
        start = 0.5 if first else 16
        assert np.array_equal(sent, samples[int(start * RATE):][:len(sent)])
        return SimpleNamespace(
            text=" Hello team. " if first else "Goodbye.",
            languages=[SimpleNamespace(code="hi")],
        )

    use_openai(monkeypatch, transcribe=transcribe)
    use_speech(monkeypatch, (0.5, 4), (4.6, 9), (9.7, 14), (16, 19))
    result = transcription_service._transcribe_with_openai(path, "key")

    # This model refuses response formats with timestamps.
    assert all(set(request) == {"model", "file"} for request in requests)
    assert result["segments"] == [
        {"start": 0.5, "end": 14.0, "timestamp": "00:00", "text": "Hello team."},
        {"start": 16.0, "end": 19.0, "timestamp": "00:16", "text": "Goodbye."},
    ]
    assert result["text"] == "Hello team. Goodbye."
    assert result["language"] == "hi"


def test_an_openai_error_stops_the_waiting_pieces(monkeypatch, recording):
    requests = []

    def transcribe(**request):
        requests.append(request)
        time.sleep(0.05)
        raise RuntimeError("wrong key")

    use_openai(monkeypatch, transcribe=transcribe)
    monkeypatch.setattr(
        transcription_service, "_find_speech", lambda audio: [{"start": 0, "end": RATE}] * 200
    )
    with pytest.raises(RuntimeError, match="wrong key"):
        transcription_service._transcribe_with_openai(recording[0], "key")
    assert len(requests) < 50


def test_silence_is_not_sent_to_openai(monkeypatch, tmp_path):
    # No use_speech here, so this also runs the real speech detection.
    path = tmp_path / "silence.wav"
    wavfile.write(path, RATE, np.zeros(3 * RATE, dtype=np.int16))
    use_openai(monkeypatch, transcribe=lambda **request: pytest.fail("silence was sent"))
    assert transcription_service._transcribe_with_openai(str(path), "key") is None


@pytest.mark.asyncio
async def test_openai_analysis_sends_no_sampling_settings(monkeypatch):
    requests = []

    def complete(**request):
        requests.append(request)
        message = SimpleNamespace(content=json.dumps(REPORT))
        return SimpleNamespace(choices=[SimpleNamespace(message=message)])

    use_openai(monkeypatch, complete=complete)
    result = await nlp_ai_service.run_openai_pipeline("Priya will send it.", {}, "key")

    # Reasoning models refuse temperature and top_p.
    [request] = requests
    assert set(request) == {"model", "messages", "response_format"}
    assert result["action_items"] == REPORT["action_items"]


@pytest.mark.asyncio
async def test_gemini_answer_can_have_several_parts(monkeypatch):
    requests = []
    text = json.dumps(REPORT)
    parts = [
        {"text": "First I read the transcript.", "thought": True},
        {"text": text[:20]},
        {"text": text[20:]},
        {"text": "", "thoughtSignature": "c2lnbmF0dXJl"},
    ]

    def gemini(request):
        requests.append(json.loads(request.content))
        return httpx.Response(200, json={"candidates": [{"content": {"parts": parts}}]})

    client = httpx.AsyncClient
    monkeypatch.setattr(
        httpx, "AsyncClient",
        lambda **options: client(transport=httpx.MockTransport(gemini), **options),
    )
    result = await nlp_ai_service.run_gemini_pipeline("Priya will send it.", {}, "key")

    assert requests[0]["generationConfig"] == {"responseMimeType": "application/json"}
    assert result["action_items"] == REPORT["action_items"]
