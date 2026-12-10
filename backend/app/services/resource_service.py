"""Centralized Operational Resource Availability & Reservation Service (Prompt 06).

Core Principle: A vacant resource is not automatically a usable resource.
Calculates usable capacity based on:
1. Physical capacity (total)
2. Staffed capacity (staffed_capacity)
3. Occupied units (occupied_count)
4. Maintenance units (maintenance_count)
5. Active reservation holds (HELD / CONFIRMED)
6. Operational status (FUNCTIONAL, LIMITED, MAINTENANCE, etc.)
7. Freshness window & attestation audit trail.
"""
from datetime import datetime, timedelta, timezone
import logging
from ..sqlalchemy_compat import func, or_
from ..db import FirestoreSession as Session
from fastapi import HTTPException, status

from ..events import hub
from ..models import (
    HospitalDepartment,
    HospitalResource,
    HospitalRoom,
    HospitalWard,
    PhysicalResourceUnit,
    ResourceAllocation,
    ResourceReservation,
    ResourceStatusHistory,
)
from . import runner

logger = logging.getLogger("lifeline.resource_service")


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def validate_resource_counts(
    total: int,
    staffed: int | None,
    occupied: int,
    maintenance: int,
) -> None:
    """Enforces non-negative constraints and operational feasibility rules."""
    if total < 0:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Physical capacity (total) cannot be negative.")
    if occupied < 0:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Occupied count cannot be negative.")
    if maintenance < 0:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Maintenance count cannot be negative.")
    if staffed is not None:
        if staffed < 0:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Staffed capacity cannot be negative.")
        if staffed > total:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_ENTITY,
                f"Staffed capacity ({staffed}) cannot exceed physical capacity ({total}).",
            )
        effective_limit = staffed
    else:
        effective_limit = total

    if occupied + maintenance > effective_limit:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            f"Occupied ({occupied}) + Maintenance ({maintenance}) exceeds effective capacity ({effective_limit}).",
        )


def calculate_freshness(resource: HospitalResource, now: datetime | None = None) -> str:
    """Classifies resource freshness: FRESH, STALE, UNKNOWN, or SUSPENDED."""
    if resource.operational_status in ("SUSPENDED", "CLOSED", "NON_OPERATIONAL"):
        return "SUSPENDED"
    if not resource.last_verified_at:
        return "UNKNOWN"

    current = now or utc_now()
    # Normalize timestamp if naive
    last_verified = resource.last_verified_at
    if last_verified.tzinfo is None:
        last_verified = last_verified.replace(tzinfo=timezone.utc)

    window_minutes = resource.freshness_window_minutes or 60
    age_seconds = (current - last_verified).total_seconds()
    if age_seconds <= window_minutes * 60:
        return "FRESH"
    return "STALE"


def expire_stale_reservations(db: Session, resource_id: int | None = None) -> int:
    """
    Finds and expires active HELD reservations whose expiry window has elapsed.
    Idempotent and safe to run on demand or before capacity calculation.
    """
    now = utc_now()
    q = db.query(ResourceReservation).filter(
        ResourceReservation.reservation_status == "HELD",
        ResourceReservation.expires_at.isnot(None),
        ResourceReservation.expires_at < now,
    )
    if resource_id:
        q = q.filter(ResourceReservation.hospital_resource_id == resource_id)

    stale_holds = q.all()
    count = 0
    for hold in stale_holds:
        hold.reservation_status = "EXPIRED"
        hold.updated_at = now
        count += 1

    if count > 0:
        db.flush()
    return count


