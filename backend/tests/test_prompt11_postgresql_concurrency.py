"""Legacy PostgreSQL concurrency test replaced by Firestore emulator transaction tests."""
import pytest

pytestmark = pytest.mark.skip(
    reason="PostgreSQL is removed; use test_firestore_transactions.py for isolated concurrency verification."
)
