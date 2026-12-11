import logging
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, Query
from fastapi.middleware.cors import CORSMiddleware

from . import models  # noqa: F401 - registers models on Base.metadata
from .config import get_settings
from .db import check_db_health
from .security import current_user
from .services import maps
from .routers import (
    admin,
    ai_routes,
    auth,
    clinical_coordination,
    doctor,
    emergency,
    family_care,
    hospital,
    hospital_encounters,
    hospital_inventory,
    hospital_registry,
    hospital_staff,
    households,
    institution_onboarding,
    notifications,
    patient,
    post_emergency,
    referrals,
)
from .ws import router as ws_router

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
settings = get_settings()


@asynccontextmanager
async def lifespan(application: FastAPI):
    import asyncio

    from .services import reminder_service
    from .services.runner import bind_loop, health_task_recovery_loop, recover_interrupted_tasks, unbind_loop
    from .infrastructure.firebase.client import get_firebase_app

    if settings.app_env != "test":
        get_firebase_app()
    bind_loop(asyncio.get_running_loop())
    workers = []
    if settings.app_env != "test" and settings.background_workers_enabled:
        async def _deferred_startup_recovery():
            try:
                await asyncio.to_thread(recover_interrupted_tasks, spawn_pending=True)
            except Exception as exc:  # noqa: BLE001 - never block API startup on external quota/network errors
                logging.getLogger("lifeline.startup").warning("Deferred startup task recovery skipped: %s", exc)

        workers.append(asyncio.create_task(_deferred_startup_recovery()))
        workers.append(asyncio.create_task(reminder_service.reminder_worker_loop(interval_seconds=180)))
        workers.append(asyncio.create_task(health_task_recovery_loop(interval_seconds=180)))
    application.state.background_workers = workers
    try:
        yield
    finally:
        unbind_loop()
        for worker_task in workers:
            worker_task.cancel()
        for worker_task in workers:
            try:
                await worker_task
            except asyncio.CancelledError:
                pass


app = FastAPI(
    title="LifeLine AI API",
    description="Patient-Triggered Emergency Pre-Arrival Intelligence. AI never diagnoses; it only summarises "
                "uploaded records with citations. Doctors make all clinical decisions.",
    version="0.6.0",
    lifespan=lifespan,
)
app.add_middleware(CORSMiddleware, allow_origins=[o.strip() for o in settings.cors_origins.split(",") if o.strip()],
                   allow_credentials=True, allow_methods=["*"], allow_headers=["*"])


try:
    from google.api_core.exceptions import ResourceExhausted as _FirestoreResourceExhausted, RetryError as _FirestoreRetryError
except Exception:  # pragma: no cover
    _FirestoreResourceExhausted = None
    _FirestoreRetryError = None

if _FirestoreResourceExhausted is not None:
    from fastapi.responses import JSONResponse as _JSONResponse

    @app.exception_handler(_FirestoreResourceExhausted)
    async def _firestore_quota_handler(_request, _exc):
        return _JSONResponse(
            status_code=503,
            content={
                "detail": "Cloud Firestore daily read quota exceeded (429 RESOURCE_EXHAUSTED). Wait for daily quota reset or upgrade Firebase billing.",
            },
        )

    @app.exception_handler(_FirestoreRetryError)
    async def _firestore_retry_handler(_request, exc):
        return _JSONResponse(
            status_code=503,
            content={"detail": f"Cloud Firestore request timed out or quota exceeded: {exc}"},
        )


@app.get("/health", tags=["System"])
@app.get("/api/health", tags=["System"])
def health():
    from pathlib import Path
    import httpx

    cur = get_settings()
    db_ok = check_db_health()
    upload_path = Path(cur.upload_dir)
    try:
        upload_path.mkdir(parents=True, exist_ok=True)
        storage_ok = upload_path.is_dir()
    except Exception:
        storage_ok = False

    ollama_reachable = False
    ollama_model_available = False
    ollama_embedding_available = False
    need_ollama = cur.llm_provider.lower() == "ollama" or cur.embedding_provider.lower() == "ollama"
    if need_ollama:
        try:
            with httpx.Client(timeout=2.0) as client:
                response = client.get(cur.ollama_base_url.rstrip("/") + "/api/tags")
                response.raise_for_status()
                ollama_reachable = True
                names = {item.get("name") for item in response.json().get("models", [])}
                base_names = {n.split(":")[0] for n in names if n}
                ollama_model_available = cur.ollama_model in names or cur.ollama_model in base_names
                emb_name = cur.ollama_embedding_model
                ollama_embedding_available = emb_name in names or emb_name in base_names
        except Exception:
            ollama_reachable = False

    maps_cap = (
        "geoapify_routing"
        if cur.geoapify_api_key.strip()
        else ("google_distance_matrix" if cur.google_maps_api_key.strip() else "haversine_fallback")
    )
    core_ok = db_ok and storage_ok
    return {
        "status": "ok" if core_ok else "degraded",
        "service": "lifeline-ai-backend",
        "version": app.version,
        "database": "connected" if db_ok else "unreachable",
        "database_provider": "firestore",
        "firebase_mode": cur.firebase_mode,
        "firebase_project_id": cur.firebase_project_id,
        "storage": "ready" if storage_ok else "unavailable",
        "background_workers": "running" if any(
            not task.done() for task in getattr(app.state, "background_workers", [])
        ) else "stopped",
        "capabilities": {
            "ai_provider": (
                "ollama"
                if cur.llm_provider.lower() == "ollama"
                else ("openai" if cur.openai_api_key.strip() else "deterministic_fallback")
            ),
            "embedding_provider": cur.embedding_provider,
            "embedding_model": (
                cur.ollama_embedding_model
                if cur.embedding_provider.lower() == "ollama"
                else ("hashing-384" if cur.embedding_provider.lower() == "hashing" else cur.openai_embedding_model)
            ),
            "ollama": {
                "configured": cur.llm_provider.lower() == "ollama",
                "reachable": ollama_reachable,
                "model": cur.ollama_model,
                "model_available": ollama_model_available,
                "embedding_model": cur.ollama_embedding_model,
                "embedding_model_available": ollama_embedding_available,
            },
            "fallback": "deterministic",
            "maps": maps_cap,
            "storage_backend": cur.storage_backend,
            "sms_push": "mocked_in_app_only",
        },
    }


@app.get("/api/maps/geocode")
async def geocode_location(
    q: str = Query(..., min_length=3, max_length=240, description="Address or place query"),
    _: models.User = Depends(current_user),
):
    """Resolves an address into coordinates via configured Geoapify Geocoding API without leaking API keys."""
    result = await maps.geocode_address(q)
    if not result:
        return {
            "available": False,
            "provider": "UNAVAILABLE",
            "detail": "Geocoding unavailable (provider unconfigured or address not matched).",
        }
    return result


for r in (
    auth.router,
    patient.router,
    emergency.router,
    doctor.router,
    hospital.router,
    hospital_inventory.router,
    hospital_encounters.router,
    hospital_staff.router,
    hospital_registry.router,
    clinical_coordination.router,
    institution_onboarding.router,
    admin.router,
    ai_routes.router,
    ai_routes.domain_router,
    notifications.router,
    referrals.router,
    post_emergency.router,
    post_emergency.follow_up_router,
    households.router,
    family_care.router,
):
    app.include_router(r, prefix="/api")
app.include_router(ws_router)  # /ws (unprefixed - kept at root for simple reverse-proxy rules)
