"""Centralized Granular Authorization, Consent Enforcement & Privacy Service (Prompt 03).

Governs all access to canonical individual Patient profiles, Health Vault resources,
emergency cases, post-emergency continuity records, and unassigned emergency privacy.

Invariants:
- Household OWNER holds complete caregiver access & consent authority across household members.
- Non-owner household MEMBER accounts start with ZERO medical record permissions unless granted.
- Legacy User.linked_patient_id and Patient.family_code grant ZERO authorization.
- Expired or revoked PatientAccessGrant rows stop authorizing immediately.
- Non-owner caregivers receive only explicitly granted scopes.
- Clinical authority (handover/discharge/med-verify approval) remains strictly doctor-only.
- Blank-check doctor access to unassigned emergency cases (hospital_id IS None) is disabled;
  explicit EmergencyCaseAccessGrant authorization is required.
"""
from datetime import datetime, timedelta, timezone
from fastapi import HTTPException, status
from ..sqlalchemy_compat import or_
from ..db import FirestoreSession as Session

from ..models import (
    AccessAuditEvent,
    CaregiverRelationship,
    ConsentRecord,
    Doctor,
    DoctorAssignment,
    EmergencyCase,
    EmergencyCaseAccessGrant,
    Household,
    HouseholdAccountMembership,
    HouseholdMember,
    Patient,
    PatientAccessGrant,
    PatientEncounter,
    SpecialistConsultationRequest,
    User,
)

TERMINAL_CASE_STATUSES = ("COMPLETED", "CLOSED", "CANCELLED")

IMPLEMENTED_SCOPES: tuple[str, ...] = (
    "PROFILE_READ",
    "PROFILE_EDIT",
    "MEDICAL_REPORT_READ",
    "MEDICAL_REPORT_UPLOAD",
    "CLINICAL_FACT_READ",
    "CLINICAL_FACT_MANAGE",
    "HEALTH_TIMELINE_READ",
    "EMERGENCY_TRIGGER",
    "EMERGENCY_STATUS_READ",
    "INCIDENT_REPORT_CREATE",
    "CARE_CONTINUITY_READ",
    "PRESCRIPTION_READ",
    "PRESCRIPTION_MANAGE",
    "MEDICATION_REMINDER_READ",
    "MEDICATION_REMINDER_MANAGE",
    "MEDICATION_REMINDER_ACKNOWLEDGE",
    "APPOINTMENT_READ",
    "APPOINTMENT_MANAGE",
    "CARE_NOTE_READ",
    "CARE_NOTE_MANAGE",
    "CARE_TASK_READ",
    "CARE_TASK_MANAGE",
    "CARE_TASK_COMPLETE",
    "EMERGENCY_INFORMATION_SHARE",
)

RESERVED_FUTURE_SCOPES: tuple[str, ...] = (
    "CONSENT_DELEGATE_LIMITED",
    "BILLING_READ",
)


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _as_utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)


def doctor_of(db: Session, user: User) -> Doctor | None:
    return db.query(Doctor).filter(Doctor.user_id == user.id).first() if user.role == "doctor" else None


def log_access_audit(
    db: Session,
    actor_user_id: int | None,
    action: str,
    *,
    patient_id: int | None = None,
    household_id: int | None = None,
    permission_scope: str | None = None,
    outcome: str = "ALLOWED",
    entity_type: str | None = None,
    entity_id: int | None = None,
    detail: str | None = None,
) -> AccessAuditEvent:
    """Appends an immutable security audit event (never stores PHI or plaintext secrets)."""
    evt = AccessAuditEvent(
        actor_user_id=actor_user_id,
        patient_id=patient_id,
        household_id=household_id,
        action=action,
        permission_scope=permission_scope,
        outcome=outcome,
        entity_type=entity_type,
        entity_id=entity_id,
        detail=(detail[:255] if detail else None),
        created_at=utc_now(),
    )
    db.add(evt)
    return evt


def expire_stale_grants(db: Session, patient_id: int | None = None) -> int:
    """Transitions expired PatientAccessGrant rows to EXPIRED and logs consent expiration."""
    now = utc_now()
    q = db.query(PatientAccessGrant).filter(
        PatientAccessGrant.status == "ACTIVE",
        PatientAccessGrant.valid_until.isnot(None),
        PatientAccessGrant.valid_until <= now,
    )
    if patient_id is not None:
        q = q.filter(PatientAccessGrant.patient_id == patient_id)

    expired = q.all()
    if not expired:
        return 0

    for g in expired:
        g.status = "EXPIRED"
        g.updated_at = now
        db.add(
            ConsentRecord(
                patient_id=g.patient_id,
                actor_user_id=None,
                grantee_user_id=g.grantee_user_id,
                access_grant_id=g.id,
                consent_type="CAREGIVER_DELEGATION",
                action="EXPIRED",
                recorded_at=now,
                purpose=f"Scope {g.scope} validity period elapsed",
            )
        )
    db.commit()
    return len(expired)


