"""Physical hospital wards, rooms, individual bed/resource units, allocations, encounters and movement history (Prompt 06).

Revision ID: 010_physical_resources_and_patient_encounters
Revises: 009_institutional_onboarding_and_staff_access
Create Date: 2026-12-08 00:35:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "010_physical_resources_and_patient_encounters"
down_revision: Union[str, Sequence[str], None] = "009_institutional_onboarding_and_staff_access"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # 1. Extend hospital_resources with tracking_mode and cleaning_count (default AGGREGATE_ONLY preserves existing records)
    with op.batch_alter_table("hospital_resources") as batch_op:
        batch_op.add_column(
            sa.Column("tracking_mode", sa.String(length=24), nullable=False, server_default="AGGREGATE_ONLY")
        )
        batch_op.add_column(
            sa.Column("cleaning_count", sa.Integer(), nullable=False, server_default="0")
        )

    # 2. Hospital Wards
    op.create_table(
        "hospital_wards",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("hospital_id", sa.Integer(), sa.ForeignKey("hospitals.id", ondelete="CASCADE"), nullable=False),
        sa.Column("department_id", sa.Integer(), sa.ForeignKey("hospital_departments.id", ondelete="CASCADE"), nullable=False),
        sa.Column("ward_name", sa.String(length=120), nullable=False),
        sa.Column("ward_code", sa.String(length=40), nullable=False),
        sa.Column("ward_type", sa.String(length=30), nullable=False, server_default="GENERAL"),
        sa.Column("floor", sa.String(length=40), nullable=True),
        sa.Column("operational_status", sa.String(length=30), nullable=False, server_default="ACTIVE"),
        sa.Column("created_by_user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("hospital_id", "ward_code", name="uq_hospital_ward_code"),
    )
    op.create_index("ix_hospital_wards_hospital_id", "hospital_wards", ["hospital_id"])
    op.create_index("ix_hospital_wards_department_id", "hospital_wards", ["department_id"])
    op.create_index("ix_hospital_wards_operational_status", "hospital_wards", ["operational_status"])

    # 3. Hospital Rooms / Bays
    op.create_table(
        "hospital_rooms",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("hospital_id", sa.Integer(), sa.ForeignKey("hospitals.id", ondelete="CASCADE"), nullable=False),
        sa.Column("ward_id", sa.Integer(), sa.ForeignKey("hospital_wards.id", ondelete="CASCADE"), nullable=False),
        sa.Column("room_number", sa.String(length=40), nullable=False),
        sa.Column("room_name", sa.String(length=120), nullable=False),
        sa.Column("room_type", sa.String(length=40), nullable=False, server_default="BAY"),
        sa.Column("operational_status", sa.String(length=30), nullable=False, server_default="ACTIVE"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("ward_id", "room_number", name="uq_ward_room_number"),
    )
    op.create_index("ix_hospital_rooms_hospital_id", "hospital_rooms", ["hospital_id"])
    op.create_index("ix_hospital_rooms_ward_id", "hospital_rooms", ["ward_id"])
    op.create_index("ix_hospital_rooms_operational_status", "hospital_rooms", ["operational_status"])

    # 4. Individual Physical Resource Units (Beds / Equipment)
    op.create_table(
        "physical_resource_units",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("hospital_id", sa.Integer(), sa.ForeignKey("hospitals.id", ondelete="CASCADE"), nullable=False),
        sa.Column("hospital_resource_id", sa.Integer(), sa.ForeignKey("hospital_resources.id", ondelete="SET NULL"), nullable=True),
        sa.Column("department_id", sa.Integer(), sa.ForeignKey("hospital_departments.id", ondelete="CASCADE"), nullable=False),
        sa.Column("ward_id", sa.Integer(), sa.ForeignKey("hospital_wards.id", ondelete="SET NULL"), nullable=True),
        sa.Column("room_id", sa.Integer(), sa.ForeignKey("hospital_rooms.id", ondelete="SET NULL"), nullable=True),
        sa.Column("unit_code", sa.String(length=60), nullable=False),
        sa.Column("unit_name", sa.String(length=120), nullable=False),
        sa.Column("resource_type", sa.String(length=30), nullable=False),
        sa.Column("operational_status", sa.String(length=30), nullable=False, server_default="OPERATIONAL"),
        sa.Column("staffing_status", sa.String(length=20), nullable=False, server_default="UNKNOWN"),
        sa.Column("allocation_state", sa.String(length=20), nullable=False, server_default="UNALLOCATED"),
        sa.Column("freshness_window_minutes", sa.Integer(), nullable=False, server_default="60"),
        sa.Column("last_verified_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("verified_by_user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("hospital_id", "unit_code", name="uq_hospital_physical_unit_code"),
    )
    op.create_index("ix_physical_resource_units_hospital_id", "physical_resource_units", ["hospital_id"])
    op.create_index("ix_physical_resource_units_hospital_resource_id", "physical_resource_units", ["hospital_resource_id"])
    op.create_index("ix_physical_resource_units_department_id", "physical_resource_units", ["department_id"])
    op.create_index("ix_physical_resource_units_ward_id", "physical_resource_units", ["ward_id"])
    op.create_index("ix_physical_resource_units_room_id", "physical_resource_units", ["room_id"])
    op.create_index("ix_physical_resource_units_resource_type", "physical_resource_units", ["resource_type"])
    op.create_index("ix_physical_resource_units_operational_status", "physical_resource_units", ["operational_status"])
    op.create_index("ix_physical_resource_units_staffing_status", "physical_resource_units", ["staffing_status"])
    op.create_index("ix_physical_resource_units_allocation_state", "physical_resource_units", ["allocation_state"])

    # 5. Extend resource_status_history cleanly for individual unit audit logging
    with op.batch_alter_table("resource_status_history") as batch_op:
        batch_op.alter_column("hospital_resource_id", existing_type=sa.Integer(), nullable=True)
        batch_op.add_column(sa.Column("physical_resource_unit_id", sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column("previous_staffing_status", sa.String(length=20), nullable=True))
        batch_op.add_column(sa.Column("new_staffing_status", sa.String(length=20), nullable=True))
        batch_op.add_column(sa.Column("reason", sa.Text(), nullable=True))
        batch_op.create_foreign_key(
            "fk_resource_status_history_physical_unit",
            "physical_resource_units",
            ["physical_resource_unit_id"],
            ["id"],
            ondelete="CASCADE",
        )
        batch_op.create_index("ix_resource_status_history_physical_resource_unit_id", ["physical_resource_unit_id"])

    # 6. Patient Encounters (Operational Hospital Visits / Admissions)
    op.create_table(
        "patient_encounters",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("hospital_id", sa.Integer(), sa.ForeignKey("hospitals.id", ondelete="CASCADE"), nullable=False),
        sa.Column("patient_id", sa.Integer(), sa.ForeignKey("patients.id", ondelete="SET NULL"), nullable=True),
        sa.Column("emergency_case_id", sa.Integer(), sa.ForeignKey("emergency_cases.id", ondelete="SET NULL"), nullable=True),
        sa.Column("encounter_reference", sa.String(length=60), nullable=False),
        sa.Column("encounter_type", sa.String(length=30), nullable=False, server_default="EMERGENCY_WALK_IN"),
        sa.Column("encounter_status", sa.String(length=30), nullable=False, server_default="ARRIVED"),
        sa.Column("identity_status", sa.String(length=30), nullable=False, server_default="LINKED"),
        sa.Column("temporary_display_name", sa.String(length=160), nullable=True),
        sa.Column("temporary_phone", sa.String(length=40), nullable=True),
        sa.Column("temporary_demographics_notes", sa.Text(), nullable=True),
        sa.Column("current_department_id", sa.Integer(), sa.ForeignKey("hospital_departments.id", ondelete="SET NULL"), nullable=True),
        sa.Column("current_ward_id", sa.Integer(), sa.ForeignKey("hospital_wards.id", ondelete="SET NULL"), nullable=True),
        sa.Column("current_room_id", sa.Integer(), sa.ForeignKey("hospital_rooms.id", ondelete="SET NULL"), nullable=True),
        sa.Column("current_bed_id", sa.Integer(), sa.ForeignKey("physical_resource_units.id", ondelete="SET NULL"), nullable=True),
        sa.Column("arrival_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("registered_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("registered_by_user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("operational_notes", sa.Text(), nullable=True),
        sa.Column("discharge_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("hospital_id", "encounter_reference", name="uq_hospital_encounter_ref"),
    )
    op.create_index("ix_patient_encounters_hospital_id", "patient_encounters", ["hospital_id"])
    op.create_index("ix_patient_encounters_patient_id", "patient_encounters", ["patient_id"])
    op.create_index("ix_patient_encounters_emergency_case_id", "patient_encounters", ["emergency_case_id"])
    op.create_index("ix_patient_encounters_encounter_status", "patient_encounters", ["encounter_status"])
    op.create_index("ix_patient_encounters_created_at", "patient_encounters", ["created_at"])
    op.create_index(
        "uq_hospital_case_encounter",
        "patient_encounters",
        ["hospital_id", "emergency_case_id"],
        unique=True,
        sqlite_where=sa.text("emergency_case_id IS NOT NULL AND encounter_status != 'CANCELLED'"),
        postgresql_where=sa.text("emergency_case_id IS NOT NULL AND encounter_status != 'CANCELLED'"),
    )

    # 7. Physical Resource Allocations (Bed / Equipment Assignments)
    op.create_table(
        "resource_allocations",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("hospital_id", sa.Integer(), sa.ForeignKey("hospitals.id", ondelete="CASCADE"), nullable=False),
        sa.Column("physical_resource_unit_id", sa.Integer(), sa.ForeignKey("physical_resource_units.id", ondelete="CASCADE"), nullable=False),
        sa.Column("patient_encounter_id", sa.Integer(), sa.ForeignKey("patient_encounters.id", ondelete="SET NULL"), nullable=True),
        sa.Column("emergency_case_id", sa.Integer(), sa.ForeignKey("emergency_cases.id", ondelete="SET NULL"), nullable=True),
        sa.Column("resource_reservation_id", sa.Integer(), sa.ForeignKey("resource_reservations.id", ondelete="SET NULL"), nullable=True),
        sa.Column("allocation_status", sa.String(length=24), nullable=False, server_default="RESERVED"),
        sa.Column("assigned_by_user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("assigned_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("occupied_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("released_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("released_by_user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("release_reason", sa.String(length=160), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_resource_allocations_hospital_id", "resource_allocations", ["hospital_id"])
    op.create_index("ix_resource_allocations_physical_resource_unit_id", "resource_allocations", ["physical_resource_unit_id"])
    op.create_index("ix_resource_allocations_patient_encounter_id", "resource_allocations", ["patient_encounter_id"])
    op.create_index("ix_resource_allocations_emergency_case_id", "resource_allocations", ["emergency_case_id"])
    op.create_index("ix_resource_allocations_resource_reservation_id", "resource_allocations", ["resource_reservation_id"])
    op.create_index("ix_resource_allocations_allocation_status", "resource_allocations", ["allocation_status"])
    op.create_index(
        "uq_unit_single_active_allocation",
        "resource_allocations",
        ["physical_resource_unit_id"],
        unique=True,
        sqlite_where=sa.text("allocation_status IN ('HELD', 'RESERVED', 'OCCUPIED')"),
        postgresql_where=sa.text("allocation_status IN ('HELD', 'RESERVED', 'OCCUPIED')"),
    )
    op.create_index(
        "uq_reservation_single_active_unit",
        "resource_allocations",
        ["resource_reservation_id"],
        unique=True,
        sqlite_where=sa.text("resource_reservation_id IS NOT NULL AND allocation_status IN ('HELD', 'RESERVED', 'OCCUPIED')"),
        postgresql_where=sa.text("resource_reservation_id IS NOT NULL AND allocation_status IN ('HELD', 'RESERVED', 'OCCUPIED')"),
    )

    # 8. Append-only Internal Patient Movement History
    op.create_table(
        "patient_movement_histories",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("hospital_id", sa.Integer(), sa.ForeignKey("hospitals.id", ondelete="CASCADE"), nullable=False),
        sa.Column("patient_encounter_id", sa.Integer(), sa.ForeignKey("patient_encounters.id", ondelete="CASCADE"), nullable=False),
        sa.Column("from_department_id", sa.Integer(), sa.ForeignKey("hospital_departments.id", ondelete="SET NULL"), nullable=True),
        sa.Column("to_department_id", sa.Integer(), sa.ForeignKey("hospital_departments.id", ondelete="SET NULL"), nullable=True),
        sa.Column("from_ward_id", sa.Integer(), sa.ForeignKey("hospital_wards.id", ondelete="SET NULL"), nullable=True),
        sa.Column("to_ward_id", sa.Integer(), sa.ForeignKey("hospital_wards.id", ondelete="SET NULL"), nullable=True),
        sa.Column("from_room_id", sa.Integer(), sa.ForeignKey("hospital_rooms.id", ondelete="SET NULL"), nullable=True),
        sa.Column("to_room_id", sa.Integer(), sa.ForeignKey("hospital_rooms.id", ondelete="SET NULL"), nullable=True),
        sa.Column("from_bed_id", sa.Integer(), sa.ForeignKey("physical_resource_units.id", ondelete="SET NULL"), nullable=True),
        sa.Column("to_bed_id", sa.Integer(), sa.ForeignKey("physical_resource_units.id", ondelete="SET NULL"), nullable=True),
        sa.Column("movement_reason", sa.String(length=255), nullable=False),
        sa.Column("clinical_authorization_ref", sa.String(length=120), nullable=True),
        sa.Column("authorized_by_doctor_user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("recorded_by_user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("moved_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_patient_movement_histories_hospital_id", "patient_movement_histories", ["hospital_id"])
    op.create_index("ix_patient_movement_histories_patient_encounter_id", "patient_movement_histories", ["patient_encounter_id"])
    op.create_index("ix_patient_movement_histories_moved_at", "patient_movement_histories", ["moved_at"])


def downgrade() -> None:
    op.drop_table("patient_movement_histories")
    op.drop_table("resource_allocations")
    op.drop_table("patient_encounters")
    with op.batch_alter_table("resource_status_history") as batch_op:
        batch_op.drop_index("ix_resource_status_history_physical_resource_unit_id")
        batch_op.drop_constraint("fk_resource_status_history_physical_unit", type_="foreignkey")
        batch_op.drop_column("reason")
        batch_op.drop_column("new_staffing_status")
        batch_op.drop_column("previous_staffing_status")
        batch_op.drop_column("physical_resource_unit_id")
        batch_op.alter_column("hospital_resource_id", existing_type=sa.Integer(), nullable=False)
    op.drop_table("physical_resource_units")
    op.drop_table("hospital_rooms")
    op.drop_table("hospital_wards")
    with op.batch_alter_table("hospital_resources") as batch_op:
        batch_op.drop_column("cleaning_count")
        batch_op.drop_column("tracking_mode")
