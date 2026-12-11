import asyncio
from datetime import datetime, timezone
from types import SimpleNamespace

import httpx

from app import models
from app.services import emergency_service, maps, resource_service


class _FakeQuery:
    def __init__(self, rows):
        self._rows = list(rows)

    def filter(self, *args, **kwargs):  # noqa: ARG002
        return self

    def order_by(self, *args, **kwargs):  # noqa: ARG002
        return self

    def all(self):
        return list(self._rows)

    def count(self):
        return len(self._rows)

    def first(self):
        return self._rows[0] if self._rows else None


def test_estimate_travel_geoapify_polyline_and_no_phi(monkeypatch):
    captured = {}

    class _FakeResp:
        status_code = 200

        def json(self):
            return {
                "features": [
                    {
                        "properties": {"distance": 4250, "time": 610},
                        "geometry": {
                            "type": "LineString",
                            "coordinates": [[73.8567, 18.5204], [73.8700, 18.5300]],
                        },
                    }
                ]
            }

    class _FakeAsyncClient:
        def __init__(self, *args, **kwargs):  # noqa: ARG002
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def get(self, url, params=None):
            captured["url"] = url
            captured["params"] = dict(params or {})
            return _FakeResp()

    monkeypatch.setattr(maps, "get_settings", lambda: SimpleNamespace(geoapify_api_key="test-key", osrm_base_url="", google_maps_api_key=""))
    monkeypatch.setattr(httpx, "AsyncClient", _FakeAsyncClient)

    res = asyncio.run(maps.estimate_travel(18.5204, 73.8567, 18.5300, 73.8700))
    assert res["available"] is True
    assert res["distance_type"] == "ROUTE_DISTANCE"
    assert res["eta_source"] == "GEOAPIFY_ROUTING"
    assert res["routing_provider"] == "Geoapify Routing"
    assert res["route_distance_km"] == 4.25
    assert res["eta_minutes"] == 10
    assert res["route_geometry"] == [[18.5204, 73.8567], [18.53, 73.87]]
    assert res["calculated_at"]
    assert res["route_error"] is None
    assert list(captured["params"].keys()) == ["waypoints", "mode", "apiKey"]


def test_estimate_travel_osrm_fallback_and_failure_honesty(monkeypatch):
    class _FakeOsrmResp:
        status_code = 200

        def json(self):
            return {
                "code": "Ok",
                "routes": [
                    {
                        "distance": 5400,
                        "duration": 780,
                        "geometry": {
                            "type": "LineString",
                            "coordinates": [[73.8567, 18.5204], [73.8800, 18.5400]],
                        },
                    }
                ],
            }

    class _FakeAsyncClientOsrm:
        def __init__(self, *args, **kwargs):  # noqa: ARG002
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def get(self, url, params=None):  # noqa: ARG002
            assert "/route/v1/driving/" in url
            return _FakeOsrmResp()

    monkeypatch.setattr(
        maps,
        "get_settings",
        lambda: SimpleNamespace(geoapify_api_key="", osrm_base_url="http://osrm.local:5000", google_maps_api_key=""),
    )
    monkeypatch.setattr(httpx, "AsyncClient", _FakeAsyncClientOsrm)

    res = asyncio.run(maps.estimate_travel(18.5204, 73.8567, 18.5400, 73.8800))
    assert res["distance_type"] == "ROUTE_DISTANCE"
    assert res["eta_source"] == "OSRM_ROUTING"
    assert res["routing_provider"] == "OSRM"
    assert res["route_distance_km"] == 5.4
    assert res["eta_minutes"] == 13
    assert res["route_geometry"] == [[18.5204, 73.8567], [18.54, 73.88]]

    # Missing coordinates stay honestly UNAVAILABLE
    unavail = asyncio.run(maps.estimate_travel(None, None, 18.54, 73.88))
    assert unavail["available"] is False
    assert unavail["distance_type"] == "UNAVAILABLE"

    # Routing network failure reports honest straight-line fallback with route_error
    class _FailAsyncClient:
        def __init__(self, *args, **kwargs):  # noqa: ARG002
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def get(self, *args, **kwargs):
            raise httpx.ConnectError("routing down", request=httpx.Request("GET", "http://osrm.local"))

    monkeypatch.setattr(httpx, "AsyncClient", _FailAsyncClient)
    fallback = asyncio.run(maps.estimate_travel(18.5204, 73.8567, 18.5400, 73.8800))
    assert fallback["distance_type"] == "STRAIGHT_LINE_DISTANCE"
    assert fallback["eta_source"] == "UNAVAILABLE"
    assert fallback["route_geometry"] is None
    assert fallback["route_distance_km"] is None
    assert fallback["eta_minutes"] is None
    assert fallback["straight_line_km"] > 0
    assert "OSRM routing failed" in (fallback["route_error"] or "")


