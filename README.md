# EcoLensAI — Apple PER Sustainability & LCA Intelligence Copilot

EcoLensAI is a stateful AI sustainability copilot built on official **Apple Product Environmental Reports (PERs)** for iPhone generations. It pairs a 7-node **LangGraph** workflow, hybrid **NeonDB (`pgvector` HNSW + PostgreSQL FTS)** retrieval with Reciprocal Rank Fusion, deterministic LCA comparison charts (**Recharts**), and SSRF-gated external ecology/MCP tools with a pure-CSS **Apple Liquid Glass** React UI featuring a live **React Flow** node visualizer.

---

## Architecture Overview

- **Backend (`backend/`):** Python 3.12, async FastAPI, 7-node LangGraph `StateGraph` (`classify_intent` → `retrieve_context` → `grade_relevance` → `execute_tools` / `build_chart_spec` → `generate_response` → `validate_and_finalize`), POST SSE streaming, Argon2id + 15-min JWT + `HttpOnly` refresh cookie auth, and a 3-stage PER PDF ingestion pipeline (`PyMuPDF4LLM` + Gemini structured extraction + `gemini-embedding-001` 768-dim L2-normalized vectors).
- **External Tools & Caching:** Post-DNS SSRF-gated **MCP** (`mcp-server-fetch` for `apple.com/environment/*`, 30-min bounded in-memory TTL cache) and direct **Ecology REST APIs** (Fraunhofer ISE **Energy-Charts API v2** `/v2/signal` across 38 European countries with current interval, daily average, and peak clean charging window, plus **Open-Meteo** Air Quality & Solar with a 10-min bounded in-memory TTL cache).
- **Frontend (`frontend/`):** React 19, TypeScript, Vite 7, Tailwind CSS v4, live **9-node** `@xyflow/react` workflow canvas (`Tools` → `MCP Fetch` / `Ecology APIs`), Recharts, Zod, and `react-markdown` (no `rehype-raw`, `https://`-only links).
- **Database (`NeonDB`):** Serverless PostgreSQL (`sslmode=require`) with separate `dev` and `prod` branches, `document_chunks`, `product_lca_metrics`, `users`, `refresh_tokens`, `audit_logs`, `chat_sessions`, and LangGraph `AsyncPostgresSaver` checkpoints.
- **Raspberry Pi Edge Deployment (`linux/arm64`):** Stateless hardened containers (`read_only: true`, `cap_drop: [ALL]`, `no-new-privileges: true`, `< 600 MB` total RAM cap across `backend`, `proxy`, and `cloudflared` Quick Tunnel).

---

## Local Development Setup

### 1. Environment Configuration
```bash
cp .env.example .env
chmod 600 .env
```
Populate `.env` with your NeonDB (`DATABASE_URL`, `DATABASE_URL_DIRECT`), `JWT_SECRET_KEY`, `IP_HASH_SALT`, `GEMINI_API_KEY`, and `OPENROUTER_API_KEY`. For local HTTP development (`http://localhost:5173` or `http://localhost:8080`), set `COOKIE_SECURE=false` so browser refresh cookies work without TLS.

### 2. Backend (`uv`, Python 3.12+)
```bash
cd backend
uv sync
uv run alembic upgrade head
uv run python -m app.agent.setup_checkpointer
uv run python -m app.db.seed
uv run uvicorn app.main:app --reload --port 8000
```

### 3. Frontend (Node `v22.22.3` via `frontend/.nvmrc`)
```bash
cd frontend
nvm use
npm ci
npm run dev
```
Open `http://localhost:5173` (Vite automatically proxies `/api` requests to `http://localhost:8000`).

### 4. Local Docker Dev Mode (Optional)
To test the Nginx proxy + FastAPI container stack locally:
```bash
./scripts/portfolio-app.sh dev-up   # or: make dev-up
./scripts/portfolio-app.sh dev-down # or: make dev-down
```
Open `http://localhost:8080`. If a local `uvicorn` process is already listening on port `8000`, either stop it first or override the backend host port:
```bash
BACKEND_HOST_PORT=18000 docker compose --profile dev up -d --build
```

### Default Dev Seed Accounts
When seeded with `python -m app.db.seed` (defaults from `.env.example`, unless overridden in `.env`):
- **Admin:** `admin@local.dev` / `AdminDevPassword123!`
- **User:** `user@local.dev` / `UserDevPassword123!`

