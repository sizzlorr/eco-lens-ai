"""Unit tests for LangGraph AsyncPostgresSaver pool resilience configuration."""

from typing import Any

import pytest

from app.agent import checkpointer as checkpointer_module
from app.core.config import Settings


async def test_init_checkpointer_configures_neondb_health_check_and_timeouts(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    expected_check = checkpointer_module.AsyncConnectionPool.check_connection
    captured: dict[str, Any] = {}

    class _FakePool:
        check_connection = expected_check

        def __init__(self, **kwargs: Any) -> None:
            captured["pool_kwargs"] = kwargs
            captured["opened"] = False
            captured["closed"] = False

        async def open(self) -> None:
            captured["opened"] = True

        async def close(self) -> None:
            captured["closed"] = True

    class _FakeSaver:
        def __init__(self, *, conn: Any) -> None:
            captured["saver_conn"] = conn

    monkeypatch.setattr(checkpointer_module, "AsyncConnectionPool", _FakePool)
    monkeypatch.setattr(checkpointer_module, "AsyncPostgresSaver", _FakeSaver)

    cfg = Settings(
        app_env="test",
        database_url_direct="postgresql://postgres:postgres@localhost:5432/ecolens_test",
        db_pool_min_size=2,
        db_query_timeout_seconds=5.0,
    )

    try:
        saver = await checkpointer_module.init_checkpointer(cfg)
        assert saver is checkpointer_module.get_checkpointer()
        assert captured["opened"] is True

        pool_kwargs = captured["pool_kwargs"]
        assert pool_kwargs["min_size"] == 0
        assert pool_kwargs["check"] is expected_check
        assert pool_kwargs["max_idle"] <= 180.0
        assert pool_kwargs["max_lifetime"] <= 240.0
        assert pool_kwargs["timeout"] >= 10.0

        conn_kwargs = pool_kwargs["kwargs"]
        assert conn_kwargs["autocommit"] is True
        assert conn_kwargs["prepare_threshold"] == 0
        assert conn_kwargs["connect_timeout"] >= 10
        assert conn_kwargs["keepalives"] == 1
    finally:
        await checkpointer_module.close_checkpointer()

    assert captured["closed"] is True
