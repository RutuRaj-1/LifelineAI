"""Personalized Appointment Management Service (Prompt 04).

Manages household/patient-entered medical appointments and optional FollowUpPlan linkage
without implying external clinic booking confirmation or mutating clinical follow-up completion.
"""
from datetime import datetime, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import HTTPException, status
from ..sqlalchemy_compat import IntegrityError
from ..db import FirestoreSession as Session

from ..events import hub
from ..models import Appointment, FollowUpPlan, Hospital, MedicalReport, Patient, User
from . import access_service, runner


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _as_utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)


def _validate_tz(tz_name: str) -> None:
    try:
        ZoneInfo(tz_name)
    except (ZoneInfoNotFoundError, KeyError, ValueError) as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"Invalid IANA timezone: {tz_name}") from exc


def _emit_appointment_event(event: str, appt: Appointment) -> None:
    try:
        runner.spawn(
            hub.emit(
                event,
                {
                    "patient_id": appt.patient_id,
                    "appointment_id": appt.id,
                    "required_scope": "APPOINTMENT_READ",
                },
                status=appt.status,
            )
        )
    except Exception:
        pass


def serialize_appointment(a: Appointment) -> dict:
    return {
        "id": a.id,
        "patient_id": a.patient_id,
        "household_id": a.household_id,
        "source_follow_up_plan_id": a.source_follow_up_plan_id,
        "linked_report_id": a.linked_report_id,
        "provider_name": a.provider_name,
        "hospital_id": a.hospital_id,
        "hospital_name": a.hospital.name if a.hospital else None,
        "specialty": a.specialty,
        "appointment_title": a.appointment_title,
        "appointment_at": a.appointment_at,
        "timezone": a.timezone,
        "location": a.location,
        "notes": a.notes,
        "source_type": a.source_type,
        "is_provider_confirmed": a.source_type == "PROVIDER_CONFIRMED",
        "status": a.status,
        "reminder_minutes_before": a.reminder_minutes_before,
        "reminder_sent_at": a.reminder_sent_at,
        "created_by_user_id": a.created_by_user_id,
        "created_by_name": a.created_by.full_name if a.created_by else None,
        "created_at": a.created_at,
        "updated_at": a.updated_at,
    }


def list_appointments(
    db: Session,
    user: User,
    patient_id: int,
    *,
    scope_filter: str | None = None,
) -> list[Appointment]:
    p = db.get(Patient, patient_id)
    if not p:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Patient profile not found")
    access_service.require_patient_scope(db, user, patient_id, "APPOINTMENT_READ")

    q = db.query(Appointment).filter(Appointment.patient_id == patient_id)
    now = utc_now()
    if scope_filter == "upcoming":
        q = q.filter(Appointment.status.in_(["PLANNED", "SCHEDULED"]), Appointment.appointment_at >= now)
    elif scope_filter == "past":
        q = q.filter((Appointment.appointment_at < now) | (Appointment.status.in_(["COMPLETED", "CANCELLED"])))
    return q.order_by(Appointment.appointment_at.asc()).all()


