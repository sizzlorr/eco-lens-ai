"""Authentication REST endpoints (register, login, refresh, logout, me)."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.checkpointer import get_checkpointer, purge_checkpointer_threads
from app.auth.dependencies import get_current_user
from app.auth.jwt import (
    REFRESH_COOKIE_NAME,
    TokenValidationError,
    clear_refresh_cookie,
    decode_access_token,
    set_refresh_cookie,
)
from app.auth.schemas import AuthResponse, LoginRequest, RegisterRequest, UserPublic
from app.auth.service import (
    AuthError,
    authenticate_user,
    deactivate_user_chat_sessions,
    register_user,
    revoke_refresh_token,
    rotate_refresh_token,
)
from app.core.config import Settings, get_settings
from app.core.rate_limit import limiter
from app.db.models import User
from app.db.session import get_db_session
from app.services.audit import get_client_ip

router = APIRouter(prefix="/auth", tags=["auth"])


def _request_id(request: Request) -> str:
    return str(getattr(request.state, "request_id", "unknown"))


async def _deactivate_and_purge_user_sessions(
    session: AsyncSession,
    *,
    user_id: UUID,
) -> None:
    old_threads = await deactivate_user_chat_sessions(session, user_id=user_id)
    if not old_threads:
        return
    await session.commit()
    try:
        checkpointer = get_checkpointer()
    except RuntimeError:
        checkpointer = None
    await purge_checkpointer_threads(checkpointer, old_threads)


@router.post("/register", response_model=AuthResponse, status_code=status.HTTP_201_CREATED)
@limiter.limit(lambda: get_settings().rate_limit_auth)
async def register(
    request: Request,
    response: Response,
    payload: RegisterRequest,
    session: Annotated[AsyncSession, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> AuthResponse:
    """Register a new standard user account (`role='user'` forced server-side)."""
    try:
        user, access_token, expires_in, raw_refresh = await register_user(
            session,
            email=payload.email,
            password=payload.password,
            settings=settings,
            request_id=_request_id(request),
            ip_address=get_client_ip(request),
        )
    except AuthError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc

    set_refresh_cookie(response, raw_refresh, settings)
    return AuthResponse(
        access_token=access_token,
        expires_in=expires_in,
        user=UserPublic.model_validate(user),
    )


@router.post("/login", response_model=AuthResponse)
@limiter.limit(lambda: get_settings().rate_limit_auth)
async def login(
    request: Request,
    response: Response,
    payload: LoginRequest,
    session: Annotated[AsyncSession, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> AuthResponse:
    """Verify credentials and issue a 15-min JWT + HttpOnly refresh cookie."""
    try:
        user, access_token, expires_in, raw_refresh = await authenticate_user(
            session,
            email=payload.email,
            password=payload.password,
            settings=settings,
            request_id=_request_id(request),
            ip_address=get_client_ip(request),
        )
    except AuthError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc

    await _deactivate_and_purge_user_sessions(session, user_id=user.id)
    set_refresh_cookie(response, raw_refresh, settings)
    return AuthResponse(
        access_token=access_token,
        expires_in=expires_in,
        user=UserPublic.model_validate(user),
    )


@router.post("/refresh", response_model=AuthResponse)
@limiter.limit(lambda: get_settings().rate_limit_auth)
async def refresh(
    request: Request,
    response: Response,
    session: Annotated[AsyncSession, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> AuthResponse:
    """Rotate the HttpOnly refresh cookie and issue a new 15-min JWT access token."""
    raw_cookie = request.cookies.get(REFRESH_COOKIE_NAME)
    try:
        user, access_token, expires_in, new_raw_refresh = await rotate_refresh_token(
            session,
            raw_refresh_token=raw_cookie,
            settings=settings,
            request_id=_request_id(request),
            ip_address=get_client_ip(request),
        )
    except AuthError as exc:
        clear_refresh_cookie(response, settings)
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc

    set_refresh_cookie(response, new_raw_refresh, settings)
    return AuthResponse(
        access_token=access_token,
        expires_in=expires_in,
        user=UserPublic.model_validate(user),
    )


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
@limiter.limit(lambda: get_settings().rate_limit_auth)
async def logout(
    request: Request,
    response: Response,
    session: Annotated[AsyncSession, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> None:
    """Revoke refresh token, clear HttpOnly cookie, and deactivate/purge active chat session."""
    raw_cookie = request.cookies.get(REFRESH_COOKIE_NAME)
    user_id = await revoke_refresh_token(session, raw_refresh_token=raw_cookie)
    if user_id is None:
        auth_header = request.headers.get("Authorization", "")
        if auth_header.lower().startswith("bearer "):
            raw_access = auth_header[7:].strip()
            try:
                user_id = decode_access_token(raw_access, settings).sub
            except TokenValidationError:
                user_id = None
    if user_id is not None:
        await _deactivate_and_purge_user_sessions(session, user_id=user_id)
    clear_refresh_cookie(response, settings)


@router.get("/me", response_model=UserPublic)
async def me(current_user: Annotated[User, Depends(get_current_user)]) -> UserPublic:
    """Return the authenticated caller's profile."""
    return UserPublic.model_validate(current_user)
