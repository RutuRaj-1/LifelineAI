"""Hospital Wards, Rooms, Physical Resource Units & Bed Allocations Router (Prompt 06)."""
from fastapi import APIRouter, Depends, HTTPException, Query, status
from ..db import FirestoreSession as Session

from ..db import get_db
from ..models import (
    HospitalResource,
    PhysicalResourceUnit,
    ResourceAllocation,
    ResourceStatusHistory,
    User,
)
from ..schemas import (
    AllocationCreateIn,
    AllocationReassignIn,
    AllocationReleaseIn,
    InventoryModeUpdateIn,
    PhysicalUnitAttestIn,
    PhysicalUnitCreateIn,
    PhysicalUnitUpdateIn,
    RoomCreateIn,
    RoomUpdateIn,
    WardCreateIn,
    WardUpdateIn,
)
from ..security import require_hospital_permission
from ..services import (
    institution_access_service,
    physical_resource_service,
    resource_allocation_service,
    resource_service,
)
from ..services.serialize import (
    allocation_dict,
    physical_unit_dict,
    resource_dict,
    resource_history_dict,
    room_dict,
    ward_dict,
)

router = APIRouter(prefix="/hospital", tags=["Hospital Physical Inventory & Allocations"])


def _active_alloc_map(db: Session, hospital_id: int) -> dict[int, ResourceAllocation]:
    rows = (
        db.query(ResourceAllocation)
        .filter(
            ResourceAllocation.hospital_id == hospital_id,
            ResourceAllocation.allocation_status.in_(["HELD", "RESERVED", "OCCUPIED"]),
        )
        .all()
    )
    return {a.physical_resource_unit_id: a for a in rows}


# --- 1. Wards ---


@router.get("/wards")
def list_wards(
    department_id: int | None = Query(None),
    include_archived: bool = Query(False),
    user: User = Depends(require_hospital_permission("PHYSICAL_RESOURCE_READ")),
    db: Session = Depends(get_db),
):
    """List physical wards and derived unit counts for the active hospital."""
    _, hosp = institution_access_service.require_hospital_permission(db, user, "PHYSICAL_RESOURCE_READ")
    wards = physical_resource_service.list_wards(
        db,
        hospital_id=hosp.id,
        department_id=department_id,
        include_archived=include_archived,
    )
    all_units = physical_resource_service.list_physical_units(db, hospital_id=hosp.id)
    out = []
    for w in wards:
        ward_units = [u for u in all_units if u.ward_id == w.id]
        counts = {
            "total": len(ward_units),
            "available": sum(1 for u in ward_units if resource_service.derive_unit_display_status(db, u) == "Available"),
            "occupied": sum(1 for u in ward_units if u.allocation_state == "OCCUPIED"),
            "reserved": sum(1 for u in ward_units if u.allocation_state in ("HELD", "RESERVED")),
        }
        out.append(ward_dict(w, unit_counts=counts))
    return out


@router.post("/wards", status_code=status.HTTP_201_CREATED)
def create_ward(
    body: WardCreateIn,
    user: User = Depends(require_hospital_permission("WARD_MANAGE")),
    db: Session = Depends(get_db),
):
    """Create a ward inside a verified hospital department."""
    _, hosp = institution_access_service.require_hospital_permission(db, user, "WARD_MANAGE")
    ward = physical_resource_service.create_ward(db, hospital=hosp, user=user, payload=body)
    return ward_dict(ward)


@router.patch("/wards/{ward_id}")
def update_ward(
    ward_id: int,
    body: WardUpdateIn,
    user: User = Depends(require_hospital_permission("WARD_MANAGE")),
    db: Session = Depends(get_db),
):
    """Update ward metadata, operational status, or archive an empty ward."""
    _, hosp = institution_access_service.require_hospital_permission(db, user, "WARD_MANAGE")
    ward = physical_resource_service.update_ward(db, hospital=hosp, ward_id=ward_id, payload=body)
    return ward_dict(ward)


# --- 2. Rooms / Treatment Bays ---


