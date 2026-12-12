"""Six-Agent AI Orchestration & Access-Controlled Draft Retrieval Service (Prompt 09)."""
import asyncio
from datetime import datetime, timezone
from fastapi import HTTPException, status
from ..db import FirestoreSession as Session

from ..config import get_settings
from ..models import (
    AiContextDraft,
    AiIntelligenceTask,
    ClinicalHandover,
    ClinicalProvenance,
    DischargeSummary,
    EmergencyCase,
    EmergencyIncidentReport,
    EmergencyOutcome,
    MedicalReport,
    MedicationReconciliation,
    Patient,
    PatientClinicalFact,
    PrescriptionRecord,
    SpecialistConsultationRequest,
    User,
)
from . import (
    access_service,
    emergency_sharing_service,
    institution_access_service,
    runner,
)
from .pipeline_services import DbServices


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


SIX_AGENT_METADATA: list[tuple[str, str]] = [
    ("EmergencyAgent", "Emergency Circumstance & Chronology"),
    ("MedicalAgent", "Authorized Patient Record Retrieval"),
    ("SummaryAgent", "Evidence-Grounded Context Synthesis"),
    ("HospitalAgent", "Hospital Operational Readiness Check"),
    ("DoctorAgent", "Clinician Priority & Packet Preparation"),
    ("NotificationAgent", "Verified Scoped Workflow Notifications"),
]


def _normalize_agent_status(raw: str | None, task_status: str | None = None) -> str:
    val = (raw or "").strip().upper()
    if val in ("SKIPPED", "SKIPPED_NO_RECIPIENTS", "NOT_REQUIRED"):
        return "NOT_REQUIRED"
    if val in ("COMPLETED", "PARTIAL", "FAILED", "FALLBACK", "BLOCKED", "RUNNING", "QUEUED"):
        return val
    if task_status in ("QUEUED", "RUNNING", "FAILED"):
        return task_status
    return "NOT_REQUIRED"


def compute_six_agent_activity(
    latest_task: AiIntelligenceTask | None,
    current_draft: AiContextDraft | None = None,
) -> list[dict]:
    """Builds a grounded per-agent execution trace across all 6 agents from persisted task traces only."""
    raw_trace = (latest_task.agent_trace or []) if latest_task else []
    task_status = (latest_task.task_status or "").upper() if latest_task else None
    workflow_path = (latest_task.workflow_path or "") if latest_task else ""

    by_agent: dict[str, list[dict]] = {}
    for entry in raw_trace:
        if isinstance(entry, dict) and entry.get("agent"):
            by_agent.setdefault(entry["agent"], []).append(entry)

    out: list[dict] = []
    for agent_name, role_label in SIX_AGENT_METADATA:
        entries = by_agent.get(agent_name, [])
        if entries:
            latest = entries[-1]
            total_ms = round(sum(float(e.get("duration_ms") or 0) for e in entries), 1)
            out.append({
                "agent": agent_name,
                "role": role_label,
                "status": _normalize_agent_status(latest.get("status"), task_status),
                "started_at": entries[0].get("started_at"),
                "completed_at": latest.get("completed_at"),
                "duration_ms": total_ms,
                "detail": latest.get("detail") or f"Executed {len(entries)} pass(es).",
                "input_categories": latest.get("input_categories") or [],
                "output_category": latest.get("output_category") or "",
                "passes": len(entries),
                "generation_mode": latest.get("generation_mode"),
                "validation_status": latest.get("validation_status"),
                "authorized_sources": latest.get("authorized_sources"),
                "preindexed_chunks": latest.get("preindexed_chunks"),
                "parallel_branch": bool(latest.get("parallel_branch")),
                "evidence_gaps_detected": latest.get("evidence_gaps_detected") or [],
            })
        else:
            # Grounded expectation for tasks without trace entries yet
            expected_on_path = True
            if agent_name == "HospitalAgent" and not (latest_task and latest_task.recipient_hospital_id) and workflow_path != "PATH_C_HOSPITAL_DISCOVERY":
                expected_on_path = False
            elif agent_name == "DoctorAgent" and workflow_path not in ("PATH_E_DOCTOR_REVIEW", "PATH_F_CONSULTATION"):
                expected_on_path = False
            elif agent_name in ("EmergencyAgent", "MedicalAgent", "SummaryAgent") and workflow_path == "PATH_C_HOSPITAL_DISCOVERY":
                expected_on_path = False

            status_val = "NOT_REQUIRED"
            if expected_on_path and task_status in ("QUEUED", "RUNNING", "FAILED"):
                status_val = task_status
            out.append({
                "agent": agent_name,
                "role": role_label,
                "status": status_val,
                "started_at": None,
                "completed_at": None,
                "duration_ms": None,
                "detail": (
                    f"Task currently {task_status.lower()}."
                    if status_val in ("QUEUED", "RUNNING")
                    else ("Task failed prior to this agent." if status_val == "FAILED" else "Not invoked on this workflow path.")
                ),
                "input_categories": [],
                "output_category": "",
                "passes": 0,
                "parallel_branch": False,
                "evidence_gaps_detected": [],
            })
    return out


