"""Prompt 05 Comprehensive Institutional Onboarding, Verification & Staff Access Control Suite.

Covers Sections 21 (A-J) & 22 (Scenarios A-G):
- Clean CLI admin provisioning & blocked privileged public self-registration
- Restricted 'applicant' isolation & private verification document access control
- Full onboarding workflow (DRAFT -> SUBMITTED -> UNDER_REVIEW -> CLARIFICATION_REQUIRED -> APPROVED/REJECTED/WITHDRAWN)
- Clean institution provisioning without synthetic departments/capabilities/resources or fake coordinates
- Self-approval prevention & idempotent approval
- Single-use expiring email-bound SHA-256 staff invitations
- Granular hospital sub-role RBAC enforcement & last-HOSPITAL_ADMIN protection
- Doctor credential verification gate (PENDING_REVIEW blocks clinical sign-offs & assignment; VERIFIED unlocks)
- Immediate live enforcement on staff suspension/revocation & hospital suspension/restoration (REST + WS Hub)
"""
from datetime import datetime, timedelta, timezone
import hashlib
import uuid

import pytest

from app.cli import create_platform_admin
from app.db import SessionLocal
from app.events import hub
from app.models import (
    ClinicalHandover,
    Doctor,
    EmergencyCase,
    Hospital,
    HospitalDepartment,
    HospitalOnboardingApplication,
    HospitalResource,
    HospitalStaffInvitation,
    HospitalStaffMembership,
    Patient,
    ReferralRequest,
    User,
)
from app.security import create_token


def _auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _register(client, email: str, role: str = "patient", full_name: str = "Test User", **extra):
    return client.post(
        "/api/auth/register",
        json={"email": email, "password": "Password123!", "full_name": full_name, "role": role, **extra},
    )


def _provision_admin(uid: str) -> tuple[int, str]:
    with SessionLocal() as db:
        admin = create_platform_admin(
            db,
            email=f"p05_admin_{uid}@platform.gov",
            full_name="Platform Reviewer",
            password="AdminPassword123!",
        )
        return admin.id, create_token(admin)


# ==============================================================================
# Scenario A: Clean CLI Admin Provisioning & Blocked Public Self-Registration
# ==============================================================================


def test_cli_admin_provisioning_and_public_registration_boundaries(client):
    uid = uuid.uuid4().hex[:8]

    # Public registration rejects privileged roles
    for forbidden_role in ("admin", "hospital", "doctor"):
        r = client.post(
            "/api/auth/register",
            json={
                "email": f"bad_{forbidden_role}_{uid}@test.com",
                "password": "Password123!",
                "full_name": "Bad Actor",
                "role": forbidden_role,
            },
        )
        assert r.status_code == 422

    # Restricted applicant role is allowed publicly and creates NO Patient row
    r_app = _register(client, f"app_reg_{uid}@hospital.org", role="applicant", full_name="Applicant Rep")
    assert r_app.status_code == 201, r_app.text
    app_data = r_app.json()
    assert app_data["user"]["role"] == "applicant"
    assert app_data["user"]["patient_id"] is None
    assert app_data["user"]["hospital_id"] is None
    assert app_data["user"]["institutional_permissions"] == []
    t_app = app_data["access_token"]

    # Applicant holds ZERO patient/hospital/admin operational privileges
    assert client.get("/api/patient/me", headers=_auth(t_app)).status_code == 403
    assert client.get("/api/hospital/profile", headers=_auth(t_app)).status_code == 403
    assert client.get("/api/admin/onboarding-applications", headers=_auth(t_app)).status_code == 403

    # CLI admin creator validates password, rejects duplicates, creates NO Patient profile
    with SessionLocal() as db:
        with pytest.raises(ValueError):
            create_platform_admin(db, email=f"weak_{uid}@gov.in", full_name="Weak", password="short")
        admin = create_platform_admin(db, email=f"cli_admin_{uid}@gov.in", full_name="CLI Admin", password="StrongPassword123!")
        assert admin.role == "admin"
        assert db.query(Patient).filter(Patient.user_id == admin.id).first() is None
        with pytest.raises(ValueError):
            create_platform_admin(db, email=f"cli_admin_{uid}@gov.in", full_name="Dup Admin", password="StrongPassword123!")


