"""Household Architecture, Individual Health Identity & Caregiver Permission Router (Prompt 03)."""
from fastapi import APIRouter, Depends, HTTPException
from ..db import FirestoreSession as Session

from ..db import get_db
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
from ..schemas import (
    CaregiverRequestCreateIn,
    CaregiverRequestRejectIn,
    CaregiverRequestReviewIn,
    DependentProfileCreateIn,
    HouseholdCreateIn,
    HouseholdInvitationCreateIn,
    HouseholdInvitationTokenIn,
    HouseholdMemberSelfAddIn,
    HouseholdTransferOwnershipIn,
    HouseholdUpdateIn,
    PatientAccessGrantCreateIn,
    PatientAccessGrantModifyIn,
    PatientAccessGrantRevokeIn,
    PatientUpdate,
    SelfHealthProfileCreateIn,
)
from ..security import current_user, require_roles
from ..services import access_service, household_service
from ..services.serialize import patient_dict

router = APIRouter(tags=["Households & Caregiver Access"])


def _serialize_account_membership(m: HouseholdAccountMembership) -> dict:
    return {
        "id": m.id,
        "household_id": m.household_id,
        "user_id": m.user_id,
        "user_name": m.user.full_name if m.user else None,
        "user_email": m.user.email if m.user else None,
        "membership_role": m.household_role,
        "status": m.status,
        "joined_at": m.joined_at,
        "left_at": m.removed_at,
    }


def _serialize_household_member(hm: HouseholdMember) -> dict:
    p = hm.patient
    # Strictly non-clinical directory identity only; never leaks clinical facts/reports
    return {
        "id": hm.id,
        "household_id": hm.household_id,
        "patient_id": hm.patient_id,
        "display_name": p.display_name if p else None,
        "profile_type": p.profile_type if p else None,
        "user_id": p.user_id if p else None,
        "managed_by_user_id": p.managed_by_user_id if p else None,
        "relationship_label": hm.relationship_label,
        "membership_type": hm.membership_type,
        "is_primary_member": hm.relationship_label == "SELF",
        "status": hm.membership_status,
        "added_by_user_id": hm.invited_by_user_id,
        "created_at": hm.created_at,
    }


def _serialize_household(db: Session, h: Household, user: User, *, include_details: bool = False) -> dict:
    my_mem = (
        db.query(HouseholdAccountMembership)
        .filter(
            HouseholdAccountMembership.household_id == h.id,
            HouseholdAccountMembership.user_id == user.id,
            HouseholdAccountMembership.status == "ACTIVE",
        )
        .first()
    )
    active_members = (
        db.query(HouseholdMember)
        .filter(HouseholdMember.household_id == h.id, HouseholdMember.membership_status == "ACTIVE")
        .all()
    )
    active_accounts = (
        db.query(HouseholdAccountMembership)
        .filter(HouseholdAccountMembership.household_id == h.id, HouseholdAccountMembership.status == "ACTIVE")
        .all()
    )
    data = {
        "id": h.id,
        "name": h.name,
        "created_by_user_id": h.created_by_user_id,
        "status": h.status,
        "my_membership_role": my_mem.household_role if my_mem else None,
        "member_count": len(active_members),
        "account_count": len(active_accounts),
        "created_at": h.created_at,
        "updated_at": h.updated_at,
    }
    if include_details:
        data["account_memberships"] = [_serialize_account_membership(m) for m in active_accounts]
        data["members"] = [_serialize_household_member(m) for m in active_members]
    return data


def _serialize_invitation(inv: HouseholdInvitation) -> dict:
    # NEVER expose token_hash
    return {
        "id": inv.id,
        "household_id": inv.household_id,
        "household_name": inv.household.name if inv.household else None,
        "invited_email": inv.invited_email,
        "reusable": bool(getattr(inv, "reusable", False)),
        "accepted_count": int(getattr(inv, "accepted_count", 0) or 0),
        "intended_membership_role": inv.intended_membership_role,
        "relationship_label": inv.relationship_label,
        "status": inv.status,
        "expires_at": inv.expires_at,
        "invited_by_user_id": inv.invited_by_user_id,
        "intended_user_id": inv.intended_user_id,
        "accepted_at": inv.accepted_at,
        "declined_at": inv.declined_at,
        "revoked_at": inv.revoked_at,
        "created_at": inv.created_at,
    }


