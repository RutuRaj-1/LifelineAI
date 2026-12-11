from datetime import date, datetime, timezone

from ..db import FirestoreSession as Session

from ..models import (
    AiIntelligenceTask,
    ClinicalAssessment,
    ClinicalHandover,
    ClinicalProvenance,
    ClinicalTransferAuthorization,
    Doctor,
    DoctorAssignment,
    DoctorAssignmentHistory,
    DoctorCredential,
    DoctorOperationalStatus,
    EmergencyCase,
    EmergencyIncidentReport,
    EmergencyInformationSharingGrant,
    EmergencySharingDelivery,
    EmergencyLocationUpdate,
    HandoverAcknowledgement,
    Hospital,
    HospitalCapability,
    HospitalDepartment,
    HospitalOnboardingApplication,
    HospitalResource,
    HospitalRoom,
    HospitalStaffInvitation,
    HospitalStaffMembership,
    HospitalVerificationEvent,
    HospitalWard,
    InstitutionalVerificationDocument,
    MedicalDocumentChunk,
    MedicalReport,
    Patient,
    PatientClinicalFact,
    PatientEncounter,
    PatientMovementHistory,
    PhysicalResourceUnit,
    ReferralRequest,
    ReferralResponse,
    ResourceAllocation,
    ResourceReservation,
    ResourceStatusHistory,
    SpecialistAvailability,
    SpecialistConsultationRequest,
)
from . import resource_service


def age_of(dob: str | None) -> int | None:
    try:
        d = date.fromisoformat(dob or "")
        t = date.today()
        return t.year - d.year - ((t.month, t.day) < (d.month, d.day))
    except ValueError:
        return None


def patient_dict(p: Patient) -> dict:
    return {
        "id": p.id,
        "user_id": p.user_id,
        "full_name": p.display_name,
        "email": p.user.email if p.user else None,
        "phone": p.contact_phone,
        "dob": p.dob,
        "age": age_of(p.dob),
        "gender": p.gender,
        "blood_group": p.blood_group,
        "address": p.address,
        "known_conditions": p.known_conditions,
        "known_allergies": p.known_allergies,
        "current_medications": p.current_medications,
        "consent_ai_summary": p.consent_ai_summary,
        "emergency_contacts": p.emergency_contacts or [],
        "profile_type": getattr(p, "profile_type", "ADULT_SELF"),
        "authority_type": getattr(p, "authority_type", "SELF_OWNED"),
        "authority_verification_status": getattr(p, "authority_verification_status", "SELF_ASSERTED"),
        "managed_by_user_id": getattr(p, "managed_by_user_id", None),
        "is_dependent": p.user_id is None,
    }


def report_dict(r: MedicalReport, with_text: bool = False, *, with_highlights: bool = True) -> dict:

    chunk_count = 0
    sess = getattr(r, "_session", None)
    if sess is not None and r.id is not None:
        chunk_count = (
            sess.query(MedicalDocumentChunk)
            .filter(MedicalDocumentChunk.medical_report_id == r.id, MedicalDocumentChunk.is_active == True)  # noqa: E712
            .count()
        )
    task_id = getattr(r, "document_task_id", None)
    task = sess.get(AiIntelligenceTask, task_id) if sess is not None and task_id is not None else None
    d = {
        "id": r.id,
        "patient_id": r.patient_id,
        "title": r.title,
        "report_type": r.report_type,
        "report_date": r.report_date,
        "ocr_status": r.ocr_status,
        "processing_status": getattr(r, "processing_status", "PROCESSED" if r.ocr_status == "ok" else "FAILED"),
        "extraction_method": getattr(r, "extraction_method", None),
        "page_count": getattr(r, "page_count", None),
        "processed_at": r.processed_at.isoformat() if getattr(r, "processed_at", None) else None,
        "processing_error": getattr(r, "processing_error", None),
        "source_version": getattr(r, "source_version", 1),
        "chunk_count": chunk_count,
        "document_task_status": task.task_status if task else None,
        "medical_extraction_status": getattr(r, "medical_extraction_status", None),
        "medical_extraction_mode": getattr(r, "medical_extraction_mode", None),
        "medical_extraction_model": getattr(r, "medical_extraction_model", None),
        "medical_event_count": getattr(r, "medical_event_count", None),
        "document_summary_status": getattr(r, "document_summary_status", None),
        "document_highlights": getattr(r, "document_highlights", None) if with_highlights else None,
        "original_filename": r.original_filename,
        "uploaded_at": r.uploaded_at.isoformat() if r.uploaded_at else None,
    }
    if with_text:
        d["extracted_text"] = r.extracted_text
    return d


def provenance_dict(pr: ClinicalProvenance) -> dict:
    return {
        "id": pr.id,
        "clinical_fact_id": pr.clinical_fact_id,
        "source_type": pr.source_type,
        "source_report_id": pr.source_report_id,
        "source_user_id": pr.source_user_id,
        "source_reference": pr.source_reference,
        "source_excerpt": pr.source_excerpt,
        "extracted_at": pr.extracted_at.isoformat() if pr.extracted_at else None,
        "verification_status": pr.verification_status,
        "verified_by_user_id": pr.verified_by_user_id,
        "verified_at": pr.verified_at.isoformat() if pr.verified_at else None,
        "verification_notes": pr.verification_notes,
        "created_at": pr.created_at.isoformat() if pr.created_at else None,
    }


def fact_dict(f: PatientClinicalFact) -> dict:
    return {
        "id": f.id,
        "patient_id": f.patient_id,
        "fact_type": f.fact_type,
        "fact_code": f.fact_code,
        "fact_value": f.fact_value,
        "normalized_value": f.normalized_value,
        "clinical_status": f.clinical_status,
        "effective_from": f.effective_from,
        "effective_to": f.effective_to,
        "created_at": f.created_at.isoformat() if f.created_at else None,
        "updated_at": f.updated_at.isoformat() if f.updated_at else None,
        "provenance_records": [provenance_dict(pr) for pr in (f.provenance_records or [])],
    }


def hospital_dict(h: Hospital, detail: bool = False) -> dict:
    d = {
        "id": h.id,
        "name": h.name,
        "legal_name": getattr(h, "legal_name", None),
        "registration_reference": getattr(h, "registration_reference", None),
        "address": h.address,
        "city": h.city,
        "state": getattr(h, "state", None),
        "postal_code": getattr(h, "postal_code", None),
        "phone": h.phone,
        "emergency_phone": getattr(h, "emergency_phone", None),
        "website": getattr(h, "website", None),
        "lat": h.lat,
        "lng": h.lng,
        "status": getattr(h, "status", "VERIFIED"),
        "operational_status": getattr(h, "operational_status", "ACTIVE"),
        "hospital_type": getattr(h, "hospital_type", "GENERAL"),
        "contact_email": getattr(h, "contact_email", None),
        "department_count": len(h.departments) if hasattr(h, "departments") and h.departments else 0,
        "capability_count": len(h.capabilities_rel) if hasattr(h, "capabilities_rel") and h.capabilities_rel else 0,
    }
    if detail:
        d.update({
            "verification_notes": getattr(h, "verification_notes", None),
            "verified_at": h.verified_at.isoformat() if getattr(h, "verified_at", None) else None,
            "created_at": h.created_at.isoformat() if getattr(h, "created_at", None) else None,
            "updated_at": h.updated_at.isoformat() if getattr(h, "updated_at", None) else None,
        })
    return d


