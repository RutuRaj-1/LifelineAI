"""Emergency Orchestration Service (Prompt 08).

Manages the active emergency lifecycle, live incident intake, location updates,
arrival coordination, and reservation consumption.

Core Principle: "Move Information Before the Patient, Not After."
"""
from datetime import datetime, timezone
import logging
from ..sqlalchemy_compat import func
from ..sqlalchemy_compat import IntegrityError
from ..db import FirestoreSession as Session
from fastapi import HTTPException, status

from ..events import hub
from ..models import (
    ActivityLog,
    Doctor,
    EmergencyCase,
    EmergencyCaseAccessGrant,
    EmergencyIncidentReport,
    EmergencyInformationSharingGrant,
    EmergencyLocationUpdate,
    HandoverAcknowledgement,
    ClinicalHandover,
    Hospital,
    HospitalCapability,
    HospitalDepartment,
    HospitalResource,
    HouseholdAccountMembership,
    HouseholdMember,
    MedicalReport,
    Patient,
    PatientClinicalFact,
    PatientEncounter,
    PrescriptionRecord,
    ReferralRequest,
    ResourceReservation,
    User,
)
from ..schemas import EmergencyIncidentReportIn, SOSInitiateIn
from ..security import TERMINAL_CASE_STATUSES, can_access_case
from . import access_service, maps, resource_service, runner, storage, upload_security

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
    has_coords = data.lat is not None and data.lng is not None
    loc_source = (
        (data.location_source or ("CAREGIVER_DEVICE" if user.role == "family" else "PATIENT_DEVICE"))
        if has_coords
        else "UNAVAILABLE"
    )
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
        location_source=loc_source,
        location_accuracy_meters=data.location_accuracy_meters if has_coords else None,
        idempotency_key=data.idempotency_key,
        created_at=now,
        updated_at=now,
    )
    db.add(case)
    db.flush()

    if has_coords:
        db.add(
            EmergencyLocationUpdate(
                emergency_case_id=case.id,
                reported_by_user_id=user.id,
                lat=data.lat,
                lng=data.lng,
                accuracy_meters=data.location_accuracy_meters,
                location_source=loc_source,
                subject_type="CAREGIVER_DEVICE" if user.role == "family" and "CAREGIVER" in loc_source.upper() else "PATIENT",
                recorded_at=now,
                created_at=now,
            )
        )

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
    runner.enqueue_case_intelligence(
        case.id,
        workflow_path="PATH_B_INCIDENT",
        operation_type="INCIDENT_REFRESH",
        requesting_user_id=user.id,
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
    location_source: str = "PATIENT_DEVICE",
    accuracy_meters: float | None = None,
    subject_type: str = "PATIENT",
    location_note: str | None = None,
) -> EmergencyCase:
    """Updates live emergency location coordinates with case-level authorization and append-only audit."""
    case = db.get(EmergencyCase, case_id)
    if not case:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Emergency case not found.")

    if user.role in ("patient", "family"):
        allowed = (
            access_service.has_patient_scope(db, user, case.patient_id, "EMERGENCY_TRIGGER")
            or access_service.has_patient_scope(db, user, case.patient_id, "EMERGENCY_STATUS_READ")
        )
        if not allowed:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Not authorized to update location for this emergency case.")
    elif user.role != "admin" and not can_access_case(db, user, case):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Not authorized to update location for this emergency case.")

    if case.status in TERMINAL_CASE_STATUSES:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"Cannot update location in terminal status: {case.status}.")

    now = utc_now()
    clean_source = (location_source or ("CAREGIVER_DEVICE" if user.role == "family" else "PATIENT_DEVICE")).strip().upper()
    clean_subject = (subject_type or "PATIENT").strip().upper()
    if clean_subject not in ("PATIENT", "INCIDENT", "CAREGIVER_DEVICE"):
        clean_subject = "PATIENT"

    case.current_lat = lat
    case.current_lng = lng
    case.location_source = clean_source
    case.location_accuracy_meters = accuracy_meters
    case.updated_at = now

    loc_update = EmergencyLocationUpdate(
        emergency_case_id=case.id,
        reported_by_user_id=user.id,
        lat=lat,
        lng=lng,
        accuracy_meters=accuracy_meters,
        location_source=clean_source,
        subject_type=clean_subject,
        location_note=location_note,
        recorded_at=now,
        created_at=now,
    )
    db.add(loc_update)

    log = ActivityLog(
        case_id=case.id,
        event="INCIDENT_LOCATION_UPDATED",
        detail=f"Location updated to ({lat:.5f}, {lng:.5f}) via {clean_source} ({clean_subject}).",
        actor=user.full_name or user.email,
        created_at=now,
    )
    db.add(log)
    db.commit()
    db.refresh(case)

    broadcast_emergency_event("INCIDENT_LOCATION_UPDATED", case)
    return case


