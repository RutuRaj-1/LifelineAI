"""Institutional staff directory, invitation tokens, membership lifecycle, and doctor credential governance."""
from __future__ import annotations

import hashlib
import secrets
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi import HTTPException, status
from ..db import FirestoreSession as Session, IntegrityError

from ..models import (
    Doctor,
    DoctorCredential,
    Hospital,
    HospitalDepartment,
    HospitalStaffInvitation,
    HospitalStaffMembership,
    Notification,
    User,
)
from ..schemas import (
    DoctorCredentialSubmitIn,
    StaffInvitationAcceptIn,
    StaffInvitationCreateIn,
    StaffMembershipRoleUpdateIn,
)
from ..security import hash_password
from . import institution_access_service, storage, upload_security

ALLOWED_EVIDENCE_EXTENSIONS = {".pdf", ".png", ".jpg", ".jpeg", ".webp", ".txt"}
MAX_EVIDENCE_BYTES = 15 * 1024 * 1024


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _as_utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _hash_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def _notify_user(db: Session, user_id: int | None, title: str, message: str) -> None:
    if not user_id:
        return
    db.add(Notification(user_id=user_id, title=title, message=message, channel="dashboard"))


def _notify_admins(db: Session, title: str, message: str) -> None:
    for admin in db.query(User).filter(User.role == "admin").all():
        db.add(Notification(user_id=admin.id, title=title, message=message, channel="dashboard"))


def _emit_ws_event(event_name: str, payload: dict) -> None:
    try:
        from ..events import hub
        from . import runner

        if runner._loop is not None:
            runner.spawn(hub.emit(event_name, payload))
    except Exception:  # pragma: no cover
        pass


def _count_active_admins(db: Session, hospital_id: int) -> int:
    return (
        db.query(HospitalStaffMembership)
        .filter(
            HospitalStaffMembership.hospital_id == hospital_id,
            HospitalStaffMembership.staff_role == "HOSPITAL_ADMIN",
            HospitalStaffMembership.membership_status == "ACTIVE",
        )
        .count()
    )


def _ensure_not_last_active_admin(db: Session, membership: HospitalStaffMembership, action_label: str) -> None:
    if (
        membership.staff_role == "HOSPITAL_ADMIN"
        and membership.membership_status == "ACTIVE"
        and _count_active_admins(db, membership.hospital_id) <= 1
    ):
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"Cannot {action_label} the last active HOSPITAL_ADMIN of this hospital.",
        )


def list_staff_memberships(
    db: Session,
    *,
    hospital_id: int,
    staff_role: str | None = None,
    membership_status: str | None = None,
) -> list[HospitalStaffMembership]:
    q = db.query(HospitalStaffMembership).filter(HospitalStaffMembership.hospital_id == hospital_id)
    if staff_role:
        q = q.filter(HospitalStaffMembership.staff_role == staff_role.strip().upper())
    if membership_status:
        q = q.filter(HospitalStaffMembership.membership_status == membership_status.strip().upper())
    return q.order_by(HospitalStaffMembership.created_at.asc()).all()


def list_invitations(
    db: Session,
    *,
    hospital_id: int,
    status_filter: str | None = None,
) -> list[HospitalStaffInvitation]:
    q = db.query(HospitalStaffInvitation).filter(HospitalStaffInvitation.hospital_id == hospital_id)
    if status_filter:
        q = q.filter(HospitalStaffInvitation.status == status_filter.strip().upper())
    return q.order_by(HospitalStaffInvitation.created_at.desc()).all()


