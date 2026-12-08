"""Prompt 09/11 Suite B: OCR Chunking, Hash Deduplication, RAG Isolation & Retrieval Priorities."""
from datetime import datetime, timezone
import uuid

from ai.chunking import chunk_pages
from ai.summarizer import synthesize_structured_context
from app.db import SessionLocal
from app.models import (
    CareNote,
    CaregiverRelationship,
    EmergencyCase,
    EmergencyIncidentReport,
    EmergencyInformationSharingGrant,
    Hospital,
    MedicalDocumentChunk,
    MedicalReport,
    Patient,
    PatientClinicalFact,
    PrescriptionRecord,
    User,
)
from app.security import hash_password
from app.services import document_ingestion_service
from app.services.pipeline_services import DbServices
from app.services.runner import get_rag


def test_document_chunking_dedup_and_invalidation(tmp_path):
    pages = [
        (1, "Diagnosis: Hypertensive urgency.\n\nAllergy to Sulfa drugs."),
        (2, "Prescription: Amlodipine 5mg once daily. Follow up in 2 weeks."),
    ]
    chunks = chunk_pages(pages, size=80, overlap=15)
    assert len(chunks) >= 2
    assert all("page_number" in c and c["text"] for c in chunks)

    with SessionLocal() as db:
        u = uuid.uuid4().hex[:6]
        user = User(email=f"rag_{u}@example.com", password_hash=hash_password("Pass1234!"), full_name="Rag Pat", role="patient")
        db.add(user)
        db.flush()
        pat = Patient(user_id=user.id, family_code=f"RAG{u}".upper()[:10], consent_ai_summary=True)
        db.add(pat)
        db.flush()

        f1 = tmp_path / "doc1.txt"
        f1.write_text("First version: Metformin 500mg.", encoding="utf-8")
        r = MedicalReport(
            patient_id=pat.id,
            title="Med List",
            report_type="Prescription",
            storage_url=str(f1),
            ocr_status="pending",
        )
        db.add(r)
        db.commit()

        document_ingestion_service.process_report_document(db, r, file_path=f1)
        assert r.processing_status == "PROCESSED"
        ver1 = r.source_version

        # Exact same bytes skipped as deduplicated
        skipped = document_ingestion_service.process_report_document(db, r, file_path=f1, reprocess=False)
        assert skipped.source_version == ver1

        # Modified file replaces prior chunks cleanly
        f1.write_text("Second version: Lisinopril 10mg.", encoding="utf-8")
        updated = document_ingestion_service.process_report_document(db, r, file_path=f1, reprocess=True)
        assert updated.source_version == ver1 + 1
        db_chunks = (
            db.query(MedicalDocumentChunk)
            .filter(
                MedicalDocumentChunk.medical_report_id == r.id,
                MedicalDocumentChunk.is_active == True,  # noqa: E712
            )
            .all()
        )
        assert db_chunks and all("Lisinopril" in c.chunk_text for c in db_chunks)


def test_rag_strict_patient_isolation_and_allergy_retention():
    rag = get_rag()
    docs_pat_1 = [
        {"id": 101, "patient_id": 1, "title": "Allergy Card", "date": "2026-01-01", "text": "CRITICAL ALLERGY: Severe Anaphylaxis to Penicillin."},
        {"id": 102, "patient_id": 1, "title": "Noise Lab", "date": "2026-02-01", "text": "Routine lipid panel normal cholesterol triglycerides HDL LDL."},
    ]
    docs_pat_2 = [
        {"id": 201, "patient_id": 2, "title": "Pat 2 Secret", "date": "2026-03-01", "text": "Secret psychiatric history for patient 2 only."},
    ]
    store = rag.build_index(docs_pat_1 + docs_pat_2, patient_id=None)

    hits_p1, mode = rag.retrieve_for_patient(store, patient_id=1, query="chest pain allergy", k=4)
    assert mode in ("FAISS", "NUMPY_DENSE", "DETERMINISTIC_KEYWORD")
    assert all(h["patient_id"] == 1 for h in hits_p1)
    assert all(h["report_id"] != 201 for h in hits_p1)


async def _load_ev(svc, pid, cid, hosp_id=None, uid=None):
    return await svc.load_authorized_evidence(pid, case_id=cid, recipient_hospital_id=hosp_id, requesting_user_id=uid)


