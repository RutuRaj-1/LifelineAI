"""Firestore-only database boundary for LifeLine AI."""
from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any

from google.cloud import firestore

from .infrastructure.firebase.client import get_firestore_client, check_firestore_health


def snake_name(name: str) -> str:
    return re.sub(r"(?<!^)(?=[A-Z])", "_", name).lower()


class FirestoreField:
    def __init__(self, name: str, owner_model: type | None = None):
        self.name = name
        self.owner_model = owner_model

    def __eq__(self, other: Any) -> "FirestoreCondition":
        return FirestoreCondition(self.name, "==", other)

    def __ne__(self, other: Any) -> "FirestoreCondition":
        return FirestoreCondition(self.name, "!=", other)

    def is_(self, other: Any) -> "FirestoreCondition":
        return FirestoreCondition(self.name, "==", other)

    def isnot(self, other: Any) -> "FirestoreCondition":
        return FirestoreCondition(self.name, "!=", other)

    def in_(self, values: list[Any]) -> "FirestoreCondition":
        return FirestoreCondition(self.name, "in", list(values))

    def not_in(self, values: list[Any]) -> "FirestoreCondition":
        return FirestoreCondition(self.name, "not-in", list(values))

    def __gt__(self, other: Any) -> "FirestoreCondition":
        return FirestoreCondition(self.name, ">", other)

    def __ge__(self, other: Any) -> "FirestoreCondition":
        return FirestoreCondition(self.name, ">=", other)

    def __lt__(self, other: Any) -> "FirestoreCondition":
        return FirestoreCondition(self.name, "<", other)

    def __le__(self, other: Any) -> "FirestoreCondition":
        return FirestoreCondition(self.name, "<=", other)

    def asc(self) -> "FirestoreOrder":
        return FirestoreOrder(self.name, False)

    def desc(self) -> "FirestoreOrder":
        return FirestoreOrder(self.name, True)


class FirestoreCondition:
    def __init__(self, field: str, operator: str, value: Any):
        self.field = field
        self.operator = operator
        self.value = value

    def __and__(self, other: "FirestoreCondition") -> "FirestoreConditionGroup":
        return FirestoreConditionGroup("and", [self, other])


class FirestoreConditionGroup:
    def __init__(self, operator: str, conditions: list[FirestoreCondition]):
        self.operator = operator
        self.conditions = conditions


class FirestoreOrder:
    def __init__(self, field: str, descending: bool = False):
        self.field = field
        self.descending = descending


class _FirestoreModelMeta(type):
    def __getattr__(cls, name: str) -> FirestoreField:
        return FirestoreField(name, cls)


