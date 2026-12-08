"""Prompt 10/11 Suite C: Two-Episode Longitudinal Intelligence, Prompt 09 Guardrails & AI Exposure Rules."""
import asyncio
from datetime import datetime, timedelta, timezone
import uuid

from ai.agents import DoctorAgent
from app.db import SessionLocal
from app.models import (
    CareNote,
    ClinicalAssessment,
    DischargeSummary,
    Doctor,
    EmergencyCase,
    EmergencyOutcome,
    Hospital,
    HospitalStaffMembership,
    Patient,
    PatientClinicalFact,
    PatientEncounter,
    User,
)
from app.security import create_token
from app.services.pipeline_services import DbServices
from app.services.serialize import case_dict


def _auth(tok: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {tok}"}


def test_two_episode_longitudinal_retrieval_and_privacy_isolation(client):
    """End-to-end Episode 1 -> Episode 2 test verifying:
    - Episode 1 verified Outcome, Approved Discharge Summary, Signed Assessment, and Reconciled Meds
      (including clear separation of STOP discontinued history) flow into Episode 2 evidence retrieval.
    - Private CareNotes, superseded drafts, and unapproved summaries never leak into Episode 2 evidence.
    - Audit 19A: DoctorAgent.recommend never invents clinical specialty from emergency_type.
    - Audit 19B: serialize.case_dict strips ai_summary for admin or when consent_ai_summary=False.
    """
    u = uuid.uuid4().hex[:6]
    now = datetime.now(timezone.utc)

    with SessionLocal() as db:
        u_pat = User(email=f"p10c_pat_{u}@test.com", password_hash="h", full_name="Ramesh Verma", role="patient")
        u_ha = User(email=f"p10c_ha_{u}@test.com", password_hash="h", full_name="Alpha Coord", role="hospital")
        u_hb = User(email=f"p10c_hb_{u}@test.com", password_hash="h", full_name="Beta Coord", role="hospital")
        u_doc_a = User(email=f"p10c_doca_{u}@test.com", password_hash="h", full_name="Dr. Alpha", role="doctor")
        u_doc_b = User(email=f"p10c_docb_{u}@test.com", password_hash="h", full_name="Dr. Beta", role="doctor")
        db.add_all([u_pat, u_ha, u_hb, u_doc_a, u_doc_b])
        db.flush()

        h_a = Hospital(name=f"Alpha General {u}", address="1 A", city="Pune", lat=18.52, lng=73.85, status="VERIFIED")
        h_b = Hospital(name=f"Beta Metro {u}", address="2 B", city="Pune", lat=18.55, lng=73.88, status="VERIFIED")
        db.add_all([h_a, h_b])
        db.flush()
        u_ha.hospital_id = h_a.id
        u_hb.hospital_id = h_b.id
        u_doc_a.hospital_id = h_a.id
        u_doc_b.hospital_id = h_b.id

        doc_a = Doctor(user_id=u_doc_a.id, hospital_id=h_a.id, specialty="Cardiology", credential_status="VERIFIED", is_available=True)
        doc_b = Doctor(user_id=u_doc_b.id, hospital_id=h_b.id, specialty="Neurology", credential_status="VERIFIED", is_available=True)
        db.add_all([doc_a, doc_b])
        db.flush()

        db.add_all([
            HospitalStaffMembership(hospital_id=h_a.id, user_id=u_ha.id, staff_role="EMERGENCY_COORDINATOR", membership_status="ACTIVE"),
            HospitalStaffMembership(hospital_id=h_b.id, user_id=u_hb.id, staff_role="EMERGENCY_COORDINATOR", membership_status="ACTIVE"),
            HospitalStaffMembership(hospital_id=h_a.id, user_id=u_doc_a.id, staff_role="DOCTOR", membership_status="ACTIVE"),
            HospitalStaffMembership(hospital_id=h_b.id, user_id=u_doc_b.id, staff_role="DOCTOR", membership_status="ACTIVE"),
        ])

        pat = Patient(user_id=u_pat.id, full_name="Ramesh Verma", phone=f"777{u}", family_code=f"FAM{u}", consent_ai_summary=True)
        db.add(pat)
        db.flush()

        # Private family CareNote MUST NEVER appear in Emergency Evidence Retrieval
        db.add(
            CareNote(
                patient_id=pat.id,
                created_by_user_id=u_pat.id,
                title="PRIVATE_CARENOTE_DIARY",
                content="Personal emotional note: felt tired after walking upstairs.",
                category="DAILY_OBSERVATION",
                visibility="PRIVATE_AUTHOR",
                status="ACTIVE",
            )
        )

        # Baseline allergy & medication
        db.add(PatientClinicalFact(patient_id=pat.id, fact_type="ALLERGY", fact_value="Penicillin (Anaphylaxis)", clinical_status="ACTIVE"))
        db.add(PatientClinicalFact(patient_id=pat.id, fact_type="MEDICATION", fact_value="Aspirin 75mg", clinical_status="ACTIVE"))

        # --- EPISODE 1 at Hospital Alpha ---
        c1 = EmergencyCase(
            patient_id=pat.id,
            emergency_type="cardiac",
            status="IN_TREATMENT",
            priority=1,
            lat=18.52,
            lng=73.85,
            hospital_id=h_a.id,
            doctor_id=doc_a.id,
            created_at=now - timedelta(days=14),
        )
        db.add(c1)
        db.flush()

        enc1 = PatientEncounter(
            hospital_id=h_a.id,
            patient_id=pat.id,
            emergency_case_id=c1.id,
            encounter_reference=f"E1-{u}",
            encounter_type="EMERGENCY_REFERRAL",
            encounter_status="ARRIVED",
        )
        db.add(enc1)
        db.flush()

        db.add(
            ClinicalAssessment(
                hospital_id=h_a.id,
                patient_encounter_id=enc1.id,
                assessed_by_doctor_id=doc_a.id,
                assessed_by_user_id=u_doc_a.id,
                assessment_type="INITIAL_ASSESSMENT",
                assessment_status="SIGNED",
                presenting_complaint="Exertional angina",
                clinician_findings="NSTEMI confirmed; LAD DES deployed",
                signed_at=now - timedelta(days=14),
            )
        )
        # Unapproved rejected discharge summary v1 + approved discharge summary v2
        db.add(
            DischargeSummary(
                emergency_case_id=c1.id,
                patient_id=pat.id,
                hospital_id=h_a.id,
                version=1,
                status="REJECTED",
                primary_diagnosis="REJECTED_DRAFT_DIAGNOSIS_DO_NOT_SURFACE",
                discharge_condition="STABLE",
                summary_data={"disclaimer": "draft"},
                is_current_approved=False,
            )
        )
        db.commit()

        tok_doc_a = create_token(u_doc_a)
        c1_id = c1.id
        c2_pat_id = pat.id
        h_b_id = h_b.id
        u_doc_b_id = u_doc_b.id
        doc_b_id = doc_b.id

    # Complete Episode 1 via real APIs: outcome -> discharge v2 approve -> STOP Aspirin & START Ticagrelor
    r_o1 = client.post(
        f"/api/emergency/{c1_id}/outcome",
        headers=_auth(tok_doc_a),
        json={"disposition": "DISCHARGED", "disposition_notes": "Episode 1 NSTEMI stented and discharged."},
    )
    assert r_o1.status_code == 201

    r_ds2 = client.post(
        f"/api/emergency/{c1_id}/discharge-summary/generate",
        headers=_auth(tok_doc_a),
        json={"primary_diagnosis": "NSTEMI Post-LAD Stenting", "discharge_condition": "AMBULATORY"},
    )
    assert r_ds2.status_code == 201
    assert client.post(
        f"/api/emergency/{c1_id}/discharge-summary/{r_ds2.json()['id']}/approve",
        headers=_auth(tok_doc_a),
        json={"approval_notes": "Final Episode 1 approval"},
    ).status_code == 200

    assert client.post(
        f"/api/emergency/{c1_id}/medication-reconciliation",
        headers=_auth(tok_doc_a),
        json={"medication_name": "Aspirin", "dosage": "75mg", "action": "STOP", "clinical_indication": "Switched to Ticagrelor"},
    ).status_code == 201
    assert client.post(
        f"/api/emergency/{c1_id}/medication-reconciliation",
        headers=_auth(tok_doc_a),
        json={"medication_name": "Ticagrelor", "dosage": "90mg", "action": "START", "clinical_indication": "DAPT post-DES"},
    ).status_code == 201

    # --- EPISODE 2: Patient presents 2 weeks later to Hospital Beta ---
    with SessionLocal() as db:
        c2 = EmergencyCase(
            patient_id=c2_pat_id,
            emergency_type="stroke",
            status="ACCEPTED",
            priority=1,
            lat=18.55,
            lng=73.88,
            hospital_id=h_b_id,
            doctor_id=doc_b_id,
            ai_summary={"summary": "Sensitive pre-arrival clinical context"},
        )
        db.add(c2)
        db.commit()
        c2_id = c2.id

        # Check Audit 19B: serialize.case_dict blocks ai_summary for admin & respects consent_ai_summary=False
        c2_loaded = db.get(EmergencyCase, c2_id)
        assert case_dict(c2_loaded, "admin", detail=True)["ai_summary"] is None
        assert case_dict(c2_loaded, "doctor", detail=True)["ai_summary"] is not None
        c2_loaded.patient.consent_ai_summary = False
        assert case_dict(c2_loaded, "doctor", detail=True)["ai_summary"] is None
        c2_loaded.patient.consent_ai_summary = True
        db.commit()

    # Check Audit 19A: DoctorAgent.recommend NEVER autonomously infers specialty ("Neurology") from emergency_type ("stroke")
    rec_raw = DoctorAgent.recommend("stroke", None)
    assert rec_raw["specialty"] is None
    assert rec_raw["advisory_status"] == "AWAITING_CLINICIAN_SPECIFICATION"

    # Retrieve Longitudinal Evidence for Episode 2 as Hospital Beta Dr. Beta
    bundle = asyncio.run(
        DbServices().load_authorized_evidence(
            c2_pat_id,
            case_id=c2_id,
            recipient_hospital_id=h_b_id,
            requesting_user_id=u_doc_b_id,
        )
    )
    prev_stmts = " ".join(e["statement"] for e in bundle["previous_emergencies"])
    med_stmts = " ".join(m["statement"] for m in bundle["medications"])
    all_text = prev_stmts + " " + med_stmts + " " + " ".join(r.excerpt for r in bundle["source_refs"].values())

    assert "NSTEMI Post-LAD Stenting" in prev_stmts
    assert "NSTEMI confirmed" in prev_stmts
    assert "REJECTED_DRAFT_DIAGNOSIS_DO_NOT_SURFACE" not in all_text
    assert "PRIVATE_CARENOTE_DIARY" not in all_text
    assert "Ticagrelor" in med_stmts
    assert any(m.get("is_discontinued") is True and "Aspirin" in m["statement"] for m in bundle["medications"])
