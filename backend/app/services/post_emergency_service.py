"""Post-Emergency Continuity, Outcomes, Discharges & Longitudinal Follow-Up Service (Prompt 10).

Core Healthcare Principle:
- Move Information Before the Patient, Not After.
- Clinical Safety: AI never diagnoses, prescribes, or independently changes medications.
- All discharge summaries, medication reconciliations, outcome verifications, and clinical
  follow-up completions require explicit, auditable physician verification.
- Separates emergency dispatch closure (EmergencyCase), hospital inpatient encounter lifecycle
  (PatientEncounter), physical bed allocation & turnaround (ResourceAllocation), clinical
  documentation (DischargeSummary), and longitudinal family care continuity.
"""
from datetime import datetime, timezone
import logging
import re

from fastapi import HTTPException, status
from ..sqlalchemy_compat import func
from ..sqlalchemy_compat import IntegrityError
from ..db import FirestoreSession as Session

from ..events import hub
from ..models import (
    ActivityLog,
    AiContextDraft,
    ClinicalAssessment,
    ClinicalProvenance,
    DischargeSummary,
    Doctor,
    EmergencyCase,
    EmergencyIncidentReport,
    EmergencyOutcome,
    FollowUpPlan,
    Hospital,
    HospitalDepartment,
    MedicalReport,
    MedicationReconciliation,
    MedicationReminderOccurrence,
    MedicationReminderSchedule,
    Notification,
    Patient,
    PatientAccessGrant,
    PatientClinicalFact,
    PatientEncounter,
    PatientMovementHistory,
    PrescriptionRecord,
    ReferralRequest,
    ResourceAllocation,
    ResourceReservation,
    User,
)
from ..schemas import (
    AllocationReleaseIn,
    DischargeSummaryApproveIn,
    DischargeSummaryGenerateIn,
    DischargeSummaryRejectIn,
    EmergencyOutcomeAmend,
    EmergencyOutcomeCreate,
    FollowUpPlanCreate,
    FollowUpPlanUpdateIn,
    MedicationReconciliationCreate,
    MedicationReconciliationVerifyIn,
)
from . import (
    access_service,
    institution_access_service,
    resource_allocation_service,
    resource_service,
    runner,
)

logger = logging.getLogger("lifeline.post_emergency_service")


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def broadcast_post_emergency_event(event_type: str, case: EmergencyCase, extra: dict | None = None) -> None:
    """Broadcast scoped post-emergency lifecycle events across the WebSocket event hub."""
    try:
        info = {
            "case_id": case.id,
            "patient_id": case.patient_id,
            "hospital_id": case.hospital_id,
            "doctor_id": case.doctor_id,
            "status": case.status,
        }
        runner.spawn(hub.emit(event_type, info, **(extra or {})))
    except Exception as exc:  # pragma: no cover
        logger.warning("Failed to broadcast WebSocket event %s: %s", event_type, exc)


NON_DIAGNOSTIC_DISCHARGE_DISCLAIMER = (
    "EVIDENCE-GROUNDED POST-EMERGENCY CLINICAL CONTINUITY RECORD. "
    "This draft synthesizes authorized treating hospital records, field reports, and documented physician observations. "
    "It does NOT contain autonomous AI diagnoses, automated prescription changes, or unverified claims. "
    "All medical conclusions, medication modifications, and discharge instructions require explicit treating physician review and sign-off."
)


# ==============================================================================
# Shared Security, Provenance, Invalidation & Encounter Helpers
# ==============================================================================


def _get_case_or_404(db: Session, case_id: int) -> EmergencyCase:
    case = db.get(EmergencyCase, case_id)
    if not case:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Emergency case not found")
    return case


def _authorize_clinical_write(
    db: Session,
    user: User,
    case: EmergencyCase,
    *,
    require_physician: bool = False,
    hospital_permission: str = "ENCOUNTER_OPERATIONAL_READ",
) -> tuple[int, bool, Doctor | None]:
    """Enforces non-admin, case-scoped institutional & clinical RBAC.

    Returns (resolved_hospital_id, is_verified_physician, doctor_obj).
    """
    if user.role == "admin":
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            "System administrators cannot author, sign off, or modify clinical post-emergency records.",
        )

    if user.role not in ("doctor", "hospital"):
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            "Access denied: Only authorized hospital or treating clinical staff may perform this action.",
        )

    if not access_service.can_access_case(db, user, case):
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            "Access denied: You are not assigned to or authorized for this emergency case.",
        )

    if user.role == "doctor":
        doc = institution_access_service.require_doctor_clinical_authority(db, user)
        if case.hospital_id and doc.hospital_id != case.hospital_id:
            # Allow only if explicitly authorized via case grant/consultation & active hospital
            if not access_service.has_active_case_grant(db, user, case.id):
                raise HTTPException(
                    status.HTTP_403_FORBIDDEN,
                    "Cross-hospital clinical write denied: Physician does not belong to the treating hospital.",
                )
        resolved_hid = case.hospital_id or doc.hospital_id
        return resolved_hid, True, doc

    if require_physician:
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            "Clinical authority required: Only verified licensed physicians may verify, approve, or clinically amend records.",
        )

    _, hosp = institution_access_service.require_hospital_permission(db, user, hospital_permission)
    if case.hospital_id and hosp.id != case.hospital_id:
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            "Cross-hospital access denied: Staff cannot document records for another hospital's case.",
        )
    return (case.hospital_id or hosp.id), False, None


def _active_case_encounter(db: Session, case_id: int, explicit_encounter_id: int | None = None) -> PatientEncounter | None:
    if explicit_encounter_id is not None:
        enc = db.get(PatientEncounter, explicit_encounter_id)
        if not enc or enc.emergency_case_id != case_id:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "Encounter does not belong to the target emergency case.")
        return enc
    return (
        db.query(PatientEncounter)
        .filter(
            PatientEncounter.emergency_case_id == case_id,
            PatientEncounter.encounter_status != "CANCELLED",
        )
        .order_by(PatientEncounter.id.desc())
        .first()
    )


def _log_case_event(db: Session, case_id: int, user: User, event: str, detail: str) -> None:
    db.add(ActivityLog(case_id=case_id, event=event, detail=detail, actor=f"{user.role}:{user.id}"))


def _invalidate_case_ai_drafts(db: Session, case: EmergencyCase, reason: str) -> None:
    """Marks dependent active AI context drafts stale after verified post-emergency clinical updates."""
    now = utc_now()
    drafts = (
        db.query(AiContextDraft)
        .filter(
            AiContextDraft.patient_id == case.patient_id,
            AiContextDraft.is_current == True,  # noqa: E712
        )
        .all()
    )
    for d in drafts:
        d.is_current = False
        d.invalidated_at = now
        d.invalidation_reason = reason[:500]


def _emit_scoped_patient_notifications(
    db: Session,
    patient_id: int,
    *,
    case_id: int | None,
    entity_type: str,
    entity_id: int,
    title: str,
    message: str,
    required_scope: str,
    dedupe_prefix: str,
) -> int:
    """Delivers deduplicated in-app notifications strictly to the patient owner and explicitly authorized caregivers."""
    patient = db.get(Patient, patient_id)
    if not patient:
        return 0
    recipient_ids: set[int] = set()
    if patient.user_id:
        recipient_ids.add(patient.user_id)

    now = utc_now()
    grants = (
        db.query(PatientAccessGrant)
        .filter(
            PatientAccessGrant.patient_id == patient_id,
            PatientAccessGrant.scope == required_scope,
            PatientAccessGrant.status == "ACTIVE",
        )
        .all()
    )
    for g in grants:
        if g.valid_until is None or g.valid_until > now:
            recipient_ids.add(g.grantee_user_id)

    created = 0
    for uid in recipient_ids:
        dkey = f"{dedupe_prefix}:u{uid}"
        exists = db.query(Notification.id).filter(Notification.dedupe_key == dkey).first()
        if exists:
            continue
        db.add(
            Notification(
                user_id=uid,
                case_id=case_id,
                patient_id=patient_id,
                entity_type=entity_type,
                entity_id=entity_id,
                dedupe_key=dkey,
                title=title[:160],
                message=message,
                channel="dashboard",
                is_read=False,
                created_at=now,
            )
        )
        created += 1
    return created