def _serialize_relationship(rel: CaregiverRelationship) -> dict:
    return {
        "id": rel.id,
        "patient_id": rel.patient_id,
        "caregiver_user_id": rel.caregiver_user_id,
        "caregiver_name": rel.caregiver_user.full_name if rel.caregiver_user else None,
        "caregiver_email": rel.caregiver_user.email if rel.caregiver_user else None,
        "relationship_type": rel.relationship_type,
        "authority_type": rel.authority_type,
        "status": rel.status,
        "requested_scopes": rel.requested_scopes or [],
        "request_notes": rel.request_notes,
        "requested_by_user_id": rel.requested_by_user_id,
        "approved_by_user_id": rel.accepted_by_user_id,
        "approved_at": rel.approved_at,
        "revoked_at": rel.revoked_at,
        "created_at": rel.created_at,
    }


def _serialize_grant(g: PatientAccessGrant) -> dict:
    return {
        "id": g.id,
        "patient_id": g.patient_id,
        "grantee_user_id": g.grantee_user_id,
        "grantee_name": g.grantee_user.full_name if g.grantee_user else None,
        "grantee_email": g.grantee_user.email if g.grantee_user else None,
        "caregiver_relationship_id": g.caregiver_relationship_id,
        "scope": g.scope,
        "status": g.status,
        "granted_by_user_id": g.granted_by_user_id,
        "granted_at": g.created_at,
        "valid_from": g.valid_from,
        "valid_until": g.valid_until,
        "revoked_at": g.revoked_at,
        "revoked_by_user_id": g.revoked_by_user_id,
        "revocation_reason": g.revocation_reason,
        "created_at": g.created_at,
    }


def _serialize_consent(c: ConsentRecord) -> dict:
    return {
        "id": c.id,
        "patient_id": c.patient_id,
        "actor_user_id": c.actor_user_id,
        "subject_user_id": c.grantee_user_id,
        "grantee_user_id": c.grantee_user_id,
        "access_grant_id": c.access_grant_id,
        "consent_type": c.consent_type,
        "consent_version": c.consent_version,
        "action": c.action,
        "scope_snapshot": c.purpose,
        "purpose": c.purpose,
        "authority_basis": c.consent_type,
        "notes": c.notes,
        "created_at": c.recorded_at,
        "recorded_at": c.recorded_at,
    }


def _serialize_audit(e: AccessAuditEvent) -> dict:
    return {
        "id": e.id,
        "actor_user_id": e.actor_user_id,
        "target_patient_id": e.patient_id,
        "household_id": e.household_id,
        "action": e.action,
        "scope_checked": e.permission_scope,
        "decision": e.outcome,
        "reason": e.detail,
        "created_at": e.created_at,
    }


# ==============================================================================
# Scope Metadata
# ==============================================================================

@router.get("/access-scopes")
def list_access_scopes(_: User = Depends(current_user)):
    return {
        "implemented_scopes": sorted(access_service.IMPLEMENTED_SCOPES),
        "reserved_future_scopes": sorted(access_service.RESERVED_FUTURE_SCOPES),
    }


# ==============================================================================
# Household Management & Invitations
# ==============================================================================

@router.post("/households", status_code=201)
def create_household_endpoint(
    body: HouseholdCreateIn,
    user: User = Depends(require_roles("patient", "family")),
    db: Session = Depends(get_db),
):
    h = household_service.create_household(
        db,
        user,
        body.name,
        include_self_profile=body.include_self_profile,
        relationship_label=body.relationship_label,
    )
    return _serialize_household(db, h, user, include_details=True)


@router.get("/households")
def list_households_endpoint(
    user: User = Depends(require_roles("patient", "family", "admin")),
    db: Session = Depends(get_db),
):
    if user.role == "admin":
        rows = db.query(Household).order_by(Household.created_at.desc()).all()
    else:
        rows = household_service.list_user_households(db, user)
    return [_serialize_household(db, h, user, include_details=True) for h in rows]


@router.get("/households/{household_id}")
def get_household_endpoint(
    household_id: int,
    user: User = Depends(require_roles("patient", "family", "admin")),
    db: Session = Depends(get_db),
):
    h = db.get(Household, household_id)
    if not h:
        raise HTTPException(404, "Household not found")
    if user.role != "admin":
        household_service._require_active_member(db, household_id, user)
    return _serialize_household(db, h, user, include_details=True)


