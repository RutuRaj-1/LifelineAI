"""Authoritative Doctor Assignment Lifecycle Service (Prompt 07).

Replaces ad-hoc `Doctor.is_available` toggles and isolated `EmergencyCase.doctor_id` mutations
with explicit, auditable `DoctorAssignment` + `DoctorAssignmentHistory` workflows across both
referred emergency cases and hospital walk-in encounters.
"""
from datetime import datetime, timezone
import logging
from fastapi import HTTPException, status
from ..sqlalchemy_compat import IntegrityError
from ..db import FirestoreSession as Session

from ..models import (
    ActivityLog,
    Doctor,
    DoctorAssignment,
    DoctorAssignmentHistory,
    EmergencyCase,
    Hospital,
    HospitalDepartment,
    Notification,
    PatientEncounter,
    SpecialistAvailability,
    User,
)
from ..schemas import DoctorAssignmentCreateIn
from . import doctor_availability_service

logger = logging.getLogger("lifeline.doctor_assignment")

ACTIVE_ASSIGNMENT_STATES = ("REQUESTED", "ASSIGNED", "ACKNOWLEDGED", "IN_PROGRESS")


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _emit_assignment_ws(
    event_name: str,
    *,
    hospital_id: int,
    encounter_id: int,
    doctor_user_id: int,
    assignment_id: int,
    case_id: int | None = None,
    extra: dict | None = None,
) -> None:
    try:
        from ..events import hub
        from . import runner

        if runner._loop is not None:
            info = {
                "hospital_id": hospital_id,
                "encounter_id": encounter_id,
                "case_id": case_id,
                "target_doctor_user_id": doctor_user_id,
                "patient_id": None,
            }
            runner.spawn(
                hub.emit(
                    event_name,
                    info,
                    assignment_id=assignment_id,
                    encounter_id=encounter_id,
                    **(extra or {}),
                )
            )
    except Exception as exc:  # pragma: no cover
        logger.warning("Failed to emit WS %s: %s", event_name, exc)


def _record_history(
    db: Session,
    *,
    assignment_id: int,
    prev_status: str | None,
    new_status: str,
    actor_user_id: int | None,
    reason: str | None = None,
) -> None:
    db.add(
        DoctorAssignmentHistory(
            assignment_id=assignment_id,
            previous_status=prev_status,
            new_status=new_status,
            actor_user_id=actor_user_id,
            reason=reason,
            changed_at=utc_now(),
        )
    )


def _notify_doctor_user(db: Session, doctor: Doctor, *, case_id: int | None, title: str, message: str) -> None:
    if doctor.user_id:
        db.add(
            Notification(
                user_id=doctor.user_id,
                case_id=case_id,
                entity_type="doctor_assignment",
                title=title,
                message=message,
                channel="dashboard",
                is_read=False,
                created_at=utc_now(),
            )
        )


def _sync_primary_case_projection(db: Session, encounter: PatientEncounter, doctor: Doctor | None) -> None:
    """Keep `EmergencyCase.doctor_id` synchronized as the primary treating projection only."""
    if not encounter.emergency_case_id or not doctor:
        return
    ec = db.get(EmergencyCase, encounter.emergency_case_id)
    if ec and ec.hospital_id == encounter.hospital_id:
        ec.doctor_id = doctor.id
        ec.updated_at = utc_now()


