"""Prompt 03/11 Comprehensive Acceptance & Security Regression Suite:
Household Architecture, Individual Health Identity, Caregiver Delegation & Granular Access Control.
"""
from datetime import datetime, timedelta, timezone
import asyncio
import uuid

from app.db import FirestoreSession as Session, SessionLocal
from app.events import hub
from app.models import (
    AccessAuditEvent,
    ConsentRecord,
    Doctor,
    EmergencyCase,
    EmergencyCaseAccessGrant,
    Hospital,
    HospitalStaffMembership,
    Household,
    HouseholdAccountMembership,
    HouseholdInvitation,
    HouseholdMember,
    Patient,
    PatientAccessGrant,
    User,
)
from app.security import create_token, hash_password


def _auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _register(client, email: str, role: str = "patient", full_name: str = "User", **extra):
    resp = client.post(
        "/api/auth/register",
        json={"email": email, "password": "Password123!", "full_name": full_name, "role": role, **extra},
    )
    return resp


def test_legacy_family_code_registration_rejected_and_linked_id_ignored(client):
    u = uuid.uuid4().hex[:6]
    r_pat = _register(client, f"p03_pat_{u}@test.com", role="patient", full_name="Pat Zero")
    assert r_pat.status_code == 201
    t_pat = r_pat.json()["access_token"]
    pat_profile = client.get("/api/patient/me", headers=_auth(t_pat)).json()
    pat_id = pat_profile["id"]
    assert "family_code" not in pat_profile

    # Legacy family_code registration MUST be rejected cleanly (400)
    r_fam_legacy = _register(
        client,
        f"p03_fam_old_{u}@test.com",
        role="family",
        full_name="Old Family",
        family_code="ABCDEF",
    )
    assert r_fam_legacy.status_code == 400

    # Modern family registration works cleanly without family_code
    r_fam = _register(client, f"p03_fam_clean_{u}@test.com", role="family", full_name="Clean Family")
    assert r_fam.status_code == 201
    t_fam = r_fam.json()["access_token"]
    fam_uid = r_fam.json()["user"]["id"]

    # Even if User.linked_patient_id or Patient.family_code is populated in legacy DB data,
    # it MUST NOT grant access without an explicit PatientAccessGrant.
    with SessionLocal() as db:
        u_row = db.get(User, fam_uid)
        p_row = db.get(Patient, pat_id)
        u_row.linked_patient_id = pat_id
        p_row.family_code = f"LEG{u}".upper()
        db.commit()

    assert client.get(f"/api/patient/{pat_id}", headers=_auth(t_fam)).status_code == 403
    assert client.get(f"/api/patient/health-vault?patient_id={pat_id}", headers=_auth(t_fam)).status_code == 403
    assert client.post(
        "/api/emergency/sos",
        json={"patient_id": pat_id, "emergency_type": "cardiac", "lat": 18.5, "lng": 73.8, "idempotency_key": f"leg-{u}"},
        headers=_auth(t_fam),
    ).status_code == 403


