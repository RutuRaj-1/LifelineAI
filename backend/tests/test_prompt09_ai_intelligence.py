"""Prompt 09/11 Suite A: Six-Agent Architecture, OCR Pipeline, Task Lifecycle & E2E Workflow."""
import asyncio
from datetime import datetime, timedelta, timezone
import json
import uuid
import pytest

from ai.agents import (
    DoctorAgent,
    EmergencyAgent,
    HospitalAgent,
    MedicalAgent,
    NotificationAgent,
    SummaryAgent,
)
from ai.graph import build_pipeline
from ai.schemas import EvidenceSourceRef
from ai.summarizer import synthesize_structured_context
from app.db import SessionLocal
from app.models import (
    AiIntelligenceTask,
    CaregiverRelationship,
    Doctor,
    DoctorAssignment,
    Hospital,
    HospitalDepartment,
    HospitalResource,
    HospitalStaffMembership,
    MedicalDocumentChunk,
    Patient,
    PatientAccessGrant,
    PatientClinicalFact,
    PatientEncounter,
    PrescriptionRecord,
    SpecialistConsultationRequest,
    User,
)
from app.security import create_token, hash_password
from app.services.pipeline_services import DbServices
from app.services.runner import get_rag


def _auth(tok: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {tok}"}


@pytest.fixture
def p9_env(client):
    now = datetime.now(timezone.utc)
    u = uuid.uuid4().hex[:6]
    with SessionLocal() as db:
        u_pat = User(email=f"p9_pat_{u}@example.com", password_hash=hash_password("Pass1234!"), full_name="Meera Patel", role="patient")
        u_fam = User(email=f"p9_fam_{u}@example.com", password_hash=hash_password("Pass1234!"), full_name="Raj Patel", role="family")
        u_other = User(email=f"p9_oth_{u}@example.com", password_hash=hash_password("Pass1234!"), full_name="Stranger User", role="patient")
        u_admin = User(email=f"p9_adm_{u}@example.com", password_hash=hash_password("Pass1234!"), full_name="Admin User", role="admin")
        db.add_all([u_pat, u_fam, u_other, u_admin])
        db.flush()

        pat = Patient(
            user_id=u_pat.id,
            full_name="Meera Patel",
            dob="1962-04-12",
            gender="F",
            blood_group="B+",
            family_code=f"P9A{u}".upper()[:10],
            consent_ai_summary=True,
            known_allergies="Penicillin (severe anaphylaxis)",
            known_conditions="Type 2 Diabetes, Coronary Artery Disease",
            current_medications="Metformin 500mg BD",
        )
        pat_other = Patient(
            user_id=u_other.id,
            full_name="Stranger User",
            dob="1995-01-10",
            gender="M",
            blood_group="O-",
            family_code=f"P9B{u}".upper()[:10],
            consent_ai_summary=True,
        )
        db.add_all([pat, pat_other])
        db.flush()

        rel = CaregiverRelationship(
            patient_id=pat.id,
            caregiver_user_id=u_fam.id,
            relationship_type="SON",
            authority_type="PATIENT_DELEGATED",
            status="ACTIVE",
            requested_by_user_id=u_pat.id,
            accepted_by_user_id=u_pat.id,
        )
        db.add(rel)
        db.flush()
        for sc in (
            "EMERGENCY_TRIGGER",
            "EMERGENCY_STATUS_READ",
            "INCIDENT_REPORT_CREATE",
            "MEDICAL_REPORT_READ",
            "MEDICAL_REPORT_UPLOAD",
            "CLINICAL_FACT_READ",
            "CLINICAL_FACT_MANAGE",
            "EMERGENCY_INFORMATION_SHARE",
            "CARE_NOTE_READ",
            "CARE_NOTE_MANAGE",
        ):
            db.add(PatientAccessGrant(
                patient_id=pat.id,
                grantee_user_id=u_fam.id,
                caregiver_relationship_id=rel.id,
                scope=sc,
                status="ACTIVE",
                granted_by_user_id=u_pat.id,
            ))

        h_a = Hospital(name=f"P9 Alpha Medical {u}", address="10 Alpha Rd", city="Pune", lat=18.52, lng=73.85, status="VERIFIED", operational_status="ACTIVE")
        h_b = Hospital(name=f"P9 Beta Hospital {u}", address="20 Beta Rd", city="Pune", lat=18.54, lng=73.88, status="VERIFIED", operational_status="ACTIVE")
        db.add_all([h_a, h_b])
        db.flush()

        dept_a = HospitalDepartment(hospital_id=h_a.id, department_name="Emergency & Cardiology", department_code="EDC", operational_status="ACTIVE")
        dept_b = HospitalDepartment(hospital_id=h_b.id, department_name="ED", department_code="EDB", operational_status="ACTIVE")
        db.add_all([dept_a, dept_b])
        db.flush()

        u_ha = User(email=f"p9_ha_{u}@example.com", password_hash=hash_password("Pass1234!"), full_name="Alpha Coordinator", role="hospital", hospital_id=h_a.id)
        u_hb = User(email=f"p9_hb_{u}@example.com", password_hash=hash_password("Pass1234!"), full_name="Beta Coordinator", role="hospital", hospital_id=h_b.id)
        u_doc1 = User(email=f"p9_d1_{u}@example.com", password_hash=hash_password("Pass1234!"), full_name="Dr Arjun", role="doctor", hospital_id=h_a.id)
        u_doc2 = User(email=f"p9_d2_{u}@example.com", password_hash=hash_password("Pass1234!"), full_name="Dr Kavita", role="doctor", hospital_id=h_a.id)
        db.add_all([u_ha, u_hb, u_doc1, u_doc2])
        db.flush()

        doc1 = Doctor(user_id=u_doc1.id, hospital_id=h_a.id, department_id=dept_a.id, specialty="Emergency Medicine", designation="ATTENDING", credential_status="VERIFIED", is_available=True)
        doc2 = Doctor(user_id=u_doc2.id, hospital_id=h_a.id, department_id=dept_a.id, specialty="Cardiology", designation="SENIOR_SPECIALIST", credential_status="VERIFIED", is_available=True)
        db.add_all([doc1, doc2])
        db.flush()

        db.add_all([
            HospitalStaffMembership(hospital_id=h_a.id, user_id=u_ha.id, staff_role="EMERGENCY_COORDINATOR", membership_status="ACTIVE"),
            HospitalStaffMembership(hospital_id=h_b.id, user_id=u_hb.id, staff_role="EMERGENCY_COORDINATOR", membership_status="ACTIVE"),
            HospitalStaffMembership(hospital_id=h_a.id, user_id=u_doc1.id, staff_role="DOCTOR", membership_status="ACTIVE"),
            HospitalStaffMembership(hospital_id=h_a.id, user_id=u_doc2.id, staff_role="DOCTOR", membership_status="ACTIVE"),
        ])

        res_a = HospitalResource(
            hospital_id=h_a.id,
            department_id=dept_a.id,
            resource_type="ICU_BED",
            total=10,
            available=5,
            staffed_capacity=8,
            occupied_count=3,
            maintenance_count=0,
            operational_status="FUNCTIONAL",
            last_verified_at=now - timedelta(minutes=3),
            freshness_window_minutes=60,
        )
        res_b = HospitalResource(
            hospital_id=h_b.id,
            department_id=dept_b.id,
            resource_type="ER_BED",
            total=6,
            available=2,
            staffed_capacity=4,
            occupied_count=2,
            maintenance_count=0,
            operational_status="FUNCTIONAL",
            last_verified_at=now - timedelta(minutes=3),
            freshness_window_minutes=60,
        )
        db.add_all([res_a, res_b])
        db.commit()

        return {
            "pat_id": pat.id,
            "pat_other_id": pat_other.id,
            "u_pat_id": u_pat.id,
            "u_fam_id": u_fam.id,
            "u_doc1_id": u_doc1.id,
            "u_doc2_id": u_doc2.id,
            "doc1_id": doc1.id,
            "doc2_id": doc2.id,
            "h_a_id": h_a.id,
            "h_b_id": h_b.id,
            "dept_a_id": dept_a.id,
            "t_pat": create_token(u_pat),
            "t_fam": create_token(u_fam),
            "t_other": create_token(u_other),
            "t_admin": create_token(u_admin),
            "t_ha": create_token(u_ha),
            "t_hb": create_token(u_hb),
            "t_doc1": create_token(u_doc1),
            "t_doc2": create_token(u_doc2),
        }


def test_document_upload_ocr_failure_unsupported_and_retry(client, p9_env):
    # 1. Valid text upload extracts real text, hashes content, creates patient-isolated chunks
    r_ok = client.post(
        "/api/report/upload",
        data={
            "patient_id": str(p9_env["pat_id"]),
            "title": "Cardiology Discharge Summary",
            "report_type": "Discharge Summary",
            "report_date": "2026-09-10",
        },
        files={"file": ("cardio_summary.txt", b"Patient admitted for NSTEMI. Started Aspirin 75mg daily. Allergic to Penicillin.", "text/plain")},
        headers=_auth(p9_env["t_fam"]),
    )
    assert r_ok.status_code in (200, 201), r_ok.text
    rep = r_ok.json()
    assert rep["processing_status"] == "PROCESSED"
    assert rep["extraction_method"] == "TEXT_READ"
    assert rep["page_count"] == 1
    assert rep["chunk_count"] >= 1

    r_proc = client.get(f"/api/patient/medical-reports/{rep['id']}/processing", headers=_auth(p9_env["t_pat"]))
    assert r_proc.status_code == 200
    assert r_proc.json()["chunk_count"] >= 1

    r_retry = client.post(f"/api/patient/medical-reports/{rep['id']}/retry-processing", headers=_auth(p9_env["t_fam"]))
    assert r_retry.status_code == 200
    assert r_retry.json()["source_version"] >= 2

    with SessionLocal() as db:
        chunks = (
            db.query(MedicalDocumentChunk)
            .filter(
                MedicalDocumentChunk.medical_report_id == rep["id"],
                MedicalDocumentChunk.is_active == True,  # noqa: E712
            )
            .all()
        )
        assert len(chunks) == r_retry.json()["chunk_count"]
        assert all(c.patient_id == p9_env["pat_id"] for c in chunks)

    # 2. Empty file fails honestly (FAILED, zero fabricated text)
    r_empty = client.post(
        "/api/report/upload",
        data={"patient_id": str(p9_env["pat_id"]), "title": "Empty Lab", "report_type": "Lab Report"},
        files={"file": ("empty.txt", b"   ", "text/plain")},
        headers=_auth(p9_env["t_pat"]),
    )
    assert r_empty.status_code in (200, 201)
    assert r_empty.json()["processing_status"] == "FAILED"
    assert r_empty.json()["chunk_count"] == 0

    # 3. Unsupported binary file records UNSUPPORTED or rejected cleanly without fabricating text
    r_unsup = client.post(
        "/api/report/upload",
        data={"patient_id": str(p9_env["pat_id"]), "title": "Binary Archive", "report_type": "Other"},
        files={"file": ("archive.bin", b"\x00\x01\x02\x03\x04", "application/octet-stream")},
        headers=_auth(p9_env["t_pat"]),
    )
    assert r_unsup.status_code in (200, 201, 400, 415)
    if r_unsup.status_code in (200, 201):
        assert r_unsup.json()["processing_status"] in ("UNSUPPORTED", "FAILED")


def test_prompt09_end_to_end_ai_intelligence_workflow(client, p9_env):
    # Step 1: Upload clinical report + record clinical fact + prescription
    r_rep = client.post(
        "/api/report/upload",
        data={"patient_id": str(p9_env["pat_id"]), "title": "Stent Discharge Note", "report_type": "Discharge Summary"},
        files={"file": ("stent.txt", b"PCI LAD stent in 2024. LVEF 45%. Medication: Clopidogrel 75mg OD.", "text/plain")},
        headers=_auth(p9_env["t_fam"]),
    )
    assert r_rep.status_code in (200, 201), r_rep.text
    with SessionLocal() as db:
        db.add(PatientClinicalFact(patient_id=p9_env["pat_id"], fact_type="ALLERGY", fact_value="Penicillin", clinical_status="ACTIVE"))
        db.add(PrescriptionRecord(
            patient_id=p9_env["pat_id"],
            recorded_by_user_id=p9_env["u_pat_id"],
            medication_name="Metformin",
            dosage="500mg",
            frequency="BD",
            status="ACTIVE",
            verification_status="CLINICIAN_VERIFIED",
        ))
        db.commit()

    # Step 2: Family triggers SOS
    r_sos = client.post(
        "/api/emergency/sos",
        json={
            "patient_id": p9_env["pat_id"],
            "emergency_type": "cardiac",
            "symptoms": "Crushing chest pain and diaphoresis",
            "lat": 18.521,
            "lng": 73.854,
            "idempotency_key": f"p9-e2e-{uuid.uuid4().hex[:6]}",
        },
        headers=_auth(p9_env["t_fam"]),
    )
    assert r_sos.status_code in (200, 201), r_sos.text
    case_id = r_sos.json()["id"]

    # Step 3: Family submits incident update
    r_inc = client.post(
        f"/api/emergency/{case_id}/incidents",
        json={
            "reporter_type": "FAMILY",
            "report_type": "WITNESS_OBSERVATION",
            "reported_text": "Patient took aspirin 300mg at home 10 minutes ago.",
            "idempotency_key": f"p9-inc-{uuid.uuid4().hex[:6]}",
        },
        headers=_auth(p9_env["t_fam"]),
    )
    assert r_inc.status_code in (200, 201)

    # Step 4: Explicitly synthesize context & inspect task trace + structured Sections A-F
    r_gen = client.post(
        "/api/ai/context/generate",
        json={"emergency_case_id": case_id, "operation_type": "CASE_SUMMARY", "run_async": False},
        headers=_auth(p9_env["t_pat"]),
    )
    assert r_gen.status_code == 200, r_gen.text
    gen_body = r_gen.json()
    assert gen_body["task"]["task_status"] == "COMPLETED"
    assert gen_body["task"]["generation_mode"] in ("DETERMINISTIC_FALLBACK", "CONFIGURED_LLM")
    agents_traced = {step["agent"] for step in gen_body["task"]["agent_trace"]}
    assert {"EmergencyAgent", "MedicalAgent", "SummaryAgent"}.issubset(agents_traced)

    draft = gen_body["draft"]
    sc = draft["structured_content"]
    assert sc["section_a_current_emergency"]["emergency_type"] == "cardiac"
    assert sc["section_d_medications_and_allergies"]["allergies"]
    assert "not" in sc["disclaimer"].lower()

    # Step 5: Patient grants scoped emergency sharing with Hospital A & sends referral
    r_share = client.post(
        f"/api/emergency/{case_id}/information-sharing",
        json={
            "recipient_hospital_id": p9_env["h_a_id"],
            "approved_categories": ["PATIENT_IDENTITY_CONTACT", "EMERGENCY_INCIDENT", "ALLERGIES", "MEDICATIONS"],
            "purpose": "Candidate ED review",
        },
        headers=_auth(p9_env["t_fam"]),
    )
    assert r_share.status_code in (200, 201)
    r_ref = client.post(
        f"/api/emergency/{case_id}/prearrival-requests",
        json={"hospital_ids": [p9_env["h_a_id"]], "requested_resource_type": "ICU_BED"},
        headers=_auth(p9_env["t_fam"]),
    )
    assert r_ref.status_code in (200, 201), r_ref.text
    ref_body = r_ref.json()
    ref_id = ref_body["requests"][0]["id"]

    # Step 6: Candidate Hospital A inspects read-only readiness + scoped pre-arrival AI packet
    r_ready = client.get("/api/hospital/ai-readiness", headers=_auth(p9_env["t_ha"]))
    assert r_ready.status_code == 200
    assert r_ready.json()["hospital_id"] == p9_env["h_a_id"]

    r_pkt = client.get(f"/api/hospital/cases/{case_id}/ai-prearrival-packet", headers=_auth(p9_env["t_ha"]))
    assert r_pkt.status_code == 200, r_pkt.text
    assert r_pkt.json()["current_draft"]["draft_type"] == "HOSPITAL_PREARRIVAL"

    # Hospital A accepts referral & creates encounter + attending doctor assignment + consultation request
    r_acc = client.post(f"/api/hospital/referrals/{ref_id}/accept", json={"allocated_resource_type": "ICU_BED"}, headers=_auth(p9_env["t_ha"]))
    assert r_acc.status_code == 200, r_acc.text

    with SessionLocal() as db:
        enc = PatientEncounter(
            patient_id=p9_env["pat_id"],
            hospital_id=p9_env["h_a_id"],
            emergency_case_id=case_id,
            encounter_reference=f"ENC-{uuid.uuid4().hex[:6]}",
            encounter_status="ADMITTED_TO_UNIT",
        )
        db.add(enc)
        db.flush()
        db.add(DoctorAssignment(
            hospital_id=p9_env["h_a_id"],
            patient_encounter_id=enc.id,
            doctor_id=p9_env["doc1_id"],
            assignment_type="ATTENDING",
            assignment_status="IN_PROGRESS",
            assigned_by_user_id=p9_env["u_doc1_id"],
        ))
        consult = SpecialistConsultationRequest(
            hospital_id=p9_env["h_a_id"],
            patient_encounter_id=enc.id,
            emergency_case_id=case_id,
            requesting_doctor_id=p9_env["doc1_id"],
            assigned_doctor_id=p9_env["doc2_id"],
            requested_specialty="Cardiology",
            clinical_reason="NSTEMI risk stratification",
            request_status="ASSIGNED",
        )
        db.add(consult)
        db.flush()
        db.add(DoctorAssignment(
            hospital_id=p9_env["h_a_id"],
            patient_encounter_id=enc.id,
            doctor_id=p9_env["doc2_id"],
            assignment_type="SPECIALIST_CONSULTATION",
            assignment_status="ASSIGNED",
            consultation_request_id=consult.id,
            assigned_by_user_id=p9_env["u_doc1_id"],
        ))
        db.commit()
        consult_id = consult.id

    # Step 7: Doctor opens AI Medical Intelligence Workspace & inspects single evidence source
    r_doc_ws = client.get(f"/api/doctor/cases/{case_id}/ai-workspace", headers=_auth(p9_env["t_doc1"]))
    assert r_doc_ws.status_code == 200, r_doc_ws.text
    ws_data = r_doc_ws.json()
    assert ws_data["active_allergies"]
    refs = ws_data["ai_context"]["current_draft"]["evidence_references"]
    assert refs
    first_ref = refs[0]

    r_ev = client.get(
        f"/api/emergency/{case_id}/ai-evidence/{first_ref['source_type']}/{first_ref['source_id']}",
        headers=_auth(p9_env["t_doc1"]),
    )
    assert r_ev.status_code == 200
    assert r_ev.json()["content"]

    # Step 8: Consultation DoctorAgent packet generation
    r_cpkt = client.post(f"/api/consultations/{consult_id}/ai-packet", headers=_auth(p9_env["t_doc2"]))
    assert r_cpkt.status_code == 200
    assert r_cpkt.json()["draft"]["draft_type"] == "CONSULTATION_PACKET"
    assert "DoctorAgent" in {s["agent"] for s in r_cpkt.json()["task"]["agent_trace"]}

    case_after = client.get(f"/api/emergency/{case_id}", headers=_auth(p9_env["t_pat"])).json()
    assert case_after["doctor"] is None


def test_task_cancellation_and_isolated_llm_mock_vs_offline_fallback(client, p9_env, monkeypatch):
    # 1. Task lifecycle cancellation while QUEUED
    with SessionLocal() as db:
        t = AiIntelligenceTask(
            patient_id=p9_env["pat_id"],
            requested_by_user_id=p9_env["u_pat_id"],
            operation_type="CASE_SUMMARY",
            workflow_path="PATH_A_SOS",
            task_status="QUEUED",
        )
        db.add(t)
        db.commit()
        tid = t.id

    r_cancel = client.post(f"/api/ai/tasks/{tid}/cancel", json={"reason": "No longer needed"}, headers=_auth(p9_env["t_pat"]))
    assert r_cancel.status_code == 200
    assert r_cancel.json()["task_status"] == "CANCELLED"
    assert r_cancel.json()["error_code"] == "USER_CANCELLED"

    # 2. Honest offline fallback without key vs validated CONFIGURED_LLM path with mock LLM
    ref_doc = EvidenceSourceRef(
        source_ref_id="RPT-11",
        patient_id=p9_env["pat_id"],
        source_type="MEDICAL_REPORT",
        source_id=11,
        title="Troponin Lab",
        source_date="2026-09-01",
        verification_category="OCR_EXTRACTED_UNVERIFIED",
        excerpt="Troponin positive",
    )
    evidence_bundle = {
        "docs": [{"id": 11, "patient_id": p9_env["pat_id"], "title": "Troponin Lab", "date": "2026-09-01", "text": "Troponin positive"}],
        "stored_chunks": [],
        "source_refs": {"RPT-11": ref_doc},
        "allergies": [],
        "medications": [],
        "reconciled_medications": [],
        "conditions_and_surgeries": [],
        "previous_emergencies": [],
        "failed_reports_count": 0,
    }
    incident_ctx = {"emergency_type": "cardiac", "initial_symptoms": "Chest pain 30m", "incident_updates": [], "missing_information": []}

    offline = synthesize_structured_context(
        patient_id=p9_env["pat_id"],
        incident_context=incident_ctx,
        evidence_bundle=evidence_bundle,
        rag=get_rag(),
        api_key="",
    )
    assert offline["generation_mode"] == "DETERMINISTIC_FALLBACK"

    fake_payload = {
        "previous_emergencies": [],
        "longitudinal_history": [
            {"statement": "Troponin positive noted in Troponin Lab.", "source_ref_ids": ["RPT-11"], "evidence_category": "OCR_EXTRACTED_UNVERIFIED"}
        ],
        "allergies": [],
        "medications": [],
        "missing_and_conflicting": [],
    }

    class _FakeMsg:
        def __init__(self, c):
            self.content = c

    class _FakeChatOpenAI:
        def __init__(self, **kw):
            pass

        def invoke(self, messages):
            return _FakeMsg(json.dumps(fake_payload))

    monkeypatch.setattr("langchain_openai.ChatOpenAI", _FakeChatOpenAI)
    mocked = synthesize_structured_context(
        patient_id=p9_env["pat_id"],
        incident_context=incident_ctx,
        evidence_bundle=evidence_bundle,
        rag=get_rag(),
        api_key="sk-test-double",
        model="gpt-4o-mini",
    )
    assert mocked["generation_mode"] == "CONFIGURED_LLM"
    assert mocked["validation_status"] in ("VALID", "FLAGGED")


def test_six_agent_safety_contracts_and_read_only_guards():
    with pytest.raises(RuntimeError):
        asyncio.run(HospitalAgent().route({}, None))
    with pytest.raises(RuntimeError):
        asyncio.run(HospitalAgent().reserve({}, None))

    runner = build_pipeline(DbServices(), get_rag())
    out = asyncio.run(runner.run({"case_id": 1, "hospital_id": 999999, "workflow_path": "PATH_C_HOSPITAL_DISCOVERY"}))
    assert "HospitalAgent" in {s["agent"] for s in out["agent_trace"]}
    assert callable(NotificationAgent.run)
    assert callable(EmergencyAgent.run)
    assert callable(SummaryAgent.run)
    rec = DoctorAgent.recommend("stroke", None)
    assert rec["specialty"] is None
    assert rec["advisory_status"] == "AWAITING_CLINICIAN_SPECIFICATION"
    assert DoctorAgent.recommend("stroke", None, clinician_specialty="Neurology")["specialty"] == "Neurology"
