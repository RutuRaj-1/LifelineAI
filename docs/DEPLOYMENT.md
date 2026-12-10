# LifeLine AI — Native Deployment & Operations Guide

> **Runtime Architecture:** Zero-Docker native deployment using Python (FastAPI + Uvicorn + Firebase Admin SDK / Cloud Firestore) and Node.js (React 18 + Vite production build). PostgreSQL, SQLite, SQLAlchemy, and Alembic are retired.

---

## 1. Environment Configuration (`.env`)

Copy `.env.example` to `.env` and configure per environment:

| Variable | Local Emulator Default | Live Cloud Requirement |
|---|---|---|
| `APP_ENV` | `development` | Set to `production` |
| `JWT_SECRET` | Dev test string | **Mandatory >= 32 random chars**; startup blocks `.env.example` / placeholder secrets in `production` |
| `DATABASE_PROVIDER` | `firestore` | `firestore` (sole operational database) |
| `FIREBASE_MODE` | `emulator` | `live` (`FIRESTORE_EMULATOR_HOST` must be unset/empty) |
| `FIREBASE_PROJECT_ID` | `demo-lifeline-ai` | `lifeline-ai-cdabc` |
| `FIRESTORE_EMULATOR_HOST` | `127.0.0.1:8081` | **Unset / empty** when `FIREBASE_MODE=live` |
| `FIREBASE_CREDENTIALS_PATH` | unset | Path to protected service account JSON outside repository (or `GOOGLE_APPLICATION_CREDENTIALS`) |
| `LLM_PROVIDER` | `ollama` | `ollama`, `openai`, or `deterministic` |
| `OLLAMA_BASE_URL` | `http://127.0.0.1:11434` | Local loopback only |
| `OLLAMA_MODEL` | `gemma3:1b` | Installed local Ollama chat model |
| `EMBEDDING_PROVIDER` | `ollama` | `ollama`, `hashing`, or `openai` |
| `OLLAMA_EMBEDDING_MODEL` | `nomic-embed-text:latest` | Installed Ollama 768-d embedding model |
| `CORS_ORIGINS` | `http://localhost:5173,http://127.0.0.1:5173` | Explicit trusted UI origin(s) only |
| `UPLOAD_DIR` | `./backend/uploads` | Dedicated persistent directory outside web root |
| `STORAGE_BACKEND` | `local` | Keep `local` unless Firebase Storage bucket + Admin credentials are provisioned |
| `REDIS_URL` | Optional (`redis://localhost:6379/0`) | Optional; falls back cleanly to in-process cache |
| `OPENAI_API_KEY` | Optional | Optional; never required when Ollama or fallback is active |
| `GEOAPIFY_API_KEY` | Optional | Preferred routing & geocoding provider |

---

## 2. Clean-Start Bootstrapping & Firestore Preparation

```powershell
# 1. Install backend dependencies
pip install -r backend/requirements.txt

# 2a. Local Demo / Dev Emulator
firebase emulators:start --only firestore --project demo-lifeline-ai --import=./demo_firestore_data --export-on-exit=./demo_firestore_data

# 2b. Or deploy rules & composite indexes when authorized for Live Firebase
# firebase deploy --only firestore:rules,firestore:indexes --project lifeline-ai-cdabc

# 3. Explicitly create Platform Administrator (zero auto-seeded defaults)
python -m backend.app.cli create-admin --email ops-admin@yourdomain.org --full-name "Operations Admin"
```

---

## 3. Native Process Startup

### Backend Service (FastAPI + Uvicorn)
Run **1 Uvicorn worker only** (`--workers 1`) because in-process WebSocket `Hub` (`events.py`), brute-force rate limit buckets (`auth.py`), and reminder worker (`main.py` lifespan) maintain process-local state:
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
Serve `frontend/dist/` via Nginx/Caddy (or `npm run preview` during evaluation) and proxy `/api/*` + `/ws` to `http://127.0.0.1:8000` (WebSocket upgrade enabled; upload size limit >= 16 MB).

---

## 4. Health & Readiness Verification

Both `/health` and `/api/health` execute live Firestore connectivity checks and `upload_dir` writability checks, surfacing non-sensitive diagnostics:

```json
{
  "status": "ok",
  "database": "connected",
  "database_provider": "firestore",
  "firebase_mode": "emulator",
  "firebase_project_id": "demo-lifeline-ai",
  "storage": "ready",
  "capabilities": {
    "ai_provider": "ollama",
    "embedding_provider": "ollama",
    "embedding_model": "nomic-embed-text:latest",
    "ollama": { "configured": true, "reachable": true, "model": "gemma3:1b", "model_available": true },
    "fallback": "deterministic",
    "maps": "haversine_fallback",
    "storage_backend": "local",
    "sms_push": "mocked_in_app_only"
  }
}
```

---

## 5. Backup & Recovery Exercise

- **Local Demonstration Mode:** Start the emulator with `--import=./demo_firestore_data --export-on-exit=./demo_firestore_data`, and archive `./backend/uploads` alongside the export folder so `local://` attachment references remain synchronized.
- **Live Cloud Firestore (`lifeline-ai-cdabc`):** Pair managed Cloud Firestore exports (`gcloud firestore export`) with backups of `UPLOAD_DIR` / Firebase Storage bucket (`lifeline-ai-cdabc.firebasestorage.app`).

---

## 6. Local Ollama Setup

```powershell
ollama list
# Verify gemma3:1b and nomic-embed-text:latest are installed
```
A missing/unreachable Ollama server never blocks startup or SOS emergency coordination; AI generation falls back deterministically (`DETERMINISTIC_FALLBACK`).
