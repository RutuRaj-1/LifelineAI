"""Medical Document Ingestion, OCR Lifecycle & Patient-Isolated Chunk Indexing Service (Prompt 09)."""
from datetime import datetime, timezone
import hashlib
import logging
from pathlib import Path

from ..db import FirestoreSession as Session

from ai.chunking import chunk_pages, normalize_text
from ai.embeddings import get_embedder
from ai.ocr import extract_document

from ..config import get_settings
from ..models import MedicalDocumentChunk, MedicalReport, MedicalTimelineEvent, Patient, User
from . import access_service, document_intelligence, storage

logger = logging.getLogger("lifeline.document_ingestion")


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _compute_sha256(path: Path | None, text: str | None = None) -> str | None:
    if path and path.exists():
        h = hashlib.sha256()
        with path.open("rb") as fh:
            for block in iter(lambda: fh.read(65536), b""):
                h.update(block)
        return h.hexdigest()
    if text:
        return hashlib.sha256(text.encode("utf-8", errors="ignore")).hexdigest()
    return None


def _invalidate_report_chunks(db: Session, report_id: int) -> None:
    db.query(MedicalDocumentChunk).filter(
        MedicalDocumentChunk.medical_report_id == report_id,
        MedicalDocumentChunk.is_active == True,  # noqa: E712
    ).update({"is_active": False}, synchronize_session=False)


def _revalidate_upload_access(db: Session, actor_user: User | None, patient_id: int) -> None:
    if actor_user is not None:
        # Denial writes its audit record. Keep that commit away from staged derived data.
        with Session(client=db.client) as auth_db:
            access_service.require_patient_scope(auth_db, actor_user, patient_id, "MEDICAL_REPORT_UPLOAD")