def department_dict(d: HospitalDepartment) -> dict:
    return {
        "id": d.id,
        "hospital_id": d.hospital_id,
        "department_name": d.department_name,
        "department_code": d.department_code,
        "description": d.description,
        "operational_status": d.operational_status,
        "contact_information": d.contact_information,
        "created_at": d.created_at.isoformat() if d.created_at else None,
        "updated_at": d.updated_at.isoformat() if d.updated_at else None,
    }


def capability_dict(c: HospitalCapability) -> dict:
    return {
        "id": c.id,
        "hospital_id": c.hospital_id,
        "department_id": c.department_id,
        "department_name": c.department.department_name if c.department else None,
        "capability_code": c.capability_code,
        "capability_name": c.capability_name,
        "capability_category": c.capability_category,
        "description": c.description,
        "availability_mode": c.availability_mode,
        "verification_status": c.verification_status,
        "verified_by_user_id": c.verified_by_user_id,
        "verified_at": c.verified_at.isoformat() if c.verified_at else None,
        "verification_notes": getattr(c, "verification_notes", None),
        "verification_source": getattr(c, "verification_source", None),
        "created_at": c.created_at.isoformat() if c.created_at else None,
        "updated_at": c.updated_at.isoformat() if c.updated_at else None,
    }


def resource_dict(r: HospitalResource, active_holds: int = 0, detail: bool = False) -> dict:
    occupied = r.occupied_count or 0
    maintenance = r.maintenance_count or 0
    usable = resource_service.calculate_usable_capacity(r, active_holds)
    freshness = resource_service.calculate_freshness(r)

    out = {
        "id": r.id,
        "hospital_id": r.hospital_id,
        "department_id": r.department_id,
        "department_name": r.department.department_name if r.department else None,
        "resource_type": r.resource_type,
        "total": r.total,
        "physical_capacity": r.total,
        "tracking_mode": getattr(r, "tracking_mode", "AGGREGATE_ONLY"),
        "staffed_capacity": r.staffed_capacity,
        "occupied_count": occupied,
        "cleaning_count": getattr(r, "cleaning_count", 0) or 0,
        "maintenance_count": maintenance,
        "active_reserved_holds": active_holds,
        "usable_capacity": usable,
        "available": usable,  # synchronized legacy projection
        "operational_status": r.operational_status,
        "freshness_status": freshness,
        "status_source": r.status_source,
        "last_verified_at": r.last_verified_at.isoformat() if r.last_verified_at else None,
        "freshness_window_minutes": r.freshness_window_minutes or 60,
        "updated_at": r.updated_at.isoformat() if r.updated_at else None,
    }
    if detail:
        out.update({
            "verified_by_user_id": r.verified_by_user_id,
        })
    return out


def resource_history_dict(h: ResourceStatusHistory) -> dict:
    return {
        "id": h.id,
        "hospital_resource_id": h.hospital_resource_id,
        "physical_resource_unit_id": getattr(h, "physical_resource_unit_id", None),
        "previous_status": h.previous_status,
        "new_status": h.new_status,
        "previous_staffing_status": getattr(h, "previous_staffing_status", None),
        "new_staffing_status": getattr(h, "new_staffing_status", None),
        "previous_available_count": h.previous_available_count,
        "new_available_count": h.new_available_count,
        "verification_source": h.verification_source,
        "verified_by_user_id": h.verified_by_user_id,
        "verified_at": h.verified_at.isoformat() if h.verified_at else None,
        "remarks": h.remarks,
        "reason": getattr(h, "reason", None),
        "created_at": h.created_at.isoformat() if h.created_at else None,
    }


def reservation_dict(res: ResourceReservation) -> dict:
    return {
        "id": res.id,
        "referral_request_id": res.referral_request_id,
        "hospital_resource_id": res.hospital_resource_id,
        "resource_type": res.hospital_resource.resource_type if res.hospital_resource else None,
        "quantity": res.quantity,
        "reservation_status": res.reservation_status,
        "held_at": res.held_at.isoformat() if res.held_at else None,
        "expires_at": res.expires_at.isoformat() if res.expires_at else None,
        "confirmed_at": res.confirmed_at.isoformat() if res.confirmed_at else None,
        "confirmed_by_user_id": res.confirmed_by_user_id,
        "released_at": res.released_at.isoformat() if res.released_at else None,
        "release_reason": res.release_reason,
        "idempotency_key": res.idempotency_key,
        "created_at": res.created_at.isoformat() if res.created_at else None,
        "updated_at": res.updated_at.isoformat() if res.updated_at else None,
    }


def doctor_dict(d: Doctor) -> dict:
    return {
        "id": d.id,
        "user_id": d.user_id,
        "name": d.user.full_name,
        "specialty": d.specialty,
        "qualification": d.qualification,
        "hospital_id": d.hospital_id,
        "department_id": getattr(d, "department_id", None),
        "department_name": d.department.department_name if getattr(d, "department", None) else None,
        "designation": getattr(d, "designation", None),
        "experience_years": getattr(d, "experience_years", None),
        "designation_reviewed_at": (
            d.designation_reviewed_at.isoformat() if getattr(d, "designation_reviewed_at", None) else None
        ),
        "registration_reference": getattr(d, "registration_reference", None),
        "registration_authority": getattr(d, "registration_authority", None),
        "credential_status": getattr(d, "credential_status", "PENDING_REVIEW"),
        "is_available": d.is_available,
    }


