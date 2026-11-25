"""Pydantic schemas and domain exceptions for the Admin PER PDF ingestion pipeline."""

from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field

ChunkType = Literal["narrative", "table", "callout", "endnote"]


class PdfSecurityError(Exception):
    """Raised when an uploaded PDF fails the security & structural validation gate."""

    def __init__(self, reason_code: str, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.reason_code = reason_code
        self.message = message
        self.status_code = status_code


class DuplicateDocumentError(Exception):
    """Raised when an uploaded PDF matches an existing SHA-256 digest in NeonDB."""

    def __init__(self, existing_document_id: UUID, file_sha256: str) -> None:
        super().__init__("Document with identical SHA-256 already exists")
        self.existing_document_id = existing_document_id
        self.file_sha256 = file_sha256


class ValidatedPdfInfo(BaseModel):
    """Metadata produced after a PDF passes the Stage 1 Security Gate."""

    file_sha256: str
    page_count: int
    size_bytes: int


class TrackAPage(BaseModel):
    """Deterministic page-level Markdown and endnotes extracted by PyMuPDF4LLM."""

    page_number: int = Field(ge=1)
    markdown: str
    endnotes: list[str] = Field(default_factory=list)


class ExtractedLcaRow(BaseModel):
    """Normalized LCA metrics per iPhone model and storage tier extracted from an Apple PER."""

    storage_gb: int = Field(ge=1)
    total_co2e_kg: float = Field(ge=0.01)
    production_pct: float | None = Field(default=None, ge=0, le=100)
    transport_pct: float | None = Field(default=None, ge=0, le=100)
    use_pct: float | None = Field(default=None, ge=0, le=100)
    end_of_life_pct: float | None = Field(default=None, ge=0, le=100)
    production_co2e_kg: float | None = Field(default=None, ge=0)
    transport_co2e_kg: float | None = Field(default=None, ge=0)
    use_co2e_kg: float | None = Field(default=None, ge=0)
    end_of_life_co2e_kg: float | None = Field(default=None, ge=0)
    recycled_total_pct: float | None = Field(default=None, ge=0, le=100)
    recycled_aluminum_pct: float | None = Field(default=None, ge=0, le=100)
    recycled_cobalt_pct: float | None = Field(default=None, ge=0, le=100)
    recycled_lithium_pct: float | None = Field(default=None, ge=0, le=100)
    recycled_rare_earths_pct: float | None = Field(default=None, ge=0, le=100)
    recycled_gold_pct: float | None = Field(default=None, ge=0, le=100)
    recycled_tin_pct: float | None = Field(default=None, ge=0, le=100)
    recycled_plastics_pct: float | None = Field(default=None, ge=0, le=100)
    fiber_packaging_pct: float | None = Field(default=None, ge=0, le=100)
    energy_efficiency_notes: str | None = None
    source_page: int | None = Field(default=None, ge=1)


class ExtractedPageSection(BaseModel):
    """Structured section extracted from a single page of an Apple PER PDF."""

    page_number: int = Field(ge=1)
    section_title: str = ""
    section_type: ChunkType = "narrative"
    markdown_content: str


class ExtractedPerDocument(BaseModel):
    """Structured output returned by the Stage 2 Two-Track extraction pass."""

    title: str
    model_name: str
    release_year: int = Field(ge=2007, le=2035)
    lca_metrics: list[ExtractedLcaRow] = Field(default_factory=list)
    sections: list[ExtractedPageSection] = Field(default_factory=list)


class PreparedChunk(BaseModel):
    """Chunk ready for embedding generation and insertion into `document_chunks`."""

    page_number: int = Field(ge=1)
    section_title: str
    chunk_index: int = Field(ge=0)
    chunk_type: ChunkType
    embedding_input: str
    content: str
    token_count: int = Field(ge=1)


class IngestResult(BaseModel):
    """Summary returned after successful PDF ingestion."""

    document_id: UUID
    title: str
    model_name: str
    release_year: int
    page_count: int
    chunks_created: int
    lca_rows_created: int
    file_sha256: str
    status: str
