"""Prescription Record Management Service (Prompt 04).

Safely documents existing prescriptions, source documents, clinical facts, or
verified medication reconciliations without generating, prescribing, or modifying
clinician-verified dosage instructions.
"""
from datetime import datetime, timezone
from fastapi import HTTPException, status
from ..db import FirestoreSession as Session

from ..events import hub
from ..models import (
    MedicalReport,
    MedicationReconciliation,
    MedicationReminderSchedule,
    Patient,
    PatientClinicalFact,
    PrescriptionRecord,
    User,
)
from . import access_service, runner


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _emit_prescription_event(event: str, rx: PrescriptionRecord) -> None:
    try:
        runner.spawn(
            hub.emit(
                event,
                {
                    "patient_id": rx.patient_id,
                    "prescription_id": rx.id,
                    "required_scope": "PRESCRIPTION_READ",
                },
                status=rx.status,
                verification_status=rx.verification_status,
            )
        )
    except Exception:
        pass


def serialize_prescription(rx: PrescriptionRecord) -> dict:
    return {
        "id": rx.id,
        "patient_id": rx.patient_id,
        "source_report_id": rx.source_report_id,
        "medication_reconciliation_id": rx.medication_reconciliation_id,
        "medication_clinical_fact_id": rx.medication_clinical_fact_id,
        "recorded_by_user_id": rx.recorded_by_user_id,
        "recorded_by_name": rx.recorded_by.full_name if rx.recorded_by else None,
        "medication_name": rx.medication_name,
        "dosage": rx.dosage,
        "frequency": rx.frequency,
        "route": rx.route,
        "instructions": rx.instructions,
        "prescribing_clinician_name": rx.prescribing_clinician_name,
        "prescription_date": rx.prescription_date,
        "source_type": rx.source_type,
        "verification_status": rx.verification_status,
        "status": rx.status,
        "review_required": rx.review_required,
        "notes": rx.notes,
        "created_at": rx.created_at,
        "updated_at": rx.updated_at,
        "archived_at": rx.archived_at,
    }


def flag_obsolete_prescriptions_and_reminders(
    db: Session,
    patient_id: int,
    *,
    prescription_id: int | None = None,
    clinical_fact_id: int | None = None,
    medication_name: str | None = None,
    reason: str = "Source medication instruction stopped or updated",
) -> int:
    """Flags linked PrescriptionRecord and MedicationReminderSchedule rows for review and pauses active obsolete schedules."""
    flagged = 0
    if clinical_fact_id is not None:
        rxs = (
            db.query(PrescriptionRecord)
            .filter(
                PrescriptionRecord.patient_id == patient_id,
                PrescriptionRecord.medication_clinical_fact_id == clinical_fact_id,
                PrescriptionRecord.status == "ACTIVE",
            )
            .all()
        )
        for r in rxs:
            r.review_required = True
            flagged += 1

    q = db.query(MedicationReminderSchedule).filter(
        MedicationReminderSchedule.patient_id == patient_id,
        MedicationReminderSchedule.status == "ACTIVE",
    )
    if prescription_id is not None:
        q = q.filter(MedicationReminderSchedule.prescription_record_id == prescription_id)
    elif clinical_fact_id is not None:
        q = q.filter(MedicationReminderSchedule.medication_clinical_fact_id == clinical_fact_id)
    elif medication_name:
        q = q.filter(MedicationReminderSchedule.medication_name.ilike(medication_name.strip()))
    else:
        return flagged

    for sched in q.all():
        sched.review_flagged = True
        sched.review_reason = reason[:255]
        sched.status = "PAUSED"
        sched.updated_at = utc_now()
        flagged += 1
    return flagged


def list_prescriptions(
    db: Session,
    user: User,
    patient_id: int,
    *,
    include_archived: bool = False,
) -> list[PrescriptionRecord]:
    p = db.get(Patient, patient_id)
    if not p:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Patient profile not found")
    access_service.require_patient_scope(db, user, patient_id, "PRESCRIPTION_READ")

    q = db.query(PrescriptionRecord).filter(PrescriptionRecord.patient_id == patient_id)
    if not include_archived:
        q = q.filter(PrescriptionRecord.status != "ARCHIVED")
    return q.order_by(PrescriptionRecord.created_at.desc()).all()