# ==============================================================================
# Scenario B: Onboarding Lifecycle, Private Evidence, Clarification & Clean Activation
# ==============================================================================


def test_full_onboarding_approval_clarification_isolation_and_idempotency(client):
    uid = uuid.uuid4().hex[:8]
    admin_id, t_admin = _provision_admin(uid)

    # Other user & patient for private document authorization checks
    r_stranger = _register(client, f"stranger_{uid}@example.com", role="patient", full_name="Curious Patient")
    t_stranger = r_stranger.json()["access_token"]

    # 1. Unauthenticated onboarding start creates DRAFT + isolated 'applicant' account
    create_resp = client.post(
        "/api/institution-onboarding/applications",
        json={
            "institution_name": f"Sahyadri Apex Hospital {uid}",
            "legal_entity_name": f"Sahyadri Healthcare Trust {uid}",
            "hospital_type": "TERTIARY_CARE",
            "registration_number": f"REG-MH-{uid.upper()}",
            "licensing_authority": "Maharashtra Medical Council",
            "official_email": f"desk_{uid}@sahyadri.org",
            "official_phone": "+91-20-66001122",
            "address_line": "42 Wellness Road",
            "city": "Pune",
            "state": "Maharashtra",
            "postal_code": "411001",
            "country": "India",
            "applicant_full_name": "Meera Deshmukh",
            "applicant_designation": "Medical Director",
            "applicant_email": f"director_{uid}@sahyadri.org",
            "applicant_password": "DirectorPass123!",
        },
    )
    assert create_resp.status_code == 201, create_resp.text
    payload = create_resp.json()
    app_id = payload["application"]["id"]
    t_app = payload["access_token"]
    assert payload["application"]["status"] == "DRAFT"
    assert payload["application"]["lat"] is None
    assert payload["application"]["lng"] is None
    assert payload["user"]["role"] == "applicant"

    # Unverified applicant hospital MUST NOT appear in public discovery
    pub_before = client.get("/api/hospitals").json()
    assert not any(f"Sahyadri Apex Hospital {uid}" in h["name"] for h in pub_before["items"])

    # Cannot submit before uploading supporting verification documentation
    sub_empty = client.post(f"/api/institution-onboarding/applications/{app_id}/submit", headers=_auth(t_app))
    assert sub_empty.status_code == 400

    # Upload isolated institutional verification certificate
    up_doc = client.post(
        f"/api/institution-onboarding/applications/{app_id}/documents",
        data={"document_type": "REGISTRATION_CERTIFICATE", "title": "State Health Certificate"},
        files={"file": ("reg_cert.pdf", b"%PDF-1.4\nVerified Hospital Registration Certificate\n", "application/pdf")},
        headers=_auth(t_app),
    )
    assert up_doc.status_code == 201, up_doc.text
    doc_id = up_doc.json()["id"]

    # Private document authorization: stranger CANNOT view/download, applicant & admin CAN
    assert client.get(f"/api/institution-onboarding/documents/{doc_id}/download", headers=_auth(t_stranger)).status_code == 403
    assert client.get(f"/api/institution-onboarding/applications/{app_id}", headers=_auth(t_stranger)).status_code == 403
    assert client.get(f"/api/institution-onboarding/documents/{doc_id}/download", headers=_auth(t_app)).status_code == 200
    assert client.get(f"/api/institution-onboarding/documents/{doc_id}/download", headers=_auth(t_admin)).status_code == 200

    # Submit onboarding application
    sub_ok = client.post(f"/api/institution-onboarding/applications/{app_id}/submit", headers=_auth(t_app))
    assert sub_ok.status_code == 200
    assert sub_ok.json()["status"] == "SUBMITTED"

    # Non-admin applicant cannot approve self
    assert client.post(f"/api/admin/onboarding-applications/{app_id}/approve", json={}, headers=_auth(t_app)).status_code == 403

    # Admin starts review & requests clarification
    assert client.post(f"/api/admin/onboarding-applications/{app_id}/start-review", json={}, headers=_auth(t_admin)).json()["status"] == "UNDER_REVIEW"
    clar_req = client.post(
        f"/api/admin/onboarding-applications/{app_id}/request-clarification",
        json={"clarification_request_notes": "Please confirm 24/7 emergency bay operating permit."},
        headers=_auth(t_admin),
    )
    assert clar_req.status_code == 200
    assert clar_req.json()["status"] == "CLARIFICATION_REQUIRED"

    # Applicant answers clarification -> returns to SUBMITTED
    clar_ans = client.post(
        f"/api/institution-onboarding/applications/{app_id}/clarification-response",
        json={"clarification_response": "Confirmed 24/7 Level 1 Emergency Operating Permit #MH-9921."},
        headers=_auth(t_app),
    )
    assert clar_ans.status_code == 200
    assert clar_ans.json()["status"] == "SUBMITTED"

    # Self-approval guard: even if an application belonged to an admin user, self-approval is rejected (403)
    with SessionLocal() as db:
        self_app = HospitalOnboardingApplication(
            applicant_user_id=admin_id,
            legal_name="Self Conflict Hosp",
            public_name="Self Conflict Hosp",
            institution_type="GENERAL",
            registration_reference=f"SELF-{uid}",
            address="1 Self St",
            city="Pune",
            state="MH",
            postal_code="411001",
            phone="+91-000",
            official_email=f"self_{uid}@hosp.org",
            representative_name="Admin",
            representative_designation="Admin",
            representative_contact="+91-000",
            application_status="SUBMITTED",
        )
        db.add(self_app)
        db.commit()
        self_app_id = self_app.id
    assert client.post(f"/api/admin/onboarding-applications/{self_app_id}/approve", json={}, headers=_auth(t_admin)).status_code == 403

    # Admin approves application -> Hospital provisioned clean, applicant promoted to HOSPITAL_ADMIN
    app_resp = client.post(
        f"/api/admin/onboarding-applications/{app_id}/approve",
        json={"notes": "All institutional credentials verified."},
        headers=_auth(t_admin),
    )
    assert app_resp.status_code == 200, app_resp.text
    hosp = app_resp.json()["hospital"]
    hosp_id = hosp["id"]
    assert hosp["status"] == "VERIFIED"
    assert hosp["operational_status"] == "ACTIVE"
    assert hosp["lat"] is None
    assert hosp["department_count"] == 0
    assert hosp["capability_count"] == 0

    # Idempotent repeat approve returns same Hospital without creating duplicates
    dup_app = client.post(f"/api/admin/onboarding-applications/{app_id}/approve", json={}, headers=_auth(t_admin))
    assert dup_app.status_code == 200
    assert dup_app.json()["hospital"]["id"] == hosp_id

    # Now appears in public hospital registry
    pub_after = client.get("/api/hospitals?limit=100").json()
    assert any(h["id"] == hosp_id for h in pub_after["items"])
    assert client.get(f"/api/hospitals/{hosp_id}").status_code == 200

    # Applicant signs in with refreshed institutional session -> role='hospital', staff_role='HOSPITAL_ADMIN'
    login_resp = client.post(
        "/api/auth/login",
        json={"email": f"director_{uid}@sahyadri.org", "password": "DirectorPass123!"},
    )
    assert login_resp.status_code == 200
    assert login_resp.json()["user"]["role"] == "hospital"
    assert login_resp.json()["user"]["staff_role"] == "HOSPITAL_ADMIN"
    assert login_resp.json()["user"]["hospital_id"] == hosp_id


