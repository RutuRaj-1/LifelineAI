# LifeLine AI — API Reference

Base URL: `/api` (interactive Swagger UI at `/docs`, ReDoc at `/redoc` when the backend is running).
Auth: `Authorization: Bearer <token>` (JWT from `/auth/login` or `/auth/register`).

## Authentication
| Method | Path | Auth | Notes |
|---|---|---|---|
| POST | `/auth/register` | — | `role`: `patient`, `family`, or `applicant` (legacy `family_code` rejected 400; `admin`/`hospital`/`doctor` rejected 422) |
| POST | `/auth/login` | — | Returns `{ access_token, user }` |
| GET | `/auth/me` | any | Current user + role-specific ids |

## Patient & Reports
| Method | Path | Auth | Notes |
|---|---|---|---|
| GET | `/patient/me` | patient | Own self-owned profile |
| GET | `/patient/health-vault` | patient, family | `?patient_id=` (scoped by `PROFILE_READ`; reports/facts filtered by granular grants) |
| GET/POST/PATCH/DELETE | `/patient/clinical-facts` | patient, family | `?patient_id=` (`CLINICAL_FACT_READ` / `CLINICAL_FACT_MANAGE`; caregiver edits record `FAMILY_REPORTED` unverified provenance) |
| GET | `/patient/{id}` | scoped / clinical | Requires `PROFILE_READ` grant or active emergency clinical access |
| PUT | `/patient/{id}` | patient, family | Requires `PROFILE_EDIT` scope |
| POST | `/report/upload` | patient, family | multipart: `file`, `title`, `report_type`, `report_date?`, `patient_id?` (`MEDICAL_REPORT_UPLOAD`); runs OCR (`TEXT_READ`, `PDF_TEXT`, `TESSERACT_OCR`/`DOCTR_OCR`) + SHA-256 dedup + `MedicalDocumentChunk` indexing |
| GET | `/patient/medical-reports/{id}/processing` | medical report read | Inspect `processing_status`, `extraction_method`, `page_count`, `chunk_count`, `source_version`, `processing_error` |
| POST | `/patient/medical-reports/{id}/retry-processing` | medical report manage | Authorized retry re-extracting and re-indexing document chunks |
| GET | `/report/patient/{id}` | scoped / clinical | Requires `MEDICAL_REPORT_READ` scope or clinical emergency access |
| GET | `/report/{id}` | scoped / clinical | Metadata + extracted text (`MEDICAL_REPORT_READ`) |
| GET | `/report/{id}/file` | scoped / clinical | Original file (`MEDICAL_REPORT_READ`, or signed URL on Firebase) |

## Households, Health Identities & Caregiver Access
| Method | Path | Auth | Notes |
|---|---|---|---|
| POST/GET | `/households` | patient, family, admin | Create or list caller's households |
| GET/PATCH | `/households/{id}` | active member / owner | Household workspace & non-clinical member directory (`OWNER` required to edit) |
| POST | `/households/{id}/ownership-transfer` | owner | Transfer household `OWNER` role to active member |
| POST/DELETE | `/households/{id}/members/self`, `/{member_id}` | member / owner | Attach self profile or remove member |
| POST/GET | `/households/{id}/invitations` | owner / member | Create expiring single-use SHA-256 token invite (`token_hash` never returned on list) |
| GET | `/household-invitations/pending` | patient, family | List pending invitations addressed to caller email |
| POST | `/household-invitations/accept` | patient, family | Accept single-use invite token (no automatic medical data access granted) |
| POST | `/household-invitations/decline`, `/{id}/revoke` | invitee / owner | Decline or revoke pending invitation |
| GET/POST | `/health-profiles`, `/health-profiles/self` | patient, family | List accessible health profiles + granted scopes; create personal self profile |
| POST | `/households/{id}/dependents` | member | Create non-account dependent/representative profile (`acknowledge_authority=true` required) |
| GET/PATCH | `/health-profiles/{patient_id}` | scoped (`PROFILE_READ`/`EDIT`) | Read/update individual profile metadata |
| GET/POST | `/health-profiles/{patient_id}/caregivers`, `/caregiver-requests` | consent owner / member | View caregiver list or request scoped caregiver access |
| POST | `/caregiver-requests/{id}/approve`, `/reject` | consent authority | Self-owner or representative manager approves/rejects (household ownership alone rejected 403) |
| GET/POST | `/health-profiles/{patient_id}/access-grants` | consent authority | View or directly grant action-scoped permissions with optional expiry |
| PATCH/POST | `/access-grants/{id}`, `/revoke` | consent authority | Modify expiry or revoke grant immediately (live WS + REST cutoff) |
| GET | `/health-profiles/{patient_id}/consent-history`, `/audit-events` | consent authority | Inspect append-only consent ledger and non-PHI audit events |
| GET | `/access-scopes` | any | List implemented & reserved future scope catalogs |

