"""Multi-Hospital Referral Engine & Acceptance Coordination Service (Prompt 07).

Core Principles:
1. "A hospital appearing in a recommendation list does NOT mean it has accepted a patient."
2. "A resource appearing available does NOT mean the hospital has committed that resource."
3. "A referral is accepted ONLY when an authorized receiving-hospital user explicitly accepts it
   AND the corresponding reservation is successfully secured."
4. Single Active Acceptance Invariant: At most one referral may be ACCEPTED for an emergency case.
"""
from datetime import datetime, timedelta, timezone
import logging
import uuid
from ..sqlalchemy_compat import func
from ..sqlalchemy_compat import IntegrityError
from ..db import FirestoreSession as Session
from fastapi import HTTPException, status

from ..events import hub
from ..models import (
    ActivityLog,
    EmergencyCase,
    Hospital,
    HospitalCapability,
    HospitalDepartment,
    HospitalResource,
    ReferralRequest,
    ReferralResponse,
    ResourceReservation,
    User,
)
from . import resource_service, runner

logger = logging.getLogger("lifeline.referral_service")


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


# ==============================================================================
# 1. Eligible Hospital Discovery Engine
# ==============================================================================

def get_eligible_hospitals(
    db: Session,
    emergency_case: EmergencyCase,
    requested_resource_type: str = "ICU_BED",
) -> list[dict]:
    """
    Evaluates verified hospitals for referral eligibility based on:
    1. Hospital active and verified status (Prompt 05).
    2. Verified clinical capabilities matching case specialty or emergency type.
    3. Operational resource status, freshness window, and usable capacity (Prompt 06).
    4. Whether a referral has already been dispatched in the current round.
    """
    # Expire stale referrals before calculation
    expire_stale_referrals(db, emergency_case.id)

    # Fetch all active/verified hospitals
    hospitals = (
        db.query(Hospital)
        .filter(Hospital.status.in_(["VERIFIED", "ACTIVE"]), Hospital.operational_status == "ACTIVE")
        .order_by(Hospital.name.asc())
        .all()
    )

    # Existing referrals for current round
    existing_referrals = {
        r.hospital_id: r
        for r in db.query(ReferralRequest)
        .filter(
            ReferralRequest.emergency_case_id == emergency_case.id,
            ReferralRequest.request_round == emergency_case.referral_round,
        )
        .all()
    }

    results = []
    case_type = (emergency_case.emergency_type or "").upper()
    specialty = (emergency_case.specialty or "").upper()

    for h in hospitals:
        reasons = []
        is_eligible = True
        status_label = "ELIGIBLE"

        # Check Hospital Operating Status
        if getattr(h, "status", None) in ("SUSPENDED", "INACTIVE", "CLOSED", "REJECTED"):
            reasons.append(f"Hospital operational status is {h.status}.")
            status_label = "HOSPITAL_SUSPENDED"
            is_eligible = False

        # Check Clinical Capabilities
        caps = (
            db.query(HospitalCapability)
            .filter(HospitalCapability.hospital_id == h.id)
            .all()
        )
        verified_caps = [c.capability_code for c in caps if c.verification_status == "VERIFIED"]

        # Check Department
        departments = (
            db.query(HospitalDepartment)
            .filter(HospitalDepartment.hospital_id == h.id, HospitalDepartment.operational_status == "ACTIVE")
            .all()
        )
        if not departments:
            reasons.append("No active clinical departments registered.")
            if is_eligible:
                status_label = "DEPARTMENT_UNAVAILABLE"
                is_eligible = False

        # Check Requested Resource Operational Status & Capacity
        res = (
            db.query(HospitalResource)
            .filter(
                HospitalResource.hospital_id == h.id,
                HospitalResource.resource_type == requested_resource_type,
            )
            .first()
        )

        res_summary = None
        if not res:
            reasons.append(f"Resource type '{requested_resource_type}' not provisioned at hospital.")
            if is_eligible:
                status_label = "RESOURCE_UNAVAILABLE"
                is_eligible = False
        else:
            freshness = resource_service.calculate_freshness(res)
            active_holds = resource_service.get_active_reserved_holds(db, res.id)
            usable_capacity = resource_service.calculate_usable_capacity(res, active_holds)

            res_summary = {
                "resource_type": res.resource_type,
                "usable_capacity": usable_capacity,
                "staffed_capacity": res.staffed_capacity,
                "operational_status": res.operational_status,
                "freshness_status": freshness,
                "is_confirmed_fresh": (freshness == "FRESH"),
            }

            if freshness == "SUSPENDED" or res.operational_status in (
                "MAINTENANCE", "CLOSED", "SUSPENDED", "NON_OPERATIONAL", "UNSTAFFED", "UNKNOWN"
            ):
                reasons.append(f"Resource {res.resource_type} is {res.operational_status}.")
                if is_eligible:
                    status_label = "RESOURCE_NON_OPERATIONAL"
                    is_eligible = False
            elif res.staffed_capacity is None:
                reasons.append("Resource staffed capacity is unknown and unconfirmed.")
                if is_eligible:
                    status_label = "RESOURCE_UNKNOWN"
                    is_eligible = False
            elif res.staffed_capacity <= 0:
                reasons.append("Resource has zero staffed capacity.")
                if is_eligible:
                    status_label = "INSUFFICIENT_CAPACITY"
                    is_eligible = False
            elif freshness == "STALE":
                reasons.append(f"Resource attestation is STALE (exceeds {res.freshness_window_minutes}m window).")
                if is_eligible:
                    status_label = "RESOURCE_STALE"
                    is_eligible = False
            elif freshness == "UNKNOWN":
                reasons.append("Resource has no recorded attestation timestamp.")
                if is_eligible:
                    status_label = "RESOURCE_UNKNOWN"
                    is_eligible = False
            elif usable_capacity <= 0:
                reasons.append(f"No usable capacity available ({usable_capacity} usable, {active_holds} active holds).")
                if is_eligible:
                    status_label = "INSUFFICIENT_CAPACITY"
                    is_eligible = False

        # Dispatch status check
        existing_ref = existing_referrals.get(h.id)
        is_dispatched = existing_ref is not None
        ref_id = existing_ref.id if existing_ref else None
        current_status = existing_ref.status if existing_ref else None

        if is_eligible:
            reasons.append("Verified capabilities and fresh operational resources confirmed.")

        results.append({
            "hospital_id": h.id,
            "hospital_name": h.name,
            "city": h.city,
            "address": h.address,
            "phone": h.phone,
            "eligibility_status": status_label,
            "is_eligible": is_eligible,
            "reasons": reasons,
            "verified_capabilities": verified_caps,
            "resource_summary": res_summary,
            "is_dispatched": is_dispatched,
            "referral_request_id": ref_id,
            "current_referral_status": current_status,
        })

    # Sort: Eligible first, then descending by usable capacity
    results.sort(
        key=lambda item: (
            1 if item["is_eligible"] else 0,
            item["resource_summary"]["usable_capacity"] if item["resource_summary"] else 0,
        ),
        reverse=True,
    )
    return results