@router.patch("/households/{household_id}")
def update_household_endpoint(
    household_id: int,
    body: HouseholdUpdateIn,
    user: User = Depends(require_roles("patient", "family")),
    db: Session = Depends(get_db),
):
    h = household_service.update_household(db, household_id, user, name=body.name, status_val=body.status)
    return _serialize_household(db, h, user, include_details=True)


@router.post("/households/{household_id}/ownership-transfer")
def transfer_household_ownership_endpoint(
    household_id: int,
    body: HouseholdTransferOwnershipIn,
    user: User = Depends(require_roles("patient", "family")),
    db: Session = Depends(get_db),
):
    mem = household_service.transfer_household_ownership(db, household_id, body.new_owner_user_id, user)
    return _serialize_account_membership(mem)


@router.get("/households/{household_id}/members")
def list_household_members_endpoint(
    household_id: int,
    user: User = Depends(require_roles("patient", "family", "admin")),
    db: Session = Depends(get_db),
):
    if user.role != "admin":
        household_service._require_active_member(db, household_id, user)
    members = (
        db.query(HouseholdMember)
        .filter(HouseholdMember.household_id == household_id, HouseholdMember.membership_status == "ACTIVE")
        .all()
    )
    return [_serialize_household_member(m) for m in members]


@router.post("/households/{household_id}/members/self", status_code=201)
def add_self_to_household_endpoint(
    household_id: int,
    body: HouseholdMemberSelfAddIn,
    user: User = Depends(require_roles("patient", "family")),
    db: Session = Depends(get_db),
):
    hm = household_service.add_self_member_to_household(db, household_id, user, body.relationship_label)
    return _serialize_household_member(hm)


@router.delete("/households/{household_id}/members/{member_id}")
def remove_household_member_endpoint(
    household_id: int,
    member_id: int,
    user: User = Depends(require_roles("patient", "family")),
    db: Session = Depends(get_db),
):
    hm = household_service.remove_household_member(db, household_id, member_id, user)
    return _serialize_household_member(hm)


@router.post("/households/{household_id}/invitations", status_code=201)
def create_invitation_endpoint(
    household_id: int,
    body: HouseholdInvitationCreateIn,
    user: User = Depends(require_roles("patient", "family")),
    db: Session = Depends(get_db),
):
    inv, raw_token = household_service.create_invitation(
        db,
        household_id,
        user,
        invited_email=str(body.invited_email) if body.invited_email else None,
        reusable=body.reusable,
        intended_membership_role=body.intended_membership_role,
        relationship_label=body.relationship_label,
        expires_in_hours=body.expires_in_hours,
    )
    payload = _serialize_invitation(inv)
    payload["invitation_token"] = raw_token
    return payload


@router.get("/households/{household_id}/invitations")
def list_household_invitations_endpoint(
    household_id: int,
    user: User = Depends(require_roles("patient", "family", "admin")),
    db: Session = Depends(get_db),
):
    if user.role != "admin":
        household_service._require_active_member(db, household_id, user)
    household_service.expire_stale_invitations(db, household_id)
    invs = (
        db.query(HouseholdInvitation)
        .filter(HouseholdInvitation.household_id == household_id)
        .order_by(HouseholdInvitation.created_at.desc())
        .all()
    )
    return [_serialize_invitation(i) for i in invs]


@router.get("/household-invitations/pending")
def list_my_pending_invitations(
    user: User = Depends(require_roles("patient", "family")),
    db: Session = Depends(get_db),
):
    household_service.expire_stale_invitations(db)
    invs = (
        db.query(HouseholdInvitation)
        .filter(
            HouseholdInvitation.invited_email == user.email.strip().lower(),
            HouseholdInvitation.status == "PENDING",
        )
        .order_by(HouseholdInvitation.created_at.desc())
        .all()
    )
    return [_serialize_invitation(i) for i in invs]


@router.post("/household-invitations/accept")
def accept_invitation_endpoint(
    body: HouseholdInvitationTokenIn,
    user: User = Depends(require_roles("patient", "family")),
    db: Session = Depends(get_db),
):
    inv, mem = household_service.accept_invitation(
        db,
        body.token,
        user,
        attach_self_profile=body.attach_self_profile,
        relationship_label=body.relationship_label,
    )
    return {"invitation": _serialize_invitation(inv), "membership": _serialize_account_membership(mem)}


