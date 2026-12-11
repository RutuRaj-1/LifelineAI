"""Hospital-specific Patient Encounter Registry & Walk-In / Arrival Registration Service."""
from __future__ import annotations

import logging
import uuid
from datetime import datetime, timezone

from fastapi import HTTPException, status
from ..sqlalchemy_compat import or_
from ..db import FirestoreSession as Session

from ..models import (
    EmergencyCase,
    Hospital,
    HospitalDepartment,
    HospitalRoom,
    HospitalWard,
    Patient,
    PatientEncounter,
    ResourceAllocation,
    User,
)
from ..schemas import AllocationReleaseIn, EncounterCreateIn, EncounterDispositionIn, EncounterRegisterIn

logger = logging.getLogger("lifeline.encounter_service")


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _emit_ws(event_name: str, hospital_id: int, patient_id: int | None, data: dict) -> None:
    try:
        from ..events import hub
        from . import runner

        if runner._loop is not None:
            runner.spawn(hub.emit(event_name, {"hospital_id": hospital_id, "patient_id": patient_id}, **data))
    except Exception as exc:  # pragma: no cover
        logger.warning("Failed to emit WS event %s: %s", event_name, exc)


def _validate_location_hierarchy(
    db: Session,
    hospital_id: int,
    department_id: int | None,
    ward_id: int | None,
    room_id: int | None,
) -> tuple[int | None, int | None, int | None]:
    resolved_dept = department_id
    resolved_ward = ward_id
    if room_id is not None:
        room = db.get(HospitalRoom, room_id)
        if not room or room.hospital_id != hospital_id:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "Specified room does not belong to your hospital.")
        if resolved_ward is not None and room.ward_id != resolved_ward:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "Room does not belong to specified ward.")
        resolved_ward = room.ward_id
    if resolved_ward is not None:
        ward = db.get(HospitalWard, resolved_ward)
        if not ward or ward.hospital_id != hospital_id:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "Specified ward does not belong to your hospital.")
        if resolved_dept is not None and ward.department_id != resolved_dept:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "Ward does not belong to specified department.")
        resolved_dept = ward.department_id
    if resolved_dept is not None:
        dept = db.get(HospitalDepartment, resolved_dept)
        if not dept or dept.hospital_id != hospital_id:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "Specified department does not belong to your hospital.")
    return resolved_dept, resolved_ward, room_id


def create_or_link_referral_encounter(
    db: Session,
    *,
    case: EmergencyCase,
    hospital_id: int,
    actor_user: User,
    register_immediately: bool = False,
    commit: bool = False,
) -> tuple[PatientEncounter, bool]:
    """Idempotently retrieves or creates an operational PatientEncounter for an accepted referral case."""
    existing = (
        db.query(PatientEncounter)
        .filter(
            PatientEncounter.hospital_id == hospital_id,
            PatientEncounter.emergency_case_id == case.id,
            PatientEncounter.encounter_status != "CANCELLED",
        )
        .first()
    )
    now = utc_now()
    if existing:
        if existing.arrival_at is None and case.arrived_at is not None:
            existing.arrival_at = case.arrived_at
        if existing.encounter_status == "EXPECTED":
            existing.encounter_status = "REGISTERED" if register_immediately else "ARRIVED"
        if not getattr(existing, "reception_token", None):
            existing.reception_token = f"TKN-{hospital_id}-{uuid.uuid4().hex[:5].upper()}"
        if register_immediately and existing.registered_at is None:
            existing.registered_at = now
            existing.registered_by_user_id = actor_user.id
        existing.updated_at = now
        if commit:
            db.commit()
            db.refresh(existing)
        return existing, False

    ref = f"ENC-{hospital_id}-{uuid.uuid4().hex[:8].upper()}"
    token_val = f"TKN-{hospital_id}-{uuid.uuid4().hex[:5].upper()}"
    enc = PatientEncounter(
        hospital_id=hospital_id,
        patient_id=case.patient_id,
        emergency_case_id=case.id,
        encounter_reference=ref,
        reception_token=token_val,
        fee_status="NOT_RECORDED",
        encounter_type="EMERGENCY_REFERRAL",
        encounter_status="REGISTERED" if register_immediately else "ARRIVED",
        identity_status="LINKED" if case.patient_id else "TEMPORARY_UNIDENTIFIED",
        arrival_at=case.arrived_at or now,
        registered_at=now if register_immediately else None,
        registered_by_user_id=actor_user.id if register_immediately else None,
        created_at=now,
        updated_at=now,
    )
    db.add(enc)
    db.flush()

    # Link any pre-arrival bed allocation bound to this emergency case cleanly
    active_alloc = (
        db.query(ResourceAllocation)
        .filter(
            ResourceAllocation.hospital_id == hospital_id,
            ResourceAllocation.emergency_case_id == case.id,
            ResourceAllocation.allocation_status.in_(["HELD", "RESERVED", "OCCUPIED"]),
        )
        .first()
    )
    if active_alloc:
        active_alloc.patient_encounter_id = enc.id
        if active_alloc.physical_unit:
            enc.current_department_id = active_alloc.physical_unit.department_id
            enc.current_ward_id = active_alloc.physical_unit.ward_id
            enc.current_room_id = active_alloc.physical_unit.room_id
            if active_alloc.allocation_status == "OCCUPIED":
                enc.current_bed_id = active_alloc.physical_unit.id

    if commit:
        db.commit()
        db.refresh(enc)
    return enc, True


