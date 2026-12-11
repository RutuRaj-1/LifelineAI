"""Information-only DB access & access-checked evidence retrieval for the Six-Agent pipeline (Prompt 09)."""
import asyncio
from datetime import datetime, timezone
import logging
from typing import Any, Callable

from ai.schemas import EvidenceSourceRef, sanitize_untrusted_text

from ..config import get_settings
from ..db import SessionLocal
from ..events import hub
from ..models import (
    ActivityLog,
    AiContextDraft,
    AiIntelligenceTask,
    ClinicalAssessment,
    ClinicalHandover,
    DischargeSummary,
    Doctor,
    DoctorOperationalStatus,
    EmergencyCase,
    EmergencyIncidentReport,
    EmergencyOutcome,
    Hospital,
    HospitalCapability,
    HospitalDepartment,
    HospitalResource,
    MedicalDocumentChunk,
    MedicalReport,
    MedicationReconciliation,
    Notification,
    Patient,
    PatientClinicalFact,
    PatientEncounter,
    PhysicalResourceUnit,
    PrescriptionRecord,
    ReferralRequest,
    SpecialistConsultationRequest,
    User,
)
from . import (
    access_service,
    document_intelligence,
    emergency_sharing_service,
    ops,
    resource_service,
)

settings = get_settings()
logger = logging.getLogger("lifeline.pipeline_services")


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _in_db(fn: Callable):
    def run():
        with SessionLocal() as db:
            out = fn(db)
            db.commit()
            return out

    return asyncio.to_thread(run)


def _fact_verification_category(fact: PatientClinicalFact) -> str:
    provs = fact.provenance_records or []
    for p in provs:
        if p.verification_status == "VERIFIED" or p.source_type == "DOCTOR_VERIFIED":
            return "CLINICIAN_VERIFIED"
        if p.source_type == "HOSPITAL_IMPORTED":
            return "DOCUMENTED_RECORD"
    if any(p.source_type == "OCR_EXTRACTED" for p in provs):
        return "OCR_EXTRACTED_UNVERIFIED"
    if any(p.source_type == "FAMILY_REPORTED" for p in provs):
        return "CAREGIVER_REPORTED"
    return "PATIENT_REPORTED"


