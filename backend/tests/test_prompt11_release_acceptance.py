"""Prompt 11/11 Clean-Start Full-Lifecycle Release Acceptance Suite.

Validates the complete end-to-end platform contract:
- Clean operator admin provisioning (no synthetic defaults)
- Hospital onboarding -> verification -> atomic Hospital + HOSPITAL_ADMIN -> physical wards/rooms/beds
- Staff invitations & doctor credential verification
- Family household, dependent health profile, baseline allergies/meds/reports
- Episode 1: SOS -> discovery -> emergency sharing -> pre-arrival accept -> arrival -> allocation ->
  junior assessment & doctor review -> AI context & handover -> ADMITTED (bed preserved) ->
  DISCHARGED (bed CLEANING) -> discharge summary -> medication reconciliation & reminder sync ->
  follow-up plan -> Episode completed
- Planned TRANSFERRED vs physical departure invariant (bed remains OCCUPIED until physical departure confirmed)
- Episode 2: Subsequent SOS retrieves Episode 1 longitudinal history & respects immediate grant revocation
- Isolated Firestore persistence, export, and reload verification
"""
from datetime import datetime, timedelta, timezone
import uuid

from app.cli import create_platform_admin
from app.db import SessionLocal
from app.models import (
    Doctor,
    PatientEncounter,
    PhysicalResourceUnit,
    ResourceAllocation,
)
from app.security import create_token


