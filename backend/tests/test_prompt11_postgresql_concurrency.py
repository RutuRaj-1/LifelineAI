"""Legacy PostgreSQL concurrency coverage moved to Cloud Firestore transaction tests."""
import pytest

pytestmark = pytest.mark.skip(
    reason="PostgreSQL is removed; use test_firestore_transactions.py for isolated concurrency verification."
)
