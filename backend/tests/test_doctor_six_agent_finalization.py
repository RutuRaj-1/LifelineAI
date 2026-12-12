"""Offline tests for Final Doctor Dashboard, Hospital-to-Doctor Handover & Six-Agent LangGraph Orchestration."""
from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from ai.agents import DoctorAgent
from ai.embeddings import HashingEmbedder
from ai.graph import build_pipeline
from ai.rag import RagPipeline
from ai.schemas import EvidenceSourceRef
from app.models import (
    DoctorAssignment,
    EmergencyCase,
    EmergencyCaseAccessGrant,
    Hospital,
    HospitalStaffMembership,
    SpecialistConsultationRequest,
)
from app.schemas import DoctorAssignmentCreateIn
from app.services import (
    access_service,
    ai_orchestrator_service,
    doctor_assignment_service,
    institution_access_service,
    runner,
)
from scripts import provision_demo_hospitals


class _FakeQuery:
    def __init__(self, rows):
        self._rows = list(rows)

    def filter(self, *args, **kwargs):  # noqa: ARG002
        return self

    def order_by(self, *args, **kwargs):  # noqa: ARG002
        return self

    def limit(self, *args, **kwargs):  # noqa: ARG002
        return self

    def all(self):
        return list(self._rows)

    def first(self):
        return self._rows[0] if self._rows else None

    def count(self):
        return len(self._rows)


class _RecordingServices:
    """Async Services test double tracking parallel concurrency, conditional retry, and drafts."""

    def __init__(self, patient_id: int = 3):
        self.patient_id = patient_id
        self.logs: list[tuple[int, str, str]] = []
        self.saved_drafts: list[dict] = []
        self.load_events: list[tuple[str, float]] = []
        self.notifications: list[dict] = []

    async def log(self, case_id: int, event: str, detail: str) -> None:
        self.logs.append((case_id, event, detail))

    async def load_incident_context(self, case_id: int) -> dict:
        return {
            "emergency_type": "trauma",
            "initial_symptoms": "Right hip pain after fall indoors",
            "location_source": "BROWSER_GPS",
            "incident_reports": [
                {
                    "id": 21,
                    "reported_text": "Witnessed fall near bedroom; swelling noted.",
                    "reporter_type": "CAREGIVER",
                    "report_type": "TEXT",
                    "verification_status": "UNVERIFIED",
                    "received_at": "2026-12-10T10:00:00Z",
                }
            ],
        }

    async def load_authorized_evidence(self, patient_id: int, **kwargs) -> dict:  # noqa: ARG002
        await asyncio.sleep(0.03)
        self.load_events.append(("medical", asyncio.get_running_loop().time()))
        ref_rpt = EvidenceSourceRef(
            source_ref_id="RPT-10",
            patient_id=patient_id,
            source_type="MEDICAL_REPORT",
            source_id=10,
            title="Ortho & CBC Report",
            source_date="2025-11-12",
            source_version=1,
            verification_category="OCR_EXTRACTED_UNVERIFIED",
            excerpt="Hemoglobin 10.8 g/dL, Platelet count 190000 /uL; wheelchair assistance needed for transfers.",
        )
        return {
            "consent_ai_summary": True,
            "patient_profile": {"patient_id": patient_id, "full_name": "Lata Kumbhar", "age": 72, "gender": "Female"},
            "allergies": [],
            "previous_emergencies": [],
            "conditions_and_surgeries": [
                {
                    "statement": "Prior osteoarthritis right hip (2025-11-12)",
                    "source_ref_id": "RPT-10",
                    "verification_category": "OCR_EXTRACTED_UNVERIFIED",
                    "source_date": "2025-11-12",
                }
            ],
            "medications": [],
            "functional_requirements": [],
            "investigations": [],
            "significant_events": [],
            "docs": [{"id": 10, "patient_id": patient_id, "title": "Ortho & CBC Report", "date": "2025-11-12", "text": ref_rpt.excerpt}],
            "stored_chunks": [
                {
                    "patient_id": patient_id,
                    "medical_report_id": 10,
                    "title": "Ortho & CBC Report",
                    "date": "2025-11-12",
                    "page_number": 1,
                    "chunk_index": 0,
                    "embedding_model": "hashing-384",
                    "text": "Hemoglobin 10.8 g/dL, Platelet count 190000 /uL.\nRequires wheelchair assistance for bed-to-chair transfer.",
                }
            ],
            "source_refs": {"RPT-10": ref_rpt},
            "failed_reports_count": 0,
        }

    async def load_reports(self, patient_id: int) -> list[dict]:
        return (await self.load_authorized_evidence(patient_id))["docs"]

    async def save_structured_draft(self, **kwargs) -> dict:
        self.saved_drafts.append(kwargs)
        return {"draft_id": 99, "version": 1, "generation_mode": "DETERMINISTIC_FALLBACK", "validation_status": "VALID"}

    async def load_hospital_readiness(self, hospital_id: int, case_id: int | None = None) -> dict:  # noqa: ARG002
        await asyncio.sleep(0.03)
        self.load_events.append(("hospital", asyncio.get_running_loop().time()))
        return {
            "found": True,
            "hospital_id": hospital_id,
            "hospital_name": "Bharati Hospital",
            "readiness_summary": "FRESH",
            "resources": [],
        }

    async def load_clinical_packet_context(self, case_id: int, consultation_id: int | None = None) -> dict:  # noqa: ARG002
        return {
            "encounter_location": {"encounter_id": 51, "encounter_reference": "ENC-051", "bed_code": "ER-B03"},
            "signed_assessments": [
                {
                    "assessment_id": 11,
                    "source_ref_id": "ASM-11",
                    "author_name": "Dr. Priyansh Kanani",
                    "assessment_type": "INITIAL_EMERGENCY_ASSESSMENT",
                    "clinician_findings": "Tenderness over right greater trochanter.",
                    "signed_at": "2026-12-10T10:15:00Z",
                }
            ],
            "consultation": None,
        }

    async def dispatch_verified_notification(self, event_type: str, **kwargs) -> dict:
        self.notifications.append({"event_type": event_type, **kwargs})
        return {"created_count": len(kwargs.get("recipient_user_ids") or []), "notification_ids": [1]}


