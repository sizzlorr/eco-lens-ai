# AGENTS.md — EcoLensAI (Apple PER Sustainability & LCA Copilot)

Canonical specification: `doc/TECH_SPEC.md` (note: directory is `doc/`, not `docs/`). Keep all implementation aligned with it. Section 8 (Eco-Equivalency Visualizer) is post-MVP unless requested.
- Record notable runtime, build, and integration errors (problem, root cause, fix) in `doc/TROUBLESHOOTING.md`.

## 1. Architecture & Monorepo Layout
- Layout: `backend/` (FastAPI + LangGraph), `frontend/` (React + TypeScript SPA), `proxy/` (Nginx/Caddy), `scripts/` (`portfolio-app.sh`), `docker-compose.yml`.
- Stateless Raspberry Pi (`linux/arm64`, <600 MB total RAM): zero local database state and zero local LLM/embedding inference. All persistence lives in NeonDB; all inference runs on cloud APIs.

## 2. Stack Rules

### Backend (`backend/`, Python 3.12+, `uv`)
- **API & Streaming:** Async FastAPI + POST SSE (`text/event-stream`, `X-Accel-Buffering: no`, `Cache-Control: no-cache`). Stream `graph.astream(..., stream_mode=["updates", "custom", "messages"])` emitting structured JSON events: `node_started`, `node_completed`, `state_diff`, `token`, `tool_called`, `tool_result`, `citations`, `chart_spec`, `context_usage`, `done`, `error`.
- **Agent Graph:** 7-node LangGraph `StateGraph` (`classify_intent` → `retrieve_context` → `grade_relevance` → `execute_tools` / `build_chart_spec` → `generate_response` → `validate_and_finalize`) with `AsyncPostgresSaver` checkpointing in NeonDB.
- **LLMs & Embeddings:** `gemini-2.5-flash` (generation, native PDF multimodal extraction, grading) with automatic OpenRouter fallback on 429/5xx. Embeddings via `gemini-embedding-001` (`output_dimensionality=768`), L2-normalized in Python before insert/search, asymmetric `task_type` (`RETRIEVAL_DOCUMENT` at ingestion, `RETRIEVAL_QUERY` at search).
- **NeonDB & Hybrid RAG:** Serverless PostgreSQL (`sslmode=require`, separate `dev`/`prod` branches, async `psycopg`/`asyncpg` pool tuned for cold-start; run Alembic migrations & `AsyncPostgresSaver.setup()` on the direct non-pooled URL).
  - `document_chunks`: dual text columns (`embedding_input` prepended with `Model | Released | Section | Page`, verbatim `content` for grounding/UI), `vector(768)` HNSW (`vector_cosine_ops`), generated `fts tsvector` GIN, B-tree on `model_name`/`release_year`.
  - Hybrid SQL search: metadata pre-filter + parallel top-20 `pgvector` `<=>` and top-20 FTS merged via RRF (`1/(60+rank_vector) + 1/(60+rank_fts)`) + same-page neighbor expansion (`chunk_index ± 1`) for top 6–8 hits.
  - `product_lca_metrics`: relational table for deterministic cross-model comparisons and Recharts specs.
- **Pre-Built Tools:** `langchain[mcp]` / `MCPAdapter` connecting to pinned, image-preinstalled `mcp-server-fetch` and public carbon-intensity REST APIs. Zero custom MCP servers; degrade to RAG-only if an external tool fails.
- **Auth & RBAC:** Argon2id (`pwdlib`/`argon2-cffi`), 15-min JWT access tokens, refresh tokens in `HttpOnly; Secure; SameSite=Lax` cookies with NeonDB rotation/revocation (`refresh_tokens`). Enforce `admin`/`user` RBAC solely in FastAPI dependencies (`get_current_user`, `require_role("admin")`). Idempotent dev seed: `python -m app.db.seed`.
- **Context & Memory:** Single active `thread_id` per session. Persist only messages, lightweight citations/chart_spec, `running_summary`, and `active_entities`; reset raw RAG chunks, LCA rows, and tool output each turn. Send last 6 messages verbatim; compress >8–10 messages into ~200–300 token `running_summary`. Per-turn caps: history ≤2,500, RAG ≤3,500, tools ≤1,500, output ≤2,000 tokens.
- **PDF Ingestion:** Two-track extraction (`PyMuPDF4LLM` `page_chunks=True, write_images=False` + single Gemini 2.5 Flash native-PDF Pydantic pass); 300–500 token narrative chunks (10–15% overlap); atomic 0-overlap chunks for Markdown tables, multi-column callout grids, and numbered endnotes (`1`–`8`).

