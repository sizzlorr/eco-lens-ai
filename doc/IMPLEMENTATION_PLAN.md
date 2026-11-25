# Phased Implementation & Integration Plan (Phases 1–5) — EcoLensAI

- **Canonical Spec:** [`doc/TECH_SPEC.md`](./TECH_SPEC.md) (Section 8 Eco-Equivalency Visualizer is deferred as post-MVP unless explicitly requested)
- **Project Rules:** [`AGENTS.md`](../AGENTS.md)
- **Target Architecture:** Stateless Raspberry Pi (`linux/arm64`, `< 600 MB` total RAM) + NeonDB (`dev` & `prod` branches) + Cloud LLMs/Embeddings (`gemini-3.8-flash`, `gemini-embedding-001`, OpenRouter fallback)

---

## Status & Open Decisions (Edit Inline Before Starting)

| Area | Proposed Default | Alternative / Notes | Status |
| :--- | :--- | :--- | :--- |
| Starter cleanup & Git init | Retire `src/pythonproject`, root `pyproject.toml`, `uv.lock`; run `git init` in Phase 1 | Keep root `pyproject.toml` as workspace wrapper | Approved (git already initialized; starter files removed) |
| Carbon-intensity external APIs | Zero-key public ecology APIs (`api.energy-charts.info`, `air-quality-api.open-meteo.com`, `api.open-meteo.com`) | Add Electricity Maps if API key is available | Approved (zero-key public APIs: Fraunhofer Energy-Charts & Open-Meteo Air Quality/Solar) |
| Edge reverse proxy (Phase 5) | `nginxinc/nginx-unprivileged:alpine` (~15–20 MB RAM; `cloudflared` handles TLS) | Caddy (~35–45 MB RAM, simpler config) | Approved (`nginxinc/nginx-unprivileged:alpine`) |
| Access token transport (Phases 2 & 4) | 15-min JWT in React memory (`Authorization: Bearer`) + `HttpOnly; Secure; SameSite=Lax` refresh cookie | Store both access & refresh tokens in `HttpOnly` cookies | Approved (15-min JWT in React memory + HttpOnly; Secure; SameSite=Lax refresh cookie) |
| Frontend Node runtime | Upgrade local Node `v18.19.1` → Node 20 LTS before Phase 4 (or run inside Docker `node:20-alpine`) | Pin Vite 5 / ESLint versions for Node 18 | Approved (Node 22.22.3 via nvm) |
| Local PDF storage & secrets | `.env.example` committed, `.env` gitignored, PDFs in `doc/pdf-storage/`, NeonDB `dev` & `prod` | — | Approved |

---

## Phase 1 — Repository Scaffold, Configuration & NeonDB Schema Setup

### Goal & Deliverables
Establish the monorepo layout, FastAPI application skeleton, structured logging, error boundaries, and NeonDB PostgreSQL/`pgvector` schema with Alembic migrations and idempotent seeding.

- **Monorepo Layout:**
  - `backend/` (`pyproject.toml`, `uv.lock`, `alembic.ini`, `alembic/`, `app/`, `tests/`)
  - `frontend/`, `proxy/`, `scripts/`, `docker-compose.yml` (placeholders/base config as phases progress)
  - `.env.example`, `.gitignore`
  - Initialize Git and retire starter `src/pythonproject` files.
- **Backend Foundation (`backend/app/`):**
  - `core/config.py`: `pydantic-settings` config defining separate `DATABASE_URL` (pooled NeonDB runtime) and `DATABASE_URL_DIRECT` (non-pooled direct URL for Alembic DDL and `AsyncPostgresSaver.setup()`), enforcing `sslmode=require`.
  - `core/logging.py`: `structlog` JSON stdout logging with mandatory redaction processor for `Authorization` headers, cookies, passwords, JWTs, API keys, and NeonDB credentials.
  - `core/errors.py`: Global FastAPI exception handlers returning sanitized RFC 7807 JSON (`{"error": ..., "request_id": ...}`) with zero tracebacks, SQL queries, or internal paths.
  - `api/v1/health.py`: `GET /api/v1/health` verifying NeonDB connectivity within a `5s` timeout.
