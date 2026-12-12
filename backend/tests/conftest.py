import os
import sys
import tempfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(Path(__file__).resolve().parent), str(ROOT), str(ROOT / "backend")]
from cloud_test_config import isolated_cloud_environment
CLOUD = os.environ.get("LIFELINE_CLOUD_TESTS") == "1"
os.environ.update(
    APP_ENV="test", DATABASE_PROVIDER="firestore", FIREBASE_MODE="live",
    FIRESTORE_EMULATOR_HOST="",
    FIREBASE_PROJECT_ID="lifeline-ai-cdabc", FIREBASE_CREDENTIALS_PATH="",
    GOOGLE_APPLICATION_CREDENTIALS="", STORAGE_BACKEND="local",
    JWT_SECRET="lifeline-test-secret-key-min-32-chars-long-abc123-secure",
    GEOAPIFY_API_KEY="", GOOGLE_MAPS_API_KEY="",
)
if CLOUD:
    try:
        os.environ.update(isolated_cloud_environment())
    except RuntimeError as exc:
        raise pytest.UsageError(str(exc)) from None


OFFLINE_TESTS = {
    "test_config",
    "test_doctor_six_agent_finalization",
    "test_document_task_publication",
    "test_emergency_phase01_reconstruction",
    "test_emergency_phase02_journey",
    "test_family_demo_importer",
    "test_hospital_command_centre_and_ai",
    "test_live_configuration",
    "test_local_runtime_providers",
}
OFFLINE_FUNCTIONS = {
    "test_live_configuration_rejects_endpoint_overrides",
    "test_document_dates_and_unverified_candidates",
    "test_mixed_pdf_attempts_ocr_for_missing_text_pages",
    "test_labelled_synthetic_document_profiles",
    "test_six_agent_safety_contracts_and_read_only_guards",
    "test_validator_rejects_fabricated_refs_directives_and_verification_inflation",
}


def pytest_configure(config):
    config.addinivalue_line("markers", "cloud_integration: requires an authorized empty Cloud Firestore test project")


def pytest_collection_modifyitems(items):
    for item in items:
        if item.path.stem not in OFFLINE_TESTS and getattr(item, "originalname", item.name) not in OFFLINE_FUNCTIONS:
            item.add_marker(pytest.mark.cloud_integration)


@pytest.fixture(autouse=True)
def require_cloud_guard(request):
    if request.node.get_closest_marker("cloud_integration"):
        request.getfixturevalue("verified_cloud_project")


@pytest.fixture(scope="session")
def verified_cloud_project():
    if not CLOUD:
        pytest.skip("Cloud integration requires opt-in, credentials and an authorized empty lifeline-test-* project")
    from app.infrastructure.firebase.client import get_firestore_client

    firestore, _, project = get_firestore_client()
    expected = os.environ["LIFELINE_CLOUD_TEST_PROJECT"]
    if project != expected or firestore.project != expected or expected == "lifeline-ai-cdabc":
        pytest.fail("Cloud test project identity verification failed")
    if next(iter(firestore.collections()), None) is not None:
        pytest.fail("The cloud integration suite requires an empty dedicated test database")
    with tempfile.TemporaryDirectory(prefix="lifeline-test-uploads-") as upload_dir:
        from app.config import get_settings
        get_settings().upload_dir = upload_dir
        yield


@pytest.fixture()
def client(verified_cloud_project):
    from app.main import app

    with TestClient(app) as test_client:
        yield test_client