def test_six_agent_langgraph_parallel_conditional_and_doctor_packet():
    svc = _RecordingServices(patient_id=3)
    rag = RagPipeline(HashingEmbedder(dim=384))
    pipe = build_pipeline(svc, rag, api_key="", model="", provider="")
    assert pipe.engine == "langgraph"

    final_state = asyncio.run(
        pipe.run({
            "workflow_path": "PATH_E_DOCTOR_REVIEW",
            "case_id": 12,
            "patient_id": 3,
            "hospital_id": 2,
            "recipient_hospital_id": 2,
            "draft_type": "DOCTOR_REVIEW",
            "emergency_type": "trauma",
            "symptoms": "Right hip pain",
            "emit_notifications": True,
            "notify_recipients": [21],
            "agent_trace": [],
        })
    )

    trace = final_state["agent_trace"]
    agents_executed = [t["agent"] for t in trace]
    for required in ("EmergencyAgent", "MedicalAgent", "HospitalAgent", "SummaryAgent", "DoctorAgent", "NotificationAgent"):
        assert required in agents_executed

    # Conditional targeted retry ran twice on MedicalAgent because initial bundle lacked investigations/functional_requirements
    medical_traces = [t for t in trace if t["agent"] == "MedicalAgent"]
    assert len(medical_traces) == 2
    assert medical_traces[0]["retrieval_attempt"] == 1
    assert medical_traces[1]["retrieval_attempt"] == 2
    assert set(medical_traces[1]["targeted_categories"]) == {"investigations", "functional_requirements"}

    # Targeted chunk recovery actually populated H_relevant_investigation_findings & G_functional_and_care_requirements
    hds = final_state["structured_synthesis"]["structured_content"]["hospital_detailed_summary"]
    assert len(hds["H_relevant_investigation_findings"]) >= 1
    assert len(hds["G_functional_and_care_requirements"]) >= 1

    # Parallel fan-out ran MedicalAgent + HospitalAgent overlapping in the same superstep
    hosp_trace = next(t for t in trace if t["agent"] == "HospitalAgent")
    assert hosp_trace["parallel_branch"] is True

    # Doctor priority groups organized cleanly with encounter & bedside findings
    pg = final_state["doctor_packet"]["doctor_priority_groups"]
    assert pg["immediate_handover"]["encounter_location"]["bed_code"] == "ER-B03"
    assert len(pg["immediate_handover"]["signed_assessments"]) == 1
    assert len(pg["significant_historical"]["investigation_findings"]) >= 1

    # Every trace carries timestamps & IO metadata
    for entry in trace:
        assert entry["started_at"] and entry["completed_at"]
        assert isinstance(entry["input_categories"], list)
        assert entry["output_category"]


