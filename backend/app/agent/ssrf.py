"""Strict SSRF policy gate and HTTPS allowlist for external MCP and REST tool calls."""

import asyncio
import ipaddress
import socket
from collections.abc import Awaitable, Callable
from urllib.parse import urlsplit

import httpx

DnsResolver = Callable[[str], Awaitable[list[str]]]


class SsrfBlockedError(Exception):
    """Raised when an external URL violates the SSRF policy gate or allowlist."""

    def __init__(self, reason: str, url: str) -> None:
        super().__init__(f"Blocked outbound URL ({reason}): {url}")
        self.reason = reason
        self.url = url


_ALLOWED_HOSTS: dict[str, tuple[str, ...]] = {
    "apple.com": ("/environment",),
    "www.apple.com": ("/environment",),
    "api.energy-charts.info": (
        "/v2/signal",
        "/v2/ren_share_forecast",
        "/v2/ren_share_daily_avg",
        "/signal",
        "/ren_share_forecast",
    ),
    "air-quality-api.open-meteo.com": ("/v1/air-quality",),
    "api.open-meteo.com": ("/v1/",),
}


def is_ip_safe(ip_str: str) -> bool:
    """Return True only if ip_str is a publicly routable IP address."""
    try:
        ip_obj = ipaddress.ip_address(ip_str)
    except ValueError:
        return False

    if isinstance(ip_obj, ipaddress.IPv6Address) and ip_obj.ipv4_mapped is not None:
        ip_obj = ip_obj.ipv4_mapped

    return not (
        ip_obj.is_private
        or ip_obj.is_loopback
        or ip_obj.is_link_local
        or ip_obj.is_multicast
        or ip_obj.is_reserved
        or ip_obj.is_unspecified
    )


async def _default_dns_resolver(hostname: str) -> list[str]:
    infos = await asyncio.to_thread(
        socket.getaddrinfo,
        hostname,
        443,
        type=socket.SOCK_STREAM,
    )
    ips: list[str] = []
    for info in infos:
        sockaddr = info[4]
        if sockaddr:
            ips.append(str(sockaddr[0]))
    return list(dict.fromkeys(ips))


async def validate_external_url(
    url: str,
    *,
    dns_resolver: DnsResolver | None = None,
) -> str:
    """Enforce HTTPS allowlist, block credentials/ports, and validate resolved IPs."""
    cleaned = url.strip()
    parsed = urlsplit(cleaned)

    if parsed.scheme.lower() != "https":
        raise SsrfBlockedError("https_required", cleaned)
    if parsed.username or parsed.password:
        raise SsrfBlockedError("credentials_in_url_forbidden", cleaned)
    if parsed.port not in (None, 443):
        raise SsrfBlockedError("non_standard_port_forbidden", cleaned)

    host = (parsed.hostname or "").lower()
    allowed_prefixes = _ALLOWED_HOSTS.get(host)
    if allowed_prefixes is None:
        raise SsrfBlockedError("domain_not_allowlisted", cleaned)

    path = parsed.path or "/"
    if not any(path == prefix or path.startswith(prefix) for prefix in allowed_prefixes):
        raise SsrfBlockedError("path_not_allowlisted", cleaned)

    # Reject literal private/loopback IPs directly if ever supplied.
    try:
        ipaddress.ip_address(host)
        raise SsrfBlockedError("ip_literal_forbidden", cleaned)
    except ValueError:
        pass

    resolver = dns_resolver or _default_dns_resolver
    try:
        resolved_ips = await resolver(host)
    except OSError as exc:
        raise SsrfBlockedError("dns_resolution_failed", cleaned) from exc

    if not resolved_ips:
        raise SsrfBlockedError("dns_empty_result", cleaned)

    for ip_str in resolved_ips:
        if not is_ip_safe(ip_str):
            raise SsrfBlockedError("private_or_loopback_ip_blocked", cleaned)

    return cleaned


async def safe_https_get(
    url: str,
    *,
    timeout_seconds: float = 10.0,
    max_bytes: int = 131_072,
    dns_resolver: DnsResolver | None = None,
) -> str:
    """Execute an SSRF-validated HTTPS GET request with redirects disabled."""
    validated_url = await validate_external_url(url, dns_resolver=dns_resolver)
    async with httpx.AsyncClient(
        follow_redirects=False,
        timeout=timeout_seconds,
        headers={"User-Agent": "EcoLensAI/1.0 (+sustainability-copilot)"},
    ) as client:
        response = await client.get(validated_url)

    if 300 <= response.status_code < 400:
        raise SsrfBlockedError("redirect_blocked", validated_url)

    response.raise_for_status()
    raw_text = response.content[:max_bytes].decode("utf-8", errors="replace")
    return raw_text