def _transition_encounter_on_outcome(
    db: Session,
    *,
    case: EmergencyCase,
    encounter: PatientEncounter | None,
    disposition: str,
    admitted_department: str | None,
    transferred_to_facility: str | None,
    actor_user: User,
    doctor_obj: Doctor | None,
    now: datetime,
    confirm_physical_departure: bool | None = None,
) -> None:
    """Separates emergency dispatch completion from inpatient encounter & bed occupancy."""
    if not encounter:
        return

    if disposition == "ADMITTED":
        if encounter.encounter_status in ("EXPECTED", "ARRIVED", "REGISTERED", "ACTIVE", "WAITLISTED", "OBSERVATION"):
            encounter.encounter_status = "ADMITTED"
        encounter.updated_at = now
        db.add(
            PatientMovementHistory(
                hospital_id=encounter.hospital_id,
                patient_encounter_id=encounter.id,
                from_department_id=encounter.current_department_id,
                to_department_id=encounter.current_department_id,
                from_ward_id=encounter.current_ward_id,
                to_ward_id=encounter.current_ward_id,
                from_room_id=encounter.current_room_id,
                to_room_id=encounter.current_room_id,
                from_bed_id=encounter.current_bed_id,
                to_bed_id=encounter.current_bed_id,
                movement_reason=f"Emergency outcome ADMITTED ({admitted_department or 'Inpatient Ward'}); inpatient bed occupancy preserved.",
                authorized_by_doctor_user_id=actor_user.id if doctor_obj else None,
                recorded_by_user_id=actor_user.id,
                moved_at=now,
            )
        )
        return

    # Section 13D: Planned TRANSFERRED outcomes must NOT release occupied beds until actual physical departure
    # (`confirm_physical_departure=True` with receiving facility documented) occurs.
    if disposition == "TRANSFERRED" and confirm_physical_departure is not True:
        encounter.updated_at = now
        db.add(
            PatientMovementHistory(
                hospital_id=encounter.hospital_id,
                patient_encounter_id=encounter.id,
                from_department_id=encounter.current_department_id,
                to_department_id=encounter.current_department_id,
                from_ward_id=encounter.current_ward_id,
                to_ward_id=encounter.current_ward_id,
                from_room_id=encounter.current_room_id,
                to_room_id=encounter.current_room_id,
                from_bed_id=encounter.current_bed_id,
                to_bed_id=encounter.current_bed_id,
                movement_reason=(
                    f"Transfer planned/documented ({transferred_to_facility or 'destination pending'}); "
                    "physical bed occupancy preserved awaiting confirmed departure."
                )[:255],
                authorized_by_doctor_user_id=actor_user.id if doctor_obj else None,
                recorded_by_user_id=actor_user.id,
                moved_at=now,
            )
        )
        return

    if disposition in ("DISCHARGED", "TRANSFERRED", "DECEASED", "LEFT_AGAINST_ADVICE"):
        if disposition == "TRANSFERRED" and not (transferred_to_facility and transferred_to_facility.strip()):
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_ENTITY,
                "Receiving facility name is required when confirming physical transfer departure.",
            )
        if confirm_physical_departure is False:
            return
        target_enc_status = "TRANSFERRED" if disposition == "TRANSFERRED" else "DISCHARGED"
        encounter.encounter_status = target_enc_status
        encounter.discharge_at = encounter.discharge_at or now
        encounter.closed_at = encounter.closed_at or now
        encounter.updated_at = now

        # Explicitly release active bed allocation -> CLEANING turnaround (never leave stale OCCUPIED beds on discharge)
        active_allocs = (
            db.query(ResourceAllocation)
            .filter(
                ResourceAllocation.patient_encounter_id == encounter.id,
                ResourceAllocation.allocation_status.in_(["HELD", "RESERVED", "OCCUPIED"]),
            )
            .all()
        )
        hosp = db.get(Hospital, encounter.hospital_id)
        for alloc in active_allocs:
            was_occupied = alloc.allocation_status == "OCCUPIED"
            if hosp:
                resource_allocation_service.release_allocation(
                    db,
                    hospital=hosp,
                    allocation_id=alloc.id,
                    actor_user=actor_user,
                    payload=AllocationReleaseIn(
                        release_reason=f"Encounter {target_enc_status} ({disposition})",
                        mark_cleaning=was_occupied,
                        notes=transferred_to_facility or f"Outcome documented by {actor_user.full_name}",
                    ),
                )

        db.add(
            PatientMovementHistory(
                hospital_id=encounter.hospital_id,
                patient_encounter_id=encounter.id,
                from_department_id=encounter.current_department_id,
                to_department_id=None,
                from_ward_id=encounter.current_ward_id,
                to_ward_id=None,
                from_room_id=encounter.current_room_id,
                to_room_id=None,
                from_bed_id=encounter.current_bed_id,
                to_bed_id=None,
                movement_reason=(
                    f"Encounter {target_enc_status}"
                    + (f" to {transferred_to_facility}" if transferred_to_facility else "")
                )[:255],
                authorized_by_doctor_user_id=actor_user.id if doctor_obj else None,
                recorded_by_user_id=actor_user.id,
                moved_at=now,
            )
        )


def _release_unconsumed_holds(db: Session, case_id: int, reason: str) -> None:
    case_ref_ids = [
        r.id
        for r in db.query(ReferralRequest)
        .filter(ReferralRequest.emergency_case_id == case_id)
        .all()
    ]
    holds = (
        db.query(ResourceReservation)
        .filter(
            ResourceReservation.referral_request_id.in_(case_ref_ids),
            ResourceReservation.reservation_status.in_(["HELD", "CONFIRMED"]),
        )
        .all()
        if case_ref_ids
        else []
    )
    for resv in holds:
        resource_service.release_reservation(db, resv.id, reason=reason, commit=False)


# ==============================================================================
# 1. Emergency Outcome Recording, Physician Verification & Amendment
# ==============================================================================