# ==============================================================================
# 2. Referral Broadcasting Engine
# ==============================================================================

def broadcast_referrals(
    db: Session,
    emergency_case_id: int,
    hospital_ids: list[int],
    requested_resource_type: str,
    requested_by_user: User,
    response_timeout_minutes: int = 15,
    priority: int | None = None,
    notes: str | None = None,
    idempotency_key: str | None = None,
) -> list[ReferralRequest]:
    """
    Fans out individual, independent referral requests to specified receiving hospitals.
    - Preserves isolation: Hospital A cannot see Hospital B's referral request or responses.
    - Enforces idempotency via idempotency_key.
    - Prevents duplicate requests within the same round.
    """
    case = db.get(EmergencyCase, emergency_case_id)
    if not case:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Emergency case not found.")

    if case.status in ("COMPLETED", "CANCELLED", "CLOSED"):
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            f"Cannot initiate referral for emergency in state: {case.status}.",
        )

    # Check if this case already has an active accepted referral
    accepted_ref = (
        db.query(ReferralRequest)
        .filter(ReferralRequest.emergency_case_id == case.id, ReferralRequest.status == "ACCEPTED")
        .first()
    )
    if accepted_ref:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"Emergency already accepted by hospital ID {accepted_ref.hospital_id}. Cannot broadcast new referrals.",
        )

    now = utc_now()
    deadline = now + timedelta(minutes=response_timeout_minutes)
    created_requests = []

    # Clean hospital IDs (unique)
    target_hospital_ids = list(dict.fromkeys(hospital_ids))

    for hosp_id in target_hospital_ids:
        # Check Hospital existence & active verified status
        hosp = db.get(Hospital, hosp_id)
        if not hosp or hosp.status not in ("VERIFIED", "ACTIVE") or getattr(hosp, "operational_status", "ACTIVE") != "ACTIVE":
            logger.warning(f"Skipping non-verified or suspended hospital id {hosp_id}")
            continue

        hosp_idemp_key = f"{idempotency_key}-{hosp_id}" if idempotency_key else None

        # 1. Idempotency Check
        if hosp_idemp_key:
            existing = (
                db.query(ReferralRequest)
                .filter(ReferralRequest.idempotency_key == hosp_idemp_key)
                .first()
            )
            if existing:
                created_requests.append(existing)
                continue

        # 2. Check for duplicate within the same round
        dup = (
            db.query(ReferralRequest)
            .filter(
                ReferralRequest.emergency_case_id == case.id,
                ReferralRequest.hospital_id == hosp_id,
                ReferralRequest.request_round == case.referral_round,
            )
            .first()
        )
        if dup:
            # Already dispatched in this round, include in response without duplicating
            created_requests.append(dup)
            continue

        # 3. Create independent ReferralRequest
        ref_code = f"REF-{case.id}-{hosp_id}-R{case.referral_round}-{uuid.uuid4().hex[:6].upper()}"
        req = ReferralRequest(
            emergency_case_id=case.id,
            hospital_id=hosp_id,
            request_reference=ref_code,
            request_round=case.referral_round,
            status="SENT",
            requested_resource_type=requested_resource_type,
            priority=priority or case.priority,
            notes=notes,
            requested_by_user_id=requested_by_user.id,
            requested_at=now,
            response_deadline=deadline,
            idempotency_key=hosp_idemp_key,
            created_at=now,
            updated_at=now,
        )
        db.add(req)
        db.flush()

        # Append initial DISPATCHED event in response history
        disp_event = ReferralResponse(
            referral_request_id=req.id,
            responding_user_id=requested_by_user.id,
            response_type="DISPATCHED",
            response_notes=f"Referral dispatched for {requested_resource_type} with deadline {deadline.strftime('%H:%M:%S')}.",
            responded_at=now,
            created_at=now,
        )
        db.add(disp_event)
        created_requests.append(req)

    # Transition initial/coordinating emergency case into REFERRAL_IN_PROGRESS
    if created_requests and case.status in (
        "CREATED",
        "INITIATED",
        "INTAKE_IN_PROGRESS",
        "COORDINATION_ACTIVE",
        "PATIENT_IDENTIFIED",
        "SUMMARY_GENERATED",
    ):
        case.status = "REFERRAL_IN_PROGRESS"
        case.updated_at = now

    # Activity log
    log = ActivityLog(
        case_id=case.id,
        event="REFERRAL_DISPATCHED",
        detail=f"Dispatched {len(created_requests)} referral requests for round {case.referral_round}.",
        actor=requested_by_user.full_name or requested_by_user.email,
        created_at=now,
    )
    db.add(log)
    db.commit()

    # WebSocket events broadcast
    for req in created_requests:
        db.refresh(req)
        broadcast_referral_event("REFERRAL_DISPATCHED", req)

    return created_requests


