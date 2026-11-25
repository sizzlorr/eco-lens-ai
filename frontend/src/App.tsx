import { useCallback, useEffect, useRef, useState } from "react";
import * as api from "./api/client";
import { ApiError } from "./api/client";
import { streamChatTurn, type ChatStreamEvent } from "./api/sse";
import { AdminConsole } from "./components/AdminConsole";
import { AuthScreen } from "./components/AuthScreen";
import { ChatPanel } from "./components/ChatPanel";
import { LiveGraphCanvas } from "./components/LiveGraphCanvas";
import {
  createInitialGraphSnapshot,
  GRAPH_NODE_META,
  type GraphSnapshot,
  type LangGraphNodeId,
} from "./components/graphTypes";
import { SourcesDrawer } from "./components/SourcesDrawer";
import { TopNavPill, type AppView, type MobilePane } from "./components/TopNavPill";
import { AuthProvider } from "./context/AuthContext";
import { useAuth } from "./context/useAuth";
import type { ChatMessage, ChartSpec, CitationItem, ContextUsage } from "./types/schemas";

function isLangGraphNodeId(value: string): value is LangGraphNodeId {
  return value in GRAPH_NODE_META;
}

function Workspace() {
  const { user, isLoading, signOut } = useAuth();
  const [activeView, setActiveView] = useState<AppView>("chat");
  const [mobilePane, setMobilePane] = useState<MobilePane>("chat");
  const [chatCollapsed, setChatCollapsed] = useState(false);

  const [threadId, setThreadId] = useState<string | null>(null);
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [streamingText, setStreamingText] = useState("");
  const [streamingError, setStreamingError] = useState<string | null>(null);
  const [isStreaming, setIsStreaming] = useState(false);

  const [graphSnapshot, setGraphSnapshot] = useState<GraphSnapshot>(createInitialGraphSnapshot);
  const [contextUsage, setContextUsage] = useState<ContextUsage | null>(null);

  const [drawerOpen, setDrawerOpen] = useState(false);
  const [drawerCitations, setDrawerCitations] = useState<CitationItem[]>([]);
  const [highlightedCitation, setHighlightedCitation] = useState<number | null>(null);

  const abortRef = useRef<AbortController | null>(null);

  useEffect(() => {
    if (!user) {
      setThreadId(null);
      setMessages([]);
      setStreamingText("");
      setStreamingError(null);
      setContextUsage(null);
      setGraphSnapshot(createInitialGraphSnapshot());
      setDrawerOpen(false);
      setDrawerCitations([]);
      setHighlightedCitation(null);
      return;
    }
    let active = true;
    const isExistingTab = api.hasTabSession();
    api.markTabSession();
    (async () => {
      try {
        // Fresh browser tabs start a clean conversation session and purge prior checkpoints.
        const session = isExistingTab
          ? await api.getActiveSession()
          : await api.resetActiveSession();
        if (active) {
          setThreadId(session.thread_id);
          setMessages(session.messages);
          setContextUsage(session.context_usage ?? null);
        }
      } catch {
        // Session will be resolved on first chat send if initial fetch fails.
      }
    })();
    return () => {
      active = false;
    };
  }, [user]);

  const handleOpenSources = useCallback(
    (citations: CitationItem[], highlightedIndex: number | null) => {
      setDrawerCitations(citations);
      setHighlightedCitation(highlightedIndex);
      setDrawerOpen(true);
    },
    []
  );

  const handleResetSession = useCallback(async () => {
    if (isStreaming) {
      return;
    }
    try {
      const fresh = await api.resetActiveSession();
      setThreadId(fresh.thread_id);
      setMessages([]);
      setContextUsage(null);
      setStreamingError(null);
      setGraphSnapshot(createInitialGraphSnapshot());
    } catch (err) {
      setStreamingError(err instanceof ApiError ? err.message : "Unable to reset session.");
    }
  }, [isStreaming]);

  const handleStopStream = useCallback(() => {
    abortRef.current?.abort();
    abortRef.current = null;
    setIsStreaming(false);
  }, []);

  const handleSend = useCallback(
    async (text: string) => {
      const userMsg: ChatMessage = {
        role: "user",
        content: text,
        created_at: new Date().toISOString(),
        citations: [],
        chart_spec: null,
      };
      setMessages((prev) => [...prev, userMsg]);
      setStreamingText("");
      setStreamingError(null);
      setIsStreaming(true);
      setGraphSnapshot(createInitialGraphSnapshot());

      const controller = new AbortController();
      abortRef.current = controller;

      let accText = "";
      let turnCitations: CitationItem[] = [];
      let turnChart: ChartSpec | null = null;
      let hadError = false;

      const onEvent = (evt: ChatStreamEvent) => {
        switch (evt.type) {
          case "node_started": {
            const nodeName = evt.data.node;
            if (!isLangGraphNodeId(nodeName)) {
              return;
            }
            setGraphSnapshot((prev) => {
              const sourceNode = prev.lastCompletedNodeId;
              const edgeKey =
                sourceNode && sourceNode !== nodeName ? `${sourceNode}->${nodeName}` : null;
              const nextTraversed =
                edgeKey && !prev.traversedEdges.includes(edgeKey)
                  ? [...prev.traversedEdges, edgeKey]
                  : prev.traversedEdges;
              return {
                ...prev,
                activeNodeId: nodeName,
                activeEdge:
                  sourceNode && sourceNode !== nodeName
                    ? { source: sourceNode, target: nodeName }
                    : null,
                traversedEdges: nextTraversed,
                nodes: {
                  ...prev.nodes,
                  [nodeName]: {
                    ...prev.nodes[nodeName],
                    status: nodeName === "execute_tools" ? "tool_calling" : "active",
                  },
                },
              };
            });
            break;
          }
          case "state_diff": {
            const nodeName = evt.data.node;
            if (!isLangGraphNodeId(nodeName)) {
              return;
            }
            setGraphSnapshot((prev) => {
              const rewriteCount =
                nodeName === "grade_relevance" && typeof evt.data.diff.rewrite_count === "number"
                  ? evt.data.diff.rewrite_count
                  : prev.rewriteCount;
              const isRewrite =
                nodeName === "grade_relevance" && evt.data.diff.grade === "rewrite";
              return {
                ...prev,
                rewriteCount,
                nodes: {
                  ...prev.nodes,
                  [nodeName]: {
                    ...prev.nodes[nodeName],
                    status: isRewrite ? "rewriting" : prev.nodes[nodeName].status,
                    stateDiff: evt.data.diff,
                  },
                },
              };
            });
            break;
          }
          case "node_completed": {
            const nodeName = evt.data.node;
            if (!isLangGraphNodeId(nodeName)) {
              return;
            }
            setGraphSnapshot((prev) => ({
              ...prev,
              activeNodeId: prev.activeNodeId === nodeName ? null : prev.activeNodeId,
              lastCompletedNodeId: nodeName,
              activeEdge: prev.activeEdge?.target === nodeName ? null : prev.activeEdge,
              nodes: {
                ...prev.nodes,
                [nodeName]: {
                  ...prev.nodes[nodeName],
                  status:
                    prev.nodes[nodeName].status === "rewriting" ? "rewriting" : "completed",
                  latencyMs: evt.data.latency_ms,
                },
              },
            }));
            break;
          }
          case "tool_called": {
            setGraphSnapshot((prev) => ({
              ...prev,
              usedTools: true,
              toolName: evt.data.tool,
              nodes: {
                ...prev.nodes,
                execute_tools: {
                  ...prev.nodes.execute_tools,
                  status: "tool_calling",
                  toolSummary: `Running ${evt.data.tool}...`,
                },
              },
            }));
            break;
          }
          case "tool_result": {
            setGraphSnapshot((prev) => ({
              ...prev,
              toolName: evt.data.tool,
              toolStatus: evt.data.status,
              nodes: {
                ...prev.nodes,
                execute_tools: {
                  ...prev.nodes.execute_tools,
                  toolSummary: evt.data.summary,
                },
              },
            }));
            break;
          }
          case "token": {
            accText += evt.data.text;
            setStreamingText(accText);
            break;
          }
          case "citations": {
            turnCitations = evt.data.citations;
            break;
          }
          case "chart_spec": {
            turnChart = evt.data;
            setGraphSnapshot((prev) => ({ ...prev, usedChart: true }));
            break;
          }
          case "context_usage": {
            setContextUsage(evt.data);
            break;
          }
          case "done": {
            setThreadId(evt.data.thread_id);
            break;
          }
          case "error": {
            hadError = true;
            setStreamingError(evt.data.error);
            setGraphSnapshot((prev) => {
              const failedNode = prev.activeNodeId;
              if (!failedNode) {
                return { ...prev, activeEdge: null };
              }
              return {
                ...prev,
                activeNodeId: null,
                activeEdge: null,
                nodes: {
                  ...prev.nodes,
                  [failedNode]: { ...prev.nodes[failedNode], status: "error" },
                },
              };
            });
            break;
          }
        }
      };

      try {
        await streamChatTurn({
          message: text,
          threadId,
          signal: controller.signal,
          onEvent,
        });

        if (!hadError && (accText || turnChart)) {
          setMessages((prev) => [
            ...prev,
            {
              role: "assistant",
              content: accText,
              created_at: new Date().toISOString(),
              citations: turnCitations,
              chart_spec: turnChart,
            },
          ]);
        }
      } catch (err) {
        if ((err as Error).name !== "AbortError") {
          setStreamingError(
            err instanceof ApiError ? err.message : "Connection interrupted while streaming."
          );
        }
      } finally {
        abortRef.current = null;
        setStreamingText("");
        setIsStreaming(false);
      }
    },
    [threadId]
  );

  if (isLoading) {
    return (
      <div className="eco-canvas-bg flex h-screen items-center justify-center text-sm text-[var(--text-secondary)]">
        Restoring EcoLensAI session...
      </div>
    );
  }

  if (!user) {
    return <AuthScreen />;
  }

  return (
    <div className="eco-canvas-bg relative h-screen w-screen overflow-hidden">
      <TopNavPill
        user={user}
        activeView={activeView}
        onChangeView={setActiveView}
        mobilePane={mobilePane}
        onChangeMobilePane={setMobilePane}
        contextUsage={contextUsage}
        onResetSession={() => void handleResetSession()}
        onSignOut={() => void signOut()}
        isStreaming={isStreaming}
      />

      {activeView === "admin" && user.role === "admin" ? (
        <AdminConsole />
      ) : (
        <>
          {/* Full-page z-0 live LangGraph canvas */}
          <div
            className={`absolute inset-0 z-0 ${
              mobilePane === "graph" ? "block" : "hidden lg:block"
            }`}
          >
            <LiveGraphCanvas snapshot={graphSnapshot} chatCollapsed={chatCollapsed} />
          </div>

          {/* Floating z-10 Liquid Glass Chat panel */}
          <div className={mobilePane === "chat" ? "block" : "hidden lg:block"}>
            <ChatPanel
              messages={messages}
              streamingText={streamingText}
              streamingError={streamingError}
              isStreaming={isStreaming}
              collapsed={chatCollapsed}
              onToggleCollapse={() => setChatCollapsed((c) => !c)}
              onSend={(msg) => void handleSend(msg)}
              onStop={handleStopStream}
              onOpenSources={handleOpenSources}
            />
          </div>

          <SourcesDrawer
            isOpen={drawerOpen}
            citations={drawerCitations}
            highlightedIndex={highlightedCitation}
            onClose={() => setDrawerOpen(false)}
          />
        </>
      )}
    </div>
  );
}

export default function App() {
  return (
    <AuthProvider>
      <Workspace />
    </AuthProvider>
  );
}
