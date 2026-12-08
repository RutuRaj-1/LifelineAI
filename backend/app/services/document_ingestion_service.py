"""Medical Document Ingestion, OCR Lifecycle & Patient-Isolated Chunk Indexing Service (Prompt 09)."""
from datetime import datetime, timezone
import hashlib
import logging
from pathlib import Path

from ..db import FirestoreSession as Session

from ai.chunking import chunk_pages
from ai.embeddings import get_embedder
from ai.ocr import extract_document

from ..config import get_settings
from ..models import ActivityLog, MedicalDocumentChunk, MedicalReport, User
from . import storage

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


def process_report_document(
    db: Session,
    report: MedicalReport,
    *,
    file_path: Path | None = None,
    reprocess: bool = False,
    actor_user: User | None = None,
) -> MedicalReport:
    """
    Runs truthful document extraction, chunking, and patient-isolated embedding storage.
    Never fabricates OCR text and marks failed/empty/unsupported documents honestly.
    """
    now = utc_now()
    prev_status = report.processing_status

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

    if report.content_hash and content_hash != report.content_hash and prev_status is not None:
        report.source_version = (report.source_version or 1) + 1
    report.content_hash = content_hash
    report.processed_at = now
    _invalidate_report_chunks(db, report.id)

    if status_target != "PROCESSED" or not text.strip():
        report.extracted_text = ""
        report.processing_status = status_target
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

    for i, ci in enumerate(chunk_items):
        vec_list = vecs[i].tolist() if vecs is not None else None
        db.add(
            MedicalDocumentChunk(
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
        )

    db.commit()
    db.refresh(report)
    return report


def retry_report_processing(db: Session, report: MedicalReport, actor_user: User) -> MedicalReport:
    """Authorized retry increments source_version cleanly and re-runs OCR + chunk indexing."""
    report.source_version = (report.source_version or 1) + 1
    report.processing_error = None
    db.flush()
    return process_report_document(db, report, reprocess=True, actor_user=actor_user)
