"""Auditable Internal Patient Movement & Escalation Location Transfer Service."""
from __future__ import annotations

import logging
from datetime import datetime, timezone

from fastapi import HTTPException, status
from ..sqlalchemy_compat import IntegrityError
from ..db import FirestoreSession as Session

from ..models import (
    ClinicalTransferAuthorization,
    Doctor,
    Hospital,
    HospitalDepartment,
    HospitalResource,
    HospitalRoom,
    HospitalWard,
    PatientEncounter,
    PatientMovementHistory,
    PhysicalResourceUnit,
    ResourceAllocation,
    ResourceStatusHistory,
    User,
)
from ..schemas import EncounterTransferIn
from . import access_service, institution_access_service, resource_service

logger = logging.getLogger("lifeline.movement")


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _emit_ws(event_name: str, hospital_id: int, patient_id: int | None, data: dict) -> None:
    try:
        from ..events import hub
        from . import runner

        if runner._loop is not None:
            runner.spawn(hub.emit(event_name, {"hospital_id": hospital_id, "patient_id": patient_id}, **data))
    except Exception as exc:  # pragma: no cover
        logger.warning("Failed to broadcast WS event %s: %s", event_name, exc)


def _requires_clinical_authorization(
    db: Session,
    encounter: PatientEncounter,
    to_ward: HospitalWard | None,
    to_bed: PhysicalResourceUnit | None,
) -> bool:
    """Movements escalating into ICU or high-acuity procedure/critical units require clinician authorization."""
    from_ward = db.get(HospitalWard, encounter.current_ward_id) if encounter.current_ward_id else None
    from_bed = db.get(PhysicalResourceUnit, encounter.current_bed_id) if encounter.current_bed_id else None

    if to_ward and to_ward.ward_type in ("ICU", "SPECIALTY"):
        if not from_ward or from_ward.ward_type != to_ward.ward_type:
            return True
    if to_bed and to_bed.resource_type in ("ICU_BED", "OT", "CATH_LAB", "VENTILATOR"):
        if not from_bed or from_bed.resource_type != to_bed.resource_type:
            return True
    return False


