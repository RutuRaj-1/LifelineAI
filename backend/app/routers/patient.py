from datetime import datetime, timezone
import hashlib
from typing import Literal
from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse, RedirectResponse
from pydantic import BaseModel, Field
from ..db import FirestoreSession as Session

from ai.ocr import extract_text

from ..config import get_settings
from ..db import IntegrityError, get_db
from ..models import (
    Appointment,
    AiIntelligenceTask,
    CareNote,
    ClinicalProvenance,
    DischargeSummary,
    EmergencyCase,
    EmergencyInformationSharingGrant,
    EmergencySharingDelivery,
    EmergencyOutcome,
    FollowUpPlan,
    MedicalReport,
    MedicalTimelineEvent,
    MedicalTimelineReview,
    MedicationReconciliation,
    MedicationReminderOccurrence,
    Patient,
    PatientClinicalFact,
    PatientEncounter,
    PrescriptionRecord,
    User,
)
from ..schemas import PatientClinicalFactUpdate, PatientSelfFactCreate, PatientUpdate
from ..security import can_access_patient, current_user, require_roles
from ..services import access_service, document_ingestion_service, document_intelligence, prescription_service, storage, upload_security
from ..services.serialize import fact_dict, patient_dict, report_dict
from ..services import document_tasks, longitudinal_summary, runner

router = APIRouter(tags=["Patient & Reports"])
ALLOWED = {".pdf", ".png", ".jpg", ".jpeg", ".tif", ".tiff", ".txt"}
MAX_BYTES = 10 * 1024 * 1024


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _own(db: Session, user: User) -> Patient:
    p = db.query(Patient).filter(Patient.user_id == user.id).first()
    if not p:
        raise HTTPException(404, "Patient profile not found")
    return p


def _resolve_target_patient(
    db: Session,
    user: User,
    patient_id: int | None,
    scope: str,
) -> Patient:
    if patient_id is None:
        if user.role == "patient":
            p = _own(db, user)
            access_service.require_patient_scope(db, user, p.id, scope)
            return p
        raise HTTPException(400, "patient_id query parameter is required")
    p = db.get(Patient, patient_id)
    if not p:
        raise HTTPException(404, "Patient not found")
    access_service.require_patient_scope(db, user, p.id, scope)
    return p


# --- Patient Profile Endpoints ---

@router.get("/patient/me")
def my_profile(user: User = Depends(require_roles("patient")), db: Session = Depends(get_db)):
    return patient_dict(_own(db, user))


# --- Prompt 04: Health Vault Overview ---

@router.get("/patient/health-vault")
def get_health_vault(
    patient_id: int | None = Query(None, description="Target patient profile ID for authorized caregivers"),
    user: User = Depends(require_roles("patient", "family")),
    db: Session = Depends(get_db),
):
    """Aggregate overview of an accessible health vault, filtered by active permission scopes."""
    p = _resolve_target_patient(db, user, patient_id, "PROFILE_READ")
    can_reports = access_service.has_patient_scope(db, user, p.id, "MEDICAL_REPORT_READ")
    can_facts = access_service.has_patient_scope(db, user, p.id, "CLINICAL_FACT_READ")

    reports = (
        db.query(MedicalReport)
        .filter(MedicalReport.patient_id == p.id, MedicalReport.processing_status != "SUPERSEDED")
        .order_by(MedicalReport.report_date.desc(), MedicalReport.uploaded_at.desc())
        .all()
        if can_reports
        else []
    )
    facts = (
        db.query(PatientClinicalFact)
        .filter(PatientClinicalFact.patient_id == p.id)
        .order_by(PatientClinicalFact.created_at.desc())
        .all()
        if can_facts
        else []
    )

    conditions = [f for f in facts if f.fact_type == "CONDITION" and f.clinical_status == "ACTIVE"]
    allergies = [f for f in facts if f.fact_type == "ALLERGY" and f.clinical_status == "ACTIVE"]
    medications = [f for f in facts if f.fact_type == "MEDICATION" and f.clinical_status == "ACTIVE"]
    surgeries = [f for f in facts if f.fact_type == "SURGERY"]

    latest_report_date = reports[0].report_date if reports else None

    # Verification summary from provenance
    verification_summary = {"VERIFIED": 0, "REVIEWED": 0, "UNVERIFIED": 0}
    for f in facts:
        for pr in f.provenance_records or []:
            st = pr.verification_status or "UNVERIFIED"
            if st in verification_summary:
                verification_summary[st] += 1
            else:
                verification_summary[st] = 1

    health_summary = {
        "recorded_conditions": [f.fact_value for f in conditions],
        "recorded_allergies": [f.fact_value for f in allergies],
        "recorded_medications": [f.fact_value for f in medications],
        "recorded_surgeries": [f.fact_value for f in surgeries],
        "total_source_documents": len(reports),
        "disclaimer": (
            "Health summary is an organizational aid compiled strictly from uploaded records and self-declared facts. "
            "It is not a clinical diagnosis or medical evaluation. All medical decisions require physician evaluation."
        ),
    }

    return {
        "patient": patient_dict(p),
        "total_reports": len(reports),
        "total_facts": len(facts),
        "conditions_count": len(conditions),
        "allergies_count": len(allergies),
        "medications_count": len(medications),
        "surgeries_count": len(surgeries),
        "latest_report_date": latest_report_date,
        "latest_timeline_event": reports[0].title if reports else (facts[0].fact_value if facts else None),
        "verification_summary": verification_summary,
        "recent_reports": [report_dict(r) for r in reports[:5]],
        "recent_facts": [fact_dict(f) for f in facts[:8]],
        "health_summary": health_summary,
    }


# --- Prompt 04: Structured Clinical Facts & Provenance ---

@router.get("/patient/clinical-facts")
def list_clinical_facts(
    fact_type: str | None = Query(None, description="Filter by fact_type (e.g. CONDITION, ALLERGY, MEDICATION)"),
    clinical_status: str | None = Query(None, description="Filter by status (e.g. ACTIVE, INACTIVE)"),
    patient_id: int | None = Query(None, description="Target patient profile ID"),
    user: User = Depends(require_roles("patient", "family")),
    db: Session = Depends(get_db),
):
    """Retrieve structured clinical facts for an accessible patient profile with full provenance."""
    p = _resolve_target_patient(db, user, patient_id, "CLINICAL_FACT_READ")
    q = db.query(PatientClinicalFact).filter(PatientClinicalFact.patient_id == p.id)
    if fact_type:
        q = q.filter(PatientClinicalFact.fact_type == fact_type.upper())
    if clinical_status:
        q = q.filter(PatientClinicalFact.clinical_status == clinical_status.upper())
    facts = q.order_by(PatientClinicalFact.fact_type.asc(), PatientClinicalFact.created_at.desc()).all()
    return [fact_dict(f) for f in facts]