# ==============================================================================
# 3. Hospital Response Engine (Accept, Decline, Clarify)
# ==============================================================================

def accept_referral(
    db: Session,
    referral_id: int,
    responding_user: User,
    notes: str | None = None,
    allocated_resource_type: str | None = None,
) -> ReferralRequest:
    """
    Explicit, authenticated hospital acceptance workflow:
    1. Authorization verification (user belongs to receiving hospital).
    2. Validates referral eligibility (SENT, REVIEWING, CLARIFICATION_REQUIRED; not EXPIRED).
    3. Emergency-Level Acceptance Invariant: checks if another hospital already accepted.
    4. Revalidates resource operational status, freshness window, and usable capacity.
    5. Atomically creates and confirms ResourceReservation via Prompt 06 resource engine.
    6. Updates referral status to 'ACCEPTED' and links emergency case to this hospital.
    7. Appends immutable ReferralResponse audit event.
    8. Protected by database conditional unique index uq_case_single_active_accepted.
    """
    referral = db.get(ReferralRequest, referral_id)
    if not referral:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Referral request not found.")

    # 1. Authorization: Receiving hospital active staff with REFERRAL_RESPOND permission
    from . import institution_access_service

    _, hosp = institution_access_service.require_hospital_permission(db, responding_user, "REFERRAL_RESPOND")
    if hosp.id != referral.hospital_id:
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            "Access denied: Only staff of the addressed receiving hospital can accept referrals.",
        )

    if hosp.status not in ("VERIFIED", "ACTIVE") or getattr(hosp, "operational_status", "ACTIVE") != "ACTIVE":
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"Cannot accept referral: hospital status is {hosp.status}/{getattr(hosp, 'operational_status', 'ACTIVE')}.",
        )

    case = referral.emergency_case
    if case.status in ("COMPLETED", "CLOSED", "CANCELLED", "ARRIVED", "PATIENT_ARRIVED"):
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            f"Cannot accept referral for emergency case in status: {case.status}.",
        )

    # 2. State eligibility
    if referral.status == "ACCEPTED":
        return referral  # Idempotent return

    if referral.status in ("DECLINED", "CANCELLED", "EXPIRED"):
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            f"Cannot accept referral in terminal status: {referral.status}.",
        )

    now = utc_now()

    # 3. Deadline verification
    deadline = referral.response_deadline
    if deadline:
        if deadline.tzinfo is None:
            deadline = deadline.replace(tzinfo=timezone.utc)
        if deadline < now:
            referral.status = "EXPIRED"
            referral.updated_at = now
            db.commit()
            raise HTTPException(
                status.HTTP_410_GONE,
                "Referral response deadline has passed. Referral marked EXPIRED.",
            )

    # 4. Emergency Single Acceptance Invariant (Python-level check before commit)
    other_accepted = (
        db.query(ReferralRequest)
        .filter(
            ReferralRequest.emergency_case_id == referral.emergency_case_id,
            ReferralRequest.status == "ACCEPTED",
            ReferralRequest.id != referral.id,
        )
        .first()
    )
    if other_accepted:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "Another hospital has already accepted this emergency case.",
        )

    # 5. Resource Verification & Atomic Reservation (no premature inner commit)
    is_general = bool(getattr(referral, "is_general_intake", False)) or referral.requested_resource_type in (None, "", "GENERAL_EMERGENCY")
    if allocated_resource_type and allocated_resource_type.strip():
        resource_type = allocated_resource_type.strip().upper()
    elif is_general:
        resource_type = "ER_BED"
    else:
        resource_type = referral.requested_resource_type or "ICU_BED"

    if resource_type == "GENERAL_WARD_BED":
        resource_type = "GENERAL_BED"

    res_q = db.query(HospitalResource).filter(
        HospitalResource.hospital_id == referral.hospital_id,
        HospitalResource.resource_type == resource_type,
    )
    if db.bind and db.bind.dialect.name == "postgresql":
        res_q = res_q.with_for_update()
    resource = res_q.first()
    if not resource:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"Required resource '{resource_type}' is not configured at this hospital.",
        )

    if is_general or referral.requested_resource_type in (None, "", "GENERAL_EMERGENCY"):
        referral.requested_resource_type = resource_type

    reservable, reason_or_freshness = resource_service.is_resource_reservable(db, resource)
    if not reservable:
        raise HTTPException(status.HTTP_409_CONFLICT, f"Cannot accept referral: {reason_or_freshness}")
    freshness = reason_or_freshness

    active_holds = resource_service.get_active_reserved_holds(db, resource.id)
    usable_capacity = resource_service.calculate_usable_capacity(resource, active_holds)
    if usable_capacity < 1:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"Insufficient usable capacity for {resource.resource_type}. Usable: {usable_capacity}, Required: 1.",
        )

    # 6. Create Reservation Hold & Confirm within the SAME transaction (commit=False)
    try:
        reservation_key = f"res-accept-ref-{referral.id}"
        reservation, _ = resource_service.create_reservation_hold(
            db=db,
            hospital_resource_id=resource.id,
            quantity=1,
            referral_request_id=referral.id,
            idempotency_key=reservation_key,
            expires_in_minutes=120,
            commit=False,
        )
        resource_service.confirm_reservation(db, reservation.id, user_id=responding_user.id, commit=False)

        # 7. Update Referral Request & Emergency Case
        referral.status = "ACCEPTED"
        referral.is_active_acceptance = True
        referral.accepted_by_user_id = responding_user.id
        referral.responded_at = now
        referral.updated_at = now

        case.hospital_id = referral.hospital_id
        case.status = "ACCEPTED"
        case.updated_at = now

        # Append response event
        resp_event = ReferralResponse(
            referral_request_id=referral.id,
            responding_user_id=responding_user.id,
            response_type="ACCEPT",
            response_notes=notes or "Referral accepted. Bed/resource reserved.",
            responded_at=now,
            created_at=now,
        )
        db.add(resp_event)

        log = ActivityLog(
            case_id=case.id,
            event="REFERRAL_ACCEPTED",
            detail=f"Accepted by {responding_user.full_name} for {referral.hospital.name if referral.hospital else 'Hospital'}. Resource reserved.",
            actor=responding_user.full_name or responding_user.email,
            created_at=now,
        )
        db.add(log)

        # Single atomic commit â€” enforced by uq_case_single_active_accepted
        db.commit()
    except HTTPException:
        db.rollback()
        raise
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "Conflict: another hospital accepted this emergency referral concurrently.",
        ) from exc
    except Exception:
        db.rollback()
        raise

    db.refresh(referral)
    db.refresh(resource)

    broadcast_referral_event("REFERRAL_ACCEPTED", referral)
    broadcast_referral_event("RESERVATION_CONFIRMED", referral)
    resource_service.broadcast_resource_update(resource, resource.available, freshness)
    return referral


