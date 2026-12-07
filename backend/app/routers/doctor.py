from fastapi import APIRouter, Depends
from sqlalchemy import or_
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import Doctor, EmergencyCase, User
from ..schemas import AssignIn
from ..security import TERMINAL_CASE_STATUSES, doctor_of, require_roles
from ..services import emergency_service
from ..services.serialize import case_dict, doctor_dict

router = APIRouter(tags=["Doctor"])


@router.get("/doctors")
def list_doctors(hospital_id: int | None = None, specialty: str | None = None,
                 user: User = Depends(require_roles("hospital", "doctor")), db: Session = Depends(get_db)):
    q = db.query(Doctor)
    q = q.filter(Doctor.hospital_id == (hospital_id or user.hospital_id)) if (hospital_id or user.hospital_id) else q
    if specialty:
        q = q.filter(Doctor.specialty == specialty)
    return [doctor_dict(d) for d in q.all()]


@router.post("/doctor/assign")
def assign_doctor(body: AssignIn, user: User = Depends(require_roles("hospital")), db: Session = Depends(get_db)):
    case = emergency_service.assign_doctor(db, body.case_id, body.doctor_id, user)
    return case_dict(case, "hospital", detail=True)


@router.get("/doctor/cases")
def my_cases(user: User = Depends(require_roles("doctor")), db: Session = Depends(get_db)):
    d = doctor_of(db, user)
    unassigned_active = (
        EmergencyCase.hospital_id.is_(None) & EmergencyCase.status.notin_(TERMINAL_CASE_STATUSES)
    )
    if d:
        q = db.query(EmergencyCase).filter(
            or_(
                EmergencyCase.doctor_id == d.id,
                EmergencyCase.hospital_id == d.hospital_id,
                unassigned_active,
            )
        )
    else:
        q = db.query(EmergencyCase).filter(unassigned_active)
    cases = q.order_by(EmergencyCase.created_at.desc()).all()
    return [case_dict(c, "doctor", detail=True) for c in cases]