def test_allergy_preservation_outdated_meds_dependent_profile_and_privacy_exclusions():
    import asyncio

    with SessionLocal() as db:
        now = datetime.now(timezone.utc)
        u = uuid.uuid4().hex[:6]

        u_parent = User(email=f"par_{u}@example.com", password_hash=hash_password("Pass1234!"), full_name="Parent Rep", role="family")
        u_hosp = User(email=f"hos_{u}@example.com", password_hash=hash_password("Pass1234!"), full_name="Hosp Coord", role="hospital")
        db.add_all([u_parent, u_hosp])
        db.flush()

        dep = Patient(
            user_id=None,
            full_name="Child Dependent",
            profile_type="DEPENDENT",
            dob="2019-06-15",
            gender="F",
            family_code=f"DEP{u}".upper()[:10],
            consent_ai_summary=True,
        )
        hosp = Hospital(name=f"Shared Check Hosp {u}", address="Road 1", city="Pune", status="VERIFIED", operational_status="ACTIVE")
        db.add_all([dep, hosp])
        db.flush()

        rel = CaregiverRelationship(
            patient_id=dep.id,
            caregiver_user_id=u_parent.id,
            relationship_type="PARENT",
            authority_type="REPRESENTATIVE_MANAGED",
            status="ACTIVE",
            requested_by_user_id=u_parent.id,
            accepted_by_user_id=u_parent.id,
        )
        db.add(rel)

        c_prev = EmergencyCase(patient_id=dep.id, emergency_type="trauma", symptoms="Fall from bicycle", status="COMPLETED", created_at=now)
        c_curr = EmergencyCase(patient_id=dep.id, emergency_type="diabetic", symptoms="High fever and lethargy", status="CREATED", created_at=now)
        db.add_all([c_prev, c_curr])
        db.flush()

        db.add(EmergencyIncidentReport(
            emergency_case_id=c_curr.id,
            reporter_user_id=u_parent.id,
            reporter_type="FAMILY",
            reporter_role="family",
            report_type="SYMPTOM_UPDATE",
            reported_text="Fever spiked to 103F; many routine irrelevant vitals repeated.",
            verification_status="UNVERIFIED",
        ))
        db.add(PatientClinicalFact(patient_id=dep.id, fact_type="ALLERGY", fact_value="Peanut and Penicillin", clinical_status="ACTIVE"))
        db.add(PrescriptionRecord(
            patient_id=dep.id,
            recorded_by_user_id=u_parent.id,
            medication_name="OldAmoxicillin",
            dosage="250mg",
            status="STOPPED",
            verification_status="UNVERIFIED",
        ))
        db.add(CareNote(
            patient_id=dep.id,
            created_by_user_id=u_parent.id,
            title="PRIVATE_CAREGIVER_JOURNAL",
            content="Private emotional caregiver stressor must never enter clinical AI draft",
            visibility="PRIVATE_AUTHOR",
        ))
        db.add(EmergencyInformationSharingGrant(
            emergency_case_id=c_curr.id,
            patient_id=dep.id,
            recipient_hospital_id=hosp.id,
            granted_by_user_id=u_parent.id,
            approved_categories=["ALLERGIES", "EMERGENCY_INCIDENT"],
            approved_report_ids=[],
            grant_status="ACTIVE",
        ))
        db.commit()
        dep_id, c_curr_id, c_prev_id, hosp_id, par_id = dep.id, c_curr.id, c_prev.id, hosp.id, u_parent.id

    svc = DbServices()
    full_evidence = asyncio.run(_load_ev(svc, dep_id, c_curr_id, uid=par_id))
    assert any("Penicillin" in a["statement"] for a in full_evidence["allergies"])
    assert not any("OldAmoxicillin" in m["statement"] for m in full_evidence["medications"])
    assert "Private emotional caregiver stressor" not in str(full_evidence)

    inc_ctx = asyncio.run(svc.load_incident_context(c_curr_id))
    synth = synthesize_structured_context(
        patient_id=dep_id,
        incident_context=inc_ctx,
        evidence_bundle=full_evidence,
        rag=get_rag(),
        api_key="",
    )
    sc = synth["structured_content"]
    assert any("Penicillin" in st["statement"] for st in sc["section_d_medications_and_allergies"]["allergies"])
    assert any(m["category"] == "MEDICATION_HISTORY_UNAVAILABLE" for m in sc["section_e_missing_and_conflicting"])

    hosp_evidence = asyncio.run(_load_ev(svc, dep_id, c_curr_id, hosp_id=hosp_id))
    assert len(hosp_evidence["allergies"]) >= 1
    assert hosp_evidence["medications"] == []
    assert hosp_evidence["docs"] == []
