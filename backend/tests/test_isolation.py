"""The tests must never touch the real meetings on this computer."""

from pathlib import Path

from app.config import BASE_DIR, settings
from app.db.session import engine


def test_the_tests_use_a_temporary_database_and_folder():
    folders = [
        settings.storage_dir, settings.upload_dir, settings.keyframes_dir, settings.reports_dir,
    ]
    for path in [engine.url.database, *folders]:
        assert not Path(path).is_relative_to(BASE_DIR), path
