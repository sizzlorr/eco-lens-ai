"""Sliding-window rate limiting and RFC 7807 429 handler."""

from fastapi import Request, status
from fastapi.responses import JSONResponse
from slowapi import Limiter
from slowapi.errors import RateLimitExceeded

from app.core.errors import problem_response
from app.core.logging import get_logger
from app.services.audit import get_client_ip

logger = get_logger(__name__)


def rate_limit_key(request: Request) -> str:
    """Identify caller by resolved client IP for rate limiting."""
    return get_client_ip(request)


limiter = Limiter(key_func=rate_limit_key)


async def rate_limit_exceeded_handler(request: Request, exc: Exception) -> JSONResponse:
    """Return a sanitized RFC 7807 429 response when a rate limit is triggered."""
    request_id = str(getattr(request.state, "request_id", "unknown"))
    logger.warning(
        "rate_limit_exceeded",
        request_id=request_id,
        path=request.url.path,
        method=request.method,
    )
    response = problem_response(
        status_code=status.HTTP_429_TOO_MANY_REQUESTS,
        title="Too Many Requests",
        detail="Rate limit exceeded. Please retry later.",
        request_id=request_id,
    )
    if isinstance(exc, RateLimitExceeded):
        retry_after = getattr(exc, "retry_after", None)
        if retry_after is not None:
            response.headers["Retry-After"] = str(retry_after)
    return response
