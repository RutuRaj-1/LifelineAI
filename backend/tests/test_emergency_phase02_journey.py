from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app import models
from app.services import (
    access_service,
    emergency_service,
    emergency_sharing_service,
    institution_access_service,
    referral_service,
    resource_service,
)


class _ListQuery:
    def __init__(self, rows):
        self._rows = list(rows)

    def filter(self, *args, **kwargs):  # noqa: ARG002
        return self

    def order_by(self, *args, **kwargs):  # noqa: ARG002
        return self

    def limit(self, *args, **kwargs):  # noqa: ARG002
        return self

    def all(self):
        return list(self._rows)

    def first(self):
        return self._rows[0] if self._rows else None

    def scalar(self):
        return max((getattr(r, "request_round", 0) for r in self._rows), default=0)

    def count(self):
        return len(self._rows)


def test_journey_location_validation_monotonic_throttle_approaching_and_stale(monkeypatch):
    now = datetime.now(timezone.utc)
    user = SimpleNamespace(id=1, role="family", full_name="Vedant", email="v@example.com")
    hosp = SimpleNamespace(
        id=101,
        name="Bharati Verified Center",
        status="VERIFIED",
        operational_status="ACTIVE",
        lat=18.5320,
        lng=73.8450,
    )
    case = SimpleNamespace(
        id=44,
        patient_id=3,
        household_id=1,
        hospital_id=None,
        doctor_id=None,
        status="REFERRAL_IN_PROGRESS",
        lat=18.5204,
        lng=73.8567,
        current_lat=18.5204,
        current_lng=73.8567,
        location_source="CAREGIVER_DEVICE",
        location_accuracy_meters=25.0,
        journey_id="j-uuid-1",
        journey_state="TRAVELLING",
        journey_hospital_id=101,
        journey_location_sharing_authorized=True,
        journey_started_at=now,
        journey_ended_at=None,
        journey_tracking_paused_at=None,
        journey_last_lat=18.5204,
        journey_last_lng=73.8567,
        journey_last_accuracy_meters=25.0,
        journey_last_location_source="CAREGIVER_DEVICE",
        journey_last_subject_type="CAREGIVER_DEVICE",
        journey_last_client_ts_ms=2000,
        journey_last_location_at=now,
        journey_approaching_notified_at=None,
        journey_remaining_distance_km=1.8,
        eta_minutes=None,
        updated_at=now,
    )

    added = []
    emitted = []

    class _LocDB:
        def get(self, model, obj_id):
            if model is models.EmergencyCase and obj_id == 44:
                return case
            if model is models.Hospital and obj_id == 101:
                return hosp
            return None

        def query(self, model):
            if model is models.HospitalStaffMembership:
                return _ListQuery([SimpleNamespace(user_id=201, hospital_id=101, staff_role="EMERGENCY_COORDINATOR", membership_status="ACTIVE")])
            return _ListQuery([])

        def add(self, obj):
            added.append(obj)

        def commit(self):
            return None

        def refresh(self, obj):  # noqa: ARG002
            return None

    monkeypatch.setattr(access_service, "has_patient_scope", lambda *a, **kw: True)
    monkeypatch.setattr(
        emergency_service,
        "broadcast_emergency_event",
        lambda ev, c, extra=None, hospital_id_override=None: emitted.append((ev, hospital_id_override)),
    )
    db = _LocDB()

    # 1. Invalid accuracy <= 0 rejected
    with pytest.raises(HTTPException) as exc_acc:
        emergency_service.update_journey_location(db, 44, user, 18.525, 73.852, accuracy_meters=0)
    assert exc_acc.value.status_code == 422

    # 2. Superseded journey ID rejected (409)
    with pytest.raises(HTTPException) as exc_jid:
        emergency_service.update_journey_location(db, 44, user, 18.525, 73.852, accuracy_meters=20, journey_id="old-j-id")
    assert exc_jid.value.status_code == 409

    # 3. Delayed older client timestamp rejected cleanly without overwriting newer position
    _, meta_old = emergency_service.update_journey_location(
        db, 44, user, 18.5100, 73.8700, accuracy_meters=20, client_timestamp_ms=1000, journey_id="j-uuid-1"
    )
    assert meta_old["accepted"] is False
    assert meta_old["reason"] == "OUT_OF_ORDER_STALE_TIMESTAMP"
    assert case.current_lat == 18.5204

    # 4. Throttled when < 5s elapsed and < 20m movement
    _, meta_throt = emergency_service.update_journey_location(
        db, 44, user, 18.52041, 73.85671, accuracy_meters=20, client_timestamp_ms=2500, journey_id="j-uuid-1"
    )
    assert meta_throt["throttled"] is True

    # 5. Within 250m WITH poor accuracy (300m > 150m) must NOT falsely trigger APPROACHING
    case.journey_last_location_at = now - timedelta(seconds=10)
    _, meta_inacc = emergency_service.update_journey_location(
        db, 44, user, 18.5318, 73.8452, accuracy_meters=300.0, client_timestamp_ms=3000, journey_id="j-uuid-1"
    )
    assert meta_inacc["accepted"] is True
    assert case.journey_state == "TRAVELLING"
    assert case.journey_approaching_notified_at is None

    # 6. Within 250m WITH valid accuracy (18m <= 150m) transitions to APPROACHING & notifies once
    case.journey_last_location_at = now - timedelta(seconds=10)
    _, meta_app = emergency_service.update_journey_location(
        db, 44, user, 18.5319, 73.8451, accuracy_meters=18.0, client_timestamp_ms=4000, journey_id="j-uuid-1"
    )
    assert meta_app["approaching_triggered"] is True
    assert case.journey_state == "APPROACHING"
    assert case.hospital_id is None  # Proximity never auto-accepts or admits!
    assert ("PATIENT_APPROACHING", 101) in emitted

    # 7. Repeated close ping does NOT fire duplicate PATIENT_APPROACHING notification
    emitted.clear()
    case.journey_last_location_at = now - timedelta(seconds=10)
    _, meta_app2 = emergency_service.update_journey_location(
        db, 44, user, 18.5320, 73.8450, accuracy_meters=12.0, client_timestamp_ms=5000, journey_id="j-uuid-1"
    )
    assert meta_app2["approaching_triggered"] is False
    assert all(ev != "PATIENT_APPROACHING" for ev, _ in emitted)

    # 8. Stale snapshot check (>30s without ping)
    stale_snap = emergency_service.compute_journey_snapshot(case, now=now + timedelta(seconds=60))
    assert stale_snap["is_stale"] is True

    # 9. Cancelled journey blocks further location updates
    case.journey_state = "CANCELLED"
    with pytest.raises(HTTPException) as exc_term:
        emergency_service.update_journey_location(db, 44, user, 18.532, 73.845, accuracy_meters=10)
    assert exc_term.value.status_code == 400


