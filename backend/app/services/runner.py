"""Asynchronous Six-Agent AI Task Runner & Safe Lifecycle Manager (Prompt 09)."""
import asyncio
from datetime import datetime, timedelta, timezone
import logging

from ai.embeddings import get_embedder
from ai.graph import build_pipeline
from ai.longitudinal import LONGITUDINAL_PROFILE_SUMMARY
from ai.rag import RagPipeline

from ..cache import cache_get, cache_set
from ..config import get_settings
from ..db import IntegrityError, SessionLocal
from ..models import AiIntelligenceTask, EmergencyCase, User
from . import access_service, document_tasks, emergency_sharing_service, longitudinal_summary, ops, pipeline_services

log = logging.getLogger("lifeline.pipeline")
_tasks: set[asyncio.Task] = set()
_pipeline = None
_loop: asyncio.AbstractEventLoop | None = None
HEALTH_TASK_MODES = {LONGITUDINAL_PROFILE_SUMMARY, document_tasks.MODE}


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def bind_loop(loop: asyncio.AbstractEventLoop) -> None:
    """Called from FastAPI lifespan startup."""
    global _loop
    _loop = loop


def unbind_loop() -> None:
    """Clears the bound loop cleanly on lifespan shutdown so subsequent TestClients never reuse closed loops."""
    global _loop
    _loop = None
    for t in list(_tasks):
        if not t.done():
            t.cancel()
    _tasks.clear()


def spawn(coro) -> None:
    """Schedule a coroutine onto the active event loop safely, avoiding closed-loop failures."""
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        loop = None
    if loop is _loop and loop is not None and not loop.is_closed():
        t = loop.create_task(coro)
        _tasks.add(t)
        t.add_done_callback(_tasks.discard)
    elif _loop is not None and not _loop.is_closed():
        asyncio.run_coroutine_threadsafe(coro, _loop)
    else:  # pragma: no cover - no active bound loop (direct CLI / sync context)
        try:
            asyncio.run(coro)
        except Exception:  # noqa: BLE001
            log.debug("Could not execute background coroutine without bound loop")


def get_rag() -> RagPipeline:
    s = get_settings()
    return RagPipeline(get_embedder(
        s.openai_api_key,
        s.openai_embedding_model,
        cache_get,
        cache_set,
        provider=s.embedding_provider,
        ollama_base_url=s.ollama_base_url,
        ollama_model=s.ollama_embedding_model,
    ))


def get_pipeline():
    global _pipeline
    if _pipeline is None:
        s = get_settings()
        _pipeline = build_pipeline(
            pipeline_services.DbServices(),
            get_rag(),
            s.openai_api_key,
            s.openai_model,
            provider=s.llm_provider,
            ollama_base_url=s.ollama_base_url,
            ollama_model=s.ollama_model,
            ollama_timeout_seconds=s.ollama_timeout_seconds,
            ollama_temperature=s.ollama_temperature,
            ollama_num_ctx=s.ollama_num_ctx,
            ollama_max_output_tokens=s.ollama_max_output_tokens,
            llm_retry_attempts=s.llm_retry_attempts,
        )
    return _pipeline


def reset_pipeline_cache() -> None:
    global _pipeline
    _pipeline = None


