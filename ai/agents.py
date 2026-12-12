"""Six-Agent Evidence-Grounded Healthcare Intelligence Architecture (Prompt 09).

AGENT 01 - EmergencyAgent: Emergency information organization (chronological, observation vs suspicion, never prioritizes or diagnoses).
AGENT 02 - MedicalAgent: Authorized patient/recipient-scoped medical evidence retrieval.
AGENT 03 - SummaryAgent: Evidence-grounded structured context synthesis (Sections A-F + validator).
AGENT 04 - DoctorAgent: Clinical handover & consultation information preparation for authorized doctors.
AGENT 05 - HospitalAgent: Read-only operational readiness intelligence (never routes, accepts, or reserves beds).
AGENT 06 - NotificationAgent: Verified role-aware workflow communication from committed events only.
"""
from __future__ import annotations

import asyncio
from datetime import datetime, timezone
import time
from typing import Any, Protocol


def _utc_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _make_trace(
    agent: str,
    *,
    status: str,
    started_at: str,
    t0: float,
    detail: str,
    input_categories: list[str] | None = None,
    output_category: str = "",
    **extra: Any,
) -> dict[str, Any]:
    return {
        "agent": agent,
        "status": status,
        "started_at": started_at,
        "completed_at": _utc_iso(),
        "duration_ms": round((time.perf_counter() - t0) * 1000, 1),
        "detail": detail,
        "input_categories": input_categories or [],
        "output_category": output_category,
        **extra,
    }

from .rag import RagPipeline
from .schemas import MANDATORY_DISCLAIMER, sanitize_untrusted_text
from .summarizer import synthesize_structured_context

EMERGENCY_TYPES = {"stroke", "cardiac", "trauma", "diabetic", "accident", "other"}
# Hardcoded clinical specialty inference from emergency_type (e.g. "stroke" -> "Neurology") is intentionally
# prohibited; specialty coordination originates strictly from treating-clinician or verified directory selections.
PREP_LOGISTICS_GUARDRAIL = [
    "Confirm symptom onset or last-known-well time with patient or caregiver if available",
    "Verify documented allergies, active medications, and advance directives in Evidence Vault",
    "Confirm treating physician clinical specialty selection and triage priority directly",
]


class Services(Protocol):
    async def log(self, case_id: int, event: str, detail: str) -> None: ...
    async def load_incident_context(self, case_id: int) -> dict[str, Any]: ...
    async def load_authorized_evidence(
        self,
        patient_id: int,
        *,
        case_id: int | None = None,
        recipient_hospital_id: int | None = None,
        requesting_user_id: int | None = None,
        purpose: str = "EMERGENCY_INTELLIGENCE",
    ) -> dict[str, Any]: ...
    async def load_reports(self, patient_id: int) -> list[dict]: ...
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
    ) -> dict[str, Any]: ...
    async def load_hospital_readiness(self, hospital_id: int, case_id: int | None = None) -> dict[str, Any]: ...
    async def load_clinical_packet_context(self, case_id: int, consultation_id: int | None = None) -> dict[str, Any]: ...
    async def dispatch_verified_notification(
        self,
        event_type: str,
        *,
        case_id: int | None = None,
        recipient_user_ids: list[int] | None = None,
        title: str,
        body: str,
        idempotency_key: str | None = None,
    ) -> dict[str, Any]: ...


