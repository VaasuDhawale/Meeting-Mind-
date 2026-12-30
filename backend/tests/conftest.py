"""
Pytest configuration and fixtures.
Ensures tables are initialized before running tests.
"""

import pytest
from app.config import settings
from app.db.session import init_db


import asyncio

@pytest.fixture(autouse=True, scope="session")
def setup_database():
    """Ensure database tables exist for test suite."""
    asyncio.run(init_db())


@pytest.fixture(autouse=True)
def no_cloud_keys(monkeypatch):
    """Never send test data to a real provider, even if this machine has API keys configured."""
    for name in ("openai_api_key", "assemblyai_api_key", "google_ai_api_key"):
        monkeypatch.setattr(settings, name, "")


@pytest.fixture(autouse=True)
def no_n8n(monkeypatch):
    """Never send a test meeting to a real n8n, even if this machine has one configured."""
    monkeypatch.setattr(settings, "n8n_webhook_url", "")
