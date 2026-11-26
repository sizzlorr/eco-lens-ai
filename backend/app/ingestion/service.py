"""End-to-end Admin PER PDF ingestion orchestrator."""

import asyncio
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.db.models import Document, DocumentChunk, ProductLcaMetric
from app.ingestion.chunker import chunk_extracted_document
from app.ingestion.embeddings import EmbeddingClient, l2_normalize
from app.ingestion.extractor import (
    PdfExtractor,
    extract_track_a_pymupdf4llm,
    reconcile_tracks,
)
from app.ingestion.schemas import (
    DuplicateDocumentError,
    IngestResult,
    PdfSecurityError,
)
from app.ingestion.security_gate import validate_pdf_bytes
from app.services.audit import record_audit_event


class IngestionService:
    """Orchestrates Stage 1 security gate, Stage 2 extraction, and Stage 3 chunking/embedding."""

    def __init__(
        self,
        *,
        extractor: PdfExtractor,
        embedder: EmbeddingClient,
        settings: Settings,
    ) -> None:
        self._extractor = extractor
        self._embedder = embedder
        self._settings = settings

    async def ingest_pdf(
        self,
        session: AsyncSession,
        *,
        raw_bytes: bytes,
        filename: str,
        uploaded_by: UUID | None,
        request_id: str,
        ip_address: str | None = None,
        source_url: str | None = None,
        model_name_override: str | None = None,
        release_year_override: int | None = None,
    ) -> IngestResult:
        """Validate, extract, chunk, embed, and persist an Apple PER PDF atomically."""
        try:
            validated = await asyncio.to_thread(validate_pdf_bytes, raw_bytes)
        except PdfSecurityError as exc:
            await record_audit_event(
                session,
                request_id=request_id,
                event_type="pdf_upload_rejected",
                user_id=uploaded_by,
                ip_address=ip_address,
                details={
                    "filename": filename[:256],
                    "reason_code": exc.reason_code,
                    "size_bytes": len(raw_bytes),
                },
                settings=self._settings,
                commit=True,
            )
            raise

        existing_doc = await session.scalar(
            select(Document).where(Document.file_sha256 == validated.file_sha256)
        )
        if existing_doc is not None:
            raise DuplicateDocumentError(
                existing_document_id=existing_doc.id,
                file_sha256=validated.file_sha256,
            )

        track_a = await asyncio.to_thread(extract_track_a_pymupdf4llm, raw_bytes)
        track_b = await self._extractor.extract(raw_bytes, track_a)
        reconciled = reconcile_tracks(track_a, track_b, validated.page_count)

        model_name = (model_name_override or reconciled.model_name).strip()
        release_year = release_year_override or reconciled.release_year
        if model_name != reconciled.model_name or release_year != reconciled.release_year:
            reconciled = reconciled.model_copy(
                update={"model_name": model_name, "release_year": release_year}
            )

        prepared_chunks = chunk_extracted_document(reconciled)
        if not prepared_chunks:
            raise PdfSecurityError(
                "empty_extracted_content",
                "No extractable text or tables found in PDF",
                status_code=422,
            )

        embeddings = await self._embedder.embed_documents(
            [chunk.embedding_input for chunk in prepared_chunks]
        )

        document = Document(
            title=reconciled.title.strip() or filename[:512],
            model_name=model_name,
            release_year=release_year,
            source_url=source_url,
            file_sha256=validated.file_sha256,
            page_count=validated.page_count,
            status="ready",
            uploaded_by=uploaded_by,
        )
        session.add(document)
        await session.flush()

        for chunk, raw_vec in zip(prepared_chunks, embeddings, strict=True):
            normalized_vec = l2_normalize(raw_vec)
            session.add(
                DocumentChunk(
                    document_id=document.id,
                    model_name=model_name,
                    release_year=release_year,
                    document_title=document.title,
                    page_number=chunk.page_number,
                    section_title=chunk.section_title,
                    chunk_index=chunk.chunk_index,
                    chunk_type=chunk.chunk_type,
                    source_url=source_url,
                    embedding_input=chunk.embedding_input,
                    content=chunk.content,
                    embedding=normalized_vec,
                )
            )

        lca_rows_created = 0
        for row in reconciled.lca_metrics:
            existing_metric = await session.scalar(
                select(ProductLcaMetric).where(
                    ProductLcaMetric.model_name == model_name,
                    ProductLcaMetric.storage_gb == row.storage_gb,
                )
            )
            metric_fields = {
                "document_id": document.id,
                "release_year": release_year,
                "total_co2e_kg": row.total_co2e_kg,
                "production_pct": row.production_pct,
                "transport_pct": row.transport_pct,
                "use_pct": row.use_pct,
                "end_of_life_pct": row.end_of_life_pct,
                "production_co2e_kg": row.production_co2e_kg,
                "transport_co2e_kg": row.transport_co2e_kg,
                "use_co2e_kg": row.use_co2e_kg,
                "end_of_life_co2e_kg": row.end_of_life_co2e_kg,
                "recycled_total_pct": row.recycled_total_pct,
                "recycled_aluminum_pct": row.recycled_aluminum_pct,
                "recycled_cobalt_pct": row.recycled_cobalt_pct,
                "recycled_lithium_pct": row.recycled_lithium_pct,
                "recycled_rare_earths_pct": row.recycled_rare_earths_pct,
                "recycled_gold_pct": row.recycled_gold_pct,
                "recycled_tin_pct": row.recycled_tin_pct,
                "recycled_plastics_pct": row.recycled_plastics_pct,
                "fiber_packaging_pct": row.fiber_packaging_pct,
                "energy_efficiency_notes": row.energy_efficiency_notes,
                "source_page": row.source_page,
            }
            if existing_metric is not None:
                for field_name, field_value in metric_fields.items():
                    setattr(existing_metric, field_name, field_value)
            else:
                session.add(
                    ProductLcaMetric(
                        model_name=model_name,
                        storage_gb=row.storage_gb,
                        **metric_fields,
                    )
                )
            lca_rows_created += 1

        await record_audit_event(
            session,
            request_id=request_id,
            event_type="kb_document_ingested",
            user_id=uploaded_by,
            ip_address=ip_address,
            details={
                "document_id": str(document.id),
                "model_name": model_name,
                "release_year": release_year,
                "chunks_created": len(prepared_chunks),
                "lca_rows_created": lca_rows_created,
                "file_sha256": validated.file_sha256,
            },
            settings=self._settings,
        )
        await session.commit()

        return IngestResult(
            document_id=document.id,
            title=document.title,
            model_name=model_name,
            release_year=release_year,
            page_count=validated.page_count,
            chunks_created=len(prepared_chunks),
            lca_rows_created=lca_rows_created,
            file_sha256=validated.file_sha256,
            status=document.status,
        )
