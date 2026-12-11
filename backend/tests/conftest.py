import os
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TEST_UPLOAD_DIR = Path(tempfile.mkdtemp(prefix="lifeline-test-uploads-"))
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "backend"))
os.environ["APP_ENV"] = "test"
os.environ["DATABASE_PROVIDER"] = "firestore"
os.environ["FIREBASE_MODE"] = "emulator"
if not os.environ.get("FIREBASE_PROJECT_ID", "").startswith("test-"):
    os.environ["FIREBASE_PROJECT_ID"] = "demo-lifeline-ai"
os.environ["FIRESTORE_EMULATOR_HOST"] = os.environ.get("LIFELINE_TEST_EMULATOR_HOST", "127.0.0.1:8081")
os.environ["FIREBASE_CREDENTIALS_PATH"] = ""
os.environ["GOOGLE_APPLICATION_CREDENTIALS"] = ""
os.environ["UPLOAD_DIR"] = str(TEST_UPLOAD_DIR)
os.environ["STORAGE_BACKEND"] = "local"
os.environ["JWT_SECRET"] = "lifeline-test-secret-key-min-32-chars-long-abc123-secure"
os.environ["GEOAPIFY_API_KEY"] = ""
os.environ["GOOGLE_MAPS_API_KEY"] = ""

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.config import get_settings  # noqa: E402
from app.infrastructure.firebase.client import get_firestore_client  # noqa: E402
from app.main import app  # noqa: E402

get_settings.cache_clear()


@pytest.fixture(scope="session", autouse=True)
def _schema():
    try:
        client, mode, project_id = get_firestore_client()
        emu_host = os.environ.get("FIRESTORE_EMULATOR_HOST", "")
        if mode != "emulator" or not project_id.startswith(("demo-", "test-")) or not emu_host.startswith(("127.0.0.1:", "localhost:")):
            raise RuntimeError(
                f"Refusing destructive cleanup outside isolated emulator target (mode={mode}, project={project_id}, host={emu_host})"
            )
        for collection in client.collections():
            for document in collection.stream():
                document.reference.delete()
        yield
    except Exception as exc:
        pytest.fail(f"Firestore emulator is required for backend tests: {exc}")
    finally:
        shutil.rmtree(TEST_UPLOAD_DIR, ignore_errors=True)


@pytest.fixture()
def client():
    with TestClient(app) as c:
        yield c