def test_scenario_a_multi_member_household_invitations_and_zero_auto_grants(client):
    u = uuid.uuid4().hex[:6]
    r_parent = _register(client, f"p03_parent_{u}@test.com", role="patient", full_name="Grandmother Devi")
    r_child = _register(client, f"p03_child_{u}@test.com", role="family", full_name="Rahul Son")
    r_stranger = _register(client, f"p03_stranger_{u}@test.com", role="family", full_name="Unrelated User")
    assert r_parent.status_code == 201 and r_child.status_code == 201 and r_stranger.status_code == 201

    t_parent = r_parent.json()["access_token"]
    t_child = r_child.json()["access_token"]
    t_stranger = r_stranger.json()["access_token"]
    parent_pat_id = client.get("/api/patient/me", headers=_auth(t_parent)).json()["id"]

    # 1. Parent creates household
    r_hh = client.post(
        "/api/households",
        json={"name": f"Devi Household {u}", "include_self_profile": True, "relationship_label": "SELF"},
        headers=_auth(t_parent),
    )
    assert r_hh.status_code == 201, r_hh.text
    hh = r_hh.json()
    hh_id = hh["id"]
    assert hh["my_membership_role"] == "OWNER"
    assert len(hh["members"]) == 1
    assert hh["members"][0]["patient_id"] == parent_pat_id

    # 2. Invite adult child by email
    r_inv = client.post(
        f"/api/households/{hh_id}/invitations",
        json={
            "invited_email": f"p03_child_{u}@test.com",
            "intended_membership_role": "MEMBER",
            "relationship_label": "CHILD",
        },
        headers=_auth(t_parent),
    )
    assert r_inv.status_code == 201, r_inv.text
    inv_data = r_inv.json()
    raw_token = inv_data["invitation_token"]
    assert "token_hash" not in inv_data

    # Listing invitations must NEVER expose token_hash or raw token
    invs_list = client.get(f"/api/households/{hh_id}/invitations", headers=_auth(t_parent)).json()
    assert all("token_hash" not in item for item in invs_list)

    # Wrong recipient cannot accept
    r_wrong = client.post(
        "/api/household-invitations/accept",
        json={"token": raw_token},
        headers=_auth(t_stranger),
    )
    assert r_wrong.status_code == 403

    # Intended recipient accepts -> becomes MEMBER
    r_acc = client.post(
        "/api/household-invitations/accept",
        json={"token": raw_token, "attach_self_profile": False},
        headers=_auth(t_child),
    )
    assert r_acc.status_code == 200, r_acc.text
    assert r_acc.json()["membership"]["membership_role"] == "MEMBER"

    # Single-use token: second accept fails (409)
    assert client.post(
        "/api/household-invitations/accept",
        json={"token": raw_token},
        headers=_auth(t_child),
    ).status_code == 409

    # Child is in household directory (non-clinical), yet has ZERO medical access to parent!
    hh_child = client.get(f"/api/households/{hh_id}", headers=_auth(t_child)).json()
    assert any(m["patient_id"] == parent_pat_id for m in hh_child["members"])
    assert client.get("/api/health-profiles", headers=_auth(t_child)).json() == []
    assert client.get(f"/api/patient/{parent_pat_id}", headers=_auth(t_child)).status_code == 403
    assert client.get(f"/api/patient/health-vault?patient_id={parent_pat_id}", headers=_auth(t_child)).status_code == 403
    assert client.get(f"/api/patient/clinical-facts?patient_id={parent_pat_id}", headers=_auth(t_child)).status_code == 403
    assert client.post(
        "/api/emergency/sos",
        json={"patient_id": parent_pat_id, "emergency_type": "stroke", "lat": 18.5, "lng": 73.8, "idempotency_key": f"noauth-{u}"},
        headers=_auth(t_child),
    ).status_code == 403