def case_dict(c: EmergencyCase, role: str, detail: bool = False) -> dict:
    """Role-aware: family never receives the medical brief or clinical profile."""
    p, h, d = c.patient, c.hospital, c.doctor
    out = {
        "id": c.id,
        "status": c.status,
        "priority": c.priority,
        "emergency_type": c.emergency_type,
        "lat": c.lat,
        "lng": c.lng,
        "current_lat": c.current_lat,
        "current_lng": c.current_lng,
        "eta_minutes": c.eta_minutes,
        "initial_eta_minutes": c.initial_eta_minutes,
        "specialty": c.specialty,
        "origin_type": getattr(c, "origin_type", "PATIENT_SOS"),
        "initiated_by_user_id": getattr(c, "initiated_by_user_id", None),
        "household_id": getattr(c, "household_id", None),
        "authorization_context": getattr(c, "authorization_context", None),
        "handover_status": getattr(c, "handover_status", "PENDING"),
        "location_source": getattr(c, "location_source", "DEVICE_GPS"),
        "location_accuracy_meters": getattr(c, "location_accuracy_meters", None),
        "current_handover_id": getattr(c, "current_handover_id", None),
        "reserved_resources": c.reserved_resources or [],
        "created_at": c.created_at.isoformat() if c.created_at else None,
        "updated_at": c.updated_at.isoformat() if c.updated_at else None,
        "patient": {"id": p.id, "full_name": p.display_name},
        "hospital": h and {
            "id": h.id,
            "name": h.name,
            "address": h.address,
            "lat": h.lat,
            "lng": h.lng,
            "phone": h.phone,
        },
        "doctor": d and {"id": d.id, "name": d.user.full_name, "specialty": d.specialty},
        "summary_ready": c.ai_summary is not None,
    }
    if role != "family":
        out["symptoms"] = c.symptoms
        out["patient"].update({
            "age": age_of(p.dob),
            "gender": p.gender,
            "blood_group": p.blood_group,
            "phone": p.contact_phone,
            "emergency_contacts": p.emergency_contacts or [],
        })
        out["checklist"] = c.checklist or []
        if role in ("hospital", "doctor", "admin"):

            sess = getattr(c, "_session", None)
            if sess is not None and c.id is not None:
                enc = (
                    sess.query(PatientEncounter)
                    .filter(
                        PatientEncounter.emergency_case_id == c.id,
                        PatientEncounter.encounter_status != "CANCELLED",
                    )
                    .order_by(PatientEncounter.id.desc())
                    .first()
                )
                out["encounter"] = encounter_dict(enc, detail=False) if enc else None
        if detail:
            consent_ok = p is None or bool(getattr(p, "consent_ai_summary", True))
            if role not in ("family", "admin") and consent_ok:
                out["ai_summary"] = c.ai_summary
            else:
                out["ai_summary"] = None
    return out


def referral_response_dict(resp: ReferralResponse) -> dict:
    return {
        "id": resp.id,
        "referral_request_id": resp.referral_request_id,
        "responding_user_id": resp.responding_user_id,
        "responding_user_name": resp.responding_user.full_name if resp.responding_user else None,
        "response_type": resp.response_type,
        "response_notes": resp.response_notes,
        "reason_code": resp.reason_code,
        "responded_at": resp.responded_at.isoformat() if resp.responded_at else None,
        "created_at": resp.created_at.isoformat() if resp.created_at else None,
    }


def referral_request_dict(r: ReferralRequest, role: str = "hospital", detail: bool = False) -> dict:
    case = r.emergency_case
    hosp = r.hospital
    patient = case.patient if case else None

    out = {
        "id": r.id,
        "emergency_case_id": r.emergency_case_id,
        "hospital_id": r.hospital_id,
        "hospital_name": hosp.name if hosp else None,
        "hospital_city": hosp.city if hosp else None,
        "hospital_address": hosp.address if hosp else None,
        "hospital_phone": hosp.phone if hosp else None,
        "hospital_emergency_phone": getattr(hosp, "emergency_phone", None) if hosp else None,
        "hospital_lat": hosp.lat if hosp else None,
        "hospital_lng": hosp.lng if hosp else None,
        "request_reference": r.request_reference,
        "request_round": r.request_round,
        "request_origin": getattr(r, "request_origin", "CLINICIAN_REFERRAL"),
        "initiated_by_user_id": getattr(r, "initiated_by_user_id", None),
        "is_general_intake": bool(getattr(r, "is_general_intake", False)),
        "sharing_grant_id": getattr(r, "sharing_grant_id", None),
        "status": r.status,
        "requested_resource_type": r.requested_resource_type,
        "priority": r.priority,
        "notes": r.notes,
        "requested_at": r.requested_at.isoformat() if r.requested_at else None,
        "response_deadline": r.response_deadline.isoformat() if r.response_deadline else None,
        "responded_at": r.responded_at.isoformat() if r.responded_at else None,
        "is_active_acceptance": r.is_active_acceptance,
        "decline_reason_code": r.decline_reason_code,
        "clarification_notes": r.clarification_notes,
        "created_at": r.created_at.isoformat() if r.created_at else None,
        "updated_at": r.updated_at.isoformat() if r.updated_at else None,
        "responses": [referral_response_dict(resp) for resp in (r.responses or [])],
    }

    active_resv = next(
        (resv for resv in (r.reservations or []) if resv.reservation_status in ("HELD", "CONFIRMED", "CONSUMED")),
        None,
    )
    out["active_reservation_id"] = active_resv.id if active_resv else None
    out["active_reservation_status"] = active_resv.reservation_status if active_resv else None
    out["physical_allocation"] = None
    if active_resv is not None:

        sess = getattr(r, "_session", None)
        if sess is not None:
            alloc = (
                sess.query(ResourceAllocation)
                .filter(
                    ResourceAllocation.resource_reservation_id == active_resv.id,
                    ResourceAllocation.allocation_status.in_(["HELD", "RESERVED", "OCCUPIED"]),
                )
                .first()
            )
            out["physical_allocation"] = allocation_dict(alloc) if alloc else None

    # Data minimization: for PATIENT_PREARRIVAL / CAREGIVER_PREARRIVAL viewed by hospital staff,
    # expose ONLY explicitly shared categories governed by an active EmergencyInformationSharingGrant.
    request_origin = getattr(r, "request_origin", "CLINICIAN_REFERRAL")
    is_prearrival = request_origin in ("PATIENT_PREARRIVAL", "CAREGIVER_PREARRIVAL")
    if patient and is_prearrival and role == "hospital" and case is not None:
        from . import emergency_sharing_service

        sess = getattr(r, "_session", None)
        shared_packet = None
        if sess is not None and r.sharing_delivery_id:
            delivery = sess.get(EmergencySharingDelivery, r.sharing_delivery_id)
            grant = emergency_sharing_service.get_active_hospital_grant(sess, case.id, r.hospital_id)
            if delivery and grant and delivery.grant_id == grant.id and delivery.hospital_id == r.hospital_id:
                packet = delivery.packet
                report_ids = {entry["id"] for entry in packet.get("selected_reports", [])}
                if set(packet["approved_categories"]) <= set(grant.approved_categories or []) and report_ids <= set(grant.approved_report_ids or []):
                    shared_packet = packet
        elif sess is not None:
            shared_packet = emergency_sharing_service.build_hospital_shared_packet(sess, case, r.hospital_id)
        out["shared_packet"] = shared_packet
        cats_shared = set(shared_packet.get("approved_categories") or []) if shared_packet else set()
        id_shared = "PATIENT_IDENTITY_CONTACT" in cats_shared
        out["patient_summary"] = {
            "emergency_type": case.emergency_type,
            "priority": case.priority,
            "symptoms": case.symptoms,
            "sharing_status": "ACTIVE_GRANT" if shared_packet else "NOT_SHARED_OR_REVOKED",
            "full_name": patient.display_name if id_shared else None,
            "age": age_of(patient.dob) if id_shared else None,
            "gender": patient.gender if id_shared else None,
            "blood_group": patient.blood_group if id_shared else None,
            "shared_categories": shared_packet.get("approved_categories", []) if shared_packet else [],
        }
        from . import emergency_service

        j_snap = emergency_service.compute_journey_snapshot(case)
        is_target = j_snap["target_hospital_id"] == r.hospital_id or case.hospital_id == r.hospital_id
        loc_active = bool(
            is_target
            and j_snap["location_sharing_authorized"]
            and j_snap["journey_state"] not in ("TRACKING_PAUSED", "CANCELLED", "ENDED")
            and r.status in ("SENT", "REVIEWING", "CLARIFICATION_REQUIRED", "ACCEPTED")
        )
        out["journey_summary"] = {
            "journey_state": j_snap["journey_state"] if is_target else "NOT_TARGETED",
            "location_sharing_status": "ACTIVE" if loc_active else "STOPPED_OR_NOT_SHARED",
            "is_approaching": bool(is_target and j_snap["is_approaching"] and loc_active),
            "is_stale": bool(is_target and j_snap["is_stale"]),
            "last_location_at": j_snap["last_location_at"] if loc_active else None,
            "accuracy_meters": j_snap["accuracy_meters"] if loc_active else None,
            "remaining_distance_km": j_snap["remaining_distance_km"] if loc_active else None,
            "eta_minutes": case.eta_minutes if loc_active else None,
        }
    elif patient:
        patient_summary = {
            "age": age_of(patient.dob),
            "gender": patient.gender,
            "blood_group": patient.blood_group,
            "emergency_type": case.emergency_type if case else None,
            "priority": case.priority if case else None,
            "symptoms": case.symptoms if case else None,
            "specialty": case.specialty if case else None,
        }

        # Include structured verified facts if detail requested
        if detail and hasattr(patient, "clinical_facts") and patient.clinical_facts:
            facts = []
            for f in patient.clinical_facts:
                if f.clinical_status == "ACTIVE":
                    provenance_sources = [p.source_type for p in f.provenance_records]
                    facts.append({
                        "fact_type": f.fact_type,
                        "fact_value": f.fact_value,
                        "provenance_sources": provenance_sources,
                    })
            patient_summary["clinical_facts"] = facts

        out["patient_summary"] = patient_summary
        out["shared_packet"] = None

    return out


