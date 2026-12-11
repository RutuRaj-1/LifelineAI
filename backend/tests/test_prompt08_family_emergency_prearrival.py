"""Prompt 08 Comprehensive Family-First Emergency, Patient Workspace,
Hospital Discovery, Scoped Sharing & Pre-Arrival Coordination Test Suite.

Covers Sections 25 (A-K) & 26:
- Minimal immediate SOS without coordinates or autonomous hospital/doctor assignment
- Dependent vs self-owned emergency initiation + caregiver scope boundaries
- Honest travel estimate (STRAIGHT_LINE_DISTANCE vs ROUTE_DISTANCE vs UNAVAILABLE)
- Audio incident capture & download authorization + honest UNAVAILABLE transcription
- Nearby verified hospital discovery excluding unverified/suspended hospitals
- Explicit EMERGENCY_INFORMATION_SHARE scoping, single-hospital isolation & live revocation
- General-intake PATIENT_PREARRIVAL / CAREGIVER_PREARRIVAL requests, decline, clarification, cancel & single acceptance
- End-to-end 10-step four-dashboard workflow: Family -> SOS -> Discovery/Share -> Hospital Accept/Arrive -> Doctor Assign/Assess
"""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import uuid

from app.cli import create_platform_admin
from app.db import SessionLocal
from app.events import hub
from app.models import (
    Doctor,
    DoctorOperationalStatus,
    EmergencyCase,
    Hospital,
    HospitalCapability,
    HospitalDepartment,
    HospitalResource,
    HospitalRoom,
    HospitalStaffMembership,
    HospitalWard,
    MedicalReport,
    Patient,
    PatientClinicalFact,
    PatientEncounter,
    PhysicalResourceUnit,
    ReferralRequest,
    User,
)
from app.security import create_token, hash_password


def _auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _seed_verified_hospital(
    db,
    *,
    name: str,
    city: str,
    lat: float | None,
    lng: float | None,
    uid: str,
    status: str = "VERIFIED",
    op_status: str = "ACTIVE",
    with_er_bed: bool = True,
    stale_resource: bool = False,
) -> dict:
    u_hosp = User(
        email=f"hosp_{uid}_{uuid.uuid4().hex[:5]}@hosp.org",
        password_hash=hash_password("Pass123!"),
        full_name=f"{name} Reception",
        role="hospital",
    )
    u_doc = User(
        email=f"doc_{uid}_{uuid.uuid4().hex[:5]}@hosp.org",
        password_hash=hash_password("Pass123!"),
        full_name=f"Dr. {name.split()[0]} Emergency",
        role="doctor",
    )
    db.add_all([u_hosp, u_doc])
    db.flush()

    h = Hospital(
        name=name,
        legal_name=f"{name} Trust",
        address=f"100 Health Way, {city}",
        city=city,
        phone="020-5550100",
        emergency_phone="020-5550911",
        lat=lat,
        lng=lng,
        status=status,
        operational_status=op_status,
        hospital_type="TERTIARY",
    )
    db.add(h)
    db.flush()

    dept = HospitalDepartment(
        hospital_id=h.id,
        department_name="Emergency Medicine",
        department_code=f"ER-{h.id}",
        operational_status="ACTIVE",
    )
    db.add(dept)
    db.flush()

    db.add(
        HospitalCapability(
            hospital_id=h.id,
            department_id=dept.id,
            capability_code="STROKE_READY",
            capability_name="Acute Stroke Care",
            capability_category="NEUROLOGY",
            availability_mode="24X7",
            verification_status="VERIFIED",
        )
    )
    db.add(
        HospitalStaffMembership(
            hospital_id=h.id,
            user_id=u_hosp.id,
            staff_role="EMERGENCY_COORDINATOR",
            membership_status="ACTIVE",
        )
    )
    db.add(
        HospitalStaffMembership(
            hospital_id=h.id,
            user_id=u_doc.id,
            department_id=dept.id,
            staff_role="DOCTOR",
            membership_status="ACTIVE",
        )
    )
    doc = Doctor(
        user_id=u_doc.id,
        hospital_id=h.id,
        department_id=dept.id,
        specialty="Emergency Medicine",
        qualification="MD",
        designation="ATTENDING",
        credential_status="VERIFIED",
        is_available=True,
    )
    db.add(doc)
    db.flush()
    db.add(
        DoctorOperationalStatus(
            doctor_id=doc.id,
            hospital_id=h.id,
            availability_status="AVAILABLE",
            location_source="CLINICIAN_SELF_REPORTED",
        )
    )

    if with_er_bed:
        now = datetime.now(timezone.utc)
        last_ver = now - timedelta(hours=4) if stale_resource else now
        res = HospitalResource(
            hospital_id=h.id,
            department_id=dept.id,
            resource_type="ER_BED",
            total=10,
            available=6,
            staffed_capacity=8,
            occupied_count=2,
            operational_status="ACTIVE",
            last_verified_at=last_ver,
            freshness_window_minutes=60,
            tracking_mode="UNIT_TRACKED",
        )
        db.add(res)
        db.flush()

        ward = HospitalWard(
            hospital_id=h.id,
            department_id=dept.id,
            ward_name="Emergency Bay",
            ward_code=f"EW-{h.id}",
            ward_type="ER",
            operational_status="ACTIVE",
        )
        db.add(ward)
        db.flush()
        room = HospitalRoom(
            hospital_id=h.id,
            ward_id=ward.id,
            room_number=f"Bay-{h.id}",
            room_name=f"ER Bay {h.id}",
            room_type="EMERGENCY_BAY",
            operational_status="ACTIVE",
        )
        db.add(room)
        db.flush()
        unit = PhysicalResourceUnit(
            hospital_id=h.id,
            department_id=dept.id,
            ward_id=ward.id,
            room_id=room.id,
            hospital_resource_id=res.id,
            resource_type="ER_BED",
            unit_code=f"ER-B1-{h.id}",
            unit_name=f"ER Bay 1 ({name})",
            operational_status="OPERATIONAL",
            staffing_status="STAFFED",
            allocation_state="UNALLOCATED",
            freshness_window_minutes=60,
            last_verified_at=last_ver,
        )
        db.add(unit)

    return {
        "hospital": h,
        "u_hosp": u_hosp,
        "u_doc": u_doc,
        "doc": doc,
        "hosp_token": create_token(u_hosp),
        "doc_token": create_token(u_doc),
    }