def get_active_reserved_holds(db: Session, resource_id: int) -> int:
    """
    Calculates active held units consuming capacity:
    - Referral reservations in HELD / CONFIRMED state.
    - For UNIT_TRACKED resources: physical ResourceAllocations in HELD / RESERVED
      without a covering HELD / CONFIRMED referral reservation (walk-ins or arrived
      encounters awaiting physical bed placement), preventing double-counting.
    """
    expire_stale_reservations(db, resource_id)

    referral_holds = int(
        db.query(func.coalesce(func.sum(ResourceReservation.quantity), 0))
        .filter(
            ResourceReservation.hospital_resource_id == resource_id,
            ResourceReservation.reservation_status.in_(["HELD", "CONFIRMED"]),
        )
        .scalar()
        or 0
    )

    resource = db.get(HospitalResource, resource_id)
    if not resource or getattr(resource, "tracking_mode", "AGGREGATE_ONLY") != "UNIT_TRACKED":
        return referral_holds

    covered_res_ids = [
        rid
        for (rid,) in db.query(ResourceReservation.id)
        .filter(ResourceReservation.reservation_status.in_(["HELD", "CONFIRMED"]))
        .all()
    ]
    res_unit_ids = [
        u.id
        for u in db.query(PhysicalResourceUnit)
        .filter(
            PhysicalResourceUnit.hospital_resource_id == resource_id,
            PhysicalResourceUnit.archived_at.is_(None),
        )
        .all()
    ]
    if not res_unit_ids:
        return referral_holds
    alloc_q = db.query(func.count(ResourceAllocation.id)).filter(
        ResourceAllocation.physical_resource_unit_id.in_(res_unit_ids),
        ResourceAllocation.allocation_status.in_(["HELD", "RESERVED"]),
    )
    if covered_res_ids:
        alloc_q = alloc_q.filter(
            or_(
                ResourceAllocation.resource_reservation_id.is_(None),
                ~ResourceAllocation.resource_reservation_id.in_(covered_res_ids),
            )
        )
    unit_only_holds = int(alloc_q.scalar() or 0)
    return referral_holds + unit_only_holds


def calculate_usable_capacity(resource: HospitalResource, active_holds: int = 0) -> int:
    """
    Central authoritative operational availability formula:
    usable_capacity = max(0, staffed_capacity - occupied_count - maintenance_count - active_reserved_holds)
    - Zero staffed capacity returns 0.
    - Missing (None) staffed capacity is unknown capacity, NOT total physical capacity -> returns 0.
    - Non-operational, maintenance, unstaffed, closed, suspended, or unknown status returns 0.
    """
    if resource.operational_status in (
        "MAINTENANCE",
        "NON_OPERATIONAL",
        "UNSTAFFED",
        "CLOSED",
        "SUSPENDED",
        "UNKNOWN",
    ):
        return 0

    if resource.staffed_capacity is None or resource.staffed_capacity <= 0:
        return 0

    staffed = resource.staffed_capacity
    occupied = resource.occupied_count or 0
    maintenance = resource.maintenance_count or 0

    usable = staffed - occupied - maintenance - max(0, active_holds)
    return max(0, usable)


def is_resource_reservable(db: Session, resource: HospitalResource) -> tuple[bool, str]:
    """Determines whether a resource is eligible for new confirmed allocations."""
    freshness = calculate_freshness(resource)
    if freshness == "SUSPENDED" or resource.operational_status in (
        "MAINTENANCE",
        "NON_OPERATIONAL",
        "UNSTAFFED",
        "CLOSED",
        "SUSPENDED",
        "UNKNOWN",
    ):
        return False, f"Resource {resource.resource_type} is {resource.operational_status}."
    if resource.staffed_capacity is None:
        return False, f"Resource {resource.resource_type} has unknown staffed capacity and cannot be confirmed available."
    if resource.staffed_capacity <= 0:
        return False, f"Resource {resource.resource_type} has zero staffed capacity."
    if freshness == "UNKNOWN":
        return False, "Resource has no recorded attestation timestamp."
    if freshness == "STALE":
        return False, f"Resource attestation is STALE (exceeds {resource.freshness_window_minutes}m window)."
    return True, freshness


def sync_legacy_available(db: Session, resource: HospitalResource, active_holds: int | None = None) -> int:
    """
    Synchronizes the legacy 'available' column as a projection of derived usable capacity.
    Ensures backwards-compatibility for existing routing algorithms and client views.
    """
    if active_holds is None:
        active_holds = get_active_reserved_holds(db, resource.id)
    usable = calculate_usable_capacity(resource, active_holds)
    resource.available = usable
    return usable


