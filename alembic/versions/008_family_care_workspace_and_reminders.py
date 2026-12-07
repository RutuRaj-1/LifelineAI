"""Family care workspace, prescription records, medication reminders, care notes, tasks, and appointments (Prompt 04).

Revision ID: 008_family_care_workspace_and_reminders
Revises: 007_household_identity_and_caregiver_permissions
Create Date: 2026-12-07 22:45:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "008_family_care_workspace_and_reminders"
down_revision: Union[str, Sequence[str], None] = "007_household_identity_and_caregiver_permissions"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # 1. Extend notifications safely with patient_id, entity attribution, and dedupe_key
    with op.batch_alter_table("notifications") as batch_op:
        batch_op.add_column(sa.Column("patient_id", sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column("entity_type", sa.String(length=40), nullable=True))
        batch_op.add_column(sa.Column("entity_id", sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column("dedupe_key", sa.String(length=160), nullable=True))
        batch_op.create_foreign_key("fk_notifications_patient_id", "patients", ["patient_id"], ["id"], ondelete="SET NULL")
        batch_op.create_index("ix_notifications_patient_id", ["patient_id"])
    op.create_index(
        "uq_notifications_dedupe_key",
        "notifications",
        ["dedupe_key"],
        unique=True,
        sqlite_where=sa.text("dedupe_key IS NOT NULL"),
        postgresql_where=sa.text("dedupe_key IS NOT NULL"),
    )

    # 2. Prescription records
    op.create_table(
        "prescription_records",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("patient_id", sa.Integer(), sa.ForeignKey("patients.id", ondelete="CASCADE"), nullable=False),
        sa.Column("source_report_id", sa.Integer(), sa.ForeignKey("medical_reports.id", ondelete="SET NULL"), nullable=True),
        sa.Column("medication_reconciliation_id", sa.Integer(), sa.ForeignKey("medication_reconciliations.id", ondelete="SET NULL"), nullable=True),
        sa.Column("medication_clinical_fact_id", sa.Integer(), sa.ForeignKey("patient_clinical_facts.id", ondelete="SET NULL"), nullable=True),
        sa.Column("recorded_by_user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("medication_name", sa.String(length=160), nullable=False),
        sa.Column("dosage", sa.String(length=80), nullable=True),
        sa.Column("frequency", sa.String(length=80), nullable=True),
        sa.Column("route", sa.String(length=40), nullable=True),
        sa.Column("instructions", sa.Text(), nullable=True),
        sa.Column("prescribing_clinician_name", sa.String(length=120), nullable=True),
        sa.Column("prescription_date", sa.String(length=30), nullable=True),
        sa.Column("source_type", sa.String(length=40), nullable=False, server_default="PATIENT_REPORTED"),
        sa.Column("verification_status", sa.String(length=30), nullable=False, server_default="UNVERIFIED"),
        sa.Column("status", sa.String(length=20), nullable=False, server_default="ACTIVE"),
        sa.Column("review_required", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_prescription_records_patient_id", "prescription_records", ["patient_id"])
    op.create_index("ix_prescription_records_source_report_id", "prescription_records", ["source_report_id"])
    op.create_index("ix_prescription_records_medication_reconciliation_id", "prescription_records", ["medication_reconciliation_id"])
    op.create_index("ix_prescription_records_medication_clinical_fact_id", "prescription_records", ["medication_clinical_fact_id"])
    op.create_index("ix_prescription_records_source_type", "prescription_records", ["source_type"])
    op.create_index("ix_prescription_records_verification_status", "prescription_records", ["verification_status"])
    op.create_index("ix_prescription_records_status", "prescription_records", ["status"])

    # 3. Medication reminder schedules
    op.create_table(
        "medication_reminder_schedules",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("patient_id", sa.Integer(), sa.ForeignKey("patients.id", ondelete="CASCADE"), nullable=False),
        sa.Column("prescription_record_id", sa.Integer(), sa.ForeignKey("prescription_records.id", ondelete="SET NULL"), nullable=True),
        sa.Column("medication_clinical_fact_id", sa.Integer(), sa.ForeignKey("patient_clinical_facts.id", ondelete="SET NULL"), nullable=True),
        sa.Column("medication_name", sa.String(length=160), nullable=False),
        sa.Column("display_instructions", sa.Text(), nullable=True),
        sa.Column("scheduled_local_time", sa.String(length=10), nullable=False, server_default="08:00"),
        sa.Column("reminder_times", sa.JSON(), nullable=False),
        sa.Column("timezone", sa.String(length=64), nullable=False, server_default="UTC"),
        sa.Column("recurrence_type", sa.String(length=20), nullable=False, server_default="DAILY"),
        sa.Column("recurrence_days", sa.JSON(), nullable=True),
        sa.Column("start_date", sa.String(length=10), nullable=False),
        sa.Column("end_date", sa.String(length=10), nullable=True),
        sa.Column("status", sa.String(length=20), nullable=False, server_default="ACTIVE"),
        sa.Column("review_flagged", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("review_reason", sa.String(length=255), nullable=True),
        sa.Column("created_by_user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_medication_reminder_schedules_patient_id", "medication_reminder_schedules", ["patient_id"])
    op.create_index("ix_medication_reminder_schedules_prescription_record_id", "medication_reminder_schedules", ["prescription_record_id"])
    op.create_index("ix_medication_reminder_schedules_medication_clinical_fact_id", "medication_reminder_schedules", ["medication_clinical_fact_id"])
    op.create_index("ix_medication_reminder_schedules_status", "medication_reminder_schedules", ["status"])

    # 4. Medication reminder occurrences
    op.create_table(
        "medication_reminder_occurrences",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("schedule_id", sa.Integer(), sa.ForeignKey("medication_reminder_schedules.id", ondelete="CASCADE"), nullable=False),
        sa.Column("patient_id", sa.Integer(), sa.ForeignKey("patients.id", ondelete="CASCADE"), nullable=False),
        sa.Column("due_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("local_date", sa.String(length=10), nullable=False),
        sa.Column("local_time", sa.String(length=10), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False, server_default="SCHEDULED"),
        sa.Column("acknowledgement_type", sa.String(length=30), nullable=True),
        sa.Column("notified_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("acknowledged_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("acknowledged_by_user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("notes", sa.String(length=255), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("schedule_id", "due_at", name="uq_reminder_schedule_due_at"),
    )
    op.create_index("ix_medication_reminder_occurrences_schedule_id", "medication_reminder_occurrences", ["schedule_id"])
    op.create_index("ix_medication_reminder_occurrences_patient_id", "medication_reminder_occurrences", ["patient_id"])
    op.create_index("ix_medication_reminder_occurrences_due_at", "medication_reminder_occurrences", ["due_at"])
    op.create_index("ix_medication_reminder_occurrences_status", "medication_reminder_occurrences", ["status"])

    # 5. Care notes
    op.create_table(
        "care_notes",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("patient_id", sa.Integer(), sa.ForeignKey("patients.id", ondelete="CASCADE"), nullable=False),
        sa.Column("household_id", sa.Integer(), sa.ForeignKey("households.id", ondelete="SET NULL"), nullable=True),
        sa.Column("created_by_user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("updated_by_user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("title", sa.String(length=160), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("category", sa.String(length=40), nullable=False, server_default="GENERAL"),
        sa.Column("visibility", sa.String(length=30), nullable=False, server_default="SHARED_CAREGIVERS"),
        sa.Column("status", sa.String(length=20), nullable=False, server_default="ACTIVE"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_care_notes_patient_id", "care_notes", ["patient_id"])
    op.create_index("ix_care_notes_household_id", "care_notes", ["household_id"])
    op.create_index("ix_care_notes_created_by_user_id", "care_notes", ["created_by_user_id"])
    op.create_index("ix_care_notes_category", "care_notes", ["category"])
    op.create_index("ix_care_notes_status", "care_notes", ["status"])

    # 6. Care tasks
    op.create_table(
        "care_tasks",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("patient_id", sa.Integer(), sa.ForeignKey("patients.id", ondelete="CASCADE"), nullable=False),
        sa.Column("household_id", sa.Integer(), sa.ForeignKey("households.id", ondelete="SET NULL"), nullable=True),
        sa.Column("title", sa.String(length=160), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("category", sa.String(length=40), nullable=False, server_default="CAREGIVING_SUPPORT"),
        sa.Column("assigned_to_user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("created_by_user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("due_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("priority", sa.String(length=20), nullable=False, server_default="NORMAL"),
        sa.Column("status", sa.String(length=20), nullable=False, server_default="PENDING"),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_by_user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("completion_notes", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_care_tasks_patient_id", "care_tasks", ["patient_id"])
    op.create_index("ix_care_tasks_household_id", "care_tasks", ["household_id"])
    op.create_index("ix_care_tasks_assigned_to_user_id", "care_tasks", ["assigned_to_user_id"])
    op.create_index("ix_care_tasks_created_by_user_id", "care_tasks", ["created_by_user_id"])
    op.create_index("ix_care_tasks_due_at", "care_tasks", ["due_at"])
    op.create_index("ix_care_tasks_status", "care_tasks", ["status"])

    # 7. Appointments
    op.create_table(
        "appointments",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("patient_id", sa.Integer(), sa.ForeignKey("patients.id", ondelete="CASCADE"), nullable=False),
        sa.Column("household_id", sa.Integer(), sa.ForeignKey("households.id", ondelete="SET NULL"), nullable=True),
        sa.Column("source_follow_up_plan_id", sa.Integer(), sa.ForeignKey("follow_up_plans.id", ondelete="SET NULL"), nullable=True),
        sa.Column("linked_report_id", sa.Integer(), sa.ForeignKey("medical_reports.id", ondelete="SET NULL"), nullable=True),
        sa.Column("provider_name", sa.String(length=160), nullable=True),
        sa.Column("hospital_id", sa.Integer(), sa.ForeignKey("hospitals.id", ondelete="SET NULL"), nullable=True),
        sa.Column("specialty", sa.String(length=80), nullable=True),
        sa.Column("appointment_title", sa.String(length=160), nullable=False),
        sa.Column("appointment_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("timezone", sa.String(length=64), nullable=False, server_default="UTC"),
        sa.Column("location", sa.String(length=255), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("source_type", sa.String(length=40), nullable=False, server_default="HOUSEHOLD_ENTERED"),
        sa.Column("status", sa.String(length=20), nullable=False, server_default="SCHEDULED"),
        sa.Column("reminder_minutes_before", sa.Integer(), nullable=True),
        sa.Column("reminder_sent_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_by_user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_appointments_patient_id", "appointments", ["patient_id"])
    op.create_index("ix_appointments_household_id", "appointments", ["household_id"])
    op.create_index("ix_appointments_source_follow_up_plan_id", "appointments", ["source_follow_up_plan_id"])
    op.create_index("ix_appointments_linked_report_id", "appointments", ["linked_report_id"])
    op.create_index("ix_appointments_hospital_id", "appointments", ["hospital_id"])
    op.create_index("ix_appointments_appointment_at", "appointments", ["appointment_at"])
    op.create_index("ix_appointments_status", "appointments", ["status"])
    op.create_index(
        "uq_appointment_follow_up",
        "appointments",
        ["source_follow_up_plan_id"],
        unique=True,
        sqlite_where=sa.text("source_follow_up_plan_id IS NOT NULL AND status != 'CANCELLED'"),
        postgresql_where=sa.text("source_follow_up_plan_id IS NOT NULL AND status != 'CANCELLED'"),
    )


def downgrade() -> None:
    op.drop_index("uq_appointment_follow_up", table_name="appointments")
    op.drop_table("appointments")
    op.drop_table("care_tasks")
    op.drop_table("care_notes")
    op.drop_table("medication_reminder_occurrences")
    op.drop_table("medication_reminder_schedules")
    op.drop_table("prescription_records")
    op.drop_index("uq_notifications_dedupe_key", table_name="notifications")
    with op.batch_alter_table("notifications") as batch_op:
        batch_op.drop_constraint("fk_notifications_patient_id", type_="foreignkey")
        batch_op.drop_index("ix_notifications_patient_id")
        batch_op.drop_column("dedupe_key")
        batch_op.drop_column("entity_id")
        batch_op.drop_column("entity_type")
        batch_op.drop_column("patient_id")