def incident_report_dict(r: EmergencyIncidentReport) -> dict:
    return {
        "id": r.id,
        "emergency_case_id": r.emergency_case_id,
        "reporter_user_id": r.reporter_user_id,
        "reporter_user_name": r.reporter_user.full_name if r.reporter_user else None,
        "reporter_type": r.reporter_type,
        "reporter_role": getattr(r, "reporter_role", None),
        "report_type": r.report_type,
        "reported_text": r.reported_text,
        "observed_at": r.observed_at.isoformat() if r.observed_at else None,
        "received_at": r.received_at.isoformat() if r.received_at else None,
        "location_latitude": r.location_latitude,
        "location_longitude": r.location_longitude,
        "location_accuracy_meters": getattr(r, "location_accuracy_meters", None),
        "verification_status": r.verification_status,
        "parent_report_id": getattr(r, "parent_report_id", None),
        "idempotency_key": getattr(r, "idempotency_key", None),
        "audio_storage_url": getattr(r, "audio_storage_url", None),
        "audio_download_path": f"/api/emergency/{r.emergency_case_id}/incidents/{r.id}/audio" if getattr(r, "audio_storage_url", None) else None,
        "audio_mime_type": getattr(r, "audio_mime_type", None),
        "audio_duration_seconds": getattr(r, "audio_duration_seconds", None),
        "transcribed_text": getattr(r, "transcribed_text", None),
        "transcription_status": getattr(r, "transcription_status", "NONE"),
        "transcription_provenance": getattr(r, "transcription_provenance", None),
        "created_at": r.created_at.isoformat() if r.created_at else None,
    }


def clinical_handover_dict(h: ClinicalHandover, role: str = "doctor") -> dict:
    data = h.handover_data or {}
    # If role == "family", redact detailed historical clinical notes per privacy policy
    if role == "family":
        data = {
            "emergency_identification": data.get("emergency_identification"),
            "non_diagnostic_disclaimer": data.get("non_diagnostic_disclaimer"),
            "status": "Redacted for family view per patient privacy consent",
        }

    return {
        "id": h.id,
        "emergency_case_id": h.emergency_case_id,
        "version": h.version,
        "status": h.status,
        "handover_data": data,
        "is_current_approved": h.is_current_approved,
        "approved_by_user_id": h.approved_by_user_id,
        "approved_by_name": h.approved_by.full_name if h.approved_by else None,
        "approved_at": h.approved_at.isoformat() if h.approved_at else None,
        "approval_notes": h.approval_notes,
        "rejection_reason": h.rejection_reason,
        "acknowledgements_count": len(h.acknowledgements) if hasattr(h, "acknowledgements") and h.acknowledgements else 0,
        "created_at": h.created_at.isoformat() if h.created_at else None,
    }


def handover_acknowledgement_dict(ack: HandoverAcknowledgement) -> dict:
    return {
        "id": ack.id,
        "emergency_case_id": ack.emergency_case_id,
        "hospital_id": ack.hospital_id,
        "hospital_name": ack.hospital.name if ack.hospital else None,
        "handover_id": ack.handover_id,
        "handover_version": ack.handover.version if ack.handover else None,
        "acknowledged_by_user_id": ack.acknowledged_by_user_id,
        "acknowledged_by_name": ack.acknowledged_by.full_name if ack.acknowledged_by else None,
        "acknowledged_at": ack.acknowledged_at.isoformat() if ack.acknowledged_at else None,
        "status": ack.status,
        "operational_remarks": ack.operational_remarks,
    }


def verification_document_dict(doc: InstitutionalVerificationDocument) -> dict:
    return {
        "id": doc.id,
        "application_id": doc.application_id,
        "document_type": doc.document_type,
        "title": doc.original_filename,
        "original_filename": doc.original_filename,
        "uploaded_by_user_id": doc.uploaded_by_user_id,
        "uploaded_at": doc.uploaded_at.isoformat() if doc.uploaded_at else None,
        "verification_status": doc.verification_status,
        "review_notes": doc.review_notes,
        "reviewed_by_user_id": doc.reviewed_by_user_id,
        "reviewed_at": doc.reviewed_at.isoformat() if doc.reviewed_at else None,
        "created_at": doc.uploaded_at.isoformat() if doc.uploaded_at else None,
    }