def test_hospital_journey_privacy_isolation_and_pause_revocation(monkeypatch):
    now = datetime.now(timezone.utc)
    hosp_user_a = SimpleNamespace(id=50, role="hospital", full_name="Coord A", email="ca@a.org")
    hosp_user_b = SimpleNamespace(id=51, role="hospital", full_name="Coord B", email="cb@b.org")
    hosp_a = SimpleNamespace(id=101, name="Hospital A", lat=18.5320, lng=73.8450, status="VERIFIED", operational_status="ACTIVE")
    hosp_b = SimpleNamespace(id=102, name="Hospital B", lat=18.5900, lng=73.7400, status="VERIFIED", operational_status="ACTIVE")
    patient_user = SimpleNamespace(id=1, role="family", full_name="Vedant", email="v@example.com")

    case = SimpleNamespace(
        id=55,
        patient_id=3,
        hospital_id=None,
        status="REFERRAL_IN_PROGRESS",
        current_lat=18.5204,
        current_lng=73.8567,
        location_source="CAREGIVER_DEVICE",
        location_accuracy_meters=20.0,
        journey_id="j-55",
        journey_state="TRAVELLING",
        journey_hospital_id=101,
        journey_location_sharing_authorized=True,
        journey_started_at=now,
        journey_last_lat=18.5204,
        journey_last_lng=73.8567,
        journey_last_accuracy_meters=20.0,
        journey_last_location_source="CAREGIVER_DEVICE",
        journey_last_location_at=now,
        journey_remaining_distance_km=1.8,
        eta_minutes=6,
    )
    active_ref_a = SimpleNamespace(id=900, emergency_case_id=55, hospital_id=101, status="SENT")

    class _PrivDB:
        def get(self, model, obj_id):
            if model is models.EmergencyCase and obj_id == 55:
                return case
            return None

        def query(self, model):
            if model is models.ReferralRequest:
                # Simulate isolation by current caller role inside test via monkeypatch if needed; return only active_ref_a for hosp_a check
                return _ListQuery([active_ref_a])
            if model is models.ResourceReservation:
                return _ListQuery([])
            return _ListQuery([])

        def add(self, obj):  # noqa: ARG002
            return None

        def commit(self):
            return None

        def refresh(self, obj):  # noqa: ARG002
            return None

    # Unrelated Hospital B must be denied (403)
    class _DeniedDB(_PrivDB):
        def query(self, model):
            if model is models.ReferralRequest:
                return _ListQuery([])
            return _ListQuery([])

    monkeypatch.setattr(institution_access_service, "require_hospital_permission", lambda db, u, p: (None, hosp_b if u.id == 51 else hosp_a))
    with pytest.raises(HTTPException) as exc_403:
        emergency_service.get_hospital_incoming_journey(_DeniedDB(), 55, hosp_user_b)
    assert exc_403.value.status_code == 403

    # Authorized Hospital A sees active journey & coordinates
    view_a = emergency_service.get_hospital_incoming_journey(_PrivDB(), 55, hosp_user_a)
    assert view_a["location_sharing_status"] == "ACTIVE"
    assert view_a["latest_lat"] == 18.5204
    assert view_a["remaining_distance_km"] == 1.8

    # Patient pauses tracking -> Hospital A stops seeing coordinates cleanly
    monkeypatch.setattr(emergency_service, "can_access_case", lambda *a, **kw: True)
    monkeypatch.setattr(emergency_service, "broadcast_emergency_event", lambda *a, **kw: None)
    emergency_service.pause_or_resume_journey(_PrivDB(), 55, patient_user, action="PAUSE")
    view_paused = emergency_service.get_hospital_incoming_journey(_PrivDB(), 55, hosp_user_a)
    assert view_paused["journey_state"] == "TRACKING_PAUSED"
    assert view_paused["location_sharing_status"] == "STOPPED_OR_REVOKED"
    assert view_paused["latest_lat"] is None