def test_scenario_b_dependent_profile_without_user_account_and_handover(client):
    u = uuid.uuid4().hex[:6]
    r_parent = _register(client, f"p03_guardian_{u}@test.com", role="family", full_name="Priya Guardian")
    assert r_parent.status_code == 201
    t_parent = r_parent.json()["access_token"]
    parent_uid = r_parent.json()["user"]["id"]

    # Create household (no self profile yet)
    r_hh = client.post(
        "/api/households",
        json={"name": f"Guardian Home {u}", "include_self_profile": False},
        headers=_auth(t_parent),
    )
    assert r_hh.status_code == 201
    hh_id = r_hh.json()["id"]

    # Missing authority acknowledgment MUST fail (400/422)
    r_no_ack = client.post(
        f"/api/households/{hh_id}/dependents",
        json={
            "full_name": "Aarav Minor",
            "relationship_label": "CHILD",
            "profile_type": "DEPENDENT",
            "authority_type": "PARENT_GUARDIAN",
            "acknowledge_authority": False,
        },
        headers=_auth(t_parent),
    )
    assert r_no_ack.status_code in (400, 422)

    with SessionLocal() as db:
        users_before = db.query(User).count()

    # Valid dependent profile creation
    r_dep = client.post(
        f"/api/households/{hh_id}/dependents",
        json={
            "full_name": "Aarav Minor",
            "relationship_label": "CHILD",
            "profile_type": "DEPENDENT",
            "authority_type": "PARENT_GUARDIAN",
            "acknowledge_authority": True,
            "dob": "2018-05-10",
            "blood_group": "B+",
            "known_allergies": "Peanuts",
        },
        headers=_auth(t_parent),
    )
    assert r_dep.status_code == 201, r_dep.text
    dep = r_dep.json()["patient"]
    dep_id = dep["id"]
    assert dep["full_name"] == "Aarav Minor"
    assert dep["profile_type"] == "DEPENDENT"
    assert dep["is_dependent"] is True
    assert dep["managed_by_user_id"] == parent_uid

    # No synthetic User row was created
    with SessionLocal() as db:
        assert db.query(User).count() == users_before
        p_row = db.get(Patient, dep_id)
        assert p_row.user_id is None

    # Upload report and add clinical fact safely for non-account dependent
    files = {"file": ("peds.txt", b"Patient Aarav Minor has severe peanut allergy.", "text/plain")}
    r_up = client.post(
        "/api/report/upload",
        data={"title": "Pediatric Allergy Note", "report_type": "lab", "patient_id": str(dep_id)},
        files=files,
        headers=_auth(t_parent),
    )
    assert r_up.status_code == 201, r_up.text

    # Trigger SOS for dependent, grant doctor explicit case access, and generate handover cleanly (patient.user is None!)
    with SessionLocal() as db:
        u_doc = User(email=f"p03_doc_b_{u}@test.com", password_hash=hash_password("Pass123!"), full_name="Dr. Peds", role="doctor")
        db.add(u_doc)
        db.flush()
        h = Hospital(name=f"Peds Hosp {u}", address="1 Kids Way", city="Pune", lat=18.5, lng=73.8, status="VERIFIED")
        db.add(h)
        db.flush()
        db.add(Doctor(user_id=u_doc.id, hospital_id=h.id, specialty="Pediatrics", credential_status="VERIFIED", is_available=True))
        db.add(HospitalStaffMembership(hospital_id=h.id, user_id=u_doc.id, staff_role="DOCTOR", membership_status="ACTIVE"))
        db.commit()
        t_doc = create_token(u_doc)
        doc_uid = u_doc.id

    r_sos = client.post(
        "/api/emergency/sos",
        json={
            "patient_id": dep_id,
            "household_id": hh_id,
            "emergency_type": "other",
            "symptoms": "Anaphylaxis reaction",
            "lat": 18.52,
            "lng": 73.85,
            "idempotency_key": f"dep-sos-{u}",
        },
        headers=_auth(t_parent),
    )
    assert r_sos.status_code == 201, r_sos.text
    case = r_sos.json()
    assert case["patient"]["full_name"] == "Aarav Minor"
    assert case["authorization_context"] == "REPRESENTATIVE_MANAGED"
    assert case["initiated_by_user_id"] == parent_uid
    case_id = case["id"]

    # Explicit doctor case grant + handover generation must succeed without crashing on patient.user
    assert client.post(
        f"/api/emergency/{case_id}/clinician-access",
        json={"doctor_user_id": doc_uid},
        headers=_auth(t_parent),
    ).status_code == 201
    r_ho = client.post(f"/api/emergency/{case_id}/handover/generate", json={}, headers=_auth(t_doc))
    assert r_ho.status_code == 201, r_ho.text
    assert r_ho.json()["handover_data"]["emergency_identification"]["patient_name"] == "Aarav Minor"


