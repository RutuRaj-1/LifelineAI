from datetime import datetime, timezone
from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile, status
from fastapi.responses import FileResponse
from ..db import FirestoreSession as Session

from ..db import get_db
from ..models import (
    ActivityLog,
    ClinicalHandover,
    EmergencyCase,
    EmergencyCaseAccessGrant,
    EmergencyIncidentReport,
    EmergencyInformationSharingGrant,
    HandoverAcknowledgement,
    Hospital,
    Patient,
    User,
)
from ..schemas import (
    ClinicianCaseAccessGrantIn,
    ClinicalHandoverApproveIn,
    ClinicalHandoverGenerateIn,
    ClinicalHandoverOut,
    ClinicalHandoverRejectIn,
    EmergencyArrivalIn,
    EmergencyIncidentReportIn,
    EmergencyIncidentReportOut,
    EmergencyIn,
    EmergencyLocationUpdateIn,
    EmergencySharingGrantCreateIn,
    EmergencySharingGrantRevokeIn,
    EmergencyStatusUpdateIn,
    HandoverAcknowledgeIn,
    HandoverAcknowledgementOut,
    JourneyActionIn,
    JourneyStartIn,
    LocationIn,
    PreArrivalCancelIn,
    PreArrivalRequestCreateIn,
    ReferralClarificationAnswerIn,
    SOSInitiateIn,
)
from ..security import (
    can_access_case,
    can_access_patient,
    current_user,
    require_clinical_authority,
    require_hospital_permission,
    require_roles,
)
from ..services import (
    access_service,
    emergency_service,
    emergency_sharing_service,
    handover_service,
    maps,
    ops,
    referral_service,
    storage,
)
from ..services.serialize import (
    case_dict,
    clinical_handover_dict,
    handover_acknowledgement_dict,
    incident_report_dict,
    referral_request_dict,
)

router = APIRouter(prefix="/emergency", tags=["Emergency"])


def _own_patient(db: Session, user: User) -> Patient:
    p = db.query(Patient).filter(Patient.user_id == user.id).first()
    if not p:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Patient profile not found")
    return p


# ==============================================================================
# 1. SOS Initiation
# ==============================================================================

@router.post("", status_code=status.HTTP_201_CREATED)
def create_emergency(
    body: SOSInitiateIn | EmergencyIn,
    user: User = Depends(require_roles("patient", "family", "doctor", "admin")),
    db: Session = Depends(get_db),
):
    """
    Standard emergency initiation endpoint.
    Supports patient SOS, family-assisted SOS, or doctor/coordinator initiation.
    """
    # Normalize input
    if isinstance(body, EmergencyIn):
        sos_in = SOSInitiateIn(
            emergency_type=body.emergency_type,
            symptoms=body.symptoms,
            lat=body.lat,
            lng=body.lng,
            origin_type="PATIENT_SOS",
        )
    else:
        sos_in = body

    case, _ = emergency_service.initiate_sos(db, user, sos_in)
    return case_dict(case, user.role, detail=True)


@router.post("/sos", status_code=status.HTTP_201_CREATED)
def trigger_sos(
    body: SOSInitiateIn,
    user: User = Depends(require_roles("patient", "family", "doctor", "admin")),
    db: Session = Depends(get_db),
):
    """Explicit SOS trigger with idempotency key and location context."""
    case, _ = emergency_service.initiate_sos(db, user, body)
    return case_dict(case, user.role, detail=True)


