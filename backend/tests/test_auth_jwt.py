"""Unit tests for JWT access tokens, refresh token hashing, and IP hashing."""

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import jwt
import pytest

from app.auth.jwt import (
    TokenValidationError,
    create_access_token,
    decode_access_token,
    generate_refresh_token,
    hash_refresh_token,
)
from app.core.config import Settings
from app.core.security import hash_ip


def _settings() -> Settings:
    return Settings(
        app_env="test",
        jwt_secret_key="test-secret-key-at-least-thirty-two-characters",
        ip_hash_salt="test-salt",
        access_token_expire_minutes=15,
    )


def test_create_and_decode_access_token() -> None:
    cfg = _settings()
    uid = uuid4()
    token, expires_in = create_access_token(user_id=uid, role="admin", settings=cfg)
    assert expires_in == 900

    payload = decode_access_token(token, cfg)
    assert payload.sub == uid
    assert payload.role == "admin"
    assert payload.jti


def test_decode_rejects_expired_tampered_and_wrong_type_tokens() -> None:
    cfg = _settings()
    uid = uuid4()
    token, _ = create_access_token(user_id=uid, role="user", settings=cfg)

    wrong_secret = Settings(
        app_env="test",
        jwt_secret_key="different-secret-key-at-least-32-chars",
        ip_hash_salt="test-salt",
    )
    with pytest.raises(TokenValidationError):
        decode_access_token(token, wrong_secret)

    expired_payload = {
        "sub": str(uid),
        "role": "user",
        "type": "access",
        "jti": str(uuid4()),
        "iat": int((datetime.now(UTC) - timedelta(minutes=30)).timestamp()),
        "exp": int((datetime.now(UTC) - timedelta(minutes=5)).timestamp()),
    }
    expired_token = jwt.encode(expired_payload, cfg.jwt_secret_key, algorithm=cfg.jwt_algorithm)
    with pytest.raises(TokenValidationError):
        decode_access_token(expired_token, cfg)

    refresh_typed_payload = {
        "sub": str(uid),
        "role": "user",
        "type": "refresh",
        "jti": str(uuid4()),
        "iat": int(datetime.now(UTC).timestamp()),
        "exp": int((datetime.now(UTC) + timedelta(minutes=10)).timestamp()),
    }
    wrong_type_token = jwt.encode(
        refresh_typed_payload, cfg.jwt_secret_key, algorithm=cfg.jwt_algorithm
    )
    with pytest.raises(TokenValidationError):
        decode_access_token(wrong_type_token, cfg)


def test_refresh_token_and_ip_hashing() -> None:
    raw_a = generate_refresh_token()
    raw_b = generate_refresh_token()
    assert raw_a != raw_b
    assert hash_refresh_token(raw_a) == hash_refresh_token(raw_a)
    assert hash_refresh_token(raw_a) != hash_refresh_token(raw_b)
    assert len(hash_refresh_token(raw_a)) == 64

    ip1 = hash_ip("192.0.2.10", "salt-1")
    ip2 = hash_ip("192.0.2.10", "salt-2")
    assert ip1 == hash_ip("192.0.2.10", "salt-1")
    assert ip1 != ip2
