"""Authoritative Doctor Operational Availability, Location & Deterministic Eligibility Service (Prompt 07)."""
from datetime import datetime, timezone
import logging
from fastapi import HTTPException, status
from ..db import FirestoreSession as Session

from ..models import (
    Doctor,
    DoctorAssignment,
    DoctorOperationalStatus,
    Hospital,
    HospitalDepartment,
    SpecialistAvailability,
    User,
)
from ..schemas import DoctorAvailabilityUpdateIn
from . import doctor_roster_service, institution_access_service
from .serialize import doctor_dict, doctor_operational_status_dict, shift_dict

logger = logging.getLogger("lifeline.doctor_availability")

BUSY_EXCLUSIVE_STATUSES = {"IN_PROCEDURE", "IN_OPERATION_THEATRE"}
BLOCKED_UNAVAILABLE_STATUSES = {"OFF_DUTY", "TEMPORARILY_UNAVAILABLE"}
ACTIVE_ASSIGNMENT_STATUSES = ("REQUESTED", "ASSIGNED", "ACKNOWLEDGED", "IN_PROGRESS")


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _as_utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)


def _emit_avail_ws(hospital_id: int, doctor_id: int, availability_status: str) -> None:
    try:
        from ..events import hub
        from . import runner

        if runner._loop is not None:
            runner.spawn(
                hub.emit(
                    "DOCTOR_AVAILABILITY_UPDATED",
                    {"hospital_id": hospital_id, "operational_broadcast": True, "patient_id": None},
                    doctor_id=doctor_id,
                    availability_status=availability_status,
                )
            )
    except Exception as exc:  # pragma: no cover
        logger.warning("Failed to broadcast WS DOCTOR_AVAILABILITY_UPDATED: %s", exc)


def get_or_init_operational_status(db: Session, doctor: Doctor) -> DoctorOperationalStatus:
    """Return canonical DoctorOperationalStatus row; defaults honestly to UNKNOWN (never fabricated)."""
    st = db.query(DoctorOperationalStatus).filter(DoctorOperationalStatus.doctor_id == doctor.id).first()
    if st:
        return st
    now = utc_now()
    st = DoctorOperationalStatus(
        doctor_id=doctor.id,
        hospital_id=doctor.hospital_id,
        availability_status="UNKNOWN",
        current_department_id=doctor.department_id,
        location_source="UNKNOWN",
        status_source="UNKNOWN",
        created_at=now,
        updated_at=now,
    )
    db.add(st)
    db.flush()
    return st


def get_active_shift_for_doctor(
    db: Session, doctor_id: int, *, at_time: datetime | None = None
) -> SpecialistAvailability | None:
    now = _as_utc(at_time) or utc_now()
    shifts = (
        db.query(SpecialistAvailability)
        .filter(
            SpecialistAvailability.doctor_id == doctor_id,
            SpecialistAvailability.shift_status.in_(["SCHEDULED", "ACTIVE"]),
        )
        .order_by(SpecialistAvailability.shift_start.asc())
        .all()
    )
    for s in shifts:
        st = _as_utc(s.shift_start)
        en = _as_utc(s.shift_end)
        if st and en and st <= now < en:
            return s
    return None


def reconcile_doctor_projection(db: Session, doctor: Doctor) -> bool:
    """Recomputes legacy compatibility projection `Doctor.is_available` from authoritative operational state."""
    st = db.query(DoctorOperationalStatus).filter(DoctorOperationalStatus.doctor_id == doctor.id).first()
    active_exclusive = (
        db.query(DoctorAssignment.id)
        .filter(
            DoctorAssignment.doctor_id == doctor.id,
            DoctorAssignment.assignment_status.in_(ACTIVE_ASSIGNMENT_STATUSES),
            DoctorAssignment.is_exclusive_commitment.is_(True),
        )
        .first()
    )
    if st is None or st.availability_status == "UNKNOWN":
        # When operational state has never been attested yet, preserve compatibility if unblocked
        projected = active_exclusive is None and getattr(doctor, "credential_status", "PENDING_REVIEW") == "VERIFIED"
    elif st.availability_status in ("AVAILABLE", "ON_CALL", "EXAMINING_PATIENT", "IN_CONSULTATION", "ASSIGNMENT_PENDING"):
        projected = active_exclusive is None
    else:
        projected = False
    doctor.is_available = bool(projected)
    db.flush()
    return doctor.is_available


