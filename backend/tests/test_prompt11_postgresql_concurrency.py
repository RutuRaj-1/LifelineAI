"""Prompt 11/11 PostgreSQL Row-Locking & Concurrency Verification Suite.

Executes real PostgreSQL SELECT FOR UPDATE & transactional rollback concurrency checks
ONLY when DATABASE_URL points to a live PostgreSQL instance (and psycopg2/psycopg driver is usable).
In SQLite-only local test environments, all tests skip cleanly with explicit status so PostgreSQL
validation is never fabricated or falsely inferred from SQLite locks.
"""
from concurrent.futures import ThreadPoolExecutor
import os
import uuid
import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from app.config import get_settings
from app.models import (
    Hospital,
    HospitalDepartment,
    HospitalResource,
    HospitalRoom,
    HospitalWard,
    Patient,
    PhysicalResourceUnit,
    ReferralRequest,
    User,
)
from app.services import referral_service, resource_allocation_service


_DB_URL = os.environ.get("POSTGRES_TEST_URL") or get_settings().database_url
_IS_PG = _DB_URL.startswith("postgresql")


def _pg_available() -> bool:
    if not _IS_PG:
        return False
    try:
        eng = create_engine(_DB_URL)
        with eng.connect() as conn:
            conn.execute(text("SELECT 1"))
        eng.dispose()
        return True
    except Exception:
        return False


pytestmark = pytest.mark.skipif(
    not _pg_available(),
    reason="Live PostgreSQL DATABASE_URL / driver not configured in local environment (NOT_EXECUTED).",
)


def test_postgresql_concurrent_bed_allocation_only_one_succeeds():
    eng = create_engine(_DB_URL)
    SessionPG = sessionmaker(bind=eng, autoflush=False, expire_on_commit=False)
    u = uuid.uuid4().hex[:6]
    with SessionPG() as db:
        h = Hospital(name=f"PG Concurrency {u}", address="1 PG Way", city="Pune", status="VERIFIED")
        db.add(h)
        db.flush()
        u_adm = User(email=f"pg_adm_{u}@hosp.org", password_hash="h", full_name="PG Adm", role="hospital", hospital_id=h.id)
        u_p1 = User(email=f"pg_p1_{u}@test.com", password_hash="h", full_name="P1", role="patient")
        u_p2 = User(email=f"pg_p2_{u}@test.com", password_hash="h", full_name="P2", role="patient")
        db.add_all([u_adm, u_p1, u_p2])
        db.flush()
        p1 = Patient(user_id=u_p1.id, family_code=f"PG1{u}".upper()[:10])
        p2 = Patient(user_id=u_p2.id, family_code=f"PG2{u}".upper()[:10])
        db.add_all([p1, p2])
        db.flush()
        dept = HospitalDepartment(hospital_id=h.id, department_name="ER", department_code=f"ER{u}")
        db.add(dept)
        db.flush()
        ward = HospitalWard(hospital_id=h.id, department_id=dept.id, ward_name="ER", ward_code=f"W{u}", ward_type="EMERGENCY")
        db.add(ward)
        db.flush()
        room = HospitalRoom(hospital_id=h.id, ward_id=ward.id, room_number=f"R{u}", room_name="Bay 1", room_type="ER_BAY")
        db.add(room)
        db.flush()
        hr = HospitalResource(hospital_id=h.id, resource_type="ICU_BED", total=1, available=1, staffed_capacity=1)
        db.add(hr)
        db.flush()
        bed = PhysicalResourceUnit(
            hospital_id=h.id,
            hospital_resource_id=hr.id,
            department_id=dept.id,
            ward_id=ward.id,
            room_id=room.id,
            unit_code=f"PG-BED-{u}",
            unit_name="PG ICU 1",
            resource_type="ICU_BED",
            operational_status="OPERATIONAL",
            staffing_status="STAFFED",
        )
        db.add(bed)
        db.commit()
        bed_id, h_id, adm_id, p1_id, p2_id = bed.id, h.id, u_adm.id, p1.id, p2.id

    def attempt(pat_id: int) -> str:
        with SessionPG() as db:
            try:
                resource_allocation_service.allocate_unit_atomic(
                    db, hospital_id=h_id, unit_id=bed_id, patient_id=pat_id, actor_user_id=adm_id
                )
                return "OK"
            except Exception as exc:
                return f"ERR:{type(exc).__name__}"

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(attempt, [p1_id, p2_id]))
    assert results.count("OK") == 1
    assert any(r.startswith("ERR:") for r in results)
    eng.dispose()
