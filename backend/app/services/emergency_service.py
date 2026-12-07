"""Emergency Orchestration Service (Prompt 08).

Manages the active emergency lifecycle, live incident intake, location updates,
arrival coordination, and reservation consumption.

Core Principle: "Move Information Before the Patient, Not After."
"""
from datetime import datetime, timezone
import logging
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from fastapi import HTTPException, status

from ..events import hub
from ..models import (
    ActivityLog,
    Doctor,
    EmergencyCase,
    EmergencyCaseAccessGrant,
    EmergencyIncidentReport,
    HandoverAcknowledgement,
    ClinicalHandover,
    Hospital,
    HospitalResource,
    HouseholdAccountMembership,
    HouseholdMember,
    Patient,
    ReferralRequest,
    ResourceReservation,
    User,
)
from ..schemas import EmergencyIncidentReportIn, SOSInitiateIn
from ..security import TERMINAL_CASE_STATUSES, can_access_case
from . import access_service, resource_service, runner

logger = logging.getLogger("lifeline.emergency_service")

ALLOWED_CASE_TRANSITIONS: dict[str, set[str]] = {
    "CREATED": {"INTAKE_IN_PROGRESS", "COORDINATION_ACTIVE", "REFERRAL_IN_PROGRESS", "COMPLETED", "CANCELLED"},
    "INITIATED": {"INTAKE_IN_PROGRESS", "COORDINATION_ACTIVE", "REFERRAL_IN_PROGRESS", "COMPLETED", "CANCELLED"},
    "PATIENT_IDENTIFIED": {"INTAKE_IN_PROGRESS", "COORDINATION_ACTIVE", "REFERRAL_IN_PROGRESS", "COMPLETED", "CANCELLED"},
    "SUMMARY_GENERATED": {"INTAKE_IN_PROGRESS", "COORDINATION_ACTIVE", "REFERRAL_IN_PROGRESS", "COMPLETED", "CANCELLED"},
    "INTAKE_IN_PROGRESS": {"COORDINATION_ACTIVE", "REFERRAL_IN_PROGRESS", "COMPLETED", "CANCELLED"},
    "COORDINATION_ACTIVE": {"REFERRAL_IN_PROGRESS", "COMPLETED", "CANCELLED"},
    "REFERRAL_IN_PROGRESS": {"COORDINATION_ACTIVE", "COMPLETED", "CANCELLED"},
    "ACCEPTED": {"IN_TRANSIT", "COMPLETED", "CANCELLED"},
    "HOSPITAL_ACCEPTED": {"IN_TRANSIT", "COMPLETED", "CANCELLED"},
    "ROOM_RESERVED": {"IN_TRANSIT", "COMPLETED", "CANCELLED"},
    "DOCTOR_ASSIGNED": {"IN_TRANSIT", "COMPLETED", "CANCELLED"},
    "IN_TRANSIT": {"REFERRAL_IN_PROGRESS", "COMPLETED", "CANCELLED"},
    "ARRIVED": {"HANDOVER_COMPLETED", "COMPLETED"},
    "PATIENT_ARRIVED": {"HANDOVER_COMPLETED", "COMPLETED"},
    "HANDOVER_COMPLETED": {"COMPLETED", "CLOSED"},
    "COMPLETED": set(),
    "CLOSED": set(),
    "CANCELLED": set(),
}


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def broadcast_emergency_event(event_type: str, case: EmergencyCase, extra: dict | None = None) -> None:
    """Broadcast scoped emergency lifecycle events across the WebSocket event hub."""
    try:
        info = {
            "case_id": case.id,
            "patient_id": case.patient_id,
            "hospital_id": case.hospital_id,
            "doctor_id": case.doctor_id,
            "status": case.status,
            "eta_minutes": case.eta_minutes,
        }
        runner.spawn(hub.emit(event_type, info, **(extra or {})))
    except Exception as exc:  # pragma: no cover
        logger.warning("Failed to broadcast WebSocket event %s: %s", event_type, exc)


# ==============================================================================
# 1. SOS Initiation Engine
# ==============================================================================