class EmergencyAgent:
    """AGENT 01: Organizes reported emergency circumstances chronologically.
    Strictly preserves observation vs suspicion vs clinician finding; never infers diagnosis,
    never assigns clinical urgency/severity, and never reserves ICU/OT/specialists."""

    agent_name = "EmergencyAgent"

    async def run(self, s: dict[str, Any], svc: Services) -> dict[str, Any]:
        t0 = time.perf_counter()
        started_at = _utc_iso()
        etype = s.get("emergency_type", "other")
        lat, lng = s.get("lat"), s.get("lng")
        coords_valid = (lat is None and lng is None) or (
            lat is not None and lng is not None and (-90 <= lat <= 90 and -180 <= lng <= 180)
        )
        if etype not in EMERGENCY_TYPES or not coords_valid:
            if s.get("case_id"):
                await svc.log(s["case_id"], "SOS_VALIDATION_FLAG", "Invalid emergency type or GPS coordinates")
            trace = _make_trace(
                self.agent_name,
                status="BLOCKED",
                started_at=started_at,
                t0=t0,
                detail="Invalid emergency type or GPS coordinates.",
                input_categories=["EMERGENCY_CASE", "GPS_LOCATION"],
                output_category="VALIDATION_ERROR",
            )
            return {"error": "invalid_sos", "agent_trace": [*(s.get("agent_trace") or []), trace]}

        raw_ctx = await svc.load_incident_context(s["case_id"]) if s.get("case_id") else {}
        reports = sorted(raw_ctx.get("incident_reports", []), key=lambda x: x.get("received_at") or "")

        reported_observations = []
        suspected_causes = []
        clinician_confirmed = []
        incident_items = []

        for rep in reports:
            txt = sanitize_untrusted_text(rep.get("reported_text") or "")
            ver = rep.get("verification_status", "UNVERIFIED")
            rtype = (rep.get("reporter_type") or "PATIENT").upper()
            src_ref_id = f"INC-{rep['id']}"
            entry = {
                "incident_id": rep["id"],
                "source_ref_id": src_ref_id,
                "reported_at": rep.get("received_at"),
                "observed_at": rep.get("observed_at"),
                "reporter_type": rtype,
                "report_type": rep.get("report_type"),
                "text": txt,
                "verification_status": ver,
                "parent_report_id": rep.get("parent_report_id"),
                "transcription_status": rep.get("transcription_status"),
                "transcription_provenance": rep.get("transcription_provenance"),
            }
            incident_items.append(entry)
            if ver == "CLINICIAN_CONFIRMED":
                clinician_confirmed.append(entry)
            elif any(kw in txt.lower() for kw in ("believe", "suspect", "might be", "possibly", "thinks")):
                suspected_causes.append(entry)
            else:
                reported_observations.append(entry)

        missing_info: list[str] = []
        if lat is None or lng is None:
            missing_info.append("Current patient/incident GPS coordinates are unavailable.")
        if not raw_ctx.get("initial_symptoms") and not incident_items:
            missing_info.append("No initial symptom narrative or witness incident update recorded yet.")
        if not clinician_confirmed:
            missing_info.append("No clinician-confirmed bedside observation recorded yet; field entries remain unverified reports.")

        organized = {
            "case_id": s.get("case_id"),
            "emergency_type": etype,
            "initial_symptoms": sanitize_untrusted_text(raw_ctx.get("initial_symptoms") or s.get("symptoms") or ""),
            "location": {
                "lat": lat,
                "lng": lng,
                "location_source": raw_ctx.get("location_source", "UNAVAILABLE"),
            },
            "reported_observations": reported_observations,
            "suspected_causes": suspected_causes,
            "clinician_confirmed_observations": clinician_confirmed,
            "incident_items": incident_items,
            "missing_information": missing_info,
            "triage_prohibition_note": "Priority & severity must be recorded solely by authorized clinicians.",
        }
        trace = _make_trace(
            self.agent_name,
            status="COMPLETED",
            started_at=started_at,
            t0=t0,
            detail=f"Organized {len(incident_items)} incident report(s) for '{etype}' emergency.",
            input_categories=["EMERGENCY_CASE", "INCIDENT_REPORTS", "GPS_LOCATION"],
            output_category="CHRONOLOGICAL_INCIDENT_CONTEXT",
            incident_count=len(incident_items),
            missing_count=len(missing_info),
        )
        return {"incident_context": organized, "agent_trace": [*(s.get("agent_trace") or []), trace]}


