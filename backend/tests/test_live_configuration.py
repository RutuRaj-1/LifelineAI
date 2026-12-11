from unittest.mock import Mock

import pytest

from app.db import FirestoreSession
from app.models import MedicalReport
from cloud_test_config import isolated_cloud_environment


def test_cloud_suite_rejects_operational_project_before_credential_access(monkeypatch):
    monkeypatch.setenv("LIFELINE_CLOUD_TESTS", "1")
    monkeypatch.setenv("LIFELINE_CLOUD_TEST_PROJECT", "lifeline-ai-cdabc")
    with pytest.raises(RuntimeError, match="separately authorized"):
        isolated_cloud_environment()


def test_filtered_report_query_fails_without_unscoped_fallback():
    client = Mock()
    collection = client.collection.return_value
    collection.where.return_value.stream.side_effect = RuntimeError("index unavailable")
    db = FirestoreSession(client=client)
    with pytest.raises(RuntimeError, match="index unavailable"):
        db.query(MedicalReport).filter(MedicalReport.patient_id == 123).all()
    client.collection.assert_called_once_with("medical_reports")
    collection.where.assert_called_once()
    collection.stream.assert_not_called()
