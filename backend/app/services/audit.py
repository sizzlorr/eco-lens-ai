"""Audit logging helpers for security and administrative events."""

from typing import Any
from uuid import UUID

from fastapi import Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.core.logging import redact_sensitive_data
from app.core.security import hash_ip
from app.db.models import AuditLog


def get_client_ip(request: Request) -> str:
    """Extract the client IP address safely from proxy headers or socket info."""
    cf_ip = request.headers.get("CF-Connecting-IP")
    if cf_ip and cf_ip.strip():
        return cf_ip.strip()
    forwarded_for = request.headers.get("X-Forwarded-For")
    if forwarded_for and forwarded_for.strip():
        return forwarded_for.split(",")[0].strip()
    if request.client and request.client.host:
        return request.client.host
    return "unknown"


async def record_audit_event(
    session: AsyncSession,
    *,
    request_id: str,
    event_type: str,
    user_id: UUID | None = None,
    ip_address: str | None = None,
    details: dict[str, Any] | None = None,
    settings: Settings | None = None,
    commit: bool = False,
) -> AuditLog:
    """Persist a redacted security/admin audit event in NeonDB."""
    cfg = settings or get_settings()
    ip_digest = hash_ip(ip_address, cfg.ip_hash_salt) if ip_address else None
    safe_details = dict(redact_sensitive_data(None, "info", dict(details or {})))
    entry = AuditLog(
        request_id=request_id,
        user_id=user_id,
        ip_hash=ip_digest,
        event_type=event_type,
        details=safe_details,
    )
    session.add(entry)
    if commit:
        await session.commit()
    return entry