def test_switch_destination_hospital_releases_prior_request_and_hold_and_dispatches_new(monkeypatch):
    now = datetime.now(timezone.utc)
    patient_user = SimpleNamespace(id=1, role="family", full_name="Vedant", email="v@example.com")
    hosp_a = SimpleNamespace(id=101, name="Hospital A", status="VERIFIED", operational_status="ACTIVE", lat=18.532, lng=73.845)
    hosp_b = SimpleNamespace(id=102, name="Hospital B", status="VERIFIED", operational_status="ACTIVE", lat=18.550, lng=73.860)

    case = SimpleNamespace(
        id=66,
        patient_id=3,
        household_id=1,
        hospital_id=101,
        doctor_id=None,
        status="ACCEPTED",
        priority=1,
        current_lat=18.5204,
        current_lng=73.8567,
        lat=18.5204,
        lng=73.8567,
        referral_round=1,
        journey_id="j-old",
        journey_state="TRAVELLING",
        journey_hospital_id=101,
        journey_location_sharing_authorized=True,
        updated_at=now,
    )
    old_ref = SimpleNamespace(id=801, emergency_case_id=66, hospital_id=101, status="ACCEPTED", is_active_acceptance=True, updated_at=now)
    old_resv = SimpleNamespace(id=701, referral_request_id=801, hospital_resource=SimpleNamespace(id=501, available=4), reservation_status="CONFIRMED")
    old_grant = SimpleNamespace(id=601, emergency_case_id=66, recipient_hospital_id=101, grant_status="ACTIVE")
    released_calls = []

    class _SwitchDB:
        def get(self, model, obj_id):
            if model is models.EmergencyCase and obj_id == 66:
                return case
            if model is models.Hospital and obj_id == 102:
                return hosp_b
            return None

        def query(self, model):
            if model is models.PatientEncounter:
                return _ListQuery([])
            if model is models.ReferralRequest:
                return _ListQuery([old_ref])
            if model is models.ResourceReservation:
                return _ListQuery([old_resv])
            if model is models.EmergencyInformationSharingGrant:
                return _ListQuery([old_grant])
            return _ListQuery([])

        def add(self, obj):  # noqa: ARG002
            return None

        def commit(self):
            return None

        def refresh(self, obj):  # noqa: ARG002
            return None

    monkeypatch.setattr(emergency_service, "can_access_case", lambda *a, **kw: True)
    monkeypatch.setattr(emergency_service, "broadcast_emergency_event", lambda *a, **kw: None)
    monkeypatch.setattr(resource_service, "release_reservation", lambda db, rid, reason=None, commit=True: released_calls.append((rid, reason, commit)))
    monkeypatch.setattr(resource_service, "broadcast_resource_update", lambda *a, **kw: None)
    monkeypatch.setattr(resource_service, "calculate_freshness", lambda r: "FRESH")

    new_req = SimpleNamespace(id=802, emergency_case_id=66, hospital_id=102, status="SENT", updated_at=now)
    monkeypatch.setattr(referral_service, "create_prearrival_requests", lambda *a, **kw: [new_req])
    monkeypatch.setattr(referral_service, "broadcast_referral_event", lambda *a, **kw: None)

    from app.services import serialize

    monkeypatch.setattr(serialize, "referral_request_dict", lambda r, **kw: {"id": r.id, "hospital_id": r.hospital_id, "status": r.status})

    db = _SwitchDB()
    # Accidentally notifying another hospital without switch_hospital=True fails 409
    with pytest.raises(HTTPException) as exc_409:
        emergency_service.start_or_switch_emergency_journey(db, 66, patient_user, hospital_id=102, switch_hospital=False)
    assert exc_409.value.status_code == 409

    # Explicit switch_hospital=True cleanly cancels old referral, releases hold, revokes grant, and starts new journey
    res = emergency_service.start_or_switch_emergency_journey(
        db,
        66,
        patient_user,
        hospital_id=102,
        share_journey_location=True,
        switch_hospital=True,
        switch_reason="Closer hospital available",
    )
    assert old_ref.status == "CANCELLED"
    assert old_ref.is_active_acceptance is False
    assert old_grant.grant_status == "REVOKED"
    assert released_calls == [(701, "Closer hospital available", False)]
    assert case.hospital_id is None
    assert case.journey_hospital_id == 102
    assert case.journey_state == "TRAVELLING"
    assert res["journey"]["target_hospital_id"] == 102
    assert res["requests"][0]["hospital_id"] == 102