@router.get("/patient/clinical-facts/{fact_id}")
def get_clinical_fact(
    fact_id: int,
    patient_id: int | None = Query(None, description="Target patient profile ID"),
    user: User = Depends(require_roles("patient", "family")),
    db: Session = Depends(get_db),
):
    """Retrieve an individual clinical fact with all supporting provenance records."""
    if patient_id is None and user.role == "patient":
        p = _own(db, user)
        f = db.get(PatientClinicalFact, fact_id)
        if not f or f.patient_id != p.id:
            raise HTTPException(404, "Clinical fact not found")
        access_service.require_patient_scope(db, user, p.id, "CLINICAL_FACT_READ")
        return fact_dict(f)
    p = _resolve_target_patient(db, user, patient_id, "CLINICAL_FACT_READ")
    f = db.get(PatientClinicalFact, fact_id)
    if not f or f.patient_id != p.id:
        raise HTTPException(404, "Clinical fact not found")
    return fact_dict(f)


@router.post("/patient/clinical-facts", status_code=201)
def create_clinical_fact(
    body: PatientSelfFactCreate,
    patient_id: int | None = Query(None, description="Target patient profile ID"),
    user: User = Depends(require_roles("patient", "family")),
    db: Session = Depends(get_db),
):
    """Allow an authorized user or caregiver to enter a clinical fact with strict provenance attribution."""
    p = _resolve_target_patient(db, user, patient_id, "CLINICAL_FACT_MANAGE")
    is_caregiver = p.user_id != user.id
    fact = PatientClinicalFact(
        patient_id=p.id,
        fact_type=body.fact_type,
        fact_code=body.fact_code,
        fact_value=body.fact_value.strip(),
        normalized_value=body.normalized_value or body.fact_value.strip(),
        clinical_status=body.clinical_status,
        effective_from=body.effective_from,
        effective_to=body.effective_to,
    )
    db.add(fact)
    db.flush()

    provenance = ClinicalProvenance(
        clinical_fact_id=fact.id,
        source_type="FAMILY_REPORTED" if is_caregiver else "PATIENT_ENTERED",
        source_user_id=user.id,
        source_reference="Caregiver Report (Health Vault)" if is_caregiver else "Patient Self-Report (Health Vault)",
        source_excerpt=body.notes or (
            f"Caregiver-reported {body.fact_type.lower()}: {body.fact_value}"
            if is_caregiver
            else f"Self-reported {body.fact_type.lower()}: {body.fact_value}"
        ),
        verification_status="UNVERIFIED",
        verification_notes=(
            "Caregiver-entered fact; unverified and requires clinician review."
            if is_caregiver
            else "Self-reported by patient; requires clinician review."
        ),
    )
    db.add(provenance)
    db.commit()
    db.refresh(fact)
    return fact_dict(fact)


@router.patch("/patient/clinical-facts/{fact_id}")
def update_clinical_fact(
    fact_id: int,
    body: PatientClinicalFactUpdate,
    patient_id: int | None = Query(None, description="Target patient profile ID"),
    user: User = Depends(require_roles("patient", "family")),
    db: Session = Depends(get_db),
):
    """Update or correct a clinical fact, appending a verifiable provenance entry."""
    if patient_id is None and user.role == "patient":
        p = _own(db, user)
        fact = db.get(PatientClinicalFact, fact_id)
        if not fact or fact.patient_id != p.id:
            raise HTTPException(404, "Clinical fact not found")
        access_service.require_patient_scope(db, user, p.id, "CLINICAL_FACT_MANAGE")
    else:
        p = _resolve_target_patient(db, user, patient_id, "CLINICAL_FACT_MANAGE")
        fact = db.get(PatientClinicalFact, fact_id)
        if not fact or fact.patient_id != p.id:
            raise HTTPException(404, "Clinical fact not found")
    is_caregiver = p.user_id != user.id

    if body.fact_value is not None:
        fact.fact_value = body.fact_value.strip()
    if body.normalized_value is not None:
        fact.normalized_value = body.normalized_value.strip()
    if body.clinical_status is not None:
        fact.clinical_status = body.clinical_status
    if body.effective_from is not None:
        fact.effective_from = body.effective_from
    if body.effective_to is not None:
        fact.effective_to = body.effective_to

    prov = ClinicalProvenance(
        clinical_fact_id=fact.id,
        source_type="FAMILY_REPORTED" if is_caregiver else "PATIENT_ENTERED",
        source_user_id=user.id,
        source_reference="Caregiver Correction (Health Vault)" if is_caregiver else "Patient Self-Correction",
        source_excerpt=body.update_notes or f"Updated value to: {fact.fact_value} (status: {fact.clinical_status})",
        verification_status="UNVERIFIED",
        verification_notes=(
            "Updated by authorized caregiver; requires clinician review."
            if is_caregiver
            else "Updated by patient in health vault."
        ),
    )
    db.add(prov)
    db.commit()
    db.refresh(fact)
    return fact_dict(fact)


@router.delete("/patient/clinical-facts/{fact_id}")
def deactivate_clinical_fact(
    fact_id: int,
    patient_id: int | None = Query(None, description="Target patient profile ID"),
    user: User = Depends(require_roles("patient", "family")),
    db: Session = Depends(get_db),
):
    """Deactivate/archive a clinical fact while preserving provenance audit history."""
    if patient_id is None and user.role == "patient":
        p = _own(db, user)
        fact = db.get(PatientClinicalFact, fact_id)
        if not fact or fact.patient_id != p.id:
            raise HTTPException(404, "Clinical fact not found")
        access_service.require_patient_scope(db, user, p.id, "CLINICAL_FACT_MANAGE")
    else:
        p = _resolve_target_patient(db, user, patient_id, "CLINICAL_FACT_MANAGE")
        fact = db.get(PatientClinicalFact, fact_id)
        if not fact or fact.patient_id != p.id:
            raise HTTPException(404, "Clinical fact not found")
    is_caregiver = p.user_id != user.id

    fact.clinical_status = "INACTIVE"
    prov = ClinicalProvenance(
        clinical_fact_id=fact.id,
        source_type="FAMILY_REPORTED" if is_caregiver else "PATIENT_ENTERED",
        source_user_id=user.id,
        source_reference="Caregiver Deactivation" if is_caregiver else "Patient Self-Deactivation",
        source_excerpt="Marked inactive/archived by caregiver" if is_caregiver else "Marked inactive/archived by patient",
        verification_status="UNVERIFIED",
        verification_notes="Deactivated by caregiver." if is_caregiver else "Deactivated by patient.",
    )
    db.add(prov)
    if fact.fact_type == "MEDICATION":
        prescription_service.flag_obsolete_prescriptions_and_reminders(
            db,
            p.id,
            clinical_fact_id=fact.id,
            reason="Linked medication clinical fact was deactivated",
        )
    db.commit()
    return {"status": "deactivated", "id": fact_id}


# --- Prompt 04: Longitudinal Health Timeline ---

