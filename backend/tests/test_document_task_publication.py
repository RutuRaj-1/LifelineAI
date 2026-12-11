from types import SimpleNamespace
from unittest.mock import MagicMock

from app.services import document_tasks


def test_reprocess_publishes_task_result_with_the_document(tmp_path, monkeypatch):
    original = tmp_path / "fixture.pdf"
    original.write_bytes(b"fixture")
    report = SimpleNamespace(
        id=7, patient_id=3, source_version=2, document_task_id=44, storage_url="local://fixture.pdf",
        processing_status="PROCESSED", medical_extraction_status="COMPLETE", medical_event_count=2,
        processing_error=None, report_type="MEDICAL_HISTORY",
    )
    task = SimpleNamespace(
        id=44, task_status="RUNNING", attempt_count=1, medical_report_id=7, requested_by_user_id=5,
        patient_id=3, document_version=2, reprocess_document=True,
        requested_report_type="CONSULTATION_REPORT", completed_at=None,
    )
    user = SimpleNamespace(id=5)
    session = MagicMock()
    session.__enter__.return_value = session
    session.get.side_effect = [task, report, user]
    monkeypatch.setattr(document_tasks, "SessionLocal", lambda: session)
    monkeypatch.setattr(document_tasks.storage, "local_path", lambda _: original)
    monkeypatch.setattr(document_tasks.access_service, "has_patient_scope", lambda *args: True)

    def process(db, source, **kwargs):
        assert kwargs["reprocess"] is True
        assert kwargs["requested_report_type"] == "CONSULTATION_REPORT"
        assert source.report_type == "MEDICAL_HISTORY"
        kwargs["on_publish"](source)
        assert task.task_status == "COMPLETED"
        db.commit()

    monkeypatch.setattr(document_tasks.document_ingestion_service, "process_report_document", process)
    assert document_tasks.execute(44, 1) == (3, 5)
    session.commit.assert_called_once()


def test_replaced_document_task_cannot_publish(monkeypatch):
    task = SimpleNamespace(
        id=44, task_status="RUNNING", attempt_count=1, medical_report_id=7, requested_by_user_id=5,
        patient_id=3, document_version=2, completed_at=None,
    )
    report = SimpleNamespace(patient_id=3, source_version=2, document_task_id=45)
    session = MagicMock()
    session.__enter__.return_value = session
    session.get.side_effect = [task, report, None]
    monkeypatch.setattr(document_tasks, "SessionLocal", lambda: session)
    assert document_tasks.execute(44, 1) is None
    assert task.task_status == "SUPERSEDED"
    session.commit.assert_called_once()