def test_compute_six_agent_activity_truthful_mapping():
    task = SimpleNamespace(
        task_status="COMPLETED",
        workflow_path="PATH_A_SOS",
        recipient_hospital_id=None,
        agent_trace=[
            {"agent": "EmergencyAgent", "status": "COMPLETED", "duration_ms": 4.2, "detail": "ok"},
            {"agent": "SummaryAgent", "status": "FALLBACK", "duration_ms": 11.0, "detail": "deterministic"},
            {"agent": "NotificationAgent", "status": "SKIPPED_NO_RECIPIENTS", "duration_ms": 0.0, "detail": "none"},
        ],
    )
    rows = ai_orchestrator_service.compute_six_agent_activity(task)
    by_name = {r["agent"]: r for r in rows}
    assert len(rows) == 6
    assert by_name["EmergencyAgent"]["status"] == "COMPLETED"
    assert by_name["SummaryAgent"]["status"] == "FALLBACK"
    assert by_name["NotificationAgent"]["status"] == "NOT_REQUIRED"
    assert by_name["DoctorAgent"]["status"] == "NOT_REQUIRED"
    assert by_name["HospitalAgent"]["status"] == "NOT_REQUIRED"


def test_doctor_assignment_handover_triggers_doctor_agent_and_scoping(monkeypatch):
    enqueued_calls: list[dict] = []
    emitted_ws: list[tuple] = []

    monkeypatch.setattr(
        runner,
        "enqueue_case_intelligence",
        lambda case_id, **kwargs: enqueued_calls.append({"case_id": case_id, **kwargs}) or 701,
    )
    monkeypatch.setattr(
        doctor_assignment_service,
        "_emit_assignment_ws",
        lambda event_name, **kwargs: emitted_ws.append((event_name, kwargs)),
    )
    monkeypatch.setattr(
        doctor_assignment_service.doctor_availability_service,
        "get_or_init_operational_status",
        lambda db, doc: SimpleNamespace(availability_status="AVAILABLE", status_source="", assigned_location_label=None, location_source=None, last_confirmed_at=None, updated_by_user_id=None),
    )
    monkeypatch.setattr(doctor_assignment_service.doctor_availability_service, "reconcile_doctor_projection", lambda db, doc: None)
    monkeypatch.setattr(
        doctor_assignment_service.doctor_availability_service,
        "evaluate_doctor_eligibility",
        lambda db, **kwargs: {"is_eligible": True, "department_id": 10},
    )

    hosp = SimpleNamespace(id=2, name="Bharati Hospital", status="VERIFIED", operational_status="ACTIVE")
    doc_user = SimpleNamespace(id=30, full_name="Dr. Priyansh Kanani", email="priyansh@example.com", role="doctor")
    doc = SimpleNamespace(id=7, user_id=30, hospital_id=2, specialty="Emergency Medicine", user=doc_user)
    enc = SimpleNamespace(
        id=51,
        hospital_id=2,
        emergency_case_id=12,
        current_department_id=10,
        encounter_reference="ENC-051",
        encounter_status="ARRIVED",
        current_ward=SimpleNamespace(ward_name="ER Ward 01"),
        current_bed=SimpleNamespace(unit_code="ER-B03"),
    )
    dept = SimpleNamespace(id=10, hospital_id=2, department_name="Emergency")
    actor = SimpleNamespace(id=15, hospital_id=2, role="hospital", full_name="Bharati Coordinator", email="bharati@example.com")

    class _FakeDb:
        def __init__(self):
            self.added = []
            self.committed = False
            self._next_id = 100

        def get(self, model, obj_id):
            if model.__name__ == "PatientEncounter" and obj_id == 51:
                return enc
            if model.__name__ == "Hospital" and obj_id == 2:
                return hosp
            if model.__name__ == "Doctor" and obj_id == 7:
                return doc
            if model.__name__ == "HospitalDepartment" and obj_id == 10:
                return dept
            return None

        def query(self, *args, **kwargs):  # noqa: ARG002
            return _FakeQuery([])

        def add(self, obj):
            if getattr(obj, "id", None) is None:
                self._next_id += 1
                obj.id = self._next_id
            self.added.append(obj)

        def flush(self):
            pass

        def commit(self):
            self.committed = True

        def refresh(self, obj):  # noqa: ARG002
            pass

    fake_db = _FakeDb()
    assign = doctor_assignment_service.create_assignment(
        fake_db,
        hospital=hosp,
        actor_user=actor,
        payload=DoctorAssignmentCreateIn(doctor_id=7, patient_encounter_id=51, assignment_type="INITIAL_ASSESSMENT"),
    )
    assert fake_db.committed is True
    assert len(enqueued_calls) == 1
    assert enqueued_calls[0]["case_id"] == 12
    assert enqueued_calls[0]["workflow_path"] == "PATH_E_DOCTOR_REVIEW"
    assert enqueued_calls[0]["operation_type"] == "DOCTOR_REVIEW"
    assert enqueued_calls[0]["requesting_user_id"] == 30
    assert enqueued_calls[0]["recipient_hospital_id"] == 2
    assert enqueued_calls[0]["idempotency_key"] == f"doctor-assign:{assign.id}"

    assert emitted_ws[0][0] == "DOCTOR_ASSIGNMENT_CREATED"
    assert emitted_ws[0][1]["doctor_user_id"] == 30