def create_staff_invitation(
    db: Session,
    *,
    hospital: Hospital,
    inviter: User,
    payload: StaffInvitationCreateIn,
) -> tuple[HospitalStaffInvitation, str]:
    normalized_email = payload.email.strip().lower()
    if payload.department_id is not None:
        dept = db.get(HospitalDepartment, payload.department_id)
        if not dept or dept.hospital_id != hospital.id:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "Department does not belong to your hospital.")

    existing_user = db.query(User).filter(User.email == normalized_email).first()
    if existing_user:
        if existing_user.role == "admin":
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                "Platform administrator accounts cannot be invited as hospital staff.",
            )
        existing_active = institution_access_service.get_active_staff_membership(db, existing_user)
        if existing_active:
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                "This user already holds an active hospital staff membership.",
            )

    now = utc_now()
    existing_pending = (
        db.query(HospitalStaffInvitation)
        .filter(
            HospitalStaffInvitation.hospital_id == hospital.id,
            HospitalStaffInvitation.intended_email == normalized_email,
            HospitalStaffInvitation.status == "PENDING",
        )
        .all()
    )
    for inv in existing_pending:
        exp = _as_utc(inv.expires_at)
        if exp and exp <= now:
            inv.status = "EXPIRED"
        else:
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                "An active pending invitation already exists for this e-mail at your hospital.",
            )

    raw_token = secrets.token_urlsafe(32)
    token_hash = _hash_token(raw_token)
    expires_at = now + timedelta(hours=payload.expires_in_hours)

    invitation = HospitalStaffInvitation(
        hospital_id=hospital.id,
        intended_email=normalized_email,
        intended_user_id=existing_user.id if existing_user else None,
        staff_role=payload.staff_role,
        department_id=payload.department_id,
        token_hash=token_hash,
        status="PENDING",
        expires_at=expires_at,
        invited_by_user_id=inviter.id,
        created_at=now,
    )
    db.add(invitation)
    db.flush()

    institution_access_service.log_institution_audit(
        db,
        event_type="STAFF_INVITATION_CREATED",
        actor_user=inviter,
        hospital_id=hospital.id,
        previous_status=None,
        new_status="PENDING",
        notes=f"Invited {payload.invited_full_name.strip()} ({normalized_email}) as {payload.staff_role} (Inv #{invitation.id}).",
    )
    if existing_user:
        _notify_user(
            db,
            existing_user.id,
            "Hospital Staff Invitation",
            f"{hospital.name} invited you to join as {payload.staff_role}.",
        )
    db.commit()
    db.refresh(invitation)
    return invitation, raw_token