def create_encounter(
    db: Session,
    *,
    hospital: Hospital,
    actor_user: User,
    payload: EncounterCreateIn,
) -> PatientEncounter:
    """Register a walk-in emergency, observation, inpatient, or pre-linked referral encounter."""
    now = utc_now()

    if payload.emergency_case_id is not None:
        case = db.get(EmergencyCase, payload.emergency_case_id)
        if not case or case.hospital_id != hospital.id:
            raise HTTPException(
                status.HTTP_404_NOT_FOUND,
                "Emergency case not found or not accepted by your hospital.",
            )
        enc, _ = create_or_link_referral_encounter(
            db,
            case=case,
            hospital_id=hospital.id,
            actor_user=actor_user,
            register_immediately=True,
            commit=False,
        )
        if payload.operational_notes:
            enc.operational_notes = payload.operational_notes.strip()
        dept_id, ward_id, room_id = _validate_location_hierarchy(
            db, hospital.id, payload.department_id, payload.ward_id, payload.room_id
        )
        if dept_id is not None:
            enc.current_department_id = dept_id
        if ward_id is not None:
            enc.current_ward_id = ward_id
        if room_id is not None:
            enc.current_room_id = room_id
        db.commit()
        db.refresh(enc)
        _emit_ws("ENCOUNTER_REGISTERED", hospital.id, enc.patient_id, {"encounter_id": enc.id})
        return enc

    linked_patient = None
    if payload.patient_id is not None:
        linked_patient = db.get(Patient, payload.patient_id)
        if not linked_patient:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Canonical patient profile not found.")
        identity_status = "LINKED"
    else:
        if not payload.temporary_display_name or not payload.temporary_display_name.strip():
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_ENTITY,
                "Provide patient_id for linked registration or temporary_display_name for unidentified walk-in arrival.",
            )
        identity_status = "TEMPORARY_UNIDENTIFIED"

    dept_id, ward_id, room_id = _validate_location_hierarchy(
        db, hospital.id, payload.department_id, payload.ward_id, payload.room_id
    )

    ref = f"ENC-{hospital.id}-{uuid.uuid4().hex[:8].upper()}"
    enc = PatientEncounter(
        hospital_id=hospital.id,
        patient_id=linked_patient.id if linked_patient else None,
        emergency_case_id=None,
        encounter_reference=ref,
        reception_token=f"TKN-{hospital.id}-{uuid.uuid4().hex[:5].upper()}",
        fee_status=payload.fee_status or "NOT_RECORDED",
        encounter_type=payload.encounter_type,
        encounter_status="REGISTERED",
        identity_status=identity_status,
        temporary_display_name=payload.temporary_display_name.strip() if payload.temporary_display_name else None,
        temporary_phone=payload.temporary_phone.strip() if payload.temporary_phone else None,
        temporary_demographics_notes=payload.temporary_demographics_notes,
        current_department_id=dept_id,
        current_ward_id=ward_id,
        current_room_id=room_id,
        arrival_at=now,
        registered_at=now,
        registered_by_user_id=actor_user.id,
        operational_notes=payload.operational_notes.strip() if payload.operational_notes else None,
        created_at=now,
        updated_at=now,
    )
    db.add(enc)
    db.commit()
    db.refresh(enc)

    _emit_ws("ENCOUNTER_REGISTERED", hospital.id, enc.patient_id, {"encounter_id": enc.id})
    return enc