def serialize_task(t: AiIntelligenceTask) -> dict:
    return {
        "id": t.id,
        "emergency_case_id": t.emergency_case_id,
        "patient_id": t.patient_id,
        "consultation_request_id": t.consultation_request_id,
        "requested_by_user_id": t.requested_by_user_id,
        "operation_type": t.operation_type,
        "workflow_path": t.workflow_path,
        "purpose": t.purpose,
        "recipient_hospital_id": t.recipient_hospital_id,
        "task_status": t.task_status,
        "generation_mode": t.generation_mode,
        "validation_status": t.validation_status,
        "attempt_count": t.attempt_count,
        "error_code": t.error_code,
        "error_detail": t.error_detail,
        "idempotency_key": t.idempotency_key,
        "output_draft_id": t.output_draft_id,
        "agent_trace": t.agent_trace or [],
        "created_at": t.created_at.isoformat() if t.created_at else None,
        "started_at": t.started_at.isoformat() if t.started_at else None,
        "completed_at": t.completed_at.isoformat() if t.completed_at else None,
    }


def serialize_draft(d: AiContextDraft, *, include_content: bool = True) -> dict:
    out = {
        "id": d.id,
        "emergency_case_id": d.emergency_case_id,
        "patient_id": d.patient_id,
        "consultation_request_id": d.consultation_request_id,
        "task_id": d.task_id,
        "version": d.version,
        "draft_type": d.draft_type,
        "generation_mode": d.generation_mode,
        "validation_status": d.validation_status,
        "is_current": d.is_current,
        "invalidated_at": d.invalidated_at.isoformat() if d.invalidated_at else None,
        "invalidation_reason": d.invalidation_reason,
        "created_at": d.created_at.isoformat() if d.created_at else None,
    }
    if include_content:
        out["structured_content"] = d.structured_content
        out["evidence_references"] = d.evidence_references or []
        out["source_version_snapshot"] = d.source_version_snapshot or {}
    return out


def cancel_or_invalidate_for_revocation(
    db: Session,
    *,
    patient_id: int | None = None,
    user_id: int | None = None,
    case_id: int | None = None,
    recipient_hospital_id: int | None = None,
    reason: str = "Authorization revoked",
) -> None:
    """Immediately cancels queued/running AI tasks and invalidates recipient-scoped drafts on revocation."""
    now = utc_now()
    tq = db.query(AiIntelligenceTask).filter(AiIntelligenceTask.task_status.in_(["QUEUED", "RUNNING"]))
    if patient_id is not None:
        tq = tq.filter(AiIntelligenceTask.patient_id == patient_id)
    if user_id is not None:
        tq = tq.filter(AiIntelligenceTask.requested_by_user_id == user_id)
    if case_id is not None:
        tq = tq.filter(AiIntelligenceTask.emergency_case_id == case_id)
    if recipient_hospital_id is not None:
        tq = tq.filter(AiIntelligenceTask.recipient_hospital_id == recipient_hospital_id)
    db.flush()
    tq_ids = [t.id for t in tq.all()]
    for t in tq.all():
        t.task_status = "CANCELLED"
        t.error_code = "ACCESS_REVOKED"
        t.error_detail = reason
        t.completed_at = now

    if recipient_hospital_id is not None and case_id is not None:
        task_ids_for_hosp = [
            tid for (tid,) in db.query(AiIntelligenceTask.id)
            .filter(
                AiIntelligenceTask.emergency_case_id == case_id,
                AiIntelligenceTask.recipient_hospital_id == recipient_hospital_id,
            )
            .all()
        ]
        if task_ids_for_hosp:
            dq = db.query(AiContextDraft).filter(
                AiContextDraft.emergency_case_id == case_id,
                AiContextDraft.draft_type == "HOSPITAL_PREARRIVAL",
                AiContextDraft.task_id.in_(task_ids_for_hosp),
                AiContextDraft.is_current == True,  # noqa: E712
            )
            for d in dq.all():
                d.is_current = False
                d.invalidated_at = now
                d.invalidation_reason = reason


