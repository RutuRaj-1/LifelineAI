"""Comprehensive Regression Suite for Prompt 02/11:
Critical Architecture Correction, Emergency Pipeline Stabilization & Authoritative Operational Workflow.
"""
from datetime import datetime, timedelta, timezone
import asyncio
import uuid
import pytest
from fastapi import HTTPException
from app.sqlalchemy_compat import IntegrityError

from app.db import SessionLocal
from app.models import (
    ActivityLog,
    CaregiverRelationship,
    Doctor,
    EmergencyCase,
    EmergencyIncidentReport,
    Hospital,
    HospitalDepartment,
    HospitalResource,
    HospitalStaffMembership,
    Patient,
    PatientAccessGrant,
    ReferralRequest,
    ResourceReservation,
    User,
)
from app.security import create_token, hash_password
from app.services import referral_service, resource_service
from app.services.pipeline_services import DbServices
from ai.agents import DoctorAgent, HospitalAgent


def _auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def p2_env(client):
    """Isolated multi-actor fixture for Prompt 02 governance & architecture verification."""
    db = SessionLocal()
    now = datetime.now(timezone.utc)
    u = uuid.uuid4().hex[:6]

    u_pat1 = User(email=f"p2_pat1_{u}@example.com", password_hash=hash_password("Pass1234!"), full_name="Pat One", role="patient")
    u_pat2 = User(email=f"p2_pat2_{u}@example.com", password_hash=hash_password("Pass1234!"), full_name="Pat Two", role="patient")
    u_fam1 = User(email=f"p2_fam1_{u}@example.com", password_hash=hash_password("Pass1234!"), full_name="Fam One", role="family")
    u_admin = User(email=f"p2_admin_{u}@example.com", password_hash=hash_password("Pass1234!"), full_name="Sys Admin", role="admin")
    db.add_all([u_pat1, u_pat2, u_fam1, u_admin])
    db.flush()

    pat1 = Patient(user_id=u_pat1.id, gender="M", blood_group="O+", family_code=f"P2A{u}".upper()[:10], consent_ai_summary=True)
    pat2 = Patient(user_id=u_pat2.id, gender="F", blood_group="A+", family_code=f"P2B{u}".upper()[:10], consent_ai_summary=True)
    db.add_all([pat1, pat2])
    db.flush()
    rel = CaregiverRelationship(
        patient_id=pat1.id,
        caregiver_user_id=u_fam1.id,
        relationship_type="SPOUSE",
        authority_type="PATIENT_DELEGATED",
        status="ACTIVE",
        requested_by_user_id=u_pat1.id,
        accepted_by_user_id=u_pat1.id,
    )
    db.add(rel)
    db.flush()
    for sc in ("EMERGENCY_TRIGGER", "EMERGENCY_STATUS_READ", "INCIDENT_REPORT_CREATE"):
        db.add(PatientAccessGrant(
            patient_id=pat1.id,
            grantee_user_id=u_fam1.id,
            caregiver_relationship_id=rel.id,
            scope=sc,
            status="ACTIVE",
            granted_by_user_id=u_pat1.id,
        ))

    h_a = Hospital(name=f"P2 Alpha Hosp {u}", address="1 Alpha Rd", city="Pune", lat=18.52, lng=73.85, status="VERIFIED")
    h_b = Hospital(name=f"P2 Beta Hosp {u}", address="2 Beta Rd", city="Pune", lat=18.54, lng=73.87, status="VERIFIED")
    db.add_all([h_a, h_b])
    db.flush()

    u_hosp_a = User(email=f"p2_ha_{u}@example.com", password_hash=hash_password("Pass1234!"), full_name="Alpha Staff", role="hospital", hospital_id=h_a.id)
    u_hosp_b = User(email=f"p2_hb_{u}@example.com", password_hash=hash_password("Pass1234!"), full_name="Beta Staff", role="hospital", hospital_id=h_b.id)
    u_doc_a = User(email=f"p2_doca_{u}@example.com", password_hash=hash_password("Pass1234!"), full_name="Dr Alpha", role="doctor", hospital_id=h_a.id)
    u_doc_b = User(email=f"p2_docb_{u}@example.com", password_hash=hash_password("Pass1234!"), full_name="Dr Beta", role="doctor", hospital_id=h_b.id)
    db.add_all([u_hosp_a, u_hosp_b, u_doc_a, u_doc_b])
    db.flush()

    doc_a = Doctor(user_id=u_doc_a.id, hospital_id=h_a.id, specialty="Cardiology", credential_status="VERIFIED", is_available=True)
    doc_b = Doctor(user_id=u_doc_b.id, hospital_id=h_b.id, specialty="Emergency Medicine", credential_status="VERIFIED", is_available=True)
    dept_a = HospitalDepartment(hospital_id=h_a.id, department_name="ED", department_code="ED", operational_status="ACTIVE")
    dept_b = HospitalDepartment(hospital_id=h_b.id, department_name="ED", department_code="ED", operational_status="ACTIVE")
    db.add_all([doc_a, doc_b, dept_a, dept_b])
    db.flush()
    db.add_all([
        HospitalStaffMembership(hospital_id=h_a.id, user_id=u_hosp_a.id, staff_role="EMERGENCY_COORDINATOR", membership_status="ACTIVE"),
        HospitalStaffMembership(hospital_id=h_b.id, user_id=u_hosp_b.id, staff_role="EMERGENCY_COORDINATOR", membership_status="ACTIVE"),
        HospitalStaffMembership(hospital_id=h_a.id, user_id=u_doc_a.id, staff_role="DOCTOR", membership_status="ACTIVE"),
        HospitalStaffMembership(hospital_id=h_b.id, user_id=u_doc_b.id, staff_role="DOCTOR", membership_status="ACTIVE"),
    ])
    db.flush()

    res_a = HospitalResource(
        hospital_id=h_a.id,
        department_id=dept_a.id,
        resource_type="ICU_BED",
        total=10,
        available=6,
        staffed_capacity=8,
        occupied_count=2,
        maintenance_count=0,
        operational_status="FUNCTIONAL",
        last_verified_at=now - timedelta(minutes=5),
        freshness_window_minutes=60,
    )
    res_b = HospitalResource(
        hospital_id=h_b.id,
        department_id=dept_b.id,
        resource_type="ICU_BED",
        total=10,
        available=0,
        staffed_capacity=0,
        occupied_count=0,
        maintenance_count=0,
        operational_status="FUNCTIONAL",
        last_verified_at=now - timedelta(minutes=5),
        freshness_window_minutes=60,
    )
    db.add_all([res_a, res_b])
    db.commit()

    data = {
        "pat1_id": pat1.id,
        "pat2_id": pat2.id,
        "h_a_id": h_a.id,
        "h_b_id": h_b.id,
        "doc_a_id": doc_a.id,
        "doc_b_id": doc_b.id,
        "res_a_id": res_a.id,
        "res_b_id": res_b.id,
        "t_pat1": create_token(u_pat1),
        "t_pat2": create_token(u_pat2),
        "t_fam1": create_token(u_fam1),
        "t_admin": create_token(u_admin),
        "t_ha": create_token(u_hosp_a),
        "t_hb": create_token(u_hosp_b),
        "t_doc_a": create_token(u_doc_a),
        "t_doc_b": create_token(u_doc_b),
        "u_fam1_id": u_fam1.id,
        "u_doc_a_id": u_doc_a.id,
    }
    db.close()
    return data