ALLOWED_AUDIO_MIME_TYPES = {
    "audio/webm",
    "audio/ogg",
    "audio/wav",
    "audio/x-wav",
    "audio/mp4",
    "audio/mpeg",
    "audio/aac",
    "audio/x-m4a",
}
MAX_AUDIO_BYTES = 15 * 1024 * 1024  # 15 MB


def submit_audio_incident_report(
    db: Session,
    case_id: int,
    user: User,
    *,
    file_bytes: bytes,
    filename: str,
    content_type: str,
    transcript_text: str | None = None,
    transcript_source: str | None = None,
    duration_seconds: float | None = None,
    lat: float | None = None,
    lng: float | None = None,
    accuracy_meters: float | None = None,
) -> EmergencyIncidentReport:
    """Stores voice incident audio and honest transcription provenance without blocking SOS."""
    case = db.get(EmergencyCase, case_id)
    if not case:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Emergency case not found.")

    if user.role != "admin" and not can_access_case(db, user, case, patient_scope="INCIDENT_REPORT_CREATE"):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Not authorized to upload voice incident reports for this case.")

    if case.status in TERMINAL_CASE_STATUSES:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"Cannot upload voice incident in terminal state: {case.status}.")

    mime_clean = (content_type or "audio/webm").split(";")[0].strip().lower()
    if mime_clean not in ALLOWED_AUDIO_MIME_TYPES:
        raise HTTPException(status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, f"Unsupported audio format '{mime_clean}'.")
    upload_security.validate_audio_upload(filename, file_bytes, max_bytes=MAX_AUDIO_BYTES)

    _, ref = storage.save_emergency_audio(case.id, filename or "voice_incident.webm", file_bytes)
    now = utc_now()

    clean_transcript = (transcript_text or "").strip() or None
    if clean_transcript:
        prov = (transcript_source or "DEVICE_ASR").strip().upper()
        if prov not in ("DEVICE_ASR", "SERVER_TRANSCRIPTION", "MANUAL_USER_ENTERED"):
            prov = "MANUAL_USER_ENTERED"
        trans_status = "TRANSCRIBED" if prov in ("DEVICE_ASR", "SERVER_TRANSCRIPTION") else "MANUAL_ENTERED"
        reported_text = clean_transcript
    else:
        trans_status = "UNAVAILABLE"
        prov = "UNAVAILABLE"
        reported_text = "[Voice incident audio recorded; automatic speech transcription unavailable]"

    rep = EmergencyIncidentReport(
        emergency_case_id=case.id,
        reporter_user_id=user.id,
        reporter_type="FAMILY" if user.role == "family" else user.role.upper(),
        reporter_role=user.role,
        report_type="VOICE_TRANSCRIPTION",
        reported_text=reported_text,
        transcribed_text=clean_transcript,
        observed_at=now,
        received_at=now,
        location_latitude=lat,
        location_longitude=lng,
        location_accuracy_meters=accuracy_meters,
        verification_status="CLINICIAN_CONFIRMED" if user.role in ("doctor", "admin") else "UNVERIFIED",
        audio_storage_url=ref,
        audio_mime_type=mime_clean,
        audio_duration_seconds=duration_seconds,
        transcription_status=trans_status,
        transcription_provenance=prov,
        created_at=now,
    )
    db.add(rep)
    if case.status == "CREATED":
        case.status = "INTAKE_IN_PROGRESS"
        case.updated_at = now

    db.add(
        ActivityLog(
            case_id=case.id,
            event="INCIDENT_VOICE_RECORDED",
            detail=f"Voice incident recorded ({mime_clean}, transcript={trans_status}/{prov}).",
            actor=user.full_name or user.email,
            created_at=now,
        )
    )
    db.commit()
    db.refresh(rep)
    broadcast_emergency_event("INCIDENT_REPORT_ADDED", case, extra={"incident_id": rep.id})
    runner.enqueue_case_intelligence(
        case.id,
        workflow_path="PATH_B_INCIDENT",
        operation_type="INCIDENT_REFRESH",
        requesting_user_id=user.id,
    )
    return rep


