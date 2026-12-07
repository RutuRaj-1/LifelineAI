"""Institutional onboarding, verification lifecycle, hospital staff memberships, invitations, and doctor credentials (Prompt 05).

Revision ID: 009_institutional_onboarding_and_staff_access
Revises: 008_family_care_workspace_and_reminders
Create Date: 2026-12-07 23:05:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "009_institutional_onboarding_and_staff_access"
down_revision: Union[str, Sequence[str], None] = "008_family_care_workspace_and_reminders"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # 1. Extend hospitals (nullable coordinates & institutional profile metadata)
    with op.batch_alter_table("hospitals") as batch_op:
        batch_op.alter_column("lat", existing_type=sa.Float(), nullable=True)
        batch_op.alter_column("lng", existing_type=sa.Float(), nullable=True)
        batch_op.add_column(sa.Column("operational_status", sa.String(length=30), nullable=False, server_default="ACTIVE"))
        batch_op.add_column(sa.Column("legal_name", sa.String(length=200), nullable=True))
        batch_op.add_column(sa.Column("registration_reference", sa.String(length=120), nullable=True))
        batch_op.add_column(sa.Column("state", sa.String(length=80), nullable=True))
        batch_op.add_column(sa.Column("postal_code", sa.String(length=20), nullable=True))
        batch_op.add_column(sa.Column("emergency_phone", sa.String(length=30), nullable=True))
        batch_op.add_column(sa.Column("website", sa.String(length=255), nullable=True))

    # 2. Extend doctors with department, registration metadata & credential status
    with op.batch_alter_table("doctors") as batch_op:
        batch_op.add_column(sa.Column("department_id", sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column("registration_reference", sa.String(length=120), nullable=True))
        batch_op.add_column(sa.Column("registration_authority", sa.String(length=160), nullable=True))
        batch_op.add_column(sa.Column("credential_status", sa.String(length=30), nullable=False, server_default="PENDING_REVIEW"))
        batch_op.create_foreign_key(
            "fk_doctors_department_id", "hospital_departments", ["department_id"], ["id"], ondelete="SET NULL"
        )
        batch_op.create_index("ix_doctors_department_id", ["department_id"])
        batch_op.create_index("ix_doctors_credential_status", ["credential_status"])

    # 3. Hospital onboarding applications
    op.create_table(
        "hospital_onboarding_applications",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("applicant_user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("hospital_id", sa.Integer(), sa.ForeignKey("hospitals.id", ondelete="SET NULL"), nullable=True),
        sa.Column("legal_name", sa.String(length=200), nullable=False),
        sa.Column("public_name", sa.String(length=160), nullable=False),
        sa.Column("institution_type", sa.String(length=50), nullable=False, server_default="GENERAL"),
        sa.Column("registration_reference", sa.String(length=120), nullable=True),
        sa.Column("address", sa.String(length=255), nullable=False),
        sa.Column("city", sa.String(length=80), nullable=False),
        sa.Column("state", sa.String(length=80), nullable=True),
        sa.Column("postal_code", sa.String(length=20), nullable=True),
        sa.Column("phone", sa.String(length=30), nullable=False),
        sa.Column("emergency_phone", sa.String(length=30), nullable=True),
        sa.Column("official_email", sa.String(length=160), nullable=False),
        sa.Column("website", sa.String(length=255), nullable=True),
        sa.Column("lat", sa.Float(), nullable=True),
        sa.Column("lng", sa.Float(), nullable=True),
        sa.Column("representative_name", sa.String(length=120), nullable=False),
        sa.Column("representative_designation", sa.String(length=120), nullable=False),
        sa.Column("representative_contact", sa.String(length=60), nullable=False),
        sa.Column("representative_relationship", sa.String(length=80), nullable=False, server_default="AUTHORIZED_REPRESENTATIVE"),
        sa.Column("acknowledge_authority", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("application_status", sa.String(length=30), nullable=False, server_default="DRAFT"),
        sa.Column("clarification_request_notes", sa.Text(), nullable=True),
        sa.Column("clarification_response_notes", sa.Text(), nullable=True),
        sa.Column("review_notes", sa.Text(), nullable=True),
        sa.Column("rejection_reason", sa.Text(), nullable=True),
        sa.Column("submitted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("reviewed_by_user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_hospital_onboarding_applications_applicant_user_id", "hospital_onboarding_applications", ["applicant_user_id"])
    op.create_index("ix_hospital_onboarding_applications_hospital_id", "hospital_onboarding_applications", ["hospital_id"])
    op.create_index("ix_hospital_onboarding_applications_registration_reference", "hospital_onboarding_applications", ["registration_reference"])
    op.create_index("ix_hospital_onboarding_applications_official_email", "hospital_onboarding_applications", ["official_email"])
    op.create_index("ix_hospital_onboarding_applications_application_status", "hospital_onboarding_applications", ["application_status"])

    # 4. Institutional verification documents
    op.create_table(
        "institutional_verification_documents",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("application_id", sa.Integer(), sa.ForeignKey("hospital_onboarding_applications.id", ondelete="CASCADE"), nullable=False),
        sa.Column("document_type", sa.String(length=60), nullable=False),
        sa.Column("original_filename", sa.String(length=255), nullable=False),
        sa.Column("storage_reference", sa.String(length=255), nullable=False),
        sa.Column("uploaded_by_user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("uploaded_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("verification_status", sa.String(length=30), nullable=False, server_default="UNVERIFIED"),
        sa.Column("reviewed_by_user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("review_notes", sa.Text(), nullable=True),
    )
    op.create_index("ix_institutional_verification_documents_application_id", "institutional_verification_documents", ["application_id"])

    # 5. Hospital verification event audit history
    op.create_table(
        "hospital_verification_events",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("application_id", sa.Integer(), sa.ForeignKey("hospital_onboarding_applications.id", ondelete="SET NULL"), nullable=True),
        sa.Column("hospital_id", sa.Integer(), sa.ForeignKey("hospitals.id", ondelete="CASCADE"), nullable=True),
        sa.Column("actor_user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("event_type", sa.String(length=50), nullable=False),
        sa.Column("previous_status", sa.String(length=40), nullable=True),
        sa.Column("new_status", sa.String(length=40), nullable=False),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_hospital_verification_events_application_id", "hospital_verification_events", ["application_id"])
    op.create_index("ix_hospital_verification_events_hospital_id", "hospital_verification_events", ["hospital_id"])
    op.create_index("ix_hospital_verification_events_actor_user_id", "hospital_verification_events", ["actor_user_id"])
    op.create_index("ix_hospital_verification_events_event_type", "hospital_verification_events", ["event_type"])
    op.create_index("ix_hospital_verification_events_created_at", "hospital_verification_events", ["created_at"])

    # 6. Hospital staff memberships
    op.create_table(
        "hospital_staff_memberships",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("hospital_id", sa.Integer(), sa.ForeignKey("hospitals.id", ondelete="CASCADE"), nullable=False),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("staff_role", sa.String(length=40), nullable=False),
        sa.Column("employee_reference", sa.String(length=80), nullable=True),
        sa.Column("department_id", sa.Integer(), sa.ForeignKey("hospital_departments.id", ondelete="SET NULL"), nullable=True),
        sa.Column("membership_status", sa.String(length=30), nullable=False, server_default="ACTIVE"),
        sa.Column("invited_by_user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("approved_by_user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("activated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("suspended_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("status_reason", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_hospital_staff_memberships_hospital_id", "hospital_staff_memberships", ["hospital_id"])
    op.create_index("ix_hospital_staff_memberships_user_id", "hospital_staff_memberships", ["user_id"])
    op.create_index("ix_hospital_staff_memberships_staff_role", "hospital_staff_memberships", ["staff_role"])
    op.create_index("ix_hospital_staff_memberships_department_id", "hospital_staff_memberships", ["department_id"])
    op.create_index("ix_hospital_staff_memberships_membership_status", "hospital_staff_memberships", ["membership_status"])
    op.create_index(
        "uq_hospital_active_staff_user",
        "hospital_staff_memberships",
        ["user_id"],
        unique=True,
        sqlite_where=sa.text("membership_status IN ('PENDING_ACTIVATION', 'ACTIVE', 'SUSPENDED')"),
        postgresql_where=sa.text("membership_status IN ('PENDING_ACTIVATION', 'ACTIVE', 'SUSPENDED')"),
    )

    # 7. Hospital staff invitations
    op.create_table(
        "hospital_staff_invitations",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("hospital_id", sa.Integer(), sa.ForeignKey("hospitals.id", ondelete="CASCADE"), nullable=False),
        sa.Column("intended_email", sa.String(length=255), nullable=False),
        sa.Column("intended_user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("staff_role", sa.String(length=40), nullable=False),
        sa.Column("department_id", sa.Integer(), sa.ForeignKey("hospital_departments.id", ondelete="SET NULL"), nullable=True),
        sa.Column("token_hash", sa.String(length=128), nullable=False, unique=True),
        sa.Column("invited_by_user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False, server_default="PENDING"),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("accepted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("accepted_by_user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_hospital_staff_invitations_hospital_id", "hospital_staff_invitations", ["hospital_id"])
    op.create_index("ix_hospital_staff_invitations_intended_email", "hospital_staff_invitations", ["intended_email"])
    op.create_index("ix_hospital_staff_invitations_intended_user_id", "hospital_staff_invitations", ["intended_user_id"])
    op.create_index("ix_hospital_staff_invitations_department_id", "hospital_staff_invitations", ["department_id"])
    op.create_index("ix_hospital_staff_invitations_token_hash", "hospital_staff_invitations", ["token_hash"])
    op.create_index("ix_hospital_staff_invitations_status", "hospital_staff_invitations", ["status"])

    # 8. Doctor credentials
    op.create_table(
        "doctor_credentials",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("doctor_id", sa.Integer(), sa.ForeignKey("doctors.id", ondelete="CASCADE"), nullable=False),
        sa.Column("hospital_id", sa.Integer(), sa.ForeignKey("hospitals.id", ondelete="CASCADE"), nullable=False),
        sa.Column("registration_reference", sa.String(length=120), nullable=False),
        sa.Column("registration_authority", sa.String(length=160), nullable=False),
        sa.Column("documented_qualification", sa.String(length=160), nullable=False),
        sa.Column("documented_specialty", sa.String(length=100), nullable=False),
        sa.Column("credential_status", sa.String(length=30), nullable=False, server_default="PENDING_REVIEW"),
        sa.Column("evidence_reference", sa.String(length=255), nullable=True),
        sa.Column("evidence_filename", sa.String(length=255), nullable=True),
        sa.Column("submitted_by_user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("reviewed_by_user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("review_notes", sa.Text(), nullable=True),
        sa.Column("rejection_reason", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_doctor_credentials_doctor_id", "doctor_credentials", ["doctor_id"])
    op.create_index("ix_doctor_credentials_hospital_id", "doctor_credentials", ["hospital_id"])
    op.create_index("ix_doctor_credentials_credential_status", "doctor_credentials", ["credential_status"])


def downgrade() -> None:
    op.drop_table("doctor_credentials")
    op.drop_table("hospital_staff_invitations")
    op.drop_index("uq_hospital_active_staff_user", table_name="hospital_staff_memberships")
    op.drop_table("hospital_staff_memberships")
    op.drop_table("hospital_verification_events")
    op.drop_table("institutional_verification_documents")
    op.drop_table("hospital_onboarding_applications")

    with op.batch_alter_table("doctors") as batch_op:
        batch_op.drop_constraint("fk_doctors_department_id", type_="foreignkey")
        batch_op.drop_index("ix_doctors_credential_status")
        batch_op.drop_index("ix_doctors_department_id")
        batch_op.drop_column("credential_status")
        batch_op.drop_column("registration_authority")
        batch_op.drop_column("registration_reference")
        batch_op.drop_column("department_id")

    with op.batch_alter_table("hospitals") as batch_op:
        batch_op.drop_column("website")
        batch_op.drop_column("emergency_phone")
        batch_op.drop_column("postal_code")
        batch_op.drop_column("state")
        batch_op.drop_column("registration_reference")
        batch_op.drop_column("legal_name")
        batch_op.drop_column("operational_status")
        batch_op.alter_column("lng", existing_type=sa.Float(), nullable=False)
        batch_op.alter_column("lat", existing_type=sa.Float(), nullable=False)
