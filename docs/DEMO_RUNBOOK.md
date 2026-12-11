# LifeLine AI — Reproducible Manual Demonstration & Operator Runbook

> **Core Principle:** *Move Information Before the Patient, Not After.*  
> **Operational Database:** Google Cloud Firestore. Zero SQLite, PostgreSQL, SQLAlchemy, Alembic, or Docker required.

---

## 1. Startup

Follow [Firebase setup](FIREBASE_SETUP.md) for Cloud Firestore credentials and native startup. Read-only walkthroughs can use the existing records. The following write-oriented walkthrough is intended for a separately authorized empty cloud test project.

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

## 6. Demonstration data retention

Integration runners require an empty, dedicated cloud test database and leave its records available for inspection. There is no database reset command.

## Document intelligence walkthrough

Use a separately authorized cloud test project. Open a family member’s Health Vault, select Medical History and upload a synthetic report with dated entries across several pages. Check the medical extraction status, inspect each excerpt under Extracted Medical Information, and verify chronology under Timeline. Use Document Activity to inspect uploads. Submit the same file again to exercise the duplicate response. Reprocess the selected report to refresh derived evidence without creating another upload. Compare the AI Health Summary with the source-based timeline for that member.
In the Health Vault, use **Reprocess document** to queue a selected report. The card displays queued, running and terminal states. A category correction takes effect after successful processing. An actual image-only PDF requires Tesseract, Poppler and the Python requirements.
## Presentation path

1. Open **Family Dashboard**, select the family member, and choose **SOS for [member name]**. The app opens that member's emergency workspace. Incident details are optional.
2. Select one verified hospital. Check any reported emergency, ICU and general bed capacity, its freshness, and the travel source. Missing capacity appears as **Not reported**. If sharing protected medical information, review the consent-filtered packet before sending.
3. Choose **Notify Hospital & Start Journey**. Open directions when coordinates are available. The workspace shows request submission, hospital acceptance, confirmed reservation, and patient arrival as distinct events. Call local emergency services directly when urgent assistance is needed.

The read-only presentation check found no verified hospitals, resource inventory, or emergency cases in the live database. Use existing authorized records to demonstrate the Family Health Vault and Timeline. A live hospital-to-doctor walkthrough requires a verified participating hospital, current staffed capacity, authorized staff, and explicit authorization for a fictional case. Browser fixtures do not establish live referral or allocation behavior.

### Hospital Coordinate Configuration Prerequisite (Phase 01 Map Discovery)
To make a verified hospital appear on the Patient Emergency Map (`/patient/emergency/:caseId`) and compute road routing (`Geoapify Routing` / `OSRM`), a Hospital Administrator must set valid `city`, `lat`, and `lng` values under `/hospital` -> **Edit Profile Information**, ensure institutional onboarding verification is `VERIFIED` (`ACTIVE`) via `/admin`, and attest current resource capacity under `/hospital` -> **Resources**.

### Live Demonstration Flow (Phase 02)
1. Configure a Bharati Vidyapeeth-themed demo hospital and one secondary demo hospital via `/hospital/apply`, approve both via `/admin`, add `city`/`lat`/`lng` under `/hospital` -> **Profile**, and attest `ER_BED` / `ICU_BED` capacity.
2. On `/patient/emergency/:caseId`, select the desired hospital -> enable live location sharing -> click **Notify Hospital & Start Journey** (single-click idempotent submission).
3. Monitor active tracking (`watchPosition` or the clearly labeled `Academic Testing: Simulated Geolocation Step` helper), test **Pause Tracking** / **Switch Destination**, inspect the hospital's **`INCOMING EMERGENCY ALERTS`** banner, **Incoming Journey Map**, and **Medical Brief (`A`–`H`)**, then complete **Accept & Reserve Bed** -> **Confirm Arrival** -> existing **Doctor Dashboard** clinical assignment and consultation workflow.
## Two-hospital provisioning dry run

No demonstration records were created by this check. A bounded live read against the default Cloud Firestore database returned two hospital records, zero resource records, and zero referral records. The counts do not establish that either hospital is approved for this demonstration.

| Proposed institution | Usable emergency beds | Usable ICU beds | Usable general beds | Usable ventilators |
| --- | ---: | ---: | ---: | ---: |
| Siddhi Hospital — Academic Demo | 0 | 0 | 2 | 0 |
| Bharati Hospital — Academic Demo | 3 | 2 | 8 | 2 |

These are proposed fictional capacities. Provisioning requires approved addresses and coordinates, identified coordinator accounts, identified junior and senior doctor accounts for Bharati, and explicit authorization for live changes. Match existing applications and memberships first. Use the institutional approval, staffing, inventory, and readiness attestation workflows. No synthetic admissions are needed to show reduced readiness.

The Hospital Dashboard exposes a selected-case incoming map after a referral is opened. An authorization or fetch failure clears the displayed location. GPS events update the selected map without refetching the resource inventory or referral inbox. The dashed line is a straight-line indicator. Physical arrival still requires explicit confirmation by staff.
