"""Admin endpoints for PER PDF management, user RBAC administration, and audit metrics."""

from datetime import datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile, status
from pydantic import BaseModel, ConfigDict, model_validator
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import require_role
from app.auth.schemas import UserPublic
from app.auth.service import revoke_all_user_refresh_tokens
from app.core.config import Settings, get_settings
from app.core.rate_limit import limiter
from app.db.models import (
    AuditLog,
    ChatSession,
    Document,
    DocumentChunk,
    ProductLcaMetric,
    User,
)
from app.db.session import get_db_session
from app.ingestion.embeddings import GeminiEmbeddingClient
from app.ingestion.extractor import GeminiNativePdfExtractor
from app.ingestion.schemas import (
    DuplicateDocumentError,
    IngestResult,
    PdfSecurityError,
)
from app.ingestion.security_gate import MAX_PDF_BYTES
from app.ingestion.service import IngestionService
from app.services.audit import get_client_ip, record_audit_event

router = APIRouter(prefix="/admin", tags=["admin"])


def get_ingestion_service(
    settings: Annotated[Settings, Depends(get_settings)],
) -> IngestionService:
    """FastAPI dependency constructing the PER PDF ingestion service."""
    return IngestionService(
        extractor=GeminiNativePdfExtractor(settings),
        embedder=GeminiEmbeddingClient(settings),
        settings=settings,
    )


class DocumentSummary(BaseModel):
    """Admin view of an indexed Apple PER document."""

    id: UUID
    title: str
    model_name: str
    release_year: int
    source_url: str | None
    file_sha256: str
    page_count: int
    status: str
    chunks_count: int
    lca_rows_count: int
    created_at: datetime


class LcaMetricView(BaseModel):
    """Structured LCA row returned inside document inspection."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    model_name: str
    release_year: int
    storage_gb: int
    total_co2e_kg: float
    production_pct: float | None
    transport_pct: float | None
    use_pct: float | None
    end_of_life_pct: float | None
    recycled_total_pct: float | None
    fiber_packaging_pct: float | None
    source_page: int | None


class DocumentDetail(DocumentSummary):
    """Detailed document view including extracted LCA metrics."""

    lca_metrics: list[LcaMetricView]


class UserAdminPatch(BaseModel):
    """Admin request payload to update user role or active status."""

    role: Literal["user", "admin"] | None = None
    is_active: bool | None = None

    @model_validator(mode="after")
    def _ensure_non_empty(self) -> "UserAdminPatch":
        if self.role is None and self.is_active is None:
            raise ValueError("At least one field (role or is_active) must be provided")
        return self


class AuditLogView(BaseModel):
    """Recent security/admin audit log entry."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    timestamp: datetime
    request_id: str
    user_id: UUID | None
    ip_hash: str | None
    event_type: str
    details: dict[str, Any]


class AdminMetricsResponse(BaseModel):
    """System counts and recent security audit events."""

    users_count: int
    documents_count: int
    document_chunks_count: int
    product_lca_metrics_count: int
    chat_sessions_count: int
    recent_audit_logs: list[AuditLogView]


def _request_id(request: Request) -> str:
    return str(getattr(request.state, "request_id", "unknown"))


async def _read_upload_bounded(upload: UploadFile, max_bytes: int = MAX_PDF_BYTES) -> bytes:
    """Read an uploaded file in chunks while enforcing a strict max byte cap in memory."""
    chunks: list[bytes] = []
    total = 0
    while True:
        chunk = await upload.read(65_536)
        if not chunk:
            break
        total += len(chunk)
        if total > max_bytes:
            raise PdfSecurityError(
                "file_too_large",
                f"PDF exceeds maximum allowed size of {max_bytes // (1024 * 1024)} MB",
                status_code=413,
            )
        chunks.append(chunk)
    return b"".join(chunks)


