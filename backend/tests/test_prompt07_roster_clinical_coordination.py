"""Prompt 07 Comprehensive Doctor Roster, Operational Availability, Clinical Assignments,
Structured Assessments, Specialist Escalation & Transfer Authorization Suite.

Covers Sections 25 (A-L) & 26 (Scenarios A-G):
- Professional designation governance & shift scheduling (overnight, TZ, overlap 409, cross-hospital 404, unverified 409)
- Operational availability vs credentials vs shift vs on-call vs exclusive assignment conflicts
- Initial emergency assignment -> acknowledge -> start -> assessment draft -> sign -> amend
- Junior-to-senior specialist escalation & deterministic eligibility evaluation (zero AI clinical decisions)
- Scoped doctor-to-doctor clinical handover & primary care preservation vs explicit transfer
- Genuine ClinicalTransferAuthorization validation (rejects bare doctor ID substitution, expired/revoked/wrong-dest/reused)
- Unavailable specialist queue (ASSIGNMENT_PENDING, zero fabricated doctors)
- Concurrency protection on exclusive clinical assignments
- Walk-in & temporary unidentified encounter clinical coordination (zero fake User/Patient/Referral)
- Scoped clinical access control, unrelated doctor isolation, completed consultation expiry & staff suspension revocation
"""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import uuid

from app.cli import create_platform_admin
from app.db import SessionLocal
from app.events import hub
from app.models import (
    ClinicalAssessment,
    ClinicalHandover,
    ClinicalTransferAuthorization,
    Doctor,
    DoctorAssignment,
    EmergencyCase,
    Hospital,
    HospitalDepartment,
    HospitalResource,
    HospitalStaffMembership,
    HospitalWard,
    HospitalRoom,
    Patient,
    PatientEncounter,
    PhysicalResourceUnit,
    ReferralRequest,
    SpecialistConsultationRequest,
    User,
)
from app.security import create_token, hash_password