def test_onboarding_rejection_and_withdrawal_lifecycle(client):
    uid = uuid.uuid4().hex[:8]
    _, t_admin = _provision_admin(uid)

    # Create two drafts: one rejected, one withdrawn
    r1 = client.post(
        "/api/institution-onboarding/applications",
        json={
            "institution_name": f"Reject Clinic {uid}",
            "hospital_type": "COMMUNITY",
            "registration_number": f"REJ-{uid}",
            "licensing_authority": "Local Council",
            "official_email": f"rej_{uid}@clinic.org",
            "official_phone": "+91-11-11111111",
            "address_line": "10 Oak Rd",
            "city": "Nashik",
            "state": "Maharashtra",
            "postal_code": "422001",
            "applicant_full_name": "Ramesh Clinic",
            "applicant_designation": "Owner",
            "applicant_email": f"owner_rej_{uid}@clinic.org",
            "applicant_password": "Password123!",
        },
    ).json()
    app1_id, t_owner1 = r1["application"]["id"], r1["access_token"]
    client.post(
        f"/api/institution-onboarding/applications/{app1_id}/documents",
        data={"document_type": "FACILITY_PROOF", "title": "Lease"},
        files={"file": ("lease.txt", b"Facility lease proof", "text/plain")},
        headers=_auth(t_owner1),
    )
    client.post(f"/api/institution-onboarding/applications/{app1_id}/submit", headers=_auth(t_owner1))
    rej = client.post(
        f"/api/admin/onboarding-applications/{app1_id}/reject",
        json={"rejection_reason": "Missing clinical establishment license."},
        headers=_auth(t_admin),
    )
    assert rej.status_code == 200
    assert rej.json()["status"] == "REJECTED"

    # Withdraw second draft
    w = client.post(
        "/api/institution-onboarding/applications",
        json={
            "institution_name": f"Withdraw Clinic {uid}",
            "hospital_type": "COMMUNITY",
            "registration_number": f"WDR-{uid}",
            "licensing_authority": "Local Council",
            "official_email": f"wdr_{uid}@clinic.org",
            "official_phone": "+91-11-22222222",
            "address_line": "12 Oak Rd",
            "city": "Nashik",
            "state": "Maharashtra",
            "postal_code": "422001",
            "applicant_designation": "Director",
        },
        headers=_auth(t_owner1),
    ).json()
    app2_id = w["application"]["id"]
    wd = client.post(
        f"/api/institution-onboarding/applications/{app2_id}/withdraw",
        json={"reason": "Duplicate submission"},
        headers=_auth(t_owner1),
    )
    assert wd.status_code == 200
    assert wd.json()["status"] == "WITHDRAWN"