@router.get("/rooms")
def list_rooms(
    ward_id: int | None = Query(None),
    include_archived: bool = Query(False),
    user: User = Depends(require_hospital_permission("PHYSICAL_RESOURCE_READ")),
    db: Session = Depends(get_db),
):
    """List physical rooms or treatment bays inside wards."""
    _, hosp = institution_access_service.require_hospital_permission(db, user, "PHYSICAL_RESOURCE_READ")
    rooms = physical_resource_service.list_rooms(
        db,
        hospital_id=hosp.id,
        ward_id=ward_id,
        include_archived=include_archived,
    )
    return [room_dict(r) for r in rooms]


@router.post("/rooms", status_code=status.HTTP_201_CREATED)
def create_room(
    body: RoomCreateIn,
    user: User = Depends(require_hospital_permission("ROOM_MANAGE")),
    db: Session = Depends(get_db),
):
    """Create an identifiable room or treatment bay inside an existing ward."""
    _, hosp = institution_access_service.require_hospital_permission(db, user, "ROOM_MANAGE")
    room = physical_resource_service.create_room(db, hospital=hosp, payload=body)
    return room_dict(room)


@router.patch("/rooms/{room_id}")
def update_room(
    room_id: int,
    body: RoomUpdateIn,
    user: User = Depends(require_hospital_permission("ROOM_MANAGE")),
    db: Session = Depends(get_db),
):
    """Update room status or archive an empty room."""
    _, hosp = institution_access_service.require_hospital_permission(db, user, "ROOM_MANAGE")
    room = physical_resource_service.update_room(db, hospital=hosp, room_id=room_id, payload=body)
    return room_dict(room)


# --- 3. Resource Tracking Mode ---


@router.patch("/resources/{resource_id}/tracking-mode")
def switch_resource_tracking_mode(
    resource_id: int,
    body: InventoryModeUpdateIn,
    user: User = Depends(require_hospital_permission("RESOURCE_CONFIGURE")),
    db: Session = Depends(get_db),
):
    """Explicitly switch an inventory resource between AGGREGATE_ONLY and UNIT_TRACKED cleanly."""
    _, hosp = institution_access_service.require_hospital_permission(db, user, "RESOURCE_CONFIGURE")
    res = db.get(HospitalResource, resource_id)
    if not res or res.hospital_id != hosp.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Resource not found at your hospital.")
    updated = resource_service.set_resource_tracking_mode(db, res, body.tracking_mode, user.id)
    holds = resource_service.get_active_reserved_holds(db, updated.id)
    return resource_dict(updated, active_holds=holds, detail=True)


# --- 4. Physical Resource Units & Bed Board ---


@router.get("/physical-resources")
def list_physical_resources(
    department_id: int | None = Query(None),
    ward_id: int | None = Query(None),
    room_id: int | None = Query(None),
    resource_type: str | None = Query(None),
    operational_status: str | None = Query(None),
    staffing_status: str | None = Query(None),
    allocation_state: str | None = Query(None),
    display_status: str | None = Query(None, description="Available|Reserved|Occupied|Cleaning|Maintenance|Unstaffed|Unknown|Unavailable"),
    include_archived: bool = Query(False),
    user: User = Depends(require_hospital_permission("PHYSICAL_RESOURCE_READ")),
    db: Session = Depends(get_db),
):
    """List individual beds and tracked equipment plus derived bed board summary metrics."""
    _, hosp = institution_access_service.require_hospital_permission(db, user, "PHYSICAL_RESOURCE_READ")
    units = physical_resource_service.list_physical_units(
        db,
        hospital_id=hosp.id,
        department_id=department_id,
        ward_id=ward_id,
        room_id=room_id,
        resource_type=resource_type,
        operational_status=operational_status,
        staffing_status=staffing_status,
        allocation_state=allocation_state,
        include_archived=include_archived,
    )
    alloc_map = _active_alloc_map(db, hosp.id)
    serialized = [
        physical_unit_dict(db, u, active_allocation=alloc_map.get(u.id))
        for u in units
    ]
    if display_status:
        needle = display_status.strip().lower()
        items = [u for u in serialized if u["display_status"].lower() == needle]
    else:
        items = serialized

    summary = {
        "total_configured": len(serialized),
        "operational_staffed": sum(1 for u in serialized if u["operational_status"] == "OPERATIONAL" and u["staffing_status"] == "STAFFED"),
        "available": sum(1 for u in serialized if u["display_status"] == "Available"),
        "reserved": sum(1 for u in serialized if u["display_status"] == "Reserved"),
        "occupied": sum(1 for u in serialized if u["display_status"] == "Occupied"),
        "cleaning": sum(1 for u in serialized if u["display_status"] == "Cleaning"),
        "maintenance": sum(1 for u in serialized if u["display_status"] == "Maintenance"),
        "unstaffed": sum(1 for u in serialized if u["display_status"] == "Unstaffed"),
        "unavailable_or_unknown": sum(1 for u in serialized if u["display_status"] in ("Unavailable", "Unknown")),
    }
    return {"hospital_id": hosp.id, "summary": summary, "items": items}


