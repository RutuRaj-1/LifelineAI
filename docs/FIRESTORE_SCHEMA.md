# Firestore Schema & Staged Transaction Architecture

The Firestore implementation preserves integer API identifiers (`system_counters`) and stores each entity in a named collection (`users`, `patients`, `doctors`, `hospitals`, etc.), executing all commits inside atomic Firestore transactions.

## Key Collections

- **Identity & Governance:** `users`, `patients`, `doctors`, `access_audit_events`, `idempotency_records`
- **Household & Consent:** `households`, `household_account_memberships`, `household_members`, `household_invitations`, `caregiver_relationships`, `patient_access_grants`, `consent_records`
- **Family Care:** `prescription_records`, `medication_reminder_schedules`, `medication_reminder_occurrences`, `care_notes`, `care_tasks`, `appointments`
- **Hospital & Physical Inventory:** `hospital_onboarding_applications`, `institutional_verification_documents`, `hospital_verification_events`, `hospitals`, `hospital_departments`, `hospital_capabilities`, `hospital_staff_memberships`, `hospital_staff_invitations`, `doctor_credentials`, `hospital_wards`, `hospital_rooms`, `hospital_resources`, `physical_resource_units`, `resource_status_history`
- **Encounters & Clinical Coordination:** `patient_encounters`, `resource_allocations`, `patient_movement_history`, `specialist_availabilities`, `doctor_operational_statuses`, `doctor_assignments`, `doctor_assignment_history`, `clinical_assessments`, `specialist_consultation_requests`, `clinical_transfer_authorizations`
- **Emergency & Post-Emergency Continuity:** `emergency_cases`, `referral_requests`, `referral_responses`, `resource_reservations`, `emergency_incident_reports`, `emergency_information_sharing_grants`, `emergency_location_updates`, `clinical_handovers`, `handover_acknowledgements`, `emergency_outcomes`, `discharge_summaries`, `medication_reconciliations`, `follow_up_plans`
- **Evidence, AI & System Integrity:** `patient_clinical_facts`, `clinical_provenances`, `medical_reports`, `medical_document_chunks`, `ai_intelligence_tasks`, `ai_context_drafts`, `notifications`, `activity_logs`, `emergency_case_access_grants`, `uniqueness_guards`, `system_counters`

## Document Integrity & Security Rules

- Every document stores `id`, `schema_version`, `tx_version` (monotonically incremented per committed update), `created_at`, and `updated_at`.
- `FirestoreSession.flush()` validates constraints and stages in-memory state **without** publishing partial documents to Firestore; `commit()` executes one `@firestore.transactional` callback (reads and `tx_version` / `uniqueness_guards` validation strictly before writes); `rollback()` discards staged changes cleanly without overwriting concurrent commits.
- Binary medical files remain outside Firestore in private local or configured Firebase storage.
- Direct browser Firestore access is denied by default (`allow read, write: if false` in `firestore.rules`); all authorization runs through FastAPI JWT and Firebase Admin SDK.
- Composite indexes for multi-field timeline, referral, reminder, resource, encounter, and AI queries are declared in `firestore.indexes.json`.
## Document-derived timeline data

- `medical_reports` carries `upload_hash`, the source version, medical extraction status, count and extractive highlights for analyzed reports. The existing Firestore transaction guard reserves the upload hash within the patient.
- `medical_timeline_events` stores individual candidate events with patient and report IDs, document version, current flag, source excerpt, page, optional chunk ID, event type, partial date strings, original date text, and status fields.
- `medical_timeline_reviews` stores the actor, decision, original event, source version, and correction history. Reviews are separate from clinician-verified clinical facts.
## Cloud deployment status

The live-only cutover used the existing `lifeline-ai-cdabc/(default)` database without transforming documents. The deployed rules match the repository's deny-by-default rules. At verification, none of the 12 repository composite indexes was deployed to the default database.
