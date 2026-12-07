"""Household architecture, individual health identity, caregiver delegation and granular access control

Revision ID: 007_household_identity_and_caregiver_permissions
Revises: 006_post_emergency_continuity_and_outcomes
Create Date: 2026-12-07 22:20:00.000000

Downgrade Note:
- Downgrading to 006 drops the Prompt 03 household, caregiver, consent, audit, and case-grant tables
  and reverts patients.user_id / patients.family_code to NOT NULL. Any dependent patient profiles
  created with user_id IS NULL must be removed or linked before running downgrade.
"""
from datetime import datetime, timezone
from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision = "007_household_identity_and_caregiver_permissions"
down_revision = "006_post_emergency_continuity_and_outcomes"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # 1. Create households table first (referenced by emergency_cases.household_id)
    op.create_table(
        "households",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("created_by_user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=False, index=True),
        sa.Column("status", sa.String(length=20), nullable=False, server_default="ACTIVE", index=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True),
    )

    # 2. Update patients table for canonical individual identity & dependent support
    with op.batch_alter_table("patients", schema=None) as batch_op:
        batch_op.alter_column("user_id", existing_type=sa.Integer(), nullable=True)
        batch_op.alter_column("family_code", existing_type=sa.String(length=10), nullable=True)
        batch_op.add_column(sa.Column("full_name", sa.String(length=120), nullable=True))
        batch_op.add_column(sa.Column("phone", sa.String(length=30), nullable=True))
        batch_op.add_column(sa.Column("profile_type", sa.String(length=30), nullable=False, server_default="ADULT_SELF"))
        batch_op.add_column(sa.Column("managed_by_user_id", sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column("authority_type", sa.String(length=40), nullable=False, server_default="SELF_OWNED"))
        batch_op.add_column(sa.Column("authority_verification_status", sa.String(length=30), nullable=False, server_default="SELF_ASSERTED"))
        batch_op.add_column(sa.Column("created_at", sa.DateTime(timezone=True), nullable=True))
        batch_op.add_column(sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True))
        batch_op.create_index("ix_patients_managed_by_user_id", ["managed_by_user_id"], unique=False)
        batch_op.create_foreign_key("fk_patients_managed_by_user_id", "users", ["managed_by_user_id"], ["id"])

    # 3. Extend emergency_cases with initiator & household context
    with op.batch_alter_table("emergency_cases", schema=None) as batch_op:
        batch_op.add_column(sa.Column("initiated_by_user_id", sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column("household_id", sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column("authorization_context", sa.String(length=60), nullable=True))
        batch_op.create_index("ix_emergency_cases_initiated_by_user_id", ["initiated_by_user_id"], unique=False)
        batch_op.create_index("ix_emergency_cases_household_id", ["household_id"], unique=False)
        batch_op.create_foreign_key("fk_emergency_cases_initiated_by", "users", ["initiated_by_user_id"], ["id"])
        batch_op.create_foreign_key("fk_emergency_cases_household_id", "households", ["household_id"], ["id"], ondelete="SET NULL")

    # 4. Create household_account_memberships
    op.create_table(
        "household_account_memberships",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("household_id", sa.Integer(), sa.ForeignKey("households.id", ondelete="CASCADE"), nullable=False, index=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True),
        sa.Column("household_role", sa.String(length=20), nullable=False, server_default="MEMBER"),
        sa.Column("status", sa.String(length=20), nullable=False, server_default="ACTIVE", index=True),
        sa.Column("joined_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("removed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(
        "uq_household_active_account",
        "household_account_memberships",
        ["household_id", "user_id"],
        unique=True,
        sqlite_where=sa.text("status = 'ACTIVE'"),
        postgresql_where=sa.text("status = 'ACTIVE'"),
    )

    # 5. Create household_members
    op.create_table(
        "household_members",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("household_id", sa.Integer(), sa.ForeignKey("households.id", ondelete="CASCADE"), nullable=False, index=True),
        sa.Column("patient_id", sa.Integer(), sa.ForeignKey("patients.id", ondelete="CASCADE"), nullable=False, index=True),
        sa.Column("relationship_label", sa.String(length=40), nullable=False, server_default="OTHER"),
        sa.Column("membership_type", sa.String(length=30), nullable=False, server_default="SELF_MANAGED"),
        sa.Column("membership_status", sa.String(length=20), nullable=False, server_default="ACTIVE", index=True),
        sa.Column("invited_by_user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("joined_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("removed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(
        "uq_household_active_patient_member",
        "household_members",
        ["household_id", "patient_id"],
        unique=True,
        sqlite_where=sa.text("membership_status = 'ACTIVE'"),
        postgresql_where=sa.text("membership_status = 'ACTIVE'"),
    )

    # 6. Create household_invitations
    op.create_table(
        "household_invitations",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("household_id", sa.Integer(), sa.ForeignKey("households.id", ondelete="CASCADE"), nullable=False, index=True),
        sa.Column("invited_email", sa.String(length=255), nullable=False, index=True),
        sa.Column("intended_user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=True, index=True),
        sa.Column("token_hash", sa.String(length=128), nullable=False, unique=True, index=True),
        sa.Column("invited_by_user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("intended_membership_role", sa.String(length=20), nullable=False, server_default="MEMBER"),
        sa.Column("relationship_label", sa.String(length=40), nullable=False, server_default="OTHER"),
        sa.Column("status", sa.String(length=20), nullable=False, server_default="PENDING", index=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("accepted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("declined_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )

    # 7. Create caregiver_relationships
    op.create_table(
        "caregiver_relationships",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("patient_id", sa.Integer(), sa.ForeignKey("patients.id", ondelete="CASCADE"), nullable=False, index=True),
        sa.Column("caregiver_user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True),
        sa.Column("relationship_type", sa.String(length=40), nullable=False, server_default="CAREGIVER"),
        sa.Column("status", sa.String(length=20), nullable=False, server_default="PENDING", index=True),
        sa.Column("authority_type", sa.String(length=40), nullable=False, server_default="PATIENT_DELEGATED"),
        sa.Column("requested_by_user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("accepted_by_user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("requested_scopes", sa.JSON(), nullable=True),
        sa.Column("request_notes", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("approved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index(
        "uq_patient_caregiver_active_rel",
        "caregiver_relationships",
        ["patient_id", "caregiver_user_id"],
        unique=True,
        sqlite_where=sa.text("status = 'ACTIVE'"),
        postgresql_where=sa.text("status = 'ACTIVE'"),
    )

    # 8. Create patient_access_grants
    op.create_table(
        "patient_access_grants",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("patient_id", sa.Integer(), sa.ForeignKey("patients.id", ondelete="CASCADE"), nullable=False, index=True),
        sa.Column("grantee_user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True),
        sa.Column("caregiver_relationship_id", sa.Integer(), sa.ForeignKey("caregiver_relationships.id", ondelete="SET NULL"), nullable=True, index=True),
        sa.Column("granted_by_user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("scope", sa.String(length=50), nullable=False, index=True),
        sa.Column("status", sa.String(length=20), nullable=False, server_default="ACTIVE", index=True),
        sa.Column("valid_from", sa.DateTime(timezone=True), nullable=False),
        sa.Column("valid_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_by_user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("revocation_reason", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(
        "uq_patient_grantee_active_scope",
        "patient_access_grants",
        ["patient_id", "grantee_user_id", "scope"],
        unique=True,
        sqlite_where=sa.text("status = 'ACTIVE'"),
        postgresql_where=sa.text("status = 'ACTIVE'"),
    )

    # 9. Create consent_records
    op.create_table(
        "consent_records",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("patient_id", sa.Integer(), sa.ForeignKey("patients.id", ondelete="CASCADE"), nullable=False, index=True),
        sa.Column("actor_user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=True, index=True),
        sa.Column("grantee_user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=True, index=True),
        sa.Column("access_grant_id", sa.Integer(), sa.ForeignKey("patient_access_grants.id", ondelete="SET NULL"), nullable=True, index=True),
        sa.Column("consent_type", sa.String(length=50), nullable=False, index=True),
        sa.Column("consent_version", sa.String(length=20), nullable=False, server_default="1.0"),
        sa.Column("action", sa.String(length=30), nullable=False, index=True),
        sa.Column("recorded_at", sa.DateTime(timezone=True), nullable=False, index=True),
        sa.Column("purpose", sa.String(length=160), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
    )

    # 10. Create access_audit_events
    op.create_table(
        "access_audit_events",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("actor_user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=True, index=True),
        sa.Column("patient_id", sa.Integer(), sa.ForeignKey("patients.id", ondelete="SET NULL"), nullable=True, index=True),
        sa.Column("household_id", sa.Integer(), sa.ForeignKey("households.id", ondelete="SET NULL"), nullable=True, index=True),
        sa.Column("action", sa.String(length=60), nullable=False, index=True),
        sa.Column("permission_scope", sa.String(length=50), nullable=True),
        sa.Column("outcome", sa.String(length=20), nullable=False, server_default="ALLOWED"),
        sa.Column("entity_type", sa.String(length=50), nullable=True),
        sa.Column("entity_id", sa.Integer(), nullable=True),
        sa.Column("detail", sa.String(length=255), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, index=True),
    )

    # 11. Create emergency_case_access_grants
    op.create_table(
        "emergency_case_access_grants",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("emergency_case_id", sa.Integer(), sa.ForeignKey("emergency_cases.id", ondelete="CASCADE"), nullable=False, index=True),
        sa.Column("doctor_user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True),
        sa.Column("granted_by_user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("purpose", sa.String(length=80), nullable=False, server_default="PRE_HOSPITAL_COORDINATION"),
        sa.Column("status", sa.String(length=20), nullable=False, server_default="ACTIVE", index=True),
        sa.Column("valid_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(
        "uq_case_doctor_active_grant",
        "emergency_case_access_grants",
        ["emergency_case_id", "doctor_user_id"],
        unique=True,
        sqlite_where=sa.text("status = 'ACTIVE'"),
        postgresql_where=sa.text("status = 'ACTIVE'"),
    )

    # 12. Non-destructive data backfill: record legacy family links in consent_records as EXPIRED/requiring renewed consent
    conn = op.get_bind()
    now = datetime.now(timezone.utc)
    legacy_rows = conn.execute(
        sa.text("SELECT id, linked_patient_id FROM users WHERE linked_patient_id IS NOT NULL")
    ).fetchall()
    for user_id, linked_patient_id in legacy_rows:
        conn.execute(
            sa.text(
                "INSERT INTO consent_records (patient_id, actor_user_id, grantee_user_id, consent_type, consent_version, action, recorded_at, purpose, notes) "
                "VALUES (:pid, :uid, :uid, 'LEGACY_MIGRATION_NOTICE', '1.0', 'EXPIRED', :now, :purpose, :notes)"
            ),
            {
                "pid": linked_patient_id,
                "uid": user_id,
                "now": now,
                "purpose": "Legacy 1:1 family link deprecated in Prompt 03",
                "notes": "Historical link retained for migration audit only; explicit household invitation and PatientAccessGrant consent required.",
            },
        )


def downgrade() -> None:
    op.drop_index("uq_case_doctor_active_grant", table_name="emergency_case_access_grants")
    op.drop_table("emergency_case_access_grants")
    op.drop_table("access_audit_events")
    op.drop_table("consent_records")
    op.drop_index("uq_patient_grantee_active_scope", table_name="patient_access_grants")
    op.drop_table("patient_access_grants")
    op.drop_index("uq_patient_caregiver_active_rel", table_name="caregiver_relationships")
    op.drop_table("caregiver_relationships")
    op.drop_table("household_invitations")
    op.drop_index("uq_household_active_patient_member", table_name="household_members")
    op.drop_table("household_members")
    op.drop_index("uq_household_active_account", table_name="household_account_memberships")
    op.drop_table("household_account_memberships")

    with op.batch_alter_table("emergency_cases", schema=None) as batch_op:
        batch_op.drop_constraint("fk_emergency_cases_household_id", type_="foreignkey")
        batch_op.drop_constraint("fk_emergency_cases_initiated_by", type_="foreignkey")
        batch_op.drop_index("ix_emergency_cases_household_id")
        batch_op.drop_index("ix_emergency_cases_initiated_by_user_id")
        batch_op.drop_column("authorization_context")
        batch_op.drop_column("household_id")
        batch_op.drop_column("initiated_by_user_id")

    with op.batch_alter_table("patients", schema=None) as batch_op:
        batch_op.drop_constraint("fk_patients_managed_by_user_id", type_="foreignkey")
        batch_op.drop_index("ix_patients_managed_by_user_id")
        batch_op.drop_column("updated_at")
        batch_op.drop_column("created_at")
        batch_op.drop_column("authority_verification_status")
        batch_op.drop_column("authority_type")
        batch_op.drop_column("managed_by_user_id")
        batch_op.drop_column("profile_type")
        batch_op.drop_column("phone")
        batch_op.drop_column("full_name")
        batch_op.alter_column("family_code", existing_type=sa.String(length=10), nullable=False)
        batch_op.alter_column("user_id", existing_type=sa.Integer(), nullable=False)

    op.drop_table("households")
