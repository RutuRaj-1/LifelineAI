from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import pytest
from google.cloud import firestore

from app.infrastructure.firebase.client import get_firestore_client


def _claim_once(guard_name: str) -> str:
    client, mode, _ = get_firestore_client()
    assert mode == "live"
    transaction = client.transaction()

    @firestore.transactional
    def claim(current):
        ref = client.collection("uniqueness_guards").document(guard_name)
        snapshot = ref.get(transaction=current)
        if snapshot.exists:
            return "CONFLICT"
        current.set(ref, {"guard_name": guard_name, "owner": "concurrent-test"})
        return "CREATED"

    return claim(transaction)


def test_firestore_concurrent_guard_allows_one_winner():
    guard_name = f"emergency_acceptance_test_{uuid4().hex}"
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: _claim_once(guard_name), range(2)))
    assert results.count("CREATED") == 1
    assert results.count("CONFLICT") == 1
