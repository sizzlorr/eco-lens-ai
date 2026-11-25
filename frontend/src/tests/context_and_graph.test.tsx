import { fireEvent, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import { ContextFillIndicator } from "../components/ContextFillIndicator";
import {
  computeFullGraphViewport,
  createInitialGraphSnapshot,
  GRAPH_NODE_HEIGHT,
  GRAPH_NODE_META,
  GRAPH_NODE_WIDTH,
  resolveToolVisualNode,
  type LangGraphNodeId,
} from "../components/graphTypes";
import { LiveGraphCanvas } from "../components/LiveGraphCanvas";

describe("ContextFillIndicator & LiveGraphCanvas", () => {
  it("displays fill percentage and expands token budget breakdown", async () => {
    const user = userEvent.setup();
    render(
      <ContextFillIndicator
        usage={{
          history_tokens: 450,
          rag_tokens: 1800,
          tool_tokens: 250,
          output_tokens: 500,
          total_tokens: 3000,
          budget_tokens: 9500,
          fill_pct: 31.6,
        }}
      />
    );

    const trigger = screen.getByRole("button", { name: "Live Context Fill Indicator" });
    expect(trigger).toHaveTextContent("32%");

    await user.click(trigger);
    expect(screen.getByText("Turn Token Budget")).toBeInTheDocument();
    expect(screen.getByText("1800")).toBeInTheDocument();
    expect(screen.getByText("3000 / 9500")).toBeInTheDocument();
  });

  it("renders all 9 visual LangGraph nodes with Tools parent above MCP Fetch and Ecology APIs", () => {
    const snap = createInitialGraphSnapshot();
    snap.activeNodeId = "retrieve_context";
    snap.lastCompletedNodeId = "classify_intent";
    snap.activeEdge = { source: "classify_intent", target: "retrieve_context" };
    snap.traversedEdges = ["classify_intent->retrieve_context"];
    snap.nodes.classify_intent = {
      status: "completed",
      latencyMs: 318.4,
      stateDiff: { intent: "single_model_rag" },
    };
    snap.nodes.generate_response = {
      status: "completed",
      latencyMs: 0.2,
    };
    snap.nodes.retrieve_context = {
      status: "active",
      stateDiff: { chunks_retrieved: 8, lca_rows: 3 },
    };

    render(<LiveGraphCanvas snapshot={snap} chatCollapsed={false} />);

    expect(screen.getByText("Classify Intent")).toBeInTheDocument();
    expect(screen.getByTestId("graph-node-retrieve_context")).toHaveTextContent(
      "Retrieve Context"
    );
    expect(screen.getByText("Grade Relevance")).toBeInTheDocument();
    expect(screen.getByTestId("graph-node-execute_tools")).toHaveTextContent("Tools");
    expect(screen.getByText("MCP Fetch")).toBeInTheDocument();
    expect(screen.getByText("Ecology APIs")).toBeInTheDocument();
    expect(screen.getByText("Build Chart Spec")).toBeInTheDocument();
    expect(screen.getByText("Generate Response")).toBeInTheDocument();
    expect(screen.getByText("Validate & Finalize")).toBeInTheDocument();

    expect(resolveToolVisualNode("mcp_fetch_apple_environment")).toBe("mcp_fetch");
    expect(resolveToolVisualNode("eu_grid_renewables")).toBe("ecology_apis");
    expect(resolveToolVisualNode("open_meteo_air_quality")).toBe("ecology_apis");
    expect(resolveToolVisualNode("open_meteo_solar")).toBe("ecology_apis");

    expect(screen.getByText("318 ms")).toBeInTheDocument();
    expect(screen.getByText("<1 ms")).toBeInTheDocument();
    expect(screen.getByTestId("graph-node-retrieve_context")).toHaveAttribute(
      "data-status",
      "active"
    );
    expect(screen.getByTestId("node-state-inspector")).toHaveTextContent("Retrieve Context");
    expect(screen.getByTestId("node-state-inspector")).toHaveTextContent('"chunks_retrieved": 8');
  });

  it("frames all 9 graph nodes inside unobstructed viewport bounds with chat open or collapsed", () => {
    const cases = [
      { width: 1440, height: 900, collapsed: false, minRight: Math.min(1440 * 0.46, 660) + 32 },
      { width: 1440, height: 900, collapsed: true, minRight: 24 },
    ];

    for (const c of cases) {
      const vp = computeFullGraphViewport(c.width, c.height, c.collapsed);
      for (const meta of Object.values(GRAPH_NODE_META)) {
        const left = meta.x * vp.zoom + vp.x;
        const right = (meta.x + GRAPH_NODE_WIDTH) * vp.zoom + vp.x;
        const top = meta.y * vp.zoom + vp.y;
        const bottom = (meta.y + GRAPH_NODE_HEIGHT) * vp.zoom + vp.y;

        expect(left).toBeGreaterThanOrEqual(24);
        expect(right).toBeLessThanOrEqual(c.width - c.minRight);
        expect(top).toBeGreaterThanOrEqual(76);
        expect(bottom).toBeLessThanOrEqual(c.height - 24);
      }
    }
  });

  it("inspects clicked nodes and prevents Backspace from deleting graph nodes", () => {
    const snap = createInitialGraphSnapshot();
    snap.nodes.classify_intent = {
      status: "completed",
      latencyMs: 120,
      stateDiff: { intent: "hybrid" },
    };
    snap.nodes.ecology_apis = {
      status: "completed",
      latencyMs: 85,
      stateDiff: { tool_outputs: 1 },
    };

    render(<LiveGraphCanvas snapshot={snap} chatCollapsed={false} />);

    const classifyNode = screen.getByTestId("graph-node-classify_intent");
    fireEvent.click(classifyNode);
    expect(screen.getByTestId("node-state-inspector")).toHaveTextContent("Classify Intent");
    expect(screen.getByTestId("node-state-inspector")).toHaveTextContent('"intent": "hybrid"');

    fireEvent.keyDown(document.body, { key: "Backspace", code: "Backspace" });

    expect(screen.getByTestId("graph-node-classify_intent")).toBeInTheDocument();
    expect(screen.getByTestId("graph-node-retrieve_context")).toBeInTheDocument();
    expect(screen.getByTestId("graph-node-grade_relevance")).toBeInTheDocument();
    expect(screen.getByTestId("graph-node-execute_tools")).toBeInTheDocument();
    expect(screen.getByTestId("graph-node-mcp_fetch")).toBeInTheDocument();
    expect(screen.getByTestId("graph-node-ecology_apis")).toBeInTheDocument();
    expect(screen.getByTestId("graph-node-build_chart_spec")).toBeInTheDocument();
    expect(screen.getByTestId("graph-node-generate_response")).toBeInTheDocument();
    expect(screen.getByTestId("graph-node-validate_and_finalize")).toBeInTheDocument();
  });

  it("keeps all 9 graph nodes visible across multi-step live SSE updates", () => {
    const allNodeIds = Object.keys(GRAPH_NODE_META) as LangGraphNodeId[];
    let snap = createInitialGraphSnapshot();

    const { rerender } = render(<LiveGraphCanvas snapshot={snap} chatCollapsed={false} />);

    const steps: Array<() => void> = [
      () => {
        snap = {
          ...snap,
          activeNodeId: "classify_intent",
          nodes: { ...snap.nodes, classify_intent: { status: "active" } },
        };
      },
      () => {
        snap = {
          ...snap,
          activeNodeId: "retrieve_context",
          lastCompletedNodeId: "classify_intent",
          activeEdge: { source: "classify_intent", target: "retrieve_context" },
          traversedEdges: ["classify_intent->retrieve_context"],
          nodes: {
            ...snap.nodes,
            classify_intent: { status: "completed", latencyMs: 145 },
            retrieve_context: { status: "active" },
          },
        };
      },
      () => {
        snap = {
          ...snap,
          activeNodeId: "grade_relevance",
          lastCompletedNodeId: "retrieve_context",
          activeEdge: { source: "retrieve_context", target: "grade_relevance" },
          traversedEdges: [...snap.traversedEdges, "retrieve_context->grade_relevance"],
          nodes: {
            ...snap.nodes,
            retrieve_context: { status: "completed", latencyMs: 692 },
            grade_relevance: { status: "active" },
          },
        };
      },
      () => {
        snap = {
          ...snap,
          usedTools: true,
          activeNodeId: "execute_tools",
          lastCompletedNodeId: "grade_relevance",
          activeEdge: { source: "grade_relevance", target: "execute_tools" },
          traversedEdges: [...snap.traversedEdges, "grade_relevance->execute_tools"],
          nodes: {
            ...snap.nodes,
            grade_relevance: { status: "completed", latencyMs: 974 },
            execute_tools: { status: "active" },
          },
        };
      },
      () => {
        snap = {
          ...snap,
          toolName: "mcp_fetch_apple_environment",
          activeNodeId: "mcp_fetch",
          activeToolNodeId: "mcp_fetch",
          activeEdge: { source: "execute_tools", target: "mcp_fetch" },
          traversedEdges: [...snap.traversedEdges, "execute_tools->mcp_fetch"],
          nodes: {
            ...snap.nodes,
            execute_tools: {
              status: "tool_calling",
              toolSummary: "MCP: apple.com/environment",
            },
            mcp_fetch: {
              status: "tool_calling",
              toolSummary: "Running MCP: apple.com/environment...",
            },
          },
        };
      },
      () => {
        snap = {
          ...snap,
          activeNodeId: "generate_response",
          lastCompletedNodeId: "mcp_fetch",
          activeEdge: { source: "mcp_fetch", target: "generate_response" },
          traversedEdges: [...snap.traversedEdges, "mcp_fetch->generate_response"],
          nodes: {
            ...snap.nodes,
            execute_tools: {
              status: "completed",
              latencyMs: 1353,
              toolSummary: "MCP: apple.com/environment (ok)",
            },
            mcp_fetch: {
              status: "completed",
              latencyMs: 1353,
              toolSummary: "Fetched live environment page",
            },
            generate_response: { status: "active" },
          },
        };
      },
      () => {
        snap = {
          ...snap,
          activeNodeId: null,
          lastCompletedNodeId: "validate_and_finalize",
          activeEdge: null,
          traversedEdges: [...snap.traversedEdges, "generate_response->validate_and_finalize"],
          nodes: {
            ...snap.nodes,
            generate_response: { status: "completed", latencyMs: 2622 },
            validate_and_finalize: { status: "completed", latencyMs: 2 },
          },
        };
      },
    ];

    for (const applyStep of steps) {
      applyStep();
      rerender(<LiveGraphCanvas snapshot={snap} chatCollapsed={false} />);
      for (const nodeId of allNodeIds) {
        const wrapper = screen.getByTestId(`rf__node-${nodeId}`);
        expect(wrapper).toBeInTheDocument();
        expect(wrapper).toHaveStyle({ visibility: "visible" });
      }
    }
  });
});
