"""Household Workspace, Individual Health Identity, Invitations & Caregiver Delegation Service (Prompt 03)."""
from datetime import datetime, timedelta, timezone
import hashlib
import secrets
from fastapi import HTTPException, status
from ..sqlalchemy_compat import or_
from ..sqlalchemy_compat import IntegrityError
from ..db import FirestoreSession as Session

from ..events import hub
from ..models import (
    AccessAuditEvent,
    CaregiverRelationship,
    ConsentRecord,
    Household,
    HouseholdAccountMembership,
    HouseholdInvitation,
    HouseholdMember,
    Patient,
    PatientAccessGrant,
    User,
)
from . import access_service, runner


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _as_utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)


def _hash_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def _broadcast_household_event(
    event_type: str,
    household_id: int,
    *,
    patient_id: int | None = None,
    recipient_user_ids: list[int] | None = None,
    extra: dict | None = None,
) -> None:
    """Publishes non-PHI structural household/delegation events post-commit."""
    try:
        info = {
            "household_id": household_id,
            "patient_id": patient_id,
            "recipient_user_ids": recipient_user_ids or [],
        }
        runner.spawn(hub.emit(event_type, info, **(extra or {})))
    except Exception:  # pragma: no cover
        pass


def _active_account_membership(db: Session, household_id: int, user_id: int) -> HouseholdAccountMembership | None:
    return (
        db.query(HouseholdAccountMembership)
        .filter(
            HouseholdAccountMembership.household_id == household_id,
            HouseholdAccountMembership.user_id == user_id,
            HouseholdAccountMembership.status == "ACTIVE",
        )
        .first()
    )


def _household_account_user_ids(db: Session, household_id: int) -> list[int]:
    rows = (
        db.query(HouseholdAccountMembership.user_id)
        .filter(
            HouseholdAccountMembership.household_id == household_id,
            HouseholdAccountMembership.status == "ACTIVE",
        )
        .all()
    )
    return [uid for (uid,) in rows]


def _require_household(db: Session, household_id: int) -> Household:
    h = db.get(Household, household_id)
    if not h:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Household not found.")
    return h


def _require_active_member(db: Session, household_id: int, user: User) -> HouseholdAccountMembership:
    m = _active_account_membership(db, household_id, user.id)
    if not m:
        access_service.log_access_audit(
            db,
            user.id,
            "HOUSEHOLD_ACCESS_DENIED",
            household_id=household_id,
            outcome="DENIED",
            entity_type="household",
            entity_id=household_id,
            detail="User is not an active member of this household",
        )
        db.commit()
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Access denied: You are not an active member of this household.")
    return m


def _require_owner(db: Session, household_id: int, user: User) -> HouseholdAccountMembership:
    m = _require_active_member(db, household_id, user)
    if m.household_role != "OWNER":
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Only a household owner can perform this workspace action.")
    return m


def _validate_scopes(scopes: list[str]) -> list[str]:
    clean = list(dict.fromkeys(s.strip().upper() for s in scopes if s and s.strip()))
    if not clean:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "At least one permission scope must be specified.")
    invalid = [s for s in clean if s not in access_service.IMPLEMENTED_SCOPES]
    if invalid:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            f"Unsupported or deferred permission scope(s): {', '.join(invalid)}.",
        )
    return clean


# ==============================================================================
# 1. Households & Workspace Membership
# ==============================================================================

def create_household(
    db: Session,
    user: User,
    name: str,
    *,
    include_self_profile: bool = True,
    relationship_label: str = "SELF",
) -> Household:
    existing_membership = (
        db.query(HouseholdAccountMembership)
        .filter(
            HouseholdAccountMembership.user_id == user.id,
            HouseholdAccountMembership.status == "ACTIVE",
        )
        .first()
    )
    if existing_membership:
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            "You already belong to a household and cannot create another household.",
        )

    now = utc_now()
    h = Household(
        name=name.strip(),
        created_by_user_id=user.id,
        status="ACTIVE",
        created_at=now,
        updated_at=now,
    )
    db.add(h)
    db.flush()

    db.add(
        HouseholdAccountMembership(
            household_id=h.id,
            user_id=user.id,
            household_role="OWNER",
            status="ACTIVE",
            joined_at=now,
            updated_at=now,
        )
    )

    own_patient = db.query(Patient).filter(Patient.user_id == user.id).first()
    if include_self_profile and own_patient:
        db.add(
            HouseholdMember(
                household_id=h.id,
                patient_id=own_patient.id,
                relationship_label=relationship_label or "SELF",
                membership_type="SELF_MANAGED",
                membership_status="ACTIVE",
                invited_by_user_id=user.id,
                joined_at=now,
                created_at=now,
            )
        )

    access_service.log_access_audit(
        db,
        user.id,
        "HOUSEHOLD_CREATED",
        household_id=h.id,
        outcome="ALLOWED",
        entity_type="household",
        entity_id=h.id,
        detail=f"Household '{h.name}' created",
    )
    db.commit()
    db.refresh(h)
    _broadcast_household_event("HOUSEHOLD_CREATED", h.id, recipient_user_ids=[user.id])
    return h


def list_user_households(db: Session, user: User) -> list[Household]:
    hh_ids = [
        m.household_id
        for m in db.query(HouseholdAccountMembership)
        .filter(
            HouseholdAccountMembership.user_id == user.id,
            HouseholdAccountMembership.status == "ACTIVE",
        )
        .all()
    ]
    if not hh_ids:
        return []
    return (
        db.query(Household)
        .filter(Household.id.in_(hh_ids))
        .order_by(Household.created_at.desc())
        .all()
    )


