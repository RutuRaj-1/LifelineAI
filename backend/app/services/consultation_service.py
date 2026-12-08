"""Specialist Consultation & Junior-to-Senior Clinical Escalation Service (Prompt 07)."""
from datetime import datetime, timezone
import logging
from fastapi import HTTPException, status
from ..db import FirestoreSession as Session

from ..models import (
    ClinicalAssessment,
    ClinicalHandover,
    Doctor,
    DoctorAssignment,
    Hospital,
    HospitalDepartment,
    Notification,
    PatientClinicalFact,
    PatientEncounter,
    SpecialistConsultationRequest,
    User,
)
from ..schemas import (
    DoctorAssignmentCreateIn,
    SpecialistConsultationAssignIn,
    SpecialistConsultationClarifyIn,
    SpecialistConsultationCompleteIn,
    SpecialistConsultationCreateIn,
    SpecialistConsultationDeclineIn,
)
from . import (
    access_service,
    doctor_assignment_service,
    doctor_availability_service,
    doctor_roster_service,
    institution_access_service,
)
from .serialize import (
    clinical_assessment_dict,
    consultation_request_dict,
    doctor_dict,
    encounter_dict,
)

logger = logging.getLogger("lifeline.consultation_service")


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _emit_consult_ws(
    event_name: str,
    *,
    hospital_id: int,
    encounter_id: int,
    consult_id: int,
    case_id: int | None,
    target_doctor_user_ids: list[int] | None = None,
) -> None:
    try:
        from ..events import hub
        from . import runner

        if runner._loop is not None:
            info = {
                "hospital_id": hospital_id,
                "encounter_id": encounter_id,
                "case_id": case_id,
                "patient_id": None,
            }
            if target_doctor_user_ids is not None:
                info["target_doctor_user_ids"] = target_doctor_user_ids
            runner.spawn(hub.emit(event_name, info, consultation_id=consult_id, encounter_id=encounter_id))
    except Exception as exc:  # pragma: no cover
        logger.warning("Failed to emit WS %s: %s", event_name, exc)


def _evaluate_eligible_doctors_for_request(
    db: Session, cr: SpecialistConsultationRequest, *, exclude_self: bool = False
) -> list[dict]:
    docs = db.query(Doctor).filter(Doctor.hospital_id == cr.hospital_id).order_by(Doctor.id.asc()).all()
    results = []
    for doc in docs:
        if exclude_self and doc.id == cr.requesting_doctor_id:
            continue
        results.append(
            doctor_availability_service.evaluate_doctor_eligibility(
                db,
                hospital_id=cr.hospital_id,
                doctor=doc,
                required_specialty=cr.requested_specialty,
                required_department_id=cr.requested_department_id,
                required_designation=cr.requested_designation,
            )
        )
    return results


def create_consultation_request(
    db: Session,
    *,
    encounter_id: int,
    actor_user: User,
    payload: SpecialistConsultationCreateIn,
) -> SpecialistConsultationRequest:
    """Clinician-authored specialist review / junior-to-senior escalation request (never AI-decided)."""
    doc = institution_access_service.require_doctor_clinical_authority(db, actor_user)
    enc = db.get(PatientEncounter, encounter_id)
    if not enc or enc.hospital_id != doc.hospital_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Patient encounter not found at your hospital.")
    if not access_service.can_doctor_access_encounter(db, actor_user, enc):
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            "Access denied: Only an actively participating clinician on this encounter may request consultation.",
        )

    if payload.source_assessment_id is not None:
        ca = db.get(ClinicalAssessment, payload.source_assessment_id)
        if not ca or ca.patient_encounter_id != enc.id or ca.hospital_id != doc.hospital_id:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "Source clinical assessment does not belong to this encounter.")

    if payload.requested_department_id is not None:
        dept = db.get(HospitalDepartment, payload.requested_department_id)
        if not dept or dept.hospital_id != doc.hospital_id:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "Requested department does not belong to your hospital.")

    now = utc_now()
    cr = SpecialistConsultationRequest(
        hospital_id=enc.hospital_id,
        patient_encounter_id=enc.id,
        emergency_case_id=enc.emergency_case_id,
        requesting_doctor_id=doc.id,
        source_assessment_id=payload.source_assessment_id,
        requested_specialty=payload.requested_specialty.strip(),
        requested_department_id=payload.requested_department_id,
        requested_designation=payload.requested_designation,
        clinician_recorded_urgency=payload.clinician_recorded_urgency,
        clinical_reason=payload.clinical_reason.strip(),
        handover_notes=payload.handover_notes.strip() if payload.handover_notes else None,
        transfer_of_primary_care=payload.transfer_of_primary_care,
        request_status="REQUESTED",
        requested_at=now,
        created_at=now,
        updated_at=now,
    )
    db.add(cr)
    db.flush()

    # Check deterministic eligibility honestly: surface ASSIGNMENT_PENDING if no eligible clinician exists
    evals = _evaluate_eligible_doctors_for_request(db, cr, exclude_self=True)
    if not any(e["is_eligible"] for e in evals):
        cr.request_status = "ASSIGNMENT_PENDING"

    db.commit()
    db.refresh(cr)
    _emit_consult_ws(
        "SPECIALIST_CONSULTATION_REQUESTED",
        hospital_id=cr.hospital_id,
        encounter_id=cr.patient_encounter_id,
        consult_id=cr.id,
        case_id=cr.emergency_case_id,
        target_doctor_user_ids=[doc.user_id],
    )
    return cr