def verification_event_dict(ev: HospitalVerificationEvent) -> dict:
    return {
        "id": ev.id,
        "hospital_id": ev.hospital_id,
        "application_id": ev.application_id,
        "event_type": ev.event_type,
        "actor_user_id": ev.actor_user_id,
        "actor_role": ev.actor.role if ev.actor else None,
        "previous_status": ev.previous_status,
        "new_status": ev.new_status,
        "notes": ev.notes,
        "created_at": ev.created_at.isoformat() if ev.created_at else None,
    }


def application_dict(app: HospitalOnboardingApplication, detail: bool = False) -> dict:
    out = {
        "id": app.id,
        "application_reference": f"HAPP-{app.id:05d}",
        "status": app.application_status,
        "application_status": app.application_status,
        "institution_name": app.public_name,
        "public_name": app.public_name,
        "legal_entity_name": app.legal_name,
        "legal_name": app.legal_name,
        "hospital_type": app.institution_type,
        "institution_type": app.institution_type,
        "registration_number": app.registration_reference,
        "registration_reference": app.registration_reference,
        "official_email": app.official_email,
        "official_phone": app.phone,
        "emergency_contact_phone": app.emergency_phone,
        "address_line": app.address,
        "city": app.city,
        "state": app.state,
        "postal_code": app.postal_code,
        "lat": app.lat,
        "lng": app.lng,
        "website": app.website,
        "applicant_user_id": app.applicant_user_id,
        "applicant_full_name": app.representative_name,
        "applicant_designation": app.representative_designation,
        "applicant_email": app.applicant.email if app.applicant else app.official_email,
        "applicant_phone": app.representative_contact,
        "submitted_at": app.submitted_at.isoformat() if app.submitted_at else None,
        "reviewed_by_user_id": app.reviewed_by_user_id,
        "reviewed_at": app.reviewed_at.isoformat() if app.reviewed_at else None,
        "review_notes": app.review_notes,
        "clarification_request_notes": app.clarification_request_notes,
        "clarification_response": app.clarification_response_notes,
        "rejection_reason": app.rejection_reason,
        "approved_hospital_id": app.hospital_id if app.application_status == "APPROVED" else None,
        "hospital_id": app.hospital_id,
        "document_count": len(app.documents) if hasattr(app, "documents") and app.documents else 0,
        "created_at": app.created_at.isoformat() if app.created_at else None,
        "updated_at": app.updated_at.isoformat() if app.updated_at else None,
    }
    if detail:
        out["documents"] = [verification_document_dict(d) for d in (app.documents or [])]
        out["audit_events"] = [verification_event_dict(ev) for ev in (app.events or [])]
    return out


def staff_membership_dict(m: HospitalStaffMembership) -> dict:
    return {
        "id": m.id,
        "hospital_id": m.hospital_id,
        "user_id": m.user_id,
        "full_name": m.user.full_name if m.user else None,
        "email": m.user.email if m.user else None,
        "phone": m.user.phone if m.user else None,
        "user_role": m.user.role if m.user else None,
        "staff_role": m.staff_role,
        "department_id": m.department_id,
        "department_name": m.department.department_name if m.department else None,
        "membership_status": m.membership_status,
        "invited_by_user_id": m.invited_by_user_id,
        "activated_at": m.activated_at.isoformat() if m.activated_at else None,
        "suspended_at": m.suspended_at.isoformat() if m.suspended_at else None,
        "suspension_reason": m.status_reason if m.membership_status == "SUSPENDED" else None,
        "revoked_at": m.revoked_at.isoformat() if m.revoked_at else None,
        "revocation_reason": m.status_reason if m.membership_status == "REVOKED" else None,
        "status_reason": m.status_reason,
        "created_at": m.created_at.isoformat() if m.created_at else None,
        "updated_at": m.updated_at.isoformat() if m.updated_at else None,
    }


def staff_invitation_dict(inv: HospitalStaffInvitation) -> dict:
    return {
        "id": inv.id,
        "hospital_id": inv.hospital_id,
        "hospital_name": inv.hospital.name if inv.hospital else None,
        "email": inv.intended_email,
        "intended_email": inv.intended_email,
        "invited_full_name": inv.intended_email,
        "staff_role": inv.staff_role,
        "department_id": inv.department_id,
        "department_name": inv.department.department_name if inv.department else None,
        "status": inv.status,
        "expires_at": inv.expires_at.isoformat() if inv.expires_at else None,
        "invited_by_user_id": inv.invited_by_user_id,
        "accepted_by_user_id": inv.accepted_by_user_id,
        "accepted_at": inv.accepted_at.isoformat() if inv.accepted_at else None,
        "revoked_at": inv.revoked_at.isoformat() if inv.revoked_at else None,
        "created_at": inv.created_at.isoformat() if inv.created_at else None,
    }


def doctor_credential_dict(cred: DoctorCredential) -> dict:
    doc = cred.doctor
    return {
        "id": cred.id,
        "doctor_id": cred.doctor_id,
        "doctor_name": doc.user.full_name if doc and doc.user else None,
        "doctor_email": doc.user.email if doc and doc.user else None,
        "hospital_id": cred.hospital_id,
        "hospital_name": cred.hospital.name if cred.hospital else None,
        "department_id": doc.department_id if doc else None,
        "medical_registration_number": cred.registration_reference,
        "issuing_council_or_authority": cred.registration_authority,
        "specialty": cred.documented_specialty,
        "qualification": cred.documented_qualification,
        "evidence_filename": cred.evidence_filename,
        "has_evidence_file": bool(cred.evidence_reference),
        "status": cred.credential_status,
        "credential_status": cred.credential_status,
        "submitted_at": cred.created_at.isoformat() if cred.created_at else None,
        "reviewed_by_user_id": cred.reviewed_by_user_id,
        "reviewed_at": cred.reviewed_at.isoformat() if cred.reviewed_at else None,
        "review_notes": cred.review_notes,
        "rejection_reason": cred.rejection_reason,
        "created_at": cred.created_at.isoformat() if cred.created_at else None,
        "updated_at": cred.updated_at.isoformat() if cred.updated_at else None,
    }


def ward_dict(w: HospitalWard, unit_counts: dict[str, int] | None = None) -> dict:
    return {
        "id": w.id,
        "hospital_id": w.hospital_id,
        "department_id": w.department_id,
        "department_name": w.department.department_name if w.department else None,
        "ward_name": w.ward_name,
        "ward_code": w.ward_code,
        "ward_type": w.ward_type,
        "floor": w.floor,
        "operational_status": w.operational_status,
        "room_count": len([r for r in (w.rooms or []) if r.archived_at is None]),
        "unit_counts": unit_counts or {},
        "created_at": w.created_at.isoformat() if w.created_at else None,
        "updated_at": w.updated_at.isoformat() if w.updated_at else None,
        "archived_at": w.archived_at.isoformat() if w.archived_at else None,
    }


