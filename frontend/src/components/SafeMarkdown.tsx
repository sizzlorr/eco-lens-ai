import { Children, cloneElement, isValidElement, type ReactNode } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";

import { convertHtmlSupSub, normalizeLatexUnits } from "./textCleanup";

interface SafeMarkdownProps {
  content: string;
  onCitationClick?: (index: number) => void;
  compact?: boolean;
}

const CITATION_SPLIT_RE = /(\[\d+(?:\s*,\s*\d+)*\][.,;:!?)]*)/g;
const CITATION_GROUP_RE = /^\[(\d+(?:\s*,\s*\d+)*)\]([.,;:!?)]*)$/;

function renderTextWithCitations(
  children: ReactNode,
  onCitationClick?: (index: number) => void
): ReactNode {
  return Children.map(children, (child) => {
    if (typeof child === "string") {
      const parts = child.split(CITATION_SPLIT_RE);
      if (parts.length === 1) {
        return child;
      }
      return parts.map((part, idx) => {
        const match = CITATION_GROUP_RE.exec(part);
        if (!match) {
          return part;
        }
        const indices = match[1].split(",").map((num) => Number(num.trim()));
        const trailingPunct = match[2] ?? "";
        return (
          <span key={`cit-${indices.join("-")}-${idx}`} className="whitespace-nowrap">
            {indices.map((citationIndex, innerIdx) => (
              <button
                key={`cit-${citationIndex}-${idx}-${innerIdx}`}
                type="button"
                className="citation-pill font-mono-tabular"
                onClick={() => onCitationClick?.(citationIndex)}
                aria-label={`View source citation ${citationIndex}`}
              >
                [{citationIndex}]
              </button>
            ))}
            {trailingPunct}
          </span>
        );
      });
    }

    if (isValidElement<{ children?: ReactNode }>(child) && child.props.children !== undefined) {
      return cloneElement(child, {
        ...child.props,
        children: renderTextWithCitations(child.props.children, onCitationClick),
      });
    }

    return child;
  });
}

export function SafeMarkdown({ content, onCitationClick, compact = false }: SafeMarkdownProps) {
  const normalizedContent = convertHtmlSupSub(normalizeLatexUnits(content));
  const headingMargin = compact ? "mb-1.5 mt-1 first:mt-0" : "mb-2 mt-2 first:mt-0";
  const blockMargin = compact ? "mb-1.5 last:mb-0" : "mb-2.5 last:mb-0";

  return (
    <div
      className={
        compact
          ? "max-w-none text-xs leading-relaxed text-[var(--text-secondary)]"
          : "prose-sm max-w-none leading-relaxed text-[var(--text-primary)]"
      }
    >
      <ReactMarkdown
        remarkPlugins={[remarkGfm]}
        components={{
          a: ({ href, children }) => {
            if (typeof href === "string" && href.startsWith("https://")) {
              return (
                <a
                  href={href}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="font-medium text-[var(--accent-active)] underline decoration-[var(--accent-active)]/40 underline-offset-2 hover:decoration-[var(--accent-active)]"
                >
                  {children}
                </a>
              );
            }
            return <span className="text-[var(--text-secondary)]">{children}</span>;
          },
          img: ({ alt }) =>
            alt ? <span className="text-[var(--text-secondary)]">{alt}</span> : null,
          h1: ({ children }) => (
            <h1
              className={`${headingMargin} font-semibold text-[var(--text-primary)] ${
                compact ? "text-xs" : "text-base"
              }`}
            >
              {renderTextWithCitations(children, onCitationClick)}
            </h1>
          ),
          h2: ({ children }) => (
            <h2
              className={`${headingMargin} font-semibold text-[var(--text-primary)] ${
                compact ? "text-xs" : "text-sm"
              }`}
            >
              {renderTextWithCitations(children, onCitationClick)}
            </h2>
          ),
          h3: ({ children }) => (
            <h3
              className={`${headingMargin} font-semibold text-[var(--text-primary)] ${
                compact ? "text-xs" : "text-sm"
              }`}
            >
              {renderTextWithCitations(children, onCitationClick)}
            </h3>
          ),
          h4: ({ children }) => (
            <h4 className={`${headingMargin} text-xs font-semibold text-[var(--text-primary)]`}>
              {renderTextWithCitations(children, onCitationClick)}
            </h4>
          ),
          p: ({ children }) => (
            <p className={blockMargin}>{renderTextWithCitations(children, onCitationClick)}</p>
          ),
          li: ({ children }) => (
            <li className={compact ? "mb-0.5" : "mb-1"}>
              {renderTextWithCitations(children, onCitationClick)}
            </li>
          ),
          ul: ({ children }) => <ul className={`${blockMargin} list-disc pl-4`}>{children}</ul>,
          ol: ({ children }) => <ol className={`${blockMargin} list-decimal pl-4`}>{children}</ol>,
          blockquote: ({ children }) => (
            <blockquote className="my-2 border-l-2 border-[var(--accent-eco)] pl-3 text-[var(--text-secondary)]">
              {renderTextWithCitations(children, onCitationClick)}
            </blockquote>
          ),
          table: ({ children }) => (
            <div className="my-3 overflow-x-auto rounded-xl border border-slate-200/80 bg-white">
              <table className="w-full border-collapse text-left text-xs">{children}</table>
            </div>
          ),
          thead: ({ children }) => <thead className="bg-slate-50/90">{children}</thead>,
          th: ({ children }) => (
            <th className="border-b border-slate-200 px-3 py-2 font-semibold text-[var(--text-primary)]">
              {renderTextWithCitations(children, onCitationClick)}
            </th>
          ),
          td: ({ children }) => (
            <td className="border-b border-slate-100 px-3 py-2 text-[var(--text-secondary)]">
              {renderTextWithCitations(children, onCitationClick)}
            </td>
          ),
          code: ({ children, className }) => {
            const isBlock = Boolean(className);
            if (isBlock) {
              return (
                <code className="font-mono-tabular block overflow-x-auto rounded-xl bg-slate-900/95 p-3 text-xs text-slate-100">
                  {children}
                </code>
              );
            }
            return (
              <code className="font-mono-tabular rounded-md bg-slate-100 px-1.5 py-0.5 text-xs text-slate-800">
                {children}
              </code>
            );
          },
        }}
      >
        {normalizedContent}
      </ReactMarkdown>
    </div>
  );
}