def register_or_update_encounter(
    db: Session,
    *,
    hospital: Hospital,
    encounter_id: int,
    actor_user: User,
    payload: EncounterRegisterIn,
) -> PatientEncounter:
    enc = db.get(PatientEncounter, encounter_id)
    if not enc or enc.hospital_id != hospital.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Patient encounter not found at your hospital.")
    if enc.encounter_status in ("CLOSED", "CANCELLED"):
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"Cannot update encounter in terminal state '{enc.encounter_status}'.",
        )

    now = utc_now()
    if payload.patient_id is not None:
        pat = db.get(Patient, payload.patient_id)
        if not pat:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Canonical patient profile not found.")
        enc.patient_id = pat.id
        enc.identity_status = "RECONCILED" if enc.identity_status == "TEMPORARY_UNIDENTIFIED" else "LINKED"

    if payload.temporary_display_name is not None:
        enc.temporary_display_name = payload.temporary_display_name.strip()
    if payload.temporary_phone is not None:
        enc.temporary_phone = payload.temporary_phone.strip()
    if payload.temporary_demographics_notes is not None:
        enc.temporary_demographics_notes = payload.temporary_demographics_notes
    if payload.operational_notes is not None:
        enc.operational_notes = payload.operational_notes.strip()

    if any(x is not None for x in (payload.department_id, payload.ward_id, payload.room_id)):
        d_id, w_id, r_id = _validate_location_hierarchy(
            db,
            hospital.id,
            payload.department_id or enc.current_department_id,
            payload.ward_id if payload.ward_id is not None else enc.current_ward_id,
            payload.room_id if payload.room_id is not None else enc.current_room_id,
        )
        enc.current_department_id = d_id
        enc.current_ward_id = w_id
        enc.current_room_id = r_id

    if enc.registered_at is None:
        enc.registered_at = now
        enc.registered_by_user_id = actor_user.id
    if payload.generate_reception_token or not getattr(enc, "reception_token", None):
        enc.reception_token = getattr(enc, "reception_token", None) or f"TKN-{hospital.id}-{uuid.uuid4().hex[:5].upper()}"
    if payload.fee_status is not None:
        enc.fee_status = payload.fee_status

    if payload.encounter_status is not None:
        if payload.encounter_status == "ADMITTED":
            from . import institution_access_service

            mem = institution_access_service.get_active_staff_membership(db, actor_user)
            if mem and mem.staff_role == "RECEPTIONIST":
                raise HTTPException(
                    status.HTTP_403_FORBIDDEN,
                    "Receptionists cannot record physician admission disposition decisions; use clinical disposition workflow.",
                )
        enc.encounter_status = payload.encounter_status
        if payload.encounter_status == "DISCHARGED":
            enc.discharge_at = now
        elif payload.encounter_status == "CLOSED":
            enc.closed_at = now
    elif enc.encounter_status in ("EXPECTED", "ARRIVED"):
        enc.encounter_status = "REGISTERED"

    enc.updated_at = now
    db.commit()
    db.refresh(enc)
    _emit_ws("ENCOUNTER_REGISTERED", hospital.id, enc.patient_id, {"encounter_id": enc.id})
    return enc