def broadcast_resource_update(resource: HospitalResource, usable: int, freshness: str) -> None:
    """Publishes a RESOURCE_STATUS_UPDATED event over the WebSocket hub after commit."""
    try:
        info = {
            "hospital_id": resource.hospital_id,
            "patient_id": None,
        }
        data = {
            "resource_id": resource.id,
            "resource_type": resource.resource_type,
            "usable_capacity": usable,
            "operational_status": resource.operational_status,
            "freshness_status": freshness,
            "last_verified_at": resource.last_verified_at.isoformat() if resource.last_verified_at else None,
        }
        runner.spawn(hub.emit("RESOURCE_STATUS_UPDATED", info, **data))
    except Exception as exc:
        logger.warning(f"Could not broadcast resource update event: {exc}")


def attest_resource(
    db: Session,
    resource: HospitalResource,
    user_id: int,
    staffed_capacity: int | None,
    occupied_count: int,
    maintenance_count: int,
    operational_status: str,
    status_source: str = "MANUAL",
    remarks: str | None = None,
    freshness_window_minutes: int | None = None,
) -> HospitalResource:
    """
    Hospital staff attestation workflow.
    Validates counts, creates append-only audit history, recalculates availability,
    and updates the resource record transactionally.
    """
    validate_resource_counts(
        total=resource.total,
        staffed=staffed_capacity,
        occupied=occupied_count,
        maintenance=maintenance_count,
    )

    now = utc_now()
    active_holds = get_active_reserved_holds(db, resource.id)
    prev_usable = calculate_usable_capacity(resource, active_holds)
    prev_status = resource.operational_status

    # Apply proposed updates
    resource.staffed_capacity = staffed_capacity
    resource.occupied_count = occupied_count
    resource.maintenance_count = maintenance_count
    resource.operational_status = operational_status
    resource.status_source = status_source or "MANUAL"
    resource.last_verified_at = now
    resource.verified_by_user_id = user_id
    resource.updated_at = now
    if freshness_window_minutes:
        resource.freshness_window_minutes = freshness_window_minutes

    new_usable = calculate_usable_capacity(resource, active_holds)
    resource.available = new_usable

    # Append to immutable ResourceStatusHistory
    history_entry = ResourceStatusHistory(
        hospital_resource_id=resource.id,
        previous_status=prev_status,
        new_status=operational_status,
        previous_available_count=prev_usable,
        new_available_count=new_usable,
        verification_source=status_source or "MANUAL",
        verified_by_user_id=user_id,
        verified_at=now,
        remarks=remarks,
        created_at=now,
    )
    db.add(history_entry)
    db.commit()
    db.refresh(resource)

    freshness = calculate_freshness(resource, now)
    broadcast_resource_update(resource, new_usable, freshness)

    return resource


# --- Centralized Reservation Lifecycle Operations ---

