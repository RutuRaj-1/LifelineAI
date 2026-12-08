"""Compatibility expressions used while SQL-era service modules migrate to Firestore."""
from __future__ import annotations

from typing import Any

from .db import FirestoreConditionGroup


def or_(*conditions: Any) -> FirestoreConditionGroup:
    return FirestoreConditionGroup("or", [condition for condition in conditions if condition is not None])


class _FuncExpression:
    def __init__(self, operation: str, field: Any = None):
        self.operation = operation
        self.field = field


class _Func:
    def coalesce(self, value: Any, default: Any = None) -> Any:
        return value if value is not None else default

    def max(self, field: Any) -> _FuncExpression:
        return _FuncExpression("max", field)

    def min(self, field: Any) -> _FuncExpression:
        return _FuncExpression("min", field)

    def sum(self, field: Any) -> _FuncExpression:
        return _FuncExpression("sum", field)

    def count(self, field: Any) -> _FuncExpression:
        return _FuncExpression("count", field)


func = _Func()


class IntegrityError(RuntimeError):
    pass