@router.post("/physical-resources", status_code=status.HTTP_201_CREATED)
def create_physical_resource(
    body: PhysicalUnitCreateIn,
    user: User = Depends(require_hospital_permission("PHYSICAL_RESOURCE_MANAGE")),
    db: Session = Depends(get_db),
):
    """Create an individually identifiable hospital bed or tracked resource unit."""
    _, hosp = institution_access_service.require_hospital_permission(db, user, "PHYSICAL_RESOURCE_MANAGE")
    unit = physical_resource_service.create_physical_unit(db, hospital=hosp, user=user, payload=body)
    return physical_unit_dict(db, unit)


@router.get("/physical-resources/{unit_id}")
def get_physical_resource(
    unit_id: int,
    user: User = Depends(require_hospital_permission("PHYSICAL_RESOURCE_READ")),
    db: Session = Depends(get_db),
):
    _, hosp = institution_access_service.require_hospital_permission(db, user, "PHYSICAL_RESOURCE_READ")
    unit = db.get(PhysicalResourceUnit, unit_id)
    if not unit or unit.hospital_id != hosp.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Physical resource unit not found at your hospital.")
    alloc_map = _active_alloc_map(db, hosp.id)
    return physical_unit_dict(db, unit, active_allocation=alloc_map.get(unit.id))


@router.patch("/physical-resources/{unit_id}")
def update_physical_resource(
    unit_id: int,
    body: PhysicalUnitUpdateIn,
    user: User = Depends(require_hospital_permission("PHYSICAL_RESOURCE_MANAGE")),
    db: Session = Depends(get_db),
):
    _, hosp = institution_access_service.require_hospital_permission(db, user, "PHYSICAL_RESOURCE_MANAGE")
    unit = physical_resource_service.update_physical_unit(db, hospital=hosp, unit_id=unit_id, user=user, payload=body)
    alloc_map = _active_alloc_map(db, hosp.id)
    return physical_unit_dict(db, unit, active_allocation=alloc_map.get(unit.id))


@router.delete("/physical-resources/{unit_id}")
def archive_physical_resource(
    unit_id: int,
    user: User = Depends(require_hospital_permission("PHYSICAL_RESOURCE_MANAGE")),
    db: Session = Depends(get_db),
):
    """Archive a physical unit only when free of active occupancy or reservations."""
    _, hosp = institution_access_service.require_hospital_permission(db, user, "PHYSICAL_RESOURCE_MANAGE")
    unit = physical_resource_service.archive_physical_unit(db, hospital=hosp, unit_id=unit_id, user=user)
    return physical_unit_dict(db, unit)


@router.post("/physical-resources/{unit_id}/attest")
def attest_physical_resource(
    unit_id: int,
    body: PhysicalUnitAttestIn,
    user: User = Depends(require_hospital_permission("PHYSICAL_RESOURCE_ATTEST")),
    db: Session = Depends(get_db),
):
    """Attest operational readiness, turnaround clearance, and staffing status of a physical unit."""
    _, hosp = institution_access_service.require_hospital_permission(db, user, "PHYSICAL_RESOURCE_ATTEST")
    unit = physical_resource_service.attest_physical_unit(db, hospital=hosp, unit_id=unit_id, user=user, payload=body)
    alloc_map = _active_alloc_map(db, hosp.id)
    return physical_unit_dict(db, unit, active_allocation=alloc_map.get(unit.id))