def test_doctor_case_isolation_blocks_unassigned_peer_and_permits_consult(monkeypatch):
    priyansh_user = SimpleNamespace(id=30, role="doctor", hospital_id=2)
    rishi_user = SimpleNamespace(id=31, role="doctor", hospital_id=2)
    priyansh_doc = SimpleNamespace(id=7, user_id=30, hospital_id=2)
    rishi_doc = SimpleNamespace(id=8, user_id=31, hospital_id=2)
    hosp = SimpleNamespace(id=2, status="VERIFIED", operational_status="ACTIVE")
    case = SimpleNamespace(id=12, patient_id=3, hospital_id=2, doctor_id=None, status="IN_PROGRESS")

    monkeypatch.setattr(
        institution_access_service,
        "get_active_staff_membership",
        lambda db, u: SimpleNamespace(hospital_id=2, hospital=hosp, staff_role="DOCTOR"),
    )
    monkeypatch.setattr(
        access_service,
        "doctor_of",
        lambda db, u: priyansh_doc if u.id == 30 else rishi_doc,
    )

    def _query_for_user(db_user_id: int, consult_for_rishi: bool):
        class _UserScopedDb:
            def query(self, model_or_col):
                owner = getattr(model_or_col, "owner_model", model_or_col)
                name = getattr(owner, "__name__", str(owner))
                if name == "PatientEncounter":
                    return _FakeQuery([(51,)])
                if name == "DoctorAssignment":
                    return _FakeQuery([(51,)] if db_user_id == 30 else [])
                if name == "SpecialistConsultationRequest":
                    return _FakeQuery([(51,)] if (db_user_id == 31 and consult_for_rishi) else [])
                return _FakeQuery([])
        return _UserScopedDb()

    assert access_service.can_access_case(_query_for_user(30, False), priyansh_user, case) is True
    assert access_service.can_access_case(_query_for_user(31, False), rishi_user, case) is False
    assert access_service.can_access_case(_query_for_user(31, True), rishi_user, case) is True