def expire_stale_case_grants(db: Session, case_id: int | None = None) -> int:
    """Transitions expired EmergencyCaseAccessGrant rows to EXPIRED."""
    now = utc_now()
    q = db.query(EmergencyCaseAccessGrant).filter(
        EmergencyCaseAccessGrant.status == "ACTIVE",
        EmergencyCaseAccessGrant.valid_until.isnot(None),
        EmergencyCaseAccessGrant.valid_until <= now,
    )
    if case_id is not None:
        q = q.filter(EmergencyCaseAccessGrant.emergency_case_id == case_id)

    expired = q.all()
    if not expired:
        return 0

    for g in expired:
        g.status = "EXPIRED"
    db.commit()
    return len(expired)


def is_self_owner(db: Session, user: User, patient_id: int) -> bool:
    p = db.get(Patient, patient_id)
    return bool(p and p.user_id is not None and p.user_id == user.id)


def is_representative_manager(db: Session, user: User, patient_id: int) -> bool:
    """True only for an unrevoked REPRESENTATIVE_MANAGED caregiver on a dependent profile."""
    p = db.get(Patient, patient_id)
    if not p or p.profile_type not in ("DEPENDENT", "REPRESENTATIVE_MANAGED"):
        return False
    rel = (
        db.query(CaregiverRelationship)
        .filter(
            CaregiverRelationship.patient_id == patient_id,
            CaregiverRelationship.caregiver_user_id == user.id,
            CaregiverRelationship.authority_type == "REPRESENTATIVE_MANAGED",
            CaregiverRelationship.status == "ACTIVE",
        )
        .first()
    )
    return rel is not None


def is_household_owner_of_patient(db: Session, user_id: int, patient_id: int) -> bool:
    """True when `user_id` is an ACTIVE OWNER of an active household containing `patient_id`."""
    owner_mems = (
        db.query(HouseholdAccountMembership)
        .filter(
            HouseholdAccountMembership.user_id == user_id,
            HouseholdAccountMembership.household_role == "OWNER",
            HouseholdAccountMembership.status == "ACTIVE",
        )
        .all()
    )
    if not owner_mems:
        return False
    owner_hh_ids = [m.household_id for m in owner_mems]
    active_hh_ids = [
        h.id
        for h in db.query(Household).filter(Household.id.in_(owner_hh_ids), Household.status == "ACTIVE").all()
    ]
    if not active_hh_ids:
        return False
    hm = (
        db.query(HouseholdMember)
        .filter(
            HouseholdMember.household_id.in_(active_hh_ids),
            HouseholdMember.patient_id == patient_id,
            HouseholdMember.membership_status == "ACTIVE",
        )
        .first()
    )
    return hm is not None


def can_manage_consent(db: Session, user: User, patient_id: int) -> bool:
    """Self-owner, active representative manager, or active Household OWNER may manage
    caregiver approvals, grants, scope updates, and revocations for household profiles."""
    if is_self_owner(db, user, patient_id):
        return True
    if is_representative_manager(db, user, patient_id):
        return True
    return is_household_owner_of_patient(db, user.id, patient_id)