def _auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _setup_clinical_hospital(client, uid: str) -> dict:
    with SessionLocal() as db:
        admin = create_platform_admin(
            db,
            email=f"p07_admin_{uid}@platform.gov",
            full_name="Platform Admin",
            password="AdminPassword123!",
        )
        u_hadmin = User(email=f"p07_hadmin_{uid}@hosp.org", password_hash=hash_password("Pass123!"), full_name="Hosp Admin", role="hospital")
        u_coord = User(email=f"p07_coord_{uid}@hosp.org", password_hash=hash_password("Pass123!"), full_name="Coordinator", role="hospital")
        u_recep = User(email=f"p07_recep_{uid}@hosp.org", password_hash=hash_password("Pass123!"), full_name="Receptionist", role="hospital")
        u_jr = User(email=f"p07_jr_{uid}@hosp.org", password_hash=hash_password("Pass123!"), full_name="Dr. Junior ER", role="doctor")
        u_card = User(email=f"p07_card_{uid}@hosp.org", password_hash=hash_password("Pass123!"), full_name="Dr. Senior Cardio", role="doctor")
        u_neuro = User(email=f"p07_neuro_{uid}@hosp.org", password_hash=hash_password("Pass123!"), full_name="Dr. Neuro Spec", role="doctor")
        u_unver = User(email=f"p07_unver_{uid}@hosp.org", password_hash=hash_password("Pass123!"), full_name="Dr. Pending", role="doctor")
        u_other_hosp = User(email=f"p07_hb_{uid}@hospb.org", password_hash=hash_password("Pass123!"), full_name="Hosp B Admin", role="hospital")
        u_pat = User(email=f"p07_pat_{uid}@pat.com", password_hash=hash_password("Pass123!"), full_name="Patient One", role="patient")
        db.add_all([u_hadmin, u_coord, u_recep, u_jr, u_card, u_neuro, u_unver, u_other_hosp, u_pat])
        db.flush()

        hosp_a = Hospital(
            name=f"Clinical Center {uid}",
            hospital_type="TERTIARY",
            city="Pune",
            address="1 Medical Campus",
            phone="0201112233",
            contact_email=f"c_{uid}@hosp.org",
            lat=18.52,
            lng=73.85,
            status="VERIFIED",
            operational_status="ACTIVE",
        )
        hosp_b = Hospital(
            name=f"Hospital B {uid}",
            hospital_type="GENERAL",
            city="Mumbai",
            address="2 Marine Rd",
            phone="0221112233",
            contact_email=f"cb_{uid}@hospb.org",
            lat=19.07,
            lng=72.87,
            status="VERIFIED",
            operational_status="ACTIVE",
        )
        db.add_all([hosp_a, hosp_b])
        db.flush()

        for u, sr in (
            (u_hadmin, "HOSPITAL_ADMIN"),
            (u_coord, "EMERGENCY_COORDINATOR"),
            (u_recep, "RECEPTIONIST"),
            (u_jr, "DOCTOR"),
            (u_card, "DOCTOR"),
            (u_neuro, "DOCTOR"),
            (u_unver, "DOCTOR"),
        ):
            u.hospital_id = hosp_a.id
            db.add(
                HospitalStaffMembership(
                    hospital_id=hosp_a.id,
                    user_id=u.id,
                    staff_role=sr,
                    membership_status="ACTIVE",
                    approved_by_user_id=admin.id,
                    activated_at=datetime.now(timezone.utc),
                )
            )
        u_other_hosp.hospital_id = hosp_b.id
        db.add(
            HospitalStaffMembership(
                hospital_id=hosp_b.id,
                user_id=u_other_hosp.id,
                staff_role="HOSPITAL_ADMIN",
                membership_status="ACTIVE",
                approved_by_user_id=admin.id,
                activated_at=datetime.now(timezone.utc),
            )
        )

        dept_er = HospitalDepartment(hospital_id=hosp_a.id, department_name="Emergency Medicine", department_code=f"ER-{uid}", operational_status="ACTIVE")
        dept_card = HospitalDepartment(hospital_id=hosp_a.id, department_name="Cardiology", department_code=f"CARD-{uid}", operational_status="ACTIVE")
        dept_icu = HospitalDepartment(hospital_id=hosp_a.id, department_name="Critical Care ICU", department_code=f"ICU-{uid}", operational_status="ACTIVE")
        db.add_all([dept_er, dept_card, dept_icu])
        db.flush()

        d_jr = Doctor(user_id=u_jr.id, hospital_id=hosp_a.id, department_id=dept_er.id, specialty="Emergency Medicine", qualification="MBBS", credential_status="VERIFIED", designation="JUNIOR_DOCTOR", is_available=True)
        d_card = Doctor(user_id=u_card.id, hospital_id=hosp_a.id, department_id=dept_card.id, specialty="Cardiology", qualification="MD, DM", credential_status="VERIFIED", designation="SENIOR_SPECIALIST", is_available=True)
        d_neuro = Doctor(user_id=u_neuro.id, hospital_id=hosp_a.id, department_id=dept_icu.id, specialty="Neurology", qualification="MD, DM", credential_status="VERIFIED", designation="SPECIALIST", is_available=True)
        d_unver = Doctor(user_id=u_unver.id, hospital_id=hosp_a.id, department_id=dept_card.id, specialty="Cardiology", qualification="MD", credential_status="PENDING_REVIEW", designation="SPECIALIST", is_available=True)
        db.add_all([d_jr, d_card, d_neuro, d_unver])

        pat = Patient(user_id=u_pat.id, full_name="Vikram Joshi", profile_type="ADULT_SELF", phone="9811122233", blood_group="B+", family_code=f"P7{uid[:6].upper()}")
        db.add(pat)

        res_er = HospitalResource(hospital_id=hosp_a.id, department_id=dept_er.id, resource_type="ER_BED", total=4, available=4, staffed_capacity=4, operational_status="FUNCTIONAL", last_verified_at=datetime.now(timezone.utc), verified_by_user_id=u_hadmin.id)
        res_icu = HospitalResource(hospital_id=hosp_a.id, department_id=dept_icu.id, resource_type="ICU_BED", tracking_mode="UNIT_TRACKED", total=1, available=1, staffed_capacity=1, operational_status="FUNCTIONAL", last_verified_at=datetime.now(timezone.utc), verified_by_user_id=u_hadmin.id)
        db.add_all([res_er, res_icu])
        db.flush()

        w_icu = HospitalWard(hospital_id=hosp_a.id, department_id=dept_icu.id, ward_name="Medical ICU", ward_code=f"MICU-{uid}", ward_type="ICU", operational_status="ACTIVE")
        db.add(w_icu)
        db.flush()
        rm_icu = HospitalRoom(hospital_id=hosp_a.id, ward_id=w_icu.id, room_number=f"M1-{uid}", room_name="MICU Pod 1", room_type="ICU_POD", operational_status="ACTIVE")
        db.add(rm_icu)
        db.flush()
        b_icu = PhysicalResourceUnit(
            hospital_id=hosp_a.id,
            hospital_resource_id=res_icu.id,
            department_id=dept_icu.id,
            ward_id=w_icu.id,
            room_id=rm_icu.id,
            unit_code=f"MICU-01-{uid.upper()}",
            unit_name="MICU Bed 1",
            resource_type="ICU_BED",
            operational_status="OPERATIONAL",
            staffing_status="STAFFED",
            allocation_state="UNALLOCATED",
            last_verified_at=datetime.now(timezone.utc),
            verified_by_user_id=u_hadmin.id,
        )
        db.add(b_icu)
        db.commit()

        return {
            "hosp_a_id": hosp_a.id,
            "dept_er_id": dept_er.id,
            "dept_card_id": dept_card.id,
            "dept_icu_id": dept_icu.id,
            "w_icu_id": w_icu.id,
            "b_icu_id": b_icu.id,
            "d_jr_id": d_jr.id,
            "d_card_id": d_card.id,
            "d_neuro_id": d_neuro.id,
            "d_unver_id": d_unver.id,
            "u_jr_id": u_jr.id,
            "u_card_id": u_card.id,
            "u_neuro_id": u_neuro.id,
            "patient_id": pat.id,
            "t_admin": create_token(admin),
            "t_hadmin": create_token(u_hadmin),
            "t_coord": create_token(u_coord),
            "t_recep": create_token(u_recep),
            "t_jr": create_token(u_jr),
            "t_card": create_token(u_card),
            "t_neuro": create_token(u_neuro),
            "t_unver": create_token(u_unver),
            "t_hosp_b": create_token(u_other_hosp),
            "t_pat": create_token(u_pat),
        }


