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
import time
from typing import Any, Protocol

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
        etype = s.get("emergency_type", "other")
        lat, lng = s.get("lat"), s.get("lng")
        coords_valid = (lat is None and lng is None) or (
            lat is not None and lng is not None and (-90 <= lat <= 90 and -180 <= lng <= 180)
        )
        if etype not in EMERGENCY_TYPES or not coords_valid:
            if s.get("case_id"):
                await svc.log(s["case_id"], "SOS_VALIDATION_FLAG", "Invalid emergency type or GPS coordinates")
            return {"error": "invalid_sos"}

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
        trace = {
            "agent": self.agent_name,
            "status": "COMPLETED",
            "duration_ms": round((time.perf_counter() - t0) * 1000, 1),
            "incident_count": len(incident_items),
        }
        return {"incident_context": organized, "agent_trace": [*(s.get("agent_trace") or []), trace]}


class MedicalAgent:
    """AGENT 02: Retrieves authorized patient-isolated medical evidence prioritizing:
    (A) Current emergency, (B) Safety-critical allergies, (C) Previous emergency episodes,
    (D) Medications & conditions, (E) Pre-indexed MedicalReport chunks & records."""

    agent_name = "MedicalAgent"

    async def run(self, s: dict[str, Any], svc: Services) -> dict[str, Any]:
        t0 = time.perf_counter()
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
        trace = {
            "agent": self.agent_name,
            "status": "COMPLETED",
            "duration_ms": round((time.perf_counter() - t0) * 1000, 1),
            "authorized_sources": len(bundle.get("source_refs", {})),
            "preindexed_chunks": len(bundle.get("stored_chunks", [])),
        }
        return {
            "evidence_bundle": bundle,
            "documents": bundle.get("docs", []),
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
        bundle = s.get("evidence_bundle") or {}
        incident_context = s.get("incident_context") or {
            "emergency_type": s.get("emergency_type", "other"),
            "initial_symptoms": s.get("symptoms") or "",
            "missing_information": [],
        }
        consent = bool(bundle.get("consent_ai_summary", True))
        draft_type = s.get("draft_type") or "EMERGENCY_CONTEXT"
        summary_mode = s.get("summary_mode") or (
            "HOSPITAL_DETAILED_CASE_SUMMARY" if draft_type == "HOSPITAL_PREARRIVAL" else "STANDARD"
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
        trace = {
            "agent": self.agent_name,
            "status": "COMPLETED",
            "duration_ms": round((time.perf_counter() - t0) * 1000, 1),
            "generation_mode": synthesis["generation_mode"],
            "retrieval_mode": synthesis["retrieval_mode"],
            "validation_status": synthesis["validation_status"],
        }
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

    async def run(self, s: dict[str, Any], svc: Services) -> dict[str, Any]:
        t0 = time.perf_counter()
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
        packet = {
            "advisory_specialty": rec["specialty"],
            "advisory_checklist": rec["checklist"],
            "doctor": None,  # Never autonomously assigns a doctor
            "encounter_location": clinical_ctx.get("encounter_location"),
            "clinician_signed_assessments": clinical_ctx.get("signed_assessments", []),
            "consultation_context": clinical_ctx.get("consultation"),
            "ai_context_draft": s.get("structured_synthesis", {}).get("structured_content"),
            "missing_or_unresolved": (s.get("structured_synthesis", {}).get("structured_content") or {}).get(
                "section_e_missing_and_conflicting", []
            ),
            "disclaimer": MANDATORY_DISCLAIMER,
        }
        trace = {
            "agent": self.agent_name,
            "status": "COMPLETED",
            "duration_ms": round((time.perf_counter() - t0) * 1000, 1),
            "assessments_included": len(packet["clinician_signed_assessments"]),
        }
        return {**packet, "doctor_packet": packet, "agent_trace": [*(s.get("agent_trace") or []), trace]}


class HospitalAgent:
    """AGENT 05: Read-only operational readiness explainer integrated with Prompt 05-08 services.
    Operational routing, acceptance, and bed reservation are strictly prohibited."""

    agent_name = "HospitalAgent"

    async def run(self, s: dict[str, Any], svc: Services) -> dict[str, Any]:
        t0 = time.perf_counter()
        hid = s.get("recipient_hospital_id") or s.get("hospital_id")
        if not hid:
            return {"hospital_readiness": None, "agent_trace": s.get("agent_trace") or []}
        readiness = await svc.load_hospital_readiness(hid, case_id=s.get("case_id"))
        trace = {
            "agent": self.agent_name,
            "status": "COMPLETED",
            "duration_ms": round((time.perf_counter() - t0) * 1000, 1),
            "hospital_id": hid,
        }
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
        if not s.get("emit_notifications") or not s.get("notify_recipients"):
            trace = {"agent": self.agent_name, "status": "SKIPPED_NO_RECIPIENTS", "duration_ms": 0.0}
            return {"agent_trace": [*(s.get("agent_trace") or []), trace]}
        res = await svc.dispatch_verified_notification(
            s.get("notify_event_type") or "AI_CONTEXT_READY",
            case_id=s.get("case_id"),
            recipient_user_ids=s.get("notify_recipients"),
            title=s.get("notify_title") or "Medical Context Draft Updated",
            body=s.get("notify_body") or "An evidence-grounded medical context draft is ready for authorized review.",
            idempotency_key=s.get("notify_idempotency_key"),
        )
        trace = {
            "agent": self.agent_name,
            "status": "COMPLETED",
            "duration_ms": round((time.perf_counter() - t0) * 1000, 1),
            "notified_count": res.get("created_count", 0),
        }
        return {"notification_result": res, "agent_trace": [*(s.get("agent_trace") or []), trace]}