def get_granted_scopes(db: Session, user_id: int, patient_id: int) -> set[str]:
    """Computes effective active, unexpired, unrevoked scopes for a user on a Patient profile."""
    p = db.get(Patient, patient_id)
    if not p:
        return set()

    if p.user_id is not None and p.user_id == user_id:
        return set(IMPLEMENTED_SCOPES)

    if p.profile_type in ("DEPENDENT", "REPRESENTATIVE_MANAGED"):
        rep_rel = (
            db.query(CaregiverRelationship)
            .filter(
                CaregiverRelationship.patient_id == patient_id,
                CaregiverRelationship.caregiver_user_id == user_id,
                CaregiverRelationship.authority_type == "REPRESENTATIVE_MANAGED",
                CaregiverRelationship.status == "ACTIVE",
            )
            .first()
        )
        if rep_rel is not None:
            return set(IMPLEMENTED_SCOPES)

    if is_household_owner_of_patient(db, user_id, patient_id):
        return set(IMPLEMENTED_SCOPES)

    expire_stale_grants(db, patient_id=patient_id)
    now = utc_now()

    grants = (
        db.query(PatientAccessGrant)
        .filter(
            PatientAccessGrant.patient_id == patient_id,
            PatientAccessGrant.grantee_user_id == user_id,
            PatientAccessGrant.status == "ACTIVE",
        )
        .all()
    )

    active_rel_cache: dict[int, bool] = {}
    scopes: set[str] = set()
    for g in grants:
        vf = _as_utc(g.valid_from)
        vu = _as_utc(g.valid_until)
        if vf and vf > now:
            continue
        if vu and vu <= now:
            continue
        if g.caregiver_relationship_id is not None:
            ok = active_rel_cache.get(g.caregiver_relationship_id)
            if ok is None:
                rel = db.get(CaregiverRelationship, g.caregiver_relationship_id)
                ok = bool(rel and rel.status == "ACTIVE")
                active_rel_cache[g.caregiver_relationship_id] = ok
            if not ok:
                continue
        if g.scope in IMPLEMENTED_SCOPES:
            scopes.add(g.scope)
    return scopes


def accessible_patient_ids(db: Session, user: User) -> set[int]:
    """Returns canonical patient_ids for which the user holds self-ownership or >=1 active grant."""
    now = utc_now()
    ids: set[int] = set()

    own = db.query(Patient.id).filter(Patient.user_id == user.id).all()
    ids.update(pid for (pid,) in own)

    owner_mems = (
        db.query(HouseholdAccountMembership)
        .filter(
            HouseholdAccountMembership.user_id == user.id,
            HouseholdAccountMembership.household_role == "OWNER",
            HouseholdAccountMembership.status == "ACTIVE",
        )
        .all()
    )
    if owner_mems:
        owner_hh_ids = [m.household_id for m in owner_mems]
        active_hh_ids = [
            h.id
            for h in db.query(Household).filter(Household.id.in_(owner_hh_ids), Household.status == "ACTIVE").all()
        ]
        if active_hh_ids:
            hh_members = (
                db.query(HouseholdMember)
                .filter(
                    HouseholdMember.household_id.in_(active_hh_ids),
                    HouseholdMember.membership_status == "ACTIVE",
                )
                .all()
            )
            ids.update(hm.patient_id for hm in hh_members if hm.patient_id)

    grant_pids = (
        db.query(PatientAccessGrant.patient_id)
        .filter(
            PatientAccessGrant.grantee_user_id == user.id,
            PatientAccessGrant.status == "ACTIVE",
            or_(PatientAccessGrant.valid_until.is_(None), PatientAccessGrant.valid_until > now),
        )
        .distinct()
        .all()
    )
    for (pid,) in grant_pids:
        if get_granted_scopes(db, user.id, pid):
            ids.add(pid)
    return ids


def users_with_patient_scope(db: Session, patient_id: int, scope: str) -> list[int]:
    """Returns distinct user_ids currently authorized for `scope` on `patient_id`."""
    p = db.get(Patient, patient_id)
    if not p or scope not in IMPLEMENTED_SCOPES:
        return []
    expire_stale_grants(db, patient_id=patient_id)
    now = utc_now()
    user_ids: set[int] = set()
    if p.user_id is not None:
        user_ids.add(p.user_id)

    if p.profile_type in ("DEPENDENT", "REPRESENTATIVE_MANAGED"):
        reps = (
            db.query(CaregiverRelationship.caregiver_user_id)
            .filter(
                CaregiverRelationship.patient_id == patient_id,
                CaregiverRelationship.authority_type == "REPRESENTATIVE_MANAGED",
                CaregiverRelationship.status == "ACTIVE",
            )
            .all()
        )
        user_ids.update(uid for (uid,) in reps)

    hms = (
        db.query(HouseholdMember)
        .filter(
            HouseholdMember.patient_id == patient_id,
            HouseholdMember.membership_status == "ACTIVE",
        )
        .all()
    )
    if hms:
        hh_ids = [hm.household_id for hm in hms]
        owners = (
            db.query(HouseholdAccountMembership)
            .filter(
                HouseholdAccountMembership.household_id.in_(hh_ids),
                HouseholdAccountMembership.household_role == "OWNER",
                HouseholdAccountMembership.status == "ACTIVE",
            )
            .all()
        )
        user_ids.update(o.user_id for o in owners)

    rows = (
        db.query(PatientAccessGrant.grantee_user_id)
        .filter(
            PatientAccessGrant.patient_id == patient_id,
            PatientAccessGrant.scope == scope,
            PatientAccessGrant.status == "ACTIVE",
            or_(PatientAccessGrant.valid_until.is_(None), PatientAccessGrant.valid_until > now),
        )
        .distinct()
        .all()
    )
    for (uid,) in rows:
        if scope in get_granted_scopes(db, uid, patient_id):
            user_ids.add(uid)
    return sorted(user_ids)