def room_dict(r: HospitalRoom) -> dict:
    return {
        "id": r.id,
        "hospital_id": r.hospital_id,
        "ward_id": r.ward_id,
        "ward_name": r.ward.ward_name if r.ward else None,
        "department_id": r.ward.department_id if r.ward else None,
        "room_number": r.room_number,
        "room_name": r.room_name,
        "room_type": r.room_type,
        "operational_status": r.operational_status,
        "unit_count": len([u for u in (r.units or []) if u.archived_at is None]),
        "created_at": r.created_at.isoformat() if r.created_at else None,
        "updated_at": r.updated_at.isoformat() if r.updated_at else None,
        "archived_at": r.archived_at.isoformat() if r.archived_at else None,
    }


def physical_unit_dict(
    db: Session,
    u: PhysicalResourceUnit,
    *,
    active_allocation: ResourceAllocation | None = None,
    include_encounter_ref: bool = True,
) -> dict:
    freshness = resource_service.calculate_unit_freshness(u)
    eligible, eligibility_reason = resource_service.is_unit_eligible_for_allocation(db, u)
    display_status = resource_service.derive_unit_display_status(db, u)

    encounter_ref = None
    if include_encounter_ref and active_allocation:
        if active_allocation.encounter:
            encounter_ref = active_allocation.encounter.encounter_reference
        elif active_allocation.emergency_case_id:
            encounter_ref = f"CASE-{active_allocation.emergency_case_id}"

    return {
        "id": u.id,
        "hospital_id": u.hospital_id,
        "hospital_resource_id": u.hospital_resource_id,
        "department_id": u.department_id,
        "department_name": u.department.department_name if u.department else None,
        "ward_id": u.ward_id,
        "ward_name": u.ward.ward_name if u.ward else None,
        "room_id": u.room_id,
        "room_number": u.room.room_number if u.room else None,
        "room_name": u.room.room_name if u.room else None,
        "unit_code": u.unit_code,
        "unit_name": u.unit_name,
        "resource_type": u.resource_type,
        "operational_status": u.operational_status,
        "staffing_status": u.staffing_status,
        "allocation_state": u.allocation_state,
        "freshness_status": freshness,
        "display_status": display_status,
        "is_eligible": eligible,
        "eligibility_reason": eligibility_reason,
        "freshness_window_minutes": u.freshness_window_minutes,
        "last_verified_at": u.last_verified_at.isoformat() if u.last_verified_at else None,
        "verified_by_user_id": u.verified_by_user_id,
        "notes": u.notes,
        "active_allocation_id": active_allocation.id if active_allocation else None,
        "current_encounter_reference": encounter_ref,
        "created_at": u.created_at.isoformat() if u.created_at else None,
        "updated_at": u.updated_at.isoformat() if u.updated_at else None,
        "archived_at": u.archived_at.isoformat() if u.archived_at else None,
    }


def allocation_dict(a: ResourceAllocation) -> dict:
    u = a.physical_unit
    return {
        "id": a.id,
        "hospital_id": a.hospital_id,
        "physical_resource_unit_id": a.physical_resource_unit_id,
        "unit_code": u.unit_code if u else None,
        "unit_name": u.unit_name if u else None,
        "resource_type": u.resource_type if u else None,
        "department_id": u.department_id if u else None,
        "department_name": u.department.department_name if u and u.department else None,
        "ward_id": u.ward_id if u else None,
        "ward_name": u.ward.ward_name if u and u.ward else None,
        "room_id": u.room_id if u else None,
        "room_number": u.room.room_number if u and u.room else None,
        "patient_encounter_id": a.patient_encounter_id,
        "encounter_reference": a.encounter.encounter_reference if a.encounter else None,
        "emergency_case_id": a.emergency_case_id,
        "resource_reservation_id": a.resource_reservation_id,
        "allocation_status": a.allocation_status,
        "assigned_by_user_id": a.assigned_by_user_id,
        "assigned_at": a.assigned_at.isoformat() if a.assigned_at else None,
        "occupied_at": a.occupied_at.isoformat() if a.occupied_at else None,
        "released_at": a.released_at.isoformat() if a.released_at else None,
        "released_by_user_id": a.released_by_user_id,
        "release_reason": a.release_reason,
        "notes": a.notes,
    }


def movement_dict(m: PatientMovementHistory) -> dict:
    return {
        "id": m.id,
        "hospital_id": m.hospital_id,
        "patient_encounter_id": m.patient_encounter_id,
        "from_department_id": m.from_department_id,
        "from_department_name": m.from_department.department_name if m.from_department else None,
        "to_department_id": m.to_department_id,
        "to_department_name": m.to_department.department_name if m.to_department else None,
        "from_ward_id": m.from_ward_id,
        "from_ward_name": m.from_ward.ward_name if m.from_ward else None,
        "to_ward_id": m.to_ward_id,
        "to_ward_name": m.to_ward.ward_name if m.to_ward else None,
        "from_room_id": m.from_room_id,
        "from_room_number": m.from_room.room_number if m.from_room else None,
        "to_room_id": m.to_room_id,
        "to_room_number": m.to_room.room_number if m.to_room else None,
        "from_bed_id": m.from_bed_id,
        "from_bed_code": m.from_bed.unit_code if m.from_bed else None,
        "to_bed_id": m.to_bed_id,
        "to_bed_code": m.to_bed.unit_code if m.to_bed else None,
        "movement_reason": m.movement_reason,
        "clinical_authorization_ref": m.clinical_authorization_ref,
        "clinical_transfer_authorization_id": getattr(m, "clinical_transfer_authorization_id", None),
        "authorized_by_doctor_user_id": m.authorized_by_doctor_user_id,
        "authorized_by_doctor_name": m.authorized_by_doctor.full_name if m.authorized_by_doctor else None,
        "recorded_by_user_id": m.recorded_by_user_id,
        "recorded_by_name": m.recorded_by.full_name if m.recorded_by else None,
        "moved_at": m.moved_at.isoformat() if m.moved_at else None,
    }


