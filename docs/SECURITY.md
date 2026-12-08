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

- **Source Secret Scan:** Scanned all Python, TypeScript, JSX/TSX, CI workflows, and `.env.example` files for API keys (`sk-*`), AWS keys, and PEM private keys — **0 hardcoded secrets committed** (`git-secrets` pattern check: `Count: 0`).
- **Frontend Dependency Audit (`cd frontend && npm audit`):**
  - `npm audit`: **11 advisories** (`0 critical`, `8 high`, `3 moderate`, `0 low`).
  - `npm audit --omit=dev`: **7 advisories** (`0 critical`, `6 high`, `1 moderate`) in transitive dependencies of `firebase` (`@grpc/grpc-js`, `websocket-driver`) and `react-router` (`react-router-dom`).
  - **Runtime Reachability & Rationale:** Server-side SSR Hydration advisory in `react-router` is not reachable (client-only Vite SPA without SSR); Firebase runtime features remain optional and fail-closed on unconfigured backends. Major-version upgrades (`vite` 5 -> 8, `react-router-dom` 6 -> 7, `firebase` breaking downgrade/major shift) were deferred intentionally to preserve release stability without breaking tested builds.
- **Python Vulnerability Scanner (`pip-audit`):** Not installed in local Windows environment (`NOT_EXECUTED`). Core dependency constraints pinned cleanly in `backend/requirements.txt`.
- **Firebase Rules Review:** [firestore.rules](file:///c:/Users/bhome/OneDrive/Desktop/VIT/EDI/EDI%205_Conference/LifeLineAI/firestore.rules) and [storage.rules](file:///c:/Users/bhome/OneDrive/Desktop/VIT/EDI/EDI%205_Conference/LifeLineAI/storage.rules) enforce fail-closed custom-claim & ownership rules in repository source; **not deployed or tested against a remote live Firebase project** (`LOCAL_REVIEW_ONLY`).

---

## 3. Documented Prototype Limitations

1. **In-Memory Rate Limiter:** Login throttling (`auth.py`) is process-local memory; distributed multi-worker production deployments must share rate-limit state in Redis or an API gateway.
2. **File Malware Scanning:** `upload_security.py` enforces magic bytes, extension allowlists, size limits, and XSS/script detection; full antivirus engine scanning (e.g., ClamAV) is out of local prototype scope.
3. **Single-Worker WebSocket & Reminder Ticker:** Multi-instance horizontal scaling requires migrating the WS `Hub` to Redis Pub/Sub and externalizing the background reminder loop.