def get_eligible_doctors_for_consultation(
    db: Session, *, hospital: Hospital, consultation_id: int
) -> list[dict]:
    cr = db.get(SpecialistConsultationRequest, consultation_id)
    if not cr or cr.hospital_id != hospital.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Consultation request not found at your hospital.")
    return _evaluate_eligible_doctors_for_request(db, cr, exclude_self=False)


def assign_consultation_doctor(
    db: Session,
    *,
    hospital: Hospital,
    consultation_id: int,
    actor_user: User,
    payload: SpecialistConsultationAssignIn,
) -> tuple[SpecialistConsultationRequest, DoctorAssignment]:
    """Hospital coordinator assigns an eligible verified specialist without altering clinician-authored reason/specialty."""
    cr = db.get(SpecialistConsultationRequest, consultation_id)
    if not cr or cr.hospital_id != hospital.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Consultation request not found at your hospital.")
    if cr.request_status in ("COMPLETED", "CANCELLED"):
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"Cannot assign specialist to consultation in terminal status '{cr.request_status}'.",
        )

    doc = db.get(Doctor, payload.doctor_id)
    if not doc or doc.hospital_id != hospital.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Target specialist doctor not found at your hospital.")

    elig = doctor_availability_service.evaluate_doctor_eligibility(
        db,
        hospital_id=hospital.id,
        doctor=doc,
        required_specialty=cr.requested_specialty,
        required_department_id=cr.requested_department_id,
        required_designation=cr.requested_designation,
    )
    if not elig["is_eligible"]:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"Doctor cannot be assigned ({elig['eligibility_code']}): {elig['reason']}",
        )

    assign_type = (
        "SENIOR_REVIEW"
        if cr.requested_designation in ("SENIOR_SPECIALIST", "CONSULTANT")
        else "SPECIALIST_CONSULTATION"
    )
    # Create linked DoctorAssignment cleanly (also enforces duplicate & exclusive checks)
    assign = doctor_assignment_service.create_assignment(
        db,
        hospital=hospital,
        actor_user=actor_user,
        payload=DoctorAssignmentCreateIn(
            patient_encounter_id=cr.patient_encounter_id,
            doctor_id=doc.id,
            assignment_type=assign_type,
            department_id=cr.requested_department_id or doc.department_id,
            assignment_reason=payload.reason or f"Consultation #{cr.id}: {cr.requested_specialty}",
        ),
        consultation_request_id=cr.id,
    )

    cr = db.get(SpecialistConsultationRequest, consultation_id)
    cr.assigned_doctor_id = doc.id
    cr.request_status = "ASSIGNED"
    cr.updated_at = utc_now()
    db.commit()
    db.refresh(cr)

    _emit_consult_ws(
        "SPECIALIST_CONSULTATION_ASSIGNED",
        hospital_id=cr.hospital_id,
        encounter_id=cr.patient_encounter_id,
        consult_id=cr.id,
        case_id=cr.emergency_case_id,
        target_doctor_user_ids=[u for u in (doc.user_id, cr.requesting_doctor.user_id if cr.requesting_doctor else None) if u],
    )
    return cr, assign


