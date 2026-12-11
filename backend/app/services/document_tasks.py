"""Durable background processing for authorized report uploads and retries."""
from datetime import datetime, timezone

from ..db import SessionLocal
from ..models import AiIntelligenceTask, MedicalReport, User
from . import access_service, document_ingestion_service, storage


MODE = "MEDICAL_DOCUMENT_INGESTION"


def queue(db, report, user, *, reprocess=False, report_type=None):
    action_key = f"retry:{report.document_task_id or 0}" if reprocess else "upload"
    task = AiIntelligenceTask(
        operation_type=MODE, workflow_path=MODE, patient_id=report.patient_id,
        requested_by_user_id=user.id, medical_report_id=report.id, document_version=report.source_version,
        idempotency_key=f"document:{report.id}:{report.source_version}:{action_key}", task_status="QUEUED",
        reprocess_document=reprocess, requested_report_type=report_type,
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
        if (
            not report or report.patient_id != task.patient_id or report.source_version != task.document_version
            or report.document_task_id != task.id
        ):
            task.task_status = "SUPERSEDED"
        elif not user or not access_service.has_patient_scope(db, user, report.patient_id, "MEDICAL_REPORT_UPLOAD"):
            task.task_status = "CANCELLED"
            task.error_code = "ACCESS_REVOKED"
        else:
            source = storage.local_path(report.storage_url) if report.storage_url else None
            if task.reprocess_document and report.storage_url and (not source or not source.is_file()):
                task.task_status = "FAILED"
                task.error_code = "DOCUMENT_SOURCE_UNAVAILABLE"
                task.error_detail = "The original file is unavailable on this worker."
            else:
                def publish_task(processed, *, failed=False):
                    task.task_status = (
                        "FAILED" if failed or processed.processing_status != "PROCESSED"
                        else "PARTIAL" if processed.medical_extraction_status == "PARTIAL" else "COMPLETED"
                    )
                    task.error_detail = processed.processing_error
                    task.completed_at = datetime.now(timezone.utc)

                document_ingestion_service.process_report_document(
                    db, report, file_path=source, reprocess=bool(task.reprocess_document), actor_user=user,
                    require_upload_scope=True, model_assisted=True, on_publish=publish_task,
                    requested_report_type=task.requested_report_type,
                )
        if task.task_status in {"FAILED", "SUPERSEDED", "CANCELLED"} and task.completed_at is None:
            task.completed_at = datetime.now(timezone.utc)
            db.commit()
        if task.task_status in {"COMPLETED", "PARTIAL"} and access_service.has_patient_scope(
            db, user, report.patient_id, "MEDICAL_REPORT_READ",
        ):
            return report.patient_id, user.id
