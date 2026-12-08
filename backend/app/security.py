from datetime import datetime, timedelta, timezone

import bcrypt
import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from .db import FirestoreSession as Session

from .config import get_settings
from .db import get_db
from .models import Doctor, EmergencyCase, User
from .services import access_service

TERMINAL_CASE_STATUSES = access_service.TERMINAL_CASE_STATUSES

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


def optional_current_user(
    cred: HTTPAuthorizationCredentials | None = Depends(bearer),
    db: Session = Depends(get_db),
) -> User | None:
    if not cred:
        return None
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
    """Enforces physician-only clinical authority with active staff membership & VERIFIED doctor credentials."""
    from .services import institution_access_service

    institution_access_service.require_doctor_clinical_authority(db, user)
    return user


def require_hospital_permission(permission: str, *, allow_suspended_hospital: bool = False):
    """Dependency requiring active HospitalStaffMembership holding `permission`."""
    from .services import institution_access_service

    def dep(user: User = Depends(current_user), db: Session = Depends(get_db)) -> User:
        institution_access_service.require_hospital_permission(
            db, user, permission, allow_suspended_hospital=allow_suspended_hospital
        )
        return user

    return dep


def doctor_of(db: Session, user: User) -> Doctor | None:
    return access_service.doctor_of(db, user)


def can_access_case(
    db: Session,
    user: User,
    case: EmergencyCase,
    *,
    patient_scope: str = "EMERGENCY_STATUS_READ",
) -> bool:
    """Delegates strictly to centralized access_service."""
    return access_service.can_access_case(db, user, case, patient_scope=patient_scope)


def can_access_patient(
    db: Session,
    user: User,
    patient_id: int,
    *,
    scope: str = "MEDICAL_REPORT_READ",
) -> bool:
    """Delegates strictly to centralized access_service with action-specific scope."""
    return access_service.has_patient_scope(db, user, patient_id, scope, allow_clinical=True)
