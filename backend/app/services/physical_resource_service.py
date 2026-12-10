"""Hospital ward, room, physical unit inventory, readiness attestation, and bed board service."""
from __future__ import annotations

import logging
from datetime import datetime, timezone

from fastapi import HTTPException, status
from ..db import FirestoreSession as Session

from ..models import (
    Hospital,
    HospitalDepartment,
    HospitalResource,
    HospitalRoom,
    HospitalWard,
    PhysicalResourceUnit,
    ResourceAllocation,
    ResourceStatusHistory,
    User,
)
from ..schemas import (
    PhysicalUnitAttestIn,
    PhysicalUnitCreateIn,
    PhysicalUnitUpdateIn,
    RoomCreateIn,
    RoomUpdateIn,
    WardCreateIn,
    WardUpdateIn,
)
from . import resource_service

logger = logging.getLogger("lifeline.physical_resource")


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _emit_ws(event_name: str, hospital_id: int, data: dict) -> None:
    try:
        from ..events import hub
        from . import runner

        if runner._loop is not None:
            runner.spawn(hub.emit(event_name, {"hospital_id": hospital_id, "patient_id": None}, **data))
    except Exception as exc:  # pragma: no cover
        logger.warning("Failed to broadcast WS event %s: %s", event_name, exc)


def _reconcile_hospital_resources(db: Session, hospital_id: int, resource_type: str | None = None) -> list[HospitalResource]:
    q = db.query(HospitalResource).filter(
        HospitalResource.hospital_id == hospital_id,
        HospitalResource.tracking_mode == "UNIT_TRACKED",
    )
    if resource_type:
        q = q.filter(HospitalResource.resource_type == resource_type)
    updated: list[HospitalResource] = []
    for res in q.all():
        resource_service.reconcile_unit_tracked_resource(db, res, commit=False)
        updated.append(res)
    return updated


def _ensure_unit_tracked_aggregate(
    db: Session,
    hospital_id: int,
    department_id: int,
    resource_type: str,
    actor_user_id: int | None = None,
) -> HospitalResource:
    res = (
        db.query(HospitalResource)
        .filter(HospitalResource.hospital_id == hospital_id, HospitalResource.resource_type == resource_type)
        .first()
    )
    if not res:
        res = HospitalResource(
            hospital_id=hospital_id,
            department_id=department_id,
            resource_type=resource_type,
            tracking_mode="UNIT_TRACKED",
            total=0,
            available=0,
            staffed_capacity=None,
            occupied_count=0,
            maintenance_count=0,
            cleaning_count=0,
            operational_status="UNKNOWN",
            status_source="MANUAL",
            verified_by_user_id=actor_user_id,
            updated_at=utc_now(),
        )
        db.add(res)
        db.flush()
    return res


# --- Wards ---


def list_wards(
    db: Session,
    *,
    hospital_id: int,
    department_id: int | None = None,
    include_archived: bool = False,
) -> list[HospitalWard]:
    q = db.query(HospitalWard).filter(HospitalWard.hospital_id == hospital_id)
    if department_id is not None:
        q = q.filter(HospitalWard.department_id == department_id)
    if not include_archived:
        q = q.filter(HospitalWard.archived_at.is_(None), HospitalWard.operational_status != "ARCHIVED")
    return q.order_by(HospitalWard.ward_name.asc()).all()


def create_ward(db: Session, *, hospital: Hospital, user: User, payload: WardCreateIn) -> HospitalWard:
    dept = db.get(HospitalDepartment, payload.department_id)
    if not dept or dept.hospital_id != hospital.id:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Department does not belong to your hospital.")
    code = payload.ward_code.strip().upper()
    dup = (
        db.query(HospitalWard)
        .filter(HospitalWard.hospital_id == hospital.id, HospitalWard.ward_code == code)
        .first()
    )
    if dup:
        raise HTTPException(status.HTTP_409_CONFLICT, f"Ward code '{code}' already exists at your hospital.")

    now = utc_now()
    ward = HospitalWard(
        hospital_id=hospital.id,
        department_id=dept.id,
        ward_name=payload.ward_name.strip(),
        ward_code=code,
        ward_type=payload.ward_type,
        floor=payload.floor.strip() if payload.floor else None,
        operational_status=payload.operational_status,
        created_by_user_id=user.id,
        created_at=now,
        updated_at=now,
    )
    db.add(ward)
    db.commit()
    db.refresh(ward)
    return ward


