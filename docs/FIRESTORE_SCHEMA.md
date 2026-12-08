# Firestore Schema

The current compatibility migration preserves integer API identifiers and stores each former relational entity in a named collection.

Key collections include:

- `users`, `patients`, `doctors`
- `households`, `household_members`, `caregiver_relationships`
- `hospitals`, `hospital_staff_memberships`, `hospital_departments`
- `hospital_resources`, `physical_resource_units`, `resource_reservations`
- `emergency_cases`, `referral_requests`, `referral_responses`
- `clinical_handovers`, `discharge_summaries`, `medication_reconciliations`
- `ai_intelligence_tasks`, `ai_context_drafts`, `medical_document_chunks`
- `notifications`, `activity_logs`, `domain_events`
- `uniqueness_guards`, `system_counters`

Every document stores `id`, `schema_version`, `created_at`, and `updated_at` where applicable. Binary medical files remain outside Firestore in the existing private local or optional storage provider.

Browser clients are denied direct Firestore access by `firestore.rules`; FastAPI and Firebase Admin SDK perform all authoritative writes.
