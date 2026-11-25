import { useState } from "react";
import { Gauge } from "lucide-react";
import type { ContextUsage } from "../types/schemas";

interface ContextFillIndicatorProps {
  usage: ContextUsage | null;
}

export function ContextFillIndicator({ usage }: ContextFillIndicatorProps) {
  const [open, setOpen] = useState(false);

  const fillPct = usage?.fill_pct ?? 0;
  const barColor =
    fillPct > 85
      ? "bg-[var(--accent-error)]"
      : fillPct >= 70
        ? "bg-[var(--accent-warn)]"
        : "bg-[var(--accent-eco)]";

  return (
    <div className="relative">
      <button
        type="button"
        onClick={() => setOpen((prev) => !prev)}
        className="glass-pill flex items-center gap-2 px-3 py-1.5 text-xs font-medium text-[var(--text-primary)]"
        aria-expanded={open}
        aria-label="Live Context Fill Indicator"
      >
        <Gauge className="h-3.5 w-3.5 text-[var(--accent-eco)]" strokeWidth={1.6} />
        <span className="hidden sm:inline text-[var(--text-secondary)]">Context</span>
        <div className="h-1.5 w-14 overflow-hidden rounded-full bg-slate-200/80">
          <div
            className={`h-full rounded-full transition-all duration-300 ${barColor}`}
            style={{ width: `${Math.min(100, Math.max(0, fillPct))}%` }}
          />
        </div>
        <span className="font-mono-tabular text-[11px] font-semibold">{fillPct.toFixed(0)}%</span>
      </button>

      {open && (
        <div
          className="glass-chrome absolute right-0 top-11 z-30 w-64 p-4 text-xs"
          role="region"
          aria-label="Context token breakdown"
        >
          <div className="mb-2 flex items-center justify-between font-semibold text-[var(--text-primary)]">
            <span>Turn Token Budget</span>
            <span className="font-mono-tabular text-[11px] text-[var(--text-secondary)]">
              {usage ? `${usage.total_tokens} / ${usage.budget_tokens}` : "0 / 9500"}
            </span>
          </div>
          <div className="space-y-1.5 text-[var(--text-secondary)]">
            <div className="flex justify-between">
              <span>Chat History (cap 2,500)</span>
              <span className="font-mono-tabular font-medium text-[var(--text-primary)]">
                {usage?.history_tokens ?? 0}
              </span>
            </div>
            <div className="flex justify-between">
              <span>RAG Chunks (cap 3,500)</span>
              <span className="font-mono-tabular font-medium text-[var(--text-primary)]">
                {usage?.rag_tokens ?? 0}
              </span>
            </div>
            <div className="flex justify-between">
              <span>External Tools (cap 1,500)</span>
              <span className="font-mono-tabular font-medium text-[var(--text-primary)]">
                {usage?.tool_tokens ?? 0}
              </span>
            </div>
            <div className="flex justify-between">
              <span>Model Output (cap 2,000)</span>
              <span className="font-mono-tabular font-medium text-[var(--text-primary)]">
                {usage?.output_tokens ?? 0}
              </span>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