class FirestoreModel(metaclass=_FirestoreModelMeta):
    __collection_name__: str

    def __init__(self, **kwargs: Any):
        for key, value in kwargs.items():
            setattr(self, key, value)
        if "id" not in self.__dict__:
            self.id = None
        if "created_at" not in self.__dict__:
            self.created_at = datetime.now(timezone.utc)
        if "updated_at" not in self.__dict__:
            self.updated_at = self.created_at

    def __setattr__(self, name: str, value: Any) -> None:
        object.__setattr__(self, name, value)
        session = self.__dict__.get("_session")
        if session is not None and name not in {"_session", "id", "created_at", "updated_at"}:
            session._dirty[self._session_key()] = self

    def _session_key(self) -> str:
        collection = getattr(type(self), "__collection_name__")
        return f"{collection}/{getattr(self, 'id', '')}"

    def __getattr__(self, name: str) -> Any:
        if name.startswith("_"):
            raise AttributeError(name)
        defaults = {
            "operational_status": "ACTIVE",
            "membership_status": "ACTIVE",
            "credential_status": "PENDING_REVIEW",
            "status": "DRAFT",
            "is_available": True,
            "verification_notes": "",
            "rejection_reason": None,
        }
        if name in defaults:
            return defaults[name]
        session = self.__dict__.get("_session")
        if session is not None:
            singular_map = {
                "hospital": ("Hospital", "hospital_id"),
                "patient": ("Patient", "patient_id"),
                "doctor": ("Doctor", "doctor_id"),
                "emergency_case": ("EmergencyCase", "emergency_case_id"),
                "user": ("User", "user_id"),
            }
            if name in singular_map:
                from . import models
                model_name, foreign_field = singular_map[name]
                model = getattr(models, model_name)
                owner_id = getattr(self, foreign_field, None)
                if owner_id is not None:
                    return session.get(model, owner_id)
            relationship_map = {
                "departments": ("HospitalDepartment", "hospital_id"),
                "capabilities": ("HospitalCapability", "hospital_id"),
                "wards": ("HospitalWard", "hospital_id"),
                "rooms": ("HospitalRoom", "hospital_id"),
                "resources": ("HospitalResource", "hospital_id"),
                "clinical_facts": ("PatientClinicalFact", "patient_id"),
                "provenance_records": ("ClinicalProvenance", "clinical_fact_id"),
                "medical_reports": ("MedicalReport", "patient_id"),
                "referral_requests": ("ReferralRequest", "emergency_case_id"),
                "responses": ("ReferralResponse", "referral_request_id"),
                "reservations": ("ResourceReservation", "referral_request_id"),
                "incidents": ("EmergencyIncidentReport", "emergency_case_id"),
                "incident_reports": ("EmergencyIncidentReport", "emergency_case_id"),
                "handovers": ("ClinicalHandover", "emergency_case_id"),
                "discharge_summaries": ("DischargeSummary", "emergency_case_id"),
                "outcomes": ("EmergencyOutcome", "emergency_case_id"),
                "hospital": ("Hospital", "id"),
                "patient": ("Patient", "id"),
                "doctor": ("Doctor", "id"),
                "emergency_case": ("EmergencyCase", "id"),
            }
            if name in relationship_map:
                from . import models
                model_name, foreign_key = relationship_map[name]
                model = getattr(models, model_name)
                owner_field = "id"
                owner_id = getattr(self, owner_field, None)
                if owner_id is not None:
                    condition = FirestoreCondition(foreign_key, "==", owner_id)
                    return session._query_records(model, [condition])
        if name.endswith("s") or name in {"departments", "capabilities", "resources", "referrals", "responses",
                                          "members", "invitations", "appointments", "reminders", "occurrences",
                                          "allocations", "reservations", "movements", "assessments", "handovers",
                                          "notifications", "incidents", "updates", "plans"}:
            return []
        return None

    def __repr__(self) -> str:
        return f"<{type(self).__name__} id={getattr(self, 'id', None)}>"


def model_class(name: str, collection_name: str | None = None):
    cls = type(name, (FirestoreModel,), {})
    cls.__collection_name__ = collection_name or snake_name(name) + "s"
    return cls