def _get_assigned_consultation_and_doctor(
    db: Session, *, consultation_id: int, actor_user: User
) -> tuple[SpecialistConsultationRequest, Doctor]:
    doc = institution_access_service.require_doctor_clinical_authority(db, actor_user)
    cr = db.get(SpecialistConsultationRequest, consultation_id)
    if not cr or cr.hospital_id != doc.hospital_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Consultation request not found.")
    if cr.assigned_doctor_id != doc.id:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Access denied: Consultation belongs to another specialist.")
    return cr, doc


def get_consultation_handover_context(db: Session, *, consultation_id: int, actor_user: User) -> dict:
    """Scoped doctor-to-doctor handover view containing encounter/assessment/handover context ONLY (no family notes)."""
    doc = institution_access_service.require_doctor_clinical_authority(db, actor_user)
    cr = db.get(SpecialistConsultationRequest, consultation_id)
    if not cr or cr.hospital_id != doc.hospital_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Consultation request not found.")
    if doc.id not in (cr.assigned_doctor_id, cr.requesting_doctor_id):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Access denied: Only consultation participants may read handover context.")
    if cr.request_status in ("COMPLETED", "DECLINED", "CANCELLED") and doc.id == cr.assigned_doctor_id:
        # Check if still actively assigned elsewhere on the encounter
        enc_check = db.get(PatientEncounter, cr.patient_encounter_id)
        if not enc_check or not access_service.can_doctor_access_encounter(db, actor_user, enc_check):
            raise HTTPException(
                status.HTTP_403_FORBIDDEN,
                "Consultation completed and ongoing encounter access has ended.",
            )

    enc = db.get(PatientEncounter, cr.patient_encounter_id)
    src_assessment = db.get(ClinicalAssessment, cr.source_assessment_id) if cr.source_assessment_id else None
    assessments = (
        db.query(ClinicalAssessment)
        .filter(ClinicalAssessment.patient_encounter_id == cr.patient_encounter_id)
        .order_by(ClinicalAssessment.created_at.desc())
        .all()
    )
    approved_handover = None
    ai_draft_handover = None
    if cr.emergency_case_id:
        approved_handover = (
            db.query(ClinicalHandover)
            .filter(
                ClinicalHandover.emergency_case_id == cr.emergency_case_id,
                ClinicalHandover.status == "APPROVED",
            )
            .order_by(ClinicalHandover.version.desc())
            .first()
        )
        ai_draft_handover = (
            db.query(ClinicalHandover)
            .filter(
                ClinicalHandover.emergency_case_id == cr.emergency_case_id,
                ClinicalHandover.status.in_(["PENDING_REVIEW", "GENERATED", "DRAFT"]),
            )
            .order_by(ClinicalHandover.version.desc())
            .first()
        )

    historical_facts = []
    if enc and enc.patient_id:
        facts = (
            db.query(PatientClinicalFact)
            .filter(
                PatientClinicalFact.patient_id == enc.patient_id,
                PatientClinicalFact.clinical_status == "ACTIVE",
            )
            .all()
        )
        historical_facts = [
            {
                "id": f.id,
                "fact_type": f.fact_type,
                "fact_value": f.fact_value,
                "clinical_status": f.clinical_status,
            }
            for f in facts
        ]

    return {
        "consultation": consultation_request_dict(cr, include_clinical_detail=True),
        "encounter": encounter_dict(enc, detail=False) if enc else None,
        "requesting_doctor": doctor_dict(cr.requesting_doctor) if cr.requesting_doctor else None,
        "source_assessment": clinical_assessment_dict(src_assessment) if src_assessment else None,
        "encounter_assessments": [clinical_assessment_dict(a) for a in assessments],
        "approved_pre_arrival_handover": (
            {"id": approved_handover.id, "version": approved_handover.version, "handover_data": approved_handover.handover_data}
            if approved_handover
            else None
        ),
        "ai_draft_handover": (
            {
                "id": ai_draft_handover.id,
                "version": ai_draft_handover.version,
                "status": ai_draft_handover.status,
                "handover_data": ai_draft_handover.handover_data,
                "notice": "Unapproved AI-synthesized draft â€” verify independently; not a clinician diagnosis.",
            }
            if ai_draft_handover
            else None
        ),
        "relevant_clinical_facts": historical_facts,
    }


def _linked_assignment(db: Session, cr: SpecialistConsultationRequest, doctor_id: int) -> DoctorAssignment | None:
    return (
        db.query(DoctorAssignment)
        .filter(
            DoctorAssignment.consultation_request_id == cr.id,
            DoctorAssignment.doctor_id == doctor_id,
            DoctorAssignment.assignment_status.in_(["REQUESTED", "ASSIGNED", "ACKNOWLEDGED", "IN_PROGRESS"]),
        )
        .first()
    )