def test_discover_hospitals_radius_functional_resources_and_exclusion(monkeypatch):
    now = datetime.now(timezone.utc)
    patient_user = SimpleNamespace(id=1, role="patient")
    case = SimpleNamespace(id=10, patient_id=1, current_lat=18.5204, current_lng=73.8567, lat=18.5204, lng=73.8567, location_source="PATIENT_DEVICE")

    hosp_near = SimpleNamespace(
        id=101,
        name="Sahyadri Verified Near Hospital",
        hospital_type="TERTIARY",
        status="VERIFIED",
        operational_status="ACTIVE",
        city="Pune",
        address="Deccan Gymkhana",
        phone="020-1111111",
        emergency_phone="020-2222222",
        lat=18.5320,  # ~1.9 km
        lng=73.8450,
    )
    hosp_far = SimpleNamespace(
        id=102,
        name="Far Verified Regional Center",
        hospital_type="GENERAL",
        status="VERIFIED",
        operational_status="ACTIVE",
        city="Pune",
        address="Hinjewadi",
        phone="020-3333333",
        emergency_phone="020-4444444",
        lat=18.5913,  # ~13.9 km
        lng=73.7389,
    )

    er_near = SimpleNamespace(
        id=501,
        hospital_id=101,
        resource_type="ER_BED",
        total=10,
        staffed_capacity=8,
        occupied_count=2,
        maintenance_count=0,
        available=6,
        operational_status="FUNCTIONAL",
        freshness_window_minutes=60,
        last_verified_at=now,
    )
    icu_near = SimpleNamespace(
        id=502,
        hospital_id=101,
        resource_type="ICU_BED",
        total=5,
        staffed_capacity=5,
        occupied_count=1,
        maintenance_count=0,
        available=4,
        operational_status="LIMITED",
        freshness_window_minutes=60,
        last_verified_at=now,
    )
    ox_unit = SimpleNamespace(
        id=601,
        hospital_id=101,
        hospital_resource_id=501,
        resource_type="OXYGEN_CYLINDER",
        unit_name="ER-O2-01",
        operational_status="AVAILABLE",
    )
    doc_near = SimpleNamespace(id=701, hospital_id=101, credential_status="VERIFIED", is_available=True)

    # Filter simulation cleanly distinguishes near vs far hospital
    class _StubDB:
        def __init__(self, verified_hospitals):
            self._hospitals = verified_hospitals
            self._current_hosp_id = None

        def get(self, model, obj_id):
            if model is models.EmergencyCase and obj_id == 10:
                return case
            return None

        def query(self, model):
            if model is models.Hospital:
                return _FakeQuery(self._hospitals)
            if model is models.ReferralRequest:
                return _FakeQuery([])
            if model is models.HospitalCapability:
                return _FakeQuery([SimpleNamespace(capability_code="TRAUMA", capability_name="Level 1 Trauma", capability_category="EMERGENCY")])
            if model is models.HospitalDepartment:
                return _FakeQuery([SimpleNamespace(department_name="Emergency Medicine")])
            if model is models.HospitalResource:
                return _ScopedQuery(self, {101: [er_near, icu_near], 102: []})
            if model is models.PhysicalResourceUnit:
                return _ScopedQuery(self, {101: [ox_unit], 102: []})
            if model is models.Doctor:
                return _ScopedQuery(self, {101: [doc_near], 102: []})
            if model is models.HospitalStaffMembership:
                return _ScopedQuery(self, {101: [SimpleNamespace(id=1)], 102: []})
            return _FakeQuery([])

    class _ScopedQuery:
        def __init__(self, parent, by_hosp):
            self.parent = parent
            self.by_hosp = by_hosp
            self._hid = None

        def filter(self, *args, **kwargs):  # noqa: ARG002
            for expr in args:
                right = getattr(expr, "right", None)
                val = getattr(right, "value", None)
                if isinstance(val, int) and val in self.by_hosp:
                    self._hid = val
            return self

        def all(self):
            if self._hid is not None:
                return list(self.by_hosp.get(self._hid, []))
            # Fall back to flattened union when attribute filtering didn't carry .right.value
            return list(self.by_hosp.get(101, []))

        def count(self):
            return len(self.all())

    monkeypatch.setattr(emergency_service, "can_access_case", lambda *a, **kw: True)
    monkeypatch.setattr(resource_service, "get_active_reserved_holds", lambda db, rid: 1 if rid == 501 else 0)

    db = _StubDB([hosp_near, hosp_far])
    res_6km = emergency_service.discover_hospitals_for_emergency(db, 10, patient_user, radius_km=6.0)
    assert res_6km["total"] == 1
    assert res_6km["hospitals"][0]["hospital_id"] == 101
    assert res_6km["hospitals"][0]["readiness_status"] == "FRESH"
    assert res_6km["hospitals"][0]["staffing_readiness"]["status"] == "AVAILABLE"
    assert "Nearby participating hospital" in res_6km["hospitals"][0]["ranking_labels"]
    assert "Emergency capacity reported" in res_6km["hospitals"][0]["ranking_labels"]
    er_summary = next(r for r in res_6km["hospitals"][0]["resource_summaries"] if r["resource_type"] == "ER_BED")
    assert er_summary["operational_status"] == "FUNCTIONAL"
    assert er_summary["usable_capacity"] >= 0

    res_20km = emergency_service.discover_hospitals_for_emergency(db, 10, patient_user, radius_km=20.0)
    assert res_20km["total"] == 2
    assert [h["hospital_id"] for h in res_20km["hospitals"]] == [101, 102]


