import { z } from "zod";
import {
  AdminMetricsSchema,
  AuthResponseSchema,
  DocumentDetailSchema,
  DocumentSummarySchema,
  IngestResultSchema,
  SessionResponseSchema,
  UserPublicSchema,
  type AdminMetrics,
  type AuthResponse,
  type DocumentDetail,
  type DocumentSummary,
  type IngestResult,
  type SessionResponse,
  type UserPublic,
} from "../types/schemas";

const API_BASE = "/api/v1";
const TAB_SESSION_KEY = "ecolens_tab_session";

export function hasTabSession(): boolean {
  try {
    return window.sessionStorage.getItem(TAB_SESSION_KEY) === "1";
  } catch {
    return false;
  }
}

export function markTabSession(): void {
  try {
    window.sessionStorage.setItem(TAB_SESSION_KEY, "1");
  } catch {
    // Ignore storage unavailability in restricted contexts.
  }
}

export function clearTabSession(): void {
  try {
    window.sessionStorage.removeItem(TAB_SESSION_KEY);
  } catch {
    // Ignore storage unavailability in restricted contexts.
  }
}

// Keep short-lived JWT access token strictly in memory (never localStorage/sessionStorage).
let inMemoryAccessToken: string | null = null;
let refreshInFlight: Promise<AuthResponse | null> | null = null;

export function getAccessToken(): string | null {
  return inMemoryAccessToken;
}

export function setAccessToken(token: string | null): void {
  inMemoryAccessToken = token;
}

export class ApiError extends Error {
  status: number;
  requestId?: string;

  constructor(status: number, message: string, requestId?: string) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.requestId = requestId;
  }
}

async function parseErrorResponse(response: Response): Promise<ApiError> {
  try {
    const data = (await response.json()) as {
      detail?: string;
      title?: string;
      error?: string;
      request_id?: string;
    };
    const msg = data.detail || data.error || data.title || `Request failed (${response.status})`;
    return new ApiError(response.status, msg, data.request_id);
  } catch {
    return new ApiError(response.status, `Request failed (${response.status})`);
  }
}

export async function refreshSession(): Promise<AuthResponse | null> {
  if (refreshInFlight) {
    return refreshInFlight;
  }

  refreshInFlight = (async () => {
    try {
      const response = await fetch(`${API_BASE}/auth/refresh`, {
        method: "POST",
        credentials: "include",
      });
      if (!response.ok) {
        inMemoryAccessToken = null;
        return null;
      }
      const parsed = AuthResponseSchema.parse(await response.json());
      inMemoryAccessToken = parsed.access_token;
      return parsed;
    } catch {
      inMemoryAccessToken = null;
      return null;
    } finally {
      refreshInFlight = null;
    }
  })();

  return refreshInFlight;
}

export async function apiFetch<T>(
  path: string,
  options: RequestInit = {},
  schema?: z.ZodType<T, z.ZodTypeDef, unknown>,
  retryOnUnauthorized = true
): Promise<T> {
  const headers = new Headers(options.headers);
  if (inMemoryAccessToken) {
    headers.set("Authorization", `Bearer ${inMemoryAccessToken}`);
  }
  if (!(options.body instanceof FormData) && options.body && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }

  const response = await fetch(`${API_BASE}${path}`, {
    ...options,
    headers,
    credentials: "include",
  });

  if (response.status === 401 && retryOnUnauthorized && !path.startsWith("/auth/")) {
    const refreshed = await refreshSession();
    if (refreshed) {
      return apiFetch(path, options, schema, false);
    }
  }

  if (!response.ok) {
    throw await parseErrorResponse(response);
  }

  if (response.status === 204) {
    return undefined as T;
  }

  const jsonData: unknown = await response.json();
  return schema ? schema.parse(jsonData) : (jsonData as T);
}

// --- Auth ---
export async function login(email: string, password: string): Promise<AuthResponse> {
  const res = await apiFetch(
    "/auth/login",
    {
      method: "POST",
      body: JSON.stringify({ email, password }),
    },
    AuthResponseSchema,
    false
  );
  inMemoryAccessToken = res.access_token;
  return res;
}

export async function register(email: string, password: string): Promise<AuthResponse> {
  const res = await apiFetch(
    "/auth/register",
    {
      method: "POST",
      body: JSON.stringify({ email, password }),
    },
    AuthResponseSchema,
    false
  );
  inMemoryAccessToken = res.access_token;
  return res;
}

export async function logout(): Promise<void> {
  try {
    await apiFetch<void>("/auth/logout", { method: "POST" }, undefined, false);
  } finally {
    inMemoryAccessToken = null;
  }
}

export async function getMe(): Promise<UserPublic> {
  return apiFetch("/auth/me", { method: "GET" }, UserPublicSchema);
}

// --- Chat Session ---
export async function getActiveSession(): Promise<SessionResponse> {
  return apiFetch("/chat/session", { method: "GET" }, SessionResponseSchema);
}

export async function resetActiveSession(): Promise<SessionResponse> {
  return apiFetch("/chat/session/reset", { method: "POST" }, SessionResponseSchema);
}

// --- Admin ---
export async function listDocuments(): Promise<DocumentSummary[]> {
  return apiFetch("/admin/documents", { method: "GET" }, z.array(DocumentSummarySchema));
}

export async function getDocument(documentId: string): Promise<DocumentDetail> {
  return apiFetch(`/admin/documents/${documentId}`, { method: "GET" }, DocumentDetailSchema);
}

export async function uploadDocument(params: {
  file: File;
  sourceUrl?: string;
  modelName?: string;
  releaseYear?: string;
}): Promise<IngestResult> {
  const form = new FormData();
  form.append("file", params.file);
  if (params.sourceUrl?.trim()) {
    form.append("source_url", params.sourceUrl.trim());
  }
  if (params.modelName?.trim()) {
    form.append("model_name", params.modelName.trim());
  }
  if (params.releaseYear?.trim()) {
    form.append("release_year", params.releaseYear.trim());
  }

  return apiFetch(
    "/admin/documents",
    {
      method: "POST",
      body: form,
    },
    IngestResultSchema
  );
}

export async function deleteDocument(documentId: string): Promise<void> {
  return apiFetch<void>(`/admin/documents/${documentId}`, { method: "DELETE" });
}

export async function listUsers(): Promise<UserPublic[]> {
  return apiFetch("/admin/users", { method: "GET" }, z.array(UserPublicSchema));
}

export async function updateUser(
  userId: string,
  patch: { role?: "user" | "admin"; is_active?: boolean }
): Promise<UserPublic> {
  return apiFetch(
    `/admin/users/${userId}`,
    {
      method: "PATCH",
      body: JSON.stringify(patch),
    },
    UserPublicSchema
  );
}

export async function getAdminMetrics(): Promise<AdminMetrics> {
  return apiFetch("/admin/metrics", { method: "GET" }, AdminMetricsSchema);
}