def record_emergency_outcome(
    db: Session,
    case_id: int,
    user: User,
    data: EmergencyOutcomeCreate,
) -> EmergencyOutcome:
    case = _get_case_or_404(db, case_id)

    if data.idempotency_key:
        existing_idem = (
            db.query(EmergencyOutcome)
            .filter(EmergencyOutcome.idempotency_key == data.idempotency_key)
            .first()
        )
        if existing_idem:
            if existing_idem.emergency_case_id != case_id:
                raise HTTPException(status.HTTP_409_CONFLICT, "Idempotency key belongs to a different case.")
            return existing_idem

    resolved_hid, is_physician, doctor_obj = _authorize_clinical_write(
        db, user, case, require_physician=False, hospital_permission="ENCOUNTER_OPERATIONAL_READ"
    )
    if case.hospital_id is None:
        case.hospital_id = resolved_hid

    encounter = _active_case_encounter(db, case_id, data.encounter_id)

    # Disallow duplicate initial outcome unless amending
    existing_active = (
        db.query(EmergencyOutcome)
        .filter(
            EmergencyOutcome.emergency_case_id == case_id,
            EmergencyOutcome.verification_status != "SUPERSEDED",
        )
        .first()
    )
    if existing_active:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "An active emergency outcome already exists for this case. Use outcome amendment instead.",
        )

    now = utc_now()
    outcome_at = data.outcome_at or now
    verification_status = "CLINICIAN_VERIFIED" if is_physician else "REVIEWED"

    # Build source references if encounter/case records exist
    src_refs = []
    if encounter:
        src_refs.append({"source_type": "PATIENT_ENCOUNTER", "source_id": encounter.id, "ref": encounter.encounter_reference})
    case_enc_ids = [
        enc.id
        for enc in db.query(PatientEncounter)
        .filter(PatientEncounter.emergency_case_id == case_id)
        .all()
    ]
    for a in (
        db.query(ClinicalAssessment)
        .filter(
            ClinicalAssessment.patient_encounter_id.in_(case_enc_ids),
            ClinicalAssessment.assessment_status == "SIGNED",
        )
        .all()
        if case_enc_ids
        else []
    ):
        src_refs.append({"source_type": "CLINICAL_ASSESSMENT", "source_id": a.id})

    outcome = EmergencyOutcome(
        emergency_case_id=case_id,
        encounter_id=encounter.id if encounter else None,
        patient_id=case.patient_id,
        hospital_id=resolved_hid,
        disposition=data.disposition,
        disposition_notes=data.disposition_notes,
        admitted_department=data.admitted_department.strip() if data.admitted_department else None,
        transferred_to_facility=data.transferred_to_facility.strip() if data.transferred_to_facility else None,
        outcome_at=outcome_at,
        verification_status=verification_status,
        recorded_by_user_id=user.id,
        verified_by_user_id=user.id if is_physician else None,
        verified_at=now if is_physician else None,
        version=1,
        source_references=src_refs,
        idempotency_key=data.idempotency_key,
        created_at=now,
        updated_at=now,
    )
    db.add(outcome)
    db.flush()

    # Emergency dispatch leg concludes cleanly while encounter + bed lifecycle obeys disposition rules
    if case.status not in ("CANCELLED", "DECLINED"):
        case.status = "COMPLETED"
        case.completed_at = case.completed_at or now
        case.updated_at = now

    _release_unconsumed_holds(db, case_id, f"Emergency coordination closed ({data.disposition})")
    _transition_encounter_on_outcome(
        db,
        case=case,
        encounter=encounter,
        disposition=data.disposition,
        admitted_department=data.admitted_department,
        transferred_to_facility=data.transferred_to_facility,
        actor_user=user,
        doctor_obj=doctor_obj,
        now=now,
        confirm_physical_departure=data.confirm_physical_departure,
    )

    if is_physician:
        _invalidate_case_ai_drafts(db, case, f"Verified emergency outcome documented ({data.disposition})")

    _log_case_event(
        db,
        case_id,
        user,
        "EmergencyOutcomeRecorded",
        f"Outcome recorded: {data.disposition} (status: {verification_status}). {data.disposition_notes or ''}".strip(),
    )
    _emit_scoped_patient_notifications(
        db,
        case.patient_id,
        case_id=case.id,
        entity_type="EMERGENCY_OUTCOME",
        entity_id=outcome.id,
        title=f"Emergency Disposition: {data.disposition}",
        message=(
            f"Episode #{case.id} disposition recorded as {data.disposition}"
            + (" (verified by physician)." if is_physician else " (awaiting physician sign-off).")
        ),
        required_scope="CARE_CONTINUITY_READ",
        dedupe_prefix=f"outcome:{outcome.id}:v{outcome.version}",
    )
    db.commit()
    db.refresh(outcome)

    broadcast_post_emergency_event(
        "EMERGENCY_OUTCOME_RECORDED",
        case,
        {"outcome_id": outcome.id, "disposition": outcome.disposition, "verification_status": verification_status},
    )
    return outcome


def verify_emergency_outcome(
    db: Session,
    case_id: int,
    outcome_id: int,
    doctor_user: User,
    verification_notes: str | None = None,
    confirm_physical_departure: bool | None = None,
) -> EmergencyOutcome:
    """Explicit attending physician verification gate for outcomes documented by non-physician hospital staff."""
    case = _get_case_or_404(db, case_id)
    _, _, doctor_obj = _authorize_clinical_write(db, doctor_user, case, require_physician=True)

    outcome = db.get(EmergencyOutcome, outcome_id)
    if not outcome or outcome.emergency_case_id != case_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Emergency outcome not found for this case.")
    if outcome.verification_status == "SUPERSEDED":
        raise HTTPException(status.HTTP_409_CONFLICT, "Cannot verify a superseded outcome version.")

    now = utc_now()
    outcome.verification_status = "CLINICIAN_VERIFIED"
    outcome.verified_by_user_id = doctor_user.id
    outcome.verified_at = now
    if verification_notes:
        outcome.disposition_notes = (
            f"{outcome.disposition_notes or ''}\n[Physician Verification Note]: {verification_notes.strip()}".strip()
        )
    outcome.updated_at = now

    if confirm_physical_departure is True and outcome.encounter_id:
        enc = db.get(PatientEncounter, outcome.encounter_id)
        _transition_encounter_on_outcome(
            db,
            case=case,
            encounter=enc,
            disposition=outcome.disposition,
            admitted_department=outcome.admitted_department,
            transferred_to_facility=outcome.transferred_to_facility,
            actor_user=doctor_user,
            doctor_obj=doctor_obj,
            now=now,
            confirm_physical_departure=True,
        )
    _invalidate_case_ai_drafts(db, case, f"Emergency outcome v{outcome.version} clinically verified")

    _log_case_event(
        db,
        case_id,
        doctor_user,
        "EmergencyOutcomeVerified",
        f"Outcome v{outcome.version} ({outcome.disposition}) verified by physician {doctor_user.full_name}.",
    )
    db.commit()
    db.refresh(outcome)
    return outcome


def amend_emergency_outcome(
    db: Session,
    case_id: int,
    user: User,
    data: EmergencyOutcomeAmend,
) -> EmergencyOutcome:
    case = _get_case_or_404(db, case_id)

    if data.idempotency_key:
        existing_idem = (
            db.query(EmergencyOutcome)
            .filter(EmergencyOutcome.idempotency_key == data.idempotency_key)
            .first()
        )
        if existing_idem:
            if existing_idem.emergency_case_id != case_id:
                raise HTTPException(status.HTTP_409_CONFLICT, "Idempotency key belongs to a different case.")
            return existing_idem

    resolved_hid, is_physician, doctor_obj = _authorize_clinical_write(
        db, user, case, require_physician=False, hospital_permission="ENCOUNTER_OPERATIONAL_READ"
    )

    latest = (
        db.query(EmergencyOutcome)
        .filter(EmergencyOutcome.emergency_case_id == case_id)
        .order_by(EmergencyOutcome.version.desc())
        .first()
    )
    if not latest:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No emergency outcome found to amend. Record initial outcome first.")

    now = utc_now()
    latest.verification_status = "SUPERSEDED"
    latest.updated_at = now

    encounter = _active_case_encounter(db, case_id, data.encounter_id or latest.encounter_id)
    new_ver = latest.version + 1
    verification_status = "CLINICIAN_VERIFIED" if is_physician else "AMENDED"
    amended = EmergencyOutcome(
        emergency_case_id=case_id,
        encounter_id=encounter.id if encounter else None,
        patient_id=case.patient_id,
        hospital_id=resolved_hid,
        disposition=data.disposition,
        disposition_notes=data.disposition_notes,
        admitted_department=data.admitted_department.strip() if data.admitted_department else None,
        transferred_to_facility=data.transferred_to_facility.strip() if data.transferred_to_facility else None,
        outcome_at=now,
        verification_status=verification_status,
        recorded_by_user_id=user.id,
        verified_by_user_id=user.id if is_physician else None,
        verified_at=now if is_physician else None,
        version=new_ver,
        parent_outcome_id=latest.id,
        amendment_reason=data.amendment_reason,
        source_references=latest.source_references or [],
        idempotency_key=data.idempotency_key,
        created_at=now,
        updated_at=now,
    )
    db.add(amended)

    _transition_encounter_on_outcome(
        db,
        case=case,
        encounter=encounter,
        disposition=data.disposition,
        admitted_department=data.admitted_department,
        transferred_to_facility=data.transferred_to_facility,
        actor_user=user,
        doctor_obj=doctor_obj,
        now=now,
        confirm_physical_departure=data.confirm_physical_departure,
    )
    if is_physician:
        _invalidate_case_ai_drafts(db, case, f"Emergency outcome amended to {data.disposition} (v{new_ver})")

    _log_case_event(
        db,
        case_id,
        user,
        "EmergencyOutcomeAmended",
        f"Outcome amended from v{latest.version} ({latest.disposition}) to v{new_ver} ({data.disposition}). Reason: {data.amendment_reason}",
    )
    db.commit()
    db.refresh(amended)

    broadcast_post_emergency_event(
        "EMERGENCY_OUTCOME_AMENDED",
        case,
        {"outcome_id": amended.id, "version": new_ver, "disposition": amended.disposition},
    )
    return amended


