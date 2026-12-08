"""Doctor Professional Designation, Roster & Shift Scheduling Service (Prompt 07)."""
from datetime import datetime, timezone
import logging
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
from fastapi import HTTPException, status
from ..db import FirestoreSession as Session

from ..models import (
    Doctor,
    Hospital,
    HospitalDepartment,
    HospitalStaffMembership,
    SpecialistAvailability,
    User,
)
from ..schemas import DoctorDesignationUpdateIn, DoctorShiftCreateIn, DoctorShiftUpdateIn
from . import institution_access_service

logger = logging.getLogger("lifeline.doctor_roster")

DESIGNATION_RANK: dict[str, int] = {
    "JUNIOR_DOCTOR": 1,
    "RESIDENT": 2,
    "MEDICAL_OFFICER": 3,
    "SPECIALIST": 4,
    "SENIOR_SPECIALIST": 5,
    "CONSULTANT": 6,
}


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _as_utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)


def _emit_roster_ws(hospital_id: int, event_name: str, **data) -> None:
    try:
        from ..events import hub
        from . import runner

        if runner._loop is not None:
            runner.spawn(
                hub.emit(
                    event_name,
                    {"hospital_id": hospital_id, "operational_broadcast": True, "patient_id": None},
                    **data,
                )
            )
    except Exception as exc:  # pragma: no cover
        logger.warning("Failed to broadcast WS event %s: %s", event_name, exc)


def _validate_tz(tz_name: str) -> str:
    try:
        ZoneInfo(tz_name)
    except ZoneInfoNotFoundError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, f"Invalid IANA timezone: '{tz_name}'.") from exc
    return tz_name


def _verify_hospital_doctor(db: Session, hospital: Hospital, doctor_id: int, *, require_verified: bool = True) -> Doctor:
    doc = db.get(Doctor, doctor_id)
    if not doc or doc.hospital_id != hospital.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Doctor not found at your hospital.")
    mem = institution_access_service.get_active_staff_membership(db, doc.user) if doc.user else None
    if not mem or mem.hospital_id != hospital.id or mem.staff_role != "DOCTOR":
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "Doctor does not hold an ACTIVE DOCTOR staff membership at your hospital.",
        )
    if require_verified and getattr(doc, "credential_status", "PENDING_REVIEW") != "VERIFIED":
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"Doctor credential status is '{doc.credential_status}'; must be VERIFIED before roster/assignment scheduling.",
        )
    return doc


def update_doctor_designation(
    db: Session,
    *,
    hospital: Hospital,
    doctor_id: int,
    actor_user: User,
    payload: DoctorDesignationUpdateIn,
) -> Doctor:
    """Authorized institutional assignment of reviewed professional designation and department."""
    doc = _verify_hospital_doctor(db, hospital, doctor_id, require_verified=False)

    if payload.department_id is not None:
        dept = db.get(HospitalDepartment, payload.department_id)
        if not dept or dept.hospital_id != hospital.id:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "Department does not belong to your hospital.")
        doc.department_id = dept.id

    prev_desig = doc.designation
    now = utc_now()
    doc.designation = payload.designation
    if payload.experience_years is not None:
        doc.experience_years = payload.experience_years
    doc.designation_reviewed_by_user_id = actor_user.id
    doc.designation_reviewed_at = now

    institution_access_service.log_institution_audit(
        db,
        event_type="DOCTOR_DESIGNATION_UPDATED",
        actor_user=actor_user,
        hospital_id=hospital.id,
        previous_status=prev_desig,
        new_status=payload.designation,
        notes=f"Updated Doctor #{doc.id} designation to {payload.designation}.",
    )
    db.commit()
    db.refresh(doc)
    _emit_roster_ws(hospital.id, "DOCTOR_SHIFT_UPDATED", doctor_id=doc.id)
    return doc


def list_hospital_shifts(
    db: Session,
    *,
    hospital_id: int,
    doctor_id: int | None = None,
    department_id: int | None = None,
    include_cancelled: bool = False,
) -> list[SpecialistAvailability]:
    q = db.query(SpecialistAvailability).filter(SpecialistAvailability.hospital_id == hospital_id)
    if doctor_id is not None:
        q = q.filter(SpecialistAvailability.doctor_id == doctor_id)
    if department_id is not None:
        q = q.filter(SpecialistAvailability.department_id == department_id)
    if not include_cancelled:
        q = q.filter(SpecialistAvailability.shift_status != "CANCELLED")
    return q.order_by(SpecialistAvailability.shift_start.asc()).all()


