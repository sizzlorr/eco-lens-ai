import { useCallback, useEffect, useState, type FormEvent } from "react";
import {
  Activity,
  FileText,
  Trash2,
  UploadCloud,
  Users,
} from "lucide-react";
import * as api from "../api/client";
import { ApiError } from "../api/client";
import { useAuth } from "../context/useAuth";
import type {
  AdminMetrics,
  DocumentDetail,
  DocumentSummary,
  IngestResult,
  UserPublic,
} from "../types/schemas";

const MAX_PDF_BYTES = 15 * 1024 * 1024;

export function AdminConsole() {
  const { user: currentUser } = useAuth();
  const [tab, setTab] = useState<"documents" | "users" | "metrics">("documents");
  const [documents, setDocuments] = useState<DocumentSummary[]>([]);
  const [selectedDoc, setSelectedDoc] = useState<DocumentDetail | null>(null);
  const [users, setUsers] = useState<UserPublic[]>([]);
  const [metrics, setMetrics] = useState<AdminMetrics | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  // Upload state
  const [file, setFile] = useState<File | null>(null);
  const [sourceUrl, setSourceUrl] = useState("");
  const [modelName, setModelName] = useState("");
  const [releaseYear, setReleaseYear] = useState("");
  const [uploading, setUploading] = useState(false);
  const [uploadSuccess, setUploadSuccess] = useState<IngestResult | null>(null);

  const loadAll = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [docsRes, usersRes, metricsRes] = await Promise.all([
        api.listDocuments(),
        api.listUsers(),
        api.getAdminMetrics(),
      ]);
      setDocuments(docsRes);
      setUsers(usersRes);
      setMetrics(metricsRes);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to load admin data");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadAll();
  }, [loadAll]);

  const handleUpload = async (e: FormEvent) => {
    e.preventDefault();
    if (!file) {
      return;
    }
    setError(null);
    setUploadSuccess(null);

    if (file.size > MAX_PDF_BYTES) {
      setError("PDF file exceeds the 15 MB upload limit.");
      return;
    }
    const headerText = await file.slice(0, 5).text();
    if (headerText !== "%PDF-") {
      setError("Selected file does not have valid %PDF- magic bytes.");
      return;
    }
    if (sourceUrl.trim() && !sourceUrl.trim().startsWith("https://")) {
      setError("Source URL must begin with https://");
      return;
    }

    setUploading(true);
    try {
      const res = await api.uploadDocument({
        file,
        sourceUrl,
        modelName,
        releaseYear,
      });
      setUploadSuccess(res);
      setFile(null);
      setSourceUrl("");
      setModelName("");
      setReleaseYear("");
      await loadAll();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "PDF ingestion failed");
    } finally {
      setUploading(false);
    }
  };

  const handleInspectDocument = async (documentId: string) => {
    try {
      const detail = await api.getDocument(documentId);
      setSelectedDoc(detail);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to load document details");
    }
  };

  const handleDeleteDocument = async (documentId: string) => {
    setError(null);
    try {
      await api.deleteDocument(documentId);
      if (selectedDoc?.id === documentId) {
        setSelectedDoc(null);
      }
      await loadAll();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to delete document");
    }
  };

  const handleToggleUserRole = async (target: UserPublic) => {
    setError(null);
    const nextRole = target.role === "admin" ? "user" : "admin";
    try {
      await api.updateUser(target.id, { role: nextRole });
      await loadAll();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to update user role");
    }
  };

  const handleToggleUserActive = async (target: UserPublic) => {
    setError(null);
    try {
      await api.updateUser(target.id, { is_active: !target.is_active });
      await loadAll();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to update user status");
    }
  };

  return (
    <main className="mx-auto flex h-screen max-w-6xl flex-col px-4 pb-6 pt-20">
      <div className="glass-chrome flex flex-1 flex-col overflow-hidden p-6">
        <div className="mb-4 flex flex-wrap items-center justify-between gap-3 border-b border-slate-200/70 pb-3">
          <div>
            <h1 className="text-base font-semibold text-[var(--text-primary)]">
              Knowledge Base &amp; RBAC Console
            </h1>
            <p className="text-xs text-[var(--text-secondary)]">
              Manage Apple PER PDF ingestion, structured LCA metrics, users, and audit logs.
            </p>
          </div>

          <div className="flex items-center rounded-full bg-slate-200/60 p-1 text-xs font-medium">
            <button
              type="button"
              onClick={() => setTab("documents")}
              className={`flex items-center gap-1.5 rounded-full px-3 py-1 ${
                tab === "documents" ? "bg-white text-[var(--text-primary)] shadow-sm" : "text-[var(--text-secondary)]"
              }`}
            >
              <FileText className="h-3.5 w-3.5" strokeWidth={1.6} />
              Documents
            </button>
            <button
              type="button"
              onClick={() => setTab("users")}
              className={`flex items-center gap-1.5 rounded-full px-3 py-1 ${
                tab === "users" ? "bg-white text-[var(--text-primary)] shadow-sm" : "text-[var(--text-secondary)]"
              }`}
            >
              <Users className="h-3.5 w-3.5" strokeWidth={1.6} />
              Users
            </button>
            <button
              type="button"
              onClick={() => setTab("metrics")}
              className={`flex items-center gap-1.5 rounded-full px-3 py-1 ${
                tab === "metrics" ? "bg-white text-[var(--text-primary)] shadow-sm" : "text-[var(--text-secondary)]"
              }`}
            >
              <Activity className="h-3.5 w-3.5" strokeWidth={1.6} />
              Audit &amp; Metrics
            </button>
          </div>
        </div>

        {error && (
          <div
            role="alert"
            className="mb-4 rounded-2xl border border-red-200 bg-red-50/90 px-4 py-2.5 text-xs text-[var(--accent-error)]"
          >
            {error}
          </div>
        )}

        <div className="flex-1 overflow-y-auto pr-1">
          {loading ? (
            <p className="text-xs text-[var(--text-secondary)]">Loading admin telemetry...</p>
          ) : tab === "documents" ? (
            <div className="space-y-5">
              <form onSubmit={handleUpload} className="surface-content rounded-2xl p-4">
                <div className="mb-3 flex items-center gap-2">
                  <UploadCloud className="h-4 w-4 text-[var(--accent-eco)]" strokeWidth={1.6} />
                  <h2 className="text-sm font-semibold text-[var(--text-primary)]">
                    Upload Apple PER PDF (max 15 MB, 20 pages)
                  </h2>
                </div>
                <div className="grid gap-3 md:grid-cols-4">
                  <input
                    type="file"
                    accept="application/pdf,.pdf"
                    onChange={(e) => setFile(e.target.files?.[0] ?? null)}
                    className="rounded-xl border border-slate-200 bg-white px-3 py-1.5 text-xs"
                  />
                  <input
                    type="url"
                    value={sourceUrl}
                    onChange={(e) => setSourceUrl(e.target.value)}
                    placeholder="https://www.apple.com/environment/..."
                    className="rounded-xl border border-slate-200 bg-white px-3 py-1.5 text-xs"
                  />
                  <input
                    type="text"
                    value={modelName}
                    onChange={(e) => setModelName(e.target.value)}
                    placeholder="Optional model override (e.g. iPhone 17)"
                    className="rounded-xl border border-slate-200 bg-white px-3 py-1.5 text-xs"
                  />
                  <div className="flex gap-2">
                    <input
                      type="number"
                      min={2007}
                      max={2035}
                      value={releaseYear}
                      onChange={(e) => setReleaseYear(e.target.value)}
                      placeholder="Year"
                      className="w-24 rounded-xl border border-slate-200 bg-white px-3 py-1.5 text-xs"
                    />
                    <button
                      type="submit"
                      disabled={!file || uploading}
                      className="flex-1 rounded-xl bg-[var(--accent-eco)] px-4 py-1.5 text-xs font-semibold text-white disabled:opacity-50"
                    >
                      {uploading ? "Ingesting..." : "Ingest PDF"}
                    </button>
                  </div>
                </div>
                {uploadSuccess && (
                  <p className="mt-2.5 text-xs font-medium text-[var(--accent-eco)]">
                    Ingested {uploadSuccess.model_name} ({uploadSuccess.release_year}):{" "}
                    {uploadSuccess.chunks_created} chunks, {uploadSuccess.lca_rows_created} LCA
                    rows.
                  </p>
                )}
              </form>

              <div className="surface-content overflow-x-auto rounded-2xl">
                <table className="w-full border-collapse text-left text-xs">
                  <thead className="bg-slate-50/90 text-[var(--text-secondary)]">
                    <tr>
                      <th className="px-4 py-2.5 font-semibold">Model</th>
                      <th className="px-4 py-2.5 font-semibold">Title</th>
                      <th className="px-4 py-2.5 font-semibold">Pages</th>
                      <th className="px-4 py-2.5 font-semibold">Chunks</th>
                      <th className="px-4 py-2.5 font-semibold">LCA Rows</th>
                      <th className="px-4 py-2.5 font-semibold text-right">Actions</th>
                    </tr>
                  </thead>
                  <tbody>
                    {documents.map((doc) => (
                      <tr key={doc.id} className="border-t border-slate-100">
                        <td className="px-4 py-2.5 font-semibold text-[var(--text-primary)]">
                          {doc.model_name} ({doc.release_year})
                        </td>
                        <td className="px-4 py-2.5 text-[var(--text-secondary)]">{doc.title}</td>
                        <td className="font-mono-tabular px-4 py-2.5">{doc.page_count}</td>
                        <td className="font-mono-tabular px-4 py-2.5">{doc.chunks_count}</td>
                        <td className="font-mono-tabular px-4 py-2.5">{doc.lca_rows_count}</td>
                        <td className="px-4 py-2.5 text-right">
                          <div className="inline-flex items-center gap-2">
                            <button
                              type="button"
                              onClick={() => void handleInspectDocument(doc.id)}
                              className="rounded-lg bg-slate-100 px-2.5 py-1 text-[11px] font-medium hover:bg-slate-200"
                            >
                              Inspect LCA
                            </button>
                            <button
                              type="button"
                              onClick={() => void handleDeleteDocument(doc.id)}
                              className="rounded-lg p-1 text-[var(--accent-error)] hover:bg-red-50"
                              aria-label={`Delete ${doc.model_name}`}
                            >
                              <Trash2 className="h-3.5 w-3.5" strokeWidth={1.6} />
                            </button>
                          </div>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>

              {selectedDoc && (
                <div className="surface-content rounded-2xl p-4">
                  <div className="mb-2 flex items-center justify-between">
                    <h3 className="text-xs font-semibold text-[var(--text-primary)]">
                      Extracted LCA Metrics — {selectedDoc.model_name}
                    </h3>
                    <button
                      type="button"
                      onClick={() => setSelectedDoc(null)}
                      className="text-xs text-[var(--text-secondary)] hover:underline"
                    >
                      Close
                    </button>
                  </div>
                  <div className="overflow-x-auto">
                    <table className="w-full text-left text-xs">
                      <thead className="text-[var(--text-secondary)]">
                        <tr>
                          <th className="py-1.5 pr-4">Storage</th>
                          <th className="py-1.5 pr-4">Total kg CO2e</th>
                          <th className="py-1.5 pr-4">Production %</th>
                          <th className="py-1.5 pr-4">Use %</th>
                          <th className="py-1.5 pr-4">Recycled %</th>
                          <th className="py-1.5">Fiber Pkg %</th>
                        </tr>
                      </thead>
                      <tbody>
                        {selectedDoc.lca_metrics.map((m) => (
                          <tr key={m.id} className="border-t border-slate-100 font-mono-tabular">
                            <td className="py-1.5 pr-4">{m.storage_gb} GB</td>
                            <td className="py-1.5 pr-4 font-semibold">{m.total_co2e_kg}</td>
                            <td className="py-1.5 pr-4">{m.production_pct ?? "—"}</td>
                            <td className="py-1.5 pr-4">{m.use_pct ?? "—"}</td>
                            <td className="py-1.5 pr-4">{m.recycled_total_pct ?? "—"}</td>
                            <td className="py-1.5">{m.fiber_packaging_pct ?? "—"}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </div>
              )}
            </div>
          ) : tab === "users" ? (
            <div className="surface-content overflow-x-auto rounded-2xl">
              <table className="w-full border-collapse text-left text-xs">
                <thead className="bg-slate-50/90 text-[var(--text-secondary)]">
                  <tr>
                    <th className="px-4 py-2.5 font-semibold">Email</th>
                    <th className="px-4 py-2.5 font-semibold">Role</th>
                    <th className="px-4 py-2.5 font-semibold">Status</th>
                    <th className="px-4 py-2.5 font-semibold text-right">Actions</th>
                  </tr>
                </thead>
                <tbody>
                  {users.map((u) => {
                    const isSelf = u.id === currentUser?.id;
                    return (
                      <tr key={u.id} className="border-t border-slate-100">
                        <td className="px-4 py-2.5 font-medium text-[var(--text-primary)]">
                          {u.email} {isSelf && <span className="text-[10px] text-slate-400">(you)</span>}
                        </td>
                        <td className="px-4 py-2.5 uppercase tracking-wide">{u.role}</td>
                        <td className="px-4 py-2.5">
                          <span
                            className={`rounded-full px-2 py-0.5 text-[11px] font-medium ${
                              u.is_active
                                ? "bg-emerald-50 text-[var(--accent-eco)]"
                                : "bg-red-50 text-[var(--accent-error)]"
                            }`}
                          >
                            {u.is_active ? "Active" : "Disabled"}
                          </span>
                        </td>
                        <td className="px-4 py-2.5 text-right">
                          <div className="inline-flex gap-2">
                            <button
                              type="button"
                              disabled={isSelf}
                              onClick={() => void handleToggleUserRole(u)}
                              className="rounded-lg bg-slate-100 px-2.5 py-1 text-[11px] font-medium hover:bg-slate-200 disabled:opacity-40"
                            >
                              Make {u.role === "admin" ? "User" : "Admin"}
                            </button>
                            <button
                              type="button"
                              disabled={isSelf}
                              onClick={() => void handleToggleUserActive(u)}
                              className="rounded-lg bg-slate-100 px-2.5 py-1 text-[11px] font-medium hover:bg-slate-200 disabled:opacity-40"
                            >
                              {u.is_active ? "Deactivate" : "Activate"}
                            </button>
                          </div>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          ) : (
            <div className="space-y-4">
              {metrics && (
                <div className="grid grid-cols-2 gap-3 sm:grid-cols-5">
                  {[
                    ["Users", metrics.users_count],
                    ["Documents", metrics.documents_count],
                    ["RAG Chunks", metrics.document_chunks_count],
                    ["LCA Rows", metrics.product_lca_metrics_count],
                    ["Chat Sessions", metrics.chat_sessions_count],
                  ].map(([label, val]) => (
                    <div key={String(label)} className="surface-content rounded-2xl p-3">
                      <p className="text-[11px] text-[var(--text-secondary)]">{label}</p>
                      <p className="font-mono-tabular mt-1 text-lg font-semibold text-[var(--text-primary)]">
                        {val}
                      </p>
                    </div>
                  ))}
                </div>
              )}

              <div className="surface-content overflow-x-auto rounded-2xl">
                <table className="w-full border-collapse text-left text-xs">
                  <thead className="bg-slate-50/90 text-[var(--text-secondary)]">
                    <tr>
                      <th className="px-4 py-2.5 font-semibold">Timestamp</th>
                      <th className="px-4 py-2.5 font-semibold">Event</th>
                      <th className="px-4 py-2.5 font-semibold">Request ID</th>
                      <th className="px-4 py-2.5 font-semibold">Details</th>
                    </tr>
                  </thead>
                  <tbody>
                    {(metrics?.recent_audit_logs ?? []).map((entry) => (
                      <tr key={entry.id} className="border-t border-slate-100">
                        <td className="font-mono-tabular whitespace-nowrap px-4 py-2 text-[11px] text-[var(--text-secondary)]">
                          {entry.timestamp}
                        </td>
                        <td className="px-4 py-2 font-medium text-[var(--text-primary)]">
                          {entry.event_type}
                        </td>
                        <td className="font-mono-tabular px-4 py-2 text-[11px] text-[var(--text-secondary)]">
                          {entry.request_id.slice(0, 8)}
                        </td>
                        <td className="font-mono-tabular px-4 py-2 text-[11px] text-[var(--text-secondary)]">
                          {JSON.stringify(entry.details)}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}
        </div>
      </div>
    </main>
  );
}
