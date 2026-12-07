"""012_family_emergency_and_prearrival_coordination

Revision ID: 012_family_emergency_and_prearrival_coordination
Revises: 011_doctor_roster_and_clinical_coordination
Create Date: 2026-12-08 02:00:00.000000

Adds nullable SOS coordinates, ReferralRequest pre-arrival origin metadata,
EmergencyIncidentReport audio/transcription provenance metadata,
EmergencyInformationSharingGrant, and EmergencyLocationUpdate.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "012_family_emergency_and_prearrival_coordination"
down_revision: Union[str, None] = "011_doctor_roster_and_clinical_coordination"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    existing_tables = set(insp.get_table_names())

    # 1. Create emergency_information_sharing_grants before adding FK from referral_requests
    if "emergency_information_sharing_grants" not in existing_tables:
        op.create_table(
            "emergency_information_sharing_grants",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("emergency_case_id", sa.Integer(), sa.ForeignKey("emergency_cases.id", ondelete="CASCADE"), nullable=False),
            sa.Column("patient_id", sa.Integer(), sa.ForeignKey("patients.id", ondelete="CASCADE"), nullable=False),
            sa.Column("recipient_hospital_id", sa.Integer(), sa.ForeignKey("hospitals.id", ondelete="CASCADE"), nullable=False),
            sa.Column("granted_by_user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
            sa.Column("approved_categories", sa.JSON(), nullable=False),
            sa.Column("approved_report_ids", sa.JSON(), nullable=False),
            sa.Column("purpose", sa.Text(), nullable=True),
            sa.Column("grant_status", sa.String(length=24), nullable=False, server_default="ACTIVE"),
            sa.Column("granted_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("revoked_by_user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
            sa.Column("revocation_reason", sa.Text(), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        )
        op.create_index("ix_eisg_case", "emergency_information_sharing_grants", ["emergency_case_id"])
        op.create_index("ix_eisg_patient", "emergency_information_sharing_grants", ["patient_id"])
        op.create_index("ix_eisg_hospital", "emergency_information_sharing_grants", ["recipient_hospital_id"])
        op.create_index("ix_eisg_status", "emergency_information_sharing_grants", ["grant_status"])

    # 2. Create emergency_location_updates
    if "emergency_location_updates" not in existing_tables:
        op.create_table(
            "emergency_location_updates",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("emergency_case_id", sa.Integer(), sa.ForeignKey("emergency_cases.id", ondelete="CASCADE"), nullable=False),
            sa.Column("reported_by_user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
            sa.Column("lat", sa.Float(), nullable=False),
            sa.Column("lng", sa.Float(), nullable=False),
            sa.Column("accuracy_meters", sa.Float(), nullable=True),
            sa.Column("location_source", sa.String(length=40), nullable=False, server_default="PATIENT_DEVICE"),
            sa.Column("subject_type", sa.String(length=30), nullable=False, server_default="PATIENT"),
            sa.Column("location_note", sa.String(length=300), nullable=True),
            sa.Column("recorded_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        )
        op.create_index("ix_elu_case", "emergency_location_updates", ["emergency_case_id"])
        op.create_index("ix_elu_recorded_at", "emergency_location_updates", ["recorded_at"])

    # 3. Allow nullable lat/lng on emergency_cases so minimal SOS never blocks on missing GPS
    with op.batch_alter_table("emergency_cases") as batch_op:
        batch_op.alter_column("lat", existing_type=sa.Float(), nullable=True)
        batch_op.alter_column("lng", existing_type=sa.Float(), nullable=True)

    # 4. Extend referral_requests with pre-arrival origin and sharing grant linkage
    ref_cols = {c["name"] for c in insp.get_columns("referral_requests")}
    with op.batch_alter_table("referral_requests") as batch_op:
        if "request_origin" not in ref_cols:
            batch_op.add_column(
                sa.Column("request_origin", sa.String(length=40), nullable=False, server_default="CLINICIAN_REFERRAL")
            )
            batch_op.create_index("ix_referral_requests_origin", ["request_origin"])
        if "initiated_by_user_id" not in ref_cols:
            batch_op.add_column(sa.Column("initiated_by_user_id", sa.Integer(), nullable=True))
        if "is_general_intake" not in ref_cols:
            batch_op.add_column(
                sa.Column("is_general_intake", sa.Boolean(), nullable=False, server_default=sa.text("0"))
            )
        if "sharing_grant_id" not in ref_cols:
            batch_op.add_column(sa.Column("sharing_grant_id", sa.Integer(), nullable=True))

    # 5. Extend emergency_incident_reports with audio MIME, duration, transcript & provenance
    inc_cols = {c["name"] for c in insp.get_columns("emergency_incident_reports")}
    with op.batch_alter_table("emergency_incident_reports") as batch_op:
        if "audio_mime_type" not in inc_cols:
            batch_op.add_column(sa.Column("audio_mime_type", sa.String(length=80), nullable=True))
        if "audio_duration_seconds" not in inc_cols:
            batch_op.add_column(sa.Column("audio_duration_seconds", sa.Float(), nullable=True))
        if "transcribed_text" not in inc_cols:
            batch_op.add_column(sa.Column("transcribed_text", sa.Text(), nullable=True))
        if "transcription_provenance" not in inc_cols:
            batch_op.add_column(sa.Column("transcription_provenance", sa.String(length=40), nullable=True))


def downgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    existing_tables = set(insp.get_table_names())

    inc_cols = {c["name"] for c in insp.get_columns("emergency_incident_reports")}
    with op.batch_alter_table("emergency_incident_reports") as batch_op:
        for col in ("transcription_provenance", "transcribed_text", "audio_duration_seconds", "audio_mime_type"):
            if col in inc_cols:
                batch_op.drop_column(col)

    ref_cols = {c["name"] for c in insp.get_columns("referral_requests")}
    with op.batch_alter_table("referral_requests") as batch_op:
        if "request_origin" in ref_cols:
            try:
                batch_op.drop_index("ix_referral_requests_origin")
            except Exception:
                pass
            batch_op.drop_column("request_origin")
        for col in ("sharing_grant_id", "is_general_intake", "initiated_by_user_id"):
            if col in ref_cols:
                batch_op.drop_column(col)

    # Restore non-null lat/lng only for valid rows (coalesce nulls safely on downgrade)
    op.execute(sa.text("UPDATE emergency_cases SET lat = 0.0 WHERE lat IS NULL"))
    op.execute(sa.text("UPDATE emergency_cases SET lng = 0.0 WHERE lng IS NULL"))
    with op.batch_alter_table("emergency_cases") as batch_op:
        batch_op.alter_column("lat", existing_type=sa.Float(), nullable=False)
        batch_op.alter_column("lng", existing_type=sa.Float(), nullable=False)

    if "emergency_location_updates" in existing_tables:
        op.drop_table("emergency_location_updates")
    if "emergency_information_sharing_grants" in existing_tables:
        op.drop_table("emergency_information_sharing_grants")
