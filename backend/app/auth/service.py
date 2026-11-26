"""Authentication service implementing registration, login, and refresh token rotation."""

from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.jwt import (
    create_access_token,
    generate_refresh_token,
    hash_refresh_token,
)
from app.core.config import Settings
from app.core.security import get_dummy_password_hash, hash_ip, hash_password, verify_password
from app.db.models import ChatSession, RefreshToken, User
from app.services.audit import record_audit_event


class AuthError(Exception):
    """Base authentication domain exception."""

    def __init__(self, message: str, status_code: int) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code


class PublicSignupDisabledError(AuthError):
    """Raised when public registration is disabled via configuration."""

    def __init__(self) -> None:
        super().__init__("Public registration is disabled", 403)


class EmailAlreadyExistsError(AuthError):
    """Raised when registering with an existing email address."""

    def __init__(self) -> None:
        super().__init__("An account with this email already exists", 409)


class InvalidCredentialsError(AuthError):
    """Raised when email/password login fails or account is inactive."""

    def __init__(self) -> None:
        super().__init__("Invalid email or password", 401)


class InvalidRefreshTokenError(AuthError):
    """Raised when a refresh cookie is missing, expired, revoked, or reused."""

    def __init__(self) -> None:
        super().__init__("Invalid or expired refresh token", 401)


async def _issue_session_tokens(
    session: AsyncSession,
    *,
    user: User,
    settings: Settings,
    ip_address: str | None,
    family_id: UUID | None = None,
) -> tuple[str, int, str, RefreshToken]:
    access_token, expires_in = create_access_token(
        user_id=user.id,
        role=user.role,
        settings=settings,
    )
    raw_refresh = generate_refresh_token()
    refresh_row = RefreshToken(
        user_id=user.id,
        token_hash=hash_refresh_token(raw_refresh),
        family_id=family_id or uuid4(),
        expires_at=datetime.now(UTC) + timedelta(days=settings.refresh_token_expire_days),
        ip_hash=hash_ip(ip_address, settings.ip_hash_salt) if ip_address else None,
    )
    session.add(refresh_row)
    await session.flush()
    return access_token, expires_in, raw_refresh, refresh_row


async def register_user(
    session: AsyncSession,
    *,
    email: str,
    password: str,
    settings: Settings,
    request_id: str,
    ip_address: str | None,
) -> tuple[User, str, int, str]:
    """Register a new standard user (`role='user'` strictly enforced)."""
    if not settings.allow_public_signup:
        await record_audit_event(
            session,
            request_id=request_id,
            event_type="register_blocked_disabled",
            ip_address=ip_address,
            settings=settings,
            commit=True,
        )
        raise PublicSignupDisabledError()

    normalized_email = email.strip().lower()
    existing = await session.scalar(select(User).where(User.email == normalized_email))
    if existing is not None:
        raise EmailAlreadyExistsError()

    user = User(
        email=normalized_email,
        hashed_password=hash_password(password),
        role="user",
        is_active=True,
    )
    session.add(user)
    await session.flush()

    access_token, expires_in, raw_refresh, _ = await _issue_session_tokens(
        session,
        user=user,
        settings=settings,
        ip_address=ip_address,
    )
    await record_audit_event(
        session,
        request_id=request_id,
        event_type="user_registered",
        user_id=user.id,
        ip_address=ip_address,
        details={"role": user.role},
        settings=settings,
    )
    await session.commit()
    await session.refresh(user)
    return user, access_token, expires_in, raw_refresh


async def authenticate_user(
    session: AsyncSession,
    *,
    email: str,
    password: str,
    settings: Settings,
    request_id: str,
    ip_address: str | None,
) -> tuple[User, str, int, str]:
    """Authenticate credentials and issue access + rotated family refresh token."""
    normalized_email = email.strip().lower()
    user = await session.scalar(select(User).where(User.email == normalized_email))

    authenticated_user: User | None = None
    if user is None or not user.is_active:
        verify_password(password, get_dummy_password_hash())
    elif verify_password(password, user.hashed_password):
        authenticated_user = user

    if authenticated_user is None:
        await record_audit_event(
            session,
            request_id=request_id,
            event_type="login_failed",
            user_id=user.id if user is not None else None,
            ip_address=ip_address,
            details={"reason": "invalid_credentials_or_inactive"},
            settings=settings,
            commit=True,
        )
        raise InvalidCredentialsError()

    access_token, expires_in, raw_refresh, _ = await _issue_session_tokens(
        session,
        user=authenticated_user,
        settings=settings,
        ip_address=ip_address,
    )
    await record_audit_event(
        session,
        request_id=request_id,
        event_type="login_succeeded",
        user_id=authenticated_user.id,
        ip_address=ip_address,
        settings=settings,
    )
    await session.commit()
    return authenticated_user, access_token, expires_in, raw_refresh


