import os

from sqlalchemy import text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)


class DatabaseConfigurationError(RuntimeError):
    def __str__(self) -> str:
        return "DATABASE_URL must be configured"


def get_database_url() -> str:
    database_url = os.environ.get("DATABASE_URL")
    if not database_url:
        raise DatabaseConfigurationError
    return database_url


_engine: AsyncEngine | None = None
_session_factory: async_sessionmaker[AsyncSession] | None = None


def get_engine() -> AsyncEngine:
    global _engine  # noqa: PLW0603
    if _engine is None:
        _engine = create_async_engine(get_database_url(), echo=False, pool_pre_ping=True)
    return _engine


def get_session_factory() -> async_sessionmaker[AsyncSession]:
    global _session_factory  # noqa: PLW0603
    if _session_factory is None:
        _session_factory = async_sessionmaker(get_engine(), expire_on_commit=False)
    return _session_factory


def reset_db() -> None:
    global _engine, _session_factory  # noqa: PLW0603
    if _engine is not None:
        _engine.sync_engine.dispose()
    _engine = None
    _session_factory = None


async def get_session() -> AsyncSession:
    factory = get_session_factory()
    async with factory() as session:
        yield session


SCHEMA_SQL = [
    """
CREATE TABLE IF NOT EXISTS mcp_audit_log (
    id SERIAL PRIMARY KEY,
    tool_name TEXT NOT NULL,
    caller_agent TEXT NOT NULL,
    sanitized_args JSONB NOT NULL,
    timestamp DOUBLE PRECISION NOT NULL,
    hmac_signature TEXT NOT NULL,
    success BOOLEAN NOT NULL DEFAULT true,
    error TEXT
)
""",
    """
CREATE TABLE IF NOT EXISTS remediation_requests (
    id TEXT PRIMARY KEY,
    incident_id TEXT NOT NULL,
    command TEXT NOT NULL,
    args JSONB NOT NULL DEFAULT '[]',
    status TEXT NOT NULL DEFAULT 'PENDING_APPROVAL',
    proposed_by TEXT NOT NULL DEFAULT 'sre-agent-engine',
    approved_by TEXT,
    approved_at TIMESTAMPTZ,
    hmac_signature TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    executed_at TIMESTAMPTZ,
    execution_result TEXT
)
""",
]


async def init_db() -> None:
    engine = get_engine()
    async with engine.begin() as conn:
        for statement in SCHEMA_SQL:
            await conn.execute(text(statement))


async def close_db() -> None:
    global _engine, _session_factory  # noqa: PLW0602
    if _engine is not None:
        await _engine.dispose()
    reset_db()
    get_engine.cache_clear()
