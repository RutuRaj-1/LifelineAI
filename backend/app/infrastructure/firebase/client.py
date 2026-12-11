"""Authenticated Cloud Firestore initialization."""
import os
from pathlib import Path
from threading import Lock

import firebase_admin
from firebase_admin import credentials, firestore

from ...config import (
    FIREBASE_ROUTING_OVERRIDES,
    OPERATIONAL_FIREBASE_PROJECT,
    _is_local_firestore_emulator_host,
    get_settings,
)


class FirebaseConfigurationError(RuntimeError):
    pass


_init_lock = Lock()
_client = None


def get_firebase_app():
    settings = get_settings()
    if settings.app_env == "test" and settings.firebase_project_id == OPERATIONAL_FIREBASE_PROJECT:
        raise FirebaseConfigurationError("Tests cannot connect to the operational Firebase project")
    if settings.firebase_mode == "emulator":
        emulator_host = os.environ.get("FIRESTORE_EMULATOR_HOST", "").strip()
        if not emulator_host and _is_local_firestore_emulator_host(settings.firestore_emulator_host):
            os.environ["FIRESTORE_EMULATOR_HOST"] = settings.firestore_emulator_host.strip()
            emulator_host = os.environ["FIRESTORE_EMULATOR_HOST"]
        if (
            not _is_local_firestore_emulator_host(emulator_host)
            or emulator_host != settings.firestore_emulator_host
            or any(os.environ.get(key, "").strip() for key in FIREBASE_ROUTING_OVERRIDES[1:])
        ):
            raise FirebaseConfigurationError("Invalid or non-local Firestore emulator endpoint")
    elif any(os.environ.get(key, "").strip() for key in FIREBASE_ROUTING_OVERRIDES):
        raise FirebaseConfigurationError("Firebase endpoint override detected")
    with _init_lock:
        try:
            app = firebase_admin.get_app("lifeline-cloud")
        except ValueError:
            path = settings.firebase_credentials_path or os.environ.get("GOOGLE_APPLICATION_CREDENTIALS", "")
            if not path or not Path(path).is_file():
                raise FirebaseConfigurationError("Configure a readable Firebase service account file")
            try:
                credential = credentials.Certificate(path)
            except (OSError, ValueError, KeyError):
                raise FirebaseConfigurationError("Could not load the Firebase service account file") from None
            if credential.project_id != settings.firebase_project_id:
                raise FirebaseConfigurationError("Firebase service account project differs from configured project")
            app = firebase_admin.initialize_app(
                credential, options={"projectId": settings.firebase_project_id}, name="lifeline-cloud",
            )
        if app.project_id != settings.firebase_project_id:
            raise FirebaseConfigurationError("Firebase application project differs from configured project")
        return app


def get_firestore_client():
    global _client
    app = get_firebase_app()
    with _init_lock:
        if _client is None:
            _client = firestore.client(app=app, database_id="(default)")
    return _client, get_settings().firebase_mode, app.project_id


def check_firestore_health() -> bool:
    try:
        client, _, _ = get_firestore_client()
        client.collection("_lifeline_health").limit(1).get(timeout=3, retry=None)
        return True
    except Exception:
        return False
