import { z } from "zod";

export const UserRoleSchema = z.enum(["user", "admin"]);

export const UserPublicSchema = z.object({
  id: z.string().uuid(),
  email: z.string().email(),
  role: UserRoleSchema,
  is_active: z.boolean(),
  created_at: z.string(),
});
export type UserPublic = z.infer<typeof UserPublicSchema>;

export const AuthResponseSchema = z.object({
  access_token: z.string().min(1),
  token_type: z.literal("bearer"),
  expires_in: z.number().int().positive(),
  user: UserPublicSchema,
});
export type AuthResponse = z.infer<typeof AuthResponseSchema>;

export const CitationItemSchema = z.object({
  index: z.number().int().min(1),
  document_title: z.string(),
  model_name: z.string(),
  release_year: z.number().int(),
  page_number: z.number().int().min(1),
  section_title: z.string(),
  snippet: z.string(),
  source_url: z.string().nullable().optional(),
});
export type CitationItem = z.infer<typeof CitationItemSchema>;

export const ChartDatasetSchema = z.object({
  label: z.string().min(1),
  data: z.array(z.number().finite()),
});

export const ChartSpecSchema = z
  .object({
    chart_type: z.enum(["bar", "grouped_bar", "stacked_bar", "line"]),
    title: z.string().min(1),
    unit: z.string().min(1),
    labels: z.array(z.string().min(1)).min(1),
    datasets: z.array(ChartDatasetSchema).min(1),
  })
  .superRefine((spec, ctx) => {
    for (const [idx, ds] of spec.datasets.entries()) {
      if (ds.data.length !== spec.labels.length) {
        ctx.addIssue({
          code: z.ZodIssueCode.custom,
          path: ["datasets", idx, "data"],
          message: `Dataset "${ds.label}" length (${ds.data.length}) must match labels length (${spec.labels.length})`,
        });
      }
    }
  });
export type ChartSpec = z.infer<typeof ChartSpecSchema>;

export function parseChartSpec(raw: unknown): ChartSpec | null {
  const res = ChartSpecSchema.safeParse(raw);
  return res.success ? res.data : null;
}

export const ContextUsageSchema = z.object({
  history_tokens: z.number().int().min(0),
  rag_tokens: z.number().int().min(0),
  tool_tokens: z.number().int().min(0),
  output_tokens: z.number().int().min(0),
  total_tokens: z.number().int().min(0),
  budget_tokens: z.number().int().min(1),
  fill_pct: z.number().min(0).max(100),
});
export type ContextUsage = z.infer<typeof ContextUsageSchema>;

export const ChatMessageSchema = z.object({
  role: z.enum(["user", "assistant"]),
  content: z.string(),
  created_at: z.string(),
  citations: z.array(CitationItemSchema).default([]),
  chart_spec: ChartSpecSchema.nullable().optional(),
});
export type ChatMessage = z.infer<typeof ChatMessageSchema>;

export const SessionResponseSchema = z.object({
  thread_id: z.string().uuid(),
  messages: z.array(ChatMessageSchema).default([]),
  running_summary: z.string().default(""),
  active_entities: z.record(z.unknown()).default({}),
  context_usage: ContextUsageSchema.nullable().optional(),
});
export type SessionResponse = z.infer<typeof SessionResponseSchema>;

// --- SSE Event Payloads ---
export const NodeStartedDataSchema = z.object({
  node: z.string(),
});

export const NodeCompletedDataSchema = z.object({
  node: z.string(),
  latency_ms: z.number(),
});

export const StateDiffDataSchema = z.object({
  node: z.string(),
  diff: z.record(z.unknown()),
});

export const TokenDataSchema = z.object({
  text: z.string(),
});

export const ToolCalledDataSchema = z.object({
  tool: z.string(),
  hint: z.string().optional(),
});

export const ToolResultDataSchema = z.object({
  tool: z.string(),
  status: z.enum(["ok", "blocked", "error"]),
  summary: z.string(),
});

export const CitationsEventDataSchema = z.object({
  citations: z.array(CitationItemSchema),
});

export const DoneEventDataSchema = z.object({
  thread_id: z.string().uuid(),
  request_id: z.string(),
});

export const ErrorEventDataSchema = z.object({
  error: z.string(),
  request_id: z.string().optional(),
});

// --- Admin Schemas ---
export const DocumentSummarySchema = z.object({
  id: z.string().uuid(),
  title: z.string(),
  model_name: z.string(),
  release_year: z.number().int(),
  source_url: z.string().nullable(),
  file_sha256: z.string(),
  page_count: z.number().int(),
  status: z.string(),
  chunks_count: z.number().int(),
  lca_rows_count: z.number().int(),
  created_at: z.string(),
});
export type DocumentSummary = z.infer<typeof DocumentSummarySchema>;

export const LcaMetricViewSchema = z.object({
  id: z.string().uuid(),
  model_name: z.string(),
  release_year: z.number().int(),
  storage_gb: z.number().int(),
  total_co2e_kg: z.number(),
  production_pct: z.number().nullable(),
  transport_pct: z.number().nullable(),
  use_pct: z.number().nullable(),
  end_of_life_pct: z.number().nullable(),
  recycled_total_pct: z.number().nullable(),
  fiber_packaging_pct: z.number().nullable(),
  source_page: z.number().int().nullable(),
});
export type LcaMetricView = z.infer<typeof LcaMetricViewSchema>;

export const DocumentDetailSchema = DocumentSummarySchema.extend({
  lca_metrics: z.array(LcaMetricViewSchema),
});
export type DocumentDetail = z.infer<typeof DocumentDetailSchema>;

export const IngestResultSchema = z.object({
  document_id: z.string().uuid(),
  title: z.string(),
  model_name: z.string(),
  release_year: z.number().int(),
  page_count: z.number().int(),
  chunks_created: z.number().int(),
  lca_rows_created: z.number().int(),
  file_sha256: z.string(),
  status: z.string(),
});
export type IngestResult = z.infer<typeof IngestResultSchema>;

export const AuditLogViewSchema = z.object({
  id: z.string().uuid(),
  timestamp: z.string(),
  request_id: z.string(),
  user_id: z.string().uuid().nullable(),
  ip_hash: z.string().nullable(),
  event_type: z.string(),
  details: z.record(z.unknown()),
});
export type AuditLogView = z.infer<typeof AuditLogViewSchema>;

export const AdminMetricsSchema = z.object({
  users_count: z.number().int(),
  documents_count: z.number().int(),
  document_chunks_count: z.number().int(),
  product_lca_metrics_count: z.number().int(),
  chat_sessions_count: z.number().int(),
  recent_audit_logs: z.array(AuditLogViewSchema),
});
export type AdminMetrics = z.infer<typeof AdminMetricsSchema>;
