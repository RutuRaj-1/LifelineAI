"""Centralized Institutional Access Control, Sub-Role Permissions & Credential Gate Service (Prompt 05).

Separates cleanly:
- Platform administrator (`admin`): verifies institutions, capabilities & doctor credentials. No clinical approvals or patient record browsing.
- Institutional staff (`HOSPITAL_ADMIN`, `RECEPTIONIST`, `RESOURCE_MANAGER`, `EMERGENCY_COORDINATOR`, `DOCTOR`) backed by live `HospitalStaffMembership` rows.
- Clinical authority (`DOCTOR`): requires active `doctor` role, active institutional `HospitalStaffMembership(DOCTOR)`, and `VERIFIED` `Doctor.credential_status`.
- Suspended/revoked staff memberships and suspended institutions are blocked immediately regardless of stale JWT role claims.
"""
from datetime import datetime, timezone
from fastapi import HTTPException, status
from ..db import FirestoreSession as Session

from ..models import (
    AccessAuditEvent,
    Doctor,
    DoctorCredential,
    Hospital,
    HospitalStaffMembership,
    HospitalVerificationEvent,
    User,
)

HOSPITAL_SUB_ROLES: tuple[str, ...] = (
    "HOSPITAL_ADMIN",
    "RECEPTIONIST",
    "RESOURCE_MANAGER",
    "EMERGENCY_COORDINATOR",
    "DOCTOR",
)

ROLE_PERMISSIONS: dict[str, frozenset[str]] = {
    "HOSPITAL_ADMIN": frozenset({
        "HOSPITAL_PROFILE_MANAGE",
        "HOSPITAL_DEPARTMENT_MANAGE",
        "HOSPITAL_CAPABILITY_MANAGE",
        "HOSPITAL_STAFF_MANAGE",
        "RESOURCE_READ",
        "RESOURCE_CONFIGURE",
        "ENCOUNTER_OPERATIONAL_READ",
        "DOCTOR_ASSIGNMENT_COORDINATE",
        "WARD_MANAGE",
        "ROOM_MANAGE",
        "PHYSICAL_RESOURCE_READ",
        "PHYSICAL_RESOURCE_MANAGE",
        "ENCOUNTER_READ_OPERATIONAL",
        "DOCTOR_ROSTER_READ",
        "DOCTOR_ROSTER_MANAGE",
        "DOCTOR_AVAILABILITY_READ",
        "DOCTOR_AVAILABILITY_MANAGE",
        "DOCTOR_ASSIGNMENT_READ",
        "SPECIALIST_CONSULTATION_COORDINATE",
    }),
    "RECEPTIONIST": frozenset({
        "RESOURCE_READ",
        "ENCOUNTER_OPERATIONAL_READ",
        "ARRIVAL_CONFIRM",
        "PHYSICAL_RESOURCE_READ",
        "ENCOUNTER_REGISTER",
        "ENCOUNTER_READ_OPERATIONAL",
        "BED_ASSIGN",
        "ENCOUNTER_MOVEMENT_COORDINATE",
        "DOCTOR_ROSTER_READ",
        "DOCTOR_AVAILABILITY_READ",
        "DOCTOR_ASSIGNMENT_READ",
        "DOCTOR_ASSIGNMENT_COORDINATE",
    }),
    "RESOURCE_MANAGER": frozenset({
        "RESOURCE_READ",
        "RESOURCE_CONFIGURE",
        "RESOURCE_ATTEST",
        "RESERVATION_MANAGE",
        "WARD_MANAGE",
        "ROOM_MANAGE",
        "PHYSICAL_RESOURCE_READ",
        "PHYSICAL_RESOURCE_MANAGE",
        "PHYSICAL_RESOURCE_ATTEST",
        "BED_ASSIGN",
        "BED_RELEASE",
        "DOCTOR_AVAILABILITY_READ",
    }),
    "EMERGENCY_COORDINATOR": frozenset({
        "RESOURCE_READ",
        "REFERRAL_REVIEW",
        "REFERRAL_RESPOND",
        "RESERVATION_MANAGE",
        "ENCOUNTER_OPERATIONAL_READ",
        "DOCTOR_ASSIGNMENT_COORDINATE",
        "ARRIVAL_CONFIRM",
        "PHYSICAL_RESOURCE_READ",
        "BED_ASSIGN",
        "BED_RELEASE",
        "ENCOUNTER_REGISTER",
        "ENCOUNTER_READ_OPERATIONAL",
        "ENCOUNTER_MOVEMENT_COORDINATE",
        "DOCTOR_ROSTER_READ",
        "DOCTOR_ROSTER_MANAGE",
        "DOCTOR_AVAILABILITY_READ",
        "DOCTOR_AVAILABILITY_MANAGE",
        "DOCTOR_ASSIGNMENT_READ",
        "SPECIALIST_CONSULTATION_COORDINATE",
    }),
    "DOCTOR": frozenset({
        "RESOURCE_READ",
        "REFERRAL_REVIEW",
        "ENCOUNTER_OPERATIONAL_READ",
        "CLINICAL_CASE_READ",
        "CLINICAL_OBSERVATION_WRITE",
        "CLINICAL_APPROVAL",
        "PHYSICAL_RESOURCE_READ",
        "ENCOUNTER_READ_OPERATIONAL",
        "ENCOUNTER_MOVEMENT_COORDINATE",
        "DOCTOR_ROSTER_READ",
        "DOCTOR_AVAILABILITY_READ",
        "DOCTOR_AVAILABILITY_MANAGE",
        "DOCTOR_ASSIGNMENT_READ",
        "DOCTOR_ASSIGNMENT_ACKNOWLEDGE",
        "CLINICAL_ASSESSMENT_READ",
        "CLINICAL_ASSESSMENT_WRITE",
        "CLINICAL_ASSESSMENT_SIGN",
        "SPECIALIST_CONSULTATION_REQUEST",
        "SPECIALIST_CONSULTATION_RESPOND",
        "CLINICAL_TRANSFER_AUTHORIZE",
        "CLINICAL_HANDOVER_INTERNAL",
    }),
}