def test_minimal_sos_without_gps_and_scope_boundaries(client):
    uid = uuid.uuid4().hex[:6]
    with SessionLocal() as db:
        u_owner = User(email=f"p08_owner_{uid}@fam.org", password_hash=hash_password("Pass123!"), full_name="Son Owner", role="family")
        u_care = User(email=f"p08_care_{uid}@fam.org", password_hash=hash_password("Pass123!"), full_name="Aunt Care", role="family")
        db.add_all([u_owner, u_care])
        db.commit()
        owner_token = create_token(u_owner)
        care_token = create_token(u_care)
        care_id = u_care.id

    # Owner creates household + dependent Grandmother + adds Aunt to household WITHOUT scopes
    r_hh = client.post("/api/households", headers=_auth(owner_token), json={"name": "Sharma Family"})
    assert r_hh.status_code in (200, 201)
    hh_id = r_hh.json()["id"]

    r_gm = client.post(
        f"/api/households/{hh_id}/dependents",
        headers=_auth(owner_token),
        json={
            "full_name": "Grandmother Meera",
            "dob": "1945-06-15",
            "relationship_label": "PARENT",
            "authority_type": "REPRESENTATIVE_DECLARED",
            "acknowledge_authority": True,
            "blood_group": "O+",
        },
    )
    assert r_gm.status_code in (200, 201), r_gm.text
    gm_id = r_gm.json()["patient"]["id"]

    r_inv = client.post(
        f"/api/households/{hh_id}/invitations",
        headers=_auth(owner_token),
        json={"invited_email": f"p08_care_{uid}@fam.org", "relationship_label": "OTHER"},
    )
    assert r_inv.status_code in (200, 201), r_inv.text
    inv_tok = r_inv.json()["invitation_token"]
    assert client.post("/api/household-invitations/accept", headers=_auth(care_token), json={"token": inv_tok}).status_code == 200

    # Caregiver without EMERGENCY_TRIGGER is rejected
    r_denied = client.post(
        "/api/emergency/sos",
        headers=_auth(care_token),
        json={"patient_id": gm_id, "household_id": hh_id, "emergency_type": "stroke"},
    )
    assert r_denied.status_code == 403

    # Owner grants EMERGENCY_TRIGGER + EMERGENCY_STATUS_READ (explicitly NOT EMERGENCY_INFORMATION_SHARE)
    r_gr = client.post(
        f"/api/health-profiles/{gm_id}/access-grants",
        headers=_auth(owner_token),
        json={"grantee_user_id": care_id, "scopes": ["EMERGENCY_TRIGGER", "EMERGENCY_STATUS_READ"]},
    )
    assert r_gr.status_code in (200, 201), r_gr.text

    # Caregiver triggers SOS immediately WITHOUT GPS coordinates
    r_sos = client.post(
        "/api/emergency/sos",
        headers=_auth(care_token),
        json={
            "patient_id": gm_id,
            "household_id": hh_id,
            "emergency_type": "stroke",
            "symptoms": "Sudden facial droop",
            "origin_type": "FAMILY_DELEGATE",
        },
    )
    assert r_sos.status_code == 201
    case_data = r_sos.json()
    case_id = case_data["id"]
    assert case_data["status"] == "CREATED"
    assert case_data["hospital"] is None
    assert case_data["doctor"] is None
    assert case_data["current_lat"] is None
    assert case_data["current_lng"] is None

    # Repeat separate SOS gives 409, and active lookup recovers exact emergency workspace cleanly
    r_dup = client.post(
        "/api/emergency/sos",
        headers=_auth(care_token),
        json={"patient_id": gm_id, "household_id": hh_id, "emergency_type": "stroke"},
    )
    assert r_dup.status_code == 409
    r_act = client.get(f"/api/emergency/active?patient_id={gm_id}", headers=_auth(care_token))
    assert r_act.status_code == 200
    assert r_act.json()["id"] == case_id

    # Caregiver without EMERGENCY_INFORMATION_SHARE cannot authorize hospital packet sharing (existing scopes did NOT expand!)
    with SessionLocal() as db:
        h_pack = _seed_verified_hospital(db, name="Noble Hospital", city="Pune", lat=18.52, lng=73.86, uid=uid)
        db.commit()
        hosp_id = h_pack["hospital"].id

    r_share_denied = client.post(
        f"/api/emergency/{case_id}/information-sharing",
        headers=_auth(care_token),
        json={"recipient_hospital_id": hosp_id, "approved_categories": ["ALLERGIES"]},
    )
    assert r_share_denied.status_code == 403

    # Caregiver CAN update emergency location with explicit CAREGIVER_DEVICE provenance
    r_loc = client.patch(
        f"/api/emergency/{case_id}/location",
        headers=_auth(care_token),
        json={"lat": 18.5204, "lng": 73.8567, "location_source": "CAREGIVER_DEVICE", "subject_type": "PATIENT"},
    )
    assert r_loc.status_code == 200
    assert r_loc.json()["source"] == "CAREGIVER_DEVICE"

    # Workspace exposes non_replacement_notice and location update history
    r_ws = client.get(f"/api/emergency/{case_id}/workspace", headers=_auth(care_token))
    assert r_ws.status_code == 200
    ws = r_ws.json()
    assert "does not dispatch ambulances" in ws["non_replacement_notice"]
    assert len(ws["location_updates"]) >= 1


