"""Clinician-Authored Initial Assessment & Signed Amendments Service (Prompt 07)."""
from datetime import datetime, timezone
import logging
from fastapi import HTTPException, status
from ..db import FirestoreSession as Session

from ..models import ClinicalAssessment, Doctor, DoctorAssignment, PatientEncounter, User
from ..schemas import ClinicalAssessmentAmendIn, ClinicalAssessmentCreateIn, ClinicalAssessmentUpdateIn
from . import access_service, institution_access_service

logger = logging.getLogger("lifeline.clinical_assessment")


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _emit_assessment_ws(
    event_name: str, *, hospital_id: int, encounter_id: int, assessment_id: int, case_id: int | None
) -> None:
    try:
        from ..events import hub
        from . import runner

        if runner._loop is not None:
            runner.spawn(
                hub.emit(
                    event_name,
                    {"hospital_id": hospital_id, "encounter_id": encounter_id, "case_id": case_id, "patient_id": None},
                    assessment_id=assessment_id,
                    encounter_id=encounter_id,
                )
            )
    except Exception as exc:  # pragma: no cover
        logger.warning("Failed to emit WS %s: %s", event_name, exc)


def _require_participating_doctor(db: Session, *, actor_user: User, encounter: PatientEncounter) -> Doctor:
    doc = institution_access_service.require_doctor_clinical_authority(db, actor_user)
    if doc.hospital_id != encounter.hospital_id:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Encounter does not belong to your hospital.")
    if not access_service.can_doctor_access_encounter(db, actor_user, encounter):
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            "Access denied: You must hold an active clinical assignment or consultation on this encounter.",
        )
    return doc


def list_encounter_assessments(db: Session, *, actor_user: User, encounter_id: int) -> list[ClinicalAssessment]:
    enc = db.get(PatientEncounter, encounter_id)
    if not enc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Patient encounter not found.")

    if actor_user.role == "doctor":
        _, hosp = institution_access_service.require_hospital_permission(db, actor_user, "CLINICAL_ASSESSMENT_READ")
        if enc.hospital_id != hosp.id or not access_service.can_doctor_access_encounter(db, actor_user, enc):
            raise HTTPException(
                status.HTTP_403_FORBIDDEN,
                "Access denied: Active encounter participation required to inspect clinical assessments.",
            )
    else:
        _, hosp = institution_access_service.require_hospital_permission(db, actor_user, "CLINICAL_ASSESSMENT_READ")
        if enc.hospital_id != hosp.id:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Encounter not found at your hospital.")

    return (
        db.query(ClinicalAssessment)
        .filter(ClinicalAssessment.patient_encounter_id == enc.id)
        .order_by(ClinicalAssessment.created_at.desc(), ClinicalAssessment.version.desc())
        .all()
    )


def create_assessment(
    db: Session,
    *,
    encounter_id: int,
    actor_user: User,
    payload: ClinicalAssessmentCreateIn,
) -> ClinicalAssessment:
    """Create a DRAFT clinician-authored assessment without AI diagnosis or auto-signing."""
    enc = db.get(PatientEncounter, encounter_id)
    if not enc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Patient encounter not found.")
    doc = _require_participating_doctor(db, actor_user=actor_user, encounter=enc)

    if payload.doctor_assignment_id is not None:
        assign = db.get(DoctorAssignment, payload.doctor_assignment_id)
        if not assign or assign.patient_encounter_id != enc.id or assign.doctor_id != doc.id:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "Specified assignment does not belong to you on this encounter.")

    now = utc_now()
    ca = ClinicalAssessment(
        hospital_id=enc.hospital_id,
        patient_encounter_id=enc.id,
        doctor_assignment_id=payload.doctor_assignment_id,
        assessed_by_doctor_id=doc.id,
        assessed_by_user_id=actor_user.id,
        assessment_type=payload.assessment_type,
        assessment_status="DRAFT",
        version=1,
        presenting_complaint=payload.presenting_complaint,
        reported_history=payload.reported_history,
        caregiver_observations=payload.caregiver_observations,
        historical_context_notes=payload.historical_context_notes,
        examination_observations=payload.examination_observations,
        documented_vitals=payload.documented_vitals,
        clinician_findings=payload.clinician_findings,
        clinician_recorded_priority=payload.clinician_recorded_priority,
        assessment_notes=payload.assessment_notes,
        consultation_requirements=payload.consultation_requirements,
        next_coordination_actions=payload.next_coordination_actions,
        created_at=now,
        updated_at=now,
    )
    db.add(ca)
    db.commit()
    db.refresh(ca)
    return ca