# ==============================================================================
# A. SOS INITIATION & COORDINATION VISIBILITY
# ==============================================================================

def test_sos_creates_unassigned_case_and_works_when_ai_fails(client, p2_env, monkeypatch):
    # Force information-only AI runner to fail without affecting SOS creation
    from app.services import runner
    monkeypatch.setattr(runner, "get_pipeline", lambda: (_ for _ in ()).throw(RuntimeError("Simulated AI failure")))

    resp = client.post(
        "/api/emergency/sos",
        json={
            "emergency_type": "cardiac",
            "symptoms": "Chest tightness",
            "lat": 18.521,
            "lng": 73.851,
            "patient_id": p2_env["pat1_id"],
            "origin_type": "FAMILY_ASSISTED",
            "idempotency_key": f"p2-sos-fail-ai-{uuid.uuid4().hex[:6]}",
        },
        headers=_auth(p2_env["t_fam1"]),
    )
    assert resp.status_code == 201, resp.text
    case = resp.json()
    case_id = case["id"]

    assert case["status"] == "CREATED"
    assert case["hospital"] is None
    assert case["doctor"] is None
    assert case["eta_minutes"] is None
    assert case["reserved_resources"] == []
    assert case["patient"]["id"] == p2_env["pat1_id"]

    # Verify initiator identity stored separately from patient identity on incident report
    with SessionLocal() as db:
        inc = db.query(EmergencyIncidentReport).filter_by(emergency_case_id=case_id).first()
        assert inc is not None
        assert inc.reporter_user_id == p2_env["u_fam1_id"]
        assert inc.reporter_role == "family"
        # Fake summary was NOT invented on AI failure
        c_row = db.get(EmergencyCase, case_id)
        assert c_row.ai_summary is None

    # Unrelated doctor must NOT see unassigned case without explicit EmergencyCaseAccessGrant
    doc_cases_before = client.get("/api/doctor/cases", headers=_auth(p2_env["t_doc_a"]))
    assert doc_cases_before.status_code == 200
    assert not any(c["id"] == case_id for c in doc_cases_before.json())

    # Grant explicit coordinating doctor access -> now doctor sees the case
    gr = client.post(
        f"/api/emergency/{case_id}/clinician-access",
        json={"doctor_user_id": p2_env["u_doc_a_id"]},
        headers=_auth(p2_env["t_pat1"]),
    )
    assert gr.status_code == 201
    doc_cases = client.get("/api/doctor/cases", headers=_auth(p2_env["t_doc_a"]))
    assert doc_cases.status_code == 200
    assert any(c["id"] == case_id for c in doc_cases.json())