def accept_staff_invitation(
    db: Session,
    *,
    payload: StaffInvitationAcceptIn,
    current_user: User | None = None,
) -> tuple[HospitalStaffMembership, User, bool]:
    now = utc_now()
    token_hash = _hash_token(payload.token.strip())
    inv = (
        db.query(HospitalStaffInvitation)
        .filter(HospitalStaffInvitation.token_hash == token_hash)
        .first()
    )
    if not inv:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Invalid or unknown staff invitation token.")

    if inv.status == "REVOKED":
        raise HTTPException(status.HTTP_409_CONFLICT, "This staff invitation has been revoked.")
    if inv.status == "ACCEPTED":
        raise HTTPException(status.HTTP_409_CONFLICT, "This staff invitation has already been accepted.")
    if inv.status == "EXPIRED":
        raise HTTPException(status.HTTP_410_GONE, "This staff invitation has expired.")

    exp = _as_utc(inv.expires_at)
    if exp and exp <= now:
        inv.status = "EXPIRED"
        db.commit()
        raise HTTPException(status.HTTP_410_GONE, "This staff invitation has expired.")

    hosp = db.get(Hospital, inv.hospital_id)
    if not hosp or hosp.status != "VERIFIED" or getattr(hosp, "operational_status", "ACTIVE") != "ACTIVE":
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "Issuing hospital is not currently verified and operationally active.",
        )

    was_created = False
    existing_email_user = db.query(User).filter(User.email == inv.intended_email.lower()).first()

    if current_user is not None:
        if current_user.email.lower() != inv.intended_email.lower():
            raise HTTPException(
                status.HTTP_403_FORBIDDEN,
                "This invitation was issued to a different e-mail address than your authenticated account.",
            )
        target_user = current_user
    else:
        if existing_email_user is not None:
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                "An account already exists for this e-mail. Sign in before accepting this staff invitation.",
            )
        if not payload.password:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_ENTITY,
                "A password (minimum 8 characters) is required to register your invited staff account.",
            )
        derived_name = (payload.full_name or inv.intended_email.split("@")[0].replace(".", " ").title()).strip()
        target_user = User(
            email=inv.intended_email.lower(),
            password_hash=hash_password(payload.password),
            full_name=derived_name,
            role="doctor" if inv.staff_role == "DOCTOR" else "hospital",
            phone=payload.phone,
            hospital_id=hosp.id,
        )
        db.add(target_user)
        db.flush()
        was_created = True

    if target_user.role == "admin":
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            "Platform administrators cannot accept hospital staff invitations.",
        )

    other_active = institution_access_service.get_active_staff_membership(db, target_user)
    if other_active:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "Account already holds an active hospital staff membership.",
        )

    inv.status = "ACCEPTED"
    inv.accepted_by_user_id = target_user.id
    inv.accepted_at = now

    target_user.hospital_id = hosp.id
    if inv.staff_role == "DOCTOR":
        target_user.role = "doctor"
        doc = db.query(Doctor).filter(Doctor.user_id == target_user.id).first()
        spec = (payload.specialty or "General Medicine").strip()
        qual = (payload.qualification or "Pending Verification").strip()
        if not doc:
            doc = Doctor(
                user_id=target_user.id,
                hospital_id=hosp.id,
                department_id=inv.department_id,
                specialty=spec,
                qualification=qual,
                credential_status="PENDING_REVIEW",
                is_available=True,
            )
            db.add(doc)
        else:
            doc.hospital_id = hosp.id
            doc.department_id = inv.department_id
            doc.specialty = spec
            doc.qualification = qual
            doc.credential_status = "PENDING_REVIEW"
    else:
        target_user.role = "hospital"

    membership = HospitalStaffMembership(
        hospital_id=hosp.id,
        user_id=target_user.id,
        staff_role=inv.staff_role,
        department_id=inv.department_id,
        membership_status="ACTIVE",
        invited_by_user_id=inv.invited_by_user_id,
        activated_at=now,
        created_at=now,
        updated_at=now,
    )
    db.add(membership)
    db.flush()

    institution_access_service.log_institution_audit(
        db,
        event_type="STAFF_INVITATION_ACCEPTED",
        actor_user=target_user,
        hospital_id=hosp.id,
        previous_status="PENDING",
        new_status="ACCEPTED",
        notes=f"Invitation #{inv.id} accepted by {target_user.email} for role {inv.staff_role} (Membership #{membership.id}).",
    )
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "Concurrent conflict: invitation was already accepted or staff membership already exists.",
        ) from exc
    db.refresh(membership)
    db.refresh(target_user)

    _emit_ws_event(
        "STAFF_MEMBERSHIP_ACTIVATED",
        {
            "hospital_id": hosp.id,
            "user_id": target_user.id,
            "staff_role": inv.staff_role,
            "hospital_ids": [hosp.id],
            "user_ids": [target_user.id],
        },
    )
    return membership, target_user, was_created


