# Firestore Migration Report — Phase 03 Complete

## Verified Architecture & Functionality

- **Staged Commit-on-Commit Semantics (`backend/app/db.py`):**
  - `FirestoreSession.flush()` validates constraints and stages in-memory state **without** publishing partial documents to Firestore.
  - `commit()` executes one single atomic `@firestore.transactional` callback enforcing reads-before-writes, `tx_version` optimistic conflict detection, and sorted release-before-claim `uniqueness_guards`.
  - `rollback()` and `begin_nested()` discard/restore in-memory state cleanly without compensating Firestore writes over concurrent updates.
- **Strict Environment Separation & Rules (`config.py`, `client.py`, `conftest.py`):**
  - `FIREBASE_MODE=live` explicitly rejects any active `FIRESTORE_EMULATOR_HOST`; `FIREBASE_MODE=emulator` rejects live project IDs (`lifeline-ai-cdabc`) and live test credentials.
  - Live cloud Firestore (`lifeline-ai-cdabc`) read-only connectivity verified (`LIVE_READ_ONLY_OK`); `firestore.rules` direct REST access denial (`401/403`) verified against the emulator.
  - 11 composite indexes declared in `firestore.indexes.json`.
- **Local AI Activated & Verified:**
  - Configured runtime (`gemma3:1b` generation + 768-d `nomic-embed-text:latest` semantic embeddings) verified end-to-end across upload -> chunking -> FAISS retrieval -> 6-agent LangGraph -> evidence-grounded draft, with automatic re-embedding when encountering legacy `hashing-384` chunks.
- **Full Browser Acceptance & Build Checks:**
  - Extended Chromium Playwright E2E (`backend/tests/e2e_acceptance_playwright.py`) passes across `/`, `/admin` (`RuntimeModeBadge`), `/family`, `/patient/emergency/{1,2}`, `/hospital`, and `/doctor` with backend restart persistence (0 page errors, 0 console errors, 0 5xx responses, 0 horizontal overflow).
  - `python -m compileall -q backend/app ai`, strict `npx tsc --noEmit --noUnusedLocals --noUnusedParameters`, and `npm run build` pass cleanly.

## Live Firebase Readiness

- Configured project ID: `lifeline-ai-cdabc` (matching `.env`, `firebase.json`, and local gitignored `firebase-admin.json`).
- Security posture: `firestore.rules` enforces deny-by-default direct client access (`allow read, write: if false`); all access passes through FastAPI JWT RBAC and Firebase Admin SDK.
- Composite indexes: `firestore.indexes.json` defines 11 composite collection indexes across `incident_reports`, `referral_requests`, `notifications`, `medication_reminder_occurrences`, `emergency_cases`, `hospital_resources`, `patient_clinical_facts`, `medical_reports`, `patient_encounters`, `doctor_assignments`, and `ai_intelligence_tasks`.
- Operational safeguard: Destructive automated test suites run strictly against the isolated Firestore Emulator (`127.0.0.1:8081`); live cloud database is untouched.