def shift_dict(s: SpecialistAvailability) -> dict:
    doc = s.doctor
    return {
        "id": s.id,
        "doctor_id": s.doctor_id,
        "doctor_name": doc.user.full_name if doc and doc.user else f"Doctor #{s.doctor_id}",
        "specialty": doc.specialty if doc else None,
        "designation": getattr(doc, "designation", None) if doc else None,
        "credential_status": getattr(doc, "credential_status", "PENDING_REVIEW") if doc else None,
        "hospital_id": s.hospital_id,
        "department_id": s.department_id,
        "department_name": s.department.department_name if getattr(s, "department", None) else None,
        "shift_start": s.shift_start.isoformat() if s.shift_start else None,
        "shift_end": s.shift_end.isoformat() if s.shift_end else None,
        "shift_type": getattr(s, "shift_type", "CUSTOM"),
        "shift_status": getattr(s, "shift_status", "SCHEDULED"),
        "availability_status": s.availability_status,
        "timezone_name": getattr(s, "timezone_name", "UTC"),
        "on_call": s.on_call,
        "notes": getattr(s, "notes", None),
        "last_verified_at": s.last_verified_at.isoformat() if s.last_verified_at else None,
        "verified_by_user_id": s.verified_by_user_id,
        "created_at": s.created_at.isoformat() if s.created_at else None,
        "updated_at": s.updated_at.isoformat() if s.updated_at else None,
    }


def doctor_operational_status_dict(st: DoctorOperationalStatus) -> dict:
    doc = st.doctor
    return {
        "id": st.id,
        "doctor_id": st.doctor_id,
        "user_id": doc.user_id if doc else None,
        "doctor_name": doc.user.full_name if doc and doc.user else f"Doctor #{st.doctor_id}",
        "specialty": doc.specialty if doc else None,
        "designation": getattr(doc, "designation", None) if doc else None,
        "credential_status": getattr(doc, "credential_status", "PENDING_REVIEW") if doc else None,
        "hospital_id": st.hospital_id,
        "availability_status": st.availability_status,
        "current_department_id": st.current_department_id,
        "current_department_name": st.current_department.department_name if st.current_department else None,
        "assigned_location_label": st.assigned_location_label,
        "reported_location_label": st.reported_location_label,
        "location_source": st.location_source,
        "status_source": st.status_source,
        "reason": st.reason,
        "last_confirmed_at": st.last_confirmed_at.isoformat() if st.last_confirmed_at else None,
        "updated_by_user_id": st.updated_by_user_id,
        "updated_by_name": st.updated_by.full_name if st.updated_by else None,
        "updated_at": st.updated_at.isoformat() if st.updated_at else None,
    }


def doctor_assignment_history_dict(h: DoctorAssignmentHistory) -> dict:
    return {
        "id": h.id,
        "assignment_id": h.assignment_id,
        "previous_status": h.previous_status,
        "new_status": h.new_status,
        "actor_user_id": h.actor_user_id,
        "actor_name": h.actor.full_name if h.actor else None,
        "reason": h.reason,
        "changed_at": h.changed_at.isoformat() if h.changed_at else None,
    }


def doctor_assignment_dict(a: DoctorAssignment, *, detail: bool = False) -> dict:
    doc = a.doctor
    enc = a.encounter
    out = {
        "id": a.id,
        "hospital_id": a.hospital_id,
        "doctor_id": a.doctor_id,
        "doctor_user_id": doc.user_id if doc else None,
        "doctor_name": doc.user.full_name if doc and doc.user else f"Doctor #{a.doctor_id}",
        "doctor_specialty": doc.specialty if doc else None,
        "doctor_designation": getattr(doc, "designation", None) if doc else None,
        "patient_encounter_id": a.patient_encounter_id,
        "encounter_reference": enc.encounter_reference if enc else None,
        "patient_display_name": (
            enc.patient.display_name
            if enc and enc.patient
            else (enc.temporary_display_name if enc else None)
        ),
        "encounter_location": (
            " / ".join(
                p
                for p in (
                    enc.current_department.department_name if enc and enc.current_department else None,
                    enc.current_ward.ward_name if enc and enc.current_ward else None,
                    enc.current_bed.unit_code if enc and enc.current_bed else None,
                )
                if p
            )
            if enc
            else None
        ),
        "emergency_case_id": a.emergency_case_id,
        "consultation_request_id": a.consultation_request_id,
        "department_id": a.department_id,
        "department_name": a.department.department_name if a.department else None,
        "assignment_type": a.assignment_type,
        "assignment_status": a.assignment_status,
        "is_exclusive_commitment": a.is_exclusive_commitment,
        "assignment_reason": a.assignment_reason,
        "requested_by_user_id": a.requested_by_user_id,
        "assigned_by_user_id": a.assigned_by_user_id,
        "assigned_by_name": a.assigned_by.full_name if a.assigned_by else None,
        "assigned_at": a.assigned_at.isoformat() if a.assigned_at else None,
        "acknowledged_at": a.acknowledged_at.isoformat() if a.acknowledged_at else None,
        "started_at": a.started_at.isoformat() if a.started_at else None,
        "completed_at": a.completed_at.isoformat() if a.completed_at else None,
        "declined_at": a.declined_at.isoformat() if a.declined_at else None,
        "decline_reason": a.decline_reason,
        "cancellation_reason": a.cancellation_reason,
        "created_at": a.created_at.isoformat() if a.created_at else None,
        "updated_at": a.updated_at.isoformat() if a.updated_at else None,
    }
    if detail:
        out["history"] = [
            doctor_assignment_history_dict(h) for h in sorted(a.history or [], key=lambda x: x.id, reverse=True)
        ]
    return out


def clinical_assessment_dict(ca: ClinicalAssessment) -> dict:
    doc = ca.doctor
    return {
        "id": ca.id,
        "hospital_id": ca.hospital_id,
        "patient_encounter_id": ca.patient_encounter_id,
        "doctor_assignment_id": ca.doctor_assignment_id,
        "assessed_by_doctor_id": ca.assessed_by_doctor_id,
        "assessed_by_user_id": ca.assessed_by_user_id,
        "assessed_by_name": (
            doc.user.full_name
            if doc and doc.user
            else (ca.assessed_by_user.full_name if ca.assessed_by_user else f"Doctor #{ca.assessed_by_doctor_id}")
        ),
        "assessed_by_specialty": doc.specialty if doc else None,
        "assessed_by_designation": getattr(doc, "designation", None) if doc else None,
        "parent_assessment_id": ca.parent_assessment_id,
        "assessment_type": ca.assessment_type,
        "assessment_status": ca.assessment_status,
        "version": ca.version,
        "presenting_complaint": ca.presenting_complaint,
        "reported_history": ca.reported_history,
        "caregiver_observations": ca.caregiver_observations,
        "historical_context_notes": ca.historical_context_notes,
        "examination_observations": ca.examination_observations,
        "documented_vitals": ca.documented_vitals,
        "clinician_findings": ca.clinician_findings,
        "clinician_recorded_priority": ca.clinician_recorded_priority,
        "assessment_notes": ca.assessment_notes,
        "consultation_requirements": ca.consultation_requirements,
        "next_coordination_actions": ca.next_coordination_actions,
        "amendment_reason": ca.amendment_reason,
        "signed_at": ca.signed_at.isoformat() if ca.signed_at else None,
        "created_at": ca.created_at.isoformat() if ca.created_at else None,
        "updated_at": ca.updated_at.isoformat() if ca.updated_at else None,
    }