def update_operational_status(
    db: Session,
    *,
    hospital: Hospital,
    doctor: Doctor,
    actor_user: User,
    payload: DoctorAvailabilityUpdateIn,
) -> DoctorOperationalStatus:
    """Authoritative clinician or coordinator operational availability & location update."""
    if doctor.hospital_id != hospital.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Doctor not found at your hospital.")

    if payload.current_department_id is not None:
        dept = db.get(HospitalDepartment, payload.current_department_id)
        if not dept or dept.hospital_id != hospital.id:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "Department does not belong to your hospital.")

    st = get_or_init_operational_status(db, doctor)
    now = utc_now()
    st.hospital_id = hospital.id
    st.availability_status = payload.availability_status
    if payload.current_department_id is not None:
        st.current_department_id = payload.current_department_id
    if payload.reported_location_label is not None:
        st.reported_location_label = payload.reported_location_label.strip() or None
        st.location_source = "CLINICIAN_UPDATED" if actor_user.role == "doctor" else "OPERATIONAL_ASSIGNMENT"
    if payload.assigned_location_label is not None:
        st.assigned_location_label = payload.assigned_location_label.strip() or None
        if payload.reported_location_label is None:
            st.location_source = "OPERATIONAL_ASSIGNMENT"
    st.status_source = "CLINICIAN_REPORTED" if actor_user.role == "doctor" else "STAFF_COORDINATED"
    if payload.reason is not None:
        st.reason = payload.reason.strip() or None
    st.last_confirmed_at = now
    st.updated_by_user_id = actor_user.id
    st.updated_at = now

    reconcile_doctor_projection(db, doctor)
    db.commit()
    db.refresh(st)
    _emit_avail_ws(hospital.id, doctor.id, st.availability_status)
    return st


