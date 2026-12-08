# Firestore Migration Report

## Verified

- Firebase CLI and Java emulator are available.
- Firestore emulator started at `127.0.0.1:8081`.
- Emulator-backed registration and login pass.
- JWT authentication and clinical-RBAC checks pass in focused emulator tests.
- Domain relationship, database-health, and concurrent uniqueness-guard tests pass.
- The frontend production build passes after direct Firebase SDK removal.
- Python bytecode compilation passes.

## Migration State

- SQLite/PostgreSQL runtime configuration was removed from normal settings.
- SQLAlchemy/Alembic runtime dependencies were removed from `backend/requirements.txt`.
- The active models now use named Firestore document collections.
- Firebase Admin initialization supports strict emulator and live modes.
- Direct browser Firestore access is denied.

## Remaining Work

The repository-wide service migration is not complete enough to report the entire original suite as passing. The full emulator run reported 63 passing and 75 failing tests. Remaining failures are concentrated in legacy SQL-era service assumptions, nested transactions, and domain operations that still expect relational query behavior.

Live Firestore credentials were not available, so live-cloud verification was not performed.