def update_ward(
    db: Session,
    *,
    hospital: Hospital,
    ward_id: int,
    payload: WardUpdateIn,
) -> HospitalWard:
    ward = db.get(HospitalWard, ward_id)
    if not ward or ward.hospital_id != hospital.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Ward not found at your hospital.")

    data = payload.model_dump(exclude_unset=True)
    if data.get("operational_status") == "ARCHIVED":
        ward_unit_ids = [
            u.id
            for u in db.query(PhysicalResourceUnit)
            .filter(PhysicalResourceUnit.ward_id == ward.id)
            .all()
        ]
        active_allocs = (
            db.query(ResourceAllocation)
            .filter(
                ResourceAllocation.physical_resource_unit_id.in_(ward_unit_ids),
                ResourceAllocation.allocation_status.in_(["HELD", "RESERVED", "OCCUPIED"]),
            )
            .count()
            if ward_unit_ids
            else 0
        )
        if active_allocs > 0:
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                "Cannot archive a ward while physical beds inside it have active reservations or occupancy.",
            )
        ward.archived_at = utc_now()

    for k, v in data.items():
        if v is not None:
            setattr(ward, k, v.strip() if isinstance(v, str) else v)
    ward.updated_at = utc_now()
    db.flush()

    reconciled = _reconcile_hospital_resources(db, hospital.id)
    db.commit()
    db.refresh(ward)
    for res in reconciled:
        resource_service.broadcast_resource_update(res, res.available, resource_service.calculate_freshness(res))
    return ward


# --- Rooms ---


def list_rooms(
    db: Session,
    *,
    hospital_id: int,
    ward_id: int | None = None,
    include_archived: bool = False,
) -> list[HospitalRoom]:
    q = db.query(HospitalRoom).filter(HospitalRoom.hospital_id == hospital_id)
    if ward_id is not None:
        q = q.filter(HospitalRoom.ward_id == ward_id)
    if not include_archived:
        q = q.filter(HospitalRoom.archived_at.is_(None), HospitalRoom.operational_status != "ARCHIVED")
    return q.order_by(HospitalRoom.room_number.asc()).all()


def create_room(db: Session, *, hospital: Hospital, payload: RoomCreateIn) -> HospitalRoom:
    ward = db.get(HospitalWard, payload.ward_id)
    if not ward or ward.hospital_id != hospital.id:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Ward does not belong to your hospital.")
    room_num = payload.room_number.strip().upper()
    dup = (
        db.query(HospitalRoom)
        .filter(HospitalRoom.ward_id == ward.id, HospitalRoom.room_number == room_num)
        .first()
    )
    if dup:
        raise HTTPException(status.HTTP_409_CONFLICT, f"Room '{room_num}' already exists in ward '{ward.ward_name}'.")

    now = utc_now()
    room = HospitalRoom(
        hospital_id=hospital.id,
        ward_id=ward.id,
        room_number=room_num,
        room_name=payload.room_name.strip(),
        room_type=payload.room_type,
        operational_status=payload.operational_status,
        created_at=now,
        updated_at=now,
    )
    db.add(room)
    db.commit()
    db.refresh(room)
    return room


def update_room(
    db: Session,
    *,
    hospital: Hospital,
    room_id: int,
    payload: RoomUpdateIn,
) -> HospitalRoom:
    room = db.get(HospitalRoom, room_id)
    if not room or room.hospital_id != hospital.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Room not found at your hospital.")
    data = payload.model_dump(exclude_unset=True)
    if data.get("operational_status") == "ARCHIVED":
        room_unit_ids = [
            u.id
            for u in db.query(PhysicalResourceUnit)
            .filter(PhysicalResourceUnit.room_id == room.id)
            .all()
        ]
        active_allocs = (
            db.query(ResourceAllocation)
            .filter(
                ResourceAllocation.physical_resource_unit_id.in_(room_unit_ids),
                ResourceAllocation.allocation_status.in_(["HELD", "RESERVED", "OCCUPIED"]),
            )
            .count()
            if room_unit_ids
            else 0
        )
        if active_allocs > 0:
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                "Cannot archive room while a bed inside it has an active reservation or occupancy.",
            )
        room.archived_at = utc_now()
    for k, v in data.items():
        if v is not None:
            setattr(room, k, v.strip() if isinstance(v, str) else v)
    room.updated_at = utc_now()
    db.flush()

    reconciled = _reconcile_hospital_resources(db, hospital.id)
    db.commit()
    db.refresh(room)
    for res in reconciled:
        resource_service.broadcast_resource_update(res, res.available, resource_service.calculate_freshness(res))
    return room