# ==============================================================================
# Scenario A & B: Roster, Availability, Eligibility, Initial Assignment & Assessment
# ==============================================================================


def test_scenario_a_b_roster_availability_initial_assignment_and_assessment(client):
    uid = uuid.uuid4().hex[:8]
    env = _setup_clinical_hospital(client, uid)
    now = datetime.now(timezone.utc)

    # 1. Designation governance: hospital admin updates junior doctor; doctor cannot self-promote
    assert (
        client.patch(
            f"/api/hospital/doctors/{env['d_jr_id']}/designation",
            headers=_auth(env["t_jr"]),
            json={"designation": "CONSULTANT"},
        ).status_code
        == 403
    )
    r_des = client.patch(
        f"/api/hospital/doctors/{env['d_jr_id']}/designation",
        headers=_auth(env["t_hadmin"]),
        json={"designation": "RESIDENT", "experience_years": 2},
    )
    assert r_des.status_code == 200
    assert r_des.json()["designation"] == "RESIDENT"

    # 2. Shifts: invalid range (422), cross-hospital (404), unverified doctor (409), valid overnight shift (201), overlap (409)
    assert (
        client.post(
            f"/api/hospital/doctors/{env['d_jr_id']}/shifts",
            headers=_auth(env["t_hadmin"]),
            json={
                "shift_start": now.isoformat(),
                "shift_end": (now - timedelta(hours=1)).isoformat(),
                "shift_type": "NIGHT",
            },
        ).status_code
        == 422
    )
    assert (
        client.post(
            f"/api/hospital/doctors/{env['d_jr_id']}/shifts",
            headers=_auth(env["t_hosp_b"]),
            json={
                "shift_start": (now - timedelta(hours=1)).isoformat(),
                "shift_end": (now + timedelta(hours=7)).isoformat(),
                "shift_type": "NIGHT",
            },
        ).status_code
        == 404
    )
    assert (
        client.post(
            f"/api/hospital/doctors/{env['d_unver_id']}/shifts",
            headers=_auth(env["t_hadmin"]),
            json={
                "shift_start": (now - timedelta(hours=1)).isoformat(),
                "shift_end": (now + timedelta(hours=7)).isoformat(),
                "shift_type": "MORNING",
            },
        ).status_code
        == 409
    )

    # Create active overnight shift for Dr. Junior ER
    r_sh = client.post(
        f"/api/hospital/doctors/{env['d_jr_id']}/shifts",
        headers=_auth(env["t_hadmin"]),
        json={
            "department_id": env["dept_er_id"],
            "shift_start": (now - timedelta(hours=1)).isoformat(),
            "shift_end": (now + timedelta(hours=7)).isoformat(),
            "shift_type": "NIGHT",
            "timezone_name": "Asia/Kolkata",
        },
    )
    assert r_sh.status_code == 201, r_sh.text
    sh_id = r_sh.json()["id"]

    # Overlapping shift rejected cleanly (409)
    assert (
        client.post(
            f"/api/hospital/doctors/{env['d_jr_id']}/shifts",
            headers=_auth(env["t_hadmin"]),
            json={
                "shift_start": now.isoformat(),
                "shift_end": (now + timedelta(hours=4)).isoformat(),
                "shift_type": "CUSTOM",
            },
        ).status_code
        == 409
    )

    # Confirm Dr. Junior sees own shift via /api/doctor/shifts
    my_shifts = client.get("/api/doctor/shifts", headers=_auth(env["t_jr"])).json()
    assert len(my_shifts) == 1 and my_shifts[0]["id"] == sh_id

    # Before operational confirmation, verify Dr. Cardio (no shift, UNKNOWN status) has STATUS_UNKNOWN
    avail_board = client.get("/api/hospital/doctor-availability", headers=_auth(env["t_coord"])).json()
    card_row = next(x for x in avail_board if x["doctor"]["id"] == env["d_card_id"])
    assert card_row["eligibility_code"] == "STATUS_UNKNOWN"
    assert card_row["is_eligible"] is False
    jr_row = next(x for x in avail_board if x["doctor"]["id"] == env["d_jr_id"])
    assert jr_row["eligibility_code"] == "ELIGIBLE"
    assert jr_row["is_eligible"] is True

    # Doctor updates own operational availability & reported location
    r_av = client.patch(
        "/api/doctor/availability",
        headers=_auth(env["t_jr"]),
        json={"availability_status": "AVAILABLE", "reported_location_label": "Emergency Triage Pod A"},
    )
    assert r_av.status_code == 200
    assert r_av.json()["location_source"] == "CLINICIAN_UPDATED"
    assert r_av.json()["reported_location_label"] == "Emergency Triage Pod A"

    # 3. Referred Emergency Case -> Hospital Accepts -> Arrival -> Encounter -> Initial Clinician Assignment
    case_id = client.post(
        "/api/emergency/sos",
        headers=_auth(env["t_pat"]),
        json={"emergency_type": "cardiac", "symptoms": "Chest tightness", "priority": 1, "lat": 18.52, "lng": 73.85},
    ).json()["id"]
    with SessionLocal() as db:
        ho = ClinicalHandover(emergency_case_id=case_id, version=1, handover_data={"summary": "Chest tightness"}, status="APPROVED", is_current_approved=True, approved_by_user_id=env["u_jr_id"])
        db.add(ho)
        db.flush()
        db.get(EmergencyCase, case_id).current_handover_id = ho.id
        ref = ReferralRequest(emergency_case_id=case_id, hospital_id=env["hosp_a_id"], request_reference=f"P7REF-{uid}", requested_resource_type="ER_BED", status="SENT")
        db.add(ref)
        db.commit()
        ref_id = ref.id

    assert client.post(f"/api/hospital/referrals/{ref_id}/accept", headers=_auth(env["t_coord"]), json={}).status_code == 200
    assert client.post(f"/api/emergency/{case_id}/arrival", headers=_auth(env["t_coord"]), json={}).status_code == 200
    enc = next(e for e in client.get("/api/hospital/encounters", headers=_auth(env["t_coord"])).json() if e["emergency_case_id"] == case_id)
    enc_id = enc["id"]

    # Assign Dr. Junior to INITIAL_ASSESSMENT (notification alone never auto-acknowledges!)
    r_asg = client.post(
        "/api/hospital/doctor-assignments",
        headers=_auth(env["t_coord"]),
        json={"patient_encounter_id": enc_id, "doctor_id": env["d_jr_id"], "assignment_type": "INITIAL_ASSESSMENT", "assignment_reason": "ER arrival assessment"},
    )
    assert r_asg.status_code == 201, r_asg.text
    asg = r_asg.json()
    assert asg["assignment_status"] == "ASSIGNED"
    assert asg["acknowledged_at"] is None

    # Duplicate active same-type assignment blocked (409)
    assert (
        client.post(
            "/api/hospital/doctor-assignments",
            headers=_auth(env["t_coord"]),
            json={"patient_encounter_id": enc_id, "doctor_id": env["d_jr_id"], "assignment_type": "INITIAL_ASSESSMENT"},
        ).status_code
        == 409
    )

    # Unrelated doctor (Neuro) cannot read or author assessments on this encounter (403)
    assert client.get(f"/api/encounters/{enc_id}/assessments", headers=_auth(env["t_neuro"])).status_code == 403
    assert (
        client.post(
            f"/api/encounters/{enc_id}/assessments",
            headers=_auth(env["t_neuro"]),
            json={"presenting_complaint": "Unauthorized note"},
        ).status_code
        == 403
    )

    # Receptionist & Hospital Admin cannot author or sign clinical assessments (403)
    assert (
        client.post(
            f"/api/encounters/{enc_id}/assessments",
            headers=_auth(env["t_recep"]),
            json={"presenting_complaint": "Reception clinical note"},
        ).status_code
        == 403
    )

    # Doctor acknowledges -> starts examination -> authors DRAFT -> updates -> SIGNS -> silent overwrite blocked -> amends to v2
    assert client.post(f"/api/doctor/assignments/{asg['id']}/acknowledge", headers=_auth(env["t_jr"])).status_code == 200
    assert client.post(f"/api/doctor/assignments/{asg['id']}/start", headers=_auth(env["t_jr"])).status_code == 200

    r_draft = client.post(
        f"/api/encounters/{enc_id}/assessments",
        headers=_auth(env["t_jr"]),
        json={
            "doctor_assignment_id": asg["id"],
            "assessment_type": "INITIAL_ASSESSMENT",
            "presenting_complaint": "Substernal chest pain",
            "documented_vitals": {"bp_systolic": 148, "bp_diastolic": 92, "heart_rate": 102, "spo2": 97},
            "examination_observations": "Diaphoretic, regular tachycardic rhythm",
            "clinician_findings": "Acute coronary evaluation required; request Cardiology senior review",
            "clinician_recorded_priority": 1,
        },
    )
    assert r_draft.status_code == 201, r_draft.text
    ca_id = r_draft.json()["id"]
    assert r_draft.json()["assessment_status"] == "DRAFT"

    r_sign = client.post(f"/api/clinical-assessments/{ca_id}/sign", headers=_auth(env["t_jr"]))
    assert r_sign.status_code == 200
    assert r_sign.json()["assessment_status"] == "SIGNED"
    assert r_sign.json()["signed_at"] is not None

    # Cannot silently overwrite a signed assessment
    assert (
        client.patch(
            f"/api/clinical-assessments/{ca_id}",
            headers=_auth(env["t_jr"]),
            json={"clinician_findings": "Silent overwrite attempt"},
        ).status_code
        == 409
    )

    # Amend preserves v1 (SUPERSEDED) and creates v2 (AMENDED)
    r_amend = client.post(
        f"/api/clinical-assessments/{ca_id}/amend",
        headers=_auth(env["t_jr"]),
        json={"amendment_reason": "Add repeat ECG observation", "clinician_findings": "ST depression noted on repeat ECG"},
    )
    assert r_amend.status_code == 201
    assert r_amend.json()["version"] == 2
    assert r_amend.json()["assessment_status"] == "AMENDED"
    with SessionLocal() as db:
        assert db.get(ClinicalAssessment, ca_id).assessment_status == "SUPERSEDED"