def transfer_patient(
    db: Session,
    *,
    hospital: Hospital,
    encounter_id: int,
    actor_user: User,
    payload: EncounterTransferIn,
) -> tuple[PatientEncounter, PatientMovementHistory]:
    """Execute an atomic, audited internal movement across departments, wards, rooms, or beds.

    If target bed validation or reservation fails, the original bed occupancy and location
    remain preserved intact. Escalation movements into ICU or high-acuity units require
    verified clinician authorization.
    """
    enc = db.get(PatientEncounter, encounter_id)
    if not enc or enc.hospital_id != hospital.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Patient encounter not found at your hospital.")
    if enc.encounter_status in ("CLOSED", "CANCELLED"):
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"Cannot transfer encounter in terminal status '{enc.encounter_status}'.",
        )

    to_bed: PhysicalResourceUnit | None = None
    to_room: HospitalRoom | None = None
    to_ward: HospitalWard | None = None
    to_dept: HospitalDepartment | None = None

    if payload.to_bed_id is not None:
        q = db.query(PhysicalResourceUnit).filter(PhysicalResourceUnit.id == payload.to_bed_id)
        if db.bind and db.bind.dialect.name == "postgresql":
            q = q.with_for_update()
        to_bed = q.first()
        if not to_bed or to_bed.hospital_id != hospital.id:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Target bed/resource unit not found at your hospital.")
        ok, err_reason = resource_service.is_unit_eligible_for_allocation(db, to_bed)
        if not ok:
            raise HTTPException(status.HTTP_409_CONFLICT, f"Target bed unavailable: {err_reason}")

    target_room_id = payload.to_room_id if payload.to_room_id is not None else (to_bed.room_id if to_bed else None)
    if target_room_id is not None:
        to_room = db.get(HospitalRoom, target_room_id)
        if not to_room or to_room.hospital_id != hospital.id or to_room.archived_at is not None:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "Target room is invalid or belongs to another hospital.")

    target_ward_id = (
        payload.to_ward_id
        if payload.to_ward_id is not None
        else (to_bed.ward_id if to_bed else (to_room.ward_id if to_room else None))
    )
    if target_ward_id is not None:
        to_ward = db.get(HospitalWard, target_ward_id)
        if not to_ward or to_ward.hospital_id != hospital.id or to_ward.archived_at is not None:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "Target ward is invalid or belongs to another hospital.")

    target_dept_id = (
        payload.to_department_id
        if payload.to_department_id is not None
        else (to_bed.department_id if to_bed else (to_ward.department_id if to_ward else enc.current_department_id))
    )
    if target_dept_id is not None:
        to_dept = db.get(HospitalDepartment, target_dept_id)
        if not to_dept or to_dept.hospital_id != hospital.id:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "Target department does not belong to your hospital.")

    if to_bed:
        if to_room and to_bed.room_id and to_bed.room_id != to_room.id:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "Target bed does not belong to specified room.")
        if to_ward and to_bed.ward_id and to_bed.ward_id != to_ward.id:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "Target bed does not belong to specified ward.")
        if to_dept and to_bed.department_id != to_dept.id:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "Target bed does not belong to specified department.")

    # Enforce explicit authenticated clinician authorization on care-level escalation (e.g. ED -> ICU)
    now = utc_now()
    auth_doctor_user_id: int | None = None
    consumed_auth_obj: ClinicalTransferAuthorization | None = None

    if payload.clinical_transfer_authorization_id is not None:
        auth_obj = db.get(ClinicalTransferAuthorization, payload.clinical_transfer_authorization_id)
        if not auth_obj or auth_obj.hospital_id != hospital.id:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Transfer authorization does not belong to your hospital.")
        if auth_obj.patient_encounter_id != enc.id:
            raise HTTPException(
                status.HTTP_403_FORBIDDEN,
                "Transfer authorization is bound to a different patient encounter.",
            )
        if auth_obj.authorization_status != "APPROVED":
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                f"Transfer authorization cannot be used (status: {auth_obj.authorization_status}).",
            )
        exp = (
            auth_obj.expires_at
            if (auth_obj.expires_at and auth_obj.expires_at.tzinfo)
            else (auth_obj.expires_at.replace(tzinfo=timezone.utc) if auth_obj.expires_at else None)
        )
        if exp and exp <= now:
            auth_obj.authorization_status = "EXPIRED"
            db.commit()
            raise HTTPException(status.HTTP_409_CONFLICT, "Transfer authorization has expired.")

        auth_doc = db.get(Doctor, auth_obj.authorized_by_doctor_id)
        if not auth_doc or not auth_doc.user or auth_doc.hospital_id != hospital.id:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Authorizing clinician invalid.")
        institution_access_service.require_doctor_clinical_authority(db, auth_doc.user)
        if auth_obj.target_department_id is not None and target_dept_id != auth_obj.target_department_id:
            raise HTTPException(
                status.HTTP_403_FORBIDDEN,
                "Transfer authorization destination department does not match target transfer destination.",
            )
        if auth_obj.target_ward_id is not None and target_ward_id != auth_obj.target_ward_id:
            raise HTTPException(
                status.HTTP_403_FORBIDDEN,
                "Transfer authorization destination ward does not match target transfer destination.",
            )
        if auth_obj.target_resource_type is not None and to_bed and to_bed.resource_type != auth_obj.target_resource_type:
            raise HTTPException(
                status.HTTP_403_FORBIDDEN,
                f"Transfer authorization requires resource type '{auth_obj.target_resource_type}', not '{to_bed.resource_type}'.",
            )
        auth_doctor_user_id = auth_doc.user_id
        consumed_auth_obj = auth_obj
    elif actor_user.role == "doctor":
        doc_row = institution_access_service.require_doctor_clinical_authority(db, actor_user)
        if doc_row.hospital_id != hospital.id or not access_service.can_doctor_access_encounter(db, actor_user, enc):
            raise HTTPException(
                status.HTTP_403_FORBIDDEN,
                "Unrelated physician cannot authorize clinical transfers for this encounter.",
            )
        auth_doctor_user_id = actor_user.id

    if _requires_clinical_authorization(db, enc, to_ward, to_bed) and auth_doctor_user_id is None:
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            "Escalating level-of-care transfer (e.g. ICU/OT/Cath Lab) requires an approved ClinicalTransferAuthorization signed by an authorized clinician.",
        )

    from_dept_id = enc.current_department_id
    from_ward_id = enc.current_ward_id
    from_room_id = enc.current_room_id
    from_bed_id = enc.current_bed_id

    reconciled_resources: list[HospitalResource] = []

    if to_bed is not None:
        # Verify destination capacity via authoritative resource_service
        agg_to = db.get(HospitalResource, to_bed.hospital_resource_id) if to_bed.hospital_resource_id else None
        if agg_to is not None:
            holds = resource_service.get_active_reserved_holds(db, agg_to.id)
            usable = resource_service.calculate_usable_capacity(agg_to, holds)
            if usable < 1:
                raise HTTPException(
                    status.HTTP_409_CONFLICT,
                    f"Target resource {to_bed.resource_type} has insufficient usable capacity ({usable}).",
                )

        # End any active bed allocation for this encounter cleanly
        prev_allocs = (
            db.query(ResourceAllocation)
            .filter(
                ResourceAllocation.patient_encounter_id == enc.id,
                ResourceAllocation.allocation_status.in_(["HELD", "RESERVED", "OCCUPIED"]),
            )
            .all()
        )
        for pa in prev_allocs:
            was_occ = pa.allocation_status == "OCCUPIED"
            pa.allocation_status = "RELEASED"
            pa.released_at = now
            pa.released_by_user_id = actor_user.id
            pa.release_reason = f"Transferred to {to_bed.unit_code}: {payload.movement_reason}"
            pa.updated_at = now
            old_u = pa.physical_unit
            if old_u:
                prev_op = old_u.operational_status
                old_u.allocation_state = "UNALLOCATED"
                if was_occ:
                    old_u.operational_status = "CLEANING"
                old_u.updated_at = now
                agg_old = db.get(HospitalResource, old_u.hospital_resource_id) if old_u.hospital_resource_id else None
                if agg_old:
                    resource_service.reconcile_unit_tracked_resource(db, agg_old, commit=False)
                    reconciled_resources.append(agg_old)
                db.add(
                    ResourceStatusHistory(
                        hospital_resource_id=agg_old.id if agg_old else None,
                        physical_resource_unit_id=old_u.id,
                        previous_status=prev_op,
                        new_status=old_u.operational_status,
                        previous_staffing_status=old_u.staffing_status,
                        new_staffing_status=old_u.staffing_status,
                        previous_available_count=agg_old.available if agg_old else 0,
                        new_available_count=agg_old.available if agg_old else 0,
                        verification_source="MANUAL",
                        verified_by_user_id=actor_user.id,
                        verified_at=now,
                        reason=f"Patient transferred to {to_bed.unit_code}",
                        created_at=now,
                    )
                )

        new_alloc = ResourceAllocation(
            hospital_id=hospital.id,
            physical_resource_unit_id=to_bed.id,
            patient_encounter_id=enc.id,
            emergency_case_id=enc.emergency_case_id,
            allocation_status="OCCUPIED",
            assigned_by_user_id=actor_user.id,
            assigned_at=now,
            occupied_at=now,
            notes=payload.movement_reason,
            created_at=now,
            updated_at=now,
        )
        to_bed.allocation_state = "OCCUPIED"
        to_bed.updated_at = now
        db.add(new_alloc)
        if agg_to:
            resource_service.reconcile_unit_tracked_resource(db, agg_to, commit=False)
            if agg_to not in reconciled_resources:
                reconciled_resources.append(agg_to)

    enc.current_department_id = target_dept_id
    enc.current_ward_id = target_ward_id
    enc.current_room_id = target_room_id
    if to_bed is not None:
        enc.current_bed_id = to_bed.id
    elif payload.to_bed_id is None and enc.current_bed_id is not None and (to_ward or to_dept):
        # Location updated without target bed only if no active bed remains unchanged
        pass
    if enc.encounter_status in ("ARRIVED", "REGISTERED", "ACTIVE"):
        enc.encounter_status = "ADMITTED" if (to_ward and to_ward.ward_type == "ICU") else enc.encounter_status
    enc.updated_at = now

    movement = PatientMovementHistory(
        hospital_id=hospital.id,
        patient_encounter_id=enc.id,
        from_department_id=from_dept_id,
        to_department_id=enc.current_department_id,
        from_ward_id=from_ward_id,
        to_ward_id=enc.current_ward_id,
        from_room_id=from_room_id,
        to_room_id=enc.current_room_id,
        from_bed_id=from_bed_id,
        to_bed_id=enc.current_bed_id,
        movement_reason=payload.movement_reason.strip(),
        clinical_authorization_ref=(
            payload.clinical_authorization_ref
            or (f"AUTH-{consumed_auth_obj.id}" if consumed_auth_obj else None)
        ),
        clinical_transfer_authorization_id=consumed_auth_obj.id if consumed_auth_obj else None,
        authorized_by_doctor_user_id=auth_doctor_user_id,
        recorded_by_user_id=actor_user.id,
        moved_at=now,
    )
    db.add(movement)
    db.flush()
    if consumed_auth_obj is not None:
        consumed_auth_obj.authorization_status = "CONSUMED"
        consumed_auth_obj.consumed_at = now
        consumed_auth_obj.consumed_movement_id = movement.id
        consumed_auth_obj.updated_at = now

    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "Target bed allocation conflict occurred during transfer. Original assignment preserved.",
        )

    db.refresh(enc)
    db.refresh(movement)

    _emit_ws(
        "PATIENT_TRANSFERRED",
        hospital.id,
        enc.patient_id,
        {
            "encounter_id": enc.id,
            "movement_id": movement.id,
            "to_bed_id": enc.current_bed_id,
        },
    )
    _emit_ws(
        "PATIENT_LOCATION_UPDATED",
        hospital.id,
        enc.patient_id,
        {"encounter_id": enc.id, "bed_id": enc.current_bed_id},
    )
    for res in reconciled_resources:
        db.refresh(res)
        resource_service.broadcast_resource_update(res, res.available, resource_service.calculate_freshness(res))
    return enc, movement
