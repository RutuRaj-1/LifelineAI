"""Patient/Representative-Authorized Emergency Information Sharing Service (Prompt 08).

Enforces explicit, recipient-scoped, revocable, category-limited pre-arrival information sharing
between an EmergencyCase and candidate or accepting Hospitals.
Zero automatic vault leakage without an active sharing grant.
"""
from datetime import datetime, timedelta, timezone
import hashlib
import json
from fastapi import HTTPException, status
from ..db import FirestoreSession as Session

from ..models import (
    ActivityLog,
    EmergencyCase,
    EmergencyIncidentReport,
    EmergencyInformationSharingGrant,
    Hospital,
    MedicalReport,
    Patient,
    PatientClinicalFact,
    PrescriptionRecord,
    User,
)
from . import access_service

ALLOWED_SHARING_CATEGORIES = {
    "PATIENT_IDENTITY_CONTACT",
    "EMERGENCY_INCIDENT",
    "ALLERGIES",
    "CONDITIONS",
    "MEDICATIONS",
    "SELECTED_REPORTS",
    "EMERGENCY_AUDIO",
}


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _as_utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)


def expire_stale_sharing_grants(db: Session, case_id: int | None = None) -> int:
    now = utc_now()
    q = db.query(EmergencyInformationSharingGrant).filter(
        EmergencyInformationSharingGrant.grant_status == "ACTIVE",
        EmergencyInformationSharingGrant.expires_at.isnot(None),
        EmergencyInformationSharingGrant.expires_at <= now,
    )
    if case_id is not None:
        q = q.filter(EmergencyInformationSharingGrant.emergency_case_id == case_id)
    expired = q.all()
    if not expired:
        return 0
    for g in expired:
        g.grant_status = "EXPIRED"
        g.updated_at = now
    db.commit()
    return len(expired)


def serialize_sharing_grant(g: EmergencyInformationSharingGrant) -> dict:
    return {
        "id": g.id,
        "emergency_case_id": g.emergency_case_id,
        "patient_id": g.patient_id,
        "recipient_hospital_id": g.recipient_hospital_id,
        "recipient_hospital_name": g.recipient_hospital.name if g.recipient_hospital else None,
        "granted_by_user_id": g.granted_by_user_id,
        "granted_by_name": g.granted_by.full_name if g.granted_by else None,
        "approved_categories": list(g.approved_categories or []),
        "approved_report_ids": list(g.approved_report_ids or []),
        "purpose": g.purpose,
        "grant_status": g.grant_status,
        "granted_at": g.granted_at.isoformat() if g.granted_at else None,
        "expires_at": g.expires_at.isoformat() if g.expires_at else None,
        "revoked_at": g.revoked_at.isoformat() if g.revoked_at else None,
        "revoked_by_user_id": g.revoked_by_user_id,
        "revocation_reason": g.revocation_reason,
    }


def require_share_authority(db: Session, user: User, case: EmergencyCase) -> None:
    """Only self-owner, representative manager, or caregiver explicitly holding EMERGENCY_INFORMATION_SHARE."""
    if user.role == "admin":
        return
    if user.role not in ("patient", "family"):
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            "Only the patient or an explicitly authorized caregiver with EMERGENCY_INFORMATION_SHARE may grant emergency sharing.",
        )
    access_service.require_patient_scope(
        db,
        user,
        case.patient_id,
        "EMERGENCY_INFORMATION_SHARE",
        detail="Access denied: EMERGENCY_INFORMATION_SHARE permission required for pre-arrival information sharing.",
    )


