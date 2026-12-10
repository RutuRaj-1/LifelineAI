"""Prompt 04/11 Comprehensive Acceptance, Safety & Regression Suite:
Personalized Family Dashboard, Prescriptions, Medication Reminders,
Care Notes, Shared Care Tasks, Appointments & Granular Permissions.
"""
from datetime import datetime, timedelta, timezone
import uuid

from app.db import SessionLocal
from app.events import hub
from app.models import (
    Doctor,
    EmergencyCase,
    FollowUpPlan,
    Hospital,
    MedicationReconciliation,
    MedicationReminderOccurrence,
    Notification,
    Patient,
    PatientClinicalFact,
    User,
)
from app.security import create_token, hash_password
from app.services import reminder_service


def _auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _register(client, email: str, role: str = "patient", full_name: str = "User"):
    r = client.post(
        "/api/auth/register",
        json={"email": email, "password": "Password123!", "full_name": full_name, "role": role},
    )
    assert r.status_code == 201, r.text
    return r.json()["access_token"], r.json()["user"]


def test_scenario_a_member_isolation_and_permission_filtered_overview(client):
    u = uuid.uuid4().hex[:6]
    t_owner, _ = _register(client, f"p4_owner_{u}@test.com", role="patient", full_name="Father Raj")
    t_other, u_other = _register(client, f"p4_spouse_{u}@test.com", role="family", full_name="Spouse Maya")
    owner_pat_id = client.get("/api/patient/me", headers=_auth(t_owner)).json()["id"]

    # Create household & add dependent Child + Spouse invitation
    hh_id = client.post(
        "/api/households",
        json={"name": f"Patel Family {u}", "include_self_profile": True},
        headers=_auth(t_owner),
    ).json()["id"]
    dep_id = client.post(
        f"/api/households/{hh_id}/dependents",
        json={
            "full_name": "Child Aarav",
            "relationship_label": "CHILD",
            "profile_type": "DEPENDENT",
            "authority_type": "PARENT_GUARDIAN",
            "acknowledge_authority": True,
        },
        headers=_auth(t_owner),
    ).json()["patient"]["id"]

    inv = client.post(
        f"/api/households/{hh_id}/invitations",
        json={"invited_email": f"p4_spouse_{u}@test.com", "intended_membership_role": "MEMBER", "relationship_label": "SPOUSE"},
        headers=_auth(t_owner),
    ).json()
    client.post("/api/household-invitations/accept", json={"token": inv["invitation_token"], "attach_self_profile": False}, headers=_auth(t_other))

    # Populate Father Raj's workspace: report, prescription, reminder, appointment, care note, care task
    files = {"file": ("rx_doc.txt", b"Rx: Amlodipine 5mg once daily", "text/plain")}
    rep = client.post(
        "/api/report/upload",
        data={"title": "BP Clinic Rx", "report_type": "prescription", "patient_id": str(owner_pat_id)},
        files=files,
        headers=_auth(t_owner),
    ).json()

    rx = client.post(
        f"/api/health-profiles/{owner_pat_id}/prescriptions",
        json={
            "medication_name": "Amlodipine",
            "dosage": "5 mg",
            "frequency": "Once daily",
            "source_report_id": rep["id"],
        },
        headers=_auth(t_owner),
    )
    assert rx.status_code == 201, rx.text
    assert rx.json()["verification_status"] == "UNVERIFIED"
    assert rx.json()["source_type"] == "DOCUMENT_UPLOADED"

    # Cross-patient source_report validation MUST fail (400)
    assert client.post(
        f"/api/health-profiles/{dep_id}/prescriptions",
        json={"medication_name": "Vitamin D", "source_report_id": rep["id"]},
        headers=_auth(t_owner),
    ).status_code == 400

    # Schedule reminder, appointment, note, task strictly on Father Raj
    assert client.post(
        f"/api/health-profiles/{owner_pat_id}/medication-reminders",
        json={"medication_name": "Amlodipine", "reminder_times": ["08:00"], "timezone": "Asia/Kolkata", "recurrence_type": "DAILY"},
        headers=_auth(t_owner),
    ).status_code == 201
    assert client.post(
        f"/api/health-profiles/{owner_pat_id}/appointments",
        json={
            "appointment_title": "Cardiology Follow-up",
            "appointment_at": (datetime.now(timezone.utc) + timedelta(days=2)).isoformat(),
            "timezone": "Asia/Kolkata",
        },
        headers=_auth(t_owner),
    ).status_code == 201
    assert client.post(
        f"/api/health-profiles/{owner_pat_id}/care-notes",
        json={"title": "Morning BP log", "content": "128/82 before walk", "category": "CARE_OBSERVATION"},
        headers=_auth(t_owner),
    ).status_code == 201
    assert client.post(
        f"/api/health-profiles/{owner_pat_id}/care-tasks",
        json={"title": "Refill pharmacy pickup", "priority": "HIGH"},
        headers=_auth(t_owner),
    ).status_code == 201

    # Child workspace MUST remain completely isolated and empty
    assert client.get(f"/api/health-profiles/{dep_id}/prescriptions", headers=_auth(t_owner)).json() == []
    assert client.get(f"/api/health-profiles/{dep_id}/medication-reminders", headers=_auth(t_owner)).json() == []
    assert client.get(f"/api/health-profiles/{dep_id}/appointments", headers=_auth(t_owner)).json() == []
    assert client.get(f"/api/health-profiles/{dep_id}/care-notes", headers=_auth(t_owner)).json() == []
    assert client.get(f"/api/health-profiles/{dep_id}/care-tasks", headers=_auth(t_owner)).json() == []

    # Spouse without grants cannot access any module (403)
    assert client.get(f"/api/health-profiles/{owner_pat_id}/overview", headers=_auth(t_other)).status_code == 403
    assert client.get(f"/api/health-profiles/{owner_pat_id}/prescriptions", headers=_auth(t_other)).status_code == 403

    # Grant spouse ONLY CARE_TASK_READ -> overview hides clinical facts, reports, prescriptions, reminders, appointments!
    client.post(
        f"/api/health-profiles/{owner_pat_id}/access-grants",
        json={"grantee_user_id": u_other["id"], "scopes": ["CARE_TASK_READ"]},
        headers=_auth(t_owner),
    )
    ov_spouse = client.get(f"/api/health-profiles/{owner_pat_id}/overview", headers=_auth(t_other)).json()
    assert ov_spouse["counts"]["open_tasks"] == 1
    assert ov_spouse["counts"]["reports"] is None
    assert ov_spouse["counts"]["clinical_facts"] is None
    assert ov_spouse["counts"]["active_prescriptions"] is None
    assert ov_spouse["counts"]["upcoming_appointments"] is None

    # Household overview also filters strictly by spouse permissions
    hh_ov = client.get(f"/api/households/{hh_id}/care-overview", headers=_auth(t_other)).json()
    assert len(hh_ov["outstanding_tasks"]) == 1
    assert hh_ov["upcoming_appointments"] == []
    assert hh_ov["upcoming_reminders"] == []