@router.post("/household-invitations/decline")
def decline_invitation_endpoint(
    body: HouseholdInvitationTokenIn,
    user: User = Depends(require_roles("patient", "family")),
    db: Session = Depends(get_db),
):
    inv = household_service.decline_invitation(db, body.token, user)
    return _serialize_invitation(inv)


@router.post("/household-invitations/{invitation_id}/revoke")
def revoke_invitation_endpoint(
    invitation_id: int,
    user: User = Depends(require_roles("patient", "family")),
    db: Session = Depends(get_db),
):
    inv = household_service.revoke_invitation(db, invitation_id, user)
    return _serialize_invitation(inv)


# ==============================================================================
# Individual Health Profiles & Dependents (static routes BEFORE {patient_id})
# ==============================================================================

@router.get("/health-profiles")
def list_accessible_health_profiles(
    user: User = Depends(require_roles("patient", "family", "admin")),
    db: Session = Depends(get_db),
):
    if user.role == "admin":
        patients = db.query(Patient).order_by(Patient.id.asc()).all()
    else:
        pids = access_service.accessible_patient_ids(db, user)
        patients = db.query(Patient).filter(Patient.id.in_(pids)).order_by(Patient.id.asc()).all() if pids else []

    out = []
    for p in patients:
        d = patient_dict(p)
        d["granted_scopes"] = sorted(access_service.get_granted_scopes(db, user.id, p.id))
        d["is_self_owner"] = access_service.is_self_owner(db, user, p.id)
        d["is_representative_manager"] = access_service.is_representative_manager(db, user, p.id)
        d["can_manage_consent"] = access_service.can_manage_consent(db, user, p.id) or user.role == "admin"
        out.append(d)
    return out


@router.post("/health-profiles/self", status_code=201)
def create_self_health_profile_endpoint(
    body: SelfHealthProfileCreateIn,
    user: User = Depends(require_roles("patient", "family")),
    db: Session = Depends(get_db),
):
    p = household_service.create_self_health_profile(
        db,
        user,
        full_name=body.full_name,
        phone=body.phone,
        dob=body.dob,
        gender=body.gender,
        blood_group=body.blood_group,
        address=body.address,
        consent_ai_summary=body.consent_ai_summary,
    )
    d = patient_dict(p)
    d["granted_scopes"] = sorted(access_service.get_granted_scopes(db, user.id, p.id))
    d["can_manage_consent"] = True
    return d


@router.post("/households/{household_id}/account-members/{target_user_id}/initialize-profile", status_code=201)
def initialize_member_health_profile_endpoint(
    household_id: int,
    target_user_id: int,
    user: User = Depends(require_roles("patient", "family")),
    db: Session = Depends(get_db),
):
    patient, hm = household_service.initialize_member_health_profile(db, household_id, target_user_id, user)
    d = patient_dict(patient)
    d["granted_scopes"] = sorted(access_service.get_granted_scopes(db, user.id, patient.id))
    d["can_manage_consent"] = access_service.can_manage_consent(db, user, patient.id)
    return {"patient": d, "household_member": _serialize_household_member(hm)}


@router.post("/households/{household_id}/dependents", status_code=201)
def create_dependent_profile_endpoint(
    household_id: int,
    body: DependentProfileCreateIn,
    user: User = Depends(require_roles("patient", "family")),
    db: Session = Depends(get_db),
):
    p, hm = household_service.create_dependent_profile(
        db,
        household_id,
        user,
        full_name=body.full_name,
        relationship_label=body.relationship_label,
        profile_type=body.profile_type,
        authority_type=body.authority_type,
        acknowledge_authority=body.acknowledge_authority,
        dob=body.dob,
        gender=body.gender,
        blood_group=body.blood_group,
        phone=body.phone,
        address=body.address,
        known_conditions=body.known_conditions,
        known_allergies=body.known_allergies,
        current_medications=body.current_medications,
        consent_ai_summary=body.consent_ai_summary,
    )
    d = patient_dict(p)
    d["granted_scopes"] = sorted(access_service.get_granted_scopes(db, user.id, p.id))
    d["can_manage_consent"] = True
    return {"patient": d, "household_member": _serialize_household_member(hm)}


