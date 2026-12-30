"""
Database session management.

Provides async SQLAlchemy engine and session factory.
"""

from collections.abc import AsyncGenerator

from sqlalchemy import Connection, inspect, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.config import settings

# Create async engine
connect_args = {}
if settings.database_url.startswith("sqlite"):
    connect_args["check_same_thread"] = False

engine = create_async_engine(
    settings.database_url,
    echo=False,
    connect_args=connect_args,
    pool_pre_ping=True,
)

# Session factory
async_session_factory = async_sessionmaker(
    engine,
    class_=AsyncSession,
    expire_on_commit=False,
)


# Columns that a database created by an earlier version does not have yet
ADDED_COLUMNS = {
    "questions_answers": "JSON DEFAULT '[]'",
    "timeline": "JSON DEFAULT '[]'",
    "document_analysis": "JSON DEFAULT '{}'",
    "evidence": "JSON DEFAULT '[]'",
    "docx_path": "VARCHAR(500)",
    "automation_status": "VARCHAR(20) NOT NULL DEFAULT 'disabled'",
    "automation_error": "TEXT",
}


def _add_missing_columns(conn: Connection) -> None:
    existing = {column["name"] for column in inspect(conn).get_columns("meeting_sessions")}
    # Two PostgreSQL workers can start at the same moment. SQLite does not have this clause.
    guard = "IF NOT EXISTS " if conn.dialect.name == "postgresql" else ""
    for name, definition in ADDED_COLUMNS.items():
        if name not in existing:
            conn.execute(
                text(f"ALTER TABLE meeting_sessions ADD COLUMN {guard}{name} {definition}")
            )


async def init_db() -> None:
    """Initialize database tables and run non-destructive schema migrations."""
    from app.db.base import Base
    import app.db.models  # noqa: F401

    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
        await conn.run_sync(_add_missing_columns)


async def get_db() -> AsyncGenerator[AsyncSession, None]:
    """FastAPI dependency that provides a database session."""
    async with async_session_factory() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise
        finally:
            await session.close()
