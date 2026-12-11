# Cloud Firestore setup

Production and local application development use `lifeline-ai-cdabc` and the `(default)` Cloud Firestore database. The backend uses a single authenticated Firebase Admin app and reuses its Firestore client. The service account project must match the configured project.

```dotenv
DATABASE_PROVIDER=firestore
FIREBASE_MODE=live
FIREBASE_PROJECT_ID=lifeline-ai-cdabc
FIREBASE_CREDENTIALS_PATH=<protected-service-account-path>
LLM_PROVIDER=ollama
OLLAMA_MODEL=gemma3:1b
EMBEDDING_PROVIDER=ollama
OLLAMA_EMBEDDING_MODEL=nomic-embed-text:latest
```

Keep service account JSON outside Git. Remove any Firebase endpoint override keys from the local environment file. For example, to remove a legacy inherited Windows user-level Firestore override and the copy in the current terminal:

```powershell
Remove-Item Env:FIRESTORE_EMULATOR_HOST -ErrorAction SilentlyContinue
[Environment]::SetEnvironmentVariable("FIRESTORE_EMULATOR_HOST", $null, "User")
```

Apply the same approach to other inherited override names reported at startup. Machine-level variables require administrator authorization.

## Native startup

Run these in separate PowerShell terminals. Start Ollama only if it is not already running.

```powershell
ollama serve
uvicorn backend.app.main:app --host 127.0.0.1 --port 8000 --workers 1
```

```powershell
cd frontend
npm run dev
```

## Test isolation

`python -m pytest backend/tests -q` runs database-free checks by default. The separately marked integration suite also requires `LIFELINE_CLOUD_TESTS=1`, `LIFELINE_CLOUD_TEST_PROJECT=lifeline-test-<suffix>` and `LIFELINE_CLOUD_TEST_CREDENTIALS` pointing to a service account for that exact, separately authorized project. The project must be empty. Integration and Playwright acceptance can create test records there. Fixtures do not clear collections or target the operational project.

## Rules and indexes

Review local rules and indexes against deployed configuration before requesting authorization to deploy. The following deploy command is for an authorized operator.

```powershell
firebase deploy --only firestore:rules,firestore:indexes --project lifeline-ai-cdabc
```