# --- Physical Units ---


def _validate_hierarchy(
    db: Session,
    hospital_id: int,
    department_id: int,
    ward_id: int | None,
    room_id: int | None,
) -> None:
    dept = db.get(HospitalDepartment, department_id)
    if not dept or dept.hospital_id != hospital_id:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Department does not belong to your hospital.")
    if ward_id is not None:
        ward = db.get(HospitalWard, ward_id)
        if not ward or ward.hospital_id != hospital_id:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "Ward does not belong to your hospital.")
        if ward.department_id != department_id:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "Ward belongs to a different department.")
    if room_id is not None:
        room = db.get(HospitalRoom, room_id)
        if not room or room.hospital_id != hospital_id:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "Room does not belong to your hospital.")
        if ward_id is not None and room.ward_id != ward_id:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "Room belongs to a different ward.")


def create_physical_unit(
    db: Session,
    *,
    hospital: Hospital,
    user: User,
    payload: PhysicalUnitCreateIn,
) -> PhysicalResourceUnit:
    _validate_hierarchy(db, hospital.id, payload.department_id, payload.ward_id, payload.room_id)
    resolved_ward_id = payload.ward_id
    if resolved_ward_id is None and payload.room_id is not None:
        room = db.get(HospitalRoom, payload.room_id)
        resolved_ward_id = room.ward_id if room else None

    unit_code = payload.unit_code.strip().upper()
    dup = (
        db.query(PhysicalResourceUnit)
        .filter(PhysicalResourceUnit.hospital_id == hospital.id, PhysicalResourceUnit.unit_code == unit_code)
        .first()
    )
    if dup:
        raise HTTPException(status.HTTP_409_CONFLICT, f"Physical unit code '{unit_code}' already exists at your hospital.")

    agg_resource = _ensure_unit_tracked_aggregate(db, hospital.id, payload.department_id, payload.resource_type, actor_user_id=user.id)
    now = utc_now()
    last_verified = now if payload.staffing_status in ("STAFFED", "UNSTAFFED") else None
    unit = PhysicalResourceUnit(
        hospital_id=hospital.id,
        hospital_resource_id=agg_resource.id,
        department_id=payload.department_id,
        ward_id=resolved_ward_id,
        room_id=payload.room_id,
        unit_code=unit_code,
        unit_name=payload.unit_name.strip(),
        resource_type=payload.resource_type,
        operational_status=payload.operational_status,
        staffing_status=payload.staffing_status,
        allocation_state="UNALLOCATED",
        freshness_window_minutes=payload.freshness_window_minutes,
        last_verified_at=last_verified,
        verified_by_user_id=user.id if last_verified else None,
        notes=payload.notes,
        created_at=now,
        updated_at=now,
    )
    db.add(unit)
    db.flush()

    db.add(
        ResourceStatusHistory(
            hospital_resource_id=agg_resource.id,
            physical_resource_unit_id=unit.id,
            previous_status=None,
            new_status=unit.operational_status,
            previous_staffing_status=None,
            new_staffing_status=unit.staffing_status,
            previous_available_count=agg_resource.available,
            new_available_count=agg_resource.available,
            verification_source="MANUAL",
            verified_by_user_id=user.id,
            verified_at=now,
            remarks=f"Created unit {unit.unit_code}",
            reason="Initial physical inventory registration",
            created_at=now,
        )
    )
    resource_service.reconcile_unit_tracked_resource(db, agg_resource, commit=False)
    db.commit()
    db.refresh(unit)
    db.refresh(agg_resource)

    _emit_ws("PHYSICAL_RESOURCE_CREATED", hospital.id, {"unit_id": unit.id, "resource_type": unit.resource_type})
    resource_service.broadcast_resource_update(
        agg_resource, agg_resource.available, resource_service.calculate_freshness(agg_resource)
    )
    return unit


