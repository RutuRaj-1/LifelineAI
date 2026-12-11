"""Durable background work for a newly uploaded report."""
from datetime import datetime, timezone

from ..db import SessionLocal
from ..models import AiIntelligenceTask, MedicalReport, User
from . import access_service, document_ingestion_service


MODE = "MEDICAL_DOCUMENT_INGESTION"


def queue(db, report, user):
    task = AiIntelligenceTask(
        operation_type=MODE, workflow_path=MODE, patient_id=report.patient_id,
        requested_by_user_id=user.id, medical_report_id=report.id, document_version=report.source_version,
        idempotency_key=f"document:{report.id}:{report.source_version}", task_status="QUEUED",
        created_at=datetime.now(timezone.utc),
    )
    db.add(task)
    report.document_task_id = task.id
    return task


def execute(task_id, attempt):
    with SessionLocal() as db:
        task = db.get(AiIntelligenceTask, task_id)
        if not task or task.task_status != "RUNNING" or task.attempt_count != attempt:
            return
        report = db.get(MedicalReport, task.medical_report_id)
        user = db.get(User, task.requested_by_user_id)
        if not report or report.patient_id != task.patient_id or report.source_version != task.document_version:
            task.task_status = "SUPERSEDED"
        elif not user or not access_service.has_patient_scope(db, user, report.patient_id, "MEDICAL_REPORT_UPLOAD"):
            task.task_status = "CANCELLED"
            task.error_code = "ACCESS_REVOKED"
        else:
            # Ingestion publishes its complete validated version outside the task-claim transaction.
            task.processing_checkpoint = attempt
            document_ingestion_service.process_report_document(
                db, report, actor_user=user, require_upload_scope=True, model_assisted=True,
            )
            task.task_status = (
                "FAILED" if report.processing_status != "PROCESSED"
                else "PARTIAL" if report.medical_extraction_status == "PARTIAL" else "COMPLETED"
            )
            task.error_detail = report.processing_error
        task.completed_at = datetime.now(timezone.utc)
        db.commit()
        if task.task_status in {"COMPLETED", "PARTIAL"} and report.medical_event_count and access_service.has_patient_scope(
            db, user, report.patient_id, "MEDICAL_REPORT_READ",
        ):
            return report.patient_id, user.id