def has_active_case_grant(db: Session, doctor_user: User, case_id: int) -> bool:
    """Checks explicit revocable, unexpired clinician case-access grant for unassigned cases."""
    if doctor_user.role != "doctor":
        return False
    expire_stale_case_grants(db, case_id=case_id)
    now = utc_now()
    grant = (
        db.query(EmergencyCaseAccessGrant)
        .filter(
            EmergencyCaseAccessGrant.emergency_case_id == case_id,
            EmergencyCaseAccessGrant.doctor_user_id == doctor_user.id,
            EmergencyCaseAccessGrant.status == "ACTIVE",
            or_(EmergencyCaseAccessGrant.valid_until.is_(None), EmergencyCaseAccessGrant.valid_until > now),
        )
        .first()
    )
    return grant is not None


def can_access_clinical_patient(db: Session, user: User, patient_id: int) -> bool:
    """Clinical access for treating hospital staff or explicitly authorized case doctors on non-terminal cases."""
    active_cases = (
        db.query(EmergencyCase)
        .filter(
            EmergencyCase.patient_id == patient_id,
            EmergencyCase.status.notin_(TERMINAL_CASE_STATUSES),
        )
        .all()
    )
    if not active_cases:
        return False

    if user.role == "hospital":
        from . import institution_access_service

        mem = institution_access_service.get_active_staff_membership(db, user)
        if not mem or not mem.hospital:
            return False
        h = mem.hospital
        if h.status not in ("VERIFIED", "ACTIVE") or getattr(h, "operational_status", "ACTIVE") != "ACTIVE":
            return False
        return any(c.hospital_id == mem.hospital_id for c in active_cases)

    if user.role == "doctor":
        from . import institution_access_service

        mem = institution_access_service.get_active_staff_membership(db, user)
        if not mem or not mem.hospital or mem.staff_role != "DOCTOR":
            return False
        h = mem.hospital
        if h.status not in ("VERIFIED", "ACTIVE") or getattr(h, "operational_status", "ACTIVE") != "ACTIVE":
            return False
        d = doctor_of(db, user)
        for c in active_cases:
            if d and c.doctor_id == d.id:
                return True
            if d and c.hospital_id is not None and c.hospital_id == mem.hospital_id:
                return True
            if has_active_case_grant(db, user, c.id):
                return True
        return False

    return False


def has_patient_scope(
    db: Session,
    user: User,
    patient_id: int,
    scope: str,
    *,
    allow_clinical: bool = False,
) -> bool:
    """Evaluates action-specific authorization on a Patient health profile."""
    if scope not in IMPLEMENTED_SCOPES:
        return False

    if user.role in ("patient", "family"):
        return scope in get_granted_scopes(db, user.id, patient_id)

    if allow_clinical and user.role in ("hospital", "doctor"):
        return can_access_clinical_patient(db, user, patient_id)

    return False


def require_patient_scope(
    db: Session,
    user: User,
    patient_id: int,
    scope: str,
    *,
    allow_clinical: bool = False,
    detail: str = "Access denied: missing required permission scope for this health profile.",
) -> None:
    if not has_patient_scope(db, user, patient_id, scope, allow_clinical=allow_clinical):
        log_access_audit(
            db,
            user.id,
            "PATIENT_ACCESS_DENIED",
            patient_id=patient_id,
            permission_scope=scope,
            outcome="DENIED",
            entity_type="patient",
            entity_id=patient_id,
            detail=f"Role {user.role} denied scope {scope}",
        )
        db.commit()
        raise HTTPException(status.HTTP_403_FORBIDDEN, detail)