def initiate_sos(
    db: Session,
    user: User,
    data: SOSInitiateIn,
) -> tuple[EmergencyCase, bool]:
    """
    Initiates an emergency case with strict idempotency and authorization.
    Returns: (EmergencyCase, is_created: bool)
    """
    now = utc_now()

    # 1. Resolve canonical Patient ID & verify explicit EMERGENCY_TRIGGER authorization
    patient_id: int | None = None
    authorization_context = "PATIENT_SELF"
    if user.role in ("patient", "family"):
        if data.patient_id:
            target = db.get(Patient, data.patient_id)
            if not target:
                raise HTTPException(status.HTTP_404_NOT_FOUND, "Target patient profile not found.")
            if target.user_id == user.id:
                patient_id = target.id
                authorization_context = "PATIENT_SELF"
            else:
                access_service.require_patient_scope(
                    db,
                    user,
                    target.id,
                    "EMERGENCY_TRIGGER",
                    detail="Access denied: You do not hold EMERGENCY_TRIGGER permission for this health profile.",
                )
                patient_id = target.id
                authorization_context = (
                    "REPRESENTATIVE_MANAGED"
                    if access_service.is_representative_manager(db, user, target.id)
                    else "CAREGIVER_GRANT"
                )
        else:
            patient = db.query(Patient).filter(Patient.user_id == user.id).first()
            if not patient:
                raise HTTPException(
                    status.HTTP_403_FORBIDDEN,
                    "No self health profile found; specify an authorized target patient_id with EMERGENCY_TRIGGER permission.",
                )
            patient_id = patient.id
            authorization_context = "PATIENT_SELF"
    elif user.role in ("doctor", "admin"):
        if not data.patient_id:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "Doctor/Coordinator must specify target patient_id.")
        patient = db.get(Patient, data.patient_id)
        if not patient:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Target patient not found.")
        patient_id = patient.id
        authorization_context = "CLINICIAN_INITIATED"
    else:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Role not authorized to initiate emergency.")

    # Optional household context validation
    resolved_household_id: int | None = data.household_id
    if resolved_household_id is not None:
        acc_m = (
            db.query(HouseholdAccountMembership)
            .filter(
                HouseholdAccountMembership.household_id == resolved_household_id,
                HouseholdAccountMembership.user_id == user.id,
                HouseholdAccountMembership.status == "ACTIVE",
            )
            .first()
        )
        hm = (
            db.query(HouseholdMember)
            .filter(
                HouseholdMember.household_id == resolved_household_id,
                HouseholdMember.patient_id == patient_id,
                HouseholdMember.membership_status == "ACTIVE",
            )
            .first()
        )
        if not acc_m or not hm:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Invalid household context for user or target patient.")

    # 2. Idempotency Check (verified against resolved patient scope)
    if data.idempotency_key:
        existing = (
            db.query(EmergencyCase)
            .filter(EmergencyCase.idempotency_key == data.idempotency_key)
            .first()
        )
        if existing:
            if existing.patient_id != patient_id:
                raise HTTPException(status.HTTP_409_CONFLICT, "Idempotency key belongs to another patient.")
            return existing, False

    # 3. Prevent duplicate simultaneous active emergencies for same patient
    active_case = (
        db.query(EmergencyCase)
        .filter(
            EmergencyCase.patient_id == patient_id,
            EmergencyCase.status.notin_(TERMINAL_CASE_STATUSES),
        )
        .first()
    )
    if active_case:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"An active emergency (Case #{active_case.id}) is already in progress for this patient.",
        )

    # 4. Create EmergencyCase with zero autonomous hospital/doctor/resource assignment
    case = EmergencyCase(
        patient_id=patient_id,
        hospital_id=None,
        doctor_id=None,
        eta_minutes=None,
        initial_eta_minutes=None,
        emergency_type=data.emergency_type,
        symptoms=data.symptoms,
        lat=data.lat,
        lng=data.lng,
        current_lat=data.lat,
        current_lng=data.lng,
        status="CREATED",
        checklist=[],
        reserved_resources=[],
        origin_type=data.origin_type,
        initiated_by_user_id=user.id,
        household_id=resolved_household_id,
        authorization_context=authorization_context,
        location_source=data.location_source or "DEVICE_GPS",
        location_accuracy_meters=data.location_accuracy_meters,
        idempotency_key=data.idempotency_key,
        created_at=now,
        updated_at=now,
    )
    db.add(case)
    db.flush()

    if user.role == "doctor":
        db.add(
            EmergencyCaseAccessGrant(
                emergency_case_id=case.id,
                doctor_user_id=user.id,
                granted_by_user_id=user.id,
                purpose="CLINICIAN_INITIATED_SOS",
                status="ACTIVE",
                created_at=now,
            )
        )

    access_service.log_access_audit(
        db,
        user.id,
        "EMERGENCY_SOS_INITIATED",
        patient_id=patient_id,
        household_id=resolved_household_id,
        permission_scope="EMERGENCY_TRIGGER",
        outcome="ALLOWED",
        entity_type="emergency_case",
        entity_id=case.id,
        detail=f"Authorization context: {authorization_context}",
    )

    # 5. Log activity
    log = ActivityLog(
        case_id=case.id,
        event="EMERGENCY_INITIATED",
        detail=f"Emergency SOS initiated for {data.emergency_type} via {data.origin_type}.",
        actor=user.full_name or user.email,
        created_at=now,
    )
    db.add(log)

    # 6. If initial symptoms or text provided, create initial incident report
    if data.symptoms:
        rep = EmergencyIncidentReport(
            emergency_case_id=case.id,
            reporter_user_id=user.id,
            reporter_type=user.role.upper(),
            reporter_role=user.role,
            report_type="TEXT",
            reported_text=data.symptoms,
            observed_at=now,
            received_at=now,
            location_latitude=data.lat,
            location_longitude=data.lng,
            location_accuracy_meters=data.location_accuracy_meters,
            verification_status="UNVERIFIED",
            created_at=now,
        )
        db.add(rep)

    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        if data.idempotency_key:
            existing = (
                db.query(EmergencyCase)
                .filter(EmergencyCase.idempotency_key == data.idempotency_key)
                .first()
            )
            if existing:
                return existing, False
        raise HTTPException(status.HTTP_409_CONFLICT, "Conflict creating emergency case.") from exc

    db.refresh(case)

    # Trigger non-blocking information-only AI retrieval & summary brief
    runner.start_case(case.id)

    broadcast_emergency_event("EMERGENCY_INITIATED", case)
    return case, True


