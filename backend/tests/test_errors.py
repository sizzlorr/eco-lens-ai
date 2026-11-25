"""Unit tests for sanitized RFC 7807 global exception handling."""

from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from pydantic import BaseModel


class _SecretPayload(BaseModel):
    password: str
    count: int


async def test_404_returns_rfc7807_with_request_id(client: AsyncClient) -> None:
    response = await client.get("/api/v1/does-not-exist")
    assert response.status_code == 404
    assert response.headers["content-type"].startswith("application/problem+json")
    body = response.json()
    assert body["status"] == 404
    assert body["request_id"] == response.headers["x-request-id"]


async def test_422_strips_raw_input_values(test_app: FastAPI) -> None:
    @test_app.post("/_test/validate")
    async def _validate(payload: _SecretPayload) -> dict[str, int]:
        return {"count": payload.count}

    transport = ASGITransport(app=test_app, raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url="http://testserver") as ac:
        response = await ac.post(
            "/_test/validate",
            json={"password": "TopSecretPassword999!", "count": "not-an-int"},
        )

    assert response.status_code == 422
    assert "TopSecretPassword999!" not in response.text
    body = response.json()
    assert body["title"] == "Validation Error"
    assert len(body["errors"]) == 1
    assert "input" not in body["errors"][0]


async def test_500_leaks_zero_traceback_sql_or_paths(test_app: FastAPI) -> None:
    @test_app.get("/_test/boom")
    async def _boom() -> None:
        raise RuntimeError(
            "SELECT * FROM users failed at /app/backend/db.py on ep-secret.neon.tech"
        )

    transport = ASGITransport(app=test_app, raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url="http://testserver") as ac:
        response = await ac.get("/_test/boom")

    assert response.status_code == 500
    assert response.headers["content-type"].startswith("application/problem+json")
    body = response.json()
    assert body["detail"] == "Internal server error"
    assert "SELECT" not in response.text
    assert "/app/backend" not in response.text
    assert "neon.tech" not in response.text
