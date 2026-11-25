# EcoLensAI — Session Summary & Handoff

**Updated:** 2026-11-25  
**Current Phase:** Phases 1–4 complete & verified; **Phase 5 (Docker Hardening, CI/CD `linux/arm64`, Raspberry Pi Deployment)** is next.

---

## 1. Canonical Docs & Repo Layout

- `AGENTS.md` — Project rules & security guardrails (keep `< 120` lines; currently 55 lines).
- `doc/TECH_SPEC.md` — Canonical specification (note directory is `doc/`, not `docs/`). Section 8 (Eco-Equivalency Visualizer) is post-MVP unless requested.
- `doc/IMPLEMENTATION_PLAN.md` — 5-phase implementation roadmap.
- `doc/DESIGN_SYSTEM.md` — Single unified light Apple PER Pure CSS Liquid Glass design system (Tailwind v4, full-page `100vw × 100vh` 7-node live canvas + floating Liquid Glass chat panel).
- `doc/TROUBLESHOOTING.md` — Running log of runtime/integration errors, root causes, and fixes (Entries #1–#8).
- `doc/pdf-storege/` — Local Apple PER PDFs (exact directory spelling).

---

## 2. Roadmap Progress

| Phase | Scope | Status |
| :--- | :--- | :--- |
| **Phase 1** | Backend Core (`FastAPI`), NeonDB schema (7 tables + `pgvector` HNSW + FTS `tsvector` GIN) & Alembic | Complete |
| **Phase 2** | Auth (Argon2id + 15-min JWT + `HttpOnly` refresh cookies), RBAC, Audit Logs & 3-Stage PER PDF Ingestion (`iphone-17.pdf`, `iphone-air.pdf`, `iphone-duo.pdf` indexed in NeonDB `dev`) | Complete |
| **Phase 3** | 7-Node LangGraph `StateGraph`, Hybrid RRF + neighbor expansion, SSRF-gated MCP/Open Ecology APIs, Recharts `chart_spec` builder, Sliding-Window Memory & POST SSE | Complete |
| **Phase 4** | React + TypeScript SPA (`frontend/`), Pure CSS Liquid Glass UI, React Flow live 7-node visualizer, SafeMarkdown citations, SourcesDrawer, Recharts & AdminConsole | Complete |
| **Phase 5** | Container Hardening (`read_only: true`, `< 600 MB` RAM), `nginxinc/nginx-unprivileged:alpine` proxy, CI/CD (`linux/arm64` → `ghcr.io`), `cloudflared` tunnel & `scripts/portfolio-app.sh` | **Not Started (Next)** |

---

## 3. Environment & Approved Architecture Decisions

- **Backend Runtime:** Python `3.12.16` via `uv` in `backend/.venv` (`langgraph==1.2.24`, `langgraph-checkpoint-postgres==3.2.1`, `google-genai==3.6.1`).
- **Frontend Runtime:** Node `v22.22.3` via nvm (`/Users/ihor.vedmedenko/.nvm/versions/node/v22.22.3/bin`, recorded in `frontend/.nvmrc`), React 19, Vite 7, Tailwind CSS v4, `@xyflow/react`, Recharts, Zod.
- **Database:** NeonDB PostgreSQL (`sslmode=require`; `dev` and `prod` branches; checkpointer provisioned via `python -m app.agent.setup_checkpointer`).
- **Secrets:** Managed solely in gitignored `.env` (`chmod 600`); **never read, edit, or print `.env`**.
- **External MCP & Open Ecology APIs (Zero API Keys, SSRF-Gated in `backend/app/agent/ssrf.py` & `tools.py`):**
  - `mcp_fetch_apple_environment`: `mcp-server-fetch` via `langchain-mcp-adapters` (with direct `safe_https_get` fallback) on `https://(www.)apple.com/environment/*`
  - `eu_grid_renewables`: `https://api.energy-charts.info/signal?country=<cc>` (Fraunhofer Energy-Charts; replaced `api.carbonintensity.org.uk`, which is geo-blocked in the user's region)
  - `open_meteo_air_quality`: `https://air-quality-api.open-meteo.com/v1/air-quality` (EAQI, PM2.5, PM10, CO2 ppm)
  - `open_meteo_solar`: `https://api.open-meteo.com/v1/forecast` (shortwave & direct irradiance)
- **Design System (`doc/DESIGN_SYSTEM.md`):** Single unified light theme (no dark mode / no theme switcher), no glass-on-glass on readable text cards, `react-markdown` without `rehype-raw`, `https://`-only links.
- **Phase 5 Proxy Choice:** `nginxinc/nginx-unprivileged:alpine` (not Caddy).

---

## 4. Work & Fixes Completed in This Session

*(Note: Changes since commit `b63c5cd UI init` are currently in the working tree across 22 modified files — commit them before starting Phase 5.)*

### Backend (`backend/`)
- **LLM Cascade & Free-Tier RPM Resilience (`app/agent/llm.py`, `app/ingestion/extractor.py`):**
  - Default `GEMINI_MODEL=gemini-3.6-flash`, fallback cascade `["gemini-3.5-flash", "gemini-3.5-flash-lite"]`, then OpenRouter fallback.
  - Set `ThinkingConfig(thinking_budget=0)` for Gemini 3.x Flash models so thinking tokens do not truncate JSON (`FinishReason.MAX_TOKENS`), **while omitting `thinking_config` on `*-lite` models** (`supports_thinking_budget_zero`) and retrying once without `thinking_config` on HTTP `400 INVALID_ARGUMENT`.
  - Added `prefer_fast=True` routing for `classify_intent`, `grade_relevance`, and summary compression (tries `gemini-3.5-flash-lite` first, reserving `gemini-3.6-flash` for `generate_response`).
  - Added process-wide cooldown timers (`60s` on HTTP `429`, `15s` on HTTP `503`) to avoid re-hitting throttled/overloaded models.
  - Fixed mid-stream `ServerError: 503 UNAVAILABLE` during continuation hops (`stream_text` passes `<already_streamed>` context to fallback models or recovers cleanly with partial output).
  - Hardened `_SummaryOutput` with `@model_validator(mode="before")` to normalize OpenRouter fallback keys (`running_summary`, `text`, `content`).
  - Remember: **never use Pydantic `gt`/`lt` on models passed to Gemini `response_schema`** — use `ge`/`le` only.
- **LangGraph Step Budget & Memory (`app/agent/graph.py`, `app/agent/memory.py`, `app/core/config.py`, `.env.example`):**
  - Fixed `GraphRecursionError: Recursion limit of 10 reached` by adding `_can_execute_another_rewrite` (accounting for remaining supersteps strictly `< langgraph_recursion_limit` and required tail nodes), passing prior `rewritten_query`/`metadata_filters` on rewrite passes, guarding `_route_after_tools`, and changing default `MAX_QUERY_REWRITES` from `2` to `1` (`LANGGRAPH_RECURSION_LIMIT=10`).
  - Updated `should_compress_summary` to compress on crossing `> 8` messages and then periodically every `4` messages (every 2 turns).
  - Prevented duplicate ASCII/text charts in `generate_response` whenever `state["chart_spec"]` is already attached.
- **Grouped Citations (`app/agent/citations.py`):**
  - Updated `align_and_filter_citations` to parse comma-separated grouped markers like `[1, 8, 10]`, filter invalid indices, normalize to `[1][8][10]`, and include all valid entries in `citations`.
- **Single-Session Cleanup (`app/auth/service.py`, `app/api/v1/auth.py`, `app/api/v1/chat.py`, `app/agent/checkpointer.py`):**
  - Added `deactivate_user_chat_sessions` and `purge_checkpointer_threads` (`checkpointer.adelete_thread`).
  - `POST /api/v1/auth/logout`, `POST /api/v1/auth/login`, and `POST /api/v1/chat/session/reset` deactivate active `chat_sessions` rows and purge their LangGraph checkpoints.

### Frontend (`frontend/`)
- **Live React Flow Graph Fixes (`src/components/LiveGraphCanvas.tsx`, `src/components/graphTypes.ts`, `src/App.tsx`):**
  - Tracked `lastCompletedNodeId`, `activeEdge`, and `traversedEdges` so only the actual active/traversed path lights up instead of all incoming branches.
  - Added custom right-side `RewriteLoopEdge` (`rewrite-out` → `rewrite-in`) routing outside card boundaries, horizontal `execute_tools` → `build_chart_spec` edge (`to-chart` → `from-tools`), wider `256px` cards (`min-w-0 flex-1` text) so spinner/checkmark icons never clip, larger vertical/horizontal node spacing, `"<1 ms"` sub-millisecond latency formatting, and hid the unused `Toggle Interactivity` padlock (`showInteractive={false}`).
- **Navigation, Citations & Tab Session Lifecycle (`src/components/TopNavPill.tsx`, `src/components/SafeMarkdown.tsx`, `src/index.css`, `src/api/client.ts`, `src/context/AuthContext.tsx`, `src/App.tsx`):**
  - Fixed right-edge `TopNavPill` clipping via `inset-x-4`, `shrink-0 whitespace-nowrap` buttons, and `xl:inline` truncated email.
  - Updated `SafeMarkdown` to highlight comma-separated grouped citations (`[1, 8, 10].`) as individual `.citation-pill` buttons kept inline with trailing punctuation (`whitespace-nowrap`).
  - Kept short-lived JWT strictly in memory (`HttpOnly` refresh cookie for rotation) and added a non-secret `sessionStorage` tab flag (`ecolens_tab_session="1"`) so page reload preserves the active tab conversation, while closing the tab and opening a new tab (or signing out) resets the session and purges prior history.

---

## 5. Verification Status (Latest Runs)

- **Backend (`cd backend`):**
  - `uv run ruff check . && uv run ruff format --check .` → **passed** (`69` files formatted)
  - `uv run mypy app` → **passed** (`49` source files, 0 issues)
  - `uv run pytest -v` → **86 passed** (`test_agent_graph_and_sse.py` uses `InMemoryAsyncSession` / `_FakeLLM` / `MemorySaver`; LLM cascade tests mock `google.genai.Client`)
- **Frontend (`cd frontend`, Node `v22.22.3`):**
  - `npm run lint` → **passed** (0 errors, 0 warnings)
  - `npm run typecheck` → **passed** (`tsc --noEmit`)
  - `npm test` → **passed** (`4` test files, `10` tests passed in Vitest)
  - `npm run build` → **passed** (`tsc -b && vite build` produced `dist/`)

---

## 6. Next Steps for the New Session

1. *(Recommended first step)* Review `git diff` / commit the working-tree fixes from Phase 3–4 before starting Phase 5.
2. **Implement Phase 5 — Container Hardening, CI/CD & Raspberry Pi Deployment:**
   - `backend/Dockerfile` (`linux/arm64`, non-root user, pre-installed pinned `mcp-server-fetch`, `read_only: true` compatible).
   - `frontend/Dockerfile` & `proxy/nginx.conf` (`nginxinc/nginx-unprivileged:alpine`, static SPA + `/api/*` proxy with `proxy_buffering off` for SSE, strict `CSP`, `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`).
   - `docker-compose.yml` (`dev` & `prod` profiles, `read_only: true`, `tmpfs: [/tmp]`, `cap_drop: [ALL]`, `no-new-privileges: true`, `< 600 MB` RAM `mem_limit`/`cpus`, isolated bridge network, `json-file` log rotation `10m`/`3`, `cloudflared` Quick Tunnel).
   - `.github/workflows/ci-cd.yml` (backend + frontend checks, Docker Buildx `linux/arm64` → `ghcr.io`).
   - `scripts/portfolio-app.sh` (`up`/`down` printing `*.trycloudflare.com` URL) & `Makefile`.
   - Verify with `docker compose config --quiet`, `docker buildx build --platform linux/arm64`, and smoke test (`curl -fsS http://localhost:8000/api/v1/health`).