def test_scenario_c_d_caregiver_requests_non_escalation_expiry_and_revocation(client):
    u = uuid.uuid4().hex[:6]
    r_pat = _register(client, f"p03_adult_{u}@test.com", role="patient", full_name="Suresh Patient")
    r_owner2 = _register(client, f"p03_owner2_{u}@test.com", role="family", full_name="Co-Owner")
    r_cg = _register(client, f"p03_cg_{u}@test.com", role="family", full_name="Meera Caregiver")
    t_pat = r_pat.json()["access_token"]
    t_owner2 = r_owner2.json()["access_token"]
    t_cg = r_cg.json()["access_token"]
    pat_id = client.get("/api/patient/me", headers=_auth(t_pat)).json()["id"]

    # Create household, invite Co-Owner as OWNER and Meera as MEMBER
    hh_id = client.post("/api/households", json={"name": f"Consent Home {u}"}, headers=_auth(t_pat)).json()["id"]
    inv1 = client.post(
        f"/api/households/{hh_id}/invitations",
        json={"invited_email": f"p03_owner2_{u}@test.com", "intended_membership_role": "OWNER", "relationship_label": "SPOUSE"},
        headers=_auth(t_pat),
    ).json()
    inv2 = client.post(
        f"/api/households/{hh_id}/invitations",
        json={"invited_email": f"p03_cg_{u}@test.com", "intended_membership_role": "MEMBER", "relationship_label": "CHILD"},
        headers=_auth(t_pat),
    ).json()
    client.post("/api/household-invitations/accept", json={"token": inv1["invitation_token"]}, headers=_auth(t_owner2))
    client.post("/api/household-invitations/accept", json={"token": inv2["invitation_token"]}, headers=_auth(t_cg))

    # Reserved future scope rejected
    assert client.post(
        f"/api/health-profiles/{pat_id}/caregiver-requests",
        json={"relationship_type": "CHILD", "requested_scopes": ["BILLING_READ"]},
        headers=_auth(t_cg),
    ).status_code in (400, 422)

    # Caregiver requests PROFILE_READ + EMERGENCY_STATUS_READ + EMERGENCY_TRIGGER + CLINICAL_FACT_MANAGE
    r_req = client.post(
        f"/api/health-profiles/{pat_id}/caregiver-requests",
        json={
            "relationship_type": "CHILD",
            "requested_scopes": ["PROFILE_READ", "EMERGENCY_STATUS_READ", "EMERGENCY_TRIGGER", "CLINICAL_FACT_MANAGE"],
            "request_notes": "Helping parent during emergencies",
        },
        headers=_auth(t_cg),
    )
    assert r_req.status_code == 201, r_req.text
    req_id = r_req.json()["id"]

    # Caregiver (non-owner MEMBER) CANNOT self-approve
    assert client.post(f"/api/caregiver-requests/{req_id}/approve", json={}, headers=_auth(t_cg)).status_code == 403
    # Household OWNER has complete caregiver access & family consent authority over household profiles
    assert client.get(f"/api/health-profiles/{pat_id}", headers=_auth(t_owner2)).status_code == 200

    # Owner / self-owner approves limited scopes for MEMBER Meera Caregiver
    r_app = client.post(
        f"/api/caregiver-requests/{req_id}/approve",
        json={"granted_scopes": ["PROFILE_READ", "EMERGENCY_STATUS_READ", "EMERGENCY_TRIGGER", "CLINICAL_FACT_MANAGE"]},
        headers=_auth(t_owner2),
    )
    assert r_app.status_code == 200, r_app.text
    grants = r_app.json()["grants"]
    status_grant = next(g for g in grants if g["scope"] == "EMERGENCY_STATUS_READ")

    # Caregiver can read profile & add caregiver-reported clinical fact (strict FAMILY_REPORTED provenance)
    assert client.get(f"/api/health-profiles/{pat_id}", headers=_auth(t_cg)).status_code == 200
    r_fact = client.post(
        f"/api/patient/clinical-facts?patient_id={pat_id}",
        json={"fact_type": "ALLERGY", "fact_value": "Sulfa drugs", "notes": "Observed rash previously"},
        headers=_auth(t_cg),
    )
    assert r_fact.status_code == 201, r_fact.text
    assert r_fact.json()["provenance_records"][0]["source_type"] == "FAMILY_REPORTED"
    assert r_fact.json()["provenance_records"][0]["verification_status"] == "UNVERIFIED"

    # Partial scope check: medical reports & health timeline still 403
    assert client.get(f"/api/patient/medical-reports?patient_id={pat_id}", headers=_auth(t_cg)).status_code == 403
    assert client.get(f"/api/patient/health-timeline?patient_id={pat_id}", headers=_auth(t_cg)).status_code == 403

    # Caregiver triggers SOS -> redacted status check & WS hub visibility check
    r_sos = client.post(
        "/api/emergency/sos",
        json={"patient_id": pat_id, "emergency_type": "cardiac", "symptoms": "Private chest note", "lat": 18.5, "lng": 73.8, "idempotency_key": f"cg-sos-{u}"},
        headers=_auth(t_cg),
    )
    assert r_sos.status_code == 201
    case_id = r_sos.json()["id"]
    # Caregiver view of emergency omits clinical symptoms / ai_summary
    c_view = client.get(f"/api/emergency/{case_id}", headers=_auth(t_cg)).json()
    assert "symptoms" not in c_view
    assert "ai_summary" not in c_view

    # Scenario D: Live WS check + Revocation cuts off both REST & WS visibility immediately
    cg_uid = r_cg.json()["user"]["id"]
    ws_meta = {"user_id": cg_uid, "role": "family", "hospital_id": None}
    assert hub._visible(ws_meta, {"case_id": case_id, "patient_id": pat_id}, "case.updated") is True

    # Revoke EMERGENCY_STATUS_READ grant
    r_rev = client.post(f"/api/access-grants/{status_grant['id']}/revoke", json={"reason": "No longer needed"}, headers=_auth(t_pat))
    assert r_rev.status_code == 200
    assert r_rev.json()["status"] == "REVOKED"

    # Both REST case read and WS event visibility stop IMMEDIATELY!
    assert client.get(f"/api/emergency/{case_id}", headers=_auth(t_cg)).status_code == 403
    assert hub._visible(ws_meta, {"case_id": case_id, "patient_id": pat_id}, "case.updated") is False

    # Scenario D (Expiry): Set expired valid_until on PROFILE_READ grant -> lazy expiry + 403
    prof_grant = next(g for g in grants if g["scope"] == "PROFILE_READ")
    with SessionLocal() as db:
        g_row = db.get(PatientAccessGrant, prof_grant["id"])
        g_row.valid_until = datetime.now(timezone.utc) - timedelta(minutes=5)
        db.commit()

    assert client.get(f"/api/health-profiles/{pat_id}", headers=_auth(t_cg)).status_code == 403
    with SessionLocal() as db:
        assert db.get(PatientAccessGrant, prof_grant["id"]).status == "EXPIRED"

    # Consent history recorded every grant and revocation cleanly
    consents = client.get(f"/api/health-profiles/{pat_id}/consent-history", headers=_auth(t_pat)).json()
    assert any(c["action"] == "GRANTED" for c in consents)
    assert any(c["action"] == "REVOKED" for c in consents)


