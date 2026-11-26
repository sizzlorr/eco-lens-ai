import { useEffect } from "react";
import { BookOpen, ExternalLink, X } from "lucide-react";
import type { CitationItem } from "../types/schemas";
import { SafeMarkdown } from "./SafeMarkdown";
import { prettifySourceSnippet } from "./textCleanup";

interface SourcesDrawerProps {
  isOpen: boolean;
  citations: CitationItem[];
  highlightedIndex: number | null;
  onClose: () => void;
}

export function SourcesDrawer({
  isOpen,
  citations,
  highlightedIndex,
  onClose,
}: SourcesDrawerProps) {
  useEffect(() => {
    if (!isOpen) {
      return;
    }
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        onClose();
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [isOpen, onClose]);

  if (!isOpen) {
    return null;
  }

  return (
    <div
      className="fixed inset-0 z-30 flex justify-start bg-slate-900/15 backdrop-blur-[2px]"
      onClick={onClose}
      role="dialog"
      aria-modal="true"
      aria-label="Grounded PER Sources"
    >
      <aside
        className="glass-chrome m-3 flex h-[calc(100vh-1.5rem)] w-full max-w-md flex-col p-5"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="mb-4 flex items-center justify-between border-b border-slate-200/70 pb-3">
          <div className="flex items-center gap-2">
            <BookOpen className="h-4 w-4 text-[var(--accent-eco)]" strokeWidth={1.6} />
            <h2 className="text-sm font-semibold text-[var(--text-primary)]">
              Grounded Sources ({citations.length})
            </h2>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="glass-pill flex h-8 w-8 items-center justify-center text-[var(--text-secondary)] hover:text-[var(--text-primary)]"
            aria-label="Close sources drawer"
          >
            <X className="h-4 w-4" strokeWidth={1.6} />
          </button>
        </div>

        <div className="flex-1 space-y-3 overflow-y-auto pr-1">
          {citations.length === 0 ? (
            <p className="text-xs text-[var(--text-secondary)]">
              No cited PER sources were attached to this response.
            </p>
          ) : (
            citations.map((cit) => {
              const isHighlighted = highlightedIndex === cit.index;
              const safeHref =
                cit.source_url && cit.source_url.startsWith("https://")
                  ? cit.source_url
                  : null;
              return (
                <article
                  key={cit.index}
                  className={`surface-content rounded-2xl p-3.5 transition ${
                    isHighlighted
                      ? "ring-2 ring-[var(--accent-eco)]/70"
                      : "border border-slate-200/80"
                  }`}
                >
                  <div className="mb-1.5 flex items-start justify-between gap-2">
                    <div className="flex items-center gap-2">
                      <span className="citation-pill font-mono-tabular">[{cit.index}]</span>
                      <span className="text-xs font-semibold text-[var(--text-primary)]">
                        {cit.model_name} ({cit.release_year})
                      </span>
                    </div>
                    <span className="font-mono-tabular rounded-full bg-slate-100 px-2 py-0.5 text-[11px] text-[var(--text-secondary)]">
                      Page {cit.page_number}
                    </span>
                  </div>

                  <p className="text-xs font-medium text-[var(--text-primary)]">
                    {cit.document_title}
                    {cit.section_title ? ` — ${cit.section_title}` : ""}
                  </p>

                  <div className="mt-2 rounded-xl border border-slate-200/70 bg-slate-50/90 p-2.5 text-xs leading-relaxed text-[var(--text-secondary)]">
                    <SafeMarkdown content={prettifySourceSnippet(cit.snippet)} compact />
                  </div>

                  {safeHref && (
                    <a
                      href={safeHref}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="mt-2 inline-flex items-center gap-1 text-[11px] font-medium text-[var(--accent-active)] hover:underline"
                    >
                      Open Official Report
                      <ExternalLink className="h-3 w-3" strokeWidth={1.6} />
                    </a>
                  )}
                </article>
              );
            })
          )}
        </div>
      </aside>
    </div>
  );
}