## Family Dashboard & Everyday Care Management
| Method | Path | Auth | Notes |
|---|---|---|---|
| GET | `/households/{id}/care-overview` | active household member | Permission-filtered upcoming reminders, appointments, tasks & member directory |
| GET | `/health-profiles/{patient_id}/overview` | any active scope on profile | Strictly scope-filtered counts & upcoming care items |
| GET/POST | `/health-profiles/{patient_id}/prescriptions` | `PRESCRIPTION_READ` / `MANAGE` | Personal, document, fact, or verified med-rec linked prescription records |
| PATCH | `/prescriptions/{id}` | `PRESCRIPTION_MANAGE` | Archive/stop/edit personal notes (`403` on clinician-verified dosage edits) |
| GET/POST | `/health-profiles/{patient_id}/medication-reminders` | `MEDICATION_REMINDER_READ` / `MANAGE` | Timezone-aware (`ONCE`/`DAILY`/`WEEKDAYS`), multi-time persistent schedules |
| PATCH/POST | `/medication-reminders/{id}`, `/{pause,resume,cancel}` | `MEDICATION_REMINDER_MANAGE` | Update or transition schedule lifecycle safely |
| GET | `/health-profiles/{patient_id}/reminder-occurrences` | `MEDICATION_REMINDER_READ` | Materialized UTC-anchored reminder occurrences |
| POST | `/reminder-occurrences/{id}/acknowledge`, `/skip` | `MEDICATION_REMINDER_ACKNOWLEDGE` | Records `TAKEN_REPORTED` vs `DISMISSED` vs `SKIPPED` with actor/timestamp |
| GET/POST | `/health-profiles/{patient_id}/care-notes` | `CARE_NOTE_READ` / `MANAGE` | Author-attributed personal/caregiver notes (`PRIVATE_AUTHOR` \| `SHARED_CAREGIVERS`) |
| PATCH/DELETE | `/care-notes/{id}` | `CARE_NOTE_MANAGE` | Edit or archive care note (author-checked for private notes) |
| GET/POST | `/health-profiles/{patient_id}/care-tasks` | `CARE_TASK_READ` / `MANAGE` | Shared caregiving tasks with assignee scope validation & overdue indicator |
| PATCH/POST | `/care-tasks/{id}`, `/{id}/complete` | `CARE_TASK_MANAGE` / `COMPLETE` | Update task or mark completed with actor attribution |
| GET/POST | `/health-profiles/{patient_id}/appointments` | `APPOINTMENT_READ` / `MANAGE` | Personal & `FollowUpPlan`-linked schedules (`409` on duplicate follow-up link) |
| PATCH | `/appointments/{id}` | `APPOINTMENT_MANAGE` | Reschedule, complete, or cancel appointment cleanly |