def update_household(db: Session, household_id: int, user: User, *, name: str | None = None, status_val: str | None = None) -> Household:
    h = _require_household(db, household_id)
    _require_owner(db, household_id, user)
    now = utc_now()
    if name is not None:
        h.name = name.strip()
    if status_val == "ARCHIVED" and h.status != "ARCHIVED":
        h.status = "ARCHIVED"
        h.archived_at = now
        access_service.log_access_audit(
            db,
            user.id,
            "HOUSEHOLD_ARCHIVED",
            household_id=h.id,
            outcome="ALLOWED",
            entity_type="household",
            entity_id=h.id,
            detail="Household archived (member health histories preserved)",
        )
    h.updated_at = now
    db.commit()
    db.refresh(h)
    return h


def add_self_member_to_household(
    db: Session,
    household_id: int,
    user: User,
    relationship_label: str = "SELF",
) -> HouseholdMember:
    h = _require_household(db, household_id)
    if h.status == "ARCHIVED":
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Cannot add members to an archived household.")
    _require_active_member(db, household_id, user)

    patient = db.query(Patient).filter(Patient.user_id == user.id).first()
    if not patient:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No self health profile exists for this account yet.")

    existing = (
        db.query(HouseholdMember)
        .filter(
            HouseholdMember.household_id == household_id,
            HouseholdMember.patient_id == patient.id,
            HouseholdMember.membership_status == "ACTIVE",
        )
        .first()
    )
    if existing:
        raise HTTPException(status.HTTP_409_CONFLICT, "This health profile is already an active member of this household.")

    now = utc_now()
    member = HouseholdMember(
        household_id=household_id,
        patient_id=patient.id,
        relationship_label=relationship_label or "SELF",
        membership_type="SELF_MANAGED",
        membership_status="ACTIVE",
        invited_by_user_id=user.id,
        joined_at=now,
        created_at=now,
    )
    db.add(member)
    access_service.log_access_audit(
        db,
        user.id,
        "HOUSEHOLD_MEMBER_JOINED",
        patient_id=patient.id,
        household_id=household_id,
        outcome="ALLOWED",
        entity_type="household_member",
        detail="Attached own canonical profile to household",
    )
    db.commit()
    db.refresh(member)
    _broadcast_household_event(
        "HOUSEHOLD_MEMBER_JOINED",
        household_id,
        patient_id=patient.id,
        recipient_user_ids=_household_account_user_ids(db, household_id),
    )
    return member


def remove_household_member(db: Session, household_id: int, member_id: int, acting_user: User) -> HouseholdMember:
    _require_household(db, household_id)
    acting_membership = _require_active_member(db, household_id, acting_user)

    member = db.get(HouseholdMember, member_id)
    if not member or member.household_id != household_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Household member not found.")
    if member.membership_status == "REMOVED":
        return member

    target_patient = member.patient
    is_self_removal = bool(target_patient and target_patient.user_id == acting_user.id)
    if not is_self_removal and acting_membership.household_role != "OWNER":
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Only the household owner or the member themselves can remove this membership.")

    now = utc_now()
    member.membership_status = "REMOVED"
    member.removed_at = now

    if target_patient and target_patient.user_id:
        acc = _active_account_membership(db, household_id, target_patient.user_id)
        if acc:
            if acc.household_role == "OWNER":
                other_owners = (
                    db.query(HouseholdAccountMembership)
                    .filter(
                        HouseholdAccountMembership.household_id == household_id,
                        HouseholdAccountMembership.status == "ACTIVE",
                        HouseholdAccountMembership.household_role == "OWNER",
                        HouseholdAccountMembership.user_id != acc.user_id,
                    )
                    .count()
                )
                other_members = (
                    db.query(HouseholdAccountMembership)
                    .filter(
                        HouseholdAccountMembership.household_id == household_id,
                        HouseholdAccountMembership.status == "ACTIVE",
                        HouseholdAccountMembership.user_id != acc.user_id,
                    )
                    .count()
                )
                if other_owners == 0 and other_members > 0:
                    raise HTTPException(
                        status.HTTP_409_CONFLICT,
                        "Transfer household ownership before removing the sole owner while other members remain.",
                    )
            acc.status = "REMOVED" if not is_self_removal else "LEFT"
            acc.removed_at = now

    recipients = _household_account_user_ids(db, household_id)
    access_service.log_access_audit(
        db,
        acting_user.id,
        "HOUSEHOLD_MEMBER_REMOVED",
        patient_id=member.patient_id,
        household_id=household_id,
        outcome="ALLOWED",
        entity_type="household_member",
        entity_id=member.id,
        detail="Removed membership without altering canonical Patient medical records",
    )
    db.commit()
    db.refresh(member)
    _broadcast_household_event(
        "HOUSEHOLD_MEMBER_REMOVED",
        household_id,
        patient_id=member.patient_id,
        recipient_user_ids=recipients,
    )
    return member


def transfer_household_ownership(db: Session, household_id: int, new_owner_user_id: int, acting_user: User) -> HouseholdAccountMembership:
    _require_household(db, household_id)
    curr = _require_owner(db, household_id, acting_user)
    target = _active_account_membership(db, household_id, new_owner_user_id)
    if not target:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Target user is not an active member of this household.")
    target.household_role = "OWNER"
    if target.user_id != curr.user_id:
        curr.household_role = "MEMBER"
    access_service.log_access_audit(
        db,
        acting_user.id,
        "HOUSEHOLD_OWNERSHIP_TRANSFERRED",
        household_id=household_id,
        outcome="ALLOWED",
        entity_type="household",
        entity_id=household_id,
        detail=f"Transferred workspace ownership to user #{new_owner_user_id}",
    )
    db.commit()
    db.refresh(target)
    return target


