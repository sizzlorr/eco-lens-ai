import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  Background,
  BaseEdge,
  ControlButton,
  Controls,
  EdgeLabelRenderer,
  Handle,
  MarkerType,
  Position,
  ReactFlow,
  ReactFlowProvider,
  useNodesState,
  useReactFlow,
  type Edge,
  type EdgeProps,
  type Node,
  type NodeProps,
  type OnNodesChange,
} from "@xyflow/react";
import {
  AlertTriangle,
  BarChart3,
  CheckCircle2,
  CloudSun,
  Compass,
  Database,
  FileCheck2,
  GitBranch,
  Globe,
  Loader2,
  Sparkles,
  Wrench,
} from "lucide-react";
import {
  computeFullGraphViewport,
  formatNodeLatency,
  GRAPH_NODE_HEIGHT,
  GRAPH_NODE_META,
  GRAPH_NODE_WIDTH,
  type GraphNodeStatus,
  type GraphSnapshot,
  type LangGraphNodeId,
} from "./graphTypes";

type GlassNodeData = {
  nodeId: LangGraphNodeId;
  title: string;
  subtitle: string;
  status: GraphNodeStatus;
  latencyMs?: number;
  toolSummary?: string;
  isSelected: boolean;
};

type GlassFlowNode = Node<GlassNodeData, "glassNode">;

function renderNodeIcon(nodeId: LangGraphNodeId) {
  switch (nodeId) {
    case "classify_intent":
      return <GitBranch className="h-4 w-4" strokeWidth={1.6} />;
    case "retrieve_context":
      return <Database className="h-4 w-4" strokeWidth={1.6} />;
    case "grade_relevance":
      return <Compass className="h-4 w-4" strokeWidth={1.6} />;
    case "execute_tools":
      return <Wrench className="h-4 w-4" strokeWidth={1.6} />;
    case "mcp_fetch":
      return <Globe className="h-4 w-4" strokeWidth={1.6} />;
    case "ecology_apis":
      return <CloudSun className="h-4 w-4" strokeWidth={1.6} />;
    case "build_chart_spec":
      return <BarChart3 className="h-4 w-4" strokeWidth={1.6} />;
    case "generate_response":
      return <Sparkles className="h-4 w-4" strokeWidth={1.6} />;
    case "validate_and_finalize":
      return <FileCheck2 className="h-4 w-4" strokeWidth={1.6} />;
  }
}