def create_assignment(
    db: Session,
    *,
    hospital: Hospital,
    actor_user: User,
    payload: DoctorAssignmentCreateIn,
    consultation_request_id: int | None = None,
    bypass_operational_gate_for_legacy: bool = False,
) -> DoctorAssignment:
    """Transactionally assign an eligible verified doctor to an encounter without fabricating state."""
    enc = db.get(PatientEncounter, payload.patient_encounter_id)
    if not enc or enc.hospital_id != hospital.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Patient encounter not found at your hospital.")

    if enc.encounter_status in ("CANCELLED", "CLOSED", "DISCHARGED"):
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"Cannot assign clinician to encounter in status '{enc.encounter_status}'.",
        )

    doc = db.get(Doctor, payload.doctor_id)
    if not doc or doc.hospital_id != hospital.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Doctor not found at your hospital.")

    dept_id = payload.department_id if payload.department_id is not None else enc.current_department_id
    if dept_id is not None:
        dept = db.get(HospitalDepartment, dept_id)
        if not dept or dept.hospital_id != hospital.id:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "Department does not belong to your hospital.")

    elig = doctor_availability_service.evaluate_doctor_eligibility(
        db,
        hospital_id=hospital.id,
        doctor=doc,
        check_exclusive=payload.is_exclusive_commitment,
    )
    if not elig["is_eligible"]:
        # Preserve legacy pre-shift tests strictly when doctor holds verified credentials, active membership,
        # no conflicting exclusive commitment, and status is UNKNOWN because no Prompt 07 roster was ever used.
        allow_legacy = (
            bypass_operational_gate_for_legacy
            and elig["eligibility_code"] == "STATUS_UNKNOWN"
            and doc.is_available
        )
        if not allow_legacy:
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                f"Doctor is not eligible for assignment ({elig['eligibility_code']}): {elig['reason']}",
            )

    # Check duplicate active same-type assignment explicitly
    dup = (
        db.query(DoctorAssignment)
        .filter(
            DoctorAssignment.doctor_id == doc.id,
            DoctorAssignment.patient_encounter_id == enc.id,
            DoctorAssignment.assignment_type == payload.assignment_type,
            DoctorAssignment.assignment_status.in_(ACTIVE_ASSIGNMENT_STATES),
        )
        .first()
    )
    if dup:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"Doctor already holds an active '{payload.assignment_type}' assignment on encounter {enc.encounter_reference}.",
        )

    if payload.is_exclusive_commitment:
        excl = (
            db.query(DoctorAssignment)
            .filter(
                DoctorAssignment.doctor_id == doc.id,
                DoctorAssignment.is_exclusive_commitment.is_(True),
                DoctorAssignment.assignment_status.in_(ACTIVE_ASSIGNMENT_STATES),
            )
            .first()
        )
        if excl:
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                f"Doctor already holds an active exclusive assignment (#{excl.id}).",
            )

    now = utc_now()
    assign = DoctorAssignment(
        hospital_id=hospital.id,
        doctor_id=doc.id,
        patient_encounter_id=enc.id,
        emergency_case_id=enc.emergency_case_id,
        consultation_request_id=consultation_request_id,
        department_id=dept_id,
        assignment_type=payload.assignment_type,
        assignment_status="ASSIGNED",
        is_exclusive_commitment=payload.is_exclusive_commitment,
        assignment_reason=payload.assignment_reason,
        requested_by_user_id=actor_user.id,
        assigned_by_user_id=actor_user.id,
        assigned_at=now,
        created_at=now,
        updated_at=now,
    )
    db.add(assign)
    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "Concurrent conflicting clinical assignment detected for this doctor and encounter.",
        ) from exc

    _record_history(
        db,
        assignment_id=assign.id,
        prev_status=None,
        new_status="ASSIGNED",
        actor_user_id=actor_user.id,
        reason=payload.assignment_reason or f"Assigned as {payload.assignment_type}",
    )

    if payload.assignment_type in ("INITIAL_ASSESSMENT", "PRIMARY_TREATING"):
        _sync_primary_case_projection(db, enc, doc)

    # Update doctor operational location/pending status without falsely marking them as finished or examining
    op = doctor_availability_service.get_or_init_operational_status(db, doc)
    loc_parts = [p for p in (enc.current_ward.ward_name if enc.current_ward else None, enc.current_bed.unit_code if enc.current_bed else None) if p]
    if loc_parts:
        op.assigned_location_label = " / ".join(loc_parts)
        op.location_source = "OPERATIONAL_ASSIGNMENT"
    if op.availability_status in ("AVAILABLE", "ON_CALL"):
        op.availability_status = "ASSIGNMENT_PENDING"
        op.status_source = "STAFF_COORDINATED"
        op.last_confirmed_at = now
        op.updated_by_user_id = actor_user.id

    doctor_availability_service.reconcile_doctor_projection(db, doc)

    doc_name = doc.user.full_name if doc.user else f"Doctor #{doc.id}"
    if enc.emergency_case_id:
        db.add(
            ActivityLog(
                case_id=enc.emergency_case_id,
                event="DOCTOR_ASSIGNED",
                detail=f"Dr. {doc_name} ({doc.specialty}) assigned ({payload.assignment_type}) for encounter {enc.encounter_reference}.",
                actor=actor_user.full_name or actor_user.email,
                created_at=now,
            )
        )

    _notify_doctor_user(
        db,
        doc,
        case_id=enc.emergency_case_id,
        title=f"Clinical Assignment ({payload.assignment_type})",
        message=f"You have been assigned to Encounter {enc.encounter_reference}. Explicit acknowledgement required.",
    )

    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "Concurrent conflicting clinical assignment detected for this doctor and encounter.",
        ) from exc
    db.refresh(assign)
    if enc.emergency_case_id:
        try:
            from . import runner

            runner.enqueue_case_intelligence(
                enc.emergency_case_id,
                workflow_path="PATH_E_DOCTOR_REVIEW",
                operation_type="DOCTOR_REVIEW",
                requesting_user_id=doc.user_id,
                recipient_hospital_id=hospital.id,
                consultation_request_id=consultation_request_id,
                idempotency_key=f"doctor-assign:{assign.id}",
            )
        except Exception as exc:  # pragma: no cover - assignment commit must never block on AI queue
            logger.warning("Failed to enqueue DoctorAgent brief for assignment %s: %s", assign.id, exc)

    _emit_assignment_ws(
        "DOCTOR_ASSIGNMENT_CREATED",
        hospital_id=hospital.id,
        encounter_id=enc.id,
        doctor_user_id=doc.user_id,
        assignment_id=assign.id,
        case_id=enc.emergency_case_id,
        extra={
            "doctor_id": doc.id,
            "assignment_type": assign.assignment_type,
            "encounter_reference": enc.encounter_reference,
        },
    )
    return assign


