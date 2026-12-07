"""Prompt 06 Comprehensive Physical Hospital Resources, Bed Allocation & Encounter Registry Tests.

Covers Sections 21 (A-J) & 22 (Scenarios A-H):
- Physical hierarchy (Hospital -> Department -> Ward -> Room -> PhysicalResourceUnit) & cross-hospital checks
- Unit readiness semantics (operational_status, staffing_status, freshness_status, parent ward/room closed guard)
- Dual tracking mode (AGGREGATE_ONLY preserved, UNIT_TRACKED reconciliation, safe switching guard)
- Zero double-counting lifecycle: referral hold -> physical bed binding -> arrival consume -> occupancy -> release -> CLEANING -> re-attest
- Concurrency protection: simultaneous allocation requests on one physical bed (1 succeeds, 1 -> 409)
- Reception Patient Encounter Registry (pre-arrival referral, walk-in linked, temporary unidentified -> reconciliation)
- Internal movement & ICU escalation doctor authorization + rollback safety + movement history
- Emergency case completion does NOT auto-release active inpatient bed occupancy
- Sub-role RBAC enforcement (RESOURCE_MANAGER, RECEPTIONIST, DOCTOR, HOSPITAL_ADMIN), cross-hospital isolation, suspension
"""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import uuid

from app.cli import create_platform_admin
from app.db import SessionLocal
from app.events import hub
from app.models import (
    ClinicalHandover,
    Doctor,
    EmergencyCase,
    Hospital,
    HospitalCapability,
    HospitalDepartment,
    HospitalOnboardingApplication,
    HospitalResource,
    HospitalStaffMembership,
    HospitalWard,
    Patient,
    PatientEncounter,
    PhysicalResourceUnit,
    ReferralRequest,
    ResourceAllocation,
    ResourceReservation,
    User,
)
from app.security import create_token, hash_password