def create_reservation_hold(
    db: Session,
    hospital_resource_id: int,
    quantity: int,
    idempotency_key: str,
    referral_request_id: int | None = None,
    expires_in_minutes: int = 15,
    *,
    commit: bool = True,
) -> tuple[ResourceReservation, bool]:
    """
    Atomically allocates an active hold on a hospital resource.
    Returns (reservation, is_new).
    - Enforces idempotency: repeated request with matching payload returns existing reservation;
      reused idempotency key with different payload is rejected with 409 Conflict.
    - Enforces confirmed operational status, staffed capacity, and freshness.
    - Prevents over-reservation. Set commit=False when participating in an outer atomic transaction.
    """
    if quantity <= 0:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Reservation quantity must be greater than zero.")

    # 1. Idempotency Check + Payload Consistency Guard
    existing = (
        db.query(ResourceReservation)
        .filter(ResourceReservation.idempotency_key == idempotency_key)
        .first()
    )
    if existing:
        if (
            existing.hospital_resource_id != hospital_resource_id
            or existing.quantity != quantity
            or existing.referral_request_id != referral_request_id
        ):
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                "Idempotency key already used with a different reservation payload.",
            )
        return existing, False

    # 2. Acquire resource (row-locked on PostgreSQL)
    q = db.query(HospitalResource).filter(HospitalResource.id == hospital_resource_id)
    if db.bind and db.bind.dialect.name == "postgresql":
        q = q.with_for_update()
    resource = q.first()
    if not resource:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Hospital resource not found.")

    reservable, reason_or_freshness = is_resource_reservable(db, resource)
    if not reservable:
        raise HTTPException(status.HTTP_409_CONFLICT, f"Cannot reserve: {reason_or_freshness}")
    freshness = reason_or_freshness

    # 3. Capacity calculation
    active_holds = get_active_reserved_holds(db, resource.id)
    usable = calculate_usable_capacity(resource, active_holds)

    if usable < quantity:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"Insufficient operational capacity for {resource.resource_type}. Usable: {usable}, Requested: {quantity}.",
        )

    now = utc_now()
    expires_at = now + timedelta(minutes=expires_in_minutes)

    reservation = ResourceReservation(
        referral_request_id=referral_request_id,
        hospital_resource_id=resource.id,
        quantity=quantity,
        reservation_status="HELD",
        held_at=now,
        expires_at=expires_at,
        idempotency_key=idempotency_key,
        created_at=now,
        updated_at=now,
    )
    db.add(reservation)
    db.flush()

    # Post-flush capacity verification + synchronized legacy projection
    # Note: query currently persisted active holds directly so intentionally short-lived
    # test holds are not auto-expired in the same flush before commit.
    post_holds = int(
        db.query(func.coalesce(func.sum(ResourceReservation.quantity), 0))
        .filter(
            ResourceReservation.hospital_resource_id == resource.id,
            ResourceReservation.reservation_status.in_(["HELD", "CONFIRMED"]),
        )
        .scalar()
        or 0
    )
    raw_post_usable = (
        (resource.staffed_capacity or 0)
        - (resource.occupied_count or 0)
        - (resource.maintenance_count or 0)
        - post_holds
    )
    if raw_post_usable < 0:
        db.rollback()
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"Concurrent reservation conflict for {resource.resource_type}. Capacity exhausted.",
        )
    resource.available = raw_post_usable

    if commit:
        db.commit()
        db.refresh(reservation)
        db.refresh(resource)
        broadcast_resource_update(resource, resource.available, freshness)
    return reservation, True


def confirm_reservation(
    db: Session,
    reservation_id: int,
    user_id: int | None = None,
    *,
    commit: bool = True,
) -> ResourceReservation:
    """Confirms a held reservation, continuing to hold capacity until arrival."""
    res = db.get(ResourceReservation, reservation_id)
    if not res:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Reservation not found.")
    if res.reservation_status == "CONFIRMED":
        return res
    if res.reservation_status != "HELD":
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            f"Cannot confirm reservation in status: {res.reservation_status}",
        )

    now = utc_now()
    if res.expires_at:
        exp = res.expires_at if res.expires_at.tzinfo else res.expires_at.replace(tzinfo=timezone.utc)
        if exp < now:
            res.reservation_status = "EXPIRED"
            res.updated_at = now
            if res.hospital_resource:
                sync_legacy_available(db, res.hospital_resource)
            if commit:
                db.commit()
            else:
                db.flush()
            raise HTTPException(status.HTTP_409_CONFLICT, "Reservation hold has expired.")

    res.reservation_status = "CONFIRMED"
    res.confirmed_at = now
    res.confirmed_by_user_id = user_id
    res.updated_at = now
    if commit:
        db.commit()
        db.refresh(res)
    else:
        db.flush()
    return res


def release_reservation(
    db: Session,
    reservation_id: int,
    reason: str = "CANCELLED",
    *,
    commit: bool = True,
) -> ResourceReservation:
    """Releases an active hold, immediately returning capacity to usable pool."""
    res = db.get(ResourceReservation, reservation_id)
    if not res:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Reservation not found.")
    if res.reservation_status in ("RELEASED", "EXPIRED"):
        return res
    if res.reservation_status == "CONSUMED":
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            "Cannot release a reservation that has already been consumed upon patient arrival.",
        )

    was_active = res.reservation_status in ("HELD", "CONFIRMED")
    now = utc_now()
    res.reservation_status = "RELEASED"
    res.released_at = now
    res.release_reason = reason
    res.updated_at = now
    db.flush()

    if was_active and res.hospital_resource:
        sync_legacy_available(db, res.hospital_resource)

    if commit:
        db.commit()
        db.refresh(res)
        if res.hospital_resource:
            broadcast_resource_update(
                res.hospital_resource,
                res.hospital_resource.available,
                calculate_freshness(res.hospital_resource),
            )
    return res