# ==============================================================================
# 2. Live Incident Intake Engine
# ==============================================================================

def submit_incident_report(
    db: Session,
    case_id: int,
    user: User,
    data: EmergencyIncidentReportIn,
) -> tuple[EmergencyIncidentReport, bool]:
    """
    Submits an evidence-preserved incident report (patient, witness, family, doctor).
    Returns: (EmergencyIncidentReport, is_created: bool)
    """
    case = db.get(EmergencyCase, case_id)
    if not case:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Emergency case not found.")

    if user.role != "admin" and not can_access_case(db, user, case, patient_scope="INCIDENT_REPORT_CREATE"):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Not authorized to submit incident reports for this case.")

    if case.status in TERMINAL_CASE_STATUSES:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            f"Cannot submit incident reports for emergency in terminal state: {case.status}.",
        )

    # 1. Idempotency Check
    if data.idempotency_key:
        existing = (
            db.query(EmergencyIncidentReport)
            .filter(EmergencyIncidentReport.idempotency_key == data.idempotency_key)
            .first()
        )
        if existing:
            return existing, False

    # 2. Parent report validation for corrections/amendments
    if data.parent_report_id:
        parent = db.get(EmergencyIncidentReport, data.parent_report_id)
        if not parent or parent.emergency_case_id != case.id:
            raise HTTPException(
                status.HTTP_404_NOT_FOUND,
                "Parent incident report not found for correction.",
            )

    now = utc_now()
    # Clinician confirmations are recorded only when doctor/admin submits
    verification_status = "CLINICIAN_CONFIRMED" if user.role in ("doctor", "admin") else "UNVERIFIED"

    rep = EmergencyIncidentReport(
        emergency_case_id=case.id,
        reporter_user_id=user.id,
        reporter_type=data.reporter_type.upper(),
        reporter_role=user.role,
        report_type=data.report_type.upper(),
        reported_text=data.reported_text.strip(),
        observed_at=data.observed_at or now,
        received_at=now,
        location_latitude=data.location_latitude,
        location_longitude=data.location_longitude,
        location_accuracy_meters=data.location_accuracy_meters,
        audio_storage_url=data.audio_storage_url,
        transcription_status=data.transcription_status or "NONE",
        verification_status=verification_status,
        parent_report_id=data.parent_report_id,
        idempotency_key=data.idempotency_key,
        created_at=now,
    )
    db.add(rep)

    # Activity log
    log = ActivityLog(
        case_id=case.id,
        event="INCIDENT_REPORT_RECEIVED",
        detail=f"{data.reporter_type} reported {data.report_type}: '{data.reported_text[:60]}...'",
        actor=user.full_name or user.email,
        created_at=now,
    )
    db.add(log)

    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        if data.idempotency_key:
            existing = (
                db.query(EmergencyIncidentReport)
                .filter(EmergencyIncidentReport.idempotency_key == data.idempotency_key)
                .first()
            )
            if existing:
                return existing, False
        raise HTTPException(status.HTTP_409_CONFLICT, "Conflict saving incident report.") from exc

    db.refresh(rep)

    broadcast_emergency_event(
        "INCIDENT_REPORT_RECEIVED",
        case,
        extra={"incident_report_id": rep.id, "reporter_type": rep.reporter_type},
    )
    return rep, True