def _auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _setup_hospital_environment(client, uid: str) -> dict:
    """Create a verified hospital via Prompt 05 workflow + staff accounts + department + resource."""
    with SessionLocal() as db:
        admin = create_platform_admin(
            db,
            email=f"p06_admin_{uid}@platform.gov",
            full_name="Platform Admin",
            password="AdminPassword123!",
        )
        t_admin = create_token(admin)

        # Hospital A users
        u_hosp_admin = User(
            email=f"p06_hadmin_{uid}@hosp.org",
            password_hash=hash_password("Password123!"),
            full_name="Hosp A Admin",
            role="hospital",
        )
        u_res_mgr = User(
            email=f"p06_resmgr_{uid}@hosp.org",
            password_hash=hash_password("Password123!"),
            full_name="Resource Manager",
            role="hospital",
        )
        u_recep = User(
            email=f"p06_recep_{uid}@hosp.org",
            password_hash=hash_password("Password123!"),
            full_name="Front Desk Receptionist",
            role="hospital",
        )
        u_coord = User(
            email=f"p06_coord_{uid}@hosp.org",
            password_hash=hash_password("Password123!"),
            full_name="Emergency Coord",
            role="hospital",
        )
        u_doc = User(
            email=f"p06_doc_{uid}@hosp.org",
            password_hash=hash_password("Password123!"),
            full_name="Dr. Verified Physician",
            role="doctor",
        )
        u_doc_unverified = User(
            email=f"p06_doc_unver_{uid}@hosp.org",
            password_hash=hash_password("Password123!"),
            full_name="Dr. Pending Review",
            role="doctor",
        )
        # Hospital B admin (for cross-hospital isolation)
        u_hosp_b = User(
            email=f"p06_hospb_{uid}@hospb.org",
            password_hash=hash_password("Password123!"),
            full_name="Hosp B Admin",
            role="hospital",
        )
        # Family & Patient user
        u_patient = User(
            email=f"p06_pat_{uid}@patient.com",
            password_hash=hash_password("Password123!"),
            full_name="Emergency Patient",
            role="patient",
        )
        db.add_all([u_hosp_admin, u_res_mgr, u_recep, u_coord, u_doc, u_doc_unverified, u_hosp_b, u_patient])
        db.flush()

        hosp_a = Hospital(
            name=f"Metro General {uid}",
            hospital_type="TERTIARY",
            city="Pune",
            address="100 Health Way",
            phone="0201112222",
            contact_email=f"contact_{uid}@hosp.org",
            lat=18.5204,
            lng=73.8567,
            status="VERIFIED",
            operational_status="ACTIVE",
        )
        hosp_b = Hospital(
            name=f"External Hospital {uid}",
            hospital_type="GENERAL",
            city="Mumbai",
            address="200 Marine Dr",
            phone="0223334444",
            contact_email=f"contact_{uid}@hospb.org",
            lat=19.0760,
            lng=72.8777,
            status="VERIFIED",
            operational_status="ACTIVE",
        )
        db.add_all([hosp_a, hosp_b])
        db.flush()

        for u, srole in (
            (u_hosp_admin, "HOSPITAL_ADMIN"),
            (u_res_mgr, "RESOURCE_MANAGER"),
            (u_recep, "RECEPTIONIST"),
            (u_coord, "EMERGENCY_COORDINATOR"),
            (u_doc, "DOCTOR"),
            (u_doc_unverified, "DOCTOR"),
        ):
            u.hospital_id = hosp_a.id
            db.add(
                HospitalStaffMembership(
                    hospital_id=hosp_a.id,
                    user_id=u.id,
                    staff_role=srole,
                    membership_status="ACTIVE",
                    approved_by_user_id=admin.id,
                    activated_at=datetime.now(timezone.utc),
                )
            )
        u_hosp_b.hospital_id = hosp_b.id
        db.add(
            HospitalStaffMembership(
                hospital_id=hosp_b.id,
                user_id=u_hosp_b.id,
                staff_role="HOSPITAL_ADMIN",
                membership_status="ACTIVE",
                approved_by_user_id=admin.id,
                activated_at=datetime.now(timezone.utc),
            )
        )

        dept_er = HospitalDepartment(
            hospital_id=hosp_a.id,
            department_name="Emergency & Trauma",
            department_code=f"ER-{uid}",
            operational_status="ACTIVE",
        )
        dept_icu = HospitalDepartment(
            hospital_id=hosp_a.id,
            department_name="Intensive Care",
            department_code=f"ICU-{uid}",
            operational_status="ACTIVE",
        )
        dept_b = HospitalDepartment(
            hospital_id=hosp_b.id,
            department_name="Hosp B Ward",
            department_code=f"HB-{uid}",
            operational_status="ACTIVE",
        )
        db.add_all([dept_er, dept_icu, dept_b])
        db.flush()

        doc_ver = Doctor(
            user_id=u_doc.id,
            hospital_id=hosp_a.id,
            department_id=dept_icu.id,
            specialty="Critical Care",
            qualification="MD, FNB",
            registration_reference=f"REG-{uid}",
            registration_authority="NMC",
            credential_status="VERIFIED",
            is_available=True,
        )
        doc_unver = Doctor(
            user_id=u_doc_unverified.id,
            hospital_id=hosp_a.id,
            department_id=dept_er.id,
            specialty="Emergency Med",
            credential_status="PENDING_REVIEW",
            is_available=True,
        )
        db.add_all([doc_ver, doc_unver])

        pat = Patient(
            user_id=u_patient.id,
            full_name="Asha Kulkarni",
            profile_type="ADULT_SELF",
            phone="9820011223",
            blood_group="O+",
            family_code=f"FAM{uid.upper()}",
        )
        db.add(pat)
        db.flush()

        # Aggregate resource on Hospital A for ER_BED & ICU_BED
        res_er = HospitalResource(
            hospital_id=hosp_a.id,
            department_id=dept_er.id,
            resource_type="ER_BED",
            total=5,
            available=5,
            staffed_capacity=5,
            occupied_count=0,
            maintenance_count=0,
            operational_status="FUNCTIONAL",
            status_source="STAFF_ATTESTED",
            freshness_window_minutes=240,
            last_verified_at=datetime.now(timezone.utc),
            verified_by_user_id=u_hosp_admin.id,
        )
        res_icu = HospitalResource(
            hospital_id=hosp_a.id,
            department_id=dept_icu.id,
            resource_type="ICU_BED",
            total=0,
            available=0,
            staffed_capacity=0,
            occupied_count=0,
            maintenance_count=0,
            operational_status="FUNCTIONAL",
            status_source="STAFF_ATTESTED",
            freshness_window_minutes=240,
            last_verified_at=datetime.now(timezone.utc),
            verified_by_user_id=u_hosp_admin.id,
        )
        cap_er = HospitalCapability(
            hospital_id=hosp_a.id,
            department_id=dept_er.id,
            capability_code=f"CAP-ER-{uid}",
            capability_name="24/7 Trauma Care",
            capability_category="CLINICAL_SERVICE",
            availability_mode="24_7",
            verification_status="VERIFIED",
        )
        db.add_all([res_er, res_icu, cap_er])
        db.commit()

        return {
            "hosp_a_id": hosp_a.id,
            "hosp_b_id": hosp_b.id,
            "dept_er_id": dept_er.id,
            "dept_icu_id": dept_icu.id,
            "dept_b_id": dept_b.id,
            "res_er_id": res_er.id,
            "res_icu_id": res_icu.id,
            "doc_ver_user_id": u_doc.id,
            "doc_ver_id": doc_ver.id,
            "doc_unver_user_id": u_doc_unverified.id,
            "patient_id": pat.id,
            "t_admin": t_admin,
            "t_hadmin": create_token(u_hosp_admin),
            "t_resmgr": create_token(u_res_mgr),
            "t_recep": create_token(u_recep),
            "t_coord": create_token(u_coord),
            "t_doc": create_token(u_doc),
            "t_doc_unver": create_token(u_doc_unverified),
            "t_hosp_b": create_token(u_hosp_b),
            "t_patient": create_token(u_patient),
            "u_resmgr_id": u_res_mgr.id,
        }


# ==============================================================================
# Scenario A, B & C: Hierarchy, Readiness, Aggregate vs Unit-Tracked Reconciliation
# ==============================================================================


