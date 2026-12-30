"""Only the extracted video frames are public under /static, never recordings or reports."""

from pathlib import Path

import cv2
import numpy as np
import pytest
from httpx import ASGITransport, AsyncClient

from app.config import settings
from app.main import create_app
from app.services.media_service import analyze_video_opencv


@pytest.fixture
async def client(tmp_path, monkeypatch):
    """An app with a new, empty storage folder."""
    monkeypatch.setattr(settings, "storage_dir", str(tmp_path))
    monkeypatch.setattr(settings, "keyframes_dir", str(tmp_path / "keyframes"))
    transport = ASGITransport(app=create_app())
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        yield client


async def test_the_frames_of_a_video_are_served(client, tmp_path):
    video = tmp_path / "meeting.mp4"
    writer = cv2.VideoWriter(str(video), cv2.VideoWriter_fourcc(*"mp4v"), 5, (64, 48))
    for _ in range(5):
        writer.write(np.zeros((48, 64, 3), np.uint8))
    writer.release()

    [frame] = analyze_video_opencv(str(video), "meeting-id")["keyframes"]
    response = await client.get(frame["url"])
    assert response.status_code == 200
    assert response.headers["content-type"] == "image/jpeg"
    assert response.content == Path(frame["path"]).read_bytes()


@pytest.mark.parametrize("private", [
    "uploads/meeting-id/source.mp4",
    "uploads/meeting-id/extracted_audio.wav",
    "uploads/meeting-id/document.pdf",
    "reports/report_meeting-id.pdf",
])
@pytest.mark.parametrize("prefix", [
    "/static/",
    "/static/keyframes/",
    "/static/keyframes/%2e%2e/",
    "/static/keyframes/..%2f",
    "/static/keyframes/..%5c",
])
async def test_recordings_and_reports_are_private(client, tmp_path, private, prefix):
    file = tmp_path / private
    file.parent.mkdir(parents=True)
    file.write_bytes(b"private")
    response = await client.get(prefix + private)
    assert response.status_code == 404