def update_staff_role(
    db: Session,
    *,
    hospital: Hospital,
    membership_id: int,
    actor_user: User,
    payload: StaffMembershipRoleUpdateIn,
) -> HospitalStaffMembership:
    membership = db.get(HospitalStaffMembership, membership_id)
    if not membership or membership.hospital_id != hospital.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Staff membership not found at your hospital.")
    if membership.membership_status != "ACTIVE":
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"Only ACTIVE memberships can change roles (current: {membership.membership_status}).",
        )

    if payload.department_id is not None:
        dept = db.get(HospitalDepartment, payload.department_id)
        if not dept or dept.hospital_id != hospital.id:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "Department does not belong to your hospital.")

    if membership.staff_role == "HOSPITAL_ADMIN" and payload.staff_role != "HOSPITAL_ADMIN":
        _ensure_not_last_active_admin(db, membership, "demote")

    prev_role = membership.staff_role
    now = utc_now()
    membership.staff_role = payload.staff_role
    if payload.department_id is not None:
        membership.department_id = payload.department_id
    membership.updated_at = now

    member_user = db.get(User, membership.user_id)
    if member_user:
        if payload.staff_role == "DOCTOR":
            member_user.role = "doctor"
            doc = db.query(Doctor).filter(Doctor.user_id == member_user.id).first()
            if not doc:
                db.add(
                    Doctor(
                        user_id=member_user.id,
                        hospital_id=hospital.id,
                        department_id=membership.department_id,
                        specialty="General Medicine",
                        qualification="Pending Verification",
                        credential_status="PENDING_REVIEW",
                        is_available=True,
                    )
                )
            else:
                doc.hospital_id = hospital.id
                doc.department_id = membership.department_id
                verified_cred = (
                    db.query(DoctorCredential)
                    .filter(
                        DoctorCredential.doctor_id == doc.id,
                        DoctorCredential.hospital_id == hospital.id,
                        DoctorCredential.credential_status == "VERIFIED",
                    )
                    .first()
                )
                doc.credential_status = "VERIFIED" if verified_cred else "PENDING_REVIEW"
        else:
            member_user.role = "hospital"
        _notify_user(
            db,
            member_user.id,
            "Institutional Staff Role Updated",
            f"Your role at {hospital.name} was updated from {prev_role} to {payload.staff_role}.",
        )

    institution_access_service.log_institution_audit(
        db,
        event_type="STAFF_ROLE_UPDATED",
        actor_user=actor_user,
        hospital_id=hospital.id,
        previous_status=prev_role,
        new_status=payload.staff_role,
        notes=f"Updated user #{membership.user_id} role from {prev_role} to {payload.staff_role} (Membership #{membership.id}).",
    )
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "Concurrent conflict: staff membership state changed concurrently.",
        ) from exc
    db.refresh(membership)
    _emit_ws_event(
        "STAFF_ROLE_UPDATED",
        {
            "hospital_id": hospital.id,
            "user_id": membership.user_id,
            "staff_role": membership.staff_role,
            "hospital_ids": [hospital.id],
            "user_ids": [membership.user_id],
        },
    )
    return membership


def suspend_staff_membership(
    db: Session,
    *,
    hospital: Hospital,
    membership_id: int,
    actor_user: User,
    reason: str | None = None,
) -> HospitalStaffMembership:
    membership = db.get(HospitalStaffMembership, membership_id)
    if not membership or membership.hospital_id != hospital.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Staff membership not found at your hospital.")
    if membership.membership_status == "REVOKED":
        raise HTTPException(status.HTTP_409_CONFLICT, "Cannot suspend an already revoked membership.")
    if membership.membership_status == "SUSPENDED":
        return membership

    _ensure_not_last_active_admin(db, membership, "suspend")

    now = utc_now()
    prev = membership.membership_status
    membership.membership_status = "SUSPENDED"
    membership.suspended_at = now
    membership.status_reason = reason.strip() if reason else "Suspended by hospital administration."
    membership.updated_at = now

    institution_access_service.log_institution_audit(
        db,
        event_type="STAFF_SUSPENDED",
        actor_user=actor_user,
        hospital_id=hospital.id,
        previous_status=prev,
        new_status="SUSPENDED",
        notes=membership.status_reason,
    )
    _notify_user(
        db,
        membership.user_id,
        "Hospital Staff Access Suspended",
        f"Your staff membership at {hospital.name} has been suspended: {membership.status_reason}",
    )
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "Concurrent conflict: staff membership state changed concurrently.",
        ) from exc
    db.refresh(membership)
    _emit_ws_event(
        "STAFF_MEMBERSHIP_SUSPENDED",
        {
            "hospital_id": hospital.id,
            "user_id": membership.user_id,
            "hospital_ids": [hospital.id],
            "user_ids": [membership.user_id],
        },
    )
    return membership


