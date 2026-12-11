# LifeLine AI — Security Posture & Hardening Report (Prompt 11/11)

## 1. Security Architecture & Access Control Boundaries

| Control Domain | Implementation & Enforcement | Verified Behaviour |
|---|---|---|
| **Password & Session Auth** | `bcrypt` hashed credentials + signed HS256 JWT (`security.py`) | Expired/tampered JWTs return `HTTP 401`; startup rejects weak/placeholder `JWT_SECRET` when `APP_ENV=production` (`config.py`) |
| **Brute-Force Protection** | Bounded per-account+IP sliding window in `routers/auth.py` | 10 consecutive invalid attempts within 300s return `HTTP 429`; successful login clears that bucket cleanly |
| **Privilege Escalation Prevention** | Public `/auth/register` restricted to `patient`, `family`, `applicant`; Platform Admins provisioned solely via CLI (`cli.py`) | Self-registration as `admin`/`hospital`/`doctor` rejected `HTTP 422` (`test_prompt05`) |
| **Admin PHI & Clinical Isolation** | Platform Admins manage institutional/credential verification only (`admin.py`) | Admins strictly blocked `HTTP 403` from clinical handovers (`emergency.py`), AI summaries/evidence (`pipeline_services.py`, `runner.py`, `serialize.py`), discharge sign-offs, and medication verifications |
| **Physician-Only Clinical Gate** | `require_clinical_authority` + verified `Doctor.credential_status == 'VERIFIED'` + active encounter scope | Pending doctors, hospital coordinators, receptionists, and admins rejected `HTTP 403`/`409` on clinical approvals |
| **Granular Family & Pre-Arrival Consent** | Per-patient action scopes (`PatientAccessGrant`) & per-hospital `EmergencyInformationSharingGrant` | Emergency info-sharing grants support immediate revocation on REST, WS `Hub` (`events.py`), and active AI tasks |
| **AI Prompt Injection & Hallucination Defense** | XML untrusted-data framing + lexical grounding validation + diagnostic regex filter (`ai/schemas.py`, `ai/summarizer.py`) | Uncited claims dropped; unverified family reports cannot impersonate clinician sign-offs (`test_prompt09_ai_security.py`) |
| **Upload & File Storage Security** | Magic-byte, extension, HTML/XSS active script block, size cap (`upload_security.py`) + `.resolve().is_relative_to()` (`storage.py`) | Disguised `.exe`/`ELF` or `<script>` payloads rejected `HTTP 415`; `local://../../` traversal returns `None`; unauthenticated Firebase URL fallback removed (`HTTP 503` fail-closed) |
| **Live WebSocket Authorization** | Token-validated `/ws?token=` + live per-emit DB membership/grant evaluation (`events.py`) | Suspended staff and revoked sharing grants stop receiving live frames immediately (`test_prompt11_runtime_recovery.py`) |

---

## 2. Dependency & Secret Audit Results

- **Source Secret Scan:** Scanned all Python, TypeScript, JSX/TSX, CI workflows, and `.env.example` files for hardcoded API keys or private keys — **0 hardcoded secrets committed**. Service account JSON (`firebase-admin.json`) and local `.env` are excluded via `.gitignore`.
- **Frontend Dependency Audit (`cd frontend && npm audit` after `npm audit fix`):**
  - `npm audit`: **4 advisories** (`2 moderate, 2 high, 0 critical`).
  - `npm audit --omit=dev`: **2 advisories** (`0 critical`, `1 high`, `1 moderate`) inside `react-router` / `react-router-dom`.
  - **Runtime Reachability & Rationale:** Server-side SSR Hydration advisory in `react-router` is not reachable (client-only Vite SPA without SSR); dev-only `esbuild` advisory applies only to local Vite dev server (`vite@8` and `react-router-dom@7` are breaking major upgrades intentionally deferred to keep tested behavior intact).
- **Python Vulnerability Scanner (`pip-audit`):** Not installed in local Windows environment (`NOT_EXECUTED`). Core dependency constraints pinned cleanly in `backend/requirements.txt` (zero SQLAlchemy/Alembic dependencies).
- **Firestore Security Rules Verification:** [firestore.rules](file:///c:/Users/bhome/OneDrive/Desktop/VIT/EDI/EDI%205_Conference/LifeLineAI/firestore.rules) (`allow read, write: if false`) verified live against the Firestore Emulator REST API (`HTTP 401/403` denying unauthenticated/direct client reads & writes in `test_firestore_security_rules_deny_direct_client_access`); [storage.rules](file:///c:/Users/bhome/OneDrive/Desktop/VIT/EDI/EDI%205_Conference/LifeLineAI/storage.rules) reviewed locally; remote rule deployment requires explicit owner execution of `firebase deploy --only firestore:rules,firestore:indexes --project lifeline-ai-cdabc`.

---

## 3. Documented Prototype Limitations

1. **In-Memory Rate Limiter:** Login throttling (`auth.py`) is process-local memory; distributed multi-worker production deployments must share rate-limit state in Redis or an API gateway.
2. **File Malware Scanning:** `upload_security.py` enforces magic bytes, extension allowlists, size limits, and XSS/script detection; full antivirus engine scanning (e.g., ClamAV) is out of local prototype scope.
3. **Single-Worker WebSocket & Reminder Ticker:** Multi-instance horizontal scaling requires migrating the WS `Hub` to Redis Pub/Sub and externalizing the background reminder loop.
## Extracted document information

Document candidates require report read access. Timeline composition additionally requires timeline access, and transcription review also requires clinical fact management. Report access is checked against the patient profile. Confirmation applies to transcription and leaves clinician verification separate. Candidates cannot create prescriptions, appointments, or care schedules.

Upload publication rechecks upload access with a separate Firestore session so a denial audit commit cannot publish pending clinical evidence. Emergency summaries use event excerpts only from reports already allowed by the existing evidence loader. Patient sharing history shows authorizations recorded in current grants. It does not represent receipts or immutable snapshots of delivered packets.