def test_audio_incidents_and_honest_travel_and_hospital_discovery(client):
    uid = uuid.uuid4().hex[:6]
    with SessionLocal() as db:
        u_pat = User(email=f"p08_pat_{uid}@pat.org", password_hash=hash_password("Pass123!"), full_name="Self Patient", role="patient")
        u_stranger = User(email=f"p08_str_{uid}@pat.org", password_hash=hash_password("Pass123!"), full_name="Stranger", role="patient")
        db.add_all([u_pat, u_stranger])
        db.flush()
        pat = Patient(user_id=u_pat.id, full_name="Self Patient", dob="1982-04-10", blood_group="B+")
        pat_str = Patient(user_id=u_stranger.id, full_name="Stranger", dob="1990-01-01")
        db.add_all([pat, pat_str])
        db.flush()

        # Near verified hospital, far verified hospital, unverified hospital, suspended hospital, no-coords hospital
        disc_city = f"City_{uid}"
        h_near = _seed_verified_hospital(db, name="Alpha Heart Care", city=disc_city, lat=18.525, lng=73.860, uid=f"{uid}1")
        h_far = _seed_verified_hospital(db, name="Beta General", city=disc_city, lat=18.650, lng=73.920, uid=f"{uid}2", stale_resource=True)
        h_unver = _seed_verified_hospital(db, name="Pending Clinic", city=disc_city, lat=18.521, lng=73.857, uid=f"{uid}3", status="UNDER_REVIEW")
        h_susp = _seed_verified_hospital(db, name="Suspended Clinic", city=disc_city, lat=18.522, lng=73.858, uid=f"{uid}4", op_status="SUSPENDED")
        h_nocoord = _seed_verified_hospital(db, name="Rural Aid Center", city=disc_city, lat=None, lng=None, uid=f"{uid}5")
        db.commit()

        pat_tok = create_token(u_pat)
        stranger_tok = create_token(u_stranger)
        near_id = h_near["hospital"].id
        far_id = h_far["hospital"].id
        unver_id = h_unver["hospital"].id
        susp_id = h_susp["hospital"].id
        nocoord_id = h_nocoord["hospital"].id
        near_hosp_tok = h_near["hosp_token"]

    # SOS with real coordinates
    r_sos = client.post(
        "/api/emergency/sos",
        headers=_auth(pat_tok),
        json={"emergency_type": "cardiac", "lat": 18.5204, "lng": 73.8567, "location_source": "PATIENT_DEVICE"},
    )
    assert r_sos.status_code == 201
    case_id = r_sos.json()["id"]

    # Audio upload without transcript -> honest UNAVAILABLE transcription
    r_aud_notxt = client.post(
        f"/api/emergency/{case_id}/incidents/audio",
        headers=_auth(pat_tok),
        files={"audio": ("voice.webm", b"WEBM_FAKE_BYTES_1234", "audio/webm")},
        data={"duration_seconds": "6.5"},
    )
    assert r_aud_notxt.status_code == 201
    aud1 = r_aud_notxt.json()
    assert aud1["transcription_status"] == "UNAVAILABLE"
    assert aud1["transcription_provenance"] == "UNAVAILABLE"

    # Audio upload with browser DEVICE_ASR transcript
    r_aud_asr = client.post(
        f"/api/emergency/{case_id}/incidents/audio",
        headers=_auth(pat_tok),
        files={"audio": ("voice2.ogg", b"OGG_BYTES_5678", "audio/ogg")},
        data={"transcript_text": "Tight chest pain radiating to left arm", "transcript_source": "DEVICE_ASR"},
    )
    assert r_aud_asr.status_code == 201
    assert r_aud_asr.json()["transcription_status"] == "TRANSCRIBED"
    assert r_aud_asr.json()["transcription_provenance"] == "DEVICE_ASR"

    # Unsupported executable upload fails 415
    r_bad_mime = client.post(
        f"/api/emergency/{case_id}/incidents/audio",
        headers=_auth(pat_tok),
        files={"audio": ("bad.exe", b"MZ...", "application/x-msdownload")},
    )
    assert r_bad_mime.status_code == 415

    # Audio download denied for stranger and hospital without EMERGENCY_AUDIO share
    assert client.get(aud1["audio_download_path"], headers=_auth(stranger_tok)).status_code == 403
    assert client.get(aud1["audio_download_path"], headers=_auth(near_hosp_tok)).status_code == 403
    assert client.get(aud1["audio_download_path"], headers=_auth(pat_tok)).content == b"WEBM_FAKE_BYTES_1234"

    # Hospital discovery excludes unverified & suspended hospitals, ranks near before far, and keeps missing coords UNAVAILABLE
    r_disc = client.get(f"/api/emergency/{case_id}/hospital-discovery?city=City_{uid}&limit=100", headers=_auth(pat_tok))
    assert r_disc.status_code == 200
    hospitals = r_disc.json()["hospitals"]
    returned_ids = [h["hospital_id"] for h in hospitals]
    assert unver_id not in returned_ids
    assert susp_id not in returned_ids
    assert returned_ids.index(near_id) < returned_ids.index(far_id)

    far_entry = next(h for h in hospitals if h["hospital_id"] == far_id)
    assert far_entry["readiness_status"] == "STALE"
    nocoord_entry = next(h for h in hospitals if h["hospital_id"] == nocoord_id)
    assert nocoord_entry["distance_km"] is None
    assert nocoord_entry["distance_type"] == "UNAVAILABLE"

    # Travel estimate distinguishes honest straight-line distance vs unavailable route ETA when no Maps API key configured
    r_est = client.get(f"/api/emergency/{case_id}/travel-estimate?hospital_id={near_id}", headers=_auth(pat_tok))
    assert r_est.status_code == 200
    est = r_est.json()
    assert est["available"] is True
    assert est["distance_type"] == "STRAIGHT_LINE_DISTANCE"
    assert est["straight_line_km"] > 0
    assert est["eta_minutes"] is None
    assert est["eta_source"] == "UNAVAILABLE"

    r_est_nc = client.get(f"/api/emergency/{case_id}/travel-estimate?hospital_id={nocoord_id}", headers=_auth(pat_tok))
    assert r_est_nc.status_code == 200
    assert r_est_nc.json()["available"] is False
    assert r_est_nc.json()["distance_type"] == "UNAVAILABLE"