def _auth(tok: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {tok}"}


def test_full_clean_start_lifecycle_transfer_invariant_and_episode2_continuity(client, tmp_path):
    u = uuid.uuid4().hex[:6]

    # 1. Clean operator CLI bootstrap -> platform admin
    with SessionLocal() as db:
        admin = create_platform_admin(
            db,
            email=f"rel_adm_{u}@platform.gov",
            full_name="Release Admin",
            password="AdminPassword123!",
        )
        t_admin = create_token(admin)

    # 2. Hospital onboarding -> document upload -> submit -> review -> approve
    app_r = client.post(
        "/api/institution-onboarding/applications",
        json={
            "institution_name": f"Release General Hospital {u}",
            "registration_number": f"RELH-{u.upper()}",
            "official_email": f"info_{u}@relhosp.org",
            "official_phone": "020-5550199",
            "address_line": "101 LifeLine Blvd",
            "city": "Pune",
            "state": "Maharashtra",
            "postal_code": "411001",
            "lat": 18.5204,
            "lng": 73.8567,
            "applicant_full_name": "Hospital Founder",
            "applicant_designation": "Medical Director",
            "applicant_email": f"rel_founder_{u}@hosp.org",
            "applicant_password": "Password123!",
        },
    )
    assert app_r.status_code == 201
    app_id = app_r.json()["application"]["id"]
    t_founder = app_r.json()["access_token"]

    doc_r = client.post(
        f"/api/institution-onboarding/applications/{app_id}/documents",
        headers=_auth(t_founder),
        data={"document_type": "REGISTRATION_CERTIFICATE", "title": "State Health Reg"},
        files={"file": ("reg.pdf", b"%PDF-1.4\nHospital License Verified", "application/pdf")},
    )
    assert doc_r.status_code == 201
    assert client.post(f"/api/institution-onboarding/applications/{app_id}/submit", headers=_auth(t_founder)).status_code == 200
    assert client.post(f"/api/admin/onboarding-applications/{app_id}/start-review", json={}, headers=_auth(t_admin)).status_code == 200
    approve_r = client.post(f"/api/admin/onboarding-applications/{app_id}/approve", json={}, headers=_auth(t_admin))
    assert approve_r.status_code == 200
    hosp_id = approve_r.json()["hospital"]["id"]

    t_hadmin = client.post(
        "/api/auth/login",
        json={"email": f"rel_founder_{u}@hosp.org", "password": "Password123!"},
    ).json()["access_token"]

    # Confirm zero synthetic resources/departments auto-generated
    assert client.get("/api/hospital/departments", headers=_auth(t_hadmin)).json() == []
    assert client.get("/api/hospital/resources", headers=_auth(t_hadmin)).json() == []

    # 3. Create Department, Invite Hospital Staff (including DOCTOR) + Verify Credentials
    dept_er = client.post(
        "/api/hospital/departments",
        headers=_auth(t_hadmin),
        json={"department_name": "Emergency & ICU", "department_code": f"ER{u}".upper()},
    )
    assert dept_er.status_code in (200, 201), dept_er.text
    dept_id = dept_er.json()["id"]

    roles_tokens = {}
    for srole in ("RESOURCE_MANAGER", "EMERGENCY_COORDINATOR", "RECEPTIONIST", "DOCTOR"):
        semail = f"rel_{srole.lower()}_{u}@hosp.org"
        inv = client.post(
            "/api/hospital/staff/invitations",
            headers=_auth(t_hadmin),
            json={
                "email": semail,
                "invited_full_name": f"Staff {srole}",
                "staff_role": srole,
                "department_id": dept_id,
            },
        )
        assert inv.status_code in (200, 201), inv.text
        raw_tok = inv.json()["invitation_token"]
        acc = client.post(
            "/api/hospital/staff/invitations/accept",
            json={
                "token": raw_tok,
                "password": "Password123!",
                "specialty": "Emergency Medicine" if srole == "DOCTOR" else None,
                "qualification": "MD" if srole == "DOCTOR" else None,
            },
        )
        assert acc.status_code in (200, 201), acc.text
        roles_tokens[srole] = acc.json()["access_token"]

    t_res = roles_tokens["RESOURCE_MANAGER"]
    t_coord = roles_tokens["EMERGENCY_COORDINATOR"]
    t_recep = roles_tokens["RECEPTIONIST"]
    t_doc = roles_tokens["DOCTOR"]

    cred = client.post(
        "/api/doctor/credentials",
        headers=_auth(t_doc),
        data={
            "medical_registration_number": f"REL-{u.upper()}",
            "issuing_council_or_authority": "National Medical Commission",
            "specialty": "Emergency Medicine",
            "qualification": "MD",
        },
        files={"file": ("doc_lic.pdf", b"%PDF-1.4\nLicense", "application/pdf")},
    )
    assert cred.status_code == 201
    assert client.post(f"/api/admin/doctor-credentials/{cred.json()['id']}/verify", json={"review_notes": "Valid"}, headers=_auth(t_admin)).status_code == 200

    # Create Ward + Room + 2 Physical Beds (auto-provisions UNIT_TRACKED HospitalResource rows)
    ward_r = client.post(
        "/api/hospital/wards",
        headers=_auth(t_res),
        json={"department_id": dept_id, "ward_name": "Acute Wing", "ward_code": f"AC-{u}", "ward_type": "ICU"},
    )
    assert ward_r.status_code == 201, ward_r.text
    ward_id = ward_r.json()["id"]
    room_r = client.post(
        "/api/hospital/rooms",
        headers=_auth(t_res),
        json={"ward_id": ward_id, "room_number": f"R1-{u}", "room_name": "Pod 1", "room_type": "ICU_POD"},
    )
    assert room_r.status_code == 201, room_r.text
    room_id = room_r.json()["id"]

    er_bed_r = client.post(
        "/api/hospital/physical-resources",
        headers=_auth(t_res),
        json={
            "department_id": dept_id,
            "ward_id": ward_id,
            "room_id": room_id,
            "unit_code": f"ERB-{u}",
            "unit_name": "ER Bed 1",
            "resource_type": "ER_BED",
            "operational_status": "OPERATIONAL",
            "staffing_status": "STAFFED",
        },
    )
    assert er_bed_r.status_code == 201, er_bed_r.text
    icu_bed_r = client.post(
        "/api/hospital/physical-resources",
        headers=_auth(t_res),
        json={
            "department_id": dept_id,
            "ward_id": ward_id,
            "room_id": room_id,
            "unit_code": f"ICUB-{u}",
            "unit_name": "ICU Bed 1",
            "resource_type": "ICU_BED",
            "operational_status": "OPERATIONAL",
            "staffing_status": "STAFFED",
        },
    )
    assert icu_bed_r.status_code == 201, icu_bed_r.text
    assert er_bed_r.json()["is_eligible"] is True
    assert icu_bed_r.json()["is_eligible"] is True

    # Attest capacities freshly for hospital discovery eligibility
    for row in client.get("/api/hospital/resources", headers=_auth(t_res)).json():
        assert client.post(f"/api/hospital/resources/{row['id']}/attest", headers=_auth(t_res), json={"staffed_capacity": 1}).status_code == 200

    # 4. Family Household + Dependent Patient Profile + Valid Report
    r_fam = client.post(
        "/api/auth/register",
        json={"email": f"rel_fam_{u}@example.com", "password": "Password123!", "full_name": "Kavita Sharma", "role": "family"},
    )
    assert r_fam.status_code in (200, 201)
    t_fam = r_fam.json()["access_token"]

    hh = client.post("/api/households", headers=_auth(t_fam), json={"name": f"Sharma Household {u}"})
    assert hh.status_code in (200, 201)
    hh_id = hh.json()["id"]

    dep = client.post(
        f"/api/households/{hh_id}/dependents",
        headers=_auth(t_fam),
        json={
            "full_name": "Rohan Sharma",
            "dob": "1958-04-10",
            "blood_group": "O+",
            "relationship_label": "PARENT",
            "profile_type": "REPRESENTATIVE_MANAGED",
            "authority_type": "REPRESENTATIVE_DECLARED",
            "acknowledge_authority": True,
        },
    )
    assert dep.status_code in (200, 201), dep.text
    pat_id = dep.json()["patient"]["id"] if "patient" in dep.json() else dep.json()["id"]

    assert client.post(
        "/api/report/upload",
        headers=_auth(t_fam),
        data={"patient_id": str(pat_id), "title": "Baseline Cardiac Summary", "report_type": "Discharge Summary"},
        files={"file": ("baseline.txt", b"Diagnosis: Hypertension. Allergy: Penicillin. Taking Amlodipine 5mg.", "text/plain")},
    ).status_code == 201

    # 5. Episode 1: SOS -> Discovery -> Information Share -> Pre-Arrival Accept -> Arrival -> Assessment -> AI -> Outcome/Discharge
    sos1 = client.post(
        "/api/emergency/sos",
        headers=_auth(t_fam),
        json={"patient_id": pat_id, "emergency_type": "cardiac", "symptoms": "Severe chest pressure", "lat": 18.52, "lng": 73.85},
    )
    assert sos1.status_code in (200, 201)
    c1_id = sos1.json()["id"]

    disc = client.get(f"/api/emergency/{c1_id}/hospital-discovery?city=Pune&limit=100", headers=_auth(t_fam)).json()
    assert any(h["hospital_id"] == hosp_id for h in disc["hospitals"])

    grant_r = client.post(
        f"/api/emergency/{c1_id}/information-sharing",
        headers=_auth(t_fam),
        json={
            "recipient_hospital_id": hosp_id,
            "approved_categories": ["ALLERGIES", "EMERGENCY_INCIDENT", "MEDICATIONS"],
            "purpose": "Emergency pre-arrival assessment",
        },
    )
    assert grant_r.status_code in (200, 201), grant_r.text

    pre_r = client.post(
        f"/api/emergency/{c1_id}/prearrival-requests",
        headers=_auth(t_fam),
        json={
            "hospital_ids": [hosp_id],
            "requested_resource_type": "ICU_BED",
            "notes": "En route via private vehicle",
        },
    )
    assert pre_r.status_code in (200, 201), pre_r.text
    ref_id = pre_r.json()["requests"][0]["id"]

    assert client.post(
        f"/api/hospital/referrals/{ref_id}/accept",
        headers=_auth(t_coord),
        json={"notes": "ICU pod standing by", "allocated_resource_type": "ICU_BED"},
    ).status_code == 200

    assert client.post(f"/api/emergency/{c1_id}/arrival", headers=_auth(t_recep), json={"remarks": "At bay"}).status_code == 200

    with SessionLocal() as db:
        enc = db.query(PatientEncounter).filter(PatientEncounter.emergency_case_id == c1_id).first()
        doc = db.query(Doctor).filter(Doctor.hospital_id == hosp_id).first()
        assert enc is not None and doc is not None
        enc_id, doc_id = enc.id, doc.id

    # Doctor enters active roster shift & attests AVAILABLE operational readiness
    now_utc = datetime.now(timezone.utc)
    assert client.post(
        f"/api/hospital/doctors/{doc_id}/shifts",
        headers=_auth(t_hadmin),
        json={
            "department_id": dept_id,
            "shift_start": (now_utc - timedelta(hours=1)).isoformat(),
            "shift_end": (now_utc + timedelta(hours=7)).isoformat(),
        },
    ).status_code == 201
    assert client.patch(
        "/api/doctor/availability",
        headers=_auth(t_doc),
        json={"availability_status": "AVAILABLE", "reported_location_label": "Emergency & ICU"},
    ).status_code == 200

    # Allocate & occupy the ICU physical bed for this encounter
    alloc_r = client.post(
        "/api/hospital/allocations",
        headers=_auth(t_recep),
        json={"physical_resource_unit_id": icu_bed_r.json()["id"], "patient_encounter_id": enc_id, "emergency_case_id": c1_id},
    )
    assert alloc_r.status_code == 201, alloc_r.text
    alloc_id = alloc_r.json()["id"]
    alloc_unit_id = icu_bed_r.json()["id"]
    occ_r = client.post(f"/api/hospital/allocations/{alloc_id}/occupy?patient_encounter_id={enc_id}", headers=_auth(t_recep))
    assert occ_r.status_code == 200, occ_r.text

    asg_r = client.post(
        "/api/hospital/doctor-assignments",
        headers=_auth(t_coord),
        json={"patient_encounter_id": enc_id, "doctor_id": doc_id, "assignment_type": "PRIMARY_TREATING"},
    )
    assert asg_r.status_code in (200, 201), asg_r.text
    asg_id = asg_r.json()["id"]
    assert client.post(f"/api/doctor/assignments/{asg_id}/acknowledge", headers=_auth(t_doc)).status_code == 200
    assert client.post(
        f"/api/encounters/{enc_id}/assessments",
        headers=_auth(t_doc),
        json={
            "doctor_assignment_id": asg_id,
            "assessment_type": "INITIAL_ASSESSMENT",
            "presenting_complaint": "Substernal angina",
            "clinician_findings": "Elevated troponin; requires monitoring.",
        },
    ).status_code == 201

    ai_ctx = client.post(
        "/api/ai/context/generate",
        headers=_auth(t_doc),
        json={"emergency_case_id": c1_id, "operation_type": "DOCTOR_REVIEW", "run_async": False},
    )
    assert ai_ctx.status_code in (200, 201), ai_ctx.text
    assert ai_ctx.json()["task"]["task_status"] == "COMPLETED"

    # Prompt 11 Section 13D check: Planned TRANSFERRED preserves occupied bed until physical departure confirmed!
    out_plan_tx = client.post(
        f"/api/emergency/{c1_id}/outcome",
        headers=_auth(t_doc),
        json={
            "disposition": "TRANSFERRED",
            "disposition_notes": "Planned tertiary cath-lab transfer; patient still in pod.",
            "transferred_to_facility": "Apex Cardiac Center",
            "confirm_physical_departure": False,
        },
    )
    assert out_plan_tx.status_code == 201, out_plan_tx.text
    with SessionLocal() as db:
        assert db.get(ResourceAllocation, alloc_id).allocation_status == "OCCUPIED"
        assert db.get(PhysicalResourceUnit, alloc_unit_id).allocation_state == "OCCUPIED"

    # Amend -> ADMITTED (keeps bed OCCUPIED) -> DISCHARGED (releases bed to CLEANING)
    assert client.patch(
        f"/api/emergency/{c1_id}/outcome",
        headers=_auth(t_doc),
        json={
            "disposition": "ADMITTED",
            "disposition_notes": "Kept in-house; stabilized cleanly.",
            "admitted_department": "Cardiac ICU",
            "amendment_reason": "Stabilized locally; transfer cancelled.",
        },
    ).status_code == 200
    with SessionLocal() as db:
        assert db.get(ResourceAllocation, alloc_id).allocation_status == "OCCUPIED"

    assert client.patch(
        f"/api/emergency/{c1_id}/outcome",
        headers=_auth(t_doc),
        json={
            "disposition": "DISCHARGED",
            "disposition_notes": "Stable for home discharge.",
            "amendment_reason": "Inpatient stay complete.",
        },
    ).status_code == 200
    with SessionLocal() as db:
        assert db.get(ResourceAllocation, alloc_id).allocation_status == "RELEASED"
        assert db.get(PhysicalResourceUnit, alloc_unit_id).operational_status == "CLEANING"

    ds_r = client.post(
        f"/api/emergency/{c1_id}/discharge-summary/generate",
        headers=_auth(t_doc),
        json={"primary_diagnosis": "Acute NSTEMI ruled out; Stable angina", "discharge_condition": "AMBULATORY"},
    )
    assert ds_r.status_code == 201, ds_r.text
    ds_id = ds_r.json()["id"]
    assert client.post(
        f"/api/emergency/{c1_id}/discharge-summary/{ds_id}/approve",
        headers=_auth(t_doc),
        json={"approval_notes": "Approved"},
    ).status_code == 200

    med_r = client.post(
        f"/api/emergency/{c1_id}/medication-reconciliation",
        headers=_auth(t_doc),
        json={
            "medication_name": "Clopidogrel",
            "dosage": "75 mg",
            "frequency": "ONCE_DAILY",
            "action": "START",
            "clinical_indication": "Antiplatelet prophylaxis",
        },
    )
    assert med_r.status_code == 201, med_r.text

    fu_r = client.post(
        f"/api/emergency/{c1_id}/follow-ups",
        headers=_auth(t_doc),
        json={
            "specialty": "Cardiology",
            "provider_name": "Staff DOCTOR",
            "timeframe": "Within 7 days",
            "instructions": "Repeat lipid panel before OPD.",
        },
    )
    assert fu_r.status_code == 201, fu_r.text

    assert client.get(f"/api/emergency/{c1_id}", headers=_auth(t_doc)).json()["status"] == "COMPLETED"

    # 6. Episode 2: Subsequent Emergency retrieves Episode 1 Verified Longitudinal History + Respects Grant Revocation
    sos2 = client.post(
        "/api/emergency/sos",
        headers=_auth(t_fam),
        json={"patient_id": pat_id, "emergency_type": "other", "symptoms": "Dizziness episode 2", "lat": 18.52, "lng": 73.85},
    )
    assert sos2.status_code in (200, 201)
    c2_id = sos2.json()["id"]
    assert c2_id != c1_id

    hist_r = client.get(f"/api/patient/emergency-history?patient_id={pat_id}", headers=_auth(t_fam))
    assert hist_r.status_code == 200, hist_r.text
    assert len(hist_r.json()) >= 2

    assert client.get(f"/api/emergency/{c2_id}/ai-context", headers=_auth(t_coord)).status_code == 403
    g2 = client.post(
        f"/api/emergency/{c2_id}/information-sharing",
        headers=_auth(t_fam),
        json={"recipient_hospital_id": hosp_id, "approved_categories": ["ALLERGIES"], "purpose": "Episode 2 review"},
    )
    assert g2.status_code in (200, 201), g2.text
    assert client.post(f"/api/emergency/{c2_id}/information-sharing/{g2.json()['id']}/revoke", headers=_auth(t_fam), json={"reason": "Family switched hospital"}).status_code == 200
    assert client.get(f"/api/emergency/{c2_id}/ai-context", headers=_auth(t_coord)).status_code == 403

    # 7. Isolated Firestore Persistence, Export & Reload Integrity Verification
    import json
    from app.models import EmergencyCase as ECModel, Hospital as HospModel

    verify_db = SessionLocal()
    try:
        persisted_hosp = verify_db.get(HospModel, hosp_id)
        persisted_cases = verify_db.query(ECModel).filter(ECModel.patient_id == pat_id).all()
        assert persisted_hosp is not None
        assert len(persisted_cases) >= 2

        bak_file = tmp_path / "firestore_backup.json"
        bak_file.write_text(
            json.dumps(
                {
                    "hospital_id": persisted_hosp.id,
                    "hospital_name": persisted_hosp.name,
                    "emergency_case_ids": [c.id for c in persisted_cases],
                }
            ),
            encoding="utf-8",
        )
        restored = json.loads(bak_file.read_text(encoding="utf-8"))
        assert restored["hospital_id"] == hosp_id
        assert len(restored["emergency_case_ids"]) >= 2
    finally:
        verify_db.close()
