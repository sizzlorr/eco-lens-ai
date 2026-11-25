import {
  Leaf,
  LogOut,
  MessageSquare,
  Network,
  RotateCcw,
  ShieldCheck,
} from "lucide-react";
import type { ContextUsage, UserPublic } from "../types/schemas";
import { ContextFillIndicator } from "./ContextFillIndicator";

export type AppView = "chat" | "admin";
export type MobilePane = "chat" | "graph";

interface TopNavPillProps {
  user: UserPublic;
  activeView: AppView;
  onChangeView: (view: AppView) => void;
  mobilePane: MobilePane;
  onChangeMobilePane: (pane: MobilePane) => void;
  contextUsage: ContextUsage | null;
  onResetSession: () => void;
  onSignOut: () => void;
  isStreaming: boolean;
}

export function TopNavPill({
  user,
  activeView,
  onChangeView,
  mobilePane,
  onChangeMobilePane,
  contextUsage,
  onResetSession,
  onSignOut,
  isStreaming,
}: TopNavPillProps) {
  return (
    <header className="pointer-events-none fixed inset-x-4 top-3 z-20">
      <div className="glass-pill pointer-events-auto mx-auto flex w-full max-w-6xl min-w-0 items-center justify-between gap-2 px-3 py-1.5">
        <div className="flex shrink-0 items-center gap-2.5 pl-1">
          <div className="flex h-7 w-7 shrink-0 items-center justify-center rounded-full bg-emerald-600 text-white shadow-sm">
            <Leaf className="h-4 w-4" strokeWidth={1.8} />
          </div>
          <span className="whitespace-nowrap text-sm font-semibold tracking-tight text-[var(--text-primary)]">
            EcoLensAI
          </span>
        </div>

        <div className="flex items-center gap-1.5">
          {user.role === "admin" && (
            <div className="flex items-center rounded-full bg-slate-200/60 p-0.5 text-xs">
              <button
                type="button"
                onClick={() => onChangeView("chat")}
                className={`flex items-center gap-1.5 rounded-full px-3 py-1 font-medium transition ${
                  activeView === "chat"
                    ? "bg-white text-[var(--text-primary)] shadow-sm"
                    : "text-[var(--text-secondary)] hover:text-[var(--text-primary)]"
                }`}
              >
                <MessageSquare className="h-3.5 w-3.5" strokeWidth={1.6} />
                Copilot
              </button>
              <button
                type="button"
                onClick={() => onChangeView("admin")}
                className={`flex items-center gap-1.5 rounded-full px-3 py-1 font-medium transition ${
                  activeView === "admin"
                    ? "bg-white text-[var(--text-primary)] shadow-sm"
                    : "text-[var(--text-secondary)] hover:text-[var(--text-primary)]"
                }`}
              >
                <ShieldCheck className="h-3.5 w-3.5" strokeWidth={1.6} />
                Admin
              </button>
            </div>
          )}

          {activeView === "chat" && (
            <div className="flex items-center rounded-full bg-slate-200/60 p-0.5 text-xs lg:hidden">
              <button
                type="button"
                onClick={() => onChangeMobilePane("chat")}
                className={`flex items-center gap-1 rounded-full px-2.5 py-1 font-medium ${
                  mobilePane === "chat"
                    ? "bg-white text-[var(--text-primary)] shadow-sm"
                    : "text-[var(--text-secondary)]"
                }`}
              >
                <MessageSquare className="h-3 w-3" strokeWidth={1.6} />
                Chat
              </button>
              <button
                type="button"
                onClick={() => onChangeMobilePane("graph")}
                className={`flex items-center gap-1 rounded-full px-2.5 py-1 font-medium ${
                  mobilePane === "graph"
                    ? "bg-white text-[var(--text-primary)] shadow-sm"
                    : "text-[var(--text-secondary)]"
                }`}
              >
                <Network className="h-3 w-3" strokeWidth={1.6} />
                Graph
              </button>
            </div>
          )}
        </div>

        <div className="flex min-w-0 shrink-0 items-center gap-2">
          {activeView === "chat" && <ContextFillIndicator usage={contextUsage} />}

          {activeView === "chat" && (
            <button
              type="button"
              onClick={onResetSession}
              disabled={isStreaming}
              className="glass-pill flex shrink-0 items-center gap-1.5 whitespace-nowrap px-3 py-1.5 text-xs font-medium text-[var(--text-primary)] hover:bg-white disabled:opacity-50"
              title="Start a fresh conversation session"
            >
              <RotateCcw className="h-3.5 w-3.5 text-[var(--text-secondary)]" strokeWidth={1.6} />
              <span className="hidden md:inline">New Session</span>
            </button>
          )}

          <span className="hidden max-w-[160px] truncate rounded-full bg-slate-100/80 px-2.5 py-1 text-[11px] font-medium text-[var(--text-secondary)] xl:inline">
            {user.email}
          </span>

          <button
            type="button"
            onClick={onSignOut}
            className="glass-pill flex shrink-0 items-center gap-1 whitespace-nowrap px-2.5 py-1.5 text-xs font-medium text-[var(--text-secondary)] hover:text-[var(--accent-error)]"
            aria-label="Sign out"
          >
            <LogOut className="h-3.5 w-3.5" strokeWidth={1.6} />
          </button>
        </div>
      </div>
    </header>
  );
}
