import os
import tempfile
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect

EXPECTED_BASE_TABLES = {
    "hospitals",
    "users",
    "patients",
    "doctors",
    "medical_reports",
    "hospital_resources",
    "emergency_cases",
    "notifications",
    "activity_logs",
    "alembic_version",
}

EXPECTED_DOMAIN_TABLES = EXPECTED_BASE_TABLES.union({
    "hospital_departments",
    "hospital_capabilities",
    "specialist_availabilities",
    "patient_clinical_facts",
    "clinical_provenance",
    "resource_status_history",
    "referral_requests",
    "referral_responses",
    "resource_reservations",
    "emergency_incident_reports",
    "clinical_handovers",
    "handover_acknowledgements",
    "emergency_outcomes",
    "discharge_summaries",
    "medication_reconciliations",
    "follow_up_plans",
    "households",
    "household_account_memberships",
    "household_members",
    "household_invitations",
    "caregiver_relationships",
    "patient_access_grants",
    "consent_records",
    "access_audit_events",
    "emergency_case_access_grants",
    "prescription_records",
    "medication_reminder_schedules",
    "medication_reminder_occurrences",
    "care_notes",
    "care_tasks",
    "appointments",
    "hospital_onboarding_applications",
    "institutional_verification_documents",
    "hospital_verification_events",
    "hospital_staff_memberships",
    "hospital_staff_invitations",
    "doctor_credentials",
    "hospital_wards",
    "hospital_rooms",
    "physical_resource_units",
    "patient_encounters",
    "resource_allocations",
    "patient_movement_histories",
    "doctor_operational_statuses",
    "doctor_assignments",
    "doctor_assignment_histories",
    "clinical_assessments",
    "specialist_consultation_requests",
    "clinical_transfer_authorizations",
    "emergency_information_sharing_grants",
    "emergency_location_updates",
    "medical_document_chunks",
    "ai_intelligence_tasks",
    "ai_context_drafts",
})