async def execute_ai_task(task_id: int) -> None:
    """Executes a persisted AiIntelligenceTask with timeout/retry, access revalidation, and truthful fallback."""

    def load_and_start(db):
        t = db.get(AiIntelligenceTask, task_id)
        if not t or t.task_status in ("CANCELLED", "COMPLETED"):
            return None
        if t.operation_type == document_tasks.MODE:
            if t.task_status != "QUEUED":
                return None
            t.task_status = "RUNNING"
            t.attempt_count = (t.attempt_count or 0) + 1
            t.started_at = utc_now()
            t.lease_expires_at = t.started_at + timedelta(minutes=5)
            return {"document_attempt": t.attempt_count}
        if t.operation_type == LONGITUDINAL_PROFILE_SUMMARY:
            if t.task_status != "QUEUED":
                return None
            evidence = longitudinal_summary.authorized_snapshot(db, t)
            if evidence is None:
                return None
            t.task_status = "RUNNING"
            t.attempt_count = (t.attempt_count or 0) + 1
            t.started_at = utc_now()
            t.lease_expires_at = t.started_at + timedelta(minutes=2)
            return {
                "workflow_path": LONGITUDINAL_PROFILE_SUMMARY,
                "longitudinal_evidence": evidence[0],
                "allow_longitudinal_model": evidence[1],
            }, t.attempt_count
        c = db.get(EmergencyCase, t.emergency_case_id) if t.emergency_case_id else None
        # Revalidate requester access before running (including grant-scoped candidate hospitals)!
        if t.requested_by_user_id and c:
            u = db.get(User, t.requested_by_user_id)
            if not u or u.role == "admin":
                ok_req = False
            elif u.role == "hospital" and t.recipient_hospital_id and c.hospital_id != t.recipient_hospital_id:
                ok_req = (
                    u.hospital_id == t.recipient_hospital_id
                    and emergency_sharing_service.get_active_hospital_grant(db, c.id, t.recipient_hospital_id) is not None
                )
            else:
                ok_req = access_service.can_access_case(db, u, c)
            if not ok_req:
                t.task_status = "CANCELLED"
                t.error_code = "ACCESS_REVOKED"
                t.error_detail = "Authorization revoked prior to task execution."
                t.completed_at = utc_now()
                return None

        t.task_status = "RUNNING"
        t.attempt_count = (t.attempt_count or 0) + 1
        t.started_at = t.started_at or utc_now()
        return {
            "task_id": t.id,
            "workflow_path": t.workflow_path,
            "case_id": t.emergency_case_id,
            "patient_id": t.patient_id,
            "consultation_request_id": t.consultation_request_id,
            "recipient_hospital_id": t.recipient_hospital_id,
            "hospital_id": c.hospital_id if c else None,
            "requesting_user_id": t.requested_by_user_id,
            "purpose": t.purpose or t.operation_type,
            "draft_type": (
                "CONSULTATION_PACKET"
                if t.consultation_request_id
                else (
                    "HOSPITAL_PREARRIVAL"
                    if t.recipient_hospital_id
                    else ("DOCTOR_REVIEW" if t.operation_type in ("DOCTOR_REVIEW", "DOCTOR_ASSIGNMENT") else "EMERGENCY_CONTEXT")
                )
            ),
            "summary_mode": (
                "HOSPITAL_DETAILED_CASE_SUMMARY"
                if (
                    t.recipient_hospital_id
                    or t.workflow_path in ("PATH_E_DOCTOR_REVIEW", "PATH_F_CONSULTATION")
                    or t.operation_type in ("HOSPITAL_PREARRIVAL", "HOSPITAL_DETAILED_CASE_SUMMARY", "DOCTOR_REVIEW", "DOCTOR_ASSIGNMENT", "CONSULTATION_PACKET")
                )
                else "STANDARD"
            ),
            "emergency_type": c.emergency_type if c else "other",
            "symptoms": c.symptoms if c else "",
            "lat": c.current_lat if c else None,
            "lng": c.current_lng if c else None,
            "agent_trace": [],
        }

    state = None
    try:
        try:
            state = await pipeline_services._in_db(load_and_start)
        except IntegrityError:
            return
        if not state:
            return
        if isinstance(state, tuple):
            workflow, attempt = state
            result = await asyncio.wait_for(get_pipeline().run(workflow), timeout=40.0)
            await pipeline_services._in_db(lambda db: longitudinal_summary.publish(db, task_id, attempt, result["longitudinal_summary"]))
            return
        if "document_attempt" in state:
            principal = await asyncio.to_thread(document_tasks.execute, task_id, state["document_attempt"])
            if principal:
                try:
                    summary_task, created = await pipeline_services._in_db(lambda db: longitudinal_summary.request(db, *principal))
                    if created:
                        spawn(execute_ai_task(summary_task.id))
                except IntegrityError:
                    pass
            return
        final_state = await asyncio.wait_for(get_pipeline().run(state), timeout=60.0)
        if isinstance(final_state, dict) and final_state.get("agent_trace"):
            def sync_final_trace(db):
                t = db.get(AiIntelligenceTask, task_id)
                if t and t.task_status == "COMPLETED":
                    t.agent_trace = list(final_state["agent_trace"])
            await pipeline_services._in_db(sync_final_trace)
    except Exception as exc:  # noqa: BLE001 - SOS/clinical flow remains unblocked; mark task FAILED honestly
        log.exception("AI task %s failed (%s)", task_id, type(exc).__name__)

        def mark_failed(db):
            t = db.get(AiIntelligenceTask, task_id)
            if t and t.operation_type in HEALTH_TASK_MODES:
                attempt = state[1] if isinstance(state, tuple) else (state or {}).get("document_attempt")
                if t.task_status != "RUNNING" or t.attempt_count != attempt:
                    return
            if t and t.task_status not in ("COMPLETED", "CANCELLED"):
                t.task_status = "FAILED"
                t.error_code = type(exc).__name__[:60]
                t.error_detail = str(exc)[:400]
                t.completed_at = utc_now()
            if t and t.emergency_case_id:
                ops.log_event(
                    db,
                    t.emergency_case_id,
                    "AI_PIPELINE_FAILED",
                    f"{type(exc).__name__}: AI task failed safely without blocking emergency coordination.",
                    "ai_info",
                )

        try:
            await pipeline_services._in_db(mark_failed)
        except Exception:  # noqa: BLE001
            log.warning("Could not persist FAILED state for AI task %s", task_id)