def test_hierarchy_readiness_and_unit_tracked_reconciliation(client):
    uid = uuid.uuid4().hex[:8]
    env = _setup_hospital_environment(client, uid)

    # 1. Cross-hospital department rejected when creating Ward
    r_bad_ward = client.post(
        "/api/hospital/wards",
        headers=_auth(env["t_resmgr"]),
        json={
            "department_id": env["dept_b_id"],
            "ward_name": "Invalid Cross Hospital Ward",
            "ward_code": f"X-{uid}",
            "ward_type": "EMERGENCY",
        },
    )
    assert r_bad_ward.status_code == 400

    # 2. Resource Manager creates Ward + Room inside ER Dept
    r_ward = client.post(
        "/api/hospital/wards",
        headers=_auth(env["t_resmgr"]),
        json={
            "department_id": env["dept_er_id"],
            "ward_name": "Emergency Observation Ward A",
            "ward_code": f"ERW-{uid}",
            "ward_type": "EMERGENCY",
            "floor": "Ground",
        },
    )
    assert r_ward.status_code == 201, r_ward.text
    ward_id = r_ward.json()["id"]

    r_room = client.post(
        "/api/hospital/rooms",
        headers=_auth(env["t_resmgr"]),
        json={
            "ward_id": ward_id,
            "room_number": f"Bay-{uid}",
            "room_name": "Resuscitation Bay 1",
            "room_type": "BAY",
        },
    )
    assert r_room.status_code == 201, r_room.text
    room_id = r_room.json()["id"]

    # Cross-hospital ward rejected on Room creation
    r_cross_room = client.post(
        "/api/hospital/rooms",
        headers=_auth(env["t_hosp_b"]),
        json={"ward_id": ward_id, "room_number": "R99", "room_name": "Hijack", "room_type": "WARD_AREA"},
    )
    assert r_cross_room.status_code == 400

    # 3. Switch ICU_BED resource tracking mode to UNIT_TRACKED cleanly (no holds yet)
    r_mode = client.patch(
        f"/api/hospital/resources/{env['res_icu_id']}/tracking-mode",
        headers=_auth(env["t_resmgr"]),
        json={"tracking_mode": "UNIT_TRACKED"},
    )
    assert r_mode.status_code == 200, r_mode.text
    assert r_mode.json()["tracking_mode"] == "UNIT_TRACKED"

    # Also verify AGGREGATE_ONLY ER_BED works cleanly while ICU_BED is UNIT_TRACKED
    r_icu_ward = client.post(
        "/api/hospital/wards",
        headers=_auth(env["t_resmgr"]),
        json={
            "department_id": env["dept_icu_id"],
            "ward_name": "Cardiac ICU",
            "ward_code": f"CICU-{uid}",
            "ward_type": "ICU",
        },
    )
    assert r_icu_ward.status_code == 201
    icu_ward_id = r_icu_ward.json()["id"]

    r_icu_room = client.post(
        "/api/hospital/rooms",
        headers=_auth(env["t_resmgr"]),
        json={"ward_id": icu_ward_id, "room_number": f"ICU-{uid}", "room_name": "ICU Pod 1", "room_type": "ICU_POD"},
    )
    assert r_icu_room.status_code == 201
    icu_room_id = r_icu_room.json()["id"]

    # Create 3 physical ICU beds:
    # Bed 1: OPERATIONAL + STAFFED (verified now) -> Available
    # Bed 2: OPERATIONAL + UNSTAFFED -> Unstaffed (NOT eligible!)
    # Bed 3: MAINTENANCE + STAFFED -> Maintenance (NOT eligible!)
    b1 = client.post(
        "/api/hospital/physical-resources",
        headers=_auth(env["t_resmgr"]),
        json={
            "department_id": env["dept_icu_id"],
            "ward_id": icu_ward_id,
            "room_id": icu_room_id,
            "unit_code": f"ICU-01-{uid}",
            "unit_name": "Cardiac ICU Bed 1",
            "resource_type": "ICU_BED",
            "operational_status": "OPERATIONAL",
            "staffing_status": "STAFFED",
        },
    )
    assert b1.status_code == 201, b1.text
    u1 = b1.json()
    assert u1["display_status"] == "Available"
    assert u1["is_eligible"] is True

    b2 = client.post(
        "/api/hospital/physical-resources",
        headers=_auth(env["t_resmgr"]),
        json={
            "department_id": env["dept_icu_id"],
            "ward_id": icu_ward_id,
            "room_id": icu_room_id,
            "unit_code": f"ICU-02-{uid}",
            "unit_name": "Cardiac ICU Bed 2",
            "resource_type": "ICU_BED",
            "operational_status": "OPERATIONAL",
            "staffing_status": "UNSTAFFED",
        },
    )
    assert b2.status_code == 201
    assert b2.json()["display_status"] == "Unstaffed"
    assert b2.json()["is_eligible"] is False

    b3 = client.post(
        "/api/hospital/physical-resources",
        headers=_auth(env["t_resmgr"]),
        json={
            "department_id": env["dept_icu_id"],
            "ward_id": icu_ward_id,
            "room_id": icu_room_id,
            "unit_code": f"ICU-03-{uid}",
            "unit_name": "Cardiac ICU Bed 3",
            "resource_type": "ICU_BED",
            "operational_status": "MAINTENANCE",
            "staffing_status": "STAFFED",
        },
    )
    assert b3.status_code == 201
    assert b3.json()["display_status"] == "Maintenance"
    assert b3.json()["is_eligible"] is False

    # Verify reconciled ICU_BED aggregate metrics: total=3, staffed=2 (Bed 1 + Bed 3), maintenance=1, usable_capacity=1!
    r_board = client.get("/api/hospital/physical-resources", headers=_auth(env["t_resmgr"])).json()
    assert r_board["summary"]["total_configured"] == 3
    assert r_board["summary"]["available"] == 1
    assert r_board["summary"]["unstaffed"] == 1
    assert r_board["summary"]["maintenance"] == 1

    res_list = client.get("/api/hospital/resources", headers=_auth(env["t_resmgr"])).json()
    icu_agg = next(x for x in res_list if x["id"] == env["res_icu_id"])
    assert icu_agg["physical_capacity"] == 3
    assert icu_agg["staffed_capacity"] == 2
    assert icu_agg["maintenance_count"] == 1
    assert icu_agg["usable_capacity"] == 1

    # 4. Stale freshness guard & closed parent ward guard
    with SessionLocal() as db:
        unit_db = db.get(PhysicalResourceUnit, u1["id"])
        unit_db.last_verified_at = datetime.now(timezone.utc) - timedelta(hours=10)
        db.commit()

    stale_detail = client.get(f"/api/hospital/physical-resources/{u1['id']}", headers=_auth(env["t_resmgr"])).json()
    assert stale_detail["freshness_status"] == "STALE"
    assert stale_detail["is_eligible"] is False
    assert stale_detail["display_status"] == "Unavailable"

    # Direct allocation attempt on STALE bed must be rejected (409)
    r_stale_alloc = client.post(
        "/api/hospital/allocations",
        headers=_auth(env["t_recep"]),
        json={"physical_resource_unit_id": u1["id"]},
    )
    assert r_stale_alloc.status_code == 409

    # Re-attest Bed 1 -> returns to FRESH & Available
    r_att = client.post(
        f"/api/hospital/physical-resources/{u1['id']}/attest",
        headers=_auth(env["t_resmgr"]),
        json={"operational_status": "OPERATIONAL", "staffing_status": "STAFFED", "reason": "Shift handoff verified"},
    )
    assert r_att.status_code == 200
    assert r_att.json()["display_status"] == "Available"

    # Closing parent ward immediately makes Bed 1 ineligible!
    r_close_ward = client.patch(
        f"/api/hospital/wards/{icu_ward_id}",
        headers=_auth(env["t_resmgr"]),
        json={"operational_status": "CLOSED"},
    )
    assert r_close_ward.status_code == 200
    closed_detail = client.get(f"/api/hospital/physical-resources/{u1['id']}", headers=_auth(env["t_resmgr"])).json()
    assert closed_detail["is_eligible"] is False
    assert "ward" in closed_detail["eligibility_reason"].lower()

    # Re-open ward
    assert (
        client.patch(
            f"/api/hospital/wards/{icu_ward_id}",
            headers=_auth(env["t_resmgr"]),
            json={"operational_status": "ACTIVE"},
        ).status_code
        == 200
    )

    # Also test ER aggregate mode remained intact alongside ER ward/room
    r_er_unit = client.post(
        "/api/hospital/physical-resources",
        headers=_auth(env["t_resmgr"]),
        json={
            "department_id": env["dept_er_id"],
            "ward_id": ward_id,
            "room_id": room_id,
            "unit_code": f"ER-01-{uid}",
            "unit_name": "ER Bay 1",
            "resource_type": "ER_BED",
            "operational_status": "OPERATIONAL",
            "staffing_status": "STAFFED",
        },
    )
    assert r_er_unit.status_code == 201
    # History log recorded on unit
    hist = client.get(f"/api/hospital/physical-resources/{u1['id']}/history", headers=_auth(env["t_resmgr"])).json()
    assert len(hist) >= 2


