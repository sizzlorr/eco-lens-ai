"""Lifecycle management for LangGraph AsyncPostgresSaver in NeonDB."""

from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool

from app.core.config import Settings, get_settings

_pool: AsyncConnectionPool | None = None
_saver: AsyncPostgresSaver | None = None


async def init_checkpointer(settings: Settings | None = None) -> AsyncPostgresSaver:
    """Open the psycopg async pool and initialize AsyncPostgresSaver."""
    global _pool, _saver
    if _saver is not None:
        return _saver

    cfg = settings or get_settings()
    _pool = AsyncConnectionPool(
        conninfo=cfg.psycopg_direct_url,
        min_size=1,
        max_size=max(2, cfg.db_pool_min_size + 2),
        open=False,
        kwargs={"autocommit": True, "prepare_threshold": 0, "row_factory": dict_row},
    )
    await _pool.open()
    _saver = AsyncPostgresSaver(conn=_pool)  # type: ignore[arg-type]
    return _saver


def get_checkpointer() -> AsyncPostgresSaver:
    """Return the active AsyncPostgresSaver instance."""
    if _saver is None:
        raise RuntimeError("LangGraph AsyncPostgresSaver is not initialized")
    return _saver


async def close_checkpointer() -> None:
    """Close the AsyncPostgresSaver connection pool during app shutdown."""
    global _pool, _saver
    if _pool is not None:
        await _pool.close()
        _pool = None
        _saver = None
