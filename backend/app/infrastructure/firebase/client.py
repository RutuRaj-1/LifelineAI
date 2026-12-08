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
        os.environ["FIRESTORE_EMULATOR_HOST"] = settings.firestore_emulator_host
        project_id = settings.firebase_project_id or "demo-lifeline-ai"
        options = {"projectId": project_id}
        app = (
            firebase_admin.initialize_app(AnonymousCredentials(), options=options)
            if not firebase_admin._apps
            else firebase_admin.get_app()
        )
        return firestore.client(app=app), "emulator", project_id

    if mode == "live":
        os.environ.pop("FIRESTORE_EMULATOR_HOST", None)
        if not settings.firebase_project_id:
            raise FirebaseConfigurationError("FIREBASE_PROJECT_ID is required in live mode")
        credential = None
        if settings.firebase_credentials_path:
            if not os.path.isfile(settings.firebase_credentials_path):
                raise FirebaseConfigurationError("FIREBASE_CREDENTIALS_PATH does not point to a readable file")
            credential = credentials.Certificate(settings.firebase_credentials_path)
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
