# LifeLine AI — Emergency Healthcare Readiness & Referral Coordination Platform

<div align="center">

[![Event Verification](https://img.shields.io/badge/Off%20Campus%20Code-2J3A5Z-blue?style=for-the-badge&logo=github)](https://github.com/RutuRaj-1/LifelineAI)
[![Build Status](https://img.shields.io/badge/Build-Passing-emerald?style=for-the-badge&logo=githubactions)](https://github.com/RutuRaj-1/LifelineAI)
[![Tests Passing](https://img.shields.io/badge/Tests-134%20Passed%20%7C%201%20PG%20Skip-success?style=for-the-badge&logo=pytest)](https://github.com/RutuRaj-1/LifelineAI)
[![Frontend](https://img.shields.io/badge/Frontend-React%2018%20%7C%20TypeScript%20%7C%20Vite-61DAFB?style=for-the-badge&logo=react)](https://github.com/RutuRaj-1/LifelineAI)
[![Backend](https://img.shields.io/badge/Backend-FastAPI%20%7C%20Python%203.14-009688?style=for-the-badge&logo=fastapi)](https://github.com/RutuRaj-1/LifelineAI)
[![Architecture](https://img.shields.io/badge/AI%20Governance-Non--Diagnostic%20RAG-indigo?style=for-the-badge&logo=openai)](https://github.com/RutuRaj-1/LifelineAI)

<br/>

### **"Move Information Before the Patient, Not After."**
*Preparing emergency departments, securing critical resources, and streaming evidence-grounded clinical intelligence before the patient arrives — even when there is no ambulance.*

</div>

## 📌 Executive Summary & Clinical Problem

In conventional emergency healthcare systems, critical clinical information moves **behind** the patient. When a patient arrives at an emergency department (ED) without prior coordination:
1. **Zero Pre-Arrival Visibility:** Receiving hospitals have no advance telemetry, no past medical history, and no verified knowledge of existing allergies or medications.
2. **Resource Mismatch & Critical Delays:** Patients suffering acute ST-Elevation Myocardial Infarction (STEMI) or hyper-acute ischemic stroke frequently arrive at facilities with occupied Cath Labs, diverted ICU beds, or off-duty specialists, resulting in catastrophic intra-facility transfer delays.
3. **Administrative & Diagnostic Bottlenecks:** Emergency physicians spend critical minutes taking verbal history from confused bystanders while searching physical paper records.

**LifeLine AI** inverts this paradigm. Through an end-to-end agentic coordination workflow, LifeLine AI captures pre-emergency intelligence, broadcasts multi-hospital referral requests with atomic reservation locks, synthesizes evidence-grounded clinical handover briefs with strict physician approval gates, and maintains longitudinal continuity through discharge synthesis and medication reconciliation.

---

## 📸 Platform Interface & Live Dashboards

### 1. Unified Portal & Role Selector
The platform provides role-tailored workspaces for all stakeholders in the emergency lifecycle: Patients, Attending Physicians, Hospital Triage Supervisors, and Family Bystanders.

![LifeLine AI Landing Page](images/01_landing_page.png)

---

### 2. Patient Intelligence, Health Vault & Longitudinal Timeline
Patients manage structured clinical facts (conditions, allergies, current medications, surgical history) with OCR document extraction and full provenance tracking. The chronological timeline aggregates clinical visits, verified medications, and approved summaries.

<p align="center">
  <img src="images/02_patient_portal.png" alt="Patient Health Vault" width="49%" />
  <img src="images/02_patient_health_timeline.png" alt="Patient Longitudinal Health Timeline" width="49%" />
</p>

---

### 3. Hospital Readiness & Operational Command Center
Receiving hospitals monitor live emergency intake queues, broadcasted referral requests, and attested operational capacities across ICU Beds, Trauma Bays, and Cath Labs with automated staleness indicators.

<p align="center">
  <img src="images/03_hospital_command_center.png" alt="Hospital Command Center" width="49%" />
  <img src="images/03_hospital_command_center_active.png" alt="Active Emergency Triage Queue" width="49%" />
</p>

---

### 4. Attending Physician Workspace & Clinical Handover
Physicians review pre-hospital incident updates, generate evidence-grounded AI handover briefs, inspect cited document excerpts, and execute formal clinical sign-offs before receiving the patient.

![Doctor Clinical Workspace](images/04_doctor_workspace.png)

---

### 5. Privacy-Preserving Family Tracking Portal
Family members and bystanders receive live transit updates, hospital destination details, and emergency timeline milestones with strict privacy shielding that conceals internal diagnostic clinical notes.

![Family Tracking Portal](images/05_family_portal.png)

---

## 🏛️ Core Platform Architecture & Pillars

```
                                      ┌─────────────────────────────────────────┐
                                      │           PATIENT / BYSTANDER           │
                                      │   SOS Trigger + Health Vault Records    │
                                      └────────────────────┬────────────────────┘
                                                           │ (REST / WebSockets)
                                                           ▼
┌──────────────────────────────────────────────────────────────────────────────────────────────────────────────────┐
│                                       LIFELINE AI ORCHESTRATION BACKEND                                          │
│                                                                                                                  │
│  ┌───────────────────────┐   ┌─────────────────────────────┐   ┌───────────────────────┐   ┌──────────────────┐  │
│  │   Health Vault &      │   │  Evidence-Grounded Handover │   │ Referral Broadcasting │   │  Post-Emergency  │  │
│  │   Clinical Facts      ├──►│  AI Summarizer Engine       ├──►│ & Resource Locking    ├──►│  Continuity &    │  │
│  │   (Provenance Engine) │   │  (Non-Diagnostic Safety)    │   │ (Atomic Invariants)   │   │  Medication Rec  │  │
│  └───────────────────────┘   └─────────────────────────────┘   └───────────┬───────────┘   └──────────────────┘  │
└────────────────────────────────────────────────────────────────────────────┼─────────────────────────────────────┘
                                                                             │
                                           ┌─────────────────────────────────┴────────────────────────────────┐
                                           ▼                                                                  ▼
                        ┌──────────────────────────────────────┐                   ┌──────────────────────────────────────┐
                        │      RECEIVING HOSPITAL ALPHA        │                   │       RECEIVING HOSPITAL BETA        │
                        │ Capacity Attested: 8/10 ICU Beds     │                   │ Capacity Attested: 6/10 ICU Beds     │
                        │ Status: ACCEPTED (Hold Locked)       │                   │ Status: CONFLICT (Rejected Atomically│
                        └──────────────────────────────────────┘                   └──────────────────────────────────────┘
```

### 1. Patient Intelligence & Health Vault
- **Longitudinal Fact Tracking:** Stores conditions, allergies, medications, past surgeries, implants, and risk factors.
- **Document OCR Pipeline:** Multi-format ingestion (`.pdf`, `.png`, `.jpg`, `.txt`) using Tesseract OCR with fallback text extractors.
- **Full Provenance Audit:** Every extracted clinical fact maintains immutable provenance metadata (`source_type`, `source_report_id`, `verified_by_user_id`, `extracted_at`).

### 2. Operational Capacity & Staff Attestation
- **Resource Categorization:** Granular tracking of `ICU_BED`, `TRAUMA_BAY`, `VENTILATOR`, `CATH_LAB`, `OR_ROOM`, and `CT_SCANNER`.
- **Staff-Attested Verification:** Real-time operational capacity attested by on-duty nursing supervisors with configurable freshness windows and visual staleness flags (`FRESH`, `STALE`, `EXPIRED`).

### 3. Multi-Hospital Referral Broadcasting & Atomic Locking
- **Parallel Referral Dispatch:** Broadcasts simultaneous referral inquiries across eligible verified receiving hospitals based on specialty capabilities and proximity.
- **Single-Accepted Invariant:** The first hospital to confirm acceptance claims the reservation hold atomically. Any concurrent acceptance attempts by other hospitals immediately receive `HTTP 409 Conflict`, eliminating dual-booking.

### 4. Evidence-Grounded AI Handover & Governance Boundary
- **Non-Diagnostic Safety Mandate:** AI synthesizes documented historical records and field incident reports into a standardized clinical brief. **AI never diagnoses, prescribes, or makes autonomous triage determinations.**
- **Mandatory Physician Gate:** All handovers and discharge summaries require explicit attending physician sign-off (`require_clinical_authority`). Administrative and non-clinical users cannot approve medical documents (`HTTP 403 Forbidden`).
- **Prompt Injection Defense:** Ingested documents containing adversarial text instructions cannot bypass physician sign-off gates or alter clinical safety disclaimers.

### 5. Post-Emergency Continuity & Care Preserving
- **Clinical Outcome Disposition:** Comprehensive disposition tracking (`DISCHARGED`, `ADMITTED`, `TRANSFERRED`) with auditable amendment logging.
- **Medication Reconciliation:** Clinical actions (`CONTINUE`, `START`, `STOP`, `CHANGE`) verified by attending clinicians and automatically promoted to the patient's permanent clinical profile.
- **Outpatient Follow-Up Care Plans:** Structured post-emergency follow-up schedules with direct patient confirmation in the portal.

---

## 🛠️ Technology Stack

| Layer | Technology | Description |
|---|---|---|
| **Frontend** | React 18, TypeScript, Tailwind CSS, Vite | Responsive, accessible SPA with Lucide icons and role-based routing |
| **Backend API** | FastAPI (Python 3.14 / 3.11+), Starlette | High-performance asynchronous REST endpoints with OpenAPI documentation |
| **Database** | Firebase Cloud Firestore | Sole authoritative operational database; emulator/live modes; atomic transaction & uniqueness guards |
| **Transaction & Integrity Layer** | Firestore Transactions + Savepoints | Atomic pre-write read validation, `uniqueness_guards`, nested savepoints, and rollback undo journal |
| **Authentication** | JWT (HS256 256-bit), Passlib (Bcrypt) | Role-Based Access Control (`patient`, `doctor`, `hospital`, `family`, `admin`) |
| **Realtime & Cloud** | Native WebSockets & **Firebase / Cloud Firestore** | Dual-channel real-time sync for edge telemetry, hospital availability, and live status streaming |
| **Cloud Storage** | **Firebase Storage** (`lifeline-ai-cdabc.firebasestorage.app`) | Document storage with file-type whitelisting and size boundaries for medical records and discharge cards |
| **AI / NLP** | LangGraph, FAISS, Tesseract OCR | Evidence citation, multi-agent coordination, and deterministic offline mode |
| **Runtime Architecture** | **100% Native Runtime (Zero Docker)** | Clean, lightweight native system footprint with zero container dependencies |

### Native Firestore + Ollama runtime

The local development default is the Firestore emulator plus Ollama with deterministic fallback:

```powershell
DATABASE_PROVIDER=firestore
FIREBASE_MODE=emulator
FIREBASE_PROJECT_ID=demo-lifeline-ai
FIRESTORE_EMULATOR_HOST=127.0.0.1:8081
LLM_PROVIDER=ollama
OLLAMA_BASE_URL=http://127.0.0.1:11434
OLLAMA_MODEL=gemma3:1b
EMBEDDING_PROVIDER=ollama
OLLAMA_EMBEDDING_MODEL=nomic-embed-text:latest
```

Run the backend with one worker:

```powershell
uvicorn backend.app.main:app --host 127.0.0.1 --port 8000 --workers 1
```

No OpenAI key is required. Ollama and the chat model must be installed locally for genuine Ollama generation; otherwise the existing deterministic evidence-based fallback remains active. The frontend never calls Ollama directly.

---

### 🔥 Firebase & Cloud Firestore Integration

LifeLine AI connects seamlessly to **Firebase** (`lifeline-ai-cdabc`) for real-time edge telemetry, cloud document storage, and distributed incident reporting:

* **Real-Time Emergency Case Streaming:** Live case location, status transitions (`CREATED` → `ACCEPTED` → `ARRIVED` → `DISCHARGED`), and ETA countdowns are mirrored to the `emergency_cases/{caseId}` Firestore collection.
* **Hospital Capacity Attestation Hub:** Operational capacity metrics across ICU, Trauma, and Cath Lab sync to `hospital_resources/{hospitalId}_{resourceType}` for instant distributed visibility.
* **Bystander Incident Updates:** Field observations and family witness notes sync directly to `incident_reports/{reportId}`.
* **Cloud Storage for Health Vault & Discharges:** Medical reports and official discharge cards upload securely to `gs://lifeline-ai-cdabc.firebasestorage.app/` with 15MB size limits and MIME-type verification.
* **Production Security Rules:** Granular access boundaries are enforced via [`firestore.rules`](firestore.rules) and [`storage.rules`](storage.rules), restricting clinical handovers to licensed physicians and protecting patient records from unauthorized enumeration.

---

## 🚀 Quick Start Guide (Native Execution)

### Prerequisites
- Python 3.11+ (Tested and certified on Python 3.14.2)
- Node.js 18+ & npm (Tested on Node 20 / npm 11)

### 1. Backend Setup
```bash
# Clone the repository
git clone https://github.com/RutuRaj-1/LifelineAI.git
cd LifelineAI

# Create and activate Python virtual environment
python -m venv .venv
source .venv/bin/activate       # On Windows: .venv\Scripts\activate

# Install backend dependencies
pip install -r backend/requirements.txt

# Start the Firestore Emulator (in terminal 1)
firebase emulators:start --only firestore --project demo-lifeline-ai

# Configure environment variables
cp .env.example .env

# Launch FastAPI backend server
uvicorn backend.app.main:app --reload --port 8000
```
*Backend API will be live at `http://localhost:8000`. Interactive Swagger documentation available at `http://localhost:8000/docs`.*

---

### 2. Frontend Setup
```bash
# Open a new terminal session
cd LifelineAI/frontend

# Install dependencies
npm install

# Start Vite development server
npm run dev
```
*Frontend interface will be live at `http://localhost:5173`.*

---

## 🔑 Clean Raw Platform & Account Provisioning

LifeLine AI starts with a **clean, unpopulated database** (zero pre-seeded hospitals, doctors, patients, reports, or emergency cases) and zero hardcoded demo logins.

- **Public Self-Registration (`/register` / `POST /api/auth/register`):** Allows new **Patient**, **Family**, and restricted **Applicant** accounts to register independently, create households, add dependent profiles with explicit caregiving authority, grant/request **23 granular permission scopes**, and manage per-member **prescriptions, timezone-aware medication reminders, care notes, shared care tasks, and appointments** inside `/family`.
- **Platform Administrator Bootstrap (`create-admin` CLI):** Provision the first authorized Platform Administrator on an empty migrated database using `python -m backend.app.cli create-admin --email <email> --full-name "<name>" --password "<password>"`. No hardcoded admin credentials or seed scripts exist.
- **Hospital Onboarding & Institutional Verification (`/hospital/apply`):** Healthcare institutions apply online, upload supporting registration/license documentation into isolated private storage, respond to admin clarifications on `/admin`, and upon approval automatically activate a verified `Hospital` and `HOSPITAL_ADMIN` membership with zero fabricated departments or bed counts.
- **Institutional Staff & Doctor Credential Governance (`/hospital` & `/doctor`):** Hospital Administrators invite staff with single-use SHA-256 tokens (`/hospital/accept-invite`) across explicit sub-roles (`HOSPITAL_ADMIN`, `RECEPTIONIST`, `RESOURCE_MANAGER`, `EMERGENCY_COORDINATOR`, `DOCTOR`). Physicians submit medical registration evidence on `/doctor` (`PENDING_REVIEW -> VERIFIED`) before gaining assignment eligibility or clinical sign-off authority.
- **Physical Resource Inventory, Bed Board & Reception Encounter Registry (`/hospital`):** Verified hospitals configure their own department-scoped **wards, rooms, and physical beds/devices** (`ER_BED`, `ICU_BED`, `OT`, `VENTILATOR`, etc.), track physical readiness & staffing (`OPERATIONAL` vs `CLEANING`/`MAINTENANCE` + `STAFFED`/`UNSTAFFED` + staleness), explicitly bind specific physical beds to accepted referral reservations without double-counting, register referral arrivals and walk-in/temporary unidentified encounters (`EMERGENCY_WALK_IN`), and execute auditable internal patient transfers (`ICU`/`OT` escalation requires an approved physician `ClinicalTransferAuthorization`).
- **Doctor Roster, Clinical Assignments & Specialist Escalation (`/hospital` & `/doctor`):** Hospital Administrators and Coordinators configure doctor designations, schedule validated shifts (`MORNING`, `AFTERNOON`, `NIGHT`, `ON_CALL`, `CUSTOM`), monitor live operational status & internal locations, coordinate eligible initial clinicians across referred and walk-in encounters, and route specialist consultation requests (`ASSIGNMENT_PENDING` when no eligible clinician exists). Physicians acknowledge/start/complete assignments, document & sign versioned `ClinicalAssessment` records, request specialist or senior review with scoped doctor-to-doctor handovers, and approve `ClinicalTransferAuthorization` for ICU/OT movements.

---

## 🧪 Comprehensive Automated Verification Matrix

Every phase and architectural requirement is validated with automated test suites:

```bash
# Execute the entire backend test suite
pytest backend/tests -v
```

```
Complete Firestore Emulator regression, staged-transaction, concurrency, Firestore rules & Ollama RAG/LLM suites (`test_migrations.py` skipped as retired SQL/Alembic suite) + Playwright Chromium E2E acceptance across Admin Console, Family, Patient Emergency, Hospital, and Doctor dashboards with Episode 1 & 2 and backend restart persistence (0 page errors, 0 5xx)
```

- **Frontend Compilation:** `npx tsc --noEmit --noUnusedLocals --noUnusedParameters` & `npm run build` pass with **0 errors** (68 modules).
- **Playwright Chromium E2E:** `python backend/tests/e2e_acceptance_playwright.py` verifies clean-start Firestore CLI bootstrap (`create-admin`), hospital onboarding, emergency coordination, backend restart persistence, and all dashboards across `1440px`, `768px`, and `375px` viewports (**0 horizontal overflow**, **0 page errors**, **0 5xx**).
- **Zero SQL Runtime Dependencies:** SQLAlchemy/SQLite/PostgreSQL runtime dependencies removed; Firestore serves as the sole operational database.
- **Release & Demo Documentation:** See [Demo Runbook](docs/DEMO_RUNBOOK.md), [Demo Scenario](docs/DEMO_SCENARIO.md), [Deployment Guide](docs/DEPLOYMENT.md), [Firebase Setup](docs/FIREBASE_SETUP.md), [Security Report](docs/SECURITY.md), [Test Report](docs/TEST_REPORT.md), and [Release Readiness](docs/RELEASE_READINESS.md).

---

## 🔒 Security & Clinical Governance Highlights

- **Physician-Only Approvals (`require_clinical_authority`):** Administrative accounts (`admin`) cannot approve clinical documents or verify medications. Handover and discharge approvals strictly require active `doctor` credentials.
- **Cross-Patient IDOR Defense:** Enforced multi-tenant isolation ensuring patients cannot enumerate, query, or view medical reports or health vaults of other patients.
- **Multi-Hospital Isolation:** Hospital staff can only modify and attest resources belonging to their assigned facility.
- **Streaming File Whitelist Validation:** Strict file type validation (`.pdf`, `.png`, `.jpg`, `.jpeg`, `.txt`) and 10MB file size limit with streaming chunk inspection to prevent denial-of-service.
- **Prompt Injection Defense:** AI prompt processing remains bounded by deterministic python formatting and immutable clinical governance disclaimers.

---

## 📂 Repository Layout

```
LifeLineAI/
├── .env.example                     # Environment template with native runtime variables
├── PROJECT.md                       # Comprehensive platform architecture & phase documentation
├── README.md                        # Master project documentation & event submission
├── firebase.json                    # Firebase emulator/firestore/storage/hosting manifest
├── firestore.rules                  # Deny-by-default Firestore security rules
├── firestore.indexes.json           # Composite query indexes
├── backend/
│   ├── app/
│   │   ├── main.py                  # FastAPI application entrypoint & health endpoints
│   │   ├── cli.py                   # Operator CLI (`create-admin`) for clean platform bootstrap
│   │   ├── db.py                    # FirestoreSession, FirestoreQuery, savepoints, transaction & uniqueness guards
│   │   ├── models.py                # Named Firestore collection models (zero SQLAlchemy dependencies)
│   │   ├── schemas.py               # Pydantic v2 data validation schemas
│   │   ├── security.py              # JWT authentication, sub-role RBAC & clinical credential dependencies
│   │   ├── routers/                 # 18 modular API controllers (298 /api routes across Patient, Households, Family Care, Onboarding, Staff, Admin, Doctor, Coordination, Hospital, Inventory, Encounters, Referrals, AI, Post-Emergency Continuity)
│   │   └── services/                # 37 domain business-logic, security, upload validation, RAG/AI, scheduling & continuity modules
│   ├── tests/                       # 33 pytest modules + Playwright Chromium E2E acceptance runner (`e2e_acceptance_playwright.py`)
│   └── requirements.txt             # Python dependencies
├── frontend/
│   ├── src/
│   │   ├── pages/                   # Role-specific workspaces (Patient, Doctor, Hospital, Family)
│   │   ├── components/              # Reusable UI widgets, modals, and navigation bars
│   │   └── lib/                     # API client, auth state provider, and WebSockets
│   ├── package.json
│   └── vite.config.ts
└── images/                          # High-resolution platform screenshots
```

---

## 📄 License & Attribution

Developed as an advanced agentic healthcare coordination initiative for academic evaluation and clinical workflow innovation.  
**Core Tagline:** *Move Information Before the Patient, Not After.*  
**Verification Code for Evaluation:** `2J3A5Z`
### Medical document intelligence

In a family member’s Health Vault, choose a document category and enter the report date if you know it. Review source-linked candidates in Extracted Medical Information and use Timeline for chronology or Document Activity for uploads. AI Health Summary shows an extractive profile and, where authorized, recent emergency sharing grants. Reprocess document refreshes the extracted evidence for the selected report.
