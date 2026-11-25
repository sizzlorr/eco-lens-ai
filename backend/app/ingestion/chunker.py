"""Stage 3 Semantic & Atomic Chunking for Apple PER documents."""

import re
from collections import defaultdict

from app.ingestion.schemas import (
    ChunkType,
    ExtractedPageSection,
    ExtractedPerDocument,
    PreparedChunk,
)

_TOKEN_RE = re.compile(r"\w+|[^\w\s]", re.UNICODE)
_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?])\s+")


def estimate_tokens(text: str) -> int:
    """Estimate token count deterministically without external tokenizer downloads."""
    return max(1, len(_TOKEN_RE.findall(text))) if text.strip() else 0


def format_embedding_input(
    *,
    model_name: str,
    release_year: int,
    section_title: str,
    page_number: int,
    content: str,
) -> str:
    """Prepend metadata header to chunk content exclusively for embedding generation."""
    clean_section = section_title.strip() or "Overview"
    return f"{model_name} | {release_year} | {clean_section} | Page {page_number}\n{content}"


def _split_narrative_and_tables(text: str) -> list[tuple[ChunkType, str]]:
    """Separate embedded Markdown tables from narrative prose so tables stay atomic."""
    lines = text.splitlines()
    segments: list[tuple[ChunkType, str]] = []
    buffer: list[str] = []
    in_table = False

    def _flush() -> None:
        nonlocal buffer
        joined = "\n".join(buffer).strip()
        if joined:
            segments.append(("table" if in_table else "narrative", joined))
        buffer = []

    for line in lines:
        is_table_line = line.lstrip().startswith("|") and "|" in line.lstrip()[1:]
        if is_table_line != in_table:
            _flush()
            in_table = is_table_line
        buffer.append(line)

    _flush()
    return segments


def _split_sentences_or_words(text: str, max_tokens: int) -> list[str]:
    """Split a long paragraph into sentence-aligned units bounded by max_tokens."""
    units: list[str] = []
    for sentence in _SENTENCE_SPLIT_RE.split(text.strip()):
        sentence = sentence.strip()
        if not sentence:
            continue
        if estimate_tokens(sentence) <= max_tokens:
            units.append(sentence)
        else:
            words = sentence.split()
            current: list[str] = []
            for word in words:
                candidate = " ".join([*current, word])
                if current and estimate_tokens(candidate) > max_tokens:
                    units.append(" ".join(current))
                    current = [word]
                else:
                    current.append(word)
            if current:
                units.append(" ".join(current))
    return units


def _chunk_narrative_text(
    text: str,
    *,
    min_tokens: int = 300,
    max_tokens: int = 500,
    overlap_ratio: float = 0.125,
) -> list[str]:
    """Chunk narrative prose into 300-500 token chunks with ~10-15% trailing overlap."""
    if estimate_tokens(text) <= max_tokens:
        return [text.strip()] if text.strip() else []

    paragraphs = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]
    units: list[str] = []
    for para in paragraphs:
        if estimate_tokens(para) <= max_tokens:
            units.append(para)
        else:
            units.extend(_split_sentences_or_words(para, max_tokens=max_tokens))

    chunks: list[str] = []
    overlap_target = max(1, int(max_tokens * overlap_ratio))
    idx = 0

    while idx < len(units):
        selected: list[str] = []
        current_tokens = 0
        end_idx = idx

        while end_idx < len(units):
            unit = units[end_idx]
            unit_tokens = estimate_tokens(unit)
            if selected and current_tokens + unit_tokens > max_tokens:
                break
            selected.append(unit)
            current_tokens += unit_tokens
            end_idx += 1
            if current_tokens >= min_tokens and end_idx < len(units):
                next_tokens = estimate_tokens(units[end_idx])
                if current_tokens + next_tokens > max_tokens:
                    break

        chunks.append("\n\n".join(selected).strip())
        if end_idx >= len(units):
            break

        # Step backward to retain ~10-15% overlap without getting stuck on a single unit.
        overlap_tokens = 0
        next_start = end_idx
        while next_start > idx + 1:
            candidate_tokens = estimate_tokens(units[next_start - 1])
            if overlap_tokens + candidate_tokens > overlap_target:
                break
            next_start -= 1
            overlap_tokens += candidate_tokens
        idx = max(idx + 1, next_start)

    return chunks


def chunk_extracted_document(
    doc: ExtractedPerDocument,
    *,
    min_tokens: int = 300,
    max_tokens: int = 500,
    overlap_ratio: float = 0.125,
) -> list[PreparedChunk]:
    """Build semantic narrative chunks (10-15% overlap) and atomic 0-overlap chunks."""
    page_counters: dict[int, int] = defaultdict(int)
    prepared: list[PreparedChunk] = []

    def _emit(section: ExtractedPageSection, chunk_type: ChunkType, content: str) -> None:
        clean_content = content.strip()
        if not clean_content:
            return
        page_num = section.page_number
        chunk_idx = page_counters[page_num]
        page_counters[page_num] += 1
        section_title = section.section_title.strip() or f"Page {page_num}"
        prepared.append(
            PreparedChunk(
                page_number=page_num,
                section_title=section_title,
                chunk_index=chunk_idx,
                chunk_type=chunk_type,
                embedding_input=format_embedding_input(
                    model_name=doc.model_name,
                    release_year=doc.release_year,
                    section_title=section_title,
                    page_number=page_num,
                    content=clean_content,
                ),
                content=clean_content,
                token_count=estimate_tokens(clean_content),
            )
        )

    for section in doc.sections:
        if section.section_type in {"table", "callout", "endnote"}:
            # Atomic 0-overlap preservation for tables, callout grids, and numbered endnotes.
            _emit(section, section.section_type, section.markdown_content)
            continue

        for seg_type, seg_text in _split_narrative_and_tables(section.markdown_content):
            if seg_type == "table":
                _emit(section, "table", seg_text)
            else:
                for piece in _chunk_narrative_text(
                    seg_text,
                    min_tokens=min_tokens,
                    max_tokens=max_tokens,
                    overlap_ratio=overlap_ratio,
                ):
                    _emit(section, "narrative", piece)

    return prepared