# ==============================================================================
# Scenario D & F: Zero Double-Counting Referral -> Bed -> Arrival -> Release -> Turnaround
# & Case Completion Invariant
# ==============================================================================


def test_referral_to_bed_zero_double_counting_and_complete_case_invariant(client):
    uid = uuid.uuid4().hex[:8]
    env = _setup_hospital_environment(client, uid)

    # Setup UNIT_TRACKED ICU_BED with 2 FRESH STAFFED beds
    client.patch(
        f"/api/hospital/resources/{env['res_icu_id']}/tracking-mode",
        headers=_auth(env["t_resmgr"]),
        json={"tracking_mode": "UNIT_TRACKED"},
    )
    w_res = client.post(
        "/api/hospital/wards",
        headers=_auth(env["t_resmgr"]),
        json={"department_id": env["dept_icu_id"], "ward_name": "ICU West", "ward_code": f"ICUW-{uid}", "ward_type": "ICU"},
    )
    w_id = w_res.json()["id"]
    rm_id = client.post(
        "/api/hospital/rooms",
        headers=_auth(env["t_resmgr"]),
        json={"ward_id": w_id, "room_number": f"101-{uid}", "room_name": "ICU Room 101", "room_type": "ICU_POD"},
    ).json()["id"]

    u1_id = client.post(
        "/api/hospital/physical-resources",
        headers=_auth(env["t_resmgr"]),
        json={
            "department_id": env["dept_icu_id"],
            "ward_id": w_id,
            "room_id": rm_id,
            "unit_code": f"ICU-A1-{uid}",
            "unit_name": "ICU Bed A1",
            "resource_type": "ICU_BED",
            "operational_status": "OPERATIONAL",
            "staffing_status": "STAFFED",
        },
    ).json()["id"]
    u2_id = client.post(
        "/api/hospital/physical-resources",
        headers=_auth(env["t_resmgr"]),
        json={
            "department_id": env["dept_icu_id"],
            "ward_id": w_id,
            "room_id": rm_id,
            "unit_code": f"ICU-A2-{uid}",
            "unit_name": "ICU Bed A2",
            "resource_type": "ICU_BED",
            "operational_status": "OPERATIONAL",
            "staffing_status": "STAFFED",
        },
    ).json()["id"]

    # Stage 0: Verify usable_capacity = 2
    def _icu_res():
        rows = client.get("/api/hospital/resources", headers=_auth(env["t_resmgr"])).json()
        return next(x for x in rows if x["id"] == env["res_icu_id"])

    assert _icu_res()["usable_capacity"] == 2

    # Create emergency case + approved clinical handover + SENT referral targeting Hospital A ICU_BED
    r_case = client.post(
        "/api/emergency/sos",
        headers=_auth(env["t_patient"]),
        json={"emergency_type": "cardiac", "symptoms": "Acute chest pain", "priority": 1, "lat": 18.52, "lng": 73.85},
    )
    assert r_case.status_code == 201, r_case.text
    case_id = r_case.json()["id"]

    with SessionLocal() as db:
        ho = ClinicalHandover(
            emergency_case_id=case_id,
            version=1,
            handover_data={"summary": "STEMI suspected", "allergies": []},
            status="APPROVED",
            is_current_approved=True,
            approved_by_user_id=env["doc_ver_user_id"],
        )
        db.add(ho)
        db.flush()
        ec = db.get(EmergencyCase, case_id)
        ec.current_handover_id = ho.id
        ref = ReferralRequest(
            emergency_case_id=case_id,
            hospital_id=env["hosp_a_id"],
            request_reference=f"REF-{uid}",
            requested_resource_type="ICU_BED",
            status="SENT",
            requested_by_user_id=env["doc_ver_user_id"],
        )
        db.add(ref)
        db.commit()
        ref_id = ref.id

    # Stage 1: Accept referral -> ResourceReservation(HELD) created -> usable_capacity drops from 2 to 1!
    r_acc = client.post(f"/api/hospital/referrals/{ref_id}/accept", headers=_auth(env["t_coord"]), json={"notes": "ICU ready"})
    assert r_acc.status_code == 200, r_acc.text
    assert _icu_res()["usable_capacity"] == 1
    assert _icu_res()["active_reserved_holds"] == 1

    incoming = client.get("/api/hospital/referrals/incoming", headers=_auth(env["t_coord"])).json()["items"]
    accepted_ref = next(x for x in incoming if x["id"] == ref_id)
    res_id = accepted_ref["active_reservation_id"]
    assert res_id is not None

    # Stage 2: Bind specific physical Bed u1 to that accepted reservation -> ZERO DOUBLE COUNTING (still usable=1, holds=1!)
    r_bind = client.post(
        "/api/hospital/allocations",
        headers=_auth(env["t_recep"]),
        json={"physical_resource_unit_id": u1_id, "resource_reservation_id": res_id, "emergency_case_id": case_id},
    )
    assert r_bind.status_code == 201, r_bind.text
    alloc_id = r_bind.json()["id"]
    assert r_bind.json()["allocation_status"] == "RESERVED"
    assert _icu_res()["usable_capacity"] == 1
    assert _icu_res()["active_reserved_holds"] == 1

    # Mode switching blocked while unresolved reservation / allocation exists (409)
    r_mode_blocked = client.patch(
        f"/api/hospital/resources/{env['res_icu_id']}/tracking-mode",
        headers=_auth(env["t_resmgr"]),
        json={"tracking_mode": "AGGREGATE_ONLY"},
    )
    assert r_mode_blocked.status_code == 409

    # Archive/maintenance on reserved bed blocked while active allocation exists (409)
    r_del_blocked = client.delete(f"/api/hospital/physical-resources/{u1_id}", headers=_auth(env["t_resmgr"]))
    assert r_del_blocked.status_code == 409

    # Stage 3: Confirm patient arrival -> reservation CONSUMED, PatientEncounter created/ARRIVED, usable STILL 1 (ZERO double count!)
    r_arr = client.post(
        f"/api/emergency/{case_id}/arrival",
        headers=_auth(env["t_coord"]),
        json={"notes": "Ambulance arrived at trauma bay"},
    )
    assert r_arr.status_code == 200, r_arr.text
    assert _icu_res()["usable_capacity"] == 1

    # Calling arrival again must NOT create a duplicate PatientEncounter
    r_arr2 = client.post(
        f"/api/emergency/{case_id}/arrival",
        headers=_auth(env["t_coord"]),
        json={"notes": "Duplicate tap"},
    )
    assert r_arr2.status_code == 200
    encs = client.get("/api/hospital/encounters", headers=_auth(env["t_recep"])).json()
    case_encs = [e for e in encs if e["emergency_case_id"] == case_id]
    assert len(case_encs) == 1
    enc_id = case_encs[0]["id"]
    assert case_encs[0]["encounter_status"] == "ARRIVED"

    # Stage 4: Occupy bound physical bed -> allocation becomes OCCUPIED, usable STILL 1, occupied_count=1, active_reserved_holds=0!
    r_occ = client.post(
        f"/api/hospital/allocations/{alloc_id}/occupy?patient_encounter_id={enc_id}",
        headers=_auth(env["t_recep"]),
    )
    assert r_occ.status_code == 200, r_occ.text
    assert r_occ.json()["allocation_status"] == "OCCUPIED"
    icu_now = _icu_res()
    assert icu_now["occupied_count"] == 1
    assert icu_now["active_reserved_holds"] == 0
    assert icu_now["usable_capacity"] == 1

    # Also verify case detail exposes encounter + active allocation to hospital/doctor, NEVER to family!
    c_hosp = client.get(f"/api/emergency/{case_id}", headers=_auth(env["t_coord"])).json()
    assert c_hosp["encounter"]["id"] == enc_id
    assert c_hosp["encounter"]["active_allocation"]["physical_resource_unit_id"] == u1_id
    c_fam = client.get(f"/api/emergency/{case_id}", headers=_auth(env["t_patient"])).json()
    assert "encounter" not in c_fam

    # Stage 5: Completing the emergency case must NOT release active inpatient bed occupancy!
    r_complete = client.post(f"/api/emergency/{case_id}/complete", headers=_auth(env["t_coord"]))
    assert r_complete.status_code == 200, r_complete.text
    u1_after_complete = client.get(f"/api/hospital/physical-resources/{u1_id}", headers=_auth(env["t_resmgr"])).json()
    assert u1_after_complete["allocation_state"] == "OCCUPIED"
    assert _icu_res()["occupied_count"] == 1

    # Stage 6: Release bed -> RECEPTIONIST cannot release turnaround (403); COORDINATOR / RESOURCE_MANAGER releases into CLEANING turnaround -> STILL unavailable (usable_capacity stays 1!) until re-attested!
    assert (
        client.post(
            f"/api/hospital/allocations/{alloc_id}/release",
            headers=_auth(env["t_recep"]),
            json={"release_reason": "DISCHARGED", "mark_cleaning": True, "mark_maintenance": False},
        ).status_code
        == 403
    )
    r_rel = client.post(
        f"/api/hospital/allocations/{alloc_id}/release",
        headers=_auth(env["t_coord"]),
        json={"release_reason": "DISCHARGED", "mark_cleaning": True, "mark_maintenance": False},
    )
    assert r_rel.status_code == 200, r_rel.text
    assert r_rel.json()["allocation_status"] == "RELEASED"

    u1_clean = client.get(f"/api/hospital/physical-resources/{u1_id}", headers=_auth(env["t_resmgr"])).json()
    assert u1_clean["display_status"] == "Cleaning"
    assert u1_clean["is_eligible"] is False
    assert _icu_res()["cleaning_count"] == 1
    assert _icu_res()["usable_capacity"] == 1  # Only u2_id is available!

    # Attempting to assign bed u1 while CLEANING fails (409)
    r_assign_clean = client.post(
        "/api/hospital/allocations",
        headers=_auth(env["t_recep"]),
        json={"physical_resource_unit_id": u1_id, "patient_encounter_id": enc_id},
    )
    assert r_assign_clean.status_code == 409

    # Stage 7: Attest bed u1 back to OPERATIONAL -> capacity becomes 2 again!
    client.post(
        f"/api/hospital/physical-resources/{u1_id}/attest",
        headers=_auth(env["t_resmgr"]),
        json={"operational_status": "OPERATIONAL", "staffing_status": "STAFFED", "reason": "Sanitization completed"},
    )
    assert _icu_res()["usable_capacity"] == 2

    # Verify allocation & encounter reassign to u2 works cleanly when reserved
    r_alloc2 = client.post(
        "/api/hospital/allocations",
        headers=_auth(env["t_recep"]),
        json={"physical_resource_unit_id": u1_id, "patient_encounter_id": enc_id},
    )
    assert r_alloc2.status_code == 201
    r_reass = client.post(
        f"/api/hospital/allocations/{r_alloc2.json()['id']}/reassign",
        headers=_auth(env["t_recep"]),
        json={"new_physical_resource_unit_id": u2_id, "reason": "Closer to nursing desk"},
    )
    assert r_reass.status_code == 200
    assert r_reass.json()["physical_resource_unit_id"] == u2_id


