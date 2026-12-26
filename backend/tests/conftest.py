"""
Pytest configuration and fixtures.
Ensures tables are initialized before running tests.
"""

import pytest
from app.db.session import init_db


import asyncio

@pytest.fixture(autouse=True, scope="session")
def setup_database():
    """Ensure database tables exist for test suite."""
    asyncio.run(init_db())
