"""Physical Bed & Resource Allocation, Occupancy, Reassignment, and Release Turnaround Service."""
from __future__ import annotations

import logging
from datetime import datetime, timezone

from fastapi import HTTPException, status
from ..sqlalchemy_compat import IntegrityError
from ..db import FirestoreSession as Session

from ..models import (
    EmergencyCase,
    Hospital,
    HospitalResource,
    PatientEncounter,
    PhysicalResourceUnit,
    ReferralRequest,
    ResourceAllocation,
    ResourceReservation,
    ResourceStatusHistory,
    User,
)
from ..schemas import AllocationCreateIn, AllocationReleaseIn
from . import encounter_service, resource_service

logger = logging.getLogger("lifeline.allocation")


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


def _reconcile_unit_resource(db: Session, unit: PhysicalResourceUnit) -> HospitalResource | None:
    agg = db.get(HospitalResource, unit.hospital_resource_id) if unit.hospital_resource_id else None
    if not agg:
        agg = (
            db.query(HospitalResource)
            .filter(
                HospitalResource.hospital_id == unit.hospital_id,
                HospitalResource.resource_type == unit.resource_type,
            )
            .first()
        )
        if agg:
            unit.hospital_resource_id = agg.id
    if agg:
        resource_service.reconcile_unit_tracked_resource(db, agg, commit=False)
    return agg