# ==============================================================================
# Scenario E: Concurrent Bed Allocation Race Protection
# ==============================================================================


def test_concurrent_allocation_single_winner_no_double_booking(client):
    uid = uuid.uuid4().hex[:8]
    env = _setup_hospital_environment(client, uid)

    w_id = client.post(
        "/api/hospital/wards",
        headers=_auth(env["t_resmgr"]),
        json={"department_id": env["dept_er_id"], "ward_name": "Concurrency Ward", "ward_code": f"CW-{uid}", "ward_type": "EMERGENCY"},
    ).json()["id"]
    rm_id = client.post(
        "/api/hospital/rooms",
        headers=_auth(env["t_resmgr"]),
        json={"ward_id": w_id, "room_number": f"CR-{uid}", "room_name": "Race Room", "room_type": "BAY"},
    ).json()["id"]
    unit_id = client.post(
        "/api/hospital/physical-resources",
        headers=_auth(env["t_resmgr"]),
        json={
            "department_id": env["dept_er_id"],
            "ward_id": w_id,
            "room_id": rm_id,
            "unit_code": f"ER-RACE-{uid}",
            "unit_name": "Single Target Bed",
            "resource_type": "ER_BED",
            "operational_status": "OPERATIONAL",
            "staffing_status": "STAFFED",
        },
    ).json()["id"]

    # Create two walk-in encounters
    e1 = client.post(
        "/api/hospital/encounters",
        headers=_auth(env["t_recep"]),
        json={"encounter_type": "EMERGENCY_WALK_IN", "temporary_display_name": "Walk-In 1"},
    ).json()["id"]
    e2 = client.post(
        "/api/hospital/encounters",
        headers=_auth(env["t_recep"]),
        json={"encounter_type": "EMERGENCY_WALK_IN", "temporary_display_name": "Walk-In 2"},
    ).json()["id"]

    def _try_alloc(enc_id: int) -> int:
        res = client.post(
            "/api/hospital/allocations",
            headers=_auth(env["t_recep"]),
            json={"physical_resource_unit_id": unit_id, "patient_encounter_id": enc_id, "occupy_immediately": True},
        )
        return res.status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        statuses = sorted(list(pool.map(_try_alloc, [e1, e2])))

    assert statuses == [201, 409]
    with SessionLocal() as db:
        active_cnt = (
            db.query(ResourceAllocation)
            .filter(
                ResourceAllocation.physical_resource_unit_id == unit_id,
                ResourceAllocation.allocation_status.in_(("HELD", "RESERVED", "OCCUPIED")),
            )
            .count()
        )
        assert active_cnt == 1


