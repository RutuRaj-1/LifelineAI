from collections import defaultdict
import secrets
import time

from fastapi import APIRouter, Depends, HTTPException, Request, status
from ..db import FirestoreSession as Session, IntegrityError, get_db
from ..models import Doctor, Patient, User
from ..schemas import LoginIn, RegisterIn
from ..security import create_token, current_user, hash_password, verify_password

router = APIRouter(prefix="/auth", tags=["Authentication"])

_FAILED_LOGIN_WINDOW_SECS = 300.0
_MAX_FAILED_LOGINS = 10
_failed_login_attempts: dict[str, list[float]] = defaultdict(list)


def _prune_and_check_rate_limit(key: str) -> None:
    now = time.monotonic()
    recent = [ts for ts in _failed_login_attempts.get(key, ()) if now - ts <= _FAILED_LOGIN_WINDOW_SECS]
    if recent:
        _failed_login_attempts[key] = recent
    else:
        _failed_login_attempts.pop(key, None)
    if len(_failed_login_attempts) > 4096:
        _failed_login_attempts.clear()
    if len(recent) >= _MAX_FAILED_LOGINS:
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            "Too many consecutive failed sign-in attempts. Please wait a few minutes before retrying.",
        )


def user_dict(db: Session, u: User) -> dict:
    from ..services import institution_access_service

    p = db.query(Patient).filter(Patient.user_id == u.id).first()
    d = db.query(Doctor).filter(Doctor.user_id == u.id).first() if u.role == "doctor" else None
    membership = institution_access_service.get_any_staff_membership(db, u)
    active_membership = membership if (membership and membership.membership_status == "ACTIVE") else None
    perms = sorted(institution_access_service.get_user_hospital_permissions(db, u))
    return {
        "id": u.id,
        "email": u.email,
        "full_name": u.full_name,
        "role": u.role,
        "patient_id": p.id if p else None,
        "doctor_id": d.id if d else None,
        "hospital_id": (
            active_membership.hospital_id
            if active_membership
            else (membership.hospital_id if membership else (u.hospital_id or (d.hospital_id if d else None)))
        ),
        "staff_role": membership.staff_role if membership else None,
        "membership_status": membership.membership_status if membership else None,
        "institutional_permissions": perms,
        "doctor_credential_status": getattr(d, "credential_status", None) if d else None,
    }


@router.post("/register", status_code=201)
def register(body: RegisterIn, db: Session = Depends(get_db)):
    if body.family_code and body.family_code.strip():
        raise HTTPException(
            400,
            "Legacy family_code linking is disabled. Register your account normally and join a household via an authorized invitation.",
        )
    if db.query(User).filter(User.email == body.email.lower()).first():
        raise HTTPException(409, "E-mail already registered")
    user = User(
        email=body.email.lower(),
        password_hash=hash_password(body.password),
        full_name=body.full_name,
        role=body.role,
        phone=body.phone,
    )
    db.add(user)
    db.flush()
    if body.role == "patient":
        db.add(
            Patient(
                user_id=user.id,
                full_name=body.full_name,
                phone=body.phone,
                dob=body.dob,
                gender=body.gender,
                blood_group=body.blood_group,
                profile_type="ADULT_SELF",
                authority_type="SELF_OWNED",
                authority_verification_status="SELF_ASSERTED",
            )
        )
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(409, "E-mail already registered") from exc
    return {"access_token": create_token(user), "user": user_dict(db, user)}


@router.post("/login")
def login(body: LoginIn, request: Request, db: Session = Depends(get_db)):
    email_norm = body.email.lower().strip()
    client_host = request.client.host if request.client else "unknown"
    rate_key = f"{email_norm}:{client_host}"
    _prune_and_check_rate_limit(rate_key)

    user = db.query(User).filter(User.email == email_norm).first()
    if not user or not verify_password(body.password, user.password_hash):
        _failed_login_attempts[rate_key].append(time.monotonic())
        raise HTTPException(401, "Incorrect e-mail or password")
    _failed_login_attempts.pop(rate_key, None)
    return {"access_token": create_token(user), "user": user_dict(db, user)}


@router.get("/me")
def me(user: User = Depends(current_user), db: Session = Depends(get_db)):
    return user_dict(db, user)