@router.get("/patient/health-timeline")
def get_health_timeline(
    limit: int = Query(25, ge=1, le=100),
    offset: int = Query(0, ge=0),
    category: str | None = Query(None, description="Optional category filter (e.g. CLINICAL, PRESCRIPTION, PERSONAL_CARE, EMERGENCY)"),
    sort: str = Query("newest", pattern="^(newest|oldest)$"),
    patient_id: int | None = Query(None, description="Target patient profile ID"),
    user: User = Depends(require_roles("patient", "family")),
    db: Session = Depends(get_db),
):
    """Chronological longitudinal health timeline strictly filtered by caller's active scopes and attribution boundaries."""
    p = _resolve_target_patient(db, user, patient_id, "HEALTH_TIMELINE_READ")
    scopes = access_service.get_granted_scopes(db, user.id, p.id)
    events = []

    # 1. Medical Report Uploads (MEDICAL_REPORT_READ)
    reports = db.query(MedicalReport).filter(MedicalReport.patient_id == p.id).all() if "MEDICAL_REPORT_READ" in scopes else []
    for r in reports if (category or "").upper() in {"DOCUMENTS", "REPORTS"} else []:
        report_dt_str = r.uploaded_at.date().isoformat() if r.uploaded_at else None
        events.append({
            "id": f"report-{r.id}",
            "event_type": "REPORT_UPLOADED",
            "title": r.title,
            "description": f"Uploaded {r.report_type} ({r.original_filename or 'document'}). OCR status: {r.ocr_status}.",
            "event_date": report_dt_str,
            "recorded_at": r.uploaded_at.isoformat() if r.uploaded_at else report_dt_str,
            "source_reference": f"Medical Report #{r.id}",
            "provenance_source": "DOCUMENT_UPLOAD",
            "verification_status": "UNVERIFIED",
            "has_supporting_document": True,
            "report_id": r.id,
            "metadata": {"category": "DOCUMENTS", "report_type": r.report_type, "ocr_status": r.ocr_status},
        })

    reports_by_id = {r.id: r for r in reports}
    for event, supporting_events in document_intelligence.reconcile_events(
        document_intelligence.current_events(db, p.id, reports)
    ):
        report = reports_by_id[event.report_id]
        events.append({
            "id": f"document-event-{event.id}",
            "event_type": "DOCUMENT_CLINICAL_EVENT",
            "title": event.corrected_title or event.title,
            "description": event.source_excerpt,
            "event_date": event.event_start_date,
            "event_end_date": event.event_end_date,
            "date_precision": event.date_precision,
            "approximate_date": event.approximate_date,
            "original_date_text": event.original_date_text,
            "recorded_at": event.created_at.isoformat(),
            "source_reference": report.title,
            "source_page": event.source_page,
            "provenance_source": "DOCUMENT_EXTRACTED",
            "verification_status": event.review_status,
            "has_supporting_document": True,
            "report_id": report.id,
            "supporting_sources": [
                {"report_id": item.report_id, "title": reports_by_id[item.report_id].title,
                 "page": item.source_page, "excerpt": item.source_excerpt,
                 "review_status": item.review_status, "event_id": item.id}
                for item in supporting_events
            ],
            "metadata": {
                "category": event.event_type,
                "clinical_status": event.clinical_status,
                "sub_category": "UNDATED" if event.event_start_date is None else None,
            },
        })

    # 2. Structured Clinical Facts (CLINICAL_FACT_READ)
    facts = db.query(PatientClinicalFact).filter(PatientClinicalFact.patient_id == p.id).all() if "CLINICAL_FACT_READ" in scopes else []
    for f in facts:
        primary_prov = f.provenance_records[0] if f.provenance_records else None
        fact_date = f.effective_from or (f.created_at.date().isoformat() if f.created_at else None)
        events.append({
            "id": f"fact-{f.id}",
            "event_type": "CLINICAL_FACT",
            "title": f"{f.fact_type.replace('_', ' ').title()}: {f.fact_value}",
            "description": f"Status: {f.clinical_status}. Source: {primary_prov.source_type if primary_prov else 'PATIENT_ENTERED'}.",
            "event_date": fact_date,
            "recorded_at": f.created_at.isoformat() if f.created_at else "",
            "source_reference": primary_prov.source_reference if primary_prov else "Self-declared",
            "provenance_source": primary_prov.source_type if primary_prov else "PATIENT_ENTERED",
            "verification_status": primary_prov.verification_status if primary_prov else "UNVERIFIED",
            "has_supporting_document": primary_prov.source_report_id is not None if primary_prov else False,
            "report_id": primary_prov.source_report_id if primary_prov else None,
            "metadata": {"category": "CLINICAL", "fact_type": f.fact_type, "clinical_status": f.clinical_status},
        })

    # 3. Emergency Events (EMERGENCY_STATUS_READ or CARE_CONTINUITY_READ)
    emergencies = (
        db.query(EmergencyCase).filter(EmergencyCase.patient_id == p.id).all()
        if (scopes & {"EMERGENCY_STATUS_READ", "CARE_CONTINUITY_READ"})
        else []
    )
    for ec in emergencies:
        hosp_name = ec.hospital.name if ec.hospital else "Emergency Coordination Centre"
        case_date = ec.created_at.date().isoformat() if ec.created_at else None
        events.append({
            "id": f"emergency-{ec.id}",
            "event_type": "EMERGENCY_VISIT",
            "title": f"Emergency Incident: {ec.emergency_type.upper()}",
            "description": f"Emergency case #{ec.id} routed to {hosp_name}. Status: {ec.status}.",
            "event_date": case_date,
            "recorded_at": ec.created_at.isoformat() if ec.created_at else "",
            "source_reference": f"Emergency Case #{ec.id}",
            "provenance_source": "HOSPITAL_IMPORTED",
            "verification_status": "VERIFIED" if ec.status == "COMPLETED" else "REVIEWED",
            "has_supporting_document": False,
            "report_id": None,
            "metadata": {"category": "EMERGENCY", "case_id": ec.id, "emergency_type": ec.emergency_type, "status": ec.status},
        })

    # 3b. Outcomes & Hospital Admissions/Discharges/Transfers (EMERGENCY_STATUS_READ or CARE_CONTINUITY_READ)
    if scopes & {"EMERGENCY_STATUS_READ", "CARE_CONTINUITY_READ"}:
        outcomes = (
            db.query(EmergencyOutcome)
            .filter(
                EmergencyOutcome.patient_id == p.id,
                EmergencyOutcome.verification_status != "SUPERSEDED",
            )
            .all()
        )
        for oc in outcomes:
            events.append({
                "id": f"outcome-{oc.id}",
                "event_type": "EMERGENCY_OUTCOME",
                "title": f"Episode #{oc.emergency_case_id} Outcome: {oc.disposition}",
                "description": (oc.disposition_notes or f"Recorded at {oc.hospital.name if oc.hospital else 'Hospital'}"),
                "event_date": oc.outcome_at.date().isoformat() if oc.outcome_at else None,
                "recorded_at": oc.outcome_at.isoformat() if oc.outcome_at else "",
                "source_reference": f"Emergency Outcome v{oc.version} (Case #{oc.emergency_case_id})",
                "provenance_source": "DOCTOR_VERIFIED" if oc.verification_status in ("VERIFIED", "CLINICIAN_VERIFIED") else "HOSPITAL_IMPORTED",
                "verification_status": oc.verification_status,
                "has_supporting_document": False,
                "report_id": None,
                "metadata": {
                    "category": "ADMISSIONS_DISCHARGES",
                    "case_id": oc.emergency_case_id,
                    "disposition": oc.disposition,
                },
            })

        encounters = (
            db.query(PatientEncounter)
            .filter(PatientEncounter.patient_id == p.id, PatientEncounter.encounter_status != "CANCELLED")
            .all()
        )
        for enc in encounters:
            ev_dt = enc.discharge_at or enc.closed_at or enc.arrival_at or enc.registered_at or enc.created_at
            events.append({
                "id": f"encounter-{enc.id}",
                "event_type": "HOSPITAL_ENCOUNTER",
                "title": f"Hospital Encounter ({enc.encounter_type}): {enc.encounter_status}",
                "description": f"Ref {enc.encounter_reference} at {enc.hospital.name if enc.hospital else 'Hospital'}.",
                "event_date": ev_dt.date().isoformat() if ev_dt else None,
                "recorded_at": enc.created_at.isoformat() if enc.created_at else "",
                "source_reference": f"Encounter {enc.encounter_reference}",
                "provenance_source": "HOSPITAL_IMPORTED",
                "verification_status": "VERIFIED" if enc.encounter_status in ("DISCHARGED", "TRANSFERRED", "COMPLETED") else "REVIEWED",
                "has_supporting_document": False,
                "report_id": None,
                "metadata": {
                    "category": "ADMISSIONS_DISCHARGES",
                    "encounter_id": enc.id,
                    "encounter_status": enc.encounter_status,
                    "case_id": enc.emergency_case_id,
                },
            })

    # 4. Approved Discharge Summaries (CARE_CONTINUITY_READ)
    summaries = (
        db.query(DischargeSummary)
        .filter(DischargeSummary.patient_id == p.id, DischargeSummary.is_current_approved == True)
        .all()
        if "CARE_CONTINUITY_READ" in scopes
        else []
    )
    for ds in summaries:
        hosp_name = ds.hospital.name if ds.hospital else "Hospital"
        events.append({
            "id": f"discharge-{ds.id}",
            "event_type": "DISCHARGE_SUMMARY",
            "title": f"Hospital Discharge: {ds.primary_diagnosis or 'Summary'}",
            "description": f"Discharged from {hosp_name}. Condition: {ds.discharge_condition or 'Stable'}.",
            "event_date": ds.discharge_date or (ds.approved_at.date().isoformat() if ds.approved_at else None),
            "recorded_at": ds.approved_at.isoformat() if ds.approved_at else (ds.created_at.isoformat() if ds.created_at else ""),
            "source_reference": f"Discharge Summary v{ds.version} (Case #{ds.emergency_case_id})",
            "provenance_source": "DOCTOR_VERIFIED",
            "verification_status": "VERIFIED",
            "has_supporting_document": ds.source_report_id is not None,
            "report_id": ds.source_report_id,
            "metadata": {
                "category": "EMERGENCY",
                "summary_id": ds.id,
                "case_id": ds.emergency_case_id,
                "primary_diagnosis": ds.primary_diagnosis,
                "discharge_condition": ds.discharge_condition,
            },
        })

    # 5. Clinician-Verified Medication Reconciliation (CARE_CONTINUITY_READ)
    med_recs = (
        db.query(MedicationReconciliation)
        .filter(
            MedicationReconciliation.patient_id == p.id,
            MedicationReconciliation.verification_status.in_(["VERIFIED", "CLINICIAN_VERIFIED"]),
        )
        .all()
        if "CARE_CONTINUITY_READ" in scopes
        else []
    )
    for mr in med_recs:
        rec_date = mr.verified_at.date().isoformat() if mr.verified_at else mr.created_at.date().isoformat()
        events.append({
            "id": f"medrec-{mr.id}",
            "event_type": "MEDICATION_RECONCILED",
            "title": f"Medication {mr.reconciliation_status}: {mr.medication_name}",
            "description": f"Dosage: {mr.dosage or 'standard'}, Frequency: {mr.frequency or 'daily'}. Reason: {mr.clinical_reason or 'Emergency discharge reconciliation'}.",
            "event_date": rec_date,
            "recorded_at": mr.verified_at.isoformat() if mr.verified_at else mr.created_at.isoformat(),
            "source_reference": f"Medication Reconciliation (Case #{mr.emergency_case_id})",
            "provenance_source": "DOCTOR_VERIFIED",
            "verification_status": "VERIFIED",
            "has_supporting_document": False,
            "report_id": None,
            "metadata": {
                "category": "CLINICAL",
                "medication_name": mr.medication_name,
                "dosage": mr.dosage,
                "status": mr.reconciliation_status,
            },
        })

    # 6. Longitudinal Follow-Up Plans (CARE_CONTINUITY_READ)
    follow_ups = (
        db.query(FollowUpPlan).filter(FollowUpPlan.patient_id == p.id).all()
        if "CARE_CONTINUITY_READ" in scopes
        else []
    )
    linked_fu_appts: dict[int, Appointment] = {}
    if "APPOINTMENT_READ" in scopes:
        for ap in db.query(Appointment).filter(Appointment.patient_id == p.id, Appointment.source_follow_up_plan_id.isnot(None)).all():
            if ap.status != "CANCELLED":
                linked_fu_appts[ap.source_follow_up_plan_id] = ap

    for fu in follow_ups:
        linked_ap = linked_fu_appts.get(fu.id)
        events.append({
            "id": f"followup-{fu.id}",
            "event_type": "FOLLOW_UP_PLAN",
            "title": f"Follow-Up: {fu.specialty} ({fu.status})",
            "description": (
                f"Instructions: {fu.instructions}. Scheduled: {fu.scheduled_date or (linked_ap.appointment_at.date().isoformat() if linked_ap and linked_ap.appointment_at else 'To be scheduled')}."
            ),
            "event_date": fu.scheduled_date or (linked_ap.appointment_at.date().isoformat() if linked_ap and linked_ap.appointment_at else (fu.created_at.date().isoformat() if fu.created_at else None)),
            "recorded_at": fu.created_at.isoformat() if fu.created_at else "",
            "source_reference": f"Follow-Up Plan #{fu.id} (Case #{fu.emergency_case_id})",
            "provenance_source": "HOSPITAL_IMPORTED",
            "verification_status": "REVIEWED" if fu.verified_by_user_id else "UNVERIFIED",
            "has_supporting_document": False,
            "report_id": None,
            "metadata": {
                "category": "EMERGENCY",
                "sub_category": "FOLLOW_UP",
                "specialty": fu.specialty,
                "status": fu.status,
                "scheduled_date": fu.scheduled_date,
                "linked_appointment_id": linked_ap.id if linked_ap else None,
            },
        })

    # 7. Prompt 04: Prescription Records (PRESCRIPTION_READ)
    if "PRESCRIPTION_READ" in scopes:
        rxs = db.query(PrescriptionRecord).filter(PrescriptionRecord.patient_id == p.id, PrescriptionRecord.status != "ARCHIVED").all()
        for rx in rxs:
            rx_dt = rx.prescription_date or (rx.created_at.date().isoformat() if rx.created_at else None)
            prov = "CLINICIAN_VERIFIED" if rx.verification_status == "CLINICIAN_VERIFIED" else (
                "DOCUMENT_EXTRACTED" if rx.source_report_id else rx.source_type
            )
            events.append({
                "id": f"rx-{rx.id}",
                "event_type": "PRESCRIPTION_RECORDED",
                "title": f"Prescription: {rx.medication_name} {rx.dosage or ''}".strip(),
                "description": f"{rx.frequency or 'As instructed'}. Source: {rx.source_type} ({rx.verification_status}).",
                "event_date": rx_dt,
                "recorded_at": rx.created_at.isoformat() if rx.created_at else "",
                "source_reference": f"Prescription #{rx.id}",
                "provenance_source": prov,
                "verification_status": rx.verification_status,
                "has_supporting_document": rx.source_report_id is not None,
                "report_id": rx.source_report_id,
                "metadata": {"category": "PRESCRIPTION", "status": rx.status},
            })

    # 8. Prompt 04: Caregiver Notes (CARE_NOTE_READ, strictly never clinical facts)
    if "CARE_NOTE_READ" in scopes:
        notes = (
            db.query(CareNote)
            .filter(CareNote.patient_id == p.id, CareNote.status == "ACTIVE")
            .all()
        )
        for cn in notes:
            if cn.visibility == "PRIVATE_AUTHOR" and cn.created_by_user_id != user.id:
                continue
            events.append({
                "id": f"carenote-{cn.id}",
                "event_type": "CARE_NOTE",
                "title": f"Care Note ({cn.category}): {cn.title}",
                "description": cn.content[:200],
                "event_date": cn.created_at.date().isoformat() if cn.created_at else None,
                "recorded_at": cn.created_at.isoformat() if cn.created_at else "",
                "source_reference": f"Care Note #{cn.id} (Personal Care Observation)",
                "provenance_source": "CAREGIVER_REPORTED",
                "verification_status": "PERSONAL_NOTE",
                "has_supporting_document": False,
                "report_id": None,
                "metadata": {"category": "PERSONAL_CARE", "visibility": cn.visibility},
            })

    # 9. Prompt 04: Personal Appointments (APPOINTMENT_READ)
    if "APPOINTMENT_READ" in scopes:
        appts = db.query(Appointment).filter(Appointment.patient_id == p.id).all()
        for ap in appts:
            events.append({
                "id": f"appt-{ap.id}",
                "event_type": "PERSONAL_CARE_EVENT",
                "title": f"Appointment: {ap.appointment_title} ({ap.status})",
                "description": f"{ap.provider_name or ap.specialty or 'Scheduled visit'} ({ap.source_type}).",
                "event_date": ap.appointment_at.date().isoformat() if ap.appointment_at else None,
                "recorded_at": ap.created_at.isoformat() if ap.created_at else "",
                "source_reference": f"Appointment #{ap.id}",
                "provenance_source": "PERSONAL_CARE_EVENT",
                "verification_status": "PROVIDER_CONFIRMED" if ap.source_type == "PROVIDER_CONFIRMED" else "HOUSEHOLD_ENTERED",
                "has_supporting_document": ap.linked_report_id is not None,
                "report_id": ap.linked_report_id,
                "metadata": {
                    "category": "PERSONAL_CARE",
                    "sub_category": "FOLLOW_UP",
                    "status": ap.status,
                    "source_follow_up_plan_id": ap.source_follow_up_plan_id,
                },
            })

    # 10. Prompt 04: Reminder Acknowledgements (MEDICATION_REMINDER_READ)
    if "MEDICATION_REMINDER_READ" in scopes:
        occs = (
            db.query(MedicationReminderOccurrence)
            .filter(
                MedicationReminderOccurrence.patient_id == p.id,
                MedicationReminderOccurrence.status.in_(["ACKNOWLEDGED", "SKIPPED"]),
            )
            .order_by(MedicationReminderOccurrence.due_at.desc())
            .limit(20)
            .all()
        )
        for occ in occs:
            events.append({
                "id": f"remocc-{occ.id}",
                "event_type": "REMINDER_HISTORY",
                "title": f"Reminder {occ.status}: {occ.schedule.medication_name if occ.schedule else 'Medication'}",
                "description": f"Scheduled {occ.local_date} {occ.local_time} ({occ.acknowledgement_type or occ.status}). Self/caregiver reported only.",
                "event_date": occ.local_date,
                "recorded_at": (occ.acknowledged_at or occ.created_at).isoformat(),
                "source_reference": f"Reminder Occurrence #{occ.id}",
                "provenance_source": "PERSONAL_CARE_EVENT",
                "verification_status": "SELF_REPORTED",
                "has_supporting_document": False,
                "report_id": None,
                "metadata": {"category": "PERSONAL_CARE", "status": occ.status, "acknowledgement_type": occ.acknowledgement_type},
            })

    if category and category.strip().upper() != "ALL":
        cat_upper = category.strip().upper()
        alias_map = {
            "REPORTS": {"DOCUMENTS"},
            "EMERGENCIES": {"EMERGENCY", "ADMISSIONS_DISCHARGES"},
            "MEDICATIONS": {"MEDICATIONS", "PRESCRIPTION"},
            "FOLLOW_UPS": {"FOLLOW_UP"},
        }
        accepted = alias_map.get(cat_upper, {cat_upper})
        events = [
            e
            for e in events
            if (e.get("metadata") or {}).get("category") in accepted
            or (e.get("metadata") or {}).get("sub_category") in accepted
            or (cat_upper == "MEDICATIONS" and (e.get("metadata") or {}).get("fact_type") == "MEDICATION")
        ]

    # Sort newest date first safely
    def sort_key(ev):
        if ev["event_type"] == "DOCUMENT_CLINICAL_EVENT":
            return ev["event_date"] or ""
        return ev.get("event_date") or ev.get("recorded_at") or ""

    events.sort(key=sort_key, reverse=sort == "newest")
    events.sort(key=lambda event: not bool(sort_key(event)))
    total = len(events)
    paginated = events[offset : offset + limit]

    return {
        "events": paginated,
        "total": total,
        "limit": limit,
        "offset": offset,
    }