def create_appointment(
    db: Session,
    user: User,
    patient_id: int,
    *,
    appointment_title: str,
    appointment_at: datetime,
    timezone_name: str = "UTC",
    provider_name: str | None = None,
    hospital_id: int | None = None,
    specialty: str | None = None,
    location: str | None = None,
    notes: str | None = None,
    status_val: str = "SCHEDULED",
    source_follow_up_plan_id: int | None = None,
    linked_report_id: int | None = None,
    household_id: int | None = None,
    reminder_minutes_before: int | None = 60,
) -> Appointment:
    p = db.get(Patient, patient_id)
    if not p:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Patient profile not found")
    access_service.require_patient_scope(db, user, patient_id, "APPOINTMENT_MANAGE")
    _validate_tz(timezone_name)

    source_type = "HOUSEHOLD_ENTERED"
    if source_follow_up_plan_id is not None:
        fu = db.get(FollowUpPlan, source_follow_up_plan_id)
        if not fu or fu.patient_id != patient_id:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "Follow-up plan must belong to the selected patient")
        existing = (
            db.query(Appointment)
            .filter(
                Appointment.source_follow_up_plan_id == source_follow_up_plan_id,
                Appointment.status != "CANCELLED",
            )
            .first()
        )
        if existing:
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                "An active personal appointment is already linked to this post-emergency follow-up plan",
            )
        source_type = "FOLLOW_UP_LINKED"

    if linked_report_id is not None:
        access_service.require_patient_scope(db, user, patient_id, "MEDICAL_REPORT_READ")
        rep = db.get(MedicalReport, linked_report_id)
        if not rep or rep.patient_id != patient_id:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "Linked document must belong to the selected patient")

    if hospital_id is not None:
        hosp = db.get(Hospital, hospital_id)
        if not hosp:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Hospital not found")

    now = utc_now()
    appt = Appointment(
        patient_id=patient_id,
        household_id=household_id,
        source_follow_up_plan_id=source_follow_up_plan_id,
        linked_report_id=linked_report_id,
        provider_name=provider_name.strip() if provider_name else None,
        hospital_id=hospital_id,
        specialty=specialty.strip() if specialty else None,
        appointment_title=appointment_title.strip(),
        appointment_at=_as_utc(appointment_at) or now,
        timezone=timezone_name,
        location=location.strip() if location else None,
        notes=notes.strip() if notes else None,
        source_type=source_type,
        status=status_val,
        reminder_minutes_before=reminder_minutes_before,
        created_by_user_id=user.id,
        created_at=now,
        updated_at=now,
    )
    db.add(appt)
    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, "Follow-up plan is already linked to another appointment") from exc

    access_service.log_access_audit(
        db,
        user.id,
        "APPOINTMENT_CREATED",
        patient_id=patient_id,
        household_id=household_id,
        permission_scope="APPOINTMENT_MANAGE",
        outcome="RECORDED",
        entity_type="appointment",
        entity_id=appt.id,
        detail=f"Personal appointment created ({source_type})",
    )
    db.commit()
    db.refresh(appt)
    _emit_appointment_event("APPOINTMENT_CREATED", appt)
    return appt


def update_appointment(
    db: Session,
    user: User,
    appointment_id: int,
    *,
    appointment_title: str | None = None,
    appointment_at: datetime | None = None,
    timezone_name: str | None = None,
    provider_name: str | None = None,
    specialty: str | None = None,
    location: str | None = None,
    notes: str | None = None,
    status_val: str | None = None,
    reminder_minutes_before: int | None = None,
) -> Appointment:
    appt = db.get(Appointment, appointment_id)
    if not appt:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Appointment not found")
    access_service.require_patient_scope(db, user, appt.patient_id, "APPOINTMENT_MANAGE")

    if timezone_name is not None:
        _validate_tz(timezone_name)
        appt.timezone = timezone_name
    if appointment_title is not None:
        appt.appointment_title = appointment_title.strip()
    if appointment_at is not None:
        appt.appointment_at = _as_utc(appointment_at) or appt.appointment_at
        appt.reminder_sent_at = None  # Reset reminder delivery when rescheduled
    if provider_name is not None:
        appt.provider_name = provider_name.strip() or None
    if specialty is not None:
        appt.specialty = specialty.strip() or None
    if location is not None:
        appt.location = location.strip() or None
    if notes is not None:
        appt.notes = notes.strip() or None
    if reminder_minutes_before is not None:
        appt.reminder_minutes_before = reminder_minutes_before
    if status_val is not None:
        # Personal appointment completion never mutates linked clinician FollowUpPlan status
        appt.status = status_val

    appt.updated_at = utc_now()
    db.commit()
    db.refresh(appt)
    _emit_appointment_event("APPOINTMENT_UPDATED", appt)
    return appt
