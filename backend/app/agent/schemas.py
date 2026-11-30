"""Pydantic schemas for the 7-node LangGraph agent, charts, citations, and chat SSE API."""

from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, Field

IntentType = Literal[
    "single_model_rag",
    "cross_model_chart",
    "external_tool",
    "hybrid",
    "clarify_storage",
    "out_of_scope",
]

MetricFocus = Literal[
    "total_co2e",
    "lifecycle",
    "production",
    "transport",
    "use",
    "end_of_life",
    "recycled",
    "packaging",
    "general",
]
StorageSelection = Literal["all", "max", "min"]


class MetadataFilters(BaseModel):
    """Typed metadata filters extracted by classify_intent (never raw SQL)."""

    model_names: list[str] = Field(default_factory=list)
    release_years: list[int] = Field(default_factory=list)
    storage_gb: int | None = Field(default=None, ge=1)
    metric_focus: MetricFocus = "general"
    storage_selection: StorageSelection = "all"


class IntentClassification(BaseModel):
    """Structured output produced by the classify_intent node."""

    intent: IntentType
    rewritten_query: str
    filters: MetadataFilters = Field(default_factory=MetadataFilters)
    needs_chart: bool = False
    needs_external_tool: bool = False
    external_tool_hint: Literal[
        "none",
        "apple_environment",
        "eu_grid_renewables",
        "open_meteo_air_quality",
        "open_meteo_solar",
    ] = "none"
    country_code: str = "de"
    external_url: str | None = None
    clarification_reason: str | None = None


class RelevanceGrade(BaseModel):
    """Structured output produced by the grade_relevance node."""

    grade: Literal["sufficient", "rewrite", "clarify_storage", "insufficient"]
    refined_query: str | None = None
    missing_storage_tier: bool = False
    reasoning: str = ""


class CitationItem(BaseModel):
    """Structured source citation mapped to numbered inline markers [1], [2], etc."""

    index: int = Field(ge=1)
    document_title: str
    model_name: str
    release_year: int
    page_number: int = Field(ge=1)
    section_title: str
    snippet: str
    source_url: str | None = None


class ChartDataset(BaseModel):
    """Single data series inside a Recharts-compatible ChartSpec."""

    label: str
    data: list[float]


class ChartSpec(BaseModel):
    """Validated Recharts JSON specification emitted by build_chart_spec."""

    chart_type: Literal["bar", "grouped_bar", "stacked_bar", "line"]
    title: str
    unit: str
    labels: list[str]
    datasets: list[ChartDataset]


class ContextUsage(BaseModel):
    """Per-turn token budget utilization emitted as `context_usage` SSE event."""

    history_tokens: int = Field(ge=0)
    rag_tokens: int = Field(ge=0)
    tool_tokens: int = Field(ge=0)
    output_tokens: int = Field(ge=0)
    total_tokens: int = Field(ge=0)
    budget_tokens: int = Field(ge=1)
    fill_pct: float = Field(ge=0.0, le=100.0)


class LcaFilterParams(BaseModel):
    """Strictly typed filter parameters for parameterized product_lca_metrics queries."""

    model_names: list[str] = Field(default_factory=list)
    release_years: list[int] = Field(default_factory=list)
    storage_gb: int | None = Field(default=None, ge=1)


class ChatStreamRequest(BaseModel):
    """Request payload for POST /api/v1/chat/stream (capped at 2,000 chars)."""

    message: str = Field(min_length=1, max_length=2000)
    thread_id: UUID | None = None


class ChatMessageView(BaseModel):
    """Persisted user or assistant turn returned by session endpoints."""

    role: Literal["user", "assistant"]
    content: str
    created_at: str
    citations: list[CitationItem] = Field(default_factory=list)
    chart_spec: ChartSpec | None = None


class SessionResponse(BaseModel):
    """Active user chat session snapshot."""

    thread_id: UUID
    messages: list[ChatMessageView] = Field(default_factory=list)
    running_summary: str = ""
    active_entities: dict[str, Any] = Field(default_factory=dict)
    context_usage: ContextUsage | None = None