def test_sos_idempotency_rejects_cross_patient_key_reuse(client, p2_env):
    key = f"p2-shared-key-{uuid.uuid4().hex[:6]}"
    r1 = client.post(
        "/api/emergency",
        json={"emergency_type": "trauma", "lat": 18.52, "lng": 73.85},
        headers=_auth(p2_env["t_pat1"]),
    )
    assert r1.status_code == 201

    r2 = client.post(
        "/api/emergency/sos",
        json={"emergency_type": "stroke", "lat": 18.53, "lng": 73.86, "idempotency_key": key},
        headers=_auth(p2_env["t_pat2"]),
    )
    assert r2.status_code == 201

    r3 = client.post(
        "/api/emergency/sos",
        json={"emergency_type": "stroke", "lat": 18.53, "lng": 73.86, "patient_id": p2_env["pat1_id"], "idempotency_key": key},
        headers=_auth(p2_env["t_fam1"]),
    )
    assert r3.status_code == 409


# ==============================================================================
# B. AGENT OPERATIONAL RESTRICTIONS & READ-ONLY AI ENDPOINTS
# ==============================================================================

def test_legacy_agent_operational_methods_blocked():
    svc = DbServices()
    hosp_agent = HospitalAgent()
    doc_agent = DoctorAgent()

    with pytest.raises(RuntimeError):
        asyncio.run(svc.route_hospital(1))
    with pytest.raises(RuntimeError):
        asyncio.run(svc.assign_doctor(1, "Cardiology", []))
    with pytest.raises(RuntimeError):
        asyncio.run(svc.reserve(1, ["ER_BED"]))
    with pytest.raises(RuntimeError):
        asyncio.run(svc.set_status(1, "ROOM_RESERVED", "bad", "RoomReserved"))
    with pytest.raises(RuntimeError):
        asyncio.run(hosp_agent.route({"case_id": 1}, svc))
    with pytest.raises(RuntimeError):
        asyncio.run(hosp_agent.reserve({"case_id": 1, "emergency_type": "cardiac"}, svc))

    # DoctorAgent.run returns advisory packet only; never infers clinical specialty or assigns a doctor
    doc_out = asyncio.run(doc_agent.run({"emergency_type": "stroke", "brief": None}, svc))
    assert doc_out["doctor"] is None
    assert doc_out["advisory_specialty"] is None


def test_ai_recommend_is_read_only_and_hospital_reserve_blocks_unaccepted_case(client, p2_env):
    r_sos = client.post(
        "/api/emergency/sos",
        json={"emergency_type": "stroke", "lat": 18.52, "lng": 73.85, "idempotency_key": f"p2-ro-{uuid.uuid4().hex[:6]}"},
        headers=_auth(p2_env["t_pat1"]),
    )
    case_id = r_sos.json()["id"]
    client.post(
        f"/api/emergency/{case_id}/clinician-access",
        json={"doctor_user_id": p2_env["u_doc_a_id"]},
        headers=_auth(p2_env["t_pat1"]),
    )

    r_rec = client.post("/api/ai/recommend", json={"case_id": case_id}, headers=_auth(p2_env["t_doc_a"]))
    assert r_rec.status_code == 200
    assert r_rec.json()["specialty"] is None
    assert r_rec.json()["advisory_status"] == "AWAITING_CLINICIAN_SPECIFICATION"

    # Recommend MUST NOT mutate case, hospital, doctor, or resource
    case_check = client.get(f"/api/emergency/{case_id}", headers=_auth(p2_env["t_pat1"])).json()
    assert case_check["status"] == "CREATED"
    assert case_check["hospital"] is None
    assert case_check["doctor"] is None

    # /hospital/reserve MUST block unaccepted cases and unrelated hospitals
    r_res = client.post(
        "/api/hospital/reserve",
        json={"case_id": case_id, "resource_type": "ICU_BED"},
        headers=_auth(p2_env["t_ha"]),
    )
    assert r_res.status_code in (404, 409)


