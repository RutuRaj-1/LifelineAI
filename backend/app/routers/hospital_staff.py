"""Institutional staff directory, invitation issuance/acceptance, and access control router."""
from fastapi import APIRouter, Depends, Query, status
from ..db import FirestoreSession as Session

from ..db import get_db
from ..models import HospitalVerificationEvent, User
from ..schemas import (
    StaffInvitationAcceptIn,
    StaffInvitationCreateIn,
    StaffMembershipRoleUpdateIn,
    StaffMembershipStatusActionIn,
)
from ..security import create_token, optional_current_user, require_hospital_permission
from ..services import hospital_staff_service, institution_access_service
from ..services.serialize import staff_invitation_dict, staff_membership_dict, verification_event_dict
from .auth import user_dict

router = APIRouter(prefix="/hospital/staff", tags=["Hospital Staff & Access"])


@router.get("")
def list_hospital_staff(
    staff_role: str | None = Query(None, description="Filter by sub-role (HOSPITAL_ADMIN/DOCTOR/etc.)"),
    membership_status: str | None = Query(None, description="Filter by status (ACTIVE/SUSPENDED/REVOKED)"),
    user: User = Depends(require_hospital_permission("HOSPITAL_STAFF_MANAGE")),
    db: Session = Depends(get_db),
):
    """List institutional staff memberships for the active hospital."""
    _, hosp = institution_access_service.require_hospital_permission(db, user, "HOSPITAL_STAFF_MANAGE")
    rows = hospital_staff_service.list_staff_memberships(
        db,
        hospital_id=hosp.id,
        staff_role=staff_role,
        membership_status=membership_status,
    )
    return [staff_membership_dict(m) for m in rows]


@router.get("/invitations")
def list_staff_invitations(
    status_filter: str | None = Query(None, description="Filter by invitation status"),
    user: User = Depends(require_hospital_permission("HOSPITAL_STAFF_MANAGE")),
    db: Session = Depends(get_db),
):
    """List institutional staff invitations issued by this hospital."""
    _, hosp = institution_access_service.require_hospital_permission(db, user, "HOSPITAL_STAFF_MANAGE")
    invs = hospital_staff_service.list_invitations(db, hospital_id=hosp.id, status_filter=status_filter)
    return [staff_invitation_dict(inv) for inv in invs]


@router.post("/invitations", status_code=status.HTTP_201_CREATED)
def invite_hospital_staff(
    body: StaffInvitationCreateIn,
    user: User = Depends(require_hospital_permission("HOSPITAL_STAFF_MANAGE")),
    db: Session = Depends(get_db),
):
    """Issue a secure, single-use staff invitation with an explicit hospital sub-role."""
    _, hosp = institution_access_service.require_hospital_permission(db, user, "HOSPITAL_STAFF_MANAGE")
    inv, raw_token = hospital_staff_service.create_staff_invitation(
        db,
        hospital=hosp,
        inviter=user,
        payload=body,
    )
    return {
        "invitation": staff_invitation_dict(inv),
        "invitation_token": raw_token,
        "accept_path": f"/hospital/accept-invite?token={raw_token}",
    }


@router.post("/invitations/accept")
def accept_staff_invitation(
    body: StaffInvitationAcceptIn,
    user: User | None = Depends(optional_current_user),
    db: Session = Depends(get_db),
):
    """Accept an institutional staff invitation token (single-use, expiring, email-bound)."""
    membership, target_user, _ = hospital_staff_service.accept_staff_invitation(
        db,
        payload=body,
        current_user=user,
    )
    return {
        "membership": staff_membership_dict(membership),
        "access_token": create_token(target_user),
        "user": user_dict(db, target_user),
    }


