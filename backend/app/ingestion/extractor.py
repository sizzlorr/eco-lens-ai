"""Stage 2 Two-Track PDF Extraction (PyMuPDF4LLM + gemini-3.8-flash native PDF pass)."""

import asyncio
import json
import re
from typing import Any, Protocol

import httpx
import pymupdf
import pymupdf4llm
from google import genai
from google.genai import errors as genai_errors
from google.genai import types as genai_types

from app.agent.llm import (
    extract_json_payload,
    extract_openrouter_message_text,
    supports_thinking_budget_zero,
)
from app.core.config import Settings
from app.core.logging import get_logger
from app.ingestion.schemas import (
    ExtractedPageSection,
    ExtractedPerDocument,
    TrackAPage,
)

logger = get_logger(__name__)

_ENDNOTE_LINE_RE = re.compile(r"^\s*([1-8])(?:[.)]|\s)\s+(.+)$", re.MULTILINE)

_EXTRACTION_PROMPT = """
You are extracting structured sustainability and Life Cycle Assessment (LCA) data
from an official Apple Product Environmental Report (PER) PDF.

Return strictly valid JSON matching the schema:
1. Identify the exact product `model_name` (e.g. "iPhone 16 Pro"),
   `release_year` (4-digit integer), and `title`.
2. Extract all `lca_metrics` rows across every reported storage tier
   (`storage_gb` in GB, e.g. 128, 256, 512, 1024), including total kg CO2e,
   lifecycle phase shares/kg (production, transport, use, end-of-life),
   recycled material percentages (total, aluminum, cobalt, lithium, rare earths,
   gold, tin, plastics), fiber packaging %, energy efficiency notes, and
   `source_page`.
3. Extract clean page-anchored `sections` (`page_number` 1-indexed) preserving
   Markdown tables (`section_type="table"`), multi-column material/packaging
   callout grids (`section_type="callout"`), numbered endnotes 1-8
   (`section_type="endnote"`), and narrative paragraphs
   (`section_type="narrative"`). Never summarize away verbatim numbers or footnotes.
   Write units and chemical formulas as plain text (e.g., kg CO2e, CO2);
   never use LaTeX or $...$ math notation.
""".strip()


def extract_track_a_pymupdf4llm(raw_bytes: bytes) -> list[TrackAPage]:
    """Track A: deterministic page-level Markdown and endnote extraction via PyMuPDF4LLM."""
    with pymupdf.open(stream=raw_bytes, filetype="pdf") as doc:
        raw_chunks: list[dict[str, Any]] = pymupdf4llm.to_markdown(
            doc,
            page_chunks=True,
            write_images=False,
        )

    pages: list[TrackAPage] = []
    for idx, chunk in enumerate(raw_chunks, start=1):
        metadata = chunk.get("metadata") or {}
        page_num = int(metadata.get("page_number") or idx)
        markdown = str(chunk.get("text") or "").strip()
        endnotes = [
            f"{match.group(1)}. {match.group(2).strip()}"
            for match in _ENDNOTE_LINE_RE.finditer(markdown)
        ]
        pages.append(TrackAPage(page_number=page_num, markdown=markdown, endnotes=endnotes))
    return pages


class PdfExtractor(Protocol):
    """Protocol for Track B structured PER PDF extractors."""

    async def extract(self, raw_bytes: bytes, track_a: list[TrackAPage]) -> ExtractedPerDocument:
        """Extract structured LCA metrics and page-anchored sections."""
        ...