# ==============================================================================
# C. OPERATIONAL RESOURCE CAPACITY SAFETY
# ==============================================================================

def test_resource_capacity_zero_unknown_stale_suspended_and_double_count_guards(client, p2_env):
    with SessionLocal() as db:
        res_a = db.get(HospitalResource, p2_env["res_a_id"])
        res_b = db.get(HospitalResource, p2_env["res_b_id"])

        # 1. Zero staffed capacity MUST yield 0 even if physical total = 10 (never 0 or total!)
        assert res_b.total == 10
        assert res_b.staffed_capacity == 0
        assert resource_service.calculate_usable_capacity(res_b, 0) == 0
        ok_b, _ = resource_service.is_resource_reservable(db, res_b)
        assert ok_b is False

        with pytest.raises(HTTPException) as exc_zero:
            resource_service.create_reservation_hold(db, res_b.id, 1, idempotency_key=f"zero-{uuid.uuid4().hex[:6]}")
        assert exc_zero.value.status_code == 409

        # 2. Missing (None) staffed capacity MUST NOT fall back to physical total
        res_b.staffed_capacity = None
        db.commit()
        assert resource_service.calculate_usable_capacity(res_b, 0) == 0
        ok_unk, _ = resource_service.is_resource_reservable(db, res_b)
        assert ok_unk is False

        # 3. Full occupancy -> 0
        res_b.staffed_capacity = 5
        res_b.occupied_count = 4
        res_b.maintenance_count = 1
        assert resource_service.calculate_usable_capacity(res_b, 0) == 0

        # Reset Hospital B resource to unknown staffed capacity (None) to verify projection preserves None
        res_b.staffed_capacity = None
        res_b.occupied_count = 0
        res_b.maintenance_count = 0
        db.commit()

        # 4. Stale resource -> cannot reserve
        res_a.last_verified_at = datetime.now(timezone.utc) - timedelta(hours=3)
        db.commit()
        with pytest.raises(HTTPException) as exc_stale:
            resource_service.create_reservation_hold(db, res_a.id, 1, idempotency_key=f"stale-{uuid.uuid4().hex[:6]}")
        assert exc_stale.value.status_code == 409

        # 5. Unstaffed / suspended status -> 0 and rejected
        res_a.last_verified_at = datetime.now(timezone.utc)
        res_a.operational_status = "UNSTAFFED"
        db.commit()
        assert resource_service.calculate_usable_capacity(res_a, 0) == 0
        with pytest.raises(HTTPException) as exc_susp:
            resource_service.create_reservation_hold(db, res_a.id, 1, idempotency_key=f"susp-{uuid.uuid4().hex[:6]}")
        assert exc_susp.value.status_code == 409

        # 6. Restore FUNCTIONAL and verify idempotency payload mismatch is rejected (409)
        res_a.operational_status = "FUNCTIONAL"
        c_tmp = EmergencyCase(patient_id=p2_env["pat1_id"], emergency_type="cardiac", lat=18.52, lng=73.85, status="REFERRAL_IN_PROGRESS")
        db.add(c_tmp)
        db.flush()
        ref_tmp = ReferralRequest(emergency_case_id=c_tmp.id, hospital_id=p2_env["h_a_id"], request_reference=f"P2-CAP-{uuid.uuid4().hex[:6]}", status="SENT")
        db.add(ref_tmp)
        db.commit()
        key = f"payload-check-{uuid.uuid4().hex[:6]}"
        hold, created = resource_service.create_reservation_hold(
            db, res_a.id, 1, referral_request_id=ref_tmp.id, idempotency_key=key
        )
        assert created is True
        with pytest.raises(HTTPException) as exc_mismatch:
            resource_service.create_reservation_hold(
                db, res_a.id, 2, referral_request_id=ref_tmp.id, idempotency_key=key
            )
        assert exc_mismatch.value.status_code == 409
        resource_service.release_reservation(db, hold.id, reason="Test cleanup")
        c_tmp.status = "CANCELLED"
        db.commit()

    # Verify eligibility projection does NOT report 0 or None as physical total (10)
    sos = client.post(
        "/api/emergency/sos",
        json={"emergency_type": "cardiac", "lat": 18.52, "lng": 73.85, "idempotency_key": f"p2-elig-{uuid.uuid4().hex[:6]}"},
        headers=_auth(p2_env["t_pat1"]),
    )
    elig_case_id = sos.json()["id"]
    client.post(
        f"/api/emergency/{elig_case_id}/clinician-access",
        json={"doctor_user_id": p2_env["u_doc_a_id"]},
        headers=_auth(p2_env["t_pat1"]),
    )
    elig = client.get(f"/api/emergency/{elig_case_id}/referral-eligibility?requested_resource_type=ICU_BED", headers=_auth(p2_env["t_doc_a"])).json()
    b_entry = next(h for h in elig["eligible_hospitals"] if h["hospital_id"] == p2_env["h_b_id"])
    assert b_entry["is_eligible"] is False
    assert b_entry["resource_summary"]["usable_capacity"] == 0
    assert b_entry["resource_summary"]["staffed_capacity"] is None


