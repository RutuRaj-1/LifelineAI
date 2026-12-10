"""Compatibility expressions used while SQL-era service modules migrate to Firestore."""
from __future__ import annotations

from typing import Any

from .db import FirestoreCondition, FirestoreConditionGroup, FirestoreField, IntegrityError


def or_(*conditions: Any) -> FirestoreConditionGroup:
    return FirestoreConditionGroup("or", [condition for condition in conditions if condition is not None])


def and_(*conditions: Any) -> FirestoreConditionGroup:
    return FirestoreConditionGroup("and", [condition for condition in conditions if condition is not None])


class _FuncExpression:
    def __init__(self, operation: str, field: Any = None):
        self.operation = operation
        self.field = field

    def _field_name_and_transform(self) -> tuple[str | None, str | None]:
        if isinstance(self.field, FirestoreField):
            return self.field.name, self.operation if self.operation == "lower" else self.field.transform
        return None, self.operation if self.operation == "lower" else None

    def __eq__(self, other: Any) -> FirestoreCondition:
        name, transform = self._field_name_and_transform()
        return FirestoreCondition(name or "", "==", other, transform=transform)

    def __ne__(self, other: Any) -> FirestoreCondition:
        name, transform = self._field_name_and_transform()
        return FirestoreCondition(name or "", "!=", other, transform=transform)


class _Func:
    def coalesce(self, value: Any, default: Any = None) -> Any:
        if isinstance(value, (_FuncExpression, FirestoreField)):
            return _FuncExpression("coalesce", (value, default))
        return value if value is not None else default

    def max(self, field: Any) -> _FuncExpression:
        return _FuncExpression("max", field)

    def min(self, field: Any) -> _FuncExpression:
        return _FuncExpression("min", field)

    def sum(self, field: Any) -> _FuncExpression:
        return _FuncExpression("sum", field)

    def count(self, field: Any) -> _FuncExpression:
        return _FuncExpression("count", field)

    def lower(self, field: Any) -> _FuncExpression:
        return _FuncExpression("lower", field)


func = _Func()

__all__ = ["or_", "and_", "_FuncExpression", "_Func", "func", "IntegrityError"]
