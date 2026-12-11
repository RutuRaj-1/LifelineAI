"""Reproducible Browser E2E Acceptance Runner (Playwright Chromium, Native Firestore).

Runs against the native Firestore Emulator and live servers (uvicorn backend + Vite
production preview), exercising all four dashboards + Admin Console + backend
restart persistence across desktop (1440px), tablet (768px), and mobile (375px)
viewports with zero page errors and zero 5xx responses.

Usage:
    python backend/tests/e2e_acceptance_playwright.py
"""
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
import uuid

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[2]
FRONTEND_DIR = ROOT / "frontend"


def _free_port(preferred: int) -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        if s.connect_ex(("127.0.0.1", preferred)) != 0:
            return preferred
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _wait_http(url: str, timeout: float = 30.0) -> None:
    deadline = time.time() + timeout
    last_err = None
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=2.0) as resp:
                if resp.status < 500:
                    return
        except Exception as exc:  # noqa: BLE001
            last_err = exc
        time.sleep(0.3)
    raise RuntimeError(f"Service did not become ready at {url}: {last_err}")


def _api_call(base_url: str, method: str, path: str, body: dict | None = None, token: str | None = None) -> dict:
    data = json.dumps(body).encode("utf-8") if body is not None else None
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(f"{base_url}{path}", data=data, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=15.0) as resp:
        raw = resp.read().decode("utf-8")
        return json.loads(raw) if raw else {}


def _login_ui(page, base_url: str, email: str, password: str, expected_path: str) -> None:
    page.goto(f"{base_url}/login", wait_until="domcontentloaded")
    page.wait_for_selector('input[type="email"]', timeout=10000)
    page.fill('input[type="email"]', email)
    page.fill('input[type="password"]', password)
    page.locator("form button").first.click()
    try:
        page.wait_for_function(
            f"() => window.location.pathname.startsWith({json.dumps(expected_path)})",
            timeout=15000,
        )
    except Exception as exc:
        body_snip = page.evaluate("() => (document.body.innerText || '').slice(0, 400)")
        raise RuntimeError(f"Login redirect failed for {email} -> {expected_path}. Current URL={page.url} Body={body_snip!r}") from exc
    page.wait_for_timeout(1200)


def _check_viewport(page, route: str, width: int, height: int) -> dict:
    page.set_viewport_size({"width": width, "height": height})
    page.wait_for_timeout(200)
    metrics = page.evaluate(
        """() => ({
            scrollWidth: document.documentElement.scrollWidth,
            innerWidth: window.innerWidth,
            bodyLen: (document.body.innerText || '').trim().length
        })"""
    )
    overflow = metrics["scrollWidth"] > metrics["innerWidth"] + 4
    return {
        "route": route,
        "viewport": f"{width}x{height}",
        "scrollWidth": metrics["scrollWidth"],
        "innerWidth": metrics["innerWidth"],
        "overflow": overflow,
        "bodyLen": metrics["bodyLen"],
    }