@router.get("/active")
def my_active_emergency(
    patient_id: int | None = Query(None, description="Optional target health profile id"),
    user: User = Depends(require_roles("patient", "family")),
    db: Session = Depends(get_db),
):
    if patient_id is not None:
        access_service.require_patient_scope(db, user, patient_id, "EMERGENCY_STATUS_READ")
        c = ops.active_case(db, patient_id)
        return case_dict(c, user.role, detail=True) if c else None

    own = db.query(Patient).filter(Patient.user_id == user.id).first()
    if own:
        c = ops.active_case(db, own.id)
        if c:
            return case_dict(c, user.role, detail=True)

    # Check explicitly authorized caregiver EMERGENCY_STATUS_READ profiles
    for pid in sorted(access_service.accessible_patient_ids(db, user)):
        if access_service.has_patient_scope(db, user, pid, "EMERGENCY_STATUS_READ"):
            c = ops.active_case(db, pid)
            if c:
                # Non-self caregiver views receive privacy-filtered family payload unless clinical owner
                role_view = "patient" if own and pid == own.id else "family"
                return case_dict(c, role_view, detail=True)
    return None


@router.get("/{case_id}")
def get_emergency(
    case_id: int,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    c = db.get(EmergencyCase, case_id)
    if not c:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Emergency case not found")
    if user.role != "admin" and not can_access_case(db, user, c, patient_scope="EMERGENCY_STATUS_READ"):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Not allowed to view this emergency")
    view_role = "family" if (user.role in ("patient", "family") and c.patient.user_id != user.id) else user.role
    return case_dict(c, view_role, detail=True)


@router.get("/{case_id}/timeline")
def get_timeline(
    case_id: int,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    c = db.get(EmergencyCase, case_id)
    if not c:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Emergency case not found")
    if user.role != "admin" and not can_access_case(db, user, c, patient_scope="EMERGENCY_STATUS_READ"):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Not allowed to view this emergency")
    rows = db.query(ActivityLog).filter(ActivityLog.case_id == case_id).order_by(ActivityLog.created_at).all()
    hide_clinical = (user.role == "family") or (user.role == "patient" and c.patient.user_id != user.id)
    return [
        {
            "event": r.event,
            "detail": "Status update" if hide_clinical and ("SUMMARY" in r.event or "FACT" in r.event) else r.detail,
            "actor": r.actor,
            "at": r.created_at.isoformat(),
        }
        for r in rows
    ]


@router.patch("/{case_id}/location")
@router.put("/{case_id}/location")
def update_location(
    case_id: int,
    body: EmergencyLocationUpdateIn | LocationIn,
    user: User = Depends(require_roles("patient", "family", "doctor", "admin")),
    db: Session = Depends(get_db),
):
    """Update live location ping (supports patient, authorized caregiver, clinician, admin)."""
    default_src = "CAREGIVER_DEVICE" if user.role == "family" else "PATIENT_DEVICE"
    source = getattr(body, "location_source", default_src)
    accuracy = getattr(body, "location_accuracy_meters", None)
    subj = getattr(body, "subject_type", "PATIENT")
    note = getattr(body, "location_note", None)
    client_ts_ms = getattr(body, "client_timestamp_ms", None)
    journey_id = getattr(body, "journey_id", None)
    c, meta = emergency_service.update_journey_location(
        db,
        case_id,
        user,
        body.lat,
        body.lng,
        location_source=source,
        accuracy_meters=accuracy,
        subject_type=subj,
        location_note=note,
        client_timestamp_ms=client_ts_ms,
        journey_id=journey_id,
    )
    return {
        "ok": True,
        "accepted": meta.get("accepted", True),
        "throttled": meta.get("throttled", False),
        "reason": meta.get("reason"),
        "approaching_triggered": meta.get("approaching_triggered", False),
        "lat": c.current_lat,
        "lng": c.current_lng,
        "source": c.location_source,
        "accuracy_meters": c.location_accuracy_meters,
        "journey": meta.get("journey"),
    }


@router.post("/{case_id}/status")
def update_emergency_status(
    case_id: int,
    body: EmergencyStatusUpdateIn,
    user: User = Depends(require_roles("doctor", "hospital", "admin")),
    db: Session = Depends(get_db),
):
    """Formal emergency status lifecycle transition."""
    c = emergency_service.transition_status(db, case_id, user, body.status, reason=body.reason)
    return case_dict(c, user.role, detail=True)


# ==============================================================================
# 2. Live Incident Intake
# ==============================================================================

@router.post("/{case_id}/incidents", status_code=status.HTTP_201_CREATED)
def submit_incident(
    case_id: int,
    body: EmergencyIncidentReportIn,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    """Submits an evidence-preserved incident report."""
    rep, _ = emergency_service.submit_incident_report(db, case_id, user, body)
    return incident_report_dict(rep)


@router.get("/{case_id}/incidents")
def list_incidents(
    case_id: int,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    """Lists all incident reports filed for this emergency case."""
    c = db.get(EmergencyCase, case_id)
    if not c:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Emergency case not found")
    if user.role != "admin" and not can_access_case(db, user, c, patient_scope="EMERGENCY_STATUS_READ"):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Not allowed to view incident reports")

    reps = (
        db.query(EmergencyIncidentReport)
        .filter(EmergencyIncidentReport.emergency_case_id == case_id)
        .order_by(EmergencyIncidentReport.received_at.asc())
        .all()
    )
    return [incident_report_dict(r) for r in reps]


@router.get("/{case_id}/incidents/{incident_id}")
def get_incident(
    case_id: int,
    incident_id: int,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    """Retrieves an individual incident report."""
    rep = db.get(EmergencyIncidentReport, incident_id)
    if not rep or rep.emergency_case_id != case_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Incident report not found")
    c = db.get(EmergencyCase, case_id)
    if user.role != "admin" and not can_access_case(db, user, c):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Not allowed to view this incident report")
    return incident_report_dict(rep)


@router.post("/{case_id}/incidents/{incident_id}/corrections", status_code=status.HTTP_201_CREATED)
def submit_incident_correction(
    case_id: int,
    incident_id: int,
    body: EmergencyIncidentReportIn,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    """Submits a correction/amendment linked to an earlier report without overwriting original history."""
    body.parent_report_id = incident_id
    rep, _ = emergency_service.submit_incident_report(db, case_id, user, body)
    return incident_report_dict(rep)


# ==============================================================================
# 3. Clinical Handover Engine
# ==============================================================================

@router.post("/{case_id}/handover/generate", status_code=status.HTTP_201_CREATED)
def generate_handover(
    case_id: int,
    body: ClinicalHandoverGenerateIn | None = None,
    user: User = Depends(require_roles("doctor", "admin")),
    db: Session = Depends(get_db),
):
    """Generates an evidence-grounded clinical handover draft (PENDING_REVIEW)."""
    notes = body.notes if body else None
    handover = handover_service.generate_clinical_handover(db, case_id, generating_user=user, notes=notes)
    return clinical_handover_dict(handover, role=user.role)


@router.get("/{case_id}/handover")
def get_current_handover(
    case_id: int,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    """Retrieves current approved handover, or latest draft for doctors."""
    c = db.get(EmergencyCase, case_id)
    if not c:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Emergency case not found")
    if not can_access_case(db, user, c, patient_scope="CARE_CONTINUITY_READ"):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Not allowed to view clinical handover")

    # If case has current_handover_id, return it
    if c.current_handover_id:
        h = db.get(ClinicalHandover, c.current_handover_id)
        if h:
            return clinical_handover_dict(h, role=user.role)

    # Otherwise return latest handover for doctor/admin
    latest = (
        db.query(ClinicalHandover)
        .filter(ClinicalHandover.emergency_case_id == case_id)
        .order_by(ClinicalHandover.version.desc())
        .first()
    )
    if not latest:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No clinical handover found for this emergency case.")
    return clinical_handover_dict(latest, role=user.role)


@router.get("/{case_id}/handover/{handover_id}")
def get_handover_version(
    case_id: int,
    handover_id: int,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    """Retrieves a specific handover version."""
    h = db.get(ClinicalHandover, handover_id)
    if not h or h.emergency_case_id != case_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Clinical handover not found")
    if not can_access_case(db, user, h.emergency_case, patient_scope="CARE_CONTINUITY_READ"):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Not allowed to view this clinical handover")
    view_role = "family" if (user.role in ("patient", "family") and h.emergency_case.patient.user_id != user.id) else user.role
    return clinical_handover_dict(h, role=view_role)


@router.post("/{case_id}/handover/{handover_id}/approve")
def approve_handover(
    case_id: int,
    handover_id: int,
    body: ClinicalHandoverApproveIn | None = None,
    user: User = Depends(require_clinical_authority),
    db: Session = Depends(get_db),
):
    """Authorized doctor approval gate for clinical handover."""
    notes = body.approval_notes if body else None
    h = handover_service.approve_clinical_handover(db, handover_id, doctor_user=user, approval_notes=notes)
    return clinical_handover_dict(h, role=user.role)


@router.post("/{case_id}/handover/{handover_id}/reject")
def reject_handover(
    case_id: int,
    handover_id: int,
    body: ClinicalHandoverRejectIn,
    user: User = Depends(require_clinical_authority),
    db: Session = Depends(get_db),
):
    """Authorized doctor rejection with clinical rationale."""
    h = handover_service.reject_clinical_handover(db, handover_id, doctor_user=user, rejection_reason=body.rejection_reason)
    return clinical_handover_dict(h, role=user.role)


# ==============================================================================
# 4. Receiving-Hospital Arrival & Handover Acknowledgement
# ==============================================================================

@router.post("/{case_id}/arrival")
def record_arrival(
    case_id: int,
    body: EmergencyArrivalIn | None = None,
    user: User = Depends(require_hospital_permission("ARRIVAL_CONFIRM")),
    db: Session = Depends(get_db),
):
    """
    Receiving hospital explicitly records physical patient arrival.
    Consumes confirmed ResourceReservation exactly once.
    """
    remarks = body.remarks if body else None
    c = emergency_service.record_patient_arrival(db, case_id, hospital_user=user, remarks=remarks)
    return case_dict(c, user.role, detail=True)


@router.post("/{case_id}/handover/acknowledge", status_code=status.HTTP_201_CREATED)
def acknowledge_handover_endpoint(
    case_id: int,
    body: HandoverAcknowledgeIn,
    user: User = Depends(require_hospital_permission("ARRIVAL_CONFIRM")),
    db: Session = Depends(get_db),
):
    """Receiving hospital explicitly acknowledges handover receipt."""
    ack = emergency_service.acknowledge_handover(
        db, case_id, hospital_user=user, handover_id=body.handover_id, operational_remarks=body.operational_remarks
    )
    return handover_acknowledgement_dict(ack)


# ==============================================================================
# 5. Checklist & Completion (Backwards Compatible)
# ==============================================================================

@router.post("/{case_id}/checklist")
def update_checklist(
    case_id: int,
    body: dict,
    user: User = Depends(require_roles("doctor", "hospital")),
    db: Session = Depends(get_db),
):
    c = db.get(EmergencyCase, case_id)
    if not c:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Emergency case not found")
    if not can_access_case(db, user, c):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Not allowed to update checklist for this case")
    idx = body.get("index")
    items = list(c.checklist or [])
    if idx is None or not (0 <= idx < len(items)):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Invalid checklist index")
    items[idx] = {**items[idx], "done": bool(body.get("done", True))}
    c.checklist = items
    ops.log_event(
        db,
        case_id,
        "CHECKLIST_UPDATED",
        f"'{items[idx]['item']}' marked {'done' if items[idx]['done'] else 'pending'}",
        user.role,
    )
    db.commit()
    return {"checklist": c.checklist}


@router.post("/{case_id}/complete")
def complete_case(
    case_id: int,
    user: User = Depends(require_roles("hospital", "doctor", "admin")),
    db: Session = Depends(get_db),
):
    c = emergency_service.complete_case(db, case_id, user)
    return case_dict(c, user.role, detail=True)


@router.post("/{case_id}/cancel")
def cancel_emergency(
    case_id: int,
    body: PreArrivalCancelIn | None = None,
    user: User = Depends(require_roles("patient", "family")),
    db: Session = Depends(get_db),
):
    """Owner / Caregiver cancels or removes an active pre-arrival emergency case."""
    c = emergency_service.cancel_emergency_case(db, case_id, user, reason=body.reason if body else None)
    return case_dict(c, user.role, detail=True)


@router.delete("/{case_id}")
def delete_emergency(
    case_id: int,
    user: User = Depends(require_roles("patient", "family")),
    db: Session = Depends(get_db),
):
    """Owner / Caregiver deletes/cancels an active pre-arrival emergency case cleanly."""
    c = emergency_service.cancel_emergency_case(db, case_id, user, reason="Deleted by Owner or Caregiver")
    return case_dict(c, user.role, detail=True)


# ==============================================================================
# 6. Explicit Pre-Hospital Clinician Case-Access Grants (Prompt 03)
# ==============================================================================

@router.post("/{case_id}/clinician-access", status_code=status.HTTP_201_CREATED)
def grant_clinician_access(
    case_id: int,
    body: ClinicianCaseAccessGrantIn,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    """Explicitly grants a specific clinician pre-hospital coordination access on an active case."""
    grant = access_service.grant_clinician_case_access(
        db,
        case_id=case_id,
        doctor_user_id=body.doctor_user_id,
        acting_user=user,
        purpose=body.purpose,
        valid_hours=body.valid_hours,
    )
    return {
        "id": grant.id,
        "emergency_case_id": grant.emergency_case_id,
        "doctor_user_id": grant.doctor_user_id,
        "granted_by_user_id": grant.granted_by_user_id,
        "purpose": grant.purpose,
        "status": grant.status,
        "valid_until": grant.valid_until.isoformat() if grant.valid_until else None,
        "created_at": grant.created_at.isoformat(),
    }


@router.get("/{case_id}/clinician-access")
def list_clinician_access_grants(
    case_id: int,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    case = db.get(EmergencyCase, case_id)
    if not case:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Emergency case not found")
    if user.role != "admin" and not can_access_case(db, user, case, patient_scope="EMERGENCY_STATUS_READ"):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Not allowed to view clinician access grants")
    rows = (
        db.query(EmergencyCaseAccessGrant)
        .filter(EmergencyCaseAccessGrant.emergency_case_id == case_id)
        .order_by(EmergencyCaseAccessGrant.created_at.desc())
        .all()
    )
    return [
        {
            "id": g.id,
            "emergency_case_id": g.emergency_case_id,
            "doctor_user_id": g.doctor_user_id,
            "purpose": g.purpose,
            "status": g.status,
            "valid_until": g.valid_until.isoformat() if g.valid_until else None,
            "revoked_at": g.revoked_at.isoformat() if g.revoked_at else None,
        }
        for g in rows
    ]


@router.post("/{case_id}/clinician-access/{grant_id}/revoke")
def revoke_clinician_access(
    case_id: int,
    grant_id: int,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    grant = access_service.revoke_clinician_case_access(db, case_id, grant_id, user)
    return {"id": grant.id, "status": grant.status, "revoked_at": grant.revoked_at.isoformat() if grant.revoked_at else None}


# ==============================================================================
# 6. Family-First Emergency Workspace, Audio Incidents, Sharing & Pre-Arrival (Prompt 08)
# ==============================================================================

@router.get("/{case_id}/workspace")
def get_emergency_workspace(
    case_id: int,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    """Unified patient/family/authorized-caregiver Patient Emergency Dashboard payload."""
    return emergency_service.get_emergency_workspace(db, case_id, user)


@router.get("/{case_id}/hospital-discovery")
def discover_emergency_hospitals(
    case_id: int,
    radius_km: float | None = Query(default=None, gt=0, le=500),
    city: str | None = Query(default=None),
    capability: str | None = Query(default=None),
    resource_type: str | None = Query(default=None),
    limit: int = Query(default=30, ge=1, le=100),
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    """Discovers verified active hospitals with real distance (when coords available) and readiness."""
    return emergency_service.discover_hospitals_for_emergency(
        db,
        case_id,
        user,
        radius_km=radius_km,
        city=city,
        capability=capability,
        resource_type=resource_type,
        limit=limit,
    )


@router.get("/{case_id}/travel-estimate")
async def get_travel_estimate(
    case_id: int,
    hospital_id: int | None = Query(default=None),
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    """Honest travel distance/time estimation for an emergency and candidate or confirmed hospital."""
    case = db.get(EmergencyCase, case_id)
    if not case:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Emergency case not found")
    if user.role != "admin" and not can_access_case(db, user, case, patient_scope="EMERGENCY_STATUS_READ"):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Not authorized to inspect travel estimate for this emergency")

    target_hid = hospital_id or case.hospital_id
    if not target_hid:
        return {
            "emergency_case_id": case.id,
            "hospital_id": None,
            "available": False,
            "distance_type": "UNAVAILABLE",
            "eta_source": "UNAVAILABLE",
            "straight_line_km": None,
            "route_distance_km": None,
            "eta_minutes": None,
            "notice": "No receiving or selected hospital specified yet.",
        }

    hosp = db.get(Hospital, target_hid)
    if not hosp or hosp.status != "VERIFIED":
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Target verified hospital not found")

    origin_lat = case.current_lat if case.current_lat is not None else case.lat
    origin_lng = case.current_lng if case.current_lng is not None else case.lng
    est = await maps.estimate_travel(origin_lat, origin_lng, hosp.lat, hosp.lng)
    return {
        "emergency_case_id": case.id,
        "hospital_id": hosp.id,
        "hospital_name": hosp.name,
        "patient_lat": origin_lat,
        "patient_lng": origin_lng,
        "hospital_lat": hosp.lat,
        "hospital_lng": hosp.lng,
        **est,
    }


@router.post("/{case_id}/incidents/audio", status_code=status.HTTP_201_CREATED)
async def upload_audio_incident(
    case_id: int,
    audio: UploadFile = File(...),
    transcript_text: str | None = Form(default=None),
    transcript_source: str | None = Form(default=None),
    duration_seconds: float | None = Form(default=None),
    lat: float | None = Form(default=None),
    lng: float | None = Form(default=None),
    accuracy_meters: float | None = Form(default=None),
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    """Uploads an optional voice incident recording with honest transcription provenance."""
    raw = await audio.read()
    rep = emergency_service.submit_audio_incident_report(
        db,
        case_id,
        user,
        file_bytes=raw,
        filename=audio.filename or "voice_incident.webm",
        content_type=audio.content_type or "audio/webm",
        transcript_text=transcript_text,
        transcript_source=transcript_source,
        duration_seconds=duration_seconds,
        lat=lat,
        lng=lng,
        accuracy_meters=accuracy_meters,
    )
    return incident_report_dict(rep)


@router.get("/{case_id}/incidents/{incident_id}/audio")
def download_audio_incident(
    case_id: int,
    incident_id: int,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    """Serves stored voice incident audio only to authorized case participants or active EMERGENCY_AUDIO grant holders."""
    rep = db.get(EmergencyIncidentReport, incident_id)
    if not rep or rep.emergency_case_id != case_id or not rep.audio_storage_url:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Audio incident recording not found")
    case = rep.emergency_case

    authorized = False
    if user.role in ("patient", "family", "doctor"):
        authorized = can_access_case(db, user, case, patient_scope="EMERGENCY_STATUS_READ")
    elif user.role == "hospital":
        from ..services import institution_access_service

        _, hosp = institution_access_service.require_hospital_permission(db, user, "REFERRAL_REVIEW")
        if case.hospital_id == hosp.id:
            authorized = True
        else:
            grant = emergency_sharing_service.get_active_hospital_grant(db, case.id, hosp.id)
            if grant and "EMERGENCY_AUDIO" in (grant.approved_categories or []):
                authorized = True

    if not authorized:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Not authorized to stream this emergency audio recording")

    path = storage.local_path(rep.audio_storage_url)
    if not path or not path.exists():
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Stored audio file could not be located on disk")

    return FileResponse(path, media_type=rep.audio_mime_type or "audio/webm", filename=path.name)


@router.get("/{case_id}/information-sharing")
def list_information_sharing_grants(
    case_id: int,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    case = db.get(EmergencyCase, case_id)
    if not case:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Emergency case not found")
    if user.role != "admin" and not can_access_case(db, user, case, patient_scope="EMERGENCY_STATUS_READ"):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Not authorized to inspect information sharing grants")

    emergency_sharing_service.expire_stale_sharing_grants(db, case.id)
    grants = (
        db.query(EmergencyInformationSharingGrant)
        .filter(EmergencyInformationSharingGrant.emergency_case_id == case.id)
        .order_by(EmergencyInformationSharingGrant.granted_at.desc())
        .all()
    )
    return {
        "emergency_case_id": case.id,
        "grants": [emergency_sharing_service.serialize_sharing_grant(g) for g in grants],
    }


@router.post("/{case_id}/information-sharing", status_code=status.HTTP_201_CREATED)
def create_information_sharing_grant(
    case_id: int,
    body: EmergencySharingGrantCreateIn,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    case = db.get(EmergencyCase, case_id)
    if not case:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Emergency case not found")
    grant = emergency_sharing_service.create_or_update_sharing_grant(
        db,
        case=case,
        hospital_id=body.recipient_hospital_id,
        acting_user=user,
        approved_categories=body.approved_categories,
        approved_report_ids=body.approved_report_ids,
        purpose=body.purpose,
        expires_in_minutes=body.expires_in_minutes,
        commit=True,
    )
    return emergency_sharing_service.serialize_sharing_grant(grant)


@router.post("/{case_id}/information-sharing/{grant_id}/revoke")
def revoke_information_sharing_grant(
    case_id: int,
    grant_id: int,
    body: EmergencySharingGrantRevokeIn | None = None,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    grant = db.get(EmergencyInformationSharingGrant, grant_id)
    if not grant or grant.emergency_case_id != case_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Information sharing grant not found for this case")
    updated = emergency_sharing_service.revoke_sharing_grant(
        db,
        grant_id=grant_id,
        acting_user=user,
        reason=body.reason if body else None,
    )
    return emergency_sharing_service.serialize_sharing_grant(updated)


@router.post("/{case_id}/prearrival-requests/preview")
def preview_prearrival_requests(
    case_id: int, body: PreArrivalRequestCreateIn, user: User = Depends(current_user), db: Session = Depends(get_db),
):
    case = db.get(EmergencyCase, case_id)
    if not case:
        raise HTTPException(404, "Emergency case not found")
    return {"previews": [
        emergency_sharing_service.preview_patient_packet(
            db, case, user, hospital_id, body.approved_categories, body.approved_report_ids,
        )
        for hospital_id in dict.fromkeys(body.hospital_ids)
    ]}


@router.post("/{case_id}/prearrival-requests", status_code=status.HTTP_201_CREATED)
def submit_prearrival_requests(
    case_id: int,
    body: PreArrivalRequestCreateIn,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    """Patient or authorized caregiver dispatches pre-arrival requests to selected verified hospitals."""
    created = referral_service.create_prearrival_requests(
        db,
        case_id=case_id,
        acting_user=user,
        hospital_ids=body.hospital_ids,
        requested_resource_type=body.requested_resource_type,
        is_general_intake=body.is_general_intake,
        notes=body.notes,
        response_timeout_minutes=body.response_timeout_minutes,
        share_with_requested_hospitals=body.share_with_requested_hospitals,
        approved_categories=body.approved_categories,
        approved_report_ids=body.approved_report_ids,
        sharing_expires_in_minutes=body.sharing_expires_in_minutes,
        idempotency_key=body.idempotency_key,
        preview_revisions=body.preview_revisions,
    )
    return {
        "emergency_case_id": case_id,
        "count": len(created),
        "requests": [referral_request_dict(r, role=user.role, detail=False) for r in created],
    }


@router.post("/{case_id}/prearrival-requests/{referral_id}/cancel")
def cancel_prearrival_request(
    case_id: int,
    referral_id: int,
    body: PreArrivalCancelIn | None = None,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    cancelled = referral_service.cancel_prearrival_request(
        db,
        case_id=case_id,
        referral_id=referral_id,
        acting_user=user,
        reason=body.reason if body else None,
    )
    return referral_request_dict(cancelled, role=user.role, detail=False)


@router.post("/{case_id}/prearrival-requests/{referral_id}/clarify")
def clarify_prearrival_request(
    case_id: int,
    referral_id: int,
    body: ReferralClarificationAnswerIn,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    updated = referral_service.respond_to_prearrival_clarification(
        db,
        case_id=case_id,
        referral_id=referral_id,
        acting_user=user,
        answer=body.answer,
    )
    return referral_request_dict(updated, role=user.role, detail=False)


# ==============================================================================
# 7. Active Emergency Journey Lifecycle, Live Tracking & Switching (Phase 02)
# ==============================================================================

@router.get("/{case_id}/journey")
def get_journey_status(
    case_id: int,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    case = db.get(EmergencyCase, case_id)
    if not case:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Emergency case not found")
    if user.role != "admin" and not can_access_case(db, user, case, patient_scope="EMERGENCY_STATUS_READ"):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Not allowed to inspect journey for this emergency")
    return {
        "emergency_case_id": case.id,
        "journey": emergency_service.compute_journey_snapshot(case),
    }


@router.post("/{case_id}/journey/start", status_code=status.HTTP_201_CREATED)
def start_or_switch_journey(
    case_id: int,
    body: JourneyStartIn,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    """Notify selected hospital (with explicit optional hospital switch) and start emergency journey."""
    return emergency_service.start_or_switch_emergency_journey(
        db,
        case_id=case_id,
        acting_user=user,
        hospital_id=body.hospital_id,
        requested_resource_type=body.requested_resource_type,
        is_general_intake=body.is_general_intake,
        notes=body.notes,
        response_timeout_minutes=body.response_timeout_minutes,
        share_with_requested_hospital=body.share_with_requested_hospital,
        share_journey_location=body.share_journey_location,
        approved_categories=body.approved_categories,
        approved_report_ids=body.approved_report_ids,
        sharing_expires_in_minutes=body.sharing_expires_in_minutes,
        idempotency_key=body.idempotency_key,
        preview_revision=body.preview_revision,
        switch_hospital=body.switch_hospital,
        switch_reason=body.switch_reason,
    )


@router.post("/{case_id}/journey/pause")
def pause_journey_tracking(
    case_id: int,
    body: JourneyActionIn | None = None,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    return emergency_service.pause_or_resume_journey(
        db, case_id, user, action="PAUSE", reason=body.reason if body else None
    )


@router.post("/{case_id}/journey/resume")
def resume_journey_tracking(
    case_id: int,
    body: JourneyActionIn | None = None,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    return emergency_service.pause_or_resume_journey(
        db, case_id, user, action="RESUME", reason=body.reason if body else None
    )


@router.post("/{case_id}/journey/report-arrival")
def report_journey_arrival(
    case_id: int,
    body: JourneyActionIn | None = None,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    return emergency_service.pause_or_resume_journey(
        db, case_id, user, action="REPORT_ARRIVAL", reason=body.reason if body else None
    )
