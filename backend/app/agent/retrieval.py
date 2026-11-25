"""Hybrid NeonDB RAG (pgvector + tsvector RRF + neighbor expansion) and LCA analytics."""

import asyncio
from collections.abc import Sequence
from typing import Any, Protocol

from pydantic import BaseModel
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.schemas import LcaFilterParams, MetadataFilters
from app.core.config import Settings
from app.db.models import Document, DocumentChunk, ProductLcaMetric
from app.ingestion.embeddings import EmbeddingClient, l2_normalize

HYBRID_RRF_SQL = """
WITH vector_hits AS (
    SELECT
        id,
        ROW_NUMBER() OVER (ORDER BY embedding <=> CAST(:query_vec AS vector)) AS rank_vector
    FROM document_chunks
    WHERE (:has_models = FALSE OR model_name = ANY(CAST(:model_names AS text[])))
      AND (:has_years = FALSE OR release_year = ANY(CAST(:release_years AS int[])))
    ORDER BY embedding <=> CAST(:query_vec AS vector)
    LIMIT :top_k_each
),
fts_hits AS (
    SELECT
        id,
        ROW_NUMBER() OVER (
            ORDER BY ts_rank_cd(fts, websearch_to_tsquery('english', :query_text)) DESC
        ) AS rank_fts
    FROM document_chunks
    WHERE fts @@ websearch_to_tsquery('english', :query_text)
      AND (:has_models = FALSE OR model_name = ANY(CAST(:model_names AS text[])))
      AND (:has_years = FALSE OR release_year = ANY(CAST(:release_years AS int[])))
    LIMIT :top_k_each
),
rrf AS (
    SELECT
        COALESCE(v.id, f.id) AS id,
        (
            COALESCE(1.0 / (60.0 + v.rank_vector), 0.0)
            + COALESCE(1.0 / (60.0 + f.rank_fts), 0.0)
        ) AS rrf_score
    FROM vector_hits v
    FULL OUTER JOIN fts_hits f ON v.id = f.id
)
SELECT
    dc.id::text AS id,
    dc.document_id::text AS document_id,
    dc.model_name,
    dc.release_year,
    dc.document_title,
    dc.page_number,
    dc.section_title,
    dc.chunk_index,
    dc.chunk_type,
    dc.source_url,
    dc.content,
    r.rrf_score
FROM rrf r
JOIN document_chunks dc ON dc.id = r.id
ORDER BY r.rrf_score DESC
LIMIT :final_k
"""


class RetrievedChunk(BaseModel):
    """Retrieved document chunk returned by hybrid RRF search."""

    id: str
    document_id: str
    model_name: str
    release_year: int
    document_title: str
    page_number: int
    section_title: str
    chunk_index: int
    chunk_type: str
    source_url: str | None = None
    content: str
    rrf_score: float


class Retriever(Protocol):
    """Protocol for hybrid RAG and structured LCA retrieval."""

    async def fetch_canonical_models(self, session: AsyncSession) -> list[str]:
        """Return canonical indexed iPhone model names."""
        ...

    async def hybrid_search(
        self,
        session: AsyncSession,
        *,
        query_text: str,
        filters: MetadataFilters,
        top_k_each: int = 20,
        final_k: int = 8,
    ) -> list[RetrievedChunk]:
        """Run hybrid vector+FTS RRF search with same-page neighbor expansion."""
        ...

    async def query_lca_metrics(
        self, session: AsyncSession, filters: LcaFilterParams
    ) -> list[dict[str, Any]]:
        """Run typed, parameterized relational query on product_lca_metrics."""
        ...


def expand_and_deduplicate_neighbors(
    base_hits: Sequence[RetrievedChunk],
    neighbor_rows: Sequence[RetrievedChunk],
) -> list[RetrievedChunk]:
    """Attach same-page (chunk_index +/- 1) neighbors right beside their RRF hits."""
    by_key: dict[tuple[str, int, int], RetrievedChunk] = {
        (row.document_id, row.page_number, row.chunk_index): row for row in neighbor_rows
    }
    seen_ids: set[str] = set()
    ordered: list[RetrievedChunk] = []

    for hit in base_hits:
        for offset in (-1, 0, 1):
            candidate = (
                hit
                if offset == 0
                else by_key.get((hit.document_id, hit.page_number, hit.chunk_index + offset))
            )
            if candidate is not None and candidate.id not in seen_ids:
                seen_ids.add(candidate.id)
                ordered.append(candidate)
    return ordered


