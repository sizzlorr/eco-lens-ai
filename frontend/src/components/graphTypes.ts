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
  lastCompletedNodeId: LangGraphNodeId | null;
  activeEdge: { source: LangGraphNodeId; target: LangGraphNodeId } | null;
  traversedEdges: string[];
  rewriteCount: number;
  toolName?: string;
  toolStatus?: "ok" | "blocked" | "error";
  usedChart: boolean;
  usedTools: boolean;
}

export function formatNodeLatency(latencyMs: number): string {
  return latencyMs < 1 ? "<1 ms" : `${Math.round(latencyMs)} ms`;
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
    lastCompletedNodeId: null,
    activeEdge: null,
    traversedEdges: [],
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

export const GRAPH_NODE_WIDTH = 256;
export const GRAPH_NODE_HEIGHT = 88;

export const GRAPH_NODE_META: Record<LangGraphNodeId, NodeMeta> = {
  classify_intent: {
    title: "Classify Intent",
    subtitle: "Query rewrite & filters",
    x: 180,
    y: 20,
  },
  retrieve_context: {
    title: "Retrieve Context",
    subtitle: "Hybrid RRF + LCA SQL",
    x: 180,
    y: 160,
  },
  grade_relevance: {
    title: "Grade Relevance",
    subtitle: "Coverage & rewrite loop",
    x: 180,
    y: 300,
  },
  execute_tools: {
    title: "Execute Tools",
    subtitle: "SSRF-gated MCP / APIs",
    x: -20,
    y: 445,
  },
  build_chart_spec: {
    title: "Build Chart Spec",
    subtitle: "Validated Recharts JSON",
    x: 380,
    y: 445,
  },
  generate_response: {
    title: "Generate Response",
    subtitle: "Grounded token stream",
    x: 180,
    y: 590,
  },
  validate_and_finalize: {
    title: "Validate & Finalize",
    subtitle: "Citations & context budget",
    x: 180,
    y: 730,
  },
};

export function computeFullGraphViewport(
  containerWidth: number,
  containerHeight: number,
  chatCollapsed: boolean
): { x: number; y: number; zoom: number } {
  const metas = Object.values(GRAPH_NODE_META);
  const minX = Math.min(...metas.map((m) => m.x));
  const maxX = Math.max(...metas.map((m) => m.x + GRAPH_NODE_WIDTH)) + 16;
  const minY = Math.min(...metas.map((m) => m.y));
  const maxY = Math.max(...metas.map((m) => m.y + GRAPH_NODE_HEIGHT));

  const graphWidth = maxX - minX;
  const graphHeight = maxY - minY;

  const topInset = 76;
  const bottomInset = 24;
  const leftInset =
    !chatCollapsed && containerWidth >= 1024 ? Math.min(containerWidth * 0.46, 660) + 32 : 24;
  const rightInset = 24;

  const availW = Math.max(240, containerWidth - leftInset - rightInset);
  const availH = Math.max(240, containerHeight - topInset - bottomInset);

  const zoom = Math.min(
    1.0,
    Math.max(0.4, Math.min((availW - 32) / graphWidth, (availH - 24) / graphHeight))
  );

  const graphCenterX = (minX + maxX) / 2;
  const graphCenterY = (minY + maxY) / 2;
  const targetCenterX = leftInset + availW / 2;
  const targetCenterY = topInset + availH / 2;

  return {
    x: targetCenterX - graphCenterX * zoom,
    y: targetCenterY - graphCenterY * zoom,
    zoom,
  };
}