def require_case_ai_access(db: Session, user: User, case: EmergencyCase, *, need_clinical: bool = False) -> None:
    if user.role == "admin":
        if need_clinical:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Admin users cannot access clinical context drafts.")
        return
    if user.role in ("patient", "family"):
        # Family needs MEDICAL_REPORT_READ + EMERGENCY_STATUS_READ for clinical vault drafts unless self-owner
        if user.role == "family" and not access_service.is_self_owner(db, user, case.patient_id):
            if not access_service.has_patient_scope(db, user, case.patient_id, "EMERGENCY_STATUS_READ"):
                raise HTTPException(status.HTTP_403_FORBIDDEN, "Access denied to emergency context.")
        elif not access_service.can_access_case(db, user, case, patient_scope="EMERGENCY_STATUS_READ"):
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Access denied to emergency context.")
        return
    if user.role == "hospital":
        _, hosp = institution_access_service.require_hospital_permission(db, user, "REFERRAL_REVIEW")
        if case.hospital_id != hosp.id:
            grant = emergency_sharing_service.get_active_hospital_grant(db, case.id, hosp.id)
            if not grant:
                raise HTTPException(
                    status.HTTP_403_FORBIDDEN,
                    "Hospital does not hold active sharing grant or case acceptance.",
                )
        return
    if user.role == "doctor":
        if not access_service.can_access_case(db, user, case):
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Doctor is not authorized for this emergency case.")
        return
    raise HTTPException(status.HTTP_403_FORBIDDEN, "Access denied.")


def generate_context_draft(
    db: Session,
    *,
    acting_user: User,
    emergency_case_id: int | None = None,
    patient_id: int | None = None,
    consultation_request_id: int | None = None,
    operation_type: str = "CASE_SUMMARY",
    recipient_hospital_id: int | None = None,
    purpose: str = "Clinical care coordination",
    run_async: bool = False,
    idempotency_key: str | None = None,
) -> dict:
    if idempotency_key:
        existing_task = db.query(AiIntelligenceTask).filter(AiIntelligenceTask.idempotency_key == idempotency_key).first()
        if existing_task:
            if existing_task.requested_by_user_id and existing_task.requested_by_user_id != acting_user.id:
                raise HTTPException(status.HTTP_403_FORBIDDEN, "Idempotency key belongs to another requester.")
            draft = db.get(AiContextDraft, existing_task.output_draft_id) if existing_task.output_draft_id else None
            return {"task": serialize_task(existing_task), "draft": serialize_draft(draft) if draft else None}

    case = db.get(EmergencyCase, emergency_case_id) if emergency_case_id else None
    if emergency_case_id and not case:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Emergency case not found.")

    consult = db.get(SpecialistConsultationRequest, consultation_request_id) if consultation_request_id else None
    if consultation_request_id and not consult:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Consultation request not found.")
    if consult and not case and consult.encounter and consult.encounter.emergency_case_id:
        case = db.get(EmergencyCase, consult.encounter.emergency_case_id)

    resolved_pid = patient_id or (case.patient_id if case else (consult.encounter.patient_id if consult and consult.encounter else None))
    if not resolved_pid:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Could not resolve canonical patient_id.")
    if case and case.patient_id != resolved_pid:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "patient_id mismatch with emergency_case_id.")

    if case:
        require_case_ai_access(db, acting_user, case, need_clinical=True)
        if acting_user.role == "hospital" and recipient_hospital_id is None:
            _, hosp = institution_access_service.require_hospital_permission(db, acting_user, "REFERRAL_REVIEW")
            recipient_hospital_id = hosp.id
    elif acting_user.role == "admin":
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Admin cannot generate personal medical context.")
    elif not access_service.can_access_patient(db, acting_user, resolved_pid, scope="MEDICAL_REPORT_READ"):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Not authorized for this patient's records.")

    workflow_path = "PATH_A_SOS"
    draft_type = "EMERGENCY_CONTEXT"
    if consultation_request_id:
        workflow_path = "PATH_F_CONSULTATION"
        draft_type = "CONSULTATION_PACKET"
    elif acting_user.role == "doctor" and operation_type in ("HANDOVER_DRAFT", "DOCTOR_REVIEW"):
        workflow_path = "PATH_E_DOCTOR_REVIEW"
        draft_type = "HANDOVER_BRIEF"
    elif recipient_hospital_id is not None:
        draft_type = "HOSPITAL_PREARRIVAL"

    task = AiIntelligenceTask(
        emergency_case_id=case.id if case else None,
        patient_id=resolved_pid,
        consultation_request_id=consultation_request_id,
        requested_by_user_id=acting_user.id,
        operation_type=operation_type,
        workflow_path=workflow_path,
        purpose=purpose,
        recipient_hospital_id=recipient_hospital_id,
        task_status="QUEUED",
        generation_mode="DETERMINISTIC_FALLBACK",
        validation_status="PENDING",
        idempotency_key=idempotency_key,
        created_at=utc_now(),
    )
    db.add(task)
    db.commit()
    db.refresh(task)

    if run_async:
        runner.spawn(runner.execute_ai_task(task.id))
        return {"task": serialize_task(task), "draft": None}

    # Synchronous bounded execution cleanly within threadpool worker
    asyncio.run(runner.execute_ai_task(task.id))
    db.expire_all()
    task = db.get(AiIntelligenceTask, task.id)
    draft = db.get(AiContextDraft, task.output_draft_id) if task and task.output_draft_id else None
    return {
        "task": serialize_task(task),
        "draft": serialize_draft(draft) if draft else None,
        "six_agent_activity": compute_six_agent_activity(task, draft),
    }