## Emergency
| Method | Path | Auth | Notes |
|---|---|---|---|
| POST | `/emergency` | patient, family, doctor, admin | Initiates unassigned SOS (`CREATED`) + triggers information-only AI brief |
| POST | `/emergency/sos` | patient, family, doctor, admin | Idempotent SOS initiation (`CREATED`, `hospital_id=None`, `doctor_id=None`) |
| GET | `/emergency/active` | patient, family | Current active case, or `null` |
| GET | `/emergency/{id}` | case-access checked | Full case (family view omits symptoms/AI summary) |
| GET | `/emergency/{id}/timeline` | case-access checked | Ordered activity log |
| PATCH/PUT | `/emergency/{id}/location` | patient, family, clinician, admin | Explicit GPS or manual location ping with subject/source audit (`EmergencyLocationUpdate`) |
| GET | `/emergency/{id}/workspace` | patient, family (`EMERGENCY_STATUS_READ`) | Unified emergency dashboard state (scope-gated context, incidents, sharing, milestones, EMS notice) |
| GET | `/emergency/{id}/hospital-discovery` | patient, family, clinician, admin | Nearby `VERIFIED` + `ACTIVE` hospitals with real distance (when coords exist) & readiness |
| GET | `/emergency/{id}/travel-estimate` | patient, family, clinician, admin | Honest `ROUTE_DISTANCE` / `STRAIGHT_LINE_DISTANCE` / `UNAVAILABLE` distance & ETA (`?hospital_id=`) |
| POST/GET | `/emergency/{id}/incidents/audio`, `/{inc_id}/audio` | `INCIDENT_REPORT_CREATE` / share grant | Private voice incident upload & playback with honest transcription provenance |
| GET/POST | `/emergency/{id}/information-sharing`, `/{grant_id}/revoke` | `EMERGENCY_INFORMATION_SHARE` | Recipient-hospital category/report sharing grants & immediate revocation |
| POST | `/emergency/{id}/prearrival-requests`, `/{rid}/cancel`, `/{rid}/clarify` | `EMERGENCY_TRIGGER` / caregiver | Patient/caregiver pre-arrival requests (`GENERAL_EMERGENCY` supported), clarify reply & cancel |
| GET | `/emergency/{id}/referrals` | patient, family, clinician, hospital, admin | Role-aware referral / pre-arrival request status timeline |
| POST | `/emergency/{id}/status` | case-access checked | Enforces canonical emergency state transition matrix |
| POST | `/emergency/{id}/arrival` | receiving hospital | Confirms physical patient arrival & consumes reservation hold atomically |
| POST | `/emergency/{id}/checklist` | doctor, hospital (case-scoped) | `{ index, done }` |
| POST | `/emergency/{id}/complete` | doctor, hospital, admin (case-scoped) | Closes case, releases unconsumed reservation holds |

## Doctor
| Method | Path | Auth | Notes |
|---|---|---|---|
| GET | `/doctors` | hospital, doctor | `?hospital_id=&specialty=&only_verified=true` (affiliated verified doctors) |
| POST | `/doctor/assign` | `DOCTOR_ASSIGNMENT_COORDINATE` | Delegates through `doctor_assignment_service` creating auditable `DoctorAssignment` + primary projection |
| GET | `/doctor/cases` | doctor | Cases with primary `doctor_id`, active `DoctorAssignment` / `SpecialistConsultationRequest`, or `EmergencyCaseAccessGrant` |
| PATCH | `/hospital/doctors/{doctor_id}/designation` | `DOCTOR_ROSTER_MANAGE` | Assign reviewed clinical designation & department |
| GET/POST/PATCH | `/hospital/doctor-roster`, `/doctors/{id}/shifts`, `/doctor-shifts/{id}`, `/doctor/shifts` | `DOCTOR_ROSTER_READ` / `MANAGE` | Daily/weekly doctor shifts with TZ, overnight & overlap guards |
| GET/PATCH | `/hospital/doctor-availability`, `/doctors/{id}/availability`, `/doctor/availability` | `DOCTOR_AVAILABILITY_READ` / `MANAGE` | Authoritative clinician status (`AVAILABLE`, `ON_CALL`, `IN_PROCEDURE`, etc.) & location |
| GET/POST | `/hospital/doctor-assignments`, `/{id}/cancel`, `/doctor/assignments/*` | `DOCTOR_ASSIGNMENT_*` | Initial & specialty assignment lifecycle (`acknowledge`, `decline`, `start`, `complete`) |
| GET/POST/PATCH | `/encounters/{id}/assessments`, `/clinical-assessments/{id}`, `/sign`, `/amend` | `CLINICAL_ASSESSMENT_*` | Clinician-authored assessments (`DRAFT -> SIGNED -> SUPERSEDED/AMENDED`) |
| GET/POST | `/encounters/{id}/consultations`, `/hospital/consultation-requests/*`, `/doctor/consultations`, `/consultations/{id}/*` | `SPECIALIST_CONSULTATION_*` | Junior-to-senior & specialist review, eligibility evaluation, scoped handover (`/handover`), & completion |
| GET/POST | `/encounters/{id}/transfer-authorizations`, `/transfer-authorizations/{id}/revoke` | `CLINICAL_TRANSFER_AUTHORIZE` | Explicit physician approval (`APPROVED -> CONSUMED | REVOKED | EXPIRED`) required for ICU/OT escalation |
| POST/GET | `/emergency/{id}/clinician-access` | patient/caregiver/admin | Grant or inspect explicit pre-hospital clinician case access (`EmergencyCaseAccessGrant`) |
| POST | `/emergency/{id}/clinician-access/{grant_id}/revoke` | grantor/owner/admin | Immediately revoke pre-hospital clinician case access |