def test_alembic_upgrade_and_downgrade_full_chain():
    with tempfile.TemporaryDirectory() as td:
        db_path = os.path.join(td, "migration_chain_test.db")
        db_url = f"sqlite:///{db_path}"

        # Initialize Alembic config targeting temporary database
        cfg = Config("alembic.ini")
        cfg.set_main_option("sqlalchemy.url", db_url)

        # 1. Upgrade to 001_initial_schema baseline
        command.upgrade(cfg, "001_initial_schema")
        engine = create_engine(db_url)
        tables_001 = set(inspect(engine).get_table_names())
        assert EXPECTED_BASE_TABLES.issubset(tables_001)
        assert "hospital_departments" not in tables_001
        engine.dispose()

        # 2. Upgrade to head (003_hospital_registry_lifecycle)
        command.upgrade(cfg, "head")
        engine2 = create_engine(db_url)
        insp2 = inspect(engine2)
        tables_head = set(insp2.get_table_names())
        assert EXPECTED_DOMAIN_TABLES.issubset(tables_head)
        h_cols = {c["name"] for c in insp2.get_columns("hospitals")}
        assert "status" in h_cols
        assert "hospital_type" in h_cols
        assert "contact_email" in h_cols
        cap_cols = {c["name"] for c in insp2.get_columns("hospital_capabilities")}
        assert "verification_notes" in cap_cols
        assert "verification_source" in cap_cols
        ref_cols = {c["name"] for c in insp2.get_columns("referral_requests")}
        assert "requested_resource_type" in ref_cols
        assert "idempotency_key" in ref_cols
        handover_cols = {c["name"] for c in insp2.get_columns("clinical_handovers")}
        assert "handover_data" in handover_cols
        assert "status" in handover_cols
        case_cols = {c["name"] for c in insp2.get_columns("emergency_cases")}
        assert "idempotency_key" in case_cols
        assert "current_handover_id" in case_cols
        outcome_cols = {c["name"] for c in insp2.get_columns("emergency_outcomes")}
        assert "disposition" in outcome_cols
        assert "verification_status" in outcome_cols
        discharge_cols = {c["name"] for c in insp2.get_columns("discharge_summaries")}
        assert "primary_diagnosis" in discharge_cols
        assert "summary_data" in discharge_cols
        med_cols = {c["name"] for c in insp2.get_columns("medication_reconciliations")}
        assert "reconciliation_status" in med_cols
        fu_cols = {c["name"] for c in insp2.get_columns("follow_up_plans")}
        assert "instructions" in fu_cols
        pat_cols = {c["name"] for c in insp2.get_columns("patients")}
        assert {"full_name", "phone", "profile_type", "managed_by_user_id", "authority_type"}.issubset(pat_cols)
        assert "household_id" in case_cols and "initiated_by_user_id" in case_cols
        grant_cols = {c["name"] for c in insp2.get_columns("patient_access_grants")}
        assert {"patient_id", "grantee_user_id", "scope", "status", "valid_until"}.issubset(grant_cols)
        rx_cols = {c["name"] for c in insp2.get_columns("prescription_records")}
        assert {"patient_id", "source_type", "verification_status", "status"}.issubset(rx_cols)
        notif_cols = {c["name"] for c in insp2.get_columns("notifications")}
        assert {"patient_id", "entity_type", "entity_id", "dedupe_key"}.issubset(notif_cols)
        hr_cols = {c["name"] for c in insp2.get_columns("hospital_resources")}
        assert {"tracking_mode", "cleaning_count"}.issubset(hr_cols)
        hist_cols = {c["name"] for c in insp2.get_columns("resource_status_history")}
        assert {"physical_resource_unit_id", "previous_staffing_status", "new_staffing_status", "reason"}.issubset(hist_cols)
        enc_cols = {c["name"] for c in insp2.get_columns("patient_encounters")}
        assert {"hospital_id", "encounter_reference", "encounter_type", "encounter_status", "identity_status"}.issubset(enc_cols)
        alloc_cols = {c["name"] for c in insp2.get_columns("resource_allocations")}
        assert {"physical_resource_unit_id", "patient_encounter_id", "resource_reservation_id", "allocation_status"}.issubset(alloc_cols)
        assert {"encounter_id", "admitted_department", "transferred_to_facility", "idempotency_key"}.issubset(outcome_cols)
        assert {"encounter_id", "source_ai_draft_id", "generation_mode"}.issubset(discharge_cols)
        assert {"previous_prescription_id", "promoted_prescription_id", "ambiguous_match_flagged"}.issubset(med_cols)
        assert {"encounter_id", "coordinating_party", "timeframe_text"}.issubset(fu_cols)
        engine2.dispose()

        # 2b. Verify clean 014 -> 013 -> 011 -> 010 -> 009 downgrade and back to head
        command.downgrade(cfg, "013_evidence_grounded_ai_intelligence")
        engine_013 = create_engine(db_url)
        assert "admitted_department" not in {c["name"] for c in inspect(engine_013).get_columns("emergency_outcomes")}
        engine_013.dispose()

        command.downgrade(cfg, "010_physical_resources_and_patient_encounters")
        engine2a = create_engine(db_url)
        tables_010 = set(inspect(engine2a).get_table_names())
        assert "doctor_assignments" not in tables_010
        assert "clinical_assessments" not in tables_010
        assert "clinical_transfer_authorizations" not in tables_010
        engine2a.dispose()

        command.downgrade(cfg, "009_institutional_onboarding_and_staff_access")
        engine2b = create_engine(db_url)
        tables_009 = set(inspect(engine2b).get_table_names())
        assert "physical_resource_units" not in tables_009
        assert "patient_encounters" not in tables_009
        assert "resource_allocations" not in tables_009
        engine2b.dispose()
        command.upgrade(cfg, "head")

        # 3. Downgrade back to 001_initial_schema
        command.downgrade(cfg, "001_initial_schema")
        engine3 = create_engine(db_url)
        tables_reverted = set(inspect(engine3).get_table_names())
        assert "hospital_departments" not in tables_reverted
        assert "referral_requests" not in tables_reverted
        assert "patient_clinical_facts" not in tables_reverted
        assert "emergency_outcomes" not in tables_reverted
        assert "discharge_summaries" not in tables_reverted
        assert "medication_reconciliations" not in tables_reverted
        assert "follow_up_plans" not in tables_reverted
        assert "households" not in tables_reverted
        assert "patient_access_grants" not in tables_reverted
        assert "emergency_case_access_grants" not in tables_reverted
        assert "prescription_records" not in tables_reverted
        assert "medication_reminder_schedules" not in tables_reverted
        assert "appointments" not in tables_reverted
        assert EXPECTED_BASE_TABLES.issubset(tables_reverted)
        engine3.dispose()

        # 4. Downgrade to base
        command.downgrade(cfg, "base")
        engine4 = create_engine(db_url)
        tables_base = set(inspect(engine4).get_table_names())
        assert "hospitals" not in tables_base
        assert "users" not in tables_base
        engine4.dispose()

        # 5. Direct upgrade from base to head
        command.upgrade(cfg, "head")
        engine5 = create_engine(db_url)
        tables_final = set(inspect(engine5).get_table_names())
        assert EXPECTED_DOMAIN_TABLES.issubset(tables_final)
        engine5.dispose()