# ==============================================================================
# 3. Location & Status Updates
# ==============================================================================

def update_emergency_location(
    db: Session,
    case_id: int,
    user: User,
    lat: float,
    lng: float,
    location_source: str = "DEVICE_GPS",
    accuracy_meters: float | None = None,
) -> EmergencyCase:
    """Updates live emergency location coordinates with case-level authorization."""
    case = db.get(EmergencyCase, case_id)
    if not case:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Emergency case not found.")

    if user.role != "admin" and not can_access_case(db, user, case):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Not authorized to update location for this emergency case.")

    if case.status in TERMINAL_CASE_STATUSES:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"Cannot update location in terminal status: {case.status}.")

    now = utc_now()
    case.current_lat = lat
    case.current_lng = lng
    case.location_source = location_source
    case.location_accuracy_meters = accuracy_meters
    case.updated_at = now

    log = ActivityLog(
        case_id=case.id,
        event="INCIDENT_LOCATION_UPDATED",
        detail=f"Location updated to ({lat:.5f}, {lng:.5f}) via {location_source}.",
        actor=user.full_name or user.email,
        created_at=now,
    )
    db.add(log)
    db.commit()
    db.refresh(case)

    broadcast_emergency_event("INCIDENT_LOCATION_UPDATED", case)
    return case


def transition_status(
    db: Session,
    case_id: int,
    user: User,
    new_status: str,
    reason: str | None = None,
) -> EmergencyCase:
    """Enforces authorized, valid state transitions on EmergencyCase.
    Hospital acceptance MUST occur via referral_service.accept_referral and physical arrival via record_patient_arrival.
    """
    case = db.get(EmergencyCase, case_id)
    if not case:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Emergency case not found.")

    if user.role != "admin" and not can_access_case(db, user, case):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Not authorized to update status for this emergency case.")

    target = (new_status or "").strip().upper()
    if target == case.status:
        return case

    if target in ("ACCEPTED", "HOSPITAL_ACCEPTED"):
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            "Hospital acceptance cannot be set directly via status update; use referral acceptance.",
        )
    if target in ("ARRIVED", "PATIENT_ARRIVED"):
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            "Patient arrival must be confirmed by the receiving hospital via the /arrival endpoint.",
        )
    if target in ("PATIENT_IDENTIFIED", "SUMMARY_GENERATED", "DOCTOR_ASSIGNED", "ROOM_RESERVED"):
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            f"Legacy operational status '{target}' cannot be used for direct state transitions.",
        )

    allowed = ALLOWED_CASE_TRANSITIONS.get(case.status, set())
    if target not in allowed:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            f"Invalid emergency state transition: {case.status} -> {target}.",
        )

    now = utc_now()
    old_status = case.status
    case.status = target
    case.updated_at = now

    if target in ("COMPLETED", "CLOSED"):
        case.completed_at = now
        case.case_closed_at = now

    log = ActivityLog(
        case_id=case.id,
        event="EMERGENCY_STATUS_UPDATED",
        detail=f"Status transitioned from {old_status} to {target}. {reason or ''}".strip(),
        actor=user.full_name or user.email,
        created_at=now,
    )
    db.add(log)
    db.commit()
    db.refresh(case)

    broadcast_emergency_event("EMERGENCY_STATUS_UPDATED", case, extra={"previous_status": old_status})
    return case


