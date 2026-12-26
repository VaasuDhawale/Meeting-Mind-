import pytest
from httpx import ASGITransport, AsyncClient
from app.main import app
from app.config import settings

@pytest.mark.asyncio
async def test_limits_reflect_configuration(monkeypatch):
    monkeypatch.setattr(settings, "max_video_size_mb", 1234)
    monkeypatch.setattr(settings, "max_document_size_mb", 17)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.get("/api/v1/upload-limits")
    assert response.status_code == 200
    assert response.json() == {"media_mb": 1234, "document_mb": 17, "duration_seconds": settings.max_media_duration_seconds}