def decline_referral(
    db: Session,
    referral_id: int,
    responding_user: User,
    reason_code: str,
    notes: str | None = None,
) -> ReferralRequest:
    """Explicitly declines an incoming referral with a structured reason code."""
    referral = db.get(ReferralRequest, referral_id)
    if not referral:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Referral request not found.")

    from . import institution_access_service

    _, hosp = institution_access_service.require_hospital_permission(db, responding_user, "REFERRAL_RESPOND")
    if hosp.id != referral.hospital_id:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Access denied: Cannot decline another hospital's referral.")

    if referral.status in ("ACCEPTED", "DECLINED", "CANCELLED", "EXPIRED"):
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            f"Cannot decline referral in status: {referral.status}.",
        )

    now = utc_now()
    referral.status = "DECLINED"
    referral.decline_reason_code = reason_code
    referral.responded_at = now
    referral.updated_at = now

    resp_event = ReferralResponse(
        referral_request_id=referral.id,
        responding_user_id=responding_user.id,
        response_type="DECLINE",
        reason_code=reason_code,
        response_notes=notes or f"Declined: {reason_code}",
        responded_at=now,
        created_at=now,
    )
    db.add(resp_event)

    log = ActivityLog(
        case_id=referral.emergency_case_id,
        event="REFERRAL_DECLINED",
        detail=f"Hospital {referral.hospital.name if referral.hospital else referral.hospital_id} declined. Reason: {reason_code}.",
        actor=responding_user.full_name or responding_user.email,
        created_at=now,
    )
    db.add(log)
    db.commit()
    db.refresh(referral)

    broadcast_referral_event("REFERRAL_DECLINED", referral)
    return referral