def test_full_e2e_family_prearrival_sharing_revocation_decline_and_clinical_integration(client):
    """Prompt 08 End-to-End 10-Step Verification from empty DB."""
    uid = uuid.uuid4().hex[:6]
    with SessionLocal() as db:
        u_fam = User(email=f"p08_e2e_fam_{uid}@fam.org", password_hash=hash_password("Pass123!"), full_name="Rohan Deshmukh", role="family")
        u_pat_other = User(email=f"p08_other_{uid}@pat.org", password_hash=hash_password("Pass123!"), full_name="Other Pat", role="patient")
        db.add_all([u_fam, u_pat_other])
        db.flush()
        other_pat = Patient(user_id=u_pat_other.id, full_name="Other Pat", dob="1975-01-01")
        db.add(other_pat)
        db.flush()
        other_rep = MedicalReport(
            patient_id=other_pat.id,
            title="Private Report",
            report_type="lab",
            storage_url="local://private.pdf",
            original_filename="private.pdf",
        )
        db.add(other_rep)

        h1 = _seed_verified_hospital(db, name="Sahyadri Trauma", city="Pune", lat=18.519, lng=73.841, uid=f"{uid}A")
        h2 = _seed_verified_hospital(db, name="Jehangir Care", city="Pune", lat=18.528, lng=73.876, uid=f"{uid}B")
        db.commit()

        fam_tok = create_token(u_fam)
        h1_id, h2_id = h1["hospital"].id, h2["hospital"].id
        h1_tok, h2_tok = h1["hosp_token"], h2["hosp_token"]
        doc1_tok = h1["doc_token"]
        other_rep_id = other_rep.id

    # 1. Family creates household + dependent Grandmother + records allergy
    r_hh = client.post("/api/households", headers=_auth(fam_tok), json={"name": "Deshmukh Home"})
    hh_id = r_hh.json()["id"]
    r_gm = client.post(
        f"/api/households/{hh_id}/dependents",
        headers=_auth(fam_tok),
        json={
            "full_name": "Aaji Deshmukh",
            "dob": "1942-09-10",
            "relationship_label": "PARENT",
            "authority_type": "REPRESENTATIVE_DECLARED",
            "acknowledge_authority": True,
            "blood_group": "A+",
            "known_allergies": "Penicillin",
            "current_medications": "Atorvastatin 20mg",
        },
    )
    assert r_gm.status_code in (200, 201), r_gm.text
    gm_id = r_gm.json()["patient"]["id"]
    client.post(f"/api/patient/clinical-facts?patient_id={gm_id}", headers=_auth(fam_tok), json={"fact_type": "ALLERGY", "fact_value": "Penicillin Anaphylaxis"})

    # 2. Representative triggers SOS for Aaji -> EmergencyCase CREATED, no hospital assigned
    r_sos = client.post(
        "/api/emergency/sos",
        headers=_auth(fam_tok),
        json={"patient_id": gm_id, "household_id": hh_id, "emergency_type": "stroke", "symptoms": "Left arm weakness"},
    )
    assert r_sos.status_code == 201
    case_id = r_sos.json()["id"]

    # 3. Caregiver updates location manually
    client.patch(
        f"/api/emergency/{case_id}/location",
        headers=_auth(fam_tok),
        json={"lat": 18.5204, "lng": 73.8567, "location_source": "MANUAL_PIN", "location_note": "Near Kothrud Stand"},
    )

    # 4. Cross-patient report sharing rejected 403
    r_cross = client.post(
        f"/api/emergency/{case_id}/information-sharing",
        headers=_auth(fam_tok),
        json={"recipient_hospital_id": h1_id, "approved_categories": ["ALLERGIES"], "approved_report_ids": [other_rep_id]},
    )
    assert r_cross.status_code == 403

    # 5. Explicitly share ALLERGIES + EMERGENCY_INCIDENT with Hospital 1 ONLY (Hospital 2 gets NONE)
    r_share = client.post(
        f"/api/emergency/{case_id}/information-sharing",
        headers=_auth(fam_tok),
        json={"recipient_hospital_id": h1_id, "approved_categories": ["ALLERGIES", "EMERGENCY_INCIDENT"]},
    )
    assert r_share.status_code == 201
    grant_id = r_share.json()["id"]

    # 6. Preview and dispatch a versioned snapshot to Hospital 1 only.
    dispatch_path = f"/api/emergency/{case_id}/prearrival-requests"
    shared_body = {
        "hospital_ids": [h1_id],
        "share_with_requested_hospitals": True,
        "approved_categories": ["ALLERGIES", "EMERGENCY_INCIDENT"],
    }
    preview = client.post(f"{dispatch_path}/preview", headers=_auth(fam_tok), json=shared_body)
    assert preview.status_code == 200, preview.text
    prepared = preview.json()["previews"][0]
    stale = client.post(dispatch_path, headers=_auth(fam_tok), json={
        **shared_body, "preview_revisions": {str(h1_id): "outdated"},
    })
    assert stale.status_code == 409
    shared_request = client.post(dispatch_path, headers=_auth(fam_tok), json={
        **shared_body, "preview_revisions": {str(h1_id): prepared["revision"]},
    })
    assert shared_request.status_code == 201, shared_request.text
    r_pre = client.post(
        f"/api/emergency/{case_id}/prearrival-requests",
        headers=_auth(fam_tok),
        json={
            "hospital_ids": [h2_id],
            "requested_resource_type": "GENERAL_EMERGENCY",
            "is_general_intake": True,
            "notes": "Private car arriving in 15 mins",
        },
    )
    assert r_pre.status_code == 201
    reqs = {item["hospital_id"]: item for item in r_pre.json()["requests"]}
    reqs[h1_id] = shared_request.json()["requests"][0]
    assert reqs[h1_id]["request_origin"] == "CAREGIVER_PREARRIVAL"
    assert reqs[h1_id]["is_general_intake"] is True

    # Verify Hospital 1 sees shared allergy packet, while Hospital 2 sees NOT_SHARED_OR_REVOKED (zero allergy leakage!)
    in_h1 = client.get("/api/hospital/referrals/incoming", headers=_auth(h1_tok)).json()["items"]
    in_h2 = client.get("/api/hospital/referrals/incoming", headers=_auth(h2_tok)).json()["items"]
    ref_h1 = next(x for x in in_h1 if x["id"] == reqs[h1_id]["id"])
    ref_h2 = next(x for x in in_h2 if x["id"] == reqs[h2_id]["id"])
    assert ref_h1["shared_packet"] is not None
    assert ref_h1["shared_packet"] == prepared["packet"]
    assert "ALLERGIES" in ref_h1["shared_packet"]["approved_categories"]
    assert ref_h1["shared_packet"]["allergies"]["patient_reported"] == "Penicillin"
    assert ref_h2["shared_packet"] is None
    assert ref_h2["patient_summary"]["sharing_status"] == "NOT_SHARED_OR_REVOKED"
    sharing_history = client.get(f"/api/patient/document-health-summary?patient_id={gm_id}", headers=_auth(fam_tok)).json()
    assert sharing_history["delivery_history"][0]["status"] == "MADE_AVAILABLE"
    assert sharing_history["delivery_history"][0]["revision"] == prepared["revision"]

    # Verify revoking sharing grant immediately removes shared_packet from Hospital 1 view
    assert client.post(f"/api/emergency/{case_id}/information-sharing/{grant_id}/revoke", headers=_auth(fam_tok), json={"reason": "Privacy check"}).status_code == 200
    in_h1_after = client.get("/api/hospital/referrals/incoming", headers=_auth(h1_tok)).json()["items"]
    ref_h1_after = next(x for x in in_h1_after if x["id"] == reqs[h1_id]["id"])
    assert ref_h1_after["shared_packet"] is None

    # 7. Hospital 1 asks clarification -> Caregiver answers -> Hospital 2 declines -> Hospital 1 accepts & reserves ER_BED
    assert client.post(
        f"/api/hospital/referrals/{reqs[h1_id]['id']}/clarification",
        headers=_auth(h1_tok),
        json={"question": "Is patient breathing independently?"},
    ).status_code == 200
    assert client.post(
        f"/api/emergency/{case_id}/prearrival-requests/{reqs[h1_id]['id']}/clarify",
        headers=_auth(fam_tok),
        json={"answer": "Yes, conscious and breathing normally."},
    ).status_code == 200
    assert client.post(
        f"/api/hospital/referrals/{reqs[h2_id]['id']}/decline",
        headers=_auth(h2_tok),
        json={"reason_code": "NO_BEDS", "notes": "ER bay full"},
    ).status_code == 200

    # Hospital 1 accepts general intake request by explicitly reserving ER_BED
    r_acc = client.post(
        f"/api/hospital/referrals/{reqs[h1_id]['id']}/accept",
        headers=_auth(h1_tok),
        json={"notes": "ER Bay 1 ready", "allocated_resource_type": "ER_BED"},
    )
    assert r_acc.status_code == 200
    assert r_acc.json()["status"] == "ACCEPTED"
    assert r_acc.json()["requested_resource_type"] == "ER_BED"

    # 8. Workspace now exposes confirmed receiving hospital & milestones
    ws_acc = client.get(f"/api/emergency/{case_id}/workspace", headers=_auth(fam_tok)).json()
    assert ws_acc["confirmed_receiving_hospital"]["hospital_id"] == h1_id
    assert ws_acc["confirmed_receiving_hospital"]["reserved_resource_type"] == "ER_BED"

    # 9. Hospital confirms physical arrival -> PatientEncounter created & Doctor creates initial assessment
    r_arr = client.post(f"/api/emergency/{case_id}/arrival", headers=_auth(h1_tok), json={"remarks": "Patient arrived at triage"})
    assert r_arr.status_code == 200
    assert r_arr.json()["status"] in ("ARRIVED", "PATIENT_ARRIVED")

    with SessionLocal() as db:
        enc = db.query(PatientEncounter).filter(PatientEncounter.emergency_case_id == case_id).first()
        doc1 = db.query(Doctor).filter(Doctor.hospital_id == h1_id).first()
        assert enc is not None and doc1 is not None
        enc_id = enc.id
        doc1_id = doc1.id
        doc1_user_id = doc1.user_id

    # Hospital coordinator assigns Dr. Sahyadri -> Doctor acknowledges & creates initial assessment
    r_asg = client.post(
        "/api/hospital/doctor-assignments",
        headers=_auth(h1_tok),
        json={"patient_encounter_id": enc_id, "doctor_id": doc1_id, "assignment_type": "PRIMARY_TREATING"},
    )
    assert r_asg.status_code in (200, 201), r_asg.text
    asg_id = r_asg.json()["id"]
    assert client.post(f"/api/doctor/assignments/{asg_id}/acknowledge", headers=_auth(doc1_tok)).status_code == 200
    r_assess = client.post(
        f"/api/encounters/{enc_id}/assessments",
        headers=_auth(doc1_tok),
        json={
            "doctor_assignment_id": asg_id,
            "assessment_type": "INITIAL_ASSESSMENT",
            "presenting_complaint": "Left arm weakness",
            "examination_observations": "BP 160/95, alert",
            "clinician_findings": "Focal neurological deficit requiring immediate CT",
        },
    )
    assert r_assess.status_code == 201, r_assess.text

    # Patient/Family workspace reflects confirmed doctor + ARRIVED + DOCTOR_ASSIGNED milestones!
    ws_final = client.get(f"/api/emergency/{case_id}/workspace", headers=_auth(fam_tok)).json()
    assert ws_final["confirmed_receiving_hospital"]["assigned_doctor_name"] is not None
    ms_map = {m["key"]: m["done"] for m in ws_final["milestones"]}
    assert ms_map["ARRIVED"] is True
    assert ms_map["DOCTOR_ASSIGNED"] is True

    # Verify WS hub visibility respects family authorization vs unrelated stranger
    assert hub._visible({"user_id": u_fam.id, "role": "family"}, {"patient_id": gm_id, "hospital_id": h1_id}) is True
    assert hub._visible({"user_id": u_pat_other.id, "role": "patient"}, {"patient_id": gm_id, "hospital_id": h1_id}) is False
    assert hub._visible({"user_id": doc1_user_id, "role": "doctor"}, {"case_id": case_id, "hospital_id": h1_id}) is True


