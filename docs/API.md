# LifeLine AI — API Reference

Base URL: `/api` (interactive Swagger UI at `/docs`, ReDoc at `/redoc` when the backend is running).
Auth: `Authorization: Bearer <token>` (JWT from `/auth/login` or `/auth/register`).

## Authentication
| Method | Path | Auth | Notes |
|---|---|---|---|
| POST | `/auth/register` | — | `role`: `patient` or `family` (family requires the patient's `family_code`) |
| POST | `/auth/login` | — | Returns `{ access_token, user }` |
| GET | `/auth/me` | any | Current user + role-specific ids |

## Patient & Reports
| Method | Path | Auth | Notes |
|---|---|---|---|
| GET | `/patient/me` | patient | Own profile |
| GET | `/patient/{id}` | consent-checked | Family/hospital/doctor only with an active case or link |
| PUT | `/patient/{id}` | patient (self) | Update medical profile, contacts, AI-consent |
| POST | `/report/upload` | patient | multipart: `file`, `title`, `report_type`, `report_date?`. Runs OCR immediately. |
| GET | `/report/patient/{id}` | consent-checked, not family | List reports |
| GET | `/report/{id}` | consent-checked | Metadata + extracted text |
| GET | `/report/{id}/file` | consent-checked | Original file (redirects to a signed URL if stored on Firebase) |

## Emergency
| Method | Path | Auth | Notes |
|---|---|---|---|
| POST | `/emergency` | patient, family, doctor, admin | Initiates unassigned SOS (`CREATED`) + triggers information-only AI brief |
| POST | `/emergency/sos` | patient, family, doctor, admin | Idempotent SOS initiation (`CREATED`, `hospital_id=None`, `doctor_id=None`) |
| GET | `/emergency/active` | patient, family | Current active case, or `null` |
| GET | `/emergency/{id}` | case-access checked | Full case (family view omits symptoms/AI summary) |
| GET | `/emergency/{id}/timeline` | case-access checked | Ordered activity log |
| PATCH/PUT | `/emergency/{id}/location` | case-access checked | Explicit patient/clinician GPS ping |
| POST | `/emergency/{id}/status` | case-access checked | Enforces canonical emergency state transition matrix |
| POST | `/emergency/{id}/arrival` | receiving hospital | Confirms physical patient arrival & consumes reservation hold atomically |
| POST | `/emergency/{id}/checklist` | doctor, hospital (case-scoped) | `{ index, done }` |
| POST | `/emergency/{id}/complete` | doctor, hospital, admin (case-scoped) | Closes case, releases unconsumed reservation holds |

## Doctor
| Method | Path | Auth | Notes |
|---|---|---|---|
| GET | `/doctors` | hospital, doctor | `?hospital_id=&specialty=` |
| POST | `/doctor/assign` | hospital | Explicit physician assignment after hospital acceptance (preserves case status) |
| GET | `/doctor/cases` | doctor | Cases at doctor's hospital/assigned OR unassigned active SOS cases for coordination |

## Hospital
| Method | Path | Auth | Notes |
|---|---|---|---|
| GET | `/hospital/resources` | hospital, doctor | Usable capacity (`staffed - occupied - maintenance - holds`), freshness, status |
| POST | `/hospital/reserve` | hospital | `{ case_id, resource_type }` -> delegates to `resource_service` (requires accepted referral) |
| GET | `/hospital/queue` | hospital | Active accepted cases, priority-sorted |
| GET | `/hospital/cases/history` | hospital | Last 50 completed cases |

## AI
| Method | Path | Auth | Notes |
|---|---|---|---|
| POST | `/ai/summary` | consent-checked, not family | Read-only: `{ patient_id, reported? }` → evidence-backed draft brief |
| POST | `/ai/recommend` | case-access checked, not family | Read-only: `{ case_id }` or `{ emergency_type }` → non-binding specialty + checklist |

## Notifications
| Method | Path | Auth | Notes |
|---|---|---|---|
| GET | `/notifications` | any | `?unread_only=true` |
| POST | `/notifications/{id}/read` | any | Mark read |

## WebSocket
`GET /ws?token=<jwt>` — role-scoped live events emitted strictly **after** DB commit: `EMERGENCY_INITIATED`, `SummaryGenerated`, `INCIDENT_REPORT_RECEIVED`, `REFERRAL_DISPATCHED`, `REFERRAL_ACCEPTED`, `REFERRAL_DECLINED`, `REFERRAL_CANCELLED`, `RESOURCE_STATUS_UPDATED`, `DoctorAssigned`, `PATIENT_ARRIVED`, `HANDOVER_GENERATED`, `HANDOVER_APPROVED`, `EMERGENCY_COMPLETED`.
Each frame carries ids only (`case_id`, `patient_id`, `hospital_id`, `status`); clients re-fetch the relevant
REST endpoint, which re-applies permission checks server-side.

## Emergency status flow
```
CREATED ─▶ [INTAKE_IN_PROGRESS / COORDINATION_ACTIVE] ─▶ REFERRAL_IN_PROGRESS ─▶ ACCEPTED ─▶ [IN_TRANSIT] ─▶ ARRIVED ─▶ [HANDOVER_COMPLETED] ─▶ COMPLETED
```
*(Legacy status values `INITIATED`, `PATIENT_IDENTIFIED`, `SUMMARY_GENERATED`, `DOCTOR_ASSIGNED`, `ROOM_RESERVED`, and `PATIENT_ARRIVED` remain recognized read-only for backward compatibility.)*
