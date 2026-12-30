"""List settings accept comma-separated or JSON values, so .env.example can be used as is."""

from pathlib import Path

import pytest
from pydantic import ValidationError

from app.config import Settings

ENV_EXAMPLE = Path(__file__).resolve().parents[2] / ".env.example"
EXTENSION_SETTINGS = [
    "ALLOWED_VIDEO_EXTENSIONS",
    "ALLOWED_AUDIO_EXTENSIONS",
    "ALLOWED_DOCUMENT_EXTENSIONS",
]
LIST_SETTINGS = [*EXTENSION_SETTINGS, "BACKEND_CORS_ORIGINS"]


@pytest.fixture(autouse=True)
def ignore_machine_settings(monkeypatch):
    for name in LIST_SETTINGS:
        monkeypatch.delenv(name, raising=False)


def test_env_example_loads_with_the_default_formats():
    example = Settings(_env_file=ENV_EXAMPLE)
    defaults = Settings(_env_file=None)
    for name in EXTENSION_SETTINGS:
        assert set(getattr(example, name.lower())) == set(getattr(defaults, name.lower()))


@pytest.mark.parametrize("name", LIST_SETTINGS)
@pytest.mark.parametrize("value", [".a,.b", " .a , .b, ", '[".a", ".b"]'])
def test_comma_separated_and_json_values(monkeypatch, name, value):
    monkeypatch.setenv(name, value)
    assert getattr(Settings(_env_file=None), name.lower()) == [".a", ".b"]


def test_malformed_json_is_reported(monkeypatch):
    monkeypatch.setenv("ALLOWED_VIDEO_EXTENSIONS", '[".mp4",')
    with pytest.raises(ValidationError, match="allowed_video_extensions"):
        Settings(_env_file=None)
