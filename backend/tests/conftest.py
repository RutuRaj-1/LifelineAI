import os
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TEST_UPLOAD_DIR = ROOT / "backend" / ".test_uploads"
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "backend"))
os.environ.setdefault("DATABASE_URL", f"sqlite:///{ROOT / 'backend' / 'test.db'}")
os.environ.setdefault("UPLOAD_DIR", str(TEST_UPLOAD_DIR))
os.environ.setdefault("JWT_SECRET", "lifeline-test-secret-key-min-32-chars-long-abc123-secure")
os.environ["GEOAPIFY_API_KEY"] = ""
os.environ["GOOGLE_MAPS_API_KEY"] = ""

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.config import get_settings  # noqa: E402
from app.db import Base, engine  # noqa: E402
from app.main import app  # noqa: E402

get_settings.cache_clear()


@pytest.fixture(scope="session", autouse=True)
def _schema():
    engine.dispose()
    db_file = ROOT / "backend" / "test.db"
    if db_file.exists():
        try:
            db_file.unlink()
        except Exception:
            pass
    if TEST_UPLOAD_DIR.exists():
        shutil.rmtree(TEST_UPLOAD_DIR, ignore_errors=True)
    TEST_UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    Base.metadata.create_all(bind=engine)
    yield
    engine.dispose()
    if db_file.exists():
        try:
            db_file.unlink()
        except Exception:
            pass
    if TEST_UPLOAD_DIR.exists():
        shutil.rmtree(TEST_UPLOAD_DIR, ignore_errors=True)


@pytest.fixture()
def client():
    with TestClient(app) as c:
        yield c
