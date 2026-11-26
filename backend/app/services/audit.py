"""Audit logging helpers for security and administrative events."""

import ipaddress
from typing import Any
from uuid import UUID

from fastapi import Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.core.logging import redact_sensitive_data
from app.core.security import hash_ip
from app.db.models import AuditLog

_TRUSTED_PROXY_NETWORKS = (
    ipaddress.ip_network("127.0.0.0/8"),
    ipaddress.ip_network("::1/128"),
    ipaddress.ip_network("10.0.0.0/8"),
    ipaddress.ip_network("172.16.0.0/12"),
    ipaddress.ip_network("192.168.0.0/16"),
    ipaddress.ip_network("fc00::/7"),
)


def _is_valid_ip(value: str) -> bool:
    try:
        ipaddress.ip_address(value)
        return True
    except ValueError:
        return False


def _is_trusted_proxy_peer(peer_ip: str) -> bool:
    """Return True only when the immediate TCP peer is a trusted proxy or ASGI test client."""
    if peer_ip == "testclient":
        return True
    try:
        ip_obj = ipaddress.ip_address(peer_ip)
    except ValueError:
        return False
    if isinstance(ip_obj, ipaddress.IPv6Address) and ip_obj.ipv4_mapped is not None:
        ip_obj = ip_obj.ipv4_mapped
    return any(ip_obj in net for net in _TRUSTED_PROXY_NETWORKS)


def get_client_ip(request: Request) -> str:
    """Extract client IP safely, ignoring forwarded headers from untrusted peers."""
    peer_ip = request.client.host.strip() if request.client and request.client.host else ""
    if _is_trusted_proxy_peer(peer_ip):
        cf_ip = (request.headers.get("CF-Connecting-IP") or "").strip()
        if cf_ip and _is_valid_ip(cf_ip):
            return cf_ip

        real_ip = (request.headers.get("X-Real-IP") or "").strip()
        if real_ip and _is_valid_ip(real_ip):
            return real_ip

        forwarded_for = (request.headers.get("X-Forwarded-For") or "").strip()
        if forwarded_for:
            # Inspect right-to-left so caller-injected leftmost entries cannot spoof client IP.
            for candidate in reversed(forwarded_for.split(",")):
                cleaned = candidate.strip()
                if cleaned and _is_valid_ip(cleaned):
                    return cleaned

    return peer_ip or "unknown"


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