def acknowledge_consultation(
    db: Session, *, consultation_id: int, actor_user: User
) -> SpecialistConsultationRequest:
    cr, doc = _get_assigned_consultation_and_doctor(db, consultation_id=consultation_id, actor_user=actor_user)
    if cr.request_status not in ("ASSIGNED", "CLARIFICATION_REQUIRED"):
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"Cannot acknowledge consultation in status '{cr.request_status}'.",
        )
    now = utc_now()
    cr.request_status = "ACKNOWLEDGED"
    cr.acknowledged_at = now
    cr.updated_at = now

    assign = _linked_assignment(db, cr, doc.id)
    if assign and assign.assignment_status in ("REQUESTED", "ASSIGNED"):
        doctor_assignment_service.acknowledge_assignment(db, assignment_id=assign.id, doctor=doc, actor_user=actor_user)

    db.commit()
    db.refresh(cr)
    _emit_consult_ws(
        "SPECIALIST_CONSULTATION_ACKNOWLEDGED",
        hospital_id=cr.hospital_id,
        encounter_id=cr.patient_encounter_id,
        consult_id=cr.id,
        case_id=cr.emergency_case_id,
        target_doctor_user_ids=[u for u in (doc.user_id, cr.requesting_doctor.user_id if cr.requesting_doctor else None) if u],
    )
    return cr


def request_clarification(
    db: Session, *, consultation_id: int, actor_user: User, payload: SpecialistConsultationClarifyIn
) -> SpecialistConsultationRequest:
    cr, doc = _get_assigned_consultation_and_doctor(db, consultation_id=consultation_id, actor_user=actor_user)
    if cr.request_status not in ("ASSIGNED", "ACKNOWLEDGED", "IN_PROGRESS"):
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"Cannot request clarification in consultation status '{cr.request_status}'.",
        )
    cr.request_status = "CLARIFICATION_REQUIRED"
    cr.clarification_notes = payload.clarification_notes.strip()
    cr.updated_at = utc_now()
    db.commit()
    db.refresh(cr)
    return cr


def decline_consultation(
    db: Session, *, consultation_id: int, actor_user: User, payload: SpecialistConsultationDeclineIn
) -> SpecialistConsultationRequest:
    cr, doc = _get_assigned_consultation_and_doctor(db, consultation_id=consultation_id, actor_user=actor_user)
    if cr.request_status in ("COMPLETED", "DECLINED", "CANCELLED"):
        raise HTTPException(status.HTTP_409_CONFLICT, f"Consultation already {cr.request_status}.")
    assign = _linked_assignment(db, cr, doc.id)
    if assign:
        doctor_assignment_service.decline_assignment(
            db, assignment_id=assign.id, doctor=doc, actor_user=actor_user, reason=payload.reason
        )
    cr = db.get(SpecialistConsultationRequest, consultation_id)
    cr.request_status = "DECLINED"
    cr.cancellation_reason = payload.reason.strip()
    cr.updated_at = utc_now()
    db.commit()
    db.refresh(cr)
    return cr


def start_consultation(
    db: Session, *, consultation_id: int, actor_user: User
) -> SpecialistConsultationRequest:
    cr, doc = _get_assigned_consultation_and_doctor(db, consultation_id=consultation_id, actor_user=actor_user)
    if cr.request_status not in ("ASSIGNED", "ACKNOWLEDGED", "CLARIFICATION_REQUIRED"):
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"Cannot start consultation in status '{cr.request_status}'.",
        )
    now = utc_now()
    if cr.acknowledged_at is None:
        cr.acknowledged_at = now
    cr.request_status = "IN_PROGRESS"
    cr.started_at = now
    cr.updated_at = now

    assign = _linked_assignment(db, cr, doc.id)
    if assign and assign.assignment_status in ("REQUESTED", "ASSIGNED", "ACKNOWLEDGED"):
        doctor_assignment_service.start_assignment(db, assignment_id=assign.id, doctor=doc, actor_user=actor_user)

    db.commit()
    db.refresh(cr)
    return cr


