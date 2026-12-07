"""Information-only DB access for ai.agents in worker threads + post-commit WebSocket broadcasts."""
import asyncio
from typing import Callable

from ..config import get_settings
from ..db import SessionLocal
from ..events import hub
from ..models import EmergencyCase, MedicalReport, Patient
from . import ops

settings = get_settings()


def _in_db(fn: Callable):
    def run():
        with SessionLocal() as db:
            out = fn(db)
            db.commit()
            return out
    return asyncio.to_thread(run)


class DbServices:
    """Information-only pipeline adapter. Operational assignments, capacity writes, and
    lifecycle transitions are strictly prohibited in AI background execution."""

    async def _emit(self, event: str, case_id: int, **data):
        info = await _in_db(lambda db: ops.event_info(db.get(EmergencyCase, case_id)) if db.get(EmergencyCase, case_id) else None)
        if info:
            await hub.emit(event, info, **data)

    async def log(self, case_id, event, detail):
        await _in_db(lambda db: ops.log_event(db, case_id, event, detail, "ai_info"))

    async def save_priority(self, case_id: int, priority: int):
        def work(db):
            c = db.get(EmergencyCase, case_id)
            if c and c.status in ("CREATED", "INITIATED", "INTAKE_IN_PROGRESS", "COORDINATION_ACTIVE"):
                c.priority = priority
                ops.log_event(db, case_id, "PRIORITY_ASSESSED", f"Rule-based priority P{priority} assessed (non-diagnostic)", "ai_info")
        await _in_db(work)

    async def set_status(self, case_id, status, detail, event):
        raise RuntimeError("AI pipeline cannot advance operational emergency status.")

    async def route_hospital(self, case_id):
        raise RuntimeError("AI automatic hospital routing is disabled; explicit hospital acceptance is required.")

    async def load_reports(self, patient_id):
        def work(db):
            p = db.get(Patient, patient_id)
            if not p or not p.consent_ai_summary:
                return []
            rs = (
                db.query(MedicalReport)
                .filter(MedicalReport.patient_id == patient_id, MedicalReport.extracted_text.isnot(None))
                .order_by(MedicalReport.report_date.desc())
                .all()
            )
            return [{"id": r.id, "title": r.title, "date": r.report_date, "text": r.extracted_text} for r in rs if r.extracted_text.strip()]
        return await _in_db(work)

    async def save_summary(self, case_id, brief):
        def work(db):
            c = db.get(EmergencyCase, case_id)
            if not c:
                return None
            c.ai_summary = brief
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
            await self._emit("SummaryGenerated", case_id, generated_by=generated_by, draft=True)

    async def assign_doctor(self, case_id, specialty, checklist):
        raise RuntimeError("AI automatic doctor assignment is disabled; use explicit doctor assignment.")

    async def reserve(self, case_id, needs):
        raise RuntimeError("AI automatic resource reservation is disabled; use referral acceptance / resource_service.")

    async def notify_all(self, case_id, event, message):
        raise RuntimeError("AI autonomous readiness notifications are disabled.")