# ==============================================================================
# D. REFERRAL ACCEPTANCE ATOMICITY & ROLLBACK INTEGRITY
# ==============================================================================

def test_failed_acceptance_commit_rolls_back_reservation_atomically(p2_env, monkeypatch):
    with SessionLocal() as db:
        case = EmergencyCase(patient_id=p2_env["pat1_id"], emergency_type="cardiac", lat=18.52, lng=73.85, status="REFERRAL_IN_PROGRESS")
        db.add(case)
        db.flush()
        ref = ReferralRequest(
            emergency_case_id=case.id,
            hospital_id=p2_env["h_a_id"],
            request_reference=f"P2-ROLLBACK-{uuid.uuid4().hex[:6]}",
            status="SENT",
            requested_resource_type="ICU_BED",
            response_deadline=datetime.now(timezone.utc) + timedelta(minutes=20),
        )
        db.add(ref)
        db.commit()
        ref_id = ref.id
        case_id = case.id

        u_ha = db.query(User).filter_by(hospital_id=p2_env["h_a_id"], role="hospital").first()
        res_before = db.get(HospitalResource, p2_env["res_a_id"]).available

        # Force IntegrityError on commit inside accept_referral AFTER hold & confirm flushed
        def _boom():
            raise IntegrityError("stmt", {}, Exception("simulated concurrent constraint error"))

        monkeypatch.setattr(db, "commit", _boom)
        with pytest.raises(HTTPException) as exc:
            referral_service.accept_referral(db, ref_id, u_ha)
        assert exc.value.status_code == 409

    # Verify in fresh session: ZERO orphaned reservations, referral still SENT, hospital still None, capacity intact
    with SessionLocal() as verify_db:
        assert verify_db.query(ResourceReservation).filter_by(referral_request_id=ref_id).count() == 0
        ref_row = verify_db.get(ReferralRequest, ref_id)
        case_row = verify_db.get(EmergencyCase, case_id)
        res_after = verify_db.get(HospitalResource, p2_env["res_a_id"])
        assert ref_row.status == "SENT"
        assert case_row.hospital_id is None
        assert res_after.available == res_before


# ==============================================================================
# E. EMERGENCY LIFECYCLE, DOCTOR GOVERNANCE & ENDPOINT AUTHORIZATION
# ==============================================================================

