from datetime import date, datetime, timezone

from sqlalchemy.orm import Session

from ..models import (
    ClinicalHandover,
    ClinicalProvenance,
    Doctor,
    DoctorCredential,
    EmergencyCase,
    EmergencyIncidentReport,
    HandoverAcknowledgement,
    Hospital,
    HospitalCapability,
    HospitalDepartment,
    HospitalOnboardingApplication,
    HospitalResource,
    HospitalStaffInvitation,
    HospitalStaffMembership,
    HospitalVerificationEvent,
    InstitutionalVerificationDocument,
    MedicalReport,
    Patient,
    PatientClinicalFact,
    ReferralRequest,
    ReferralResponse,
    ResourceReservation,
    ResourceStatusHistory,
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


def report_dict(r: MedicalReport, with_text: bool = False) -> dict:
    d = {
        "id": r.id,
        "patient_id": r.patient_id,
        "title": r.title,
        "report_type": r.report_type,
        "report_date": r.report_date,
        "ocr_status": r.ocr_status,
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
        "staffed_capacity": r.staffed_capacity,
        "occupied_count": occupied,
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
        "previous_status": h.previous_status,
        "new_status": h.new_status,
        "previous_available_count": h.previous_available_count,
        "new_available_count": h.new_available_count,
        "verification_source": h.verification_source,
        "verified_by_user_id": h.verified_by_user_id,
        "verified_at": h.verified_at.isoformat() if h.verified_at else None,
        "remarks": h.remarks,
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
        if detail:
            out["ai_summary"] = c.ai_summary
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
        "hospital_phone": hosp.phone if hosp else None,
        "request_reference": r.request_reference,
        "request_round": r.request_round,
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

    # Data minimization: provide only necessary clinical context for receiving hospital or coordinator
    if patient:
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
        "transcription_status": getattr(r, "transcription_status", "NONE"),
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
        "approved_hospital_id": app.hospital_id,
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
