"""Prompt 11/11 Security & Defensive Hardening Regression Suite.

Validates Prompt 11 security closures:
- Login brute-force throttling (HTTP 429) & isolated per-account bucket clearing
- Expired / tampered JWT rejection
- Production JWT placeholder & .env.example default secret rejection
- Safe local storage path traversal containment & fail-closed Firebase signed URLs
- Upload MIME + magic-byte validation across medical reports, discharge docs, onboarding docs, and audio
- Admin PHI / clinical / handover / AI evidence / sign-off isolation (strict HTTP 403)
- Safe non-secret /health and /api/health capability telemetry
"""
import asyncio
from datetime import datetime, timedelta, timezone
import uuid

from fastapi import HTTPException
import jwt
from pydantic import ValidationError
import pytest

from app.config import Settings, get_settings
from app.db import SessionLocal
from app.models import (
    ClinicalHandover,
    EmergencyCase,
    EmergencyIncidentReport,
    Hospital,
    Patient,
    User,
)
from app.routers import auth as auth_router
from app.security import create_token, hash_password
from app.services import storage
from app.services.pipeline_services import DbServices


def _auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def test_login_bruteforce_rate_limit_and_reset(client):
    u = uuid.uuid4().hex[:6]
    email = f"brute_{u}@example.com"
    clean_email = f"clean_{u}@example.com"
    with SessionLocal() as db:
        db.add(User(email=email, password_hash=hash_password("ValidPass123!"), full_name="Brute Target", role="patient"))
        db.add(User(email=clean_email, password_hash=hash_password("ValidPass123!"), full_name="Other User", role="patient"))
        db.commit()

    auth_router._failed_login_attempts.clear()
    for _ in range(10):
        r = client.post("/api/auth/login", json={"email": email, "password": "WrongPassword!"})
        assert r.status_code == 401

    blocked = client.post("/api/auth/login", json={"email": email, "password": "ValidPass123!"})
    assert blocked.status_code == 429

    ok_other = client.post("/api/auth/login", json={"email": clean_email, "password": "ValidPass123!"})
    assert ok_other.status_code == 200
    auth_router._failed_login_attempts.clear()


def test_jwt_tampering_expiry_and_production_secret_guard(client):
    s = get_settings()
    u = uuid.uuid4().hex[:6]
    with SessionLocal() as db:
        usr = User(email=f"jwt_{u}@example.com", password_hash=hash_password("ValidPass123!"), full_name="JWT User", role="patient")
        db.add(usr)
        db.commit()
        db.refresh(usr)
        valid_tok = create_token(usr)

    assert client.get("/api/auth/me", headers=_auth(valid_tok)).status_code == 200

    tampered = valid_tok[:-4] + ("abcd" if not valid_tok.endswith("abcd") else "wxyz")
    assert client.get("/api/auth/me", headers=_auth(tampered)).status_code == 401

    expired_tok = jwt.encode(
        {
            "sub": str(usr.id),
            "role": "patient",
            "exp": datetime.now(timezone.utc) - timedelta(minutes=5),
        },
        s.jwt_secret,
        algorithm=s.jwt_algorithm,
    )
    assert client.get("/api/auth/me", headers=_auth(expired_tok)).status_code == 401

    for bad_secret in (
        "dev-insecure-change-me",
        "REPLACE_WITH_SECURE_RANDOM_32_BYTE_SECRET",
        "lifeline-dev-secret-key-min-32-chars-long-abc123-secure",
        "short",
    ):
        with pytest.raises(ValidationError):
            Settings(app_env="production", jwt_secret=bad_secret)

    prod_cfg = Settings(app_env="production", jwt_secret="b3e9f8c7a6d5e4f3928172635445362718293a4b5c6d7e8f9a0b1c2d3e4f5a6b")
    assert prod_cfg.app_env == "production"


def test_storage_path_traversal_and_fail_closed_firebase_signed_url():
    assert storage.local_path("local://../../outside_secret.txt") is None
    assert storage.local_path("../../outside_secret.txt") is None

    orig_backend = get_settings().storage_backend
    object.__setattr__(get_settings(), "storage_backend", "firebase")
    try:
        with pytest.raises(HTTPException) as fb_exc:
            storage.firebase_signed_url("patients/1/secret.pdf")
        assert fb_exc.value.status_code == 503
    finally:
        object.__setattr__(get_settings(), "storage_backend", orig_backend)


