"""Inline numbered citation context builder and post-generation citation alignment."""

import re
from typing import Any

from app.agent.schemas import CitationItem

_CITATION_MARKER_RE = re.compile(r"\[(\d+(?:\s*,\s*\d+)*)\]")
_TRAILING_INCOMPLETE_TAG_RE = re.compile(r"<[^>]*$")


def _truncate_snippet(content: str, max_chars: int = 380) -> str:
    """Truncate a chunk snippet cleanly on a word boundary without leaving partial tags."""
    if len(content) <= max_chars:
        return content
    head = _TRAILING_INCOMPLETE_TAG_RE.sub("", content[:max_chars]).rstrip()
    last_space = head.rfind(" ")
    if last_space >= max_chars // 2:
        head = head[:last_space].rstrip()
    return f"{head}..."


def build_numbered_source_context(
    chunks: list[dict[str, Any]],
    lca_rows: list[dict[str, Any]],
) -> tuple[str, list[CitationItem]]:
    """Format retrieved chunks as [1], [2]... source blocks and produce CitationItem metadata."""
    citations: list[CitationItem] = []
    source_blocks: list[str] = []

    for idx, chunk in enumerate(chunks, start=1):
        content = str(chunk.get("content", "")).strip()
        snippet = _truncate_snippet(content)

        citation = CitationItem(
            index=idx,
            document_title=str(chunk.get("document_title", "Apple PER")),
            model_name=str(chunk.get("model_name", "iPhone")),
            release_year=int(chunk.get("release_year", 2024)),
            page_number=int(chunk.get("page_number", 1)),
            section_title=str(chunk.get("section_title", "")),
            snippet=snippet,
            source_url=chunk.get("source_url"),
        )
        citations.append(citation)
        source_blocks.append(
            f"[{idx}] {citation.document_title} | {citation.model_name} ({citation.release_year}) "
            f"| Page {citation.page_number} | {citation.section_title}\n{content}"
        )

    if lca_rows:
        lca_lines = [
            f"- {row['model_name']} ({row['storage_gb']}GB, {row['release_year']}): "
            f"total={row['total_co2e_kg']} kg CO2e, "
            f"production={row.get('production_pct')}%, transport={row.get('transport_pct')}%, "
            f"use={row.get('use_pct')}%, eol={row.get('end_of_life_pct')}%, "
            f"recycled_total={row.get('recycled_total_pct')}%, "
            f"fiber_packaging={row.get('fiber_packaging_pct')}% (page {row.get('source_page')})"
            for row in lca_rows
        ]
        source_blocks.append("STRUCTURED_LCA_METRICS:\n" + "\n".join(lca_lines))

    return "\n\n".join(source_blocks), citations


def align_and_filter_citations(
    response_text: str,
    candidate_citations: list[CitationItem],
) -> tuple[str, list[CitationItem]]:
    """Strip invalid [n] markers and return only citations referenced in response_text."""
    by_index = {c.index: c for c in candidate_citations}
    referenced_order: list[int] = []

    def _replace(match: re.Match[str]) -> str:
        raw_indices = [int(part.strip()) for part in match.group(1).split(",")]
        valid_indices: list[int] = []
        for idx in raw_indices:
            if idx not in by_index:
                continue
            if idx not in valid_indices:
                valid_indices.append(idx)
            if idx not in referenced_order:
                referenced_order.append(idx)
        if not valid_indices:
            return ""
        return "".join(f"[{idx}]" for idx in valid_indices)

    cleaned = _CITATION_MARKER_RE.sub(_replace, response_text)
    cleaned = re.sub(r"[ \t]{2,}", " ", cleaned).strip()
    referenced_items = [by_index[idx] for idx in sorted(referenced_order)]
    return cleaned, referenced_items