def create_or_update_sharing_grant(
    db: Session,
    case: EmergencyCase,
    hospital_id: int,
    acting_user: User,
    approved_categories: list[str],
    approved_report_ids: list[int],
    purpose: str | None = None,
    expires_in_minutes: int | None = 360,
    commit: bool = True,
) -> EmergencyInformationSharingGrant:
    require_share_authority(db, acting_user, case)

    hosp = db.get(Hospital, hospital_id)
    if not hosp or hosp.status != "VERIFIED" or getattr(hosp, "operational_status", "ACTIVE") != "ACTIVE":
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            "Information sharing is restricted to VERIFIED and ACTIVE hospitals.",
        )

    clean_cats = [c.strip().upper() for c in (approved_categories or []) if c and c.strip().upper() in ALLOWED_SHARING_CATEGORIES]
    if not clean_cats:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "At least one valid information sharing category is required.")

    # Verify any explicit report IDs belong strictly to the emergency patient
    clean_report_ids: list[int] = []
    if approved_report_ids:
        owned_reports = (
            db.query(MedicalReport.id)
            .filter(MedicalReport.patient_id == case.patient_id, MedicalReport.id.in_(approved_report_ids))
            .all()
        )
        clean_report_ids = [rid for (rid,) in owned_reports]
        if len(clean_report_ids) != len(set(approved_report_ids)):
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Approved report IDs must belong to this patient profile.")
        if "SELECTED_REPORTS" not in clean_cats:
            clean_cats.append("SELECTED_REPORTS")

    expire_stale_sharing_grants(db, case.id)
    now = utc_now()
    expires_at = now + timedelta(minutes=expires_in_minutes) if expires_in_minutes else None

    # Supersede or update existing active grant for same (case, hospital) cleanly
    existing = (
        db.query(EmergencyInformationSharingGrant)
        .filter(
            EmergencyInformationSharingGrant.emergency_case_id == case.id,
            EmergencyInformationSharingGrant.recipient_hospital_id == hosp.id,
            EmergencyInformationSharingGrant.grant_status == "ACTIVE",
        )
        .first()
    )
    if existing:
        existing.approved_categories = clean_cats
        existing.approved_report_ids = clean_report_ids
        existing.purpose = purpose or existing.purpose
        existing.expires_at = expires_at
        existing.granted_by_user_id = acting_user.id
        existing.updated_at = now
        grant = existing
    else:
        grant = EmergencyInformationSharingGrant(
            emergency_case_id=case.id,
            patient_id=case.patient_id,
            recipient_hospital_id=hosp.id,
            granted_by_user_id=acting_user.id,
            approved_categories=clean_cats,
            approved_report_ids=clean_report_ids,
            purpose=purpose or "Emergency pre-arrival coordination",
            grant_status="ACTIVE",
            granted_at=now,
            expires_at=expires_at,
            created_at=now,
            updated_at=now,
        )
        db.add(grant)
        db.flush()

    access_service.log_access_audit(
        db,
        acting_user.id,
        "EMERGENCY_INFORMATION_SHARED",
        patient_id=case.patient_id,
        household_id=case.household_id,
        permission_scope="EMERGENCY_INFORMATION_SHARE",
        outcome="ALLOWED",
        entity_type="emergency_information_sharing_grant",
        entity_id=grant.id,
        detail=f"Hospital #{hosp.id} ({hosp.name}) granted categories={clean_cats}",
    )
    db.add(
        ActivityLog(
            case_id=case.id,
            event="EMERGENCY_SHARING_AUTHORIZED",
            detail=f"Authorized pre-arrival packet sharing with {hosp.name} ({', '.join(clean_cats)}).",
            actor=acting_user.full_name or acting_user.email,
            created_at=now,
        )
    )
    if commit:
        db.commit()
        db.refresh(grant)
    return grant


