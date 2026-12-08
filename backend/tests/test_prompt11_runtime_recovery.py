"""Prompt 11/11 Runtime Recovery, Reminder Restart Deduplication, WS Revocation & Measured Benchmarks.

Verifies:
- Interrupted AiIntelligenceTask recovery (no duplicate tasks or drafts across simulated restart)
- Medication reminder engine restart catch-up & deduplication after STOP / CHANGE transitions
- Live WebSocket hub staff suspension revocation filtering via Hub
- Measured local performance timings cleanly recorded across core user journeys
"""
import asyncio
from datetime import datetime, timedelta, timezone
import time
import uuid

from app.db import SessionLocal
from app.events import Hub
from app.models import (
    AiContextDraft,
    AiIntelligenceTask,
    EmergencyCase,
    Hospital,
    HospitalStaffMembership,
    MedicationReminderOccurrence,
    MedicationReminderSchedule,
    Patient,
    PatientAccessGrant,
    PrescriptionRecord,
    User,
)
from app.security import create_token, hash_password
from app.services import maps, reminder_service, runner


def _auth(tok: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {tok}"}


def test_interrupted_ai_task_recovery_and_no_duplicate_tasks():
    u = uuid.uuid4().hex[:6]
    with SessionLocal() as db:
        usr = User(email=f"rec_{u}@example.com", password_hash="h", full_name="Recovery Pat", role="patient")
        db.add(usr)
        db.flush()
        pat = Patient(user_id=usr.id, family_code=f"REC{u}".upper()[:10], consent_ai_summary=True)
        db.add(pat)
        db.flush()
        case = EmergencyCase(patient_id=pat.id, emergency_type="cardiac", symptoms="chest pain", status="REQUESTED")
        db.add(case)
        db.flush()

        stuck = AiIntelligenceTask(
            emergency_case_id=case.id,
            patient_id=pat.id,
            requested_by_user_id=usr.id,
            operation_type="SOS_CONTEXT",
            workflow_path="PATH_A_SOS",
            purpose="Simulated crash mid-task",
            task_status="RUNNING",
            attempt_count=1,
            generation_mode="DETERMINISTIC_FALLBACK",
            validation_status="PENDING",
            idempotency_key=f"rec-stuck-{u}",
        )
        exhausted = AiIntelligenceTask(
            emergency_case_id=case.id,
            patient_id=pat.id,
            requested_by_user_id=usr.id,
            operation_type="SOS_CONTEXT",
            workflow_path="PATH_A_SOS",
            purpose="Simulated repeated crash",
            task_status="RUNNING",
            attempt_count=2,
            generation_mode="DETERMINISTIC_FALLBACK",
            validation_status="PENDING",
            idempotency_key=f"rec-exh-{u}",
        )
        db.add_all([stuck, exhausted])
        db.commit()
        stuck_id, exh_id, cid = stuck.id, exhausted.id, case.id

    with SessionLocal() as db:
        res = runner.recover_interrupted_tasks(db, spawn_pending=False)
        db.commit()
        assert res["requeued"] >= 1
        assert res["failed"] >= 1
        t_stuck = db.get(AiIntelligenceTask, stuck_id)
        t_exh = db.get(AiIntelligenceTask, exh_id)
        assert t_stuck.task_status == "QUEUED"
        assert t_stuck.error_code == "RECOVERED_AFTER_INTERRUPT"
        assert t_exh.task_status == "FAILED"
        assert t_exh.error_code == "PROCESS_INTERRUPTED"

    asyncio.run(runner.execute_ai_task(stuck_id))
    with SessionLocal() as db:
        t_stuck = db.get(AiIntelligenceTask, stuck_id)
        assert t_stuck.task_status in ("COMPLETED", "FAILED")
        task_rows = db.query(AiIntelligenceTask).filter(AiIntelligenceTask.emergency_case_id == cid).count()
        assert task_rows == 2
        if t_stuck.output_draft_id:
            draft = db.get(AiContextDraft, t_stuck.output_draft_id)
            assert draft is not None


def test_reminder_restart_catchup_deduplicated_and_obsolete_suppressed():
    u = uuid.uuid4().hex[:6]
    now = datetime.now(timezone.utc).replace(second=0, microsecond=0)
    with SessionLocal() as db:
        usr = User(email=f"remrec_{u}@example.com", password_hash="h", full_name="Rem Rec Pat", role="patient")
        db.add(usr)
        db.flush()
        pat = Patient(user_id=usr.id, family_code=f"RR{u}".upper()[:10])
        db.add(pat)
        db.flush()

        rx_active = PrescriptionRecord(
            patient_id=pat.id,
            recorded_by_user_id=usr.id,
            medication_name=f"Atorvastatin-{u}",
            dosage="20 mg",
            frequency="Once daily",
            status="ACTIVE",
        )
        rx_stopped = PrescriptionRecord(
            patient_id=pat.id,
            recorded_by_user_id=usr.id,
            medication_name=f"Aspirin-Old-{u}",
            dosage="75 mg",
            frequency="Once daily",
            status="DISCONTINUED",
        )
        db.add_all([rx_active, rx_stopped])
        db.flush()

        due_time = (now - timedelta(minutes=10)).strftime("%H:%M")
        today_str = now.strftime("%Y-%m-%d")
        sched_active = MedicationReminderSchedule(
            patient_id=pat.id,
            prescription_record_id=rx_active.id,
            created_by_user_id=usr.id,
            medication_name=rx_active.medication_name,
            display_instructions="20 mg Once daily",
            scheduled_local_time=due_time,
            reminder_times=[due_time],
            timezone="UTC",
            recurrence_type="DAILY",
            start_date=today_str,
            status="ACTIVE",
        )
        sched_cancelled = MedicationReminderSchedule(
            patient_id=pat.id,
            prescription_record_id=rx_stopped.id,
            created_by_user_id=usr.id,
            medication_name=rx_stopped.medication_name,
            display_instructions="75 mg Once daily",
            scheduled_local_time=due_time,
            reminder_times=[due_time],
            timezone="UTC",
            recurrence_type="DAILY",
            start_date=today_str,
            status="CANCELLED",
        )
        db.add_all([sched_active, sched_cancelled])
        db.commit()
        sa_id, sc_id = sched_active.id, sched_cancelled.id

        pass1 = reminder_service.process_due_reminders(db, now=now)
        occ_after_1 = db.query(MedicationReminderOccurrence).filter(MedicationReminderOccurrence.schedule_id == sa_id).all()
        pass2 = reminder_service.process_due_reminders(db, now=now)
        assert pass1["generated_occurrences"] >= 1
        assert pass2["generated_occurrences"] == 0

        occ_active = db.query(MedicationReminderOccurrence).filter(MedicationReminderOccurrence.schedule_id == sa_id).all()
        occ_cancelled = db.query(MedicationReminderOccurrence).filter(MedicationReminderOccurrence.schedule_id == sc_id).all()
        assert len(occ_active) == len(occ_after_1) >= 1
        assert len(occ_cancelled) == 0


def test_websocket_revocation_prevents_live_delivery():
    u = uuid.uuid4().hex[:6]
    with SessionLocal() as db:
        u_pat = User(email=f"ws_p_{u}@example.com", password_hash="h", full_name="WS Pat", role="patient")
        u_fam = User(email=f"ws_f_{u}@example.com", password_hash="h", full_name="WS Fam", role="family")
        u_hosp = User(email=f"ws_h_{u}@example.com", password_hash="h", full_name="WS Hosp", role="hospital")
        db.add_all([u_pat, u_fam, u_hosp])
        db.flush()
        hosp = Hospital(name=f"WS Hosp {u}", address="1 WS Rd", city="Pune", status="VERIFIED")
        db.add(hosp)
        db.flush()
        u_hosp.hospital_id = hosp.id
        mem = HospitalStaffMembership(
            hospital_id=hosp.id,
            user_id=u_hosp.id,
            staff_role="EMERGENCY_COORDINATOR",
            membership_status="ACTIVE",
        )
        db.add(mem)
        pat = Patient(user_id=u_pat.id, family_code=f"WS{u}".upper()[:10])
        db.add(pat)
        db.flush()
        case = EmergencyCase(patient_id=pat.id, hospital_id=hosp.id, emergency_type="trauma", status="REQUESTED")
        db.add(case)
        db.flush()
        fam_grant = PatientAccessGrant(
            patient_id=pat.id,
            grantee_user_id=u_fam.id,
            granted_by_user_id=u_pat.id,
            scope="EMERGENCY_STATUS_READ",
            status="ACTIVE",
        )
        db.add(fam_grant)
        db.commit()
        cid, hid, mem_id, fg_id, pat_id, pat_uid, fam_uid, hosp_uid = (
            case.id,
            hosp.id,
            mem.id,
            fam_grant.id,
            pat.id,
            u_pat.id,
            u_fam.id,
            u_hosp.id,
        )

    class _DummyWS:
        def __init__(self):
            self.messages = []

        async def send_text(self, text: str):
            self.messages.append(text)

    mgr = Hub()
    ws_pat = _DummyWS()
    ws_fam = _DummyWS()
    ws_hosp = _DummyWS()
    mgr.clients = [
        (ws_pat, {"user_id": pat_uid, "role": "patient"}),
        (ws_fam, {"user_id": fam_uid, "role": "family"}),
        (ws_hosp, {"user_id": hosp_uid, "role": "hospital", "hospital_id": hid}),
    ]

    asyncio.run(mgr.emit("TEST_SHARED_EVENT", {"case_id": cid, "patient_id": pat_id, "hospital_id": hid}, step=1))
    assert len(ws_pat.messages) == 1
    assert len(ws_fam.messages) == 1
    assert len(ws_hosp.messages) == 1

    # Revoke caregiver PatientAccessGrant + suspend hospital staff membership
    with SessionLocal() as db:
        m = db.get(HospitalStaffMembership, mem_id)
        m.membership_status = "SUSPENDED"
        fg = db.get(PatientAccessGrant, fg_id)
        fg.status = "REVOKED"
        db.commit()

    asyncio.run(mgr.emit("TEST_AFTER_REVOKE", {"case_id": cid, "patient_id": pat_id, "hospital_id": hid}, step=2))
    assert len(ws_pat.messages) == 2
    assert len(ws_fam.messages) == 1
    assert len(ws_hosp.messages) == 1


def test_measured_core_endpoint_benchmarks(client):
    u = uuid.uuid4().hex[:6]
    pw = "BenchPass123!"
    with SessionLocal() as db:
        u_pat = User(email=f"bench_{u}@example.com", password_hash=hash_password(pw), full_name="Bench User", role="patient")
        db.add(u_pat)
        db.flush()
        pat = Patient(user_id=u_pat.id, family_code=f"BN{u}".upper()[:10], consent_ai_summary=True)
        db.add(pat)
        db.commit()
        tok = create_token(u_pat)

    t0 = time.perf_counter()
    assert client.get("/health").status_code == 200
    health_ms = (time.perf_counter() - t0) * 1000

    t1 = time.perf_counter()
    assert client.post("/api/auth/login", json={"email": f"bench_{u}@example.com", "password": pw}).status_code == 200
    login_ms = (time.perf_counter() - t1) * 1000

    t2 = time.perf_counter()
    r_sos = client.post(
        "/api/emergency/sos",
        headers=_auth(tok),
        json={"emergency_type": "cardiac", "symptoms": "Chest tightness", "idempotency_key": f"bench-sos-{u}"},
    )
    sos_ms = (time.perf_counter() - t2) * 1000
    assert r_sos.status_code in (200, 201)
    cid = r_sos.json()["id"]

    t3 = time.perf_counter()
    assert client.get(f"/api/emergency/{cid}/hospital-discovery", headers=_auth(tok)).status_code == 200
    discover_ms = (time.perf_counter() - t3) * 1000

    print(
        f"\n[PROMPT11_BENCHMARK] health={health_ms:.1f}ms login={login_ms:.1f}ms "
        f"sos={sos_ms:.1f}ms discover_hospitals={discover_ms:.1f}ms"
    )
    assert health_ms < 2000
    assert login_ms < 5000
    assert sos_ms < 5000
    assert discover_ms < 5000


def test_geoapify_routing_and_geocoding_fallback(client, monkeypatch):
    from app.config import get_settings

    # Verify /api/maps/geocode requires authentication
    assert client.get("/api/maps/geocode?q=Pune").status_code == 401

    u = uuid.uuid4().hex[:6]
    with SessionLocal() as db:
        usr = User(email=f"geo_{u}@example.com", password_hash="h", full_name="Geo User", role="patient")
        db.add(usr)
        db.commit()
        tok = create_token(usr)

    # Without provider key -> honest UNAVAILABLE response
    no_key = client.get("/api/maps/geocode?q=Ruby+Hall+Pune", headers=_auth(tok))
    assert no_key.status_code == 200
    assert no_key.json()["available"] is False

    # With Geoapify key configured & deterministic mocked provider response
    s = get_settings()
    monkeypatch.setattr(s, "geoapify_api_key", "unit-test-geoapify-key")

    async def _fake_route(lat1, lng1, lat2, lng2, api_key):
        assert api_key == "unit-test-geoapify-key"
        return 3.42, 9

    monkeypatch.setattr(maps, "_geoapify_route", _fake_route)
    est = asyncio.run(maps.estimate_travel(18.5204, 73.8567, 18.5314, 73.8446))
    assert est["available"] is True
    assert est["distance_type"] == "ROUTE_DISTANCE"
    assert est["eta_source"] == "GEOAPIFY_ROUTING"
    assert est["route_distance_km"] == 3.42
    assert est["eta_minutes"] == 9
    assert client.get("/health").json()["capabilities"]["maps"] == "geoapify_routing"
