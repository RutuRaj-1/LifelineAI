"""Hospital Reception Patient Encounter Registry & Internal Movement Router (Prompt 06)."""
from fastapi import APIRouter, Depends, HTTPException, Query, status
from ..db import FirestoreSession as Session

from ..db import get_db
from ..models import PatientMovementHistory, User
from ..schemas import EncounterCreateIn, EncounterDispositionIn, EncounterRegisterIn, EncounterTransferIn
from ..security import require_hospital_permission
from ..services import access_service, encounter_service, institution_access_service, patient_movement_service
from ..services.serialize import encounter_dict, movement_dict

router = APIRouter(prefix="/hospital/encounters", tags=["Hospital Reception & Encounters"])


@router.get("")
def list_hospital_encounters(
    status_filter: str | None = Query(None),
    encounter_type: str | None = Query(None),
    department_id: int | None = Query(None),
    search: str | None = Query(None),
    user: User = Depends(require_hospital_permission("ENCOUNTER_READ_OPERATIONAL")),
    db: Session = Depends(get_db),
):
    """Operational patient encounter registry (reception/coordinators/doctors/admins only)."""
    _, hosp = institution_access_service.require_hospital_permission(db, user, "ENCOUNTER_READ_OPERATIONAL")
    rows = encounter_service.list_encounters(
        db,
        hospital_id=hosp.id,
        status_filter=status_filter,
        encounter_type=encounter_type,
        department_id=department_id,
        search=search,
    )
    if user.role == "doctor":
        rows = [e for e in rows if access_service.can_doctor_access_encounter(db, user, e)]
    return [encounter_dict(e, detail=True) for e in rows]


@router.post("", status_code=status.HTTP_201_CREATED)
def create_hospital_encounter(
    body: EncounterCreateIn,
    user: User = Depends(require_hospital_permission("ENCOUNTER_REGISTER")),
    db: Session = Depends(get_db),
):
    """Register a walk-in patient, temporary unidentified arrival, or referral-linked encounter."""
    _, hosp = institution_access_service.require_hospital_permission(db, user, "ENCOUNTER_REGISTER")
    enc = encounter_service.create_encounter(db, hospital=hosp, actor_user=user, payload=body)
    return encounter_dict(enc, detail=True)


@router.get("/{encounter_id}")
def get_hospital_encounter_detail(
    encounter_id: int,
    user: User = Depends(require_hospital_permission("ENCOUNTER_READ_OPERATIONAL")),
    db: Session = Depends(get_db),
):
    """Retrieve operational encounter detail, current location, bed allocation, and movement history."""
    _, hosp = institution_access_service.require_hospital_permission(db, user, "ENCOUNTER_READ_OPERATIONAL")
    enc = encounter_service.get_encounter_for_hospital(db, hospital_id=hosp.id, encounter_id=encounter_id)
    if user.role == "doctor" and not access_service.can_doctor_access_encounter(db, user, enc):
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            "Access denied: Active assignment or consultation on this encounter is required.",
        )
    return encounter_dict(enc, detail=True)


@router.post("/{encounter_id}/register")
def register_or_update_encounter(
    encounter_id: int,
    body: EncounterRegisterIn,
    user: User = Depends(require_hospital_permission("ENCOUNTER_REGISTER")),
    db: Session = Depends(get_db),
):
    """Complete operational registration, reconcile temporary patient identity, or update location/status."""
    _, hosp = institution_access_service.require_hospital_permission(db, user, "ENCOUNTER_REGISTER")
    enc = encounter_service.register_or_update_encounter(
        db,
        hospital=hosp,
        encounter_id=encounter_id,
        actor_user=user,
        payload=body,
    )
    return encounter_dict(enc, detail=True)


@router.post("/{encounter_id}/disposition")
def record_encounter_disposition(
    encounter_id: int,
    body: EncounterDispositionIn,
    user: User = Depends(require_hospital_permission("ENCOUNTER_READ_OPERATIONAL")),
    db: Session = Depends(get_db),
):
    """Record authorized admission/observation disposition and release unneeded beds on NOT_ADMITTED."""
    _, hosp = institution_access_service.require_hospital_permission(db, user, "ENCOUNTER_READ_OPERATIONAL")
    enc = encounter_service.record_admission_disposition(
        db,
        hospital=hosp,
        encounter_id=encounter_id,
        actor_user=user,
        payload=body,
    )
    return encounter_dict(enc, detail=True)


@router.post("/{encounter_id}/transfer")
def transfer_patient_location(
    encounter_id: int,
    body: EncounterTransferIn,
    user: User = Depends(require_hospital_permission("ENCOUNTER_MOVEMENT_COORDINATE")),
    db: Session = Depends(get_db),
):
    """Perform an auditable internal patient movement across departments, wards, rooms, or beds."""
    _, hosp = institution_access_service.require_hospital_permission(db, user, "ENCOUNTER_MOVEMENT_COORDINATE")
    enc, movement = patient_movement_service.transfer_patient(
        db,
        hospital=hosp,
        encounter_id=encounter_id,
        actor_user=user,
        payload=body,
    )
    return {"encounter": encounter_dict(enc, detail=True), "movement": movement_dict(movement)}


@router.get("/{encounter_id}/movements")
def list_encounter_movements(
    encounter_id: int,
    user: User = Depends(require_hospital_permission("ENCOUNTER_READ_OPERATIONAL")),
    db: Session = Depends(get_db),
):
    """List chronological internal location movements for an operational hospital encounter."""
    _, hosp = institution_access_service.require_hospital_permission(db, user, "ENCOUNTER_READ_OPERATIONAL")
    enc = encounter_service.get_encounter_for_hospital(db, hospital_id=hosp.id, encounter_id=encounter_id)
    rows = (
        db.query(PatientMovementHistory)
        .filter(PatientMovementHistory.patient_encounter_id == enc.id)
        .order_by(PatientMovementHistory.moved_at.desc())
        .all()
    )
    return [movement_dict(m) for m in rows]