def test_state_machine_authorizations_doctor_assignment_and_handover_isolation(client, p2_env):
    # 1. SOS creates CREATED unassigned case
    sos = client.post(
        "/api/emergency/sos",
        json={"emergency_type": "cardiac", "lat": 18.52, "lng": 73.85, "idempotency_key": f"p2-sm-{uuid.uuid4().hex[:6]}"},
        headers=_auth(p2_env["t_pat1"]),
    )
    assert sos.status_code == 201
    case_id = sos.json()["id"]

    client.post(
        f"/api/emergency/{case_id}/clinician-access",
        json={"doctor_user_id": p2_env["u_doc_a_id"]},
        headers=_auth(p2_env["t_pat1"]),
    )

    # 2. Invalid direct state transitions MUST be rejected
    assert client.post(f"/api/emergency/{case_id}/status", json={"status": "ARRIVED"}, headers=_auth(p2_env["t_doc_a"])).status_code == 400
    assert client.post(f"/api/emergency/{case_id}/status", json={"status": "ACCEPTED"}, headers=_auth(p2_env["t_doc_a"])).status_code == 400
    assert client.post(f"/api/emergency/{case_id}/status", json={"status": "IN_TRANSIT"}, headers=_auth(p2_env["t_doc_a"])).status_code == 400
    assert client.post(f"/api/emergency/{case_id}/status", json={"status": "ROOM_RESERVED"}, headers=_auth(p2_env["t_doc_a"])).status_code == 400

    # 3. Unrelated patient & unrelated hospital cannot access/mutate incidents, location, or referrals
    assert client.get(f"/api/emergency/{case_id}/referrals", headers=_auth(p2_env["t_pat2"])).status_code == 403
    assert client.post(
        f"/api/emergency/{case_id}/incidents",
        json={"reported_text": "Spoof", "reporter_type": "BYSTANDER"},
        headers=_auth(p2_env["t_pat2"]),
    ).status_code == 403
    assert client.patch(
        f"/api/emergency/{case_id}/location",
        json={"lat": 18.9, "lng": 73.9},
        headers=_auth(p2_env["t_pat2"]),
    ).status_code == 403
    assert client.get(f"/api/emergency/{case_id}/referral-eligibility", headers=_auth(p2_env["t_hb"])).status_code == 403

    # 4. Doctor cannot be assigned before explicit hospital acceptance
    pre_assign = client.post(
        "/api/doctor/assign",
        json={"case_id": case_id, "doctor_id": p2_env["doc_a_id"]},
        headers=_auth(p2_env["t_ha"]),
    )
    assert pre_assign.status_code in (403, 409)  # Unaccepted case rejected

    # 5. Broadcast referral -> Alpha accepts explicitly -> status ACCEPTED (no auto doctor yet)
    bc = client.post(
        f"/api/emergency/{case_id}/referrals",
        json={"hospital_ids": [p2_env["h_a_id"]], "requested_resource_type": "ICU_BED"},
        headers=_auth(p2_env["t_doc_a"]),
    )
    assert bc.status_code == 201
    ref_id = bc.json()["referrals"][0]["id"]
    assert client.get(f"/api/emergency/{case_id}", headers=_auth(p2_env["t_pat1"])).json()["status"] == "REFERRAL_IN_PROGRESS"

    acc = client.post(f"/api/hospital/referrals/{ref_id}/accept", json={}, headers=_auth(p2_env["t_ha"]))
    assert acc.status_code == 200

    # 6. Explicit doctor assignment preserves ACCEPTED status (never downgrades to DOCTOR_ASSIGNED)
    assign_ok = client.post(
        "/api/doctor/assign",
        json={"case_id": case_id, "doctor_id": p2_env["doc_a_id"]},
        headers=_auth(p2_env["t_ha"]),
    )
    assert assign_ok.status_code == 200
    assert assign_ok.json()["status"] == "ACCEPTED"
    assert assign_ok.json()["doctor"]["id"] == p2_env["doc_a_id"]

    # 7. Handover governance: Admin and unrelated Hospital B doctor CANNOT approve handover
    h_gen = client.post(f"/api/emergency/{case_id}/handover/generate", headers=_auth(p2_env["t_doc_a"]))
    assert h_gen.status_code == 201
    h_id = h_gen.json()["id"]
    assert h_gen.json()["status"] == "PENDING_REVIEW"

    assert client.post(f"/api/emergency/{case_id}/handover/{h_id}/approve", headers=_auth(p2_env["t_admin"])).status_code == 403
    assert client.post(f"/api/emergency/{case_id}/handover/{h_id}/approve", headers=_auth(p2_env["t_doc_b"])).status_code == 403
    assert client.post(f"/api/emergency/{case_id}/handover/{h_id}/approve", headers=_auth(p2_env["t_doc_a"])).status_code == 200


# ==============================================================================
# F. CHECKED-IN FIREBASE SECURITY RULES GUARD
# ==============================================================================

def test_checked_in_firebase_rules_deny_by_default():
    from pathlib import Path
    root = Path(__file__).resolve().parents[2]
    fs_rules = (root / "firestore.rules").read_text(encoding="utf-8")
    st_rules = (root / "storage.rules").read_text(encoding="utf-8")

    assert "allow read, write: if false;" in fs_rules
    assert "if true" not in fs_rules
    assert "allow read, write: if false;" in st_rules
    assert "if true" not in st_rules