def _get_doctor_owned_assignment(
    db: Session,
    *,
    assignment_id: int,
    doctor: Doctor,
) -> DoctorAssignment:
    assign = db.get(DoctorAssignment, assignment_id)
    if not assign or assign.hospital_id != doctor.hospital_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Clinical assignment not found.")
    if assign.doctor_id != doctor.id:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Access denied: This assignment belongs to another clinician.")
    return assign


def acknowledge_assignment(db: Session, *, assignment_id: int, doctor: Doctor, actor_user: User) -> DoctorAssignment:
    assign = _get_doctor_owned_assignment(db, assignment_id=assignment_id, doctor=doctor)
    if assign.assignment_status not in ("REQUESTED", "ASSIGNED"):
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"Cannot acknowledge assignment in status '{assign.assignment_status}'.",
        )
    now = utc_now()
    prev = assign.assignment_status
    assign.assignment_status = "ACKNOWLEDGED"
    assign.acknowledged_at = now
    assign.updated_at = now
    _record_history(
        db,
        assignment_id=assign.id,
        prev_status=prev,
        new_status="ACKNOWLEDGED",
        actor_user_id=actor_user.id,
        reason="Clinician acknowledged clinical assignment",
    )

    op = doctor_availability_service.get_or_init_operational_status(db, doctor)
    op.availability_status = "EXAMINING_PATIENT" if assign.assignment_type in ("INITIAL_ASSESSMENT", "PRIMARY_TREATING") else "IN_CONSULTATION"
    op.status_source = "CLINICIAN_REPORTED"
    op.last_confirmed_at = now
    op.updated_by_user_id = actor_user.id
    doctor_availability_service.reconcile_doctor_projection(db, doctor)

    db.commit()
    db.refresh(assign)
    _emit_assignment_ws(
        "DOCTOR_ASSIGNMENT_ACKNOWLEDGED",
        hospital_id=assign.hospital_id,
        encounter_id=assign.patient_encounter_id,
        doctor_user_id=actor_user.id,
        assignment_id=assign.id,
        case_id=assign.emergency_case_id,
    )
    return assign


