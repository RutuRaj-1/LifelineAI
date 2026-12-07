"""011_doctor_roster_and_clinical_coordination

Revision ID: 011_doctor_roster_and_clinical_coordination
Revises: 010_physical_resources_and_patient_encounters
Create Date: 2026-12-08 01:15:00.000000

Adds doctor professional designations, SpecialistAvailability shift extensions,
DoctorOperationalStatus, DoctorAssignment, DoctorAssignmentHistory, ClinicalAssessment,
SpecialistConsultationRequest, ClinicalTransferAuthorization, and movement linkage.
Preserves all existing user, doctor, shift, encounter, resource, and emergency records.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "011_doctor_roster_and_clinical_coordination"
down_revision: Union[str, None] = "010_physical_resources_and_patient_encounters"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    existing_tables = set(insp.get_table_names())

    # 1. Extend doctors with professional designation metadata
    doc_cols = {c["name"] for c in insp.get_columns("doctors")}
    with op.batch_alter_table("doctors") as batch_op:
        if "designation" not in doc_cols:
            batch_op.add_column(sa.Column("designation", sa.String(length=40), nullable=True))
            batch_op.create_index("ix_doctors_designation", ["designation"], unique=False)
        if "experience_years" not in doc_cols:
            batch_op.add_column(sa.Column("experience_years", sa.Integer(), nullable=True))
        if "designation_reviewed_by_user_id" not in doc_cols:
            batch_op.add_column(sa.Column("designation_reviewed_by_user_id", sa.Integer(), nullable=True))
        if "designation_reviewed_at" not in doc_cols:
            batch_op.add_column(sa.Column("designation_reviewed_at", sa.DateTime(timezone=True), nullable=True))

    # 2. Extend specialist_availabilities with operational roster metadata
    sa_cols = {c["name"] for c in insp.get_columns("specialist_availabilities")}
    with op.batch_alter_table("specialist_availabilities") as batch_op:
        if "shift_type" not in sa_cols:
            batch_op.add_column(sa.Column("shift_type", sa.String(length=30), nullable=False, server_default="CUSTOM"))
        if "shift_status" not in sa_cols:
            batch_op.add_column(
                sa.Column("shift_status", sa.String(length=24), nullable=False, server_default="SCHEDULED")
            )
            batch_op.create_index("ix_specialist_availabilities_shift_status", ["shift_status"], unique=False)
        if "timezone_name" not in sa_cols:
            batch_op.add_column(sa.Column("timezone_name", sa.String(length=64), nullable=False, server_default="UTC"))
        if "notes" not in sa_cols:
            batch_op.add_column(sa.Column("notes", sa.Text(), nullable=True))
        if "created_by_user_id" not in sa_cols:
            batch_op.add_column(sa.Column("created_by_user_id", sa.Integer(), nullable=True))

    # 3. doctor_operational_statuses
    if "doctor_operational_statuses" not in existing_tables:
        op.create_table(
            "doctor_operational_statuses",
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("doctor_id", sa.Integer(), nullable=False),
            sa.Column("hospital_id", sa.Integer(), nullable=False),
            sa.Column("availability_status", sa.String(length=32), nullable=False, server_default="UNKNOWN"),
            sa.Column("current_department_id", sa.Integer(), nullable=True),
            sa.Column("assigned_location_label", sa.String(length=160), nullable=True),
            sa.Column("reported_location_label", sa.String(length=160), nullable=True),
            sa.Column("location_source", sa.String(length=32), nullable=False, server_default="UNKNOWN"),
            sa.Column("status_source", sa.String(length=32), nullable=False, server_default="UNKNOWN"),
            sa.Column("reason", sa.Text(), nullable=True),
            sa.Column("last_confirmed_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("updated_by_user_id", sa.Integer(), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.ForeignKeyConstraint(["doctor_id"], ["doctors.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["hospital_id"], ["hospitals.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["current_department_id"], ["hospital_departments.id"], ondelete="SET NULL"),
            sa.ForeignKeyConstraint(["updated_by_user_id"], ["users.id"], ondelete="SET NULL"),
            sa.PrimaryKeyConstraint("id"),
        )
        op.create_index("ix_doctor_operational_statuses_doctor_id", "doctor_operational_statuses", ["doctor_id"], unique=True)
        op.create_index("ix_doctor_operational_statuses_hospital_id", "doctor_operational_statuses", ["hospital_id"], unique=False)
        op.create_index("ix_doctor_operational_statuses_status", "doctor_operational_statuses", ["availability_status"], unique=False)

    # 4. clinical_assessments & specialist_consultation_requests (ordered for FKs)
    if "clinical_assessments" not in existing_tables:
        op.create_table(
            "clinical_assessments",
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("hospital_id", sa.Integer(), nullable=False),
            sa.Column("patient_encounter_id", sa.Integer(), nullable=False),
            sa.Column("doctor_assignment_id", sa.Integer(), nullable=True),
            sa.Column("assessed_by_doctor_id", sa.Integer(), nullable=False),
            sa.Column("assessed_by_user_id", sa.Integer(), nullable=True),
            sa.Column("parent_assessment_id", sa.Integer(), nullable=True),
            sa.Column("assessment_type", sa.String(length=32), nullable=False, server_default="INITIAL_ASSESSMENT"),
            sa.Column("assessment_status", sa.String(length=24), nullable=False, server_default="DRAFT"),
            sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
            sa.Column("presenting_complaint", sa.Text(), nullable=True),
            sa.Column("reported_history", sa.Text(), nullable=True),
            sa.Column("caregiver_observations", sa.Text(), nullable=True),
            sa.Column("historical_context_notes", sa.Text(), nullable=True),
            sa.Column("examination_observations", sa.Text(), nullable=True),
            sa.Column("documented_vitals", sa.JSON(), nullable=True),
            sa.Column("clinician_findings", sa.Text(), nullable=True),
            sa.Column("clinician_recorded_priority", sa.Integer(), nullable=True),
            sa.Column("assessment_notes", sa.Text(), nullable=True),
            sa.Column("consultation_requirements", sa.Text(), nullable=True),
            sa.Column("next_coordination_actions", sa.Text(), nullable=True),
            sa.Column("amendment_reason", sa.Text(), nullable=True),
            sa.Column("signed_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.ForeignKeyConstraint(["hospital_id"], ["hospitals.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["patient_encounter_id"], ["patient_encounters.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["assessed_by_doctor_id"], ["doctors.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["assessed_by_user_id"], ["users.id"], ondelete="SET NULL"),
            sa.ForeignKeyConstraint(["parent_assessment_id"], ["clinical_assessments.id"], ondelete="SET NULL"),
            sa.PrimaryKeyConstraint("id"),
        )
        op.create_index("ix_clinical_assessments_hospital_id", "clinical_assessments", ["hospital_id"], unique=False)
        op.create_index("ix_clinical_assessments_encounter_id", "clinical_assessments", ["patient_encounter_id"], unique=False)
        op.create_index("ix_clinical_assessments_doctor_id", "clinical_assessments", ["assessed_by_doctor_id"], unique=False)
        op.create_index("ix_clinical_assessments_status", "clinical_assessments", ["assessment_status"], unique=False)

    if "specialist_consultation_requests" not in existing_tables:
        op.create_table(
            "specialist_consultation_requests",
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("hospital_id", sa.Integer(), nullable=False),
            sa.Column("patient_encounter_id", sa.Integer(), nullable=False),
            sa.Column("emergency_case_id", sa.Integer(), nullable=True),
            sa.Column("requesting_doctor_id", sa.Integer(), nullable=False),
            sa.Column("source_assessment_id", sa.Integer(), nullable=True),
            sa.Column("requested_specialty", sa.String(length=80), nullable=False),
            sa.Column("requested_department_id", sa.Integer(), nullable=True),
            sa.Column("requested_designation", sa.String(length=40), nullable=True),
            sa.Column("clinician_recorded_urgency", sa.String(length=24), nullable=False, server_default="URGENT"),
            sa.Column("clinical_reason", sa.Text(), nullable=False),
            sa.Column("handover_notes", sa.Text(), nullable=True),
            sa.Column("transfer_of_primary_care", sa.Boolean(), nullable=False, server_default="0"),
            sa.Column("request_status", sa.String(length=30), nullable=False, server_default="REQUESTED"),
            sa.Column("assigned_doctor_id", sa.Integer(), nullable=True),
            sa.Column("clarification_notes", sa.Text(), nullable=True),
            sa.Column("specialist_findings", sa.Text(), nullable=True),
            sa.Column("completion_notes", sa.Text(), nullable=True),
            sa.Column("cancellation_reason", sa.Text(), nullable=True),
            sa.Column("requested_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("acknowledged_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.ForeignKeyConstraint(["hospital_id"], ["hospitals.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["patient_encounter_id"], ["patient_encounters.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["emergency_case_id"], ["emergency_cases.id"], ondelete="SET NULL"),
            sa.ForeignKeyConstraint(["requesting_doctor_id"], ["doctors.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["source_assessment_id"], ["clinical_assessments.id"], ondelete="SET NULL"),
            sa.ForeignKeyConstraint(["requested_department_id"], ["hospital_departments.id"], ondelete="SET NULL"),
            sa.ForeignKeyConstraint(["assigned_doctor_id"], ["doctors.id"], ondelete="SET NULL"),
            sa.PrimaryKeyConstraint("id"),
        )
        op.create_index("ix_spec_consult_hospital_id", "specialist_consultation_requests", ["hospital_id"], unique=False)
        op.create_index("ix_spec_consult_encounter_id", "specialist_consultation_requests", ["patient_encounter_id"], unique=False)
        op.create_index("ix_spec_consult_specialty", "specialist_consultation_requests", ["requested_specialty"], unique=False)
        op.create_index("ix_spec_consult_status", "specialist_consultation_requests", ["request_status"], unique=False)
        op.create_index("ix_spec_consult_assigned_doc", "specialist_consultation_requests", ["assigned_doctor_id"], unique=False)

    # 5. doctor_assignments & doctor_assignment_histories
    if "doctor_assignments" not in existing_tables:
        op.create_table(
            "doctor_assignments",
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("hospital_id", sa.Integer(), nullable=False),
            sa.Column("doctor_id", sa.Integer(), nullable=False),
            sa.Column("patient_encounter_id", sa.Integer(), nullable=False),
            sa.Column("emergency_case_id", sa.Integer(), nullable=True),
            sa.Column("consultation_request_id", sa.Integer(), nullable=True),
            sa.Column("department_id", sa.Integer(), nullable=True),
            sa.Column("assignment_type", sa.String(length=32), nullable=False, server_default="INITIAL_ASSESSMENT"),
            sa.Column("assignment_status", sa.String(length=24), nullable=False, server_default="ASSIGNED"),
            sa.Column("is_exclusive_commitment", sa.Boolean(), nullable=False, server_default="0"),
            sa.Column("assignment_reason", sa.Text(), nullable=True),
            sa.Column("requested_by_user_id", sa.Integer(), nullable=True),
            sa.Column("assigned_by_user_id", sa.Integer(), nullable=True),
            sa.Column("assigned_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("acknowledged_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("declined_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("decline_reason", sa.Text(), nullable=True),
            sa.Column("cancellation_reason", sa.Text(), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.ForeignKeyConstraint(["hospital_id"], ["hospitals.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["doctor_id"], ["doctors.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["patient_encounter_id"], ["patient_encounters.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["emergency_case_id"], ["emergency_cases.id"], ondelete="SET NULL"),
            sa.ForeignKeyConstraint(["consultation_request_id"], ["specialist_consultation_requests.id"], ondelete="SET NULL"),
            sa.ForeignKeyConstraint(["department_id"], ["hospital_departments.id"], ondelete="SET NULL"),
            sa.ForeignKeyConstraint(["requested_by_user_id"], ["users.id"], ondelete="SET NULL"),
            sa.ForeignKeyConstraint(["assigned_by_user_id"], ["users.id"], ondelete="SET NULL"),
            sa.PrimaryKeyConstraint("id"),
        )
        op.create_index("ix_doctor_assignments_hospital_id", "doctor_assignments", ["hospital_id"], unique=False)
        op.create_index("ix_doctor_assignments_doctor_id", "doctor_assignments", ["doctor_id"], unique=False)
        op.create_index("ix_doctor_assignments_encounter_id", "doctor_assignments", ["patient_encounter_id"], unique=False)
        op.create_index("ix_doctor_assignments_status", "doctor_assignments", ["assignment_status"], unique=False)
        op.create_index(
            "uq_active_doctor_encounter_assignment",
            "doctor_assignments",
            ["doctor_id", "patient_encounter_id", "assignment_type"],
            unique=True,
            sqlite_where=sa.text("assignment_status IN ('REQUESTED', 'ASSIGNED', 'ACKNOWLEDGED', 'IN_PROGRESS')"),
            postgresql_where=sa.text("assignment_status IN ('REQUESTED', 'ASSIGNED', 'ACKNOWLEDGED', 'IN_PROGRESS')"),
        )
        op.create_index(
            "uq_doctor_single_exclusive_assignment",
            "doctor_assignments",
            ["doctor_id"],
            unique=True,
            sqlite_where=sa.text(
                "is_exclusive_commitment = 1 AND assignment_status IN ('REQUESTED', 'ASSIGNED', 'ACKNOWLEDGED', 'IN_PROGRESS')"
            ),
            postgresql_where=sa.text(
                "is_exclusive_commitment IS TRUE AND assignment_status IN ('REQUESTED', 'ASSIGNED', 'ACKNOWLEDGED', 'IN_PROGRESS')"
            ),
        )

    if "doctor_assignment_histories" not in existing_tables:
        op.create_table(
            "doctor_assignment_histories",
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("assignment_id", sa.Integer(), nullable=False),
            sa.Column("previous_status", sa.String(length=24), nullable=True),
            sa.Column("new_status", sa.String(length=24), nullable=False),
            sa.Column("actor_user_id", sa.Integer(), nullable=True),
            sa.Column("reason", sa.Text(), nullable=True),
            sa.Column("changed_at", sa.DateTime(timezone=True), nullable=False),
            sa.ForeignKeyConstraint(["assignment_id"], ["doctor_assignments.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["actor_user_id"], ["users.id"], ondelete="SET NULL"),
            sa.PrimaryKeyConstraint("id"),
        )
        op.create_index("ix_doctor_assignment_histories_aid", "doctor_assignment_histories", ["assignment_id"], unique=False)

    # 6. clinical_transfer_authorizations & movement FK column
    if "clinical_transfer_authorizations" not in existing_tables:
        op.create_table(
            "clinical_transfer_authorizations",
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("hospital_id", sa.Integer(), nullable=False),
            sa.Column("patient_encounter_id", sa.Integer(), nullable=False),
            sa.Column("authorized_by_doctor_id", sa.Integer(), nullable=False),
            sa.Column("authorized_by_user_id", sa.Integer(), nullable=True),
            sa.Column("source_assessment_id", sa.Integer(), nullable=True),
            sa.Column("target_department_id", sa.Integer(), nullable=True),
            sa.Column("target_ward_id", sa.Integer(), nullable=True),
            sa.Column("target_resource_type", sa.String(length=40), nullable=True),
            sa.Column("clinical_reason", sa.Text(), nullable=False),
            sa.Column("authorization_status", sa.String(length=24), nullable=False, server_default="APPROVED"),
            sa.Column("authorized_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("consumed_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("consumed_movement_id", sa.Integer(), nullable=True),
            sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("revoked_by_user_id", sa.Integer(), nullable=True),
            sa.Column("revocation_reason", sa.Text(), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.ForeignKeyConstraint(["hospital_id"], ["hospitals.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["patient_encounter_id"], ["patient_encounters.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["authorized_by_doctor_id"], ["doctors.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["authorized_by_user_id"], ["users.id"], ondelete="SET NULL"),
            sa.ForeignKeyConstraint(["source_assessment_id"], ["clinical_assessments.id"], ondelete="SET NULL"),
            sa.ForeignKeyConstraint(["target_department_id"], ["hospital_departments.id"], ondelete="SET NULL"),
            sa.ForeignKeyConstraint(["target_ward_id"], ["hospital_wards.id"], ondelete="SET NULL"),
            sa.ForeignKeyConstraint(["revoked_by_user_id"], ["users.id"], ondelete="SET NULL"),
            sa.PrimaryKeyConstraint("id"),
        )
        op.create_index("ix_clin_xfer_auth_hospital_id", "clinical_transfer_authorizations", ["hospital_id"], unique=False)
        op.create_index("ix_clin_xfer_auth_encounter_id", "clinical_transfer_authorizations", ["patient_encounter_id"], unique=False)
        op.create_index("ix_clin_xfer_auth_status", "clinical_transfer_authorizations", ["authorization_status"], unique=False)

    pm_cols = {c["name"] for c in insp.get_columns("patient_movement_histories")}
    if "clinical_transfer_authorization_id" not in pm_cols:
        with op.batch_alter_table("patient_movement_histories") as batch_op:
            batch_op.add_column(sa.Column("clinical_transfer_authorization_id", sa.Integer(), nullable=True))
            batch_op.create_index(
                "ix_patient_movement_histories_auth_id",
                ["clinical_transfer_authorization_id"],
                unique=False,
            )


def downgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    existing = set(insp.get_table_names())

    if "patient_movement_histories" in existing:
        pm_cols = {c["name"] for c in insp.get_columns("patient_movement_histories")}
        if "clinical_transfer_authorization_id" in pm_cols:
            with op.batch_alter_table("patient_movement_histories") as batch_op:
                batch_op.drop_index("ix_patient_movement_histories_auth_id")
                batch_op.drop_column("clinical_transfer_authorization_id")

    for tbl in (
        "clinical_transfer_authorizations",
        "doctor_assignment_histories",
        "doctor_assignments",
        "specialist_consultation_requests",
        "clinical_assessments",
        "doctor_operational_statuses",
    ):
        if tbl in existing:
            op.drop_table(tbl)

    if "specialist_availabilities" in existing:
        sa_cols = {c["name"] for c in insp.get_columns("specialist_availabilities")}
        with op.batch_alter_table("specialist_availabilities") as batch_op:
            if "shift_status" in sa_cols:
                batch_op.drop_index("ix_specialist_availabilities_shift_status")
            for col in ("created_by_user_id", "notes", "timezone_name", "shift_status", "shift_type"):
                if col in sa_cols:
                    batch_op.drop_column(col)

    if "doctors" in existing:
        doc_cols = {c["name"] for c in insp.get_columns("doctors")}
        with op.batch_alter_table("doctors") as batch_op:
            if "designation" in doc_cols:
                batch_op.drop_index("ix_doctors_designation")
            for col in ("designation_reviewed_at", "designation_reviewed_by_user_id", "experience_years", "designation"):
                if col in doc_cols:
                    batch_op.drop_column(col)
