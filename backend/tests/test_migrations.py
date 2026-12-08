"""Alembic migration tests are retired after the Firestore cutover."""
import pytest

pytestmark = pytest.mark.skip(reason="Firestore has no Alembic migration chain")