def assign_doctor(
    db: Session,
    case_id: int,
    doctor_id: int,
    acting_user: User,
) -> EmergencyCase:
    """Explicit authorized doctor assignment within receiving hospital scope.
    Does not mutate emergency lifecycle status or bypass hospital acceptance.
    """
    case = db.get(EmergencyCase, case_id)
    doc = db.get(Doctor, doctor_id)
    if not case or not doc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Case or doctor not found.")

    if case.status in TERMINAL_CASE_STATUSES:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"Cannot assign doctor in terminal state: {case.status}.")

    if not case.hospital_id:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "Receiving hospital must explicitly accept the case before assigning a treating doctor.",
        )

    if acting_user.role == "hospital":
        from . import institution_access_service

        _, hosp = institution_access_service.require_hospital_permission(
            db, acting_user, "DOCTOR_ASSIGNMENT_COORDINATE"
        )
        if case.hospital_id != hosp.id or doc.hospital_id != hosp.id:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Case or doctor does not belong to your hospital.")
    elif acting_user.role != "admin":
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Not authorized to assign doctors.")
    elif doc.hospital_id != case.hospital_id:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Doctor does not belong to the accepting hospital.")

    from . import doctor_assignment_service, doctor_availability_service, encounter_service, institution_access_service
    from ..models import DoctorAssignment
    from ..schemas import DoctorAssignmentCreateIn

    if getattr(doc, "credential_status", "PENDING_REVIEW") != "VERIFIED":
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"Doctor cannot be assigned: clinical credential status is '{getattr(doc, 'credential_status', 'UNKNOWN')}' (must be VERIFIED).",
        )
    doc_mem = institution_access_service.get_active_staff_membership(db, doc.user) if doc.user else None
    if not doc_mem or doc_mem.hospital_id != doc.hospital_id or doc_mem.staff_role != "DOCTOR":
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "Doctor does not hold an ACTIVE DOCTOR staff membership at the hospital.",
        )

    hosp = db.get(Hospital, case.hospital_id)
    enc, _ = encounter_service.create_or_link_referral_encounter(
        db,
        case=case,
        hospital_id=case.hospital_id,
        actor_user=acting_user,
        register_immediately=False,
        commit=False,
    )

    # Mark superseded primary assignments on this encounter if reassigning to a new doctor
    if case.doctor_id and case.doctor_id != doc.id:
        prev_assigns = (
            db.query(DoctorAssignment)
            .filter(
                DoctorAssignment.patient_encounter_id == enc.id,
                DoctorAssignment.doctor_id == case.doctor_id,
                DoctorAssignment.assignment_type.in_(["INITIAL_ASSESSMENT", "PRIMARY_TREATING"]),
                DoctorAssignment.assignment_status.in_(["REQUESTED", "ASSIGNED", "ACKNOWLEDGED", "IN_PROGRESS"]),
            )
            .all()
        )
        for pa in prev_assigns:
            prev_st = pa.assignment_status
            pa.assignment_status = "TRANSFERRED"
            pa.completed_at = utc_now()
            doctor_assignment_service._record_history(
                db,
                assignment_id=pa.id,
                prev_status=prev_st,
                new_status="TRANSFERRED",
                actor_user_id=acting_user.id,
                reason=f"Reassigned primary clinician to Doctor #{doc.id}",
            )
        prev_doc = db.get(Doctor, case.doctor_id)
        if prev_doc:
            doctor_availability_service.reconcile_doctor_projection(db, prev_doc)

    # Route cleanly through authoritative assignment service (creates DoctorAssignment + history + primary projection)
    already_active = (
        db.query(DoctorAssignment)
        .filter(
            DoctorAssignment.patient_encounter_id == enc.id,
            DoctorAssignment.doctor_id == doc.id,
            DoctorAssignment.assignment_type == "INITIAL_ASSESSMENT",
            DoctorAssignment.assignment_status.in_(["REQUESTED", "ASSIGNED", "ACKNOWLEDGED", "IN_PROGRESS"]),
        )
        .first()
    )
    if not already_active:
        doctor_assignment_service.create_assignment(
            db,
            hospital=hosp,
            actor_user=acting_user,
            payload=DoctorAssignmentCreateIn(
                patient_encounter_id=enc.id,
                doctor_id=doc.id,
                assignment_type="INITIAL_ASSESSMENT",
                department_id=enc.current_department_id or doc.department_id,
                assignment_reason="Assigned via hospital emergency case coordination",
            ),
            bypass_operational_gate_for_legacy=True,
        )
    else:
        case.doctor_id = doc.id
        db.commit()

    db.refresh(case)
    doc_name = doc.user.full_name if doc.user else f"Doctor #{doc.id}"
    broadcast_emergency_event("DoctorAssigned", case, extra={"doctor": doc_name})
    return case