function GlassGraphNode({ data }: NodeProps<GlassFlowNode>) {
  const isActive = data.status === "active" || data.status === "tool_calling";
  const isCompleted = data.status === "completed";
  const isRewriting = data.status === "rewriting";
  const isError = data.status === "error";

  const borderClass = isActive
    ? "border-[var(--accent-active)] node-active-ring scale-[1.03]"
    : isCompleted
      ? "border-[var(--accent-eco)]/70"
      : isRewriting
        ? "border-[var(--accent-warn)]/80"
        : isError
          ? "border-[var(--accent-error)]/80"
          : "border-slate-300/60 opacity-80";

  const iconTint = isActive
    ? "bg-sky-50 text-[var(--accent-active)]"
    : isCompleted
      ? "bg-emerald-50 text-[var(--accent-eco)]"
      : isRewriting
        ? "bg-amber-50 text-[var(--accent-warn)]"
        : isError
          ? "bg-red-50 text-[var(--accent-error)]"
          : "bg-slate-100 text-[var(--text-secondary)]";

  return (
    <div
      className={`glass-node w-[232px] px-3.5 py-2.5 ${borderClass} ${
        data.isSelected ? "ring-2 ring-slate-400/50" : ""
      }`}
      data-testid={`graph-node-${data.nodeId}`}
      data-status={data.status}
    >
      {data.nodeId !== "classify_intent" && (
        <Handle
          id="top"
          type="target"
          position={Position.Top}
          className="!h-2 !w-2 !border-0 !bg-slate-400/70"
        />
      )}
      {data.nodeId === "classify_intent" && (
        <Handle
          id="rewrite-in"
          type="target"
          position={Position.Right}
          className="!h-2 !w-2 !border-0 !bg-amber-500/70"
        />
      )}
      {data.nodeId === "build_chart_spec" && (
        <Handle
          id="from-tools"
          type="target"
          position={Position.Left}
          className="!h-2 !w-2 !border-0 !bg-slate-400/70"
        />
      )}

      <div className="flex items-start justify-between gap-2">
        <div className="flex min-w-0 flex-1 items-center gap-2.5">
          <div className={`flex h-7 w-7 shrink-0 items-center justify-center rounded-xl ${iconTint}`}>
            {renderNodeIcon(data.nodeId)}
          </div>
          <div className="min-w-0">
            <div className="truncate text-xs font-semibold text-[var(--text-primary)]">
              {data.title}
            </div>
            <div className="truncate text-[10px] text-[var(--text-secondary)]">{data.subtitle}</div>
          </div>
        </div>

        <div className="shrink-0 pt-0.5">
          {isActive && (
            <Loader2
              className="h-3.5 w-3.5 animate-spin text-[var(--accent-active)]"
              strokeWidth={2}
            />
          )}
          {isCompleted && (
            <CheckCircle2 className="h-3.5 w-3.5 text-[var(--accent-eco)]" strokeWidth={2} />
          )}
          {isError && (
            <AlertTriangle className="h-3.5 w-3.5 text-[var(--accent-error)]" strokeWidth={2} />
          )}
        </div>
      </div>

      {(data.latencyMs !== undefined || data.toolSummary) && (
        <div className="mt-2 flex items-center justify-between gap-2 border-t border-slate-200/70 pt-1.5 text-[10px]">
          {data.toolSummary ? (
            <span className="truncate text-[var(--text-secondary)]">{data.toolSummary}</span>
          ) : (
            <span className="text-[var(--text-secondary)]">Executed</span>
          )}
          {data.latencyMs !== undefined && (
            <span className="font-mono-tabular shrink-0 rounded-full bg-emerald-50 px-1.5 py-0.5 font-medium text-[var(--accent-eco)]">
              {formatNodeLatency(data.latencyMs)}
            </span>
          )}
        </div>
      )}

      {data.nodeId !== "validate_and_finalize" && (
        <Handle
          id="bottom"
          type="source"
          position={Position.Bottom}
          className="!h-2 !w-2 !border-0 !bg-slate-400/70"
        />
      )}
      {data.nodeId === "grade_relevance" && (
        <Handle
          id="rewrite-out"
          type="source"
          position={Position.Right}
          className="!h-2 !w-2 !border-0 !bg-amber-500/70"
        />
      )}
      {data.nodeId === "ecology_apis" && (
        <Handle
          id="to-chart"
          type="source"
          position={Position.Right}
          className="!h-2 !w-2 !border-0 !bg-slate-400/70"
        />
      )}
    </div>
  );
}

function RewriteLoopEdge({
  id,
  sourceX,
  sourceY,
  targetX,
  targetY,
  label,
  markerEnd,
  style,
}: EdgeProps) {
  const loopX = Math.max(sourceX, targetX) + 56;
  const r = 16;
  const path = [
    `M ${sourceX} ${sourceY}`,
    `L ${loopX - r} ${sourceY}`,
    `Q ${loopX} ${sourceY} ${loopX} ${sourceY - r}`,
    `L ${loopX} ${targetY + r}`,
    `Q ${loopX} ${targetY} ${loopX - r} ${targetY}`,
    `L ${targetX} ${targetY}`,
  ].join(" ");
  const labelY = (sourceY + targetY) / 2;

  return (
    <>
      <BaseEdge id={id} path={path} markerEnd={markerEnd} style={style} />
      {label && (
        <EdgeLabelRenderer>
          <div
            style={{
              transform: `translate(-50%, -50%) translate(${loopX}px, ${labelY}px)`,
            }}
            className="pointer-events-none nodrag nopan absolute rounded-full border border-slate-200/80 bg-white/95 px-2 py-0.5 text-[10px] font-semibold text-slate-600 shadow-xs"
          >
            {label}
          </div>
        </EdgeLabelRenderer>
      )}
    </>
  );
}

function McpToChartEdge({ id, sourceX, sourceY, targetX, targetY, markerEnd, style }: EdgeProps) {
  const r = 12;
  const laneY = Math.max(sourceY + 24, targetY + 86);
  const turnX = targetX - 24;
  const path = [
    `M ${sourceX} ${sourceY}`,
    `L ${sourceX} ${laneY - r}`,
    `Q ${sourceX} ${laneY} ${sourceX + r} ${laneY}`,
    `L ${turnX - r} ${laneY}`,
    `Q ${turnX} ${laneY} ${turnX} ${laneY - r}`,
    `L ${turnX} ${targetY + r}`,
    `Q ${turnX} ${targetY} ${turnX + r} ${targetY}`,
    `L ${targetX} ${targetY}`,
  ].join(" ");

  return <BaseEdge id={id} path={path} markerEnd={markerEnd} style={style} />;
}

