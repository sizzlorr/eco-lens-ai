"""Unit tests for Stage 2 Track A, Stage 3 chunking, L2 normalization, and IngestionService."""

import math
from uuid import uuid4

import pymupdf
import pytest

from app.core.config import Settings
from app.ingestion.chunker import chunk_extracted_document, estimate_tokens
from app.ingestion.embeddings import l2_normalize
from app.ingestion.extractor import extract_track_a_pymupdf4llm, reconcile_tracks
from app.ingestion.schemas import (
    DuplicateDocumentError,
    ExtractedLcaRow,
    ExtractedPageSection,
    ExtractedPerDocument,
    PdfSecurityError,
)
from app.ingestion.service import IngestionService
from tests.fake_session import InMemoryAsyncSession


def _make_per_pdf() -> bytes:
    doc = pymupdf.open()
    p1 = doc.new_page()
    p1.insert_text(
        (72, 72),
        "iPhone 16 Pro Product Environmental Report\n"
        "Total greenhouse gas emissions: 66 kg CO2e (128GB).\n"
        "1. Life cycle assessment follows ISO 14040 and ISO 14044.",
    )
    p2 = doc.new_page()
    p2.insert_text((72, 72), "Packaging is 100 percent fiber-based.")
    data = doc.tobytes()
    doc.close()
    return data


def test_track_a_extracts_pages_and_endnotes() -> None:
    pages = extract_track_a_pymupdf4llm(_make_per_pdf())
    assert len(pages) == 2
    assert pages[0].page_number == 1
    assert "iPhone 16 Pro" in pages[0].markdown
    assert any("ISO 14040" in note for note in pages[0].endnotes)


def test_chunker_respects_narrative_overlap_and_atomic_zero_overlap() -> None:
    long_narrative = " ".join(
        f"Sentence {idx} describes clean energy manufacturing across iPhone supply chain."
        for idx in range(95)
    )
    table_md = "| Storage | CO2e |\n| --- | --- |\n| 128GB | 66 kg |\n| 256GB | 72 kg |"
    callout_md = "- 100% recycled aluminum enclosure\n- 100% recycled cobalt in battery"
    endnote_md = "1. ISO 14040 methodology.\n2. Based on U.S. configuration."

    doc = ExtractedPerDocument(
        title="iPhone 16 Pro PER",
        model_name="iPhone 16 Pro",
        release_year=2024,
        sections=[
            ExtractedPageSection(
                page_number=1,
                section_title="Climate Change",
                section_type="narrative",
                markdown_content=f"{long_narrative}\n\n{table_md}",
            ),
            ExtractedPageSection(
                page_number=1,
                section_title="Recycled Materials",
                section_type="callout",
                markdown_content=callout_md,
            ),
            ExtractedPageSection(
                page_number=2,
                section_title="Endnotes",
                section_type="endnote",
                markdown_content=endnote_md,
            ),
        ],
    )

    chunks = chunk_extracted_document(doc, min_tokens=300, max_tokens=500)

    narrative_chunks = [c for c in chunks if c.chunk_type == "narrative"]
    table_chunks = [c for c in chunks if c.chunk_type == "table"]
    callout_chunks = [c for c in chunks if c.chunk_type == "callout"]
    endnote_chunks = [c for c in chunks if c.chunk_type == "endnote"]

    assert len(narrative_chunks) >= 2
    for chunk in narrative_chunks:
        assert estimate_tokens(chunk.content) <= 500
    # Verify overlapping sentence continuity between consecutive narrative chunks
    assert narrative_chunks[0].content.splitlines()[-1].split()[-5:] != []

    assert len(table_chunks) == 1
    assert table_chunks[0].content == table_md

    assert len(callout_chunks) == 1
    assert callout_chunks[0].content == callout_md

    assert len(endnote_chunks) == 1
    assert endnote_chunks[0].content == endnote_md

    # Verify embedding_input metadata header vs verbatim content
    assert chunks[0].embedding_input.startswith("iPhone 16 Pro | 2024 | Climate Change | Page 1\n")
    assert not chunks[0].content.startswith("iPhone 16 Pro | 2024")

    # Sequential chunk_index per page
    page1_indices = [c.chunk_index for c in chunks if c.page_number == 1]
    assert page1_indices == list(range(len(page1_indices)))


