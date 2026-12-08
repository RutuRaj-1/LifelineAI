"""014_post_emergency_continuity_and_longitudinal_integration

Revision ID: 014_post_emergency_continuity
Revises: 013_evidence_grounded_ai_intelligence
Create Date: 2026-12-08 11:15:00.000000

Extends longitudinal continuity & verification schema:
- medical_reports: optional emergency_case_id, patient_encounter_id linkage
- emergency_outcomes: encounter_id, admitted_department, transferred_to_facility, source_references, idempotency_key
- discharge_summaries: encounter_id, source_ai_draft_id, generation_mode, source_version_snapshot, uq_case_current_approved_discharge
- medication_reconciliations: encounter_id, previous_prescription_id, previous_fact_id, promoted_prescription_id, supersedes_reconciliation_id, effective_date, ambiguous_match_flagged, verification_notes, idempotency_key
- follow_up_plans: encounter_id, provider_name, timeframe_text, coordinating_party, source_references
- medication_reminder_schedules: effective_date, sync_notice, source_reconciliation_id
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "014_post_emergency_continuity"
down_revision: Union[str, None] = "013_evidence_grounded_ai_intelligence"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)

    # 1. medical_reports
    mr_cols = {c["name"] for c in insp.get_columns("medical_reports")}
    with op.batch_alter_table("medical_reports") as batch_op:
        if "emergency_case_id" not in mr_cols:
            batch_op.add_column(sa.Column("emergency_case_id", sa.Integer(), nullable=True))
            batch_op.create_index("ix_medical_reports_case_id", ["emergency_case_id"])
            batch_op.create_foreign_key(
                "fk_mr_emergency_case",
                "emergency_cases",
                ["emergency_case_id"],
                ["id"],
                ondelete="SET NULL",
            )
        if "patient_encounter_id" not in mr_cols:
            batch_op.add_column(sa.Column("patient_encounter_id", sa.Integer(), nullable=True))
            batch_op.create_index("ix_medical_reports_encounter_id", ["patient_encounter_id"])
            batch_op.create_foreign_key(
                "fk_mr_patient_encounter",
                "patient_encounters",
                ["patient_encounter_id"],
                ["id"],
                ondelete="SET NULL",
            )

    # 2. emergency_outcomes
    eo_cols = {c["name"] for c in insp.get_columns("emergency_outcomes")}
    with op.batch_alter_table("emergency_outcomes") as batch_op:
        if "encounter_id" not in eo_cols:
            batch_op.add_column(sa.Column("encounter_id", sa.Integer(), nullable=True))
            batch_op.create_index("ix_emergency_outcomes_encounter_id", ["encounter_id"])
            batch_op.create_foreign_key(
                "fk_eo_encounter",
                "patient_encounters",
                ["encounter_id"],
                ["id"],
                ondelete="SET NULL",
            )
        if "admitted_department" not in eo_cols:
            batch_op.add_column(sa.Column("admitted_department", sa.String(length=120), nullable=True))
        if "transferred_to_facility" not in eo_cols:
            batch_op.add_column(sa.Column("transferred_to_facility", sa.String(length=160), nullable=True))
        if "source_references" not in eo_cols:
            batch_op.add_column(sa.Column("source_references", sa.JSON(), nullable=True))
        if "idempotency_key" not in eo_cols:
            batch_op.add_column(sa.Column("idempotency_key", sa.String(length=80), nullable=True))
            batch_op.create_index("ix_eo_idempotency_key", ["idempotency_key"], unique=True)

    # 3. discharge_summaries
    ds_cols = {c["name"] for c in insp.get_columns("discharge_summaries")}
    ds_indexes = {idx["name"] for idx in insp.get_indexes("discharge_summaries")}
    with op.batch_alter_table("discharge_summaries") as batch_op:
        if "encounter_id" not in ds_cols:
            batch_op.add_column(sa.Column("encounter_id", sa.Integer(), nullable=True))
            batch_op.create_index("ix_discharge_summaries_encounter_id", ["encounter_id"])
            batch_op.create_foreign_key(
                "fk_ds_encounter",
                "patient_encounters",
                ["encounter_id"],
                ["id"],
                ondelete="SET NULL",
            )
        if "source_ai_draft_id" not in ds_cols:
            batch_op.add_column(sa.Column("source_ai_draft_id", sa.Integer(), nullable=True))
            batch_op.create_index("ix_discharge_summaries_ai_draft_id", ["source_ai_draft_id"])
            batch_op.create_foreign_key(
                "fk_ds_ai_draft",
                "ai_context_drafts",
                ["source_ai_draft_id"],
                ["id"],
                ondelete="SET NULL",
            )
        if "generation_mode" not in ds_cols:
            batch_op.add_column(sa.Column("generation_mode", sa.String(length=32), nullable=True))
        if "source_version_snapshot" not in ds_cols:
            batch_op.add_column(sa.Column("source_version_snapshot", sa.JSON(), nullable=True))
        if "uq_case_current_approved_discharge" not in ds_indexes:
            batch_op.create_index(
                "uq_case_current_approved_discharge",
                ["emergency_case_id"],
                unique=True,
                sqlite_where=sa.text("is_current_approved = 1"),
                postgresql_where=sa.text("is_current_approved = true"),
            )

    # 4. medication_reconciliations
    mr_rec_cols = {c["name"] for c in insp.get_columns("medication_reconciliations")}
    with op.batch_alter_table("medication_reconciliations") as batch_op:
        if "encounter_id" not in mr_rec_cols:
            batch_op.add_column(sa.Column("encounter_id", sa.Integer(), nullable=True))
            batch_op.create_index("ix_medrec_encounter_id", ["encounter_id"])
            batch_op.create_foreign_key(
                "fk_medrec_encounter",
                "patient_encounters",
                ["encounter_id"],
                ["id"],
                ondelete="SET NULL",
            )
        if "previous_prescription_id" not in mr_rec_cols:
            batch_op.add_column(sa.Column("previous_prescription_id", sa.Integer(), nullable=True))
            batch_op.create_index("ix_medrec_prev_rx", ["previous_prescription_id"])
            batch_op.create_foreign_key(
                "fk_medrec_prev_rx",
                "prescription_records",
                ["previous_prescription_id"],
                ["id"],
                ondelete="SET NULL",
            )
        if "previous_fact_id" not in mr_rec_cols:
            batch_op.add_column(sa.Column("previous_fact_id", sa.Integer(), nullable=True))
            batch_op.create_index("ix_medrec_prev_fact", ["previous_fact_id"])
            batch_op.create_foreign_key(
                "fk_medrec_prev_fact",
                "patient_clinical_facts",
                ["previous_fact_id"],
                ["id"],
                ondelete="SET NULL",
            )
        if "promoted_prescription_id" not in mr_rec_cols:
            batch_op.add_column(sa.Column("promoted_prescription_id", sa.Integer(), nullable=True))
            batch_op.create_index("ix_medrec_promoted_rx", ["promoted_prescription_id"])
            batch_op.create_foreign_key(
                "fk_medrec_promoted_rx",
                "prescription_records",
                ["promoted_prescription_id"],
                ["id"],
                ondelete="SET NULL",
            )
        if "supersedes_reconciliation_id" not in mr_rec_cols:
            batch_op.add_column(sa.Column("supersedes_reconciliation_id", sa.Integer(), nullable=True))
            batch_op.create_index("ix_medrec_supersedes", ["supersedes_reconciliation_id"])
            batch_op.create_foreign_key(
                "fk_medrec_supersedes",
                "medication_reconciliations",
                ["supersedes_reconciliation_id"],
                ["id"],
                ondelete="SET NULL",
            )
        if "effective_date" not in mr_rec_cols:
            batch_op.add_column(sa.Column("effective_date", sa.String(length=30), nullable=True))
        if "ambiguous_match_flagged" not in mr_rec_cols:
            batch_op.add_column(
                sa.Column("ambiguous_match_flagged", sa.Boolean(), nullable=False, server_default=sa.text("0"))
            )
        if "verification_notes" not in mr_rec_cols:
            batch_op.add_column(sa.Column("verification_notes", sa.Text(), nullable=True))
        if "idempotency_key" not in mr_rec_cols:
            batch_op.add_column(sa.Column("idempotency_key", sa.String(length=80), nullable=True))
            batch_op.create_index("ix_medrec_idempotency_key", ["idempotency_key"], unique=True)

    # 5. follow_up_plans
    fu_cols = {c["name"] for c in insp.get_columns("follow_up_plans")}
    with op.batch_alter_table("follow_up_plans") as batch_op:
        if "encounter_id" not in fu_cols:
            batch_op.add_column(sa.Column("encounter_id", sa.Integer(), nullable=True))
            batch_op.create_index("ix_followup_encounter_id", ["encounter_id"])
            batch_op.create_foreign_key(
                "fk_followup_encounter",
                "patient_encounters",
                ["encounter_id"],
                ["id"],
                ondelete="SET NULL",
            )
        if "provider_name" not in fu_cols:
            batch_op.add_column(sa.Column("provider_name", sa.String(length=160), nullable=True))
        if "timeframe_text" not in fu_cols:
            batch_op.add_column(sa.Column("timeframe_text", sa.String(length=120), nullable=True))
        if "coordinating_party" not in fu_cols:
            batch_op.add_column(
                sa.Column("coordinating_party", sa.String(length=30), nullable=False, server_default="SHARED")
            )
        if "source_references" not in fu_cols:
            batch_op.add_column(sa.Column("source_references", sa.JSON(), nullable=True))

    # 6. medication_reminder_schedules
    rem_cols = {c["name"] for c in insp.get_columns("medication_reminder_schedules")}
    with op.batch_alter_table("medication_reminder_schedules") as batch_op:
        if "effective_date" not in rem_cols:
            batch_op.add_column(sa.Column("effective_date", sa.String(length=30), nullable=True))
        if "sync_notice" not in rem_cols:
            batch_op.add_column(sa.Column("sync_notice", sa.Text(), nullable=True))
        if "source_reconciliation_id" not in rem_cols:
            batch_op.add_column(sa.Column("source_reconciliation_id", sa.Integer(), nullable=True))
            batch_op.create_index("ix_remsched_source_medrec", ["source_reconciliation_id"])
            batch_op.create_foreign_key(
                "fk_remsched_source_medrec",
                "medication_reconciliations",
                ["source_reconciliation_id"],
                ["id"],
                ondelete="SET NULL",
            )


def _safe_drop_cols_and_fks(table: str, fk_names: list[str], idx_names: list[str], col_names: list[str]) -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    existing_cols = {c["name"] for c in insp.get_columns(table)}
    existing_idxs = {i["name"] for i in insp.get_indexes(table)}
    existing_fks = {fk["name"] for fk in insp.get_foreign_keys(table) if fk.get("name")}
    with op.batch_alter_table(table) as batch_op:
        for fk in fk_names:
            if fk in existing_fks:
                try:
                    batch_op.drop_constraint(fk, type_="foreignkey")
                except Exception:
                    pass
        for idx in idx_names:
            if idx in existing_idxs:
                try:
                    batch_op.drop_index(idx)
                except Exception:
                    pass
        for col in col_names:
            if col in existing_cols:
                batch_op.drop_column(col)


def downgrade() -> None:
    _safe_drop_cols_and_fks(
        "medication_reminder_schedules",
        ["fk_remsched_source_medrec"],
        ["ix_remsched_source_medrec"],
        ["source_reconciliation_id", "sync_notice", "effective_date"],
    )
    _safe_drop_cols_and_fks(
        "follow_up_plans",
        ["fk_followup_encounter"],
        ["ix_followup_encounter_id"],
        ["source_references", "coordinating_party", "timeframe_text", "provider_name", "encounter_id"],
    )
    _safe_drop_cols_and_fks(
        "medication_reconciliations",
        ["fk_medrec_encounter", "fk_medrec_prev_rx", "fk_medrec_prev_fact", "fk_medrec_promoted_rx", "fk_medrec_supersedes"],
        ["ix_medrec_encounter_id", "ix_medrec_prev_rx", "ix_medrec_prev_fact", "ix_medrec_promoted_rx", "ix_medrec_supersedes", "ix_medrec_idempotency_key"],
        [
            "idempotency_key",
            "verification_notes",
            "ambiguous_match_flagged",
            "effective_date",
            "supersedes_reconciliation_id",
            "promoted_prescription_id",
            "previous_fact_id",
            "previous_prescription_id",
            "encounter_id",
        ],
    )
    _safe_drop_cols_and_fks(
        "discharge_summaries",
        ["fk_ds_encounter", "fk_ds_ai_draft"],
        ["ix_discharge_summaries_encounter_id", "ix_discharge_summaries_ai_draft_id", "uq_case_current_approved_discharge"],
        ["source_version_snapshot", "generation_mode", "source_ai_draft_id", "encounter_id"],
    )
    _safe_drop_cols_and_fks(
        "emergency_outcomes",
        ["fk_eo_encounter"],
        ["ix_emergency_outcomes_encounter_id", "ix_eo_idempotency_key"],
        ["idempotency_key", "source_references", "transferred_to_facility", "admitted_department", "encounter_id"],
    )
    _safe_drop_cols_and_fks(
        "medical_reports",
        ["fk_mr_emergency_case", "fk_mr_patient_encounter"],
        ["ix_medical_reports_case_id", "ix_medical_reports_encounter_id"],
        ["patient_encounter_id", "emergency_case_id"],
    )
