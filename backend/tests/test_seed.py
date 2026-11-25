"""Unit tests for the idempotent dev seed script."""

from typing import Any

import pytest

from app.core.config import Settings
from app.core.security import verify_password
from app.db.models import User
from app.db.seed import seed_dev_users


class _FakeAsyncSession:
    """Minimal async session fake supporting scalar lookup, add, and commit."""

    def __init__(self) -> None:
        self.users_by_email: dict[str, User] = {}
        self.committed = False

    async def scalar(self, statement: Any) -> User | None:
        # Extract the compared email parameter from the SQLAlchemy BinaryExpression.
        email_param = statement.whereclause.right.value
        return self.users_by_email.get(email_param)

    def add(self, obj: User) -> None:
        self.users_by_email[obj.email] = obj

    async def commit(self) -> None:
        self.committed = True


async def test_seed_refuses_non_dev_environment() -> None:
    session = _FakeAsyncSession()
    prod_settings = Settings(
        app_env="prod",
        jwt_secret_key="x" * 40,
        ip_hash_salt="custom-salt",
    )
    with pytest.raises(RuntimeError, match="Refusing to run dev seed"):
        await seed_dev_users(session, prod_settings)  # type: ignore[arg-type]


async def test_seed_is_idempotent_and_hashes_with_argon2id() -> None:
    session = _FakeAsyncSession()
    dev_settings = Settings(app_env="dev")

    first = await seed_dev_users(session, dev_settings)  # type: ignore[arg-type]
    assert first == {
        "admin@local.dev": "created",
        "user@local.dev": "created",
    }
    assert session.committed is True

    admin = session.users_by_email["admin@local.dev"]
    user = session.users_by_email["user@local.dev"]
    assert admin.role == "admin"
    assert user.role == "user"
    assert admin.hashed_password.startswith("$argon2id$")
    assert verify_password(dev_settings.seed_admin_password, admin.hashed_password)
    assert verify_password(dev_settings.seed_user_password, user.hashed_password)

    second = await seed_dev_users(session, dev_settings)  # type: ignore[arg-type]
    assert second == {
        "admin@local.dev": "exists",
        "user@local.dev": "exists",
    }
    assert len(session.users_by_email) == 2
