"""Prompt 10/11 Suite A: Outcomes, Separation of Concerns, Discharge AI, Follow-Ups & Strict RBAC."""
from datetime import datetime, timedelta, timezone
import uuid
import pytest

from app.db import SessionLocal
from app.models import (
    AiContextDraft,
    ClinicalAssessment,
    DischargeSummary,
    Doctor,
    DoctorAssignment,
    EmergencyCase,
    EmergencyOutcome,
    FollowUpPlan,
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
    PatientClinicalFact,
    PatientEncounter,
    PhysicalResourceUnit,
    ResourceAllocation,
    User,
)
from app.security import create_token


def _auth(tok: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {tok}"}


@pytest.fixture
def p10_env(client):
    u = uuid.uuid4().hex[:6]
    now = datetime.now(timezone.utc)
    with SessionLocal() as db:
        u_pat = User(email=f"p10a_pat_{u}@test.com", password_hash="h", full_name="Vikram Rao", role="patient")
        u_fam = User(email=f"p10a_fam_{u}@test.com", password_hash="h", full_name="Neha Rao", role="family")
        u_ha = User(email=f"p10a_ha_{u}@test.com", password_hash="h", full_name="Alpha Coordinator", role="hospital")
        u_hb = User(email=f"p10a_hb_{u}@test.com", password_hash="h", full_name="Beta Coordinator", role="hospital")
        u_doc_a = User(email=f"p10a_doca_{u}@test.com", password_hash="h", full_name="Dr. Arjun Mehta", role="doctor")
        u_doc_unassigned = User(email=f"p10a_docu_{u}@test.com", password_hash="h", full_name="Dr. Unassigned SameHosp", role="doctor")
        u_admin = User(email=f"p10a_adm_{u}@test.com", password_hash="h", full_name="Sys Admin", role="admin")
        db.add_all([u_pat, u_fam, u_ha, u_hb, u_doc_a, u_doc_unassigned, u_admin])
        db.flush()

        h_a = Hospital(name=f"Alpha Heart Hospital {u}", address="1 Med Plaza", city="Pune", lat=18.52, lng=73.85, status="VERIFIED")
        h_b = Hospital(name=f"Beta General {u}", address="2 West Ave", city="Pune", lat=18.55, lng=73.88, status="VERIFIED")
        db.add_all([h_a, h_b])
        db.flush()

        u_ha.hospital_id = h_a.id
        u_hb.hospital_id = h_b.id
        u_doc_a.hospital_id = h_a.id
        u_doc_unassigned.hospital_id = h_a.id

        dept = HospitalDepartment(hospital_id=h_a.id, department_name="Cardiology", department_code="CARD")
        db.add(dept)
        db.flush()

        ward = HospitalWard(hospital_id=h_a.id, department_id=dept.id, ward_name="CCU", ward_code=f"CCU-{u}", ward_type="ICU")
        db.add(ward)
        db.flush()

        room = HospitalRoom(hospital_id=h_a.id, ward_id=ward.id, room_number=f"C-{u}", room_name="CCU Pod 1", room_type="ICU_POD")
        db.add(room)
        db.flush()

        hr = HospitalResource(hospital_id=h_a.id, resource_type="ICU_BED", total=1, available=0, staffed_capacity=1, occupied_count=1, tracking_mode="UNIT_TRACKED")
        db.add(hr)
        db.flush()

        bed = PhysicalResourceUnit(
            hospital_id=h_a.id,
            hospital_resource_id=hr.id,
            department_id=dept.id,
            ward_id=ward.id,
            room_id=room.id,
            unit_code=f"CCU-BED-{u}",
            unit_name="CCU Bed 1",
            resource_type="ICU_BED",
            operational_status="OPERATIONAL",
            staffing_status="STAFFED",
            allocation_state="OCCUPIED",
        )
        db.add(bed)
        db.flush()

        doc_a = Doctor(user_id=u_doc_a.id, hospital_id=h_a.id, specialty="Cardiology", credential_status="VERIFIED", is_available=True)
        doc_u = Doctor(user_id=u_doc_unassigned.id, hospital_id=h_a.id, specialty="Cardiology", credential_status="VERIFIED", is_available=True)
        db.add_all([doc_a, doc_u])
        db.flush()

        db.add_all([
            HospitalStaffMembership(hospital_id=h_a.id, user_id=u_ha.id, staff_role="EMERGENCY_COORDINATOR", membership_status="ACTIVE"),
            HospitalStaffMembership(hospital_id=h_b.id, user_id=u_hb.id, staff_role="EMERGENCY_COORDINATOR", membership_status="ACTIVE"),
            HospitalStaffMembership(hospital_id=h_a.id, user_id=u_doc_a.id, staff_role="DOCTOR", membership_status="ACTIVE"),
            HospitalStaffMembership(hospital_id=h_a.id, user_id=u_doc_unassigned.id, staff_role="DOCTOR", membership_status="ACTIVE"),
        ])

        pat = Patient(
            user_id=u_pat.id,
            full_name="Vikram Rao",
            phone=f"999{u}",
            family_code=f"FAM{u}",
            consent_ai_summary=True,
            profile_type="SELF",
            authority_type="SELF_OWNED",
        )
        db.add(pat)
        db.flush()

        # Family starts with READ scopes ONLY (no APPOINTMENT_MANAGE yet)
        for sc in ("PROFILE_READ", "CARE_CONTINUITY_READ", "EMERGENCY_STATUS_READ", "APPOINTMENT_READ", "HEALTH_TIMELINE_READ"):
            db.add(
                PatientAccessGrant(
                    patient_id=pat.id,
                    grantee_user_id=u_fam.id,
                    granted_by_user_id=u_pat.id,
                    scope=sc,
                    status="ACTIVE",
                )
            )

        case = EmergencyCase(
            patient_id=pat.id,
            emergency_type="cardiac",
            status="IN_TREATMENT",
            priority=1,
            lat=18.52,
            lng=73.85,
            hospital_id=h_a.id,
            doctor_id=doc_a.id,
        )
        db.add(case)
        db.flush()

        enc = PatientEncounter(
            hospital_id=h_a.id,
            patient_id=pat.id,
            emergency_case_id=case.id,
            encounter_reference=f"ENC-{u}",
            encounter_type="EMERGENCY_REFERRAL",
            encounter_status="ARRIVED",
            current_department_id=dept.id,
            current_ward_id=ward.id,
            current_room_id=room.id,
            current_bed_id=bed.id,
            arrival_at=now - timedelta(hours=2),
        )
        db.add(enc)
        db.flush()

        alloc = ResourceAllocation(
            hospital_id=h_a.id,
            physical_resource_unit_id=bed.id,
            patient_encounter_id=enc.id,
            emergency_case_id=case.id,
            allocation_status="OCCUPIED",
            assigned_by_user_id=u_ha.id,
            assigned_at=now - timedelta(hours=1),
            occupied_at=now - timedelta(minutes=50),
        )
        db.add(alloc)

        db.add(
            ClinicalAssessment(
                hospital_id=h_a.id,
                patient_encounter_id=enc.id,
                assessed_by_doctor_id=doc_a.id,
                assessed_by_user_id=u_doc_a.id,
                assessment_type="INITIAL_ASSESSMENT",
                assessment_status="SIGNED",
                presenting_complaint="Acute substernal chest pain",
                clinician_findings="Troponin-I elevated; anterior ST-T depression.",
                signed_at=now - timedelta(minutes=30),
            )
        )

        db.add(
            AiContextDraft(
                emergency_case_id=case.id,
                patient_id=pat.id,
                version=1,
                draft_type="EMERGENCY_CONTEXT",
                generation_mode="DETERMINISTIC_FALLBACK",
                validation_status="VALID",
                structured_content={"section_a_patient_identity": {"patient_id": pat.id}},
                evidence_references=[],
                source_version_snapshot={},
                is_current=True,
                created_by_user_id=u_doc_a.id,
                created_at=now - timedelta(minutes=25),
            )
        )
        db.commit()

        return {
            "pat": pat,
            "fam_id": u_fam.id,
            "case_id": case.id,
            "enc_id": enc.id,
            "bed_id": bed.id,
            "alloc_id": alloc.id,
            "dept_id": dept.id,
            "h_a_id": h_a.id,
            "tokens": {
                "pat": create_token(u_pat),
                "fam": create_token(u_fam),
                "ha": create_token(u_ha),
                "hb": create_token(u_hb),
                "doc_a": create_token(u_doc_a),
                "doc_u": create_token(u_doc_unassigned),
                "admin": create_token(u_admin),
            },
        }


def test_admitted_preserves_bed_until_explicit_discharge_turnaround_and_doctor_verify(client, p10_env):
    f = p10_env
    cid = f["case_id"]

    # 1. Cross-hospital staff and unassigned same-hospital doctor are strictly blocked
    for role_tok in (f["tokens"]["hb"], f["tokens"]["doc_u"], f["tokens"]["admin"]):
        r = client.post(
            f"/api/emergency/{cid}/outcome",
            headers=_auth(role_tok),
            json={"disposition": "ADMITTED", "disposition_notes": "Unauthorized attempt"},
        )
        assert r.status_code == 403

    # 2. Hospital Alpha records ADMITTED with idempotency key -> REVIEWED (unverified by doctor yet)
    idem = f"out-{uuid.uuid4().hex[:8]}"
    r_adm = client.post(
        f"/api/emergency/{cid}/outcome",
        headers=_auth(f["tokens"]["ha"]),
        json={
            "disposition": "ADMITTED",
            "disposition_notes": "Admitted to CCU for serial troponins and telemetry.",
            "admitted_department": "Coronary Care Unit",
            "idempotency_key": idem,
        },
    )
    assert r_adm.status_code == 201
    adm_out = r_adm.json()
    assert adm_out["disposition"] == "ADMITTED"
    assert adm_out["admitted_department"] == "Coronary Care Unit"
    assert adm_out["verification_status"] == "REVIEWED"
    assert adm_out["encounter_id"] == f["enc_id"]

    # Idempotent replay returns exact existing outcome
    r_replay = client.post(
        f"/api/emergency/{cid}/outcome",
        headers=_auth(f["tokens"]["ha"]),
        json={"disposition": "ADMITTED", "disposition_notes": "Retry", "idempotency_key": idem},
    )
    assert r_replay.status_code == 201
    assert r_replay.json()["id"] == adm_out["id"]

    # CRITICAL SEPARATION CHECK: PatientEncounter is ADMITTED and occupied CCU bed remains OCCUPIED!
    with SessionLocal() as db:
        enc = db.get(PatientEncounter, f["enc_id"])
        alloc = db.get(ResourceAllocation, f["alloc_id"])
        bed = db.get(PhysicalResourceUnit, f["bed_id"])
        assert enc.encounter_status == "ADMITTED"
        assert alloc.allocation_status == "OCCUPIED"
        assert bed.allocation_state == "OCCUPIED"
        assert bed.operational_status == "OPERATIONAL"

    # Non-physician coordinator cannot verify clinician outcome sign-off
    r_ver_ha = client.post(
        f"/api/emergency/{cid}/outcome/{adm_out['id']}/verify",
        headers=_auth(f["tokens"]["ha"]),
        json={"approved": True},
    )
    assert r_ver_ha.status_code == 403

    # Attending physician verifies outcome -> CLINICIAN_VERIFIED
    r_ver_doc = client.post(
        f"/api/emergency/{cid}/outcome/{adm_out['id']}/verify",
        headers=_auth(f["tokens"]["doc_a"]),
        json={"approved": True, "verification_notes": "Admission confirmed by cardiologist."},
    )
    assert r_ver_doc.status_code == 200
    assert r_ver_doc.json()["verification_status"] == "CLINICIAN_VERIFIED"

    # 3. Amend outcome to DISCHARGED -> Encounter DISCHARGED + Bed released to CLEANING turnaround!
    r_amend = client.patch(
        f"/api/emergency/{cid}/outcome",
        headers=_auth(f["tokens"]["doc_a"]),
        json={
            "disposition": "DISCHARGED",
            "disposition_notes": "Chest pain resolved; stable for outpatient cardiology follow-up.",
            "amendment_reason": "Inpatient stay completed cleanly.",
        },
    )
    assert r_amend.status_code == 200
    assert r_amend.json()["version"] == 2
    assert r_amend.json()["disposition"] == "DISCHARGED"
    assert r_amend.json()["verification_status"] == "CLINICIAN_VERIFIED"

    with SessionLocal() as db:
        enc = db.get(PatientEncounter, f["enc_id"])
        alloc = db.get(ResourceAllocation, f["alloc_id"])
        bed = db.get(PhysicalResourceUnit, f["bed_id"])
        assert enc.encounter_status == "DISCHARGED"
        assert enc.discharge_at is not None
        assert alloc.allocation_status == "RELEASED"
        assert bed.allocation_state == "UNALLOCATED"
        assert bed.operational_status == "CLEANING"


def test_discharge_ocr_12section_synthesis_approval_and_draft_invalidation(client, p10_env):
    f = p10_env
    cid = f["case_id"]

    # 1. Corrupt PDF upload marks FAILED honestly without fabricating text
    r_bad = client.post(
        f"/api/emergency/{cid}/discharge-documents",
        headers=_auth(f["tokens"]["ha"]),
        files={"file": ("broken_scan.pdf", b"%PDF-1.4 BROKEN_CORRUPT_STREAM", "application/pdf")},
        data={"title": "Corrupt Scan", "document_type": "DISCHARGE_SUMMARY"},
    )
    assert r_bad.status_code == 201
    assert r_bad.json()["processing_status"] == "FAILED"

    # 2. Valid TXT discharge record indexes MedicalDocumentChunk and synthesizes 12-section draft
    r_good = client.post(
        f"/api/emergency/{cid}/discharge-documents",
        headers=_auth(f["tokens"]["ha"]),
        files={
            "file": (
                "discharge_card.txt",
                b"Hospital Discharge Card: Coronary angiography performed. Troponin stabilized. Precautions: Report chest pain.",
                "text/plain",
            )
        },
        data={"title": "Official CCU Discharge Record", "document_type": "DISCHARGE_SUMMARY"},
    )
    assert r_good.status_code == 201
    body_g = r_good.json()
    assert body_g["processing_status"] == "PROCESSED"
    assert body_g["extraction_method"] == "TEXT_READ"

    with SessionLocal() as db:
        chunks = db.query(MedicalDocumentChunk).filter(MedicalDocumentChunk.medical_report_id == body_g["report_id"]).count()
        assert chunks >= 1

    # 3. Synthesize clinician-input draft -> verifies 12-section non-diagnostic schema & links signed assessment
    r_gen = client.post(
        f"/api/emergency/{cid}/discharge-summary/generate",
        headers=_auth(f["tokens"]["doc_a"]),
        json={
            "primary_diagnosis": "Unstable Angina (Resolved)",
            "treatment_summary": "Serial cardiac biomarkers and dual antiplatelet initiation",
            "discharge_condition": "STABLE",
            "precautions": ["Return to ED if chest tightness lasts > 5 minutes"],
            "dietary_restrictions": ["Low sodium cardiac diet"],
            "follow_up_instructions": "Cardiology clinic within 7 days",
        },
    )
    assert r_gen.status_code == 201
    ds = r_gen.json()
    assert ds["status"] == "PENDING_REVIEW"
    assert ds["primary_diagnosis"] == "Unstable Angina (Resolved)"
    assert ds["non_diagnostic_disclaimer"]
    assert "sections_12" in ds["summary_data"]
    assert set(ds["summary_data"]["sections_12"].keys()) == {
        "1_patient_identity_and_encounter",
        "2_emergency_trigger_and_presentation",
        "3_clinical_timeline_and_hospital_course",
        "4_investigations_and_report_highlights",
        "5_verified_procedures_and_treatments",
        "6_verified_diagnosis_or_impression",
        "7_discharge_disposition_and_condition",
        "8_reconciled_medications",
        "9_follow_up_instructions_and_appointments",
        "10_red_flag_warning_precautions",
        "11_missing_information_and_unverified_flags",
        "12_clinician_verification_and_disclaimer",
    }

    # Unassigned same-hospital doctor CANNOT approve!
    r_unassigned = client.post(
        f"/api/emergency/{cid}/discharge-summary/{ds['id']}/approve",
        headers=_auth(f["tokens"]["doc_u"]),
        json={"approval_notes": "Unassigned doctor attempt"},
    )
    assert r_unassigned.status_code == 403

    # Assigned attending physician approves -> invalidates stale AI draft & enforces single current approved
    r_app = client.post(
        f"/api/emergency/{cid}/discharge-summary/{ds['id']}/approve",
        headers=_auth(f["tokens"]["doc_a"]),
        json={"approval_notes": "Verified complete discharge instructions."},
    )
    assert r_app.status_code == 200
    assert r_app.json()["is_current_approved"] is True

    with SessionLocal() as db:
        stale_drafts = db.query(AiContextDraft).filter(AiContextDraft.emergency_case_id == cid, AiContextDraft.is_current == True).count()  # noqa: E712
        assert stale_drafts == 0


def test_followup_permissions_appointment_link_and_timeline_filters(client, p10_env):
    f = p10_env
    cid = f["case_id"]

    # 1. Create follow-up plan & block duplicate identical follow-up
    r_fu = client.post(
        f"/api/emergency/{cid}/follow-ups",
        headers=_auth(f["tokens"]["doc_a"]),
        json={
            "specialty": "Cardiology",
            "provider_name": "Dr. Arjun Mehta",
            "timeframe": "Within 7 days",
            "scheduled_date": "2026-12-20",
            "instructions": "Repeat lipid profile and resting ECG before visit.",
        },
    )
    assert r_fu.status_code == 201
    fu_id = r_fu.json()["id"]
    assert r_fu.json()["timeframe"] == "Within 7 days"

    r_dup = client.post(
        f"/api/emergency/{cid}/follow-ups",
        headers=_auth(f["tokens"]["doc_a"]),
        json={"specialty": "cardiology", "instructions": "Repeat lipid profile and resting ECG before visit."},
    )
    assert r_dup.status_code == 409

    # 2. Family with ONLY CARE_CONTINUITY_READ / APPOINTMENT_READ CANNOT mutate follow-up or create appointment
    r_fam_deny = client.patch(
        f"/api/follow-ups/{fu_id}",
        headers=_auth(f["tokens"]["fam"]),
        json={"status": "SCHEDULED", "scheduled_date": "2026-12-21"},
    )
    assert r_fam_deny.status_code == 403

    # Patient grants APPOINTMENT_MANAGE to caregiver
    with SessionLocal() as db:
        db.add(
            PatientAccessGrant(
                patient_id=f["pat"].id,
                grantee_user_id=f["fam_id"],
                granted_by_user_id=f["pat"].user_id,
                scope="APPOINTMENT_MANAGE",
                status="ACTIVE",
            )
        )
        db.commit()

    # Family still CANNOT clinically mark follow-up COMPLETED
    r_fam_complete = client.patch(
        f"/api/follow-ups/{fu_id}",
        headers=_auth(f["tokens"]["fam"]),
        json={"status": "COMPLETED"},
    )
    assert r_fam_complete.status_code == 403

    # Family CAN schedule follow-up & create linked Personal Appointment
    r_fam_sched = client.patch(
        f"/api/follow-ups/{fu_id}",
        headers=_auth(f["tokens"]["fam"]),
        json={"status": "SCHEDULED", "scheduled_date": "2026-12-21"},
    )
    assert r_fam_sched.status_code == 200

    r_appt = client.post(
        f"/api/health-profiles/{f['pat'].id}/appointments",
        headers=_auth(f["tokens"]["fam"]),
        json={
            "source_follow_up_plan_id": fu_id,
            "specialty": "Cardiology",
            "provider_name": "Dr. Arjun Mehta",
            "appointment_title": "Post-Emergency Cardiology Follow-Up",
            "appointment_at": "2026-12-21T09:30:00Z",
            "timezone": "UTC",
        },
    )
    assert r_appt.status_code == 201

    # 3. Timeline preserves both FollowUpPlan and Appointment linkage cleanly and honors filters
    r_tl = client.get(
        f"/api/patient/health-timeline?patient_id={f['pat'].id}&category=FOLLOW_UPS",
        headers=_auth(f["tokens"]["fam"]),
    )
    assert r_tl.status_code == 200
    evs = r_tl.json()["events"]
    fu_evs = [e for e in evs if e["event_type"] == "FOLLOW_UP_PLAN"]
    assert len(fu_evs) == 1
    assert fu_evs[0]["metadata"]["linked_appointment_id"] == r_appt.json()["id"]
    assert any(e["id"] == f"appt-{r_appt.json()['id']}" for e in evs)

    r_adm_tl = client.get(
        f"/api/patient/health-timeline?patient_id={f['pat'].id}&category=ADMISSIONS_DISCHARGES",
        headers=_auth(f["tokens"]["pat"]),
    )
    assert r_adm_tl.status_code == 200
    assert any(e["event_type"] == "HOSPITAL_ENCOUNTER" for e in r_adm_tl.json()["events"])