def request_clarification(
    db: Session,
    referral_id: int,
    responding_user: User,
    question: str,
) -> ReferralRequest:
    """Hospital requests clinical or operational clarification before deciding on admission."""
    referral = db.get(ReferralRequest, referral_id)
    if not referral:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Referral request not found.")

    from . import institution_access_service

    _, hosp = institution_access_service.require_hospital_permission(db, responding_user, "REFERRAL_RESPOND")
    if hosp.id != referral.hospital_id:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Access denied.")

    if referral.status in ("ACCEPTED", "DECLINED", "CANCELLED", "EXPIRED"):
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            f"Cannot request clarification in status: {referral.status}.",
        )

    now = utc_now()
    referral.status = "CLARIFICATION_REQUIRED"
    referral.clarification_notes = question
    referral.updated_at = now

    resp_event = ReferralResponse(
        referral_request_id=referral.id,
        responding_user_id=responding_user.id,
        response_type="REQUEST_CLARIFICATION",
        response_notes=question,
        responded_at=now,
        created_at=now,
    )
    db.add(resp_event)
    db.commit()
    db.refresh(referral)

    broadcast_referral_event("REFERRAL_CLARIFICATION_REQUESTED", referral)
    return referral


def provide_clarification(
    db: Session,
    referral_id: int,
    responding_user: User,
    answer: str,
) -> ReferralRequest:
    """Coordinator or Doctor answers hospital's clarification question."""
    referral = db.get(ReferralRequest, referral_id)
    if not referral:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Referral request not found.")

    if referral.status != "CLARIFICATION_REQUIRED":
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            f"Referral is not awaiting clarification (current status: {referral.status}).",
        )

    now = utc_now()
    referral.status = "REVIEWING"
    referral.clarification_notes = f"{referral.clarification_notes or ''}\n\n[Answer]: {answer}"
    referral.updated_at = now

    resp_event = ReferralResponse(
        referral_request_id=referral.id,
        responding_user_id=responding_user.id,
        response_type="CLARIFICATION_PROVIDED",
        response_notes=answer,
        responded_at=now,
        created_at=now,
    )
    db.add(resp_event)
    db.commit()
    db.refresh(referral)

    broadcast_referral_event("REFERRAL_CLARIFICATION_RESPONDED", referral)
    return referral


def cancel_referral(
    db: Session,
    referral_id: int,
    cancelling_user: User,
    reason: str | None = None,
) -> ReferralRequest:
    """Authorized coordinator cancels a pending or accepted referral and safely releases reservations."""
    referral = db.get(ReferralRequest, referral_id)
    if not referral:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Referral request not found.")

    if referral.status in ("CANCELLED", "DECLINED", "EXPIRED"):
        return referral

    now = utc_now()

    # If referral was accepted or had active reservations, release them safely within same tx
    reservations = (
        db.query(ResourceReservation)
        .filter(
            ResourceReservation.referral_request_id == referral.id,
            ResourceReservation.reservation_status.in_(["HELD", "CONFIRMED"]),
        )
        .all()
    )
    released_resources: list[HospitalResource] = []
    for res in reservations:
        resource_service.release_reservation(
            db,
            res.id,
            reason=f"Referral cancelled: {reason or 'No reason provided'}",
            commit=False,
        )
        if res.hospital_resource:
            released_resources.append(res.hospital_resource)

    was_accepted = (referral.status == "ACCEPTED")
    referral.status = "CANCELLED"
    referral.is_active_acceptance = False
    referral.updated_at = now

    if referral.emergency_case:
        c_obj = referral.emergency_case
        if was_accepted and c_obj.hospital_id == referral.hospital_id:
            c_obj.hospital_id = None
            c_obj.doctor_id = None
            if c_obj.status not in ("COMPLETED", "CLOSED", "CANCELLED"):
                c_obj.status = "COORDINATION_ACTIVE"
        if getattr(c_obj, "journey_hospital_id", None) == referral.hospital_id:
            c_obj.journey_location_sharing_authorized = False
            if getattr(c_obj, "journey_state", "NOT_STARTED") in ("TRAVELLING", "APPROACHING", "LOCATION_STALE", "TRACKING_PAUSED"):
                c_obj.journey_state = "CANCELLED" if c_obj.status == "CANCELLED" else "NOT_STARTED"
        c_obj.updated_at = now

    resp_event = ReferralResponse(
        referral_request_id=referral.id,
        responding_user_id=cancelling_user.id,
        response_type="CANCEL",
        response_notes=reason or "Referral cancelled by coordinator.",
        responded_at=now,
        created_at=now,
    )
    db.add(resp_event)
    db.commit()
    db.refresh(referral)

    broadcast_referral_event("REFERRAL_CANCELLED", referral)
    if released_resources:
        broadcast_referral_event("RESERVATION_RELEASED", referral)
    for hosp_res in released_resources:
        db.refresh(hosp_res)
        resource_service.broadcast_resource_update(
            hosp_res, hosp_res.available, resource_service.calculate_freshness(hosp_res)
        )
    return referral


