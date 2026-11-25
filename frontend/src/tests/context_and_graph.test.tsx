import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import { ContextFillIndicator } from "../components/ContextFillIndicator";
import { createInitialGraphSnapshot } from "../components/graphTypes";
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

  it("renders all 7 LangGraph nodes, latency pill, and state diff inspector", () => {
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
    expect(screen.getByText("Execute Tools")).toBeInTheDocument();
    expect(screen.getByText("Build Chart Spec")).toBeInTheDocument();
    expect(screen.getByText("Generate Response")).toBeInTheDocument();
    expect(screen.getByText("Validate & Finalize")).toBeInTheDocument();

    expect(screen.getByText("318 ms")).toBeInTheDocument();
    expect(screen.getByText("<1 ms")).toBeInTheDocument();
    expect(screen.getByTestId("graph-node-retrieve_context")).toHaveAttribute(
      "data-status",
      "active"
    );
    expect(screen.getByTestId("node-state-inspector")).toHaveTextContent("Retrieve Context");
    expect(screen.getByTestId("node-state-inspector")).toHaveTextContent('"chunks_retrieved": 8');
  });
});