def can_doctor_access_encounter(
    db: Session,
    user: User,
    encounter: PatientEncounter,
) -> bool:
    """Enforces scoped encounter participation for clinicians (no hospital-wide blanket read)."""
    if user.role != "doctor":
        return False
    from . import institution_access_service

    mem = institution_access_service.get_active_staff_membership(db, user)
    if not mem or not mem.hospital or mem.staff_role != "DOCTOR":
        return False
    if mem.hospital_id != encounter.hospital_id:
        return False
    h = mem.hospital
    if h.status not in ("VERIFIED", "ACTIVE") or getattr(h, "operational_status", "ACTIVE") != "ACTIVE":
        return False
    d = doctor_of(db, user)
    if not d:
        return False

    active_assign = (
        db.query(DoctorAssignment.id)
        .filter(
            DoctorAssignment.doctor_id == d.id,
            DoctorAssignment.patient_encounter_id == encounter.id,
            DoctorAssignment.assignment_status.in_(["REQUESTED", "ASSIGNED", "ACKNOWLEDGED", "IN_PROGRESS"]),
        )
        .first()
    )
    if active_assign is not None:
        return True

    active_consult = (
        db.query(SpecialistConsultationRequest.id)
        .filter(
            SpecialistConsultationRequest.assigned_doctor_id == d.id,
            SpecialistConsultationRequest.patient_encounter_id == encounter.id,
            SpecialistConsultationRequest.request_status.in_(
                ["ASSIGNED", "ACKNOWLEDGED", "CLARIFICATION_REQUIRED", "IN_PROGRESS"]
            ),
        )
        .first()
    )
    if active_consult is not None:
        return True

    if encounter.emergency_case_id is not None:
        ec = db.get(EmergencyCase, encounter.emergency_case_id)
        if ec and ec.doctor_id == d.id:
            return True
        if has_active_case_grant(db, user, encounter.emergency_case_id):
            return True

    return False


def can_access_case(
    db: Session,
    user: User,
    case: EmergencyCase,
    *,
    patient_scope: str = "EMERGENCY_STATUS_READ",
) -> bool:
    """Authoritative emergency-case access control.

    - patient / family: self-owner OR holds required explicit PatientAccessGrant scope.
    - hospital: explicitly assigned receiving hospital (case.hospital_id == user.hospital_id).
    - doctor: primary assigned physician (`case.doctor_id`), active encounter `DoctorAssignment` /
      `SpecialistConsultationRequest` participant, OR active `EmergencyCaseAccessGrant`.
      Blanket institutional hospital-wide doctor access is disallowed.
    """
    if user.role in ("patient", "family"):
        return patient_scope in get_granted_scopes(db, user.id, case.patient_id)

    if user.role == "hospital":
        from . import institution_access_service

        mem = institution_access_service.get_active_staff_membership(db, user)
        if not mem or not mem.hospital:
            return False
        h = mem.hospital
        if h.status not in ("VERIFIED", "ACTIVE") or getattr(h, "operational_status", "ACTIVE") != "ACTIVE":
            return False
        return bool(case.hospital_id is not None and case.hospital_id == mem.hospital_id)

    if user.role == "doctor":
        from . import institution_access_service

        mem = institution_access_service.get_active_staff_membership(db, user)
        if not mem or not mem.hospital or mem.staff_role != "DOCTOR":
            return False
        h = mem.hospital
        if h.status not in ("VERIFIED", "ACTIVE") or getattr(h, "operational_status", "ACTIVE") != "ACTIVE":
            return False
        d = doctor_of(db, user)
        if d and case.doctor_id == d.id:
            return True
        if d:
            enc_ids = [
                eid
                for (eid,) in db.query(PatientEncounter.id)
                .filter(PatientEncounter.emergency_case_id == case.id)
                .all()
            ]
            active_assign = (
                db.query(DoctorAssignment.id)
                .filter(
                    DoctorAssignment.doctor_id == d.id,
                    DoctorAssignment.patient_encounter_id.in_(enc_ids),
                    DoctorAssignment.assignment_status.in_(["REQUESTED", "ASSIGNED", "ACKNOWLEDGED", "IN_PROGRESS"]),
                )
                .first()
                if enc_ids
                else None
            )
            if active_assign is not None:
                return True
            active_consult = (
                db.query(SpecialistConsultationRequest.id)
                .filter(
                    SpecialistConsultationRequest.assigned_doctor_id == d.id,
                    SpecialistConsultationRequest.patient_encounter_id.in_(enc_ids),
                    SpecialistConsultationRequest.request_status.in_(
                        ["ASSIGNED", "ACKNOWLEDGED", "CLARIFICATION_REQUIRED", "IN_PROGRESS"]
                    ),
                )
                .first()
                if enc_ids
                else None
            )
            if active_consult is not None:
                return True
        if has_active_case_grant(db, user, case.id):
            return True
        return False

    return False