def consume_reservation(
    db: Session,
    reservation_id: int,
    user_id: int | None = None,
    *,
    commit: bool = True,
) -> ResourceReservation:
    """
    Transfers a reservation upon patient arrival:
    - Reservation status transitions to 'CONSUMED' (no longer counted as an active hold).
    - Resource 'occupied_count' increments by reservation quantity.
    - Net change to usable capacity is 0 (prevents double-counting).
    """
    res = db.get(ResourceReservation, reservation_id)
    if not res:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Reservation not found.")
    if res.reservation_status == "CONSUMED":
        return res
    if res.reservation_status not in ("HELD", "CONFIRMED"):
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            f"Cannot consume reservation with status: {res.reservation_status}",
        )

    now = utc_now()
    res.reservation_status = "CONSUMED"
    res.updated_at = now
    db.flush()

    # Shift from reservation hold to active occupancy (or reconcile unit-tracked capacity)
    if res.hospital_resource:
        if getattr(res.hospital_resource, "tracking_mode", "AGGREGATE_ONLY") == "UNIT_TRACKED":
            reconcile_unit_tracked_resource(db, res.hospital_resource, commit=False)
        else:
            res.hospital_resource.occupied_count = (res.hospital_resource.occupied_count or 0) + res.quantity
            res.hospital_resource.updated_at = now
            sync_legacy_available(db, res.hospital_resource)

    if commit:
        db.commit()
        db.refresh(res)
        if res.hospital_resource:
            broadcast_resource_update(
                res.hospital_resource,
                res.hospital_resource.available,
                calculate_freshness(res.hospital_resource),
            )
    return res


# ==============================================================================
# Unit-Level Physical Readiness & Aggregate-to-Physical Reconciliation (Prompt 06)
# ==============================================================================


def calculate_unit_freshness(unit: PhysicalResourceUnit, now: datetime | None = None) -> str:
    """Classifies freshness of an individual physical unit."""
    if unit.archived_at is not None or unit.operational_status in ("NON_OPERATIONAL", "CLOSED", "SUSPENDED"):
        return "SUSPENDED"
    if not unit.last_verified_at:
        return "UNKNOWN"
    current = now or utc_now()
    last_v = unit.last_verified_at
    if last_v.tzinfo is None:
        last_v = last_v.replace(tzinfo=timezone.utc)
    window_minutes = unit.freshness_window_minutes or 60
    if (current - last_v).total_seconds() <= window_minutes * 60:
        return "FRESH"
    return "STALE"


def is_unit_eligible_for_allocation(db: Session, unit: PhysicalResourceUnit) -> tuple[bool, str]:
    """Determines whether an individual physical unit is eligible for a new reservation/occupancy."""
    if unit.archived_at is not None:
        return False, f"Unit {unit.unit_code} is archived."
    if unit.allocation_state != "UNALLOCATED":
        return False, f"Unit {unit.unit_code} is already {unit.allocation_state}."
    dept = db.get(HospitalDepartment, unit.department_id)
    if not dept or dept.operational_status not in ("ACTIVE", "LIMITED"):
        return False, "Parent department is inactive or closed."
    if unit.ward_id is not None:
        ward = db.get(HospitalWard, unit.ward_id)
        if not ward or ward.archived_at is not None or ward.operational_status not in ("ACTIVE", "LIMITED"):
            return False, "Parent ward is closed, archived, or inactive."
    if unit.room_id is not None:
        room = db.get(HospitalRoom, unit.room_id)
        if not room or room.archived_at is not None or room.operational_status != "ACTIVE":
            return False, f"Parent room is unavailable ({room.operational_status if room else 'MISSING'})."
    if unit.operational_status != "OPERATIONAL":
        return False, f"Unit {unit.unit_code} operational status is {unit.operational_status}."
    if unit.staffing_status != "STAFFED":
        return False, f"Unit {unit.unit_code} staffing status is {unit.staffing_status}."
    freshness = calculate_unit_freshness(unit)
    if freshness != "FRESH":
        return False, f"Unit {unit.unit_code} readiness attestation is {freshness}."
    return True, "FRESH"