def consultation_request_dict(cr: SpecialistConsultationRequest, *, include_clinical_detail: bool = True) -> dict:
    req_doc = cr.requesting_doctor
    ass_doc = cr.assigned_doctor
    enc = cr.encounter
    out = {
        "id": cr.id,
        "hospital_id": cr.hospital_id,
        "patient_encounter_id": cr.patient_encounter_id,
        "encounter_reference": enc.encounter_reference if enc else None,
        "patient_display_name": (
            enc.patient.display_name
            if enc and enc.patient
            else (enc.temporary_display_name if enc else None)
        ),
        "emergency_case_id": cr.emergency_case_id,
        "requesting_doctor_id": cr.requesting_doctor_id,
        "requesting_doctor_name": req_doc.user.full_name if req_doc and req_doc.user else f"Doctor #{cr.requesting_doctor_id}",
        "requesting_doctor_designation": getattr(req_doc, "designation", None) if req_doc else None,
        "source_assessment_id": cr.source_assessment_id,
        "requested_specialty": cr.requested_specialty,
        "requested_department_id": cr.requested_department_id,
        "requested_department_name": cr.requested_department.department_name if cr.requested_department else None,
        "requested_designation": cr.requested_designation,
        "clinician_recorded_urgency": cr.clinician_recorded_urgency,
        "transfer_of_primary_care": cr.transfer_of_primary_care,
        "request_status": cr.request_status,
        "assigned_doctor_id": cr.assigned_doctor_id,
        "assigned_doctor_name": ass_doc.user.full_name if ass_doc and ass_doc.user else None,
        "requested_at": cr.requested_at.isoformat() if cr.requested_at else None,
        "acknowledged_at": cr.acknowledged_at.isoformat() if cr.acknowledged_at else None,
        "started_at": cr.started_at.isoformat() if cr.started_at else None,
        "completed_at": cr.completed_at.isoformat() if cr.completed_at else None,
        "cancellation_reason": cr.cancellation_reason,
        "created_at": cr.created_at.isoformat() if cr.created_at else None,
        "updated_at": cr.updated_at.isoformat() if cr.updated_at else None,
    }
    if include_clinical_detail:
        out["clinical_reason"] = cr.clinical_reason
        out["handover_notes"] = cr.handover_notes
        out["clarification_notes"] = cr.clarification_notes
        out["specialist_findings"] = cr.specialist_findings
        out["completion_notes"] = cr.completion_notes
    return out


def clinical_transfer_auth_dict(auth: ClinicalTransferAuthorization) -> dict:
    doc = auth.doctor
    enc = auth.encounter
    return {
        "id": auth.id,
        "hospital_id": auth.hospital_id,
        "patient_encounter_id": auth.patient_encounter_id,
        "encounter_reference": enc.encounter_reference if enc else None,
        "authorized_by_doctor_id": auth.authorized_by_doctor_id,
        "authorized_by_user_id": auth.authorized_by_user_id,
        "authorized_by_doctor_name": doc.user.full_name if doc and doc.user else f"Doctor #{auth.authorized_by_doctor_id}",
        "authorized_by_designation": getattr(doc, "designation", None) if doc else None,
        "source_assessment_id": auth.source_assessment_id,
        "target_department_id": auth.target_department_id,
        "target_department_name": auth.target_department.department_name if auth.target_department else None,
        "target_ward_id": auth.target_ward_id,
        "target_ward_name": auth.target_ward.ward_name if auth.target_ward else None,
        "target_resource_type": auth.target_resource_type,
        "clinical_reason": auth.clinical_reason,
        "authorization_status": auth.authorization_status,
        "authorized_at": auth.authorized_at.isoformat() if auth.authorized_at else None,
        "expires_at": auth.expires_at.isoformat() if auth.expires_at else None,
        "consumed_at": auth.consumed_at.isoformat() if auth.consumed_at else None,
        "consumed_movement_id": auth.consumed_movement_id,
        "revoked_at": auth.revoked_at.isoformat() if auth.revoked_at else None,
        "revocation_reason": auth.revocation_reason,
    }


def encounter_dict(e: PatientEncounter, detail: bool = False) -> dict:
    p = e.patient
    display_name = p.display_name if p else (e.temporary_display_name or f"Unidentified Patient ({e.encounter_reference})")
    out = {
        "id": e.id,
        "hospital_id": e.hospital_id,
        "patient_id": e.patient_id,
        "emergency_case_id": e.emergency_case_id,
        "encounter_reference": e.encounter_reference,
        "encounter_type": e.encounter_type,
        "encounter_status": e.encounter_status,
        "identity_status": e.identity_status,
        "patient_display_name": display_name,
        "contact_phone": p.contact_phone if p else e.temporary_phone,
        "current_department_id": e.current_department_id,
        "current_department_name": e.current_department.department_name if e.current_department else None,
        "current_ward_id": e.current_ward_id,
        "current_ward_name": e.current_ward.ward_name if e.current_ward else None,
        "current_room_id": e.current_room_id,
        "current_room_number": e.current_room.room_number if e.current_room else None,
        "current_bed_id": e.current_bed_id,
        "current_bed_code": e.current_bed.unit_code if e.current_bed else None,
        "arrival_at": e.arrival_at.isoformat() if e.arrival_at else None,
        "registered_at": e.registered_at.isoformat() if e.registered_at else None,
        "registered_by_user_id": e.registered_by_user_id,
        "reception_token": getattr(e, "reception_token", None),
        "fee_status": getattr(e, "fee_status", "NOT_RECORDED") or "NOT_RECORDED",
        "admission_disposition": getattr(e, "admission_disposition", None),
        "disposition_reason": getattr(e, "disposition_reason", None),
        "disposition_decided_by_user_id": getattr(e, "disposition_decided_by_user_id", None),
        "disposition_decided_at": e.disposition_decided_at.isoformat() if getattr(e, "disposition_decided_at", None) else None,
        "operational_notes": e.operational_notes,
        "discharge_at": e.discharge_at.isoformat() if e.discharge_at else None,
        "closed_at": e.closed_at.isoformat() if e.closed_at else None,
        "created_at": e.created_at.isoformat() if e.created_at else None,
        "updated_at": e.updated_at.isoformat() if e.updated_at else None,
        "active_allocation": None,
    }
    active_alloc = next(
        (a for a in (e.allocations or []) if a.allocation_status in ("HELD", "RESERVED", "OCCUPIED")),
        None,
    )
    out["active_allocation"] = allocation_dict(active_alloc) if active_alloc else None
    if detail:
        out["allocations"] = [allocation_dict(a) for a in sorted(e.allocations or [], key=lambda x: x.id, reverse=True)]
        out["movements"] = [movement_dict(m) for m in sorted(e.movements or [], key=lambda x: x.id, reverse=True)]
    return out