# ==============================================================================
# Scenarios C, D, E, F, G: Staff Invitations, Sub-Roles, Doctor Gate & Suspensions
# ==============================================================================


def _bootstrap_verified_hospital(client, uid: str) -> tuple[int, str, int, str]:
    """Creates a clean verified Hospital + HOSPITAL_ADMIN via real onboarding APIs."""
    _, t_admin = _provision_admin(uid)
    cr = client.post(
        "/api/institution-onboarding/applications",
        json={
            "institution_name": f"Ruby Care Center {uid}",
            "hospital_type": "TRAUMA_CENTER",
            "registration_number": f"RUBY-{uid.upper()}",
            "licensing_authority": "State Board",
            "official_email": f"ruby_{uid}@ruby.org",
            "official_phone": "+91-20-90001000",
            "address_line": "88 Sassoon Road",
            "city": "Pune",
            "state": "Maharashtra",
            "postal_code": "411001",
            "applicant_full_name": "Hospital Admin One",
            "applicant_designation": "CEO",
            "applicant_email": f"hadmin_{uid}@ruby.org",
            "applicant_password": "Password123!",
        },
    ).json()
    app_id, t_h = cr["application"]["id"], cr["access_token"]
    client.post(
        f"/api/institution-onboarding/applications/{app_id}/documents",
        data={"document_type": "CLINICAL_LICENSE", "title": "License"},
        files={"file": ("license.pdf", b"%PDF-1.4\nClinical License", "application/pdf")},
        headers=_auth(t_h),
    )
    client.post(f"/api/institution-onboarding/applications/{app_id}/submit", headers=_auth(t_h))
    app_res = client.post(f"/api/admin/onboarding-applications/{app_id}/approve", json={}, headers=_auth(t_admin)).json()
    t_hadmin = client.post(
        "/api/auth/login",
        json={"email": f"hadmin_{uid}@ruby.org", "password": "Password123!"},
    ).json()["access_token"]
    return app_res["hospital"]["id"], t_hadmin, cr["user"]["id"], t_admin