async def rotate_refresh_token(
    session: AsyncSession,
    *,
    raw_refresh_token: str | None,
    settings: Settings,
    request_id: str,
    ip_address: str | None,
) -> tuple[User, str, int, str]:
    """Rotate an active refresh token and revoke the entire family on reuse detection."""
    if not raw_refresh_token:
        raise InvalidRefreshTokenError()

    token_hash = hash_refresh_token(raw_refresh_token)
    token_row = await session.scalar(
        select(RefreshToken).where(RefreshToken.token_hash == token_hash)
    )
    if token_row is None:
        raise InvalidRefreshTokenError()

    now = datetime.now(UTC)

    # Reuse detection: an already-revoked or already-rotated token compromises the whole family.
    if token_row.revoked_at is not None or token_row.replaced_by_id is not None:
        await session.execute(
            update(RefreshToken)
            .where(
                RefreshToken.family_id == token_row.family_id,
                RefreshToken.revoked_at.is_(None),
            )
            .values(revoked_at=now)
        )
        await record_audit_event(
            session,
            request_id=request_id,
            event_type="refresh_reuse_detected",
            user_id=token_row.user_id,
            ip_address=ip_address,
            details={"family_id": str(token_row.family_id)},
            settings=settings,
            commit=True,
        )
        raise InvalidRefreshTokenError()

    expires_at = (
        token_row.expires_at
        if token_row.expires_at.tzinfo is not None
        else token_row.expires_at.replace(tzinfo=UTC)
    )
    if expires_at <= now:
        token_row.revoked_at = now
        await session.commit()
        raise InvalidRefreshTokenError()

    user = await session.scalar(select(User).where(User.id == token_row.user_id))
    if user is None or not user.is_active:
        token_row.revoked_at = now
        await session.commit()
        raise InvalidRefreshTokenError()

    access_token, expires_in, new_raw_refresh, new_row = await _issue_session_tokens(
        session,
        user=user,
        settings=settings,
        ip_address=ip_address,
        family_id=token_row.family_id,
    )
    token_row.revoked_at = now
    token_row.replaced_by_id = new_row.id
    await session.commit()
    return user, access_token, expires_in, new_raw_refresh


async def revoke_refresh_token(
    session: AsyncSession,
    *,
    raw_refresh_token: str | None,
) -> UUID | None:
    """Revoke a single refresh token on explicit logout and return the owning user_id if found."""
    if not raw_refresh_token:
        return None
    token_hash = hash_refresh_token(raw_refresh_token)
    token_row = await session.scalar(
        select(RefreshToken).where(RefreshToken.token_hash == token_hash)
    )
    if token_row is None:
        return None
    if token_row.revoked_at is None:
        token_row.revoked_at = datetime.now(UTC)
        await session.commit()
    return token_row.user_id


async def deactivate_user_chat_sessions(session: AsyncSession, *, user_id: UUID) -> list[UUID]:
    """Deactivate all active chat sessions for a user and return their thread IDs."""
    rows = (await session.scalars(select(ChatSession).where(ChatSession.user_id == user_id))).all()
    active_thread_ids = [row.thread_id for row in rows if row.is_active]
    if active_thread_ids:
        await session.execute(
            update(ChatSession)
            .where(ChatSession.user_id == user_id, ChatSession.is_active.is_(True))
            .values(is_active=False)
        )
    return active_thread_ids


async def revoke_all_user_refresh_tokens(session: AsyncSession, *, user_id: UUID) -> None:
    """Revoke all active refresh tokens belonging to a user (e.g. role change or deactivation)."""
    now = datetime.now(UTC)
    await session.execute(
        update(RefreshToken)
        .where(
            RefreshToken.user_id == user_id,
            RefreshToken.revoked_at.is_(None),
        )
        .values(revoked_at=now)
    )