## Post-Emergency Continuity, Outcomes, Discharges & Follow-Up
| Method | Path | Auth | Notes |
|---|---|---|---|
| POST/PATCH/GET | `/emergency/{id}/outcome` | case-scoped clinical/hospital (`not admin`) | Record/amend `DISCHARGED \| ADMITTED \| TRANSFERRED \| ...` (`ADMITTED` preserves active `PatientEncounter` & occupied bed; planned `TRANSFERRED` preserves occupied bed until `confirm_physical_departure=true`; `DISCHARGED` releases occupied bed to `CLEANING`) |
| POST | `/emergency/{id}/outcome/{oid}/verify` | `require_clinical_authority` | Attending physician sign-off upgrading staff outcome to `CLINICIAN_VERIFIED` |
| POST/GET | `/emergency/{id}/discharge-documents` | case-scoped clinical/hospital / `CARE_CONTINUITY_READ` | Prompt 09 OCR + `MedicalDocumentChunk` ingestion (`FAILED` honest error reporting) + draft synthesis |
| POST/GET | `/emergency/{id}/discharge-summary/generate`, `/discharge-summary` | case-scoped / `CARE_CONTINUITY_READ` | Synthesize 12-section evidence-grounded non-diagnostic draft (`PENDING_REVIEW`) |
| POST | `/emergency/{id}/discharge-summary/{sid}/approve`, `/reject` | `require_clinical_authority` | Physician gate enforcing single `is_current_approved=True`, `PatientClinicalFact` sync & stale AI draft invalidation |
| POST/GET | `/emergency/{id}/medication-reconciliation` | case-scoped / `CARE_CONTINUITY_READ` | `CONTINUE \| START \| STOP \| CHANGE` entries (`UNVERIFIED` unless physician-authored) |
| POST | `/emergency/{id}/medication-reconciliation/{mid}/verify` | `require_clinical_authority` | Syncs verified `PrescriptionRecord`, `PatientClinicalFact`, `MedicationReminderSchedule` (`STOP`/`CHANGE` pauses obsolete schedules & cancels future `SCHEDULED`/`DUE` occurrences) |
| POST/GET | `/emergency/{id}/follow-ups` | case-scoped / `CARE_CONTINUITY_READ` | Create/inspect structured follow-up plans (`409` on duplicate) |
| PATCH | `/follow-ups/{fid}` | `APPOINTMENT_MANAGE` / case clinical | Family schedules appointments (`APPOINTMENT_MANAGE` only); only hospital/doctor finalizes `COMPLETED` |
| GET | `/patient/health-timeline` | `HEALTH_TIMELINE_READ` | Unified timeline (`ALL`, `ADMISSIONS_DISCHARGES`, `EMERGENCIES`, `MEDICATIONS`, `FOLLOW_UPS`, `REPORTS`, `PERSONAL_CARE`) |
| GET | `/patient/emergency-history`, `/discharge-summaries`, `/medication-reconciliation`, `/follow-ups` | `CARE_CONTINUITY_READ` (`?patient_id=`) | Scoped longitudinal patient & caregiver continuity views |

