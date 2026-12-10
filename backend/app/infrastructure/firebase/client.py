"""Firebase Admin SDK initialization with strict emulator/live separation."""
from __future__ import annotations

import os
from functools import lru_cache

import firebase_admin
from firebase_admin import credentials, firestore
from google.auth.credentials import AnonymousCredentials

from ...config import get_settings


class FirebaseConfigurationError(RuntimeError):
    pass


@lru_cache
def get_firestore_client():
    settings = get_settings()
    mode = settings.firebase_mode.strip().lower()

    if mode == "emulator":
        host = (settings.firestore_emulator_host or "").strip()
        if not host or not (host.startswith("127.0.0.1:") or host.startswith("localhost:")):
            raise FirebaseConfigurationError("Emulator mode requires localhost FIRESTORE_EMULATOR_HOST")
        project_id = (settings.firebase_project_id or "demo-lifeline-ai").strip()
        if project_id.lower() == "lifeline-ai-cdabc":
            raise FirebaseConfigurationError("Emulator mode cannot target live project 'lifeline-ai-cdabc'")
        os.environ["FIRESTORE_EMULATOR_HOST"] = host
        options = {"projectId": project_id}
        app = (
            firebase_admin.initialize_app(AnonymousCredentials(), options=options)
            if not firebase_admin._apps
            else firebase_admin.get_app()
        )
        return firestore.client(app=app), "emulator", project_id

    if mode == "live":
        if (settings.firestore_emulator_host or "").strip() or os.environ.get("FIRESTORE_EMULATOR_HOST", "").strip():
            raise FirebaseConfigurationError(
                "Active FIRESTORE_EMULATOR_HOST is forbidden when FIREBASE_MODE=live"
            )
        os.environ.pop("FIRESTORE_EMULATOR_HOST", None)
        if not settings.firebase_project_id:
            raise FirebaseConfigurationError("FIREBASE_PROJECT_ID is required in live mode")
        credential = None
        cred_path = (settings.firebase_credentials_path or "").strip() or os.environ.get("GOOGLE_APPLICATION_CREDENTIALS", "").strip()
        if cred_path:
            if not os.path.isfile(cred_path):
                raise FirebaseConfigurationError("Firebase credentials path does not point to a readable file")
            credential = credentials.Certificate(cred_path)
        app = (
            firebase_admin.initialize_app(credential, options={"projectId": settings.firebase_project_id})
            if not firebase_admin._apps
            else firebase_admin.get_app()
        )
        return firestore.client(app=app), "live", settings.firebase_project_id

    raise FirebaseConfigurationError("FIREBASE_MODE must be emulator or live")


def check_firestore_health() -> bool:
    try:
        client, _, _ = get_firestore_client()
        client.collection("_lifeline_health").limit(1).get()
        return True
    except Exception:
        return False
