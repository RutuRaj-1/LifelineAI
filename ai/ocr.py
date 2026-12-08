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
    pages: list[tuple[int, str]] = []
    for idx, page in enumerate(reader.pages, start=1):
        ptxt = (page.extract_text() or "").strip()
        if ptxt:
            pages.append((idx, ptxt))
    text = "\n\n".join(pt for _, pt in pages).strip()
    if len(text) >= 15:
        return text, "ok", "PDF_TEXT", page_count, pages, None

    try:  # Scanned PDF -> rasterise per page then OCR
        from pdf2image import convert_from_path
        import pytesseract

        imgs = convert_from_path(str(path))
        ocr_pages: list[tuple[int, str]] = []
        for idx, img in enumerate(imgs, start=1):
            ptxt = (pytesseract.image_to_string(img) or "").strip()
            if ptxt:
                ocr_pages.append((idx, ptxt))
        ocr_txt = "\n\n".join(pt for _, pt in ocr_pages).strip()
        if ocr_txt:
            return ocr_txt, "ok", "TESSERACT_OCR", len(imgs) or page_count, ocr_pages, None
        return "", "empty", "TESSERACT_OCR", page_count, [], "Scanned PDF OCR produced no extractable text."
    except Exception:  # noqa: BLE001
        if text:
            return text, "ok", "PDF_TEXT", page_count, pages, None
        return (
            "",
            "ocr_unavailable",
            "NONE",
            page_count,
            [],
            "PDF contains no embedded text layer and PDF OCR backend is unavailable.",
        )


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