- **NeonDB Schema (`dev` & `prod` branches via Alembic):**
  - Enable `pgvector` extension.
  - `users`: `id`, `email` (unique), `hashed_password`, `role` (`user` | `admin`), `is_active`, timestamps.
  - `refresh_tokens`: `id`, `user_id` (FK), `token_hash` (unique), `expires_at`, `revoked_at`, `replaced_by_id`, `created_at`.
  - `audit_logs`: `id`, `timestamp`, `request_id`, `user_id` (nullable FK), `ip_hash`, `event_type`, `details` (redacted JSONB).
  - `documents`: `id`, `title`, `model_name`, `release_year`, `source_url`, `file_sha256` (unique), `page_count`, `status`, `created_by`, timestamps.
  - `document_chunks`: `id`, `document_id` (FK cascade), `model_name`, `release_year`, `page_number`, `section_title`, `chunk_index`, `chunk_type` (`narrative` | `table` | `callout` | `endnote`), `embedding_input` (`Model | Released | Section | Page\n...`), verbatim `content`, `embedding vector(768)` with HNSW (`vector_cosine_ops`) index, generated stored `fts tsvector` column with GIN index, B-tree indexes on `model_name`, `release_year`, `(document_id, page_number, chunk_index)`, and `chunk_type`.
  - `product_lca_metrics`: `id`, `document_id` (FK cascade), `model_name`, `release_year`, `storage_gb`, `total_co2e_kg`, lifecycle phase breakdowns (`production_pct/kg`, `transport_pct/kg`, `use_pct/kg`, `end_of_life_pct/kg`), recycled material percentages (aluminum, cobalt, lithium, rare_earth, gold, tin, plastics), `fiber_packaging_pct`, `source_page`, unique `(model_name, storage_gb)`.
  - `chat_sessions`: `thread_id` (PK), `user_id` (FK), `created_at`, `updated_at` (ownership binding for IDOR protection).
  - LangGraph `AsyncPostgresSaver` checkpoint tables initialized via setup step on `DATABASE_URL_DIRECT`.
- **Seed Script:** `python -m app.db.seed` creating `admin@local.dev` and `user@local.dev` idempotently (guarded so dev seeds cannot accidentally run in production).

### Integration Contracts
- Exposes typed async SQLAlchemy/`psycopg` connection pools and ORM/table models consumed by Phase 2 (auth, audit logging, ingestion) and Phase 3 (hybrid RAG, `product_lca_metrics`, LangGraph checkpointing).

### Security & Hardening Controls
- `.env` excluded in `.gitignore` (`chmod 600` on host), `sslmode=require` on all NeonDB URLs, secret/header/cookie redaction active in `structlog`, RFC 7807 error boundary active globally.

### Exit Criteria & Verification
- [ ] `cd backend && uv run alembic upgrade head` completes cleanly on NeonDB `dev`.
- [ ] `uv run python -m app.db.seed` runs twice idempotently without errors or duplicates.
- [ ] `GET /api/v1/health` returns `200 OK`.
- [ ] `uv run ruff check . && uv run ruff format --check . && uv run mypy app && uv run pytest` passes.

---

## Phase 2 — Auth, RBAC, Audit Logging & Admin PER PDF Ingestion Pipeline

### Goal & Deliverables
Implement stateless JWT + `HttpOnly` refresh-cookie auth, deterministic FastAPI RBAC, security audit logging, and the 3-stage Admin Apple PER PDF ingestion pipeline.

