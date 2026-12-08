"""Prompt 10/11 Suite B: Medication Reconciliation -> Health Vault -> Reminder Sync Lifecycle."""
from datetime import datetime, timedelta, timezone
import uuid
import pytest

from app.db import SessionLocal
from app.models import (
    Doctor,
    EmergencyCase,
    Hospital,
    HospitalStaffMembership,
    MedicationReconciliation,
    MedicationReminderOccurrence,
    MedicationReminderSchedule,
    Notification,
    Patient,
    PatientAccessGrant,
    PatientClinicalFact,
    PrescriptionRecord,
    User,
)
from app.security import create_token
from app.services import reminder_service


def _auth(tok: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {tok}"}


@pytest.fixture
def medsync_env(client):
    u = uuid.uuid4().hex[:6]
    now = datetime.now(timezone.utc)
    with SessionLocal() as db:
        u_pat = User(email=f"ms_pat_{u}@test.com", password_hash="h", full_name="Sunita Nair", role="patient")
        u_fam = User(email=f"ms_fam_{u}@test.com", password_hash="h", full_name="Kiran Nair", role="family")
        u_doc = User(email=f"ms_doc_{u}@test.com", password_hash="h", full_name="Dr. Priya Menon", role="doctor")
        db.add_all([u_pat, u_fam, u_doc])
        db.flush()

        hosp = Hospital(name=f"Sahyadri Care {u}", address="44 Lane", city="Pune", lat=18.52, lng=73.85, status="VERIFIED")
        db.add(hosp)
        db.flush()
        u_doc.hospital_id = hosp.id

        doc = Doctor(user_id=u_doc.id, hospital_id=hosp.id, specialty="Internal Medicine", credential_status="VERIFIED", is_available=True)
        db.add(doc)
        db.flush()
        db.add(HospitalStaffMembership(hospital_id=hosp.id, user_id=u_doc.id, staff_role="DOCTOR", membership_status="ACTIVE"))

        pat = Patient(user_id=u_pat.id, full_name="Sunita Nair", phone=f"888{u}", family_code=f"FAM{u}", consent_ai_summary=True)
        db.add(pat)
        db.flush()

        for sc in ("MEDICATION_REMINDER_READ", "PRESCRIPTION_READ", "CARE_CONTINUITY_READ"):
            db.add(PatientAccessGrant(patient_id=pat.id, grantee_user_id=u_fam.id, granted_by_user_id=u_pat.id, scope=sc, status="ACTIVE"))

        # Baseline medications: Metformin (will STOP), Amlodipine 5mg (will CHANGE to 10mg), Insulin Glargine + Insulin Lispro (ambiguous without link)
        f_met = PatientClinicalFact(patient_id=pat.id, fact_type="MEDICATION", fact_value="Metformin 500mg", clinical_status="ACTIVE")
        f_aml = PatientClinicalFact(patient_id=pat.id, fact_type="MEDICATION", fact_value="Amlodipine 5mg", clinical_status="ACTIVE")
        f_ig = PatientClinicalFact(patient_id=pat.id, fact_type="MEDICATION", fact_value="Insulin Glargine", clinical_status="ACTIVE")
        f_il = PatientClinicalFact(patient_id=pat.id, fact_type="MEDICATION", fact_value="Insulin Lispro", clinical_status="ACTIVE")
        db.add_all([f_met, f_aml, f_ig, f_il])
        db.flush()

        rx_met = PrescriptionRecord(
            patient_id=pat.id,
            medication_clinical_fact_id=f_met.id,
            recorded_by_user_id=u_pat.id,
            medication_name="Metformin",
            dosage="500mg",
            frequency="TWICE_DAILY",
            source_type="PATIENT_REPORTED",
            verification_status="UNVERIFIED",
            status="ACTIVE",
        )
        rx_aml = PrescriptionRecord(
            patient_id=pat.id,
            medication_clinical_fact_id=f_aml.id,
            recorded_by_user_id=u_pat.id,
            medication_name="Amlodipine",
            dosage="5mg",
            frequency="ONCE_DAILY",
            source_type="PATIENT_REPORTED",
            verification_status="UNVERIFIED",
            status="ACTIVE",
        )
        db.add_all([rx_met, rx_aml])
        db.flush()

        sched_met = MedicationReminderSchedule(
            patient_id=pat.id,
            prescription_record_id=rx_met.id,
            medication_clinical_fact_id=f_met.id,
            medication_name="Metformin",
            scheduled_local_time="08:00",
            reminder_times=["08:00"],
            timezone="UTC",
            recurrence_type="DAILY",
            start_date="2026-01-01",
            status="ACTIVE",
            created_by_user_id=u_pat.id,
        )
        sched_aml = MedicationReminderSchedule(
            patient_id=pat.id,
            prescription_record_id=rx_aml.id,
            medication_clinical_fact_id=f_aml.id,
            medication_name="Amlodipine",
            scheduled_local_time="09:00",
            reminder_times=["09:00"],
            timezone="UTC",
            recurrence_type="DAILY",
            start_date="2026-01-01",
            status="ACTIVE",
            created_by_user_id=u_pat.id,
        )
        db.add_all([sched_met, sched_aml])
        db.flush()

        # Historical TAKEN log must be preserved when schedule pauses; future SCHEDULED occurrence must be cancelled!
        db.add_all([
            MedicationReminderOccurrence(
                schedule_id=sched_met.id,
                patient_id=pat.id,
                due_at=now - timedelta(days=1),
                local_date=(now - timedelta(days=1)).date().isoformat(),
                local_time="08:00",
                status="ACKNOWLEDGED",
                acknowledgement_type="TAKEN",
                acknowledged_at=now - timedelta(days=1),
            ),
            MedicationReminderOccurrence(
                schedule_id=sched_met.id,
                patient_id=pat.id,
                due_at=now + timedelta(hours=4),
                local_date=now.date().isoformat(),
                local_time="08:00",
                status="SCHEDULED",
            ),
        ])

        case = EmergencyCase(
            patient_id=pat.id,
            emergency_type="diabetic",
            status="IN_TREATMENT",
            priority=2,
            lat=18.52,
            lng=73.85,
            hospital_id=hosp.id,
            doctor_id=doc.id,
        )
        db.add(case)
        db.commit()

        return {
            "pat_id": pat.id,
            "pat_uid": u_pat.id,
            "fam_uid": u_fam.id,
            "case_id": case.id,
            "rx_met_id": rx_met.id,
            "rx_aml_id": rx_aml.id,
            "f_met_id": f_met.id,
            "f_aml_id": f_aml.id,
            "sched_met_id": sched_met.id,
            "sched_aml_id": sched_aml.id,
            "tok_doc": create_token(u_doc),
            "tok_pat": create_token(u_pat),
            "tok_fam": create_token(u_fam),
        }


def test_stop_change_start_sync_pauses_reminders_preserves_history_and_flags_ambiguity(client, medsync_env):
    f = medsync_env
    cid = f["case_id"]

    # 1. STOP Metformin -> resolves fact, stops prescription, pauses reminder, cancels future occurrence, preserves TAKEN log!
    r_stop = client.post(
        f"/api/emergency/{cid}/medication-reconciliation",
        headers=_auth(f["tok_doc"]),
        json={
            "medication_name": "Metformin",
            "dosage": "500mg",
            "action": "STOP",
            "clinical_indication": "Temporary hold post-contrast/acute metabolic acidosis",
        },
    )
    assert r_stop.status_code == 201
    assert r_stop.json()["verification_status"] == "CLINICIAN_VERIFIED"

    # 2. CHANGE Amlodipine 5mg -> 10mg (creates new verified PrescriptionRecord without AI-inventing reminder hours!)
    r_chg = client.post(
        f"/api/emergency/{cid}/medication-reconciliation",
        headers=_auth(f["tok_doc"]),
        json={
            "medication_name": "Amlodipine",
            "dosage": "10mg",
            "frequency": "ONCE_DAILY",
            "action": "CHANGE",
            "clinical_indication": "Titrated upward for blood pressure control at discharge",
        },
    )
    assert r_chg.status_code == 201
    chg_body = r_chg.json()
    assert chg_body["promoted_prescription_id"] is not None

    # 3. START Apixaban 5mg with future effective_date -> creates verified PrescriptionRecord & notifies patient/family
    future_date = (datetime.now(timezone.utc) + timedelta(days=3)).date().isoformat()
    r_start = client.post(
        f"/api/emergency/{cid}/medication-reconciliation",
        headers=_auth(f["tok_doc"]),
        json={
            "medication_name": "Apixaban",
            "dosage": "5mg",
            "frequency": "TWICE_DAILY",
            "action": "START",
            "effective_date": future_date,
            "clinical_indication": "Discharge anticoagulation",
        },
    )
    assert r_start.status_code == 201

    # 4. Ambiguous prefix "Insulin" without previous_fact_id flags ambiguous_match_flagged and refuses blind discontinuation!
    r_amb = client.post(
        f"/api/emergency/{cid}/medication-reconciliation",
        headers=_auth(f["tok_doc"]),
        json={"medication_name": "Insulin", "action": "STOP", "clinical_indication": "Hold sliding scale"},
    )
    assert r_amb.status_code == 201
    assert r_amb.json()["ambiguous_match_flagged"] is True

    with SessionLocal() as db:
        # Metformin assertions
        f_met = db.get(PatientClinicalFact, f["f_met_id"])
        rx_met = db.get(PrescriptionRecord, f["rx_met_id"])
        s_met = db.get(MedicationReminderSchedule, f["sched_met_id"])
        assert f_met.clinical_status == "RESOLVED"
        assert rx_met.status == "STOPPED"
        assert s_met.status == "PAUSED"
        assert s_met.review_flagged is True

        occs = db.query(MedicationReminderOccurrence).filter(MedicationReminderOccurrence.schedule_id == s_met.id).all()
        statuses = {o.status for o in occs}
        assert "ACKNOWLEDGED" in statuses
        assert "CANCELLED" in statuses
        assert "SCHEDULED" not in statuses

        # Amlodipine assertions: old REPLACED, old schedule PAUSED, new ACTIVE CLINICIAN_VERIFIED created
        rx_aml_old = db.get(PrescriptionRecord, f["rx_aml_id"])
        rx_aml_new = db.get(PrescriptionRecord, chg_body["promoted_prescription_id"])
        s_aml = db.get(MedicationReminderSchedule, f["sched_aml_id"])
        assert rx_aml_old.status == "REPLACED"
        assert rx_aml_new.status == "ACTIVE"
        assert rx_aml_new.verification_status == "CLINICIAN_VERIFIED"
        assert s_aml.status == "PAUSED"
        assert s_aml.review_flagged is True

        # No auto-invented reminder schedule was created for Apixaban or Amlodipine 10mg!
        auto_apix = db.query(MedicationReminderSchedule).filter(
            MedicationReminderSchedule.patient_id == f["pat_id"],
            MedicationReminderSchedule.medication_name == "Apixaban",
        ).first()
        assert auto_apix is None

        # Notifications sent to BOTH patient and authorized caregiver
        pat_notifs = db.query(Notification).filter(Notification.user_id == f["pat_uid"], Notification.entity_type == "MEDICATION_REMINDER").count()
        fam_notifs = db.query(Notification).filter(Notification.user_id == f["fam_uid"], Notification.entity_type == "MEDICATION_REMINDER").count()
        assert pat_notifs >= 2
        assert fam_notifs >= 2

        # Reminder worker must respect stopped rx / future effective_date and NOT fire spurious reminders!
        future_sched = MedicationReminderSchedule(
            patient_id=f["pat_id"],
            prescription_record_id=r_start.json()["promoted_prescription_id"],
            medication_name="Apixaban",
            scheduled_local_time="08:00",
            reminder_times=["08:00"],
            timezone="UTC",
            recurrence_type="DAILY",
            start_date=datetime.now(timezone.utc).date().isoformat(),
            effective_date=future_date,
            status="ACTIVE",
            created_by_user_id=f["pat_uid"],
        )
        db.add(future_sched)
        db.commit()

        pass_stats = reminder_service.process_due_reminders(db, now=datetime.now(timezone.utc) + timedelta(minutes=5))
        future_occs = db.query(MedicationReminderOccurrence).filter(MedicationReminderOccurrence.schedule_id == future_sched.id).count()
        assert future_occs == 0

    # Patient & authorized family can read all verified med-recs via continuity API
    r_list = client.get(f"/api/patient/medication-reconciliation?patient_id={f['pat_id']}", headers=_auth(f["tok_fam"]))
    assert r_list.status_code == 200
    assert len(r_list.json()) >= 3