def complete_case(db: Session, case_id: int, user: User) -> EmergencyCase:
    """Explicit emergency closure via emergency_service:
    - Enforces hospital / treating clinician authorization.
    - Releases only unconsumed HELD/CONFIRMED reservations via resource_service.
    - Frees assigned doctor availability.
    """
    case = db.get(EmergencyCase, case_id)
    if not case:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Emergency case not found.")

    if user.role != "admin" and not can_access_case(db, user, case):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Not authorized to complete this emergency case.")

    if case.status in TERMINAL_CASE_STATUSES:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"Case is already in terminal state: {case.status}.")

    now = utc_now()
    case.status = "COMPLETED"
    case.completed_at = now
    case.case_closed_at = now
    case.updated_at = now

    if case.doctor:
        from . import doctor_availability_service

        doctor_availability_service.reconcile_doctor_projection(db, case.doctor)

    # Release only unconsumed active reservation holds via resource_service
    unconsumed = (
        db.query(ResourceReservation)
        .join(ReferralRequest, ResourceReservation.referral_request_id == ReferralRequest.id)
        .filter(
            ReferralRequest.emergency_case_id == case.id,
            ResourceReservation.reservation_status.in_(["HELD", "CONFIRMED"]),
        )
        .all()
    )
    released_resources: list[HospitalResource] = []
    for resv in unconsumed:
        resource_service.release_reservation(db, resv.id, reason="Emergency case completed", commit=False)
        if resv.hospital_resource:
            released_resources.append(resv.hospital_resource)

    db.add(
        ActivityLog(
            case_id=case.id,
            event="COMPLETED",
            detail="Case closed.",
            actor=user.full_name or user.email,
            created_at=now,
        )
    )
    db.commit()
    db.refresh(case)

    broadcast_emergency_event("EMERGENCY_COMPLETED", case)
    for hosp_res in released_resources:
        db.refresh(hosp_res)
        resource_service.broadcast_resource_update(
            hosp_res, hosp_res.available, resource_service.calculate_freshness(hosp_res)
        )
    return case


# ==============================================================================
# 4. Receiving-Hospital Arrival & Reservation Consumption
# ==============================================================================