def restore_staff_membership(
    db: Session,
    *,
    hospital: Hospital,
    membership_id: int,
    actor_user: User,
) -> HospitalStaffMembership:
    membership = db.get(HospitalStaffMembership, membership_id)
    if not membership or membership.hospital_id != hospital.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Staff membership not found at your hospital.")
    if membership.membership_status == "REVOKED":
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "Revoked memberships cannot be restored. Issue a new staff invitation instead.",
        )
    if membership.membership_status == "ACTIVE":
        return membership

    member_user = db.get(User, membership.user_id)
    if member_user:
        other_active = institution_access_service.get_active_staff_membership(db, member_user)
        if other_active and other_active.id != membership.id:
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                "User holds an active membership at another hospital.",
            )

    prev = membership.membership_status
    membership.membership_status = "ACTIVE"
    membership.suspended_at = None
    membership.status_reason = None
    membership.updated_at = utc_now()

    institution_access_service.log_institution_audit(
        db,
        event_type="STAFF_RESTORED",
        actor_user=actor_user,
        hospital_id=hospital.id,
        previous_status=prev,
        new_status="ACTIVE",
        notes=f"Restored staff membership for user #{membership.user_id}.",
    )
    _notify_user(
        db,
        membership.user_id,
        "Hospital Staff Access Restored",
        f"Your staff membership at {hospital.name} is now ACTIVE.",
    )
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "Concurrent conflict: staff membership state changed concurrently.",
        ) from exc
    db.refresh(membership)
    _emit_ws_event(
        "STAFF_MEMBERSHIP_RESTORED",
        {
            "hospital_id": hospital.id,
            "user_id": membership.user_id,
            "hospital_ids": [hospital.id],
            "user_ids": [membership.user_id],
        },
    )
    return membership


def revoke_staff_membership(
    db: Session,
    *,
    hospital: Hospital,
    membership_id: int,
    actor_user: User,
    reason: str | None = None,
) -> HospitalStaffMembership:
    membership = db.get(HospitalStaffMembership, membership_id)
    if not membership or membership.hospital_id != hospital.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Staff membership not found at your hospital.")
    if membership.membership_status == "REVOKED":
        return membership

    _ensure_not_last_active_admin(db, membership, "revoke")

    now = utc_now()
    prev = membership.membership_status
    membership.membership_status = "REVOKED"
    membership.revoked_at = now
    membership.status_reason = reason.strip() if reason else "Revoked by hospital administration."
    membership.updated_at = now

    member_user = db.get(User, membership.user_id)
    if member_user and member_user.hospital_id == hospital.id:
        member_user.hospital_id = None

    institution_access_service.log_institution_audit(
        db,
        event_type="STAFF_REVOKED",
        actor_user=actor_user,
        hospital_id=hospital.id,
        previous_status=prev,
        new_status="REVOKED",
        notes=membership.status_reason,
    )
    _notify_user(
        db,
        membership.user_id,
        "Hospital Staff Access Revoked",
        f"Your staff membership at {hospital.name} has been revoked: {membership.status_reason}",
    )
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "Concurrent conflict: staff membership state changed concurrently.",
        ) from exc
    db.refresh(membership)
    _emit_ws_event(
        "STAFF_MEMBERSHIP_REVOKED",
        {
            "hospital_id": hospital.id,
            "user_id": membership.user_id,
            "hospital_ids": [hospital.id],
            "user_ids": [membership.user_id],
        },
    )
    return membership


def revoke_invitation(
    db: Session,
    *,
    hospital: Hospital,
    invitation_id: int,
    actor_user: User,
) -> HospitalStaffInvitation:
    inv = db.get(HospitalStaffInvitation, invitation_id)
    if not inv or inv.hospital_id != hospital.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Staff invitation not found at your hospital.")
    if inv.status != "PENDING":
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"Only PENDING invitations can be revoked (current: {inv.status}).",
        )
    inv.status = "REVOKED"
    inv.revoked_at = utc_now()
    institution_access_service.log_institution_audit(
        db,
        event_type="STAFF_INVITATION_REVOKED",
        actor_user=actor_user,
        hospital_id=hospital.id,
        previous_status="PENDING",
        new_status="REVOKED",
        notes=f"Revoked invitation #{inv.id} for {inv.intended_email}.",
    )
    db.commit()
    db.refresh(inv)
    return inv


# --- Doctor Credential Submission & Verification ---