# ==============================================================================
# Scenario F & G: Walk-In / Unidentified Encounters & Auditable Internal Movement
# ==============================================================================


def test_walkin_unidentified_encounters_and_audited_internal_transfers(client):
    uid = uuid.uuid4().hex[:8]
    env = _setup_hospital_environment(client, uid)

    with SessionLocal() as db:
        users_before = db.query(User).count()
        pats_before = db.query(Patient).count()
        refs_before = db.query(ReferralRequest).count()

    # 1. Switch ICU_BED resource to UNIT_TRACKED & create ER + ICU physical wards/beds
    assert (
        client.patch(
            f"/api/hospital/resources/{env['res_icu_id']}/tracking-mode",
            headers=_auth(env["t_resmgr"]),
            json={"tracking_mode": "UNIT_TRACKED"},
        ).status_code
        == 200
    )
    w_er = client.post(
        "/api/hospital/wards",
        headers=_auth(env["t_resmgr"]),
        json={"department_id": env["dept_er_id"], "ward_name": "ER Triage", "ward_code": f"ERT-{uid}", "ward_type": "EMERGENCY"},
    ).json()["id"]
    r_er = client.post(
        "/api/hospital/rooms",
        headers=_auth(env["t_resmgr"]),
        json={"ward_id": w_er, "room_number": f"T1-{uid}", "room_name": "Triage Room", "room_type": "BAY"},
    ).json()["id"]
    b_er = client.post(
        "/api/hospital/physical-resources",
        headers=_auth(env["t_resmgr"]),
        json={
            "department_id": env["dept_er_id"],
            "ward_id": w_er,
            "room_id": r_er,
            "unit_code": f"TR-01-{uid}",
            "unit_name": "Triage Bay 1",
            "resource_type": "ER_BED",
            "operational_status": "OPERATIONAL",
            "staffing_status": "STAFFED",
        },
    ).json()["id"]

    w_icu = client.post(
        "/api/hospital/wards",
        headers=_auth(env["t_resmgr"]),
        json={"department_id": env["dept_icu_id"], "ward_name": "Neuro ICU", "ward_code": f"NICU-{uid}", "ward_type": "ICU"},
    ).json()["id"]
    r_icu = client.post(
        "/api/hospital/rooms",
        headers=_auth(env["t_resmgr"]),
        json={"ward_id": w_icu, "room_number": f"NI-{uid}", "room_name": "Neuro Pod 1", "room_type": "ICU_POD"},
    ).json()["id"]
    b_icu = client.post(
        "/api/hospital/physical-resources",
        headers=_auth(env["t_resmgr"]),
        json={
            "department_id": env["dept_icu_id"],
            "ward_id": w_icu,
            "room_id": r_icu,
            "unit_code": f"NICU-01-{uid}",
            "unit_name": "Neuro ICU Bed 1",
            "resource_type": "ICU_BED",
            "operational_status": "OPERATIONAL",
            "staffing_status": "STAFFED",
        },
    ).json()["id"]
    b_icu_maint = client.post(
        "/api/hospital/physical-resources",
        headers=_auth(env["t_resmgr"]),
        json={
            "department_id": env["dept_icu_id"],
            "ward_id": w_icu,
            "room_id": r_icu,
            "unit_code": f"NICU-02-{uid}",
            "unit_name": "Neuro ICU Bed 2 (Maint)",
            "resource_type": "ICU_BED",
            "operational_status": "MAINTENANCE",
            "staffing_status": "STAFFED",
        },
    ).json()["id"]

    # 2. Walk-in unidentified emergency encounter (NO fake User, NO fake Patient, NO fake Referral)
    r_temp = client.post(
        "/api/hospital/encounters",
        headers=_auth(env["t_recep"]),
        json={
            "encounter_type": "EMERGENCY_WALK_IN",
            "temporary_display_name": "Unidentified Male ~45y",
            "department_id": env["dept_er_id"],
            "operational_notes": "Brought in by bystanders",
        },
    )
    assert r_temp.status_code == 201, r_temp.text
    enc = r_temp.json()
    assert enc["identity_status"] == "TEMPORARY_UNIDENTIFIED"
    assert enc["patient_id"] is None

    with SessionLocal() as db:
        assert db.query(User).count() == users_before
        assert db.query(Patient).count() == pats_before
        assert db.query(ReferralRequest).count() == refs_before

    # Place temporary patient in ER bed
    client.post(
        "/api/hospital/allocations",
        headers=_auth(env["t_recep"]),
        json={"physical_resource_unit_id": b_er, "patient_encounter_id": enc["id"], "occupy_immediately": True},
    )

    # Later reconcile temporary identity to real Patient record
    r_rec = client.post(
        f"/api/hospital/encounters/{enc['id']}/register",
        headers=_auth(env["t_recep"]),
        json={"patient_id": env["patient_id"], "encounter_status": "ACTIVE"},
    )
    assert r_rec.status_code == 200, r_rec.text
    assert r_rec.json()["patient_id"] == env["patient_id"]
    assert r_rec.json()["identity_status"] == "RECONCILED"

    # 3. High-acuity ICU escalation by RECEPTIONIST without verified doctor auth -> MUST BE BLOCKED (403)!
    r_escalate_blocked = client.post(
        f"/api/hospital/encounters/{enc['id']}/transfer",
        headers=_auth(env["t_recep"]),
        json={
            "to_department_id": env["dept_icu_id"],
            "to_ward_id": w_icu,
            "to_room_id": r_icu,
            "to_bed_id": b_icu,
            "movement_reason": "Attempting unapproved ICU transfer",
        },
    )
    assert r_escalate_blocked.status_code == 403

    # Unverified (PENDING_REVIEW) doctor authorization also blocked (403)!
    r_escalate_unver = client.post(
        f"/api/hospital/encounters/{enc['id']}/transfer",
        headers=_auth(env["t_recep"]),
        json={
            "to_department_id": env["dept_icu_id"],
            "to_ward_id": w_icu,
            "to_room_id": r_icu,
            "to_bed_id": b_icu,
            "authorized_by_doctor_user_id": env["doc_unver_user_id"],
            "movement_reason": "Unverified doctor authorization",
        },
    )
    assert r_escalate_unver.status_code == 403

    # Assign participating verified physician to walk-in encounter first (Prompt 07 scoped access + authentic auth)
    assert (
        client.patch(
            "/api/doctor/availability",
            headers=_auth(env["t_doc"]),
            json={"availability_status": "AVAILABLE", "current_department_id": env["dept_er_id"]},
        ).status_code
        == 200
    )
    assert (
        client.post(
            "/api/hospital/doctor-assignments",
            headers=_auth(env["t_coord"]),
            json={"patient_encounter_id": enc["id"], "doctor_id": env["doc_ver_id"], "assignment_type": "PRIMARY_TREATING"},
        ).status_code
        == 201
    )

    # Bare verified doctor ID substitution by reception without ClinicalTransferAuthorization -> BLOCKED (403)
    r_bare_id = client.post(
        f"/api/hospital/encounters/{enc['id']}/transfer",
        headers=_auth(env["t_recep"]),
        json={
            "to_department_id": env["dept_icu_id"],
            "to_ward_id": w_icu,
            "to_room_id": r_icu,
            "to_bed_id": b_icu,
            "authorized_by_doctor_user_id": env["doc_ver_user_id"],
            "movement_reason": "Attempting bare ID substitution",
        },
    )
    assert r_bare_id.status_code == 403

    # Participating verified physician creates explicit ClinicalTransferAuthorization
    r_auth_xfer = client.post(
        f"/api/encounters/{enc['id']}/transfer-authorizations",
        headers=_auth(env["t_doc"]),
        json={
            "target_department_id": env["dept_icu_id"],
            "target_ward_id": w_icu,
            "target_resource_type": "ICU_BED",
            "clinical_reason": "Critical care stabilization escalation",
        },
    )
    assert r_auth_xfer.status_code == 201, r_auth_xfer.text
    xfer_auth_id = r_auth_xfer.json()["id"]

    # Failed transfer to MAINTENANCE bed leaves original ER bed intact (no partial state!)
    r_fail_maint = client.post(
        f"/api/hospital/encounters/{enc['id']}/transfer",
        headers=_auth(env["t_doc"]),
        json={
            "to_department_id": env["dept_icu_id"],
            "to_ward_id": w_icu,
            "to_room_id": r_icu,
            "to_bed_id": b_icu_maint,
            "movement_reason": "Transfer to maintenance bed should fail",
        },
    )
    assert r_fail_maint.status_code == 409
    enc_unchanged = client.get(f"/api/hospital/encounters/{enc['id']}", headers=_auth(env["t_recep"])).json()
    assert enc_unchanged["current_bed_id"] == b_er

    # Reception executes transfer using authenticated ClinicalTransferAuthorization -> succeeds cleanly!
    r_xfer = client.post(
        f"/api/hospital/encounters/{enc['id']}/transfer",
        headers=_auth(env["t_recep"]),
        json={
            "to_department_id": env["dept_icu_id"],
            "to_ward_id": w_icu,
            "to_room_id": r_icu,
            "to_bed_id": b_icu,
            "clinical_transfer_authorization_id": xfer_auth_id,
            "clinical_authorization_ref": "ORD-ICU-404",
            "movement_reason": "Critical care stabilization escalation",
        },
    )
    assert r_xfer.status_code == 200, r_xfer.text
    enc_after = r_xfer.json()["encounter"]
    assert enc_after["current_department_id"] == env["dept_icu_id"]
    assert enc_after["current_ward_id"] == w_icu
    assert enc_after["current_bed_id"] == b_icu
    assert enc_after["encounter_status"] == "ADMITTED"

    # Old ER bed automatically released into CLEANING turnaround; new ICU bed is OCCUPIED!
    er_bed_after = client.get(f"/api/hospital/physical-resources/{b_er}", headers=_auth(env["t_resmgr"])).json()
    assert er_bed_after["display_status"] == "Cleaning"
    icu_bed_after = client.get(f"/api/hospital/physical-resources/{b_icu}", headers=_auth(env["t_resmgr"])).json()
    assert icu_bed_after["allocation_state"] == "OCCUPIED"

    # Verify chronological movement audit trail
    moves = client.get(f"/api/hospital/encounters/{enc['id']}/movements", headers=_auth(env["t_doc"])).json()
    assert len(moves) >= 1
    assert moves[0]["from_bed_code"] == f"TR-01-{uid.upper()}"
    assert moves[0]["to_bed_code"] == f"NICU-01-{uid.upper()}"
    assert moves[0]["clinical_authorization_ref"] == "ORD-ICU-404"


