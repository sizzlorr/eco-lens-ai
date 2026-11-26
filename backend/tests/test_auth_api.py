"""Integration-style API tests for auth, refresh rotation/reuse, and rate limiting."""

from collections.abc import AsyncGenerator

import pytest
from httpx import ASGITransport, AsyncClient

from app.auth.jwt import REFRESH_COOKIE_NAME
from app.core.config import Settings, get_settings
from app.core.rate_limit import limiter
from app.db.session import get_db_session
from app.main import create_app
from tests.fake_session import InMemoryAsyncSession


def _make_auth_app(
    db: InMemoryAsyncSession,
    *,
    allow_public_signup: bool = True,
) -> tuple[AsyncClient, Settings]:
    settings = Settings(
        app_env="test",
        log_level="WARNING",
        jwt_secret_key="test-secret-key-at-least-thirty-two-characters",
        ip_hash_salt="test-salt",
        allow_public_signup=allow_public_signup,
        cookie_secure=False,
    )
    app = create_app(settings)

    async def _override_session() -> AsyncGenerator[InMemoryAsyncSession, None]:
        yield db

    app.dependency_overrides[get_db_session] = _override_session
    app.dependency_overrides[get_settings] = lambda: settings

    client = AsyncClient(
        transport=ASGITransport(app=app, raise_app_exceptions=False),
        base_url="http://testserver",
    )
    return client, settings


@pytest.fixture(autouse=True)
def _reset_rate_limiter() -> None:
    limiter.reset()


async def test_register_forces_user_role_and_prevents_duplicates() -> None:
    db = InMemoryAsyncSession()
    client, _ = _make_auth_app(db)
    async with client:
        resp = await client.post(
            "/api/v1/auth/register",
            json={
                "email": "Alice@Example.com",
                "password": "StrongPassword123!",
                "role": "admin",
            },
        )
        assert resp.status_code == 201
        body = resp.json()
        assert body["user"]["email"] == "alice@example.com"
        assert body["user"]["role"] == "user"
        assert body["access_token"]
        assert REFRESH_COOKIE_NAME in resp.cookies

        dup = await client.post(
            "/api/v1/auth/register",
            json={"email": "alice@example.com", "password": "StrongPassword123!"},
        )
        assert dup.status_code == 409


async def test_register_blocked_when_public_signup_disabled() -> None:
    assert Settings.model_fields["allow_public_signup"].default is False
    db = InMemoryAsyncSession()
    client, _ = _make_auth_app(db, allow_public_signup=False)
    async with client:
        resp = await client.post(
            "/api/v1/auth/register",
            json={"email": "bob@example.com", "password": "StrongPassword123!"},
        )
        assert resp.status_code == 403
        assert any(log.event_type == "register_blocked_disabled" for log in db.audit_logs)


async def test_login_me_refresh_rotation_reuse_detection_and_logout() -> None:
    db = InMemoryAsyncSession()
    client, _ = _make_auth_app(db)
    async with client:
        reg = await client.post(
            "/api/v1/auth/register",
            json={"email": "carol@example.com", "password": "StrongPassword123!"},
        )
        assert reg.status_code == 201

        bad_login = await client.post(
            "/api/v1/auth/login",
            json={"email": "carol@example.com", "password": "WrongPassword!"},
        )
        assert bad_login.status_code == 401
        assert any(log.event_type == "login_failed" for log in db.audit_logs)

        good_login = await client.post(
            "/api/v1/auth/login",
            json={"email": "carol@example.com", "password": "StrongPassword123!"},
        )
        assert good_login.status_code == 200
        access_1 = good_login.json()["access_token"]
        refresh_1 = good_login.cookies[REFRESH_COOKIE_NAME]

        me_unauth = await client.get("/api/v1/auth/me")
        assert me_unauth.status_code == 401

        me_ok = await client.get(
            "/api/v1/auth/me",
            headers={"Authorization": f"Bearer {access_1}"},
        )
        assert me_ok.status_code == 200
        assert me_ok.json()["email"] == "carol@example.com"

        # Rotate refresh_1 -> refresh_2
        client.cookies.set(REFRESH_COOKIE_NAME, refresh_1)
        refreshed = await client.post("/api/v1/auth/refresh")
        assert refreshed.status_code == 200
        refresh_2 = refreshed.cookies[REFRESH_COOKIE_NAME]
        assert refresh_2 != refresh_1

        # Reuse attack: presenting already-rotated refresh_1 revokes the entire family.
        client.cookies.set(REFRESH_COOKIE_NAME, refresh_1)
        reuse_resp = await client.post("/api/v1/auth/refresh")
        assert reuse_resp.status_code == 401
        assert any(log.event_type == "refresh_reuse_detected" for log in db.audit_logs)

        client.cookies.set(REFRESH_COOKIE_NAME, refresh_2)
        revoked_resp = await client.post("/api/v1/auth/refresh")
        assert revoked_resp.status_code == 401

        # Fresh login + logout revokes the new token
        login_2 = await client.post(
            "/api/v1/auth/login",
            json={"email": "carol@example.com", "password": "StrongPassword123!"},
        )
        assert login_2.status_code == 200
        refresh_3 = login_2.cookies[REFRESH_COOKIE_NAME]
        client.cookies.set(REFRESH_COOKIE_NAME, refresh_3)
        logout_resp = await client.post("/api/v1/auth/logout")
        assert logout_resp.status_code == 204

        client.cookies.set(REFRESH_COOKIE_NAME, refresh_3)
        after_logout = await client.post("/api/v1/auth/refresh")
        assert after_logout.status_code == 401


async def test_auth_rate_limit_enforced_at_5_per_minute() -> None:
    db = InMemoryAsyncSession()
    client, _ = _make_auth_app(db)
    async with client:
        for _ in range(5):
            resp = await client.post(
                "/api/v1/auth/login",
                json={"email": "nobody@example.com", "password": "Password123!"},
            )
            assert resp.status_code == 401

        limited = await client.post(
            "/api/v1/auth/login",
            json={"email": "nobody@example.com", "password": "Password123!"},
        )
        assert limited.status_code == 429
        assert limited.headers["content-type"].startswith("application/problem+json")
        assert limited.json()["title"] == "Too Many Requests"
