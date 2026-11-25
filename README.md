# EcoLensAI — Apple PER Sustainability & LCA Intelligence Copilot

EcoLensAI is a stateful AI sustainability copilot built on official **Apple Product Environmental Reports (PERs)** for iPhone generations. It pairs a 7-node **LangGraph** workflow, hybrid **NeonDB (`pgvector` HNSW + PostgreSQL FTS)** retrieval with Reciprocal Rank Fusion, deterministic LCA comparison charts (**Recharts**), and SSRF-gated external ecology/MCP tools with a pure-CSS **Apple Liquid Glass** React UI featuring a live **React Flow** node visualizer.

---

## Architecture Overview

- **Backend (`backend/`):** Python 3.12, async FastAPI, 7-node LangGraph `StateGraph` (`classify_intent` → `retrieve_context` → `grade_relevance` → `execute_tools` / `build_chart_spec` → `generate_response` → `validate_and_finalize`), POST SSE streaming, Argon2id + 15-min JWT + `HttpOnly` refresh cookie auth, and a 3-stage PER PDF ingestion pipeline (`PyMuPDF4LLM` + Gemini structured extraction + `gemini-embedding-001` 768-dim L2-normalized vectors).
- **Frontend (`frontend/`):** React 19, TypeScript, Vite 7, Tailwind CSS v4, `@xyflow/react`, Recharts, Zod, and `react-markdown` (no `rehype-raw`, `https://`-only links).
- **Database (`NeonDB`):** Serverless PostgreSQL (`sslmode=require`) with separate `dev` and `prod` branches, `document_chunks`, `product_lca_metrics`, `users`, `refresh_tokens`, `audit_logs`, `chat_sessions`, and LangGraph `AsyncPostgresSaver` checkpoints.
- **Raspberry Pi Edge Deployment (`linux/arm64`):** Stateless hardened containers (`read_only: true`, `cap_drop: [ALL]`, `no-new-privileges: true`, `< 600 MB` total RAM cap across `backend`, `proxy`, and `cloudflared` Quick Tunnel).

---

## Local Development Setup

### 1. Environment Configuration
```bash
cp .env.example .env
chmod 600 .env
```
Populate `.env` with your NeonDB (`DATABASE_URL`, `DATABASE_URL_DIRECT`), `JWT_SECRET_KEY`, `IP_HASH_SALT`, `GEMINI_API_KEY`, and `OPENROUTER_API_KEY`.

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
npm ci
npm run dev
```
Open `http://localhost:5173`.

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
