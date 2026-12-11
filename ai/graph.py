"""Event-driven conditional LangGraph orchestration across the Six-Agent architecture (Prompt 09).

Workflow paths:
- PATH_A_SOS: EmergencyAgent -> MedicalAgent -> SummaryAgent (-> NotificationAgent if authorized recipients)
- PATH_B_INCIDENT: EmergencyAgent -> MedicalAgent -> SummaryAgent
- PATH_C_HOSPITAL_DISCOVERY: HospitalAgent (read-only readiness explanation)
- PATH_E_DOCTOR_REVIEW: EmergencyAgent -> MedicalAgent -> SummaryAgent -> DoctorAgent
- PATH_F_CONSULTATION: EmergencyAgent -> MedicalAgent -> SummaryAgent -> DoctorAgent
"""
from __future__ import annotations

from typing import Any, TypedDict

from .agents import (
    DoctorAgent,
    EmergencyAgent,
    HospitalAgent,
    MedicalAgent,
    NotificationAgent,
    Services,
    SummaryAgent,
)
from .rag import RagPipeline
from .longitudinal import LONGITUDINAL_PROFILE_SUMMARY


class PipelineState(TypedDict, total=False):
    workflow_path: str
    task_id: int | None
    case_id: int | None
    patient_id: int
    consultation_request_id: int | None
    recipient_hospital_id: int | None
    hospital_id: int | None
    requesting_user_id: int | None
    purpose: str
    draft_type: str
    emergency_type: str
    symptoms: str
    lat: float | None
    lng: float | None
    incident_context: dict
    evidence_bundle: dict
    documents: list
    brief: dict
    structured_synthesis: dict
    draft: dict
    doctor_packet: dict
    hospital_readiness: dict
    emit_notifications: bool
    notify_recipients: list[int]
    notify_event_type: str
    notify_title: str
    notify_body: str
    notify_idempotency_key: str | None
    agent_trace: list
    error: str
    longitudinal_evidence: list
    allow_longitudinal_model: bool
    longitudinal_summary: dict


def _route_after_emergency(s: PipelineState) -> str:
    if s.get("error"):
        return "__end__"
    path = s.get("workflow_path") or "PATH_A_SOS"
    if path == "PATH_C_HOSPITAL_DISCOVERY":
        return "hospital_agent"
    return "medical_agent"


def _route_after_summary(s: PipelineState) -> str:
    path = s.get("workflow_path") or "PATH_A_SOS"
    if path in ("PATH_E_DOCTOR_REVIEW", "PATH_F_CONSULTATION"):
        return "doctor_agent"
    if s.get("emit_notifications"):
        return "notification_agent"
    return "__end__"


def _route_after_doctor(s: PipelineState) -> str:
    if s.get("emit_notifications"):
        return "notification_agent"
    return "__end__"


def build_pipeline(
    svc: Services,
    rag: RagPipeline,
    api_key: str = "",
    model: str = "",
    provider: str = "",
    ollama_base_url: str = "http://127.0.0.1:11434",
    ollama_model: str = "qwen2.5:1.5b",
    ollama_timeout_seconds: int = 120,
    ollama_temperature: float = 0,
    ollama_num_ctx: int = 2048,
    ollama_max_output_tokens: int = 768,
    llm_retry_attempts: int = 2,
):
    """Conditional, event-driven multi-agent orchestration (information-only)."""
    emergency = EmergencyAgent()
    medical = MedicalAgent()
    summary = SummaryAgent(
        rag,
        api_key,
        model,
        provider=provider,
        ollama_base_url=ollama_base_url,
        ollama_model=ollama_model,
        ollama_timeout_seconds=ollama_timeout_seconds,
        ollama_temperature=ollama_temperature,
        ollama_num_ctx=ollama_num_ctx,
        ollama_max_output_tokens=ollama_max_output_tokens,
        llm_retry_attempts=llm_retry_attempts,
    )
    doctor = DoctorAgent()
    hospital = HospitalAgent()
    notifier = NotificationAgent()

    async def n_emergency(s):
        return await emergency.run(s, svc)

    async def n_medical(s):
        return await medical.run(s, svc)

    async def n_summary(s):
        return await summary.run(s, svc)

    async def n_doctor(s):
        return await doctor.run(s, svc)

    async def n_hospital(s):
        return await hospital.run(s, svc)

    async def n_notify(s):
        return await notifier.run(s, svc)

    def _entry_router(s: PipelineState) -> str:
        path = s.get("workflow_path") or "PATH_A_SOS"
        if path == LONGITUDINAL_PROFILE_SUMMARY:
            return "summary_agent"
        if path == "PATH_C_HOSPITAL_DISCOVERY":
            return "hospital_agent"
        if path in ("PATH_E_DOCTOR_REVIEW", "PATH_F_CONSULTATION") and not s.get("case_id"):
            return "medical_agent"
        return "emergency_agent"

    try:
        from langgraph.graph import END, StateGraph

        g = StateGraph(PipelineState)
        g.add_node("emergency_agent", n_emergency)
        g.add_node("medical_agent", n_medical)
        g.add_node("summary_agent", n_summary)
        g.add_node("doctor_agent", n_doctor)
        g.add_node("hospital_agent", n_hospital)
        g.add_node("notification_agent", n_notify)

        g.set_conditional_entry_point(
            _entry_router,
            {
                "hospital_agent": "hospital_agent",
                "medical_agent": "medical_agent",
                "emergency_agent": "emergency_agent",
                "summary_agent": "summary_agent",
            },
        )
        g.add_conditional_edges(
            "emergency_agent",
            _route_after_emergency,
            {"__end__": END, "hospital_agent": "hospital_agent", "medical_agent": "medical_agent"},
        )
        g.add_edge("medical_agent", "summary_agent")
        g.add_conditional_edges(
            "summary_agent",
            _route_after_summary,
            {"doctor_agent": "doctor_agent", "notification_agent": "notification_agent", "__end__": END},
        )
        g.add_conditional_edges(
            "doctor_agent",
            _route_after_doctor,
            {"notification_agent": "notification_agent", "__end__": END},
        )
        g.add_edge("hospital_agent", END)
        g.add_edge("notification_agent", END)
        graph = g.compile()

        class LangGraphRunner:
            engine = "langgraph"

            async def run(self, state: dict) -> dict[str, Any]:
                return await graph.ainvoke(state)

        return LangGraphRunner()
    except ImportError:
        class SequentialFallbackRunner:
            engine = "conditional_sequential"

            async def run(self, state: dict) -> dict[str, Any]:
                step = _entry_router(state)
                if step == "summary_agent":
                    return {**state, **(await n_summary(state))}
                if step == "hospital_agent":
                    return {**state, **(await n_hospital(state))}
                if step == "emergency_agent":
                    state = {**state, **(await n_emergency(state))}
                    if state.get("error"):
                        return state
                state = {**state, **(await n_medical(state))}
                state = {**state, **(await n_summary(state))}
                nxt = _route_after_summary(state)
                if nxt == "doctor_agent":
                    state = {**state, **(await n_doctor(state))}
                if state.get("emit_notifications"):
                    state = {**state, **(await n_notify(state))}
                return state

        return SequentialFallbackRunner()