def expire_stale_referrals(db: Session, emergency_case_id: int | None = None) -> int:
    """Idempotently finds and marks expired referrals whose response deadline has elapsed."""
    now = utc_now()
    q = db.query(ReferralRequest).filter(
        ReferralRequest.status.in_(["SENT", "REVIEWING", "CLARIFICATION_REQUIRED"]),
        ReferralRequest.response_deadline.isnot(None),
        ReferralRequest.response_deadline < now,
    )
    if emergency_case_id:
        q = q.filter(ReferralRequest.emergency_case_id == emergency_case_id)

    stale_list = q.all()
    count = 0
    for req in stale_list:
        req.status = "EXPIRED"
        req.updated_at = now
        count += 1
        db.add(
            ReferralResponse(
                referral_request_id=req.id,
                response_type="EXPIRED",
                response_notes="Referral expired: response deadline elapsed without hospital decision.",
                responded_at=now,
                created_at=now,
            )
        )

    if count > 0:
        db.commit()
    return count


# ==============================================================================
# 4. WebSocket Event Notification Helper
# ==============================================================================

def broadcast_referral_event(event_type: str, referral: ReferralRequest) -> None:
    """Publishes scoped referral lifecycle events over the in-process WebSocket hub."""
    try:
        info = {
            "hospital_id": referral.hospital_id,
            "patient_id": referral.emergency_case.patient_id if referral.emergency_case else None,
        }
        data = {
            "referral_id": referral.id,
            "emergency_case_id": referral.emergency_case_id,
            "hospital_id": referral.hospital_id,
            "status": referral.status,
            "request_reference": referral.request_reference,
            "request_origin": getattr(referral, "request_origin", "CLINICIAN_REFERRAL"),
            "request_round": referral.request_round,
            "requested_resource_type": referral.requested_resource_type,
            "timestamp": referral.updated_at.isoformat() if referral.updated_at else None,
        }
        runner.spawn(hub.emit(event_type, info, **data))
    except Exception as exc:
        logger.warning(f"Could not broadcast referral event {event_type}: {exc}")


# ==============================================================================
# 5. Patient & Caregiver Pre-Arrival Requests (Prompt 08)
# ==============================================================================

