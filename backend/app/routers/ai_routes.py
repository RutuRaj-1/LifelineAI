"""Direct & Six-Agent Evidence-Grounded AI Intelligence endpoints (Prompt 09)."""
import asyncio

from fastapi import APIRouter, Depends, HTTPException, Query, status
from ..db import FirestoreSession as Session

from ai.agents import DoctorAgent
from ai.summarizer import build_brief

from ..config import get_settings
from ..db import get_db
from ..models import (
    ClinicalAssessment,
    ClinicalHandover,
    DoctorAssignment,
    EmergencyCase,
    MedicalReport,
    Patient,
    PatientClinicalFact,
    PatientEncounter,
    PhysicalResourceUnit,
    PrescriptionRecord,
    SpecialistConsultationRequest,
    User,
)
from ..schemas import AiContextGenerateIn, AiTaskCancelIn
from ..security import can_access_case, can_access_patient, current_user, doctor_of
from ..services import (
    ai_orchestrator_service,
    document_intelligence,
    emergency_sharing_service,
    institution_access_service,
)
from ..services.pipeline_services import DbServices
from ..services.runner import get_rag
from ..services.serialize import clinical_assessment_dict

router = APIRouter(prefix="/ai", tags=["AI"])
domain_router = APIRouter(tags=["AI Intelligence"])


@router.post("/summary")
def generate_summary(body: dict, user: User = Depends(current_user), db: Session = Depends(get_db)):
    patient_id = body.get("patient_id")
    if not patient_id or not can_access_patient(db, user, patient_id, scope="MEDICAL_REPORT_READ") or user.role == "family":
        raise HTTPException(403, "Not allowed to summarise this patient's records")
    rs = (
        db.query(MedicalReport)
        .filter(MedicalReport.patient_id == patient_id, MedicalReport.extracted_text.isnot(None))
        .all()
    )
    docs = [
        {
            "id": r.id,
            "patient_id": r.patient_id,
            "title": r.title,
            "date": r.report_date,
            "text": r.extracted_text,
        }
        for r in rs
        if r.extracted_text and r.extracted_text.strip()
    ]
    s = get_settings()
    brief = build_brief(
        docs,
        get_rag(),
        body.get("reported", {}),
        api_key=s.openai_api_key,
        model=s.openai_model,
        provider=s.llm_provider,
        ollama_base_url=s.ollama_base_url,
        ollama_model=s.ollama_model,
        ollama_timeout_seconds=s.ollama_timeout_seconds,
        ollama_temperature=s.ollama_temperature,
        ollama_num_ctx=s.ollama_num_ctx,
        ollama_max_output_tokens=s.ollama_max_output_tokens,
        llm_retry_attempts=s.llm_retry_attempts,
    )
    return brief