@router.get("/health-profiles/{patient_id}")
def get_health_profile_endpoint(
    patient_id: int,
    user: User = Depends(require_roles("patient", "family", "admin")),
    db: Session = Depends(get_db),
):
    p = db.get(Patient, patient_id)
    if not p:
        raise HTTPException(404, "Patient profile not found")
    if user.role != "admin":
        access_service.require_patient_scope(db, user, patient_id, "PROFILE_READ")
    d = patient_dict(p)
    d["granted_scopes"] = sorted(access_service.get_granted_scopes(db, user.id, p.id))
    d["is_self_owner"] = access_service.is_self_owner(db, user, p.id)
    d["is_representative_manager"] = access_service.is_representative_manager(db, user, p.id)
    d["can_manage_consent"] = access_service.can_manage_consent(db, user, p.id) or user.role == "admin"
    return d


@router.patch("/health-profiles/{patient_id}")
def update_health_profile_endpoint(
    patient_id: int,
    body: PatientUpdate,
    user: User = Depends(require_roles("patient", "family")),
    db: Session = Depends(get_db),
):
    p = db.get(Patient, patient_id)
    if not p:
        raise HTTPException(404, "Patient profile not found")
    access_service.require_patient_scope(db, user, patient_id, "PROFILE_EDIT")
    data = body.model_dump(exclude_unset=True)
    if "full_name" in data and data["full_name"]:
        new_name = data.pop("full_name").strip()
        p.full_name = new_name
        if p.user:
            p.user.full_name = new_name
    if "phone" in data:
        new_phone = data.pop("phone")
        p.phone = new_phone
        if p.user:
            p.user.phone = new_phone
    if "emergency_contacts" in data:
        p.emergency_contacts = [
            c if isinstance(c, dict) else c.model_dump() for c in data.pop("emergency_contacts") or []
        ]
    for k, v in data.items():
        setattr(p, k, v)
    db.commit()
    db.refresh(p)
    return patient_dict(p)


# ==============================================================================
# Caregiver Relationships, Access Grants, Consent History & Audit Events
# ==============================================================================

@router.get("/health-profiles/{patient_id}/caregivers")
def list_caregivers_and_requests(
    patient_id: int,
    user: User = Depends(require_roles("patient", "family", "admin")),
    db: Session = Depends(get_db),
):
    p = db.get(Patient, patient_id)
    if not p:
        raise HTTPException(404, "Patient profile not found")
    can_manage = access_service.can_manage_consent(db, user, patient_id) or user.role == "admin"
    if can_manage:
        rels = (
            db.query(CaregiverRelationship)
            .filter(CaregiverRelationship.patient_id == patient_id)
            .order_by(CaregiverRelationship.created_at.desc())
            .all()
        )
        return [_serialize_relationship(r) for r in rels]

    my_rels = (
        db.query(CaregiverRelationship)
        .filter(
            CaregiverRelationship.patient_id == patient_id,
            CaregiverRelationship.caregiver_user_id == user.id,
        )
        .order_by(CaregiverRelationship.created_at.desc())
        .all()
    )
    if not my_rels:
        raise HTTPException(403, "Not authorized to view caregiver records for this profile")
    return [_serialize_relationship(r) for r in my_rels]


@router.post("/health-profiles/{patient_id}/caregiver-requests", status_code=201)
def request_caregiver_access_endpoint(
    patient_id: int,
    body: CaregiverRequestCreateIn,
    user: User = Depends(require_roles("patient", "family")),
    db: Session = Depends(get_db),
):
    rel = household_service.request_caregiver_access(
        db,
        patient_id,
        user,
        relationship_type=body.relationship_type,
        requested_scopes=body.requested_scopes,
        request_notes=body.request_notes,
    )
    return _serialize_relationship(rel)


@router.post("/caregiver-requests/{request_id}/approve")
def approve_caregiver_request_endpoint(
    request_id: int,
    body: CaregiverRequestReviewIn,
    user: User = Depends(require_roles("patient", "family")),
    db: Session = Depends(get_db),
):
    rel, grants = household_service.approve_caregiver_request(
        db,
        request_id,
        user,
        granted_scopes=body.granted_scopes,
        valid_until=body.valid_until,
        notes=body.notes,
    )
    return {"relationship": _serialize_relationship(rel), "grants": [_serialize_grant(g) for g in grants]}