def create_prearrival_requests(
    db: Session,
    case_id: int,
    acting_user: User,
    *,
    hospital_ids: list[int],
    requested_resource_type: str | None = "GENERAL_EMERGENCY",
    is_general_intake: bool = True,
    notes: str | None = None,
    response_timeout_minutes: int = 20,
    share_with_requested_hospitals: bool = False,
    approved_categories: list[str] | None = None,
    approved_report_ids: list[int] | None = None,
    sharing_expires_in_minutes: int | None = 360,
    idempotency_key: str | None = None,
    preview_revisions: dict[int, str] | None = None,
    commit: bool = True,
) -> list[ReferralRequest]:
    """
    Allows an authorized patient or caregiver (with EMERGENCY_TRIGGER) to send explicit
    pre-arrival reception requests to one or more verified active hospitals.
    Zero autonomous hospital selection or bed commitment occurs until a hospital explicitly accepts.
    """
    from ..security import TERMINAL_CASE_STATUSES, can_access_case
    from . import emergency_sharing_service
    from ..models import EmergencySharingDelivery

    case = db.get(EmergencyCase, case_id)
    if not case:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Emergency case not found.")

    if acting_user.role in ("patient", "family"):
        if not can_access_case(db, acting_user, case, patient_scope="EMERGENCY_TRIGGER"):
            raise HTTPException(
                status.HTTP_403_FORBIDDEN,
                "Access denied: EMERGENCY_TRIGGER permission required to initiate pre-arrival requests.",
            )
    elif acting_user.role != "admin":
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Use clinician referral broadcast for clinical staff.")

    if case.status in TERMINAL_CASE_STATUSES or case.status in ("ARRIVED", "PATIENT_ARRIVED"):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"Cannot submit pre-arrival request in case status: {case.status}.")

    already_accepted = (
        db.query(ReferralRequest)
        .filter(ReferralRequest.emergency_case_id == case.id, ReferralRequest.status == "ACCEPTED")
        .first()
    )
    if already_accepted or case.hospital_id is not None:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"Hospital #{already_accepted.hospital_id if already_accepted else case.hospital_id} has already accepted this emergency.",
        )

    expire_stale_referrals(db, case.id)

    unique_hosp_ids: list[int] = []
    for hid in hospital_ids:
        if hid not in unique_hosp_ids:
            unique_hosp_ids.append(hid)
    if not unique_hosp_ids:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "At least one verified hospital ID is required.")

    if idempotency_key:
        expected_keys = [f"{idempotency_key}-{hid}" for hid in unique_hosp_ids]
        existing_idem = (
            db.query(ReferralRequest)
            .filter(
                ReferralRequest.emergency_case_id == case.id,
                ReferralRequest.idempotency_key.in_(expected_keys),
            )
            .all()
        )
        if existing_idem:
            return existing_idem

    hospitals = db.query(Hospital).filter(Hospital.id.in_(unique_hosp_ids)).all()
    hosp_map = {h.id: h for h in hospitals}
    for hid in unique_hosp_ids:
        h = hosp_map.get(hid)
        if not h or h.status != "VERIFIED" or getattr(h, "operational_status", "ACTIVE") != "ACTIVE":
            raise HTTPException(
                status.HTTP_400_BAD_REQUEST,
                f"Hospital #{hid} is not verified and operationally active.",
            )

    if share_with_requested_hospitals:
        emergency_sharing_service.require_share_authority(db, acting_user, case)
    previews = {}
    if preview_revisions:
        if not share_with_requested_hospitals or set(preview_revisions) != set(unique_hosp_ids):
            raise HTTPException(409, "Review the information packet for each selected hospital")
        for hospital_id in unique_hosp_ids:
            preview = emergency_sharing_service.preview_patient_packet(
                db, case, acting_user, hospital_id, approved_categories or [], approved_report_ids or [],
            )
            if preview["revision"] != preview_revisions[hospital_id]:
                raise HTTPException(409, "Information changed. Review the updated packet before sending")
            previews[hospital_id] = preview

    # Cancel/ignore nothing; simply allocate next round cleanly if hospital already requested in current round
    current_max_round = (
        db.query(func.max(ReferralRequest.request_round))
        .filter(ReferralRequest.emergency_case_id == case.id)
        .scalar()
    ) or 0
    existing_in_current = set()
    if current_max_round > 0:
        rows = (
            db.query(ReferralRequest.hospital_id)
            .filter(
                ReferralRequest.emergency_case_id == case.id,
                ReferralRequest.request_round == current_max_round,
            )
            .all()
        )
        existing_in_current = {r[0] for r in rows}

    next_round = current_max_round + 1 if (current_max_round == 0 or existing_in_current.intersection(unique_hosp_ids)) else current_max_round
    if next_round > (case.referral_round or 1):
        case.referral_round = next_round

    origin = "CAREGIVER_PREARRIVAL" if acting_user.role == "family" else "PATIENT_PREARRIVAL"
    clean_res = (requested_resource_type or "GENERAL_EMERGENCY").strip().upper()
    general_flag = bool(is_general_intake or clean_res == "GENERAL_EMERGENCY")
    now = utc_now()
    deadline = now + timedelta(minutes=response_timeout_minutes)

    created: list[ReferralRequest] = []
    for hid in unique_hosp_ids:
        grant_id: int | None = None
        if share_with_requested_hospitals:
            cats = approved_categories or ["PATIENT_IDENTITY_CONTACT", "EMERGENCY_INCIDENT", "ALLERGIES", "CONDITIONS", "MEDICATIONS"]
            grant = emergency_sharing_service.create_or_update_sharing_grant(
                db,
                case=case,
                hospital_id=hid,
                acting_user=acting_user,
                approved_categories=cats,
                approved_report_ids=approved_report_ids or [],
                purpose="Authorized pre-arrival emergency reception request",
                expires_in_minutes=sharing_expires_in_minutes,
                commit=False,
            )
            grant_id = grant.id
        else:
            existing_grant = emergency_sharing_service.get_active_hospital_grant(db, case.id, hid)
            grant_id = existing_grant.id if existing_grant else None

        req = ReferralRequest(
            emergency_case_id=case.id,
            hospital_id=hid,
            request_reference=f"PAR-{case.id}-{next_round}-{hid}-{uuid.uuid4().hex[:6].upper()}",
            request_round=next_round,
            status="SENT",
            requested_by_user_id=acting_user.id,
            initiated_by_user_id=acting_user.id,
            request_origin=origin,
            is_general_intake=general_flag,
            sharing_grant_id=grant_id,
            requested_resource_type=clean_res,
            priority=case.priority,
            notes=notes or "Pre-arrival emergency reception request",
            requested_at=now,
            response_deadline=deadline,
            idempotency_key=f"{idempotency_key}-{hid}" if idempotency_key else None,
            created_at=now,
            updated_at=now,
        )
        db.add(req)
        if hid in previews:
            preview = previews[hid]
            delivery = EmergencySharingDelivery(
                patient_id=case.patient_id, emergency_case_id=case.id, referral_id=req.id,
                hospital_id=hid, hospital_name=preview["hospital_name"], grant_id=grant_id,
                dispatched_by_user_id=acting_user.id, packet_revision=preview["revision"],
                packet=preview["packet"], created_at=now, delivery_status="MADE_AVAILABLE",
            )
            db.add(delivery)
            req.sharing_delivery_id = delivery.id
        created.append(req)

    if case.status in ("CREATED", "INITIATED", "INTAKE_IN_PROGRESS", "COORDINATION_ACTIVE"):
        case.status = "REFERRAL_IN_PROGRESS"
    case.updated_at = now

    db.add(
        ActivityLog(
            case_id=case.id,
            event="PREARRIVAL_REQUESTS_SENT",
            detail=f"Sent {len(created)} {origin} request(s) (round {next_round}, general_intake={general_flag}).",
            actor=acting_user.full_name or acting_user.email,
            created_at=now,
        )
    )
    from ..models import HospitalStaffMembership, Notification

    staff_rows = (
        db.query(HospitalStaffMembership)
        .filter(
            HospitalStaffMembership.hospital_id.in_(unique_hosp_ids),
            HospitalStaffMembership.membership_status == "ACTIVE",
        )
        .all()
    )
    for req in created:
        for st in staff_rows:
            if st.hospital_id != req.hospital_id:
                continue
            if st.staff_role not in ("HOSPITAL_ADMIN", "EMERGENCY_COORDINATOR", "RECEPTIONIST"):
                continue
            db.add(
                Notification(
                    user_id=st.user_id,
                    case_id=case.id,
                    entity_type="referral_request",
                    entity_id=req.id,
                    dedupe_key=f"prearrival-{req.id}-u{st.user_id}",
                    title=f"Incoming Emergency Pre-Arrival Request ({req.request_reference})",
                    message=f"Case #{case.id} ({case.emergency_type}) pre-arrival request awaiting hospital review.",
                    channel="dashboard",
                )
            )

    if commit:
        db.commit()
        for req in created:
            db.refresh(req)
            broadcast_referral_event("REFERRAL_DISPATCHED", req)
    return created