def complete_consultation(
    db: Session,
    *,
    consultation_id: int,
    actor_user: User,
    payload: SpecialistConsultationCompleteIn,
) -> SpecialistConsultationRequest:
    """Completes consultation with documented findings; preserves primary responsibility unless explicitly transferred."""
    cr, doc = _get_assigned_consultation_and_doctor(db, consultation_id=consultation_id, actor_user=actor_user)
    if cr.request_status not in ("ACKNOWLEDGED", "IN_PROGRESS"):
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"Consultation must be ACKNOWLEDGED or IN_PROGRESS before completion (current: {cr.request_status}).",
        )

    now = utc_now()
    cr.specialist_findings = payload.specialist_findings.strip()
    cr.completion_notes = payload.completion_notes.strip() if payload.completion_notes else None
    cr.request_status = "COMPLETED"
    cr.completed_at = now
    cr.updated_at = now

    # Complete linked specialist assignment (reconciles specialist availability cleanly)
    assign = _linked_assignment(db, cr, doc.id)
    if assign:
        if assign.assignment_status in ("REQUESTED", "ASSIGNED"):
            doctor_assignment_service.acknowledge_assignment(db, assignment_id=assign.id, doctor=doc, actor_user=actor_user)
        doctor_assignment_service.complete_assignment(
            db,
            assignment_id=assign.id,
            doctor=doc,
            actor_user=actor_user,
            notes=payload.completion_notes or "Specialist consultation completed",
        )

    # Explicit primary care transfer ONLY when requested AND explicitly accepted
    if cr.transfer_of_primary_care and payload.accept_primary_care_transfer:
        enc = db.get(PatientEncounter, cr.patient_encounter_id)
        if enc:
            # Close prior requesting doctor's active primary/initial assignment as TRANSFERRED cleanly
            old_primary = (
                db.query(DoctorAssignment)
                .filter(
                    DoctorAssignment.patient_encounter_id == enc.id,
                    DoctorAssignment.doctor_id == cr.requesting_doctor_id,
                    DoctorAssignment.assignment_type.in_(["INITIAL_ASSESSMENT", "PRIMARY_TREATING"]),
                    DoctorAssignment.assignment_status.in_(["ASSIGNED", "ACKNOWLEDGED", "IN_PROGRESS"]),
                )
                .all()
            )
            for op_assign in old_primary:
                prev_st = op_assign.assignment_status
                op_assign.assignment_status = "TRANSFERRED"
                op_assign.completed_at = now
                op_assign.updated_at = now
                doctor_assignment_service._record_history(
                    db,
                    assignment_id=op_assign.id,
                    prev_status=prev_st,
                    new_status="TRANSFERRED",
                    actor_user_id=actor_user.id,
                    reason=f"Primary responsibility explicitly transferred via Consultation #{cr.id}",
                )
            # Create active PRIMARY_TREATING assignment for accepting specialist
            new_primary = DoctorAssignment(
                hospital_id=cr.hospital_id,
                doctor_id=doc.id,
                patient_encounter_id=enc.id,
                emergency_case_id=enc.emergency_case_id,
                department_id=cr.requested_department_id or doc.department_id,
                assignment_type="PRIMARY_TREATING",
                assignment_status="IN_PROGRESS",
                assigned_by_user_id=actor_user.id,
                requested_by_user_id=cr.requesting_doctor.user_id if cr.requesting_doctor else None,
                assigned_at=now,
                acknowledged_at=now,
                started_at=now,
                assignment_reason=f"Accepted primary responsibility transfer from Consultation #{cr.id}",
                created_at=now,
                updated_at=now,
            )
            db.add(new_primary)
            db.flush()
            doctor_assignment_service._record_history(
                db,
                assignment_id=new_primary.id,
                prev_status=None,
                new_status="IN_PROGRESS",
                actor_user_id=actor_user.id,
                reason="Primary treating clinician responsibility accepted",
            )
            doctor_assignment_service._sync_primary_case_projection(db, enc, doc)
            doctor_availability_service.reconcile_doctor_projection(db, doc)

    db.commit()
    db.refresh(cr)
    _emit_consult_ws(
        "SPECIALIST_CONSULTATION_COMPLETED",
        hospital_id=cr.hospital_id,
        encounter_id=cr.patient_encounter_id,
        consult_id=cr.id,
        case_id=cr.emergency_case_id,
        target_doctor_user_ids=[u for u in (doc.user_id, cr.requesting_doctor.user_id if cr.requesting_doctor else None) if u],
    )
    return cr