class MedicalAgent:
    """AGENT 02: Retrieves authorized patient-isolated medical evidence prioritizing:
    (A) Current emergency, (B) Safety-critical allergies, (C) Previous emergency episodes,
    (D) Medications & conditions, (E) Pre-indexed MedicalReport chunks & records."""

    agent_name = "MedicalAgent"

    @staticmethod
    def _scan_chunks_for_gaps(bundle: dict[str, Any], missing_cats: list[str]) -> list[str]:
        """Targeted second-pass scan over authorized patient chunks when first pass had category gaps."""
        recovered: list[str] = []
        source_refs = bundle.get("source_refs") or {}
        chunks = bundle.get("stored_chunks") or []
        if not chunks or not missing_cats:
            return recovered

        existing_stmts = {
            (it.get("statement") or "").lower()
            for key in ("investigations", "functional_requirements", "significant_events")
            for it in (bundle.get(key) or [])
        }
        import re

        inv_re = re.compile(
            r"\b(platelet\w*|hb|hemoglobin|wbc|creatinine|cbc|x-ray|xray|mri|ct|dxa|t-score|ultrasound|ecg|spo2|bp|glucose|g/dl|mg/dl)\b",
            re.I,
        )
        func_re = re.compile(
            r"\b(bedbound|mobility|assistance|wheelchair|walker|transfer\w*|functional|caregiver|toileting|feeding|repositioning)\b",
            re.I,
        )

        for ch in chunks:
            rid = f"RPT-{ch.get('medical_report_id')}"
            if rid not in source_refs:
                continue
            raw = sanitize_untrusted_text(ch.get("text") or "")
            for line in raw.splitlines():
                clean = line.strip(" -•*\t")
                if len(clean) < 12 or clean.lower() in existing_stmts:
                    continue
                if "investigations" in missing_cats and inv_re.search(clean):
                    bundle.setdefault("investigations", []).append({
                        "statement": f"Targeted scan ({ch.get('date') or 'undated'}): {clean[:340]}",
                        "source_ref_id": rid,
                        "verification_category": "OCR_EXTRACTED_UNVERIFIED",
                        "source_date": ch.get("date"),
                    })
                    existing_stmts.add(clean.lower())
                    if "investigations" not in recovered:
                        recovered.append("investigations")
                elif "functional_requirements" in missing_cats and func_re.search(clean):
                    bundle.setdefault("functional_requirements", []).append({
                        "statement": f"Targeted scan ({ch.get('date') or 'undated'}): {clean[:340]}",
                        "source_ref_id": rid,
                        "verification_category": "OCR_EXTRACTED_UNVERIFIED",
                        "source_date": ch.get("date"),
                    })
                    existing_stmts.add(clean.lower())
                    if "functional_requirements" not in recovered:
                        recovered.append("functional_requirements")
        return recovered

    async def run(self, s: dict[str, Any], svc: Services) -> dict[str, Any]:
        t0 = time.perf_counter()
        started_at = _utc_iso()
        attempt = int(s.get("retrieval_attempts") or 0) + 1
        targeted_cats = list(s.get("evidence_gaps") or [])

        if attempt > 1 and s.get("evidence_bundle"):
            # Targeted gap scan over already-authorized chunks/evidence without duplicate patient fetch
            bundle = dict(s["evidence_bundle"])
            recovered = self._scan_chunks_for_gaps(bundle, targeted_cats)
            detail = (
                f"Targeted second-pass scan for {targeted_cats}; recovered categories={recovered or ['none']}."
            )
            gaps_next: list[str] = []
        else:
            bundle = await svc.load_authorized_evidence(
                s["patient_id"],
                case_id=s.get("case_id"),
                recipient_hospital_id=s.get("recipient_hospital_id"),
                requesting_user_id=s.get("requesting_user_id"),
                purpose=s.get("purpose") or "EMERGENCY_INTELLIGENCE",
            )
            if s.get("case_id"):
                await svc.log(
                    s["case_id"],
                    "RECORDS_RETRIEVED",
                    f"{len(bundle.get('docs', []))} authorized report(s) and {len(bundle.get('source_refs', {}))} total source(s) retrieved for Patient #{s['patient_id']}",
                )
            gaps_next = []
            if bundle.get("docs") and bundle.get("stored_chunks"):
                if not bundle.get("investigations"):
                    gaps_next.append("investigations")
                if not bundle.get("functional_requirements"):
                    gaps_next.append("functional_requirements")
            detail = (
                f"Retrieved {len(bundle.get('docs', []))} report(s), {len(bundle.get('source_refs', {}))} source(s), "
                f"{len(bundle.get('stored_chunks', []))} chunk(s)."
            )
            if gaps_next:
                detail += f" Flagged gaps {gaps_next} for targeted retrieval pass."

        trace = _make_trace(
            self.agent_name,
            status="COMPLETED",
            started_at=started_at,
            t0=t0,
            detail=detail,
            input_categories=["PATIENT_PROFILE", "CLINICAL_FACTS", "PRESCRIPTIONS", "MEDICAL_REPORTS", "DOCUMENT_CHUNKS"],
            output_category="RETRIEVED_EVIDENCE_BUNDLE",
            retrieval_attempt=attempt,
            targeted_categories=targeted_cats,
            evidence_gaps_detected=gaps_next,
            authorized_sources=len(bundle.get("source_refs", {})),
            preindexed_chunks=len(bundle.get("stored_chunks", [])),
        )
        return {
            "evidence_bundle": bundle,
            "documents": bundle.get("docs", []),
            "retrieval_attempts": attempt,
            "evidence_gaps": gaps_next,
            "targeted_categories": gaps_next,
            "agent_trace": [*(s.get("agent_trace") or []), trace],
        }