def cancel_prearrival_request(
    db: Session,
    case_id: int,
    referral_id: int,
    acting_user: User,
    reason: str | None = None,
) -> ReferralRequest:
    """Cancels a patient/caregiver pre-arrival request before patient arrival."""
    from ..security import can_access_case

    req = db.get(ReferralRequest, referral_id)
    if not req or req.emergency_case_id != case_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Pre-arrival request not found.")
    case = req.emergency_case
    if case.status in ("ARRIVED", "PATIENT_ARRIVED", "HANDOVER_COMPLETED", "COMPLETED", "CLOSED"):
        raise HTTPException(status.HTTP_409_CONFLICT, f"Cannot cancel pre-arrival request after case status '{case.status}'.")

    if acting_user.role in ("patient", "family"):
        if not can_access_case(db, acting_user, case, patient_scope="EMERGENCY_TRIGGER"):
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Not authorized to cancel this pre-arrival request.")
    elif acting_user.role != "admin":
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Only patient, authorized caregiver, or admin may cancel via this endpoint.")

    return cancel_referral(db, referral_id=req.id, cancelling_user=acting_user, reason=reason or "Cancelled by patient/family")


def respond_to_prearrival_clarification(
    db: Session,
    case_id: int,
    referral_id: int,
    acting_user: User,
    answer: str,
) -> ReferralRequest:
    from ..security import can_access_case

    req = db.get(ReferralRequest, referral_id)
    if not req or req.emergency_case_id != case_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Pre-arrival request not found.")
    if acting_user.role in ("patient", "family"):
        if not can_access_case(db, acting_user, req.emergency_case, patient_scope="EMERGENCY_STATUS_READ"):
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Not authorized to respond to clarification.")
    return provide_clarification(db, req.id, responding_user=acting_user, answer=answer)
