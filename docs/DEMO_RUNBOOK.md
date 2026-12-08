# LifeLine AI — Clean-Start Demo & Operator Verification Runbook

> **Principle:** *Move Information Before the Patient, Not After.*  
> **Zero Pre-Seeded Accounts:** LifeLine AI ships with an empty transactional SQLite database (`backend/lifeline.db` at Alembic head `014_post_emergency_continuity`, 64 tables, 0 business rows) and no default hospital, doctor, or admin accounts.

---

## 1. Prerequisites & Environment Setup

- **Python:** 3.11+ (verified locally on Python 3.14.2) with `pip install -r backend/requirements.txt`
- **Node.js:** 20+ with `cd frontend && npm ci && npm run build`
- **Environment:** Copy `.env.example` to `.env` if customizing settings. By default:
  - Database uses local SQLite (`backend/lifeline.db`)
  - Missing `OPENAI_API_KEY`, `GOOGLE_MAPS_API_KEY`, Redis, or Firebase Admin SDK gracefully operate in documented offline fallback / local modes without synthetic medical data fabrication.
  - `LLM_PROVIDER=ollama` is the native local AI default. Install Ollama and pull `qwen2.5:1.5b`, or configure an already-installed model. OpenAI is optional.

---

## 2. Clean-Start Bootstrap (Platform Administrator)

1. Confirm database schema is at latest Alembic head:
   ```powershell
   alembic current
   # Expected: 014_post_emergency_continuity (head)
   ```
   *(For a brand-new database file: `alembic upgrade head`)*

2. Explicitly provision a Platform Administrator using the operator CLI:
   ```powershell
   python -m backend.app.cli create-admin --email admin@lifeline.local --full-name "Platform Administrator"
   ```
   Follow the interactive masked password prompt (`min 8 chars`), or pipe cleanly via `--password-stdin`.

3. Start the Backend API and Frontend UI natively in two terminals:
   ```powershell
   # Terminal 1 (Backend — single process recommended for SQLite WAL)
   uvicorn backend.app.main:app --host 127.0.0.1 --port 8000

   # Terminal 2 (Frontend Vite dev or production preview)
   cd frontend
   npm run preview -- --port 4173 --host 127.0.0.1
   ```
   Verify `/health` (`http://127.0.0.1:8000/health`) returns `status: "ok"`, `database: "connected"`, `storage: "ready"`, and honest `capabilities`.

---

## 3. Institutional Hospital Onboarding & Clinical Verification

1. **Submit Institutional Application (`/hospital/apply`):**
   - Applicant fills legal entity details, registration number, address/coordinates, and director credentials, then uploads institutional verification evidence (`.pdf` or image — executable/script uploads are strictly rejected HTTP 415).
   - Submit the application (`SUBMITTED`).

2. **Platform Admin Verification (`/admin`):**
   - Sign in with the CLI-created `admin@lifeline.local` account.
   - Open the submitted hospital application -> **Start Review** -> inspect verification evidence -> **Approve**.
   - Approving atomically provisions the `VERIFIED` Hospital and promotes the applicant to `HOSPITAL_ADMIN` with **zero synthetic departments, beds, or doctors**.

3. **Facility Setup (`/hospital` as Hospital Admin & Resource Manager):**
   - Create Department (`Emergency & Trauma` / `Cardiology ICU`).
   - Invite staff via Staff Management (`/hospital` -> **Staff Invitations**): `RESOURCE_MANAGER`, `EMERGENCY_COORDINATOR`, `RECEPTIONIST`, Junior `DOCTOR`, Senior `DOCTOR` (returns single-use expiring token).
   - Each staff member accepts their invite at `/hospital/accept-invite`.
   - Doctors submit license evidence (`/doctor` -> Credentials); Platform Admin verifies credentials at `/admin`.
   - Hospital Admin assigns active **Doctor Shifts** (`MORNING` / `NIGHT`); doctors attest `AVAILABLE` status at `/doctor`.
   - Resource Manager creates **Wards**, **Rooms**, and **Physical Beds** (`ER_BED`, `ICU_BED` as `OPERATIONAL` + `STAFFED`), attesting staffed capacity cleanly.

---