@router.post("/invitations/{invitation_id}/revoke")
def revoke_staff_invitation(
    invitation_id: int,
    user: User = Depends(require_hospital_permission("HOSPITAL_STAFF_MANAGE")),
    db: Session = Depends(get_db),
):
    """Revoke a pending institutional staff invitation."""
    _, hosp = institution_access_service.require_hospital_permission(db, user, "HOSPITAL_STAFF_MANAGE")
    inv = hospital_staff_service.revoke_invitation(
        db,
        hospital=hosp,
        invitation_id=invitation_id,
        actor_user=user,
    )
    return staff_invitation_dict(inv)


@router.patch("/{membership_id}/role")
def update_staff_member_role(
    membership_id: int,
    body: StaffMembershipRoleUpdateIn,
    user: User = Depends(require_hospital_permission("HOSPITAL_STAFF_MANAGE")),
    db: Session = Depends(get_db),
):
    """Update an active hospital staff member's institutional sub-role."""
    _, hosp = institution_access_service.require_hospital_permission(db, user, "HOSPITAL_STAFF_MANAGE")
    membership = hospital_staff_service.update_staff_role(
        db,
        hospital=hosp,
        membership_id=membership_id,
        actor_user=user,
        payload=body,
    )
    return staff_membership_dict(membership)


@router.post("/{membership_id}/suspend")
def suspend_staff_member(
    membership_id: int,
    body: StaffMembershipStatusActionIn | None = None,
    user: User = Depends(require_hospital_permission("HOSPITAL_STAFF_MANAGE")),
    db: Session = Depends(get_db),
):
    """Suspend an active hospital staff member immediately revoking operational permissions."""
    _, hosp = institution_access_service.require_hospital_permission(db, user, "HOSPITAL_STAFF_MANAGE")
    membership = hospital_staff_service.suspend_staff_membership(
        db,
        hospital=hosp,
        membership_id=membership_id,
        actor_user=user,
        reason=body.reason if body else None,
    )
    return staff_membership_dict(membership)


@router.post("/{membership_id}/restore")
def restore_staff_member(
    membership_id: int,
    user: User = Depends(require_hospital_permission("HOSPITAL_STAFF_MANAGE")),
    db: Session = Depends(get_db),
):
    """Restore a suspended staff member back to ACTIVE status."""
    _, hosp = institution_access_service.require_hospital_permission(db, user, "HOSPITAL_STAFF_MANAGE")
    membership = hospital_staff_service.restore_staff_membership(
        db,
        hospital=hosp,
        membership_id=membership_id,
        actor_user=user,
    )
    return staff_membership_dict(membership)


@router.post("/{membership_id}/revoke")
def revoke_staff_member(
    membership_id: int,
    body: StaffMembershipStatusActionIn | None = None,
    user: User = Depends(require_hospital_permission("HOSPITAL_STAFF_MANAGE")),
    db: Session = Depends(get_db),
):
    """Permanently revoke an institutional staff membership while preserving audit history."""
    _, hosp = institution_access_service.require_hospital_permission(db, user, "HOSPITAL_STAFF_MANAGE")
    membership = hospital_staff_service.revoke_staff_membership(
        db,
        hospital=hosp,
        membership_id=membership_id,
        actor_user=user,
        reason=body.reason if body else None,
    )
    return staff_membership_dict(membership)


@router.get("/audit-log")
def list_hospital_audit_events(
    user: User = Depends(require_hospital_permission("HOSPITAL_STAFF_MANAGE", allow_suspended_hospital=True)),
    db: Session = Depends(get_db),
):
    """View institutional staff and verification audit events for this hospital."""
    _, hosp = institution_access_service.require_hospital_permission(
        db,
        user,
        "HOSPITAL_STAFF_MANAGE",
        allow_suspended_hospital=True,
    )
    events = (
        db.query(HospitalVerificationEvent)
        .filter(HospitalVerificationEvent.hospital_id == hosp.id)
        .order_by(HospitalVerificationEvent.created_at.desc())
        .limit(100)
        .all()
    )
    return [verification_event_dict(ev) for ev in events]
