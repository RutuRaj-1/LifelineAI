# LifeLine AI — Native Deployment & Operations Guide

> **Runtime Architecture:** Zero-Docker native deployment using Python (FastAPI + Uvicorn + SQLAlchemy + Alembic) and Node.js (React 18 + Vite production build).

---

## 1. Environment Configuration (`.env`)

Copy `.env.example` to `.env` and configure per environment:

| Variable | Development Default | Production Requirement |
|---|---|---|
| `APP_ENV` | `development` | Set to `production` |
| `JWT_SECRET` | Dev test string | **Mandatory >= 32 random chars**; startup blocks `.env.example` / placeholder secrets in `production` |
| `DATABASE_URL` | `sqlite:///./backend/lifeline.db` | Set to `postgresql+psycopg://lifeline_app:PASSWORD@127.0.0.1:5432/lifeline_db` |
| `POSTGRES_TEST_URL` | unset | Isolated `lifeline_test_db` URL for PostgreSQL concurrency tests only |
| `LLM_PROVIDER` | `ollama` | `ollama`, `openai`, or `deterministic` |
| `OLLAMA_BASE_URL` | `http://127.0.0.1:11434` | Local loopback only |
| `OLLAMA_MODEL` | `qwen2.5:1.5b` | Any Ollama chat model installed locally |
| `EMBEDDING_PROVIDER` | `hashing` | `hashing`, `ollama`, or `openai` |
| `CORS_ORIGINS` | `http://localhost:5173,http://127.0.0.1:5173` | Explicit trusted UI origin(s) only |
| `UPLOAD_DIR` | `./backend/uploads` | Dedicated persistent directory outside web root |
| `STORAGE_BACKEND` | `local` | Keep `local` unless Firebase Admin SDK credentials + signed URL workflow are provisioned |
| `REDIS_URL` | Optional (`redis://localhost:6379/0`) | Optional; automatically falls back to in-process cache if unreachable |
| `OPENAI_API_KEY` | Optional | Optional; enables `CONFIGURED_LLM` mode; omits safely to `DETERMINISTIC_FALLBACK` |
| `GEOAPIFY_API_KEY` | Optional (configured in local `.env`) | Preferred road routing & geocoding provider (`GEOAPIFY_ROUTING` / `GEOAPIFY_GEOCODING`) |
| `GOOGLE_MAPS_API_KEY` | Optional | Fallback routing provider if `GEOAPIFY_API_KEY` is unset; else haversine `STRAIGHT_LINE_DISTANCE` |

---

## 2. Database Schema & Clean-Start Bootstrapping

```powershell
# 1. Install backend dependencies
pip install -r backend/requirements.txt

# 2. Apply full Alembic migration chain (001 through 014)
alembic upgrade head

# 3. Explicitly create Platform Administrator (no hardcoded/auto-seeded admins)
python -m backend.app.cli create-admin --email ops-admin@yourdomain.org --full-name "Operations Admin"
```

> **Production Schema Rule:** When `APP_ENV=production`, startup skips `Base.metadata.create_all()` cleanly and expects `alembic upgrade head` to have applied all 14 migrations (`64` tables including `alembic_version`).

---

## 3. Native Process Startup

### Backend Service (FastAPI + Uvicorn)
- **SQLite Mode (Development / Local Single-Node Prototype):** Run **1 Uvicorn worker only** (`--workers 1`) because SQLite serializes writes and in-process WebSocket `Hub` (`events.py`) and in-memory reminder worker (`main.py` lifespan) assume single-process affinity:
  ```powershell
  uvicorn backend.app.main:app --host 127.0.0.1 --port 8000 --workers 1
  ```
- **Startup Recovery:** On non-test startup, `runner.recover_interrupted_tasks()` re-queues/resolves interrupted `AiIntelligenceTask` records without creating duplicates, and `reminder_worker_loop()` catches up due reminder occurrences idempotently every 30s.

### Frontend Production Build & Reverse Proxy
```powershell
cd frontend
npm ci
npx tsc -b && npm run build
```
Serve `frontend/dist/` via Nginx/Caddy (or Vite preview during evaluation) and proxy `/api/*` + `/ws` to `http://127.0.0.1:8000` (WebSocket upgrade enabled). Ensure reverse proxy upload size limits are >= 16 MB (`upload_security.py` caps file uploads at 15 MB).

---

## 4. Health & Readiness Verification

Both `/health` and `/api/health` execute live SQLite/PostgreSQL connectivity checks and local `upload_dir` writability checks, reporting honest runtime capability telemetry without leaking configuration secrets:

```json
{
  "status": "ok",
  "database": "connected",
  "storage": "ready",
  "capabilities": {
    "ai_provider": "deterministic_fallback",
    "maps": "haversine_only",
    "storage_backend": "local",
    "sms_push": "mocked_in_app_only"
  }
}
```

---

## 5. Backup & Recovery Exercise

- **SQLite (verified in `test_prompt11_release_acceptance.py`):** Use Python's `sqlite3.Connection.backup()` online snapshot API (safe while WAL mode is active) paired with `PRAGMA integrity_check` and archive `UPLOAD_DIR` simultaneously so `local://` file references stay consistent.
- **PostgreSQL (Target Production):** Pair `pg_dump --format=custom` + `pg_restore` alongside `UPLOAD_DIR` snapshot archival. Always verify row counts and Alembic revision (`alembic current`) after restoration.

---

## 6. Native PostgreSQL + Ollama Runbook

PostgreSQL 17 must be running as a native Windows service. Create the operational and isolated test databases only after providing the existing PostgreSQL administrator credential:

```powershell
"C:\Program Files\PostgreSQL\17\bin\psql.exe" -h 127.0.0.1 -p 5432 -U postgres -d postgres
CREATE ROLE lifeline_app LOGIN PASSWORD 'REPLACE_WITH_A_STRONG_PASSWORD';
CREATE DATABASE lifeline_db OWNER lifeline_app;
CREATE DATABASE lifeline_test_db OWNER lifeline_app;
\q
```

Use the Psycopg 3 SQLAlchemy URL in `.env`:

```powershell
DATABASE_URL=postgresql+psycopg://lifeline_app:REPLACE_PASSWORD@127.0.0.1:5432/lifeline_db
POSTGRES_TEST_URL=postgresql+psycopg://lifeline_app:REPLACE_PASSWORD@127.0.0.1:5432/lifeline_test_db
JWT_SECRET=REPLACE_WITH_A_RANDOM_32_BYTE_SECRET
LLM_PROVIDER=ollama
OLLAMA_BASE_URL=http://127.0.0.1:11434
OLLAMA_MODEL=qwen2.5:1.5b
EMBEDDING_PROVIDER=hashing
```

Apply migrations and run only isolated PostgreSQL tests:

```powershell
alembic upgrade head
python -m pytest backend/tests/test_prompt11_postgresql_concurrency.py -v
```

Install/start Ollama, then pull the selected chat model:

```powershell
ollama serve
ollama pull qwen2.5:1.5b
Invoke-RestMethod -Uri http://127.0.0.1:11434/api/tags
```

Start the application with one worker:

```powershell
uvicorn backend.app.main:app --host 127.0.0.1 --port 8000 --workers 1
cd frontend
npm ci
npm run build
npm run dev
```

`OLLAMA_MODEL` may be switched to `qwen2.5:3b` or another installed model. The configured model is reported in non-sensitive health telemetry. A missing/unreachable Ollama server does not block startup or emergency coordination; generation remains deterministic or unavailable as applicable.