def list_physical_units(
    db: Session,
    *,
    hospital_id: int,
    department_id: int | None = None,
    ward_id: int | None = None,
    room_id: int | None = None,
    resource_type: str | None = None,
    operational_status: str | None = None,
    staffing_status: str | None = None,
    allocation_state: str | None = None,
    include_archived: bool = False,
) -> list[PhysicalResourceUnit]:
    q = db.query(PhysicalResourceUnit).filter(PhysicalResourceUnit.hospital_id == hospital_id)
    if not include_archived:
        q = q.filter(PhysicalResourceUnit.archived_at.is_(None))
    if department_id is not None:
        q = q.filter(PhysicalResourceUnit.department_id == department_id)
    if ward_id is not None:
        q = q.filter(PhysicalResourceUnit.ward_id == ward_id)
    if room_id is not None:
        q = q.filter(PhysicalResourceUnit.room_id == room_id)
    if resource_type:
        q = q.filter(PhysicalResourceUnit.resource_type == resource_type.strip().upper())
    if operational_status:
        q = q.filter(PhysicalResourceUnit.operational_status == operational_status.strip().upper())
    if staffing_status:
        q = q.filter(PhysicalResourceUnit.staffing_status == staffing_status.strip().upper())
    if allocation_state:
        q = q.filter(PhysicalResourceUnit.allocation_state == allocation_state.strip().upper())
    return q.order_by(PhysicalResourceUnit.unit_code.asc()).all()


def update_physical_unit(
    db: Session,
    *,
    hospital: Hospital,
    unit_id: int,
    user: User,
    payload: PhysicalUnitUpdateIn,
) -> PhysicalResourceUnit:
    unit = db.get(PhysicalResourceUnit, unit_id)
    if not unit or unit.hospital_id != hospital.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Physical resource unit not found at your hospital.")

    data = payload.model_dump(exclude_unset=True)
    new_ward_id = data.get("ward_id", unit.ward_id)
    new_room_id = data.get("room_id", unit.room_id)
    _validate_hierarchy(db, hospital.id, unit.department_id, new_ward_id, new_room_id)

    prev_op = unit.operational_status
    prev_staff = unit.staffing_status

    for field in ("ward_id", "room_id", "unit_name", "operational_status", "staffing_status", "freshness_window_minutes", "notes"):
        if field in data and data[field] is not None:
            val = data[field]
            setattr(unit, field, val.strip() if isinstance(val, str) else val)

    now = utc_now()
    if "operational_status" in data or "staffing_status" in data:
        unit.last_verified_at = now
        unit.verified_by_user_id = user.id
    unit.updated_at = now
    db.flush()

    agg_res = db.get(HospitalResource, unit.hospital_resource_id) if unit.hospital_resource_id else None
    prev_avail = agg_res.available if agg_res else 0
    if agg_res:
        resource_service.reconcile_unit_tracked_resource(db, agg_res, commit=False)
    new_avail = agg_res.available if agg_res else 0

    db.add(
        ResourceStatusHistory(
            hospital_resource_id=agg_res.id if agg_res else None,
            physical_resource_unit_id=unit.id,
            previous_status=prev_op,
            new_status=unit.operational_status,
            previous_staffing_status=prev_staff,
            new_staffing_status=unit.staffing_status,
            previous_available_count=prev_avail,
            new_available_count=new_avail,
            verification_source="MANUAL",
            verified_by_user_id=user.id,
            verified_at=now,
            remarks=data.get("notes") or unit.notes,
            reason=data.get("reason") or "Physical unit updated",
            created_at=now,
        )
    )
    db.commit()
    db.refresh(unit)

    _emit_ws(
        "PHYSICAL_RESOURCE_STATUS_UPDATED",
        hospital.id,
        {"unit_id": unit.id, "operational_status": unit.operational_status, "staffing_status": unit.staffing_status},
    )
    if agg_res:
        db.refresh(agg_res)
        resource_service.broadcast_resource_update(agg_res, agg_res.available, resource_service.calculate_freshness(agg_res))
    return unit


