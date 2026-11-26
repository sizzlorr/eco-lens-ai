import { useState, type FormEvent } from "react";
import { Leaf, Lock, Mail } from "lucide-react";
import { ApiError } from "../api/client";
import { useAuth } from "../context/useAuth";

export function AuthScreen() {
  const { signIn } = useAuth();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault();
    setError(null);
    setSubmitting(true);
    try {
      await signIn(email.trim(), password);
    } catch (err) {
      if (err instanceof ApiError) {
        setError(err.message);
      } else {
        setError("Unable to authenticate. Please try again.");
      }
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <main className="eco-canvas-bg flex min-h-screen items-center justify-center p-4">
      <section className="glass-chrome w-full max-w-md p-7">
        <div className="mb-6 flex items-center gap-3">
          <div className="flex h-11 w-11 items-center justify-center rounded-2xl bg-emerald-600 text-white shadow-md">
            <Leaf className="h-5 w-5" strokeWidth={1.8} />
          </div>
          <div>
            <h1 className="text-lg font-semibold tracking-tight text-[var(--text-primary)]">
              EcoLensAI Copilot
            </h1>
            <p className="text-xs text-[var(--text-secondary)]">
              Apple Product Environmental Reports &amp; LCA Intelligence
            </p>
          </div>
        </div>

        <form onSubmit={handleSubmit} className="space-y-4">
          <label className="block">
            <span className="mb-1.5 block text-xs font-medium text-[var(--text-secondary)]">
              Email
            </span>
            <div className="relative">
              <Mail
                className="pointer-events-none absolute left-3.5 top-2.5 h-4 w-4 text-slate-400"
                strokeWidth={1.6}
              />
              <input
                type="email"
                required
                autoComplete="email"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                placeholder="user@local.dev"
                className="w-full rounded-2xl border border-slate-200/80 bg-white/90 py-2 pl-10 pr-3 text-sm text-[var(--text-primary)] outline-none focus:border-[var(--accent-active)] focus:ring-2 focus:ring-[var(--accent-active)]/20"
              />
            </div>
          </label>

          <label className="block">
            <span className="mb-1.5 block text-xs font-medium text-[var(--text-secondary)]">
              Password
            </span>
            <div className="relative">
              <Lock
                className="pointer-events-none absolute left-3.5 top-2.5 h-4 w-4 text-slate-400"
                strokeWidth={1.6}
              />
              <input
                type="password"
                required
                minLength={1}
                autoComplete="current-password"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                placeholder="••••••••••••"
                className="w-full rounded-2xl border border-slate-200/80 bg-white/90 py-2 pl-10 pr-3 text-sm text-[var(--text-primary)] outline-none focus:border-[var(--accent-active)] focus:ring-2 focus:ring-[var(--accent-active)]/20"
              />
            </div>
          </label>

          {error && (
            <div
              role="alert"
              className="rounded-2xl border border-red-200 bg-red-50/90 px-3.5 py-2.5 text-xs text-[var(--accent-error)]"
            >
              {error}
            </div>
          )}

          <button
            type="submit"
            disabled={submitting}
            className="w-full rounded-2xl bg-[var(--accent-eco)] py-2.5 text-sm font-semibold text-white shadow-sm transition hover:brightness-105 disabled:opacity-60"
          >
            {submitting ? "Please wait..." : "Sign In"}
          </button>
        </form>
      </section>
    </main>
  );
}
