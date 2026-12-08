# Firebase / Firestore Native Setup

LifeLine AI uses Firebase Admin SDK for Python and Firestore as its sole operational database. PostgreSQL, SQLite, SQLAlchemy, and Alembic are not normal runtime dependencies.

## Emulator

```powershell
firebase emulators:start --only firestore --project demo-lifeline-ai
```

The repository emulator configuration uses `127.0.0.1:8081`. Configure `.env`:

```text
DATABASE_PROVIDER=firestore
FIREBASE_MODE=emulator
FIREBASE_PROJECT_ID=demo-lifeline-ai
FIRESTORE_EMULATOR_HOST=127.0.0.1:8081
LLM_PROVIDER=ollama
OLLAMA_MODEL=gemma3:1b
```

## Live Firestore

```text
DATABASE_PROVIDER=firestore
FIREBASE_MODE=live
FIREBASE_PROJECT_ID=YOUR_PROJECT_ID
FIREBASE_CREDENTIALS_PATH=C:\secure\lifeline-service-account.json
```

Alternatively, configure Application Default Credentials. Live mode removes `FIRESTORE_EMULATOR_HOST` and never connects through emulator credentials.

Never commit service-account JSON, private keys, or `.env`.

## Startup

```powershell
uvicorn backend.app.main:app --host 127.0.0.1 --port 8000 --workers 1
cd frontend
npm run dev
```