# --- Prompt 10: Patient Post-Emergency History & Continuity APIs ---

@router.get("/patient/emergency-history")
def get_emergency_history(
    patient_id: int | None = Query(None, description="Target patient profile ID"),
    user: User = Depends(require_roles("patient", "family")),
    db: Session = Depends(get_db),
):
    """Retrieves full longitudinal emergency encounter history for an accessible patient profile."""
    p = _resolve_target_patient(db, user, patient_id, "CARE_CONTINUITY_READ")
    cases = (
        db.query(EmergencyCase)
        .filter(EmergencyCase.patient_id == p.id)
        .order_by(EmergencyCase.created_at.desc())
        .all()
    )

    items = []
    for c in cases:
        # Latest active outcome
        outcome = (
            db.query(EmergencyOutcome)
            .filter(EmergencyOutcome.emergency_case_id == c.id)
            .order_by(EmergencyOutcome.version.desc())
            .first()
        )
        # Approved discharge summary
        ds = (
            db.query(DischargeSummary)
            .filter(DischargeSummary.emergency_case_id == c.id, DischargeSummary.is_current_approved == True)
            .first()
        )
        if not ds:
            ds = (
                db.query(DischargeSummary)
                .filter(DischargeSummary.emergency_case_id == c.id)
                .order_by(DischargeSummary.version.desc())
                .first()
            )

        fu_count = db.query(FollowUpPlan).filter(FollowUpPlan.emergency_case_id == c.id).count()
        med_count = db.query(MedicationReconciliation).filter(MedicationReconciliation.emergency_case_id == c.id).count()

        items.append({
            "case_id": c.id,
            "emergency_type": c.emergency_type,
            "status": c.status,
            "priority": c.priority,
            "created_at": c.created_at,
            "completed_at": c.completed_at,
            "hospital_id": c.hospital_id,
            "hospital_name": c.hospital.name if c.hospital else None,
            "hospital_address": c.hospital.address if c.hospital else None,
            "outcome": {
                "id": outcome.id,
                "disposition": outcome.disposition,
                "disposition_notes": outcome.disposition_notes,
                "outcome_at": outcome.outcome_at,
                "verification_status": outcome.verification_status,
                "version": outcome.version,
            } if outcome else None,
            "discharge_summary": {
                "id": ds.id,
                "version": ds.version,
                "status": ds.status,
                "primary_diagnosis": ds.primary_diagnosis,
                "discharge_condition": ds.discharge_condition,
                "discharge_date": ds.discharge_date,
                "precautions": ds.precautions or [],
                "is_current_approved": ds.is_current_approved,
            } if ds else None,
            "follow_up_count": fu_count,
            "medication_count": med_count,
        })
    return items