def update_draft_assessment(
    db: Session,
    *,
    assessment_id: int,
    actor_user: User,
    payload: ClinicalAssessmentUpdateIn,
) -> ClinicalAssessment:
    ca = db.get(ClinicalAssessment, assessment_id)
    if not ca:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Clinical assessment not found.")
    enc = db.get(PatientEncounter, ca.patient_encounter_id)
    if not enc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Encounter not found.")
    doc = _require_participating_doctor(db, actor_user=actor_user, encounter=enc)

    if ca.assessed_by_doctor_id != doc.id:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Only the authoring clinician may edit this draft.")
    if ca.assessment_status != "DRAFT":
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"Signed/amended assessments cannot be modified directly (status: {ca.assessment_status}). Use amend endpoint instead.",
        )

    for k, v in payload.model_dump(exclude_unset=True).items():
        setattr(ca, k, v)
    ca.updated_at = utc_now()
    db.commit()
    db.refresh(ca)
    return ca


def sign_assessment(
    db: Session,
    *,
    assessment_id: int,
    actor_user: User,
) -> ClinicalAssessment:
    """Explicit physician signature locking clinical assessment authorship and timestamp."""
    ca = db.get(ClinicalAssessment, assessment_id)
    if not ca:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Clinical assessment not found.")
    enc = db.get(PatientEncounter, ca.patient_encounter_id)
    if not enc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Encounter not found.")
    doc = _require_participating_doctor(db, actor_user=actor_user, encounter=enc)

    if ca.assessed_by_doctor_id != doc.id:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Only the authoring verified physician may sign this assessment.")
    if ca.assessment_status != "DRAFT":
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"Assessment already in status '{ca.assessment_status}' and cannot be re-signed.",
        )
    if not any([ca.presenting_complaint, ca.examination_observations, ca.clinician_findings, ca.assessment_notes]):
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "Documented presenting complaint, examination observations, or clinician findings required before signing.",
        )

    now = utc_now()
    ca.assessment_status = "SIGNED"
    ca.signed_at = now
    ca.updated_at = now
    db.commit()
    db.refresh(ca)
    _emit_assessment_ws(
        "CLINICAL_ASSESSMENT_SIGNED",
        hospital_id=ca.hospital_id,
        encounter_id=ca.patient_encounter_id,
        assessment_id=ca.id,
        case_id=enc.emergency_case_id,
    )
    return ca


def amend_assessment(
    db: Session,
    *,
    assessment_id: int,
    actor_user: User,
    payload: ClinicalAssessmentAmendIn,
) -> ClinicalAssessment:
    """Creates a new immutable AMENDED version while marking prior version SUPERSEDED cleanly."""
    prev = db.get(ClinicalAssessment, assessment_id)
    if not prev:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Clinical assessment not found.")
    enc = db.get(PatientEncounter, prev.patient_encounter_id)
    if not enc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Encounter not found.")
    doc = _require_participating_doctor(db, actor_user=actor_user, encounter=enc)

    if prev.assessed_by_doctor_id != doc.id:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Only the authoring physician may amend this signed assessment.")
    if prev.assessment_status not in ("SIGNED", "AMENDED"):
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"Only SIGNED/AMENDED assessments can be amended (current: {prev.assessment_status}).",
        )

    now = utc_now()
    data = payload.model_dump(exclude_unset=True)
    reason = data.pop("amendment_reason")
    prev.assessment_status = "SUPERSEDED"
    prev.updated_at = now

    new_ver = ClinicalAssessment(
        hospital_id=prev.hospital_id,
        patient_encounter_id=prev.patient_encounter_id,
        doctor_assignment_id=prev.doctor_assignment_id,
        assessed_by_doctor_id=doc.id,
        assessed_by_user_id=actor_user.id,
        parent_assessment_id=prev.id,
        assessment_type=prev.assessment_type,
        assessment_status="AMENDED",
        version=prev.version + 1,
        presenting_complaint=data.get("presenting_complaint", prev.presenting_complaint),
        reported_history=data.get("reported_history", prev.reported_history),
        caregiver_observations=data.get("caregiver_observations", prev.caregiver_observations),
        historical_context_notes=data.get("historical_context_notes", prev.historical_context_notes),
        examination_observations=data.get("examination_observations", prev.examination_observations),
        documented_vitals=data.get("documented_vitals", prev.documented_vitals),
        clinician_findings=data.get("clinician_findings", prev.clinician_findings),
        clinician_recorded_priority=data.get("clinician_recorded_priority", prev.clinician_recorded_priority),
        assessment_notes=data.get("assessment_notes", prev.assessment_notes),
        consultation_requirements=data.get("consultation_requirements", prev.consultation_requirements),
        next_coordination_actions=data.get("next_coordination_actions", prev.next_coordination_actions),
        amendment_reason=reason.strip(),
        signed_at=now,
        created_at=now,
        updated_at=now,
    )
    db.add(new_ver)
    db.commit()
    db.refresh(new_ver)
    return new_ver