def create_prescription(
    db: Session,
    user: User,
    patient_id: int,
    *,
    medication_name: str,
    dosage: str | None = None,
    frequency: str | None = None,
    route: str | None = None,
    instructions: str | None = None,
    prescribing_clinician_name: str | None = None,
    prescription_date: str | None = None,
    source_report_id: int | None = None,
    medication_reconciliation_id: int | None = None,
    medication_clinical_fact_id: int | None = None,
    notes: str | None = None,
) -> PrescriptionRecord:
    p = db.get(Patient, patient_id)
    if not p:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Patient profile not found")
    access_service.require_patient_scope(db, user, patient_id, "PRESCRIPTION_MANAGE")

    is_caregiver = p.user_id != user.id
    source_type = "CAREGIVER_REPORTED" if is_caregiver else "PATIENT_REPORTED"
    verification_status = "UNVERIFIED"
    review_required = False

    if source_report_id is not None:
        rep = db.get(MedicalReport, source_report_id)
        if not rep or rep.patient_id != patient_id:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "Source report must belong to the selected patient")
        source_type = "DOCUMENT_UPLOADED"

    if medication_clinical_fact_id is not None:
        fact = db.get(PatientClinicalFact, medication_clinical_fact_id)
        if not fact or fact.patient_id != patient_id:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "Linked clinical fact must belong to the selected patient")
        if source_type in ("PATIENT_REPORTED", "CAREGIVER_REPORTED"):
            source_type = "CLINICAL_FACT_LINKED"
        if fact.clinical_status != "ACTIVE":
            review_required = True

    if medication_reconciliation_id is not None:
        med_rec = db.get(MedicationReconciliation, medication_reconciliation_id)
        if not med_rec or med_rec.patient_id != patient_id:
            raise HTTPException(
                status.HTTP_400_BAD_REQUEST,
                "Linked medication reconciliation must belong to the selected patient",
            )
        source_type = "MED_RECONCILIATION_LINKED"
        if med_rec.verification_status == "CLINICIAN_VERIFIED":
            # Retain clinician-verified provenance only when backed directly by an approved clinical record
            verification_status = "CLINICIAN_VERIFIED"
        if med_rec.reconciliation_status in ("STOP", "CHANGE"):
            review_required = True

    now = utc_now()
    rx = PrescriptionRecord(
        patient_id=patient_id,
        source_report_id=source_report_id,
        medication_reconciliation_id=medication_reconciliation_id,
        medication_clinical_fact_id=medication_clinical_fact_id,
        recorded_by_user_id=user.id,
        medication_name=medication_name.strip(),
        dosage=dosage.strip() if dosage else None,
        frequency=frequency.strip() if frequency else None,
        route=route.strip() if route else None,
        instructions=instructions.strip() if instructions else None,
        prescribing_clinician_name=prescribing_clinician_name.strip() if prescribing_clinician_name else None,
        prescription_date=prescription_date,
        source_type=source_type,
        verification_status=verification_status,
        status="ACTIVE",
        review_required=review_required,
        notes=notes.strip() if notes else None,
        created_at=now,
        updated_at=now,
    )
    db.add(rx)
    db.flush()
    access_service.log_access_audit(
        db,
        user.id,
        "PRESCRIPTION_RECORDED",
        patient_id=patient_id,
        permission_scope="PRESCRIPTION_MANAGE",
        outcome="RECORDED",
        entity_type="prescription_record",
        entity_id=rx.id,
        detail=f"Recorded {rx.source_type} prescription reference ({rx.verification_status})",
    )
    db.commit()
    db.refresh(rx)
    _emit_prescription_event("PRESCRIPTION_RECORDED", rx)
    return rx


def update_prescription(
    db: Session,
    user: User,
    prescription_id: int,
    *,
    status_val: str | None = None,
    instructions: str | None = None,
    notes: str | None = None,
    dosage: str | None = None,
    frequency: str | None = None,
) -> PrescriptionRecord:
    rx = db.get(PrescriptionRecord, prescription_id)
    if not rx:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Prescription record not found")
    access_service.require_patient_scope(db, user, rx.patient_id, "PRESCRIPTION_MANAGE")

    # Safety: patients/caregivers may NEVER mutate clinician-verified dosage or frequency
    if rx.verification_status == "CLINICIAN_VERIFIED" and (dosage is not None or frequency is not None):
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            "Cannot modify dosage or frequency of a clinician-verified prescription record",
        )

    now = utc_now()
    if dosage is not None:
        rx.dosage = dosage.strip() or None
    if frequency is not None:
        rx.frequency = frequency.strip() or None
    if instructions is not None:
        rx.instructions = instructions.strip() or None
    if notes is not None:
        rx.notes = notes.strip() or None

    if status_val is not None:
        rx.status = status_val
        if status_val == "ARCHIVED":
            rx.archived_at = now
        if status_val in ("STOPPED", "REPLACED", "ARCHIVED"):
            flag_obsolete_prescriptions_and_reminders(
                db,
                rx.patient_id,
                prescription_id=rx.id,
                reason=f"Linked prescription marked {status_val}",
            )

    rx.updated_at = now
    db.commit()
    db.refresh(rx)
    _emit_prescription_event("PRESCRIPTION_UPDATED", rx)
    return rx
