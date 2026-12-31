"""
Pytest configuration and fixtures.
Gives the tests a temporary database and folder, so that they never touch real meetings.
"""

import asyncio
import tempfile
from pathlib import Path

import pytest

from app.config import settings

# This must come before the import of app.db.session, which opens the database in the settings.
# Python deletes the folder when the test run ends.
test_folder = tempfile.TemporaryDirectory(prefix="meetingmind-tests-", ignore_cleanup_errors=True)
storage = Path(test_folder.name, "storage")
settings.database_url = f"sqlite+aiosqlite:///{Path(test_folder.name, 'test.db').as_posix()}"
settings.storage_dir = str(storage)
settings.upload_dir = str(storage / "uploads")
settings.keyframes_dir = str(storage / "keyframes")
settings.reports_dir = str(storage / "reports")

from app.db.session import engine, init_db  # noqa: E402


@pytest.fixture(autouse=True, scope="session")
def setup_database():
    """Ensure database tables exist for test suite."""
    asyncio.run(init_db())
    yield
    asyncio.run(engine.dispose())  # Windows cannot delete the database while it is open


@pytest.fixture(autouse=True)
def no_cloud_keys(monkeypatch):
    """Never send test data to a real provider, even if this machine has API keys configured."""
    for name in ("openai_api_key", "assemblyai_api_key", "google_ai_api_key"):
        monkeypatch.setattr(settings, name, "")


@pytest.fixture(autouse=True)
def no_n8n(monkeypatch):
    """Never send a test meeting to a real n8n, even if this machine has one configured."""
    monkeypatch.setattr(settings, "n8n_webhook_url", "")
