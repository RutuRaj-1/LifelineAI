"""Typed, bounded Firestore repository primitives."""
from __future__ import annotations

from collections.abc import Iterable
from typing import Any, TypeVar

from google.api_core import exceptions
from google.cloud import firestore

T = TypeVar("T")


class FirestoreRepository:
    def __init__(self, client, collection_name: str):
        self.client = client
        self.collection_name = collection_name
        self.collection = client.collection(collection_name)

    def get(self, document_id: str | int) -> dict[str, Any] | None:
        snapshot = self.collection.document(str(document_id)).get()
        return snapshot.to_dict() | {"id": snapshot.id} if snapshot.exists else None

    def create(self, document_id: str | int | None, data: dict[str, Any]) -> dict[str, Any]:
        payload = dict(data)
        if document_id is None:
            ref = self.collection.document()
            payload["id"] = ref.id
        else:
            ref = self.collection.document(str(document_id))
            payload["id"] = str(document_id)
        payload.setdefault("schema_version", 1)
        payload.setdefault("created_at", firestore.SERVER_TIMESTAMP)
        payload["updated_at"] = firestore.SERVER_TIMESTAMP
        ref.set(payload)
        return payload

    def set(self, document_id: str | int, data: dict[str, Any], merge: bool = True) -> dict[str, Any]:
        ref = self.collection.document(str(document_id))
        payload = dict(data)
        payload["id"] = str(document_id)
        payload.setdefault("schema_version", 1)
        payload["updated_at"] = firestore.SERVER_TIMESTAMP
        ref.set(payload, merge=merge)
        return payload

    def delete(self, document_id: str | int) -> None:
        self.collection.document(str(document_id)).delete()

    def list(self, *, limit: int = 100, cursor: Any | None = None) -> list[dict[str, Any]]:
        query = self.collection.limit(max(1, min(limit, 500)))
        if cursor is not None:
            query = query.start_after(cursor)
        return [
            snapshot.to_dict() | {"id": snapshot.id}
            for snapshot in query.get()
        ]

    def where(self, field: str, operator: str, value: Any, *, limit: int = 100) -> list[dict[str, Any]]:
        query = self.collection.where(field, operator, value).limit(max(1, min(limit, 500)))
        return [
            snapshot.to_dict() | {"id": snapshot.id}
            for snapshot in query.get()
        ]
