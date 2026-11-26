"""Lifecycle management for LangGraph AsyncPostgresSaver in NeonDB."""

from typing import Any
from uuid import UUID

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool

from app.core.config import Settings, get_settings
from app.core.logging import get_logger

logger = get_logger(__name__)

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
        min_size=0,
        max_size=max(2, cfg.db_pool_min_size + 2),
        open=False,
        check=AsyncConnectionPool.check_connection,
        max_idle=180.0,
        max_lifetime=240.0,
        timeout=max(10.0, cfg.db_query_timeout_seconds * 2),
        kwargs={
            "autocommit": True,
            "prepare_threshold": 0,
            "row_factory": dict_row,
            "connect_timeout": max(10, int(cfg.db_query_timeout_seconds)),
            "keepalives": 1,
            "keepalives_idle": 30,
            "keepalives_interval": 10,
            "keepalives_count": 3,
        },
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


async def purge_checkpointer_threads(
    checkpointer: BaseCheckpointSaver[Any] | None,
    thread_ids: list[UUID],
) -> None:
    """Best-effort deletion of LangGraph checkpoints for ended/reset conversation threads."""
    if checkpointer is None or not thread_ids:
        return
    for thread_id in thread_ids:
        try:
            await checkpointer.adelete_thread(str(thread_id))
        except Exception as exc:
            logger.warning(
                "chat_checkpoint_purge_failed",
                thread_id=str(thread_id),
                error_type=type(exc).__name__,
            )