## Hospital
| Method | Path | Auth | Notes |
|---|---|---|---|
| GET | `/hospital/resources` | hospital, doctor | Usable capacity (`staffed - occupied - maintenance - holds`), `tracking_mode`, `cleaning_count`, freshness, status |
| PATCH | `/hospital/resources/{id}/tracking-mode` | `RESOURCE_CONFIGURE` | Explicitly switch `AGGREGATE_ONLY` <-> `UNIT_TRACKED` (blocks `409` on active holds/allocations) |
| POST | `/hospital/reserve` | hospital | `{ case_id, resource_type }` -> delegates to `resource_service` (requires accepted referral) |
| GET/POST/PATCH | `/hospital/wards`, `/wards/{id}` | `PHYSICAL_RESOURCE_READ` / `WARD_MANAGE` | Create/manage department-scoped wards (`ACTIVE`, `LIMITED`, `CLOSED`, `ARCHIVED`) |
| GET/POST/PATCH | `/hospital/rooms`, `/rooms/{id}` | `PHYSICAL_RESOURCE_READ` / `ROOM_MANAGE` | Create/manage ward-scoped rooms & bays (`BAY`, `ICU_POD`, `ISOLATION`, etc.) |
| GET/POST/PATCH/DEL | `/hospital/physical-resources`, `/{id}` | `PHYSICAL_RESOURCE_READ` / `MANAGE` | Individual beds/OTs/devices with `Available/Reserved/Occupied/Cleaning/Maintenance/Unstaffed/Unavailable` derived state & archive guard (`409` if occupied/reserved) |
| POST/GET | `/hospital/physical-resources/{id}/attest`, `/history` | `PHYSICAL_RESOURCE_ATTEST` / `READ` | Attest physical readiness & staffing + append-only audit trail |
| GET/POST | `/hospital/allocations`, `/allocations/{id}/occupy`, `/reassign`, `/release` | `PHYSICAL_RESOURCE_READ` / `BED_ASSIGN` / `BED_RELEASE` | Atomic single-winner bed reservation, arrival occupancy, atomic reassignment, and `CLEANING`/`MAINTENANCE` turnaround release |
| GET/POST | `/hospital/encounters`, `/{id}/register` | `ENCOUNTER_READ_OPERATIONAL` / `ENCOUNTER_REGISTER` | Reception registry (pre-arrival referral, linked walk-in, temporary unidentified + identity reconciliation) |
| POST/GET | `/hospital/encounters/{id}/transfer`, `/{id}/movements` | `ENCOUNTER_MOVEMENT_COORDINATE` / `ENCOUNTER_READ_OPERATIONAL` | Auditable internal movement across departments/wards/rooms/beds (`ICU`/`OT` escalation requires active `VERIFIED` physician auth) |
| GET | `/hospital/queue` | hospital | Active accepted cases, priority-sorted (includes operational `encounter` summary) |
| POST | `/hospital/cases/{id}/arrival`, `/handover/acknowledge` | `ARRIVAL_CONFIRM` | Confirm physical patient arrival (idempotently advances `PatientEncounter`) or acknowledge clinical handover |

## Institutional Onboarding, Verification & Staff Access
| Method | Path | Auth | Notes |
|---|---|---|---|
| POST | `/institution-onboarding/applications` | optional / `applicant` | Start onboarding `DRAFT` (unauthenticated creates restricted `applicant` account) |
| GET/PATCH | `/institution-onboarding/applications/{id}` | applicant owner / `admin` | View or update `DRAFT`/`CLARIFICATION_REQUIRED`/`REJECTED` application |
| POST | `/institution-onboarding/applications/{id}/documents` | applicant owner | Upload isolated verification evidence (`REGISTRATION_CERTIFICATE`, `CLINICAL_LICENSE`, etc.) |
| GET | `/institution-onboarding/documents/{id}/download` | applicant owner / `admin` | Authenticated private verification document download |
| POST | `/institution-onboarding/applications/{id}/submit`, `/clarification-response`, `/withdraw` | applicant owner | Submit for verification, answer admin clarification, or withdraw |
| GET/POST | `/hospital/staff`, `/invitations` | `HOSPITAL_ADMIN` | Directory & single-use expiring SHA-256 staff invitations |
| POST | `/hospital/staff/invitations/accept` | invited user / new account | Redeem invitation token to activate `HospitalStaffMembership` |
| PATCH/POST | `/hospital/staff/{id}/role`, `/suspend`, `/restore`, `/revoke` | `HOSPITAL_ADMIN` | Update sub-role, suspend/restore, or permanently revoke (guards last admin) |
| GET/POST | `/doctor/credentials` | `doctor` | Inspect or submit medical registration & license evidence (`PENDING_REVIEW`) |
| GET/POST | `/admin/onboarding-applications/*`, `/hospitals/{id}/suspend`, `/restore` | `admin` | Start review, request clarification, approve, reject, suspend, or restore hospitals |
| GET/POST | `/admin/doctor-credentials/*`, `/verification-events` | `admin` | Verify/reject/suspend physician credentials & inspect immutable audit log |