def get_case_ai_context(db: Session, case_id: int, user: User) -> dict:
    case = db.get(EmergencyCase, case_id)
    if not case:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Emergency case not found.")
    require_case_ai_access(db, user, case, need_clinical=True)

    # Privacy filter for family / hospital scope: family sees readiness & missing info without full doctor clinical dump unless authorized
    draft_q = db.query(AiContextDraft).filter(
        AiContextDraft.emergency_case_id == case.id,
        AiContextDraft.is_current == True,  # noqa: E712
    )
    if user.role == "hospital":
        _, hosp = institution_access_service.require_hospital_permission(db, user, "REFERRAL_REVIEW")
        if case.hospital_id != hosp.id:
            # Must use hospital-scoped pre-arrival packet only!
            grant = emergency_sharing_service.get_active_hospital_grant(db, case.id, hosp.id)
            if not grant:
                raise HTTPException(status.HTTP_403_FORBIDDEN, "Pre-arrival AI packet unavailable without active sharing grant.")
            hosp_task_ids = [
                t.id
                for t in db.query(AiIntelligenceTask)
                .filter(
                    AiIntelligenceTask.emergency_case_id == case.id,
                    AiIntelligenceTask.recipient_hospital_id == hosp.id,
                )
                .all()
            ]
            pre_draft = (
                draft_q.filter(
                    AiContextDraft.draft_type == "HOSPITAL_PREARRIVAL",
                    AiContextDraft.task_id.in_(hosp_task_ids),
                )
                .order_by(AiContextDraft.created_at.desc())
                .first()
                if hosp_task_ids
                else None
            )
            if not pre_draft or (grant.updated_at and pre_draft.created_at and pre_draft.created_at < grant.updated_at):
                res = generate_context_draft(
                    db,
                    acting_user=user,
                    emergency_case_id=case.id,
                    recipient_hospital_id=hosp.id,
                    operation_type="HOSPITAL_PREARRIVAL",
                    purpose="Hospital pre-arrival review",
                    run_async=False,
                )
                return {
                    "emergency_case_id": case.id,
                    "latest_task": res["task"],
                    "current_draft": res["draft"],
                    "six_agent_activity": res.get("six_agent_activity", []),
                    "legacy_summary": None,
                }
            draft = pre_draft
        else:
            draft = (
                draft_q.filter(AiContextDraft.draft_type == "HOSPITAL_PREARRIVAL")
                .order_by(AiContextDraft.created_at.desc())
                .first()
            )
            if not draft:
                draft = (
                    draft_q.filter(AiContextDraft.draft_type != "HOSPITAL_PREARRIVAL")
                    .order_by(AiContextDraft.created_at.desc())
                    .first()
                )
            has_detailed = bool(
                draft
                and isinstance(getattr(draft, "structured_content", None), dict)
                and draft.structured_content.get("hospital_detailed_summary")
            )
            if not has_detailed:
                res = generate_context_draft(
                    db,
                    acting_user=user,
                    emergency_case_id=case.id,
                    recipient_hospital_id=hosp.id,
                    operation_type="HOSPITAL_DETAILED_CASE_SUMMARY",
                    purpose="Hospital detailed clinical handover brief",
                    run_async=False,
                )
                if res.get("draft"):
                    return {
                        "emergency_case_id": case.id,
                        "latest_task": res["task"],
                        "current_draft": res["draft"],
                        "six_agent_activity": res.get("six_agent_activity", []),
                        "legacy_summary": None,
                    }
    elif user.role == "doctor":
        draft = (
            draft_q.filter(AiContextDraft.draft_type.in_(["DOCTOR_REVIEW", "CONSULTATION_PACKET"]))
            .order_by(AiContextDraft.created_at.desc())
            .first()
        )
        if not draft:
            draft = (
                draft_q.filter(AiContextDraft.draft_type != "HOSPITAL_PREARRIVAL")
                .order_by(AiContextDraft.created_at.desc())
                .first()
            )
        if not draft and case.hospital_id is not None:
            doc_mem = institution_access_service.get_active_staff_membership(db, user)
            if doc_mem and doc_mem.hospital_id == case.hospital_id:
                draft = (
                    draft_q.filter(AiContextDraft.draft_type == "HOSPITAL_PREARRIVAL")
                    .order_by(AiContextDraft.created_at.desc())
                    .first()
                )
    else:
        draft = (
            draft_q.filter(AiContextDraft.draft_type != "HOSPITAL_PREARRIVAL")
            .order_by(AiContextDraft.created_at.desc())
            .first()
        )

    latest_task = (
        db.query(AiIntelligenceTask)
        .filter(AiIntelligenceTask.emergency_case_id == case.id)
        .order_by(AiIntelligenceTask.created_at.desc())
        .first()
    )

    is_family_restricted = (
        user.role == "family"
        and not access_service.has_patient_scope(db, user, case.patient_id, "MEDICAL_REPORT_READ")
    )
    draft_payload = None
    if draft:
        if is_family_restricted:
            draft_payload = {
                "id": draft.id,
                "version": draft.version,
                "draft_type": draft.draft_type,
                "generation_mode": draft.generation_mode,
                "validation_status": draft.validation_status,
                "created_at": draft.created_at.isoformat() if draft.created_at else None,
                "redacted_for_caregiver": True,
                "missing_and_conflicting": (draft.structured_content or {}).get("section_e_missing_and_conflicting", []),
                "disclaimer": (draft.structured_content or {}).get("disclaimer"),
            }
        else:
            draft_payload = serialize_draft(draft, include_content=True)

    return {
        "emergency_case_id": case.id,
        "latest_task": serialize_task(latest_task) if latest_task else None,
        "current_draft": draft_payload,
        "six_agent_activity": compute_six_agent_activity(latest_task, draft) if not is_family_restricted else [],
        "legacy_summary": None if is_family_restricted else case.ai_summary,
    }