class SummaryAgent:
    """AGENT 03: Evidence-grounded medical context synthesis across Sections A-F + conservative validation."""

    agent_name = "SummaryAgent"

    def __init__(
        self,
        rag: RagPipeline,
        api_key: str = "",
        model: str = "",
        provider: str = "",
        ollama_base_url: str = "http://127.0.0.1:11434",
        ollama_model: str = "gemma3:1b",
        ollama_timeout_seconds: int = 120,
        ollama_temperature: float = 0,
        ollama_num_ctx: int = 4096,
        ollama_max_output_tokens: int = 1536,
        llm_retry_attempts: int = 2,
    ):
        self.rag = rag
        self.api_key = api_key
        self.model = model
        self.provider = provider
        self.ollama_base_url = ollama_base_url
        self.ollama_model = ollama_model
        self.ollama_timeout_seconds = ollama_timeout_seconds
        self.ollama_temperature = ollama_temperature
        self.ollama_num_ctx = ollama_num_ctx
        self.ollama_max_output_tokens = ollama_max_output_tokens
        self.llm_retry_attempts = llm_retry_attempts

    async def run(self, s: dict[str, Any], svc: Services) -> dict[str, Any]:
        from .longitudinal import LONGITUDINAL_PROFILE_SUMMARY, summarize_profile

        if s.get("workflow_path") == LONGITUDINAL_PROFILE_SUMMARY:
            summary = await asyncio.to_thread(
                summarize_profile, self, s["longitudinal_evidence"], s["allow_longitudinal_model"],
            )
            return {"longitudinal_summary": summary}
        t0 = time.perf_counter()
        started_at = _utc_iso()
        bundle = s.get("evidence_bundle") or {}
        incident_context = s.get("incident_context") or {
            "emergency_type": s.get("emergency_type", "other"),
            "initial_symptoms": s.get("symptoms") or "",
            "missing_information": [],
        }
        consent = bool(bundle.get("consent_ai_summary", True))
        draft_type = s.get("draft_type") or "EMERGENCY_CONTEXT"
        workflow_path = s.get("workflow_path") or "PATH_A_SOS"
        summary_mode = s.get("summary_mode") or (
            "HOSPITAL_DETAILED_CASE_SUMMARY"
            if (draft_type in ("HOSPITAL_PREARRIVAL", "DOCTOR_REVIEW", "CONSULTATION_PACKET") or workflow_path in ("PATH_E_DOCTOR_REVIEW", "PATH_F_CONSULTATION"))
            else "STANDARD"
        )
        synthesis = await asyncio.to_thread(
            synthesize_structured_context,
            patient_id=s["patient_id"],
            incident_context=incident_context,
            evidence_bundle=bundle,
            rag=self.rag,
            api_key=self.api_key,
            model=self.model,
            external_consent=consent,
            provider=self.provider,
            ollama_base_url=self.ollama_base_url,
            ollama_model=self.ollama_model,
            ollama_timeout_seconds=self.ollama_timeout_seconds,
            ollama_temperature=self.ollama_temperature,
            ollama_num_ctx=self.ollama_num_ctx,
            ollama_max_output_tokens=self.ollama_max_output_tokens,
            llm_retry_attempts=self.llm_retry_attempts,
            summary_mode=summary_mode,
        )
        gen_mode = synthesis["generation_mode"]
        is_fallback = (
            gen_mode == "DETERMINISTIC_FALLBACK"
            and bool(self.provider)
            and self.provider.lower() in ("ollama", "openai")
        )
        trace = _make_trace(
            self.agent_name,
            status="FALLBACK" if is_fallback else "COMPLETED",
            started_at=started_at,
            t0=t0,
            detail=f"Synthesized {summary_mode} via {gen_mode} (validation={synthesis['validation_status']}, sources={len(bundle.get('source_refs', {}))}).",
            input_categories=["CHRONOLOGICAL_INCIDENT_CONTEXT", "RETRIEVED_EVIDENCE_BUNDLE"],
            output_category=summary_mode,
            generation_mode=gen_mode,
            retrieval_mode=synthesis["retrieval_mode"],
            validation_status=synthesis["validation_status"],
        )
        traces = [*(s.get("agent_trace") or []), trace]
        saved = await svc.save_structured_draft(
            task_id=s.get("task_id"),
            case_id=s.get("case_id"),
            patient_id=s["patient_id"],
            consultation_id=s.get("consultation_request_id"),
            draft_type=s.get("draft_type") or "EMERGENCY_CONTEXT",
            synthesis=synthesis,
            agent_trace=traces,
            created_by_user_id=s.get("requesting_user_id"),
        )
        return {
            "brief": synthesis["compat_projection"],
            "structured_synthesis": synthesis,
            "draft": saved,
            "agent_trace": traces,
        }


