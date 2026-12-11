"""Offline unit tests for Family Demo Manifest validation, 52-event extraction, and importer safety."""
from pathlib import Path
import sys
from unittest.mock import MagicMock

import pytest

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from ai.ocr import extract_document  # noqa: E402
from backend.app.services.document_intelligence import extract_candidates  # noqa: E402


def test_source_pdfs_extract_expected_timeline_events():
    root = ROOT / "demo_dataset" / "LifeLine_AI_Family_Demo_Data_Pack" / "source_reports"
    if not root.is_dir():
        pytest.skip("Local demo_dataset directory not present on runner")

    counts = {}
    for folder in ("Vedant", "Vandana", "Lata", "Akansha"):
        total = 0
        for pdf in sorted((root / folder).glob("*.pdf")):
            ext = extract_document(pdf)
            assert ext["processing_status"] == "PROCESSED"
            cands, status = extract_candidates(ext["pages"], pdf.stem.split("_")[-1])
            assert status == "EXTRACTED"
            assert all(c["date_precision"] == "DAY" and c["event_start_date"] for c in cands)
            total += len(cands)
        counts[folder] = total

    assert counts == {"Vedant": 12, "Vandana": 13, "Lata": 16, "Akansha": 11}


def test_manifest_validation_and_dry_run_never_writes():
    manifest_path = ROOT / "demo_dataset" / "family_import_manifest.json"
    if not manifest_path.is_file():
        pytest.skip("Local manifest not present on runner")

    from scripts.import_family_demo_data import load_and_validate_manifest, plan_or_apply_import

    manifest = load_and_validate_manifest(manifest_path)
    assert len(manifest["members"]) == 4

    # Mock clean DB session returning verified member identities and zero existing items
    fake_db = MagicMock()
    users = {
        1: MagicMock(id=1, email="vedantkumbhar@gmail.com"),
        2: MagicMock(id=2, email="vandanakumbhar@gmail.com"),
        3: MagicMock(id=3, email="latakumbhar@gmail.com"),
        4: MagicMock(id=4, email="akanshakumbhar@gmail.com"),
    }
    patients = {
        1: MagicMock(id=1, user_id=1, display_name="Vedant Chimanlal Kumbhar"),
        2: MagicMock(id=2, user_id=2, display_name="Vandana Chimanlal Kumbhar"),
        3: MagicMock(id=3, user_id=3, display_name="Lata Kumbhar"),
        4: MagicMock(id=4, user_id=4, display_name="Akansha Kumbhar"),
    }
    household = MagicMock(id=1, name="Kumbhar Family", owner_user_id=1)

    def fake_get(model, obj_id):
        name = getattr(model, "__name__", "")
        if name == "Household":
            return household if obj_id == 1 else None
        if name == "User":
            return users.get(obj_id)
        if name == "Patient":
            return patients.get(obj_id)
        return None

    fake_db.get.side_effect = fake_get
    q = fake_db.query.return_value
    q.filter.return_value = q
    q.all.return_value = []
    q.first.return_value = MagicMock(membership_status="ACTIVE")

    result = plan_or_apply_import(fake_db, manifest, apply=False)
    assert result["mode"] == "DRY_RUN"
    assert set(result["members"].keys()) == {"DEMO-VED", "DEMO-VAN", "DEMO-LAT", "DEMO-AKA"}
    assert all(
        n["action"] == "DEFERRED_REQUIRES_MEMBER_SESSION"
        for n in result["members"]["DEMO-AKA"]["care_notes"]
    )
    assert fake_db.add.call_count == 0
    assert fake_db.commit.call_count == 0
