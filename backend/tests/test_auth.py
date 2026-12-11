def test_register_and_login(client):
    r = client.post("/api/auth/register", json={
        "email": "alice@example.com", "password": "supersecret1", "full_name": "Alice Test", "role": "patient",
    })
    assert r.status_code == 201, r.text
    token = r.json()["access_token"]
    assert r.json()["user"]["role"] == "patient"

    r2 = client.post("/api/auth/login", json={"email": "alice@example.com", "password": "supersecret1"})
    assert r2.status_code == 200

    me = client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert me.status_code == 200
    assert me.json()["email"] == "alice@example.com"


def test_login_wrong_password(client):
    client.post("/api/auth/register", json={
        "email": "bob@example.com", "password": "supersecret1", "full_name": "Bob Test", "role": "patient",
    })
    r = client.post("/api/auth/login", json={"email": "bob@example.com", "password": "wrong"})
    assert r.status_code == 401


def test_duplicate_email_rejected(client):
    body = {"email": "dup@example.com", "password": "supersecret1", "full_name": "Dup", "role": "patient"}
    assert client.post("/api/auth/register", json=body).status_code == 201
    assert client.post("/api/auth/register", json=body).status_code == 409


def test_unauthenticated_request_rejected(client):
    r = client.get("/api/patient/me")
    assert r.status_code == 401


def test_firebase_google_login_provisioning_and_account_linking(client, monkeypatch):
    from fastapi import HTTPException
    from app.routers import auth as auth_router

    def _mock_verify(id_token: str) -> dict:
        if id_token == "valid-token-ruturaj-gmail-123456":
            return {
                "uid": "fb-uid-ruturaj",
                "email": "bhomeruturaj17@gmail.com",
                "email_verified": True,
                "name": "Ruturaj B",
            }
        if id_token == "valid-token-new-patient-123456":
            return {
                "uid": "fb-uid-newpat",
                "email": "new.google.pat@example.com",
                "email_verified": True,
                "name": "Google Patient",
            }
        if id_token == "unverified-token-1234567890123":
            raise HTTPException(403, "Google e-mail address must be verified before signing in.")
        raise HTTPException(401, "Invalid token")

    monkeypatch.setattr(auth_router, "_verify_firebase_google_id_token", _mock_verify)

    # 1. Existing family account links bhomeruturaj17@gmail.com
    r_reg = client.post(
        "/api/auth/register",
        json={
            "email": "vedant.test@example.com",
            "password": "Password123!",
            "full_name": "Vedant Kumbhar",
            "role": "family",
        },
    )
    assert r_reg.status_code == 201
    vedant_tok = r_reg.json()["access_token"]
    vedant_id = r_reg.json()["user"]["id"]

    r_link = client.post(
        "/api/auth/link-google",
        json={"id_token": "valid-token-ruturaj-gmail-123456"},
        headers={"Authorization": f"Bearer {vedant_tok}"},
    )
    assert r_link.status_code == 200, r_link.text
    assert r_link.json()["google_email"] == "bhomeruturaj17@gmail.com"

    # 2. Signing in via Google bhomeruturaj17@gmail.com logs straight into Vedant's account
    r_glogin = client.post(
        "/api/auth/google",
        json={"id_token": "valid-token-ruturaj-gmail-123456"},
    )
    assert r_glogin.status_code == 200, r_glogin.text
    assert r_glogin.json()["created"] is False
    assert r_glogin.json()["user"]["id"] == vedant_id
    assert r_glogin.json()["user"]["email"] == "vedant.test@example.com"

    # 3. Brand-new Google user creates account with Patient profile when role="patient"
    r_new = client.post(
        "/api/auth/google",
        json={"id_token": "valid-token-new-patient-123456", "role": "patient"},
    )
    assert r_new.status_code == 200, r_new.text
    assert r_new.json()["created"] is True
    assert r_new.json()["user"]["patient_id"] is not None

    # 4. Unverified or invalid token rejected cleanly
    assert client.post("/api/auth/google", json={"id_token": "unverified-token-1234567890123"}).status_code == 403
    assert client.post("/api/auth/google", json={"id_token": "bad-token-12345678901234567"}).status_code == 401