def inspect_case_evidence_source(db: Session, case_id: int, source_type: str, source_id: int, user: User) -> dict:
    """Authorized single-source evidence inspection endpoint for clickable doctor/patient citations."""
    case = db.get(EmergencyCase, case_id)
    if not case:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Emergency case not found.")
    require_case_ai_access(db, user, case, need_clinical=True)

    st = source_type.strip().upper()
    restricted_cats: set[str] | None = None
    approved_report_ids: set[int] | None = None
    if user.role == "hospital":
        _, hosp = institution_access_service.require_hospital_permission(db, user, "REFERRAL_REVIEW")
        if case.hospital_id != hosp.id:
            grant = emergency_sharing_service.get_active_hospital_grant(db, case.id, hosp.id)
            if not grant:
                raise HTTPException(status.HTTP_403_FORBIDDEN, "Not authorized to inspect this evidence.")
            restricted_cats = set(grant.approved_categories or [])
            approved_report_ids = set(grant.approved_report_ids or [])
            if st in ("MEDICAL_REPORT", "RPT") and ("SELECTED_REPORTS" not in restricted_cats or source_id not in approved_report_ids):
                raise HTTPException(status.HTTP_403_FORBIDDEN, "Report not included in hospital sharing grant.")
            if st in ("PRESCRIPTION", "RX") and "MEDICATIONS" not in restricted_cats:
                raise HTTPException(status.HTTP_403_FORBIDDEN, "Medications not included in hospital sharing grant.")
            if st in ("DISCHARGE_SUMMARY", "DS"):
                raise HTTPException(status.HTTP_403_FORBIDDEN, "Discharge summary requires hospital case acceptance.")

    if st in ("MEDICAL_REPORT", "RPT"):
        r = db.get(MedicalReport, source_id)
        if not r or r.patient_id != case.patient_id:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Medical report evidence not found for this patient.")
        if user.role in ("patient", "family"):
            access_service.require_patient_scope(db, user, case.patient_id, "MEDICAL_REPORT_READ")
        return {
            "source_type": "MEDICAL_REPORT",
            "source_id": r.id,
            "title": r.title,
            "date": r.report_date,
            "processing_status": getattr(r, "processing_status", "PROCESSED"),
            "extraction_method": getattr(r, "extraction_method", None),
            "page_count": getattr(r, "page_count", None),
            "verification_category": "OCR_EXTRACTED_UNVERIFIED",
            "content": r.extracted_text or "",
            "download_path": f"/api/report/{r.id}/file",
        }
    if st in ("CLINICAL_FACT", "FACT"):
        f = db.get(PatientClinicalFact, source_id)
        if not f or f.patient_id != case.patient_id:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Clinical fact not found.")
        if restricted_cats is not None:
            cat_map = {
                "ALLERGY": "ALLERGIES",
                "MEDICATION": "MEDICATIONS",
                "CONDITION": "CONDITIONS",
                "SURGERY": "CONDITIONS",
                "IMPLANT": "CONDITIONS",
                "CRITICAL_RISK": "CONDITIONS",
            }
            req_cat = cat_map.get((f.fact_type or "").upper(), "CONDITIONS")
            if req_cat not in restricted_cats:
                raise HTTPException(status.HTTP_403_FORBIDDEN, "Clinical fact category not included in sharing grant.")
        return {
            "source_type": "CLINICAL_FACT",
            "source_id": f.id,
            "title": f"{f.fact_type}: {f.fact_value}",
            "date": f.effective_from or (f.created_at.date().isoformat() if f.created_at else None),
            "clinical_status": f.clinical_status,
            "content": f.fact_value,
            "provenance": [p.source_type for p in (f.provenance_records or [])],
        }
    if st in ("INCIDENT_REPORT", "INC"):
        ir = db.get(EmergencyIncidentReport, source_id)
        if not ir or ir.emergency_case_id != case.id:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Incident report not found.")
        if restricted_cats is not None:
            if ir.report_type == "VOICE_TRANSCRIPTION":
                if "EMERGENCY_AUDIO" not in restricted_cats and "EMERGENCY_INCIDENT" not in restricted_cats:
                    raise HTTPException(status.HTTP_403_FORBIDDEN, "Emergency voice incident not shared.")
            elif "EMERGENCY_INCIDENT" not in restricted_cats:
                raise HTTPException(status.HTTP_403_FORBIDDEN, "Emergency incident category not shared.")
        return {
            "source_type": "INCIDENT_REPORT",
            "source_id": ir.id,
            "title": f"Incident Update ({ir.reporter_type})",
            "date": ir.received_at.isoformat() if ir.received_at else None,
            "verification_category": ir.verification_status,
            "content": ir.reported_text,
        }
    if st in ("PRESCRIPTION", "RX"):
        rx = db.get(PrescriptionRecord, source_id)
        if not rx or rx.patient_id != case.patient_id:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Prescription not found.")
        return {
            "source_type": "PRESCRIPTION",
            "source_id": rx.id,
            "title": f"{rx.medication_name} {rx.dosage or ''}".strip(),
            "date": rx.prescription_date,
            "verification_category": rx.verification_status,
            "content": f"{rx.medication_name} {rx.dosage or ''} {rx.frequency or ''}".strip(),
        }
    if st in ("DISCHARGE_SUMMARY", "DS"):
        ds = db.get(DischargeSummary, source_id)
        if not ds or ds.patient_id != case.patient_id:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Discharge summary not found.")
        return {
            "source_type": "DISCHARGE_SUMMARY",
            "source_id": ds.id,
            "title": f"Discharge Summary v{ds.version}",
            "date": ds.discharge_date,
            "verification_category": "CLINICIAN_VERIFIED" if ds.is_current_approved else "UNVERIFIED",
            "content": f"Primary: {ds.primary_diagnosis}. Condition: {ds.discharge_condition}. {ds.clinical_course or ''}".strip(),
        }

    raise HTTPException(status.HTTP_400_BAD_REQUEST, f"Unsupported evidence source_type '{source_type}'.")


