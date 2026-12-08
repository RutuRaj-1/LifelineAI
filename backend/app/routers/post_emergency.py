"""Post-Emergency Router (Prompt 10).

Manages Emergency Outcome Recording & Verification, Discharge Document Ingestion,
AI-Assisted Evidence-Grounded Discharge Summaries, Medication Reconciliation,
and Longitudinal Follow-Up Plans.
"""
from datetime import datetime, timezone
import os

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from ..db import FirestoreSession as Session

from ..db import get_db
from ..models import (
    DischargeSummary,
    EmergencyCase,
    EmergencyOutcome,
    FollowUpPlan,
    MedicalReport,
    MedicationReconciliation,
    User,
)
from ..schemas import (
    DischargeSummaryApproveIn,
    DischargeSummaryGenerateIn,
    DischargeSummaryOut,
    DischargeSummaryRejectIn,
    EmergencyOutcomeAmend,
    EmergencyOutcomeCreate,
    EmergencyOutcomeOut,
    EmergencyOutcomeVerifyIn,
    FollowUpPlanCreate,
    FollowUpPlanOut,
    FollowUpPlanUpdateIn,
    MedicationReconciliationCreate,
    MedicationReconciliationOut,
    MedicationReconciliationVerifyIn,
)
from ..security import current_user, require_clinical_authority
from ..services import access_service, document_ingestion_service, post_emergency_service, storage, upload_security

router = APIRouter(prefix="/emergency", tags=["Post-Emergency Continuity"])
ALLOWED_EXTS = {".pdf", ".png", ".jpg", ".jpeg", ".tif", ".tiff", ".txt"}
MAX_FILE_BYTES = 10 * 1024 * 1024


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _serialize_outcome(o: EmergencyOutcome) -> dict:
    return {
        "id": o.id,
        "emergency_case_id": o.emergency_case_id,
        "encounter_id": o.encounter_id,
        "patient_id": o.patient_id,
        "hospital_id": o.hospital_id,
        "hospital_name": o.hospital.name if o.hospital else None,
        "disposition": o.disposition,
        "disposition_notes": o.disposition_notes,
        "admitted_department": o.admitted_department,
        "transferred_to_facility": o.transferred_to_facility,
        "outcome_at": o.outcome_at,
        "verification_status": o.verification_status,
        "recorded_by_user_id": o.recorded_by_user_id,
        "recorded_by_name": o.recorded_by.full_name if o.recorded_by else None,
        "verified_by_user_id": o.verified_by_user_id,
        "verified_by_name": o.verified_by.full_name if o.verified_by else None,
        "verified_at": o.verified_at,
        "version": o.version,
        "parent_outcome_id": o.parent_outcome_id,
        "amendment_reason": o.amendment_reason,
        "source_references": o.source_references or [],
        "created_at": o.created_at,
        "updated_at": o.updated_at,
    }