def test_staff_invitations_subrole_rbac_doctor_gate_and_revocations(client):
    uid = uuid.uuid4().hex[:8]
    hosp_id, t_hadmin, hadmin_uid, t_admin = _bootstrap_verified_hospital(client, uid)

    # 1. Hospital Admin sets up 1 department and 1 resource (zero synthetic defaults existed)
    dept = client.post(
        "/api/hospital/departments",
        json={"department_name": "Trauma ICU", "department_code": "TICU"},
        headers=_auth(t_hadmin),
    )
    assert dept.status_code == 201
    dept_id = dept.json()["id"]

    with SessionLocal() as db:
        res = HospitalResource(
            hospital_id=hosp_id,
            department_id=dept_id,
            resource_type="ICU_BED",
            total=10,
            available=0,
            staffed_capacity=0,
            operational_status="FUNCTIONAL",
        )
        db.add(res)
        db.commit()
        res_id = res.id

    # 2. Invite sub-roles: RESOURCE_MANAGER, EMERGENCY_COORDINATOR, RECEPTIONIST, DOCTOR
    invites = {}
    for role_name, email_prefix in (
        ("RESOURCE_MANAGER", "resmgr"),
        ("EMERGENCY_COORDINATOR", "coord"),
        ("RECEPTIONIST", "recep"),
        ("DOCTOR", "doc"),
    ):
        inv = client.post(
            "/api/hospital/staff/invitations",
            json={
                "email": f"{email_prefix}_{uid}@ruby.org",
                "invited_full_name": f"{role_name} Staff",
                "staff_role": role_name,
                "department_id": dept_id,
            },
            headers=_auth(t_hadmin),
        )
        assert inv.status_code == 201, inv.text
        inv_json = inv.json()
        assert "token_hash" not in inv_json["invitation"]
        invites[role_name] = inv_json

    # List endpoint must NOT leak tokens or token_hash
    listed_invs = client.get("/api/hospital/staff/invitations", headers=_auth(t_hadmin)).json()
    assert len(listed_invs) == 4
    assert all("token_hash" not in i and "invitation_token" not in i for i in listed_invs)

    # Security checks on invitation token acceptance:
    # (a) Wrong authenticated email cannot accept someone else's token
    r_other = _register(client, f"wrong_email_{uid}@test.com", role="patient", full_name="Other")
    assert client.post(
        "/api/hospital/staff/invitations/accept",
        json={"token": invites["RECEPTIONIST"]["invitation_token"]},
        headers=_auth(r_other.json()["access_token"]),
    ).status_code == 403

    # (b) Accept all 4 legitimately
    tokens = {}
    member_ids = {}
    user_ids = {}
    for role_name in ("RESOURCE_MANAGER", "EMERGENCY_COORDINATOR", "RECEPTIONIST", "DOCTOR"):
        acc = client.post(
            "/api/hospital/staff/invitations/accept",
            json={
                "token": invites[role_name]["invitation_token"],
                "password": "StaffPassword123!",
                "specialty": "Critical Care" if role_name == "DOCTOR" else None,
                "qualification": "MD, DM" if role_name == "DOCTOR" else None,
            },
        )
        assert acc.status_code == 200, acc.text
        tokens[role_name] = acc.json()["access_token"]
        member_ids[role_name] = acc.json()["membership"]["id"]
        user_ids[role_name] = acc.json()["user"]["id"]

    # (c) Single-use token replay MUST be rejected (409)
    assert client.post(
        "/api/hospital/staff/invitations/accept",
        json={"token": invites["RECEPTIONIST"]["invitation_token"], "password": "StaffPassword123!"},
    ).status_code == 409

    # (d) Expired & revoked tokens MUST fail
    exp_inv = client.post(
        "/api/hospital/staff/invitations",
        json={"email": f"expired_{uid}@ruby.org", "invited_full_name": "Expired", "staff_role": "RECEPTIONIST"},
        headers=_auth(t_hadmin),
    ).json()
    with SessionLocal() as db:
        row = db.get(HospitalStaffInvitation, exp_inv["invitation"]["id"])
        row.expires_at = datetime.now(timezone.utc) - timedelta(hours=1)
        db.commit()
    assert client.post(
        "/api/hospital/staff/invitations/accept",
        json={"token": exp_inv["invitation_token"], "password": "Password123!"},
    ).status_code == 410

    rev_inv = client.post(
        "/api/hospital/staff/invitations",
        json={"email": f"revoked_{uid}@ruby.org", "invited_full_name": "Revoked", "staff_role": "RECEPTIONIST"},
        headers=_auth(t_hadmin),
    ).json()
    assert client.post(f"/api/hospital/staff/invitations/{rev_inv['invitation']['id']}/revoke", headers=_auth(t_hadmin)).status_code == 200
    assert client.post(
        "/api/hospital/staff/invitations/accept",
        json={"token": rev_inv["invitation_token"], "password": "Password123!"},
    ).status_code == 409

    # 3. Granular sub-role permissions enforcement:
    # - HOSPITAL_ADMIN can manage staff/depts, CANNOT attest resources or approve handovers
    assert client.post(f"/api/hospital/resources/{res_id}/attest", json={"staffed_capacity": 8}, headers=_auth(t_hadmin)).status_code == 403
    # - RESOURCE_MANAGER can attest resources (now usable capacity = 8), CANNOT invite staff or access queue
    att = client.post(
        f"/api/hospital/resources/{res_id}/attest",
        json={"staffed_capacity": 8, "occupied_count": 0, "maintenance_count": 0, "operational_status": "FUNCTIONAL"},
        headers=_auth(tokens["RESOURCE_MANAGER"]),
    )
    assert att.status_code == 200
    assert client.get("/api/hospital/staff", headers=_auth(tokens["RESOURCE_MANAGER"])).status_code == 403
    assert client.get("/api/hospital/queue", headers=_auth(tokens["RESOURCE_MANAGER"])).status_code == 403
    # - RECEPTIONIST can inspect queue, CANNOT attest resources or accept referrals
    assert client.get("/api/hospital/queue", headers=_auth(tokens["RECEPTIONIST"])).status_code == 200
    assert client.post(f"/api/hospital/resources/{res_id}/attest", json={"staffed_capacity": 5}, headers=_auth(tokens["RECEPTIONIST"])).status_code == 403
    # - EMERGENCY_COORDINATOR can read referrals, CANNOT invite staff or attest resources
    assert client.get("/api/hospital/referrals/incoming", headers=_auth(tokens["EMERGENCY_COORDINATOR"])).status_code == 200
    assert client.post(f"/api/hospital/resources/{res_id}/attest", json={"staffed_capacity": 5}, headers=_auth(tokens["EMERGENCY_COORDINATOR"])).status_code == 403
    assert client.get("/api/hospital/staff", headers=_auth(tokens["EMERGENCY_COORDINATOR"])).status_code == 403

    # 4. Doctor Clinical Credential Gate (Scenario E):
    # Provision patient case, referral acceptance, and draft clinical handover
    r_pat = _register(client, f"p05_pat_{uid}@example.com", role="patient", full_name="Emergency Victim")
    t_pat = r_pat.json()["access_token"]
    pat_id = r_pat.json()["user"]["patient_id"]
    with SessionLocal() as db:
        doc_row = db.query(Doctor).filter(Doctor.user_id == user_ids["DOCTOR"]).first()
        assert doc_row.credential_status == "PENDING_REVIEW"
        doc_id = doc_row.id

        case = EmergencyCase(
            patient_id=pat_id,
            emergency_type="trauma",
            symptoms="Severe fracture",
            lat=18.52,
            lng=73.85,
            status="REFERRAL_IN_PROGRESS",
        )
        db.add(case)
        db.flush()
        ref = ReferralRequest(
            emergency_case_id=case.id,
            hospital_id=hosp_id,
            request_reference=f"REF-P05-{uid}",
            status="SENT",
            requested_resource_type="ICU_BED",
            response_deadline=datetime.now(timezone.utc) + timedelta(minutes=30),
        )
        db.add(ref)
        db.flush()
        handover = ClinicalHandover(
            emergency_case_id=case.id,
            version=1,
            status="PENDING_REVIEW",
            handover_data={"non_diagnostic_disclaimer": "Not diagnostic"},
            is_current_approved=False,
        )
        db.add(handover)
        db.commit()
        case_id, ref_id, handover_id = case.id, ref.id, handover.id

    # Coordinator accepts referral
    assert client.post(f"/api/hospital/referrals/{ref_id}/accept", json={"notes": "Ready"}, headers=_auth(tokens["EMERGENCY_COORDINATOR"])).status_code == 200

    # Doctor with PENDING_REVIEW credentials CANNOT appear in verified /api/doctors, CANNOT be assigned, CANNOT approve handover!
    verified_docs = client.get("/api/doctors", headers=_auth(tokens["EMERGENCY_COORDINATOR"])).json()
    assert not any(d["id"] == doc_id for d in verified_docs)
    assert client.post("/api/doctor/assign", json={"case_id": case_id, "doctor_id": doc_id}, headers=_auth(tokens["EMERGENCY_COORDINATOR"])).status_code == 409
    assert client.post(
        f"/api/emergency/{case_id}/handover/{handover_id}/approve",
        json={"approval_notes": "Attempt before verification"},
        headers=_auth(tokens["DOCTOR"]),
    ).status_code == 403

    # Hospital Admin CANNOT approve clinical handover
    assert client.post(
        f"/api/emergency/{case_id}/handover/{handover_id}/approve",
        json={"approval_notes": "Admin attempt"},
        headers=_auth(t_hadmin),
    ).status_code == 403

    # Doctor submits credentials -> Platform Admin verifies -> NOW doctor assignment & clinical approval succeed!
    cred_sub = client.post(
        "/api/doctor/credentials",
        data={
            "medical_registration_number": f"MMC-{uid.upper()}",
            "issuing_council_or_authority": "Maharashtra Medical Council",
            "specialty": "Critical Care",
            "qualification": "MD, FNB",
        },
        files={"file": ("med_license.pdf", b"%PDF-1.4\nDoctor Registration", "application/pdf")},
        headers=_auth(tokens["DOCTOR"]),
    )
    assert cred_sub.status_code == 201
    cred_id = cred_sub.json()["id"]

    assert client.post(f"/api/admin/doctor-credentials/{cred_id}/verify", json={"review_notes": "Verified"}, headers=_auth(t_admin)).status_code == 200

    assert client.post("/api/doctor/assign", json={"case_id": case_id, "doctor_id": doc_id}, headers=_auth(tokens["EMERGENCY_COORDINATOR"])).status_code == 200
    assert client.post(
        f"/api/emergency/{case_id}/handover/{handover_id}/approve",
        json={"approval_notes": "Clinically verified after license approval"},
        headers=_auth(tokens["DOCTOR"]),
    ).status_code == 200

    # Receptionist CAN confirm physical patient arrival
    assert client.post(f"/api/hospital/cases/{case_id}/arrival", headers=_auth(tokens["RECEPTIONIST"])).status_code == 200

    # 5. Staff Suspension, Restoration, Last-Admin Guard & Revocation (Scenario F)
    # Last HOSPITAL_ADMIN cannot be suspended, demoted, or revoked
    staff_rows = client.get("/api/hospital/staff", headers=_auth(t_hadmin)).json()
    hadmin_mem = next(m for m in staff_rows if m["user_id"] == hadmin_uid)
    assert client.post(f"/api/hospital/staff/{hadmin_mem['id']}/suspend", json={"reason": "Test"}, headers=_auth(t_hadmin)).status_code == 409
    assert client.patch(f"/api/hospital/staff/{hadmin_mem['id']}/role", json={"staff_role": "RECEPTIONIST"}, headers=_auth(t_hadmin)).status_code == 409
    assert client.post(f"/api/hospital/staff/{hadmin_mem['id']}/revoke", json={"reason": "Test"}, headers=_auth(t_hadmin)).status_code == 409

    # Suspend RECEPTIONIST -> immediately blocked on REST & WebSocket Hub visibility despite valid JWT
    assert client.post(
        f"/api/hospital/staff/{member_ids['RECEPTIONIST']}/suspend",
        json={"reason": "Shift audit"},
        headers=_auth(t_hadmin),
    ).status_code == 200
    assert client.get("/api/hospital/queue", headers=_auth(tokens["RECEPTIONIST"])).status_code == 403
    assert hub._visible(
        {"user_id": user_ids["RECEPTIONIST"], "role": "hospital", "hospital_id": hosp_id},
        {"hospital_id": hosp_id, "case_id": case_id},
    ) is False

    # Restore RECEPTIONIST -> restored cleanly
    assert client.post(f"/api/hospital/staff/{member_ids['RECEPTIONIST']}/restore", headers=_auth(t_hadmin)).status_code == 200
    assert client.get("/api/hospital/queue", headers=_auth(tokens["RECEPTIONIST"])).status_code == 200

    # Revoke EMERGENCY_COORDINATOR -> permanent block (cannot restore revoked)
    assert client.post(
        f"/api/hospital/staff/{member_ids['EMERGENCY_COORDINATOR']}/revoke",
        json={"reason": "Left hospital"},
        headers=_auth(t_hadmin),
    ).status_code == 200
    assert client.get("/api/hospital/referrals/incoming", headers=_auth(tokens["EMERGENCY_COORDINATOR"])).status_code == 403
    assert client.post(f"/api/hospital/staff/{member_ids['EMERGENCY_COORDINATOR']}/restore", headers=_auth(t_hadmin)).status_code == 409

    # 6. Institution Suspension & Restoration (Scenario G)
    assert client.post(
        f"/api/admin/hospitals/{hosp_id}/suspend",
        json={"reason": "Compliance inspection"},
        headers=_auth(t_admin),
    ).status_code == 200

    # Suspended hospital hidden from public discovery & blocked from operations & clinical approvals & WS
    assert not any(h["id"] == hosp_id for h in client.get("/api/hospitals").json()["items"])
    assert client.get(f"/api/hospitals/{hosp_id}").status_code == 404
    assert client.get("/api/hospital/queue", headers=_auth(tokens["RECEPTIONIST"])).status_code == 403
    assert client.get("/api/doctor/cases", headers=_auth(tokens["DOCTOR"])).status_code == 403
    assert hub._visible(
        {"user_id": user_ids["RECEPTIONIST"], "role": "hospital", "hospital_id": hosp_id},
        {"hospital_id": hosp_id, "case_id": case_id},
    ) is False

    # Admin restores hospital -> back online & visible publicly
    assert client.post(
        f"/api/admin/hospitals/{hosp_id}/restore",
        json={"notes": "Compliance cleared"},
        headers=_auth(t_admin),
    ).status_code == 200
    assert any(h["id"] == hosp_id for h in client.get("/api/hospitals?limit=100").json()["items"])
    assert client.get(f"/api/hospitals/{hosp_id}").status_code == 200
    assert client.get("/api/hospital/queue", headers=_auth(tokens["RECEPTIONIST"])).status_code == 200
    assert client.get("/api/doctor/cases", headers=_auth(tokens["DOCTOR"])).status_code == 200

    # Immutable audit trail preserved
    audit_events = client.get("/api/hospital/staff/audit-log", headers=_auth(t_hadmin)).json()
    event_types = {ev["event_type"] for ev in audit_events}
    assert "HOSPITAL_VERIFIED" in event_types
    assert "STAFF_INVITATION_CREATED" in event_types
    assert "STAFF_SUSPENDED" in event_types
    assert "STAFF_REVOKED" in event_types
    assert "HOSPITAL_SUSPENDED" in event_types
    assert "HOSPITAL_RESTORED" in event_types