# ==============================================================================
# 2. Individual Health Identities (Self Profile & Dependent Profiles)
# ==============================================================================

def create_self_health_profile(
    db: Session,
    user: User,
    *,
    full_name: str | None = None,
    phone: str | None = None,
    dob: str | None = None,
    gender: str | None = None,
    blood_group: str | None = None,
    address: str | None = None,
    consent_ai_summary: bool = True,
) -> Patient:
    existing = db.query(Patient).filter(Patient.user_id == user.id).first()
    if existing:
        raise HTTPException(status.HTTP_409_CONFLICT, "This account already owns an individual health profile.")

    now = utc_now()
    if full_name and full_name.strip():
        user.full_name = full_name.strip()
    if phone is not None:
        user.phone = phone

    patient = Patient(
        user_id=user.id,
        full_name=user.full_name,
        phone=user.phone,
        dob=dob,
        gender=gender,
        blood_group=blood_group,
        address=address,
        consent_ai_summary=consent_ai_summary,
        profile_type="ADULT_SELF",
        authority_type="SELF_OWNED",
        authority_verification_status="SELF_ASSERTED",
        created_at=now,
        updated_at=now,
    )
    db.add(patient)
    db.flush()

    db.add(
        ConsentRecord(
            patient_id=patient.id,
            actor_user_id=user.id,
            grantee_user_id=user.id,
            consent_type="SELF_PROFILE_CREATION",
            action="ACKNOWLEDGED",
            recorded_at=now,
            purpose="Created canonical individual self-owned health identity",
        )
    )
    access_service.log_access_audit(
        db,
        user.id,
        "SELF_HEALTH_PROFILE_CREATED",
        patient_id=patient.id,
        outcome="ALLOWED",
        entity_type="patient",
        entity_id=patient.id,
    )

    # Auto-link new self profile to any active household membership the user already holds
    active_hh_mems = (
        db.query(HouseholdAccountMembership)
        .filter(
            HouseholdAccountMembership.user_id == user.id,
            HouseholdAccountMembership.status == "ACTIVE",
        )
        .all()
    )
    for acc_m in active_hh_mems:
        existing_hm = (
            db.query(HouseholdMember)
            .filter(
                HouseholdMember.household_id == acc_m.household_id,
                HouseholdMember.patient_id == patient.id,
                HouseholdMember.membership_status == "ACTIVE",
            )
            .first()
        )
        if not existing_hm:
            db.add(
                HouseholdMember(
                    household_id=acc_m.household_id,
                    patient_id=patient.id,
                    relationship_label="SELF" if acc_m.household_role == "OWNER" else "OTHER",
                    membership_type="SELF_MANAGED",
                    membership_status="ACTIVE",
                    invited_by_user_id=user.id,
                    joined_at=now,
                    created_at=now,
                )
            )

    db.commit()
    db.refresh(patient)
    return patient


def initialize_member_health_profile(
    db: Session,
    household_id: int,
    target_user_id: int,
    acting_user: User,
) -> tuple[Patient, HouseholdMember]:
    """Allows the Household OWNER to initialize & link a personal health profile for a joined family account."""
    h = _require_household(db, household_id)
    if h.status == "ARCHIVED":
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Cannot initialize profiles in an archived household.")
    _require_owner(db, household_id, acting_user)

    target_acc = _active_account_membership(db, household_id, target_user_id)
    if not target_acc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Target user is not an active member of this household.")

    target_user = db.get(User, target_user_id)
    if not target_user:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Target user account not found.")

    now = utc_now()
    patient = db.query(Patient).filter(Patient.user_id == target_user.id).first()
    if not patient:
        patient = Patient(
            user_id=target_user.id,
            full_name=target_user.full_name,
            phone=target_user.phone,
            consent_ai_summary=True,
            profile_type="ADULT_SELF",
            authority_type="SELF_OWNED",
            authority_verification_status="SELF_ASSERTED",
            created_at=now,
            updated_at=now,
        )
        db.add(patient)
        db.flush()

    member = (
        db.query(HouseholdMember)
        .filter(
            HouseholdMember.household_id == household_id,
            HouseholdMember.patient_id == patient.id,
            HouseholdMember.membership_status == "ACTIVE",
        )
        .first()
    )
    if not member:
        member = HouseholdMember(
            household_id=household_id,
            patient_id=patient.id,
            relationship_label="SELF" if target_acc.household_role == "OWNER" else "OTHER",
            membership_type="SELF_MANAGED",
            membership_status="ACTIVE",
            invited_by_user_id=acting_user.id,
            joined_at=now,
            created_at=now,
        )
        db.add(member)
        db.flush()

    access_service.log_access_audit(
        db,
        acting_user.id,
        "HOUSEHOLD_OWNER_INITIALIZED_MEMBER_PROFILE",
        patient_id=patient.id,
        household_id=household_id,
        outcome="ALLOWED",
        entity_type="patient",
        entity_id=patient.id,
        detail=f"Household owner initialized/linked health profile for user #{target_user.id}",
    )
    db.commit()
    db.refresh(patient)
    db.refresh(member)
    _broadcast_household_event(
        "HOUSEHOLD_MEMBER_JOINED",
        household_id,
        patient_id=patient.id,
        recipient_user_ids=_household_account_user_ids(db, household_id),
    )
    return patient, member