# ==============================================================================
# Scenario H: Sub-Role RBAC Separation, Cross-Hospital Isolation & Suspension
# ==============================================================================


def test_rbac_subrole_separation_cross_hospital_and_suspension(client):
    uid = uuid.uuid4().hex[:8]
    env = _setup_hospital_environment(client, uid)

    # 1. RESOURCE_MANAGER can access physical-resources & wards, CANNOT access patient encounters (403)
    assert client.get("/api/hospital/physical-resources", headers=_auth(env["t_resmgr"])).status_code == 200
    assert client.get("/api/hospital/encounters", headers=_auth(env["t_resmgr"])).status_code == 403
    assert (
        client.post(
            "/api/hospital/encounters",
            headers=_auth(env["t_resmgr"]),
            json={"encounter_type": "EMERGENCY_WALK_IN", "temporary_display_name": "Forbidden"},
        ).status_code
        == 403
    )

    # 2. RECEPTIONIST can view physical bed board & register encounters, CANNOT attest physical readiness or edit hospital profile (403)
    assert client.get("/api/hospital/physical-resources", headers=_auth(env["t_recep"])).status_code == 200
    assert client.get("/api/hospital/encounters", headers=_auth(env["t_recep"])).status_code == 200
    assert (
        client.patch(
            "/api/hospital/profile",
            headers=_auth(env["t_recep"]),
            json={"name": "Unauthorized Rename"},
        ).status_code
        == 403
    )
    assert client.get("/api/hospital/referrals/incoming", headers=_auth(env["t_recep"])).status_code == 403

    # Create a ward on Hospital A and verify Hospital B cannot see or mutate it
    w_a = client.post(
        "/api/hospital/wards",
        headers=_auth(env["t_resmgr"]),
        json={"department_id": env["dept_er_id"], "ward_name": "Iso Ward", "ward_code": f"ISO-{uid}", "ward_type": "EMERGENCY"},
    ).json()["id"]
    assert (
        client.patch(
            f"/api/hospital/wards/{w_a}",
            headers=_auth(env["t_hosp_b"]),
            json={"operational_status": "CLOSED"},
        ).status_code
        == 404
    )

    # 3. Suspending RESOURCE_MANAGER immediately revokes their Ward/Physical Unit access (403) & closes WS visibility
    assert hub._visible(
        {"user_id": env["u_resmgr_id"], "role": "hospital", "hospital_id": env["hosp_a_id"]},
        {"hospital_id": env["hosp_a_id"]},
    ) is True
    with SessionLocal() as db:
        m = (
            db.query(HospitalStaffMembership)
            .filter(HospitalStaffMembership.user_id == env["u_resmgr_id"])
            .first()
        )
        r_susp = client.post(
            f"/api/hospital/staff/{m.id}/suspend",
            headers=_auth(env["t_hadmin"]),
            json={"reason": "Audit review"},
        )
        assert r_susp.status_code == 200

    assert client.get("/api/hospital/physical-resources", headers=_auth(env["t_resmgr"])).status_code == 403
    assert hub._visible(
        {"user_id": env["u_resmgr_id"], "role": "hospital", "hospital_id": env["hosp_a_id"]},
        {"hospital_id": env["hosp_a_id"]},
    ) is False