def enqueue_case_intelligence(
    case_id: int,
    *,
    workflow_path: str = "PATH_A_SOS",
    operation_type: str = "SOS_CONTEXT",
    requesting_user_id: int | None = None,
    recipient_hospital_id: int | None = None,
    consultation_request_id: int | None = None,
    idempotency_key: str | None = None,
) -> int | None:
    """Creates an AiIntelligenceTask cleanly in QUEUED state and schedules execution non-blockingly."""
    task_id: int | None = None
    with SessionLocal() as db:
        c = db.get(EmergencyCase, case_id)
        if not c:
            return None
        if idempotency_key:
            existing = db.query(AiIntelligenceTask).filter(AiIntelligenceTask.idempotency_key == idempotency_key).first()
            if existing:
                return existing.id
        t = AiIntelligenceTask(
            emergency_case_id=c.id,
            patient_id=c.patient_id,
            consultation_request_id=consultation_request_id,
            recipient_hospital_id=recipient_hospital_id,
            requested_by_user_id=requesting_user_id,
            operation_type=operation_type,
            workflow_path=workflow_path,
            purpose=f"Background {operation_type}",
            task_status="QUEUED",
            generation_mode="DETERMINISTIC_FALLBACK",
            validation_status="PENDING",
            idempotency_key=idempotency_key,
            created_at=utc_now(),
        )
        db.add(t)
        db.commit()
        db.refresh(t)
        task_id = t.id

    if task_id is not None:
        spawn(execute_ai_task(task_id))
    return task_id


def start_case(case_id: int) -> None:
    """Non-blocking SOS background intelligence hook (PATH_A_SOS)."""
    enqueue_case_intelligence(case_id, workflow_path="PATH_A_SOS", operation_type="SOS_CONTEXT")


def recover_interrupted_tasks(db=None, *, spawn_pending: bool = True) -> dict[str, int]:
    """Recover QUEUED/RUNNING AiIntelligenceTask rows left incomplete by an abrupt restart without duplicating rows."""
    own_session = db is None
    sess = db if db is not None else SessionLocal()
    requeued = 0
    failed = 0
    to_spawn: list[int] = []
    try:
        interrupted = (
            sess.query(AiIntelligenceTask)
            .filter(AiIntelligenceTask.task_status.in_(["QUEUED", "RUNNING"]))
            .order_by(AiIntelligenceTask.id.asc())
            .all()
        )
        for t in interrupted:
            if t.task_status == "RUNNING":
                if t.operation_type in HEALTH_TASK_MODES and t.lease_expires_at and t.lease_expires_at > utc_now():
                    continue
                if (t.attempt_count or 0) >= 2:
                    t.task_status = "FAILED"
                    t.error_code = "PROCESS_INTERRUPTED"
                    t.error_detail = "Task exceeded retry budget across process restart."
                    t.completed_at = utc_now()
                    failed += 1
                    continue
                t.task_status = "QUEUED"
                t.error_code = "RECOVERED_AFTER_INTERRUPT"
                t.error_detail = "Re-queued automatically after worker interruption."
            requeued += 1
            to_spawn.append(t.id)
        if own_session:
            sess.commit()
        else:
            sess.flush()
    finally:
        if own_session:
            sess.close()

    if spawn_pending:
        for tid in to_spawn:
            spawn(execute_ai_task(tid))
    return {"requeued": requeued, "failed": failed}


async def health_task_recovery_loop(interval_seconds=20):
    def find_expired(db):
        rows = db.query(AiIntelligenceTask).filter(
            AiIntelligenceTask.operation_type.in_(list(HEALTH_TASK_MODES)),
            AiIntelligenceTask.task_status.in_(["QUEUED", "RUNNING"]),
        ).all()
        ready = []
        for task in rows:
            if task.task_status == "RUNNING":
                if task.lease_expires_at and task.lease_expires_at > utc_now():
                    continue
                if task.attempt_count >= 2:
                    task.task_status = "FAILED"
                    task.error_code = "PROCESS_INTERRUPTED"
                    task.completed_at = utc_now()
                    continue
                task.task_status = "QUEUED"
            ready.append(task.id)
        return ready

    while True:
        await asyncio.sleep(interval_seconds)
        try:
            for task_id in await pipeline_services._in_db(find_expired):
                spawn(execute_ai_task(task_id))
        except IntegrityError:
            continue
        except Exception as exc:
            if "Quota" in str(exc) or "ResourceExhausted" in type(exc).__name__:
                log.warning("Health task recovery backed off due to Firestore quota limit")
                await asyncio.sleep(300)
            else:
                log.exception("Could not recover leased health tasks")