def create_dependent_profile(
    db: Session,
    household_id: int,
    acting_user: User,
    *,
    full_name: str,
    relationship_label: str,
    profile_type: str = "DEPENDENT",
    authority_type: str = "PARENT_GUARDIAN",
    acknowledge_authority: bool = False,
    dob: str | None = None,
    gender: str | None = None,
    blood_group: str | None = None,
    phone: str | None = None,
    address: str | None = None,
    known_conditions: str | None = None,
    known_allergies: str | None = None,
    current_medications: str | None = None,
    consent_ai_summary: bool = True,
) -> tuple[Patient, HouseholdMember]:
    h = _require_household(db, household_id)
    if h.status == "ARCHIVED":
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Cannot create dependents in an archived household.")
    _require_owner(db, household_id, acting_user)

    if not acknowledge_authority:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "Explicit acknowledgement of representative/caregiving authority is required to create a dependent profile.",
        )

    now = utc_now()
    patient = Patient(
        user_id=None,
        full_name=full_name.strip(),
        phone=phone,
        dob=dob,
        gender=gender,
        blood_group=blood_group,
        address=address,
        known_conditions=known_conditions,
        known_allergies=known_allergies,
        current_medications=current_medications,
        consent_ai_summary=consent_ai_summary,
        profile_type=profile_type,
        managed_by_user_id=acting_user.id,
        authority_type=authority_type,
        authority_verification_status="UNVERIFIED_DECLARATION",
        created_at=now,
        updated_at=now,
    )
    db.add(patient)
    db.flush()

    member = HouseholdMember(
        household_id=household_id,
        patient_id=patient.id,
        relationship_label=relationship_label,
        membership_type="DEPENDENT_MANAGED",
        membership_status="ACTIVE",
        invited_by_user_id=acting_user.id,
        joined_at=now,
        created_at=now,
    )
    db.add(member)

    rel = CaregiverRelationship(
        patient_id=patient.id,
        caregiver_user_id=acting_user.id,
        relationship_type=relationship_label,
        status="ACTIVE",
        authority_type="REPRESENTATIVE_MANAGED",
        requested_by_user_id=acting_user.id,
        accepted_by_user_id=acting_user.id,
        requested_scopes=list(access_service.IMPLEMENTED_SCOPES),
        request_notes="Initial dependent profile representative manager authorization",
        created_at=now,
        approved_at=now,
    )
    db.add(rel)
    db.flush()

    for scope in access_service.IMPLEMENTED_SCOPES:
        grant = PatientAccessGrant(
            patient_id=patient.id,
            grantee_user_id=acting_user.id,
            caregiver_relationship_id=rel.id,
            granted_by_user_id=acting_user.id,
            scope=scope,
            status="ACTIVE",
            valid_from=now,
            created_at=now,
            updated_at=now,
        )
        db.add(grant)
        db.flush()
        db.add(
            ConsentRecord(
                patient_id=patient.id,
                actor_user_id=acting_user.id,
                grantee_user_id=acting_user.id,
                access_grant_id=grant.id,
                consent_type="DEPENDENT_AUTHORITY",
                action="GRANTED",
                recorded_at=now,
                purpose=f"Representative manager declaration ({authority_type}; prototype unverified legal authority)",
            )
        )

    access_service.log_access_audit(
        db,
        acting_user.id,
        "DEPENDENT_PROFILE_CREATED",
        patient_id=patient.id,
        household_id=household_id,
        outcome="ALLOWED",
        entity_type="patient",
        entity_id=patient.id,
        detail=f"Created {profile_type} profile with unverified authority declaration",
    )
    db.commit()
    db.refresh(patient)
    db.refresh(member)

    _broadcast_household_event(
        "HOUSEHOLD_MEMBER_JOINED",
        household_id,
        patient_id=patient.id,
        recipient_user_ids=_household_account_user_ids(db, household_id),
    )
    return patient, member


# ==============================================================================
# 3. Single-Use Expiring Invitations
# ==============================================================================

def create_invitation(
    db: Session,
    household_id: int,
    acting_user: User,
    *,
    invited_email: str | None = None,
    reusable: bool = False,
    intended_membership_role: str = "MEMBER",
    relationship_label: str = "OTHER",
    expires_in_hours: int = 72,
) -> tuple[HouseholdInvitation, str]:
    h = _require_household(db, household_id)
    if h.status == "ARCHIVED":
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Cannot invite members to an archived household.")
    _require_owner(db, household_id, acting_user)

    email_norm = invited_email.strip().lower() if (invited_email and invited_email.strip()) else None
    intended_user = db.query(User).filter(User.email == email_norm).first() if email_norm else None

    if intended_user and _active_account_membership(db, household_id, intended_user.id):
        raise HTTPException(status.HTTP_409_CONFLICT, "Invited user is already an active member of this household.")

    raw_token = secrets.token_urlsafe(32)
    token_hash = _hash_token(raw_token)
    now = utc_now()

    inv = HouseholdInvitation(
        household_id=household_id,
        invited_email=email_norm,
        intended_user_id=intended_user.id if intended_user else None,
        reusable=bool(reusable),
        accepted_count=0,
        token_hash=token_hash,
        invited_by_user_id=acting_user.id,
        intended_membership_role=intended_membership_role,
        relationship_label=relationship_label,
        status="PENDING",
        expires_at=now + timedelta(hours=expires_in_hours),
        created_at=now,
    )
    db.add(inv)
    db.flush()

    access_service.log_access_audit(
        db,
        acting_user.id,
        "HOUSEHOLD_INVITATION_CREATED",
        household_id=household_id,
        outcome="ALLOWED",
        entity_type="household_invitation",
        entity_id=inv.id,
        detail=f"Invitation issued for role {intended_membership_role}",
    )
    db.commit()
    db.refresh(inv)
    return inv, raw_token