def derive_unit_display_status(db: Session, unit: PhysicalResourceUnit) -> str:
    """Derives clear user-facing bed board label without conflating underlying states."""
    if unit.archived_at is not None:
        return "Unavailable"
    if unit.allocation_state == "OCCUPIED":
        return "Occupied"
    if unit.allocation_state in ("HELD", "RESERVED"):
        return "Reserved"
    if unit.operational_status == "CLEANING":
        return "Cleaning"
    if unit.operational_status == "MAINTENANCE":
        return "Maintenance"
    if unit.operational_status in ("NON_OPERATIONAL", "CLOSED", "SUSPENDED"):
        return "Unavailable"
    if unit.ward_id:
        ward = db.get(HospitalWard, unit.ward_id)
        if not ward or ward.operational_status not in ("ACTIVE", "LIMITED"):
            return "Unavailable"
    if unit.room_id:
        room = db.get(HospitalRoom, unit.room_id)
        if not room or room.operational_status != "ACTIVE":
            return "Cleaning" if room and room.operational_status == "CLEANING" else (
                "Maintenance" if room and room.operational_status == "MAINTENANCE" else "Unavailable"
            )
    if unit.staffing_status == "UNSTAFFED":
        return "Unstaffed"
    if unit.staffing_status == "UNKNOWN" or calculate_unit_freshness(unit) == "UNKNOWN":
        return "Unknown"
    if calculate_unit_freshness(unit) == "STALE":
        return "Unavailable"
    return "Available"


def reconcile_unit_tracked_resource(
    db: Session,
    resource: HospitalResource,
    *,
    commit: bool = False,
) -> HospitalResource:
    """Authoritative reconciliation of HospitalResource aggregates from individual PhysicalResourceUnit rows."""
    if getattr(resource, "tracking_mode", "AGGREGATE_ONLY") != "UNIT_TRACKED":
        sync_legacy_available(db, resource)
        if commit:
            db.commit()
            db.refresh(resource)
        return resource

    units = (
        db.query(PhysicalResourceUnit)
        .filter(
            PhysicalResourceUnit.hospital_id == resource.hospital_id,
            PhysicalResourceUnit.resource_type == resource.resource_type,
            PhysicalResourceUnit.archived_at.is_(None),
        )
        .all()
    )
    now = utc_now()
    for u in units:
        if u.hospital_resource_id != resource.id:
            u.hospital_resource_id = resource.id

    physical_total = len(units)
    staffed_units = [u for u in units if u.staffing_status == "STAFFED"]
    occupied_count = sum(1 for u in units if u.allocation_state == "OCCUPIED")
    cleaning_count = sum(1 for u in units if u.allocation_state != "OCCUPIED" and u.operational_status == "CLEANING")

    ready_staffed_free_or_held = 0
    unready_staffed_count = 0
    latest_verified: datetime | None = None

    for u in units:
        if u.last_verified_at:
            lv = u.last_verified_at if u.last_verified_at.tzinfo else u.last_verified_at.replace(tzinfo=timezone.utc)
            if latest_verified is None or lv > latest_verified:
                latest_verified = lv

    for u in staffed_units:
        if u.allocation_state == "OCCUPIED":
            continue
        dept = db.get(HospitalDepartment, u.department_id)
        dept_ok = bool(dept and dept.operational_status in ("ACTIVE", "LIMITED"))
        ward_ok = True
        if u.ward_id is not None:
            ward = db.get(HospitalWard, u.ward_id)
            ward_ok = bool(ward and ward.archived_at is None and ward.operational_status in ("ACTIVE", "LIMITED"))
        room_ok = True
        if u.room_id is not None:
            room = db.get(HospitalRoom, u.room_id)
            room_ok = bool(room and room.archived_at is None and room.operational_status == "ACTIVE")
        fresh_ok = calculate_unit_freshness(u, now) == "FRESH"
        if u.operational_status == "OPERATIONAL" and dept_ok and ward_ok and room_ok and fresh_ok:
            ready_staffed_free_or_held += 1
        else:
            unready_staffed_count += 1

    resource.total = physical_total
    resource.occupied_count = occupied_count
    resource.cleaning_count = cleaning_count
    resource.maintenance_count = unready_staffed_count
    if physical_total == 0 or all(u.staffing_status == "UNKNOWN" for u in units):
        resource.staffed_capacity = None
        resource.operational_status = "UNKNOWN"
    else:
        resource.staffed_capacity = len(staffed_units)
        if ready_staffed_free_or_held > 0 or occupied_count > 0:
            resource.operational_status = "FUNCTIONAL"
        elif cleaning_count > 0 or unready_staffed_count > 0:
            resource.operational_status = "MAINTENANCE"
        else:
            resource.operational_status = "UNSTAFFED"

    if latest_verified is not None:
        resource.last_verified_at = latest_verified
    resource.updated_at = now

    active_holds = get_active_reserved_holds(db, resource.id)
    usable = calculate_usable_capacity(resource, active_holds)
    resource.available = usable

    if commit:
        db.commit()
        db.refresh(resource)
    else:
        db.flush()
    return resource