def get_ai_task(db: Session, task_id: int, user: User) -> dict:
    task = db.get(AiIntelligenceTask, task_id)
    if not task:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "AI task not found.")
    if task.emergency_case_id:
        case = db.get(EmergencyCase, task.emergency_case_id)
        if case:
            require_case_ai_access(db, user, case, need_clinical=False)
    elif user.role != "admin" and task.patient_id:
        if not access_service.can_access_patient(db, user, task.patient_id, scope="MEDICAL_REPORT_READ"):
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Not authorized for this AI task.")
    return serialize_task(task)


def cancel_ai_task(db: Session, task_id: int, user: User, reason: str | None = None) -> dict:
    task = db.get(AiIntelligenceTask, task_id)
    if not task:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "AI task not found.")
    if task.emergency_case_id:
        case = db.get(EmergencyCase, task.emergency_case_id)
        if case:
            require_case_ai_access(db, user, case, need_clinical=False)
    elif user.role != "admin" and task.requested_by_user_id != user.id:
        if not (task.patient_id and access_service.can_manage_consent(db, user, task.patient_id)):
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Not authorized to cancel this AI task.")

    if task.task_status in ("QUEUED", "RUNNING"):
        task.task_status = "CANCELLED"
        task.error_code = "USER_CANCELLED"
        task.error_detail = reason or "Cancelled by requester"
        task.completed_at = utc_now()
        db.commit()
        db.refresh(task)
    return serialize_task(task)