def expire_stale_invitations(db: Session, household_id: int | None = None) -> int:
    now = utc_now()
    q = db.query(HouseholdInvitation).filter(
        HouseholdInvitation.status == "PENDING",
        HouseholdInvitation.expires_at <= now,
    )
    if household_id is not None:
        q = q.filter(HouseholdInvitation.household_id == household_id)
    stale = q.all()
    if not stale:
        return 0
    for inv in stale:
        inv.status = "EXPIRED"
    db.commit()
    return len(stale)


def _lookup_invitation_by_token(db: Session, raw_token: str) -> HouseholdInvitation:
    inv = db.query(HouseholdInvitation).filter(HouseholdInvitation.token_hash == _hash_token(raw_token)).first()
    if not inv:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Invitation token is invalid.")
    return inv


def accept_invitation(
    db: Session,
    raw_token: str,
    accepting_user: User,
    *,
    attach_self_profile: bool = True,
    relationship_label: str | None = None,
) -> tuple[HouseholdInvitation, HouseholdAccountMembership]:
    inv = _lookup_invitation_by_token(db, raw_token)
    now = utc_now()

    if inv.status == "ACCEPTED":
        raise HTTPException(status.HTTP_409_CONFLICT, "Invitation has already been accepted and cannot be reused.")
    if inv.status == "REVOKED":
        raise HTTPException(status.HTTP_410_GONE, "Invitation has been revoked.")
    if inv.status == "DECLINED":
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Invitation has been declined.")
    if inv.status == "EXPIRED" or _as_utc(inv.expires_at) <= now:
        inv.status = "EXPIRED"
        db.commit()
        raise HTTPException(status.HTTP_410_GONE, "Invitation has expired.")

    # Intended recipient verification (skipped for email-free open share tokens)
    if inv.invited_email and accepting_user.email.lower() != inv.invited_email.lower():
        access_service.log_access_audit(
            db,
            accepting_user.id,
            "HOUSEHOLD_INVITATION_ACCEPT_DENIED",
            household_id=inv.household_id,
            outcome="DENIED",
            entity_type="household_invitation",
            entity_id=inv.id,
            detail="Invitation recipient mismatch",
        )
        db.commit()
        raise HTTPException(status.HTTP_403_FORBIDDEN, "This invitation is bound to a different recipient e-mail address.")
    if inv.intended_user_id is not None and inv.intended_user_id != accepting_user.id:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "This invitation is bound to a different user account.")

    h = _require_household(db, inv.household_id)
    if h.status == "ARCHIVED":
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Cannot join an archived household.")

    any_active_membership = (
        db.query(HouseholdAccountMembership)
        .filter(
            HouseholdAccountMembership.user_id == accepting_user.id,
            HouseholdAccountMembership.status == "ACTIVE",
        )
        .first()
    )
    if any_active_membership:
        if any_active_membership.household_id == inv.household_id:
            raise HTTPException(status.HTTP_409_CONFLICT, "You are already an active member of this household.")
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "You already belong to a household and cannot join multiple households.",
        )

    existing_acc = None
    is_reusable = bool(getattr(inv, "reusable", False))
    if is_reusable:
        inv.accepted_at = now
        inv.accepted_count = int(getattr(inv, "accepted_count", 0) or 0) + 1
    else:
        # Atomic single-use update under PENDING check
        updated_count = (
            db.query(HouseholdInvitation)
            .filter(
                HouseholdInvitation.id == inv.id,
                HouseholdInvitation.status == "PENDING",
            )
            .update({"status": "ACCEPTED", "accepted_at": now, "accepted_count": 1}, synchronize_session=False)
        )
        if updated_count != 1:
            db.rollback()
            raise HTTPException(status.HTTP_409_CONFLICT, "Invitation could not be accepted concurrently.")

    try:
        acc = existing_acc
        if not acc:
            acc = HouseholdAccountMembership(
                household_id=inv.household_id,
                user_id=accepting_user.id,
                household_role=inv.intended_membership_role,
                status="ACTIVE",
                joined_at=now,
                updated_at=now,
            )
            db.add(acc)
            db.flush()

        attached_patient_id: int | None = None
        if attach_self_profile:
            own_patient = db.query(Patient).filter(Patient.user_id == accepting_user.id).first()
            if own_patient:
                existing_hm = (
                    db.query(HouseholdMember)
                    .filter(
                        HouseholdMember.household_id == inv.household_id,
                        HouseholdMember.patient_id == own_patient.id,
                        HouseholdMember.membership_status == "ACTIVE",
                    )
                    .first()
                )
                if not existing_hm:
                    db.add(
                        HouseholdMember(
                            household_id=inv.household_id,
                            patient_id=own_patient.id,
                            relationship_label=relationship_label or inv.relationship_label or "OTHER",
                            membership_type="SELF_MANAGED",
                            membership_status="ACTIVE",
                            invited_by_user_id=inv.invited_by_user_id,
                            joined_at=now,
                            created_at=now,
                        )
                    )
                attached_patient_id = own_patient.id

        access_service.log_access_audit(
            db,
            accepting_user.id,
            "HOUSEHOLD_MEMBER_JOINED",
            patient_id=attached_patient_id,
            household_id=inv.household_id,
            outcome="ALLOWED",
            entity_type="household_invitation",
            entity_id=inv.id,
            detail="Invitation accepted cleanly (zero automatic medical grants created)",
        )
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, "Concurrent household membership conflict.") from exc

    db.refresh(inv)
    db.refresh(acc)
    _broadcast_household_event(
        "HOUSEHOLD_MEMBER_JOINED",
        inv.household_id,
        patient_id=attached_patient_id,
        recipient_user_ids=_household_account_user_ids(db, inv.household_id),
    )
    return inv, acc


