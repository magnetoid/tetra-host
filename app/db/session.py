from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import Depends
from sqlalchemy import Connection
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.pool import NullPool

from app.config import Settings, get_settings
from app.db.versions import _REPO_ROOT, ALEMBIC_INI  # noqa: F401

_engine: AsyncEngine | None = None
_session_factory: async_sessionmaker[AsyncSession] | None = None


def _pool(settings: Settings) -> dict:
    """PostgreSQL has a limit for all that connect to it. SQLite keeps SQLAlchemy's own."""
    if settings.database_url.startswith("sqlite"):
        return {}
    if settings.database_pool_size == 0:
        return {"poolclass": NullPool}
    return {"pool_size": settings.database_pool_size, "max_overflow": 2 * settings.database_pool_size}


def get_engine() -> AsyncEngine:
    global _engine, _session_factory
    if _engine is None:
        settings = get_settings()
        _engine = create_async_engine(
            settings.database_url,
            echo=settings.app_env == "development",
            future=True,
            pool_pre_ping=True,
            **_pool(settings),
        )
        _session_factory = async_sessionmaker(_engine, expire_on_commit=False)
    return _engine


def get_session_factory() -> async_sessionmaker[AsyncSession]:
    global _session_factory
    if _session_factory is None:
        get_engine()
    assert _session_factory is not None
    return _session_factory


async def init_db() -> None:
    async with get_engine().begin() as connection:
        await connection.run_sync(_bring_up)


def _bring_up(connection: Connection) -> None:
    # They need the models, and the models need this package.
    from app.db import first_rows, old_sqlite, versions

    if connection.dialect.name == "sqlite":
        old_sqlite.bring_up(connection)
    else:
        versions.ready_to_start(connection)
    first_rows.make_sure(connection)


async def close_db() -> None:
    global _engine, _session_factory
    if _engine is not None:
        await _engine.dispose()
    _engine = None
    _session_factory = None


@asynccontextmanager
async def session_scope() -> AsyncIterator[AsyncSession]:
    session = get_session_factory()()
    try:
        yield session
        await session.commit()
    except Exception:
        await session.rollback()
        raise
    finally:
        await session.close()


async def get_db_session() -> AsyncIterator[AsyncSession]:
    async with session_scope() as session:
        yield session


# For `session: AsyncSession = DB_SESSION` in routes. "function" saves before the answer goes out; without it FastAPI
# does so afterwards, when it's too late to say that it failed, and the next request can still get the old data.
DB_SESSION = Depends(get_db_session, scope="function")