def log_institution_audit(
    db: Session,
    *,
    event_type: str,
    actor_user: User | None = None,
    hospital_id: int | None = None,
    application_id: int | None = None,
    previous_status: str | None = None,
    new_status: str = "RECORDED",
    notes: str | None = None,
) -> HospitalVerificationEvent:
    """Append an immutable institutional onboarding, verification, or staff access audit event."""
    evt = HospitalVerificationEvent(
        hospital_id=hospital_id,
        application_id=application_id,
        event_type=event_type,
        actor_user_id=actor_user.id if actor_user else None,
        previous_status=previous_status,
        new_status=new_status or previous_status or "RECORDED",
        notes=notes,
        created_at=datetime.now(timezone.utc),
    )
    db.add(evt)
    return evt


def get_active_staff_membership(db: Session, user: User) -> HospitalStaffMembership | None:
    """Returns active live HospitalStaffMembership for hospital/doctor users."""
    return (
        db.query(HospitalStaffMembership)
        .filter(
            HospitalStaffMembership.user_id == user.id,
            HospitalStaffMembership.membership_status == "ACTIVE",
        )
        .order_by(HospitalStaffMembership.id.desc())
        .first()
    )


def get_any_staff_membership(db: Session, user: User) -> HospitalStaffMembership | None:
    return (
        db.query(HospitalStaffMembership)
        .filter(HospitalStaffMembership.user_id == user.id)
        .order_by(HospitalStaffMembership.id.desc())
        .first()
    )