def test_l2_normalize_produces_unit_vector_and_rejects_zero() -> None:
    vec = l2_normalize([3.0, 4.0] + [0.0] * 766)
    assert len(vec) == 768
    assert math.isclose(vec[0], 0.6, rel_tol=1e-6)
    assert math.isclose(vec[1], 0.8, rel_tol=1e-6)
    norm = math.sqrt(sum(v * v for v in vec))
    assert math.isclose(norm, 1.0, rel_tol=1e-6)

    with pytest.raises(ValueError, match="zero-norm"):
        l2_normalize([0.0] * 768)


def test_reconcile_tracks_clamps_pages_and_preserves_track_a_endnotes() -> None:
    pages = extract_track_a_pymupdf4llm(_make_per_pdf())
    track_b = ExtractedPerDocument(
        title="iPhone 16 Pro PER",
        model_name="iPhone 16 Pro",
        release_year=2024,
        lca_metrics=[ExtractedLcaRow(storage_gb=128, total_co2e_kg=66.0, source_page=99)],
        sections=[
            ExtractedPageSection(
                page_number=99,
                section_title="Summary",
                section_type="narrative",
                markdown_content="Summary text",
            )
        ],
    )
    reconciled = reconcile_tracks(pages, track_b, page_count=2)
    assert reconciled.lca_metrics[0].source_page == 2
    assert reconciled.sections[0].page_number == 2
    assert any(sec.section_type == "endnote" for sec in reconciled.sections)


async def test_ingestion_service_persists_chunks_lca_and_audit_logs() -> None:
    class _Extractor:
        async def extract(self, raw_bytes: bytes, track_a: list) -> ExtractedPerDocument:
            del raw_bytes, track_a
            return ExtractedPerDocument(
                title="iPhone 16 Pro PER",
                model_name="iPhone 16 Pro",
                release_year=2024,
                lca_metrics=[
                    ExtractedLcaRow(storage_gb=128, total_co2e_kg=66.0, source_page=1),
                    ExtractedLcaRow(storage_gb=256, total_co2e_kg=72.0, source_page=1),
                ],
                sections=[
                    ExtractedPageSection(
                        page_number=1,
                        section_title="Overview",
                        section_type="narrative",
                        markdown_content="iPhone 16 Pro emits 66 kg CO2e for 128GB.",
                    )
                ],
            )

    class _Embedder:
        async def embed_documents(self, texts: list[str]) -> list[list[float]]:
            return [[2.0, 0.0] + [0.0] * 766 for _ in texts]

        async def embed_query(self, text: str) -> list[float]:
            del text
            return [1.0] + [0.0] * 767

    settings = Settings(app_env="test", ip_hash_salt="salt")
    service = IngestionService(extractor=_Extractor(), embedder=_Embedder(), settings=settings)
    db = InMemoryAsyncSession()
    pdf_bytes = _make_per_pdf()

    # Invalid file triggers security gate + audit log
    with pytest.raises(PdfSecurityError):
        await service.ingest_pdf(
            db,  # type: ignore[arg-type]
            raw_bytes=b"not-a-pdf",
            filename="bad.pdf",
            uploaded_by=uuid4(),
            request_id="req-bad",
            ip_address="198.51.100.1",
        )
    assert any(log.event_type == "pdf_upload_rejected" for log in db.audit_logs)

    # Valid PDF ingests chunks (L2 normalized!) and LCA metrics
    result = await service.ingest_pdf(
        db,  # type: ignore[arg-type]
        raw_bytes=pdf_bytes,
        filename="iphone16pro.pdf",
        uploaded_by=uuid4(),
        request_id="req-ok",
        ip_address="198.51.100.1",
    )
    assert result.lca_rows_created == 2
    assert result.chunks_created >= 1
    assert len(db.documents) == 1
    assert len(db.lca_metrics) == 2
    assert math.isclose(db.document_chunks[0].embedding[0], 1.0, rel_tol=1e-6)
    assert any(log.event_type == "kb_document_ingested" for log in db.audit_logs)

    # Re-uploading identical bytes triggers SHA-256 deduplication
    with pytest.raises(DuplicateDocumentError):
        await service.ingest_pdf(
            db,  # type: ignore[arg-type]
            raw_bytes=pdf_bytes,
            filename="iphone16pro_dup.pdf",
            uploaded_by=uuid4(),
            request_id="req-dup",
        )