def discover_hospitals_for_emergency(
    db: Session,
    case_id: int,
    user: User,
    *,
    radius_km: float | None = None,
    city: str | None = None,
    capability: str | None = None,
    resource_type: str | None = None,
    limit: int = 30,
) -> dict:
    """
    Returns ONLY VERIFIED + ACTIVE hospitals with honest distance (when real coordinates exist)
    and real readiness/freshness posture. Zero fabricated/seeded hospitals or fake coordinates.
    """
    case = db.get(EmergencyCase, case_id)
    if not case:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Emergency case not found.")

    if user.role != "admin" and not can_access_case(db, user, case, patient_scope="EMERGENCY_STATUS_READ"):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Not authorized to discover hospitals for this emergency.")

    q = db.query(Hospital).filter(
        Hospital.status == "VERIFIED",
        Hospital.operational_status == "ACTIVE",
    )
    if city:
        q = q.filter(Hospital.city.ilike(f"%{city.strip()}%"))

    hospitals = q.order_by(Hospital.name.asc()).all()
    origin_lat = case.current_lat if case.current_lat is not None else case.lat
    origin_lng = case.current_lng if case.current_lng is not None else case.lng
    has_patient_coords = origin_lat is not None and origin_lng is not None

    req_res_filter = resource_type.strip().upper() if resource_type else None
    cap_filter = capability.strip().upper() if capability else None

    existing_refs = (
        db.query(ReferralRequest)
        .filter(ReferralRequest.emergency_case_id == case.id)
        .order_by(ReferralRequest.request_round.desc(), ReferralRequest.created_at.desc())
        .all()
    )
    latest_ref_by_hosp: dict[int, ReferralRequest] = {}
    for rf in existing_refs:
        if rf.hospital_id not in latest_ref_by_hosp:
            latest_ref_by_hosp[rf.hospital_id] = rf

    items: list[dict] = []
    for h in hospitals:
        caps = (
            db.query(HospitalCapability)
            .filter(HospitalCapability.hospital_id == h.id, HospitalCapability.verification_status == "VERIFIED")
            .all()
        )
        cap_codes = [c.capability_code for c in caps]
        cap_names = [c.capability_name for c in caps]
        if cap_filter and not any(cap_filter in c.upper() for c in [*cap_codes, *cap_names]):
            continue

        depts = (
            db.query(HospitalDepartment)
            .filter(HospitalDepartment.hospital_id == h.id, HospitalDepartment.operational_status == "ACTIVE")
            .all()
        )
        resources = db.query(HospitalResource).filter(HospitalResource.hospital_id == h.id).all()
        if req_res_filter and not any(r.resource_type == req_res_filter for r in resources):
            continue

        res_summaries = []
        fresh_ready = 0
        stale_count = 0
        for r in resources:
            holds = resource_service.get_active_reserved_holds(db, r.id)
            usable = resource_service.calculate_usable_capacity(r, holds)
            freshness = resource_service.calculate_freshness(r)
            is_fresh = freshness == "FRESH"
            if is_fresh and usable > 0 and r.operational_status == "ACTIVE":
                fresh_ready += 1
            elif freshness == "STALE":
                stale_count += 1
            res_summaries.append({
                "resource_type": r.resource_type,
                "usable_capacity": usable,
                "operational_status": r.operational_status,
                "freshness_status": freshness,
                "last_verified_at": r.last_verified_at.isoformat() if r.last_verified_at else None,
            })

        if not resources:
            readiness_status = "UNKNOWN"
        elif fresh_ready > 0:
            readiness_status = "FRESH"
        elif stale_count > 0:
            readiness_status = "STALE"
        else:
            readiness_status = "LIMITED_OR_UNAVAILABLE"

        has_hosp_coords = h.lat is not None and h.lng is not None
        if has_patient_coords and has_hosp_coords:
            dist_km = round(maps.haversine_km(origin_lat, origin_lng, h.lat, h.lng), 2)
            dist_type = "STRAIGHT_LINE_DISTANCE"
        else:
            dist_km = None
            dist_type = "UNAVAILABLE"

        if radius_km is not None:
            if dist_km is None or dist_km > radius_km:
                continue

        latest_ref = latest_ref_by_hosp.get(h.id)
        items.append({
            "hospital_id": h.id,
            "hospital_name": h.name,
            "hospital_type": getattr(h, "hospital_type", "GENERAL"),
            "city": h.city,
            "address": h.address,
            "phone": h.phone,
            "emergency_phone": getattr(h, "emergency_phone", None),
            "lat": h.lat,
            "lng": h.lng,
            "distance_km": dist_km,
            "distance_type": dist_type,
            "readiness_status": readiness_status,
            "active_departments": [d.department_name for d in depts],
            "verified_capabilities": [{"code": c.capability_code, "name": c.capability_name, "category": c.capability_category} for c in caps],
            "resource_summaries": res_summaries,
            "latest_request_id": latest_ref.id if latest_ref else None,
            "latest_request_status": latest_ref.status if latest_ref else None,
        })

    items.sort(key=lambda x: (x["distance_km"] is None, x["distance_km"] if x["distance_km"] is not None else 999999.0, x["hospital_name"]))

    return {
        "emergency_case_id": case.id,
        "has_patient_coordinates": has_patient_coords,
        "patient_lat": origin_lat,
        "patient_lng": origin_lng,
        "location_source": case.location_source,
        "total": len(items),
        "hospitals": items[:limit],
        "disclaimer": (
            "Displayed readiness reflects reported hospital capacity and freshness timestamps. "
            "Inclusion in discovery does NOT indicate hospital acceptance or bed reservation."
        ),
    }