def _serialize_discharge_summary(s: DischargeSummary) -> dict:
    sdata = s.summary_data or {}
    refs = sdata.get("evidence_references") or []
    citations = [
        {
            "source": r.get("source_type", "CLINICAL_RECORD"),
            "text": r.get("title") or r.get("verification_category") or f"Ref #{r.get('source_id', '')}",
        }
        for r in refs
        if isinstance(r, dict)
    ]
    return {
        "id": s.id,
        "emergency_case_id": s.emergency_case_id,
        "encounter_id": s.encounter_id,
        "patient_id": s.patient_id,
        "hospital_id": s.hospital_id,
        "hospital_name": s.hospital.name if s.hospital else None,
        "source_report_id": s.source_report_id,
        "source_ai_draft_id": s.source_ai_draft_id,
        "generation_mode": s.generation_mode,
        "source_version_snapshot": s.source_version_snapshot,
        "version": s.version,
        "status": s.status,
        "admission_date": s.admission_date,
        "discharge_date": s.discharge_date,
        "primary_diagnosis": s.primary_diagnosis,
        "secondary_diagnoses": s.secondary_diagnoses or [],
        "procedures_performed": s.procedures_performed or [],
        "clinical_course": s.clinical_course,
        "discharge_condition": s.discharge_condition,
        "precautions": s.precautions or [],
        "summary_data": sdata,
        "treatment_summary": sdata.get("treatment_summary"),
        "follow_up_instructions": sdata.get("follow_up_instructions"),
        "dietary_restrictions": sdata.get("dietary_restrictions") or [],
        "evidence_citations": citations,
        "missing_data_warnings": sdata.get("missing_data_warnings") or [],
        "non_diagnostic_disclaimer": sdata.get("disclaimer") or post_emergency_service.NON_DIAGNOSTIC_DISCHARGE_DISCLAIMER,
        "author_user_id": s.author_user_id,
        "author_name": s.author_user.full_name if s.author_user else None,
        "approved_by_user_id": s.approved_by_user_id,
        "approved_by_name": s.approved_by.full_name if s.approved_by else None,
        "approved_at": s.approved_at,
        "approval_notes": s.approval_notes,
        "rejection_reason": s.rejection_reason,
        "amendment_reason": s.amendment_reason,
        "is_current_approved": s.is_current_approved,
        "created_at": s.created_at,
        "updated_at": s.updated_at,
    }


def _serialize_med_rec(m: MedicationReconciliation) -> dict:
    ui_status = (
        "VERIFIED"
        if m.verification_status in ("VERIFIED", "CLINICIAN_VERIFIED")
        else ("REJECTED" if m.verification_status == "REJECTED" else "PROPOSED")
    )
    return {
        "id": m.id,
        "emergency_case_id": m.emergency_case_id,
        "encounter_id": m.encounter_id,
        "patient_id": m.patient_id,
        "hospital_id": m.hospital_id,
        "hospital_name": m.hospital.name if m.hospital else None,
        "discharge_summary_id": m.discharge_summary_id,
        "previous_prescription_id": m.previous_prescription_id,
        "previous_fact_id": m.previous_fact_id,
        "promoted_prescription_id": m.promoted_prescription_id,
        "supersedes_reconciliation_id": m.supersedes_reconciliation_id,
        "medication_name": m.medication_name,
        "dosage": m.dosage,
        "route": m.route,
        "frequency": m.frequency,
        "reconciliation_status": m.reconciliation_status,
        "action": m.reconciliation_status,
        "source_type": m.source_type,
        "source": m.source_type,
        "clinical_reason": m.clinical_reason,
        "clinical_indication": m.clinical_reason,
        "effective_date": m.effective_date,
        "ambiguous_match_flagged": bool(m.ambiguous_match_flagged),
        "verification_status": m.verification_status,
        "status": ui_status,
        "verification_notes": m.verification_notes,
        "verified_by_user_id": m.verified_by_user_id,
        "verified_by_name": m.verified_by.full_name if m.verified_by else None,
        "verified_at": m.verified_at,
        "promoted_fact_id": m.promoted_fact_id,
        "created_at": m.created_at,
        "updated_at": m.updated_at,
    }


def _serialize_follow_up(f: FollowUpPlan) -> dict:
    return {
        "id": f.id,
        "emergency_case_id": f.emergency_case_id,
        "encounter_id": f.encounter_id,
        "patient_id": f.patient_id,
        "hospital_id": f.hospital_id,
        "hospital_name": f.hospital.name if f.hospital else None,
        "department_id": f.department_id,
        "department_name": f.department.department_name if f.department else None,
        "discharge_summary_id": f.discharge_summary_id,
        "specialty": f.specialty,
        "provider_name": f.provider_name,
        "timeframe_text": f.timeframe_text,
        "timeframe": f.timeframe_text or "As directed",
        "scheduled_date": f.scheduled_date,
        "instructions": f.instructions,
        "coordinating_party": f.coordinating_party,
        "source_references": f.source_references or [],
        "status": f.status,
        "created_by_user_id": f.created_by_user_id,
        "created_by_name": f.created_by.full_name if f.created_by else None,
        "verified_by_user_id": f.verified_by_user_id,
        "verified_by_name": f.verified_by.full_name if f.verified_by else None,
        "verified_at": f.verified_at,
        "completion_notes": f.completion_notes,
        "completed_at": f.completed_at,
        "created_at": f.created_at,
        "updated_at": f.updated_at,
    }


