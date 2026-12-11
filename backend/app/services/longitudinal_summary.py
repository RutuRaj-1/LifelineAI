"""Patient-scoped summary evidence, generation requests and version publication."""
import hashlib
import json
from datetime import datetime, timezone

from ai.longitudinal import LONGITUDINAL_PROFILE_SUMMARY as MODE
from ai.schemas import detect_prompt_injection

from ..models import AiContextDraft, AiIntelligenceTask, MedicalReport, Patient, PatientClinicalFact, PrescriptionRecord, User
from . import access_service, document_intelligence


def snapshot(db, patient_id, user_id):
    reports = (
        db.query(MedicalReport)
        .filter(MedicalReport.patient_id == patient_id, MedicalReport.processing_status != "SUPERSEDED")
        .all()
    )
    titles = {report.id: report.title for report in reports}
    events = sorted(
        document_intelligence.reconcile_events(document_intelligence.current_events(db, patient_id, reports)),
        key=lambda pair: (pair[0].event_start_date or "", pair[0].id),
        reverse=True,
    )
    evidence = [
        {
            "id": row.id, "report_id": row.report_id, "report_title": titles[row.report_id],
            "page": row.source_page, "event_date": row.event_start_date, "event_end_date": row.event_end_date,
            "category": row.event_type, "excerpt": row.source_excerpt, "status": row.clinical_status,
            "review_status": row.review_status, "title": row.corrected_title or row.title,
            "document_version": row.document_version,
            "supporting_sources": [
                {"event_id": item.id, "report_id": item.report_id, "page": item.source_page,
                 "document_version": item.document_version, "review_status": item.review_status}
                for item in sources
            ],
        }
        for row, sources in events if not detect_prompt_injection(row.source_excerpt)
    ]
    scopes = access_service.get_granted_scopes(db, user_id, patient_id)
    extra = []
    if "CLINICAL_FACT_READ" in scopes:
        facts = db.query(PatientClinicalFact).filter(PatientClinicalFact.patient_id == patient_id).all()
        for fact in sorted(facts, key=lambda row: row.id, reverse=True)[:12]:
            if fact.fact_value and not detect_prompt_injection(fact.fact_value):
                extra.append({
                    "id": -(fact.id * 2), "source_id": fact.id, "source_type": "CLINICAL_FACT",
                    "category": fact.fact_type, "excerpt": fact.fact_value, "title": fact.fact_value[:200],
                    "event_date": fact.effective_from, "status": fact.clinical_status, "report_title": "Clinical fact",
                })
    if "PRESCRIPTION_READ" in scopes:
        prescriptions = db.query(PrescriptionRecord).filter(PrescriptionRecord.patient_id == patient_id).all()
        for item in sorted(prescriptions, key=lambda row: row.id, reverse=True)[:12]:
            if item.verification_status == "CLINICIAN_VERIFIED" and not detect_prompt_injection(item.medication_name):
                extra.append({
                    "id": -(item.id * 2 + 1), "source_id": item.id, "source_type": "PRESCRIPTION",
                    "category": "MEDICATION", "excerpt": item.medication_name, "title": item.medication_name,
                    "status": item.status, "report_title": "Clinician-verified prescription",
                })
    patient = db.get(Patient, patient_id)
    allow_model = bool(patient and patient.consent_ai_summary)
    encoded = json.dumps([allow_model, evidence, extra], sort_keys=True, default=str).encode()
    return hashlib.sha256(encoded).hexdigest(), [*extra[:12], *evidence[:24]][:28], allow_model


def task_query(db, patient_id, user_id):
    return db.query(AiIntelligenceTask).filter(
        AiIntelligenceTask.patient_id == patient_id,
        AiIntelligenceTask.requested_by_user_id == user_id,
        AiIntelligenceTask.operation_type == MODE,
    ).order_by(AiIntelligenceTask.id.desc())


def draft_query(db, patient_id, user_id):
    return db.query(AiContextDraft).filter(
        AiContextDraft.patient_id == patient_id,
        AiContextDraft.created_by_user_id == user_id,
        AiContextDraft.draft_type == MODE,
    ).order_by(AiContextDraft.version.desc())


def view(db, patient_id, user_id):
    revision, _, _ = snapshot(db, patient_id, user_id)
    task = task_query(db, patient_id, user_id).first()
    drafts = draft_query(db, patient_id, user_id).limit(20).all()
    current = drafts[0] if drafts and drafts[0].evidence_revision == revision else None
    return {
        "status": task.task_status if task else None,
        "stale": bool(drafts and not current),
        "current": current.structured_content if current else None,
        "history": [
            {"version": d.version, "created_at": d.created_at, "generation_mode": d.generation_mode}
            for d in drafts
        ],
    }


def request(db, patient_id, user_id):
    revision, _, _ = snapshot(db, patient_id, user_id)
    previous = task_query(db, patient_id, user_id).first()
    if previous and previous.evidence_revision == revision and previous.task_status in {"QUEUED", "RUNNING", "COMPLETED"}:
        return previous, False
    task = AiIntelligenceTask(
        patient_id=patient_id, requested_by_user_id=user_id, operation_type=MODE, workflow_path=MODE,
        task_status="QUEUED", evidence_revision=revision,
        idempotency_key=f"profile:{patient_id}:{user_id}:{revision}:{previous.id if previous else 0}",
        created_at=datetime.now(timezone.utc),
    )
    db.add(task)
    db.commit()
    return task, True


def authorized_snapshot(db, task):
    user = db.get(User, task.requested_by_user_id)
    if not user or user.role not in ("patient", "family") or not access_service.has_patient_scope(
        db, user, task.patient_id, "MEDICAL_REPORT_READ",
    ):
        task.task_status = "CANCELLED"
        task.error_code = "ACCESS_REVOKED"
        return None
    revision, evidence, allow_model = snapshot(db, task.patient_id, task.requested_by_user_id)
    if task.evidence_revision != revision:
        task.task_status = "SUPERSEDED"
        task.error_code = "EVIDENCE_CHANGED"
        return None
    return evidence, allow_model


def publish(db, task_id, attempt, result):
    task = db.get(AiIntelligenceTask, task_id)
    if not task or task.task_status != "RUNNING" or task.attempt_count != attempt:
        return
    if authorized_snapshot(db, task) is None:
        return
    previous = draft_query(db, task.patient_id, task.requested_by_user_id).first()
    version = (previous.version if previous else 0) + 1
    now = datetime.now(timezone.utc)
    if previous:
        previous.is_current = False
    draft = AiContextDraft(
        patient_id=task.patient_id, created_by_user_id=task.requested_by_user_id, task_id=task.id,
        draft_type=MODE, version=version, evidence_revision=task.evidence_revision,
        generation_mode=result["generation_mode"], created_at=now, is_current=True,
        supersedes_id=previous.id if previous else None,
        structured_content={**result, "version": version, "generated_at": now.isoformat()},
    )
    db.add(draft)
    task.output_draft_id = draft.id
    task.generation_mode = result["generation_mode"]
    task.validation_status = "VALID"
    task.task_status = "COMPLETED"
    task.completed_at = now
