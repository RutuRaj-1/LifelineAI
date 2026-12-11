"""Document text extraction with truthful processing states, page preservation, and no fabricated text."""
from __future__ import annotations

import shutil
from pathlib import Path

TEXT_EXT = {".txt", ".md", ".csv"}
IMAGE_EXT = {".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp", ".webp"}


def _ocr_image(path: Path) -> tuple[str, str, str, int | None, list[tuple[int, str]], str | None]:
    if shutil.which("tesseract"):
        try:
            import pytesseract
            from PIL import Image

            txt = (pytesseract.image_to_string(Image.open(path)) or "").strip()
            if txt:
                return txt, "ok", "TESSERACT_OCR", 1, [(1, txt)], None
            return "", "empty", "TESSERACT_OCR", 1, [], "Image OCR produced no extractable text."
        except Exception as exc:  # noqa: BLE001
            err_msg = f"Tesseract image OCR failed: {type(exc).__name__}"
    else:
        err_msg = "Tesseract binary is unavailable on host."

    try:  # DocTR is an optional alternative
        from doctr.io import DocumentFile
        from doctr.models import ocr_predictor

        result = ocr_predictor(pretrained=True)(DocumentFile.from_images(str(path)))
        txt = (result.render() or "").strip()
        if txt:
            return txt, "ok", "DOCTR_OCR", 1, [(1, txt)], None
        return "", "empty", "DOCTR_OCR", 1, [], "DocTR OCR produced no extractable text."
    except Exception:  # noqa: BLE001
        return "", "ocr_unavailable", "NONE", 1, [], err_msg


def _read_pdf(path: Path) -> tuple[str, str, str, int | None, list[tuple[int, str]], str | None]:
    from pypdf import PdfReader

    reader = PdfReader(str(path))
    page_count = len(reader.pages)
    pages: dict[int, str] = {}
    for idx, page in enumerate(reader.pages, start=1):
        ptxt = (page.extract_text() or "").strip()
        if ptxt:
            pages[idx] = ptxt
    if len(pages) == page_count and pages:
        return "\n\n".join(pages.values()), "ok", "PDF_TEXT", page_count, list(pages.items()), None

    had_pdf_text = bool(pages)
    ocr_count = 0
    ocr_failed = False
    try:  # Scanned PDF -> rasterise per page then OCR
        from pdf2image import convert_from_path
        import pytesseract

        for idx in range(1, page_count + 1):
            if idx in pages:
                continue
            try:
                images = convert_from_path(str(path), first_page=idx, last_page=idx)
                for image in images:
                    try:
                        ptxt = (pytesseract.image_to_string(image) or "").strip()
                    finally:
                        image.close()
                    if ptxt:
                        pages[idx] = ptxt
                        ocr_count += 1
            except Exception:  # noqa: BLE001
                ocr_failed = True
    except Exception:  # noqa: BLE001
        ocr_failed = True
    if pages:
        method = "MIXED_PDF_OCR" if had_pdf_text and ocr_count else "TESSERACT_OCR" if ocr_count else "PDF_TEXT"
        ordered = sorted(pages.items())
        note = "OCR could not recover text from every PDF page." if len(pages) < page_count else None
        return "\n\n".join(text for _, text in ordered), "ok", method, page_count, ordered, note
    if ocr_failed:
        return "", "ocr_unavailable", "NONE", page_count, [], "PDF OCR could not extract document text."
    return "", "empty", "TESSERACT_OCR", page_count, [], "Scanned PDF OCR produced no extractable text."


def extract_document(path: str | Path) -> dict:
    """Extracts text cleanly with honest processing status, page numbers, and method provenance."""
    p = Path(path)
    ext = p.suffix.lower()
    try:
        if ext in TEXT_EXT:
            text = p.read_text(encoding="utf-8", errors="ignore").strip()
            if not text:
                return {
                    "text": "",
                    "ocr_status": "empty",
                    "processing_status": "FAILED",
                    "extraction_method": "TEXT_READ",
                    "page_count": 1,
                    "pages": [],
                    "error": "Uploaded text document is empty.",
                }
            return {
                "text": text,
                "ocr_status": "ok",
                "processing_status": "PROCESSED",
                "extraction_method": "TEXT_READ",
                "page_count": 1,
                "pages": [(1, text)],
                "error": None,
            }
        if ext == ".pdf":
            text, ocr_status, method, pcount, pages, err = _read_pdf(p)
        elif ext in IMAGE_EXT:
            text, ocr_status, method, pcount, pages, err = _ocr_image(p)
        else:
            return {
                "text": "",
                "ocr_status": "error",
                "processing_status": "UNSUPPORTED",
                "extraction_method": "NONE",
                "page_count": None,
                "pages": [],
                "error": f"Unsupported file extension '{ext or 'none'}'.",
            }
    except Exception as exc:  # noqa: BLE001
        return {
            "text": "",
            "ocr_status": "error",
            "processing_status": "FAILED",
            "extraction_method": "NONE",
            "page_count": None,
            "pages": [],
            "error": f"Extraction failed: {type(exc).__name__}",
        }

    text = (text or "").strip()
    if text and ocr_status == "ok":
        return {
            "text": text,
            "ocr_status": "ok",
            "processing_status": "PROCESSED",
            "extraction_method": method,
            "page_count": pcount,
            "pages": pages,
            "error": None,
        }
    return {
        "text": "",
        "ocr_status": ocr_status if ocr_status != "ok" else "empty",
        "processing_status": "FAILED",
        "extraction_method": method,
        "page_count": pcount,
        "pages": [],
        "error": err or "No extractable text found in document.",
    }


def extract_text(path: str | Path) -> tuple[str, str]:
    """Legacy compatible tuple wrapper returning (text, ocr_status)."""
    res = extract_document(path)
    return res["text"], res["ocr_status"]
