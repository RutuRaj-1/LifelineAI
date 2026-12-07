from datetime import datetime, timedelta, timezone

import bcrypt
import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import or_
from sqlalchemy.orm import Session

from .config import get_settings
from .db import get_db
from .models import Doctor, EmergencyCase, User

TERMINAL_CASE_STATUSES = ("COMPLETED", "CLOSED", "CANCELLED")

bearer = HTTPBearer(auto_error=False)


def hash_password(p: str) -> str:
    return bcrypt.hashpw(p.encode(), bcrypt.gensalt()).decode()


def verify_password(p: str, h: str) -> bool:
    try:
        return bcrypt.checkpw(p.encode(), h.encode())
    except ValueError:
        return False


def create_token(user: User) -> str:
    s = get_settings()
    exp = datetime.now(timezone.utc) + timedelta(minutes=s.jwt_expire_minutes)
    return jwt.encode(
        {"sub": str(user.id), "role": user.role, "exp": exp},
        s.jwt_secret,
        algorithm=s.jwt_algorithm,
    )


def decode_token(token: str) -> int:
    s = get_settings()
    try:
        return int(jwt.decode(token, s.jwt_secret, algorithms=[s.jwt_algorithm])["sub"])
    except (jwt.PyJWTError, KeyError, ValueError):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid or expired token")


def current_user(cred: HTTPAuthorizationCredentials | None = Depends(bearer), db: Session = Depends(get_db)) -> User:
    if not cred:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Not authenticated")
    user = db.get(User, decode_token(cred.credentials))
    if not user:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "User no longer exists")
    return user


def require_roles(*roles: str):
    def dep(user: User = Depends(current_user)) -> User:
        if user.role not in roles:
            raise HTTPException(status.HTTP_403_FORBIDDEN, f"Requires role: {', '.join(roles)}")
        return user
    return dep


def require_clinical_authority(user: User = Depends(current_user), db: Session = Depends(get_db)) -> User:
    """Enforces clinical authority: user must be a registered, licensed physician/doctor.
    Administrative accounts (admin) cannot perform clinical approvals, medical verifications,
    or clinical discharge summary sign-offs without clinical licensing."""
    if user.role != "doctor":
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            "Clinical authority required: Only qualified treating physicians can perform clinical approvals and medication verifications.",
        )
    return user


def doctor_of(db: Session, user: User) -> Doctor | None:
    return db.query(Doctor).filter(Doctor.user_id == user.id).first() if user.role == "doctor" else None


def can_access_case(db: Session, user: User, case: EmergencyCase) -> bool:
    """Case-level consent and role authorization without granting unrestricted access.

    - patient: owns the patient profile.
    - family: linked to the patient profile.
    - hospital: assigned as the accepted receiving hospital on the case.
    - doctor: assigned physician, affiliated with the assigned hospital, or active pre-hospital
      coordination when the case has no assigned hospital yet (unassigned SOS).
    """
    if user.role == "patient":
        from .models import Patient
        p = db.query(Patient).filter(Patient.user_id == user.id).first()
        return bool(p and p.id == case.patient_id)
    if user.role == "family":
        return user.linked_patient_id == case.patient_id
    if user.role == "hospital":
        return bool(user.hospital_id and case.hospital_id == user.hospital_id)
    if user.role == "doctor":
        d = doctor_of(db, user)
        if d and case.doctor_id == d.id:
            return True
        if d and case.hospital_id is not None and d.hospital_id == case.hospital_id:
            return True
        if case.hospital_id is None and case.status not in TERMINAL_CASE_STATUSES:
            return True
        return False
    return False


def can_access_patient(db: Session, user: User, patient_id: int) -> bool:
    """Consent-first access: patient (self), linked family, or clinical staff coordinating/treating an active case."""
    if user.role == "patient":
        from .models import Patient
        p = db.query(Patient).filter(Patient.user_id == user.id).first()
        return bool(p and p.id == patient_id)
    if user.role == "family":
        return user.linked_patient_id == patient_id
    q = db.query(EmergencyCase).filter(
        EmergencyCase.patient_id == patient_id,
        EmergencyCase.status.notin_(TERMINAL_CASE_STATUSES),
    )
    if user.role == "hospital":
        if not user.hospital_id:
            return False
        return q.filter(EmergencyCase.hospital_id == user.hospital_id).first() is not None
    if user.role == "doctor":
        d = doctor_of(db, user)
        if d:
            return (
                q.filter(
                    or_(
                        EmergencyCase.doctor_id == d.id,
                        EmergencyCase.hospital_id == d.hospital_id,
                        EmergencyCase.hospital_id.is_(None),
                    )
                ).first()
                is not None
            )
        return q.filter(EmergencyCase.hospital_id.is_(None)).first() is not None
    return False
