export type LangGraphNodeId =
  | "classify_intent"
  | "retrieve_context"
  | "grade_relevance"
  | "execute_tools"
  | "build_chart_spec"
  | "generate_response"
  | "validate_and_finalize";

export type GraphNodeStatus =
  | "idle"
  | "active"
  | "completed"
  | "rewriting"
  | "tool_calling"
  | "error";

export interface NodeRuntimeState {
  status: GraphNodeStatus;
  latencyMs?: number;
  stateDiff?: Record<string, unknown>;
  toolSummary?: string;
}

export interface GraphSnapshot {
  nodes: Record<LangGraphNodeId, NodeRuntimeState>;
  activeNodeId: LangGraphNodeId | null;
  rewriteCount: number;
  toolName?: string;
  toolStatus?: "ok" | "blocked" | "error";
  usedChart: boolean;
  usedTools: boolean;
}

export function createInitialGraphSnapshot(): GraphSnapshot {
  return {
    nodes: {
      classify_intent: { status: "idle" },
      retrieve_context: { status: "idle" },
      grade_relevance: { status: "idle" },
      execute_tools: { status: "idle" },
      build_chart_spec: { status: "idle" },
      generate_response: { status: "idle" },
      validate_and_finalize: { status: "idle" },
    },
    activeNodeId: null,
    rewriteCount: 0,
    usedChart: false,
    usedTools: false,
  };
}

export interface NodeMeta {
  title: string;
  subtitle: string;
  x: number;
  y: number;
}

export const GRAPH_NODE_META: Record<LangGraphNodeId, NodeMeta> = {
  classify_intent: {
    title: "Classify Intent",
    subtitle: "Query rewrite & filters",
    x: 165,
    y: 10,
  },
  retrieve_context: {
    title: "Retrieve Context",
    subtitle: "Hybrid RRF + LCA SQL",
    x: 165,
    y: 125,
  },
  grade_relevance: {
    title: "Grade Relevance",
    subtitle: "Coverage & rewrite loop",
    x: 165,
    y: 240,
  },
  execute_tools: {
    title: "Execute Tools",
    subtitle: "SSRF-gated MCP / APIs",
    x: 10,
    y: 370,
  },
  build_chart_spec: {
    title: "Build Chart Spec",
    subtitle: "Validated Recharts JSON",
    x: 320,
    y: 370,
  },
  generate_response: {
    title: "Generate Response",
    subtitle: "Grounded token stream",
    x: 165,
    y: 500,
  },
  validate_and_finalize: {
    title: "Validate & Finalize",
    subtitle: "Citations & context budget",
    x: 165,
    y: 620,
  },
};