def test_shared_packet_preserves_suspected_allergies_historical_conditions_and_stopped_meds():
    patient = SimpleNamespace(
        id=3,
        display_name="Lata Kumbhar",
        dob="1958-04-12",
        gender="Female",
        blood_group="O+",
        contact_phone="9999",
        emergency_contacts=[],
        known_allergies=None,
        known_conditions=None,
        current_medications=None,
    )
    case = SimpleNamespace(
        id=77,
        patient_id=3,
        patient=patient,
        hospital_id=None,
        journey_hospital_id=101,
        journey_location_sharing_authorized=False,
        emergency_type="cardiac",
        symptoms="Chest tightness",
        current_lat=18.52,
        current_lng=73.85,
        location_source="MANUAL_PIN",
    )
    grant = SimpleNamespace(
        id=1,
        approved_categories=["EMERGENCY_INCIDENT", "ALLERGIES", "CONDITIONS", "MEDICATIONS"],
        approved_report_ids=[],
        granted_at=datetime.now(timezone.utc),
        expires_at=None,
    )
    allergy_suspected = SimpleNamespace(id=1, fact_type="ALLERGY", fact_value="Sulfa", clinical_status="SUSPECTED", provenance_records=[])
    cond_hist = SimpleNamespace(id=2, fact_type="CONDITION", fact_value="Old Pneumonia", clinical_status="HISTORICAL", effective_from="2019-01-01", provenance_records=[])
    rx_active = SimpleNamespace(id=10, medication_name="Aspirin", dosage="75 mg", frequency="OD", status="ACTIVE", verification_status="VERIFIED")
    rx_stopped = SimpleNamespace(id=11, medication_name="Diclofenac", dosage="Topical", frequency="PRN", status="STOPPED", verification_status="VERIFIED")

    class _PacketDB:
        def query(self, model):
            if model is models.EmergencyIncidentReport:
                return _ListQuery([])
            if model is models.PatientClinicalFact:
                # Return based on order called (first ALLERGIES, then CONDITIONS)
                self._fact_calls = getattr(self, "_fact_calls", 0) + 1
                return _ListQuery([allergy_suspected] if self._fact_calls == 1 else [cond_hist])
            if model is models.PrescriptionRecord:
                return _ListQuery([rx_active, rx_stopped])
            return _ListQuery([])

    pkt = emergency_sharing_service.build_hospital_shared_packet(_PacketDB(), case, 101, proposed_grant=grant)
    assert pkt["emergency_incident"]["current_lat"] is None  # Respects journey_location_sharing_authorized=False!
    assert pkt["allergies"]["structured_facts"][0]["clinical_status"] == "SUSPECTED"
    assert pkt["conditions"]["structured_facts"][0]["clinical_status"] == "HISTORICAL"
    assert len(pkt["medications"]["active_prescriptions"]) == 1
    assert len(pkt["medications"]["stopped_or_historical_prescriptions"]) == 1
    assert pkt["medications"]["stopped_or_historical_prescriptions"][0]["status"] == "STOPPED"