## AI (Six-Agent Evidence-Grounded Intelligence)
| Method | Path | Auth | Notes |
|---|---|---|---|
| POST | `/ai/summary` | consent-checked, not family | Backward-compatible patient-isolated RAG summary (`{ patient_id, reported? }`) |
| POST | `/ai/recommend` | case-access checked, not family | Read-only non-binding specialty recommendation (`{ case_id }` or `{ emergency_type }`) |
| POST | `/ai/context/generate` | scoped patient/caregiver/doctor/hospital (not admin) | Orchestrate Six-Agent synthesis (`CASE_SUMMARY`, `INCIDENT_REFRESH`, `HANDOVER_DRAFT`, `CONSULTATION_PACKET`, `HOSPITAL_PREARRIVAL`) returning `AiIntelligenceTask` + versioned `AiContextDraft` (Sections A–F) |
| GET | `/ai/tasks/{task_id}` | scoped requester / patient / case | Track `QUEUED \| RUNNING \| COMPLETED \| FAILED \| CANCELLED`, `generation_mode`, `validation_status`, `agent_trace` |
| POST | `/ai/tasks/{task_id}/cancel` | requester / consent manager | Cancel queued/running AI intelligence task |
| GET | `/emergency/{case_id}/ai-context` | case/patient/grant scoped (not admin) | Latest `AiIntelligenceTask` + current `AiContextDraft` (restricted family sees gap notice only; candidate hospital restricted to active `HOSPITAL_PREARRIVAL` grant packet) |
| GET | `/emergency/{case_id}/ai-context/history` | clinical case access / report read | Versioned `AiContextDraft` and `AiIntelligenceTask` history |
| GET | `/emergency/{case_id}/ai-evidence/{source_type}/{source_id}` | scoped case/grant/report access | Clickable source evidence inspection (`MEDICAL_REPORT`, `CLINICAL_FACT`, `INCIDENT_REPORT`, `PRESCRIPTION`, `DISCHARGE_SUMMARY`) |
| GET | `/hospital/ai-readiness` | hospital `REFERRAL_REVIEW` | Read-only `HospitalAgent` readiness summary across operational resources |
| GET | `/hospital/cases/{case_id}/ai-prearrival-packet` | hospital `REFERRAL_REVIEW` + active grant or acceptance | Scoped pre-arrival AI packet strictly filtered by `approved_categories` & `approved_report_ids` |
| GET | `/doctor/cases/{case_id}/ai-workspace` | authorized doctor (`can_access_case`) | Comprehensive AI Medical Intelligence Workspace merging Sections A–F, active allergies, medications, prior episodes, `ClinicalAssessment` & `ClinicalHandover` gate |
| POST | `/consultations/{consultation_id}/ai-packet` | participating doctor (`requesting_doctor` or `assigned_doctor`) | `DoctorAgent` consultation handover AI draft |

## Notifications
| Method | Path | Auth | Notes |
|---|---|---|---|
| GET | `/notifications` | any | `?unread_only=true` |
| POST | `/notifications/{id}/read` | any | Mark read |

## Health & Capabilities
| Method | Path | Auth | Notes |
|---|---|---|---|
| GET | `/health`, `/api/health` | — | Verifies DB connectivity, writable `upload_dir` storage (`storage: "ready"`), and honest runtime `capabilities` (`ai_provider`, `maps`: `geoapify_routing \| google_distance_matrix \| haversine_fallback`, `storage_backend`, `sms_push`) without secrets |
| GET | `/api/maps/geocode` | `current_user` | `?q=` — resolves free-text address via Geoapify Geocoding API without exposing API keys client-side |

## WebSocket
`GET /ws?token=<jwt>` — role- and live-scope-checked domain events emitted strictly **after** DB commit: `EMERGENCY_INITIATED`, `SummaryGenerated`, `INCIDENT_REPORT_RECEIVED`, `REFERRAL_DISPATCHED`, `REFERRAL_ACCEPTED`, `REFERRAL_DECLINED`, `REFERRAL_CANCELLED`, `RESOURCE_STATUS_UPDATED`, `PHYSICAL_RESOURCE_UNIT_UPDATED`, `BED_ALLOCATION_UPDATED`, `ENCOUNTER_UPDATED`, `PATIENT_MOVED`, `DOCTOR_SHIFT_UPDATED`, `DOCTOR_AVAILABILITY_UPDATED`, `DOCTOR_ASSIGNMENT_CREATED`, `DOCTOR_ASSIGNMENT_ACKNOWLEDGED`, `DOCTOR_ASSIGNMENT_DECLINED`, `DOCTOR_ASSIGNMENT_STARTED`, `DOCTOR_ASSIGNMENT_COMPLETED`, `CLINICAL_ASSESSMENT_SIGNED`, `SPECIALIST_CONSULTATION_REQUESTED`, `SPECIALIST_CONSULTATION_ASSIGNED`, `SPECIALIST_CONSULTATION_ACKNOWLEDGED`, `SPECIALIST_CONSULTATION_COMPLETED`, `CLINICAL_TRANSFER_AUTHORIZED`, `DoctorAssigned`, `PATIENT_ARRIVED`, `HANDOVER_GENERATED`, `HANDOVER_APPROVED`, `EMERGENCY_COMPLETED`, `PRESCRIPTION_RECORDED`, `PRESCRIPTION_UPDATED`, `MEDICATION_REMINDER_CREATED`, `MEDICATION_REMINDER_DUE`, `MEDICATION_REMINDER_UPDATED`, `MEDICATION_REMINDER_ACKNOWLEDGED`, `APPOINTMENT_CREATED`, `APPOINTMENT_UPDATED`, `CARE_NOTE_UPDATED`, `CARE_TASK_ASSIGNED`, `CARE_TASK_UPDATED`, `CARE_TASK_COMPLETED`.
Each frame carries ids only (`case_id`, `patient_id`, `hospital_id`, `status`); clients re-fetch the relevant
REST endpoint, which re-applies permission checks server-side.