def submit_doctor_credential(
    db: Session,
    *,
    doctor_user: User,
    payload: DoctorCredentialSubmitIn,
    evidence_bytes: bytes | None = None,
    evidence_filename: str | None = None,
    evidence_mime_type: str | None = None,
) -> DoctorCredential:
    if doctor_user.role != "doctor":
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Doctor account role is required to submit clinical credentials.")

    membership = institution_access_service.get_active_staff_membership(db, doctor_user)
    if not membership or membership.staff_role != "DOCTOR":
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            "Active DOCTOR hospital staff membership is required before submitting clinical credentials.",
        )

    doc = db.query(Doctor).filter(Doctor.user_id == doctor_user.id).first()
    if not doc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Doctor affiliation profile not found.")
    if doc.hospital_id != membership.hospital_id:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Doctor affiliation mismatch with active hospital membership.")

    hosp = db.get(Hospital, doc.hospital_id)
    if not hosp or hosp.status != "VERIFIED" or getattr(hosp, "operational_status", "ACTIVE") != "ACTIVE":
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Affiliated hospital is not verified and active.")

    if payload.department_id is not None:
        dept = db.get(HospitalDepartment, payload.department_id)
        if not dept or dept.hospital_id != hosp.id:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "Department does not belong to your affiliated hospital.")

    rel_evidence_ref = None
    saved_filename = None
    if evidence_bytes is not None:
        if len(evidence_bytes) == 0:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "Uploaded credential evidence file cannot be empty.")
        ext = upload_security.validate_document_upload(
            evidence_filename,
            evidence_bytes,
            ALLOWED_EVIDENCE_EXTENSIONS,
            max_bytes=MAX_EVIDENCE_BYTES,
            ext_error_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
        )
        _, rel_evidence_ref = storage.save_doctor_credential_evidence(doc.id, evidence_filename or f"evidence{ext}", evidence_bytes)
        saved_filename = evidence_filename or f"credential{ext}"

    now = utc_now()
    cred = DoctorCredential(
        doctor_id=doc.id,
        hospital_id=hosp.id,
        registration_reference=payload.medical_registration_number.strip(),
        registration_authority=payload.issuing_council_or_authority.strip(),
        documented_specialty=payload.specialty.strip(),
        documented_qualification=payload.qualification.strip(),
        evidence_reference=rel_evidence_ref,
        evidence_filename=saved_filename,
        credential_status="PENDING_REVIEW",
        submitted_by_user_id=doctor_user.id,
        review_notes=payload.notes,
        created_at=now,
        updated_at=now,
    )
    db.add(cred)
    db.flush()

    doc.specialty = cred.documented_specialty
    doc.qualification = cred.documented_qualification
    doc.registration_reference = cred.registration_reference
    doc.registration_authority = cred.registration_authority
    if payload.department_id is not None:
        doc.department_id = payload.department_id
    doc.credential_status = "PENDING_REVIEW"

    institution_access_service.log_institution_audit(
        db,
        event_type="DOCTOR_CREDENTIAL_SUBMITTED",
        actor_user=doctor_user,
        hospital_id=hosp.id,
        previous_status=None,
        new_status="PENDING_REVIEW",
        notes=f"Dr. {doctor_user.full_name} submitted registration {cred.registration_reference} (Credential #{cred.id}).",
    )
    _notify_admins(
        db,
        "Doctor Clinical Credential Review",
        f"Dr. {doctor_user.full_name} ({hosp.name}) submitted medical credentials for verification.",
    )
    db.commit()
    db.refresh(cred)
    _emit_ws_event(
        "DOCTOR_CREDENTIAL_SUBMITTED",
        {
            "credential_id": cred.id,
            "doctor_id": doc.id,
            "hospital_id": hosp.id,
            "roles": ["admin"],
            "hospital_ids": [hosp.id],
            "user_ids": [doctor_user.id],
        },
    )
    return cred


