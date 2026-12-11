"""Guard destructive integration fixtures before importing the application."""
import json
import os
import re
from pathlib import Path


def isolated_cloud_environment():
    if os.environ.get("LIFELINE_CLOUD_TESTS") != "1":
        raise RuntimeError("Cloud integration requires LIFELINE_CLOUD_TESTS=1")
    project = os.environ.get("LIFELINE_CLOUD_TEST_PROJECT", "")
    if project == "lifeline-ai-cdabc" or not re.fullmatch(r"lifeline-test-[a-z0-9-]{1,16}", project):
        raise RuntimeError("Use a separately authorized lifeline-test-* Firebase project")
    path = Path(os.environ.get("LIFELINE_CLOUD_TEST_CREDENTIALS", ""))
    try:
        credential = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise RuntimeError("A separate Cloud Firestore test service-account file is required") from None
    if credential.get("type") != "service_account" or credential.get("project_id") != project:
        raise RuntimeError("Cloud test credentials do not belong to the selected test project")
    return {
        "APP_ENV": "test",
        "FIREBASE_MODE": "live",
        "FIREBASE_PROJECT_ID": project,
        "GOOGLE_CLOUD_PROJECT": project,
        "FIREBASE_CREDENTIALS_PATH": str(path.resolve()),
        "GOOGLE_APPLICATION_CREDENTIALS": "",
        "STORAGE_BACKEND": "local",
    }