def decline_invitation(db: Session, raw_token: str, user: User) -> HouseholdInvitation:
    inv = _lookup_invitation_by_token(db, raw_token)
    if getattr(inv, "reusable", False) and not inv.invited_email:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            "Shared multi-member household tokens cannot be declined by a recipient; the household owner can revoke them.",
        )
    if inv.invited_email and user.email.lower() != inv.invited_email.lower():
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Only the intended recipient can decline this invitation.")
    if inv.status != "PENDING":
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"Cannot decline invitation in status: {inv.status}.")

    now = utc_now()
    inv.status = "DECLINED"
    inv.declined_at = now
    access_service.log_access_audit(
        db,
        user.id,
        "HOUSEHOLD_INVITATION_DECLINED",
        household_id=inv.household_id,
        outcome="ALLOWED",
        entity_type="household_invitation",
        entity_id=inv.id,
    )
    db.commit()
    db.refresh(inv)
    return inv


def revoke_invitation(db: Session, invitation_id: int, acting_user: User) -> HouseholdInvitation:
    inv = db.get(HouseholdInvitation, invitation_id)
    if not inv:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Invitation not found.")
    _require_owner(db, inv.household_id, acting_user)
    if inv.status != "PENDING":
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"Cannot revoke invitation in status: {inv.status}.")

    now = utc_now()
    inv.status = "REVOKED"
    inv.revoked_at = now
    access_service.log_access_audit(
        db,
        acting_user.id,
        "HOUSEHOLD_INVITATION_REVOKED",
        household_id=inv.household_id,
        outcome="REVOKED",
        entity_type="household_invitation",
        entity_id=inv.id,
    )
    db.commit()
    db.refresh(inv)
    return inv


# ==============================================================================
# 4. Caregiver Delegation, Permission Grants, Modification & Revocation
# ==============================================================================

def request_caregiver_access(
    db: Session,
    patient_id: int,
    requesting_user: User,
    *,
    relationship_type: str = "CAREGIVER",
    requested_scopes: list[str],
    request_notes: str | None = None,
) -> CaregiverRelationship:
    patient = db.get(Patient, patient_id)
    if not patient:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Target health profile not found.")
    if patient.user_id == requesting_user.id:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "You already own this health profile.")

    clean_scopes = _validate_scopes(requested_scopes)

    # Ensure requester does not spam duplicate PENDING requests
    pending = (
        db.query(CaregiverRelationship)
        .filter(
            CaregiverRelationship.patient_id == patient_id,
            CaregiverRelationship.caregiver_user_id == requesting_user.id,
            CaregiverRelationship.status == "PENDING",
        )
        .first()
    )
    if pending:
        raise HTTPException(status.HTTP_409_CONFLICT, "A pending caregiver access request already exists for this profile.")

    now = utc_now()
    rel = CaregiverRelationship(
        patient_id=patient_id,
        caregiver_user_id=requesting_user.id,
        relationship_type=relationship_type,
        status="PENDING",
        authority_type="PATIENT_DELEGATED",
        requested_by_user_id=requesting_user.id,
        requested_scopes=clean_scopes,
        request_notes=request_notes,
        created_at=now,
    )
    db.add(rel)
    db.flush()

    db.add(
        ConsentRecord(
            patient_id=patient_id,
            actor_user_id=requesting_user.id,
            grantee_user_id=requesting_user.id,
            consent_type="CAREGIVER_DELEGATION",
            action="REQUESTED",
            recorded_at=now,
            purpose=f"Requested scopes: {', '.join(clean_scopes)}",
            notes=request_notes,
        )
    )
    access_service.log_access_audit(
        db,
        requesting_user.id,
        "CAREGIVER_ACCESS_REQUESTED",
        patient_id=patient_id,
        permission_scope=",".join(clean_scopes),
        outcome="RECORDED",
        entity_type="caregiver_relationship",
        entity_id=rel.id,
    )
    db.commit()
    db.refresh(rel)

    notify_targets = [uid for uid in (patient.user_id, patient.managed_by_user_id) if uid]
    _broadcast_household_event(
        "CAREGIVER_ACCESS_REQUESTED",
        0,
        patient_id=patient_id,
        recipient_user_ids=notify_targets,
        extra={"caregiver_relationship_id": rel.id},
    )
    return rel


def approve_caregiver_request(
    db: Session,
    request_id: int,
    acting_user: User,
    *,
    granted_scopes: list[str] | None = None,
    valid_until: datetime | None = None,
    notes: str | None = None,
) -> tuple[CaregiverRelationship, list[PatientAccessGrant]]:
    rel = db.get(CaregiverRelationship, request_id)
    if not rel:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Caregiver request not found.")
    if rel.status != "PENDING":
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"Caregiver request is not PENDING (status: {rel.status}).")

    # Self-approval / non-owner approval forbidden
    if rel.caregiver_user_id == acting_user.id or not access_service.can_manage_consent(db, acting_user, rel.patient_id):
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            "Access denied: Only the individual patient or approved dependent manager can approve caregiving access.",
        )

    scopes_to_grant = _validate_scopes(granted_scopes if granted_scopes is not None else (rel.requested_scopes or []))
    now = utc_now()
    if valid_until and _as_utc(valid_until) <= now:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Grant valid_until must be in the future.")

    rel.status = "ACTIVE"
    rel.accepted_by_user_id = acting_user.id
    rel.approved_at = now

    grants = _apply_scope_grants(
        db=db,
        patient_id=rel.patient_id,
        grantee_user_id=rel.caregiver_user_id,
        caregiver_relationship_id=rel.id,
        granted_by_user_id=acting_user.id,
        scopes=scopes_to_grant,
        valid_until=valid_until,
        notes=notes,
    )
    db.commit()
    db.refresh(rel)
    for g in grants:
        db.refresh(g)

    _broadcast_household_event(
        "CAREGIVER_ACCESS_GRANTED",
        0,
        patient_id=rel.patient_id,
        recipient_user_ids=[acting_user.id, rel.caregiver_user_id],
        extra={"caregiver_user_id": rel.caregiver_user_id},
    )
    return rel, grants


