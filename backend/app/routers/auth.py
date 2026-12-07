import secrets

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import Doctor, Patient, User
from ..schemas import LoginIn, RegisterIn
from ..security import create_token, current_user, hash_password, verify_password

router = APIRouter(prefix="/auth", tags=["Authentication"])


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
    db.commit()
    return {"access_token": create_token(user), "user": user_dict(db, user)}


@router.post("/login")
def login(body: LoginIn, db: Session = Depends(get_db)):
    user = db.query(User).filter(User.email == body.email.lower()).first()
    if not user or not verify_password(body.password, user.password_hash):
        raise HTTPException(401, "Incorrect e-mail or password")
    return {"access_token": create_token(user), "user": user_dict(db, user)}


@router.get("/me")
def me(user: User = Depends(current_user), db: Session = Depends(get_db)):
    return user_dict(db, user)