def archive_physical_unit(
    db: Session,
    *,
    hospital: Hospital,
    unit_id: int,
    user: User,
) -> PhysicalResourceUnit:
    unit = db.get(PhysicalResourceUnit, unit_id)
    if not unit or unit.hospital_id != hospital.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Physical resource unit not found at your hospital.")
    active_alloc = (
        db.query(ResourceAllocation)
        .filter(
            ResourceAllocation.physical_resource_unit_id == unit.id,
            ResourceAllocation.allocation_status.in_(["HELD", "RESERVED", "OCCUPIED"]),
        )
        .first()
    )
    if active_alloc or unit.allocation_state in ("HELD", "RESERVED", "OCCUPIED"):
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "Cannot archive physical resource with active reservation or patient occupancy.",
        )

    now = utc_now()
    prev_op = unit.operational_status
    unit.archived_at = now
    unit.operational_status = "CLOSED"
    unit.updated_at = now
    agg_res = db.get(HospitalResource, unit.hospital_resource_id) if unit.hospital_resource_id else None
    prev_avail = agg_res.available if agg_res else 0
    if agg_res:
        resource_service.reconcile_unit_tracked_resource(db, agg_res, commit=False)
    new_avail = agg_res.available if agg_res else 0

    db.add(
        ResourceStatusHistory(
            hospital_resource_id=agg_res.id if agg_res else None,
            physical_resource_unit_id=unit.id,
            previous_status=prev_op,
            new_status="CLOSED",
            previous_staffing_status=unit.staffing_status,
            new_staffing_status=unit.staffing_status,
            previous_available_count=prev_avail,
            new_available_count=new_avail,
            verification_source="MANUAL",
            verified_by_user_id=user.id,
            verified_at=now,
            reason="Physical unit archived",
            created_at=now,
        )
    )
    db.commit()
    db.refresh(unit)
    if agg_res:
        db.refresh(agg_res)
        resource_service.broadcast_resource_update(agg_res, agg_res.available, resource_service.calculate_freshness(agg_res))
    return unit


def attest_physical_unit(
    db: Session,
    *,
    hospital: Hospital,
    unit_id: int,
    user: User,
    payload: PhysicalUnitAttestIn,
) -> PhysicalResourceUnit:
    unit = db.get(PhysicalResourceUnit, unit_id)
    if not unit or unit.hospital_id != hospital.id or unit.archived_at is not None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Physical resource unit not found at your hospital.")

    now = utc_now()
    prev_op = unit.operational_status
    prev_staff = unit.staffing_status

    unit.operational_status = payload.operational_status
    unit.staffing_status = payload.staffing_status
    if payload.freshness_window_minutes:
        unit.freshness_window_minutes = payload.freshness_window_minutes
    if payload.notes is not None:
        unit.notes = payload.notes
    unit.last_verified_at = now
    unit.verified_by_user_id = user.id
    unit.updated_at = now
    db.flush()

    agg_res = db.get(HospitalResource, unit.hospital_resource_id) if unit.hospital_resource_id else None
    prev_avail = agg_res.available if agg_res else 0
    if agg_res:
        resource_service.reconcile_unit_tracked_resource(db, agg_res, commit=False)
    new_avail = agg_res.available if agg_res else 0

    db.add(
        ResourceStatusHistory(
            hospital_resource_id=agg_res.id if agg_res else None,
            physical_resource_unit_id=unit.id,
            previous_status=prev_op,
            new_status=unit.operational_status,
            previous_staffing_status=prev_staff,
            new_staffing_status=unit.staffing_status,
            previous_available_count=prev_avail,
            new_available_count=new_avail,
            verification_source="MANUAL",
            verified_by_user_id=user.id,
            verified_at=now,
            remarks=payload.notes,
            reason=payload.reason or "Operational & staffing readiness attested",
            created_at=now,
        )
    )
    db.commit()
    db.refresh(unit)

    event_name = "RESOURCE_TURNAROUND_UPDATED" if prev_op in ("CLEANING", "MAINTENANCE") and unit.operational_status == "OPERATIONAL" else "PHYSICAL_RESOURCE_STATUS_UPDATED"
    _emit_ws(
        event_name,
        hospital.id,
        {"unit_id": unit.id, "operational_status": unit.operational_status, "staffing_status": unit.staffing_status},
    )
    if agg_res:
        db.refresh(agg_res)
        resource_service.broadcast_resource_update(agg_res, agg_res.available, resource_service.calculate_freshness(agg_res))
    return unit