def _check_shift_overlap(
    db: Session,
    *,
    doctor_id: int,
    shift_start: datetime,
    shift_end: datetime,
    exclude_shift_id: int | None = None,
) -> None:
    s_utc = _as_utc(shift_start)
    e_utc = _as_utc(shift_end)
    q = db.query(SpecialistAvailability).filter(
        SpecialistAvailability.doctor_id == doctor_id,
        SpecialistAvailability.shift_status.in_(["SCHEDULED", "ACTIVE"]),
    )
    if exclude_shift_id is not None:
        q = q.filter(SpecialistAvailability.id != exclude_shift_id)
    for existing in q.all():
        ex_s = _as_utc(existing.shift_start)
        ex_e = _as_utc(existing.shift_end)
        if ex_s and ex_e and s_utc < ex_e and e_utc > ex_s:
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                f"Conflicting active shift (#{existing.id}) overlaps with {s_utc.isoformat()} â€“ {e_utc.isoformat()}.",
            )


def create_doctor_shift(
    db: Session,
    *,
    hospital: Hospital,
    doctor_id: int,
    actor_user: User,
    payload: DoctorShiftCreateIn,
) -> SpecialistAvailability:
    """Create a validated doctor shift in SpecialistAvailability without fabricating roster entries."""
    doc = _verify_hospital_doctor(db, hospital, doctor_id, require_verified=True)
    _validate_tz(payload.timezone_name)

    start_utc = _as_utc(payload.shift_start)
    end_utc = _as_utc(payload.shift_end)
    if not start_utc or not end_utc or end_utc <= start_utc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "shift_end must occur after shift_start.")

    dept_id = payload.department_id if payload.department_id is not None else doc.department_id
    if dept_id is not None:
        dept = db.get(HospitalDepartment, dept_id)
        if not dept or dept.hospital_id != hospital.id:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "Department does not belong to your hospital.")

    _check_shift_overlap(db, doctor_id=doc.id, shift_start=start_utc, shift_end=end_utc)

    now = utc_now()
    initial_shift_status = "ACTIVE" if (start_utc <= now < end_utc) else "SCHEDULED"
    avail_status = "ON_CALL" if payload.on_call else payload.availability_status

    shift = SpecialistAvailability(
        doctor_id=doc.id,
        hospital_id=hospital.id,
        department_id=dept_id,
        availability_status=avail_status,
        shift_start=start_utc,
        shift_end=end_utc,
        shift_type=payload.shift_type,
        shift_status=initial_shift_status,
        timezone_name=payload.timezone_name,
        notes=payload.notes,
        on_call=payload.on_call,
        last_verified_at=now,
        verified_by_user_id=actor_user.id,
        created_by_user_id=actor_user.id,
        created_at=now,
        updated_at=now,
    )
    db.add(shift)
    db.commit()
    db.refresh(shift)
    _emit_roster_ws(hospital.id, "DOCTOR_SHIFT_UPDATED", shift_id=shift.id, doctor_id=doc.id)
    return shift


def update_doctor_shift(
    db: Session,
    *,
    hospital: Hospital,
    shift_id: int,
    actor_user: User,
    payload: DoctorShiftUpdateIn,
) -> SpecialistAvailability:
    """Update future/active shift parameters or cancel/complete cleanly."""
    shift = db.get(SpecialistAvailability, shift_id)
    if not shift or shift.hospital_id != hospital.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Doctor shift not found at your hospital.")

    if shift.shift_status in ("COMPLETED", "CANCELLED"):
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"Historical or cancelled shift (#{shift.id}) cannot be modified once {shift.shift_status}.",
        )

    data = payload.model_dump(exclude_unset=True)
    if "timezone_name" in data and data["timezone_name"]:
        _validate_tz(data["timezone_name"])

    if "department_id" in data and data["department_id"] is not None:
        dept = db.get(HospitalDepartment, data["department_id"])
        if not dept or dept.hospital_id != hospital.id:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "Department does not belong to your hospital.")

    new_start = _as_utc(data.get("shift_start") or shift.shift_start)
    new_end = _as_utc(data.get("shift_end") or shift.shift_end)
    if new_end <= new_start:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "shift_end must occur after shift_start.")

    new_status = data.get("shift_status", shift.shift_status)
    if new_status in ("SCHEDULED", "ACTIVE"):
        _check_shift_overlap(
            db,
            doctor_id=shift.doctor_id,
            shift_start=new_start,
            shift_end=new_end,
            exclude_shift_id=shift.id,
        )

    for k, v in data.items():
        if v is not None:
            setattr(shift, k, _as_utc(v) if isinstance(v, datetime) else v)

    shift.verified_by_user_id = actor_user.id
    shift.last_verified_at = utc_now()
    shift.updated_at = utc_now()
    db.commit()
    db.refresh(shift)
    _emit_roster_ws(hospital.id, "DOCTOR_SHIFT_UPDATED", shift_id=shift.id, doctor_id=shift.doctor_id)
    return shift