- **Auth & RBAC (`app/auth/`, `app/api/v1/auth.py`, `app/api/v1/admin.py`):**
  - Argon2id password hashing (`pwdlib` / `argon2-cffi`).
  - Short-lived JWT access tokens (`15 min`) + refresh tokens stored in `HttpOnly; Secure; SameSite=Lax` cookies (`COOKIE_SECURE` env flag for local HTTP dev).
  - Auth endpoints:
    - `POST /api/v1/auth/login`
    - `POST /api/v1/auth/register` (forces `role="user"`, gated by `ALLOW_PUBLIC_SIGNUP`)
    - `POST /api/v1/auth/refresh` (server-side rotation + reuse detection & family revocation in `refresh_tokens`)
    - `POST /api/v1/auth/logout` (revokes refresh token, clears cookie)
    - `GET /api/v1/auth/me`
  - FastAPI dependencies: `get_current_user` and `require_role("admin")`.
  - Admin endpoints (`require_role("admin")`):
    - PER PDF upload, document list, and document delete (cascades chunks & LCA rows)
    - User listing and role/active status patch (immediately revokes target user's active `refresh_tokens`)
    - Audit log & system/LangGraph metrics view
- **3-Stage Admin PER PDF Ingestion Pipeline (`app/ingestion/`):**
  1. **Security & Validation Gate:** Verify `%PDF-` magic bytes, `<= 15 MB` file size, `pikepdf`/`PyMuPDF` inspection rejecting encrypted PDFs, `/JavaScript`/`/JS`/`/Launch` actions, and `> 20` pages; deduplicate via `documents.file_sha256`.
  2. **Two-Track Precision Extraction:**
     - **Track A:** `PyMuPDF4LLM` (`page_chunks=True`, `write_images=False`) for deterministic page/endnote anchoring.
     - **Track B:** Single `gemini-3.8-flash` native-PDF Pydantic structured-output pass extracting normalized `product_lca_metrics` SQL rows and clean page-anchored Markdown sections, cross-checked against Track A.
  3. **Semantic & Atomic Chunking + Embeddings:**
     - Narrative sections: `300–500` token chunks with `10–15%` overlap.
     - Atomic `0`-overlap chunks (`chunk_type`): Markdown tables, multi-column material callout grids, and numbered endnotes (`1`–`8`).
     - Populate `embedding_input` (`Model | Released | Section | Page\n...`) and clean verbatim `content`.
     - Embed `embedding_input` via `gemini-embedding-001` (`output_dimensionality=768`, `task_type="RETRIEVAL_DOCUMENT"`), L2-normalize in Python before insert, and commit atomically to NeonDB.

### Integration Contracts
- Auth endpoints provide the exact cookie/token contract consumed by Phase 4's in-memory token client (`credentials: "include"`).
- Populates `document_chunks` (768-dim L2-normalized vectors + `fts`) and `product_lca_metrics` consumed by Phase 3's hybrid retriever and `build_chart_spec`.

### Security & Hardening Controls
- `slowapi` rate limiting (`5 req/min` on `/auth/*`), `ALLOW_PUBLIC_SIGNUP` toggle, forced `role="user"` on registration.
- Malicious PDF gate blocks invalid magic bytes, oversized files, encrypted PDFs, and `/JavaScript`/`/Launch` actions.
- `audit_logs` records failed logins, rate-limit triggers, rejected PDFs, and Admin KB/user mutations.

### Exit Criteria & Verification
- [ ] Unit/integration tests verify JWT lifecycle, refresh token rotation & reuse revocation, RBAC `403` enforcement, and `ALLOW_PUBLIC_SIGNUP=false`.
- [ ] Ingestion tests verify malicious PDF rejections (bad magic bytes, `>15MB`, encrypted, `/JavaScript`, `>20` pages) and SHA-256 deduplication.
- [ ] End-to-end sample Apple PER PDF ingestion populates both `document_chunks` and `product_lca_metrics`.
- [ ] `uv run ruff check . && uv run ruff format --check . && uv run mypy app && uv run pytest` passes.

---

## Phase 3 — 7-Node LangGraph Agent, Hybrid RAG, MCP Tools, Chart Node & POST SSE

### Goal & Deliverables
Build the stateful 7-node LangGraph workflow, Hybrid RRF retrieval, SSRF-gated MCP/REST tool execution, deterministic Recharts spec builder, sliding-window/rolling-summary memory management, and POST SSE streaming API.

- **State & Checkpointing (`app/agent/state.py`, `app/agent/graph.py`):**
  - `AsyncPostgresSaver` bound to NeonDB; every read/write scoped to JWT `user_id` via `chat_sessions` (`WHERE thread_id = :id AND user_id = :current_user`).
  - **Persistent session state:** `messages`, `running_summary`, `active_entities`, lightweight per-turn `citations`/`chart_spec`.
  - **Ephemeral turn state (reset at turn start):** `retrieved_chunks`, `lca_rows`, `tool_outputs`, `rewrite_count`, `node_timings`.
- **7-Node Conditional `StateGraph`:**
  1. `classify_intent`: Pre-graph guardrail (`<= 2,000` chars, prompt-injection check + `audit_logs`), injects canonical `model_name` list from DB, rewrites follow-ups using `running_summary` + last 4 messages, classifies intent (`single_model_rag`, `cross_model_chart`, `external_tool`, `hybrid`, `out_of_scope`) + typed metadata filters.
  2. `retrieve_context`:
     - **Hybrid RRF SQL CTE:** Optional `model_name`/`release_year` pre-filter, parallel top-20 `pgvector` `<=>` (with L2-normalized `RETRIEVAL_QUERY` embedding) + top-20 `tsvector` FTS, RRF merge (`1 / (60 + rank_vector) + 1 / (60 + rank_fts)`), and same-page neighbor chunk expansion (`chunk_index ± 1`) for the top 6–8 hits.
     - **Structured LCA Query:** Parameterized `product_lca_metrics` query using typed Pydantic filters (zero LLM-generated SQL).
  3. `grade_relevance`: Evaluates chunk/metric relevance and storage-tier completeness; routes to query rewrite (max `1–2` loops, `recursion_limit` `8–10`), storage-tier disambiguation, `execute_tools`, `build_chart_spec`, or `generate_response`.
  4. `execute_tools` (`ToolNode`): Connects via `langchain[mcp]` / `MCPAdapter` to pinned, image-preinstalled `mcp-server-fetch` and approved public carbon-intensity REST APIs.
     - Wrapped in a strict **SSRF Policy Gate**: HTTPS-only allowlist (`apple.com/environment/*` + approved carbon APIs), post-DNS resolution check blocking RFC1918/loopback/link-local IPs, blind HTTP redirects disabled, `10s` timeout, untrusted-data delimiters, `audit_logs` entry on policy denial, graceful degradation to RAG-only if unreachable.
  5. `build_chart_spec`: Conditional node transforming `product_lca_metrics` rows into a Pydantic-validated Recharts JSON spec (`chart_type`, `title`, `unit`, `labels`, `datasets`).
  6. `generate_response`: Sliding window (last 6 messages verbatim + `running_summary`) enforcing strict token caps (History `<= 2,500`, RAG `<= 3,500`, Tools `<= 1,500`, Output `<= 2,000`), streaming `gemini-3.8-flash` with automatic OpenRouter fallback on 429/5xx (`30s` timeout) and grounded `[1]`, `[2]` inline citation markers.
  7. `validate_and_finalize`: Aligns inline `[n]` markers to retrieved source metadata (stripping invalid markers), updates `running_summary` (~200–300 tokens once >8–10 messages / ~2,500 tokens) and `active_entities`, computes token breakdown for `context_usage`.
- **Chat & SSE API (`app/api/v1/chat.py`):**
  - `POST /api/v1/chat/stream` (`15 req/min`, per-user concurrent SSE cap, `text/event-stream`, `X-Accel-Buffering: no`, `Cache-Control: no-cache`) using `graph.astream(..., stream_mode=["updates", "custom", "messages"])` to emit: `node_started`, `node_completed`, `state_diff`, `token`, `tool_called`, `tool_result`, `citations`, `chart_spec`, `context_usage`, `done`, and mid-stream `error`.
  - `GET /api/v1/chat/session`, `POST /api/v1/chat/session/reset`.

### Integration Contracts
- Emits the typed SSE event stream and `chart_spec` / `citations` / `context_usage` JSON payloads consumed by Phase 4's React frontend and validated by Zod.

### Security & Hardening Controls
- Input cap (`2,000` chars), strict system/untrusted delimiters, SSRF policy gate, IDOR `user_id` thread scoping, `recursion_limit` (`8–10`), `max_output_tokens`, explicit timeouts (`10s` tools, `30s` LLM, `5s` DB), and mid-stream SSE `event: error` resilience.

### Exit Criteria & Verification
- [ ] Tests verify Hybrid RRF SQL + `chunk_index ± 1` neighbor expansion, storage-tier disambiguation, and `recursion_limit` / max-rewrite termination.
- [ ] Tests verify SSRF blocks (`127.0.0.1`, `169.254.169.254`, `192.168.1.1`, disallowed domains, redirect bypass) and `audit_logs` recording.
- [ ] Tests verify OpenRouter 429/5xx fallback, citation index alignment, cross-user IDOR rejection, and full POST SSE event sequence.
- [ ] `uv run ruff check . && uv run ruff format --check . && uv run mypy app && uv run pytest` passes.

---

## Phase 4 — React + TypeScript SPA, Live Graph Visualizer, Citations, Charts & Admin UI

### Goal & Deliverables
Build the React + TypeScript SPA delivering real-time LangGraph visualization, grounded chat with inline citations, interactive Recharts rendering, live context fill monitoring, and the Admin console.

- **Core Infrastructure (`frontend/src/`):**
  - Vite + React + TypeScript scaffold, Zod schemas mirroring backend SSE events and `chart_spec`.
  - Auth client keeping JWT access tokens **only in memory** and sending `credentials: "include"` for `HttpOnly` refresh cookies with automatic silent refresh on `401`.
  - `fetch` + `ReadableStream` POST SSE consumer with `AbortController` and clean mid-stream `event: error` UI recovery.
- **UI Modules:**
  - **Auth & RBAC Routes:** Login / Register views (honoring `ALLOW_PUBLIC_SIGNUP`), role-gated navigation (`User` chat workspace vs `Admin` console).
  - **Chat Workspace & Grounded Citations:** Single active session + "New Session" reset button; `react-markdown` **without** `rehype-raw` permitting `https://` links only; clickable `[1]`, `[2]` inline citation badges linked to an expandable per-message Sources drawer (report title, iPhone model, page number, section, quoted snippet, PDF link).
  - **Interactive Charts & Context Meter:** Zod-validated Recharts renderer (grouped/stacked bar and line charts with unit labels and tooltips); Live Context Fill Indicator (progress bar + tooltip breakdown across History, RAG chunks, External tools, and Output budgets).
  - **Live LangGraph Visualizer:** React Flow (`@xyflow/react`) 7-node DAG animating active nodes in real time, showing node latency badges, rewrite-loop indicators, tool call markers, and a clickable `state_diff` inspector.
  - **Admin Console:** PER PDF drag-and-drop uploader (client-side `%PDF-` / 15 MB pre-check + ingestion status), Documents & `product_lca_metrics` browser/delete, Audit logs & LangGraph metrics view, User role/status manager.

### Integration Contracts
- Consumes Phase 2 auth/admin REST APIs and Phase 3 `POST /api/v1/chat/stream` SSE events end-to-end.

### Security & Hardening Controls
- Zero `localStorage`/`sessionStorage` token storage, no `rehype-raw`, `https://`-only Markdown link sanitizer, Zod `chart_spec` validation before Recharts rendering.

### Exit Criteria & Verification
- [ ] Frontend tests verify SSE parser, Zod rejection of malformed/XSS `chart_spec` payloads, safe Markdown link sanitization, and citation badge ↔ drawer interaction.
- [ ] `cd frontend && npm run lint && npm run typecheck && npm test && npm run build` passes.
- [ ] Local end-to-end integration test against FastAPI confirms login, PDF upload, live React Flow transitions, streaming citations, Recharts rendering, and context meter updates.

---

## Phase 5 — Container Hardening, CI/CD (`linux/arm64`) & Raspberry Pi On-Demand Deployment

### Goal & Deliverables
Package the full stack into hardened `linux/arm64` containers under a `< 600 MB` RAM budget, automate CI/CD via GitHub Actions to `ghcr.io`, and provide one-command on-demand Raspberry Pi startup/teardown with Cloudflare Quick Tunnels.

- **Containerization & Edge Proxy:**
  - Multi-stage `backend/Dockerfile` (`linux/arm64`, non-root user, pre-installed pinned `mcp-server-fetch` binary/package so zero runtime `uvx`/`npx` downloads occur under `read_only: true`).
  - Multi-stage `frontend/Dockerfile` / `proxy/` (non-root Nginx or Caddy serving static React bundle, proxying `/api/*` with SSE buffering disabled—`proxy_buffering off` / `flush_interval -1`—and setting `CSP`, `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`).
  - `docker-compose.yml` (`dev` & `prod` profiles): `read_only: true`, `tmpfs: [/tmp]`, `cap_drop: [ALL]`, `no-new-privileges: true`, explicit `mem_limit`/`cpus` (`< 400–600 MB` total), isolated Docker bridge network, `json-file` log rotation (`max-size: 10m`, `max-file: 3`), and `cloudflared` Quick Tunnel (`cloudflared tunnel --url http://proxy:80`).
- **CI/CD (`.github/workflows/ci-cd.yml`):**
  - PR & push checks: backend (`ruff`, `mypy`, `pytest`) + frontend (`lint`, `typecheck`, `test`, `build`).
  - `main` branch: QEMU + Docker Buildx `linux/arm64` build and push to `ghcr.io`.
- **On-Demand Lifecycle (`scripts/portfolio-app.sh` & `Makefile`):**
  - `up`: `docker compose --profile prod pull && docker compose --profile prod up -d --remove-orphans`, extracts and prints the live `https://*.trycloudflare.com` URL, and runs `/api/v1/health`.
  - `down`: `docker compose --profile prod down --remove-orphans` (zero idle Pi RAM/CPU, zero public exposure).
  - Demo readiness checklist: `.env` `chmod 600`, NeonDB `prod` migrations applied, Gemini/OpenRouter daily/monthly spend caps set, `ALLOW_PUBLIC_SIGNUP=false`.

### Integration Contracts
- Connects edge proxy → FastAPI SSE → NeonDB (`prod` branch) → external cloud APIs cleanly under `read_only: true` and `cloudflared` HTTPS termination.

### Security & Hardening Controls
- Non-root containers, `read_only: true`, `cap_drop: [ALL]`, `no-new-privileges: true`, isolated bridge network, strict proxy security headers, `.env` `chmod 600`, zero persistent Pi disk state.

### Exit Criteria & Verification
- [ ] `docker compose config --quiet` passes.
- [ ] `docker buildx build --platform linux/arm64 -f backend/Dockerfile backend` (and frontend/proxy builds) succeed.
- [ ] Full containerized smoke test (`up` → auth → admin PDF ingestion → chat SSE with live React Flow + citations + Recharts → `down`) passes within `< 600 MB` total RAM.

---

## Cross-Phase Integration Risks & Mitigations

| Risk | Impact | Mitigation |
| :--- | :--- | :--- |
| **NeonDB pooled vs. direct URL** | PgBouncer transaction pooling breaks Alembic locks and `AsyncPostgresSaver.setup()` DDL. | Configure separate `DATABASE_URL` (pooled runtime) and `DATABASE_URL_DIRECT` (migrations/checkpointer setup) starting in Phase 1. |
| **768-dim Gemini embedding cosine accuracy** | Truncating `gemini-embedding-001` to 768 dims requires unit-length vectors for exact `<=>` cosine distance. | Centralize Python L2 normalization in one shared embedding helper used by both Phase 2 ingestion and Phase 3 retrieval. |
| **`mcp-server-fetch` under `read_only: true`** | Spawning `uvx`/`npx` at runtime fails on a read-only container filesystem. | Pin and pre-install `mcp-server-fetch` during Phase 5's `backend/Dockerfile` build and invoke the pre-installed binary directly. |
| **SSE buffering in proxy / tunnel** | Default proxy buffering stalls token and React Flow node events. | Set `X-Accel-Buffering: no` and `Cache-Control: no-cache` in FastAPI (Phase 3) and disable proxy response buffering in Nginx/Caddy (Phase 5). |
| **Local Node `v18.19.1`** | Modern Vite / React Flow / ESLint packages target Node `>= 20`. | Upgrade local Node to 20 LTS before Phase 4 or run frontend tooling inside a `node:20-alpine` container. |