### Frontend (`frontend/`, React + TypeScript + Vite)
- Design system (`doc/DESIGN_SYSTEM.md`): Pure CSS Apple Liquid Glass (Tailwind v4, no SVG/WebGL shaders, no glass-on-glass), full-page React Flow 7-node live canvas with floating Liquid Glass chat chrome.
- React Flow live 7-node visualizer, Recharts interactive charts, clickable `[n]` inline citations + expandable Sources drawer, Live Context Fill Indicator, POST SSE (`fetch` + `ReadableStream`).
- Never store tokens in `localStorage`/`sessionStorage`; keep access tokens in memory and send `credentials: "include"` for `HttpOnly` refresh cookies.

## 3. Security Guardrails (Non-Negotiable)
- **Prompt Injection & RBAC (LLM01/LLM08):** Never put secrets or auth rules in prompts; wrap untrusted user/tool content in delimiters; cap chat input at 2,000 chars; run pre-graph guardrail; enforce RBAC deterministically in FastAPI/SQL.
- **SSRF & MCP Policy Gate (LLM01/LLM03):** Strict HTTPS allowlist (`apple.com/environment/*` + approved carbon-intensity APIs only); block RFC1918/loopback/link-local IPs after DNS resolution; disable blind HTTP redirects; pin MCP versions.
- **Cost & DoS Controls (LLM06):** Rate limit `/chat` (15 req/min) and `/auth/*` (5 req/min); enforce LangGraph `recursion_limit` (8–10, max 1–2 query rewrites), `max_output_tokens`, per-user SSE caps, and explicit timeouts (10s tools, 30s LLM, 5s DB).
- **XSS & Output Safety (LLM10):** Render Markdown with `react-markdown` **without** `rehype-raw`; permit `https://` links only; validate `chart_spec` with Pydantic (backend) and Zod (frontend); set `CSP`, `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY` at proxy.
- **SQLi & IDOR (LLM02/LLM09):** Never execute LLM-generated SQL—use typed Pydantic filters + parameterized SQLAlchemy/`psycopg`. Scope all thread/checkpoint access to JWT `user_id`. Force `role="user"` on `/auth/register`; support `ALLOW_PUBLIC_SIGNUP=false`.
- **PDF Upload Gate:** Verify `%PDF-` magic bytes, ≤15 MB, ≤20 pages; reject encrypted PDFs and `/JavaScript`/`/Launch` actions (`pikepdf`/`PyMuPDF`); deduplicate via `documents.file_sha256`.
- **Containers, Secrets & Logging:** Non-root users, `read_only: true` (`/tmp` tmpfs), `cap_drop: [ALL]`, `no-new-privileges: true`, explicit `mem_limit`/`cpus`, isolated bridge network. Secrets only in `.env` (chmod 600, gitignored), never in checkpoints or logs. Emit `structlog` JSON to stdout (Docker rotation `10m`/`3`) with mandatory secret/header/cookie redaction; write security events to NeonDB `audit_logs`. Return sanitized RFC 7807 errors and mid-stream SSE `event: error` (zero tracebacks/SQL/path leaks).

## 4. Verification Commands
Run in the relevant directory before finishing any change:

### Backend (`cd backend`)
- Lint & format: `uv run ruff check . && uv run ruff format --check .`
- Typecheck: `uv run mypy app`
- Tests: `uv run pytest`
- Migrate & seed (dev): `uv run alembic upgrade head && uv run python -m app.db.seed`

### Frontend (`cd frontend`)
- Lint & typecheck: `npm run lint && npm run typecheck`
- Tests & build: `npm test && npm run build`

### Containers & Deployment (repo root)
- Compose syntax: `docker compose config --quiet`
- ARM64 build check: `docker buildx build --platform linux/arm64 -f backend/Dockerfile backend`
- Smoke test: `docker compose --profile dev up -d --build && curl -fsS http://localhost:8000/api/v1/health`