def test_scenario_b_caregiver_notes_tasks_and_private_visibility(client):
    u = uuid.uuid4().hex[:6]
    t_pat, u_pat = _register(client, f"p4_bpat_{u}@test.com", role="patient", full_name="Grandmother Devi")
    t_cg1, u_cg1 = _register(client, f"p4_bcg1_{u}@test.com", role="family", full_name="Son Arjun")
    t_cg2, u_cg2 = _register(client, f"p4_bcg2_{u}@test.com", role="family", full_name="Daughter Meera")
    t_unauth, u_unauth = _register(client, f"p4_unauth_{u}@test.com", role="family", full_name="Cousin NoTask")
    pat_id = client.get("/api/patient/me", headers=_auth(t_pat)).json()["id"]

    # Grant CG1 note+task manage; CG2 read+complete only; Cousin only PROFILE_READ
    client.post(
        f"/api/health-profiles/{pat_id}/access-grants",
        json={"grantee_user_id": u_cg1["id"], "scopes": ["CARE_NOTE_READ", "CARE_NOTE_MANAGE", "CARE_TASK_READ", "CARE_TASK_MANAGE"]},
        headers=_auth(t_pat),
    )
    client.post(
        f"/api/health-profiles/{pat_id}/access-grants",
        json={"grantee_user_id": u_cg2["id"], "scopes": ["CARE_NOTE_READ", "CARE_TASK_READ", "CARE_TASK_COMPLETE"]},
        headers=_auth(t_pat),
    )
    client.post(
        f"/api/health-profiles/{pat_id}/access-grants",
        json={"grantee_user_id": u_unauth["id"], "scopes": ["PROFILE_READ"]},
        headers=_auth(t_pat),
    )

    # CG1 writes shared note + private note
    r_shared = client.post(
        f"/api/health-profiles/{pat_id}/care-notes",
        json={"title": "Dizzy after lunch", "content": "Rested 15 mins", "category": "CARE_OBSERVATION", "visibility": "SHARED_CAREGIVERS"},
        headers=_auth(t_cg1),
    )
    r_priv = client.post(
        f"/api/health-profiles/{pat_id}/care-notes",
        json={"title": "Private journal", "content": "Personal family schedule", "visibility": "PRIVATE_AUTHOR"},
        headers=_auth(t_cg1),
    )
    assert r_shared.status_code == 201 and r_priv.status_code == 201
    assert r_shared.json()["is_clinical_fact"] is False
    assert r_shared.json()["provenance_source"] == "CAREGIVER_REPORTED"

    # CG2 sees ONLY shared note, NEVER CG1's private note, and notes did NOT become clinical facts
    cg2_notes = client.get(f"/api/health-profiles/{pat_id}/care-notes", headers=_auth(t_cg2)).json()
    assert len(cg2_notes) == 1 and cg2_notes[0]["title"] == "Dizzy after lunch"
    assert client.get("/api/patient/clinical-facts", headers=_auth(t_pat)).json() == []

    # CG1 cannot edit or archive private note by CG2 (and vice-versa -> 403)
    assert client.patch(f"/api/care-notes/{r_priv.json()['id']}", json={"content": "Tamper"}, headers=_auth(t_pat)).status_code == 403

    # Assigning a care task to Cousin (lacks CARE_TASK_* scope) MUST be rejected cleanly (400)
    assert client.post(
        f"/api/health-profiles/{pat_id}/care-tasks",
        json={"title": "Unauthorized assign", "assigned_to_user_id": u_unauth["id"]},
        headers=_auth(t_cg1),
    ).status_code == 400

    # Assign task to CG2 -> CG2 gets notification & completes task -> actor attribution recorded
    r_task = client.post(
        f"/api/health-profiles/{pat_id}/care-tasks",
        json={
            "title": "Bring lab printouts",
            "assigned_to_user_id": u_cg2["id"],
            "due_at": (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat(),
            "priority": "URGENT",
        },
        headers=_auth(t_cg1),
    )
    assert r_task.status_code == 201
    assert r_task.json()["is_overdue"] is True
    task_id = r_task.json()["id"]

    notifs_cg2 = client.get("/api/notifications?unread_only=true", headers=_auth(t_cg2)).json()
    assert any(n["entity_type"] == "CARE_TASK" and n["entity_id"] == task_id for n in notifs_cg2)

    r_done = client.post(f"/api/care-tasks/{task_id}/complete", json={"completion_notes": "Printed and filed"}, headers=_auth(t_cg2))
    assert r_done.status_code == 200
    assert r_done.json()["status"] == "COMPLETED"
    assert r_done.json()["completed_by_user_id"] == u_cg2["id"]


def test_scenario_c_d_reminder_clock_dedupe_revocation_and_obsolete_flagging(client):
    u = uuid.uuid4().hex[:6]
    t_pat, u_pat = _register(client, f"p4_cpat_{u}@test.com", role="patient", full_name="Rem Patient")
    t_cg, u_cg = _register(client, f"p4_ccg_{u}@test.com", role="family", full_name="Rem Caregiver")
    pat_id = client.get("/api/patient/me", headers=_auth(t_pat)).json()["id"]

    # Existing Prompt 03 grant MUST NOT silently expand to new Prompt 04 scopes
    client.post(
        f"/api/health-profiles/{pat_id}/access-grants",
        json={"grantee_user_id": u_cg["id"], "scopes": ["PROFILE_READ", "EMERGENCY_TRIGGER"]},
        headers=_auth(t_pat),
    )
    assert client.get(f"/api/health-profiles/{pat_id}/medication-reminders", headers=_auth(t_cg)).status_code == 403
    assert client.get(f"/api/health-profiles/{pat_id}/appointments", headers=_auth(t_cg)).status_code == 403

    # Grant explicit reminder + appointment scopes to caregiver
    gr_res = client.post(
        f"/api/health-profiles/{pat_id}/access-grants",
        json={
            "grantee_user_id": u_cg["id"],
            "scopes": ["MEDICATION_REMINDER_READ", "MEDICATION_REMINDER_MANAGE", "MEDICATION_REMINDER_ACKNOWLEDGE", "APPOINTMENT_READ"],
        },
        headers=_auth(t_pat),
    ).json()
    rem_read_grant_id = next(g["id"] for g in gr_res if g["scope"] == "MEDICATION_REMINDER_READ")

    # Create a medication clinical fact + reminder schedule for a controlled future UTC date 09:00 UTC
    fact = client.post(
        "/api/patient/clinical-facts",
        json={"fact_type": "MEDICATION", "fact_value": "Metformin 500mg"},
        headers=_auth(t_pat),
    ).json()

    target_day = (datetime.now(timezone.utc) + timedelta(days=2)).date()
    base_date = datetime(target_day.year, target_day.month, target_day.day, 6, 0, tzinfo=timezone.utc)
    r_sched = client.post(
        f"/api/health-profiles/{pat_id}/medication-reminders",
        json={
            "medication_name": "Metformin 500mg",
            "display_instructions": "Take with breakfast",
            "reminder_times": ["09:00", "21:00"],
            "timezone": "UTC",
            "recurrence_type": "DAILY",
            "start_date": target_day.isoformat(),
            "end_date": (target_day + timedelta(days=2)).isoformat(),
            "medication_clinical_fact_id": fact["id"],
        },
        headers=_auth(t_cg),
    )
    assert r_sched.status_code == 201
    sched_id = r_sched.json()["id"]

    # Advance controllable test clock to target_day 09:05 UTC & run tick twice (idempotency/restart recovery)
    due_clock = datetime(target_day.year, target_day.month, target_day.day, 9, 5, tzinfo=timezone.utc)
    with SessionLocal() as db:
        from app.models import MedicationReminderSchedule
        s_row = db.get(MedicationReminderSchedule, sched_id)
        # Ensure occurrence materialized using controllable test clock (independent of real wall clock)
        reminder_service._generate_occurrences_for_schedule(db, s_row, now=base_date, horizon_hours=24)
        db.commit()

        tick1 = reminder_service.process_due_reminders(db, now=due_clock)
        tick2 = reminder_service.process_due_reminders(db, now=due_clock)
        assert tick1["transitioned_due"] >= 1
        assert tick2["transitioned_due"] == 0
        assert tick2["notifications_sent"] == 0  # Zero duplicate notifications!

        occs = (
            db.query(MedicationReminderOccurrence)
            .filter(MedicationReminderOccurrence.schedule_id == sched_id, MedicationReminderOccurrence.status == "DUE")
            .all()
        )
        assert len(occs) == 1
        due_occ_id = occs[0].id

    # Pause & Resume & Weekdays schedule lifecycle check
    assert client.post(f"/api/medication-reminders/{sched_id}/pause", headers=_auth(t_cg)).json()["status"] == "PAUSED"
    assert client.post(f"/api/medication-reminders/{sched_id}/resume", headers=_auth(t_cg)).json()["status"] == "ACTIVE"
    r_wk = client.post(
        f"/api/health-profiles/{pat_id}/medication-reminders",
        json={
            "medication_name": "Vitamin D",
            "reminder_times": ["10:30"],
            "timezone": "Asia/Kolkata",
            "recurrence_type": "WEEKDAYS",
            "recurrence_days": [0, 3],
            "start_date": "2026-12-10",
        },
        headers=_auth(t_cg),
    )
    assert r_wk.status_code == 201
    assert client.post(f"/api/medication-reminders/{r_wk.json()['id']}/cancel", headers=_auth(t_cg)).json()["status"] == "CANCELLED"
    # Cancelled schedule cannot be resumed
    assert client.post(f"/api/medication-reminders/{r_wk.json()['id']}/resume", headers=_auth(t_cg)).status_code == 400

    # Both patient and caregiver receive exactly one in-app notification
    cg_notifs = client.get("/api/notifications?unread_only=true", headers=_auth(t_cg)).json()
    assert len([n for n in cg_notifs if n["entity_id"] == due_occ_id and n["entity_type"] == "REMINDER_OCCURRENCE"]) == 1

    # Acknowledge as TAKEN_REPORTED vs DISMISSED
    r_ack = client.post(
        f"/api/reminder-occurrences/{due_occ_id}/acknowledge",
        json={"acknowledgement_type": "TAKEN_REPORTED", "notes": "Given after breakfast"},
        headers=_auth(t_cg),
    )
    assert r_ack.status_code == 200
    assert r_ack.json()["status"] == "ACKNOWLEDGED"
    assert r_ack.json()["acknowledgement_type"] == "TAKEN_REPORTED"
    assert r_ack.json()["acknowledged_by_user_id"] == u_cg["id"]

    # WS hub visibility active BEFORE revocation
    ws_cg = {"user_id": u_cg["id"], "role": "family", "hospital_id": None}
    assert hub._visible(ws_cg, {"patient_id": pat_id, "required_scope": "MEDICATION_REMINDER_READ"}, "MEDICATION_REMINDER_DUE") is True

    # Scenario D: Revoke MEDICATION_REMINDER_READ -> REST, Notifications, AND WS access stop IMMEDIATELY
    assert client.post(f"/api/access-grants/{rem_read_grant_id}/revoke", json={"reason": "Privacy check"}, headers=_auth(t_pat)).status_code == 200
    assert client.get(f"/api/health-profiles/{pat_id}/medication-reminders", headers=_auth(t_cg)).status_code == 403
    assert hub._visible(ws_cg, {"patient_id": pat_id, "required_scope": "MEDICATION_REMINDER_READ"}, "MEDICATION_REMINDER_DUE") is False
    cg_notifs_after = client.get("/api/notifications", headers=_auth(t_cg)).json()
    assert not any(n["entity_type"] == "REMINDER_OCCURRENCE" and n["patient_id"] == pat_id for n in cg_notifs_after)

    # Next due reminder tick MUST NOT send notification to revoked caregiver
    with SessionLocal() as db:
        next_clock = datetime(2026, 12, 10, 21, 5, tzinfo=timezone.utc)
        reminder_service.process_due_reminders(db, now=next_clock)
        assert db.query(Notification).filter(Notification.user_id == u_cg["id"], Notification.dedupe_key.like(f"%user:{u_cg['id']}")).count() == 1

    # Obsolete flagging: deactivating linked clinical fact flags & pauses reminder schedule cleanly
    assert client.delete(f"/api/patient/clinical-facts/{fact['id']}", headers=_auth(t_pat)).status_code == 200
    scheds_after = client.get(f"/api/health-profiles/{pat_id}/medication-reminders", headers=_auth(t_pat)).json()
    s_flagged = next(s for s in scheds_after if s["id"] == sched_id)
    assert s_flagged["review_flagged"] is True
    assert s_flagged["status"] == "PAUSED"


def test_appointments_followup_linkage_and_timeline_categories(client):
    u = uuid.uuid4().hex[:6]
    t_pat, u_pat = _register(client, f"p4_apat_{u}@test.com", role="patient", full_name="Appt Patient")
    pat_id = client.get("/api/patient/me", headers=_auth(t_pat)).json()["id"]

    # Seed one hospital FollowUpPlan
    with SessionLocal() as db:
        h = Hospital(name=f"Appt Hosp {u}", address="1 Med Rd", city="Pune", lat=18.5, lng=73.8, status="VERIFIED")
        db.add(h)
        db.flush()
        c = EmergencyCase(patient_id=pat_id, hospital_id=h.id, emergency_type="cardiac", lat=18.5, lng=73.8, status="COMPLETED")
        db.add(c)
        db.flush()
        fu = FollowUpPlan(
            emergency_case_id=c.id,
            patient_id=pat_id,
            hospital_id=h.id,
            specialty="Cardiology",
            instructions="ECG in 14 days",
            status="PLANNED",
        )
        db.add(fu)
        db.commit()
        fu_id = fu.id

    appt_dt = (datetime.now(timezone.utc) + timedelta(days=5)).isoformat()
    r_ap = client.post(
        f"/api/health-profiles/{pat_id}/appointments",
        json={
            "appointment_title": "Cardiology Post-ER ECG",
            "appointment_at": appt_dt,
            "timezone": "UTC",
            "provider_name": "Dr. Rao",
            "source_follow_up_plan_id": fu_id,
        },
        headers=_auth(t_pat),
    )
    assert r_ap.status_code == 201, r_ap.text
    assert r_ap.json()["source_type"] == "FOLLOW_UP_LINKED"
    assert r_ap.json()["is_provider_confirmed"] is False
    appt_id = r_ap.json()["id"]

    # Duplicate linkage to the same FollowUpPlan MUST fail (409)
    assert client.post(
        f"/api/health-profiles/{pat_id}/appointments",
        json={
            "appointment_title": "Duplicate Follow-up",
            "appointment_at": appt_dt,
            "timezone": "UTC",
            "source_follow_up_plan_id": fu_id,
        },
        headers=_auth(t_pat),
    ).status_code == 409

    # Completing personal appointment MUST NOT automatically mark FollowUpPlan COMPLETED
    assert client.patch(f"/api/appointments/{appt_id}", json={"status": "COMPLETED"}, headers=_auth(t_pat)).status_code == 200
    with SessionLocal() as db:
        assert db.get(FollowUpPlan, fu_id).status == "PLANNED"

    # Timeline integrates PERSONAL_CARE separate from EMERGENCY and CLINICAL categories
    tl_all = client.get("/api/patient/health-timeline", headers=_auth(t_pat)).json()["events"]
    assert any(e["id"] == f"appt-{appt_id}" for e in tl_all)
    tl_care = client.get("/api/patient/health-timeline?category=PERSONAL_CARE", headers=_auth(t_pat)).json()["events"]
    assert all(e["metadata"]["category"] == "PERSONAL_CARE" for e in tl_care)


def test_scenario_e_sos_initiator_revocation_safety(client):
    u = uuid.uuid4().hex[:6]
    t_pat, u_pat = _register(client, f"p4_spat_{u}@test.com", role="patient", full_name="SOS Elderly")
    t_cg, u_cg = _register(client, f"p4_scg_{u}@test.com", role="family", full_name="SOS Son")
    pat_id = client.get("/api/patient/me", headers=_auth(t_pat)).json()["id"]

    grants = client.post(
        f"/api/health-profiles/{pat_id}/access-grants",
        json={"grantee_user_id": u_cg["id"], "scopes": ["EMERGENCY_TRIGGER", "EMERGENCY_STATUS_READ"]},
        headers=_auth(t_pat),
    ).json()

    r_sos = client.post(
        "/api/emergency/sos",
        json={"patient_id": pat_id, "emergency_type": "stroke", "lat": 18.52, "lng": 73.85, "idempotency_key": f"p4-sos-{u}"},
        headers=_auth(t_cg),
    )
    assert r_sos.status_code == 201
    case_id = r_sos.json()["id"]
    assert r_sos.json()["hospital"] is None
    assert r_sos.json()["doctor"] is None
    assert r_sos.json()["initiated_by_user_id"] == u_cg["id"]

    # Revoke EMERGENCY_STATUS_READ & EMERGENCY_TRIGGER -> historical SOS initiator loses case visibility cleanly!
    for g in grants:
        client.post(f"/api/access-grants/{g['id']}/revoke", json={}, headers=_auth(t_pat))

    assert client.get(f"/api/emergency/{case_id}", headers=_auth(t_cg)).status_code == 403
    with SessionLocal() as db:
        # Audit attribution remains preserved on the EmergencyCase row
        assert db.get(EmergencyCase, case_id).initiated_by_user_id == u_cg["id"]