def decline_assignment(
    db: Session, *, assignment_id: int, doctor: Doctor, actor_user: User, reason: str
) -> DoctorAssignment:
    assign = _get_doctor_owned_assignment(db, assignment_id=assignment_id, doctor=doctor)
    if assign.assignment_status not in ("REQUESTED", "ASSIGNED", "ACKNOWLEDGED"):
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"Cannot decline assignment in status '{assign.assignment_status}'.",
        )
    now = utc_now()
    prev = assign.assignment_status
    assign.assignment_status = "DECLINED"
    assign.declined_at = now
    assign.decline_reason = reason.strip()
    assign.updated_at = now
    _record_history(
        db,
        assignment_id=assign.id,
        prev_status=prev,
        new_status="DECLINED",
        actor_user_id=actor_user.id,
        reason=assign.decline_reason,
    )

    # Clear primary projection if this clinician declined before starting primary care
    if assign.emergency_case_id:
        ec = db.get(EmergencyCase, assign.emergency_case_id)
        if ec and ec.doctor_id == doctor.id and assign.assignment_type in ("INITIAL_ASSESSMENT", "PRIMARY_TREATING"):
            ec.doctor_id = None

    _reconcile_post_closure_availability(db, doctor, actor_user, now)
    db.commit()
    db.refresh(assign)
    _emit_assignment_ws(
        "DOCTOR_ASSIGNMENT_DECLINED",
        hospital_id=assign.hospital_id,
        encounter_id=assign.patient_encounter_id,
        doctor_user_id=actor_user.id,
        assignment_id=assign.id,
        case_id=assign.emergency_case_id,
    )
    return assign


def start_assignment(db: Session, *, assignment_id: int, doctor: Doctor, actor_user: User) -> DoctorAssignment:
    assign = _get_doctor_owned_assignment(db, assignment_id=assignment_id, doctor=doctor)
    if assign.assignment_status not in ("ACKNOWLEDGED", "ASSIGNED"):
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"Cannot start examination/consultation from status '{assign.assignment_status}'.",
        )
    now = utc_now()
    prev = assign.assignment_status
    if assign.acknowledged_at is None:
        assign.acknowledged_at = now
    assign.assignment_status = "IN_PROGRESS"
    assign.started_at = now
    assign.updated_at = now
    _record_history(
        db,
        assignment_id=assign.id,
        prev_status=prev,
        new_status="IN_PROGRESS",
        actor_user_id=actor_user.id,
        reason="Clinician started clinical examination/review",
    )

    op = doctor_availability_service.get_or_init_operational_status(db, doctor)
    op.availability_status = (
        "IN_CONSULTATION" if assign.assignment_type in ("SPECIALIST_CONSULTATION", "SENIOR_REVIEW") else "EXAMINING_PATIENT"
    )
    op.status_source = "CLINICIAN_REPORTED"
    op.last_confirmed_at = now
    op.updated_by_user_id = actor_user.id
    if assign.encounter and assign.encounter.current_ward:
        loc_parts = [p for p in (assign.encounter.current_ward.ward_name, assign.encounter.current_bed.unit_code if assign.encounter.current_bed else None) if p]
        op.reported_location_label = " / ".join(loc_parts)
        op.location_source = "CLINICIAN_UPDATED"
    doctor_availability_service.reconcile_doctor_projection(db, doctor)

    db.commit()
    db.refresh(assign)
    _emit_assignment_ws(
        "DOCTOR_ASSIGNMENT_STARTED",
        hospital_id=assign.hospital_id,
        encounter_id=assign.patient_encounter_id,
        doctor_user_id=actor_user.id,
        assignment_id=assign.id,
        case_id=assign.emergency_case_id,
    )
    return assign