@router.get("/patient/discharge-summaries")
def get_patient_discharge_summaries(
    patient_id: int | None = Query(None, description="Target patient profile ID"),
    user: User = Depends(require_roles("patient", "family")),
    db: Session = Depends(get_db),
):
    """Retrieves all approved discharge summaries for an accessible patient profile."""
    p = _resolve_target_patient(db, user, patient_id, "CARE_CONTINUITY_READ")
    summaries = (
        db.query(DischargeSummary)
        .filter(DischargeSummary.patient_id == p.id, DischargeSummary.is_current_approved == True)
        .order_by(DischargeSummary.created_at.desc())
        .all()
    )
    return [
        {
            "id": s.id,
            "emergency_case_id": s.emergency_case_id,
            "hospital_id": s.hospital_id,
            "hospital_name": s.hospital.name if s.hospital else None,
            "version": s.version,
            "status": s.status,
            "admission_date": s.admission_date,
            "discharge_date": s.discharge_date,
            "primary_diagnosis": s.primary_diagnosis,
            "secondary_diagnoses": s.secondary_diagnoses or [],
            "procedures_performed": s.procedures_performed or [],
            "clinical_course": s.clinical_course,
            "discharge_condition": s.discharge_condition,
            "precautions": s.precautions or [],
            "summary_data": s.summary_data,
            "follow_up_instructions": (s.summary_data or {}).get("follow_up_instructions"),
            "non_diagnostic_disclaimer": (s.summary_data or {}).get("disclaimer"),
            "is_current_approved": s.is_current_approved,
            "approved_at": s.approved_at,
            "approval_notes": s.approval_notes,
        }
        for s in summaries
    ]


