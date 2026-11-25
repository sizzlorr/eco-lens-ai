"""Idempotent development database seed script (`python -m app.db.seed`)."""

import asyncio

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import Settings, get_settings
from app.core.logging import configure_logging, get_logger
from app.core.security import hash_password
from app.db.models import User

logger = get_logger(__name__)


async def seed_dev_users(session: AsyncSession, settings: Settings) -> dict[str, str]:
    """Idempotently create default dev admin and user accounts."""
    if settings.app_env != "dev":
        raise RuntimeError(
            f"Refusing to run dev seed when APP_ENV={settings.app_env!r}; expected 'dev'."
        )

    desired_users = (
        ("admin", settings.seed_admin_email.strip().lower(), settings.seed_admin_password),
        ("user", settings.seed_user_email.strip().lower(), settings.seed_user_password),
    )

    results: dict[str, str] = {}
    for role, email, raw_password in desired_users:
        existing = await session.scalar(select(User).where(User.email == email))
        if existing is not None:
            results[email] = "exists"
            continue

        session.add(
            User(
                email=email,
                hashed_password=hash_password(raw_password),
                role=role,
                is_active=True,
            )
        )
        results[email] = "created"

    await session.commit()
    return results


async def main() -> None:
    """CLI entrypoint for `python -m app.db.seed`."""
    settings = get_settings()
    configure_logging(settings.log_level)
    engine = create_async_engine(settings.sqlalchemy_direct_url, pool_pre_ping=True)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    try:
        async with session_factory() as session:
            summary = await seed_dev_users(session, settings)
            logger.info("dev_seed_completed", summary=summary)
    finally:
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