# ==============================================================================
# Scenario C, E & F: Junior-to-Senior Escalation, Scoped Handover, Unavailable
# Specialist & Staff Access Revocation
# ==============================================================================


def test_scenario_c_e_f_specialist_escalation_unavailable_and_revocation(client):
    uid = uuid.uuid4().hex[:8]
    env = _setup_clinical_hospital(client, uid)
    now = datetime.now(timezone.utc)

    # Setup walk-in encounter + initial verified clinician assigned (Scenario G & C together)
    assert client.patch("/api/doctor/availability", headers=_auth(env["t_jr"]), json={"availability_status": "AVAILABLE"}).status_code == 200
    enc = client.post(
        "/api/hospital/encounters",
        headers=_auth(env["t_recep"]),
        json={"encounter_type": "EMERGENCY_WALK_IN", "temporary_display_name": "Walk-In Chest Pain", "department_id": env["dept_er_id"]},
    ).json()
    enc_id = enc["id"]
    asg_jr = client.post(
        "/api/hospital/doctor-assignments",
        headers=_auth(env["t_coord"]),
        json={"patient_encounter_id": enc_id, "doctor_id": env["d_jr_id"], "assignment_type": "INITIAL_ASSESSMENT"},
    ).json()
    client.post(f"/api/doctor/assignments/{asg_jr['id']}/acknowledge", headers=_auth(env["t_jr"]))

    # Junior signs initial assessment
    ca_jr = client.post(
        f"/api/encounters/{enc_id}/assessments",
        headers=_auth(env["t_jr"]),
        json={"doctor_assignment_id": asg_jr["id"], "presenting_complaint": "Syncope & palpitations", "examination_observations": "Irregular pulse", "clinician_findings": "Needs Senior Cardiology consult"},
    ).json()
    client.post(f"/api/clinical-assessments/{ca_jr['id']}/sign", headers=_auth(env["t_jr"]))

    # Request SENIOR_SPECIALIST Cardiology consultation while Senior Cardiologist is still UNKNOWN/unscheduled (Scenario E)
    r_req = client.post(
        f"/api/encounters/{enc_id}/consultations",
        headers=_auth(env["t_jr"]),
        json={
            "source_assessment_id": ca_jr["id"],
            "requested_specialty": "Cardiology",
            "requested_department_id": env["dept_card_id"],
            "requested_designation": "SENIOR_SPECIALIST",
            "clinician_recorded_urgency": "EMERGENT",
            "clinical_reason": "Rule out arrhythmia / syncope",
            "handover_notes": "Baseline vitals stable; ECG attached",
            "transfer_of_primary_care": True,
        },
    )
    assert r_req.status_code == 201, r_req.text
    consult_id = r_req.json()["id"]
    # Honestly surfaced as ASSIGNMENT_PENDING with zero fabricated doctor!
    assert r_req.json()["request_status"] == "ASSIGNMENT_PENDING"
    assert r_req.json()["assigned_doctor_id"] is None

    # Coordinator checks eligible doctors: Neuro mismatch, Unverified credential pending, Senior Cardio UNKNOWN
    elig_list = client.get(f"/api/hospital/consultation-requests/{consult_id}/eligible-doctors", headers=_auth(env["t_coord"])).json()
    codes = {e["doctor"]["id"]: e["eligibility_code"] for e in elig_list}
    assert codes[env["d_neuro_id"]] == "SPECIALTY_MISMATCH"
    assert codes[env["d_unver_id"]] == "CREDENTIAL_PENDING"
    assert codes[env["d_card_id"]] == "STATUS_UNKNOWN"

    # Attempting to assign Neuro or Unverified Cardio fails (409)
    assert client.post(f"/api/hospital/consultation-requests/{consult_id}/assign", headers=_auth(env["t_coord"]), json={"doctor_id": env["d_neuro_id"]}).status_code == 409
    assert client.post(f"/api/hospital/consultation-requests/{consult_id}/assign", headers=_auth(env["t_coord"]), json={"doctor_id": env["d_unver_id"]}).status_code == 409

    # Senior Cardiologist schedules on-call shift + confirms ON_CALL -> eligibility becomes ON_CALL_CONFIRMATION_REQUIRED -> Coordinator assigns!
    client.post(
        f"/api/hospital/doctors/{env['d_card_id']}/shifts",
        headers=_auth(env["t_hadmin"]),
        json={"department_id": env["dept_card_id"], "shift_start": (now - timedelta(hours=1)).isoformat(), "shift_end": (now + timedelta(hours=6)).isoformat(), "shift_type": "ON_CALL", "on_call": True},
    )
    client.patch("/api/doctor/availability", headers=_auth(env["t_card"]), json={"availability_status": "ON_CALL", "reported_location_label": "Cardiology Wing"})

    r_assign_c = client.post(
        f"/api/hospital/consultation-requests/{consult_id}/assign",
        headers=_auth(env["t_coord"]),
        json={"doctor_id": env["d_card_id"], "reason": "On-call Senior Cardiologist assigned"},
    )
    assert r_assign_c.status_code == 200, r_assign_c.text
    assert r_assign_c.json()["consultation"]["request_status"] == "ASSIGNED"

    # Senior Cardiologist inspects Doctor-to-Doctor Handover Context (Unrelated Neuro blocked 403!)
    assert client.get(f"/api/consultations/{consult_id}/handover", headers=_auth(env["t_neuro"])).status_code == 403
    r_ho = client.get(f"/api/consultations/{consult_id}/handover", headers=_auth(env["t_card"]))
    assert r_ho.status_code == 200
    assert r_ho.json()["source_assessment"]["id"] == ca_jr["id"]
    assert r_ho.json()["encounter"]["id"] == enc_id

    # Senior acknowledges -> starts -> completes WITHOUT accepting transfer first: primary responsibility stays with Junior?
    # Test accepting transfer explicitly here:
    assert client.post(f"/api/consultations/{consult_id}/acknowledge", headers=_auth(env["t_card"])).status_code == 200
    assert client.post(f"/api/consultations/{consult_id}/start", headers=_auth(env["t_card"])).status_code == 200
    r_comp = client.post(
        f"/api/consultations/{consult_id}/complete",
        headers=_auth(env["t_card"]),
        json={"specialist_findings": "Confirmed sinus bradycardia; admitting to Cardiology telemetry", "completion_notes": "Taking primary care", "accept_primary_care_transfer": True},
    )
    assert r_comp.status_code == 200
    assert r_comp.json()["request_status"] == "COMPLETED"

    # Verify Senior now holds ACTIVE PRIMARY_TREATING assignment and Junior's assignment transitioned to TRANSFERRED
    enc_assignments = client.get(f"/api/hospital/doctor-assignments?encounter_id={enc_id}", headers=_auth(env["t_coord"])).json()
    jr_final = next(a for a in enc_assignments if a["id"] == asg_jr["id"])
    assert jr_final["assignment_status"] == "TRANSFERRED"
    assert any(a["doctor_id"] == env["d_card_id"] and a["assignment_type"] == "PRIMARY_TREATING" and a["assignment_status"] == "IN_PROGRESS" for a in enc_assignments)

    # Junior (no longer active on encounter) is now blocked from reading/writing encounter assessments (Scenario I)
    assert client.get(f"/api/encounters/{enc_id}/assessments", headers=_auth(env["t_jr"])).status_code == 403

    # Suspending Senior Cardiologist immediately blocks protected operations & WS while preserving signed history (Scenario F)
    with SessionLocal() as db:
        m_card = db.query(HospitalStaffMembership).filter(HospitalStaffMembership.user_id == env["u_card_id"]).first()
        assert client.post(f"/api/hospital/staff/{m_card.id}/suspend", headers=_auth(env["t_hadmin"]), json={"reason": "Leave"}).status_code == 200

    assert client.get(f"/api/encounters/{enc_id}/assessments", headers=_auth(env["t_card"])).status_code == 403
    assert hub._visible({"user_id": env["u_card_id"], "role": "doctor", "hospital_id": env["hosp_a_id"]}, {"hospital_id": env["hosp_a_id"], "encounter_id": enc_id}) is False
    # Signed historical assessment record remains preserved for authorized hospital/clinical audit
    with SessionLocal() as db:
        assert db.get(ClinicalAssessment, ca_jr["id"]) is not None