class DoctorAgent:
    """AGENT 04: Prepares structured clinical handover & junior-to-senior consultation packets
    for authorized physicians. Never selects doctors, assigns cases, diagnoses, or signs handovers."""

    agent_name = "DoctorAgent"

    @staticmethod
    def recommend(
        etype: str,
        brief: dict | None,
        *,
        clinician_specialty: str | None = None,
    ) -> dict:
        """Read-only preparation guardrail. Never infers clinical specialty or treatment orders from emergency_type."""
        checklist = list(PREP_LOGISTICS_GUARDRAIL)
        for a in (brief or {}).get("allergies", [])[:3]:
            if isinstance(a, dict) and a.get("text"):
                checklist.append(f"Flag documented allergy for physician review: {a['text']}")
        for r in (brief or {}).get("critical_risks", [])[:3]:
            if isinstance(r, dict) and r.get("text"):
                checklist.append(f"Verify documented risk note with clinician: {r['text']}")
        chosen_spec = clinician_specialty.strip() if isinstance(clinician_specialty, str) and clinician_specialty.strip() else None
        return {
            "specialty": chosen_spec,
            "advisory_status": "CLINICIAN_SPECIFIED" if chosen_spec else "AWAITING_CLINICIAN_SPECIFICATION",
            "checklist": [{"item": c, "done": False} for c in checklist],
            "advisory_source": "NON_CLINICAL_PREPARATION_GUARDRAIL",
            "disclaimer": MANDATORY_DISCLAIMER,
        }

    @staticmethod
    def _build_priority_groups(
        structured_content: dict[str, Any] | None,
        clinical_ctx: dict[str, Any],
        incident_ctx: dict[str, Any] | None,
    ) -> dict[str, Any]:
        """Organizes authorized clinical evidence for physician review without adding ungrounded assertions."""
        sc = structured_content or {}
        det = sc.get("hospital_detailed_summary") or {}
        allergies = det.get("E_reported_allergies_and_reactions") or (sc.get("section_d_medications_and_allergies") or {}).get("allergies") or []
        meds_block = det.get("F_medication_information") or {}
        active_meds = meds_block.get("active") or (sc.get("section_d_medications_and_allergies") or {}).get("medications") or []
        stopped_meds = meds_block.get("historical_or_stopped") or (sc.get("section_d_medications_and_allergies") or {}).get("reconciled_medications") or []
        prn_meds = meds_block.get("prn") or []

        return {
            "immediate_handover": {
                "current_emergency": incident_ctx or sc.get("section_a_current_emergency") or {},
                "encounter_location": clinical_ctx.get("encounter_location"),
                "signed_assessments": clinical_ctx.get("signed_assessments") or [],
                "critical_allergies": allergies,
                "active_medications": active_meds,
                "significant_events": det.get("D_significant_medical_events") or [],
            },
            "significant_historical": {
                "medical_history": det.get("C_detailed_documented_medical_history") or sc.get("section_c_longitudinal_history") or [],
                "investigation_findings": det.get("H_relevant_investigation_findings") or [],
                "functional_care_requirements": det.get("G_functional_and_care_requirements") or [],
            },
            "detailed_supporting": {
                "stopped_or_historical_medications": stopped_meds,
                "prn_medications": prn_meds,
                "previous_outcomes": det.get("I_previous_approved_outcomes") or sc.get("section_b_previous_emergencies") or [],
                "missing_and_conflicting": det.get("J_missing_and_conflicting_information") or sc.get("section_e_missing_and_conflicting") or [],
                "supporting_evidence_ids": det.get("K_supporting_evidence_ids") or [],
            },
        }

    async def run(self, s: dict[str, Any], svc: Services) -> dict[str, Any]:
        t0 = time.perf_counter()
        started_at = _utc_iso()
        clinical_ctx = (
            await svc.load_clinical_packet_context(s["case_id"], consultation_id=s.get("consultation_request_id"))
            if s.get("case_id")
            else {}
        )
        rec = self.recommend(
            s.get("emergency_type", "other"),
            s.get("brief"),
            clinician_specialty=s.get("clinician_specialty"),
        )
        structured_content = (s.get("structured_synthesis") or {}).get("structured_content")
        priority_groups = self._build_priority_groups(
            structured_content,
            clinical_ctx,
            s.get("incident_context"),
        )
        missing_list = list((structured_content or {}).get("section_e_missing_and_conflicting") or [])
        if not clinical_ctx.get("signed_assessments"):
            missing_list.append({
                "category": "BEDSIDE_ASSESSMENT_PENDING",
                "detail": "No signed initial bedside clinical assessment recorded yet.",
                "requires_confirmation": True,
            })
        packet = {
            "advisory_specialty": rec["specialty"],
            "advisory_checklist": rec["checklist"],
            "doctor": None,  # Never autonomously assigns a doctor
            "encounter_location": clinical_ctx.get("encounter_location"),
            "clinician_signed_assessments": clinical_ctx.get("signed_assessments", []),
            "consultation_context": clinical_ctx.get("consultation"),
            "doctor_priority_groups": priority_groups,
            "ai_context_draft": structured_content,
            "missing_or_unresolved": missing_list,
            "disclaimer": MANDATORY_DISCLAIMER,
        }
        status_val = "COMPLETED" if structured_content else "PARTIAL"
        trace = _make_trace(
            self.agent_name,
            status=status_val,
            started_at=started_at,
            t0=t0,
            detail=f"Prepared clinician priority brief (assessments={len(packet['clinician_signed_assessments'])}, consultation={'yes' if clinical_ctx.get('consultation') else 'no'}).",
            input_categories=["ENCOUNTER_LOCATION", "CLINICAL_ASSESSMENTS", "STRUCTURED_SUMMARY", "CONSULTATION_CONTEXT"],
            output_category="DOCTOR_CASE_INTELLIGENCE",
            assessments_included=len(packet["clinician_signed_assessments"]),
        )
        return {**packet, "doctor_packet": packet, "agent_trace": [*(s.get("agent_trace") or []), trace]}