def get_emergency_workspace(
    db: Session,
    case_id: int,
    user: User,
) -> dict:
    """Builds the unified, scope-authorized Patient/Family Emergency Workspace payload."""
    from . import emergency_sharing_service, referral_service
    from .serialize import case_dict, incident_report_dict, referral_request_dict
    from ..models import EmergencyInformationSharingGrant

    case = db.get(EmergencyCase, case_id)
    if not case:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Emergency case not found.")

    if user.role in ("patient", "family"):
        if not can_access_case(db, user, case, patient_scope="EMERGENCY_STATUS_READ"):
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Not authorized to access this emergency workspace.")
    elif user.role != "admin" and not can_access_case(db, user, case):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Not authorized to access this emergency workspace.")

    referral_service.expire_stale_referrals(db, case.id)
    emergency_sharing_service.expire_stale_sharing_grants(db, case.id)

    scopes = (
        access_service.get_granted_scopes(db, user.id, case.patient_id)
        if user.role in ("patient", "family")
        else set(access_service.IMPLEMENTED_SCOPES)
    )

    patient = case.patient or db.get(Patient, case.patient_id)
    patient_context: dict = {
        "patient_id": case.patient_id,
        "full_name": patient.display_name if patient else None,
        "granted_scopes": sorted(scopes),
        "allergies": [],
        "conditions": [],
        "medications": [],
        "reports": [],
    }
    if patient and "PROFILE_READ" in scopes:
        patient_context.update({
            "dob": patient.dob,
            "gender": patient.gender,
            "blood_group": patient.blood_group,
            "contact_phone": patient.contact_phone,
            "known_allergies": patient.known_allergies,
            "known_conditions": patient.known_conditions,
            "current_medications": patient.current_medications,
        })
    if patient and "CLINICAL_FACT_READ" in scopes:
        facts = (
            db.query(PatientClinicalFact)
            .filter(PatientClinicalFact.patient_id == patient.id, PatientClinicalFact.clinical_status == "ACTIVE")
            .all()
        )
        patient_context["allergies"] = [
            {"id": f.id, "value": f.fact_value, "source": f.provenance_records[0].source_type if f.provenance_records else "PATIENT_REPORTED"}
            for f in facts if f.fact_type == "ALLERGY"
        ]
        patient_context["conditions"] = [
            {"id": f.id, "value": f.fact_value, "source": f.provenance_records[0].source_type if f.provenance_records else "PATIENT_REPORTED"}
            for f in facts if f.fact_type == "CONDITION"
        ]
    if patient and "PRESCRIPTION_READ" in scopes:
        rxs = (
            db.query(PrescriptionRecord)
            .filter(PrescriptionRecord.patient_id == patient.id, PrescriptionRecord.status == "ACTIVE")
            .all()
        )
        patient_context["medications"] = [
            {"id": rx.id, "medication_name": rx.medication_name, "dosage": rx.dosage, "frequency": rx.frequency}
            for rx in rxs
        ]
    if patient and "MEDICAL_REPORT_READ" in scopes:
        reps = (
            db.query(MedicalReport)
            .filter(MedicalReport.patient_id == patient.id)
            .order_by(MedicalReport.uploaded_at.desc())
            .limit(20)
            .all()
        )
        patient_context["reports"] = [
            {"id": mr.id, "title": mr.title, "report_type": mr.report_type, "report_date": mr.report_date}
            for mr in reps
        ]

    incidents = (
        db.query(EmergencyIncidentReport)
        .filter(EmergencyIncidentReport.emergency_case_id == case.id)
        .order_by(EmergencyIncidentReport.created_at.desc())
        .all()
    )
    locations = (
        db.query(EmergencyLocationUpdate)
        .filter(EmergencyLocationUpdate.emergency_case_id == case.id)
        .order_by(EmergencyLocationUpdate.recorded_at.desc())
        .limit(20)
        .all()
    )
    referrals = (
        db.query(ReferralRequest)
        .filter(ReferralRequest.emergency_case_id == case.id)
        .order_by(ReferralRequest.request_round.desc(), ReferralRequest.created_at.desc())
        .all()
    )
    sharing_grants = (
        db.query(EmergencyInformationSharingGrant)
        .filter(EmergencyInformationSharingGrant.emergency_case_id == case.id)
        .order_by(EmergencyInformationSharingGrant.granted_at.desc())
        .all()
    )
    logs = (
        db.query(ActivityLog)
        .filter(ActivityLog.case_id == case.id)
        .order_by(ActivityLog.created_at.desc())
        .limit(30)
        .all()
    )
    accepted_ref = next((r for r in referrals if r.status == "ACCEPTED"), None)
    confirmed_reservation = (
        db.query(ResourceReservation).filter(
            ResourceReservation.referral_request_id == accepted_ref.id,
            ResourceReservation.reservation_status == "CONFIRMED",
        ).first()
        if accepted_ref and accepted_ref.hospital_id == case.hospital_id else None
    )
    reserved_resource = db.get(HospitalResource, confirmed_reservation.hospital_resource_id) if confirmed_reservation else None
    enc = (
        db.query(PatientEncounter)
        .filter(PatientEncounter.emergency_case_id == case.id)
        .order_by(PatientEncounter.created_at.desc())
        .first()
    )

    confirmed_hospital = None
    if case.hospital_id:
        h = db.get(Hospital, case.hospital_id)
        if h:
            doc = db.get(Doctor, case.doctor_id) if case.doctor_id else None
            bed_label = None
            if enc and getattr(enc, "current_bed_id", None):
                from ..models import PhysicalResourceUnit

                bed_u = db.get(PhysicalResourceUnit, enc.current_bed_id)
                if bed_u:
                    bed_label = bed_u.unit_name or bed_u.unit_code
            confirmed_hospital = {
                "hospital_id": h.id,
                "name": h.name,
                "address": h.address,
                "city": h.city,
                "phone": h.phone,
                "emergency_phone": getattr(h, "emergency_phone", None),
                "lat": h.lat,
                "lng": h.lng,
                "accepted_referral_reference": accepted_ref.request_reference if accepted_ref else None,
                "reserved_resource_type": reserved_resource.resource_type if reserved_resource and reserved_resource.hospital_id == h.id else None,
                "assigned_doctor_name": doc.user.full_name if doc and doc.user else None,
                "encounter_status": enc.encounter_status if enc else None,
                "ward_bed_label": bed_label,
            }

    milestones = [
        {"key": "SOS_CREATED", "label": "SOS Initiated", "done": True},
        {"key": "LOCATION_ADDED", "label": "Location Shared", "done": case.current_lat is not None and case.current_lng is not None},
        {"key": "PREARRIVAL_SENT", "label": "Pre-Arrival Sent", "done": any(r.status != "CANCELLED" for r in referrals)},
        {"key": "HOSPITAL_ACCEPTED", "label": "Hospital Accepted", "done": bool(accepted_ref and accepted_ref.hospital_id == case.hospital_id)},
        {"key": "RESERVATION_CONFIRMED", "label": "Reservation Confirmed", "done": bool(confirmed_hospital and confirmed_hospital["reserved_resource_type"])},
        {"key": "ARRIVED", "label": "Patient Arrived / Registered", "done": bool(case.arrived_at or (enc is not None and enc.encounter_status in ("REGISTERED", "IN_CARE", "DISCHARGED")))},
        {"key": "DOCTOR_ASSIGNED", "label": "Treating Doctor Assigned", "done": case.doctor_id is not None},
    ]

    return {
        "emergency_case": case_dict(case, role=user.role, detail=True),
        "can_cancel_emergency": (
            can_cancel_emergency_case(db, user, case)
            and case.status not in TERMINAL_CASE_STATUSES
            and case.status not in ("ARRIVED", "PATIENT_ARRIVED", "HANDOVER_COMPLETED")
            and not (enc is not None and enc.encounter_status != "CANCELLED")
        ),
        "initiated_by_user_id": getattr(case, "initiated_by_user_id", None),
        "location_source": case.location_source,
        "patient_context": patient_context,
        "incidents": [incident_report_dict(ir) for ir in incidents],
        "location_updates": [
            {
                "id": lu.id,
                "lat": lu.lat,
                "lng": lu.lng,
                "accuracy_meters": lu.accuracy_meters,
                "location_source": lu.location_source,
                "subject_type": lu.subject_type,
                "location_note": lu.location_note,
                "recorded_at": lu.recorded_at.isoformat() if lu.recorded_at else None,
                "reported_by_name": lu.reported_by.full_name if lu.reported_by else None,
            }
            for lu in locations
        ],
        "sharing_grants": [emergency_sharing_service.serialize_sharing_grant(sg) for sg in sharing_grants],
        "prearrival_requests": [referral_request_dict(rf, role=user.role, detail=False) for rf in referrals],
        "confirmed_receiving_hospital": confirmed_hospital,
        "milestones": milestones,
        "activity_timeline": [
            {
                "id": lg.id,
                "event": lg.event,
                "detail": lg.detail,
                "actor": lg.actor,
                "created_at": lg.created_at.isoformat() if lg.created_at else None,
            }
            for lg in logs
        ],
        "non_replacement_notice": (
            "LifeLine AI does not dispatch ambulances or replace Emergency Medical Services (EMS). "
            "If this is a life-threatening emergency, call local emergency services immediately."
        ),
    }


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


