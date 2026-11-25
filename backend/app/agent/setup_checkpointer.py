"""One-time CLI to provision LangGraph checkpoint tables on NeonDB direct URL."""

import asyncio

from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver

from app.core.config import get_settings
from app.core.logging import configure_logging, get_logger

logger = get_logger(__name__)


async def setup_checkpoints() -> None:
    """Create LangGraph AsyncPostgresSaver tables using DATABASE_URL_DIRECT."""
    settings = get_settings()
    configure_logging(settings.log_level)
    async with AsyncPostgresSaver.from_conn_string(settings.psycopg_direct_url) as saver:
        await saver.setup()
    logger.info("langgraph_checkpointer_setup_completed")


if __name__ == "__main__":
    asyncio.run(setup_checkpoints())