def test_get_emergency_workspace_clinical_status_and_10_milestones(monkeypatch):
    from app.services import access_service, emergency_sharing_service, referral_service, serialize

    now = datetime.now(timezone.utc)
    user = SimpleNamespace(id=1, role="family")
    patient = SimpleNamespace(
        id=3,
        display_name="Lata Kumbhar",
        patient_user_id=None,
        profile_type="DEPENDENT",
        dob="1958-04-12",
        gender="Female",
        blood_group="O+",
        contact_phone="9999999999",
        known_allergies=None,
        known_conditions=None,
        current_medications=None,
    )
    case = SimpleNamespace(
        id=22,
        patient_id=3,
        patient=patient,
        hospital_id=None,
        hospital=None,
        doctor_id=None,
        arrived_at=None,
        initiated_by_user_id=1,
        emergency_type="cardiac",
        status="ACTIVE",
        current_lat=18.5204,
        current_lng=73.8567,
        lat=18.5204,
        lng=73.8567,
        location_source="CAREGIVER_DEVICE",
        created_at=now,
        updated_at=now,
    )

    facts = [
        SimpleNamespace(
            id=1,
            patient_id=3,
            fact_type="ALLERGY",
            fact_value="Sulfa drugs",
            clinical_status="SUSPECTED",
            effective_from=None,
            provenance_records=[SimpleNamespace(source_type="MEDICAL_REPORT")],
        ),
        SimpleNamespace(
            id=2,
            patient_id=3,
            fact_type="CONDITION",
            fact_value="Old Pneumonia",
            clinical_status="HISTORICAL",
            effective_from="2019-01-01",
            provenance_records=[],
        ),
    ]
    rxs = [
        SimpleNamespace(id=10, patient_id=3, medication_name="Aspirin", dosage="75 mg", frequency="OD", status="ACTIVE"),
        SimpleNamespace(id=11, patient_id=3, medication_name="Diclofenac", dosage="Topical", frequency="PRN", status="STOPPED"),
    ]
    reports = [
        SimpleNamespace(id=20, patient_id=3, title="Active ECG Report", report_type="ECG", report_date="2026-01-10", processing_status="INDEXED"),
    ]

    class _QueryExt(_FakeQuery):
        def limit(self, *args, **kwargs):  # noqa: ARG002
            return self

    class _WorkspaceDB:
        def get(self, model, obj_id):
            if model is models.EmergencyCase and obj_id == 22:
                return case
            if model is models.Patient and obj_id == 3:
                return patient
            return None

        def query(self, model):
            if model is models.PatientClinicalFact:
                return _QueryExt(facts)
            if model is models.PrescriptionRecord:
                return _QueryExt(rxs)
            if model is models.MedicalReport:
                return _QueryExt(reports)
            if model is models.ResourceReservation:
                return _QueryExt([])
            return _QueryExt([])

    monkeypatch.setattr(emergency_service, "can_access_case", lambda *a, **kw: True)
    monkeypatch.setattr(access_service, "get_granted_scopes", lambda *a, **kw: set(access_service.IMPLEMENTED_SCOPES))
    monkeypatch.setattr(referral_service, "expire_stale_referrals", lambda *a, **kw: None)
    monkeypatch.setattr(emergency_sharing_service, "expire_stale_sharing_grants", lambda *a, **kw: None)
    monkeypatch.setattr(serialize, "case_dict", lambda c, **kw: {"id": c.id, "patient_id": c.patient_id, "status": c.status, "emergency_type": c.emergency_type, "current_lat": c.current_lat, "current_lng": c.current_lng})

    ws = emergency_service.get_emergency_workspace(_WorkspaceDB(), 22, user)
    keys = [m["key"] for m in ws["milestones"]]
    assert keys == [
        "SOS_CREATED",
        "LOCATION_AVAILABLE",
        "LOCATION_SHARED",
        "HOSPITAL_SELECTED",
        "PREARRIVAL_SENT",
        "HOSPITAL_ACCEPTED",
        "RESERVATION_CONFIRMED",
        "PATIENT_APPROACHING",
        "ARRIVED",
        "DOCTOR_ASSIGNED",
    ]
    assert ws["milestones"][0]["done"] is True
    assert ws["milestones"][1]["done"] is True
    assert ws["patient_context"]["allergies"][0]["clinical_status"] == "SUSPECTED"
    assert ws["patient_context"]["conditions"][0]["clinical_status"] == "HISTORICAL"
    assert [m["status"] for m in ws["patient_context"]["medications"]] == ["ACTIVE", "STOPPED"]
    assert len(ws["patient_context"]["reports"]) == 1

