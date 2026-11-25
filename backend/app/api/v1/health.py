"""Health check endpoint verifying NeonDB connectivity."""

from fastapi import APIRouter, Request, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from app.core.config import get_settings
from app.core.errors import problem_response
from app.core.logging import get_logger
from app.db.session import check_db_health

router = APIRouter(tags=["health"])
logger = get_logger(__name__)


class HealthResponse(BaseModel):
    """Health check response schema."""

    status: str
    database: str
    environment: str


@router.get("/health", response_model=HealthResponse)
async def health_check(request: Request) -> HealthResponse | JSONResponse:
    """Verify service and NeonDB availability without leaking internal connection details."""
    settings = get_settings()
    request_id = str(getattr(request.state, "request_id", "unknown"))
    try:
        await check_db_health(timeout_seconds=settings.db_query_timeout_seconds)
    except Exception as exc:
        logger.warning(
            "health_check_db_failed",
            request_id=request_id,
            error_type=type(exc).__name__,
        )
        return problem_response(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            title="Service Unavailable",
            detail="Database unavailable",
            request_id=request_id,
        )

    return HealthResponse(
        status="ok",
        database="connected",
        environment=settings.app_env,
    )