def test_prearrival_cancel_and_concurrent_acceptance(client):
    uid = uuid.uuid4().hex[:6]
    with SessionLocal() as db:
        u_pat = User(email=f"p08_conc_{uid}@pat.org", password_hash=hash_password("Pass123!"), full_name="Conc Pat", role="patient")
        db.add(u_pat)
        db.flush()
        pat = Patient(user_id=u_pat.id, full_name="Conc Pat", dob="1985-02-02")
        db.add(pat)
        h1 = _seed_verified_hospital(db, name="Concurrent Hosp A", city="Pune", lat=18.52, lng=73.85, uid=f"{uid}1")
        h2 = _seed_verified_hospital(db, name="Concurrent Hosp B", city="Pune", lat=18.53, lng=73.86, uid=f"{uid}2")
        db.commit()
        pat_tok = create_token(u_pat)
        h1_id, h2_id = h1["hospital"].id, h2["hospital"].id
        h1_tok, h2_tok = h1["hosp_token"], h2["hosp_token"]

    case_id = client.post("/api/emergency/sos", headers=_auth(pat_tok), json={"emergency_type": "trauma"}).json()["id"]
    pre = client.post(
        f"/api/emergency/{case_id}/prearrival-requests",
        headers=_auth(pat_tok),
        json={"hospital_ids": [h1_id, h2_id], "requested_resource_type": "GENERAL_EMERGENCY"},
    ).json()["requests"]
    ref1 = next(x["id"] for x in pre if x["hospital_id"] == h1_id)
    ref2 = next(x["id"] for x in pre if x["hospital_id"] == h2_id)

    # Concurrent acceptance: only ONE hospital succeeds (200), losing hospital gets 409!
    def _acc(tok, rid):
        return client.post(f"/api/hospital/referrals/{rid}/accept", headers=_auth(tok), json={"allocated_resource_type": "ER_BED"}).status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        f1 = pool.submit(_acc, h1_tok, ref1)
        f2 = pool.submit(_acc, h2_tok, ref2)
        codes = sorted([f1.result(), f2.result()])
    assert codes == [200, 409]

    # Cancel active request before arrival succeeds cleanly & clears hospital_id
    winner_ref = ref1
    if client.get(f"/api/emergency/{case_id}/referrals", headers=_auth(pat_tok)).json()["referrals"][0]["status"] != "ACCEPTED":
        # Find exact accepted referral id
        all_refs = client.get(f"/api/emergency/{case_id}/referrals", headers=_auth(pat_tok)).json()["referrals"]
        winner_ref = next(r["id"] for r in all_refs if r["status"] == "ACCEPTED")

    r_can = client.post(f"/api/emergency/{case_id}/prearrival-requests/{winner_ref}/cancel", headers=_auth(pat_tok), json={"reason": "Diverting"})
    assert r_can.status_code == 200
    assert r_can.json()["status"] == "CANCELLED"
    assert client.get(f"/api/emergency/{case_id}", headers=_auth(pat_tok)).json()["hospital"] is None