def get_emergency_outcome(db: Session, case_id: int) -> EmergencyOutcome | None:
    return (
        db.query(EmergencyOutcome)
        .filter(
            EmergencyOutcome.emergency_case_id == case_id,
            EmergencyOutcome.verification_status != "SUPERSEDED",
        )
        .order_by(EmergencyOutcome.version.desc())
        .first()
    )


# ==============================================================================
# 2. Discharge Summary AI-Assisted Draft Synthesis & Clinician Approval Gate
# ==============================================================================


def generate_discharge_summary_draft(
    db: Session,
    case_id: int,
    user: User,
    data: DischargeSummaryGenerateIn,
    *,
    source_report_id: int | None = None,
) -> DischargeSummary:
    """Synthesizes an evidence-grounded, 12-section non-diagnostic DischargeSummary draft
    from authorized case records, signed assessments, OCR discharge docs, and Prompt 09 context.
    Strictly preserves DRAFT/PENDING_REVIEW status until explicit physician approval."""
    case = _get_case_or_404(db, case_id)
    resolved_hid, _, _ = _authorize_clinical_write(
        db, user, case, require_physician=False, hospital_permission="ENCOUNTER_OPERATIONAL_READ"
    )
    encounter = _active_case_encounter(db, case_id, data.encounter_id)
    eff_source_report_id = source_report_id or data.source_report_id

    latest = (
        db.query(DischargeSummary)
        .filter(DischargeSummary.emergency_case_id == case_id)
        .order_by(DischargeSummary.version.desc())
        .first()
    )
    next_version = (latest.version + 1) if latest else 1

    # Gather authorized case evidence strictly scoped to this patient/case
    outcome = get_emergency_outcome(db, case_id)
    incidents = (
        db.query(EmergencyIncidentReport)
        .filter(EmergencyIncidentReport.emergency_case_id == case_id)
        .order_by(EmergencyIncidentReport.received_at.asc())
        .all()
    )
    case_enc_ids = [
        enc.id
        for enc in db.query(PatientEncounter)
        .filter(PatientEncounter.emergency_case_id == case_id)
        .all()
    ]
    assessments = (
        db.query(ClinicalAssessment)
        .filter(ClinicalAssessment.patient_encounter_id.in_(case_enc_ids))
        .order_by(ClinicalAssessment.created_at.asc())
        .all()
        if case_enc_ids
        else []
    )
    case_reports = (
        db.query(MedicalReport)
        .filter(
            MedicalReport.patient_id == case.patient_id,
            (MedicalReport.emergency_case_id == case_id) | (MedicalReport.id == eff_source_report_id),
        )
        .order_by(MedicalReport.uploaded_at.desc())
        .all()
    )
    med_recs = (
        db.query(MedicationReconciliation)
        .filter(MedicationReconciliation.emergency_case_id == case_id)
        .order_by(MedicationReconciliation.created_at.asc())
        .all()
    )
    follow_ups = (
        db.query(FollowUpPlan)
        .filter(FollowUpPlan.emergency_case_id == case_id)
        .order_by(FollowUpPlan.created_at.asc())
        .all()
    )
    active_allergies = (
        db.query(PatientClinicalFact)
        .filter(
            PatientClinicalFact.patient_id == case.patient_id,
            PatientClinicalFact.fact_type == "ALLERGY",
            PatientClinicalFact.clinical_status == "ACTIVE",
        )
        .all()
    )

    # Link latest AI context draft if available and consented
    ai_draft = None
    gen_mode = "DETERMINISTIC_CLINICAL_SYNTHESIS"
    if getattr(case.patient, "consent_ai_summary", True):
        ai_draft = (
            db.query(AiContextDraft)
            .filter(
                AiContextDraft.emergency_case_id == case_id,
                AiContextDraft.is_current == True,  # noqa: E712
            )
            .order_by(AiContextDraft.created_at.desc())
            .first()
        )
        if ai_draft:
            gen_mode = ai_draft.generation_mode

    missing_warnings: list[str] = []
    if not data.primary_diagnosis and not any(a.clinician_findings for a in assessments if a.assessment_status == "SIGNED"):
        missing_warnings.append("Primary clinical diagnosis or signed impression is missing and must be entered/verified by the attending physician.")
    if not med_recs:
        missing_warnings.append("No medication reconciliation entries documented yet for this discharge.")
    if not data.clinical_course and not assessments and not case_reports:
        missing_warnings.append("Hospital course narrative is absent; review encounter assessments and charts before sign-off.")
    if not outcome:
        missing_warnings.append("Final emergency episode disposition/outcome has not yet been recorded.")

    src_rep = db.get(MedicalReport, eff_source_report_id) if eff_source_report_id else None
    if src_rep and src_rep.processing_status in ("FAILED", "UNSUPPORTED"):
        missing_warnings.append(
            f"Source discharge document '{src_rep.title}' could not be OCR-extracted ({src_rep.processing_error or src_rep.ocr_status}). Review original file manually."
        )

    course_lines = [data.clinical_course] if data.clinical_course else []
    if data.treatment_summary:
        course_lines.append(f"Documented Treatments/Interventions: {data.treatment_summary}")
    for a in assessments:
        if a.clinician_findings or a.presenting_complaint:
            label = "Clinician-Signed Assessment" if a.assessment_status == "SIGNED" else f"Assessment ({a.assessment_status})"
            course_lines.append(f"[{label}]: {a.presenting_complaint or ''} â€” {a.clinician_findings or ''}".strip())
    if incidents and not course_lines:
        course_lines.append("Field/Initial Incident: " + "; ".join(i.reported_text[:180] for i in incidents[:3]))

    resolved_diag = data.primary_diagnosis
    if not resolved_diag:
        signed_impr = next(
            (a.clinician_findings for a in reversed(assessments) if a.assessment_status == "SIGNED" and a.clinician_findings),
            None,
        )
        resolved_diag = signed_impr[:240] if signed_impr else None

    hosp_obj = db.get(Hospital, resolved_hid)
    adm_date = (
        encounter.arrival_at.date().isoformat()
        if encounter and encounter.arrival_at
        else (case.created_at.date().isoformat() if case.created_at else None)
    )
    disch_date = utc_now().date().isoformat()

    precautions_list = list(data.precautions or [])
    for dr in data.dietary_restrictions or []:
        precautions_list.append(f"Dietary precaution: {dr}")

    # 12-Section Evidence-Grounded Non-Diagnostic Structured Summary
    source_evidence_refs = [
        {"source_type": "INCIDENT_REPORT", "source_id": i.id, "verification_category": i.verification_status}
        for i in incidents[:5]
    ] + [
        {"source_type": "CLINICAL_ASSESSMENT", "source_id": a.id, "verification_category": "CLINICIAN_VERIFIED" if a.assessment_status == "SIGNED" else a.assessment_status}
        for a in assessments
    ] + [
        {
            "source_type": "MEDICAL_REPORT",
            "source_id": r.id,
            "title": r.title,
            "processing_status": r.processing_status,
            "extraction_method": r.extraction_method,
        }
        for r in case_reports
    ]

    sections_12 = {
        "1_patient_identity_and_encounter": {
            "patient_id": case.patient_id,
            "patient_name": case.patient.display_name if case.patient else None,
            "emergency_case_id": case.id,
            "encounter_id": encounter.id if encounter else None,
            "encounter_reference": encounter.encounter_reference if encounter else None,
            "hospital_id": resolved_hid,
            "hospital_name": hosp_obj.name if hosp_obj else None,
            "admission_date": adm_date,
            "discharge_date": disch_date,
        },
        "2_emergency_trigger_and_presentation": [
            {"incident_id": i.id, "reporter": i.reporter_type, "text": i.reported_text[:280], "status": i.verification_status}
            for i in incidents
        ],
        "3_clinical_timeline_and_hospital_course": "\n".join(course_lines) or "Pending clinician narrative.",
        "4_investigations_and_report_highlights": [
            {
                "report_id": r.id,
                "title": r.title,
                "processing_status": r.processing_status,
                "extraction_method": r.extraction_method,
                "excerpt": (r.extracted_text or "")[:400],
                "warning": r.processing_error,
            }
            for r in case_reports
        ],
        "5_verified_procedures_and_treatments": list(data.procedures_performed or [])
        + ([data.treatment_summary] if data.treatment_summary else []),
        "6_verified_diagnosis_or_impression": {
            "primary_diagnosis": resolved_diag or "AWAITING PHYSICIAN CONFIRMATION",
            "secondary_diagnoses": list(data.secondary_diagnoses or []),
            "documented_allergies": [f.fact_value for f in active_allergies],
        },
        "7_discharge_disposition_and_condition": {
            "disposition": outcome.disposition if outcome else "PENDING_OUTCOME_RECORD",
            "outcome_verification": outcome.verification_status if outcome else None,
            "discharge_condition": data.discharge_condition,
        },
        "8_reconciled_medications": [
            {
                "id": m.id,
                "medication_name": m.medication_name,
                "dosage": m.dosage,
                "frequency": m.frequency,
                "action": m.reconciliation_status,
                "verification_status": m.verification_status,
            }
            for m in med_recs
        ],
        "9_follow_up_instructions_and_appointments": {
            "narrative": data.follow_up_instructions,
            "plans": [
                {"id": f.id, "specialty": f.specialty, "status": f.status, "instructions": f.instructions, "scheduled_date": f.scheduled_date}
                for f in follow_ups
            ],
        },
        "10_red_flag_warning_precautions": precautions_list,
        "11_missing_information_and_unverified_flags": missing_warnings,
        "12_clinician_verification_and_disclaimer": {
            "status": "PENDING_PHYSICIAN_APPROVAL",
            "source_ai_draft_id": ai_draft.id if ai_draft else None,
            "generation_mode": gen_mode,
            "disclaimer": NON_DIAGNOSTIC_DISCHARGE_DISCLAIMER,
        },
    }

    summary_data = {
        "emergency_type": case.emergency_type,
        "case_created_at": case.created_at.isoformat() if case.created_at else None,
        "clinical_impression_and_course": "\n".join(course_lines) or "Pending clinician narrative.",
        "documented_assessments": [
            {"id": a.id, "complaint": a.presenting_complaint, "findings": a.clinician_findings, "status": a.assessment_status}
            for a in assessments
        ],
        "medications_snapshot": sections_12["8_reconciled_medications"],
        "incident_reports": [{"type": i.reporter_type, "text": i.reported_text[:250]} for i in incidents],
        "missing_data_warnings": missing_warnings,
        "evidence_references": source_evidence_refs,
        "sections_12": sections_12,
        "follow_up_instructions": data.follow_up_instructions,
        "dietary_restrictions": list(data.dietary_restrictions or []),
        "generation_notes": data.notes,
        "generated_at": utc_now().isoformat(),
        "disclaimer": NON_DIAGNOSTIC_DISCHARGE_DISCLAIMER,
    }
    snapshot = {
        "report_ids": [r.id for r in case_reports],
        "assessment_ids": [a.id for a in assessments],
        "outcome_version": outcome.version if outcome else None,
        "med_rec_ids": [m.id for m in med_recs],
        "ai_draft_id": ai_draft.id if ai_draft else None,
    }

    now = utc_now()
    draft = DischargeSummary(
        emergency_case_id=case_id,
        encounter_id=encounter.id if encounter else None,
        patient_id=case.patient_id,
        hospital_id=resolved_hid,
        source_report_id=eff_source_report_id,
        source_ai_draft_id=ai_draft.id if ai_draft else None,
        generation_mode=gen_mode,
        source_version_snapshot=snapshot,
        version=next_version,
        status="PENDING_REVIEW",
        admission_date=adm_date,
        discharge_date=disch_date,
        primary_diagnosis=resolved_diag,
        secondary_diagnoses=data.secondary_diagnoses,
        procedures_performed=data.procedures_performed,
        clinical_course="\n".join(course_lines) if course_lines else data.clinical_course,
        discharge_condition=data.discharge_condition,
        precautions=precautions_list,
        summary_data=summary_data,
        author_user_id=user.id,
        parent_summary_id=latest.id if latest else None,
        is_current_approved=False,
        created_at=now,
        updated_at=now,
    )
    db.add(draft)
    _log_case_event(
        db,
        case_id,
        user,
        "DischargeSummaryDrafted",
        f"Discharge summary draft v{next_version} synthesized ({gen_mode}); awaiting physician review.",
    )
    db.commit()
    db.refresh(draft)

    broadcast_post_emergency_event(
        "DISCHARGE_DRAFT_CREATED",
        case,
        {"summary_id": draft.id, "version": draft.version, "status": draft.status},
    )
    return draft