def grant_clinician_case_access(
    db: Session,
    case_id: int,
    doctor_user_id: int,
    acting_user: User,
    *,
    purpose: str = "PRE_HOSPITAL_COORDINATION",
    valid_hours: int = 4,
) -> EmergencyCaseAccessGrant:
    """Explicitly authorizes a specific doctor for pre-hospital coordination on an emergency case.
    Doctors cannot grant themselves access simply by discovering an unassigned case."""
    case = db.get(EmergencyCase, case_id)
    if not case:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Emergency case not found.")

    if case.status in TERMINAL_CASE_STATUSES:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"Cannot grant clinician access for closed case ({case.status}).")

    # Only admin coordinator, patient self-owner, caregiver with EMERGENCY_TRIGGER/STATUS_READ,
    # or an ALREADY authorized clinician/hospital for this case may grant access.
    allowed = False
    if acting_user.role == "admin":
        allowed = True
    elif acting_user.role in ("patient", "family"):
        scopes = get_granted_scopes(db, acting_user.id, case.patient_id)
        allowed = bool(scopes & {"EMERGENCY_TRIGGER", "EMERGENCY_STATUS_READ"})
    elif acting_user.role in ("doctor", "hospital"):
        allowed = can_access_case(db, acting_user, case)

    if not allowed:
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            "Access denied: Not authorized to grant clinician access for this emergency case.",
        )

    doc_user = db.get(User, doctor_user_id)
    if not doc_user or doc_user.role != "doctor":
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Target clinician user (role=doctor) not found.")

    now = utc_now()
    existing = (
        db.query(EmergencyCaseAccessGrant)
        .filter(
            EmergencyCaseAccessGrant.emergency_case_id == case.id,
            EmergencyCaseAccessGrant.doctor_user_id == doctor_user_id,
            EmergencyCaseAccessGrant.status == "ACTIVE",
        )
        .first()
    )
    valid_until = now + timedelta(hours=valid_hours) if valid_hours else None
    if existing:
        existing.purpose = purpose
        existing.valid_until = valid_until
        existing.granted_by_user_id = acting_user.id
        grant = existing
    else:
        grant = EmergencyCaseAccessGrant(
            emergency_case_id=case.id,
            doctor_user_id=doctor_user_id,
            granted_by_user_id=acting_user.id,
            purpose=purpose,
            status="ACTIVE",
            valid_until=valid_until,
            created_at=now,
        )
        db.add(grant)
        db.flush()

    log_access_audit(
        db,
        acting_user.id,
        "CLINICIAN_CASE_ACCESS_GRANTED",
        patient_id=case.patient_id,
        outcome="ALLOWED",
        entity_type="emergency_case_access_grant",
        entity_id=grant.id,
        detail=f"Authorized clinician user #{doctor_user_id} on case #{case.id} ({purpose})",
    )
    db.commit()
    db.refresh(grant)
    return grant


def revoke_clinician_case_access(
    db: Session,
    case_id: int,
    grant_id: int,
    acting_user: User,
) -> EmergencyCaseAccessGrant:
    case = db.get(EmergencyCase, case_id)
    grant = db.get(EmergencyCaseAccessGrant, grant_id)
    if not case or not grant or grant.emergency_case_id != case.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Clinician case grant not found.")

    allowed = False
    if acting_user.role == "admin":
        allowed = True
    elif acting_user.role in ("patient", "family"):
        allowed = can_manage_consent(db, acting_user, case.patient_id)

    if not allowed:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Not authorized to revoke clinician case access.")

    if grant.status != "REVOKED":
        now = utc_now()
        grant.status = "REVOKED"
        grant.revoked_at = now
        log_access_audit(
            db,
            acting_user.id,
            "CLINICIAN_CASE_ACCESS_REVOKED",
            patient_id=case.patient_id,
            outcome="REVOKED",
            entity_type="emergency_case_access_grant",
            entity_id=grant.id,
            detail=f"Revoked clinician user #{grant.doctor_user_id} on case #{case.id}",
        )
        db.commit()
        db.refresh(grant)
        from .ai_orchestrator_service import cancel_or_invalidate_for_revocation

        cancel_or_invalidate_for_revocation(
            db,
            case_id=case.id,
            user_id=grant.doctor_user_id,
            reason=f"Clinician case access #{grant.id} revoked",
        )
        db.commit()
    return grant