def test_scenario_f_clinician_unassigned_case_isolation_and_revocation(client):
    u = uuid.uuid4().hex[:6]
    r_pat = _register(client, f"p03_cpat_{u}@test.com", role="patient", full_name="Clin Isolation")
    t_pat = r_pat.json()["access_token"]

    with SessionLocal() as db:
        h = Hospital(name=f"Clin Hosp {u}", address="1 Rd", city="Pune", lat=18.5, lng=73.8, status="VERIFIED")
        db.add(h)
        db.flush()
        u_doc = User(email=f"p03_cdoc_{u}@test.com", password_hash=hash_password("Pass123!"), full_name="Dr. Isol", role="doctor", hospital_id=h.id)
        db.add(u_doc)
        db.flush()
        db.add(Doctor(user_id=u_doc.id, hospital_id=h.id, specialty="Emergency Medicine", credential_status="VERIFIED", is_available=True))
        db.add(HospitalStaffMembership(hospital_id=h.id, user_id=u_doc.id, staff_role="DOCTOR", membership_status="ACTIVE"))
        db.commit()
        doc_uid = u_doc.id
        t_doc = create_token(u_doc)

    case_id = client.post(
        "/api/emergency/sos",
        json={"emergency_type": "stroke", "lat": 18.5, "lng": 73.8, "idempotency_key": f"clin-iso-{u}"},
        headers=_auth(t_pat),
    ).json()["id"]

    # Unrelated doctor CANNOT see unassigned case anywhere before explicit grant
    doc_cases_before = client.get("/api/doctor/cases", headers=_auth(t_doc)).json()
    assert not any(c["id"] == case_id for c in doc_cases_before)
    assert client.get(f"/api/emergency/{case_id}", headers=_auth(t_doc)).status_code == 403
    assert client.get(f"/api/emergency/{case_id}/referrals", headers=_auth(t_doc)).status_code == 403
    assert client.post(f"/api/emergency/{case_id}/handover/generate", json={}, headers=_auth(t_doc)).status_code == 403

    # Grant explicit clinician case access
    r_grant = client.post(
        f"/api/emergency/{case_id}/clinician-access",
        json={"doctor_user_id": doc_uid, "purpose": "PRE_HOSPITAL_COORDINATION", "valid_hours": 4},
        headers=_auth(t_pat),
    )
    assert r_grant.status_code == 201, r_grant.text
    grant_id = r_grant.json()["id"]

    # Now doctor sees it in /api/doctor/cases and can inspect case & referrals
    doc_cases_after = client.get("/api/doctor/cases", headers=_auth(t_doc)).json()
    assert any(c["id"] == case_id for c in doc_cases_after)
    assert client.get(f"/api/emergency/{case_id}", headers=_auth(t_doc)).status_code == 200

    # Revoke clinician case grant -> immediately blocked again
    r_rev = client.post(f"/api/emergency/{case_id}/clinician-access/{grant_id}/revoke", headers=_auth(t_pat))
    assert r_rev.status_code == 200
    assert not any(c["id"] == case_id for c in client.get("/api/doctor/cases", headers=_auth(t_doc)).json())
    assert client.get(f"/api/emergency/{case_id}", headers=_auth(t_doc)).status_code == 403