@router.get("/patient/medication-reconciliation")
def get_patient_medications(
    patient_id: int | None = Query(None, description="Target patient profile ID"),
    user: User = Depends(require_roles("patient", "family")),
    db: Session = Depends(get_db),
):
    """Retrieves all verified medication reconciliation records for an accessible patient profile."""
    p = _resolve_target_patient(db, user, patient_id, "CARE_CONTINUITY_READ")
    meds = (
        db.query(MedicationReconciliation)
        .filter(
            MedicationReconciliation.patient_id == p.id,
            MedicationReconciliation.verification_status.in_(["VERIFIED", "CLINICIAN_VERIFIED"]),
        )
        .order_by(MedicationReconciliation.created_at.desc())
        .all()
    )
    return [
        {
            "id": m.id,
            "emergency_case_id": m.emergency_case_id,
            "hospital_name": m.hospital.name if m.hospital else None,
            "medication_name": m.medication_name,
            "dosage": m.dosage,
            "route": m.route,
            "frequency": m.frequency,
            "reconciliation_status": m.reconciliation_status,
            "action": m.reconciliation_status,
            "clinical_reason": m.clinical_reason,
            "clinical_indication": m.clinical_reason,
            "effective_date": m.effective_date,
            "promoted_prescription_id": m.promoted_prescription_id,
            "ambiguous_match_flagged": bool(m.ambiguous_match_flagged),
            "verification_status": m.verification_status,
            "status": "VERIFIED",
            "verification_notes": m.verification_notes,
            "verified_at": m.verified_at,
        }
        for m in meds
    ]


@router.get("/patient/follow-ups")
def get_patient_follow_ups(
    patient_id: int | None = Query(None, description="Target patient profile ID"),
    user: User = Depends(require_roles("patient", "family")),
    db: Session = Depends(get_db),
):
    """Retrieves all documented follow-up instructions and plans for an accessible patient profile."""
    p = _resolve_target_patient(db, user, patient_id, "CARE_CONTINUITY_READ")
    plans = (
        db.query(FollowUpPlan)
        .filter(FollowUpPlan.patient_id == p.id)
        .order_by(FollowUpPlan.scheduled_date.asc(), FollowUpPlan.created_at.desc())
        .all()
    )
    return [
        {
            "id": f.id,
            "emergency_case_id": f.emergency_case_id,
            "hospital_name": f.hospital.name if f.hospital else None,
            "department_name": f.department.department_name if f.department else None,
            "specialty": f.specialty,
            "provider_name": f.provider_name,
            "timeframe_text": f.timeframe_text,
            "timeframe": f.timeframe_text or "As directed",
            "scheduled_date": f.scheduled_date,
            "instructions": f.instructions,
            "coordinating_party": f.coordinating_party,
            "status": f.status,
            "completion_notes": f.completion_notes,
            "completed_at": f.completed_at,
        }
        for f in plans
    ]


# --- Medical Report APIs ---

@router.get("/patient/medical-reports")
def list_my_reports(
    patient_id: int | None = Query(None, description="Target patient profile ID"),
    user: User = Depends(require_roles("patient", "family")),
    db: Session = Depends(get_db),
):
    """Retrieve all uploaded medical reports for an accessible patient profile."""
    p = _resolve_target_patient(db, user, patient_id, "MEDICAL_REPORT_READ")
    reports = (
        db.query(MedicalReport)
        .filter(MedicalReport.patient_id == p.id, MedicalReport.processing_status != "SUPERSEDED")
        .order_by(MedicalReport.report_date.desc(), MedicalReport.uploaded_at.desc())
        .all()
    )
    return [report_dict(r) for r in reports]