@router.get("/physical-resources/{unit_id}/history")
def get_physical_resource_history(
    unit_id: int,
    user: User = Depends(require_hospital_permission("PHYSICAL_RESOURCE_READ")),
    db: Session = Depends(get_db),
):
    """Retrieve immutable status/readiness audit history for a physical unit."""
    _, hosp = institution_access_service.require_hospital_permission(db, user, "PHYSICAL_RESOURCE_READ")
    unit = db.get(PhysicalResourceUnit, unit_id)
    if not unit or unit.hospital_id != hosp.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Physical resource unit not found at your hospital.")
    rows = (
        db.query(ResourceStatusHistory)
        .filter(ResourceStatusHistory.physical_resource_unit_id == unit.id)
        .order_by(ResourceStatusHistory.created_at.desc())
        .limit(100)
        .all()
    )
    return [resource_history_dict(r) for r in rows]


# --- 5. Physical Bed & Resource Allocations ---


@router.get("/allocations")
def list_allocations(
    status_filter: str | None = Query(None),
    user: User = Depends(require_hospital_permission("PHYSICAL_RESOURCE_READ")),
    db: Session = Depends(get_db),
):
    """List physical bed/resource allocations for the hospital."""
    _, hosp = institution_access_service.require_hospital_permission(db, user, "PHYSICAL_RESOURCE_READ")
    q = db.query(ResourceAllocation).filter(ResourceAllocation.hospital_id == hosp.id)
    if status_filter:
        q = q.filter(ResourceAllocation.allocation_status == status_filter.strip().upper())
    rows = q.order_by(ResourceAllocation.assigned_at.desc()).limit(100).all()
    return [allocation_dict(a) for a in rows]


@router.post("/allocations", status_code=status.HTTP_201_CREATED)
def create_allocation(
    body: AllocationCreateIn,
    user: User = Depends(require_hospital_permission("BED_ASSIGN")),
    db: Session = Depends(get_db),
):
    """Assign an eligible physical unit to an accepted referral reservation or registered encounter."""
    _, hosp = institution_access_service.require_hospital_permission(db, user, "BED_ASSIGN")
    alloc = resource_allocation_service.allocate_physical_unit(db, hospital=hosp, actor_user=user, payload=body)
    return allocation_dict(alloc)


@router.post("/allocations/{allocation_id}/occupy")
def occupy_allocation(
    allocation_id: int,
    patient_encounter_id: int | None = Query(None),
    user: User = Depends(require_hospital_permission("BED_ASSIGN")),
    db: Session = Depends(get_db),
):
    """Confirm physical occupancy in a previously reserved bed without double-deducting capacity."""
    _, hosp = institution_access_service.require_hospital_permission(db, user, "BED_ASSIGN")
    alloc = resource_allocation_service.occupy_allocation(
        db,
        hospital=hosp,
        allocation_id=allocation_id,
        actor_user=user,
        patient_encounter_id=patient_encounter_id,
    )
    return allocation_dict(alloc)


@router.post("/allocations/{allocation_id}/reassign")
def reassign_allocation(
    allocation_id: int,
    body: AllocationReassignIn,
    user: User = Depends(require_hospital_permission("BED_ASSIGN")),
    db: Session = Depends(get_db),
):
    """Reassign a reserved or occupied bed allocation to another eligible physical unit atomically."""
    _, hosp = institution_access_service.require_hospital_permission(db, user, "BED_ASSIGN")
    alloc = resource_allocation_service.reassign_allocation(
        db,
        hospital=hosp,
        allocation_id=allocation_id,
        new_unit_id=body.new_physical_resource_unit_id,
        actor_user=user,
        reason=body.reason,
    )
    return allocation_dict(alloc)


@router.post("/allocations/{allocation_id}/release")
def release_allocation(
    allocation_id: int,
    body: AllocationReleaseIn,
    user: User = Depends(require_hospital_permission("BED_RELEASE")),
    db: Session = Depends(get_db),
):
    """Release physical bed/unit occupancy and place bed into CLEANING/MAINTENANCE turnaround."""
    _, hosp = institution_access_service.require_hospital_permission(db, user, "BED_RELEASE")
    alloc = resource_allocation_service.release_allocation(
        db,
        hospital=hosp,
        allocation_id=allocation_id,
        actor_user=user,
        payload=body,
    )
    return allocation_dict(alloc)