def allocate_physical_unit(
    db: Session,
    *,
    hospital: Hospital,
    actor_user: User,
    payload: AllocationCreateIn,
) -> ResourceAllocation:
    """Assign an eligible physical bed/resource unit to a reservation or encounter cleanly."""
    q = db.query(PhysicalResourceUnit).filter(PhysicalResourceUnit.id == payload.physical_resource_unit_id)
    if db.bind and db.bind.dialect.name == "postgresql":
        q = q.with_for_update()
    unit = q.first()
    if not unit or unit.hospital_id != hospital.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Physical resource unit not found at your hospital.")

    eligible, reason = resource_service.is_unit_eligible_for_allocation(db, unit)
    if not eligible:
        raise HTTPException(status.HTTP_409_CONFLICT, f"Physical unit cannot be allocated: {reason}")

    existing_active_unit_alloc = (
        db.query(ResourceAllocation)
        .filter(
            ResourceAllocation.physical_resource_unit_id == unit.id,
            ResourceAllocation.allocation_status.in_(["HELD", "RESERVED", "OCCUPIED"]),
        )
        .first()
    )
    if existing_active_unit_alloc:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"Physical unit {unit.unit_code} already holds an active allocation.",
        )

    enc: PatientEncounter | None = None
    if payload.patient_encounter_id is not None:
        enc = db.get(PatientEncounter, payload.patient_encounter_id)
        if not enc or enc.hospital_id != hospital.id:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Patient encounter not found at your hospital.")
        if enc.encounter_status in ("CLOSED", "CANCELLED"):
            raise HTTPException(status.HTTP_409_CONFLICT, f"Encounter is in terminal state '{enc.encounter_status}'.")

    case: EmergencyCase | None = None
    if payload.emergency_case_id is not None:
        case = db.get(EmergencyCase, payload.emergency_case_id)
        if not case or case.hospital_id != hospital.id:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Emergency case not found or not accepted by your hospital.")
        if enc is None:
            enc = (
                db.query(PatientEncounter)
                .filter(
                    PatientEncounter.hospital_id == hospital.id,
                    PatientEncounter.emergency_case_id == case.id,
                    PatientEncounter.encounter_status != "CANCELLED",
                )
                .first()
            )
    elif enc and enc.emergency_case_id:
        case = db.get(EmergencyCase, enc.emergency_case_id)

    resv: ResourceReservation | None = None
    if payload.resource_reservation_id is not None:
        resv = db.get(ResourceReservation, payload.resource_reservation_id)
        if not resv or not resv.referral_request or resv.referral_request.hospital_id != hospital.id:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Resource reservation not found at your hospital.")
        if resv.reservation_status in ("RELEASED", "EXPIRED"):
            raise HTTPException(status.HTTP_409_CONFLICT, f"Reservation is already {resv.reservation_status}.")
        if resv.hospital_resource and resv.hospital_resource.resource_type != unit.resource_type:
            raise HTTPException(
                status.HTTP_400_BAD_REQUEST,
                f"Reservation resource type '{resv.hospital_resource.resource_type}' does not match unit '{unit.resource_type}'.",
            )
        dup_binding = (
            db.query(ResourceAllocation)
            .filter(
                ResourceAllocation.resource_reservation_id == resv.id,
                ResourceAllocation.allocation_status.in_(["HELD", "RESERVED", "OCCUPIED"]),
            )
            .first()
        )
        if dup_binding:
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                "Reservation already has an active physical unit allocation. Use reassign if moving beds.",
            )
        if case is None:
            case = resv.referral_request.emergency_case
    elif enc is None:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "Provide patient_encounter_id or resource_reservation_id to allocate a physical bed.",
        )

    # For unreserved walk-in/direct allocations, enforce capacity >= 1 through authoritative resource_service
    agg = db.get(HospitalResource, unit.hospital_resource_id) if unit.hospital_resource_id else None
    if resv is None and agg is not None:
        active_holds = resource_service.get_active_reserved_holds(db, agg.id)
        usable = resource_service.calculate_usable_capacity(agg, active_holds)
        if usable < 1:
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                f"Insufficient usable capacity for {unit.resource_type} ({usable} available).",
            )

    now = utc_now()
    alloc_status = "OCCUPIED" if payload.occupy_immediately else "RESERVED"
    if alloc_status == "OCCUPIED" and enc is None:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            "An operational patient encounter must be registered before marking immediate occupancy.",
        )
    if alloc_status == "OCCUPIED" and resv is not None and resv.reservation_status in ("HELD", "CONFIRMED"):
        resource_service.consume_reservation(db, resv.id, user_id=actor_user.id, commit=False)

    # Release any earlier active allocation if this encounter is being placed elsewhere explicitly
    if enc is not None and alloc_status == "OCCUPIED":
        prev_alloc = (
            db.query(ResourceAllocation)
            .filter(
                ResourceAllocation.patient_encounter_id == enc.id,
                ResourceAllocation.allocation_status.in_(["HELD", "RESERVED"]),
            )
            .first()
        )
        if prev_alloc:
            prev_alloc.allocation_status = "RELEASED"
            prev_alloc.released_at = now
            prev_alloc.released_by_user_id = actor_user.id
            prev_alloc.release_reason = "Replaced by new allocation"
            if prev_alloc.physical_unit:
                prev_alloc.physical_unit.allocation_state = "UNALLOCATED"
                _reconcile_unit_resource(db, prev_alloc.physical_unit)

    alloc = ResourceAllocation(
        hospital_id=hospital.id,
        physical_resource_unit_id=unit.id,
        patient_encounter_id=enc.id if enc else None,
        emergency_case_id=case.id if case else None,
        resource_reservation_id=resv.id if resv else None,
        allocation_status=alloc_status,
        assigned_by_user_id=actor_user.id,
        assigned_at=now,
        occupied_at=now if alloc_status == "OCCUPIED" else None,
        notes=payload.notes,
        created_at=now,
        updated_at=now,
    )
    unit.allocation_state = alloc_status
    unit.updated_at = now

    if enc is not None and alloc_status == "OCCUPIED":
        enc.current_department_id = unit.department_id
        enc.current_ward_id = unit.ward_id
        enc.current_room_id = unit.room_id
        enc.current_bed_id = unit.id
        if enc.encounter_status in ("ARRIVED", "REGISTERED"):
            enc.encounter_status = "ADMITTED" if unit.resource_type in ("ICU_BED", "ER_BED") else "ACTIVE"
        enc.updated_at = now

    try:
        db.add(alloc)
        db.flush()
        reconciled_agg = _reconcile_unit_resource(db, unit)
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"Concurrent allocation conflict on physical unit '{unit.unit_code}' or reservation.",
        )

    db.refresh(alloc)
    _emit_ws(
        "BED_OCCUPIED" if alloc_status == "OCCUPIED" else "BED_ASSIGNED",
        hospital.id,
        enc.patient_id if enc else (case.patient_id if case else None),
        {"allocation_id": alloc.id, "unit_id": unit.id, "encounter_id": enc.id if enc else None},
    )
    if reconciled_agg:
        db.refresh(reconciled_agg)
        resource_service.broadcast_resource_update(
            reconciled_agg,
            reconciled_agg.available,
            resource_service.calculate_freshness(reconciled_agg),
        )
    return alloc