const NODE_TYPES = { glassNode: GlassGraphNode };
const EDGE_TYPES = { rewriteLoop: RewriteLoopEdge, mcpToChart: McpToChartEdge };

function buildInitialFlowNodes(
  snapshot: GraphSnapshot,
  inspectedNodeId: LangGraphNodeId
): GlassFlowNode[] {
  return (Object.keys(GRAPH_NODE_META) as LangGraphNodeId[]).map((nodeId) => {
    const meta = GRAPH_NODE_META[nodeId];
    const runtime = snapshot.nodes[nodeId];
    return {
      id: nodeId,
      type: "glassNode",
      position: { x: meta.x, y: meta.y },
      initialWidth: GRAPH_NODE_WIDTH,
      initialHeight: GRAPH_NODE_HEIGHT,
      draggable: false,
      selectable: false,
      deletable: false,
      data: {
        nodeId,
        title: meta.title,
        subtitle: meta.subtitle,
        status: runtime.status,
        latencyMs: runtime.latencyMs,
        toolSummary: runtime.toolSummary,
        isSelected: inspectedNodeId === nodeId,
      },
    };
  });
}

interface LiveGraphCanvasProps {
  snapshot: GraphSnapshot;
  chatCollapsed: boolean;
}

function LiveGraphCanvasInner({ snapshot, chatCollapsed }: LiveGraphCanvasProps) {
  const { setViewport } = useReactFlow();
  const containerRef = useRef<HTMLDivElement | null>(null);
  const [selectedNodeId, setSelectedNodeId] = useState<LangGraphNodeId>("classify_intent");
  const [autoFit, setAutoFit] = useState(true);

  const inspectedNodeId = snapshot.activeNodeId ?? selectedNodeId;
  const inspectedState = snapshot.nodes[inspectedNodeId];

  const prefersReducedMotion =
    typeof window !== "undefined" &&
    typeof window.matchMedia === "function" &&
    window.matchMedia("(prefers-reduced-motion: reduce)").matches;

  const [nodes, setNodes, rawOnNodesChange] = useNodesState<GlassFlowNode>(
    buildInitialFlowNodes(snapshot, inspectedNodeId)
  );

  const handleNodesChange: OnNodesChange<GlassFlowNode> = useCallback(
    (changes) => {
      const safeChanges = changes.filter(
        (change) => change.type !== "remove" && change.type !== "select"
      );
      if (safeChanges.length > 0) {
        rawOnNodesChange(safeChanges);
      }
    },
    [rawOnNodesChange]
  );

  useEffect(() => {
    setNodes((prevNodes) => {
      let changed = false;
      const nextNodes = prevNodes.map((node) => {
        const nodeId = node.id as LangGraphNodeId;
        const runtime = snapshot.nodes[nodeId];
        const isSelected = inspectedNodeId === nodeId;
        if (
          node.data.status === runtime.status &&
          node.data.latencyMs === runtime.latencyMs &&
          node.data.toolSummary === runtime.toolSummary &&
          node.data.isSelected === isSelected
        ) {
          return node;
        }
        changed = true;
        return {
          ...node,
          data: {
            ...node.data,
            status: runtime.status,
            latencyMs: runtime.latencyMs,
            toolSummary: runtime.toolSummary,
            isSelected,
          },
        };
      });
      return changed ? nextNodes : prevNodes;
    });
  }, [snapshot.nodes, inspectedNodeId, setNodes]);

  const edges: Edge[] = useMemo(() => {
    const makeEdge = (
      id: string,
      source: LangGraphNodeId,
      target: LangGraphNodeId,
      options?: {
        label?: string;
        isRewrite?: boolean;
        sourceHandle?: string;
        targetHandle?: string;
        type?: string;
      }
    ): Edge => {
      const edgeKey = `${source}->${target}`;
      const isActiveEdge =
        snapshot.activeEdge?.source === source && snapshot.activeEdge?.target === target;
      const isTraversed = snapshot.traversedEdges.includes(edgeKey);
      const isRewriteUsed = Boolean(options?.isRewrite && (isTraversed || snapshot.rewriteCount > 0));

      const stroke = isRewriteUsed
        ? "#D97706"
        : isActiveEdge
          ? "#0284C7"
          : isTraversed
            ? "#059669"
            : "rgba(100, 116, 139, 0.42)";

      const isEngaged = isActiveEdge || isTraversed || isRewriteUsed;

      return {
        id,
        source,
        target,
        deletable: false,
        sourceHandle: options?.sourceHandle ?? "bottom",
        targetHandle: options?.targetHandle ?? "top",
        type: options?.type,
        label: options?.label,
        animated: !prefersReducedMotion && isActiveEdge,
        markerEnd: { type: MarkerType.ArrowClosed, color: stroke, width: 16, height: 16 },
        style: {
          stroke,
          strokeWidth: isEngaged ? 2.2 : 1.5,
          strokeDasharray: isEngaged ? undefined : "5 4",
        },
        labelStyle: { fontSize: 10, fill: "#475569", fontWeight: 600 },
        labelBgStyle: { fill: "rgba(255, 255, 255, 0.9)", rx: 6, ry: 6 },
        labelBgPadding: [6, 3],
      };
    };

    const showToolsToGenerate =
      (snapshot.activeEdge?.source === "execute_tools" &&
        snapshot.activeEdge?.target === "generate_response") ||
      snapshot.traversedEdges.includes("execute_tools->generate_response");

    const showToolsToChart =
      (snapshot.activeEdge?.source === "execute_tools" &&
        snapshot.activeEdge?.target === "build_chart_spec") ||
      snapshot.traversedEdges.includes("execute_tools->build_chart_spec");

    const baseEdges: Edge[] = [
      makeEdge("e-classify-retrieve", "classify_intent", "retrieve_context"),
      makeEdge("e-retrieve-grade", "retrieve_context", "grade_relevance"),
      makeEdge("e-grade-rewrite", "grade_relevance", "classify_intent", {
        label: snapshot.rewriteCount > 0 ? `Rewrite #${snapshot.rewriteCount}` : "Rewrite",
        isRewrite: true,
        sourceHandle: "rewrite-out",
        targetHandle: "rewrite-in",
        type: "rewriteLoop",
      }),
      makeEdge("e-grade-tools", "grade_relevance", "execute_tools", { label: "Tools" }),
      makeEdge("e-tools-mcp", "execute_tools", "mcp_fetch", { label: "MCP" }),
      makeEdge("e-tools-apis", "execute_tools", "ecology_apis", { label: "API" }),
      makeEdge("e-grade-chart", "grade_relevance", "build_chart_spec", { label: "Chart" }),
      makeEdge("e-grade-generate", "grade_relevance", "generate_response"),
      makeEdge("e-mcp-chart", "mcp_fetch", "build_chart_spec", {
        sourceHandle: "bottom",
        targetHandle: "from-tools",
        type: "mcpToChart",
      }),
      makeEdge("e-apis-chart", "ecology_apis", "build_chart_spec", {
        sourceHandle: "to-chart",
        targetHandle: "from-tools",
      }),
      makeEdge("e-mcp-generate", "mcp_fetch", "generate_response"),
      makeEdge("e-apis-generate", "ecology_apis", "generate_response"),
      makeEdge("e-chart-generate", "build_chart_spec", "generate_response"),
      makeEdge("e-generate-finalize", "generate_response", "validate_and_finalize"),
    ];

    if (showToolsToGenerate) {
      baseEdges.push(makeEdge("e-tools-generate", "execute_tools", "generate_response"));
    }
    if (showToolsToChart) {
      baseEdges.push(makeEdge("e-tools-chart", "execute_tools", "build_chart_spec"));
    }

    return baseEdges;
  }, [snapshot, prefersReducedMotion]);

  const fitAllNodes = useCallback(
    (durationMs: number) => {
      const rect = containerRef.current?.getBoundingClientRect();
      const width = rect && rect.width > 0 ? rect.width : typeof window !== "undefined" ? window.innerWidth : 1280;
      const height =
        rect && rect.height > 0 ? rect.height : typeof window !== "undefined" ? window.innerHeight : 800;
      const vp = computeFullGraphViewport(width, height, chatCollapsed);
      void setViewport(vp, { duration: prefersReducedMotion ? 0 : durationMs });
    },
    [chatCollapsed, setViewport, prefersReducedMotion]
  );

  // Keep all graph nodes framed within the unobstructed canvas whenever layout or window size changes.
  useEffect(() => {
    if (!autoFit) {
      return;
    }
    fitAllNodes(350);
  }, [autoFit, fitAllNodes]);

  useEffect(() => {
    if (!autoFit || typeof window === "undefined") {
      return;
    }
    const onResize = () => fitAllNodes(0);
    window.addEventListener("resize", onResize);
    return () => window.removeEventListener("resize", onResize);
  }, [autoFit, fitAllNodes]);

  const handleFitView = useCallback(() => {
    setAutoFit(true);
    fitAllNodes(350);
  }, [fitAllNodes]);

  return (
    <div ref={containerRef} className="relative h-full w-full" data-testid="live-graph-canvas">
      <ReactFlow
        nodes={nodes}
        edges={edges}
        onNodesChange={handleNodesChange}
        nodeTypes={NODE_TYPES}
        edgeTypes={EDGE_TYPES}
        onInit={() => fitAllNodes(0)}
        onNodeClick={(_evt, node) => setSelectedNodeId(node.id as LangGraphNodeId)}
        onMoveStart={(evt) => {
          if (evt) {
            setAutoFit(false);
          }
        }}
        deleteKeyCode={null}
        selectionKeyCode={null}
        multiSelectionKeyCode={null}
        nodesDraggable={false}
        nodesConnectable={false}
        elementsSelectable={false}
        minZoom={0.4}
        maxZoom={1.5}
        proOptions={{ hideAttribution: true }}
      >
        <Background gap={26} size={1} color="rgba(15, 23, 42, 0.08)" />
        <Controls
          position="top-left"
          showInteractive={false}
          showFitView={false}
          className="!top-20 !left-4 !rounded-2xl !border !border-white/70 !bg-white/75 !shadow-md !backdrop-blur-md"
        >
          <ControlButton
            className="react-flow__controls-fitview"
            onClick={handleFitView}
            title="fit view"
            aria-label="fit view"
          >
            <svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 30" aria-hidden="true">
              <path d="M3.692 4.63c0-.53.4-.938.939-.938h5.215V0H4.708C2.13 0 0 2.054 0 4.63v5.216h3.692V4.631zM27.354 0h-5.2v3.692h5.17c.53 0 .984.4.984.939v5.215H32V4.631A4.624 4.624 0 0027.354 0zm.954 24.83c0 .532-.4.94-.939.94h-5.215v3.768h5.215c2.577 0 4.631-2.13 4.631-4.707v-5.139h-3.692v5.139zm-23.677.94c-.531 0-.939-.4-.939-.94v-5.138H0v5.139c0 2.577 2.13 4.707 4.708 4.707h5.138V25.77H4.631z" />
            </svg>
          </ControlButton>
        </Controls>
      </ReactFlow>

      {/* Bottom-left floating Node State-Diff Inspector */}
      <aside
        className="glass-chrome fixed bottom-4 left-4 z-10 hidden w-80 p-4 md:block"
        data-testid="node-state-inspector"
      >
        <div className="mb-2 flex items-center justify-between gap-2">
          <div className="min-w-0">
            <p className="text-[10px] font-semibold uppercase tracking-wider text-[var(--text-secondary)]">
              LangGraph Node Inspector
            </p>
            <h3 className="truncate text-xs font-semibold text-[var(--text-primary)]">
              {GRAPH_NODE_META[inspectedNodeId].title}
            </h3>
          </div>
          {inspectedState.latencyMs !== undefined && (
            <span className="font-mono-tabular rounded-full bg-emerald-50 px-2 py-0.5 text-[11px] font-medium text-[var(--accent-eco)]">
              {formatNodeLatency(inspectedState.latencyMs)}
            </span>
          )}
        </div>

        <div className="mb-2 flex items-center gap-2 text-[11px] text-[var(--text-secondary)]">
          <span>Status:</span>
          <span className="font-mono-tabular rounded-full bg-slate-100 px-2 py-0.5 font-medium text-[var(--text-primary)]">
            {inspectedState.status}
          </span>
        </div>

        {inspectedState.toolSummary && (
          <p className="mb-2 rounded-xl bg-slate-50/90 p-2 text-[11px] text-[var(--text-secondary)]">
            {inspectedState.toolSummary}
          </p>
        )}

        <pre className="font-mono-tabular max-h-28 overflow-auto rounded-xl bg-slate-900/95 p-2.5 text-[10px] leading-relaxed text-emerald-200">
          {JSON.stringify(inspectedState.stateDiff ?? { waiting: "Run a query to inspect state diff" }, null, 2)}
        </pre>
      </aside>
    </div>
  );
}

export function LiveGraphCanvas(props: LiveGraphCanvasProps) {
  return (
    <ReactFlowProvider>
      <LiveGraphCanvasInner {...props} />
    </ReactFlowProvider>
  );
}
