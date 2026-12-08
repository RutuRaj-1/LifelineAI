"""Centralized Firestore transaction and uniqueness helpers."""
from __future__ import annotations

from google.cloud import firestore


class TransactionConflict(RuntimeError):
    pass


def claim_guard(transaction, client, guard_name: str, owner: str) -> None:
    ref = client.collection("uniqueness_guards").document(guard_name)
    snapshot = ref.get(transaction=transaction)
    if snapshot.exists:
        raise TransactionConflict(f"Uniqueness guard already claimed: {guard_name}")
    transaction.set(ref, {
        "guard_name": guard_name,
        "owner": owner,
        "schema_version": 1,
    })