class GeminiNativePdfExtractor:
    """Native-PDF Gemini Pydantic extraction pass with Gemini-model and OpenRouter fallbacks."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    async def extract(self, raw_bytes: bytes, track_a: list[TrackAPage]) -> ExtractedPerDocument:
        if self._settings.gemini_api_key:
            candidates = list(
                dict.fromkeys([self._settings.gemini_model, *self._settings.gemini_fallback_models])
            )
            last_exc: Exception | None = None
            for model_name in candidates:
                try:
                    return await self._extract_with_gemini(raw_bytes, model_name=model_name)
                except (TimeoutError, genai_errors.APIError) as exc:
                    status_code = getattr(exc, "code", None)
                    is_retryable = isinstance(exc, TimeoutError) or status_code in (
                        400,
                        429,
                        500,
                        502,
                        503,
                        504,
                    )
                    if not is_retryable:
                        raise
                    last_exc = exc
                    logger.warning(
                        "gemini_model_retry_fallback",
                        model=model_name,
                        status_code=status_code,
                        error_type=type(exc).__name__,
                    )

            if self._settings.openrouter_api_key:
                logger.warning(
                    "gemini_extraction_fallback_openrouter",
                    tried_models=candidates,
                    error_type=type(last_exc).__name__ if last_exc else "UnknownError",
                )
                return await self._extract_with_openrouter(track_a)
            if last_exc is not None:
                raise last_exc

        if self._settings.openrouter_api_key:
            return await self._extract_with_openrouter(track_a)

        raise RuntimeError(
            "Neither GEMINI_API_KEY nor OPENROUTER_API_KEY is configured for extraction"
        )

    async def _extract_with_gemini(
        self, raw_bytes: bytes, *, model_name: str
    ) -> ExtractedPerDocument:
        client = genai.Client(api_key=self._settings.gemini_api_key)
        pdf_part = genai_types.Part.from_bytes(data=raw_bytes, mime_type="application/pdf")
        prompt_part = genai_types.Part.from_text(text=_EXTRACTION_PROMPT)
        content = genai_types.Content(role="user", parts=[pdf_part, prompt_part])
        thinking_attempts = [True, False] if supports_thinking_budget_zero(model_name) else [False]
        for attempt_idx, use_thinking in enumerate(thinking_attempts):
            config = genai_types.GenerateContentConfig(
                response_mime_type="application/json",
                response_schema=ExtractedPerDocument,
                temperature=0.0,
                thinking_config=(
                    genai_types.ThinkingConfig(thinking_budget=0) if use_thinking else None
                ),
            )
            try:
                response = await asyncio.wait_for(
                    client.aio.models.generate_content(
                        model=model_name,
                        contents=[content],
                        config=config,
                    ),
                    timeout=self._settings.llm_timeout_seconds,
                )
                parsed = getattr(response, "parsed", None)
                if isinstance(parsed, ExtractedPerDocument):
                    return parsed
                text = getattr(response, "text", None) or ""
                return ExtractedPerDocument.model_validate_json(extract_json_payload(text))
            except genai_errors.APIError as exc:
                status_code = getattr(exc, "code", None)
                if status_code == 400 and use_thinking and attempt_idx + 1 < len(thinking_attempts):
                    logger.warning(
                        "gemini_extraction_retry_without_thinking",
                        model=model_name,
                        status_code=status_code,
                    )
                    continue
                raise
        raise RuntimeError(f"Gemini extraction exhausted thinking attempts for {model_name}")

    async def _extract_with_openrouter(self, track_a: list[TrackAPage]) -> ExtractedPerDocument:
        combined_pages = "\n\n".join(
            f"--- PAGE {page.page_number} ---\n{page.markdown}" for page in track_a
        )
        schema_json = json.dumps(ExtractedPerDocument.model_json_schema())
        payload = {
            "model": self._settings.openrouter_model,
            "temperature": 0.0,
            "response_format": {"type": "json_object"},
            "messages": [
                {
                    "role": "system",
                    "content": (f"{_EXTRACTION_PROMPT}\n\nJSON Schema:\n{schema_json}"),
                },
                {
                    "role": "user",
                    "content": f"Extract data from these Apple PER pages:\n\n{combined_pages}",
                },
            ],
        }
        headers = {
            "Authorization": f"Bearer {self._settings.openrouter_api_key}",
            "Content-Type": "application/json",
        }
        async with httpx.AsyncClient(timeout=self._settings.llm_timeout_seconds) as client:
            resp = await client.post(
                f"{self._settings.openrouter_base_url.rstrip('/')}/chat/completions",
                headers=headers,
                json=payload,
            )
            resp.raise_for_status()
            data = resp.json()

        content = extract_openrouter_message_text(data)
        return ExtractedPerDocument.model_validate_json(extract_json_payload(content))


def reconcile_tracks(
    track_a: list[TrackAPage],
    track_b: ExtractedPerDocument,
    page_count: int,
) -> ExtractedPerDocument:
    """Anchor Track B sections/metrics against deterministic Track A page numbers and endnotes."""
    clamped_sections: list[ExtractedPageSection] = []
    for section in track_b.sections:
        content = section.markdown_content.strip()
        if not content:
            continue
        clamped_sections.append(
            ExtractedPageSection(
                page_number=min(max(section.page_number, 1), page_count),
                section_title=section.section_title.strip(),
                section_type=section.section_type,
                markdown_content=content,
            )
        )

    if not clamped_sections:
        for page in track_a:
            if page.markdown.strip():
                clamped_sections.append(
                    ExtractedPageSection(
                        page_number=min(max(page.page_number, 1), page_count),
                        section_title=f"Page {page.page_number}",
                        section_type="narrative",
                        markdown_content=page.markdown.strip(),
                    )
                )

    existing_endnote_text = "\n".join(
        sec.markdown_content for sec in clamped_sections if sec.section_type == "endnote"
    )
    for page in track_a:
        missing_notes = [note for note in page.endnotes if note not in existing_endnote_text]
        if missing_notes:
            clamped_sections.append(
                ExtractedPageSection(
                    page_number=min(max(page.page_number, 1), page_count),
                    section_title="Endnotes",
                    section_type="endnote",
                    markdown_content="\n".join(missing_notes),
                )
            )

    clamped_metrics = []
    for metric in track_b.lca_metrics:
        update: dict[str, Any] = {}
        if metric.source_page is not None:
            update["source_page"] = min(max(metric.source_page, 1), page_count)
        clamped_metrics.append(metric.model_copy(update=update))

    return track_b.model_copy(
        update={
            "sections": clamped_sections,
            "lca_metrics": clamped_metrics,
        }
    )