def test_owner_caregiver_delete_and_cancel_emergency_case(client):
    uid = uuid.uuid4().hex[:6]
    r_owner = client.post("/api/auth/register", json={"email": f"p08_own_{uid}@fam.org", "password": "Password123!", "full_name": "Owner", "role": "family"})
    r_mem = client.post("/api/auth/register", json={"email": f"p08_mem_{uid}@pat.org", "password": "Password123!", "full_name": "Member", "role": "patient"})
    r_ro = client.post("/api/auth/register", json={"email": f"p08_ro_{uid}@fam.org", "password": "Password123!", "full_name": "Read Only Member", "role": "family"})
    t_own = r_owner.json()["access_token"]
    t_mem = r_mem.json()["access_token"]
    t_ro = r_ro.json()["access_token"]
    ro_uid = r_ro.json()["user"]["id"]
    mem_pat_id = r_mem.json()["user"]["patient_id"]

    hh_id = client.post("/api/households", headers=_auth(t_own), json={"name": f"Kumbhar Test {uid}"}).json()["id"]
    tok = client.post(f"/api/households/{hh_id}/invitations", headers=_auth(t_own), json={"invited_email": None, "reusable": True}).json()["invitation_token"]
    assert client.post("/api/household-invitations/accept", headers=_auth(t_mem), json={"token": tok}).status_code == 200
    assert client.post("/api/household-invitations/accept", headers=_auth(t_ro), json={"token": tok}).status_code == 200

    # Grant read-only EMERGENCY_STATUS_READ (NOT EMERGENCY_TRIGGER) to ro member
    assert client.post(
        f"/api/health-profiles/{mem_pat_id}/access-grants",
        headers=_auth(t_own),
        json={"grantee_user_id": ro_uid, "scopes": ["EMERGENCY_STATUS_READ"]},
    ).status_code == 201

    sos = client.post("/api/emergency/sos", headers=_auth(t_own), json={"patient_id": mem_pat_id, "emergency_type": "other"})
    assert sos.status_code == 201, sos.text
    cid = sos.json()["id"]

    # Read-only member sees workspace with can_cancel_emergency=False and gets 403 on cancel/delete
    ws_ro = client.get(f"/api/emergency/{cid}/workspace", headers=_auth(t_ro)).json()
    assert ws_ro["can_cancel_emergency"] is False
    assert client.post(f"/api/emergency/{cid}/cancel", headers=_auth(t_ro), json={"reason": "Unauthorized"}).status_code == 403
    assert client.delete(f"/api/emergency/{cid}", headers=_auth(t_ro)).status_code == 403

    # Household Owner sees can_cancel_emergency=True and cancels/deletes cleanly
    ws_own = client.get(f"/api/emergency/{cid}/workspace", headers=_auth(t_own)).json()
    assert ws_own["can_cancel_emergency"] is True
    r_del = client.delete(f"/api/emergency/{cid}", headers=_auth(t_own))
    assert r_del.status_code == 200, r_del.text
    assert r_del.json()["status"] == "CANCELLED"
    assert client.get(f"/api/emergency/active?patient_id={mem_pat_id}", headers=_auth(t_own)).json() is None

    # Fresh SOS can be initiated cleanly afterward
    sos2 = client.post("/api/emergency/sos", headers=_auth(t_own), json={"patient_id": mem_pat_id, "emergency_type": "cardiac"})
    assert sos2.status_code == 201