def reject_caregiver_request(
    db: Session,
    request_id: int,
    acting_user: User,
    reason: str | None = None,
) -> CaregiverRelationship:
    rel = db.get(CaregiverRelationship, request_id)
    if not rel:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Caregiver request not found.")
    if rel.status != "PENDING":
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"Caregiver request is not PENDING (status: {rel.status}).")
    if rel.caregiver_user_id == acting_user.id or not access_service.can_manage_consent(db, acting_user, rel.patient_id):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Not authorized to reject this caregiver request.")

    now = utc_now()
    rel.status = "REJECTED"
    rel.revoked_at = now
    db.add(
        ConsentRecord(
            patient_id=rel.patient_id,
            actor_user_id=acting_user.id,
            grantee_user_id=rel.caregiver_user_id,
            consent_type="CAREGIVER_DELEGATION",
            action="REJECTED",
            recorded_at=now,
            purpose="Caregiver access request declined",
            notes=reason,
        )
    )
    access_service.log_access_audit(
        db,
        acting_user.id,
        "CAREGIVER_ACCESS_REJECTED",
        patient_id=rel.patient_id,
        outcome="ALLOWED",
        entity_type="caregiver_relationship",
        entity_id=rel.id,
    )
    db.commit()
    db.refresh(rel)
    return rel


def _apply_scope_grants(
    db: Session,
    *,
    patient_id: int,
    grantee_user_id: int,
    caregiver_relationship_id: int | None,
    granted_by_user_id: int,
    scopes: list[str],
    valid_until: datetime | None = None,
    notes: str | None = None,
) -> list[PatientAccessGrant]:
    now = utc_now()
    created_or_updated: list[PatientAccessGrant] = []
    for scope in scopes:
        existing = (
            db.query(PatientAccessGrant)
            .filter(
                PatientAccessGrant.patient_id == patient_id,
                PatientAccessGrant.grantee_user_id == grantee_user_id,
                PatientAccessGrant.scope == scope,
                PatientAccessGrant.status == "ACTIVE",
            )
            .first()
        )
        if existing:
            existing.valid_until = valid_until
            existing.caregiver_relationship_id = caregiver_relationship_id or existing.caregiver_relationship_id
            existing.updated_at = now
            grant = existing
            action = "MODIFIED"
        else:
            grant = PatientAccessGrant(
                patient_id=patient_id,
                grantee_user_id=grantee_user_id,
                caregiver_relationship_id=caregiver_relationship_id,
                granted_by_user_id=granted_by_user_id,
                scope=scope,
                status="ACTIVE",
                valid_from=now,
                valid_until=valid_until,
                created_at=now,
                updated_at=now,
            )
            db.add(grant)
            db.flush()
            action = "GRANTED"

        db.add(
            ConsentRecord(
                patient_id=patient_id,
                actor_user_id=granted_by_user_id,
                grantee_user_id=grantee_user_id,
                access_grant_id=grant.id,
                consent_type="CAREGIVER_DELEGATION",
                action=action,
                recorded_at=now,
                purpose=f"Explicit scope {scope}",
                notes=notes,
            )
        )
        access_service.log_access_audit(
            db,
            granted_by_user_id,
            f"ACCESS_GRANT_{action}",
            patient_id=patient_id,
            permission_scope=scope,
            outcome="ALLOWED",
            entity_type="patient_access_grant",
            entity_id=grant.id,
        )
        created_or_updated.append(grant)
    return created_or_updated


def grant_patient_access(
    db: Session,
    patient_id: int,
    acting_user: User,
    *,
    grantee_user_id: int,
    scopes: list[str],
    relationship_type: str = "CAREGIVER",
    valid_until: datetime | None = None,
    notes: str | None = None,
) -> list[PatientAccessGrant]:
    patient = db.get(Patient, patient_id)
    if not patient:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Patient profile not found.")
    grantee = db.get(User, grantee_user_id)
    if not grantee:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Grantee user account not found.")

    if not access_service.can_manage_consent(db, acting_user, patient_id):
        access_service.log_access_audit(
            db,
            acting_user.id,
            "ACCESS_GRANT_DENIED",
            patient_id=patient_id,
            outcome="DENIED",
            detail="Non-owner caregiver attempted to grant permissions",
        )
        db.commit()
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Only the patient or approved dependent manager can grant access.")

    if acting_user.id == grantee_user_id and patient.user_id != acting_user.id:
        # Caregiver cannot self-grant additional permissions without patient consent (already covered above, explicit defense)
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Caregivers cannot grant themselves permissions.")

    clean_scopes = _validate_scopes(scopes)
    now = utc_now()
    if valid_until and _as_utc(valid_until) <= now:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Grant valid_until must be in the future.")

    rel = (
        db.query(CaregiverRelationship)
        .filter(
            CaregiverRelationship.patient_id == patient_id,
            CaregiverRelationship.caregiver_user_id == grantee_user_id,
            CaregiverRelationship.status == "ACTIVE",
        )
        .first()
    )
    if not rel:
        authority = (
            "REPRESENTATIVE_MANAGED"
            if patient.profile_type in ("DEPENDENT", "REPRESENTATIVE_MANAGED") and patient.user_id is None and acting_user.id == grantee_user_id
            else "PATIENT_DELEGATED"
        )
        rel = CaregiverRelationship(
            patient_id=patient_id,
            caregiver_user_id=grantee_user_id,
            relationship_type=relationship_type,
            status="ACTIVE",
            authority_type=authority,
            requested_by_user_id=acting_user.id,
            accepted_by_user_id=acting_user.id,
            requested_scopes=clean_scopes,
            request_notes=notes,
            created_at=now,
            approved_at=now,
        )
        db.add(rel)
        db.flush()

    grants = _apply_scope_grants(
        db=db,
        patient_id=patient_id,
        grantee_user_id=grantee_user_id,
        caregiver_relationship_id=rel.id,
        granted_by_user_id=acting_user.id,
        scopes=clean_scopes,
        valid_until=valid_until,
        notes=notes,
    )
    db.commit()
    for g in grants:
        db.refresh(g)

    _broadcast_household_event(
        "CAREGIVER_ACCESS_GRANTED",
        0,
        patient_id=patient_id,
        recipient_user_ids=[acting_user.id, grantee_user_id],
        extra={"grantee_user_id": grantee_user_id},
    )
    return grants