## 4. Family Household Setup & Dependent Health Profile

1. Navigate to `/register`, create a **Family** account (e.g., primary caregiver), and sign in to `/family`.
2. Create a **Household** (e.g., *Sharma Family*), optionally invite adult members, and create a **Dependent / Representative-Managed Health Profile** (acknowledging caregiving authority).
3. Open the dependent's **Health Vault**:
   - Record allergies (e.g., `Penicillin Anaphylaxis`), chronic conditions, and active prescriptions.
   - Upload a baseline medical report (`.txt` / `.pdf`); inspect OCR processing status (`PROCESSED` + chunk count) and create a recurring **Medication Reminder Schedule**.

---

## 5. Episode 1 Walkthrough (SOS -> Discovery -> Pre-Arrival -> Bed -> Assessment -> Discharge -> Continuity)

1. **Emergency SOS (`/family`):** Select the dependent profile -> click **Trigger SOS** (location coordinates optional). Instantly navigates to `/patient/emergency/:caseId` (`CREATED`, zero autonomous hospital or doctor assigned).
2. **Hospital Discovery & Scoped Sharing (`/patient/emergency/:caseId`):**
   - Inspect nearby `VERIFIED + ACTIVE` hospitals with attested readiness and distance estimate.
   - Grant **Emergency Information Sharing** (`ALLERGIES`, `EMERGENCY_INCIDENT`, `MEDICATIONS`) explicitly to the chosen hospital.
   - Send a **Pre-Arrival Intake Request** (`GENERAL_EMERGENCY` / `ICU_BED`).
3. **Hospital Pre-Arrival Acceptance (`/hospital` as Coordinator):**
   - Inspect incoming request + caregiver-shared packet (allergies visible; unshared records omitted).
   - Click **Accept & Reserve Resource** -> atomically binds reservation hold and transitions case to `ACCEPTED`.
4. **Physical Arrival & Bed Occupancy (`/hospital` as Receptionist):**
   - Confirm **Patient Arrival** -> creates `PatientEncounter(ARRIVED)` and consumes reservation hold without double counting.
   - Assign & occupy an eligible physical `ICU_BED` unit (`RESERVED -> OCCUPIED`).
5. **Doctor Assignment, Assessment & Escalation (`/doctor`):**
   - Coordinator assigns the shift-active `AVAILABLE` Junior Doctor -> doctor acknowledges -> records and signs `INITIAL_ASSESSMENT`.
   - Request a Senior Specialist consultation if escalation is needed -> Senior Doctor reviews scoped consultation handover and completes review.
   - Generate **Six-Agent Clinical Context Draft** -> inspect cited source evidence and verify/approve **Clinical Handover**.
6. **Verified Clinical Outcome, Discharge & Continuity (`/doctor`):**
   - Record/verify disposition (`ADMITTED` preserves occupied bed; `DISCHARGED` releases occupied bed to `CLEANING` turnaround; planned `TRANSFERRED` preserves occupied bed until `confirm_physical_departure=true`).
   - Generate & approve the **12-section Discharge Summary**.
   - Reconcile medications (`START` new post-discharge drug, `STOP`/`CHANGE` previous drug -> verifies promotion to Health Vault & automatically pauses obsolete **Medication Reminder Schedules** and cancels future occurrences).
   - Create Follow-Up Care Plan -> schedule appointment cleanly on `/family`.

---

## 6. Episode 2 Walkthrough (Longitudinal Retrieval & Live Revocation)

1. Trigger a **second SOS episode** for the same dependent from `/family`.
2. Verify `/patient/emergency/:case2Id` and authorized doctor views retrieve Episode 1 verified outcome, approved discharge summary, and **active** vs **discontinued** medication reconciliation provenance cleanly.
3. Grant **Emergency Information Sharing** to a hospital on Episode 2, then click **Revoke** -> confirm live WebSocket updates and REST packet endpoints immediately block access (`HTTP 403` / `shared_packet: null`).

---

## 7. Resetting Local Demo State After Demonstration

To restore a clean zero-seed database after testing:
```powershell
Remove-Item backend/lifeline.db
Remove-Item -Recurse -Force backend/uploads/* -ErrorAction SilentlyContinue
alembic upgrade head
```