def approve_discharge_summary(
    db: Session,
    case_id: int,
    summary_id: int,
    doctor_user: User,
    data: DischargeSummaryApproveIn,
) -> DischargeSummary:
    """Explicit physician verification gate enforcing concurrency-safe single current approved summary."""
    case = _get_case_or_404(db, case_id)
    _authorize_clinical_write(db, doctor_user, case, require_physician=True)

    summary = db.get(DischargeSummary, summary_id)
    if not summary or summary.emergency_case_id != case_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Discharge summary draft not found for this case.")
    if summary.status == "APPROVED" and summary.is_current_approved:
        return summary
    if summary.status in ("REJECTED", "SUPERSEDED"):
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"Cannot approve discharge summary in '{summary.status}' status. Generate a revised draft instead.",
        )

    now = utc_now()
    previous_approved = (
        db.query(DischargeSummary)
        .filter(
            DischargeSummary.emergency_case_id == case_id,
            DischargeSummary.is_current_approved == True,  # noqa: E712
            DischargeSummary.id != summary_id,
        )
        .all()
    )
    for prev in previous_approved:
        prev.is_current_approved = False
        prev.status = "SUPERSEDED"
        prev.updated_at = now
    # Flush supersession BEFORE marking new current approved to satisfy partial unique index uq_case_current_approved_discharge
    db.flush()

    summary.status = "APPROVED"
    summary.is_current_approved = True
    summary.approved_by_user_id = doctor_user.id
    summary.approved_at = now
    summary.approval_notes = data.approval_notes
    summary.updated_at = now

    if isinstance(summary.summary_data, dict):
        sdata = dict(summary.summary_data)
        s12 = dict(sdata.get("sections_12") or {})
        c_sec = dict(s12.get("12_clinician_verification_and_disclaimer") or {})
        c_sec.update({
            "status": "APPROVED",
            "approved_by_user_id": doctor_user.id,
            "approved_by_name": doctor_user.full_name,
            "approved_at": now.isoformat(),
        })
        s12["12_clinician_verification_and_disclaimer"] = c_sec
        sdata["sections_12"] = s12
        summary.summary_data = sdata

    # Promote verified diagnosis to PatientClinicalFact (CONDITION) cleanly if absent
    if summary.primary_diagnosis and summary.primary_diagnosis != "AWAITING PHYSICIAN CONFIRMATION":
        existing_fact = (
            db.query(PatientClinicalFact)
            .filter(
                PatientClinicalFact.patient_id == case.patient_id,
                PatientClinicalFact.fact_type == "CONDITION",
                PatientClinicalFact.fact_value == summary.primary_diagnosis,
                PatientClinicalFact.clinical_status == "ACTIVE",
            )
            .first()
        )
        if not existing_fact:
            fact = PatientClinicalFact(
                patient_id=case.patient_id,
                fact_type="CONDITION",
                fact_value=summary.primary_diagnosis,
                clinical_status="ACTIVE",
                effective_from=summary.discharge_date or now.date().isoformat(),
                created_at=now,
            )
            db.add(fact)
            db.flush()
            db.add(
                ClinicalProvenance(
                    clinical_fact_id=fact.id,
                    source_type="HOSPITAL_IMPORTED",
                    source_report_id=summary.source_report_id,
                    source_user_id=summary.author_user_id,
                    source_reference=f"Discharge Summary #{summary.id} v{summary.version} (Case #{case_id})",
                    source_excerpt=summary.primary_diagnosis,
                    verified_by_user_id=doctor_user.id,
                    verification_status="VERIFIED",
                    verified_at=now,
                    verification_notes=f"Promoted from approved Discharge Summary v{summary.version} (Case #{case_id})",
                    created_at=now,
                )
            )

    _invalidate_case_ai_drafts(db, case, f"Approved Discharge Summary v{summary.version} finalized")
    _emit_scoped_patient_notifications(
        db,
        case.patient_id,
        case_id=case.id,
        entity_type="DISCHARGE_SUMMARY",
        entity_id=summary.id,
        title=f"Discharge Summary Approved (Case #{case.id})",
        message=f"Dr. {doctor_user.full_name} approved discharge summary v{summary.version}.",
        required_scope="CARE_CONTINUITY_READ",
        dedupe_prefix=f"ds_approved:{summary.id}:v{summary.version}",
    )

    _log_case_event(
        db,
        case_id,
        doctor_user,
        "DischargeSummaryApproved",
        f"Discharge summary v{summary.version} clinically verified and approved by {doctor_user.full_name}.",
    )
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "Concurrent discharge approval conflict detected; please refresh and retry.",
        )
    db.refresh(summary)

    broadcast_post_emergency_event(
        "DISCHARGE_APPROVED",
        case,
        {"summary_id": summary.id, "version": summary.version, "approved_by": doctor_user.full_name},
    )
    return summary