def record_patient_arrival(
    db: Session,
    case_id: int,
    hospital_user: User,
    remarks: str | None = None,
) -> EmergencyCase:
    """
    Explicit, authorized receiving-hospital patient arrival:
    - Enforces hospital authorization (user belongs to accepting hospital).
    - Consumes the confirmed ResourceReservation exactly once via resource_service.
    - Idempotent: repeated calls do not double-increment occupancy or double-consume hold.
    - Transitions case status to ARRIVED.
    """
    case = db.get(EmergencyCase, case_id)
    if not case:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Emergency case not found.")

    from . import institution_access_service

    _, hosp = institution_access_service.require_hospital_permission(db, hospital_user, "ARRIVAL_CONFIRM")
    if case.hospital_id != hosp.id:
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            "Access denied: Only staff of the accepted receiving hospital can confirm patient arrival.",
        )

    if case.status in TERMINAL_CASE_STATUSES:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            f"Cannot confirm arrival for emergency case in terminal state: {case.status}.",
        )

    # Idempotent return if already arrived
    if case.status in ("ARRIVED", "PATIENT_ARRIVED") and case.arrived_at is not None:
        return case

    # Find the accepted referral request for this hospital
    accepted_ref = (
        db.query(ReferralRequest)
        .filter(
            ReferralRequest.emergency_case_id == case.id,
            ReferralRequest.hospital_id == hosp.id,
            ReferralRequest.status == "ACCEPTED",
        )
        .first()
    )
    if not accepted_ref:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            "Cannot confirm arrival: No active accepted referral request found for this hospital.",
        )

    # Locate and consume reservation hold inside ONE atomic commit
    reservation = (
        db.query(ResourceReservation)
        .filter(
            ResourceReservation.referral_request_id == accepted_ref.id,
            ResourceReservation.reservation_status.in_(["HELD", "CONFIRMED"]),
        )
        .first()
    )
    consumed_resource = reservation.hospital_resource if reservation else None
    if reservation:
        resource_service.consume_reservation(db, reservation.id, user_id=hospital_user.id, commit=False)

    now = utc_now()
    case.status = "ARRIVED"
    case.eta_minutes = 0
    case.arrived_at = now
    case.handover_status = "ARRIVED"
    case.updated_at = now

    from . import encounter_service

    encounter_service.create_or_link_referral_encounter(
        db,
        case=case,
        hospital_id=hosp.id,
        actor_user=hospital_user,
        register_immediately=False,
        commit=False,
    )

    log = ActivityLog(
        case_id=case.id,
        event="PATIENT_ARRIVED",
        detail=f"Patient physically arrived at {hosp.id}. Resource reservation consumed. {remarks or ''}".strip(),
        actor=hospital_user.full_name or hospital_user.email,
        created_at=now,
    )
    db.add(log)
    db.commit()
    db.refresh(case)

    broadcast_emergency_event("PATIENT_ARRIVED", case)
    if consumed_resource:
        db.refresh(consumed_resource)
        resource_service.broadcast_resource_update(
            consumed_resource,
            consumed_resource.available,
            resource_service.calculate_freshness(consumed_resource),
        )
    return case


# ==============================================================================
# 5. Receiving-Hospital Handover Acknowledgement
# ==============================================================================

def acknowledge_handover(
    db: Session,
    case_id: int,
    hospital_user: User,
    handover_id: int,
    operational_remarks: str | None = None,
) -> HandoverAcknowledgement:
    """
    Authoritative receiving-hospital acknowledgement of an approved clinical handover.
    Distinguishes prepared -> approved -> shared -> acknowledged.
    """
    case = db.get(EmergencyCase, case_id)
    if not case:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Emergency case not found.")

    from . import institution_access_service

    _, hosp = institution_access_service.require_hospital_permission(db, hospital_user, "ARRIVAL_CONFIRM")
    if case.hospital_id != hosp.id:
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            "Access denied: Only staff of the accepted receiving hospital can acknowledge handovers.",
        )

    handover = db.get(ClinicalHandover, handover_id)
    if not handover or handover.emergency_case_id != case.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Clinical handover not found for this emergency case.")

    if handover.status != "APPROVED":
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            f"Cannot acknowledge handover in non-approved status: {handover.status}.",
        )

    now = utc_now()
    ack = HandoverAcknowledgement(
        emergency_case_id=case.id,
        hospital_id=hosp.id,
        handover_id=handover.id,
        acknowledged_by_user_id=hospital_user.id,
        acknowledged_at=now,
        status="ACKNOWLEDGED",
        operational_remarks=operational_remarks,
    )
    db.add(ack)

    case.handover_status = "HANDOVER_COMPLETE"
    case.handover_signed_by = hospital_user.full_name or hospital_user.email
    case.updated_at = now

    log = ActivityLog(
        case_id=case.id,
        event="HANDOVER_ACKNOWLEDGED",
        detail=f"Clinical handover v{handover.version} acknowledged by {hospital_user.full_name}. {operational_remarks or ''}".strip(),
        actor=hospital_user.full_name or hospital_user.email,
        created_at=now,
    )
    db.add(log)
    db.commit()
    db.refresh(ack)

    broadcast_emergency_event(
        "HANDOVER_ACKNOWLEDGED",
        case,
        extra={"handover_id": handover.id, "handover_version": handover.version},
    )
    return ack