def evaluate_doctor_eligibility(
    db: Session,
    *,
    hospital_id: int,
    doctor: Doctor,
    required_specialty: str | None = None,
    required_department_id: int | None = None,
    required_designation: str | None = None,
    check_exclusive: bool = False,
    at_time: datetime | None = None,
) -> dict:
    """Deterministic clinician eligibility evaluation returning factual code & reason (never AI-selected)."""
    mem = institution_access_service.get_active_staff_membership(db, doctor.user) if doctor.user else None
    active_shift = get_active_shift_for_doctor(db, doctor.id, at_time=at_time)
    op_status = db.query(DoctorOperationalStatus).filter(DoctorOperationalStatus.doctor_id == doctor.id).first()

    active_assignments = (
        db.query(DoctorAssignment)
        .filter(
            DoctorAssignment.doctor_id == doctor.id,
            DoctorAssignment.assignment_status.in_(ACTIVE_ASSIGNMENT_STATUSES),
        )
        .all()
    )
    has_exclusive = any(a.is_exclusive_commitment for a in active_assignments)

    base = {
        "doctor": doctor_dict(doctor),
        "operational_status": doctor_operational_status_dict(op_status) if op_status else None,
        "active_shift": shift_dict(active_shift) if active_shift else None,
        "active_assignment_count": len(active_assignments),
        "is_eligible": False,
        "requires_confirmation": False,
        "eligibility_code": "STATUS_UNKNOWN",
        "reason": "Operational availability unknown.",
    }

    if doctor.hospital_id != hospital_id or not mem or mem.hospital_id != hospital_id or mem.staff_role != "DOCTOR":
        base["eligibility_code"] = "MEMBERSHIP_INACTIVE"
        base["reason"] = "Doctor does not hold an ACTIVE DOCTOR membership at this hospital."
        return base

    if getattr(doctor, "credential_status", "PENDING_REVIEW") != "VERIFIED":
        base["eligibility_code"] = "CREDENTIAL_PENDING"
        base["reason"] = f"Doctor credential status is {doctor.credential_status} (must be VERIFIED)."
        return base

    if required_specialty:
        doc_spec = (doctor.specialty or "").strip().lower()
        req_spec = required_specialty.strip().lower()
        if req_spec not in doc_spec and doc_spec not in req_spec:
            base["eligibility_code"] = "SPECIALTY_MISMATCH"
            base["reason"] = f"Doctor specialty '{doctor.specialty}' does not match requested '{required_specialty}'."
            return base

    if required_department_id is not None and doctor.department_id != required_department_id:
        shift_dept_match = active_shift is not None and active_shift.department_id == required_department_id
        op_dept_match = op_status is not None and op_status.current_department_id == required_department_id
        if not (shift_dept_match or op_dept_match):
            base["eligibility_code"] = "DEPARTMENT_MISMATCH"
            base["reason"] = "Doctor is not affiliated or scheduled in the requested department."
            return base

    if required_designation:
        req_rank = doctor_roster_service.DESIGNATION_RANK.get(required_designation)
        doc_desig = getattr(doctor, "designation", None)
        doc_rank = doctor_roster_service.DESIGNATION_RANK.get(doc_desig or "")
        if req_rank is not None and (doc_rank is None or doc_rank < req_rank):
            base["eligibility_code"] = "DESIGNATION_MISMATCH"
            base["reason"] = (
                f"Confirmed designation '{doc_desig or 'UNREVIEWED'}' does not satisfy required '{required_designation}'."
            )
            return base

    curr_avail = op_status.availability_status if op_status else "UNKNOWN"
    if curr_avail in BLOCKED_UNAVAILABLE_STATUSES:
        base["eligibility_code"] = "OFF_DUTY" if curr_avail == "OFF_DUTY" else "CURRENTLY_UNAVAILABLE"
        base["reason"] = f"Doctor operational status is {curr_avail}."
        return base

    if curr_avail in BUSY_EXCLUSIVE_STATUSES or (has_exclusive and check_exclusive):
        base["eligibility_code"] = "CONFLICTING_ASSIGNMENT"
        base["reason"] = (
            f"Doctor has an active exclusive clinical commitment (status: {curr_avail})."
            if curr_avail in BUSY_EXCLUSIVE_STATUSES
            else "Doctor holds an active exclusive patient commitment."
        )
        return base

    if active_shift and active_shift.availability_status in ("OFF_DUTY", "UNAVAILABLE", "BUSY"):
        base["eligibility_code"] = (
            "OFF_DUTY" if active_shift.availability_status == "OFF_DUTY" else "CURRENTLY_UNAVAILABLE"
        )
        base["reason"] = f"Active roster shift status is {active_shift.availability_status}."
        return base

    if curr_avail == "ON_CALL" or (active_shift is not None and active_shift.on_call and curr_avail != "AVAILABLE"):
        base["is_eligible"] = True
        base["requires_confirmation"] = True
        base["eligibility_code"] = "ON_CALL_CONFIRMATION_REQUIRED"
        base["reason"] = "Doctor is ON_CALL; assignment requires explicit clinician acknowledgement."
        return base

    if curr_avail == "UNKNOWN" and active_shift is None:
        base["eligibility_code"] = "STATUS_UNKNOWN"
        base["reason"] = "Doctor has no active roster shift and unconfirmed (UNKNOWN) operational availability."
        return base

    if active_shift is None and curr_avail not in ("AVAILABLE", "EXAMINING_PATIENT", "IN_CONSULTATION", "ASSIGNMENT_PENDING"):
        base["eligibility_code"] = "OFF_DUTY"
        base["reason"] = "Doctor is outside active scheduled roster window."
        return base

    base["is_eligible"] = True
    base["eligibility_code"] = "ELIGIBLE"
    base["reason"] = "Verified clinician is operationally available and roster-eligible."
    return base


def list_hospital_doctor_availability(
    db: Session,
    *,
    hospital_id: int,
    department_id: int | None = None,
    specialty: str | None = None,
    designation: str | None = None,
    only_verified: bool = False,
) -> list[dict]:
    """List verified/institution doctors with reconciled shift, operational status, location, and eligibility."""
    q = db.query(Doctor).filter(Doctor.hospital_id == hospital_id)
    if department_id is not None:
        q = q.filter(Doctor.department_id == department_id)
    if specialty:
        q = q.filter(Doctor.specialty.ilike(f"%{specialty.strip()}%"))
    if designation:
        q = q.filter(Doctor.designation == designation)
    if only_verified:
        q = q.filter(Doctor.credential_status == "VERIFIED")

    rows = []
    for doc in q.order_by(Doctor.id.asc()).all():
        rows.append(
            evaluate_doctor_eligibility(
                db,
                hospital_id=hospital_id,
                doctor=doc,
            )
        )
    return rows