class DbServices:
    """Information-only pipeline adapter. Operational assignments, capacity writes, and
    lifecycle transitions remain strictly prohibited in AI execution."""

    async def _emit(self, event: str, case_id: int, **data):
        info = await _in_db(
            lambda db: ops.event_info(db.get(EmergencyCase, case_id)) if db.get(EmergencyCase, case_id) else None
        )
        if info:
            await hub.emit(event, info, **data)

    async def log(self, case_id, event, detail):
        await _in_db(lambda db: ops.log_event(db, case_id, event, detail, "ai_info"))

    async def save_priority(self, case_id: int, priority: int):
        raise RuntimeError(
            "AI autonomous clinical priority assignment is disabled; clinicians record urgency via ClinicalAssessment."
        )

    async def set_status(self, case_id, status, detail, event):
        raise RuntimeError("AI pipeline cannot advance operational emergency status.")

    async def route_hospital(self, case_id):
        raise RuntimeError("AI automatic hospital routing is disabled; explicit hospital acceptance is required.")

    async def assign_doctor(self, case_id, specialty, checklist):
        raise RuntimeError("AI automatic doctor assignment is disabled; use explicit doctor assignment.")

    async def reserve(self, case_id, needs):
        raise RuntimeError("AI automatic resource reservation is disabled; use referral acceptance / resource_service.")

    async def notify_all(self, case_id, event, message):
        raise RuntimeError("AI global PHI/readiness notifications are disabled; use authorized NotificationAgent.")

    async def load_incident_context(self, case_id: int) -> dict[str, Any]:
        def work(db):
            c = db.get(EmergencyCase, case_id)
            if not c:
                return {}
            reps = (
                db.query(EmergencyIncidentReport)
                .filter(EmergencyIncidentReport.emergency_case_id == c.id)
                .order_by(EmergencyIncidentReport.received_at.asc())
                .all()
            )
            return {
                "case_id": c.id,
                "emergency_type": c.emergency_type,
                "initial_symptoms": c.symptoms,
                "location_source": c.location_source,
                "incident_reports": [
                    {
                        "id": r.id,
                        "reporter_type": r.reporter_type,
                        "report_type": r.report_type,
                        "reported_text": r.reported_text,
                        "observed_at": r.observed_at.isoformat() if r.observed_at else None,
                        "received_at": r.received_at.isoformat() if r.received_at else None,
                        "verification_status": r.verification_status,
                        "parent_report_id": r.parent_report_id,
                        "transcription_status": r.transcription_status,
                        "transcription_provenance": r.transcription_provenance,
                    }
                    for r in reps
                ],
            }

        return await _in_db(work)

    async def load_reports(self, patient_id: int) -> list[dict]:
        """Legacy compatible loader scoped strictly to patient_id and consent."""
        bundle = await self.load_authorized_evidence(patient_id)
        return bundle.get("docs", [])

    async def load_authorized_evidence(
        self,
        patient_id: int,
        *,
        case_id: int | None = None,
        recipient_hospital_id: int | None = None,
        requesting_user_id: int | None = None,
        purpose: str = "EMERGENCY_INTELLIGENCE",
    ) -> dict[str, Any]:
        """Retrieves strictly patient-isolated, access-checked evidence prioritized across categories."""

        def work(db):
            patient = db.get(Patient, patient_id)
            if not patient:
                return {"consent_ai_summary": False, "docs": [], "stored_chunks": [], "source_refs": {}}

            case = db.get(EmergencyCase, case_id) if case_id else None
            if case and case.patient_id != patient_id:
                raise PermissionError("Case patient mismatch detected during retrieval.")

            # Verify requesting principal access BEFORE retrieving records
            allowed_cats: set[str] | None = None
            allowed_report_ids: set[int] | None = None

            if requesting_user_id is not None:
                user = db.get(User, requesting_user_id)
                if not user:
                    return {"consent_ai_summary": False, "docs": [], "stored_chunks": [], "source_refs": {}}
                if user.role == "admin":
                    raise PermissionError("Platform administrators cannot retrieve patient clinical evidence bundles.")
                if user.role != "admin":
                    if case is not None:
                        if user.role == "hospital" and recipient_hospital_id is not None and case.hospital_id != recipient_hospital_id:
                            ok = (
                                user.hospital_id == recipient_hospital_id
                                and emergency_sharing_service.get_active_hospital_grant(db, case.id, recipient_hospital_id) is not None
                            )
                        else:
                            ok = access_service.can_access_case(db, user, case)
                    else:
                        ok = access_service.has_patient_scope(db, user, patient_id, "MEDICAL_REPORT_READ")
                    if not ok:
                        raise PermissionError("Principal authorization revoked or denied for evidence retrieval.")

            if recipient_hospital_id is not None and case is not None:
                already_accepted = case.hospital_id == recipient_hospital_id
                if not already_accepted:
                    grant = emergency_sharing_service.get_active_hospital_grant(db, case.id, recipient_hospital_id)
                    if not grant:
                        # No sharing grant and not accepted -> strictly exclude protected clinical records!
                        return {
                            "consent_ai_summary": False,
                            "allergies": [],
                            "previous_emergencies": [],
                            "conditions_and_surgeries": [],
                            "medications": [],
                            "docs": [],
                            "stored_chunks": [],
                            "source_refs": {},
                            "allowed_report_ids": set(),
                            "failed_reports_count": 0,
                        }
                    allowed_cats = set(grant.approved_categories or [])
                    if "SELECTED_REPORTS" in allowed_cats:
                        allowed_report_ids = set(grant.approved_report_ids or [])
                    else:
                        allowed_report_ids = set()

            source_refs: dict[str, EvidenceSourceRef] = {}
            allergies: list[dict] = []
            previous_emergencies: list[dict] = []
            conditions_and_surgeries: list[dict] = []
            medications: list[dict] = []
            functional_requirements: list[dict] = []
            investigations: list[dict] = []
            significant_events: list[dict] = []

            def _cat_permitted(cat_name: str) -> bool:
                return allowed_cats is None or cat_name in allowed_cats

            computed_age = None
            if getattr(patient, "dob", None):
                try:
                    dob_year = int(str(patient.dob)[:4])
                    computed_age = max(0, utc_now().year - dob_year)
                except Exception:
                    computed_age = None
            patient_profile = {
                "patient_id": patient.id,
                "full_name": patient.display_name if _cat_permitted("PATIENT_IDENTITY_CONTACT") or allowed_cats is None else f"Patient #{patient.id}",
                "dob": getattr(patient, "dob", None) if _cat_permitted("PATIENT_IDENTITY_CONTACT") or allowed_cats is None else None,
                "age": computed_age,
                "gender": getattr(patient, "gender", None),
                "blood_group": getattr(patient, "blood_group", None),
                "profile_type": getattr(patient, "profile_type", None),
            }

            # A. Current emergency incident references
            if case is not None and _cat_permitted("EMERGENCY_INCIDENT"):
                inc_reps = (
                    db.query(EmergencyIncidentReport)
                    .filter(EmergencyIncidentReport.emergency_case_id == case.id)
                    .order_by(EmergencyIncidentReport.received_at.asc())
                    .all()
                )
                for ir in inc_reps:
                    ref_id = f"INC-{ir.id}"
                    cat = (
                        "CLINICIAN_VERIFIED"
                        if ir.verification_status == "CLINICIAN_CONFIRMED"
                        else ("TRANSCRIPTION_UNVERIFIED" if ir.report_type == "VOICE_TRANSCRIPTION" else f"{ir.reporter_type}_REPORTED")
                    )
                    if cat not in (
                        "CLINICIAN_VERIFIED",
                        "TRANSCRIPTION_UNVERIFIED",
                        "PATIENT_REPORTED",
                        "CAREGIVER_REPORTED",
                        "WITNESS_REPORTED",
                    ):
                        cat = "CAREGIVER_REPORTED" if ir.reporter_role == "family" else "PATIENT_REPORTED"
                    source_refs[ref_id] = EvidenceSourceRef(
                        source_ref_id=ref_id,
                        patient_id=patient_id,
                        source_type="INCIDENT_REPORT",
                        source_id=ir.id,
                        title=f"Incident Report ({ir.reporter_type})",
                        source_date=ir.received_at.date().isoformat() if ir.received_at else None,
                        source_version=1,
                        verification_category=cat,
                        excerpt=sanitize_untrusted_text(ir.reported_text[:280]),
                    )

            # B. Safety-critical allergies & structured facts
            facts = (
                db.query(PatientClinicalFact)
                .filter(
                    PatientClinicalFact.patient_id == patient_id,
                    PatientClinicalFact.clinical_status.in_(["ACTIVE", "SUSPECTED", "REPORTED", "HISTORICAL", "RESOLVED"]),
                )
                .order_by(PatientClinicalFact.created_at.desc())
                .all()
            )
            for f in facts:
                ftype = (f.fact_type or "").upper()
                fstatus = (f.clinical_status or "ACTIVE").upper()
                vcat = _fact_verification_category(f)
                ref_id = f"FACT-{f.id}"
                safe_val = sanitize_untrusted_text(f.fact_value)
                s_date = f.effective_from or (f.created_at.date().isoformat() if f.created_at else None)
                if ftype == "ALLERGY" and fstatus in ("ACTIVE", "SUSPECTED", "REPORTED") and _cat_permitted("ALLERGIES"):
                    status_tag = f"{vcat} / {fstatus}" if fstatus in ("SUSPECTED", "REPORTED") else vcat
                    source_refs[ref_id] = EvidenceSourceRef(
                        source_ref_id=ref_id,
                        patient_id=patient_id,
                        source_type="CLINICAL_FACT",
                        source_id=f.id,
                        title=f"Recorded Allergy ({status_tag})",
                        source_date=s_date,
                        source_version=1,
                        verification_category=vcat,
                        excerpt=safe_val,
                    )
                    allergies.append({
                        "statement": f"{safe_val} (Status: {status_tag})",
                        "source_ref_id": ref_id,
                        "verification_category": vcat,
                        "source_date": s_date,
                    })
                elif ftype in ("FUNCTIONAL", "MOBILITY", "CARE_REQUIREMENT", "ASSISTANCE") and _cat_permitted("CONDITIONS"):
                    source_refs[ref_id] = EvidenceSourceRef(
                        source_ref_id=ref_id,
                        patient_id=patient_id,
                        source_type="CLINICAL_FACT",
                        source_id=f.id,
                        title=f"Functional / Care Requirement ({fstatus})",
                        source_date=s_date,
                        source_version=1,
                        verification_category=vcat,
                        excerpt=safe_val,
                    )
                    functional_requirements.append({
                        "statement": f"{safe_val} ({fstatus})",
                        "source_ref_id": ref_id,
                        "verification_category": vcat,
                        "source_date": s_date,
                    })
                elif ftype in ("LAB", "VITAL", "INVESTIGATION", "OBSERVATION") and _cat_permitted("CONDITIONS"):
                    source_refs[ref_id] = EvidenceSourceRef(
                        source_ref_id=ref_id,
                        patient_id=patient_id,
                        source_type="CLINICAL_FACT",
                        source_id=f.id,
                        title=f"Investigation / Observation ({fstatus})",
                        source_date=s_date,
                        source_version=1,
                        verification_category=vcat,
                        excerpt=safe_val,
                    )
                    investigations.append({
                        "statement": f"{safe_val}",
                        "source_ref_id": ref_id,
                        "verification_category": vcat,
                        "source_date": s_date,
                    })
                elif ftype in ("CONDITION", "SURGERY", "DEVICE", "RISK", "OTHER") and _cat_permitted("CONDITIONS"):
                    hist_prefix = "[HISTORICAL / RESOLVED — NOT ACTIVE] " if fstatus in ("HISTORICAL", "RESOLVED") else ""
                    source_refs[ref_id] = EvidenceSourceRef(
                        source_ref_id=ref_id,
                        patient_id=patient_id,
                        source_type="CLINICAL_FACT",
                        source_id=f.id,
                        title=f"Recorded {ftype.title()} ({fstatus})",
                        source_date=s_date,
                        source_version=1,
                        verification_category=vcat,
                        excerpt=f"{hist_prefix}{safe_val}",
                    )
                    conditions_and_surgeries.append({
                        "statement": f"{hist_prefix}{ftype.title()}: {safe_val}",
                        "source_ref_id": ref_id,
                        "verification_category": vcat,
                        "source_date": s_date,
                    })

            # C. Relevant historical emergency episodes (prior cases + outcomes + approved discharge/handover)
            if _cat_permitted("CONDITIONS"):
                past_cases_q = db.query(EmergencyCase).filter(EmergencyCase.patient_id == patient_id)
                if case is not None:
                    past_cases_q = past_cases_q.filter(EmergencyCase.id != case.id)
                past_cases = past_cases_q.order_by(EmergencyCase.created_at.desc()).limit(5).all()
                for pc in past_cases:
                    outc = (
                        db.query(EmergencyOutcome)
                        .filter(EmergencyOutcome.emergency_case_id == pc.id)
                        .order_by(EmergencyOutcome.version.desc())
                        .first()
                    )
                    ds = (
                        db.query(DischargeSummary)
                        .filter(DischargeSummary.emergency_case_id == pc.id, DischargeSummary.is_current_approved == True)  # noqa: E712
                        .first()
                    )
                    ho = (
                        db.query(ClinicalHandover)
                        .filter(ClinicalHandover.emergency_case_id == pc.id, ClinicalHandover.is_current_approved == True)  # noqa: E712
                        .first()
                    )
                    if ds:
                        ref_id = f"DS-{ds.id}"
                        stmt = f"Previous emergency #{pc.id} ({pc.emergency_type}, {ds.discharge_date}): Diagnosis documented at discharge: {sanitize_untrusted_text(ds.primary_diagnosis or 'See clinician notes')} ({ds.discharge_condition})."
                        source_refs[ref_id] = EvidenceSourceRef(
                            source_ref_id=ref_id,
                            patient_id=patient_id,
                            source_type="DISCHARGE_SUMMARY",
                            source_id=ds.id,
                            title=f"Approved Discharge Summary (Case #{pc.id})",
                            source_date=ds.discharge_date,
                            source_version=ds.version,
                            verification_category="CLINICIAN_VERIFIED",
                            excerpt=stmt,
                        )
                        previous_emergencies.append({
                            "statement": stmt,
                            "source_ref_id": ref_id,
                            "verification_category": "CLINICIAN_VERIFIED",
                            "source_date": ds.discharge_date,
                        })
                    elif outc:
                        ref_id = f"CASE-{pc.id}"
                        dt = pc.created_at.date().isoformat() if pc.created_at else None
                        stmt = f"Prior emergency Case #{pc.id} ({pc.emergency_type}, {dt or 'date unknown'}): {outc.disposition} — {sanitize_untrusted_text((outc.disposition_notes or '')[:180])}."
                        vcat = "CLINICIAN_VERIFIED" if outc.verification_status in ("VERIFIED", "CLINICIAN_VERIFIED") else "DOCUMENTED_RECORD"
                        source_refs[ref_id] = EvidenceSourceRef(
                            source_ref_id=ref_id,
                            patient_id=patient_id,
                            source_type="EMERGENCY_EPISODE",
                            source_id=pc.id,
                            title=f"Previous Emergency Case #{pc.id}",
                            source_date=dt,
                            source_version=outc.version,
                            verification_category=vcat,
                            excerpt=stmt,
                        )
                        previous_emergencies.append({
                            "statement": stmt,
                            "source_ref_id": ref_id,
                            "verification_category": vcat,
                            "source_date": dt,
                        })
                    elif ho:
                        ref_id = f"HO-{ho.id}"
                        dt = pc.created_at.date().isoformat() if pc.created_at else None
                        stmt = f"Approved historical handover for Case #{pc.id} ({pc.emergency_type}, {dt or 'date unknown'})."
                        source_refs[ref_id] = EvidenceSourceRef(
                            source_ref_id=ref_id,
                            patient_id=patient_id,
                            source_type="CLINICAL_HANDOVER",
                            source_id=ho.id,
                            title=f"Approved Handover v{ho.version} (Case #{pc.id})",
                            source_date=dt,
                            source_version=ho.version,
                            verification_category="CLINICIAN_VERIFIED",
                            excerpt=stmt,
                        )
                        previous_emergencies.append({
                            "statement": stmt,
                            "source_ref_id": ref_id,
                            "verification_category": "CLINICIAN_VERIFIED",
                            "source_date": dt,
                        })

                    # Also include clinician-signed assessments from prior episode if not superseded
                    prior_enc_ids = [
                        enc.id
                        for enc in db.query(PatientEncounter)
                        .filter(PatientEncounter.emergency_case_id == pc.id)
                        .all()
                    ]
                    signed_assess = (
                        db.query(ClinicalAssessment)
                        .filter(
                            ClinicalAssessment.patient_encounter_id.in_(prior_enc_ids),
                            ClinicalAssessment.assessment_status == "SIGNED",
                        )
                        .order_by(ClinicalAssessment.signed_at.desc())
                        .limit(2)
                        .all()
                        if prior_enc_ids
                        else []
                    )
                    for sa_row in signed_assess:
                        if sa_row.clinician_findings:
                            aref_id = f"ASSESS-{sa_row.id}"
                            adt = sa_row.signed_at.date().isoformat() if sa_row.signed_at else None
                            astmt = f"Prior Case #{pc.id} Signed Assessment: {sanitize_untrusted_text(sa_row.clinician_findings[:180])}"
                            source_refs[aref_id] = EvidenceSourceRef(
                                source_ref_id=aref_id,
                                patient_id=patient_id,
                                source_type="CLINICAL_ASSESSMENT",
                                source_id=sa_row.id,
                                title=f"Signed Assessment (Case #{pc.id})",
                                source_date=adt,
                                source_version=1,
                                verification_category="CLINICIAN_VERIFIED",
                                excerpt=astmt,
                            )
                            previous_emergencies.append({
                                "statement": astmt,
                                "source_ref_id": aref_id,
                                "verification_category": "CLINICIAN_VERIFIED",
                                "source_date": adt,
                            })

            # D. Medications & Verified Reconciliations (Note: CareNotes strictly excluded!)
            if _cat_permitted("MEDICATIONS"):
                mrecs = (
                    db.query(MedicationReconciliation)
                    .filter(
                        MedicationReconciliation.patient_id == patient_id,
                        MedicationReconciliation.verification_status.in_(["VERIFIED", "CLINICIAN_VERIFIED"]),
                    )
                    .order_by(MedicationReconciliation.created_at.desc())
                    .limit(15)
                    .all()
                )
                for mr in mrecs:
                    ref_id = f"MREC-{mr.id}"
                    dt = mr.verified_at.date().isoformat() if mr.verified_at else (mr.created_at.date().isoformat() if mr.created_at else None)
                    is_disc = mr.reconciliation_status == "STOP"
                    stmt = (
                        f"DISCONTINUED at Case #{mr.emergency_case_id} ({dt or 'date unknown'}): {sanitize_untrusted_text(mr.medication_name)} {mr.dosage or ''} (STOP — not an active medication)".strip()
                        if is_disc
                        else f"Reconciled medication: {sanitize_untrusted_text(mr.medication_name)} {mr.dosage or ''} ({mr.reconciliation_status})".strip()
                    )
                    source_refs[ref_id] = EvidenceSourceRef(
                        source_ref_id=ref_id,
                        patient_id=patient_id,
                        source_type="MED_RECONCILIATION",
                        source_id=mr.id,
                        title=f"Verified Med Reconciliation ({mr.medication_name})",
                        source_date=dt,
                        source_version=1,
                        verification_category="CLINICIAN_VERIFIED",
                        excerpt=stmt,
                    )
                    medications.append({
                        "statement": stmt,
                        "source_ref_id": ref_id,
                        "verification_category": "CLINICIAN_VERIFIED",
                        "source_date": dt,
                        "is_reconciled": True,
                        "is_discontinued": is_disc,
                        "reconciliation_status": mr.reconciliation_status,
                    })

                rxs = (
                    db.query(PrescriptionRecord)
                    .filter(
                        PrescriptionRecord.patient_id == patient_id,
                        PrescriptionRecord.status.in_(["ACTIVE", "STOPPED"]),
                    )
                    .order_by(PrescriptionRecord.created_at.desc())
                    .limit(20)
                    .all()
                )
                for rx in rxs:
                    ref_id = f"RX-{rx.id}"
                    dt = rx.prescription_date or (rx.created_at.date().isoformat() if rx.created_at else None)
                    vcat = "CLINICIAN_VERIFIED" if rx.verification_status == "CLINICIAN_VERIFIED" else "DOCUMENTED_RECORD"
                    is_stopped = rx.status != "ACTIVE"
                    freq_l = (rx.frequency or "").lower()
                    is_prn = (not is_stopped) and ("prn" in freq_l or "as needed" in freq_l)
                    prefix = "[HISTORICAL / STOPPED — NOT ACTIVE] " if is_stopped else ("[PRN — AS NEEDED] " if is_prn else "")
                    stmt = f"{prefix}{sanitize_untrusted_text(rx.medication_name)} {rx.dosage or ''} — {rx.frequency or 'schedule not specified'} (documented {dt or 'date unknown'})".strip()
                    source_refs[ref_id] = EvidenceSourceRef(
                        source_ref_id=ref_id,
                        patient_id=patient_id,
                        source_type="PRESCRIPTION",
                        source_id=rx.id,
                        title=f"Prescription Record ({rx.medication_name})",
                        source_date=dt,
                        source_version=1,
                        verification_category=vcat,
                        excerpt=stmt,
                    )
                    medications.append({
                        "statement": stmt,
                        "source_ref_id": ref_id,
                        "verification_category": vcat,
                        "source_date": dt,
                        "is_reconciled": False,
                        "is_discontinued": is_stopped,
                        "is_prn": is_prn,
                    })

            # E. Uploaded Medical Reports + pre-indexed patient-isolated Chunks
            docs: list[dict] = []
            stored_chunks: list[dict] = []
            failed_reports_count = 0

            if patient.consent_ai_summary or recipient_hospital_id is not None or requesting_user_id is not None:
                rep_q = db.query(MedicalReport).filter(
                    MedicalReport.patient_id == patient_id,
                    MedicalReport.processing_status != "SUPERSEDED",
                )
                if allowed_report_ids is not None:
                    if not allowed_report_ids:
                        rep_q = rep_q.filter(MedicalReport.id == -1)
                    else:
                        rep_q = rep_q.filter(MedicalReport.id.in_(allowed_report_ids))
                reports = rep_q.order_by(MedicalReport.report_date.desc().nullslast(), MedicalReport.uploaded_at.desc()).all()

                for r in reports:
                    if getattr(r, "processing_status", None) in ("FAILED", "UNSUPPORTED") or r.ocr_status in ("error", "ocr_unavailable", "empty"):
                        failed_reports_count += 1
                    txt = (r.extracted_text or "").strip()
                    if not txt:
                        continue
                    ref_id = f"RPT-{r.id}"
                    safe_txt = sanitize_untrusted_text(txt)
                    source_refs[ref_id] = EvidenceSourceRef(
                        source_ref_id=ref_id,
                        patient_id=patient_id,
                        source_type="MEDICAL_REPORT",
                        source_id=r.id,
                        title=r.title,
                        source_date=r.report_date,
                        source_version=getattr(r, "source_version", 1),
                        verification_category="OCR_EXTRACTED_UNVERIFIED",
                        excerpt=safe_txt[:300],
                    )
                    docs.append({
                        "id": r.id,
                        "patient_id": r.patient_id,
                        "title": r.title,
                        "date": r.report_date,
                        "text": safe_txt,
                        "source_version": getattr(r, "source_version", 1),
                        "extraction_method": getattr(r, "extraction_method", None),
                    })

                    chunk_rows = (
                        db.query(MedicalDocumentChunk)
                        .filter(
                            MedicalDocumentChunk.patient_id == patient_id,
                            MedicalDocumentChunk.medical_report_id == r.id,
                            MedicalDocumentChunk.is_active == True,  # noqa: E712
                        )
                        .order_by(MedicalDocumentChunk.chunk_index.asc())
                        .all()
                    )
                    for ch in chunk_rows:
                        stored_chunks.append({
                            "patient_id": ch.patient_id,
                            "medical_report_id": ch.medical_report_id,
                            "title": r.title,
                            "date": r.report_date,
                            "page_number": ch.page_number,
                            "chunk_index": ch.chunk_index,
                            "source_version": ch.source_version,
                            "extraction_method": ch.extraction_method,
                            "embedding_model": ch.embedding_model,
                            "embedding_vector": ch.embedding_vector,
                            "verification_category": "OCR_EXTRACTED_UNVERIFIED",
                            "text": sanitize_untrusted_text(ch.chunk_text),
                        })

                event_rows = document_intelligence.current_events(db, patient_id, reports)
                event_rows.sort(key=lambda event: (event.event_start_date or "", event.id), reverse=True)
                for event in [row for row in event_rows if row.review_status != "REJECTED"][:30]:
                    base_ref = source_refs.get(f"RPT-{event.report_id}")
                    if base_ref is None:
                        continue
                    excerpt = sanitize_untrusted_text(event.source_excerpt)
                    ref_id = f"RPT-{event.report_id}-EVENT-{event.id}"
                    source_refs[ref_id] = base_ref.model_copy(update={
                        "source_ref_id": ref_id,
                        "source_date": event.event_start_date,
                        "page_number": event.source_page,
                        "excerpt": excerpt[:300],
                    })
                    status_label = (event.clinical_status or "DOCUMENTED").lower().replace("_", " ")
                    ev_stmt = f"Prior document entry ({status_label}, {event.event_start_date or 'undated'}): {excerpt}"[:400]
                    conditions_and_surgeries.append({
                        "statement": ev_stmt,
                        "source_ref_id": ref_id,
                        "verification_category": "OCR_EXTRACTED_UNVERIFIED",
                        "source_date": event.event_start_date,
                    })
                    low = excerpt.lower()
                    if any(k in low for k in ("bedbound", "mobility", "assistance", "wheelchair", "walker", "transfer", "functional", "caregiver", "positioning", "toileting", "feeding")):
                        functional_requirements.append({
                            "statement": ev_stmt,
                            "source_ref_id": ref_id,
                            "verification_category": "OCR_EXTRACTED_UNVERIFIED",
                            "source_date": event.event_start_date,
                        })
                    elif any(k in low for k in ("platelet", "hb", "hemoglobin", "wbc", "creatinine", "lab", "cbc", "blood", "x-ray", "xray", "mri", "ct ", "ultrasound", "ecg", "spo2", "bp ", "glucose", "/ul", "g/dl", "mg/dl")):
                        investigations.append({
                            "statement": ev_stmt,
                            "source_ref_id": ref_id,
                            "verification_category": "OCR_EXTRACTED_UNVERIFIED",
                            "source_date": event.event_start_date,
                        })
                    elif any(k in low for k in ("fracture", "injury", "fall", "hospital", "admit", "admission", "surgery", "emergency", "icu", "episode", "skin", "rash", "ulcer", "swelling")):
                        significant_events.append({
                            "statement": ev_stmt,
                            "source_ref_id": ref_id,
                            "verification_category": "OCR_EXTRACTED_UNVERIFIED",
                            "source_date": event.event_start_date,
                        })

            return {
                "consent_ai_summary": bool(patient.consent_ai_summary),
                "patient_profile": patient_profile,
                "allergies": allergies,
                "previous_emergencies": previous_emergencies,
                "conditions_and_surgeries": conditions_and_surgeries,
                "medications": medications,
                "functional_requirements": functional_requirements,
                "investigations": investigations,
                "significant_events": significant_events,
                "docs": docs,
                "stored_chunks": stored_chunks,
                "source_refs": source_refs,
                "allowed_report_ids": allowed_report_ids,
                "failed_reports_count": failed_reports_count,
                "purpose": purpose,
            }

        return await _in_db(work)

    async def save_structured_draft(
        self,
        *,
        task_id: int | None,
        case_id: int | None,
        patient_id: int,
        consultation_id: int | None,
        draft_type: str,
        synthesis: dict[str, Any],
        agent_trace: list[dict],
        created_by_user_id: int | None = None,
    ) -> dict[str, Any]:
        def work(db):
            now = utc_now()
            task = db.get(AiIntelligenceTask, task_id) if task_id else None
            if task:
                if task.task_status == "CANCELLED":
                    return {"cancelled": True}
                # Recheck principal / hospital access before publishing output!
                if task.requested_by_user_id and task.emergency_case_id:
                    req_user = db.get(User, task.requested_by_user_id)
                    c_obj = db.get(EmergencyCase, task.emergency_case_id)
                    if req_user and c_obj and req_user.role != "admin":
                        if req_user.role == "hospital" and task.recipient_hospital_id and c_obj.hospital_id != task.recipient_hospital_id:
                            if req_user.hospital_id != task.recipient_hospital_id:
                                task.task_status = "CANCELLED"
                                task.error_code = "ACCESS_REVOKED"
                                task.error_detail = "Hospital mismatch prior to draft publication."
                                task.completed_at = now
                                return {"cancelled": True}
                        elif not access_service.can_access_case(db, req_user, c_obj):
                            task.task_status = "CANCELLED"
                            task.error_code = "ACCESS_REVOKED"
                            task.error_detail = "Access was revoked prior to draft publication."
                            task.completed_at = now
                            return {"cancelled": True}
                if task.recipient_hospital_id and task.emergency_case_id:
                    c_obj = db.get(EmergencyCase, task.emergency_case_id)
                    if c_obj and c_obj.hospital_id != task.recipient_hospital_id:
                        if not emergency_sharing_service.get_active_hospital_grant(db, c_obj.id, task.recipient_hospital_id):
                            task.task_status = "CANCELLED"
                            task.error_code = "SHARING_GRANT_REVOKED"
                            task.error_detail = "Hospital pre-arrival sharing grant was revoked or expired."
                            task.completed_at = now
                            return {"cancelled": True}

            prev_q = db.query(AiContextDraft).filter(
                AiContextDraft.patient_id == patient_id,
                AiContextDraft.draft_type == draft_type,
                AiContextDraft.is_current == True,  # noqa: E712
            )
            if case_id is not None:
                prev_q = prev_q.filter(AiContextDraft.emergency_case_id == case_id)
            if consultation_id is not None:
                prev_q = prev_q.filter(AiContextDraft.consultation_request_id == consultation_id)
            prev_rows = prev_q.all()
            next_ver = max((r.version for r in prev_rows), default=0) + 1
            for r in prev_rows:
                r.is_current = False

            draft = AiContextDraft(
                emergency_case_id=case_id,
                patient_id=patient_id,
                consultation_request_id=consultation_id,
                task_id=task_id,
                version=next_ver,
                draft_type=draft_type,
                generation_mode=synthesis["generation_mode"],
                validation_status=synthesis["validation_status"],
                structured_content=synthesis["structured_content"],
                evidence_references=synthesis["evidence_references"],
                source_version_snapshot=synthesis.get("source_version_snapshot") or {},
                is_current=True,
                created_by_user_id=created_by_user_id,
                created_at=now,
            )
            db.add(draft)
            db.flush()

            if case_id is not None and draft_type in ("EMERGENCY_CONTEXT", "HANDOVER_BRIEF"):
                c = db.get(EmergencyCase, case_id)
                if c:
                    ops.log_event(
                        db,
                        case_id,
                        "AI_BRIEF_GENERATED",
                        f"Evidence-grounded context v{next_ver} saved ({synthesis['generation_mode']}, validation={synthesis['validation_status']}).",
                        "ai_info",
                    )

            if task:
                task.task_status = "COMPLETED"
                task.generation_mode = synthesis["generation_mode"]
                task.validation_status = synthesis["validation_status"]
                task.source_version_snapshot = synthesis.get("source_version_snapshot") or {}
                task.output_draft_id = draft.id
                task.agent_trace = agent_trace
                task.completed_at = now

            return {
                "draft_id": draft.id,
                "version": draft.version,
                "generation_mode": draft.generation_mode,
                "validation_status": draft.validation_status,
                "case_id": case_id,
            }

        res = await _in_db(work)
        if not res.get("cancelled") and case_id is not None:
            if draft_type in ("EMERGENCY_CONTEXT", "HANDOVER_BRIEF"):
                await self._set_case_ai_summary_compat(case_id, synthesis["compat_projection"])
            await self._emit(
                "SummaryGenerated",
                case_id,
                draft_id=res.get("draft_id"),
                version=res.get("version"),
                generation_mode=res.get("generation_mode"),
                draft=True,
            )
        return res

    async def _set_case_ai_summary_compat(self, case_id: int, summary_payload: dict[str, Any]) -> None:
        """Update compatibility projection without colliding with foreground EmergencyCase tx_version."""
        def _write():
            with SessionLocal() as db:
                ref = db.client.collection("emergency_cases").document(str(case_id))
                if ref.get().exists:
                    ref.set({"ai_summary": summary_payload}, merge=True)

        await asyncio.to_thread(_write)

    async def save_summary(self, case_id: int, brief: dict):
        """Legacy helper preserved for tests calling save_summary directly."""
        def work(db):
            c = db.get(EmergencyCase, case_id)
            if not c:
                return None
            ops.log_event(
                db,
                case_id,
                "AI_BRIEF_GENERATED",
                f"Evidence-backed draft brief generated ({brief.get('generated_by', 'unknown')}); unverified until clinician review.",
                "ai_info",
            )
            return brief.get("generated_by")

        generated_by = await _in_db(work)
        if generated_by is not None:
            await self._set_case_ai_summary_compat(case_id, brief)
            await self._emit("SummaryGenerated", case_id, generated_by=generated_by, draft=True)

    async def load_hospital_readiness(self, hospital_id: int, case_id: int | None = None) -> dict[str, Any]:
        def work(db):
            h = db.get(Hospital, hospital_id)
            if not h:
                return {"found": False, "hospital_id": hospital_id}
            caps = (
                db.query(HospitalCapability)
                .filter(HospitalCapability.hospital_id == h.id, HospitalCapability.verification_status == "VERIFIED")
                .all()
            )
            depts = (
                db.query(HospitalDepartment)
                .filter(HospitalDepartment.hospital_id == h.id, HospitalDepartment.operational_status == "ACTIVE")
                .all()
            )
            resources = db.query(HospitalResource).filter(HospitalResource.hospital_id == h.id).all()
            res_list = []
            fresh_count = 0
            stale_count = 0
            for r in resources:
                holds = resource_service.get_active_reserved_holds(db, r.id)
                usable = resource_service.calculate_usable_capacity(r, holds)
                freshness = resource_service.calculate_freshness(r)
                if freshness == "FRESH" and usable > 0 and r.operational_status == "ACTIVE":
                    fresh_count += 1
                elif freshness == "STALE":
                    stale_count += 1
                res_list.append({
                    "resource_type": r.resource_type,
                    "staffed_capacity": r.staffed_capacity,
                    "usable_capacity": usable,
                    "active_holds": holds,
                    "operational_status": r.operational_status,
                    "freshness_status": freshness,
                    "last_verified_at": r.last_verified_at.isoformat() if r.last_verified_at else None,
                })

            available_units = (
                db.query(PhysicalResourceUnit)
                .filter(
                    PhysicalResourceUnit.hospital_id == h.id,
                    PhysicalResourceUnit.operational_status == "OPERATIONAL",
                    PhysicalResourceUnit.allocation_state == "UNALLOCATED",
                )
                .count()
            )
            on_duty_docs = (
                db.query(DoctorOperationalStatus)
                .filter(
                    DoctorOperationalStatus.hospital_id == h.id,
                    DoctorOperationalStatus.availability_status.in_(["AVAILABLE", "ON_CALL"]),
                )
                .count()
            )
            ref_status = None
            has_reservation = False
            if case_id is not None:
                rf = (
                    db.query(ReferralRequest)
                    .filter(ReferralRequest.emergency_case_id == case_id, ReferralRequest.hospital_id == h.id)
                    .order_by(ReferralRequest.created_at.desc())
                    .first()
                )
                if rf:
                    ref_status = rf.status
                    has_reservation = any(rv.reservation_status in ("HELD", "CONFIRMED", "CONSUMED") for rv in (rf.reservations or []))

            return {
                "found": True,
                "hospital_id": h.id,
                "hospital_name": h.name,
                "is_verified_and_active": h.status == "VERIFIED" and getattr(h, "operational_status", "ACTIVE") == "ACTIVE",
                "verification_status": h.status,
                "operational_status": getattr(h, "operational_status", "ACTIVE"),
                "readiness_summary": "FRESH" if fresh_count > 0 else ("STALE" if stale_count > 0 else "UNKNOWN"),
                "active_departments": [d.department_name for d in depts],
                "verified_capabilities": [c.capability_code for c in caps],
                "resources": res_list,
                "physical_units_unallocated": available_units,
                "doctors_available_or_on_call": on_duty_docs,
                "referral_request_status": ref_status,
                "has_confirmed_reservation": has_reservation,
                "read_only_notice": "Read-only operational readiness snapshot from verified hospital records; does not promise or reserve care.",
            }

        return await _in_db(work)

    async def load_clinical_packet_context(self, case_id: int, consultation_id: int | None = None) -> dict[str, Any]:
        def work(db):
            enc = (
                db.query(PatientEncounter)
                .filter(PatientEncounter.emergency_case_id == case_id, PatientEncounter.encounter_status != "CANCELLED")
                .order_by(PatientEncounter.created_at.desc())
                .first()
            )
            loc_info = None
            signed_assessments = []
            if enc:
                bed = db.get(PhysicalResourceUnit, enc.current_bed_id) if enc.current_bed_id else None
                loc_info = {
                    "encounter_id": enc.id,
                    "encounter_reference": enc.encounter_reference,
                    "encounter_status": enc.encounter_status,
                    "bed_code": bed.unit_code if bed else None,
                    "bed_name": bed.unit_name if bed else None,
                }
                rows = (
                    db.query(ClinicalAssessment)
                    .filter(
                        ClinicalAssessment.patient_encounter_id == enc.id,
                        ClinicalAssessment.assessment_status == "SIGNED",
                    )
                    .order_by(ClinicalAssessment.signed_at.asc())
                    .all()
                )
                for ca in rows:
                    signed_assessments.append({
                        "assessment_id": ca.id,
                        "source_ref_id": f"ASM-{ca.id}",
                        "author_name": ca.author_doctor.user.full_name if ca.author_doctor and ca.author_doctor.user else None,
                        "assessment_type": ca.assessment_type,
                        "presenting_complaint": ca.presenting_complaint,
                        "examination_observations": ca.examination_observations,
                        "documented_vitals": ca.documented_vitals,
                        "clinician_findings": ca.clinician_findings,
                        "clinician_recorded_priority": ca.clinician_recorded_priority,
                        "signed_at": ca.signed_at.isoformat() if ca.signed_at else None,
                    })

            consult_dict = None
            if consultation_id is not None:
                cr = db.get(SpecialistConsultationRequest, consultation_id)
                if cr:
                    consult_dict = {
                        "consultation_id": cr.id,
                        "requesting_doctor_id": cr.requesting_doctor_id,
                        "assigned_doctor_id": cr.assigned_doctor_id,
                        "requested_specialty": cr.requested_specialty,
                        "clinician_recorded_urgency": cr.clinician_recorded_urgency,
                        "clinical_reason": cr.clinical_reason,
                        "handover_notes": cr.handover_notes,
                        "status": cr.request_status,
                        "transfer_of_primary_care": cr.transfer_of_primary_care,
                    }

            return {
                "encounter_location": loc_info,
                "signed_assessments": signed_assessments,
                "consultation": consult_dict,
            }

        return await _in_db(work)

    async def dispatch_verified_notification(
        self,
        event_type: str,
        *,
        case_id: int | None = None,
        recipient_user_ids: list[int] | None = None,
        title: str,
        body: str,
        idempotency_key: str | None = None,
    ) -> dict[str, Any]:
        clean_recipients = sorted({int(uid) for uid in (recipient_user_ids or []) if uid})
        if not clean_recipients:
            return {"created_count": 0}

        def work(db):
            now = utc_now()
            created_ids = []
            for uid in clean_recipients:
                u = db.get(User, uid)
                if not u:
                    continue
                if idempotency_key:
                    dedup_key = f"{idempotency_key}:{uid}"
                    existing = (
                        db.query(Notification.id)
                        .filter(Notification.user_id == uid, Notification.channel == f"in_app:{dedup_key}")
                        .first()
                    )
                    if existing:
                        continue
                    channel_val = f"in_app:{dedup_key}"
                else:
                    channel_val = "in_app"
                notif = Notification(
                    user_id=uid,
                    case_id=case_id,
                    title=title[:140],
                    body=body[:500],
                    channel=channel_val[:40],
                    created_at=now,
                )
                db.add(notif)
                db.flush()
                created_ids.append(notif.id)
            return {"created_count": len(created_ids), "notification_ids": created_ids}

        res = await _in_db(work)
        if res.get("created_count", 0) > 0:
            await hub.emit(event_type, {"recipient_user_ids": clean_recipients, "case_id": case_id}, notification_ids=res["notification_ids"])
        return res
