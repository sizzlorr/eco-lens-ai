"""Sliding-window history, rolling summary triggers, and per-turn token budgeting."""

from typing import Any

from app.agent.schemas import ContextUsage
from app.ingestion.chunker import estimate_tokens

MAX_HISTORY_TOKENS = 2500
MAX_RAG_TOKENS = 3500
MAX_TOOL_TOKENS = 1500
MAX_OUTPUT_TOKENS = 2000
TOTAL_TURN_BUDGET = MAX_HISTORY_TOKENS + MAX_RAG_TOKENS + MAX_TOOL_TOKENS + MAX_OUTPUT_TOKENS

VERBATIM_WINDOW_MESSAGES = 6
SUMMARY_TRIGGER_MESSAGES = 8
SUMMARY_COMPRESSION_INTERVAL_MESSAGES = 4


def select_history_window(
    messages: list[dict[str, Any]],
    running_summary: str,
    *,
    max_tokens: int = MAX_HISTORY_TOKENS,
    window_size: int = VERBATIM_WINDOW_MESSAGES,
) -> tuple[str, int]:
    """Build the history prompt string using running_summary + last 6 messages within budget."""
    recent = messages[-window_size:] if window_size > 0 else []
    summary_block = (
        f"Conversation summary:\n{running_summary.strip()}" if running_summary.strip() else ""
    )
    summary_tokens = estimate_tokens(summary_block)

    kept_lines: list[str] = []
    used_tokens = summary_tokens

    # Walk newest-to-oldest so most recent turns are always prioritized.
    for msg in reversed(recent):
        role = str(msg.get("role", "user")).upper()
        content = str(msg.get("content", "")).strip()
        line = f"{role}: {content}"
        line_tokens = estimate_tokens(line)
        if kept_lines and used_tokens + line_tokens > max_tokens:
            break
        if not kept_lines and used_tokens + line_tokens > max_tokens:
            # Truncate single oversized turn conservatively to fit budget.
            words = line.split()
            allowed_words = max(16, int((max_tokens - summary_tokens) * 0.75))
            line = " ".join(words[:allowed_words])
            line_tokens = estimate_tokens(line)
        kept_lines.append(line)
        used_tokens += line_tokens

    kept_lines.reverse()
    parts = [p for p in [summary_block, *kept_lines] if p]
    return "\n".join(parts), used_tokens


def trim_chunks_to_budget(
    chunks: list[dict[str, Any]],
    *,
    max_tokens: int = MAX_RAG_TOKENS,
) -> tuple[list[dict[str, Any]], int]:
    """Keep highest-ranked RAG chunks within the 3,500-token RAG budget."""
    selected: list[dict[str, Any]] = []
    used_tokens = 0
    for chunk in chunks:
        text = str(chunk.get("content", ""))
        tokens = estimate_tokens(text)
        if selected and used_tokens + tokens > max_tokens:
            break
        selected.append(chunk)
        used_tokens += tokens
    return selected, used_tokens


def trim_tools_to_budget(
    tool_outputs: list[dict[str, Any]],
    *,
    max_tokens: int = MAX_TOOL_TOKENS,
) -> tuple[list[dict[str, Any]], int]:
    """Keep external tool outputs within the 1,500-token tool budget."""
    selected: list[dict[str, Any]] = []
    used_tokens = 0
    for item in tool_outputs:
        text = str(item.get("content", "") or item.get("summary", ""))
        tokens = estimate_tokens(text)
        if selected and used_tokens + tokens > max_tokens:
            break
        selected.append(item)
        used_tokens += tokens
    return selected, used_tokens


def should_compress_summary(
    messages: list[dict[str, Any]],
    *,
    running_summary: str = "",
    trigger_messages: int = SUMMARY_TRIGGER_MESSAGES,
    compression_interval: int = SUMMARY_COMPRESSION_INTERVAL_MESSAGES,
    max_history_tokens: int = MAX_HISTORY_TOKENS,
) -> bool:
    """Return True when history crosses threshold or hits the periodic compression interval."""
    if len(messages) > trigger_messages:
        if not running_summary.strip():
            return True
        return (len(messages) - (trigger_messages + 2)) % compression_interval == 0
    total = sum(estimate_tokens(str(m.get("content", ""))) for m in messages)
    return total > max_history_tokens


def compute_context_usage(
    *,
    history_tokens: int,
    rag_tokens: int,
    tool_tokens: int,
    output_tokens: int,
    budget_tokens: int = TOTAL_TURN_BUDGET,
) -> ContextUsage:
    """Compute ContextUsage payload for the frontend Live Context Fill Indicator."""
    total = history_tokens + rag_tokens + tool_tokens + output_tokens
    fill_pct = min(100.0, round((total / max(1, budget_tokens)) * 100.0, 1))
    return ContextUsage(
        history_tokens=history_tokens,
        rag_tokens=rag_tokens,
        tool_tokens=tool_tokens,
        output_tokens=output_tokens,
        total_tokens=total,
        budget_tokens=budget_tokens,
        fill_pct=fill_pct,
    )