def get_user_hospital_permissions(db: Session, user: User) -> set[str]:
    """Returns effective institutional permission set evaluated strictly from live DB state."""
    if user.role not in ("hospital", "doctor"):
        return set()
    mem = get_active_staff_membership(db, user)
    if not mem:
        return set()
    h = db.get(Hospital, mem.hospital_id)
    if not h or getattr(h, "status", None) in ("REJECTED", "INACTIVE", "DRAFT", "SUBMITTED", "UNDER_REVIEW"):
        return set()
    if getattr(h, "status", None) == "SUSPENDED" or getattr(h, "operational_status", "ACTIVE") != "ACTIVE":
        # Allow reading & hospital profile/staff inspection even if temporarily suspended,
        # while operational readiness/referral acceptance actions are blocked separately.
        if mem.staff_role == "HOSPITAL_ADMIN":
            return {"HOSPITAL_PROFILE_MANAGE", "HOSPITAL_STAFF_MANAGE", "RESOURCE_READ"}
        return set()
    return set(ROLE_PERMISSIONS.get(mem.staff_role, frozenset()))


def require_hospital_permission(
    db: Session,
    user: User,
    permission: str,
    *,
    allow_suspended_hospital: bool = False,
    allow_unverified_hospital: bool = False,
) -> tuple[HospitalStaffMembership, Hospital]:
    """Centralized enforcement for every institutional endpoint."""
    if user.role not in ("hospital", "doctor"):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Institutional staff access required.")

    mem = get_active_staff_membership(db, user)
    if not mem:
        latest = get_any_staff_membership(db, user)
        if latest and latest.membership_status in ("SUSPENDED", "REVOKED", "PENDING_ACTIVATION"):
            raise HTTPException(
                status.HTTP_403_FORBIDDEN,
                f"Access denied: Institutional membership is {latest.membership_status}.",
            )
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            "Access denied: No active hospital staff membership found for your account.",
        )

    h = db.get(Hospital, mem.hospital_id)
    if not h:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Affiliated hospital not found.")

    if h.status == "REJECTED":
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            f"Institution '{h.name}' was rejected and is not permitted operational access.",
        )

    if not allow_unverified_hospital and h.status in ("DRAFT", "SUBMITTED", "UNDER_REVIEW"):
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            f"Institution '{h.name}' is not verified (current status: {h.status}).",
        )

    if not allow_suspended_hospital and (h.status == "SUSPENDED" or getattr(h, "operational_status", "ACTIVE") != "ACTIVE"):
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            f"Institution '{h.name}' is currently suspended from active operations.",
        )

    allowed_perms = ROLE_PERMISSIONS.get(mem.staff_role, frozenset())
    if permission not in allowed_perms:
        log_institution_audit(
            db,
            event_type="HOSPITAL_PERMISSION_DENIED",
            actor_user=user,
            hospital_id=h.id,
            notes=f"Staff role {mem.staff_role} lacks {permission}",
        )
        db.commit()
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            f"Access denied: Staff role '{mem.staff_role}' does not hold permission '{permission}'.",
        )

    return mem, h


def require_doctor_clinical_authority(db: Session, user: User) -> Doctor:
    """Strict physician-only gate: verifies role == doctor, active institutional membership,
    active non-suspended hospital, and VERIFIED doctor credential status."""
    if user.role != "doctor":
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            "Clinical authority required: Only verified licensed physicians may perform clinical sign-offs.",
        )

    doc = db.query(Doctor).filter(Doctor.user_id == user.id).first()
    if not doc:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Doctor clinical profile not provisioned.")

    mem = get_active_staff_membership(db, user)
    if not mem or mem.staff_role != "DOCTOR":
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            "Clinical authority denied: Active DOCTOR staff membership required.",
        )

    h = db.get(Hospital, mem.hospital_id)
    if not h or h.status != "VERIFIED" or getattr(h, "operational_status", "ACTIVE") != "ACTIVE":
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            "Clinical authority suspended: Affiliated hospital is not currently verified/active.",
        )

    cred_status = getattr(doc, "credential_status", "PENDING_REVIEW")
    if cred_status != "VERIFIED":
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            f"Clinical privileges inactive: Doctor credential status is '{cred_status}' (must be VERIFIED).",
        )

    return doc