@router.post("/documents", response_model=IngestResult, status_code=status.HTTP_201_CREATED)
@limiter.limit("10/minute")
async def upload_document(
    request: Request,
    file: Annotated[UploadFile, File(...)],
    admin_user: Annotated[User, Depends(require_role("admin"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    ingestion_service: Annotated[IngestionService, Depends(get_ingestion_service)],
    source_url: Annotated[str | None, Form()] = None,
    model_name: Annotated[str | None, Form()] = None,
    release_year: Annotated[int | None, Form()] = None,
) -> IngestResult:
    """Upload, security-validate, extract, chunk, and embed an Apple PER PDF."""
    clean_source_url = source_url.strip() if source_url else None
    if clean_source_url and not clean_source_url.startswith("https://"):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="source_url must use https://",
        )

    try:
        raw_bytes = await _read_upload_bounded(file)
        return await ingestion_service.ingest_pdf(
            session,
            raw_bytes=raw_bytes,
            filename=file.filename or "upload.pdf",
            uploaded_by=admin_user.id,
            request_id=_request_id(request),
            ip_address=get_client_ip(request),
            source_url=clean_source_url,
            model_name_override=model_name,
            release_year_override=release_year,
        )
    except PdfSecurityError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
    except DuplicateDocumentError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Duplicate PDF already indexed (document_id={exc.existing_document_id})",
        ) from exc


@router.get("/documents", response_model=list[DocumentSummary])
async def list_documents(
    _admin_user: Annotated[User, Depends(require_role("admin"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> list[DocumentSummary]:
    """List all ingested PER documents along with chunk and LCA row counts."""
    docs = (await session.scalars(select(Document).order_by(Document.created_at.desc()))).all()
    summaries: list[DocumentSummary] = []
    for doc in docs:
        chunks_count = (
            await session.scalar(
                select(func.count(DocumentChunk.id)).where(DocumentChunk.document_id == doc.id)
            )
            or 0
        )
        lca_rows_count = (
            await session.scalar(
                select(func.count(ProductLcaMetric.id)).where(
                    ProductLcaMetric.document_id == doc.id
                )
            )
            or 0
        )
        summaries.append(
            DocumentSummary(
                id=doc.id,
                title=doc.title,
                model_name=doc.model_name,
                release_year=doc.release_year,
                source_url=doc.source_url,
                file_sha256=doc.file_sha256,
                page_count=doc.page_count,
                status=doc.status,
                chunks_count=int(chunks_count),
                lca_rows_count=int(lca_rows_count),
                created_at=doc.created_at,
            )
        )
    return summaries


@router.get("/documents/{document_id}", response_model=DocumentDetail)
async def get_document(
    document_id: UUID,
    _admin_user: Annotated[User, Depends(require_role("admin"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> DocumentDetail:
    """Fetch metadata and structured LCA metrics for a specific PER document."""
    doc = await session.scalar(select(Document).where(Document.id == document_id))
    if doc is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found")

    chunks_count = (
        await session.scalar(
            select(func.count(DocumentChunk.id)).where(DocumentChunk.document_id == doc.id)
        )
        or 0
    )
    metrics = (
        await session.scalars(
            select(ProductLcaMetric)
            .where(ProductLcaMetric.document_id == doc.id)
            .order_by(ProductLcaMetric.storage_gb.asc())
        )
    ).all()

    return DocumentDetail(
        id=doc.id,
        title=doc.title,
        model_name=doc.model_name,
        release_year=doc.release_year,
        source_url=doc.source_url,
        file_sha256=doc.file_sha256,
        page_count=doc.page_count,
        status=doc.status,
        chunks_count=int(chunks_count),
        lca_rows_count=len(metrics),
        created_at=doc.created_at,
        lca_metrics=[LcaMetricView.model_validate(m) for m in metrics],
    )


@router.delete("/documents/{document_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_document(
    document_id: UUID,
    request: Request,
    admin_user: Annotated[User, Depends(require_role("admin"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> None:
    """Delete a PER document and cascade-remove its chunks and LCA rows."""
    doc = await session.scalar(select(Document).where(Document.id == document_id))
    if doc is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found")

    await record_audit_event(
        session,
        request_id=_request_id(request),
        event_type="kb_document_deleted",
        user_id=admin_user.id,
        ip_address=get_client_ip(request),
        details={
            "document_id": str(doc.id),
            "model_name": doc.model_name,
            "file_sha256": doc.file_sha256,
        },
        settings=settings,
    )
    await session.delete(doc)
    await session.commit()


@router.get("/users", response_model=list[UserPublic])
async def list_users(
    _admin_user: Annotated[User, Depends(require_role("admin"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> list[UserPublic]:
    """List all registered users for administrative RBAC management."""
    users = (await session.scalars(select(User).order_by(User.created_at.asc()))).all()
    return [UserPublic.model_validate(user) for user in users]


@router.patch("/users/{user_id}", response_model=UserPublic)
async def update_user(
    user_id: UUID,
    payload: UserAdminPatch,
    request: Request,
    admin_user: Annotated[User, Depends(require_role("admin"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> UserPublic:
    """Update a user's role or active status and immediately revoke their refresh tokens."""
    if user_id == admin_user.id and (payload.role == "user" or payload.is_active is False):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Admins cannot demote or deactivate their own account",
        )

    target = await session.scalar(select(User).where(User.id == user_id))
    if target is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")

    changes: dict[str, Any] = {}
    if payload.role is not None and payload.role != target.role:
        changes["old_role"] = target.role
        changes["new_role"] = payload.role
        target.role = payload.role
    if payload.is_active is not None and payload.is_active != target.is_active:
        changes["old_is_active"] = target.is_active
        changes["new_is_active"] = payload.is_active
        target.is_active = payload.is_active

    await revoke_all_user_refresh_tokens(session, user_id=target.id)
    await record_audit_event(
        session,
        request_id=_request_id(request),
        event_type="admin_user_updated",
        user_id=admin_user.id,
        ip_address=get_client_ip(request),
        details={"target_user_id": str(target.id), "changes": changes},
        settings=settings,
    )
    await session.commit()
    await session.refresh(target)
    return UserPublic.model_validate(target)


@router.get("/metrics", response_model=AdminMetricsResponse)
async def get_admin_metrics(
    _admin_user: Annotated[User, Depends(require_role("admin"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> AdminMetricsResponse:
    """Return system entity counts and the 50 most recent audit log entries."""
    users_count = await session.scalar(select(func.count(User.id))) or 0
    documents_count = await session.scalar(select(func.count(Document.id))) or 0
    chunks_count = await session.scalar(select(func.count(DocumentChunk.id))) or 0
    lca_count = await session.scalar(select(func.count(ProductLcaMetric.id))) or 0
    sessions_count = await session.scalar(select(func.count(ChatSession.thread_id))) or 0

    recent_logs = (
        await session.scalars(select(AuditLog).order_by(AuditLog.timestamp.desc()).limit(50))
    ).all()

    return AdminMetricsResponse(
        users_count=int(users_count),
        documents_count=int(documents_count),
        document_chunks_count=int(chunks_count),
        product_lca_metrics_count=int(lca_count),
        chat_sessions_count=int(sessions_count),
        recent_audit_logs=[AuditLogView.model_validate(entry) for entry in recent_logs],
    )
