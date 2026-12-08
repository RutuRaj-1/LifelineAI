"""013_evidence_grounded_ai_intelligence

Revision ID: 013_evidence_grounded_ai_intelligence
Revises: 012_family_emergency_and_prearrival_coordination
Create Date: 2026-12-08 09:45:00.000000

Adds MedicalReport OCR/indexing lifecycle columns and normalized tables:
- medical_document_chunks (patient-isolated RAG chunks & embeddings)
- ai_intelligence_tasks (queued/running/completed/failed/cancelled task metadata)
- ai_context_drafts (versioned evidence-grounded draft summaries with Sections A-F)
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "013_evidence_grounded_ai_intelligence"
down_revision: Union[str, None] = "012_family_emergency_and_prearrival_coordination"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    existing_tables = set(insp.get_table_names())

    # 1. Extend medical_reports with OCR / processing metadata
    mr_cols = {c["name"] for c in insp.get_columns("medical_reports")}
    with op.batch_alter_table("medical_reports") as batch_op:
        if "processing_status" not in mr_cols:
            batch_op.add_column(
                sa.Column("processing_status", sa.String(length=24), nullable=False, server_default="PROCESSED")
            )
            batch_op.create_index("ix_medical_reports_proc_status", ["processing_status"])
        if "extraction_method" not in mr_cols:
            batch_op.add_column(sa.Column("extraction_method", sa.String(length=40), nullable=True))
        if "page_count" not in mr_cols:
            batch_op.add_column(sa.Column("page_count", sa.Integer(), nullable=True))
        if "processed_at" not in mr_cols:
            batch_op.add_column(sa.Column("processed_at", sa.DateTime(timezone=True), nullable=True))
        if "processing_error" not in mr_cols:
            batch_op.add_column(sa.Column("processing_error", sa.Text(), nullable=True))
        if "content_hash" not in mr_cols:
            batch_op.add_column(sa.Column("content_hash", sa.String(length=64), nullable=True))
            batch_op.create_index("ix_medical_reports_content_hash", ["content_hash"])
        if "source_version" not in mr_cols:
            batch_op.add_column(
                sa.Column("source_version", sa.Integer(), nullable=False, server_default=sa.text("1"))
            )

    # 2. medical_document_chunks
    if "medical_document_chunks" not in existing_tables:
        op.create_table(
            "medical_document_chunks",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("patient_id", sa.Integer(), sa.ForeignKey("patients.id", ondelete="CASCADE"), nullable=False),
            sa.Column("medical_report_id", sa.Integer(), sa.ForeignKey("medical_reports.id", ondelete="CASCADE"), nullable=False),
            sa.Column("chunk_index", sa.Integer(), nullable=False),
            sa.Column("chunk_text", sa.Text(), nullable=False),
            sa.Column("page_number", sa.Integer(), nullable=True),
            sa.Column("source_version", sa.Integer(), nullable=False, server_default=sa.text("1")),
            sa.Column("extraction_method", sa.String(length=40), nullable=True),
            sa.Column("embedding_model", sa.String(length=80), nullable=True),
            sa.Column("embedding_vector", sa.JSON(), nullable=True),
            sa.Column("token_count", sa.Integer(), nullable=True),
            sa.Column("metadata_json", sa.JSON(), nullable=False),
            sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("1")),
            sa.Column("indexed_at", sa.DateTime(timezone=True), nullable=False),
        )
        op.create_index("ix_mdc_patient", "medical_document_chunks", ["patient_id"])
        op.create_index("ix_mdc_report", "medical_document_chunks", ["medical_report_id"])
        op.create_index("ix_mdc_active", "medical_document_chunks", ["is_active"])
        op.create_index("ix_mdc_indexed_at", "medical_document_chunks", ["indexed_at"])

    # 3. ai_intelligence_tasks
    if "ai_intelligence_tasks" not in existing_tables:
        op.create_table(
            "ai_intelligence_tasks",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("emergency_case_id", sa.Integer(), sa.ForeignKey("emergency_cases.id", ondelete="SET NULL"), nullable=True),
            sa.Column("patient_id", sa.Integer(), sa.ForeignKey("patients.id", ondelete="CASCADE"), nullable=False),
            sa.Column("consultation_request_id", sa.Integer(), sa.ForeignKey("specialist_consultation_requests.id", ondelete="SET NULL"), nullable=True),
            sa.Column("requested_by_user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
            sa.Column("operation_type", sa.String(length=40), nullable=False, server_default="SOS_CONTEXT"),
            sa.Column("workflow_path", sa.String(length=40), nullable=False, server_default="PATH_A_SOS"),
            sa.Column("purpose", sa.String(length=255), nullable=True),
            sa.Column("recipient_hospital_id", sa.Integer(), sa.ForeignKey("hospitals.id", ondelete="SET NULL"), nullable=True),
            sa.Column("task_status", sa.String(length=24), nullable=False, server_default="QUEUED"),
            sa.Column("generation_mode", sa.String(length=32), nullable=False, server_default="DETERMINISTIC_FALLBACK"),
            sa.Column("validation_status", sa.String(length=24), nullable=False, server_default="PENDING"),
            sa.Column("source_version_snapshot", sa.JSON(), nullable=False),
            sa.Column("attempt_count", sa.Integer(), nullable=False, server_default=sa.text("0")),
            sa.Column("error_code", sa.String(length=60), nullable=True),
            sa.Column("error_detail", sa.Text(), nullable=True),
            sa.Column("idempotency_key", sa.String(length=100), nullable=True, unique=True),
            sa.Column("output_draft_id", sa.Integer(), nullable=True),
            sa.Column("agent_trace", sa.JSON(), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        )
        op.create_index("ix_ait_case", "ai_intelligence_tasks", ["emergency_case_id"])
        op.create_index("ix_ait_patient", "ai_intelligence_tasks", ["patient_id"])
        op.create_index("ix_ait_consult", "ai_intelligence_tasks", ["consultation_request_id"])
        op.create_index("ix_ait_status", "ai_intelligence_tasks", ["task_status"])
        op.create_index("ix_ait_created", "ai_intelligence_tasks", ["created_at"])

    # 4. ai_context_drafts
    if "ai_context_drafts" not in existing_tables:
        op.create_table(
            "ai_context_drafts",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("emergency_case_id", sa.Integer(), sa.ForeignKey("emergency_cases.id", ondelete="SET NULL"), nullable=True),
            sa.Column("patient_id", sa.Integer(), sa.ForeignKey("patients.id", ondelete="CASCADE"), nullable=False),
            sa.Column("consultation_request_id", sa.Integer(), sa.ForeignKey("specialist_consultation_requests.id", ondelete="SET NULL"), nullable=True),
            sa.Column("task_id", sa.Integer(), sa.ForeignKey("ai_intelligence_tasks.id", ondelete="SET NULL"), nullable=True),
            sa.Column("version", sa.Integer(), nullable=False, server_default=sa.text("1")),
            sa.Column("draft_type", sa.String(length=40), nullable=False, server_default="EMERGENCY_CONTEXT"),
            sa.Column("generation_mode", sa.String(length=32), nullable=False, server_default="DETERMINISTIC_FALLBACK"),
            sa.Column("validation_status", sa.String(length=24), nullable=False, server_default="VALID"),
            sa.Column("structured_content", sa.JSON(), nullable=False),
            sa.Column("evidence_references", sa.JSON(), nullable=False),
            sa.Column("source_version_snapshot", sa.JSON(), nullable=False),
            sa.Column("is_current", sa.Boolean(), nullable=False, server_default=sa.text("1")),
            sa.Column("invalidated_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("invalidation_reason", sa.Text(), nullable=True),
            sa.Column("created_by_user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        )
        op.create_index("ix_acd_case", "ai_context_drafts", ["emergency_case_id"])
        op.create_index("ix_acd_patient", "ai_context_drafts", ["patient_id"])
        op.create_index("ix_acd_task", "ai_context_drafts", ["task_id"])
        op.create_index("ix_acd_current", "ai_context_drafts", ["is_current"])
        op.create_index("ix_acd_created", "ai_context_drafts", ["created_at"])


def downgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    existing_tables = set(insp.get_table_names())

    if "ai_context_drafts" in existing_tables:
        op.drop_table("ai_context_drafts")
    if "ai_intelligence_tasks" in existing_tables:
        op.drop_table("ai_intelligence_tasks")
    if "medical_document_chunks" in existing_tables:
        op.drop_table("medical_document_chunks")

    mr_cols = {c["name"] for c in insp.get_columns("medical_reports")}
    with op.batch_alter_table("medical_reports") as batch_op:
        for idx in ("ix_medical_reports_proc_status", "ix_medical_reports_content_hash"):
            try:
                batch_op.drop_index(idx)
            except Exception:
                pass
        for col in (
            "source_version",
            "content_hash",
            "processing_error",
            "processed_at",
            "page_count",
            "extraction_method",
            "processing_status",
        ):
            if col in mr_cols:
                batch_op.drop_column(col)
