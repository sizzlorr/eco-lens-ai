import { useEffect, useRef, useState, type FormEvent, type KeyboardEvent } from "react";
import {
  AlertCircle,
  BookOpen,
  ChevronLeft,
  ChevronRight,
  Send,
  Sparkles,
  Square,
} from "lucide-react";
import type { ChatMessage, CitationItem } from "../types/schemas";
import { ChartRenderer } from "./ChartRenderer";
import { SafeMarkdown } from "./SafeMarkdown";

const MAX_INPUT_CHARS = 2000;

interface StarterPrompt {
  label: string;
  prompt: string;
}

const STARTER_PROMPTS: StarterPrompt[] = [
  {
    label: "Direct RAG",
    prompt:
      "What recycled materials and fiber-based packaging are used in iPhone 17 (256GB), and what is its carbon footprint?",
  },
  {
    label: "MCP Tool",
    prompt:
      "Fetch apple.com/environment to check Apple's latest 2030 carbon-neutrality progress and clean energy goals",
  },
  {
    label: "MCP → Chart",
    prompt:
      "Compare the total carbon footprint of all indexed iPhone models in a chart and check the live German electricity grid renewable share for charging them",
  },
];

interface ChatPanelProps {
  messages: ChatMessage[];
  streamingText: string;
  streamingError: string | null;
  isStreaming: boolean;
  collapsed: boolean;
  onToggleCollapse: () => void;
  onSend: (message: string) => void;
  onStop: () => void;
  onOpenSources: (citations: CitationItem[], highlightedIndex: number | null) => void;
}

