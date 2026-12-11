"""Controlled, dry-run-by-default Two-Hospital Academic Demonstration Provisioning Tool.

Implements Sections 6, 7, and 10 requirements:
- Dry-run is ALWAYS the default mode; pass `--apply` only after explicit authorization and live Firestore readiness.
- Requires explicit operator-supplied manifest JSON containing user-approved addresses, coordinates,
  and coordinator/doctor email identities (never invents addresses, coordinates, or accounts).
- Reuses genuine onboarding, verification, physical inventory, and attestation services rather than bypassing workflow gates.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if str(ROOT / "backend") not in sys.path:
    sys.path.insert(0, str(ROOT / "backend"))

from backend.app.db import SessionLocal  # noqa: E402
from backend.app.models import (  # noqa: E402
    Hospital,
    HospitalDepartment,
    HospitalOnboardingApplication,
    HospitalResource,
    HospitalStaffMembership,
    User,
)
from backend.app.schemas import (  # noqa: E402
    HospitalApplicationCreateIn,
    PhysicalUnitCreateIn,
    RoomCreateIn,
    WardCreateIn,
)
from backend.app.services import (  # noqa: E402
    institution_onboarding_service,
    physical_resource_service,
    resource_service,
)


def validate_manifest(data: dict[str, Any]) -> dict[str, Any]:
    required_top = ("admin_email", "siddhi", "bharati")
    for k in required_top:
        if k not in data:
            raise ValueError(f"Manifest missing required key: '{k}'")

    for hosp_key in ("siddhi", "bharati"):
        h = data[hosp_key]
        for field in ("display_name", "coordinator_email", "address", "city", "lat", "lng"):
            val = h.get(field)
            if val is None or (isinstance(val, str) and (not val.strip() or "_" * 4 in val)):
                raise ValueError(f"{hosp_key}.{field} must be explicitly configured (placeholders disallowed).")
        lat = float(h["lat"])
        lng = float(h["lng"])
        if not (-90 <= lat <= 90 and -180 <= lng <= 180) or (lat == 0 and lng == 0):
            raise ValueError(f"{hosp_key} coordinates ({lat}, {lng}) are invalid.")
    return data


def _plan_hospital_resources(hosp_key: str) -> dict[str, Any]:
    if hosp_key == "siddhi":
        return {
            "departments": [
                {"code": "EMRG", "name": "Emergency Department"},
                {"code": "GENM", "name": "General Medicine"},
            ],
            "wards": [
                {"code": "ER-W1", "name": "Emergency Bay", "dept_code": "EMRG", "type": "EMERGENCY"},
                {"code": "GEN-W1", "name": "General Ward A", "dept_code": "GENM", "type": "GENERAL"},
            ],
            "rooms": [
                {"ward_code": "ER-W1", "number": "S-ER-01", "name": "Siddhi ER Bay 01", "type": "BAY"},
                {"ward_code": "GEN-W1", "number": "S-GEN-01", "name": "Siddhi General 01", "type": "WARD_ROOM"},
            ],
            "units": [
                {"code": "SID-ER-01", "name": "Siddhi ER Bed 01", "type": "ER_BED", "dept_code": "EMRG", "ward_code": "ER-W1", "room": "S-ER-01", "op": "MAINTENANCE", "staff": "UNSTAFFED"},
                {"code": "SID-GEN-01", "name": "Siddhi Gen Bed 01", "type": "GENERAL_BED", "dept_code": "GENM", "ward_code": "GEN-W1", "room": "S-GEN-01", "op": "OPERATIONAL", "staff": "STAFFED"},
                {"code": "SID-GEN-02", "name": "Siddhi Gen Bed 02", "type": "GENERAL_BED", "dept_code": "GENM", "ward_code": "GEN-W1", "room": "S-GEN-01", "op": "OPERATIONAL", "staff": "STAFFED"},
            ],
            "aggregates": [
                {"type": "ER_BED", "dept_code": "EMRG", "phys": 1, "staffed": 0, "occ": 0, "maint": 1, "status": "LIMITED"},
                {"type": "ICU_BED", "dept_code": "EMRG", "phys": 0, "staffed": 0, "occ": 0, "maint": 0, "status": "UNAVAILABLE"},
                {"type": "GENERAL_BED", "dept_code": "GENM", "phys": 2, "staffed": 2, "occ": 0, "maint": 0, "status": "FUNCTIONAL"},
                {"type": "VENTILATOR", "dept_code": "EMRG", "phys": 0, "staffed": 0, "occ": 0, "maint": 0, "status": "UNAVAILABLE"},
            ],
        }
    return {
        "departments": [
            {"code": "EMRG", "name": "Emergency Department"},
            {"code": "ICU", "name": "Intensive Care Unit"},
            {"code": "GENM", "name": "General Medical Ward"},
        ],
        "wards": [
            {"code": "ER-W01", "name": "ER Ward 01", "dept_code": "EMRG", "type": "EMERGENCY"},
            {"code": "ICU-W01", "name": "ICU Ward 01", "dept_code": "ICU", "type": "ICU"},
            {"code": "GEN-W01", "name": "General Ward 01", "dept_code": "GENM", "type": "GENERAL"},
        ],
        "rooms": [
            {"ward_code": "ER-W01", "number": "Room ER-01", "name": "ER Bay 01", "type": "BAY"},
            {"ward_code": "ER-W01", "number": "Room ER-02", "name": "ER Bay 02", "type": "BAY"},
            {"ward_code": "ER-W01", "number": "Room ER-03", "name": "ER Bay 03", "type": "BAY"},
            {"ward_code": "ICU-W01", "number": "ICU-01", "name": "ICU Isolation Bay 01", "type": "ICU_ROOM"},
            {"ward_code": "GEN-W01", "number": "GEN-01", "name": "General Bay 01", "type": "WARD_ROOM"},
        ],
        "units": [
            {"code": "ER-B01", "name": "Emergency Bed 01 (Reserved/Maint Fixture)", "type": "ER_BED", "dept_code": "EMRG", "ward_code": "ER-W01", "room": "Room ER-01", "op": "MAINTENANCE", "staff": "STAFFED"},
            {"code": "ER-B02", "name": "Emergency Bed 02 (Unstaffed Fixture)", "type": "ER_BED", "dept_code": "EMRG", "ward_code": "ER-W01", "room": "Room ER-01", "op": "OPERATIONAL", "staff": "UNSTAFFED"},
            {"code": "ER-B03", "name": "Emergency Bed 03", "type": "ER_BED", "dept_code": "EMRG", "ward_code": "ER-W01", "room": "Room ER-02", "op": "OPERATIONAL", "staff": "STAFFED"},
            {"code": "ER-B04", "name": "Emergency Bed 04", "type": "ER_BED", "dept_code": "EMRG", "ward_code": "ER-W01", "room": "Room ER-02", "op": "OPERATIONAL", "staff": "STAFFED"},
            {"code": "ER-B05", "name": "Emergency Bed 05", "type": "ER_BED", "dept_code": "EMRG", "ward_code": "ER-W01", "room": "Room ER-03", "op": "OPERATIONAL", "staff": "STAFFED"},
            {"code": "ICU-B01", "name": "ICU Bed 01", "type": "ICU_BED", "dept_code": "ICU", "ward_code": "ICU-W01", "room": "ICU-01", "op": "OPERATIONAL", "staff": "STAFFED"},
            {"code": "ICU-B02", "name": "ICU Bed 02", "type": "ICU_BED", "dept_code": "ICU", "ward_code": "ICU-W01", "room": "ICU-01", "op": "OPERATIONAL", "staff": "STAFFED"},
            *[
                {"code": f"GEN-B0{i}", "name": f"General Bed 0{i}", "type": "GENERAL_BED", "dept_code": "GENM", "ward_code": "GEN-W01", "room": "GEN-01", "op": "OPERATIONAL", "staff": "STAFFED"}
                for i in range(1, 9)
            ],
            {"code": "VENT-01", "name": "ICU Ventilator 01", "type": "VENTILATOR", "dept_code": "ICU", "ward_code": "ICU-W01", "room": "ICU-01", "op": "OPERATIONAL", "staff": "STAFFED"},
            {"code": "VENT-02", "name": "ICU Ventilator 02", "type": "VENTILATOR", "dept_code": "ICU", "ward_code": "ICU-W01", "room": "ICU-01", "op": "OPERATIONAL", "staff": "STAFFED"},
            {"code": "O2-01", "name": "Oxygen Point 01", "type": "OXYGEN_SUPPORT", "dept_code": "EMRG", "ward_code": "ER-W01", "room": "Room ER-02", "op": "OPERATIONAL", "staff": "STAFFED"},
            {"code": "O2-02", "name": "Oxygen Point 02", "type": "OXYGEN_SUPPORT", "dept_code": "ICU", "ward_code": "ICU-W01", "room": "ICU-01", "op": "OPERATIONAL", "staff": "STAFFED"},
        ],
        "aggregates": [
            {"type": "ER_BED", "dept_code": "EMRG", "phys": 5, "staffed": 3, "occ": 0, "maint": 0, "status": "FUNCTIONAL"},
            {"type": "ICU_BED", "dept_code": "ICU", "phys": 2, "staffed": 2, "occ": 0, "maint": 0, "status": "FUNCTIONAL"},
            {"type": "GENERAL_BED", "dept_code": "GENM", "phys": 8, "staffed": 8, "occ": 0, "maint": 0, "status": "FUNCTIONAL"},
            {"type": "VENTILATOR", "dept_code": "ICU", "phys": 2, "staffed": 2, "occ": 0, "maint": 0, "status": "FUNCTIONAL"},
            {"type": "OXYGEN_SUPPORT", "dept_code": "EMRG", "phys": 2, "staffed": 2, "occ": 0, "maint": 0, "status": "FUNCTIONAL"},
        ],
    }


def plan_or_apply(manifest: dict[str, Any], *, apply: bool = False) -> dict[str, Any]:
    validate_manifest(manifest)
    report: dict[str, Any] = {"mode": "APPLY" if apply else "DRY_RUN", "hospitals": {}}

    with SessionLocal() as db:
        admin_user = db.query(User).filter(User.email == manifest["admin_email"].strip().lower()).first()
        report["admin_user"] = {
            "email": manifest["admin_email"],
            "found": bool(admin_user and admin_user.role == "admin"),
            "user_id": admin_user.id if admin_user else None,
        }
        if apply and (not admin_user or admin_user.role != "admin"):
            raise RuntimeError("Valid platform admin user must exist before applying provisioning.")

        for hosp_key in ("siddhi", "bharati"):
            cfg = manifest[hosp_key]
            plan = _plan_hospital_resources(hosp_key)
            existing_h = db.query(Hospital).filter(Hospital.name == cfg["display_name"]).first()
            coord_email = cfg["coordinator_email"].strip().lower()
            coord_user = db.query(User).filter(User.email == coord_email).first() or db.query(User).filter(User.google_email == coord_email).first()

            entry: dict[str, Any] = {
                "display_name": cfg["display_name"],
                "existing_hospital_id": existing_h.id if existing_h else None,
                "coordinator_email": coord_email,
                "coordinator_user_found": bool(coord_user),
                "coordinates": {"lat": float(cfg["lat"]), "lng": float(cfg["lng"])},
                "planned_units_count": len(plan["units"]),
                "planned_aggregates": plan["aggregates"],
            }

            if not apply:
                entry["action"] = "REUSE" if existing_h else "CREATE_AND_VERIFY_ON_APPLY"
                report["hospitals"][hosp_key] = entry
                continue

            if not coord_user:
                raise RuntimeError(f"Authorized coordinator account not found for '{coord_email}'. Register/link account first.")

            if existing_h is None:
                payload = HospitalApplicationCreateIn(
                    institution_name=cfg["display_name"],
                    hospital_type=cfg.get("hospital_type", "GENERAL"),
                    registration_number=cfg.get("registration_number", f"ACAD-DEMO-{hosp_key.upper()}"),
                    licensing_authority="Academic Demonstration Board",
                    official_email=coord_email,
                    official_phone=cfg.get("phone", "+91-0000000000"),
                    emergency_contact_phone=cfg.get("emergency_phone", "+91-0000000000"),
                    address_line=cfg["address"],
                    city=cfg["city"],
                    state=cfg.get("state", "Maharashtra"),
                    postal_code=cfg.get("postal_code", "411000"),
                    country=cfg.get("country", "India"),
                    lat=float(cfg["lat"]),
                    lng=float(cfg["lng"]),
                    applicant_designation="Hospital Coordinator (Academic Demo)",
                )
                app, _, _ = institution_onboarding_service.create_application(
                    db,
                    payload=payload,
                    current_user=coord_user,
                )
                demo_doc_bytes = (
                    f"ACADEMIC DEMONSTRATION CONFIGURATION ONLY\n"
                    f"Institution: {cfg['display_name']}\n"
                    f"Address: {cfg['address']}, {cfg['city']}\n"
                    f"Coordinates: {cfg['lat']}, {cfg['lng']}\n"
                ).encode("utf-8")
                institution_onboarding_service.upload_verification_document(
                    db,
                    app_id=app.id,
                    document_type="INSTITUTIONAL_DECLARATION",
                    title="Academic Demonstration Verification Declaration",
                    file_bytes=demo_doc_bytes,
                    original_filename=f"{hosp_key}_academic_demo_verification.txt",
                    mime_type="text/plain",
                    user=coord_user,
                )
                institution_onboarding_service.submit_application(db, app_id=app.id, user=coord_user)
                institution_onboarding_service.start_review(db, app_id=app.id, admin_user=admin_user)
                _, existing_h = institution_onboarding_service.approve_application(
                    db,
                    app_id=app.id,
                    admin_user=admin_user,
                    notes="Academic two-hospital demonstration approval",
                )

            assert existing_h is not None
            # Create departments, wards, rooms, physical units & aggregate readiness cleanly
            dept_map: dict[str, int] = {}
            for d in plan["departments"]:
                existing_d = (
                    db.query(HospitalDepartment)
                    .filter(HospitalDepartment.hospital_id == existing_h.id, HospitalDepartment.department_code == d["code"])
                    .first()
                )
                if not existing_d:
                    existing_d = HospitalDepartment(
                        hospital_id=existing_h.id,
                        department_name=d["name"],
                        department_code=d["code"],
                        operational_status="ACTIVE",
                    )
                    db.add(existing_d)
                    db.commit()
                    db.refresh(existing_d)
                dept_map[d["code"]] = existing_d.id

            ward_map: dict[str, int] = {}
            existing_wards = physical_resource_service.list_wards(db, hospital_id=existing_h.id)
            for w in plan["wards"]:
                match_w = next((x for x in existing_wards if x.ward_code == w["code"]), None)
                if not match_w:
                    match_w = physical_resource_service.create_ward(
                        db,
                        hospital=existing_h,
                        user=coord_user,
                        payload=WardCreateIn(
                            department_id=dept_map[w["dept_code"]],
                            ward_name=w["name"],
                            ward_code=w["code"],
                            ward_type=w["type"],
                        ),
                    )
                ward_map[w["code"]] = match_w.id

            room_map: dict[str, int] = {}
            existing_rooms = physical_resource_service.list_rooms(db, hospital_id=existing_h.id)
            for rm in plan["rooms"]:
                match_rm = next((x for x in existing_rooms if x.room_number == rm["number"]), None)
                if not match_rm:
                    match_rm = physical_resource_service.create_room(
                        db,
                        hospital=existing_h,
                        payload=RoomCreateIn(
                            ward_id=ward_map[rm["ward_code"]],
                            room_number=rm["number"],
                            room_name=rm["name"],
                            room_type=rm["type"],
                        ),
                    )
                room_map[rm["number"]] = match_rm.id

            existing_units = physical_resource_service.list_physical_units(db, hospital_id=existing_h.id)
            created_units = 0
            for u in plan["units"]:
                if any(x.unit_code == u["code"] for x in existing_units):
                    continue
                physical_resource_service.create_physical_unit(
                    db,
                    hospital=existing_h,
                    user=coord_user,
                    payload=PhysicalUnitCreateIn(
                        department_id=dept_map[u["dept_code"]],
                        ward_id=ward_map[u["ward_code"]],
                        room_id=room_map[u["room"]],
                        unit_code=u["code"],
                        unit_name=u["name"],
                        resource_type=u["type"],
                        operational_status=u["op"],
                        staffing_status=u["staff"],
                    ),
                )
                created_units += 1

            for agg in plan["aggregates"]:
                res_row = (
                    db.query(HospitalResource)
                    .filter(HospitalResource.hospital_id == existing_h.id, HospitalResource.resource_type == agg["type"])
                    .first()
                )
                if not res_row:
                    res_row = HospitalResource(
                        hospital_id=existing_h.id,
                        department_id=dept_map[agg["dept_code"]],
                        resource_type=agg["type"],
                        physical_capacity=agg["phys"],
                        staffed_capacity=agg["staffed"],
                        occupied_count=agg["occ"],
                        maintenance_count=agg["maint"],
                        available=max(0, agg["staffed"] - agg["occ"] - agg["maint"]),
                        operational_status=agg["status"],
                    )
                    db.add(res_row)
                    db.commit()
                    db.refresh(res_row)
                resource_service.attest_resource(
                    db,
                    resource_id=res_row.id,
                    user=coord_user,
                    staffed_capacity=agg["staffed"],
                    occupied_count=agg["occ"],
                    maintenance_count=agg["maint"],
                    operational_status=agg["status"],
                    status_source="STAFF_ATTESTED",
                    remarks="Academic demonstration baseline attestation",
                )

            entry["action"] = "PROVISIONED"
            entry["hospital_id"] = existing_h.id
            entry["created_units"] = created_units
            report["hospitals"][hosp_key] = entry

    return report


def main() -> int:
    parser = argparse.ArgumentParser(description="Two-Hospital Demonstration Provisioning (Dry-Run by default).")
    parser.add_argument("--manifest", type=Path, required=True, help="Path to operator-approved JSON manifest.")
    parser.add_argument("--apply", action="store_true", help="Apply provisioning to configured database.")
    args = parser.parse_args()

    manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
    result = plan_or_apply(manifest, apply=args.apply)
    print(json.dumps(result, indent=2, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