def revoke_sharing_grant(
    db: Session,
    grant_id: int,
    acting_user: User,
    reason: str | None = None,
) -> EmergencyInformationSharingGrant:
    grant = db.get(EmergencyInformationSharingGrant, grant_id)
    if not grant:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Information sharing grant not found.")
    case = db.get(EmergencyCase, grant.emergency_case_id)
    if not case:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Emergency case not found.")

    require_share_authority(db, acting_user, case)

    if grant.grant_status == "REVOKED":
        return grant

    now = utc_now()
    grant.grant_status = "REVOKED"
    grant.revoked_at = now
    grant.revoked_by_user_id = acting_user.id
    grant.revocation_reason = reason or "Revoked by patient or authorized caregiver"
    grant.updated_at = now

    access_service.log_access_audit(
        db,
        acting_user.id,
        "EMERGENCY_INFORMATION_SHARE_REVOKED",
        patient_id=case.patient_id,
        household_id=case.household_id,
        permission_scope="EMERGENCY_INFORMATION_SHARE",
        outcome="ALLOWED",
        entity_type="emergency_information_sharing_grant",
        entity_id=grant.id,
        detail=grant.revocation_reason,
    )
    db.add(
        ActivityLog(
            case_id=case.id,
            event="EMERGENCY_SHARING_REVOKED",
            detail=f"Revoked pre-arrival information sharing grant #{grant.id} for Hospital #{grant.recipient_hospital_id}.",
            actor=acting_user.full_name or acting_user.email,
            created_at=now,
        )
    )
    db.commit()
    db.refresh(grant)
    from .ai_orchestrator_service import cancel_or_invalidate_for_revocation

    cancel_or_invalidate_for_revocation(
        db,
        case_id=case.id,
        recipient_hospital_id=grant.recipient_hospital_id,
        reason=grant.revocation_reason or "Pre-arrival sharing grant revoked",
    )
    db.commit()
    return grant


def get_active_hospital_grant(
    db: Session,
    case_id: int,
    hospital_id: int,
) -> EmergencyInformationSharingGrant | None:
    now = utc_now()
    grants = (
        db.query(EmergencyInformationSharingGrant)
        .filter(
            EmergencyInformationSharingGrant.emergency_case_id == case_id,
            EmergencyInformationSharingGrant.recipient_hospital_id == hospital_id,
            EmergencyInformationSharingGrant.grant_status == "ACTIVE",
        )
        .order_by(EmergencyInformationSharingGrant.granted_at.desc())
        .all()
    )
    for g in grants:
        exp = _as_utc(g.expires_at)
        if exp and exp <= now:
            g.grant_status = "EXPIRED"
            g.updated_at = now
            db.flush()
            continue
        return g
    return None