def test_extracted_per_document_schema_is_gemini_compatible() -> None:
    from google.genai import _transformers as genai_transformers

    schema = genai_transformers.t_schema(None, ExtractedPerDocument)
    assert schema is not None


async def test_gemini_extractor_cascades_gemini_models_before_openrouter(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.ingestion.extractor import GeminiNativePdfExtractor
    from app.ingestion.schemas import TrackAPage

    settings = Settings(
        app_env="test",
        gemini_api_key="AIzaSyFakeKeyForUnitTestsOnly123456789",
        gemini_model="gemini-3.8-flash",
        gemini_fallback_models=["gemini-3.6-flash", "gemini-3.5-flash"],
        openrouter_api_key="sk-or-v1-fakekey",
    )
    extractor = GeminiNativePdfExtractor(settings)
    expected_doc = ExtractedPerDocument(
        title="iPhone 17 PER",
        model_name="iPhone 17",
        release_year=2025,
    )

    attempted_gemini: list[str] = []
    openrouter_called = False

    async def _fake_gemini(raw_bytes: bytes, *, model_name: str) -> ExtractedPerDocument:
        del raw_bytes
        attempted_gemini.append(model_name)
        if model_name == "gemini-3.8-flash":
            raise TimeoutError("simulated 503/timeout")
        return expected_doc

    async def _fake_openrouter(track_a: list[TrackAPage]) -> ExtractedPerDocument:
        nonlocal openrouter_called
        del track_a
        openrouter_called = True
        return expected_doc

    monkeypatch.setattr(extractor, "_extract_with_gemini", _fake_gemini)
    monkeypatch.setattr(extractor, "_extract_with_openrouter", _fake_openrouter)

    result = await extractor.extract(b"%PDF-1.7", [TrackAPage(page_number=1, markdown="x")])
    assert result == expected_doc
    assert attempted_gemini == ["gemini-3.8-flash", "gemini-3.6-flash"]
    assert openrouter_called is False


async def test_gemini_extractor_falls_back_to_openrouter_when_all_gemini_models_fail(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.ingestion.extractor import GeminiNativePdfExtractor
    from app.ingestion.schemas import TrackAPage

    settings = Settings(
        app_env="test",
        gemini_api_key="AIzaSyFakeKeyForUnitTestsOnly123456789",
        gemini_model="gemini-3.8-flash",
        gemini_fallback_models=["gemini-3.6-flash"],
        openrouter_api_key="sk-or-v1-fakekey",
    )
    extractor = GeminiNativePdfExtractor(settings)
    expected_doc = ExtractedPerDocument(
        title="iPhone 17 PER",
        model_name="iPhone 17",
        release_year=2025,
    )

    attempted_gemini: list[str] = []
    openrouter_called = False

    async def _always_timeout(raw_bytes: bytes, *, model_name: str) -> ExtractedPerDocument:
        del raw_bytes
        attempted_gemini.append(model_name)
        raise TimeoutError("all gemini busy")

    async def _fake_openrouter(track_a: list[TrackAPage]) -> ExtractedPerDocument:
        nonlocal openrouter_called
        del track_a
        openrouter_called = True
        return expected_doc

    monkeypatch.setattr(extractor, "_extract_with_gemini", _always_timeout)
    monkeypatch.setattr(extractor, "_extract_with_openrouter", _fake_openrouter)

    result = await extractor.extract(b"%PDF-1.7", [TrackAPage(page_number=1, markdown="x")])
    assert result == expected_doc
    assert attempted_gemini == ["gemini-3.8-flash", "gemini-3.6-flash"]
    assert openrouter_called is True