class FirestoreQuery:
    def __init__(self, session: "FirestoreSession", model: type[FirestoreModel]):
        self.session = session
        self.projection: str | None = None
        if isinstance(model, FirestoreField):
            self.projection = model.name
            self.model = model.owner_model
        else:
            self.model = model
        self.conditions: list[Any] = []
        self.orders: list[FirestoreOrder] = []
        self.limit_count: int | None = None
        self.offset_count: int | None = None

    def filter(self, *conditions: Any) -> "FirestoreQuery":
        self.conditions.extend(c for c in conditions if c is not None)
        return self

    def filter_by(self, **kwargs: Any) -> "FirestoreQuery":
        for key, value in kwargs.items():
            self.conditions.append(FirestoreCondition(key, "==", value))
        return self

    def join(self, *args: Any, **kwargs: Any) -> "FirestoreQuery":
        return self

    def outerjoin(self, *args: Any, **kwargs: Any) -> "FirestoreQuery":
        return self

    def order_by(self, *orders: Any) -> "FirestoreQuery":
        for order in orders:
            if isinstance(order, FirestoreOrder):
                self.orders.append(order)
            elif isinstance(order, str):
                self.orders.append(FirestoreOrder(order.lstrip("-"), order.startswith("-")))
        return self

    def limit(self, count: int) -> "FirestoreQuery":
        self.limit_count = count
        return self

    def offset(self, count: int) -> "FirestoreQuery":
        self.offset_count = count
        return self

    def all(self) -> list[FirestoreModel]:
        records = self.session._query_records(self.model, self.conditions)
        if self.orders:
            for order in reversed(self.orders):
                records.sort(
                    key=lambda r, f=order.field: (getattr(r, f, None) is None, getattr(r, f, None)),
                    reverse=order.descending,
                )
        if self.offset_count:
            records = records[self.offset_count:]
        if self.limit_count is not None:
            records = records[:self.limit_count]
        if self.projection:
            return [(getattr(record, self.projection, None),) for record in records]
        return records

    def first(self) -> FirestoreModel | None:
        rows = self.limit(1).all()
        return rows[0] if rows else None

    def one_or_none(self) -> FirestoreModel | None:
        rows = self.limit(2).all()
        if len(rows) > 1:
            raise RuntimeError("Multiple rows found for one_or_none")
        return rows[0] if rows else None

    def count(self) -> int:
        return len(self.all())

    def update(self, values: dict[str, Any], synchronize_session: Any = None) -> int:
        rows = self.all()
        for row in rows:
            for key, value in values.items():
                setattr(row, key, value)
            collection = getattr(type(row), "__collection_name__")
            self.session._dirty[f"{collection}/{row.id}"] = row
        return len(rows)

    def delete(self, synchronize_session: Any = None) -> int:
        rows = self.all()
        for row in rows:
            self.session.delete(row)
        return len(rows)

    def exists(self) -> bool:
        return self.first() is not None


