"""Synchronous domain operations shared by the REST routers, the pipeline and the travel simulator."""
from datetime import datetime, timezone

from ..db import FirestoreSession as Session

from ..models import (STATUS_FLOW, ActivityLog, Doctor, EmergencyCase, HospitalResource, Notification, Patient, User)
from . import notifier


def status_idx(s: str) -> int:
    try:
        return STATUS_FLOW.index(s)
    except (ValueError, AttributeError):
        return 0


def log_event(db: Session, case_id: int, event: str, detail: str, actor: str = "system") -> None:
    db.add(ActivityLog(case_id=case_id, event=event, detail=detail, actor=actor))


def event_info(c: EmergencyCase) -> dict:
    return {"case_id": c.id, "patient_id": c.patient_id, "hospital_id": c.hospital_id, "doctor_id": c.doctor_id,
            "status": c.status, "eta_minutes": c.eta_minutes}


def reserve_resource(db: Session, case: EmergencyCase, rtype: str) -> bool:
    """Disabled legacy capacity mutation; use resource_service reservation lifecycle."""
    raise RuntimeError("Direct HospitalResource.available mutation is disabled; use resource_service.")


def release_resources(db: Session, case: EmergencyCase) -> None:
    """Disabled legacy capacity mutation; use resource_service.release_reservation."""
    raise RuntimeError("Direct HospitalResource.available release is disabled; use resource_service.")


def set_doctor(db: Session, case: EmergencyCase, doctor: Doctor, actor: str = "system") -> None:
    """Deprecated compatibility wrapper; does not advance emergency case status."""
    if case.doctor_id and case.doctor_id != doctor.id:
        prev = db.get(Doctor, case.doctor_id)
        if prev:
            prev.is_available = True
    case.doctor_id, doctor.is_available = doctor.id, False
    log_event(db, case.id, "DOCTOR_ASSIGNED", f"Dr. {doctor.user.full_name} ({doctor.specialty}) assigned", actor)


def notify_case_users(db: Session, case: EmergencyCase, patient_msg: str, staff_msg: str, title: str) -> None:
    """Dashboard notification for patient, authorized granted caregivers, hospital staff, assigned doctor."""
    from ..models import PatientAccessGrant
    patient = db.get(Patient, case.patient_id)
    pname = patient.display_name
    targets: list[tuple[User, str]] = []
    if patient and patient.user:
        targets.append((patient.user, patient_msg))
    granted_caregiver_ids = (
        db.query(PatientAccessGrant.grantee_user_id)
        .filter(
            PatientAccessGrant.patient_id == case.patient_id,
            PatientAccessGrant.scope == "EMERGENCY_STATUS_READ",
            PatientAccessGrant.status == "ACTIVE",
        )
        .distinct()
        .all()
    )
    for (uid,) in granted_caregiver_ids:
        u = db.get(User, uid)
        if u and (not patient.user or u.id != patient.user.id):
            targets.append((u, f"{pname}: {patient_msg}"))
    if case.hospital_id:
        from ..models import HospitalStaffMembership

        staff_user_ids = [
            m.user_id
            for m in db.query(HospitalStaffMembership)
            .filter(
                HospitalStaffMembership.hospital_id == case.hospital_id,
                HospitalStaffMembership.membership_status == "ACTIVE",
                HospitalStaffMembership.staff_role != "DOCTOR",
            )
            .all()
        ]
        staff_users = (
            db.query(User).filter(User.id.in_(staff_user_ids)).all()
            if staff_user_ids
            else []
        )
        targets += [(u, staff_msg) for u in staff_users]
    if case.doctor_id:
        targets.append((db.get(Doctor, case.doctor_id).user, staff_msg))
    for user, msg in targets:
        db.add(Notification(user_id=user.id, case_id=case.id, title=title, message=msg, channel="dashboard"))
        notifier.send_push(user.id, title, msg)
        if user.role in ("family", "patient"):
            db.add(Notification(user_id=user.id, case_id=case.id, title=f"SMS (simulated): {title}", message=msg, channel="sms"))
            notifier.send_sms(user.phone, msg)


def touch_arrival(case: EmergencyCase) -> None:
    case.status, case.eta_minutes, case.arrived_at = "PATIENT_ARRIVED", 0, datetime.now(timezone.utc)


def create_case(db: Session, patient_id: int, lat: float, lng: float, etype: str, symptoms: str | None,
                actor: str = "patient") -> EmergencyCase:
    c = EmergencyCase(patient_id=patient_id, lat=lat, lng=lng, current_lat=lat, current_lng=lng,
                      emergency_type=etype, symptoms=symptoms, status="CREATED", checklist=[], reserved_resources=[])
    db.add(c)
    db.flush()
    log_event(db, c.id, "CREATED", f"SOS triggered ({etype}); GPS {lat:.4f}, {lng:.4f}", actor)
    return c


def active_case(db: Session, patient_id: int) -> EmergencyCase | None:
    return (
        db.query(EmergencyCase)
        .filter(
            EmergencyCase.patient_id == patient_id,
            EmergencyCase.status.notin_(["COMPLETED", "CLOSED", "CANCELLED"]),
        )
        .first()
    )
