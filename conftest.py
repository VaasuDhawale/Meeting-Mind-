"""
Root pytest configuration.
Enables pytest-asyncio plugin globally.
"""

import pytest

# Load pytest-asyncio plugin for async fixtures
pytest_plugins = ["pytest_asyncio"]
