from datetime import datetime, timezone
from fastapi import APIRouter, Depends
from sqlalchemy import or_
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import Doctor, EmergencyCase, EmergencyCaseAccessGrant, User
from ..schemas import AssignIn
from ..security import doctor_of, require_roles
from ..services import access_service, emergency_service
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
    access_service.expire_stale_case_grants(db)
    now = datetime.now(timezone.utc)
    d = doctor_of(db, user)
    granted_case_ids = [
        cid
        for (cid,) in db.query(EmergencyCaseAccessGrant.emergency_case_id)
        .filter(
            EmergencyCaseAccessGrant.doctor_user_id == user.id,
            EmergencyCaseAccessGrant.status == "ACTIVE",
            or_(EmergencyCaseAccessGrant.valid_until.is_(None), EmergencyCaseAccessGrant.valid_until > now),
        )
        .all()
    ]
    conds = []
    if d:
        conds.append(EmergencyCase.doctor_id == d.id)
        if d.hospital_id is not None:
            conds.append(EmergencyCase.hospital_id == d.hospital_id)
    if granted_case_ids:
        conds.append(EmergencyCase.id.in_(granted_case_ids))
    if not conds:
        return []
    cases = db.query(EmergencyCase).filter(or_(*conds)).order_by(EmergencyCase.created_at.desc()).all()
    return [case_dict(c, "doctor", detail=True) for c in cases]