def test_provision_manifest_validates_two_doctor_roster():
    base = {
        "admin_email": "admin@lifeline.local",
        "siddhi": {
            "display_name": "Siddhi Hospital",
            "coordinator_email": "siddhi@example.com",
            "address": "1 Main Rd",
            "city": "Pune",
            "lat": 18.52,
            "lng": 73.85,
        },
        "bharati": {
            "display_name": "Bharati Hospital",
            "coordinator_email": "bharati@example.com",
            "address": "2 South Rd",
            "city": "Pune",
            "lat": 18.46,
            "lng": 73.86,
        },
    }

    bad = {
        **base,
        "doctors": [
            {
                "full_name": "Dr. Priyansh Kanani",
                "email": "______",
                "hospital_key": "siddhi",
                "specialty": "General Medicine",
                "professional_designation": "JUNIOR_DOCTOR",
            }
        ],
    }
    with pytest.raises(ValueError, match="placeholders disallowed"):
        provision_demo_hospitals.validate_manifest(bad)

    good = {
        **base,
        "doctors": [
            {
                "full_name": "Dr. Priyansh Kanani",
                "email": "priyansh@example.com",
                "google_email": "priyansh.demo@gmail.com",
                "hospital_key": "bharati",
                "specialty": "Emergency Medicine",
                "professional_designation": "JUNIOR_DOCTOR",
            },
            {
                "full_name": "Dr. Rishi Patel",
                "email": "rishi@example.com",
                "google_email": "rishi.demo@gmail.com",
                "hospital_key": "bharati",
                "specialty": "Orthopedics",
                "professional_designation": "SENIOR_DOCTOR",
            },
        ],
    }
    validated = provision_demo_hospitals.validate_manifest(good)
    assert len(validated["doctors"]) == 2


def test_grounded_paraphrase_validation_preserves_safety_and_qualifiers(monkeypatch):
    from ai import summarizer

    sources = {
        "RPT-2-EVENT-42": EvidenceSourceRef(
            source_ref_id="RPT-2-EVENT-42",
            patient_id=3,
            source_type="MEDICAL_REPORT",
            source_id=2,
            title="LAT-02",
            source_date="2021-02-19",
            verification_category="OCR_EXTRACTED_UNVERIFIED",
            excerpt="2021-02-19 Low-energy fall Imaging record: L1 vertebral compression fracture. Managed nonoperatively.",
        ),
        "FACT-1": EvidenceSourceRef(
            source_ref_id="FACT-1",
            patient_id=3,
            source_type="CLINICAL_FACT",
            source_id=1,
            title="Allergy Note",
            source_date="2012-05-09",
            verification_category="CAREGIVER_REPORTED",
            excerpt="Generalized itchy rash after amoxicillin exposure, recorded as suspected drug allergy.",
        ),
        "RX-STOP": EvidenceSourceRef(
            source_ref_id="RX-STOP",
            patient_id=3,
            source_type="PRESCRIPTION",
            source_id=9,
            title="Diclofenac",
            source_date="2024-11-15",
            verification_category="DOCUMENTED_RECORD",
            excerpt="Prior topical diclofenac course ended; not an active prescription.",
        ),
    }

    def fake_ollama(**kwargs):
        assert "allowed_source_ref_ids" in kwargs["human"]
        return {
            "longitudinal_history": [
                # Grounded narrative paraphrase preserving L1 + nonoperative -> ACCEPTED
                {"statement": "History of L1 vertebral compression fracture managed nonoperatively after a low-energy fall.", "source_ref_ids": ["RPT-2-EVENT-42"]},
                # Hallucinated vertebral code (L2) -> REJECTED
                {"statement": "History of L2 vertebral compression fracture.", "source_ref_ids": ["RPT-2-EVENT-42"]},
                # Fabricated BROWSER ref -> REJECTED
                {"statement": "Chronic knee discomfort.", "source_ref_ids": ["BROWSER_HISTORY_1"]},
                # Current emergency incident leakage -> REJECTED
                {"statement": "Fall at home with right hip pain and confusion.", "source_ref_ids": ["RPT-2-EVENT-42"]},
            ],
            "allergies": [
                # Preserves suspected qualifier -> ACCEPTED
                {"statement": "Suspected amoxicillin rash reaction documented in medical history.", "source_ref_ids": ["FACT-1"]},
                # Drops suspected qualifier -> REJECTED
                {"statement": "Confirmed amoxicillin allergy reaction.", "source_ref_ids": ["FACT-1"]},
            ],
            "medications": [
                # Preserves stopped qualifier -> ACCEPTED
                {"statement": "Prior topical diclofenac therapy has ended and is discontinued.", "source_ref_ids": ["RX-STOP"]},
                # Drops ended/stopped status -> REJECTED
                {"statement": "Topical diclofenac gel prescribed regularly.", "source_ref_ids": ["RX-STOP"]},
            ],
        }

    monkeypatch.setattr(summarizer, "ollama_chat_json", fake_ollama)
    out, _, meta = summarizer._llm_structured_context(
        patient_id=3,
        incident_context={"initial_symptoms": "Fall at home with right hip pain and confusion"},
        authorized_sources=sources,
        chunks=[],
        api_key="",
        model="",
        provider="ollama",
        summary_mode="HOSPITAL_DETAILED_CASE_SUMMARY",
    )
    assert meta["accepted_generated_statements"] == 3
    assert meta["rejected_generated_statements"] == 5
    assert len(out["longitudinal_history"]) == 1
    assert len(out["allergies"]) == 1
    assert len(out["medications"]) == 1