def _reconcile_post_closure_availability(db: Session, doctor: Doctor, actor_user: User, now: datetime) -> None:
    """Recalculates doctor operational state cleanly ONLY when zero remaining active assignments conflict."""
    remaining = (
        db.query(DoctorAssignment)
        .filter(
            DoctorAssignment.doctor_id == doctor.id,
            DoctorAssignment.assignment_status.in_(ACTIVE_ASSIGNMENT_STATES),
        )
        .all()
    )
    op = doctor_availability_service.get_or_init_operational_status(db, doctor)
    if not remaining:
        active_shift = doctor_availability_service.get_active_shift_for_doctor(db, doctor.id, at_time=now)
        if active_shift and active_shift.on_call:
            op.availability_status = "ON_CALL"
        elif active_shift and active_shift.availability_status == "AVAILABLE":
            op.availability_status = "AVAILABLE"
        elif op.availability_status in ("EXAMINING_PATIENT", "IN_CONSULTATION", "ASSIGNMENT_PENDING"):
            op.availability_status = "AVAILABLE"
        op.status_source = "SYSTEM_RECONCILED"
        op.last_confirmed_at = now
        op.updated_by_user_id = actor_user.id
    doctor_availability_service.reconcile_doctor_projection(db, doctor)


def complete_assignment(
    db: Session, *, assignment_id: int, doctor: Doctor, actor_user: User, notes: str | None = None
) -> DoctorAssignment:
    """Marks clinician's specific assignment completed; never closes the whole encounter or remaining duties."""
    assign = _get_doctor_owned_assignment(db, assignment_id=assignment_id, doctor=doctor)
    if assign.assignment_status not in ("ACKNOWLEDGED", "IN_PROGRESS"):
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"Cannot complete assignment in status '{assign.assignment_status}'. Must be ACKNOWLEDGED or IN_PROGRESS.",
        )
    now = utc_now()
    prev = assign.assignment_status
    assign.assignment_status = "COMPLETED"
    assign.completed_at = now
    assign.updated_at = now
    _record_history(
        db,
        assignment_id=assign.id,
        prev_status=prev,
        new_status="COMPLETED",
        actor_user_id=actor_user.id,
        reason=notes or "Clinical responsibility completed",
    )

    _reconcile_post_closure_availability(db, doctor, actor_user, now)
    db.commit()
    db.refresh(assign)
    _emit_assignment_ws(
        "DOCTOR_ASSIGNMENT_COMPLETED",
        hospital_id=assign.hospital_id,
        encounter_id=assign.patient_encounter_id,
        doctor_user_id=actor_user.id,
        assignment_id=assign.id,
        case_id=assign.emergency_case_id,
    )
    return assign


def cancel_assignment(
    db: Session, *, hospital: Hospital, assignment_id: int, actor_user: User, reason: str
) -> DoctorAssignment:
    assign = db.get(DoctorAssignment, assignment_id)
    if not assign or assign.hospital_id != hospital.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Clinical assignment not found at your hospital.")
    if assign.assignment_status in ("COMPLETED", "DECLINED", "CANCELLED"):
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"Assignment already in terminal state '{assign.assignment_status}'.",
        )
    now = utc_now()
    prev = assign.assignment_status
    assign.assignment_status = "CANCELLED"
    assign.cancellation_reason = reason.strip()
    assign.updated_at = now
    _record_history(
        db,
        assignment_id=assign.id,
        prev_status=prev,
        new_status="CANCELLED",
        actor_user_id=actor_user.id,
        reason=assign.cancellation_reason,
    )
    if assign.doctor:
        _reconcile_post_closure_availability(db, assign.doctor, actor_user, now)
    db.commit()
    db.refresh(assign)
    return assign
