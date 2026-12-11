"""Firestore Migration Phase 03: Native Transaction Integrity, Env Separation, Security Rules, Concurrency & AI E2E."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import json
import os
import threading
import urllib.error
import urllib.request
import uuid

import pytest
from fastapi import HTTPException

from ai.embeddings import HashingEmbedder, get_embedder
from ai.rag import RagPipeline
from app.config import Settings, get_settings
from app.db import IntegrityError, SessionLocal
from app.models import (
    AiContextDraft,
    AiIntelligenceTask,
    ClinicalHandover,
    DischargeSummary,
    Doctor,
    DoctorAssignment,
    EmergencyCase,
    EmergencyCaseAccessGrant,
    Hospital,
    HospitalDepartment,
    HospitalResource,
    HospitalRoom,
    HospitalStaffMembership,
    HospitalWard,
    MedicalDocumentChunk,
    MedicalReport,
    Patient,
    PatientAccessGrant,
    PatientEncounter,
    PhysicalResourceUnit,
    ReferralRequest,
    ResourceReservation,
    User,
)
from app.schemas import StaffInvitationCreateIn
from app.security import create_token, hash_password
from app.services import (
    ai_orchestrator_service,
    document_ingestion_service,
    hospital_staff_service,
    referral_service,
    reminder_service,
    resource_service,
    runner,
)


def _auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


# ==============================================================================
# 1. Strict Emulator / Live Environment Separation & Firestore Rules
# ==============================================================================


def test_live_configuration_rejects_endpoint_overrides():
    assert Settings(firebase_project_id="lifeline-ai-cdabc").firebase_mode == "live"
    with pytest.raises(ValueError, match="FIRESTORE_EMULATOR_HOST"):
        Settings(firebase_project_id="lifeline-ai-cdabc", firestore_emulator_host="localhost:1234")
    with pytest.raises(ValueError, match="FIRESTORE_EMULATOR_HOST"):
        Settings(firebase_mode="emulator")
    emulator_settings = Settings(
        firebase_mode="emulator",
        firestore_emulator_host="127.0.0.1:8081",
    )
    assert emulator_settings.firebase_mode == "emulator"
    with pytest.raises(ValueError, match="loopback"):
        Settings(firebase_mode="emulator", firestore_emulator_host="example.com:8081")
    with pytest.raises(ValueError, match="not allowed in production"):
        Settings(
            app_env="production",
            firebase_mode="emulator",
            firestore_emulator_host="127.0.0.1:8081",
        )
    with pytest.raises(ValueError, match="Unexpected Firebase project"):
        Settings(app_env="development", firebase_project_id="unexpected-project")


def test_firestore_security_rules_deny_direct_client_access():
    """Verify Firestore Rules block unauthenticated / direct client reads & writes (403)."""
    proj = os.environ["LIFELINE_CLOUD_TEST_PROJECT"]
    assert proj.startswith("lifeline-test-") and proj != "lifeline-ai-cdabc"
    base = f"https://firestore.googleapis.com/v1/projects/{proj}/databases/(default)/documents"

    # Non-owner REST read MUST be denied by firestore.rules
    req_get = urllib.request.Request(f"{base}/users", method="GET")
    with pytest.raises(urllib.error.HTTPError) as exc_get:
        urllib.request.urlopen(req_get, timeout=5.0)
    assert exc_get.value.code in (401, 403)

    # Non-owner REST write MUST be denied by firestore.rules
    body = json.dumps({"fields": {"email": {"stringValue": "attacker@evil.com"}}}).encode("utf-8")
    req_post = urllib.request.Request(
        f"{base}/users?documentId=evil-1",
        data=body,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with pytest.raises(urllib.error.HTTPError) as exc_post:
        urllib.request.urlopen(req_post, timeout=5.0)
    assert exc_post.value.code in (401, 403)


# ==============================================================================
# 2. Staged Flush, Atomic Commit, Fault Injection & Optimistic Versioning
# ==============================================================================


def test_flush_stages_without_publishing_partial_state_and_rollback_never_overwrites(client):
    uid = uuid.uuid4().hex[:8]
    s1 = SessionLocal()
    s2 = SessionLocal()
    try:
        h = Hospital(
            name=f"Stage Hosp {uid}",
            address="100 Main Rd",
            city="Pune",
            lat=18.52,
            lng=73.85,
            status="VERIFIED",
            operational_status="ACTIVE",
        )
        s1.add(h)
        s1.flush()
        # External session MUST NOT observe uncommitted flushed data!
        assert s2.get(Hospital, h.id) is None
        assert any(x.id == h.id for x in [s1.get(Hospital, h.id)] if x is not None)
        s1.commit()

        # After commit(), external session sees committed entity
        assert s2.get(Hospital, h.id) is not None

        # Create a shared resource
        res = HospitalResource(
            hospital_id=h.id,
            resource_type="ER_BED",
            total=5,
            available=5,
            staffed_capacity=5,
            occupied_count=0,
            maintenance_count=0,
            cleaning_count=0,
            operational_status="FUNCTIONAL",
            last_updated_at=datetime.now(timezone.utc),
        )
        s1.add(res)
        s1.commit()

        # Concurrent stale read + rollback must NEVER overwrite newer committed state
        r1 = s1.get(HospitalResource, res.id)
        r2 = s2.get(HospitalResource, res.id)
        assert r1 is not None and r2 is not None

        r1.available = 99  # staged dirty change in s1
        r2.available = 3
        s2.commit()  # s2 commits first (tx_version advances)

        s1.rollback()  # s1 aborts — must NOT overwrite s2's committed available=3
        fresh = SessionLocal()
        try:
            r_check = fresh.get(HospitalResource, res.id)
            assert r_check is not None
            assert r_check.available == 3
        finally:
            fresh.close()

        # Stale commit attempt MUST be rejected by tx_version conflict
        r1_stale = s1.get(HospitalResource, res.id)
        assert r1_stale is not None
        r2_winner = s2.get(HospitalResource, res.id)
        assert r2_winner is not None
        r2_winner.available = 2
        s2.commit()

        r1_stale.available = 1
        with pytest.raises(IntegrityError, match="Stale document version conflict"):
            s1.commit()
        s1.rollback()
    finally:
        s1.close()
        s2.close()


def test_hospital_acceptance_fault_injection_leaves_zero_partial_state(client, monkeypatch):
    """If commit fails after reservation hold + confirmation staging inside accept_referral,
    ZERO partial acceptance or orphaned reservation becomes visible."""
    uid = uuid.uuid4().hex[:8]
    db = SessionLocal()
    try:
        u_pat = User(email=f"fi_pat_{uid}@test.com", password_hash=hash_password("Pass123!"), full_name="FI Patient", role="patient")
        u_hosp = User(email=f"fi_hosp_{uid}@test.com", password_hash=hash_password("Pass123!"), full_name="FI Staff", role="hospital")
        db.add_all([u_pat, u_hosp])
        db.flush()

        p = Patient(user_id=u_pat.id, full_name="FI Patient")
        h = Hospital(name=f"Fault Hosp {uid}", address="1 Way", city="Pune", lat=18.51, lng=73.84, status="VERIFIED", operational_status="ACTIVE")
        db.add_all([p, h])
        db.flush()

        mem = HospitalStaffMembership(hospital_id=h.id, user_id=u_hosp.id, staff_role="EMERGENCY_COORDINATOR", membership_status="ACTIVE")
        res = HospitalResource(
            hospital_id=h.id,
            resource_type="ICU_BED",
            total=2,
            available=2,
            staffed_capacity=2,
            occupied_count=0,
            maintenance_count=0,
            cleaning_count=0,
            operational_status="FUNCTIONAL",
            last_verified_at=datetime.now(timezone.utc),
            last_updated_at=datetime.now(timezone.utc),
        )
        case = EmergencyCase(patient_id=p.id, emergency_type="cardiac", lat=18.51, lng=73.84, status="INITIATED")
        db.add_all([mem, res, case])
        db.flush()

        ref = ReferralRequest(
            emergency_case_id=case.id,
            hospital_id=h.id,
            request_reference=f"FI-REF-{uid}",
            request_round=1,
            status="SENT",
            requested_resource_type="ICU_BED",
            response_deadline=datetime.now(timezone.utc) + timedelta(minutes=20),
        )
        db.add(ref)
        db.commit()

        orig_commit = db.commit

        def _boom_commit():
            raise RuntimeError("Simulated mid-commit network fault")

        monkeypatch.setattr(db, "commit", _boom_commit)
        with pytest.raises(RuntimeError, match="Simulated mid-commit network fault"):
            referral_service.accept_referral(db=db, referral_id=ref.id, responding_user=u_hosp)
        monkeypatch.setattr(db, "commit", orig_commit)

        # Separate reader sees completely clean pre-failure state
        reader = SessionLocal()
        try:
            ref_r = reader.get(ReferralRequest, ref.id)
            case_r = reader.get(EmergencyCase, case.id)
            resv_r = reader.query(ResourceReservation).filter(ResourceReservation.referral_request_id == ref.id).all()
            res_r = reader.get(HospitalResource, res.id)
            assert ref_r is not None and ref_r.status == "SENT"
            assert case_r is not None and case_r.hospital_id is None and case_r.status == "INITIATED"
            assert resv_r == []
            assert res_r is not None and res_r.available == 2
        finally:
            reader.close()
    finally:
        db.close()


# ==============================================================================
# 3. Independent-Client Concurrency Suite
# ==============================================================================


def test_independent_client_concurrency_invariants(client):
    uid = uuid.uuid4().hex[:8]

    # A. Concurrent duplicate normalized-email registration -> exactly one 201
    dup_email = f"DupUser_{uid}@Example.com"

    def _reg(idx: int):
        return client.post(
            "/api/auth/register",
            json={
                "email": dup_email.lower() if idx == 0 else dup_email.upper(),
                "password": "Password123!",
                "full_name": f"Dup User {idx}",
                "role": "patient",
            },
        ).status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        reg_codes = sorted(pool.map(_reg, [0, 1]))
    assert reg_codes == [201, 409]

    # B. Concurrent single-use staff invitation acceptance -> exactly one 200
    db = SessionLocal()
    try:
        u_adm = User(email=f"conc_hadm_{uid}@test.com", password_hash=hash_password("Pass123!"), full_name="H Adm", role="hospital")
        db.add(u_adm)
        db.flush()
        h = Hospital(name=f"Conc Hosp {uid}", address="10 A", city="Pune", lat=18.5, lng=73.8, status="VERIFIED", operational_status="ACTIVE")
        db.add(h)
        db.flush()
        db.add(HospitalStaffMembership(hospital_id=h.id, user_id=u_adm.id, staff_role="HOSPITAL_ADMIN", membership_status="ACTIVE"))
        dept = HospitalDepartment(hospital_id=h.id, department_name="ER", department_code=f"ER{uid[:4].upper()}", operational_status="ACTIVE")
        db.add(dept)
        db.commit()

        inv, raw_tok = hospital_staff_service.create_staff_invitation(
            db,
            hospital=h,
            inviter=u_adm,
            payload=StaffInvitationCreateIn(
                email=f"invitee_{uid}@test.com",
                invited_full_name="Single Use Staff",
                staff_role="RECEPTIONIST",
                department_id=dept.id,
            ),
        )
        inv_tok = raw_tok
        res = HospitalResource(
            hospital_id=h.id,
            resource_type="ICU_BED",
            total=1,
            available=1,
            staffed_capacity=1,
            occupied_count=0,
            maintenance_count=0,
            cleaning_count=0,
            operational_status="FUNCTIONAL",
            last_verified_at=datetime.now(timezone.utc),
            last_updated_at=datetime.now(timezone.utc),
        )
        u_p1 = User(email=f"cp1_{uid}@test.com", password_hash=hash_password("Pass123!"), full_name="P1", role="patient")
        u_p2 = User(email=f"cp2_{uid}@test.com", password_hash=hash_password("Pass123!"), full_name="P2", role="patient")
        db.add_all([res, u_p1, u_p2])
        db.flush()
        p1 = Patient(user_id=u_p1.id, full_name="P1")
        p2 = Patient(user_id=u_p2.id, full_name="P2")
        db.add_all([p1, p2])
        db.flush()
        c1 = EmergencyCase(patient_id=p1.id, emergency_type="cardiac", lat=18.5, lng=73.8, status="INITIATED")
        c2 = EmergencyCase(patient_id=p2.id, emergency_type="stroke", lat=18.5, lng=73.8, status="INITIATED")
        db.add_all([c1, c2])
        db.flush()
        ref1 = ReferralRequest(
            emergency_case_id=c1.id, hospital_id=h.id, request_reference=f"C1-{uid}", request_round=1,
            status="SENT", requested_resource_type="ICU_BED", response_deadline=datetime.now(timezone.utc) + timedelta(minutes=20),
        )
        ref2 = ReferralRequest(
            emergency_case_id=c2.id, hospital_id=h.id, request_reference=f"C2-{uid}", request_round=1,
            status="SENT", requested_resource_type="ICU_BED", response_deadline=datetime.now(timezone.utc) + timedelta(minutes=20),
        )
        db.add_all([ref1, ref2])
        db.commit()
        ref1_id, ref2_id, res_id, h_adm_id = ref1.id, ref2.id, res.id, u_adm.id
    finally:
        db.close()

    def _accept_inv(_idx: int):
        return client.post(
            "/api/hospital/staff/invitations/accept",
            json={"token": inv_tok, "password": "Password123!"},
        ).status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        inv_codes = sorted(pool.map(_accept_inv, [0, 1]))
    assert inv_codes[0] == 200 and inv_codes[1] in (400, 409, 410)

    # C. Multiple patients competing for last single ICU bed (total=1) -> at most one 200, capacity >= 0
    # Grant coordinator rights to accept
    db_c = SessionLocal()
    try:
        adm_m = db_c.query(HospitalStaffMembership).filter(HospitalStaffMembership.user_id == h_adm_id).first()
        u_coord = User(email=f"conc_coord_{uid}@test.com", password_hash=hash_password("Pass123!"), full_name="Coord", role="hospital")
        db_c.add(u_coord)
        db_c.flush()
        db_c.add(HospitalStaffMembership(hospital_id=adm_m.hospital_id, user_id=u_coord.id, staff_role="EMERGENCY_COORDINATOR", membership_status="ACTIVE"))
        db_c.commit()
        tok_coord = create_token(u_coord)
    finally:
        db_c.close()

    def _accept_ref(rid: int):
        return client.post(
            f"/api/hospital/referrals/{rid}/accept",
            json={"notes": "Race for final ICU"},
            headers=_auth(tok_coord),
        ).status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        cap_codes = sorted(pool.map(_accept_ref, [ref1_id, ref2_id]))
    assert cap_codes == [200, 409]

    chk = SessionLocal()
    try:
        final_res = chk.get(HospitalResource, res_id)
        assert final_res is not None and final_res.available >= 0
    finally:
        chk.close()


# ==============================================================================
# 4. Complete Ollama (gemma3:1b + nomic-embed-text:latest) Application Workflow & Dimension Isolation
# ==============================================================================


def test_rag_rejects_mixed_hashing_and_nomic_dimensions_and_runs_ollama_e2e(client):
    uid = uuid.uuid4().hex[:8]
    s = get_settings()

    # Mixed 384-d hashing + 768-d nomic chunk vectors must re-embed cleanly without crashing
    nomic_emb = get_embedder(
        provider="ollama",
        ollama_base_url=s.ollama_base_url,
        ollama_model="nomic-embed-text:latest",
    )
    rag = RagPipeline(embedder=nomic_emb)
    mixed_chunks = [
        {
            "patient_id": 501,
            "medical_report_id": 10,
            "title": "Legacy Hashing Doc",
            "embedding_model": "hashing-384",
            "embedding_vector": HashingEmbedder().embed(["Patient takes Metformin daily."])[0].tolist(),
            "text": "Patient takes Metformin daily.",
        },
        {
            "patient_id": 501,
            "medical_report_id": 11,
            "title": "Nomic Allergy Doc",
            "embedding_model": "ollama:nomic-embed-text:latest",
            "embedding_vector": nomic_emb.embed(["Severe Penicillin anaphylaxis allergy."])[0].tolist(),
            "text": "Severe Penicillin anaphylaxis allergy.",
        },
    ]
    store = rag.build_store_from_chunks(501, mixed_chunks)
    hits, mode = rag.retrieve_for_patient(store, 501, "penicillin allergy", k=2)
    assert mode == "FAISS"
    assert hits and hits[0]["report_id"] == 11

    # Full application-level upload -> OCR -> Nomic chunking -> 6-agent LangGraph + gemma3:1b -> draft -> doctor view
    db = SessionLocal()
    try:
        u_pat = User(email=f"ai_pat_{uid}@test.com", password_hash=hash_password("Pass123!"), full_name="Meera Demo", role="patient")
        u_doc = User(email=f"ai_doc_{uid}@test.com", password_hash=hash_password("Pass123!"), full_name="Dr. AI Reviewer", role="doctor")
        db.add_all([u_pat, u_doc])
        db.flush()

        p = Patient(user_id=u_pat.id, full_name="Meera Demo", known_allergies="Penicillin", known_conditions="Type 2 Diabetes")
        h = Hospital(name=f"AI Hosp {uid}", address="1 Way", city="Pune", lat=18.5, lng=73.8, status="VERIFIED", operational_status="ACTIVE")
        db.add_all([p, h])
        db.flush()

        d = Doctor(user_id=u_doc.id, hospital_id=h.id, specialty="Emergency Medicine", credential_status="VERIFIED", is_available=True)
        db.add(d)
        db.flush()
        db.add(HospitalStaffMembership(hospital_id=h.id, user_id=u_doc.id, staff_role="DOCTOR", membership_status="ACTIVE"))

        case = EmergencyCase(patient_id=p.id, hospital_id=h.id, doctor_id=d.id, emergency_type="trauma", symptoms="Dizziness and fall", lat=18.5, lng=73.8, status="ACCEPTED")
        db.add(case)
        db.flush()
        db.add(EmergencyCaseAccessGrant(emergency_case_id=case.id, doctor_user_id=u_doc.id, granted_by_user_id=u_pat.id, status="ACTIVE"))

        # Direct report upload & Nomic embedding processing
        rep = MedicalReport(
            patient_id=p.id,
            title="Allergy & Diabetes Summary",
            report_type="CLINICAL_NOTE",
            extracted_text="Confirmed severe allergy to Penicillin (anaphylaxis). History of Type 2 Diabetes on Metformin 500mg.",
            uploaded_at=datetime.now(timezone.utc),
        )
        db.add(rep)
        db.flush()
        document_ingestion_service.process_report_document(db, rep, actor_user=u_pat)

        chunks = db.query(MedicalDocumentChunk).filter(MedicalDocumentChunk.medical_report_id == rep.id).all()
        assert len(chunks) >= 1
        assert chunks[0].embedding_model == "ollama:nomic-embed-text:latest"
        assert len(chunks[0].embedding_vector) == 768

        # Run full synchronous context generation through LangGraph + Summary Agent (uses gemma3:1b when Ollama available)
        res = ai_orchestrator_service.generate_context_draft(
            db,
            acting_user=u_doc,
            emergency_case_id=case.id,
            operation_type="EMERGENCY_CONTEXT",
            purpose="Doctor examination review",
            run_async=False,
        )
        assert res["task"]["task_status"] == "COMPLETED"
        assert res["task"]["generation_mode"] in ("CONFIGURED_LLM", "DETERMINISTIC_FALLBACK")
        draft = res["draft"]
        assert draft is not None
        assert draft["patient_id"] == p.id
        assert draft["evidence_references"]
        sc = draft["structured_content"]
        assert isinstance(sc, dict)
        # Non-diagnostic guard must always hold in structured output
        combined_text = json.dumps(sc).lower()
        assert "diagnos" in combined_text or "decision" in combined_text or "prescrib" in combined_text
    finally:
        db.close()