class NeonHybridRetriever:
    """NeonDB hybrid RRF retriever + parameterized LCA analytics."""

    def __init__(self, embedder: EmbeddingClient, settings: Settings) -> None:
        self._embedder = embedder
        self._settings = settings

    async def fetch_canonical_models(self, session: AsyncSession) -> list[str]:
        stmt = (
            select(Document.model_name)
            .where(Document.status == "ready")
            .distinct()
            .order_by(Document.model_name.asc())
        )
        rows = await asyncio.wait_for(
            session.scalars(stmt),
            timeout=self._settings.db_query_timeout_seconds,
        )
        return list(rows.all())

    async def hybrid_search(
        self,
        session: AsyncSession,
        *,
        query_text: str,
        filters: MetadataFilters,
        top_k_each: int = 20,
        final_k: int = 8,
    ) -> list[RetrievedChunk]:
        query_vec = l2_normalize(await self._embedder.embed_query(query_text))
        vec_literal = "[" + ",".join(f"{v:.8f}" for v in query_vec) + "]"

        params = {
            "query_vec": vec_literal,
            "query_text": query_text,
            "has_models": bool(filters.model_names),
            "model_names": list(filters.model_names),
            "has_years": bool(filters.release_years),
            "release_years": list(filters.release_years),
            "top_k_each": top_k_each,
            "final_k": final_k,
        }
        result = await asyncio.wait_for(
            session.execute(text(HYBRID_RRF_SQL), params),
            timeout=self._settings.db_query_timeout_seconds,
        )
        base_hits = [
            RetrievedChunk(
                id=str(row["id"]),
                document_id=str(row["document_id"]),
                model_name=str(row["model_name"]),
                release_year=int(row["release_year"]),
                document_title=str(row["document_title"]),
                page_number=int(row["page_number"]),
                section_title=str(row["section_title"]),
                chunk_index=int(row["chunk_index"]),
                chunk_type=str(row["chunk_type"]),
                source_url=row["source_url"],
                content=str(row["content"]),
                rrf_score=float(row["rrf_score"]),
            )
            for row in result.mappings().all()
        ]
        if not base_hits:
            return []

        doc_ids = sorted({hit.document_id for hit in base_hits})
        pages = sorted({hit.page_number for hit in base_hits})
        neighbor_sql = select(DocumentChunk).where(
            DocumentChunk.document_id.in_(doc_ids),
            DocumentChunk.page_number.in_(pages),
        )
        neighbor_orm = (
            await asyncio.wait_for(
                session.scalars(neighbor_sql),
                timeout=self._settings.db_query_timeout_seconds,
            )
        ).all()

        neighbor_models = [
            RetrievedChunk(
                id=str(chunk.id),
                document_id=str(chunk.document_id),
                model_name=chunk.model_name,
                release_year=chunk.release_year,
                document_title=chunk.document_title,
                page_number=chunk.page_number,
                section_title=chunk.section_title,
                chunk_index=chunk.chunk_index,
                chunk_type=chunk.chunk_type,
                source_url=chunk.source_url,
                content=chunk.content,
                rrf_score=0.0,
            )
            for chunk in neighbor_orm
        ]
        return expand_and_deduplicate_neighbors(base_hits, neighbor_models)

    async def query_lca_metrics(
        self, session: AsyncSession, filters: LcaFilterParams
    ) -> list[dict[str, Any]]:
        stmt = select(ProductLcaMetric)
        if filters.model_names:
            stmt = stmt.where(ProductLcaMetric.model_name.in_(filters.model_names))
        if filters.release_years:
            stmt = stmt.where(ProductLcaMetric.release_year.in_(filters.release_years))
        if filters.storage_gb is not None:
            stmt = stmt.where(ProductLcaMetric.storage_gb == filters.storage_gb)

        stmt = stmt.order_by(
            ProductLcaMetric.release_year.asc(),
            ProductLcaMetric.model_name.asc(),
            ProductLcaMetric.storage_gb.asc(),
        )
        rows = (
            await asyncio.wait_for(
                session.scalars(stmt),
                timeout=self._settings.db_query_timeout_seconds,
            )
        ).all()

        return [
            {
                "model_name": row.model_name,
                "release_year": row.release_year,
                "storage_gb": row.storage_gb,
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
                "source_page": row.source_page,
            }
            for row in rows
        ]