def get_case_ai_history(db: Session, case_id: int, user: User) -> dict:
    case = db.get(EmergencyCase, case_id)
    if not case:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Emergency case not found.")
    require_case_ai_access(db, user, case, need_clinical=True)
    is_family_restricted = (
        user.role == "family"
        and not access_service.has_patient_scope(db, user, case.patient_id, "MEDICAL_REPORT_READ")
    )
    if is_family_restricted:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "MEDICAL_REPORT_READ scope required to inspect full AI draft history.")

    q = db.query(AiContextDraft).filter(AiContextDraft.emergency_case_id == case.id)
    if user.role == "hospital":
        _, hosp = institution_access_service.require_hospital_permission(db, user, "REFERRAL_REVIEW")
        if case.hospital_id != hosp.id:
            hosp_task_ids = [
                t.id
                for t in db.query(AiIntelligenceTask)
                .filter(
                    AiIntelligenceTask.emergency_case_id == case.id,
                    AiIntelligenceTask.recipient_hospital_id == hosp.id,
                )
                .all()
            ]
            q = q.filter(
                AiContextDraft.draft_type == "HOSPITAL_PREARRIVAL",
                AiContextDraft.task_id.in_(hosp_task_ids),
            )
    else:
        q = q.filter(AiContextDraft.draft_type != "HOSPITAL_PREARRIVAL")
    drafts = q.order_by(AiContextDraft.version.desc()).all()
    tasks = (
        db.query(AiIntelligenceTask)
        .filter(AiIntelligenceTask.emergency_case_id == case.id)
        .order_by(AiIntelligenceTask.created_at.desc())
        .limit(20)
        .all()
    )
    return {
        "emergency_case_id": case.id,
        "drafts": [serialize_draft(d, include_content=False) for d in drafts],
        "tasks": [serialize_task(t) for t in tasks],
    }