def test_upload_magic_byte_and_xss_payload_rejection(client):
    u = uuid.uuid4().hex[:6]
    with SessionLocal() as db:
        u_pat = User(email=f"up_pat_{u}@example.com", password_hash="h", full_name="Upload Pat", role="patient")
        db.add(u_pat)
        db.flush()
        pat = Patient(user_id=u_pat.id, family_code=f"UP{u}".upper()[:10], consent_ai_summary=True)
        db.add(pat)
        db.flush()
        case = EmergencyCase(patient_id=pat.id, emergency_type="cardiac", status="REQUESTED")
        db.add(case)
        db.commit()
        tok = create_token(u_pat)
        case_id = case.id

    r_exe = client.post(
        "/api/report/upload",
        headers=_auth(tok),
        data={"title": "Fake PDF", "report_type": "Lab Report"},
        files={"file": ("evil.pdf", b"MZ\x90\x00\x03\x00\x00\x00PE", "application/pdf")},
    )
    assert r_exe.status_code in (400, 415)

    r_xss = client.post(
        "/api/report/upload",
        headers=_auth(tok),
        data={"title": "XSS Report", "report_type": "Other"},
        files={"file": ("payload.txt", b"<html><script>alert(1)</script></html>", "text/plain")},
    )
    assert r_xss.status_code in (400, 415)

    r_pdf = client.post(
        "/api/report/upload",
        headers=_auth(tok),
        data={"title": "Real ECG PDF", "report_type": "ECG"},
        files={"file": ("ecg.pdf", b"%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF", "application/pdf")},
    )
    assert r_pdf.status_code == 201

    r_bad_audio = client.post(
        f"/api/emergency/{case_id}/incidents/audio",
        headers=_auth(tok),
        data={"transcript_text": "bad file"},
        files={"audio": ("bad.webm", b"\x7fELF\x02\x01\x01\x00", "audio/webm")},
    )
    assert r_bad_audio.status_code in (400, 415)

    app_res = client.post(
        "/api/institution-onboarding/applications",
        json={
            "institution_name": f"Sec Check Hosp {u}",
            "registration_number": f"REG-{u.upper()}",
            "official_email": f"info_{u}@sechosp.org",
            "official_phone": "020-26120000",
            "address_line": "1 Safe Way",
            "city": "Pune",
            "state": "Maharashtra",
            "postal_code": "411001",
            "applicant_full_name": "Sec Applicant",
            "applicant_designation": "Director",
            "applicant_email": f"sec_app_{u}@hosp.org",
            "applicant_password": "Password123!",
        },
    )
    assert app_res.status_code == 201
    app_id = app_res.json()["application"]["id"]
    app_tok = app_res.json()["access_token"]
    r_doc_xss = client.post(
        f"/api/institution-onboarding/applications/{app_id}/documents",
        headers=_auth(app_tok),
        data={"document_type": "REGISTRATION_CERTIFICATE", "title": "Bad"},
        files={"file": ("script.pdf", b"<svg onload=alert(1)>", "application/pdf")},
    )
    assert r_doc_xss.status_code in (400, 415)


def test_admin_phi_clinical_handover_and_evidence_access_strictly_denied(client):
    u = uuid.uuid4().hex[:6]
    with SessionLocal() as db:
        u_pat = User(email=f"phi_p_{u}@example.com", password_hash="h", full_name="PHI Patient", role="patient")
        u_adm = User(email=f"phi_adm_{u}@example.com", password_hash="h", full_name="PHI Admin", role="admin")
        db.add_all([u_pat, u_adm])
        db.flush()
        pat = Patient(user_id=u_pat.id, family_code=f"PH{u}".upper()[:10], consent_ai_summary=True)
        db.add(pat)
        db.flush()
        hosp = Hospital(name=f"PHI Hosp {u}", address="9 Med St", city="Pune", status="VERIFIED")
        db.add(hosp)
        db.flush()
        case = EmergencyCase(patient_id=pat.id, hospital_id=hosp.id, emergency_type="stroke", status="ACCEPTED")
        db.add(case)
        db.flush()
        ho = ClinicalHandover(
            emergency_case_id=case.id,
            version=1,
            status="DRAFT",
            handover_data={"chief_complaint": "Slurred speech"},
        )
        rep = EmergencyIncidentReport(
            emergency_case_id=case.id,
            reporter_user_id=u_pat.id,
            reporter_type="PATIENT",
            report_type="VOICE_TRANSCRIPTION",
            reported_text="Chest pain update",
            audio_storage_url=f"local://audio/{u}/clip.webm",
        )
        db.add_all([ho, rep])
        db.commit()
        adm_tok = create_token(u_adm)
        adm_id = u_adm.id
        pid, cid, hid, rid = pat.id, case.id, ho.id, rep.id

    assert client.get(f"/api/emergency/{cid}/handover", headers=_auth(adm_tok)).status_code == 403
    assert client.get(f"/api/emergency/{cid}/handover/{hid}", headers=_auth(adm_tok)).status_code == 403
    assert client.get(f"/api/emergency/{cid}/incidents/{rid}/audio", headers=_auth(adm_tok)).status_code == 403
    assert client.post(f"/api/emergency/{cid}/outcome", headers=_auth(adm_tok), json={"disposition": "ADMITTED"}).status_code == 403

    with pytest.raises(PermissionError):
        asyncio.run(DbServices().load_authorized_evidence(patient_id=pid, requesting_user_id=adm_id, case_id=cid))


def test_health_endpoints_expose_verified_capabilities_without_secrets(client):
    for path in ("/health", "/api/health"):
        r = client.get(path)
        assert r.status_code == 200
        body = r.json()
        assert body["status"] == "ok"
        assert body["database"] in ("connected", "ok")
        assert body["storage"] in ("ready", "ok")
        caps = body["capabilities"]
        assert caps["ai_provider"] in ("ollama", "ollama_configured", "openai", "deterministic_fallback")
        assert caps["sms_push"] == "mocked_in_app_only"
        serialized = str(body).lower()
        assert "jwt_secret" not in serialized
        assert "openai_api_key" not in serialized