def test_create_prearrival_idempotency_and_ws_cross_hospital_isolation(monkeypatch):
    from app import events

    now = datetime.now(timezone.utc)
    patient_user = SimpleNamespace(id=1, role="family", full_name="Vedant", email="v@example.com")
    case = SimpleNamespace(id=88, patient_id=3, hospital_id=None, status="COORDINATION_ACTIVE", priority=1, referral_round=1)
    existing_ref = SimpleNamespace(
        id=901,
        emergency_case_id=88,
        hospital_id=101,
        idempotency_key="same-click-uuid-101",
        status="SENT",
    )

    class _IdemDB:
        def get(self, model, obj_id):
            if model is models.EmergencyCase and obj_id == 88:
                return case
            return None

        def query(self, model):
            if model is models.ReferralRequest:
                self._ref_calls = getattr(self, "_ref_calls", 0) + 1
                # Call 1 checks already_accepted -> None; Call 2 checks existing_idem -> [existing_ref]
                return _ListQuery([] if self._ref_calls == 1 else [existing_ref])
            return _ListQuery([])

        def add(self, obj):  # noqa: ARG002
            raise AssertionError("Should not insert duplicate referral when idempotency_key matches")

    monkeypatch.setattr(referral_service, "expire_stale_referrals", lambda *a, **kw: 0)
    monkeypatch.setattr("app.security.can_access_case", lambda *a, **kw: True)

    out = referral_service.create_prearrival_requests(
        _IdemDB(),
        case_id=88,
        acting_user=patient_user,
        hospital_ids=[101],
        idempotency_key="same-click-uuid",
    )
    assert out == [existing_ref]

    # WebSocket visibility scoping check: Hospital 101 sees hospital_id=101 events; Hospital 102 is blocked;
    # unshared location updates with hospital_id=None NEVER leak to any hospital!
    class _FakeSess:
        def __init__(self, hid):
            self.hid = hid

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def get(self, model, uid):  # noqa: ARG002
            return SimpleNamespace(id=uid, role="hospital")

    hosp_a_mem = SimpleNamespace(hospital_id=101, hospital=SimpleNamespace(status="VERIFIED", operational_status="ACTIVE"))
    hosp_b_mem = SimpleNamespace(hospital_id=102, hospital=SimpleNamespace(status="VERIFIED", operational_status="ACTIVE"))
    monkeypatch.setattr(events, "SessionLocal", lambda: _FakeSess(101))
    monkeypatch.setattr(institution_access_service, "get_active_staff_membership", lambda db, u: hosp_a_mem if u.id == 50 else hosp_b_mem)

    assert events.Hub._visible({"user_id": 50, "role": "hospital"}, {"hospital_id": 101, "case_id": 88}, event="INCIDENT_LOCATION_UPDATED") is True
    assert events.Hub._visible({"user_id": 51, "role": "hospital"}, {"hospital_id": 101, "case_id": 88}, event="INCIDENT_LOCATION_UPDATED") is False
    assert events.Hub._visible({"user_id": 50, "role": "hospital"}, {"hospital_id": None, "case_id": 88}, event="INCIDENT_LOCATION_UPDATED") is False