def process_report_document(
    db: Session,
    report: MedicalReport,
    *,
    file_path: Path | None = None,
    reprocess: bool = False,
    actor_user: User | None = None,
    require_upload_scope: bool = False,
    model_assisted: bool = False,
    on_publish=None,
    requested_report_type: str | None = None,
) -> MedicalReport:
    """
    Runs truthful document extraction, chunking, and patient-isolated embedding storage.
    Never fabricates OCR text and marks failed/empty/unsupported documents honestly.
    """
    now = utc_now()
    prev_status = report.processing_status
    previous_ocr = (report.ocr_status, report.extraction_method, report.page_count)

    resolved_path = file_path
    if resolved_path is None and report.storage_url:
        resolved_path = storage.local_path(report.storage_url)

    content_hash = _compute_sha256(resolved_path, report.extracted_text)

    # Idempotency / duplicate-chunk prevention: if unchanged and already cleanly indexed, skip duplicate indexing
    if (
        not reprocess
        and report.content_hash
        and content_hash == report.content_hash
        and prev_status == "PROCESSED"
    ):
        existing_count = (
            db.query(MedicalDocumentChunk)
            .filter(
                MedicalDocumentChunk.medical_report_id == report.id,
                MedicalDocumentChunk.is_active == True,  # noqa: E712
            )
            .count()
        )
        if existing_count > 0:
            if on_publish:
                on_publish(report)
                db.commit()
            return report

    report.processing_status = "PROCESSING"
    db.flush()

    pages: list[tuple[int | None, str]] = []
    if resolved_path and resolved_path.exists():
        ext_res = extract_document(resolved_path)
        text = ext_res["text"]
        report.ocr_status = ext_res["ocr_status"]
        report.extraction_method = ext_res["extraction_method"]
        report.page_count = ext_res["page_count"]
        report.processing_error = ext_res["error"]
        pages = ext_res["pages"]
        status_target = ext_res["processing_status"]
    elif (report.extracted_text or "").strip():
        text = report.extracted_text.strip()
        report.ocr_status = report.ocr_status or "ok"
        report.extraction_method = report.extraction_method or "INLINE_TEXT"
        report.page_count = report.page_count or 1
        report.processing_error = None
        pages = [(1, text)]
        status_target = "PROCESSED"
    else:
        text = ""
        report.ocr_status = "error"
        report.extraction_method = "NONE"
        report.processing_error = "Stored document file could not be accessed on disk."
        status_target = "FAILED"

    if reprocess and on_publish and prev_status == "PROCESSED" and (status_target != "PROCESSED" or not text.strip()):
        report.ocr_status, report.extraction_method, report.page_count = previous_ocr
        report.processing_status = prev_status
        _revalidate_upload_access(db, actor_user, report.patient_id)
        on_publish(report, failed=True)
        db.commit()
        db.refresh(report)
        return report

    if requested_report_type:
        report.report_type = requested_report_type
    if reprocess or (report.content_hash and content_hash != report.content_hash and prev_status is not None):
        report.source_version = (report.source_version or 1) + 1
    same_source = bool(content_hash and report.content_hash == content_hash)
    report.content_hash = content_hash
    report.processed_at = now
    _invalidate_report_chunks(db, report.id)
    current_events = db.query(MedicalTimelineEvent).filter(
        MedicalTimelineEvent.patient_id == report.patient_id,
        MedicalTimelineEvent.report_id == report.id,
        MedicalTimelineEvent.is_current == True,  # noqa: E712
    ).all()
    previous_entries = {}
    for event in current_events:
        event.is_current = False
        if same_source:
            previous_entries[(event.source_page, event.source_excerpt, event.event_start_date)] = event

    if status_target != "PROCESSED" or not text.strip():
        report.extracted_text = ""
        report.processing_status = status_target
        report.medical_extraction_status = "UNAVAILABLE"
        report.document_summary_status = "UNAVAILABLE"
        report.document_highlights = []
        report.medical_event_count = 0
        if require_upload_scope:
            _revalidate_upload_access(db, actor_user, report.patient_id)
        if on_publish:
            on_publish(report)
        db.commit()
        db.refresh(report)
        return report

    report.extracted_text = text
    report.processing_status = "PROCESSED"

    chunk_items = chunk_pages(pages if pages else [(1, text)])
    s = get_settings()
    embedder = get_embedder(
        s.openai_api_key,
        s.openai_embedding_model,
        provider=s.embedding_provider,
        ollama_base_url=s.ollama_base_url,
        ollama_model=s.ollama_embedding_model,
    )
    vecs = None
    if chunk_items:
        try:
            vecs = embedder.embed([ci["text"] for ci in chunk_items])
        except Exception as exc:  # noqa: BLE001 - fall back to offline deterministic hashing embedder safely
            logger.warning("Configured embedder failed on report %s (%s); falling back to hashing-384", report.id, type(exc).__name__)
            from ai.embeddings import HashingEmbedder

            embedder = HashingEmbedder()
            vecs = embedder.embed([ci["text"] for ci in chunk_items])

    source_chunks = {}
    for i, ci in enumerate(chunk_items):
        vec_list = vecs[i].tolist() if vecs is not None else None
        chunk = MedicalDocumentChunk(
                patient_id=report.patient_id,
                medical_report_id=report.id,
                chunk_index=ci["chunk_index"],
                chunk_text=ci["text"],
                page_number=ci["page_number"],
                source_version=report.source_version or 1,
                extraction_method=report.extraction_method,
                embedding_model=getattr(embedder, "name", "hashing-384"),
                embedding_vector=vec_list,
                token_count=len(ci["text"].split()),
                metadata_json={
                    "patient_id": report.patient_id,
                    "medical_report_id": report.id,
                    "title": report.title,
                    "report_type": report.report_type,
                    "report_date": report.report_date,
                    "page_number": ci["page_number"],
                    "source_version": report.source_version or 1,
                    "extraction_method": report.extraction_method,
                    "verification_status": "OCR_EXTRACTED_UNVERIFIED",
                },
                is_active=True,
                indexed_at=now,
        )
        db.add(chunk)
        source_chunks.setdefault(chunk.page_number, []).append(chunk)

    candidates, extraction_status = document_intelligence.extract_candidates(pages, report.report_date)
    report.medical_extraction_mode = "DETERMINISTIC_FALLBACK"
    if model_assisted and s.llm_provider == "ollama":
        patient = db.get(Patient, report.patient_id)
        if patient and patient.consent_ai_summary:
            supplemental, model_calls = document_intelligence.supplement_narrative(pages, candidates, report.report_date, s)
            candidates.extend(supplemental)
            if model_calls:
                report.medical_extraction_mode = "CONFIGURED_LLM"
                report.medical_extraction_model = s.ollama_model
            if supplemental and extraction_status == "NO_SUPPORTED_EVENTS":
                extraction_status = "EXTRACTED"
    if report.page_count and len(pages) < report.page_count:
        extraction_status = "PARTIAL"
    for candidate in candidates:
        previous = previous_entries.get((
            candidate["source_page"], candidate["source_excerpt"], candidate["event_start_date"],
        ))
        if previous:
            candidate["review_status"] = previous.review_status
        normalized_excerpt = normalize_text(candidate["source_excerpt"])
        matching_chunk = next(
            (chunk for chunk in source_chunks.get(candidate["source_page"], []) if normalized_excerpt in chunk.chunk_text),
            None,
        )
        db.add(MedicalTimelineEvent(
            patient_id=report.patient_id,
            report_id=report.id,
            document_version=report.source_version or 1,
            is_current=True,
            source_chunk_id=matching_chunk.id if matching_chunk else None,
            previous_event_id=previous.id if previous else None,
            corrected_title=previous.corrected_title if previous else None,
            created_at=now,
            **candidate,
        ))
    report.medical_extraction_status = extraction_status
    report.medical_event_count = len(candidates)
    report.document_highlights = [candidate["source_excerpt"] for candidate in candidates[:5]]
    report.document_summary_status = "EXTRACTIVE" if candidates else "UNAVAILABLE"
    if require_upload_scope:
        _revalidate_upload_access(db, actor_user, report.patient_id)
    if on_publish:
        on_publish(report)
    db.commit()
    db.refresh(report)
    return report


def retry_report_processing(db: Session, report: MedicalReport, actor_user: User) -> MedicalReport:
    """Authorized retry increments source_version cleanly and re-runs OCR + chunk indexing."""
    report.processing_error = None
    db.flush()
    return process_report_document(db, report, reprocess=True, actor_user=actor_user, require_upload_scope=True)
