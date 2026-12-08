"""Document normalization and line-aware chunking with page preservation."""
from __future__ import annotations

import re


def normalize_text(text: str) -> str:
    """Preserves line structure while normalizing excessive whitespace and control chars."""
    cleaned = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", "", text or "")
    lines = [re.sub(r"[ \t]+", " ", ln).strip() for ln in cleaned.splitlines()]
    return "\n".join(ln for ln in lines if ln).strip()


def chunk_text(text: str, size: int = 450, overlap: int = 60) -> list[str]:
    """Line-aware chunking so 'Label: value' lines stay intact."""
    norm = normalize_text(text)
    if not norm:
        return []
    try:
        from langchain_text_splitters import RecursiveCharacterTextSplitter

        splitter = RecursiveCharacterTextSplitter(
            chunk_size=size, chunk_overlap=overlap, separators=["\n\n", "\n", ". ", " "]
        )
        return [c.strip() for c in splitter.split_text(norm) if c.strip()]
    except ImportError:
        chunks, buf = [], ""
        for line in norm.splitlines():
            if len(buf) + len(line) > size and buf:
                chunks.append(buf.strip())
                buf = buf[-overlap:]
            buf += line + "\n"
        if buf.strip():
            chunks.append(buf.strip())
        return chunks


def chunk_pages(
    pages: list[tuple[int | None, str]], size: int = 450, overlap: int = 60
) -> list[dict]:
    """Produces sequential chunks annotated with real source page numbers."""
    out: list[dict] = []
    idx = 0
    for page_num, page_text in pages:
        for ch in chunk_text(page_text, size=size, overlap=overlap):
            out.append({"chunk_index": idx, "page_number": page_num, "text": ch})
            idx += 1
    return out
