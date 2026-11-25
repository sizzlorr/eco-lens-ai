"""Shared pytest fixtures for offline backend unit tests."""

from collections.abc import AsyncGenerator

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from app.core.config import Settings
from app.main import create_app


@pytest.fixture
def test_settings() -> Settings:
    """Return isolated test settings that do not require a live .env file."""
    return Settings(
        app_env="test",
        log_level="WARNING",
        database_url="postgresql://postgres:postgres@localhost:5432/ecolens_test",
        database_url_direct="postgresql://postgres:postgres@localhost:5432/ecolens_test",
        jwt_secret_key="test-secret-key-at-least-thirty-two-characters",
        ip_hash_salt="test-salt",
    )


@pytest.fixture
def test_app(test_settings: Settings) -> FastAPI:
    """Create a FastAPI app configured for unit tests."""
    return create_app(test_settings)


@pytest.fixture
async def client(test_app: FastAPI) -> AsyncGenerator[AsyncClient, None]:
    """Yield an async HTTPX client bound to the ASGI test app."""
    transport = ASGITransport(app=test_app, raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url="http://testserver") as async_client:
        yield async_client