def review_doctor_credential(
    db: Session,
    *,
    credential_id: int,
    admin_user: User,
    action: str,
    notes: str | None = None,
) -> DoctorCredential:
    if admin_user.role != "admin":
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Platform administrator role is required.")

    cred = db.get(DoctorCredential, credential_id)
    if not cred or not cred.doctor:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Doctor credential submission not found.")

    doc = cred.doctor
    if doc.user_id == admin_user.id:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Conflict of interest: cannot verify your own credentials.")

    norm_action = action.strip().upper()
    prev_status = cred.credential_status
    now = utc_now()

    if norm_action == "START_REVIEW":
        if cred.credential_status != "PENDING_REVIEW":
            raise HTTPException(status.HTTP_409_CONFLICT, f"Cannot start review from status '{cred.credential_status}'.")
        cred.credential_status = "UNDER_REVIEW"
        doc.credential_status = "UNDER_REVIEW"
        event_type = "DOCTOR_CREDENTIAL_REVIEW_STARTED"
    elif norm_action == "VERIFY":
        if cred.credential_status == "VERIFIED":
            return cred
        if cred.credential_status not in ("PENDING_REVIEW", "UNDER_REVIEW"):
            raise HTTPException(status.HTTP_409_CONFLICT, f"Cannot verify credential from status '{cred.credential_status}'.")
        cred.credential_status = "VERIFIED"
        doc.credential_status = "VERIFIED"
        event_type = "DOCTOR_CREDENTIAL_VERIFIED"
    elif norm_action == "REJECT":
        if not notes or not notes.strip():
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Rejection notes are required.")
        if cred.credential_status not in ("PENDING_REVIEW", "UNDER_REVIEW"):
            raise HTTPException(status.HTTP_409_CONFLICT, f"Cannot reject credential from status '{cred.credential_status}'.")
        cred.credential_status = "REJECTED"
        cred.rejection_reason = notes.strip()
        doc.credential_status = "REJECTED"
        event_type = "DOCTOR_CREDENTIAL_REJECTED"
    elif norm_action == "SUSPEND":
        if not notes or not notes.strip():
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Suspension reason is required.")
        if cred.credential_status == "SUSPENDED":
            return cred
        cred.credential_status = "SUSPENDED"
        doc.credential_status = "SUSPENDED"
        event_type = "DOCTOR_CREDENTIAL_SUSPENDED"
    elif norm_action == "EXPIRE":
        cred.credential_status = "EXPIRED"
        doc.credential_status = "EXPIRED"
        event_type = "DOCTOR_CREDENTIAL_EXPIRED"
    else:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, f"Unsupported credential action '{action}'.")

    cred.reviewed_by_user_id = admin_user.id
    cred.reviewed_at = now
    cred.review_notes = notes.strip() if notes else cred.review_notes
    cred.updated_at = now

    institution_access_service.log_institution_audit(
        db,
        event_type=event_type,
        actor_user=admin_user,
        hospital_id=cred.hospital_id,
        previous_status=prev_status,
        new_status=cred.credential_status,
        notes=f"Credential #{cred.id} (Doctor #{doc.id}): {notes or event_type}",
    )
    _notify_user(
        db,
        doc.user_id,
        f"Doctor Credential {cred.credential_status}",
        f"Your clinical credential verification status is now {cred.credential_status}." + (f" Notes: {notes.strip()}" if notes else ""),
    )
    db.commit()
    db.refresh(cred)
    _emit_ws_event(
        "DOCTOR_CREDENTIAL_UPDATED",
        {
            "credential_id": cred.id,
            "doctor_id": doc.id,
            "hospital_id": cred.hospital_id,
            "status": cred.credential_status,
            "roles": ["admin"],
            "hospital_ids": [cred.hospital_id],
            "user_ids": [doc.user_id],
        },
    )
    return cred


def get_doctor_credential_for_actor(
    db: Session,
    *,
    credential_id: int,
    user: User,
) -> DoctorCredential:
    cred = db.get(DoctorCredential, credential_id)
    if not cred or not cred.doctor:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Doctor credential record not found.")
    if user.role == "admin" or cred.doctor.user_id == user.id:
        return cred
    membership = institution_access_service.get_active_staff_membership(db, user)
    if membership and membership.hospital_id == cred.hospital_id and membership.staff_role == "HOSPITAL_ADMIN":
        return cred
    raise HTTPException(status.HTTP_403_FORBIDDEN, "Not authorized to access this doctor credential record.")
