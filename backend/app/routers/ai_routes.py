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
    EmergencyCase,
    MedicalReport,
    Patient,
    PatientClinicalFact,
    PatientEncounter,
    PrescriptionRecord,
    SpecialistConsultationRequest,
    User,
)
from ..schemas import AiContextGenerateIn, AiTaskCancelIn
from ..security import can_access_case, can_access_patient, current_user
from ..services import (
    ai_orchestrator_service,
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
    enc_ids = [
        eid
        for (eid,) in db.query(PatientEncounter.id)
        .filter(PatientEncounter.emergency_case_id == case.id)
        .all()
    ]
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

    return {
        "emergency_case_id": case.id,
        "case_status": case.status,
        "patient": {
            "id": pat.id if pat else case.patient_id,
            "full_name": (pat.display_name or (pat_user.full_name if pat_user else None)) if pat else None,
            "age": getattr(pat, "age", None) if pat else None,
            "dob": pat.dob if pat else None,
            "gender": pat.gender if pat else None,
            "blood_group": pat.blood_group if pat else None,
        },
        "ai_context": ctx,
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