## Emergency status flow
```
CREATED ─▶ [INTAKE_IN_PROGRESS / COORDINATION_ACTIVE] ─▶ REFERRAL_IN_PROGRESS ─▶ ACCEPTED ─▶ [IN_TRANSIT] ─▶ ARRIVED ─▶ [HANDOVER_COMPLETED] ─▶ COMPLETED
```
*(Legacy status values `INITIATED`, `PATIENT_IDENTIFIED`, `SUMMARY_GENERATED`, `DOCTOR_ASSIGNED`, `ROOM_RESERVED`, and `PATIENT_ARRIVED` remain recognized read-only for backward compatibility.)*
## Document intelligence endpoints

- `POST /api/report/upload` accepts canonical categories and recognized legacy aliases. It returns HTTP 409 for duplicate content within the selected patient profile. An optional report date is normalized to ISO day precision.
- `GET /api/patient/health-timeline` accepts `sort=newest|oldest`. Use `category=DOCUMENTS` for upload activity. Extracted entries return source report and page metadata with dates at their recorded precision.
- `GET /api/patient/document-health-summary?patient_id=…` returns a bounded extractive evidence view and recent authorized sharing-grant metadata when the caller has both emergency status and sharing scopes.
- `POST /api/patient/document-events/{event_id}/review?patient_id=…` requires report read and clinical fact management. It records transcription confirmation, a title correction, rejection or a conflict flag.
- `POST /api/patient/medical-reports/{report_id}/retry-processing` accepts an optional `report_type` for an explicit category correction during reprocessing.
## Runtime health

`GET /api/health` returns the result of a bounded authenticated Firestore read, the configured project, database mode, local Ollama availability, embedding provider, storage readiness and background worker status. WebSocket connectivity is displayed separately.
Append `?background=true` to the selected-report retry endpoint to queue reprocessing. The report response carries the background task state. The compatibility route remains synchronous when the query parameter is absent.

## Emergency Map Discovery, Routing & Brief Extensions
- `GET /api/emergency/{case_id}/hospital-discovery`: Supports optional `radius_km`, `city`, `capability`, `resource_type`, and `limit`. Evaluates `FUNCTIONAL`, `ACTIVE`, and `LIMITED` resources and returns per-hospital `verification_status`, `operational_status`, `last_verified_at`, `oxygen_units_usable`, `staffing_readiness`, `ranking_labels`, and resource breakdown (`occupied_count`, `active_holds`, `cleaning_count`, `maintenance_count`).
- `GET /api/emergency/{case_id}/travel-estimate?hospital_id=...`: Computes coordinates-only routing via Geoapify (`GEOAPIFY_ROUTING`), configurable OSRM (`OSRM_ROUTING`), or Google Distance Matrix, returning `route_geometry` (`[lat, lng][]`), `routing_provider`, `calculated_at`, and `route_error`, or falling back honestly to `STRAIGHT_LINE_DISTANCE` / `UNAVAILABLE`.
- `GET /api/emergency/{case_id}/workspace`: Returns `SUSPECTED`/`REPORTED`/`HISTORICAL`/`RESOLVED` clinical facts (with `clinical_status`), `STOPPED` medications (with `status`), active (non-`SUPERSEDED`) report references, and 10 granular emergency milestones (`SOS_CREATED` through `DOCTOR_ASSIGNED`).

