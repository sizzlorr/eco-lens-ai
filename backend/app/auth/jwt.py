"""JWT access token creation/verification and HttpOnly refresh cookie helpers."""

import hashlib
import secrets
from datetime import UTC, datetime, timedelta
from typing import Literal
from uuid import UUID, uuid4

import jwt
from fastapi import Response
from pydantic import BaseModel

from app.core.config import Settings

REFRESH_COOKIE_NAME = "ecolens_refresh_token"
REFRESH_COOKIE_PATH = "/api/v1/auth"


class TokenValidationError(Exception):
    """Raised when an access token is missing, malformed, or expired."""


class AccessTokenPayload(BaseModel):
    """Validated claims extracted from a Bearer JWT access token."""

    sub: UUID
    role: Literal["user", "admin"]
    jti: str
    exp: int
    iat: int


def create_access_token(
    *,
    user_id: UUID,
    role: str,
    settings: Settings,
) -> tuple[str, int]:
    """Create a short-lived signed JWT access token and return (token, expires_in_seconds)."""
    now = datetime.now(UTC)
    expires_delta = timedelta(minutes=settings.access_token_expire_minutes)
    exp = now + expires_delta
    payload = {
        "sub": str(user_id),
        "role": role,
        "type": "access",
        "jti": str(uuid4()),
        "iat": int(now.timestamp()),
        "exp": int(exp.timestamp()),
    }
    encoded = jwt.encode(
        payload,
        settings.jwt_secret_key,
        algorithm=settings.jwt_algorithm,
    )
    return encoded, int(expires_delta.total_seconds())


def decode_access_token(token: str, settings: Settings) -> AccessTokenPayload:
    """Decode and validate a Bearer JWT access token."""
    try:
        raw = jwt.decode(
            token,
            settings.jwt_secret_key,
            algorithms=[settings.jwt_algorithm],
            options={"require": ["sub", "role", "type", "jti", "exp", "iat"]},
        )
    except jwt.PyJWTError as exc:
        raise TokenValidationError("Invalid or expired access token") from exc

    if raw.get("type") != "access":
        raise TokenValidationError("Invalid token type")

    try:
        return AccessTokenPayload.model_validate(raw)
    except Exception as exc:
        raise TokenValidationError("Malformed token payload") from exc


def generate_refresh_token() -> str:
    """Generate a cryptographically random opaque refresh token."""
    return secrets.token_urlsafe(48)


def hash_refresh_token(raw_token: str) -> str:
    """Hash a raw refresh token using SHA-256 before DB lookup/storage."""
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def set_refresh_cookie(response: Response, raw_token: str, settings: Settings) -> None:
    """Attach the refresh token in an HttpOnly, SameSite=Lax cookie."""
    response.set_cookie(
        key=REFRESH_COOKIE_NAME,
        value=raw_token,
        max_age=settings.refresh_token_expire_days * 86400,
        path=REFRESH_COOKIE_PATH,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="lax",
    )


def clear_refresh_cookie(response: Response, settings: Settings) -> None:
    """Clear the refresh token cookie on logout or invalid refresh."""
    response.delete_cookie(
        key=REFRESH_COOKIE_NAME,
        path=REFRESH_COOKIE_PATH,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="lax",
    )
