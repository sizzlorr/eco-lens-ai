"""Unit tests for Hybrid RRF SQL structure, neighbor expansion, and parameterized LCA queries."""

from typing import Any
from uuid import uuid4

from app.agent.retrieval import (
    HYBRID_RRF_SQL,
    NeonHybridRetriever,
    RetrievedChunk,
    expand_and_deduplicate_neighbors,
)
from app.agent.schemas import LcaFilterParams, MetadataFilters
from app.core.config import Settings
from app.db.models import DocumentChunk


def test_hybrid_rrf_sql_uses_pgvector_fts_and_rrf_formula() -> None:
    assert "embedding <=> CAST(:query_vec AS vector)" in HYBRID_RRF_SQL
    assert "websearch_to_tsquery('english', :query_text)" in HYBRID_RRF_SQL
    assert "1.0 / (60.0 + v.rank_vector)" in HYBRID_RRF_SQL
    assert "1.0 / (60.0 + f.rank_fts)" in HYBRID_RRF_SQL
    assert "model_name = ANY(CAST(:model_names AS text[]))" in HYBRID_RRF_SQL


def test_expand_and_deduplicate_neighbors_preserves_order_and_dedups() -> None:
    doc_id = str(uuid4())
    hit = RetrievedChunk(
        id="c1",
        document_id=doc_id,
        model_name="iPhone 16",
        release_year=2024,
        document_title="iPhone 16 PER",
        page_number=2,
        section_title="Climate",
        chunk_index=1,
        chunk_type="narrative",
        content="Main chunk",
        rrf_score=0.032,
    )
    n_prev = hit.model_copy(update={"id": "c0", "chunk_index": 0, "content": "Prev chunk"})
    n_next = hit.model_copy(update={"id": "c2", "chunk_index": 2, "content": "Next chunk"})
    n_far = hit.model_copy(update={"id": "c5", "chunk_index": 5, "content": "Far chunk"})

    expanded = expand_and_deduplicate_neighbors([hit], [n_prev, hit, n_next, n_far])
    assert [c.id for c in expanded] == ["c0", "c1", "c2"]


async def test_neon_hybrid_retriever_executes_rrf_and_neighbor_expansion() -> None:
    doc_id = uuid4()
    c1_id = uuid4()
    c0_id = uuid4()

    class _FakeMappingsResult:
        def mappings(self) -> "_FakeMappingsResult":
            return self

        def all(self) -> list[dict[str, Any]]:
            return [
                {
                    "id": c1_id,
                    "document_id": doc_id,
                    "model_name": "iPhone 16",
                    "release_year": 2024,
                    "document_title": "iPhone 16 PER",
                    "page_number": 1,
                    "section_title": "Materials",
                    "chunk_index": 1,
                    "chunk_type": "narrative",
                    "source_url": "https://www.apple.com/environment/",
                    "content": "Aluminum enclosure is 100% recycled.",
                    "rrf_score": 0.031,
                }
            ]

    class _FakeScalarRows:
        def __init__(self, rows: list[Any]) -> None:
            self._rows = rows

        def all(self) -> list[Any]:
            return self._rows

    class _FakeDb:
        def __init__(self) -> None:
            self.executed_sql: list[str] = []

        async def execute(self, stmt: Any, params: dict[str, Any]) -> _FakeMappingsResult:
            self.executed_sql.append(str(stmt))
            assert params["model_names"] == ["iPhone 16"]
            assert params["has_models"] is True
            return _FakeMappingsResult()

        async def scalars(self, _stmt: Any) -> _FakeScalarRows:
            neighbor = DocumentChunk(
                id=c0_id,
                document_id=doc_id,
                model_name="iPhone 16",
                release_year=2024,
                document_title="iPhone 16 PER",
                page_number=1,
                section_title="Overview",
                chunk_index=0,
                chunk_type="narrative",
                source_url="https://www.apple.com/environment/",
                embedding_input="hdr",
                content="Preceding overview chunk.",
                embedding=[1.0] + [0.0] * 767,
            )
            return _FakeScalarRows([neighbor])

    class _FakeEmbedder:
        async def embed_documents(self, texts: list[str]) -> list[list[float]]:
            return [[1.0] + [0.0] * 767 for _ in texts]

        async def embed_query(self, text: str) -> list[float]:
            assert "recycled aluminum" in text
            return [2.0, 0.0] + [0.0] * 766

    retriever = NeonHybridRetriever(
        embedder=_FakeEmbedder(),
        settings=Settings(app_env="test"),
    )
    db = _FakeDb()
    results = await retriever.hybrid_search(
        db,  # type: ignore[arg-type]
        query_text="recycled aluminum",
        filters=MetadataFilters(model_names=["iPhone 16"]),
    )

    assert len(results) == 2
    assert [r.chunk_index for r in results] == [0, 1]
    assert "Preceding overview chunk." in results[0].content


async def test_query_lca_metrics_uses_parameterized_filters() -> None:
    from app.db.models import ProductLcaMetric
    from tests.fake_session import InMemoryAsyncSession

    db = InMemoryAsyncSession()
    doc_id = uuid4()
    db.add(
        ProductLcaMetric(
            document_id=doc_id,
            model_name="iPhone 16",
            release_year=2024,
            storage_gb=128,
            total_co2e_kg=56.0,
        )
    )
    db.add(
        ProductLcaMetric(
            document_id=doc_id,
            model_name="iPhone 16",
            release_year=2024,
            storage_gb=256,
            total_co2e_kg=62.0,
        )
    )

    class _FakeEmbedder:
        async def embed_documents(self, texts: list[str]) -> list[list[float]]:
            return [[1.0] + [0.0] * 767 for _ in texts]

        async def embed_query(self, text: str) -> list[float]:
            del text
            return [1.0] + [0.0] * 767

    retriever = NeonHybridRetriever(embedder=_FakeEmbedder(), settings=Settings(app_env="test"))
    rows = await retriever.query_lca_metrics(
        db,  # type: ignore[arg-type]
        LcaFilterParams(model_names=["iPhone 16"], storage_gb=128),
    )
    assert len(rows) == 1
    assert rows[0]["total_co2e_kg"] == 56.0