export function ChatPanel({
  messages,
  streamingText,
  streamingError,
  isStreaming,
  collapsed,
  onToggleCollapse,
  onSend,
  onStop,
  onOpenSources,
}: ChatPanelProps) {
  const [input, setInput] = useState("");
  const scrollRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    if (scrollRef.current) {
      scrollRef.current.scrollTop = scrollRef.current.scrollHeight;
    }
  }, [messages, streamingText, streamingError]);

  const submitMessage = () => {
    const trimmed = input.trim();
    if (!trimmed || isStreaming || trimmed.length > MAX_INPUT_CHARS) {
      return;
    }
    setInput("");
    onSend(trimmed);
  };

  const handleSubmit = (e: FormEvent) => {
    e.preventDefault();
    submitMessage();
  };

  const handleKeyDown = (e: KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      submitMessage();
    }
  };

  if (collapsed) {
    return (
      <button
        type="button"
        onClick={onToggleCollapse}
        className="glass-pill fixed right-4 top-20 z-10 flex items-center gap-2 px-3.5 py-2 text-xs font-semibold text-[var(--text-primary)] hover:bg-white"
      >
        <ChevronLeft className="h-4 w-4 text-[var(--accent-eco)]" strokeWidth={1.8} />
        Open Chat
      </button>
    );
  }

  return (
    <section
      className="glass-chrome fixed bottom-4 right-4 top-18 z-10 flex w-[calc(100vw-2rem)] flex-col p-4 lg:w-[46%] lg:max-w-[660px]"
      aria-label="Sustainability Copilot Chat"
    >
      <div className="mb-3 flex items-center justify-between border-b border-slate-200/70 pb-2.5">
        <div className="flex items-center gap-2">
          <Sparkles className="h-4 w-4 text-[var(--accent-eco)]" strokeWidth={1.6} />
          <h2 className="text-sm font-semibold text-[var(--text-primary)]">
            Sustainability Copilot
          </h2>
        </div>
        <button
          type="button"
          onClick={onToggleCollapse}
          className="glass-pill hidden items-center gap-1 px-2.5 py-1 text-[11px] font-medium text-[var(--text-secondary)] hover:text-[var(--text-primary)] lg:flex"
          title="Collapse chat to view full-screen graph"
        >
          Focus Graph
          <ChevronRight className="h-3.5 w-3.5" strokeWidth={1.6} />
        </button>
      </div>

      {/* Scrollable conversation transcript on crisp solid cards (no glass-on-glass) */}
      <div ref={scrollRef} className="flex-1 space-y-3 overflow-y-auto pr-1">
        {messages.length === 0 && !isStreaming && (
          <div className="surface-content rounded-2xl p-4">
            <p className="text-sm font-semibold text-[var(--text-primary)]">
              Ask about Apple iPhone Environmental Reports
            </p>
            <p className="mt-1 text-xs leading-relaxed text-[var(--text-secondary)]">
              Watch the live 7-node LangGraph workflow behind this panel route your query across
              hybrid RAG, deterministic LCA comparisons, and open ecology APIs.
            </p>
            <div className="mt-3 flex flex-col gap-2">
              {STARTER_PROMPTS.map((item) => (
                <button
                  key={item.label}
                  type="button"
                  onClick={() => onSend(item.prompt)}
                  className="flex flex-col items-start gap-1 rounded-xl border border-slate-200/90 bg-slate-50/80 px-3 py-2 text-left text-xs font-medium text-[var(--text-primary)] transition hover:border-[var(--accent-eco)]/50 hover:bg-emerald-50/50"
                >
                  <span className="inline-flex items-center rounded-full bg-emerald-50 px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wide text-[var(--accent-eco)]">
                    {item.label}
                  </span>
                  <span>{item.prompt}</span>
                </button>
              ))}
            </div>
          </div>
        )}

        {messages.map((msg, idx) => {
          const isUser = msg.role === "user";
          return (
            <div
              key={`${msg.created_at}-${idx}`}
              className={`flex ${isUser ? "justify-end" : "justify-start"}`}
            >
              <div
                className={`max-w-[92%] rounded-2xl px-4 py-3 text-sm ${
                  isUser
                    ? "bg-emerald-700 text-white shadow-sm"
                    : "surface-content w-full text-[var(--text-primary)]"
                }`}
              >
                {isUser ? (
                  <p className="whitespace-pre-wrap leading-relaxed">{msg.content}</p>
                ) : (
                  <>
                    <SafeMarkdown
                      content={msg.content}
                      onCitationClick={(citIndex) => onOpenSources(msg.citations, citIndex)}
                    />
                    {msg.chart_spec && <ChartRenderer spec={msg.chart_spec} />}
                    {msg.citations.length > 0 && (
                      <div className="mt-3 flex items-center justify-between border-t border-slate-100 pt-2">
                        <button
                          type="button"
                          onClick={() => onOpenSources(msg.citations, null)}
                          className="inline-flex items-center gap-1.5 rounded-full bg-emerald-50 px-2.5 py-1 text-xs font-medium text-[var(--accent-eco)] hover:bg-emerald-100"
                        >
                          <BookOpen className="h-3.5 w-3.5" strokeWidth={1.6} />
                          Sources ({msg.citations.length})
                        </button>
                      </div>
                    )}
                  </>
                )}
              </div>
            </div>
          );
        })}

        {isStreaming && (
          <div className="flex justify-start">
            <div className="surface-content w-full max-w-[92%] rounded-2xl px-4 py-3 text-sm">
              {streamingText ? (
                <SafeMarkdown content={streamingText} />
              ) : (
                <span className="text-xs text-[var(--text-secondary)]">
                  Orchestrating LangGraph nodes...
                </span>
              )}
            </div>
          </div>
        )}

        {streamingError && (
          <div
            role="alert"
            className="flex items-start gap-2 rounded-2xl border border-red-200 bg-red-50/95 px-3.5 py-2.5 text-xs text-[var(--accent-error)]"
          >
            <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" strokeWidth={1.6} />
            <span>{streamingError}</span>
          </div>
        )}
      </div>

      {/* Pinned floating composer dock */}
      <form onSubmit={handleSubmit} className="mt-3 border-t border-slate-200/70 pt-3">
        <div className="surface-content flex flex-col rounded-2xl p-2.5">
          <textarea
            rows={2}
            value={input}
            onChange={(e) => setInput(e.target.value)}
            onKeyDown={handleKeyDown}
            maxLength={MAX_INPUT_CHARS}
            placeholder="Ask about iPhone emissions, recycled materials, or live grid energy..."
            className="w-full resize-none bg-transparent text-sm text-[var(--text-primary)] placeholder:text-slate-400 focus:outline-none"
          />
          <div className="mt-2 flex items-center justify-between">
            <span
              className={`font-mono-tabular text-[11px] ${
                input.length > MAX_INPUT_CHARS * 0.9
                  ? "text-[var(--accent-warn)]"
                  : "text-[var(--text-secondary)]"
              }`}
            >
              {input.length} / {MAX_INPUT_CHARS}
            </span>

            {isStreaming ? (
              <button
                type="button"
                onClick={onStop}
                className="inline-flex items-center gap-1.5 rounded-full bg-slate-800 px-3.5 py-1.5 text-xs font-semibold text-white hover:bg-slate-700"
              >
                <Square className="h-3 w-3 fill-current" />
                Stop
              </button>
            ) : (
              <button
                type="submit"
                disabled={!input.trim() || input.length > MAX_INPUT_CHARS}
                className="inline-flex items-center gap-1.5 rounded-full bg-[var(--accent-eco)] px-4 py-1.5 text-xs font-semibold text-white shadow-sm transition hover:brightness-105 disabled:opacity-45"
              >
                <Send className="h-3.5 w-3.5" strokeWidth={1.8} />
                Send
              </button>
            )}
          </div>
        </div>
      </form>
    </section>
  );
}