## Phase 02 Journey Tracking, Destination Switching & Hospital Incoming Map Extensions
- `GET /api/emergency/{case_id}/journey`: Returns current bounded `journey` state (`NOT_STARTED`, `TRAVELLING`, `APPROACHING`, `LOCATION_STALE`, `TRACKING_PAUSED`, `ARRIVAL_REPORTED`, `ARRIVAL_CONFIRMED`, `CANCELLED`, `ENDED`) and sharing authorization flags.
- `POST /api/emergency/{case_id}/journey/start`: Idempotent "Notify Hospital & Start Journey" endpoint (supports `switch_hospital=true` to cancel prior active pre-arrival referrals, release temporary holds, revoke prior grants, and notify the new hospital cleanly).
- `POST /api/emergency/{case_id}/journey/pause`, `/resume`, `/report-arrival`: Pauses/resumes device location sharing (`TRACKING_PAUSED` immediately stops hospital coordinate visibility) or records self-reported entrance arrival without bypassing hospital reception confirmation.
- `PATCH /api/emergency/{case_id}/location`: Supports `client_timestamp_ms` and `journey_id` guards, server-side throttling, approaching proximity detection (`<= 250 m`), and explicit `SIMULATED_DEMO` source tagging.
- `GET /api/hospital/cases/{case_id}/journey`: Hospital-scoped (`REFERRAL_REVIEW`) incoming journey telemetry returning coordinates strictly while `location_sharing_status == "ACTIVE"` for that hospital (`HTTP 403` for unrelated hospitals; coordinates withheld when paused/revoked).

## Hospital Command Centre, Live Map, Detailed Case Summary & Reception Disposition
- `GET /api/hospital/command-centre/summary`: Authoritative Hospital Resource Command Centre KPIs (`RESOURCE_READ`) derived directly from `HospitalResource`, `PhysicalResourceUnit`, active `ReferralRequest`, and `PatientEncounter` records (`total_physical_beds`, usable/occupied/reserved/cleaning/unavailable beds, ventilators, oxygen support, freshness status, incoming/active counts).
- `GET /api/hospital/incoming-journeys`: Scoped (`REFERRAL_REVIEW`) collection of active incoming pre-arrival journeys addressed to the caller's hospital for the full-width Live Incoming Patient Map; omits or redacts coordinates whenever `location_sharing_status != "ACTIVE"`.
- `POST /api/hospital/encounters/{encounter_id}/register`: Supports `reception_token` generation (`generate_reception_token`) and administrative `fee_status` updates (`NOT_RECORDED`, `PENDING`, `RECORDED`, `NOT_APPLICABLE`) without blocking emergency clinical care.
- `POST /api/hospital/encounters/{encounter_id}/disposition`: Records `admission_disposition` (`UNDER_OBSERVATION`, `ADMITTED`, `NOT_ADMITTED`, `TRANSFERRED`, `CANCELLED`) with author/timestamp/reason. Rejects `RECEPTIONIST` impersonation of clinical admission/non-admission dispositions (`HTTP 403`) and releases any active physical bed allocation/hold on `NOT_ADMITTED` or `CANCELLED`.
- `GET /api/hospital/cases/{case_id}/ai-prearrival-packet`: Synthesizes and caches `HOSPITAL_DETAILED_CASE_SUMMARY` drafts (`structured_content.hospital_detailed_summary` sections `A`–`K` plus `generation_metadata` and `six_agent_activity`) with strict patient isolation, negation filtering, and deterministic fallback labeling.

## Doctor Dashboard, Handover & Six-Agent Orchestration
- `GET /api/doctor/overview`: Authoritative practitioner identity, verified hospital affiliation, and scoped KPI counts (`assigned_patients`, `active_encounters`, `new_assignments`, `pending_clinical_docs`, `active_consultations`, `completed_encounters`).
- `GET /api/doctor/cases/{case_id}/ai-workspace`: Returns unified clinical intelligence for authorized physicians (`encounter` location/bed/reception token, `active_assignment`, `doctor_priority_groups` separating immediate handover vs historical vs supporting records, `hospital_detailed_summary` `A`–`K`, chronological `timeline_events`, authorized `reports`, `clinician_assessments`, `handovers`, `generation_status`, and `six_agent_activity`).
- `POST /api/hospital/clinical/assignments`: Commits transactional `DoctorAssignment` (`INITIAL_ASSESSMENT`, `PRIMARY_TREATING`, etc.), triggers non-blocking post-commit `PATH_E_DOCTOR_REVIEW` (`DoctorAgent`) clinical context synthesis via `runner.enqueue_case_intelligence`, and emits scoped `DOCTOR_ASSIGNMENT_CREATED` WebSocket events.