class HospitalAgent:
    """AGENT 05: Read-only operational readiness explainer integrated with Prompt 05-08 services.
    Operational routing, acceptance, and bed reservation are strictly prohibited."""

    agent_name = "HospitalAgent"

    async def run(self, s: dict[str, Any], svc: Services) -> dict[str, Any]:
        t0 = time.perf_counter()
        started_at = _utc_iso()
        hid = s.get("recipient_hospital_id") or s.get("hospital_id")
        if not hid:
            trace = _make_trace(
                self.agent_name,
                status="SKIPPED",
                started_at=started_at,
                t0=t0,
                detail="No hospital selected yet; readiness check not required.",
                input_categories=["HOSPITAL_SELECTION"],
                output_category="HOSPITAL_READINESS_SNAPSHOT",
            )
            return {"hospital_readiness": None, "agent_trace": [*(s.get("agent_trace") or []), trace]}
        readiness = (await svc.load_hospital_readiness(hid, case_id=s.get("case_id"))) or {}
        trace = _make_trace(
            self.agent_name,
            status="COMPLETED" if readiness.get("found", True) else "PARTIAL",
            started_at=started_at,
            t0=t0,
            detail=f"Checked read-only readiness for Hospital #{hid} ({readiness.get('readiness_summary', 'UNKNOWN')}).",
            input_categories=["HOSPITAL_RESOURCES", "PHYSICAL_UNITS", "DOCTOR_AVAILABILITY"],
            output_category="HOSPITAL_READINESS_SNAPSHOT",
            hospital_id=hid,
            parallel_branch=bool(s.get("parallel_branch")),
        )
        return {"hospital_readiness": readiness, "agent_trace": [*(s.get("agent_trace") or []), trace]}

    async def route(self, s: dict, svc: Services) -> dict:
        raise RuntimeError(
            "Autonomous AI hospital selection is disabled; use referral_service explicit coordination."
        )

    async def reserve(self, s: dict, svc: Services) -> dict:
        raise RuntimeError(
            "Autonomous AI resource reservation is disabled; explicit hospital acceptance is required."
        )