def build_hospital_shared_packet(
    db: Session,
    case: EmergencyCase,
    hospital_id: int,
    *,
    proposed_grant: EmergencyInformationSharingGrant | None = None,
    patient_originated: bool = False,
) -> dict | None:
    """Constructs the hospital-scoped packet strictly matching the active sharing grant."""
    grant = proposed_grant or get_active_hospital_grant(db, case.id, hospital_id)
    if not grant:
        return None

    patient = case.patient or db.get(Patient, case.patient_id)
    if not patient:
        return None

    cats = set(grant.approved_categories or [])
    packet: dict = {
        "grant_id": grant.id,
        "recipient_hospital_id": hospital_id,
        "granted_at": grant.granted_at.isoformat() if grant.granted_at else None,
        "expires_at": grant.expires_at.isoformat() if grant.expires_at else None,
        "approved_categories": sorted(cats),
    }

    if "PATIENT_IDENTITY_CONTACT" in cats:
        packet["patient_identity_contact"] = {
            "full_name": patient.display_name,
            "dob": patient.dob,
            "gender": patient.gender,
            "blood_group": patient.blood_group,
            "contact_phone": patient.contact_phone,
            "emergency_contacts": patient.emergency_contacts or [],
        }

    if "EMERGENCY_INCIDENT" in cats:
        reports = (
            db.query(EmergencyIncidentReport)
            .filter(EmergencyIncidentReport.emergency_case_id == case.id)
            .order_by(EmergencyIncidentReport.created_at.desc())
            .limit(10)
            .all()
        )
        share_loc_ok = (
            getattr(case, "journey_location_sharing_authorized", None) is not False
            and (getattr(case, "journey_hospital_id", None) in (None, hospital_id) or case.hospital_id == hospital_id)
        )
        packet["emergency_incident"] = {
            "emergency_type": case.emergency_type,
            "symptoms": case.symptoms,
            "current_lat": case.current_lat if share_loc_ok else None,
            "current_lng": case.current_lng if share_loc_ok else None,
            "location_source": case.location_source if share_loc_ok else "UNAVAILABLE_OR_NOT_SHARED",
            "incident_reports": [
                {
                    "id": r.id,
                    "report_type": r.report_type,
                    "reporter_type": r.reporter_type,
                    "reported_text": r.reported_text,
                    "transcribed_text": r.transcribed_text,
                    "transcription_status": r.transcription_status,
                    "transcription_provenance": r.transcription_provenance,
                    "created_at": r.created_at.isoformat() if r.created_at else None,
                }
                for r in reports if not patient_originated or r.reporter_role in {"patient", "family"}
            ],
        }

    if "ALLERGIES" in cats:
        allergy_facts = (
            db.query(PatientClinicalFact)
            .filter(
                PatientClinicalFact.patient_id == patient.id,
                PatientClinicalFact.fact_type == "ALLERGY",
                PatientClinicalFact.clinical_status.in_(["ACTIVE", "SUSPECTED", "REPORTED"]),
            )
            .all()
        )
        packet["allergies"] = {
            "patient_reported": patient.known_allergies,
            "structured_facts": [
                {
                    "id": f.id,
                    "value": f.fact_value,
                    "clinical_status": f.clinical_status,
                    "provenance": [p.source_type for p in (f.provenance_records or [])],
                }
                for f in allergy_facts
            ],
        }

    if "CONDITIONS" in cats:
        cond_facts = (
            db.query(PatientClinicalFact)
            .filter(
                PatientClinicalFact.patient_id == patient.id,
                PatientClinicalFact.fact_type == "CONDITION",
                PatientClinicalFact.clinical_status.in_(["ACTIVE", "HISTORICAL", "RESOLVED"]),
            )
            .all()
        )
        packet["conditions"] = {
            "patient_reported": patient.known_conditions,
            "structured_facts": [
                {
                    "id": f.id,
                    "value": f.fact_value,
                    "clinical_status": f.clinical_status,
                    "effective_from": getattr(f, "effective_from", None),
                    "provenance": [p.source_type for p in (f.provenance_records or [])],
                }
                for f in cond_facts
            ],
        }

    if "MEDICATIONS" in cats:
        all_rxs = (
            db.query(PrescriptionRecord)
            .filter(
                PrescriptionRecord.patient_id == patient.id,
                PrescriptionRecord.status.in_(["ACTIVE", "STOPPED"]),
            )
            .all()
        )
        active_rxs = [rx for rx in all_rxs if rx.status == "ACTIVE"]
        stopped_rxs = [rx for rx in all_rxs if rx.status == "STOPPED"]
        packet["medications"] = {
            "patient_reported_summary": patient.current_medications,
            "active_prescriptions": [
                {
                    "id": rx.id,
                    "medication_name": rx.medication_name,
                    "dosage": rx.dosage,
                    "frequency": rx.frequency,
                    "status": "ACTIVE",
                    "provenance_source": getattr(rx, "source_type", "PATIENT_REPORTED"),
                    "verification_status": rx.verification_status,
                }
                for rx in active_rxs
            ],
            "stopped_or_historical_prescriptions": [
                {
                    "id": rx.id,
                    "medication_name": rx.medication_name,
                    "dosage": rx.dosage,
                    "frequency": rx.frequency,
                    "status": "STOPPED",
                    "provenance_source": getattr(rx, "source_type", "PATIENT_REPORTED"),
                }
                for rx in stopped_rxs
            ],
        }

    if "SELECTED_REPORTS" in cats and grant.approved_report_ids:
        reps = (
            db.query(MedicalReport)
            .filter(
                MedicalReport.patient_id == patient.id,
                MedicalReport.id.in_(grant.approved_report_ids),
            )
            .all()
        )
        packet["selected_reports"] = [
            {
                "id": mr.id,
                "title": mr.title,
                "report_type": mr.report_type,
                "report_date": mr.report_date,
                "ocr_status": mr.ocr_status,
            }
            for mr in reps
        ]

    if "EMERGENCY_AUDIO" in cats:
        audio_reps = (
            db.query(EmergencyIncidentReport)
            .filter(
                EmergencyIncidentReport.emergency_case_id == case.id,
                EmergencyIncidentReport.audio_storage_url.isnot(None),
            )
            .order_by(EmergencyIncidentReport.created_at.desc())
            .all()
        )
        packet["emergency_audio"] = [
            {
                "incident_report_id": ar.id,
                "audio_mime_type": ar.audio_mime_type,
                "audio_duration_seconds": ar.audio_duration_seconds,
                "transcription_status": ar.transcription_status,
                "transcription_provenance": ar.transcription_provenance,
                "transcribed_text": ar.transcribed_text,
                "audio_download_path": f"/api/emergency/{case.id}/incidents/{ar.id}/audio",
            }
            for ar in audio_reps if not patient_originated or ar.reporter_role in {"patient", "family"}
        ]

    return packet