def test_password_login_accepts_linked_google_email_for_doctor(monkeypatch):
    from fastapi import Request
    from app.routers import auth as auth_router
    from app.schemas import LoginIn
    from app.security import hash_password

    doc_user = SimpleNamespace(
        id=13,
        email="dr.junior@bharati-demo.org",
        google_email="gaju34254@gmail.com",
        full_name="Dr. Aarav Kulkarni (Demo Resident)",
        role="doctor",
        hospital_id=2,
        password_hash=hash_password("ValidPass#123"),
    )

    class _LoginDb:
        def __init__(self):
            self.calls = 0

        def query(self, model_or_col):
            owner = model_or_col if isinstance(model_or_col, type) else getattr(model_or_col, "owner_model", model_or_col)
            name = getattr(owner, "__name__", str(owner))
            if name == "User":
                self.calls += 1
                # First query checks User.email == email_norm (not found); second checks User.google_email == email_norm (found)
                return _FakeQuery([] if self.calls == 1 else [doc_user])
            if name == "Doctor":
                return _FakeQuery([SimpleNamespace(id=1, user_id=13, hospital_id=2, credential_status="VERIFIED")])
            return _FakeQuery([])

    monkeypatch.setattr(auth_router.institution_access_service if hasattr(auth_router, "institution_access_service") else __import__("app.services.institution_access_service", fromlist=["get_any_staff_membership"]), "get_any_staff_membership", lambda db, u: None, raising=False)
    from app.services import institution_access_service
    monkeypatch.setattr(institution_access_service, "get_any_staff_membership", lambda db, u: SimpleNamespace(hospital_id=2, staff_role="DOCTOR", membership_status="ACTIVE"))
    monkeypatch.setattr(institution_access_service, "get_user_hospital_permissions", lambda db, u: ["CLINICAL_CASE_READ"])

    req = Request({"type": "http", "client": ("127.0.0.1", 12345), "headers": []})
    res = auth_router.login(LoginIn(email="gaju34254@gmail.com", password="ValidPass#123"), req, _LoginDb())
    assert res["user"]["role"] == "doctor"
    assert res["user"]["google_email"] == "gaju34254@gmail.com"
    assert res["user"]["doctor_id"] == 1
    assert res["access_token"]