class FirestoreSession:
    def __init__(self, client=None):
        self.client, self.mode, self.project_id = get_firestore_client()
        self._pending: dict[str, FirestoreModel] = {}
        self._dirty: dict[str, FirestoreModel] = {}
        self._deleted: set[str] = set()
        self.is_active = True

    def _key(self, model: FirestoreModel) -> str:
        collection = getattr(type(model), "__collection_name__")
        return f"{collection}/{model.id}"

    def _allocate_id(self, collection: str) -> int:
        counter_ref = self.client.collection("system_counters").document(collection)
        transaction = self.client.transaction()

        @firestore.transactional
        def increment(current):
            snapshot = counter_ref.get(transaction=current)
            value = snapshot.to_dict().get("value", 0) if snapshot.exists else 0
            value += 1
            current.set(counter_ref, {"value": value, "updated_at": firestore.SERVER_TIMESTAMP})
            return value

        return int(increment(transaction))

    def add(self, obj: FirestoreModel) -> None:
        if getattr(obj, "id", None) is None:
            collection = getattr(type(obj), "__collection_name__")
            obj.id = self._allocate_id(collection)
        self._pending[self._key(obj)] = obj

    def add_all(self, objs: list[FirestoreModel]) -> None:
        for obj in objs:
            self.add(obj)

    def flush(self) -> None:
        for key, obj in list(self._pending.items()):
            collection = getattr(type(obj), "__collection_name__")
            uniqueness_fields: dict[str, tuple[str, ...]] = {
                "users": ("email",),
                "hospital_departments": ("hospital_id", "department_code"),
                "idempotency_records": ("key",),
                "ai_intelligence_tasks": ("idempotency_key",),
                "household_invitations": ("token_hash",),
                "medication_reminder_occurrences": ("schedule_id", "occurrence_date"),
                "emergency_cases": ("idempotency_key",),
            }
            fields = uniqueness_fields.get(collection)
            if fields:
                values = tuple(getattr(obj, field, None) for field in fields)
                if all(value is not None for value in values):
                    for existing in self.client.collection(collection).stream():
                        data = existing.to_dict() or {}
                        if str(existing.id) != str(obj.id):
                            if all(data.get(field) == value for field, value in zip(fields, values)):
                                raise RuntimeError(f"Uniqueness constraint violated for {collection}.{','.join(fields)}")
            payload = {
                key: value
                for key, value in vars(obj).items()
                if not key.startswith("_")
            }
            payload["id"] = obj.id
            payload["schema_version"] = 1
            payload["updated_at"] = firestore.SERVER_TIMESTAMP
            self.client.collection(collection).document(str(obj.id)).set(payload, merge=True)
            self._pending.pop(key, None)
        for key, obj in list(self._dirty.items()):
            collection = getattr(type(obj), "__collection_name__")
            payload = {
                field: value
                for field, value in vars(obj).items()
                if not field.startswith("_")
            }
            payload["updated_at"] = firestore.SERVER_TIMESTAMP
            self.client.collection(collection).document(str(obj.id)).set(payload, merge=True)
        self._dirty.clear()
        for key in list(self._deleted):
            collection, document_id = key.split("/", 1)
            self.client.collection(collection).document(document_id).delete()
        self._deleted.clear()

    def commit(self) -> None:
        self.flush()

    def rollback(self) -> None:
        self._pending.clear()
        self._dirty.clear()
        self._deleted.clear()

    def refresh(self, obj: FirestoreModel) -> None:
        loaded = self.get(type(obj), obj.id)
        if loaded:
            for key, value in vars(loaded).items():
                object.__setattr__(obj, key, value)

    def delete(self, obj: FirestoreModel) -> None:
        self._deleted.add(self._key(obj))
        self._pending.pop(self._key(obj), None)
        self._dirty.pop(self._key(obj), None)

    def get(self, model: type[FirestoreModel], document_id: int | str) -> FirestoreModel | None:
        collection = getattr(model, "__collection_name__")
        snapshot = self.client.collection(collection).document(str(document_id)).get()
        if not snapshot.exists:
            return None
        data = snapshot.to_dict() or {}
        data.setdefault("id", snapshot.id)
        record = model(**data)
        record._session = self
        return record

    def query(self, model: type[FirestoreModel]) -> FirestoreQuery:
        return FirestoreQuery(self, model)

    def execute(self, statement: Any) -> Any:
        return []

    def begin(self) -> "FirestoreSession":
        return self

    def __enter__(self) -> "FirestoreSession":
        return self

    def __exit__(self, exc_type: Any, exc_value: Any, traceback: Any) -> None:
        if exc_type:
            self.rollback()
        self.close()

    def close(self) -> None:
        self.is_active = False

    def _query_records(
        self,
        model: type[FirestoreModel],
        conditions: list[Any],
    ) -> list[FirestoreModel]:
        collection = getattr(model, "__collection_name__")
        snapshots = self.client.collection(collection).stream()
        records: list[FirestoreModel] = []
        for snapshot in snapshots:
            data = snapshot.to_dict() or {}
            data.setdefault("id", snapshot.id)
            try:
                record = model(**data)
                record._session = self
            except Exception:
                continue

            matches = True
            for condition in conditions:
                if isinstance(condition, FirestoreConditionGroup):
                    submatches = [self._condition_matches(record, c) for c in condition.conditions]
                    matches = all(submatches) if condition.operator == "and" else any(submatches)
                else:
                    matches = self._condition_matches(record, condition)
                if not matches:
                    break
            if matches:
                records.append(record)
        return records

    @staticmethod
    def _condition_matches(record: FirestoreModel, condition: FirestoreCondition) -> bool:
        actual = getattr(record, condition.field, None)
        if isinstance(actual, (dict, list)):
            if condition.operator == "==":
                return actual == condition.value
            return False
        if condition.operator == "==":
            return actual == condition.value
        if condition.operator == "!=":
            return actual != condition.value
        if condition.operator == "in":
            return actual in condition.value
        if condition.operator == "not-in":
            return actual not in condition.value
        if condition.operator == ">":
            return actual is not None and actual > condition.value
        if condition.operator == ">=":
            return actual is not None and actual >= condition.value
        if condition.operator == "<":
            return actual is not None and actual < condition.value
        if condition.operator == "<=":
            return actual is not None and actual <= condition.value
        return False


SessionLocal = FirestoreSession


def get_db():
    db = FirestoreSession()
    try:
        yield db
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def check_db_health() -> bool:
    return check_firestore_health()
