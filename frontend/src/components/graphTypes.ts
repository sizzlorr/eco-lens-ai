export type LangGraphNodeId =
  | "classify_intent"
  | "retrieve_context"
  | "grade_relevance"
  | "execute_tools"
  | "mcp_fetch"
  | "ecology_apis"
  | "build_chart_spec"
  | "generate_response"
  | "validate_and_finalize";

export type ToolVisualNodeId = "mcp_fetch" | "ecology_apis";

export function resolveToolVisualNode(toolName: string): ToolVisualNodeId {
  return toolName === "mcp_fetch_apple_environment" ? "mcp_fetch" : "ecology_apis";
}

export function formatToolLabel(toolName: string): string {
  switch (toolName) {
    case "mcp_fetch_apple_environment":
      return "MCP: apple.com/environment";
    case "eu_grid_renewables":
      return "API: EU Grid Renewables";
    case "open_meteo_air_quality":
      return "API: Open-Meteo Air Quality";
    case "open_meteo_solar":
      return "API: Open-Meteo Solar";
    default:
      return toolName;
  }
}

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
  activeToolNodeId: ToolVisualNodeId | null;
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
      mcp_fetch: { status: "idle" },
      ecology_apis: { status: "idle" },
      build_chart_spec: { status: "idle" },
      generate_response: { status: "idle" },
      validate_and_finalize: { status: "idle" },
    },
    activeNodeId: null,
    activeToolNodeId: null,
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

export const GRAPH_NODE_WIDTH = 232;
export const GRAPH_NODE_HEIGHT = 88;

export const GRAPH_NODE_META: Record<LangGraphNodeId, NodeMeta> = {
  classify_intent: {
    title: "Classify Intent",
    subtitle: "Query rewrite & filters",
    x: 240,
    y: 20,
  },
  retrieve_context: {
    title: "Retrieve Context",
    subtitle: "Hybrid RRF + LCA SQL",
    x: 240,
    y: 150,
  },
  grade_relevance: {
    title: "Grade Relevance",
    subtitle: "Coverage & rewrite loop",
    x: 240,
    y: 280,
  },
  execute_tools: {
    title: "Tools",
    subtitle: "SSRF policy gate & router",
    x: -48,
    y: 420,
  },
  mcp_fetch: {
    title: "MCP Fetch",
    subtitle: "mcp-server-fetch · apple.com",
    x: -180,
    y: 565,
  },
  ecology_apis: {
    title: "Ecology APIs",
    subtitle: "EU Grid · Air Quality · Solar",
    x: 84,
    y: 565,
  },
  build_chart_spec: {
    title: "Build Chart Spec",
    subtitle: "Validated Recharts JSON",
    x: 396,
    y: 565,
  },
  generate_response: {
    title: "Generate Response",
    subtitle: "Grounded token stream",
    x: 240,
    y: 710,
  },
  validate_and_finalize: {
    title: "Validate & Finalize",
    subtitle: "Citations & context budget",
    x: 240,
    y: 840,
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
  const leftInset = 24;
  const rightInset =
    !chatCollapsed && containerWidth >= 1024 ? Math.min(containerWidth * 0.46, 660) + 32 : 24;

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
