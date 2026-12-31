"""The n8n form and .env.example must promise what the backend really does."""

import json
import re
from pathlib import Path

from app.config import Settings
from app.services.nlp_ai_service import detect_session_type, run_local_ml_pipeline

ROOT = Path(__file__).resolve().parents[2]


def form_text():
    path = ROOT / "automation" / "n8n" / "workflows" / "submit-recording.json"
    nodes = json.loads(path.read_text(encoding="utf-8"))["nodes"]
    [form] = [node for node in nodes if node["type"].endswith("formTrigger")]
    return form["parameters"]["formDescription"]


def test_upload_limits_are_the_same_everywhere(monkeypatch):
    for name in ("MAX_VIDEO_SIZE_MB", "MAX_DOCUMENT_SIZE_MB", "MAX_MEDIA_DURATION_SECONDS"):
        monkeypatch.delenv(name, raising=False)
    backend = Settings(_env_file=None)
    example = Settings(_env_file=ROOT / ".env.example")
    n8n = (ROOT / "docker-compose.n8n.yml").read_text(encoding="utf-8")

    assert example.max_video_size_mb == backend.max_video_size_mb
    assert example.max_document_size_mb == backend.max_document_size_mb
    assert f'N8N_FORMDATA_FILE_SIZE_MAX: "{backend.max_video_size_mb}"' in n8n
    hours = backend.max_media_duration_seconds // 3600
    assert f"Up to {backend.max_video_size_mb} MB and {hours} hours" in form_text()


def test_the_examples_in_the_form_work():
    [spoken] = re.findall(r'"(\w+ will [^"]+)"', form_text())
    [attendees] = re.findall(r'"(Attendees: [^"]+)"', form_text())
    [title] = re.findall(r'title like "([^"]+)"', form_text())
    assert detect_session_type(title, "Hello everyone.", {}) == "business_meeting"
    owners = {}
    for agenda in ("", attendees):
        result = run_local_ml_pipeline(
            f"{spoken}.\n\n{agenda}", {"duration_seconds": 60.0},
            document_structure={"full_text": agenda}, session_title="Recording 12",
        )
        owners[agenda] = [item["owner"] for item in result["action_items"]]
    # The form says that an agenda is not needed, but adds the full name
    assert owners == {"": ["Priya"], attendees: ["Priya Sharma"]}