def reject_discharge_summary(
    db: Session,
    case_id: int,
    summary_id: int,
    doctor_user: User,
    data: DischargeSummaryRejectIn,
) -> DischargeSummary:
    case = _get_case_or_404(db, case_id)
    _authorize_clinical_write(db, doctor_user, case, require_physician=True)

    summary = db.get(DischargeSummary, summary_id)
    if not summary or summary.emergency_case_id != case_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Discharge summary not found.")
    if summary.status == "APPROVED":
        raise HTTPException(status.HTTP_409_CONFLICT, "Approved discharge summaries cannot be rejected; issue a revised version instead.")

    now = utc_now()
    summary.status = "REJECTED"
    summary.is_current_approved = False
    summary.rejection_reason = data.rejection_reason
    summary.updated_at = now
    _log_case_event(
        db,
        case_id,
        doctor_user,
        "DischargeSummaryRejected",
        f"Discharge summary v{summary.version} rejected by physician {doctor_user.full_name}: {data.rejection_reason}",
    )
    db.commit()
    db.refresh(summary)
    return summary


def get_latest_discharge_summary(db: Session, case_id: int) -> DischargeSummary | None:
    return (
        db.query(DischargeSummary)
        .filter(DischargeSummary.emergency_case_id == case_id)
        .order_by(DischargeSummary.version.desc())
        .first()
    )


# ==============================================================================
# 3. Medication Reconciliation, Vault Promotion & Reminder Sync
# ==============================================================================


def _norm_med(name: str | None) -> str:
    return re.sub(r"\s+", " ", (name or "").strip().lower())


def _drug_token(name: str | None) -> str:
    n = _norm_med(name)
    return re.split(r"[\s(/,]+", n)[0] if n else ""


def _drug_name_base(name: str | None) -> str:
    n = _norm_med(name)
    return re.sub(r"\s+\d.*$", "", n).strip()


def _resolve_med_matches(
    db: Session,
    entry: MedicationReconciliation,
) -> tuple[list[PatientClinicalFact], list[PrescriptionRecord], bool]:
    """Resolves active matching facts and prescriptions without silent fuzzy collisions."""
    if entry.previous_fact_id or entry.previous_prescription_id:
        facts = []
        rxs = []
        if entry.previous_fact_id:
            f = db.get(PatientClinicalFact, entry.previous_fact_id)
            if f and f.patient_id == entry.patient_id and f.clinical_status == "ACTIVE":
                facts.append(f)
        if entry.previous_prescription_id:
            r = db.get(PrescriptionRecord, entry.previous_prescription_id)
            if r and r.patient_id == entry.patient_id and r.status == "ACTIVE":
                rxs.append(r)
        return facts, rxs, False

    target_norm = _norm_med(entry.medication_name)
    target_tok = _drug_token(entry.medication_name)
    if not target_norm:
        return [], [], False

    active_facts = (
        db.query(PatientClinicalFact)
        .filter(
            PatientClinicalFact.patient_id == entry.patient_id,
            PatientClinicalFact.fact_type == "MEDICATION",
            PatientClinicalFact.clinical_status == "ACTIVE",
        )
        .all()
    )
    active_rxs = (
        db.query(PrescriptionRecord)
        .filter(
            PrescriptionRecord.patient_id == entry.patient_id,
            PrescriptionRecord.status == "ACTIVE",
        )
        .all()
    )

    matched_facts = []
    for f in active_facts:
        f_tok = _drug_token(f.fact_value)
        f_norm = _norm_med(f.fact_value)
        if f_norm == target_norm or f_tok == target_tok or (target_norm in f_norm and len(target_norm) >= 4):
            matched_facts.append(f)

    matched_rxs = []
    for r in active_rxs:
        r_norm = _norm_med(r.medication_name)
        r_tok = _drug_token(r.medication_name)
        if r_norm == target_norm or r_tok == target_tok:
            matched_rxs.append(r)

    distinct_fact_drugs = {_drug_name_base(f.fact_value) for f in matched_facts}
    distinct_rx_drugs = {_drug_name_base(r.medication_name) for r in matched_rxs}
    distinct_all = distinct_fact_drugs | distinct_rx_drugs
    ambiguous = len(distinct_all) > 1 or (
        len(matched_rxs) > 1 and len({(r.dosage or "").lower() for r in matched_rxs}) > 1
    )
    return matched_facts, matched_rxs, ambiguous


def _sync_reminders_for_med_change(
    db: Session,
    entry: MedicationReconciliation,
    *,
    matched_facts: list[PatientClinicalFact],
    matched_rxs: list[PrescriptionRecord],
    cancel_future_occurrences: bool,
    reason: str,
) -> int:
    """Flags/pauses obsolete reminder schedules and cancels future pending occurrences on STOP or CHANGE."""
    now = utc_now()
    fact_ids = {f.id for f in matched_facts}
    rx_ids = {r.id for r in matched_rxs}
    norm_target = _norm_med(entry.medication_name)

    schedules = (
        db.query(MedicationReminderSchedule)
        .filter(
            MedicationReminderSchedule.patient_id == entry.patient_id,
            MedicationReminderSchedule.status.in_(["ACTIVE", "PAUSED"]),
        )
        .all()
    )
    affected = 0
    for sched in schedules:
        is_match = (
            (sched.prescription_record_id in rx_ids)
            or (sched.medication_clinical_fact_id in fact_ids)
            or (_norm_med(sched.medication_name) == norm_target)
            or (_drug_token(sched.medication_name) == _drug_token(entry.medication_name))
        )
        if not is_match:
            continue

        sched.review_flagged = True
        sched.review_reason = reason[:255]
        sched.sync_notice = reason
        sched.source_reconciliation_id = entry.id
        sched.status = "PAUSED" if entry.reconciliation_status in ("STOP", "CHANGE") else sched.status
        sched.updated_at = now
        affected += 1

        if cancel_future_occurrences:
            future_occs = (
                db.query(MedicationReminderOccurrence)
                .filter(
                    MedicationReminderOccurrence.schedule_id == sched.id,
                    MedicationReminderOccurrence.status.in_(["SCHEDULED", "DUE"]),
                )
                .all()
            )
            for occ in future_occs:
                occ.status = "CANCELLED"
                occ.updated_at = now

    return affected


