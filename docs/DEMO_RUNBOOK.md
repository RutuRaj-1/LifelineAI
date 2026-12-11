# LifeLine AI — Reproducible Manual Demonstration & Operator Runbook

> **Core Principle:** *Move Information Before the Patient, Not After.*  
> **Operational Database:** Google Cloud Firestore (Emulator `127.0.0.1:8081` for isolated local demo; Live Firebase `lifeline-ai-cdabc` when authorized). Zero SQLite, PostgreSQL, SQLAlchemy, Alembic, or Docker required.

---

## 1. Startup Commands & Environment Selection

### Option A — Local Demonstration Mode (Firestore Emulator + Ollama + Nomic)

1. Verify local Ollama models are installed:
   ```powershell
   ollama list
   # Confirm both gemma3:1b and nomic-embed-text:latest are present
   ```
2. Ensure `.env` specifies isolated emulator mode:
   ```dotenv
   APP_ENV=development
   DATABASE_PROVIDER=firestore
   FIREBASE_MODE=emulator
   FIREBASE_PROJECT_ID=demo-lifeline-ai
   FIRESTORE_EMULATOR_HOST=127.0.0.1:8081
   FIREBASE_CREDENTIALS_PATH=
   LLM_PROVIDER=ollama
   OLLAMA_BASE_URL=http://127.0.0.1:11434
   OLLAMA_MODEL=gemma3:1b
   EMBEDDING_PROVIDER=ollama
   OLLAMA_EMBEDDING_MODEL=nomic-embed-text:latest
   ```
3. Start the **Firestore Emulator** with optional persistent export/import directory (`Terminal 1`):
   ```powershell
   firebase emulators:start --only firestore --project demo-lifeline-ai --import=./demo_firestore_data --export-on-exit=./demo_firestore_data
   ```
   *(Omit `--import` on the very first clean start; add it afterwards to persist demonstration records across restarts.)*
4. Start the **FastAPI Backend (`--workers 1`)** (`Terminal 2`):
   ```powershell
   uvicorn backend.app.main:app --host 127.0.0.1 --port 8000 --workers 1
   ```
   > **Single-Worker Note:** Real-time WebSocket connections (`events.py`) and the 30-second medication reminder ticker (`reminder_service.py`) run in process memory; always run `--workers 1` in single-node mode.
5. Start the **Vite Frontend** (`Terminal 3`):
   ```powershell
   cd frontend
   npm run dev
   ```
6. Verify `http://127.0.0.1:8000/api/health` returns `"database": "connected"`, `"firebase_mode": "emulator"`, `"ai_provider": "ollama"`, `"embedding_provider": "ollama"`.

### Option B — Live Firebase Mode (`lifeline-ai-cdabc`)

> **Guardrail:** Live mode strictly refuses any active `FIRESTORE_EMULATOR_HOST`. Never run automated tests or destructive cleanup against `lifeline-ai-cdabc`.

```dotenv
DATABASE_PROVIDER=firestore
FIREBASE_MODE=live
FIREBASE_PROJECT_ID=lifeline-ai-cdabc
FIREBASE_CREDENTIALS_PATH=C:\secure\lifeline-admin.json
# Ensure FIRESTORE_EMULATOR_HOST is unset/empty
```
Start backend & frontend directly (no emulator required).

---

## 2. Clean-Start Bootstrap & Institutional Onboarding (Steps 1–11)

1. **Provision Platform Administrator (CLI):**
   ```powershell
   python -m backend.app.cli create-admin --email admin@lifeline.local --full-name "Platform Administrator"
   ```
   - Role: `admin` | Workspace: `/admin` | DB state: `users` doc created (`role="admin"`), `access_audit_events` logged.
2. **Register & Onboard Hospital A (Sunrise) & Hospital B (Horizon) (`/hospital/apply`):**
   - Applicant creates institution onboarding application (name, address, valid city & lat/lng coordinates, official email/phone, license ref), uploads supporting verification PDF/image, and clicks **Submit**.
   - Note: Never use `/register` to create hospital admins directly; `/hospital/apply` enforces institutional review.
3. **Approve Hospitals (`/admin`):**
   - Sign in as Platform Admin -> navigate to `/admin` -> select application -> **Start Review** -> **Approve**.
   - Expected: `Hospital(status="VERIFIED", operational_status="ACTIVE")` created and founder activated as `HOSPITAL_ADMIN`.
4. **Configure Departments, Wards, Rooms, Beds & Staff (`/hospital`):**
   - Sign in as Hospital Admin -> open **Departments** tab -> create `Emergency` and `ICU`.
   - Open **Staff** tab -> generate single-use invite tokens for `RESOURCE_MANAGER`, `EMERGENCY_COORDINATOR`, `RECEPTIONIST`, Junior `DOCTOR`, Senior `DOCTOR`.
   - Staff accept invites via `/hospital/accept-invite`.
5. **Doctor Credential Verification & Availability (`/doctor` & `/admin`):**
   - Doctors sign in at `/doctor` -> **Credentials** -> upload registration certificate.
   - Platform Admin verifies credentials at `/admin` -> Doctors become `VERIFIED`.
   - Hospital Admin/Coordinator creates doctor shifts (`/hospital` -> **Roster & Shifts**); Doctors toggle status to `AVAILABLE` on `/doctor`.
6. **Physical Beds & Attestation (`/hospital`):**
   - Resource Manager creates **Wards** (`ER Wing`, `ICU`), **Rooms**, and **Physical Resource Units** (`ER_BED`, `ICU_BED`, `CT_SCANNER`).
   - Attest operational readiness & `staffed_capacity` on `/hospital` -> **Resources**.
   - For the **Hospital A (`Sunrise`)** zero-capacity demo: create legitimate fictional walk-in encounters on `/hospital` (**Encounters & Beds**) occupying 4 ER beds, mark 1 ER bed `UNSTAFFED`, and place `CT_SCANNER` under `MAINTENANCE` so Hospital A honestly shows **0 usable ER beds**.