def modify_access_grant(
    db: Session,
    grant_id: int,
    acting_user: User,
    *,
    valid_until: datetime | None = None,
    clear_expiry: bool = False,
    notes: str | None = None,
) -> PatientAccessGrant:
    grant = db.get(PatientAccessGrant, grant_id)
    if not grant:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Access grant not found.")
    if not access_service.can_manage_consent(db, acting_user, grant.patient_id):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Not authorized to modify this access grant.")
    if grant.status != "ACTIVE":
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"Cannot modify grant in status: {grant.status}.")

    now = utc_now()
    if clear_expiry:
        grant.valid_until = None
    elif valid_until is not None:
        if _as_utc(valid_until) <= now:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "valid_until must be in the future.")
        grant.valid_until = valid_until
    grant.updated_at = now

    db.add(
        ConsentRecord(
            patient_id=grant.patient_id,
            actor_user_id=acting_user.id,
            grantee_user_id=grant.grantee_user_id,
            access_grant_id=grant.id,
            consent_type="CAREGIVER_DELEGATION",
            action="MODIFIED",
            recorded_at=now,
            purpose=f"Modified scope {grant.scope}",
            notes=notes,
        )
    )
    access_service.log_access_audit(
        db,
        acting_user.id,
        "ACCESS_GRANT_MODIFIED",
        patient_id=grant.patient_id,
        permission_scope=grant.scope,
        outcome="ALLOWED",
        entity_type="patient_access_grant",
        entity_id=grant.id,
    )
    db.commit()
    db.refresh(grant)
    return grant


def revoke_access_grant(
    db: Session,
    grant_id: int,
    acting_user: User,
    reason: str | None = None,
) -> PatientAccessGrant:
    grant = db.get(PatientAccessGrant, grant_id)
    if not grant:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Access grant not found.")
    if not access_service.can_manage_consent(db, acting_user, grant.patient_id):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Not authorized to revoke this access grant.")

    if grant.status == "REVOKED":
        return grant

    now = utc_now()
    grant.status = "REVOKED"
    grant.revoked_at = now
    grant.revoked_by_user_id = acting_user.id
    grant.revocation_reason = reason
    grant.updated_at = now

    # If no other ACTIVE grants remain on the CaregiverRelationship, revoke relationship too
    if grant.caregiver_relationship_id:
        remaining = (
            db.query(PatientAccessGrant)
            .filter(
                PatientAccessGrant.caregiver_relationship_id == grant.caregiver_relationship_id,
                PatientAccessGrant.id != grant.id,
                PatientAccessGrant.status == "ACTIVE",
            )
            .count()
        )
        if remaining == 0:
            rel = db.get(CaregiverRelationship, grant.caregiver_relationship_id)
            if rel and rel.status == "ACTIVE":
                rel.status = "REVOKED"
                rel.revoked_at = now

    db.add(
        ConsentRecord(
            patient_id=grant.patient_id,
            actor_user_id=acting_user.id,
            grantee_user_id=grant.grantee_user_id,
            access_grant_id=grant.id,
            consent_type="CAREGIVER_DELEGATION",
            action="REVOKED",
            recorded_at=now,
            purpose=f"Revoked scope {grant.scope}",
            notes=reason,
        )
    )
    access_service.log_access_audit(
        db,
        acting_user.id,
        "ACCESS_GRANT_REVOKED",
        patient_id=grant.patient_id,
        permission_scope=grant.scope,
        outcome="REVOKED",
        entity_type="patient_access_grant",
        entity_id=grant.id,
        detail=reason or "Access grant revoked",
    )
    db.commit()
    db.refresh(grant)

    from .ai_orchestrator_service import cancel_or_invalidate_for_revocation

    cancel_or_invalidate_for_revocation(
        db,
        patient_id=grant.patient_id,
        user_id=grant.grantee_user_id,
        reason=f"PatientAccessGrant #{grant.id} ({grant.scope}) revoked",
    )
    db.commit()

    _broadcast_household_event(
        "CAREGIVER_ACCESS_REVOKED",
        0,
        patient_id=grant.patient_id,
        recipient_user_ids=[acting_user.id, grant.grantee_user_id],
        extra={"revoked_user_id": grant.grantee_user_id, "scope": grant.scope},
    )
    return grant
