import pytest
from httpx import ASGITransport, AsyncClient
from app.main import app
from app.api.v1 import sessions

@pytest.mark.asyncio
@pytest.mark.parametrize("filename,mime", [("test.wav", "audio/wav"), ("test.mp4", "video/mp4")])
async def test_over_limit_rejected_and_cleaned(tmp_path, monkeypatch, filename, mime):
	monkeypatch.setattr(sessions.settings, "upload_dir", str(tmp_path))
	monkeypatch.setattr(sessions.settings, "max_media_duration_seconds", 7200)
	monkeypatch.setattr(sessions, "probe_duration_seconds", lambda _: 7200.1)
	async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
		response = await client.post("/api/v1/sessions/analyze", files={"file": (filename, b"data", mime)})
	assert response.status_code == 422
	assert "duration exceeds" in response.json()["detail"]
	assert not list(tmp_path.iterdir())

@pytest.mark.asyncio
@pytest.mark.parametrize("filename,mime", [("test.wav", "audio/wav"), ("test.mp4", "video/mp4")])
@pytest.mark.parametrize("duration", [7199.9, 7200.0])
async def test_at_or_below_limit_reaches_processing(tmp_path, monkeypatch, filename, mime, duration):
    monkeypatch.setattr(sessions.settings, "upload_dir", str(tmp_path))
    monkeypatch.setattr(sessions.settings, "max_media_duration_seconds", 7200)
    monkeypatch.setattr(sessions, "probe_duration_seconds", lambda _: duration)
    def stop_video(*args):
        raise RuntimeError("processing reached")
    async def stop_audio(*args, **kwargs):
        raise RuntimeError("processing reached")
    monkeypatch.setattr(sessions, "analyze_video_opencv", stop_video)
    monkeypatch.setattr(sessions, "transcribe_audio", stop_audio)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        with pytest.raises(RuntimeError, match="processing reached"):
            await client.post("/api/v1/sessions/analyze", files={"file": (filename, b"data", mime)})