def record_admission_disposition(
    db: Session,
    *,
    hospital: Hospital,
    encounter_id: int,
    actor_user: User,
    payload: EncounterDispositionIn,
) -> PatientEncounter:
    """Authorized admission/observation disposition with non-admission resource release."""
    from . import institution_access_service, resource_allocation_service, resource_service

    enc = db.get(PatientEncounter, encounter_id)
    if not enc or enc.hospital_id != hospital.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Patient encounter not found at your hospital.")
    if enc.encounter_status in ("CLOSED", "CANCELLED"):
        raise HTTPException(status.HTTP_409_CONFLICT, f"Encounter is already in terminal state '{enc.encounter_status}'.")

    mem = institution_access_service.get_active_staff_membership(db, actor_user)
    if payload.admission_disposition in ("ADMITTED", "NOT_ADMITTED", "TRANSFERRED"):
        if actor_user.role != "doctor" and (not mem or mem.staff_role == "RECEPTIONIST"):
            raise HTTPException(
                status.HTTP_403_FORBIDDEN,
                "Clinical admission disposition requires an authorized doctor or clinical coordinator (not receptionist).",
            )

    now = utc_now()
    enc.admission_disposition = payload.admission_disposition
    enc.disposition_reason = payload.disposition_reason.strip()
    enc.disposition_decided_by_user_id = actor_user.id
    enc.disposition_decided_at = now
    if payload.admission_disposition == "ADMITTED":
        enc.encounter_status = "ADMITTED"
    elif payload.admission_disposition == "UNDER_OBSERVATION":
        enc.encounter_status = "ACTIVE"
    elif payload.admission_disposition == "TRANSFERRED":
        enc.encounter_status = "TRANSFERRED"
    elif payload.admission_disposition in ("NOT_ADMITTED", "CANCELLED"):
        enc.encounter_status = "DISCHARGED" if payload.admission_disposition == "NOT_ADMITTED" else "CANCELLED"
        enc.closed_at = now

    enc.updated_at = now
    db.commit()

    if payload.admission_disposition in ("NOT_ADMITTED", "CANCELLED") and payload.release_allocated_bed:
        active_allocs = (
            db.query(ResourceAllocation)
            .filter(
                ResourceAllocation.hospital_id == hospital.id,
                ResourceAllocation.patient_encounter_id == enc.id,
                ResourceAllocation.allocation_status.in_(["HELD", "RESERVED", "OCCUPIED"]),
            )
            .all()
        )
        for alloc in active_allocs:
            resource_allocation_service.release_allocation(
                db,
                hospital=hospital,
                allocation_id=alloc.id,
                actor_user=actor_user,
                payload=AllocationReleaseIn(
                    release_reason=f"{payload.admission_disposition}: {payload.disposition_reason[:100]}",
                    mark_cleaning=(payload.turnaround_state == "CLEANING"),
                ),
            )
        if enc.emergency_case_id:
            from ..models import ReferralRequest, ResourceReservation

            refs = (
                db.query(ReferralRequest)
                .filter(
                    ReferralRequest.emergency_case_id == enc.emergency_case_id,
                    ReferralRequest.hospital_id == hospital.id,
                )
                .all()
            )
            for rf in refs:
                resvs = (
                    db.query(ResourceReservation)
                    .filter(
                        ResourceReservation.referral_request_id == rf.id,
                        ResourceReservation.reservation_status.in_(["HELD", "CONFIRMED"]),
                    )
                    .all()
                )
                for rv in resvs:
                    resource_service.release_reservation(
                        db,
                        rv.id,
                        reason=f"{payload.admission_disposition}: {payload.disposition_reason[:100]}",
                        commit=True,
                    )

    db.refresh(enc)
    _emit_ws("ADMISSION_DISPOSITION_UPDATED", hospital.id, enc.patient_id, {
        "encounter_id": enc.id,
        "admission_disposition": enc.admission_disposition,
        "encounter_status": enc.encounter_status,
    })
    return enc


def list_encounters(
    db: Session,
    *,
    hospital_id: int,
    status_filter: str | None = None,
    encounter_type: str | None = None,
    department_id: int | None = None,
    search: str | None = None,
) -> list[PatientEncounter]:
    q = db.query(PatientEncounter).filter(PatientEncounter.hospital_id == hospital_id)
    if status_filter:
        q = q.filter(PatientEncounter.encounter_status == status_filter.strip().upper())
    if encounter_type:
        q = q.filter(PatientEncounter.encounter_type == encounter_type.strip().upper())
    if department_id is not None:
        q = q.filter(PatientEncounter.current_department_id == department_id)
    rows = q.order_by(PatientEncounter.created_at.desc()).all()

    if search and search.strip():
        needle = search.strip().lower()
        filtered = []
        for e in rows:
            name_val = (e.patient.display_name if e.patient else e.temporary_display_name) or ""
            if (
                needle in e.encounter_reference.lower()
                or needle in name_val.lower()
                or (e.temporary_phone and needle in e.temporary_phone.lower())
            ):
                filtered.append(e)
        return filtered
    return rows


def get_encounter_for_hospital(db: Session, *, hospital_id: int, encounter_id: int) -> PatientEncounter:
    enc = db.get(PatientEncounter, encounter_id)
    if not enc or enc.hospital_id != hospital_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Patient encounter not found at your hospital.")
    return enc