@router.get("/patient/document-health-summary")
def get_document_health_summary(
    patient_id: int = Query(...),
    user: User = Depends(require_roles("patient", "family")),
    db: Session = Depends(get_db),
):
    p = _resolve_target_patient(db, user, patient_id, "MEDICAL_REPORT_READ")
    reports = db.query(MedicalReport).filter(MedicalReport.patient_id == p.id).all()
    events = document_intelligence.current_events(db, p.id, reports)
    by_report = {report.id: report.title for report in reports}
    events.sort(key=lambda event: (event.event_start_date or "", event.id), reverse=True)
    dates = [event.event_start_date for event in events if event.event_start_date]
    end_dates = [event.event_end_date or event.event_start_date for event in events if event.event_start_date]
    sharing_history = None
    delivery_history = None
    if access_service.has_patient_scope(db, user, p.id, "EMERGENCY_INFORMATION_SHARE") and access_service.has_patient_scope(
        db, user, p.id, "EMERGENCY_STATUS_READ"
    ):
        grants = db.query(EmergencyInformationSharingGrant).filter(
            EmergencyInformationSharingGrant.patient_id == p.id,
        ).order_by(EmergencyInformationSharingGrant.granted_at.desc()).limit(25).all()
        now = utc_now()
        sharing_history = [
            {
                "id": grant.id,
                "case_id": grant.emergency_case_id,
                "hospital_name": grant.recipient_hospital.name if grant.recipient_hospital else None,
                "granted_at": grant.granted_at,
                "categories": grant.approved_categories or [],
                "approved_report_ids": grant.approved_report_ids or [],
                "status": "EXPIRED" if grant.grant_status == "ACTIVE" and grant.expires_at and grant.expires_at <= now else grant.grant_status,
            }
            for grant in grants
        ]
        deliveries = db.query(EmergencySharingDelivery).filter(
            EmergencySharingDelivery.patient_id == p.id,
            EmergencySharingDelivery.dispatched_by_user_id == user.id,
        ).order_by(EmergencySharingDelivery.created_at.desc()).limit(25).all()
        delivery_history = [
            {"id": delivery.id, "case_id": delivery.emergency_case_id, "hospital_name": delivery.hospital_name,
             "created_at": delivery.created_at, "status": delivery.delivery_status,
             "categories": delivery.packet["approved_categories"], "revision": delivery.packet_revision}
            for delivery in deliveries
        ]
    return {
        "event_count": len(events),
        "coverage_start": min(dates, default=None),
        "coverage_end": max(end_dates, default=None),
        "method": "EXTRACTIVE",
        "sharing_history": sharing_history,
        "delivery_history": delivery_history,
        "evidence": [
            {
                "id": event.id,
                "category": event.event_type,
                "excerpt": event.source_excerpt,
                "title": event.corrected_title or event.title,
                "report_id": event.report_id,
                "report_title": by_report[event.report_id],
                "page": event.source_page,
                "status": event.clinical_status,
                "review_status": event.review_status,
                "event_date": event.event_start_date,
            }
            for event in events[:40]
        ],
    }


@router.get("/patient/longitudinal-summary")
def get_longitudinal_summary(
    patient_id: int = Query(...),
    user: User = Depends(require_roles("patient", "family")),
    db: Session = Depends(get_db),
):
    p = _resolve_target_patient(db, user, patient_id, "MEDICAL_REPORT_READ")
    return longitudinal_summary.view(db, p.id, user.id)


@router.post("/patient/longitudinal-summary", status_code=202)
def refresh_longitudinal_summary(
    patient_id: int = Query(...),
    user: User = Depends(require_roles("patient", "family")),
    db: Session = Depends(get_db),
):
    p = _resolve_target_patient(db, user, patient_id, "MEDICAL_REPORT_READ")
    try:
        task, created = longitudinal_summary.request(db, p.id, user.id)
    except IntegrityError:
        db.rollback()
        task = longitudinal_summary.task_query(db, p.id, user.id).first()
        if not task:
            raise HTTPException(409, "Summary generation request conflicted with another update")
        created = False
    if created:
        runner.spawn(runner.execute_ai_task(task.id))
    return {"task_id": task.id, "status": task.task_status}


class DocumentEventReview(BaseModel):
    decision: Literal["TRANSCRIPTION_CONFIRMED", "CORRECTED", "REJECTED", "CONFLICT_FLAGGED"]
    corrected_title: str | None = Field(default=None, min_length=1, max_length=200)


@router.post("/patient/document-events/{event_id}/review")
def review_document_event(
    event_id: int,
    body: DocumentEventReview,
    patient_id: int = Query(...),
    user: User = Depends(require_roles("patient", "family")),
    db: Session = Depends(get_db),
):
    p = _resolve_target_patient(db, user, patient_id, "CLINICAL_FACT_MANAGE")
    access_service.require_patient_scope(db, user, p.id, "MEDICAL_REPORT_READ")
    event = db.get(MedicalTimelineEvent, event_id)
    if not event or event.patient_id != p.id:
        raise HTTPException(404, "Extracted medical entry not found")
    report = db.get(MedicalReport, event.report_id)
    if not report or report.patient_id != p.id or report.source_version != event.document_version:
        raise HTTPException(409, "This extraction has been superseded")
    corrected_title = (body.corrected_title or "").strip()
    if (body.decision == "CORRECTED") != bool(corrected_title):
        raise HTTPException(422, "Supply a correction only when correcting the transcription")
    db.add(MedicalTimelineReview(
        patient_id=p.id,
        event_id=event.id,
        report_id=report.id,
        document_version=event.document_version,
        actor_user_id=user.id,
        previous_status=event.review_status,
        previous_title=event.corrected_title or event.title,
        decision=body.decision,
        corrected_title=corrected_title or None,
        created_at=utc_now(),
    ))
    event.review_status = body.decision
    if corrected_title:
        event.corrected_title = corrected_title
    try:
        db.commit()
    except IntegrityError as exc:
        raise HTTPException(409, "This entry was updated during review") from exc
    return {"id": event.id, "review_status": event.review_status}


@router.get("/patient/medical-reports/{report_id}")
def get_my_report_detail(
    report_id: int,
    patient_id: int | None = Query(None, description="Target patient profile ID"),
    user: User = Depends(require_roles("patient", "family")),
    db: Session = Depends(get_db),
):
    """Retrieve detailed metadata and extracted OCR text for an individual report."""
    if patient_id is None and user.role == "patient":
        p = _own(db, user)
        r = db.get(MedicalReport, report_id)
        if not r or r.patient_id != p.id:
            raise HTTPException(404, "Report not found")
        access_service.require_patient_scope(db, user, p.id, "MEDICAL_REPORT_READ")
        return report_dict(r, with_text=True)
    p = _resolve_target_patient(db, user, patient_id, "MEDICAL_REPORT_READ")
    r = db.get(MedicalReport, report_id)
    if not r or r.patient_id != p.id:
        raise HTTPException(404, "Report not found")
    return report_dict(r, with_text=True)


