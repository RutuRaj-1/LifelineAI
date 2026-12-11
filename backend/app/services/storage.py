"""Report storage. Files are always written locally (needed for OCR); optionally mirrored to Firebase Storage."""
import re
import uuid
from pathlib import Path

from ..config import get_settings


def save_report_file(patient_id: int, filename: str, data: bytes) -> tuple[Path, str]:
    s = get_settings()
    safe = re.sub(r"[^A-Za-z0-9._-]", "_", filename)[-80:] or "report"
    rel = f"patients/{patient_id}/{uuid.uuid4().hex[:10]}_{safe}"
    path = Path(s.upload_dir) / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    ref = f"local://{rel}"
    if s.storage_backend == "firebase" and s.firebase_storage_bucket:
        try:
            bucket = _firebase_bucket()
            bucket.blob(rel).upload_from_filename(str(path))
            ref = f"gs://{s.firebase_storage_bucket}/{rel}"
        except Exception:  # noqa: BLE001 - keep the local copy if the mirror fails
            pass
    return path, ref


def save_institutional_document(application_id: int, filename: str, data: bytes) -> tuple[Path, str]:
    """Stores institutional verification documents strictly isolated from patient medical reports."""
    s = get_settings()
    safe = re.sub(r"[^A-Za-z0-9._-]", "_", filename)[-80:] or "document"
    rel = f"institutions/{application_id}/{uuid.uuid4().hex[:10]}_{safe}"
    path = Path(s.upload_dir) / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path, f"local://{rel}"


def save_doctor_credential_evidence(doctor_id: int, filename: str, data: bytes) -> tuple[Path, str]:
    """Stores clinician credential evidence strictly isolated from patient records."""
    s = get_settings()
    safe = re.sub(r"[^A-Za-z0-9._-]", "_", filename)[-80:] or "credential"
    rel = f"doctor_credentials/{doctor_id}/{uuid.uuid4().hex[:10]}_{safe}"
    path = Path(s.upload_dir) / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path, f"local://{rel}"


def save_emergency_audio(case_id: int, filename: str, data: bytes) -> tuple[Path, str]:
    """Stores emergency voice incident audio strictly scoped to the emergency case."""
    s = get_settings()
    safe = re.sub(r"[^A-Za-z0-9._-]", "_", filename)[-80:] or "voice_incident.webm"
    rel = f"emergency_audio/{case_id}/{uuid.uuid4().hex[:10]}_{safe}"
    path = Path(s.upload_dir) / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path, f"local://{rel}"


def local_path(ref: str) -> Path | None:
    if not ref:
        return None
    s = get_settings()
    mirror_prefix = f"gs://{s.firebase_storage_bucket}/"
    if s.firebase_storage_bucket and ref.startswith(mirror_prefix):
        ref = "local://" + ref.removeprefix(mirror_prefix)
    if not ref.startswith("local://"):
        return None
    base = Path(s.upload_dir).resolve()
    rel = ref.removeprefix("local://").lstrip("/\\")
    candidate = (base / rel).resolve()
    if not candidate.is_relative_to(base):
        return None
    return candidate


def _firebase_bucket():
    import firebase_admin
    from firebase_admin import credentials, storage

    s = get_settings()
    if not firebase_admin._apps:
        options = {"storageBucket": s.firebase_storage_bucket}
        if s.firebase_project_id:
            options["projectId"] = s.firebase_project_id
        if s.firebase_credentials_path and Path(s.firebase_credentials_path).exists():
            cred = credentials.Certificate(s.firebase_credentials_path)
            firebase_admin.initialize_app(cred, options)
        else:
            firebase_admin.initialize_app(options=options)
    return storage.bucket()


def firebase_signed_url(ref: str) -> str:
    from datetime import timedelta
    from fastapi import HTTPException, status

    try:
        blob_path = ref.split("/", 3)[3] if ref.startswith("gs://") else ref
        blob = _firebase_bucket().blob(blob_path)
        return blob.generate_signed_url(expiration=timedelta(minutes=10))
    except Exception as exc:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "Remote encrypted file signing is unavailable; never exposing unauthenticated storage URLs.",
        ) from exc