def _promote_reconciled_medication(
    db: Session,
    entry: MedicationReconciliation,
    clinician_user: User,
) -> None:
    """Synchronizes verified CONTINUE/START/STOP/CHANGE reconciliations across ClinicalFacts,
    PrescriptionRecords, and MedicationReminderSchedules without inventing autonomous reminder times."""
    if entry.reconciliation_status not in ("CONTINUE", "START", "STOP", "CHANGE"):
        return

    now = utc_now()
    today_iso = now.date().isoformat()
    matched_facts, matched_rxs, ambiguous = _resolve_med_matches(db, entry)

    if entry.reconciliation_status in ("STOP", "CHANGE") and ambiguous:
        entry.ambiguous_match_flagged = True
        entry.verification_notes = (
            (entry.verification_notes or "")
            + " [Disambiguation required: multiple active medication records matched; link previous_prescription_id/previous_fact_id explicitly.]"
        ).strip()
        _emit_scoped_patient_notifications(
            db,
            entry.patient_id,
            case_id=entry.emergency_case_id,
            entity_type="MEDICATION_RECONCILIATION",
            entity_id=entry.id,
            title=f"Medication Clarification Needed: {entry.medication_name}",
            message=f"Multiple active medication entries matched {entry.medication_name}; clinician review needed before modifying active schedules.",
            required_scope="MEDICATION_REMINDER_READ",
            dedupe_prefix=f"medrec_ambig:{entry.id}",
        )
        return

    entry.ambiguous_match_flagged = False

    if entry.reconciliation_status in ("STOP", "CHANGE"):
        for f in matched_facts:
            f.clinical_status = "RESOLVED"
            f.effective_to = entry.effective_date or today_iso

        new_rx_status = "STOPPED" if entry.reconciliation_status == "STOP" else "REPLACED"
        for rx in matched_rxs:
            rx.status = new_rx_status
            rx.review_required = True
            rx.updated_at = now
            rx.notes = (
                f"{rx.notes or ''}\n[{entry.reconciliation_status} at Case #{entry.emergency_case_id} on {today_iso}: {entry.clinical_reason or 'Clinician verified'}]"
            ).strip()

        sync_reason = (
            f"Medication '{entry.medication_name}' marked {entry.reconciliation_status} at discharge verification."
            + (f" ({entry.clinical_reason})" if entry.clinical_reason else "")
        )
        affected_scheds = _sync_reminders_for_med_change(
            db,
            entry,
            matched_facts=matched_facts,
            matched_rxs=matched_rxs,
            cancel_future_occurrences=True,
            reason=sync_reason,
        )
        if entry.reconciliation_status == "STOP":
            _emit_scoped_patient_notifications(
                db,
                entry.patient_id,
                case_id=entry.emergency_case_id,
                entity_type="MEDICATION_REMINDER",
                entity_id=entry.id,
                title=f"Medication Stopped: {entry.medication_name}",
                message=(
                    f"{entry.medication_name} was discontinued at hospital verification."
                    + (f" {affected_scheds} active reminder schedule(s) were paused." if affected_scheds else "")
                ),
                required_scope="MEDICATION_REMINDER_READ",
                dedupe_prefix=f"med_stop:{entry.id}",
            )
            return

    # CONTINUE, START, or CHANGE (new regimen leg) -> Ensure active verified Fact & PrescriptionRecord
    fact_val = f"{entry.medication_name} {entry.dosage or ''}".strip()
    existing_active_fact = None
    if entry.reconciliation_status == "CONTINUE" and matched_facts:
        existing_active_fact = matched_facts[0]
    else:
        existing_active_fact = (
            db.query(PatientClinicalFact)
            .filter(
                PatientClinicalFact.patient_id == entry.patient_id,
                PatientClinicalFact.fact_type == "MEDICATION",
                PatientClinicalFact.fact_value == fact_val,
                PatientClinicalFact.clinical_status == "ACTIVE",
            )
            .first()
        )

    if not existing_active_fact:
        fact = PatientClinicalFact(
            patient_id=entry.patient_id,
            fact_type="MEDICATION",
            fact_value=fact_val,
            clinical_status="ACTIVE",
            effective_from=entry.effective_date or today_iso,
            created_at=now,
        )
        db.add(fact)
        db.flush()
        db.add(
            ClinicalProvenance(
                clinical_fact_id=fact.id,
                source_type="DOCTOR_VERIFIED",
                source_user_id=clinician_user.id,
                source_reference=f"Med Reconciliation #{entry.id} (Case #{entry.emergency_case_id})",
                source_excerpt=f"{entry.medication_name} {entry.dosage or ''} ({entry.reconciliation_status})".strip(),
                verified_by_user_id=clinician_user.id,
                verification_status="VERIFIED",
                verified_at=now,
                verification_notes=f"Med Reconciliation ({entry.reconciliation_status}): {entry.clinical_reason or 'Clinician verified'}",
                created_at=now,
            )
        )
        entry.promoted_fact_id = fact.id
    else:
        entry.promoted_fact_id = existing_active_fact.id

    # Synchronize PrescriptionRecord cleanly without duplicating existing active record on CONTINUE
    if entry.reconciliation_status == "CONTINUE" and matched_rxs:
        rx = matched_rxs[0]
        rx.verification_status = "CLINICIAN_VERIFIED"
        rx.medication_reconciliation_id = rx.medication_reconciliation_id or entry.id
        rx.medication_clinical_fact_id = rx.medication_clinical_fact_id or entry.promoted_fact_id
        rx.updated_at = now
        entry.promoted_prescription_id = rx.id
    else:
        existing_rx = (
            db.query(PrescriptionRecord)
            .filter(
                PrescriptionRecord.patient_id == entry.patient_id,
                PrescriptionRecord.medication_reconciliation_id == entry.id,
            )
            .first()
        )
        if not existing_rx:
            rx = PrescriptionRecord(
                patient_id=entry.patient_id,
                medication_reconciliation_id=entry.id,
                medication_clinical_fact_id=entry.promoted_fact_id,
                recorded_by_user_id=clinician_user.id,
                medication_name=entry.medication_name,
                dosage=entry.dosage,
                frequency=entry.frequency,
                route=entry.route,
                instructions=entry.clinical_reason,
                prescribing_clinician_name=clinician_user.full_name,
                prescription_date=entry.effective_date or today_iso,
                source_type="HOSPITAL_DISCHARGE",
                verification_status="CLINICIAN_VERIFIED",
                status="ACTIVE",
                review_required=False,
                notes=f"Verified via Case #{entry.emergency_case_id} ({entry.reconciliation_status})",
                created_at=now,
                updated_at=now,
            )
            db.add(rx)
            db.flush()
            entry.promoted_prescription_id = rx.id

    if entry.reconciliation_status in ("START", "CHANGE"):
        action_label = "New Medication Added" if entry.reconciliation_status == "START" else "Medication Dosage/Regimen Changed"
        _emit_scoped_patient_notifications(
            db,
            entry.patient_id,
            case_id=entry.emergency_case_id,
            entity_type="MEDICATION_REMINDER",
            entity_id=entry.id,
            title=f"{action_label}: {entry.medication_name}",
            message=(
                f"{entry.medication_name} ({entry.dosage or 'as directed'}, {entry.frequency or 'documented schedule'}) verified by Dr. {clinician_user.full_name}. "
                "Please review and confirm your preferred reminder times in the Reminders tab."
            ),
            required_scope="MEDICATION_REMINDER_READ",
            dedupe_prefix=f"med_{entry.reconciliation_status.lower()}:{entry.id}",
        )


