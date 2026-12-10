"""Patient-isolated RAG retrieval over VectorStore (FAISS/Numpy) with deterministic keyword fallback."""
from __future__ import annotations

import re

import numpy as np

from .chunking import chunk_pages, chunk_text
from .vectorstore import VectorStore


class RagPipeline:
    """documents -> chunks -> embeddings -> patient-isolated VectorStore -> deduplicated top-k evidence."""

    def __init__(self, embedder):
        self.embedder = embedder

    def build_index(self, docs: list[dict], *, patient_id: int | None = None) -> VectorStore:
        chunks, metas = [], []
        seen_chunk_keys: set[tuple] = set()
        for d in docs:
            doc_pid = d.get("patient_id", patient_id)
            if patient_id is not None and doc_pid is not None and doc_pid != patient_id:
                raise ValueError(
                    f"Patient isolation violation: doc {d.get('id')} belongs to patient {doc_pid}, not {patient_id}"
                )
            pages = d.get("pages")
            if pages:
                page_chunks = chunk_pages(pages)
            else:
                page_chunks = [{"chunk_index": i, "page_number": None, "text": c} for i, c in enumerate(chunk_text(d["text"]))]

            for item in page_chunks:
                key = (d["id"], item["chunk_index"])
                if key in seen_chunk_keys:
                    continue
                seen_chunk_keys.add(key)
                chunks.append(item["text"])
                metas.append({
                    "patient_id": doc_pid,
                    "report_id": d["id"],
                    "medical_report_id": d["id"],
                    "source_type": d.get("source_type", "MEDICAL_REPORT"),
                    "title": d["title"],
                    "date": d.get("date"),
                    "page_number": item["page_number"],
                    "chunk": item["chunk_index"],
                    "source_version": d.get("source_version", 1),
                    "extraction_method": d.get("extraction_method"),
                    "verification_status": d.get("verification_status", "OCR_EXTRACTED_UNVERIFIED"),
                    "indexed_at": d.get("indexed_at"),
                    "embedding_model": getattr(self.embedder, "name", "unknown"),
                    "text": item["text"],
                })
        vecs = self.embedder.embed(chunks) if chunks else None
        store = VectorStore(vecs.shape[1] if vecs is not None else 384)
        if vecs is not None:
            store.add(vecs, metas)
        return store

    def build_store_from_chunks(self, patient_id: int, stored_chunks: list[dict]) -> VectorStore:
        """Builds a strictly patient-isolated VectorStore from pre-indexed DB chunks."""
        filtered = []
        vectors = []
        missing_vecs = []
        for c in stored_chunks:
            if c.get("patient_id") != patient_id:
                raise ValueError(
                    f"Cross-patient chunk blocked: chunk belongs to patient {c.get('patient_id')}, expected {patient_id}"
                )
            meta = {
                "patient_id": c["patient_id"],
                "report_id": c["medical_report_id"],
                "medical_report_id": c["medical_report_id"],
                "source_type": c.get("source_type", "MEDICAL_REPORT"),
                "title": c.get("title", "Medical Report"),
                "date": c.get("date"),
                "page_number": c.get("page_number"),
                "chunk": c.get("chunk_index", 0),
                "source_version": c.get("source_version", 1),
                "extraction_method": c.get("extraction_method"),
                "verification_status": c.get("verification_status", "OCR_EXTRACTED_UNVERIFIED"),
                "indexed_at": c.get("indexed_at"),
                "embedding_model": c.get("embedding_model") or getattr(self.embedder, "name", "unknown"),
                "text": c["text"],
            }
            filtered.append(meta)
            vec = c.get("embedding_vector")
            if vec:
                vectors.append(vec)
            else:
                missing_vecs.append(len(filtered) - 1)

        if not filtered:
            return VectorStore(getattr(self.embedder, "dim", 384))

        active_name = getattr(self.embedder, "name", "unknown")
        # Never mix incompatible embedding dimensions/spaces (e.g. 384-d hashing vs 768-d nomic).
        incompatible = any(
            getattr(m, "get", lambda *_: None)("embedding_model") != active_name
            for m in filtered
        ) or len({len(v) for v in vectors}) > 1

        if missing_vecs or len(vectors) != len(filtered) or incompatible:
            mat = self.embedder.embed([m["text"] for m in filtered])
        else:
            mat = np.array(vectors, dtype="float32")
            norms = np.linalg.norm(mat, axis=1, keepdims=True)
            norms[norms == 0] = 1
            mat = (mat / norms).astype("float32")

        store = VectorStore(mat.shape[1])
        store.add(mat, filtered)
        return store

    def retrieve(self, store: VectorStore, query: str, k: int = 6) -> list[dict]:
        return store.search(self.embedder.embed([query])[0], k)

    def retrieve_for_patient(
        self,
        store: VectorStore,
        patient_id: int,
        query: str,
        k: int = 6,
        *,
        allowed_report_ids: set[int] | None = None,
    ) -> tuple[list[dict], str]:
        """Patient-isolated and recipient-filtered retrieval. Also reports true retrieval mode."""
        if not store or not store.metas:
            return [], "DETERMINISTIC_KEYWORD"

        try:
            raw = store.search(self.embedder.embed([query])[0], max(k * 2, k))
            mode = "FAISS" if store._index is not None else "NUMPY_DENSE"
        except Exception:  # noqa: BLE001 - honest deterministic keyword fallback without fake scores
            q_terms = {t for t in re.findall(r"[a-z0-9]+", query.lower()) if len(t) >= 3}
            scored = []
            for m in store.metas:
                text_terms = set(re.findall(r"[a-z0-9]+", m["text"].lower()))
                overlap = len(q_terms & text_terms)
                scored.append((overlap, m))
            scored.sort(key=lambda pair: pair[0], reverse=True)
            raw = [{**m, "score": None} for _, m in scored[: k * 2]]
            mode = "DETERMINISTIC_KEYWORD"

        out: list[dict] = []
        seen: set[tuple] = set()
        for item in raw:
            if item.get("patient_id") is not None and item["patient_id"] != patient_id:
                continue
            rid = item.get("report_id")
            if allowed_report_ids is not None and rid not in allowed_report_ids:
                continue
            key = (rid, item.get("chunk"))
            if key in seen:
                continue
            seen.add(key)
            out.append(item)
            if len(out) >= k:
                break
        return out, mode