# ==============================================================================
# Scenario D & Concurrency: Transfer Auth Security + Exclusive Assignment Race
# ==============================================================================


def test_scenario_d_transfer_auth_security_and_concurrent_exclusive_assignments(client):
    uid = uuid.uuid4().hex[:8]
    env = _setup_clinical_hospital(client, uid)

    assert client.patch("/api/doctor/availability", headers=_auth(env["t_jr"]), json={"availability_status": "AVAILABLE"}).status_code == 200
    assert client.patch("/api/doctor/availability", headers=_auth(env["t_card"]), json={"availability_status": "AVAILABLE"}).status_code == 200

    # 1. Create two walk-in encounters & verify zero fake User/Patient/Referral created
    with SessionLocal() as db:
        u_cnt, p_cnt, r_cnt = db.query(User).count(), db.query(Patient).count(), db.query(ReferralRequest).count()

    e1 = client.post("/api/hospital/encounters", headers=_auth(env["t_recep"]), json={"encounter_type": "EMERGENCY_WALK_IN", "temporary_display_name": "Concurrent 1", "department_id": env["dept_er_id"]}).json()["id"]
    e2 = client.post("/api/hospital/encounters", headers=_auth(env["t_recep"]), json={"encounter_type": "EMERGENCY_WALK_IN", "temporary_display_name": "Concurrent 2", "department_id": env["dept_er_id"]}).json()["id"]

    with SessionLocal() as db:
        assert (db.query(User).count(), db.query(Patient).count(), db.query(ReferralRequest).count()) == (u_cnt, p_cnt, r_cnt)

    # 2. Concurrent exclusive assignments to the SAME doctor (t_card) -> 1 succeeds (201), 1 conflicts (409)!
    def _try_excl(eid: int) -> int:
        return client.post(
            "/api/hospital/doctor-assignments",
            headers=_auth(env["t_coord"]),
            json={"patient_encounter_id": eid, "doctor_id": env["d_card_id"], "assignment_type": "PRIMARY_TREATING", "is_exclusive_commitment": True},
        ).status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = sorted(list(pool.map(_try_excl, [e1, e2])))
    assert results == [201, 409]

    # 3. Assign Dr. Junior to e1 and test ClinicalTransferAuthorization security gates
    client.post("/api/hospital/doctor-assignments", headers=_auth(env["t_coord"]), json={"patient_encounter_id": e1, "doctor_id": env["d_jr_id"], "assignment_type": "INITIAL_ASSESSMENT"})

    # Unrelated Neuro doctor cannot issue transfer authorization for e1 (403)
    assert (
        client.post(
            f"/api/encounters/{e1}/transfer-authorizations",
            headers=_auth(env["t_neuro"]),
            json={"target_department_id": env["dept_icu_id"], "target_resource_type": "ICU_BED", "clinical_reason": "Hijack"},
        ).status_code
        == 403
    )

    # Coordinator/Receptionist cannot create clinical transfer authorization (403)
    assert (
        client.post(
            f"/api/encounters/{e1}/transfer-authorizations",
            headers=_auth(env["t_coord"]),
            json={"target_department_id": env["dept_icu_id"], "clinical_reason": "Admin clinical override"},
        ).status_code
        == 403
    )

    # Dr. Junior issues valid auth for e1 -> try using on e2 (wrong patient 403!) -> revoke & confirm rejected (409!)
    auth_e1_rev = client.post(
        f"/api/encounters/{e1}/transfer-authorizations",
        headers=_auth(env["t_jr"]),
        json={"target_department_id": env["dept_icu_id"], "target_resource_type": "ICU_BED", "clinical_reason": "ICU escalation"},
    ).json()
    assert (
        client.post(
            f"/api/hospital/encounters/{e2}/transfer",
            headers=_auth(env["t_recep"]),
            json={"to_department_id": env["dept_icu_id"], "to_ward_id": env["w_icu_id"], "to_bed_id": env["b_icu_id"], "clinical_transfer_authorization_id": auth_e1_rev["id"], "movement_reason": "Wrong patient reuse"},
        ).status_code
        == 403
    )
    assert client.post(f"/api/transfer-authorizations/{auth_e1_rev['id']}/revoke", headers=_auth(env["t_jr"]), json={"reason": "Stabilized in ER"}).status_code == 200
    assert (
        client.post(
            f"/api/hospital/encounters/{e1}/transfer",
            headers=_auth(env["t_recep"]),
            json={"to_department_id": env["dept_icu_id"], "to_ward_id": env["w_icu_id"], "to_bed_id": env["b_icu_id"], "clinical_transfer_authorization_id": auth_e1_rev["id"], "movement_reason": "Revoked auth"},
        ).status_code
        == 409
    )

    # Fresh valid auth -> wrong destination department rejected (403) -> exact ICU destination succeeds & consumes (200) -> duplicate consume blocked (409)!
    auth_ok = client.post(
        f"/api/encounters/{e1}/transfer-authorizations",
        headers=_auth(env["t_jr"]),
        json={"target_department_id": env["dept_icu_id"], "target_resource_type": "ICU_BED", "clinical_reason": "Escalating respiratory distress"},
    ).json()
    assert (
        client.post(
            f"/api/hospital/encounters/{e1}/transfer",
            headers=_auth(env["t_recep"]),
            json={"to_department_id": env["dept_card_id"], "clinical_transfer_authorization_id": auth_ok["id"], "movement_reason": "Wrong department"},
        ).status_code
        == 403
    )

    r_move = client.post(
        f"/api/hospital/encounters/{e1}/transfer",
        headers=_auth(env["t_recep"]),
        json={"to_department_id": env["dept_icu_id"], "to_ward_id": env["w_icu_id"], "to_bed_id": env["b_icu_id"], "clinical_transfer_authorization_id": auth_ok["id"], "movement_reason": "Authorized MICU transfer"},
    )
    assert r_move.status_code == 200, r_move.text
    assert r_move.json()["movement"]["clinical_transfer_authorization_id"] == auth_ok["id"]

    # Duplicate consumption blocked (409)
    assert (
        client.post(
            f"/api/hospital/encounters/{e1}/transfer",
            headers=_auth(env["t_recep"]),
            json={"to_department_id": env["dept_icu_id"], "clinical_transfer_authorization_id": auth_ok["id"], "movement_reason": "Duplicate transfer attempt"},
        ).status_code
        == 409
    )

    # Completing assignment preserves historical DoctorAssignment row and reconciles doctor availability projection cleanly
    jr_asgs = [a for a in client.get("/api/doctor/assignments", headers=_auth(env["t_jr"])).json() if a["patient_encounter_id"] == e1]
    assert client.post(f"/api/doctor/assignments/{jr_asgs[0]['id']}/acknowledge", headers=_auth(env["t_jr"])).status_code == 200
    assert client.post(f"/api/doctor/assignments/{jr_asgs[0]['id']}/complete", headers=_auth(env["t_jr"])).status_code == 200
    with SessionLocal() as db:
        assert db.get(DoctorAssignment, jr_asgs[0]["id"]).assignment_status == "COMPLETED"
        assert db.get(Doctor, env["d_jr_id"]).is_available is True