def create_medication_reconciliation_entry(
    db: Session,
    case_id: int,
    user: User,
    data: MedicationReconciliationCreate,
) -> MedicationReconciliation:
    case = _get_case_or_404(db, case_id)

    if data.idempotency_key:
        existing_idem = (
            db.query(MedicationReconciliation)
            .filter(MedicationReconciliation.idempotency_key == data.idempotency_key)
            .first()
        )
        if existing_idem:
            if existing_idem.emergency_case_id != case_id:
                raise HTTPException(status.HTTP_409_CONFLICT, "Idempotency key belongs to a different case.")
            return existing_idem

    resolved_hid, is_physician, _ = _authorize_clinical_write(
        db, user, case, require_physician=False, hospital_permission="ENCOUNTER_OPERATIONAL_READ"
    )

    rec_status = data.reconciliation_status or data.action
    if not rec_status:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "reconciliation_status (or action) is required.")
    src_type = data.source_type or data.source or "DISCHARGE_ORDER"
    reason_text = data.clinical_reason or data.clinical_indication

    encounter = _active_case_encounter(db, case_id, data.encounter_id)
    now = utc_now()
    verification_status = "CLINICIAN_VERIFIED" if is_physician else "UNVERIFIED"

    entry = MedicationReconciliation(
        emergency_case_id=case_id,
        encounter_id=encounter.id if encounter else None,
        patient_id=case.patient_id,
        hospital_id=resolved_hid,
        discharge_summary_id=data.discharge_summary_id,
        previous_prescription_id=data.previous_prescription_id,
        previous_fact_id=data.previous_fact_id,
        medication_name=data.medication_name.strip(),
        dosage=data.dosage,
        route=data.route,
        frequency=data.frequency,
        reconciliation_status=rec_status,
        source_type=src_type,
        clinical_reason=reason_text,
        effective_date=data.effective_date,
        verification_status=verification_status,
        verified_by_user_id=user.id if is_physician else None,
        verified_at=now if is_physician else None,
        idempotency_key=data.idempotency_key,
        created_at=now,
        updated_at=now,
    )
    db.add(entry)
    db.flush()

    if is_physician:
        _promote_reconciled_medication(db, entry, user)
        _invalidate_case_ai_drafts(db, case, f"Verified medication reconciliation ({entry.medication_name}: {rec_status})")

    db.commit()
    db.refresh(entry)
    return entry


def verify_medication_reconciliation_entry(
    db: Session,
    case_id: int,
    item_id: int,
    doctor_user: User,
    data: MedicationReconciliationVerifyIn,
) -> MedicationReconciliation:
    """Explicit physician verification gate promoting reconciled changes into longitudinal Health Vault & Reminders."""
    case = _get_case_or_404(db, case_id)
    _authorize_clinical_write(db, doctor_user, case, require_physician=True)

    entry = db.get(MedicationReconciliation, item_id)
    if not entry or entry.emergency_case_id != case_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Medication reconciliation entry not found.")

    if data.previous_prescription_id is not None:
        entry.previous_prescription_id = data.previous_prescription_id
    if data.previous_fact_id is not None:
        entry.previous_fact_id = data.previous_fact_id

    # Normalize either verification_status ("VERIFIED" | "CLINICIAN_VERIFIED" | "REJECTED") or approved bool
    if data.verification_status is not None:
        target_status = data.verification_status
    elif data.approved is False:
        target_status = "REJECTED"
    else:
        target_status = "CLINICIAN_VERIFIED"

    now = utc_now()
    entry.verification_status = target_status
    if data.clinical_reason:
        entry.clinical_reason = data.clinical_reason
    if data.verification_notes:
        entry.verification_notes = data.verification_notes
    entry.verified_by_user_id = doctor_user.id
    entry.verified_at = now
    entry.updated_at = now

    if target_status in ("VERIFIED", "CLINICIAN_VERIFIED"):
        _promote_reconciled_medication(db, entry, doctor_user)
        _invalidate_case_ai_drafts(db, case, f"Physician verified medication reconciliation ({entry.medication_name})")

    _log_case_event(
        db,
        case_id,
        doctor_user,
        "MedicationReconciled",
        f"{entry.medication_name} ({entry.reconciliation_status}) marked {target_status} by {doctor_user.full_name}.",
    )
    db.commit()
    db.refresh(entry)
    return entry


def list_medication_reconciliations(db: Session, case_id: int) -> list[MedicationReconciliation]:
    return (
        db.query(MedicationReconciliation)
        .filter(MedicationReconciliation.emergency_case_id == case_id)
        .order_by(MedicationReconciliation.created_at.asc())
        .all()
    )


# ==============================================================================
# 4. Post-Emergency Follow-Up Plans & Shared Appointment Coordination
# ==============================================================================


def create_follow_up_plan(
    db: Session,
    case_id: int,
    user: User,
    data: FollowUpPlanCreate,
) -> FollowUpPlan:
    case = _get_case_or_404(db, case_id)
    resolved_hid, is_physician, _ = _authorize_clinical_write(
        db, user, case, require_physician=False, hospital_permission="ENCOUNTER_OPERATIONAL_READ"
    )
    encounter = _active_case_encounter(db, case_id, data.encounter_id)

    if data.department_id:
        dept = db.get(HospitalDepartment, data.department_id)
        if not dept or dept.hospital_id != resolved_hid:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "Invalid hospital department for this follow-up.")

    # Duplicate check preventing identical follow-up spam
    dup = (
        db.query(FollowUpPlan)
        .filter(
            FollowUpPlan.emergency_case_id == case_id,
            func.lower(FollowUpPlan.specialty) == data.specialty.strip().lower(),
            FollowUpPlan.instructions == data.instructions.strip(),
            FollowUpPlan.status != "CANCELLED",
        )
        .first()
    )
    if dup:
        raise HTTPException(status.HTTP_409_CONFLICT, "An active identical follow-up plan already exists for this case.")

    now = utc_now()
    plan = FollowUpPlan(
        emergency_case_id=case_id,
        encounter_id=encounter.id if encounter else None,
        patient_id=case.patient_id,
        hospital_id=resolved_hid,
        discharge_summary_id=data.discharge_summary_id,
        department_id=data.department_id,
        specialty=data.specialty.strip(),
        provider_name=data.provider_name.strip() if data.provider_name else None,
        timeframe_text=data.timeframe.strip() if data.timeframe else None,
        scheduled_date=data.scheduled_date,
        instructions=data.instructions.strip(),
        coordinating_party=data.coordinating_party,
        status="PLANNED",
        created_by_user_id=user.id,
        verified_by_user_id=user.id if is_physician else None,
        verified_at=now if is_physician else None,
        created_at=now,
        updated_at=now,
    )
    db.add(plan)
    db.flush()

    _emit_scoped_patient_notifications(
        db,
        case.patient_id,
        case_id=case.id,
        entity_type="FOLLOW_UP_PLAN",
        entity_id=plan.id,
        title=f"Post-Emergency Follow-Up Planned: {plan.specialty}",
        message=f"Follow-up instructions documented: {plan.instructions[:160]}",
        required_scope="APPOINTMENT_READ",
        dedupe_prefix=f"followup:{plan.id}",
    )
    db.commit()
    db.refresh(plan)
    return plan


def update_follow_up_plan(
    db: Session,
    follow_up_id: int,
    user: User,
    data: FollowUpPlanUpdateIn,
) -> FollowUpPlan:
    plan = db.get(FollowUpPlan, follow_up_id)
    if not plan:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Follow-up plan not found.")

    if user.role == "admin":
        raise HTTPException(status.HTTP_403_FORBIDDEN, "System administrators cannot modify clinical follow-up plans.")

    case = _get_case_or_404(db, plan.emergency_case_id)
    if user.role in ("patient", "family"):
        # Patient / Caregiver requires explicit APPOINTMENT_MANAGE (not read-only scope!)
        access_service.require_patient_scope(db, user, plan.patient_id, "APPOINTMENT_MANAGE")
        if data.status in ("COMPLETED", "MISSED", "CANCELLED"):
            raise HTTPException(
                status.HTTP_403_FORBIDDEN,
                "Only authorized treating hospital or clinical staff may finalize clinical follow-up completion status.",
            )
    elif user.role in ("hospital", "doctor"):
        _authorize_clinical_write(
            db, user, case, require_physician=False, hospital_permission="ENCOUNTER_OPERATIONAL_READ"
        )
    else:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Access denied.")

    now = utc_now()
    plan.status = data.status
    if data.scheduled_date:
        plan.scheduled_date = data.scheduled_date
    if data.completion_notes:
        plan.completion_notes = data.completion_notes
    if data.status == "COMPLETED":
        plan.completed_at = now
        if user.role == "doctor" and not plan.verified_by_user_id:
            plan.verified_by_user_id = user.id
            plan.verified_at = now
    plan.updated_at = now

    db.commit()
    db.refresh(plan)
    return plan


def list_follow_up_plans(db: Session, case_id: int) -> list[FollowUpPlan]:
    return (
        db.query(FollowUpPlan)
        .filter(FollowUpPlan.emergency_case_id == case_id)
        .order_by(FollowUpPlan.created_at.asc())
        .all()
    )
