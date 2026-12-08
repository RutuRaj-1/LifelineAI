"""Upload Security & Magic-Byte Validation Helpers (Prompt 11).

Prevents extension spoofing, path traversal / NUL-byte filenames, executable uploads,
and oversize payloads across medical reports, discharge documents, institutional verification
documents, doctor credentials, and emergency audio uploads.
"""
from pathlib import Path
import re

from fastapi import HTTPException, status

EXECUTABLE_PREFIXES = (b"MZ", b"\x7fELF", b"#!", b"\xca\xfe\xba\xbe")
SCRIPT_PATTERN = re.compile(rb"<\s*(script|html|!doctype|svg|iframe|object)\b", re.IGNORECASE)

DOCUMENT_SIGNATURES: dict[str, tuple[bytes, ...]] = {
    ".pdf": (b"%PDF-",),
    ".png": (b"\x89PNG\r\n\x1a\n",),
    ".jpg": (b"\xff\xd8\xff",),
    ".jpeg": (b"\xff\xd8\xff",),
    ".tif": (b"II*\x00", b"MM\x00*"),
    ".tiff": (b"II*\x00", b"MM\x00*"),
}

AUDIO_SIGNATURES: tuple[bytes, ...] = (
    b"\x1a\x45\xdf\xa3",  # WebM / Matroska
    b"RIFF",              # WAV
    b"OggS",              # OGG
    b"ID3",               # MP3 ID3
    b"\xff\xfb",          # MP3 frame
    b"\xff\xf3",          # MP3 frame
    b"\xff\xf2",          # MP3 frame
    b"\xff\xf1",          # AAC ADTS
    b"\xff\xf9",          # AAC ADTS
)


def validate_safe_filename(filename: str | None) -> str:
    name = (filename or "upload").strip()
    if "\x00" in name or ".." in Path(name).parts:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Unsafe filename rejected.")
    return name


def validate_document_upload(
    filename: str | None,
    data: bytes,
    allowed_exts: set[str],
    *,
    max_bytes: int,
    ext_error_code: int = status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
) -> str:
    """Validates filename safety, extension whitelist, size limit, and magic-byte signature."""
    safe_name = validate_safe_filename(filename)
    ext = Path(safe_name).suffix.lower()
    if ext not in allowed_exts:
        raise HTTPException(
            ext_error_code,
            f"Unsupported file type '{ext or 'none'}'. Allowed: {', '.join(sorted(allowed_exts))}",
        )
    if len(data) > max_bytes:
        raise HTTPException(
            status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            f"File exceeds {max_bytes // (1024 * 1024)} MB limit.",
        )

    head = data[:512]
    stripped = data.lstrip()[:512]
    if any(head.startswith(sig) for sig in EXECUTABLE_PREFIXES):
        raise HTTPException(status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, "Executable binary uploads are forbidden.")

    if ext == ".webp":
        if not (len(data) >= 12 and data.startswith(b"RIFF") and data[8:12] == b"WEBP"):
            raise HTTPException(status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, "File content does not match WEBP signature.")
    elif ext in DOCUMENT_SIGNATURES:
        if data and not any(stripped.startswith(sig) for sig in DOCUMENT_SIGNATURES[ext]):
            raise HTTPException(
                status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
                f"File content signature does not match declared '{ext}' document type.",
            )
    elif ext == ".txt":
        if b"\x00" in data[:4096] or SCRIPT_PATTERN.search(stripped):
            raise HTTPException(
                status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
                "Text upload contains disallowed binary or active markup content.",
            )
    return ext


def validate_audio_upload(filename: str | None, data: bytes, *, max_bytes: int) -> None:
    """Validates emergency voice incident upload filename safety, extension, size, and blocks disguised executables/markup."""
    safe_name = validate_safe_filename(filename)
    ext = Path(safe_name).suffix.lower()
    allowed_audio_exts = {".webm", ".ogg", ".wav", ".mp3", ".mp4", ".m4a", ".aac"}
    if ext and ext not in allowed_audio_exts:
        raise HTTPException(
            status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            f"Unsupported audio file extension '{ext}'. Allowed: {', '.join(sorted(allowed_audio_exts))}",
        )
    if not data or len(data) > max_bytes:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            f"Audio file is empty or exceeds {max_bytes // (1024 * 1024)} MB limit.",
        )
    head = data.lstrip()[:512]
    if any(head.startswith(sig) for sig in EXECUTABLE_PREFIXES) or SCRIPT_PATTERN.search(head):
        raise HTTPException(status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, "Executable or HTML content disguised as audio rejected.")
    if head.startswith(b"%PDF-") or head.startswith(b"\x89PNG"):
        raise HTTPException(status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, "Non-audio file signature disguised as audio rejected.")