def test_household_ownership_transfer_and_invitation_decline_revoke(client):
    u = uuid.uuid4().hex[:6]
    r_a = _register(client, f"p03_ha_{u}@test.com", role="patient", full_name="Owner A")
    r_b = _register(client, f"p03_hb_{u}@test.com", role="family", full_name="Member B")
    r_c = _register(client, f"p03_hc_{u}@test.com", role="family", full_name="Decliner C")
    t_a, t_b, t_c = r_a.json()["access_token"], r_b.json()["access_token"], r_c.json()["access_token"]
    b_uid = r_b.json()["user"]["id"]

    hh_id = client.post("/api/households", json={"name": f"Transfer Home {u}"}, headers=_auth(t_a)).json()["id"]
    inv_b = client.post(
        f"/api/households/{hh_id}/invitations",
        json={"invited_email": f"p03_hb_{u}@test.com", "intended_membership_role": "MEMBER", "relationship_label": "SPOUSE"},
        headers=_auth(t_a),
    ).json()
    client.post("/api/household-invitations/accept", json={"token": inv_b["invitation_token"]}, headers=_auth(t_b))

    # Member B declines a separate invitation cleanly
    inv_c = client.post(
        f"/api/households/{hh_id}/invitations",
        json={"invited_email": f"p03_hc_{u}@test.com", "intended_membership_role": "MEMBER", "relationship_label": "OTHER"},
        headers=_auth(t_a),
    ).json()
    r_dec = client.post("/api/household-invitations/decline", json={"token": inv_c["invitation_token"]}, headers=_auth(t_c))
    assert r_dec.status_code == 200
    assert r_dec.json()["status"] == "DECLINED"

    # Transfer ownership A -> B
    r_tr = client.post(
        f"/api/households/{hh_id}/ownership-transfer",
        json={"new_owner_user_id": b_uid},
        headers=_auth(t_a),
    )
    assert r_tr.status_code == 200
    assert r_tr.json()["membership_role"] == "OWNER"
    # Previous owner cannot rename household anymore after transferring ownership
    assert client.patch(f"/api/households/{hh_id}", json={"name": "Hijack"}, headers=_auth(t_a)).status_code == 403
    assert client.patch(f"/api/households/{hh_id}", json={"name": "Renamed Home"}, headers=_auth(t_b)).status_code == 200