---

## 3. Family Household, Vault & Reminders (Steps 12–17)

7. **Create Primary Caregiver & Household (`/register` -> `/family`):**
   - Register Rajesh Sharma (`role: "family"`), Priya Sharma (`role: "family"`), create **Sharma Family** household on **Households** tab, invite Priya via single-use invite token.
8. **Create Member & Dependent Profiles (`/family`):**
   - Add **Meera Sharma** (`REPRESENTATIVE_MANAGED` / elderly dependent) and **Aarav Sharma** (guardian-managed child) on **Households**.
   - Verify Rajesh/Priya cannot access unauthorized adult records without explicit `PatientAccessGrant`.
   - Grant Rajesh explicit caregiver permissions (`MEDICAL_REPORT_READ`, `EMERGENCY_TRIGGER`, `MEDICATION_REMINDER_READ`, etc.).
9. **Upload Baseline Medical Documents & Clinical Facts (`/family` -> Member Health Vault):**
   - Upload fictional watermarked PDF/text/image documents (allergy record, diabetes/hypertension history, prior discharge summary).
   - Confirm OCR extracts text (`processing_status: "PROCESSED"`) and generates 768-d `nomic-embed-text:latest` vectors in `medical_document_chunks`.
   - Add prescriptions, recurring **Medication Reminder Schedules** (`08:00`, `20:00`), care note, and upcoming appointment.

---

## 4. Episode 1 Walkthrough (Steps 18–28)

10. **Trigger SOS (`/family`):** Select Meera Sharma -> click **Trigger SOS** -> redirects immediately to `/patient/emergency/:caseId` (`CREATED`).
11. **Submit Live Incident Observation (`/patient/emergency/:caseId`):** Enter `"Meera felt dizzy and fell 10 minutes ago"` -> confirm saved as caregiver report with zero autonomous AI diagnosis.
12. **Discover Hospitals & Send Pre-Arrival Request (`/patient/emergency/:caseId`):**
    - Compare **Hospital A (Sunrise)** showing `0 usable ER beds` vs **Hospital B (Horizon)** showing `3 usable ER beds` and `2 usable ICU beds`.
    - Authorize **Emergency Information Sharing** (`ALLERGIES`, `EMERGENCY_INCIDENT`, `MEDICATIONS`) for Horizon, then submit **Pre-Arrival Request** (`ER_BED`).
13. **Coordinator Acceptance & Reservation (`/hospital`):** Coordinator inspects incoming referral and shared packet -> clicks **Accept Referral** -> atomically reserves capacity (`ACCEPTED`).
14. **Arrival, Encounter & Bed Occupancy (`/hospital`):** Receptionist/Staff clicks **Confirm Arrival**, opens **Encounters & Beds**, allocates eligible Horizon `ER_BED`, marks **Occupy Bed**.
15. **Junior Doctor Assessment & Specialist Escalation (`/doctor`):**
    - Assign Junior Doctor (`Dr. Aditya Rao`) -> Doctor acknowledges -> records & signs initial assessment -> requests Senior Specialist consultation (`Dr. Kavita Mehta`).
    - Generate **AI Context Draft** (`gemma3:1b` + Nomic FAISS citations) -> inspect clickable source references -> **Approve Handover**.
16. **Outcome, Discharge, Med Reconciliation & Follow-Up (`/doctor` -> `/family`):**
    - Record **ADMITTED** outcome (confirm inpatient bed stays `OCCUPIED` even if emergency coordination closes).
    - Later record **DISCHARGED** -> release bed (`CLEANING` turnaround state), upload/generate & **Approve Discharge Summary**, run **Medication Reconciliation** (`STOP` discontinued med / `START` new med -> verify automated reminder schedule update), create **Follow-Up Plan**, and confirm updates in Meera's **Health Vault** (`/family`).

---

## 5. Episode 2 Walkthrough — Longitudinal Intelligence (Step 29)

17. Trigger a **second SOS** for Meera Sharma on `/family`.
18. Verify `/patient/emergency/:case2Id` and Doctor AI Context retrieve Episode 1 verified outcome, approved discharge documentation, documented Penicillin allergy, and distinguish active vs. discontinued medications—without automatically granting Episode 1 hospital sharing permissions to Hospital B unless re-authorized (and verify live revocation immediately blocks `/api/emergency/:case2Id/ai-context`).

---

## 6. Safe Demonstration Reset (Step 30)

To reset the **local Firestore Emulator + private uploads** cleanly after a demonstration (NEVER run against `lifeline-ai-cdabc`):
```powershell
# Stop backend, frontend, and Firestore emulator, then remove local emulator export & uploads:
Remove-Item -Recurse -Force ./demo_firestore_data -ErrorAction SilentlyContinue
Remove-Item -Recurse -Force ./backend/uploads/* -ErrorAction SilentlyContinue
```
Restart Firestore Emulator, provision admin via CLI, and re-run cleanly.
## Document intelligence walkthrough

Use an isolated emulator project. Open a family member’s Health Vault, select Medical History and upload a synthetic report with dated entries across several pages. Check the medical extraction status, inspect each excerpt under Extracted Medical Information, and verify chronology under Timeline. Use Document Activity to inspect uploads. Submit the same file again to exercise the duplicate response. Reprocess the selected report to refresh derived evidence without creating another upload. Compare the AI Health Summary with the source-based timeline for that member.