def preview_patient_packet(db, case, actor, hospital_id, categories, report_ids):
    if actor.role not in {"patient", "family"}:
        raise HTTPException(403, "Patient or family authorization required")
    require_share_authority(db, actor, case)
    scopes = access_service.get_granted_scopes(db, actor.id, case.patient_id)
    required = {
        "PATIENT_IDENTITY_CONTACT": "PROFILE_READ", "EMERGENCY_INCIDENT": "EMERGENCY_STATUS_READ",
        "EMERGENCY_AUDIO": "EMERGENCY_STATUS_READ", "ALLERGIES": "CLINICAL_FACT_READ",
        "CONDITIONS": "CLINICAL_FACT_READ", "MEDICATIONS": "PRESCRIPTION_READ",
        "SELECTED_REPORTS": "MEDICAL_REPORT_READ",
    }
    selected = {value.strip().upper() for value in categories}
    if report_ids:
        selected.add("SELECTED_REPORTS")
    if not selected or not selected <= required.keys():
        raise HTTPException(422, "Choose valid information sharing categories")
    if any(required[category] not in scopes for category in selected):
        raise HTTPException(403, "Source permissions are required to preview this packet")
    hospital = db.get(Hospital, hospital_id)
    if not hospital or hospital.status != "VERIFIED" or hospital.operational_status != "ACTIVE":
        raise HTTPException(400, "Select a verified active hospital")
    for report_id in set(report_ids):
        report = db.get(MedicalReport, report_id)
        if not report or report.patient_id != case.patient_id:
            raise HTTPException(403, "Selected reports must belong to the patient")
    draft = EmergencyInformationSharingGrant(
        approved_categories=sorted(selected),
        approved_report_ids=sorted(set(report_ids)),
    )
    packet = build_hospital_shared_packet(db, case, hospital_id, proposed_grant=draft, patient_originated=True)
    if not packet:
        raise HTTPException(404, "Patient profile not found")
    for key in ("grant_id", "granted_at", "expires_at"):
        packet.pop(key, None)
    packet["excluded_categories"] = sorted(ALLOWED_SHARING_CATEGORIES - selected)
    encoded = json.dumps(packet, sort_keys=True, separators=(",", ":"))
    if len(encoded.encode()) > 250_000:
        raise HTTPException(422, "The packet exceeds the retained preview size limit")
    return {"hospital_name": hospital.name, "packet": packet, "revision": hashlib.sha256(encoded.encode()).hexdigest()}