def test_reusable_email_free_household_token_multi_member_join_and_revoke(client):
    u = uuid.uuid4().hex[:6]
    r_owner = _register(client, f"p03_open_own_{u}@test.com", role="family", full_name="Owner")
    r_m1 = _register(client, f"p03_open_m1_{u}@test.com", role="family", full_name="Member One")
    r_m2 = _register(client, f"p03_open_m2_{u}@test.com", role="patient", full_name="Member Two")
    r_m3 = _register(client, f"p03_open_m3_{u}@test.com", role="family", full_name="Member Three")
    t_owner = r_owner.json()["access_token"]
    t_m1 = r_m1.json()["access_token"]
    t_m2 = r_m2.json()["access_token"]
    t_m3 = r_m3.json()["access_token"]

    hh_id = client.post("/api/households", json={"name": f"Open Family {u}"}, headers=_auth(t_owner)).json()["id"]

    # Owner generates a reusable token without supplying an email address
    r_tok = client.post(
        f"/api/households/{hh_id}/invitations",
        json={"invited_email": None, "reusable": True, "intended_membership_role": "MEMBER", "relationship_label": "OTHER"},
        headers=_auth(t_owner),
    )
    assert r_tok.status_code == 201, r_tok.text
    inv_id = r_tok.json()["id"]
    open_token = r_tok.json()["invitation_token"]
    assert r_tok.json()["invited_email"] is None
    assert r_tok.json()["reusable"] is True

    # Multiple independent test accounts join with the same generated token
    j1 = client.post("/api/household-invitations/accept", json={"token": open_token}, headers=_auth(t_m1))
    assert j1.status_code == 200, j1.text
    j2 = client.post("/api/household-invitations/accept", json={"token": open_token}, headers=_auth(t_m2))
    assert j2.status_code == 200, j2.text

    # Joined family member without a self health profile still appears in owner's care-overview account_members
    ov_before = client.get(f"/api/households/{hh_id}/care-overview", headers=_auth(t_owner)).json()
    assert len(ov_before["account_members"]) == 3

    # Creating self profile after joining auto-links into the household directory
    assert client.post("/api/health-profiles/self", json={}, headers=_auth(t_m1)).status_code == 201
    ov_after = client.get(f"/api/households/{hh_id}/care-overview", headers=_auth(t_owner)).json()
    assert any(m["display_name"] == "Member One" for m in ov_after["members"])

    # Same user trying to rejoin receives 409
    assert client.post("/api/household-invitations/accept", json={"token": open_token}, headers=_auth(t_m1)).status_code == 409

    # Member cannot create another household or add dependent profiles (403)
    assert client.post("/api/households", json={"name": f"Second Home {u}"}, headers=_auth(t_m1)).status_code == 403
    assert (
        client.post(
            f"/api/households/{hh_id}/dependents",
            json={
                "full_name": "Unauthorized Dep",
                "relationship_label": "CHILD",
                "profile_type": "DEPENDENT",
                "authority_type": "PARENT_GUARDIAN",
                "acknowledge_authority": True,
            },
            headers=_auth(t_m1),
        ).status_code
        == 403
    )

    # Already-joined member cannot join a second household (409)
    r_other_owner = _register(client, f"p03_other_own_{u}@test.com", role="family", full_name="Other Owner")
    t_other_owner = r_other_owner.json()["access_token"]
    hh2_id = client.post("/api/households", json={"name": f"Other Family {u}"}, headers=_auth(t_other_owner)).json()["id"]
    tok2 = client.post(
        f"/api/households/{hh2_id}/invitations",
        json={"invited_email": None, "reusable": True},
        headers=_auth(t_other_owner),
    ).json()["invitation_token"]
    assert client.post("/api/household-invitations/accept", json={"token": tok2}, headers=_auth(t_m1)).status_code == 409

    # Owner can revoke the reusable token at any time
    assert client.post(f"/api/household-invitations/{inv_id}/revoke", headers=_auth(t_owner)).status_code == 200
    assert client.post("/api/household-invitations/accept", json={"token": open_token}, headers=_auth(t_m3)).status_code == 410
