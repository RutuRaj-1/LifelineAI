# Firebase / Firestore Native Setup

LifeLine AI uses Firebase Admin SDK for Python and Cloud Firestore as its sole operational database. PostgreSQL, SQLite, SQLAlchemy, and Alembic are completely retired from normal runtime dependencies.

## Strict Environment Separation (3 Isolated Targets)

1. **Automated Testing (Emulator):** Uses `FIREBASE_MODE=emulator`, `FIRESTORE_EMULATOR_HOST=127.0.0.1:8081`, and `FIREBASE_PROJECT_ID=demo-lifeline-ai` (`APP_ENV=test` rejects live credentials).
2. **Manual Demonstration:** Uses `FIREBASE_MODE=emulator` with optional `--import=./demo_firestore_data --export-on-exit=./demo_firestore_data` persistence (or a dedicated non-production project).
3. **Live Cloud Application:** Uses `FIREBASE_MODE=live` and `FIREBASE_PROJECT_ID=lifeline-ai-cdabc`. Active `FIRESTORE_EMULATOR_HOST` causes a startup validation error—refusing silent emulator fallback.

## Emulator Startup

```powershell
firebase emulators:start --only firestore --project demo-lifeline-ai
```

The repository emulator configuration uses `127.0.0.1:8081`. Configure `.env`:

```dotenv
DATABASE_PROVIDER=firestore
FIREBASE_MODE=emulator
FIREBASE_PROJECT_ID=demo-lifeline-ai
FIRESTORE_EMULATOR_HOST=127.0.0.1:8081
FIREBASE_CREDENTIALS_PATH=
LLM_PROVIDER=ollama
OLLAMA_MODEL=gemma3:1b
EMBEDDING_PROVIDER=ollama
OLLAMA_EMBEDDING_MODEL=nomic-embed-text:latest
```

## Live Firestore (`lifeline-ai-cdabc`)

Prefer storing service account credentials **outside** the Git repository (e.g., `C:\secure\lifeline-admin.json`):

```dotenv
DATABASE_PROVIDER=firestore
FIREBASE_MODE=live
FIREBASE_PROJECT_ID=lifeline-ai-cdabc
FIREBASE_CREDENTIALS_PATH=C:\secure\lifeline-admin.json
# Leave FIRESTORE_EMULATOR_HOST unset/empty
```

Alternatively, configure Application Default Credentials (`GOOGLE_APPLICATION_CREDENTIALS`).

## Rules & Indexes Deployment (Run Explicitly When Authorized)

```powershell
firebase deploy --only firestore:rules,firestore:indexes --project lifeline-ai-cdabc
```

Never commit service-account JSON, private keys, or `.env`.

## Native Process Startup

```powershell
uvicorn backend.app.main:app --host 127.0.0.1 --port 8000 --workers 1
cd frontend
npm run dev
```