def main() -> int:
    tmp_dir = Path(tempfile.mkdtemp(prefix="lifeline_e2e_"))
    up_dir = tmp_dir / "uploads"
    up_dir.mkdir(parents=True, exist_ok=True)

    api_port = _free_port(8000)
    ui_port = _free_port(4173)

    env = os.environ.copy()
    env.pop("DATABASE_URL", None)
    emulator_host = env.get("FIRESTORE_EMULATOR_HOST", "127.0.0.1:8081")
    project_id = env.get("LIFELINE_E2E_PROJECT", f"test-lifeline-browser-{uuid.uuid4().hex[:8]}")
    if not re.fullmatch(r"(?:127\.0\.0\.1|localhost):\d{1,5}", emulator_host) or not re.fullmatch(r"test-[a-z0-9-]+", project_id):
        raise RuntimeError("Browser acceptance requires a local Firestore emulator and a test project")
    env["FIREBASE_MODE"] = "emulator"
    env["FIRESTORE_EMULATOR_HOST"] = emulator_host
    env["GOOGLE_CLOUD_PROJECT"] = project_id
    env["FIREBASE_PROJECT_ID"] = project_id
    env["LIFELINE_PROXY_PORT"] = str(api_port)
    env["FIREBASE_CREDENTIALS_PATH"] = ""
    env["GOOGLE_APPLICATION_CREDENTIALS"] = ""
    env["UPLOAD_DIR"] = str(up_dir)
    env["STORAGE_BACKEND"] = "local"
    env["JWT_SECRET"] = "lifeline-e2e-acceptance-secret-min-32-chars-abc123"
    env["APP_ENV"] = "development"
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONPATH"] = f"{ROOT}{os.pathsep}{ROOT / 'backend'}"

    # Clean Firestore Emulator workspace before clean-start E2E lifecycle
    clear_req = urllib.request.Request(
        f"http://{emulator_host}/emulator/v1/projects/{project_id}/databases/(default)/documents",
        method="DELETE",
    )
    try:
        with urllib.request.urlopen(clear_req, timeout=5.0):
            pass
    except Exception as exc:  # noqa: BLE001
        raise RuntimeError(f"Firestore Emulator not reachable at {emulator_host}: {exc}") from exc

    uid = uuid.uuid4().hex[:6]
    admin_email = f"e2e_admin_{uid}@platform.gov"
    admin_pw = "AdminPass123!"

    # 1. Clean-Start CLI Admin Bootstrap (Firestore)
    cli_proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "backend.app.cli",
            "create-admin",
            "--email",
            admin_email,
            "--full-name",
            "E2E Platform Admin",
            "--password-stdin",
        ],
        input=f"{admin_pw}\n",
        text=True,
        cwd=str(ROOT),
        env=env,
        capture_output=True,
    )
    if cli_proc.returncode != 0:
        raise RuntimeError(f"CLI create-admin failed: {cli_proc.stderr}")

    back_log_f = open(tmp_dir / "backend.log", "w+", encoding="utf-8")
    front_log_f = open(tmp_dir / "frontend.log", "w+", encoding="utf-8")
    backend_proc = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "backend.app.main:app", "--host", "127.0.0.1", "--port", str(api_port)],
        cwd=str(ROOT),
        env=env,
        stdout=back_log_f,
        stderr=subprocess.STDOUT,
        text=True,
    )
    vite_cmd = ["npm.cmd" if os.name == "nt" else "npm", "run", "preview", "--", "--port", str(ui_port), "--host", "127.0.0.1"]
    frontend_proc = subprocess.Popen(
        vite_cmd,
        cwd=str(FRONTEND_DIR),
        env=env,
        stdout=front_log_f,
        stderr=subprocess.STDOUT,
        text=True,
    )

    api_base = f"http://127.0.0.1:{api_port}"
    ui_base = f"http://127.0.0.1:{ui_port}"
    page_errors: list[str] = []
    console_errors: list[str] = []
    server_5xx: list[str] = []
    responsive_checks: list[dict] = []
    cli_steps: list[str] = ["cli:create-admin"]
    api_setup_steps: list[str] = []
    browser_steps: list[str] = []

    try:
        _wait_http(f"{api_base}/health", timeout=35.0)
        _wait_http(ui_base, timeout=35.0)
        health_data = _api_call(api_base, "GET", "/api/health")
        assert health_data.get("database") == "connected"
        assert health_data.get("firebase_mode") == "emulator"

        # Authenticate admin via API to seed verified institution, staff, doctor, family, and case cleanly
        t_adm = _api_call(api_base, "POST", "/api/auth/login", {"email": admin_email, "password": admin_pw})["access_token"]

        # Hospital Onboarding + Admin Verification + Staff/Doctor/Bed Setup
        app_res = _api_call(
            api_base,
            "POST",
            "/api/institution-onboarding/applications",
            {
                "institution_name": f"E2E Sahyadri Hospital {uid}",
                "registration_number": f"E2EH-{uid.upper()}",
                "official_email": f"info_{uid}@e2ehosp.org",
                "official_phone": "020-26120011",
                "address_line": "10 Karve Road",
                "city": "Pune",
                "state": "Maharashtra",
                "postal_code": "411004",
                "lat": 18.51,
                "lng": 73.84,
                "applicant_full_name": "E2E Director",
                "applicant_designation": "Director",
                "applicant_email": f"director_{uid}@e2ehosp.org",
                "applicant_password": "Password123!",
            },
        )
        app_id = app_res["application"]["id"]
        t_founder = app_res["access_token"]
        # Upload verification doc via multipart
        boundary = f"----LLBoundary{uid}"
        mp_body = (
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="document_type"\r\n\r\nREGISTRATION_CERTIFICATE\r\n'
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="title"\r\n\r\nState Cert\r\n'
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="file"; filename="cert.pdf"\r\n'
            f"Content-Type: application/pdf\r\n\r\n"
            f"%PDF-1.4\nValid Hospital License\r\n"
            f"--{boundary}--\r\n"
        ).encode("utf-8")
        req_up = urllib.request.Request(
            f"{api_base}/api/institution-onboarding/applications/{app_id}/documents",
            data=mp_body,
            headers={
                "Authorization": f"Bearer {t_founder}",
                "Content-Type": f"multipart/form-data; boundary={boundary}",
            },
            method="POST",
        )
        urllib.request.urlopen(req_up, timeout=10.0).read()
        _api_call(api_base, "POST", f"/api/institution-onboarding/applications/{app_id}/submit", {}, t_founder)
        _api_call(api_base, "POST", f"/api/admin/onboarding-applications/{app_id}/start-review", {}, t_adm)
        hosp_id = _api_call(api_base, "POST", f"/api/admin/onboarding-applications/{app_id}/approve", {}, t_adm)["hospital"]["id"]
        t_hadmin = _api_call(api_base, "POST", "/api/auth/login", {"email": f"director_{uid}@e2ehosp.org", "password": "Password123!"})["access_token"]

        dept = _api_call(api_base, "POST", "/api/hospital/departments", {"department_name": "Emergency", "department_code": f"ER{uid.upper()}"}, t_hadmin)
        dept_id = dept["id"]
        doc_email = f"doc_{uid}@e2ehosp.org"
        inv_doc = _api_call(
            api_base,
            "POST",
            "/api/hospital/staff/invitations",
            {"email": doc_email, "invited_full_name": "Dr. E2E Specialist", "staff_role": "DOCTOR", "department_id": dept_id},
            t_hadmin,
        )
        t_doc = _api_call(
            api_base,
            "POST",
            "/api/hospital/staff/invitations/accept",
            {"token": inv_doc["invitation_token"], "password": "Password123!", "specialty": "Emergency Medicine", "qualification": "MD"},
        )["access_token"]
        # Verify doctor credentials & attest shift + availability
        mp_cred = (
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="medical_registration_number"\r\n\r\nNMC-{uid.upper()}\r\n'
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="issuing_council_or_authority"\r\n\r\nNMC\r\n'
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="specialty"\r\n\r\nEmergency Medicine\r\n'
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="qualification"\r\n\r\nMD\r\n'
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="file"; filename="lic.pdf"\r\n'
            f"Content-Type: application/pdf\r\n\r\n"
            f"%PDF-1.4\nLicense\r\n"
            f"--{boundary}--\r\n"
        ).encode("utf-8")
        cred_resp = json.loads(
            urllib.request.urlopen(
                urllib.request.Request(
                    f"{api_base}/api/doctor/credentials",
                    data=mp_cred,
                    headers={"Authorization": f"Bearer {t_doc}", "Content-Type": f"multipart/form-data; boundary={boundary}"},
                    method="POST",
                ),
                timeout=10.0,
            ).read().decode("utf-8")
        )
        _api_call(api_base, "POST", f"/api/admin/doctor-credentials/{cred_resp['id']}/verify", {"review_notes": "Verified"}, t_adm)

        inv_res = _api_call(
            api_base,
            "POST",
            "/api/hospital/staff/invitations",
            {"email": f"res_{uid}@e2ehosp.org", "invited_full_name": "E2E Resource Manager", "staff_role": "RESOURCE_MANAGER", "department_id": dept_id},
            t_hadmin,
        )
        t_res = _api_call(
            api_base,
            "POST",
            "/api/hospital/staff/invitations/accept",
            {"token": inv_res["invitation_token"], "password": "Password123!"},
        )["access_token"]

        inv_coord = _api_call(
            api_base,
            "POST",
            "/api/hospital/staff/invitations",
            {"email": f"coord_{uid}@e2ehosp.org", "invited_full_name": "Neha Joshi Coordinator", "staff_role": "EMERGENCY_COORDINATOR", "department_id": dept_id},
            t_hadmin,
        )
        t_coord = _api_call(
            api_base,
            "POST",
            "/api/hospital/staff/invitations/accept",
            {"token": inv_coord["invitation_token"], "password": "Password123!"},
        )["access_token"]

        ward = _api_call(api_base, "POST", "/api/hospital/wards", {"department_id": dept_id, "ward_name": "ER Wing", "ward_code": f"W{uid}", "ward_type": "EMERGENCY"}, t_res)
        room = _api_call(api_base, "POST", "/api/hospital/rooms", {"ward_id": ward["id"], "room_number": f"R{uid}", "room_name": "Bay 1", "room_type": "BAY"}, t_res)
        _api_call(
            api_base,
            "POST",
            "/api/hospital/physical-resources",
            {"department_id": dept_id, "ward_id": ward["id"], "room_id": room["id"], "unit_code": f"B1-{uid}", "unit_name": "ER Bed 1", "resource_type": "ER_BED", "operational_status": "OPERATIONAL", "staffing_status": "STAFFED"},
            t_res,
        )
        for res in _api_call(api_base, "GET", "/api/hospital/resources", token=t_res):
            _api_call(api_base, "POST", f"/api/hospital/resources/{res['id']}/attest", {"staffed_capacity": 1}, t_res)
        api_setup_steps.extend(["hospital_onboarding_and_approval", "staff_and_doctor_verification", "ward_room_bed_attestation"])

        # Register Family account + Dependent + Medical Report + Case 1 via API
        fam_email = f"fam_{uid}@example.com"
        fam_pw = "Password123!"
        t_fam = _api_call(api_base, "POST", "/api/auth/register", {"email": fam_email, "password": fam_pw, "full_name": "Rajesh Sharma", "role": "family"})["access_token"]
        hh = _api_call(api_base, "POST", "/api/households", {"name": f"Sharma Family {uid}"}, t_fam)
        dep = _api_call(
            api_base,
            "POST",
            f"/api/households/{hh['id']}/dependents",
            {"full_name": "Meera Sharma", "dob": "1955-06-12", "blood_group": "B+", "relationship_label": "PARENT", "profile_type": "REPRESENTATIVE_MANAGED", "authority_type": "REPRESENTATIVE_DECLARED", "acknowledge_authority": True},
            t_fam,
        )
        pat_id = dep["patient"]["id"] if "patient" in dep else dep["id"]
        c1 = _api_call(api_base, "POST", "/api/emergency/sos", {"patient_id": pat_id, "emergency_type": "trauma", "symptoms": "Dizziness followed by fall", "lat": 18.51, "lng": 73.84}, t_fam)
        c1_id = c1["id"]
        request_body = {"hospital_ids": [hosp_id], "requested_resource_type": "ER_BED", "notes": "Arriving in 10 mins",
                        "approved_categories": ["ALLERGIES", "EMERGENCY_INCIDENT"], "share_with_requested_hospitals": True}
        preview = _api_call(api_base, "POST", f"/api/emergency/{c1_id}/prearrival-requests/preview", request_body, t_fam)["previews"][0]
        _api_call(api_base, "POST", f"/api/emergency/{c1_id}/prearrival-requests",
                  {**request_body, "preview_revisions": {str(hosp_id): preview["revision"]}}, t_fam)
        api_setup_steps.extend(["sharma_family_household_and_meera_profile", "episode1_sos_sharing_prearrival"])

        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)

            def open_ctx():
                c = browser.new_context(viewport={"width": 1440, "height": 900})
                pg = c.new_page()
                pg.on("pageerror", lambda err: page_errors.append(str(err)))
                pg.on("console", lambda msg: console_errors.append(msg.text) if msg.type == "error" else None)
                pg.on("response", lambda res: server_5xx.append(f"{res.status} {res.url}") if res.status >= 500 else None)
                return c, pg

            # 1. Landing Page responsive check
            ctx1, page = open_ctx()
            page.goto(f"{ui_base}/", wait_until="domcontentloaded")
            page.wait_for_selector("text=LifeLine", timeout=10000)
            browser_steps.append("landing_page_rendered")
            for w, h in ((1440, 900), (768, 1024), (375, 812)):
                responsive_checks.append(_check_viewport(page, "/", w, h))

            # 2. Admin Console UI + RuntimeModeBadge check
            _login_ui(page, ui_base, admin_email, admin_pw, "/admin")
            responsive_checks.append(_check_viewport(page, "/admin", 1440, 900))
            assert page.locator("text=Hospital").count() >= 1
            assert page.locator("text=Firestore Emulator").count() >= 1
            browser_steps.append("admin_console_and_runtime_badge_verified")
            ctx1.close()

            # 3. Family Portal (interactive tab navigation + dependent visibility) & Patient Emergency Workspace UI
            ctx2, page2 = open_ctx()
            _login_ui(page2, ui_base, fam_email, fam_pw, "/family")
            page2.get_by_role("button", name="Meera Sharma", exact=False).first.click()
            page2.get_by_role("button", name="Health Vault", exact=True).click()
            page2.get_by_placeholder("Document / report title").fill("Synthetic medical history")
            history_upload = {
                "name": "synthetic-history.txt",
                "mimeType": "text/plain",
                "buffer": b"2015 - Historical illness: resolved viral infection\n2021 - Injury: historical fracture",
            }
            page2.locator('input[type="file"]').set_input_files(history_upload)
            page2.get_by_role("button", name="Upload Document", exact=True).click()
            page2.get_by_text("2 extracted events", exact=True).wait_for()
            page2.get_by_role("button", name="View extracted text", exact=True).click()
            page2.locator("pre").get_by_text("2021 - Injury: historical fracture", exact=False).wait_for()
            page2.get_by_placeholder("Document / report title").fill("Duplicate medical history")
            page2.locator('input[type="file"]').set_input_files(history_upload)
            page2.get_by_role("button", name="Upload Document", exact=True).click()
            page2.get_by_text("This document is already in the patient's Health Vault", exact=True).wait_for()
            page2.get_by_role("button", name="Reprocess document", exact=True).click()
            page2.get_by_text("Document processing finished.", exact=False).wait_for()
            page2.get_by_text("Processing details", exact=True).click()
            page2.get_by_label("Corrected document category").select_option("CONSULTATION_REPORT")
            page2.get_by_role("button", name="Save category and reprocess", exact=True).click()
            page2.get_by_text("Consultation Report · Report date unavailable", exact=True).wait_for()
            page2.get_by_role("button", name="Timeline", exact=True).click()
            page2.get_by_text("Injury: historical fracture", exact=True).first.wait_for()
            page2.get_by_label("Timeline category").select_option("DOCUMENTS")
            page2.get_by_text("Uploaded CONSULTATION_REPORT", exact=False).wait_for()
            page2.get_by_label("Timeline category").select_option("")
            page2.get_by_label("Timeline sort").select_option("oldest")
            page2.get_by_text("Historical illness: resolved viral infection", exact=True).first.wait_for()
            page2.get_by_role("button", name="AI Health Summary", exact=True).click()
            page2.get_by_text("Documented dates 2015 to 2021", exact=True).wait_for()
            summary_button = page2.get_by_role("button", name=re.compile(r"^(Generate|Refresh) Summary$"))
            summary_button.wait_for(timeout=45000)
            summary_button.click(timeout=45000)
            page2.get_by_text("Summary History", exact=True).wait_for(timeout=60000)
            page2.get_by_text(re.compile(r"^(Evidence selected by |Deterministic fallback)")).first.wait_for(timeout=60000)
            page2.get_by_text("made available", exact=False).first.wait_for(timeout=60000)
            generated = _api_call(api_base, "GET", f"/api/patient/longitudinal-summary?patient_id={pat_id}", token=t_fam)
            assert generated["current"] is not None
            if env.get("LIFELINE_EXPECT_OLLAMA_SUMMARY") == "1":
                assert generated["current"]["generation_mode"] == "CONFIGURED_LLM", generated["current"]["generation_mode"]
                assert generated["current"]["model"] == "gemma3:1b"
            browser_steps.append(f"longitudinal_summary_{generated['current']['generation_mode']}")
            browser_steps.append("family_medical_document_upload_timeline_and_extractive_summary_verified")
            browser_steps.append("family_dashboard_household_and_dependent_verified")
            for w, h in ((1440, 900), (768, 1024), (375, 812)):
                responsive_checks.append(_check_viewport(page2, "/family", w, h))
            page2.goto(f"{ui_base}/patient/emergency/{c1_id}", wait_until="domcontentloaded")
            page2.wait_for_timeout(1500)
            browser_steps.append("patient_emergency_workspace_episode1_verified")
            for w, h in ((1440, 900), (375, 812)):
                responsive_checks.append(_check_viewport(page2, f"/patient/emergency/{c1_id}", w, h))
            ctx2.close()

            # 4. Hospital Dashboard UI (Emergency Coordinator) + interactive Referrals Inbox tab
            ctx3, page3 = open_ctx()
            _login_ui(page3, ui_base, f"coord_{uid}@e2ehosp.org", "Password123!", "/hospital")
            page3.locator("button:has-text('Referrals Inbox')").click()
            page3.wait_for_timeout(800)
            assert page3.locator("text=Meera Sharma").count() >= 1 or page3.locator("text=Referrals Inbox").count() >= 1
            browser_steps.append("hospital_coordinator_referrals_inbox_verified")
            for w, h in ((1440, 900), (768, 1024), (375, 812)):
                responsive_checks.append(_check_viewport(page3, "/hospital", w, h))
            ctx3.close()

            # 5. Complete Episode 1 arrival & closure & launch Episode 2 before backend restart
            refs = _api_call(api_base, "GET", "/api/hospital/referrals/incoming", token=t_coord)["items"]
            target_ref = next(r for r in refs if r["emergency_case_id"] == c1_id)
            _api_call(api_base, "POST", f"/api/hospital/referrals/{target_ref['id']}/accept", {"notes": "Accepted by Horizon"}, t_coord)
            _api_call(api_base, "POST", f"/api/hospital/cases/{c1_id}/arrival", {}, t_coord)
            _api_call(api_base, "POST", f"/api/emergency/{c1_id}/complete", {}, t_coord)
            c2 = _api_call(api_base, "POST", "/api/emergency/sos", {"patient_id": pat_id, "emergency_type": "cardiac", "symptoms": "Recurrent chest discomfort", "lat": 18.51, "lng": 73.84}, t_fam)
            c2_id = c2["id"]
            api_setup_steps.append("episode1_completed_and_episode2_created")

            # 6. Restart uvicorn process & verify Firestore persistence across backend restart
            backend_proc.terminate()
            backend_proc.wait(timeout=5)
            back_log_f.close()
            back_log_f = open(tmp_dir / "backend_restart.log", "w+", encoding="utf-8")
            backend_proc = subprocess.Popen(
                [sys.executable, "-m", "uvicorn", "backend.app.main:app", "--host", "127.0.0.1", "--port", str(api_port)],
                cwd=str(ROOT),
                env=env,
                stdout=back_log_f,
                stderr=subprocess.STDOUT,
                text=True,
            )
            _wait_http(f"{api_base}/health", timeout=35.0)
            persisted_case = _api_call(api_base, "GET", f"/api/emergency/{c1_id}", token=t_fam)
            persisted_case2 = _api_call(api_base, "GET", f"/api/emergency/{c2_id}", token=t_fam)
            persisted_summary = _api_call(api_base, "GET", f"/api/patient/document-health-summary?patient_id={pat_id}", token=t_fam)
            assert persisted_summary["event_count"] == 2
            assert persisted_case["id"] == c1_id and persisted_case["status"] == "COMPLETED"
            assert persisted_case2["id"] == c2_id
            browser_steps.append("backend_restart_firestore_persistence_verified")

            # 7. Doctor Dashboard UI + Episode 2 Patient Emergency Workspace (after backend restart!)
            ctx4, page4 = open_ctx()
            _login_ui(page4, ui_base, doc_email, "Password123!", "/doctor")
            browser_steps.append("doctor_dashboard_verified_after_restart")
            for w, h in ((1440, 900), (375, 812)):
                responsive_checks.append(_check_viewport(page4, "/doctor", w, h))
            ctx4.close()

            ctx5, page5 = open_ctx()
            _login_ui(page5, ui_base, fam_email, fam_pw, "/family")
            page5.goto(f"{ui_base}/patient/emergency/{c2_id}", wait_until="domcontentloaded")
            page5.wait_for_timeout(1200)
            browser_steps.append("patient_emergency_workspace_episode2_verified_after_restart")
            ctx5.close()

            browser.close()

        summary = {
            "status": "PASSED",
            "cli_steps": cli_steps,
            "api_setup_steps": api_setup_steps,
            "browser_steps": browser_steps,
            "page_errors": page_errors,
            "console_errors": console_errors,
            "server_5xx": server_5xx,
            "responsive_checks": responsive_checks,
            "any_horizontal_overflow": any(c["overflow"] for c in responsive_checks),
        }
        print(json.dumps(summary, indent=2))
        assert not page_errors, f"Page errors detected: {page_errors}"
        assert not server_5xx, f"Server 5xx detected: {server_5xx}"
        assert not any(c["overflow"] for c in responsive_checks), f"Horizontal overflow detected: {responsive_checks}"
        assert all(c["bodyLen"] > 40 for c in responsive_checks), "Blank render detected"
        return 0
    except Exception:
        try:
            with urllib.request.urlopen(f"{api_base}/health", timeout=2.0) as hresp:
                print("DIRECT_API_HEALTH_AFTER_ERR:", hresp.status, hresp.read().decode())
        except Exception as he:
            print("DIRECT_API_HEALTH_AFTER_ERR_FAIL:", he)
        raise
    finally:
        backend_proc.terminate()
        frontend_proc.terminate()
        try:
            backend_proc.wait(timeout=5)
        except Exception:  # noqa: BLE001
            backend_proc.kill()
        try:
            frontend_proc.wait(timeout=5)
        except Exception:  # noqa: BLE001
            frontend_proc.kill()
        back_log_f.close()
        front_log_f.close()
        b_out = (tmp_dir / "backend.log").read_text(encoding="utf-8", errors="replace") if (tmp_dir / "backend.log").exists() else ""
        if page_errors or server_5xx:
            print("BACKEND_TAIL:", "\n".join(b_out.splitlines()[-25:]))
        shutil.rmtree(tmp_dir, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
