import shutil
import wave
import pytest
from app.services.media_probe import probe_duration_seconds

@pytest.mark.skipif(not shutil.which("ffprobe"),  reason="ffprobe is not installed")
def test_probe_real_wav_duration(tmp_path):
    path = tmp_path / "sample.wav"
    with wave.open(str(path), "wb") as audio:
        audio.setnchannels(1)
        audio.setsampwidth(2)
        audio.setframerate(8000)
        audio.writeframes(b"\0\0" * 16000)
    assert probe_duration_seconds(path) == pytest.approx(2.0)

@pytest.mark.skipif(not shutil.which("ffprobe"), reason="ffprobe missing")
def test_probe_rejects_invalid_media(tmp_path):
    path = tmp_path / "broken.wav"
    path.write_bytes(b"not a wave")
    with pytest.raises(ValueError):
        probe_duration_seconds(path)

@pytest.mark.asyncio
@pytest.mark.skipif(not shutil.which("ffprobe"), reason="ffprobe missing")
async def test_api_rejects_invalid_audio(tmp_path, monkeypatch):
    from httpx import ASGITransport, AsyncClient
    from app.main import app
    from app.api.v1 import sessions
    monkeypatch.setattr(sessions.settings, "upload_dir", str(tmp_path))
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.post("/api/v1/sessions/analyze", files={"file": ("broken.wav", b"not a wave", "audio/wav")})
    assert response.status_code == 422
    assert "duration" in response.json()["detail"]