def occupy_allocation(
    db: Session,
    *,
    hospital: Hospital,
    allocation_id: int,
    actor_user: User,
    patient_encounter_id: int | None = None,
) -> ResourceAllocation:
    """Confirm physical patient placement into a previously HELD/RESERVED bed unit."""
    alloc = db.get(ResourceAllocation, allocation_id)
    if not alloc or alloc.hospital_id != hospital.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Allocation not found at your hospital.")
    if alloc.allocation_status == "OCCUPIED":
        return alloc
    if alloc.allocation_status not in ("HELD", "RESERVED"):
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"Cannot mark occupancy for allocation in status '{alloc.allocation_status}'.",
        )

    enc = db.get(PatientEncounter, patient_encounter_id) if patient_encounter_id else alloc.encounter
    if not enc and alloc.emergency_case_id:
        case = db.get(EmergencyCase, alloc.emergency_case_id)
        if case and case.hospital_id == hospital.id:
            enc, _ = encounter_service.create_or_link_referral_encounter(
                db, case=case, hospital_id=hospital.id, actor_user=actor_user, register_immediately=True, commit=False
            )
    if not enc or enc.hospital_id != hospital.id:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            "An active patient encounter at your hospital is required to confirm bed occupancy.",
        )

    now = utc_now()
    unit = alloc.physical_unit
    if not unit or unit.archived_at is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, "Target physical unit is unavailable or archived.")

    # Consume reservation in the SAME transaction if still active HELD/CONFIRMED
    if alloc.resource_reservation_id:
        resv = db.get(ResourceReservation, alloc.resource_reservation_id)
        if resv and resv.reservation_status in ("HELD", "CONFIRMED"):
            resource_service.consume_reservation(db, resv.id, user_id=actor_user.id, commit=False)

    alloc.patient_encounter_id = enc.id
    alloc.allocation_status = "OCCUPIED"
    alloc.occupied_at = now
    alloc.updated_at = now

    unit.allocation_state = "OCCUPIED"
    unit.updated_at = now

    enc.current_department_id = unit.department_id
    enc.current_ward_id = unit.ward_id
    enc.current_room_id = unit.room_id
    enc.current_bed_id = unit.id
    if enc.encounter_status in ("EXPECTED", "ARRIVED", "REGISTERED"):
        enc.encounter_status = "ACTIVE" if unit.resource_type == "ER_BED" else "ADMITTED"
    enc.updated_at = now

    reconciled_agg = _reconcile_unit_resource(db, unit)
    db.commit()
    db.refresh(alloc)

    _emit_ws(
        "BED_OCCUPIED",
        hospital.id,
        enc.patient_id,
        {"allocation_id": alloc.id, "unit_id": unit.id, "encounter_id": enc.id},
    )
    _emit_ws(
        "PATIENT_LOCATION_UPDATED",
        hospital.id,
        enc.patient_id,
        {"encounter_id": enc.id, "bed_id": unit.id, "bed_code": unit.unit_code},
    )
    if reconciled_agg:
        db.refresh(reconciled_agg)
        resource_service.broadcast_resource_update(
            reconciled_agg,
            reconciled_agg.available,
            resource_service.calculate_freshness(reconciled_agg),
        )
    return alloc


def reassign_allocation(
    db: Session,
    *,
    hospital: Hospital,
    allocation_id: int,
    new_unit_id: int,
    actor_user: User,
    reason: str,
) -> ResourceAllocation:
    """Safely swap a RESERVED/HELD/OCCUPIED allocation to another eligible physical unit atomically."""
    alloc = db.get(ResourceAllocation, allocation_id)
    if not alloc or alloc.hospital_id != hospital.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Allocation not found at your hospital.")
    if alloc.allocation_status not in ("HELD", "RESERVED", "OCCUPIED"):
        raise HTTPException(status.HTTP_409_CONFLICT, f"Cannot reassign allocation in '{alloc.allocation_status}' status.")

    new_unit = db.get(PhysicalResourceUnit, new_unit_id)
    if not new_unit or new_unit.hospital_id != hospital.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Target physical unit not found at your hospital.")
    if new_unit.id == alloc.physical_resource_unit_id:
        return alloc

    eligible, err_reason = resource_service.is_unit_eligible_for_allocation(db, new_unit)
    if not eligible:
        raise HTTPException(status.HTTP_409_CONFLICT, f"Target physical unit cannot be assigned: {err_reason}")

    now = utc_now()
    old_unit = alloc.physical_unit
    was_occupied = alloc.allocation_status == "OCCUPIED"
    linked_resv_id = alloc.resource_reservation_id
    linked_enc_id = alloc.patient_encounter_id
    linked_case_id = alloc.emergency_case_id

    alloc.allocation_status = "RELEASED"
    alloc.released_at = now
    alloc.released_by_user_id = actor_user.id
    alloc.release_reason = f"Reassigned to {new_unit.unit_code}: {reason}"
    alloc.updated_at = now

    if old_unit:
        old_unit.allocation_state = "UNALLOCATED"
        if was_occupied:
            old_unit.operational_status = "CLEANING"
        old_unit.updated_at = now

    new_status = "OCCUPIED" if was_occupied else "RESERVED"
    new_alloc = ResourceAllocation(
        hospital_id=hospital.id,
        physical_resource_unit_id=new_unit.id,
        patient_encounter_id=linked_enc_id,
        emergency_case_id=linked_case_id,
        resource_reservation_id=linked_resv_id,
        allocation_status=new_status,
        assigned_by_user_id=actor_user.id,
        assigned_at=now,
        occupied_at=now if was_occupied else None,
        notes=reason,
        created_at=now,
        updated_at=now,
    )
    new_unit.allocation_state = new_status
    new_unit.updated_at = now

    if was_occupied and linked_enc_id:
        enc = db.get(PatientEncounter, linked_enc_id)
        if enc:
            enc.current_department_id = new_unit.department_id
            enc.current_ward_id = new_unit.ward_id
            enc.current_room_id = new_unit.room_id
            enc.current_bed_id = new_unit.id
            enc.updated_at = now

    try:
        db.add(new_alloc)
        db.flush()
        if old_unit:
            _reconcile_unit_resource(db, old_unit)
        agg_new = _reconcile_unit_resource(db, new_unit)
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, "Target physical unit already has an active allocation.")

    db.refresh(new_alloc)
    if agg_new:
        db.refresh(agg_new)
        resource_service.broadcast_resource_update(
            agg_new, agg_new.available, resource_service.calculate_freshness(agg_new)
        )
    return new_alloc