@router.post("/caregiver-requests/{request_id}/reject")
def reject_caregiver_request_endpoint(
    request_id: int,
    body: CaregiverRequestRejectIn,
    user: User = Depends(require_roles("patient", "family")),
    db: Session = Depends(get_db),
):
    rel = household_service.reject_caregiver_request(db, request_id, user, reason=body.reason)
    return _serialize_relationship(rel)


@router.get("/health-profiles/{patient_id}/access-grants")
def list_access_grants_endpoint(
    patient_id: int,
    user: User = Depends(require_roles("patient", "family", "admin")),
    db: Session = Depends(get_db),
):
    p = db.get(Patient, patient_id)
    if not p:
        raise HTTPException(404, "Patient profile not found")
    access_service.expire_stale_grants(db, patient_id)
    if access_service.can_manage_consent(db, user, patient_id) or user.role == "admin":
        grants = (
            db.query(PatientAccessGrant)
            .filter(PatientAccessGrant.patient_id == patient_id)
            .order_by(PatientAccessGrant.created_at.desc())
            .all()
        )
        return [_serialize_grant(g) for g in grants]

    my_grants = (
        db.query(PatientAccessGrant)
        .filter(
            PatientAccessGrant.patient_id == patient_id,
            PatientAccessGrant.grantee_user_id == user.id,
        )
        .order_by(PatientAccessGrant.created_at.desc())
        .all()
    )
    if not my_grants:
        raise HTTPException(403, "Not authorized to inspect access grants for this profile")
    return [_serialize_grant(g) for g in my_grants]


@router.post("/health-profiles/{patient_id}/access-grants", status_code=201)
def grant_patient_access_endpoint(
    patient_id: int,
    body: PatientAccessGrantCreateIn,
    user: User = Depends(require_roles("patient", "family")),
    db: Session = Depends(get_db),
):
    grants = household_service.grant_patient_access(
        db,
        patient_id,
        user,
        grantee_user_id=body.grantee_user_id,
        scopes=body.scopes,
        relationship_type=body.relationship_type,
        valid_until=body.valid_until,
        notes=body.notes,
    )
    return [_serialize_grant(g) for g in grants]


@router.patch("/access-grants/{grant_id}")
def modify_access_grant_endpoint(
    grant_id: int,
    body: PatientAccessGrantModifyIn,
    user: User = Depends(require_roles("patient", "family")),
    db: Session = Depends(get_db),
):
    g = household_service.modify_access_grant(
        db,
        grant_id,
        user,
        valid_until=body.valid_until,
        clear_expiry=body.clear_expiry,
        notes=body.notes,
    )
    return _serialize_grant(g)


@router.post("/access-grants/{grant_id}/revoke")
def revoke_access_grant_endpoint(
    grant_id: int,
    body: PatientAccessGrantRevokeIn,
    user: User = Depends(require_roles("patient", "family")),
    db: Session = Depends(get_db),
):
    g = household_service.revoke_access_grant(db, grant_id, user, reason=body.reason)
    return _serialize_grant(g)


@router.get("/health-profiles/{patient_id}/consent-history")
def list_consent_history_endpoint(
    patient_id: int,
    user: User = Depends(require_roles("patient", "family", "admin")),
    db: Session = Depends(get_db),
):
    if not (access_service.can_manage_consent(db, user, patient_id) or user.role == "admin"):
        raise HTTPException(403, "Only consent authority may view consent history")
    rows = (
        db.query(ConsentRecord)
        .filter(ConsentRecord.patient_id == patient_id)
        .order_by(ConsentRecord.recorded_at.desc())
        .all()
    )
    return [_serialize_consent(r) for r in rows]


@router.get("/health-profiles/{patient_id}/audit-events")
def list_audit_events_endpoint(
    patient_id: int,
    user: User = Depends(require_roles("patient", "family", "admin")),
    db: Session = Depends(get_db),
):
    if not (access_service.can_manage_consent(db, user, patient_id) or user.role == "admin"):
        raise HTTPException(403, "Only consent authority may view access audit events")
    rows = (
        db.query(AccessAuditEvent)
        .filter(AccessAuditEvent.patient_id == patient_id)
        .order_by(AccessAuditEvent.created_at.desc())
        .limit(100)
        .all()
    )
    return [_serialize_audit(e) for e in rows]