---

## Ingesting & Embedding New PER PDFs

### Source Documents (Apple PER PDFs)
PDF binaries are not committed to Git (`doc/pdf-storage/` is gitignored). To inspect the indexed source reports or download them locally for ingestion, use Apple's official Product Environmental Reports:
- [iPhone 17 (Sept 2025)](https://www.apple.com/environment/pdf/products/iphone/iPhone_17_PER_Sept2025.pdf)
- [iPhone Air (Sept 2025)](https://www.apple.com/environment/pdf/products/iphone/iPhone_Air_PER_Sept2025.pdf)
- [iPhone 18 Pro & iPhone 18 Pro Max (Sept 2026)](https://www.apple.com/environment/pdf/products/iphone/iPhone_18_Pro_and_iPhone_18_Pro_Max_PER_Sept2026.pdf)
- [iPhone Duo (Sept 2026)](https://www.apple.com/environment/pdf/products/iphone/iPhone_Duo_PER_Sept2026.pdf)

### Option 1: Batch CLI (local PDF files)
Place Apple PER PDFs in `doc/pdf-storage/` and run:
```bash
cd backend
uv run python -m app.ingestion.cli
```
- `PDF_STORAGE_DIR` in `app/core/config.py` defaults to `doc/pdf-storage` (override via `.env` or environment variable if needed).
- Existing indexed PDFs are automatically skipped via SHA-256 deduplication (`documents.file_sha256`).
- Each new PDF passes the security gate (`%PDF-`, ≤15 MB, ≤20 pages, no encryption or `/JavaScript`/`/Launch` actions), two-track extraction (`PyMuPDF4LLM` + Gemini structured output), and `gemini-embedding-001` (`768`-dim L2-normalized) indexing into `document_chunks` and `product_lca_metrics`.

### Option 2: Admin UI Upload
1. Sign in as an **admin** user and open the **Admin** console.
2. Drag and drop the PDF into the uploader (`POST /api/v1/admin/documents`), optionally providing the official `https://...` `source_url`, `model_name`, or `release_year`.

> **Production Note:** Ingestion writes to whichever NeonDB branch `.env` points to—run the CLI or Admin upload against your NeonDB `prod` branch before starting a Raspberry Pi demo.

---

## Raspberry Pi On-Demand Deployment (`linux/arm64`)

The production stack stays off by default (`0` idle RAM/CPU and zero public internet exposure) and starts on demand with a temporary Cloudflare Quick Tunnel (`https://*.trycloudflare.com`).

### Demo Readiness Checklist
Before running `./scripts/portfolio-app.sh up` for a public demo:
1. **Protect `.env`:** `chmod 600 .env` (never commit `.env` to Git).
2. **Production Flags in `.env`:**
   - `APP_ENV=prod`
   - `COOKIE_SECURE=true` (HTTPS via `cloudflared`)
   - `ALLOW_PUBLIC_SIGNUP=false` (locks public registration)
   - `CORS_ORIGINS` set if cross-origin access is used (same-origin through `proxy` requires no extra origins)
   - Strong `JWT_SECRET_KEY` (≥ 32 random chars) and `IP_HASH_SALT`
   - `GHCR_OWNER=<your-github-username-lowercase>`
3. **NeonDB `prod` Branch Ready:** Run Alembic migrations, `python -m app.agent.setup_checkpointer`, and ingest PER PDFs against the `prod` branch.
4. **Provider Spend Caps:** Configure daily/monthly spend caps on both Google Gemini and OpenRouter API keys.

### Lifecycle Commands
```bash
# Start prod stack (pulls latest linux/arm64 images, verifies health, prints trycloudflare.com URL)
./scripts/portfolio-app.sh up   # or: make up

# Inspect status, active tunnel URL, and RAM usage
./scripts/portfolio-app.sh status

# Follow logs
./scripts/portfolio-app.sh logs

# Stop stack cleanly (zero idle RAM, closes tunnel)
./scripts/portfolio-app.sh down # or: make down
```

### Local Container Dev Stack
```bash
./scripts/portfolio-app.sh dev-up
./scripts/portfolio-app.sh dev-down
```

---

## Verification Commands

```bash
make verify-backend
make verify-frontend
make verify-docker
make build-arm64
```