def release_allocation(
    db: Session,
    *,
    hospital: Hospital,
    allocation_id: int,
    actor_user: User,
    payload: AllocationReleaseIn,
) -> ResourceAllocation:
    """Release physical bed/equipment occupancy and enforce safe turnaround (CLEANING / MAINTENANCE)."""
    alloc = db.get(ResourceAllocation, allocation_id)
    if not alloc or alloc.hospital_id != hospital.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Allocation not found at your hospital.")
    if alloc.allocation_status in ("RELEASED", "CANCELLED", "EXPIRED"):
        return alloc

    now = utc_now()
    was_occupied = alloc.allocation_status == "OCCUPIED"
    unit = alloc.physical_unit
    enc = alloc.encounter

    alloc.allocation_status = "RELEASED"
    alloc.released_at = now
    alloc.released_by_user_id = actor_user.id
    alloc.release_reason = payload.release_reason.strip()
    if payload.notes:
        alloc.notes = payload.notes
    alloc.updated_at = now

    # Release an unconsumed reservation hold if this allocation was holding one prior to occupancy
    if alloc.resource_reservation_id:
        resv = db.get(ResourceReservation, alloc.resource_reservation_id)
        if resv and resv.reservation_status in ("HELD", "CONFIRMED"):
            resource_service.release_reservation(db, resv.id, reason=payload.release_reason, commit=False)

    agg: HospitalResource | None = None
    if unit:
        prev_op = unit.operational_status
        unit.allocation_state = "UNALLOCATED"
        if payload.mark_maintenance:
            unit.operational_status = "MAINTENANCE"
        elif was_occupied or payload.mark_cleaning:
            unit.operational_status = "CLEANING"
        unit.updated_at = now
        agg = _reconcile_unit_resource(db, unit)

        db.add(
            ResourceStatusHistory(
                hospital_resource_id=agg.id if agg else None,
                physical_resource_unit_id=unit.id,
                previous_status=prev_op,
                new_status=unit.operational_status,
                previous_staffing_status=unit.staffing_status,
                new_staffing_status=unit.staffing_status,
                previous_available_count=agg.available if agg else 0,
                new_available_count=agg.available if agg else 0,
                verification_source="MANUAL",
                verified_by_user_id=actor_user.id,
                verified_at=now,
                remarks=payload.notes,
                reason=f"Bed released ({payload.release_reason})",
                created_at=now,
            )
        )

    if enc and enc.current_bed_id == (unit.id if unit else None):
        enc.current_bed_id = None
        enc.updated_at = now

    db.commit()
    db.refresh(alloc)

    _emit_ws(
        "BED_RELEASED",
        hospital.id,
        enc.patient_id if enc else None,
        {
            "allocation_id": alloc.id,
            "unit_id": unit.id if unit else None,
            "operational_status": unit.operational_status if unit else None,
        },
    )
    if agg:
        db.refresh(agg)
        resource_service.broadcast_resource_update(agg, agg.available, resource_service.calculate_freshness(agg))
    return alloc