# ==============================================================================
# 1. Emergency Outcome Recording, Physician Verification & Amendment
# ==============================================================================


@router.post("/{case_id}/outcome", response_model=EmergencyOutcomeOut, status_code=201)
def record_outcome(
    case_id: int,
    data: EmergencyOutcomeCreate,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    """Records verified disposition (DISCHARGED, ADMITTED, TRANSFERRED, etc.) for an emergency case."""
    outcome = post_emergency_service.record_emergency_outcome(db, case_id, user, data)
    return _serialize_outcome(outcome)


@router.post("/{case_id}/outcome/{outcome_id}/verify", response_model=EmergencyOutcomeOut)
def verify_outcome(
    case_id: int,
    outcome_id: int,
    data: EmergencyOutcomeVerifyIn | None = None,
    user: User = Depends(require_clinical_authority),
    db: Session = Depends(get_db),
):
    """Attending physician sign-off upgrading a staff-recorded emergency outcome to CLINICIAN_VERIFIED."""
    outcome = post_emergency_service.verify_emergency_outcome(
        db,
        case_id,
        outcome_id,
        user,
        verification_notes=data.verification_notes if data else None,
        confirm_physical_departure=data.confirm_physical_departure if data else None,
    )
    return _serialize_outcome(outcome)


@router.patch("/{case_id}/outcome", response_model=EmergencyOutcomeOut)
def amend_outcome(
    case_id: int,
    data: EmergencyOutcomeAmend,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    """Amends an emergency outcome preserving full immutable audit history."""
    outcome = post_emergency_service.amend_emergency_outcome(db, case_id, user, data)
    return _serialize_outcome(outcome)


@router.get("/{case_id}/outcome", response_model=EmergencyOutcomeOut | None)
def get_outcome(
    case_id: int,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    """Retrieves the latest active outcome for an emergency case."""
    case = db.get(EmergencyCase, case_id)
    if not case:
        raise HTTPException(404, "Emergency case not found.")

    if not access_service.can_access_case(db, user, case, patient_scope="EMERGENCY_STATUS_READ"):
        raise HTTPException(403, "Access denied to outcome records.")

    outcome = post_emergency_service.get_emergency_outcome(db, case_id)
    return _serialize_outcome(outcome) if outcome else None


# ==============================================================================
# 2. Discharge Documentation Ingestion & Summary Endpoints
# ==============================================================================


@router.post("/{case_id}/discharge-documents", status_code=201)
async def upload_discharge_document(
    case_id: int,
    file: UploadFile = File(...),
    title: str = Form("Hospital Discharge Document"),
    document_type: str = Form("Discharge Summary"),
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    """Ingests an official discharge document via Prompt 09 OCR + chunking pipeline and drafts an evidence-grounded summary."""
    case = db.get(EmergencyCase, case_id)
    if not case:
        raise HTTPException(404, "Emergency case not found.")

    post_emergency_service._authorize_clinical_write(
        db, user, case, require_physician=False, hospital_permission="ENCOUNTER_OPERATIONAL_READ"
    )
    encounter = post_emergency_service._active_case_encounter(db, case_id)

    data = await file.read()
    upload_security.validate_document_upload(
        file.filename,
        data,
        ALLOWED_EXTS,
        max_bytes=MAX_FILE_BYTES,
        ext_error_code=400,
    )

    saved_path, storage_url = storage.save_report_file(
        case.patient_id, file.filename or "discharge_doc.pdf", data
    )
    now = utc_now()
    report = MedicalReport(
        patient_id=case.patient_id,
        emergency_case_id=case.id,
        patient_encounter_id=encounter.id if encounter else None,
        title=title.strip(),
        report_type=document_type.strip(),
        original_filename=file.filename,
        storage_url=storage_url,
        processing_status="UPLOADED",
        report_date=now.date().isoformat(),
        uploaded_at=now,
    )
    db.add(report)
    db.commit()
    db.refresh(report)

    report = document_ingestion_service.process_report_document(
        db, report, file_path=saved_path, actor_user=user
    )

    gen_in = DischargeSummaryGenerateIn(
        primary_diagnosis=None,
        clinical_course=(
            f"Ingested discharge document '{report.title}' ({file.filename}). "
            f"Extraction status: {report.processing_status} ({report.extraction_method or 'NONE'})."
        ),
        source_report_id=report.id,
        encounter_id=encounter.id if encounter else None,
    )
    summary = post_emergency_service.generate_discharge_summary_draft(
        db, case.id, user, gen_in, source_report_id=report.id
    )

    return {
        "report_id": report.id,
        "title": report.title,
        "ocr_status": report.ocr_status,
        "processing_status": report.processing_status,
        "extraction_method": report.extraction_method,
        "page_count": report.page_count,
        "processing_error": report.processing_error,
        "discharge_summary_id": summary.id,
        "version": summary.version,
        "status": summary.status,
    }


@router.get("/{case_id}/discharge-documents")
def list_discharge_documents(
    case_id: int,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    """Retrieves all uploaded discharge documents linked to this emergency case."""
    case = db.get(EmergencyCase, case_id)
    if not case:
        raise HTTPException(404, "Emergency case not found.")

    if not access_service.can_access_case(db, user, case, patient_scope="CARE_CONTINUITY_READ"):
        raise HTTPException(403, "Access denied to discharge documents.")

    summaries = db.query(DischargeSummary).filter(DischargeSummary.emergency_case_id == case_id).all()
    report_ids = {s.source_report_id for s in summaries if s.source_report_id}

    reports_q = db.query(MedicalReport).filter(
        (MedicalReport.emergency_case_id == case_id) | (MedicalReport.id.in_(report_ids) if report_ids else False)
    )
    reports = reports_q.order_by(MedicalReport.uploaded_at.desc()).all()
    return [
        {
            "id": r.id,
            "title": r.title,
            "report_type": r.report_type,
            "original_filename": r.original_filename,
            "ocr_status": r.ocr_status,
            "processing_status": r.processing_status,
            "extraction_method": r.extraction_method,
            "page_count": r.page_count,
            "processing_error": r.processing_error,
            "report_date": r.report_date,
            "uploaded_at": r.uploaded_at,
        }
        for r in reports
    ]


@router.post("/{case_id}/discharge-summary/generate", response_model=DischargeSummaryOut, status_code=201)
def generate_discharge_summary(
    case_id: int,
    data: DischargeSummaryGenerateIn,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    """Synthesizes an evidence-grounded AI-assisted DischargeSummary draft (PENDING_REVIEW)."""
    summary = post_emergency_service.generate_discharge_summary_draft(db, case_id, user, data)
    return _serialize_discharge_summary(summary)


@router.get("/{case_id}/discharge-summary", response_model=DischargeSummaryOut | None)
def get_discharge_summary(
    case_id: int,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    """Returns latest discharge summary draft or approved record for authorized case viewers."""
    case = db.get(EmergencyCase, case_id)
    if not case:
        raise HTTPException(404, "Emergency case not found.")

    if not access_service.can_access_case(db, user, case, patient_scope="CARE_CONTINUITY_READ"):
        raise HTTPException(403, "Access denied to discharge summary.")

    summary = post_emergency_service.get_latest_discharge_summary(db, case_id)
    return _serialize_discharge_summary(summary) if summary else None


@router.post("/{case_id}/discharge-summary/{summary_id}/approve", response_model=DischargeSummaryOut)
def approve_discharge_summary(
    case_id: int,
    summary_id: int,
    data: DischargeSummaryApproveIn,
    user: User = Depends(require_clinical_authority),
    db: Session = Depends(get_db),
):
    """Physician verification gate: approves draft discharge summary and promotes verified diagnoses."""
    summary = post_emergency_service.approve_discharge_summary(db, case_id, summary_id, user, data)
    return _serialize_discharge_summary(summary)


@router.post("/{case_id}/discharge-summary/{summary_id}/reject", response_model=DischargeSummaryOut)
def reject_discharge_summary(
    case_id: int,
    summary_id: int,
    data: DischargeSummaryRejectIn,
    user: User = Depends(require_clinical_authority),
    db: Session = Depends(get_db),
):
    """Physician rejection gate: returns summary with documented clinical revision reasons."""
    summary = post_emergency_service.reject_discharge_summary(db, case_id, summary_id, user, data)
    return _serialize_discharge_summary(summary)


# ==============================================================================
# 3. Medication Reconciliation Endpoints
# ==============================================================================


@router.post("/{case_id}/medication-reconciliation", response_model=MedicationReconciliationOut, status_code=201)
def create_medication_reconciliation(
    case_id: int,
    data: MedicationReconciliationCreate,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    """Documents a CONTINUE/START/STOP/CHANGE medication reconciliation entry."""
    entry = post_emergency_service.create_medication_reconciliation_entry(db, case_id, user, data)
    return _serialize_med_rec(entry)


@router.get("/{case_id}/medication-reconciliation", response_model=list[MedicationReconciliationOut])
def list_medication_reconciliations(
    case_id: int,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    """Lists medication reconciliations for an emergency case."""
    case = db.get(EmergencyCase, case_id)
    if not case:
        raise HTTPException(404, "Emergency case not found.")

    if not access_service.can_access_case(db, user, case, patient_scope="CARE_CONTINUITY_READ"):
        raise HTTPException(403, "Access denied to medication reconciliations.")

    items = post_emergency_service.list_medication_reconciliations(db, case_id)
    return [_serialize_med_rec(m) for m in items]


@router.post("/{case_id}/medication-reconciliation/{item_id}/verify", response_model=MedicationReconciliationOut)
def verify_medication_reconciliation(
    case_id: int,
    item_id: int,
    data: MedicationReconciliationVerifyIn,
    user: User = Depends(require_clinical_authority),
    db: Session = Depends(get_db),
):
    """Clinician gate promoting reconciled medications to Health Vault facts, Prescriptions & Reminders."""
    entry = post_emergency_service.verify_medication_reconciliation_entry(db, case_id, item_id, user, data)
    return _serialize_med_rec(entry)


# ==============================================================================
# 4. Follow-Up Care Planning Endpoints
# ==============================================================================


@router.post("/{case_id}/follow-ups", response_model=FollowUpPlanOut, status_code=201)
def create_follow_up(
    case_id: int,
    data: FollowUpPlanCreate,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    """Creates a structured post-emergency follow-up plan."""
    plan = post_emergency_service.create_follow_up_plan(db, case_id, user, data)
    return _serialize_follow_up(plan)


@router.get("/{case_id}/follow-ups", response_model=list[FollowUpPlanOut])
def list_follow_ups(
    case_id: int,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    """Lists follow-up plans for an emergency case."""
    case = db.get(EmergencyCase, case_id)
    if not case:
        raise HTTPException(404, "Emergency case not found.")

    if not access_service.can_access_case(db, user, case, patient_scope="CARE_CONTINUITY_READ"):
        raise HTTPException(403, "Access denied to follow-up plans.")

    items = post_emergency_service.list_follow_up_plans(db, case_id)
    return [_serialize_follow_up(f) for f in items]


follow_up_router = APIRouter(prefix="/follow-ups", tags=["Post-Emergency Continuity"])


@follow_up_router.patch("/{follow_up_id}", response_model=FollowUpPlanOut)
def update_follow_up_status(
    follow_up_id: int,
    data: FollowUpPlanUpdateIn,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    """Updates a follow-up plan (family requires APPOINTMENT_MANAGE to schedule; hospital/doctor finalizes COMPLETED)."""
    plan = post_emergency_service.update_follow_up_plan(db, follow_up_id, user, data)
    return _serialize_follow_up(plan)