def set_resource_tracking_mode(
    db: Session,
    resource: HospitalResource,
    new_mode: str,
    user_id: int | None,
    *,
    commit: bool = True,
) -> HospitalResource:
    """Explicitly switches tracking mode between AGGREGATE_ONLY and UNIT_TRACKED without silent accounting corruption."""
    norm = new_mode.strip().upper()
    if norm not in ("AGGREGATE_ONLY", "UNIT_TRACKED"):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, f"Unsupported tracking_mode '{new_mode}'.")
    current_mode = getattr(resource, "tracking_mode", "AGGREGATE_ONLY")
    if current_mode == norm:
        return resource

    if norm == "AGGREGATE_ONLY":
        type_unit_ids = [
            u.id
            for u in db.query(PhysicalResourceUnit)
            .filter(
                PhysicalResourceUnit.hospital_id == resource.hospital_id,
                PhysicalResourceUnit.resource_type == resource.resource_type,
            )
            .all()
        ]
        active_unit_allocs = (
            db.query(ResourceAllocation)
            .filter(
                ResourceAllocation.physical_resource_unit_id.in_(type_unit_ids),
                ResourceAllocation.allocation_status.in_(["HELD", "RESERVED", "OCCUPIED"]),
            )
            .count()
            if type_unit_ids
            else 0
        )
        if active_unit_allocs > 0:
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                "Cannot switch to AGGREGATE_ONLY while individual physical allocations remain active.",
            )
        resource.tracking_mode = "AGGREGATE_ONLY"
        sync_legacy_available(db, resource)
    else:
        referral_holds = int(
            db.query(func.coalesce(func.sum(ResourceReservation.quantity), 0))
            .filter(
                ResourceReservation.hospital_resource_id == resource.id,
                ResourceReservation.reservation_status.in_(["HELD", "CONFIRMED"]),
            )
            .scalar()
            or 0
        )
        eligible_units = 0
        for u in (
            db.query(PhysicalResourceUnit)
            .filter(
                PhysicalResourceUnit.hospital_id == resource.hospital_id,
                PhysicalResourceUnit.resource_type == resource.resource_type,
                PhysicalResourceUnit.archived_at.is_(None),
            )
            .all()
        ):
            ok, _ = is_unit_eligible_for_allocation(db, u)
            if ok:
                eligible_units += 1
        if referral_holds > eligible_units:
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                f"Cannot switch to UNIT_TRACKED: {referral_holds} active holds exceed {eligible_units} eligible physical units.",
            )
        resource.tracking_mode = "UNIT_TRACKED"
        reconcile_unit_tracked_resource(db, resource, commit=False)

    if user_id:
        resource.verified_by_user_id = user_id
    resource.updated_at = utc_now()
    if commit:
        db.commit()
        db.refresh(resource)
        broadcast_resource_update(resource, resource.available, calculate_freshness(resource))
    else:
        db.flush()
    return resource
