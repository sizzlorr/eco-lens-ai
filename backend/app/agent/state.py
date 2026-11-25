"""LangGraph AgentState separating persistent session memory from ephemeral turn fields."""

from typing import Any, TypedDict


class AgentState(TypedDict, total=False):
    """Shared graph state persisted via AsyncPostgresSaver per session thread_id."""

    # --- Persistent session state ---
    messages: list[dict[str, Any]]
    running_summary: str
    active_entities: dict[str, Any]

    # --- Ephemeral per-turn state (reset at every turn start, cleared at finalize) ---
    user_input: str
    request_id: str
    user_id: str
    client_ip: str
    canonical_models: list[str]
    intent: str
    rewritten_query: str
    metadata_filters: dict[str, Any]
    needs_chart: bool
    needs_external_tool: bool
    external_tool_hint: str
    country_code: str
    external_url: str | None
    unindexed_models: list[str]
    retrieved_chunks: list[dict[str, Any]]
    lca_rows: list[dict[str, Any]]
    tool_outputs: list[dict[str, Any]]
    relevance_grade: str
    rewrite_count: int
    clarification_question: str | None
    chart_spec: dict[str, Any] | None
    draft_response: str
    final_response: str
    citations: list[dict[str, Any]]
    context_usage: dict[str, Any]
    degraded_notice: str | None


def build_turn_input(
    *,
    user_input: str,
    request_id: str,
    user_id: str,
    client_ip: str,
    canonical_models: list[str],
) -> AgentState:
    """Create initial turn input resetting all ephemeral per-turn context fields."""
    return AgentState(
        user_input=user_input,
        request_id=request_id,
        user_id=user_id,
        client_ip=client_ip,
        canonical_models=canonical_models,
        intent="",
        rewritten_query=user_input,
        metadata_filters={},
        needs_chart=False,
        needs_external_tool=False,
        external_tool_hint="none",
        country_code="de",
        external_url=None,
        unindexed_models=[],
        retrieved_chunks=[],
        lca_rows=[],
        tool_outputs=[],
        relevance_grade="",
        rewrite_count=0,
        clarification_question=None,
        chart_spec=None,
        draft_response="",
        final_response="",
        citations=[],
        context_usage={},
        degraded_notice=None,
    )
