from collections import defaultdict
import secrets
import time

from fastapi import APIRouter, Depends, HTTPException, Request, status
from ..config import get_settings
from ..db import FirestoreSession as Session, IntegrityError, get_db
from ..models import Doctor, Patient, User
from ..schemas import GoogleLinkIn, GoogleLoginIn, LoginIn, RegisterIn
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
        "google_email": getattr(u, "google_email", None),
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
    if not user:
        user = db.query(User).filter(User.google_email == email_norm).first()
    if not user or not verify_password(body.password, user.password_hash):
        _failed_login_attempts[rate_key].append(time.monotonic())
        raise HTTPException(401, "Incorrect e-mail or password")
    _failed_login_attempts.pop(rate_key, None)
    return {"access_token": create_token(user), "user": user_dict(db, user)}


_google_transport_request = None


def _verify_firebase_google_id_token(id_token_str: str) -> dict:
    from google.auth.transport import requests as google_requests
    from google.oauth2 import id_token as google_id_token

    global _google_transport_request
    if _google_transport_request is None:
        _google_transport_request = google_requests.Request()

    s = get_settings()
    project_id = (s.firebase_auth_project_id or "lifeline-ai-cdabc").strip()
    try:
        decoded = google_id_token.verify_firebase_token(
            id_token_str,
            _google_transport_request,
            audience=project_id,
            clock_skew_in_seconds=30,
        )
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(401, f"Invalid or expired Google/Firebase authentication token: {exc}") from exc

    if not decoded or decoded.get("iss") != f"https://securetoken.google.com/{project_id}":
        raise HTTPException(401, "Firebase authentication token issuer mismatch.")

    email = (decoded.get("email") or "").strip().lower()
    if not email:
        raise HTTPException(400, "Authenticated Google account did not return an e-mail address.")
    if decoded.get("email_verified") is not True:
        raise HTTPException(403, "Google e-mail address must be verified before signing in.")
    return decoded


@router.post("/google")
def google_login(body: GoogleLoginIn, db: Session = Depends(get_db)):
    decoded = _verify_firebase_google_id_token(body.id_token)
    email_norm = decoded["email"].strip().lower()
    firebase_uid = decoded.get("uid") or decoded.get("user_id") or decoded.get("sub")
    display_name = (decoded.get("name") or "").strip() or email_norm.split("@")[0]

    user = db.query(User).filter(User.email == email_norm).first()
    if not user:
        user = db.query(User).filter(User.google_email == email_norm).first()
    if not user:
        user = db.query(User).filter(User.google_email == email_norm).first()
    if not user and firebase_uid:
        user = db.query(User).filter(User.firebase_uid == firebase_uid).first()

    if user:
        if user.role == "admin" and getattr(user, "google_email", None) != email_norm:
            raise HTTPException(403, "Platform administrators must sign in with password credentials.")
        changed = False
        if not getattr(user, "google_email", None):
            user.google_email = email_norm
            changed = True
        if firebase_uid and getattr(user, "firebase_uid", None) != firebase_uid:
            user.firebase_uid = firebase_uid
            changed = True
        if changed:
            db.commit()
            db.refresh(user)
        return {"access_token": create_token(user), "user": user_dict(db, user), "created": False}

    if not body.allow_create:
        raise HTTPException(
            404,
            "No existing LifeLine AI account is linked to this Google e-mail yet. Activate your staff/doctor invitation or create an institutional applicant profile first.",
        )

    user = User(
        email=email_norm,
        google_email=email_norm,
        firebase_uid=firebase_uid,
        auth_provider="google",
        password_hash=hash_password(secrets.token_urlsafe(24)),
        full_name=display_name[:120],
        role=body.role,
    )
    db.add(user)
    db.flush()
    if body.role == "patient":
        db.add(
            Patient(
                user_id=user.id,
                full_name=user.full_name,
                profile_type="ADULT_SELF",
                authority_type="SELF_OWNED",
                authority_verification_status="SELF_ASSERTED",
            )
        )
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        existing = db.query(User).filter(User.email == email_norm).first()
        if existing:
            return {"access_token": create_token(existing), "user": user_dict(db, existing), "created": False}
        raise HTTPException(409, "Could not complete Google account provisioning concurrently.")
    db.refresh(user)
    return {"access_token": create_token(user), "user": user_dict(db, user), "created": True}


@router.post("/link-google")
def link_google_account(
    body: GoogleLinkIn,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    decoded = _verify_firebase_google_id_token(body.id_token)
    email_norm = decoded["email"].strip().lower()
    firebase_uid = decoded.get("uid") or decoded.get("user_id") or decoded.get("sub")

    other_email = db.query(User).filter(User.email == email_norm).first()
    if other_email and other_email.id != user.id:
        raise HTTPException(409, "This Google e-mail is already registered to another LifeLine AI account.")
    other_linked = db.query(User).filter(User.google_email == email_norm).first()
    if other_linked and other_linked.id != user.id:
        raise HTTPException(409, "This Google e-mail is already linked to another LifeLine AI account.")

    user.google_email = email_norm
    if firebase_uid:
        user.firebase_uid = firebase_uid
    db.commit()
    db.refresh(user)
    return user_dict(db, user)


@router.get("/me")
def me(user: User = Depends(current_user), db: Session = Depends(get_db)):
    return user_dict(db, user)