@router.get("/patient/{patient_id}")
def get_patient(patient_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    if not can_access_patient(db, user, patient_id, scope="PROFILE_READ"):
        raise HTTPException(403, "No active emergency or consent for this patient")
    p = db.get(Patient, patient_id)
    if not p:
        raise HTTPException(404, "Patient not found")
    return patient_dict(p)


@router.put("/patient/{patient_id}")
def update_patient(
    patient_id: int,
    body: PatientUpdate,
    user: User = Depends(require_roles("patient", "family")),
    db: Session = Depends(get_db),
):
    p = db.get(Patient, patient_id)
    if not p:
        raise HTTPException(404, "Patient not found")
    access_service.require_patient_scope(db, user, patient_id, "PROFILE_EDIT")
    data = body.model_dump(exclude_unset=True)
    if "full_name" in data and data["full_name"]:
        new_name = data.pop("full_name").strip()
        p.full_name = new_name
        if p.user:
            p.user.full_name = new_name
    if "phone" in data:
        new_phone = data.pop("phone")
        p.phone = new_phone
        if p.user:
            p.user.phone = new_phone
    if "emergency_contacts" in data:
        p.emergency_contacts = [
            c if isinstance(c, dict) else c.model_dump() for c in data.pop("emergency_contacts") or []
        ]
    for k, v in data.items():
        setattr(p, k, v)
    db.commit()
    return patient_dict(p)


@router.post("/report/upload", status_code=201)
def upload_report(
    file: UploadFile = File(...),
    title: str = Form(...),
    report_type: str = Form("other"),
    report_date: str | None = Form(None),
    patient_id: int | None = Form(None),
    background: bool = Form(False),
    user: User = Depends(require_roles("patient", "family")),
    db: Session = Depends(get_db),
):
    p = _resolve_target_patient(db, user, patient_id, "MEDICAL_REPORT_UPLOAD")
    data = file.file.read(MAX_BYTES + 1)
    upload_security.validate_document_upload(file.filename, data, ALLOWED, max_bytes=MAX_BYTES)
    report_type = document_intelligence.canonical_report_type(report_type)
    if report_type not in document_intelligence.REPORT_TYPES:
        raise HTTPException(422, "Unsupported medical document category")
    if report_date:
        from ..services.document_temporal import normalize_clinical_date

        normalized_date = normalize_clinical_date(report_date)
        if normalized_date.precision != "DAY":
            raise HTTPException(422, "Enter an unambiguous report date")
        report_date = normalized_date.start
    upload_hash = hashlib.sha256(data).hexdigest()
    previous_reports = db.query(MedicalReport).filter(MedicalReport.patient_id == p.id).all()
    if any(getattr(report, "upload_hash", None) == upload_hash or report.content_hash == upload_hash for report in previous_reports):
        raise HTTPException(409, "This document is already in the patient's Health Vault")
    path, ref = storage.save_report_file(p.id, file.filename or "report", data)
    r = MedicalReport(
        patient_id=p.id,
        title=title.strip()[:200],
        report_type=report_type,
        original_filename=file.filename,
        storage_url=ref,
        ocr_status="pending",
        processing_status="UPLOADED",
        report_date=report_date,
        source_version=1,
        upload_hash=upload_hash,
        uploaded_at=datetime.now(timezone.utc),
    )
    db.add(r)
    task = document_tasks.queue(db, r, user) if background else None
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(409, "The report upload conflicted with an existing record") from exc
    if task:
        runner.spawn(runner.execute_ai_task(task.id))
    else:
        document_ingestion_service.process_report_document(db, r, file_path=path, actor_user=user, require_upload_scope=True)
    can_read = access_service.has_patient_scope(db, user, p.id, "MEDICAL_REPORT_READ")
    return report_dict(r, with_highlights=can_read)


@router.get("/patient/medical-reports/{report_id}/processing")
def get_report_processing_status(
    report_id: int,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    r = _report_for(db, user, report_id)
    return report_dict(r, with_text=False)


@router.post("/patient/medical-reports/{report_id}/retry-processing")
def retry_report_processing_endpoint(
    report_id: int,
    body: dict[str, str] | None = None,
    background: bool = Query(False),
    user: User = Depends(require_roles("patient", "family")),
    db: Session = Depends(get_db),
):
    r = db.get(MedicalReport, report_id)
    if not r:
        raise HTTPException(404, "Report not found")
    access_service.require_patient_scope(db, user, r.patient_id, "MEDICAL_REPORT_UPLOAD")
    linked_task = db.get(AiIntelligenceTask, r.document_task_id) if r.document_task_id else None
    if linked_task and linked_task.task_status in {"QUEUED", "RUNNING"}:
        raise HTTPException(409, "This report is already queued or being processed")
    corrected_type = None
    if body and "report_type" in body:
        corrected_type = document_intelligence.canonical_report_type(body["report_type"])
        if corrected_type not in document_intelligence.REPORT_TYPES:
            raise HTTPException(422, "Unsupported medical document category")
    try:
        if background:
            task = document_tasks.queue(db, r, user, reprocess=True, report_type=corrected_type)
            db.commit()
            runner.spawn(runner.execute_ai_task(task.id))
            updated = r
        else:
            if corrected_type:
                r.report_type = corrected_type
            updated = document_ingestion_service.retry_report_processing(db, r, actor_user=user)
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(409, "The report changed during reprocessing") from exc
    can_read = access_service.has_patient_scope(db, user, r.patient_id, "MEDICAL_REPORT_READ")
    return report_dict(updated, with_text=can_read, with_highlights=can_read)


@router.get("/report/patient/{patient_id}")
def list_reports(patient_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    if not can_access_patient(db, user, patient_id, scope="MEDICAL_REPORT_READ"):
        raise HTTPException(403, "Not allowed to view these reports")
    rs = (
        db.query(MedicalReport)
        .filter(MedicalReport.patient_id == patient_id)
        .order_by(MedicalReport.report_date.desc())
        .all()
    )
    return [report_dict(r) for r in rs]


def _report_for(db: Session, user: User, report_id: int) -> MedicalReport:
    r = db.get(MedicalReport, report_id)
    if not r:
        raise HTTPException(404, "Report not found")
    if not can_access_patient(db, user, r.patient_id, scope="MEDICAL_REPORT_READ"):
        raise HTTPException(403, "Not allowed to view this report")
    return r


@router.get("/report/{report_id}")
def get_report(report_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    return report_dict(_report_for(db, user, report_id), with_text=True)


@router.get("/report/{report_id}/file")
def download_report(report_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    r = _report_for(db, user, report_id)
    if (r.storage_url or "").startswith("gs://"):
        return RedirectResponse(storage.firebase_signed_url(r.storage_url))
    path = storage.local_path(r.storage_url or "")
    if not path or not path.exists():
        raise HTTPException(404, "Original file not stored (seeded record). Use the extracted text instead.")
    return FileResponse(path, filename=r.original_filename)