@router.post("/recommend")
def recommend_specialist(body: dict, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Read-only, non-binding advisory preparation guardrail. Never infers clinical specialty or mutates records."""
    case = db.get(EmergencyCase, body.get("case_id")) if body.get("case_id") else None
    if body.get("case_id") and not case:
        raise HTTPException(404, "Emergency case not found")
    etype = case.emergency_type if case else body.get("emergency_type")
    if not etype:
        raise HTTPException(400, "Provide case_id or emergency_type")
    if user.role in ("family", "admin"):
        raise HTTPException(403, "Only authorized clinical/hospital staff may query clinical preparation checklists")
    if case and not can_access_case(db, user, case):
        raise HTTPException(403, "Not allowed")
    has_consent = bool(case and case.patient and getattr(case.patient, "consent_ai_summary", True))
    brief_in = case.ai_summary if (case and has_consent) else None
    clinician_spec = body.get("clinician_specialty") or (case.specialty if case else None)
    return DoctorAgent.recommend(etype, brief_in, clinician_specialty=clinician_spec)


@router.post("/context/generate")
def generate_ai_context_draft(
    payload: AiContextGenerateIn,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    return ai_orchestrator_service.generate_context_draft(
        db,
        acting_user=user,
        emergency_case_id=payload.emergency_case_id,
        patient_id=payload.patient_id,
        consultation_request_id=payload.consultation_request_id,
        operation_type=payload.operation_type,
        recipient_hospital_id=payload.recipient_hospital_id,
        purpose=payload.purpose or "Clinical care coordination",
        run_async=payload.run_async,
        idempotency_key=payload.idempotency_key,
    )


@router.get("/tasks/{task_id}")
def get_ai_task_status(task_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    return ai_orchestrator_service.get_ai_task(db, task_id, user)


@router.post("/tasks/{task_id}/cancel")
def cancel_ai_task_endpoint(
    task_id: int,
    payload: AiTaskCancelIn | None = None,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    return ai_orchestrator_service.cancel_ai_task(
        db,
        task_id,
        user,
        reason=payload.reason if payload else "Cancelled by requester",
    )


@domain_router.get("/emergency/{case_id}/ai-context")
def get_emergency_ai_context(case_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    return ai_orchestrator_service.get_case_ai_context(db, case_id, user)


@domain_router.get("/emergency/{case_id}/ai-context/history")
def get_emergency_ai_context_history(case_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    return ai_orchestrator_service.get_case_ai_history(db, case_id, user)


@domain_router.get("/emergency/{case_id}/ai-evidence/{source_type}/{source_id}")
def inspect_emergency_ai_evidence(
    case_id: int,
    source_type: str,
    source_id: int,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    return ai_orchestrator_service.inspect_case_evidence_source(db, case_id, source_type, source_id, user)


@domain_router.get("/hospital/ai-readiness")
def get_hospital_ai_readiness(
    case_id: int | None = Query(None),
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    if user.role != "hospital":
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Only authorized hospital staff can inspect hospital readiness.")
    _, hosp = institution_access_service.require_hospital_permission(db, user, "REFERRAL_REVIEW")
    return asyncio.run(DbServices().load_hospital_readiness(hosp.id, case_id=case_id))


@domain_router.get("/hospital/cases/{case_id}/ai-prearrival-packet")
def get_hospital_ai_prearrival_packet(
    case_id: int,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    if user.role != "hospital":
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Hospital authorization required.")
    _, hosp = institution_access_service.require_hospital_permission(db, user, "REFERRAL_REVIEW")
    case = db.get(EmergencyCase, case_id)
    if not case:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Emergency case not found.")

    grant = emergency_sharing_service.get_active_hospital_grant(db, case.id, hosp.id)
    if case.hospital_id != hosp.id and not grant:
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            "Access denied: Active patient/representative pre-arrival sharing grant or case acceptance required.",
        )

    ctx = ai_orchestrator_service.get_case_ai_context(db, case.id, user)
    readiness = asyncio.run(DbServices().load_hospital_readiness(hosp.id, case_id=case.id))
    return {
        "emergency_case_id": case.id,
        "recipient_hospital_id": hosp.id,
        "recipient_hospital_name": hosp.name,
        "sharing_grant": emergency_sharing_service.serialize_sharing_grant(grant) if grant else None,
        "is_accepting_hospital": case.hospital_id == hosp.id,
        "readiness_posture": readiness,
        "latest_task": ctx.get("latest_task"),
        "current_draft": ctx.get("current_draft"),
        "six_agent_activity": ctx.get("six_agent_activity", []),
    }


@domain_router.get("/doctor/cases/{case_id}/ai-workspace")
def get_doctor_ai_workspace(
    case_id: int,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    if user.role != "doctor":
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Clinical workspace is reserved for authorized physicians.")
    case = db.get(EmergencyCase, case_id)
    if not case:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Emergency case not found.")
    ai_orchestrator_service.require_case_ai_access(db, user, case, need_clinical=True)

    ctx = ai_orchestrator_service.get_case_ai_context(db, case.id, user)
    pat = db.get(Patient, case.patient_id)
    pat_user = pat.user if pat else None

    prior_episodes = (
        db.query(EmergencyCase)
        .filter(EmergencyCase.patient_id == case.patient_id, EmergencyCase.id != case.id)
        .order_by(EmergencyCase.created_at.desc())
        .limit(8)
        .all()
    )
    allergies = (
        db.query(PatientClinicalFact)
        .filter(
            PatientClinicalFact.patient_id == case.patient_id,
            PatientClinicalFact.fact_type == "ALLERGY",
            PatientClinicalFact.clinical_status == "ACTIVE",
        )
        .all()
    )
    meds = (
        db.query(PrescriptionRecord)
        .filter(PrescriptionRecord.patient_id == case.patient_id)
        .order_by(PrescriptionRecord.created_at.desc())
        .limit(20)
        .all()
    )
    encounters = (
        db.query(PatientEncounter)
        .filter(PatientEncounter.emergency_case_id == case.id, PatientEncounter.encounter_status != "CANCELLED")
        .order_by(PatientEncounter.created_at.desc())
        .all()
    )
    active_enc = encounters[0] if encounters else None
    enc_ids = [e.id for e in encounters]
    assessments = (
        db.query(ClinicalAssessment)
        .filter(ClinicalAssessment.patient_encounter_id.in_(enc_ids))
        .order_by(ClinicalAssessment.created_at.desc())
        .all()
        if enc_ids
        else []
    )
    handovers = (
        db.query(ClinicalHandover)
        .filter(ClinicalHandover.emergency_case_id == case.id)
        .order_by(ClinicalHandover.version.desc())
        .limit(10)
        .all()
    )
    reports = (
        db.query(MedicalReport)
        .filter(MedicalReport.patient_id == case.patient_id, MedicalReport.processing_status != "SUPERSEDED")
        .order_by(MedicalReport.report_date.desc().nullslast(), MedicalReport.uploaded_at.desc())
        .all()
    )
    timeline_events = document_intelligence.current_events(db, case.patient_id, reports)
    timeline_events.sort(key=lambda ev: (ev.event_start_date or "", ev.id), reverse=True)

    doc_row = doctor_of(db, user)
    active_assignment = None
    if doc_row and active_enc:
        assign_row = (
            db.query(DoctorAssignment)
            .filter(
                DoctorAssignment.patient_encounter_id == active_enc.id,
                DoctorAssignment.doctor_id == doc_row.id,
            )
            .order_by(DoctorAssignment.created_at.desc())
            .first()
        )
        if assign_row:
            active_assignment = {
                "id": assign_row.id,
                "assignment_type": assign_row.assignment_type,
                "assignment_status": assign_row.assignment_status,
                "assigned_at": assign_row.assigned_at.isoformat() if assign_row.assigned_at else None,
                "acknowledged_at": assign_row.acknowledged_at.isoformat() if assign_row.acknowledged_at else None,
            }

    bed = db.get(PhysicalResourceUnit, active_enc.current_bed_id) if active_enc and active_enc.current_bed_id else None
    enc_payload = (
        {
            "id": active_enc.id,
            "encounter_reference": active_enc.encounter_reference,
            "encounter_status": active_enc.encounter_status,
            "reception_token": getattr(active_enc, "reception_token", None),
            "fee_status": getattr(active_enc, "fee_status", None),
            "bed_code": bed.unit_code if bed else None,
            "bed_name": bed.unit_name if bed else None,
            "ward_name": active_enc.current_ward.ward_name if getattr(active_enc, "current_ward", None) else None,
            "room_number": active_enc.current_room.room_number if getattr(active_enc, "current_room", None) else None,
            "arrival_at": active_enc.arrival_at.isoformat() if active_enc.arrival_at else None,
        }
        if active_enc
        else None
    )

    signed_assessment_dicts = [clinical_assessment_dict(a) for a in assessments if a.assessment_status == "SIGNED"]
    structured_content = (ctx.get("current_draft") or {}).get("structured_content")
    priority_groups = DoctorAgent._build_priority_groups(
        structured_content,
        {"encounter_location": enc_payload, "signed_assessments": signed_assessment_dicts},
        (structured_content or {}).get("section_a_current_emergency"),
    )

    latest_task = ctx.get("latest_task")
    cur_draft = ctx.get("current_draft")
    if any(h.is_current_approved for h in handovers):
        gen_status = "PHYSICIAN_REVIEWED"
    elif latest_task and latest_task.get("task_status") in ("QUEUED", "RUNNING"):
        gen_status = latest_task["task_status"]
    elif latest_task and latest_task.get("task_status") == "FAILED" and not cur_draft:
        gen_status = "FAILED"
    elif cur_draft and cur_draft.get("generation_mode") == "DETERMINISTIC_FALLBACK":
        gen_status = "DETERMINISTIC_FALLBACK"
    elif cur_draft:
        gen_status = "AVAILABLE" if cur_draft.get("validation_status") == "VALID" else "PARTIAL"
    else:
        gen_status = "PARTIAL"

    return {
        "emergency_case_id": case.id,
        "case_status": case.status,
        "generation_status": gen_status,
        "encounter": enc_payload,
        "active_assignment": active_assignment,
        "patient": {
            "id": pat.id if pat else case.patient_id,
            "full_name": (pat.display_name or (pat_user.full_name if pat_user else None)) if pat else None,
            "age": getattr(pat, "age", None) if pat else None,
            "dob": pat.dob if pat else None,
            "gender": pat.gender if pat else None,
            "blood_group": pat.blood_group if pat else None,
        },
        "ai_context": ctx,
        "doctor_priority_groups": priority_groups,
        "six_agent_activity": ctx.get("six_agent_activity", []),
        "reports": [
            {
                "id": r.id,
                "title": r.title,
                "report_date": r.report_date,
                "report_type": r.report_type,
                "processing_status": getattr(r, "processing_status", "PROCESSED"),
                "extraction_method": getattr(r, "extraction_method", None),
                "page_count": getattr(r, "page_count", None),
                "download_path": f"/api/report/{r.id}/file",
            }
            for r in reports
        ],
        "timeline_events": [
            {
                "id": ev.id,
                "report_id": ev.report_id,
                "event_type": ev.event_type,
                "title": ev.title,
                "clinical_status": ev.clinical_status,
                "event_start_date": ev.event_start_date,
                "source_excerpt": ev.source_excerpt,
                "source_page": ev.source_page,
                "review_status": ev.review_status,
            }
            for ev in timeline_events[:40]
        ],
        "previous_episodes": [
            {
                "id": ep.id,
                "emergency_type": ep.emergency_type,
                "status": ep.status,
                "symptoms": ep.symptoms,
                "created_at": ep.created_at.isoformat() if ep.created_at else None,
            }
            for ep in prior_episodes
        ],
        "active_allergies": [
            {"id": a.id, "value": a.fact_value, "clinical_status": a.clinical_status}
            for a in allergies
        ],
        "medications": [
            {
                "id": m.id,
                "medication_name": m.medication_name,
                "dosage": m.dosage,
                "frequency": m.frequency,
                "is_currently_active": m.status == "ACTIVE",
                "verification_status": m.verification_status,
                "prescription_date": m.prescription_date,
            }
            for m in meds
        ],
        "clinician_assessments": [clinical_assessment_dict(a) for a in assessments],
        "handovers": [
            {
                "id": h.id,
                "version": h.version,
                "status": h.status,
                "is_current_approved": h.is_current_approved,
                "approved_at": h.approved_at.isoformat() if h.approved_at else None,
                "rejection_reason": h.rejection_reason,
                "handover_data": h.handover_data,
            }
            for h in handovers
        ],
    }


@domain_router.post("/consultations/{consultation_id}/ai-packet")
def generate_consultation_ai_packet(
    consultation_id: int,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    doc = institution_access_service.require_doctor_clinical_authority(db, user)
    cr = db.get(SpecialistConsultationRequest, consultation_id)
    if not cr or cr.hospital_id != doc.hospital_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Consultation request not found.")
    if doc.id not in (cr.assigned_doctor_id, cr.requesting_doctor_id):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Only consultation participants can generate consultation AI packets.")
    return ai_orchestrator_service.generate_context_draft(
        db,
        acting_user=user,
        consultation_request_id=consultation_id,
        operation_type="CONSULTATION_PACKET",
        purpose=f"Specialist consultation packet ({cr.requested_specialty})",
        run_async=False,
    )