class NotificationAgent:
    """AGENT 06: Role-aware workflow communication strictly derived from committed backend events.
    Never waits on an LLM, never broadcasts PHI globally, never simulates external SMS/FCM delivery."""

    agent_name = "NotificationAgent"

    async def run(self, s: dict[str, Any], svc: Services) -> dict[str, Any]:
        t0 = time.perf_counter()
        started_at = _utc_iso()
        if not s.get("emit_notifications") or not s.get("notify_recipients"):
            trace = _make_trace(
                self.agent_name,
                status="SKIPPED",
                started_at=started_at,
                t0=t0,
                detail="No committed recipient notifications requested on this path.",
                input_categories=["COMMITTED_EVENT"],
                output_category="WORKFLOW_NOTIFICATIONS",
            )
            return {"agent_trace": [*(s.get("agent_trace") or []), trace]}
        res = await svc.dispatch_verified_notification(
            s.get("notify_event_type") or "AI_CONTEXT_READY",
            case_id=s.get("case_id"),
            recipient_user_ids=s.get("notify_recipients"),
            title=s.get("notify_title") or "Medical Context Draft Updated",
            body=s.get("notify_body") or "An evidence-grounded medical context draft is ready for authorized review.",
            idempotency_key=s.get("notify_idempotency_key"),
        )
        trace = _make_trace(
            self.agent_name,
            status="COMPLETED",
            started_at=started_at,
            t0=t0,
            detail=f"Dispatched verified notification(s) to {res.get('created_count', 0)} recipient(s).",
            input_categories=["COMMITTED_EVENT", "RECIPIENT_ACL"],
            output_category="WORKFLOW_NOTIFICATIONS",
            notified_count=res.get("created_count", 0),
        )
        return {"notification_result": res, "agent_trace": [*(s.get("agent_trace") or []), trace]}
