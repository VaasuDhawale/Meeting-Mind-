"""What the cloud services receive, and how their answers are read."""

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


def use_http(monkeypatch, handler):
    """Answer every httpx.AsyncClient request with `handler` instead of the network."""
    client = httpx.AsyncClient
    monkeypatch.setattr(
        httpx, "AsyncClient",
        lambda **options: client(transport=httpx.MockTransport(handler), **options),
    )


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

    use_http(monkeypatch, gemini)
    result = await nlp_ai_service.run_gemini_pipeline("Priya will send it.", {}, "key")

    assert requests[0]["generationConfig"] == {"responseMimeType": "application/json"}
    assert result["action_items"] == REPORT["action_items"]


@pytest.fixture
def prompts(monkeypatch):
    """Answer both models with the same report and record the text they receive."""
    sent = []

    def openai(**request):
        sent.append(request["messages"][-1]["content"])
        message = SimpleNamespace(content=json.dumps(REPORT))
        return SimpleNamespace(choices=[SimpleNamespace(message=message)])

    def gemini(request):
        sent.append(json.loads(request.content)["contents"][0]["parts"][0]["text"])
        content = {"parts": [{"text": json.dumps(REPORT)}]}
        return httpx.Response(200, json={"candidates": [{"content": content}]})

    use_openai(monkeypatch, complete=openai)
    use_http(monkeypatch, gemini)
    return sent


async def analyze(provider, segments, document="", transcript=None):
    return await nlp_ai_service.analyze_meeting_intelligence(
        transcript_text=transcript or " ".join(segment["text"] for segment in segments),
        document_text=document,
        video_metadata={"duration_seconds": 7200},
        custom_api_key="key",
        preferred_provider=provider,
        transcript_segments=segments,
    )


TWO_HOURS = [
    {
        "start": minute * 60.0,
        "end": minute * 60 + 59.0,
        "timestamp": f"{minute:02d}:00" if minute < 60 else f"01:{minute - 60:02d}:00",
        "text": f"This is minute {minute}. " + "We talk about the next release. " * 28,
    }
    for minute in range(120)
]


@pytest.mark.asyncio
@pytest.mark.parametrize("provider", ["openai", "gemini"])
async def test_cloud_models_get_the_whole_meeting_with_its_times(prompts, provider):
    result = await analyze(provider, TWO_HOURS, document="AGENDA: review the budget")

    assert "Local" not in result["ai_provider"]
    [prompt] = prompts
    for segment in TWO_HOURS:
        assert f"\n{segment['timestamp']} {segment['text']}" in prompt
    # Google recommends giving the instructions after a long text.
    assert prompt.index("AGENDA: review the budget") < prompt.index("Return pure JSON only")


@pytest.mark.asyncio
@pytest.mark.parametrize("provider", ["openai", "gemini"])
async def test_only_a_huge_document_is_cut(prompts, provider):
    await analyze(provider, TWO_HOURS, document="All about budgets. " * 100_000)

    [prompt] = prompts
    assert f"\n01:59:00 {TWO_HOURS[-1]['text']}" in prompt
    assert "All about budgets." in prompt
    assert len(prompt) < 410_000


@pytest.mark.asyncio
@pytest.mark.parametrize("provider", ["openai", "gemini"])
async def test_a_transcript_without_times_is_still_sent(prompts, provider):
    await analyze(provider, [], transcript="Priya will send it.")
    assert "Priya will send it." in prompts[0]


@pytest.mark.parametrize("answer, expected", [
    ("00:42", "00:42"),
    ("01:15:30", "01:15:30"),
    ("75:30", "01:15:30"),
    ("105:30", "01:45:30"),
    ("5:07", "05:07"),
])
def test_times_above_one_hour_stay_correct(answer, expected):
    report = {
        "key_discussion_points": [{"point": "Budget", "timestamp": answer}],
        "decisions": [{"decision": "Keep it", "timestamp": answer}],
        "open_questions": [{"question": "Who pays?", "timestamp": answer}],
        "risks_blockers": [{"risk": "Delay", "timestamp": answer}],
        "important_moments": [{"start_timestamp": answer, "end_timestamp": answer}],
    }
    result = nlp_ai_service.sanitize_llm_intelligence_result(report, "business_meeting")

    assert result["key_discussion_points"][0]["timestamp"] == expected
    assert result["decisions"][0]["timestamp"] == expected
    assert result["open_questions"][0]["timestamp"] == expected
    assert result["risks_blockers"][0]["timestamp"] == expected
    assert result["important_moments"][0]["start_timestamp"] == expected
    assert result["important_moments"][0]["end_timestamp"] == expected


@pytest.mark.asyncio
async def test_assemblyai_can_take_minutes_for_a_long_recording(monkeypatch, recording):
    waited = []
    words = [{"text": "Hello team.", "start": 0, "end": 900}]

    async def sleep(seconds):
        waited.append(seconds)

    def assemblyai(request):
        if request.url.path == "/v2/upload":
            return httpx.Response(200, json={"upload_url": "https://example.com/audio"})
        if request.method == "POST":
            return httpx.Response(200, json={"id": "1"})
        if sum(waited) < 180:  # AssemblyAI names 133 seconds for a file of over three hours.
            return httpx.Response(200, json={"status": "processing"})
        done = {"status": "completed", "text": "Hello team.", "words": words}
        return httpx.Response(200, json=done)

    use_http(monkeypatch, assemblyai)
    monkeypatch.setattr(transcription_service.asyncio, "sleep", sleep)
    monkeypatch.setattr(
        transcription_service, "_transcribe_locally", lambda path: pytest.fail("gave up too early")
    )
    result = await transcription_service.transcribe_audio(recording[0], "key", "assemblyai")

    assert result["provider"] == "AssemblyAI"
    assert result["text"] == "Hello team."
