# LifeLine AI — Fictional Demonstration Scenario & Presentation Package

> **Notice:** All people, hospitals, registration numbers, and medical documents below are **100% fictional and demonstration-only**. Every operational record must be created manually through supported application interfaces.

---

## 1. Fictional Family & Patient Profiles (**Sharma Family**)

| Member Name | Account Role | Health Profile Type | Governance & Permissions |
|---|---|---|---|
| **Meera Sharma** | None (managed dependent) or Self Patient | `REPRESENTATIVE_MANAGED` Elderly Profile | Explicitly managed by Rajesh Sharma with verified caregiving scopes (`MEDICAL_REPORT_READ`, `EMERGENCY_TRIGGER`, `MEDICATION_REMINDER_READ`). |
| **Rajesh Sharma** | `family` (Household Owner) | Adult Member | Primary caregiver for Meera and guardian of Aarav; cannot access Priya's private medical vault without her explicit `PatientAccessGrant`. |
| **Priya Sharma** | `family` (Adult Member) | `ADULT_SELF` Adult Profile | Owns her personal medical privacy; household membership does not expose her records to Rajesh unless explicitly shared. |
| **Aarav Sharma** | None | `DEPENDENT` Child Profile | Guardian-managed pediatric profile under Sharma Family. |

---

## 2. Fictional Hospitals & Resource Targets

### Hospital A — **Sunrise Multispeciality Hospital** *(Nearby, Zero Usable ER Capacity)*
- **Location:** Central Pune (`18.5204, 73.8567`) — close to incident.
- **Target Resource State (created legitimately via staff & walk-in encounters):**
  - 5 `ER_BED` units: **4 occupied** by active walk-in encounters + **1 marked `UNSTAFFED`** -> **0 usable ER beds**.
  - 2 `ICU_BED` units: **2 occupied** -> **0 usable ICU beds**.
  - `CT_SCANNER`: marked **`MAINTENANCE`** (unavailable).

### Hospital B — **Horizon Advanced Care Hospital** *(Receiving Hospital with Usable Capacity)*
- **Location:** Kothrud / Karve Road (`18.5074, 73.8077`) — slightly farther, operationally ready.
- **Target Resource State:**
  - 6 `ER_BED` units: **2 occupied**, **1 `UNSTAFFED`**, **3 `OPERATIONAL + STAFFED`** -> **3 usable ER beds**.
  - 4 `ICU_BED` units: **2 occupied**, **2 `OPERATIONAL + STAFFED`** -> **2 usable ICU beds**.
  - `CT_SCANNER`: **`OPERATIONAL`**, attested fresh.

---

## 3. Fictional Staff & Doctor Accounts

| Institutional Role | Fictional Identity | Platform Workflow |
|---|---|---|
| Platform Administrator | Operator CLI Account | `python -m backend.app.cli create-admin` |
| Hospital Administrator | **Anil Verma** | Auto-promoted upon `/admin` approval of onboarding application |
| Receptionist | **Sneha Patil** | Single-use staff invite accepted at `/hospital/accept-invite` (`RECEPTIONIST`) |
| Resource Manager | **Karan Deshmukh** | Single-use invite (`RESOURCE_MANAGER`) |
| Emergency Coordinator | **Neha Joshi** | Single-use invite (`EMERGENCY_COORDINATOR`) |
| Junior Emergency Doctor | **Dr. Aditya Rao** | Invite (`DOCTOR`) + NMC cert verified on `/admin` (`JUNIOR_DOCTOR`) |
| Senior Specialist | **Dr. Kavita Mehta** | Invite (`DOCTOR`) + NMC cert verified on `/admin` (`SENIOR_SPECIALIST`) |

---

## 4. Fictional Demonstration Document Templates *(Watermark All Copies)*

Create local `.txt` or `.pdf`/image files in an isolated folder (never commit real PHI):

1. `01_meera_allergy_penicillin.txt` — *FICTIONAL DEMO ONLY*  
   `[FICTIONAL DEMO DOCUMENT] Patient: Meera Sharma | Documented Allergy: Severe Penicillin allergy causing acute anaphylaxis and urticaria (Dr. S. Kulkarni, Date: 2024-03-14).`
2. `02_meera_diabetes_hypertension.txt` — *FICTIONAL DEMO ONLY*  
   `[FICTIONAL DEMO DOCUMENT] Consultation Note (2025-08-20): Type 2 Diabetes Mellitus, Essential Hypertension. Current Meds: Metformin 500mg BID, Amlodipine 5mg OD.`
3. `03_meera_prior_discharge.txt` — *FICTIONAL DEMO ONLY*  
   `[FICTIONAL DEMO DOCUMENT] Prior Discharge Summary (2025-11-05): Evaluated for mild hypoglycemic episode. Discharged stable; advised strict morning glucose check.`
4. Current episode emergency note / discharge card (uploaded or authored during Episode 1).

---

## 5. Narratives & Observation Examples

- **Episode 1 Trigger:** Dizziness followed by a fall at home (~10 minutes before SOS). Family reports suspicion of low blood pressure. AI preserves `"family suspects"` separately from clinician-signed observations (`"Alert, BP 102/68, minor scalp abrasion, CT ordered"`).
- **Episode 2 Trigger (Longitudinal Demo):** Recurrent chest discomfort & dizziness 2 weeks later. AI retrieves Episode 1 verified admission/discharge outcome, Penicillin allergy citation, and separates discontinued pre-admission meds from active reconciled meds.

---

## 6. Presentation Sequences

### Standard Flow (15–20 Minutes)
1. **Minutes 0–3 — Privacy & Clean Start:** Explain clean Firestore baseline (`RuntimeModeBadge`), Sharma Family isolation (Priya vs Rajesh), Meera's dependent vault, OCR + 768-d Nomic embeddings, and medication reminders.
2. **Minutes 3–7 — Pre-Arrival Intelligence & Capacity Honesty:** Trigger SOS for Meera -> submit dizziness/fall incident -> compare Sunrise (`0 usable ER beds`) vs Horizon (`3 usable ER beds`) -> grant scoped sharing -> submit Pre-Arrival Request.
3. **Minutes 7–12 — Hospital Reception & Six-Agent Clinical Review:** Coordinator Neha accepts referral (atomic reservation) -> Sneha confirms arrival & allocates ER bed -> Dr. Aditya Rao acknowledges & signs initial assessment -> escalates consultation to Dr. Kavita Mehta -> inspect `gemma3:1b` cited AI draft & approve handover.
4. **Minutes 12–16 — Post-Emergency Continuity:** ADMITTED (bed stays `OCCUPIED`) -> later DISCHARGED (bed moves to `CLEANING`) -> approve Discharge Summary -> Medication Reconciliation pauses old reminder & starts new schedule -> Follow-Up appointment in `/family`.
5. **Minutes 16–20 — Episode 2 Longitudinal Intelligence:** Trigger second SOS -> verify Episode 1 approved summary & allergy provenance retrieved immediately + live sharing revocation test (`403`).

### Condensed Flow (7–8 Minutes)
1. **Family Vault (1.5m):** Show Meera's allergies/reports + trigger SOS from `/family`.
2. **Hospital Comparison & Pre-Arrival (2m):** Contrast Sunrise (0 usable) vs Horizon (3 usable), share scope & accept referral.
3. **Doctor Intelligence & Citations (2m):** Show Junior -> Senior Doctor review + `gemma3:1b` Non-Diagnostic Context with clicked citations & handover approval.
4. **Continuity -> Episode 2 (2m):** Discharge approval + reminder sync -> Episode 2 SOS retrieving Episode 1 history cleanly.
