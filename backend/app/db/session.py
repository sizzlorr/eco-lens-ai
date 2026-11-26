"""Async SQLAlchemy engine, session dependency, and NeonDB health check."""

import asyncio
from collections.abc import AsyncGenerator

from sqlalchemy import text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.core.config import Settings, get_settings

_engine: AsyncEngine | None = None
_session_factory: async_sessionmaker[AsyncSession] | None = None


def get_engine(settings: Settings | None = None) -> AsyncEngine:
    """Lazily create and return the async SQLAlchemy engine."""
    global _engine, _session_factory
    if _engine is None:
        cfg = settings or get_settings()
        max_overflow = max(0, cfg.db_pool_max_size - cfg.db_pool_min_size)
        _engine = create_async_engine(
            cfg.sqlalchemy_database_url,
            pool_pre_ping=True,
            pool_size=cfg.db_pool_min_size,
            max_overflow=max_overflow,
            pool_recycle=240,
            connect_args={"connect_timeout": max(10, int(cfg.db_query_timeout_seconds))},
        )
        _session_factory = async_sessionmaker(
            bind=_engine,
            class_=AsyncSession,
            expire_on_commit=False,
        )
    return _engine


def get_session_factory(settings: Settings | None = None) -> async_sessionmaker[AsyncSession]:
    """Return the async session maker, initializing the engine if needed."""
    if _session_factory is None:
        get_engine(settings)
    assert _session_factory is not None
    return _session_factory


async def get_db_session() -> AsyncGenerator[AsyncSession, None]:
    """FastAPI dependency yielding an async database session."""
    factory = get_session_factory()
    async with factory() as session:
        yield session


async def dispose_engine() -> None:
    """Dispose the shared async engine cleanly during app shutdown."""
    global _engine, _session_factory
    if _engine is not None:
        await _engine.dispose()
        _engine = None
        _session_factory = None


async def check_db_health(timeout_seconds: float | None = None) -> bool:
    """Execute a lightweight SELECT 1 against NeonDB with an explicit timeout."""
    settings = get_settings()
    timeout = timeout_seconds or settings.db_query_timeout_seconds
    engine = get_engine(settings)

    async def _ping() -> None:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))

    await asyncio.wait_for(_ping(), timeout=timeout)
    return True
