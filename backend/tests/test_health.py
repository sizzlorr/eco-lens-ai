"""Unit tests for GET /api/v1/health endpoint."""

import pytest
from httpx import AsyncClient

from app.api.v1 import health as health_module


async def test_health_returns_200_when_db_connected(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def _ok(timeout_seconds: float | None = None) -> bool:
        del timeout_seconds
        return True

    monkeypatch.setattr(health_module, "check_db_health", _ok)

    response = await client.get("/api/v1/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"
    assert response.json()["database"] == "connected"
    assert "x-request-id" in response.headers


async def test_health_returns_sanitized_503_when_db_fails(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def _fail(timeout_seconds: float | None = None) -> bool:
        del timeout_seconds
        raise ConnectionError("could not connect to ep-secret.neon.tech password=supersecret")

    monkeypatch.setattr(health_module, "check_db_health", _fail)

    response = await client.get("/api/v1/health")
    assert response.status_code == 503
    assert response.headers["content-type"].startswith("application/problem+json")
    body = response.json()
    assert body["detail"] == "Database unavailable"
    assert "ep-secret.neon.tech" not in response.text
    assert "supersecret" not in response.text