def can_cancel_emergency_case(db: Session, user: User, case: EmergencyCase) -> bool:
    """Only the Household OWNER, representative manager, caregiver with EMERGENCY_TRIGGER,
    or self-owner patient may cancel/delete an active pre-arrival emergency case."""
    if user.role not in ("patient", "family"):
        return False
    return (
        access_service.is_household_owner_of_patient(db, user.id, case.patient_id)
        or access_service.is_representative_manager(db, user, case.patient_id)
        or access_service.has_patient_scope(db, user, case.patient_id, "EMERGENCY_TRIGGER")
        or access_service.is_self_owner(db, user, case.patient_id)
    )


def cancel_emergency_case(
    db: Session,
    case_id: int,
    user: User,
    reason: str | None = None,
) -> EmergencyCase:
    """Allows authorized Household Owner / Caregiver (or self-owner) to end/delete a pre-arrival emergency."""
    case = db.get(EmergencyCase, case_id)
    if not case:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Emergency case not found.")

    if not can_cancel_emergency_case(db, user, case):
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            "Access denied: Only the Household Owner, authorized caregiver, or patient owner can delete this emergency.",
        )

    if case.status in TERMINAL_CASE_STATUSES:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"Case is already in terminal state: {case.status}.")

    enc = (
        db.query(PatientEncounter)
        .filter(
            PatientEncounter.emergency_case_id == case.id,
            PatientEncounter.encounter_status != "CANCELLED",
        )
        .first()
    )
    if case.status in ("ARRIVED", "PATIENT_ARRIVED", "HANDOVER_COMPLETED") or enc is not None:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "Patient has already arrived at the hospital; clinical closure must occur through the Hospital/Doctor workflow.",
        )

    now = utc_now()
    clean_reason = (reason or "Ended/deleted by Owner or Caregiver").strip()[:240]
    case.status = "CANCELLED"
    case.hospital_id = None
    case.doctor_id = None
    case.completed_at = now
    case.case_closed_at = now
    case.updated_at = now

    refs = (
        db.query(ReferralRequest)
        .filter(
            ReferralRequest.emergency_case_id == case.id,
            ReferralRequest.status.notin_(["DECLINED", "EXPIRED", "CANCELLED"]),
        )
        .all()
    )
    case_ref_ids = [r.id for r in refs]
    for rf in refs:
        rf.status = "CANCELLED"
        rf.is_active_acceptance = False
        rf.updated_at = now

    unconsumed = (
        db.query(ResourceReservation)
        .filter(
            ResourceReservation.referral_request_id.in_(case_ref_ids),
            ResourceReservation.reservation_status.in_(["HELD", "CONFIRMED"]),
        )
        .all()
        if case_ref_ids
        else []
    )
    released_resources: list[HospitalResource] = []
    for resv in unconsumed:
        resource_service.release_reservation(db, resv.id, reason="Emergency cancelled by owner/caregiver", commit=False)
        if resv.hospital_resource:
            released_resources.append(resv.hospital_resource)

    active_grants = (
        db.query(EmergencyInformationSharingGrant)
        .filter(
            EmergencyInformationSharingGrant.emergency_case_id == case.id,
            EmergencyInformationSharingGrant.grant_status == "ACTIVE",
        )
        .all()
    )
    for sg in active_grants:
        sg.grant_status = "REVOKED"
        sg.revoked_at = now
        sg.revocation_reason = clean_reason

    access_service.log_access_audit(
        db,
        user.id,
        "EMERGENCY_CASE_CANCELLED",
        patient_id=case.patient_id,
        household_id=case.household_id,
        permission_scope="EMERGENCY_TRIGGER",
        outcome="ALLOWED",
        entity_type="emergency_case",
        entity_id=case.id,
        detail=clean_reason,
    )
    db.add(
        ActivityLog(
            case_id=case.id,
            event="EMERGENCY_CANCELLED",
            detail=clean_reason,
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
    case_ref_ids = [
        r.id
        for r in db.query(ReferralRequest)
        .filter(ReferralRequest.emergency_case_id == case.id)
        .all()
    ]
    unconsumed = (
        db.query(ResourceReservation)
        .filter(
            ResourceReservation.referral_request_id.in_(case_ref_ids),
            ResourceReservation.reservation_status.in_(["HELD", "CONFIRMED"]),
        )
        .all()
        if case_ref_ids
        else []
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
