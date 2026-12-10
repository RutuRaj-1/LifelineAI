"""Firestore-only database boundary for LifeLine AI."""
from __future__ import annotations

import contextlib
import copy
import random
import re
import threading
import time
from datetime import datetime, timezone
from typing import Any

from google.cloud import firestore
from google.cloud.firestore_v1.base_query import FieldFilter

from .infrastructure.firebase.client import get_firestore_client, check_firestore_health

_COUNTER_LOCK_MUTEX = threading.Lock()
_COUNTER_LOCKS: dict[str, threading.RLock] = {}


def _lock_for_collection(collection: str) -> threading.RLock:
    with _COUNTER_LOCK_MUTEX:
        lock = _COUNTER_LOCKS.get(collection)
        if lock is None:
            lock = threading.RLock()
            _COUNTER_LOCKS[collection] = lock
        return lock


class IntegrityError(RuntimeError):
    """Raised when a Firestore uniqueness or domain integrity constraint fails."""


def snake_name(name: str) -> str:
    return re.sub(r"(?<!^)(?=[A-Z])", "_", name).lower()


def _normalize_dt(value: Any) -> Any:
    if isinstance(value, datetime):
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)
    return value


def _values_equal(left: Any, right: Any) -> bool:
    if isinstance(left, datetime) and isinstance(right, datetime):
        return _normalize_dt(left) == _normalize_dt(right)
    return left == right


def _like_to_regex(pattern: str, case_insensitive: bool = False) -> re.Pattern[str]:
    parts: list[str] = ["^"]
    for ch in pattern:
        if ch == "%":
            parts.append(".*")
        elif ch == "_":
            parts.append(".")
        else:
            parts.append(re.escape(ch))
    parts.append("$")
    flags = re.DOTALL | (re.IGNORECASE if case_insensitive else 0)
    return re.compile("".join(parts), flags)


class FirestoreField:
    def __init__(self, name: str, owner_model: type | None = None, transform: str | None = None):
        self.name = name
        self.owner_model = owner_model
        self.transform = transform

    def lower(self) -> "FirestoreField":
        return FirestoreField(self.name, self.owner_model, transform="lower")

    def _cond(self, operator: str, value: Any) -> "FirestoreCondition":
        return FirestoreCondition(self.name, operator, value, transform=self.transform)

    def __eq__(self, other: Any) -> "FirestoreCondition":
        return self._cond("==", other)

    def __ne__(self, other: Any) -> "FirestoreCondition":
        return self._cond("!=", other)

    def is_(self, other: Any) -> "FirestoreCondition":
        return self._cond("==", other)

    def isnot(self, other: Any) -> "FirestoreCondition":
        return self._cond("!=", other)

    def is_distinct_from(self, other: Any) -> "FirestoreCondition":
        return self._cond("!=", other)

    def in_(self, values: Any) -> "FirestoreCondition":
        if isinstance(values, FirestoreQuery):
            rows = values.all()
            resolved = [row[0] if isinstance(row, tuple) else getattr(row, "id", row) for row in rows]
            return self._cond("in", resolved)
        return self._cond("in", list(values))

    def not_in(self, values: Any) -> "FirestoreCondition":
        if isinstance(values, FirestoreQuery):
            rows = values.all()
            resolved = [row[0] if isinstance(row, tuple) else getattr(row, "id", row) for row in rows]
            return self._cond("not-in", resolved)
        return self._cond("not-in", list(values))

    def notin_(self, values: Any) -> "FirestoreCondition":
        return self.not_in(values)

    def ilike(self, pattern: str) -> "FirestoreCondition":
        return self._cond("ilike", pattern)

    def like(self, pattern: str) -> "FirestoreCondition":
        return self._cond("like", pattern)

    def contains(self, substring: str) -> "FirestoreCondition":
        return self._cond("contains", substring)

    def __gt__(self, other: Any) -> "FirestoreCondition":
        return self._cond(">", other)

    def __ge__(self, other: Any) -> "FirestoreCondition":
        return self._cond(">=", other)

    def __lt__(self, other: Any) -> "FirestoreCondition":
        return self._cond("<", other)

    def __le__(self, other: Any) -> "FirestoreCondition":
        return self._cond("<=", other)

    def asc(self) -> "FirestoreOrder":
        return FirestoreOrder(self.name, False)

    def desc(self) -> "FirestoreOrder":
        return FirestoreOrder(self.name, True)


class FirestoreCondition:
    def __init__(self, field: str, operator: str, value: Any, transform: str | None = None):
        self.field = field
        self.operator = operator
        self.value = value
        self.transform = transform

    def __and__(self, other: Any) -> "FirestoreConditionGroup":
        return FirestoreConditionGroup("and", [self, other])

    def __or__(self, other: Any) -> "FirestoreConditionGroup":
        return FirestoreConditionGroup("or", [self, other])

    def __invert__(self) -> "FirestoreConditionGroup":
        return FirestoreConditionGroup("not", [self])


class FirestoreConditionGroup:
    def __init__(self, operator: str, conditions: list[Any]):
        self.operator = operator
        self.conditions = conditions

    def __and__(self, other: Any) -> "FirestoreConditionGroup":
        return FirestoreConditionGroup("and", [self, other])

    def __or__(self, other: Any) -> "FirestoreConditionGroup":
        return FirestoreConditionGroup("or", [self, other])

    def __invert__(self) -> "FirestoreConditionGroup":
        return FirestoreConditionGroup("not", [self])


class FirestoreOrder:
    def __init__(self, field: str, descending: bool = False, nulls_last: bool = True):
        self.field = field
        self.descending = descending
        self.nulls_last = nulls_last

    def nullslast(self) -> "FirestoreOrder":
        return FirestoreOrder(self.field, self.descending, nulls_last=True)

    def nullsfirst(self) -> "FirestoreOrder":
        return FirestoreOrder(self.field, self.descending, nulls_last=False)


class _FirestoreModelMeta(type):
    def __getattr__(cls, name: str) -> FirestoreField:
        return FirestoreField(name, cls)


_SINGULAR_RELATIONSHIPS: dict[str, tuple[str, str]] = {
    "hospital": ("Hospital", "hospital_id"),
    "patient": ("Patient", "patient_id"),
    "doctor": ("Doctor", "doctor_id"),
    "emergency_case": ("EmergencyCase", "emergency_case_id"),
    "user": ("User", "user_id"),
    "encounter": ("PatientEncounter", "patient_encounter_id"),
    "patient_encounter": ("PatientEncounter", "patient_encounter_id"),
    "household": ("Household", "household_id"),
    "department": ("HospitalDepartment", "department_id"),
    "ward": ("HospitalWard", "ward_id"),
    "room": ("HospitalRoom", "room_id"),
    "unit": ("PhysicalResourceUnit", "physical_resource_unit_id"),
    "physical_unit": ("PhysicalResourceUnit", "physical_resource_unit_id"),
    "physical_resource_unit": ("PhysicalResourceUnit", "physical_resource_unit_id"),
    "hospital_resource": ("HospitalResource", "hospital_resource_id"),
    "resource_reservation": ("ResourceReservation", "resource_reservation_id"),
    "referral_request": ("ReferralRequest", "referral_request_id"),
    "application": ("HospitalOnboardingApplication", "application_id"),
    "current_department": ("HospitalDepartment", "current_department_id"),
    "current_ward": ("HospitalWard", "current_ward_id"),
    "current_room": ("HospitalRoom", "current_room_id"),
    "current_bed": ("PhysicalResourceUnit", "current_bed_id"),
    "from_department": ("HospitalDepartment", "from_department_id"),
    "to_department": ("HospitalDepartment", "to_department_id"),
    "from_ward": ("HospitalWard", "from_ward_id"),
    "to_ward": ("HospitalWard", "to_ward_id"),
    "from_room": ("HospitalRoom", "from_room_id"),
    "to_room": ("HospitalRoom", "to_room_id"),
    "from_bed": ("PhysicalResourceUnit", "from_bed_id"),
    "to_bed": ("PhysicalResourceUnit", "to_bed_id"),
    "target_department": ("HospitalDepartment", "target_department_id"),
    "target_ward": ("HospitalWard", "target_ward_id"),
    "requesting_doctor": ("Doctor", "requesting_doctor_id"),
    "assigned_doctor": ("Doctor", "assigned_doctor_id"),
    "authorized_by_doctor": ("Doctor", "authorized_by_doctor_id"),
    "schedule": ("MedicationReminderSchedule", "schedule_id"),
    "created_by_user": ("User", "created_by_user_id"),
    "source_follow_up_plan": ("FollowUpPlan", "source_follow_up_plan_id"),
}

_PLURAL_NAMES = {
    "departments", "capabilities", "wards", "rooms", "units", "resources",
    "clinical_facts", "provenance_records", "medical_reports", "referral_requests",
    "responses", "reservations", "allocations", "incidents", "incident_reports",
    "handovers", "discharge_summaries", "outcomes", "documents", "events",
    "members", "occurrences", "referrals", "invitations", "appointments",
    "reminders", "movements", "assessments", "notifications", "updates", "plans",
    "consultation_requests", "assignments", "prescriptions", "schedules",
}


_MODEL_DEFAULTS: dict[str, dict[str, Any]] = {
    "Hospital": {"status": "VERIFIED", "operational_status": "ACTIVE", "hospital_type": "GENERAL"},
    "HospitalDepartment": {"operational_status": "ACTIVE"},
    "HospitalCapability": {"availability_mode": "24_7", "verification_status": "UNVERIFIED"},
    "Doctor": {"credential_status": "PENDING_REVIEW", "is_available": True},
    "SpecialistAvailability": {"availability_status": "AVAILABLE", "shift_type": "CUSTOM", "shift_status": "SCHEDULED", "timezone_name": "UTC", "on_call": False},
    "Patient": {"consent_ai_summary": True, "profile_type": "ADULT_SELF", "authority_type": "SELF_OWNED", "authority_verification_status": "SELF_ASSERTED"},
    "PatientClinicalFact": {"clinical_status": "ACTIVE"},
    "ClinicalProvenance": {"verification_status": "UNVERIFIED"},
    "MedicalReport": {"ocr_status": "ok", "processing_status": "UPLOADED", "source_version": 1},
    "HospitalResource": {"tracking_mode": "AGGREGATE_ONLY", "operational_status": "FUNCTIONAL", "occupied_count": 0, "maintenance_count": 0, "cleaning_count": 0, "status_source": "MANUAL", "freshness_window_minutes": 60},
    "ResourceStatusHistory": {"verification_source": "MANUAL"},
    "EmergencyCase": {"status": "CREATED", "priority": 3, "origin_type": "PATIENT_SOS", "referral_round": 1, "handover_status": "PENDING", "location_source": "UNAVAILABLE"},
    "ReferralRequest": {"request_round": 1, "status": "SENT", "is_active_acceptance": False, "request_origin": "CLINICIAN_REFERRAL", "is_general_intake": False},
    "ResourceReservation": {"quantity": 1, "reservation_status": "HELD"},
    "EmergencyIncidentReport": {"reporter_type": "PATIENT", "report_type": "TEXT", "verification_status": "UNVERIFIED", "transcription_status": "NONE"},
    "ClinicalHandover": {"version": 1, "status": "PENDING_REVIEW", "is_current_approved": False},
    "HandoverAcknowledgement": {"status": "ACKNOWLEDGED"},
    "Notification": {"channel": "dashboard", "is_read": False},
    "ActivityLog": {"actor": "system"},
    "EmergencyOutcome": {"verification_status": "UNVERIFIED", "version": 1},
    "DischargeSummary": {"version": 1, "status": "DRAFT", "is_current_approved": False},
    "MedicationReconciliation": {"ambiguous_match_flagged": False, "verification_status": "UNVERIFIED"},
    "FollowUpPlan": {"coordinating_party": "SHARED", "status": "PLANNED"},
    "Household": {"status": "ACTIVE"},
    "HouseholdAccountMembership": {"household_role": "MEMBER", "status": "ACTIVE"},
    "HouseholdMember": {"relationship_label": "OTHER", "membership_type": "SELF_MANAGED", "membership_status": "ACTIVE"},
    "HouseholdInvitation": {"intended_membership_role": "MEMBER", "relationship_label": "OTHER", "status": "PENDING"},
    "CaregiverRelationship": {"relationship_type": "CAREGIVER", "status": "PENDING", "authority_type": "PATIENT_DELEGATED"},
    "PatientAccessGrant": {"status": "ACTIVE"},
    "ConsentRecord": {"consent_version": "1.0"},
    "AccessAuditEvent": {"outcome": "ALLOWED"},
    "EmergencyCaseAccessGrant": {"purpose": "PRE_HOSPITAL_COORDINATION", "status": "ACTIVE"},
    "PrescriptionRecord": {"source_type": "PATIENT_REPORTED", "verification_status": "UNVERIFIED", "status": "ACTIVE", "review_required": False},
    "MedicationReminderSchedule": {"scheduled_local_time": "08:00", "timezone": "UTC", "recurrence_type": "DAILY", "status": "ACTIVE", "review_flagged": False},
    "MedicationReminderOccurrence": {"status": "SCHEDULED"},
    "CareNote": {"category": "GENERAL", "visibility": "SHARED_CAREGIVERS", "status": "ACTIVE"},
    "CareTask": {"category": "CAREGIVING_SUPPORT", "priority": "NORMAL", "status": "PENDING"},
    "Appointment": {"timezone": "UTC", "source_type": "HOUSEHOLD_ENTERED", "status": "SCHEDULED"},
    "HospitalOnboardingApplication": {"institution_type": "GENERAL", "representative_relationship": "AUTHORIZED_REPRESENTATIVE", "acknowledge_authority": False, "application_status": "DRAFT"},
    "InstitutionalVerificationDocument": {"verification_status": "UNVERIFIED"},
    "HospitalStaffMembership": {"membership_status": "ACTIVE"},
    "HospitalStaffInvitation": {"status": "PENDING"},
    "DoctorCredential": {"credential_status": "PENDING_REVIEW"},
    "HospitalWard": {"ward_type": "GENERAL", "operational_status": "ACTIVE"},
    "HospitalRoom": {"room_type": "BAY", "operational_status": "ACTIVE"},
    "PhysicalResourceUnit": {"operational_status": "OPERATIONAL", "staffing_status": "UNKNOWN", "allocation_state": "UNALLOCATED", "freshness_window_minutes": 60},
    "PatientEncounter": {"encounter_type": "EMERGENCY_WALK_IN", "encounter_status": "ARRIVED", "identity_status": "LINKED"},
    "ResourceAllocation": {"allocation_status": "RESERVED"},
    "DoctorOperationalStatus": {"availability_status": "UNKNOWN", "location_source": "UNKNOWN", "status_source": "UNKNOWN"},
    "DoctorAssignment": {"assignment_type": "INITIAL_ASSESSMENT", "assignment_status": "ASSIGNED", "is_exclusive_commitment": False},
    "ClinicalAssessment": {"assessment_type": "INITIAL_ASSESSMENT", "assessment_status": "DRAFT", "version": 1},
    "SpecialistConsultationRequest": {"clinician_recorded_urgency": "URGENT", "transfer_of_primary_care": False, "request_status": "REQUESTED"},
    "ClinicalTransferAuthorization": {"authorization_status": "APPROVED"},
    "EmergencyInformationSharingGrant": {"grant_status": "ACTIVE"},
    "EmergencyLocationUpdate": {"location_source": "PATIENT_DEVICE", "subject_type": "PATIENT"},
    "MedicalDocumentChunk": {"source_version": 1, "is_active": True},
    "AiIntelligenceTask": {"operation_type": "SOS_CONTEXT", "workflow_path": "PATH_A_SOS", "task_status": "QUEUED", "generation_mode": "DETERMINISTIC_FALLBACK", "validation_status": "PENDING", "attempt_count": 0},
    "AiContextDraft": {"version": 1, "draft_type": "EMERGENCY_CONTEXT", "generation_mode": "DETERMINISTIC_FALLBACK", "validation_status": "VALID", "is_current": True},
}


class FirestoreModel(metaclass=_FirestoreModelMeta):
    __collection_name__: str

    def __init__(self, **kwargs: Any):
        model_defaults = _MODEL_DEFAULTS.get(type(self).__name__, {})
        for key, value in model_defaults.items():
            if key not in kwargs:
                object.__setattr__(self, key, copy.deepcopy(value))
        for key, value in kwargs.items():
            object.__setattr__(self, key, value)
        if "id" not in self.__dict__:
            object.__setattr__(self, "id", None)
        if "created_at" not in self.__dict__:
            object.__setattr__(self, "created_at", datetime.now(timezone.utc))
        if "updated_at" not in self.__dict__:
            object.__setattr__(self, "updated_at", self.created_at)

    def __setattr__(self, name: str, value: Any) -> None:
        object.__setattr__(self, name, value)
        session = self.__dict__.get("_session")
        if session is not None and not name.startswith("_") and name not in {"id", "created_at", "updated_at"}:
            key = self._session_key()
            if key not in session._pending and key not in session._deleted:
                session._dirty[key] = self

    def _session_key(self) -> str:
        collection = getattr(type(self), "__collection_name__")
        return f"{collection}/{getattr(self, 'id', '')}"

    def _resolve_plural_spec(self, name: str) -> tuple[str, str] | None:
        cls_name = type(self).__name__
        if name == "capabilities":
            return ("HospitalCapability", "department_id" if cls_name == "HospitalDepartment" else "hospital_id")
        if name == "wards":
            return ("HospitalWard", "department_id" if cls_name == "HospitalDepartment" else "hospital_id")
        if name == "rooms":
            return ("HospitalRoom", "ward_id" if cls_name == "HospitalWard" else "hospital_id")
        if name == "units":
            if cls_name == "HospitalRoom":
                return ("PhysicalResourceUnit", "room_id")
            if cls_name == "HospitalWard":
                return ("PhysicalResourceUnit", "ward_id")
            if cls_name == "HospitalResource":
                return ("PhysicalResourceUnit", "hospital_resource_id")
            return ("PhysicalResourceUnit", "hospital_id")
        if name == "allocations":
            if cls_name == "PatientEncounter":
                return ("ResourceAllocation", "patient_encounter_id")
            if cls_name == "PhysicalResourceUnit":
                return ("ResourceAllocation", "physical_resource_unit_id")
            return ("ResourceAllocation", "hospital_id")
        if name == "reservations":
            if cls_name == "ReferralRequest":
                return ("ResourceReservation", "referral_request_id")
            if cls_name == "HospitalResource":
                return ("ResourceReservation", "hospital_resource_id")
            return ("ResourceReservation", "hospital_id")
        if name == "outcomes":
            return ("EmergencyOutcome", "emergency_case_id" if cls_name == "EmergencyCase" else "patient_id")
        static_plural: dict[str, tuple[str, str]] = {
            "departments": ("HospitalDepartment", "hospital_id"),
            "resources": ("HospitalResource", "hospital_id"),
            "clinical_facts": ("PatientClinicalFact", "patient_id"),
            "provenance_records": ("ClinicalProvenance", "clinical_fact_id"),
            "medical_reports": ("MedicalReport", "patient_id"),
            "referral_requests": ("ReferralRequest", "emergency_case_id"),
            "responses": ("ReferralResponse", "referral_request_id"),
            "incidents": ("EmergencyIncidentReport", "emergency_case_id"),
            "incident_reports": ("EmergencyIncidentReport", "emergency_case_id"),
            "handovers": ("ClinicalHandover", "emergency_case_id"),
            "discharge_summaries": ("DischargeSummary", "emergency_case_id"),
            "documents": ("InstitutionalVerificationDocument", "application_id"),
            "events": ("HospitalVerificationEvent", "application_id"),
            "members": ("HouseholdMember", "household_id"),
            "occurrences": ("MedicationReminderOccurrence", "schedule_id"),
            "assessments": ("ClinicalAssessment", "patient_encounter_id"),
            "movements": ("PatientMovementHistory", "patient_encounter_id"),
            "assignments": ("DoctorAssignment", "patient_encounter_id"),
        }
        return static_plural.get(name)

    def __getattr__(self, name: str) -> Any:
        if name.startswith("_"):
            raise AttributeError(name)
        cls_name = type(self).__name__
        if cls_name == "Patient":
            if name == "display_name":
                u = self.user
                return (u.full_name if u else None) or self.__dict__.get("full_name") or f"Patient #{self.__dict__.get('id')}"
            if name == "contact_phone":
                u = self.user
                return (u.phone if u else None) or self.__dict__.get("phone")
        model_defaults = _MODEL_DEFAULTS.get(cls_name, {})
        if name in model_defaults:
            return model_defaults[name]
        fallback_defaults = {
            "operational_status": "ACTIVE",
            "membership_status": "ACTIVE",
            "credential_status": "PENDING_REVIEW",
            "verification_notes": "",
            "rejection_reason": None,
        }
        if name in fallback_defaults:
            return fallback_defaults[name]
        session = self.__dict__.get("_session")
        if name in _SINGULAR_RELATIONSHIPS:
            if session is None:
                return None
            from . import models
            model_name, foreign_field = _SINGULAR_RELATIONSHIPS[name]
            owner_id = self.__dict__.get(foreign_field)
            if owner_id is None and name == "doctor" and cls_name == "ClinicalTransferAuthorization":
                owner_id = self.__dict__.get("authorized_by_doctor_id")
            if owner_id is None:
                return None
            model = getattr(models, model_name)
            return session.get(model, owner_id)
        plural_spec = self._resolve_plural_spec(name)
        if plural_spec is not None:
            if session is None:
                return []
            from . import models
            model_name, foreign_key = plural_spec
            owner_id = self.__dict__.get("id")
            if owner_id is None:
                return []
            model = getattr(models, model_name)
            return session._query_records(model, [FirestoreCondition(foreign_key, "==", owner_id)])
        if name in _PLURAL_NAMES:
            return []
        return None

    def __repr__(self) -> str:
        return f"<{type(self).__name__} id={getattr(self, 'id', None)}>"


def model_class(name: str, collection_name: str | None = None):
    cls = type(name, (FirestoreModel,), {})
    cls.__collection_name__ = collection_name or snake_name(name) + "s"
    return cls


def _is_func_expr(obj: Any) -> bool:
    return getattr(type(obj), "__name__", None) == "_FuncExpression"


def _extract_func_target(expr: Any) -> tuple[type | None, str | None]:
    cur = expr
    while cur is not None:
        if isinstance(cur, FirestoreField):
            return cur.owner_model, cur.name
        if not _is_func_expr(cur):
            break
        field_attr = getattr(cur, "field", None)
        if isinstance(field_attr, tuple) and field_attr:
            cur = field_attr[0]
        elif field_attr is not None and field_attr is not cur:
            cur = field_attr
        else:
            break
    return None, None


def _eval_func_expr(expr: Any, records: list[FirestoreModel]) -> Any:
    op = expr.operation if _is_func_expr(expr) else None
    if op == "coalesce":
        inner, default = expr.field
        if _is_func_expr(inner):
            val = _eval_func_expr(inner, records)
            return default if val is None else val
        if isinstance(inner, FirestoreField):
            vals = [getattr(r, inner.name, None) for r in records if getattr(r, inner.name, None) is not None]
            return vals[0] if vals else default
        return default if inner is None else inner
    _, field_name = _extract_func_target(expr)
    if op == "count":
        if not field_name or field_name == "*":
            return len(records)
        return sum(1 for r in records if getattr(r, field_name, None) is not None)
    vals = [getattr(r, field_name, None) for r in records if field_name and getattr(r, field_name, None) is not None]
    if op == "max":
        return max((_normalize_dt(v) for v in vals), default=None) if vals else None
    if op == "min":
        return min((_normalize_dt(v) for v in vals), default=None) if vals else None
    if op == "sum":
        return sum(vals) if vals else None
    return None


class FirestoreQuery:
    def __init__(self, session: "FirestoreSession", model: Any):
        self.session = session
        self.projection: str | None = None
        self.func_expr: Any = None
        if _is_func_expr(model):
            self.func_expr = model
            target_model, _ = _extract_func_target(model)
            self.model = target_model
        elif isinstance(model, FirestoreField):
            self.projection = model.name
            self.model = model.owner_model
        else:
            self.model = model
        self.conditions: list[Any] = []
        self.orders: list[FirestoreOrder] = []
        self.limit_count: int | None = None
        self.offset_count: int | None = None
        self._distinct: bool = False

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

    def distinct(self, *args: Any, **kwargs: Any) -> "FirestoreQuery":
        self._distinct = True
        return self

    def with_for_update(self, *args: Any, **kwargs: Any) -> "FirestoreQuery":
        return self

    def order_by(self, *orders: Any) -> "FirestoreQuery":
        for order in orders:
            if isinstance(order, FirestoreOrder):
                self.orders.append(order)
            elif isinstance(order, FirestoreField):
                self.orders.append(FirestoreOrder(order.name, False))
            elif isinstance(order, str):
                self.orders.append(FirestoreOrder(order.lstrip("-"), order.startswith("-")))
        return self

    def limit(self, count: int) -> "FirestoreQuery":
        self.limit_count = count
        return self

    def offset(self, count: int) -> "FirestoreQuery":
        self.offset_count = count
        return self

    def all(self) -> list[Any]:
        records = self.session._query_records(self.model, self.conditions)
        if self.orders:
            for order in reversed(self.orders):
                f = order.field
                non_null = [r for r in records if getattr(r, f, None) is not None]
                nulls = [r for r in records if getattr(r, f, None) is None]
                non_null.sort(
                    key=lambda r, fld=f: _normalize_dt(getattr(r, fld)),
                    reverse=order.descending,
                )
                records = (non_null + nulls) if order.nulls_last else (nulls + non_null)
        if self.offset_count:
            records = records[self.offset_count:]
        if self.limit_count is not None:
            records = records[:self.limit_count]
        if self.func_expr is not None:
            return [(_eval_func_expr(self.func_expr, records),)]
        if self.projection:
            return [(getattr(record, self.projection, None),) for record in records]
        return records

    def scalar(self) -> Any:
        if self.func_expr is not None:
            records = self.session._query_records(self.model, self.conditions)
            return _eval_func_expr(self.func_expr, records)
        row = self.first()
        if row is None:
            return None
        if isinstance(row, tuple):
            return row[0] if row else None
        return row

    def first(self) -> Any:
        rows = self.limit(1).all()
        return rows[0] if rows else None

    def one(self) -> Any:
        rows = self.limit(2).all()
        if len(rows) != 1:
            raise RuntimeError(f"Expected exactly 1 row for one(), found {len(rows)}")
        return rows[0]

    def one_or_none(self) -> Any:
        rows = self.limit(2).all()
        if len(rows) > 1:
            raise RuntimeError("Multiple rows found for one_or_none")
        return rows[0] if rows else None

    def count(self) -> int:
        return len(self.session._query_records(self.model, self.conditions))

    def update(self, values: dict[str, Any], synchronize_session: Any = None) -> int:
        rows = self.all()
        for row in rows:
            for key, value in values.items():
                setattr(row, key, value)
            key = row._session_key()
            if key not in self.session._pending:
                self.session._dirty[key] = row
        return len(rows)

    def delete(self, synchronize_session: Any = None) -> int:
        rows = self.all()
        for row in rows:
            self.session.delete(row)
        return len(rows)

    def exists(self) -> bool:
        return self.first() is not None


class _NestedSavepoint:
    """Savepoint context manager supporting partial rollback within FirestoreSession."""

    def __init__(self, session: "FirestoreSession"):
        self.session = session
        self._undo_len = 0
        self._pending_keys: set[str] = set()
        self._dirty_snapshots: dict[str, dict[str, Any]] = {}
        self._deleted_copy: set[str] = set()

    def __enter__(self) -> "_NestedSavepoint":
        self._undo_len = len(self.session._undo_log)
        self._pending_keys = set(self.session._pending.keys())
        self._dirty_snapshots = {
            k: {fld: copy.deepcopy(val) for fld, val in vars(v).items() if not fld.startswith("_")}
            for k, v in self.session._dirty.items()
        }
        self._deleted_copy = set(self.session._deleted)
        return self

    def __exit__(self, exc_type: Any, exc_value: Any, traceback: Any) -> bool:
        if exc_type is not None:
            self.session._rollback_to_savepoint(
                self._undo_len,
                self._pending_keys,
                self._dirty_snapshots,
                self._deleted_copy,
            )
        return False


_UNIQUE_FIELD_RULES: dict[str, list[tuple[tuple[str, ...], Any]]] = {
    "users": [(("email",), None)],
    "hospital_departments": [(("hospital_id", "department_code"), None)],
    "hospital_capabilities": [(("hospital_id", "capability_code"), None)],
    "hospital_resources": [(("hospital_id", "resource_type"), None)],
    "doctors": [(("user_id",), None)],
    "patients": [(("user_id",), None), (("family_code",), None)],
    "emergency_cases": [(("idempotency_key",), None)],
    "referral_requests": [
        (("request_reference",), None),
        (("idempotency_key",), None),
        (("emergency_case_id", "hospital_id", "request_round"), None),
        (("emergency_case_id",), lambda d: d.get("status") == "ACCEPTED"),
    ],
    "referral_responses": [(("idempotency_key",), None)],
    "resource_reservations": [(("idempotency_key",), None)],
    "emergency_incident_reports": [(("idempotency_key",), None)],
    "clinical_handovers": [(("emergency_case_id", "version"), None), (("idempotency_key",), None)],
    "discharge_summaries": [(("emergency_case_id", "version"), None), (("idempotency_key",), None)],
    "household_invitations": [(("token_hash",), None)],
    "hospital_staff_invitations": [(("token_hash",), None)],
    "medication_reminder_occurrences": [(("schedule_id", "due_at"), None), (("schedule_id", "occurrence_date"), None)],
    "hospital_wards": [(("hospital_id", "ward_code"), None)],
    "hospital_rooms": [(("ward_id", "room_number"), None)],
    "physical_resource_units": [(("hospital_id", "unit_code"), None)],
    "patient_encounters": [
        (("hospital_id", "encounter_reference"), None),
        (("hospital_id", "emergency_case_id"), lambda d: d.get("emergency_case_id") is not None and d.get("encounter_status") != "CANCELLED"),
    ],
    "doctor_operational_statuses": [(("doctor_id",), None)],
    "ai_intelligence_tasks": [(("idempotency_key",), None)],
    "idempotency_records": [(("key",), None)],
    "notifications": [(("dedupe_key",), lambda d: d.get("dedupe_key") is not None)],
    "caregiver_relationships": [(("patient_id", "caregiver_user_id"), lambda d: d.get("status") == "ACTIVE")],
    "patient_access_grants": [(("patient_id", "grantee_user_id", "scope"), lambda d: d.get("status") == "ACTIVE")],
    "emergency_case_access_grants": [(("emergency_case_id", "doctor_user_id"), lambda d: d.get("status") == "ACTIVE")],
    "appointments": [(("source_follow_up_plan_id",), lambda d: d.get("source_follow_up_plan_id") is not None and d.get("status") != "CANCELLED")],
    "hospital_staff_memberships": [(("user_id",), lambda d: d.get("membership_status") in ("PENDING_ACTIVATION", "ACTIVE", "SUSPENDED"))],
    "resource_allocations": [
        (("physical_resource_unit_id",), lambda d: d.get("allocation_status") in ("HELD", "RESERVED", "OCCUPIED")),
        (("resource_reservation_id",), lambda d: d.get("resource_reservation_id") is not None and d.get("allocation_status") in ("HELD", "RESERVED", "OCCUPIED")),
    ],
    "doctor_assignments": [
        (("patient_encounter_id", "assignment_type"), lambda d: d.get("assignment_status") in ("REQUESTED", "ASSIGNED", "ACKNOWLEDGED", "IN_PROGRESS")),
        (("doctor_id",), lambda d: bool(d.get("is_exclusive_commitment")) and d.get("assignment_status") in ("REQUESTED", "ASSIGNED", "ACKNOWLEDGED", "IN_PROGRESS")),
    ],
}


class FirestoreSession:
    def __init__(self, client=None):
        if client is not None:
            self.client = client
            self.mode = "custom"
            self.project_id = getattr(client, "project", "custom")
        else:
            self.client, self.mode, self.project_id = get_firestore_client()
        self._pending: dict[str, FirestoreModel] = {}
        self._dirty: dict[str, FirestoreModel] = {}
        self._deleted: set[str] = set()
        self._undo_log: list[tuple[str, str, dict[str, Any] | None]] = []
        self.is_active = True

    @property
    def bind(self) -> Any:
        return None

    def _key(self, model: FirestoreModel) -> str:
        collection = getattr(type(model), "__collection_name__")
        return f"{collection}/{model.id}"

    def _allocate_id(self, collection: str) -> int:
        lock = _lock_for_collection(collection)
        with lock:
            counter_ref = self.client.collection("system_counters").document(collection)
            last_exc: Exception | None = None
            for attempt in range(12):
                try:
                    transaction = self.client.transaction()

                    @firestore.transactional
                    def increment(current):
                        snapshot = counter_ref.get(transaction=current)
                        value = snapshot.to_dict().get("value", 0) if snapshot.exists else 0
                        value += 1
                        current.set(counter_ref, {"value": value, "updated_at": firestore.SERVER_TIMESTAMP})
                        return value

                    return int(increment(transaction))
                except Exception as exc:  # noqa: BLE001
                    last_exc = exc
                    time.sleep(min(0.25, 0.015 * (1.5 ** attempt)) + random.uniform(0, 0.02))
            raise last_exc if last_exc is not None else RuntimeError(f"Failed to allocate id for {collection}")

    def add(self, obj: FirestoreModel) -> None:
        if getattr(obj, "id", None) is None:
            collection = getattr(type(obj), "__collection_name__")
            obj.id = self._allocate_id(collection)
        object.__setattr__(obj, "_session", self)
        key = self._key(obj)
        self._deleted.discard(key)
        self._pending[key] = obj

    def add_all(self, objs: list[FirestoreModel]) -> None:
        for obj in objs:
            self.add(obj)

    def _serialize_obj(self, obj: FirestoreModel, is_new: bool) -> dict[str, Any]:
        payload = {
            field: value
            for field, value in vars(obj).items()
            if not field.startswith("_")
        }
        payload["id"] = obj.id
        if is_new:
            payload["schema_version"] = 1
        payload["updated_at"] = firestore.SERVER_TIMESTAMP
        return payload

    def _validate_record(self, collection: str, payload: dict[str, Any], obj_id: Any, batch_staged: dict[str, dict[str, Any]]) -> None:
        if collection == "hospital_resources":
            total = payload.get("total", 0)
            available = payload.get("available", 0)
            if total is not None and total < 0:
                raise ValueError(f"Hospital resource total cannot be negative: {total}")
            if available is not None and available < 0:
                raise ValueError(f"Hospital resource available cannot be negative: {available}")
        if collection == "resource_reservations":
            quantity = payload.get("quantity", 0)
            if quantity is not None and quantity <= 0:
                raise ValueError(f"Resource reservation quantity must be positive: {quantity}")

        rules = _UNIQUE_FIELD_RULES.get(collection)
        if not rules:
            return
        for fields, predicate in rules:
            if predicate is not None and not predicate(payload):
                continue
            values = tuple(payload.get(field) for field in fields)
            if not all(v is not None for v in values):
                continue
            # Check other objects already validated in this same flush batch.
            for other_key, other_data in batch_staged.items():
                other_col, other_id = other_key.split("/", 1)
                if other_col != collection or str(other_id) == str(obj_id):
                    continue
                if predicate is not None and not predicate(other_data):
                    continue
                if all(_values_equal(other_data.get(f), val) for f, val in zip(fields, values)):
                    raise IntegrityError(f"Uniqueness constraint violated for {collection}.{','.join(fields)}")

            # Indexed lookup on primary uniqueness column in Firestore.
            anchor_field = fields[0]
            anchor_val = values[0]
            try:
                candidates = self.client.collection(collection).where(filter=FieldFilter(anchor_field, "==", anchor_val)).stream()
            except Exception:
                candidates = self.client.collection(collection).stream()
            for existing in candidates:
                key = f"{collection}/{existing.id}"
                if str(existing.id) == str(obj_id) or key in self._deleted or key in batch_staged:
                    continue
                data = existing.to_dict() or {}
                if predicate is not None and not predicate(data):
                    continue
                if all(_values_equal(data.get(f), val) for f, val in zip(fields, values)):
                    raise IntegrityError(f"Uniqueness constraint violated for {collection}.{','.join(fields)}")

    @staticmethod
    def _guard_specs(collection: str, doc_id: str, payload: dict[str, Any]) -> list[tuple[str, bool]]:
        """Return (guard_doc_id, should_claim) pairs for concurrency-sensitive unique invariants."""
        specs: list[tuple[str, bool]] = []
        if collection == "referral_requests" and payload.get("emergency_case_id") is not None:
            specs.append((f"uq_ref_accept_case_{payload['emergency_case_id']}", payload.get("status") == "ACCEPTED"))
        elif collection == "resource_allocations":
            active = payload.get("allocation_status") in ("HELD", "RESERVED", "OCCUPIED")
            if payload.get("physical_resource_unit_id") is not None:
                specs.append((f"uq_alloc_unit_{payload['physical_resource_unit_id']}", active))
            if payload.get("resource_reservation_id") is not None:
                specs.append((f"uq_alloc_resv_{payload['resource_reservation_id']}", active))
        elif collection == "doctor_assignments":
            active = payload.get("assignment_status") in ("REQUESTED", "ASSIGNED", "ACKNOWLEDGED", "IN_PROGRESS")
            if payload.get("patient_encounter_id") is not None and payload.get("assignment_type"):
                specs.append((f"uq_doc_assign_{payload['patient_encounter_id']}_{payload['assignment_type']}", active))
            if payload.get("doctor_id") is not None:
                specs.append((f"uq_doc_excl_{payload['doctor_id']}", active and bool(payload.get("is_exclusive_commitment"))))
        return specs

    def flush(self) -> None:
        staged: list[tuple[str, str, str, FirestoreModel, dict[str, Any], bool]] = []
        batch_map: dict[str, dict[str, Any]] = {}

        for key, obj in list(self._pending.items()):
            collection = getattr(type(obj), "__collection_name__")
            payload = self._serialize_obj(obj, is_new=True)
            self._validate_record(collection, payload, obj.id, batch_map)
            staged.append((key, collection, str(obj.id), obj, payload, True))
            batch_map[key] = payload

        for key, obj in list(self._dirty.items()):
            if key in batch_map or key in self._deleted:
                continue
            collection = getattr(type(obj), "__collection_name__")
            payload = self._serialize_obj(obj, is_new=False)
            self._validate_record(collection, payload, obj.id, batch_map)
            staged.append((key, collection, str(obj.id), obj, payload, False))
            batch_map[key] = payload

        delete_keys = list(self._deleted)
        if not staged and not delete_keys:
            return

        # Compute deterministic concurrency guard checks & atomic Firestore transaction write
        guard_actions: list[tuple[str, str, bool]] = []
        for key, col, doc_id, _, payload, _ in staged:
            for g_id, should_claim in self._guard_specs(col, doc_id, payload):
                guard_actions.append((g_id, key, should_claim))
        # Process releases before claims so same-transaction swaps (e.g. DECLINED -> ACCEPTED) succeed atomically
        guard_actions.sort(key=lambda item: 1 if item[2] else 0)

        lock_keys = sorted({f"guard:{g_id}" for g_id, _, _ in guard_actions})
        with contextlib.ExitStack() as lock_stack:
            for lk in lock_keys:
                lock_stack.enter_context(_lock_for_collection(lk))

            @firestore.transactional
            def _commit_tx(tx) -> list[tuple[str, str, dict[str, Any] | None]]:
                # Phase 1: ALL reads before ANY writes
                undo_entries: list[tuple[str, str, dict[str, Any] | None]] = []
                refs_to_snapshot: list[tuple[str, str]] = [(col, doc_id) for _, col, doc_id, _, _, _ in staged]
                for d_key in delete_keys:
                    d_col, d_id = d_key.split("/", 1)
                    refs_to_snapshot.append((d_col, d_id))

                guard_snaps: dict[str, Any] = {}
                for g_id, _, _ in guard_actions:
                    if g_id not in guard_snaps:
                        guard_snaps[g_id] = self.client.collection("uniqueness_guards").document(g_id).get(transaction=tx)

                # Check deleted docs' guards too so deleting releases active locks cleanly
                del_guard_snaps: list[tuple[str, str, Any]] = []
                for col, doc_id in refs_to_snapshot:
                    snap = self.client.collection(col).document(doc_id).get(transaction=tx)
                    snap_dict = copy.deepcopy(snap.to_dict()) if snap.exists else None
                    undo_entries.append((col, doc_id, snap_dict))
                    if f"{col}/{doc_id}" in delete_keys and snap_dict:
                        for g_id, _ in self._guard_specs(col, doc_id, snap_dict):
                            gsnap = self.client.collection("uniqueness_guards").document(g_id).get(transaction=tx)
                            del_guard_snaps.append((f"{col}/{doc_id}", g_id, gsnap))

                # Validate guards using fresh transactional reads (raises IntegrityError on concurrent conflict)
                pending_claims: dict[str, str] = {}
                for g_id, owner_key, should_claim in guard_actions:
                    gsnap = guard_snaps[g_id]
                    existing_owner = (gsnap.to_dict() or {}).get("owner") if gsnap.exists else None
                    effective_owner = pending_claims.get(g_id, existing_owner)
                    if should_claim:
                        if effective_owner not in (None, "__DELETE__") and effective_owner != owner_key and effective_owner not in delete_keys:
                            raise IntegrityError(f"Concurrent uniqueness guard conflict on {g_id}")
                        pending_claims[g_id] = owner_key
                    elif effective_owner == owner_key:
                        pending_claims[g_id] = "__DELETE__"

                # Phase 2: ALL writes inside atomic Firestore transaction
                for g_id, new_owner in pending_claims.items():
                    gsnap = guard_snaps[g_id]
                    undo_entries.append(("uniqueness_guards", g_id, copy.deepcopy(gsnap.to_dict()) if gsnap.exists else None))
                    g_ref = self.client.collection("uniqueness_guards").document(g_id)
                    if new_owner == "__DELETE__":
                        tx.delete(g_ref)
                    else:
                        tx.set(g_ref, {"guard_name": g_id, "owner": new_owner, "schema_version": 1})
                for owner_key, g_id, gsnap in del_guard_snaps:
                    if gsnap.exists and (gsnap.to_dict() or {}).get("owner") == owner_key and g_id not in pending_claims:
                        undo_entries.append(("uniqueness_guards", g_id, copy.deepcopy(gsnap.to_dict())))
                        tx.delete(self.client.collection("uniqueness_guards").document(g_id))

                for _, col, doc_id, _, payload, _ in staged:
                    tx.set(self.client.collection(col).document(doc_id), payload, merge=True)
                for d_key in delete_keys:
                    d_col, d_id = d_key.split("/", 1)
                    tx.delete(self.client.collection(d_col).document(d_id))
                return undo_entries

            last_tx_exc: Exception | None = None
            undo_entries: list[tuple[str, str, dict[str, Any] | None]] = []
            for tx_attempt in range(5):
                try:
                    transaction = self.client.transaction()
                    undo_entries = _commit_tx(transaction)
                    last_tx_exc = None
                    break
                except IntegrityError:
                    raise
                except Exception as exc:  # noqa: BLE001
                    last_tx_exc = exc
                    if tx_attempt < 4 and "Aborted" in type(exc).__name__ or "lock timeout" in str(exc).lower():
                        time.sleep(0.02 * (tx_attempt + 1) + random.uniform(0, 0.02))
                        continue
                    raise
            if last_tx_exc is not None:
                if any(should_claim for _, _, should_claim in guard_actions):
                    raise IntegrityError(f"Concurrent transaction conflict: {last_tx_exc}") from last_tx_exc
                raise last_tx_exc

        self._undo_log.extend(undo_entries)
        for key, _, _, obj, _, is_new in staged:
            object.__setattr__(obj, "_session", self)
            if is_new:
                self._pending.pop(key, None)
            self._dirty.pop(key, None)
        self._deleted.clear()

    def commit(self) -> None:
        self.flush()
        self._undo_log.clear()

    def begin_nested(self) -> _NestedSavepoint:
        return _NestedSavepoint(self)

    def _rollback_to_savepoint(
        self,
        undo_len: int,
        pending_keys: set[str],
        dirty_snapshots: dict[str, dict[str, Any]],
        deleted_copy: set[str],
    ) -> None:
        to_revert = self._undo_log[undo_len:]
        del self._undo_log[undo_len:]
        if to_revert:
            batch = self.client.batch()
            for col, doc_id, prev_data in reversed(to_revert):
                doc_ref = self.client.collection(col).document(doc_id)
                if prev_data is None:
                    batch.delete(doc_ref)
                else:
                    batch.set(doc_ref, prev_data)
            batch.commit()
        for key in list(self._pending.keys()):
            if key not in pending_keys:
                self._pending.pop(key, None)
        for key, obj in list(self._dirty.items()):
            if key in dirty_snapshots:
                for k, v in dirty_snapshots[key].items():
                    object.__setattr__(obj, k, v)
            else:
                self._dirty.pop(key, None)
        self._deleted = set(deleted_copy)

    def rollback(self) -> None:
        if self._undo_log:
            batch = self.client.batch()
            for col, doc_id, prev_data in reversed(self._undo_log):
                doc_ref = self.client.collection(col).document(doc_id)
                if prev_data is None:
                    batch.delete(doc_ref)
                else:
                    batch.set(doc_ref, prev_data)
            batch.commit()
            self._undo_log.clear()
        self._pending.clear()
        self._dirty.clear()
        self._deleted.clear()

    def refresh(self, obj: FirestoreModel) -> None:
        loaded = self.get(type(obj), obj.id)
        if loaded:
            for key, value in vars(loaded).items():
                object.__setattr__(obj, key, value)
            object.__setattr__(obj, "_session", self)

    def delete(self, obj: FirestoreModel) -> None:
        key = self._key(obj)
        self._deleted.add(key)
        self._pending.pop(key, None)
        self._dirty.pop(key, None)

    def get(self, model: type[FirestoreModel], document_id: int | str) -> FirestoreModel | None:
        if document_id is None:
            return None
        collection = getattr(model, "__collection_name__")
        key = f"{collection}/{document_id}"
        if key in self._deleted:
            return None
        if key in self._dirty:
            return self._dirty[key]
        if key in self._pending:
            return self._pending[key]
        snapshot = self.client.collection(collection).document(str(document_id)).get()
        if not snapshot.exists:
            return None
        data = snapshot.to_dict() or {}
        data.setdefault("id", snapshot.id)
        record = model(**data)
        object.__setattr__(record, "_session", self)
        return record

    def query(self, model: Any) -> FirestoreQuery:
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

    def expire_all(self) -> None:
        return None

    def _query_records(
        self,
        model: type[FirestoreModel],
        conditions: list[Any],
    ) -> list[FirestoreModel]:
        collection = getattr(model, "__collection_name__")
        has_dirty_for_col = any(k.startswith(f"{collection}/") for k in self._dirty)
        query_ref: Any = self.client.collection(collection)
        if not has_dirty_for_col:
            # Push safe scalar equality filters to Firestore so collection reads stay indexed and fast
            pushed = 0
            for cond in conditions:
                if (
                    isinstance(cond, FirestoreCondition)
                    and cond.operator == "=="
                    and getattr(cond, "transform", None) is None
                    and isinstance(cond.value, (str, int, float, bool))
                    and cond.field != "id"
                ):
                    query_ref = query_ref.where(filter=FieldFilter(cond.field, "==", cond.value))
                    pushed += 1
                    if pushed >= 3:
                        break
        try:
            snapshots = query_ref.stream()
        except Exception:
            snapshots = self.client.collection(collection).stream()
        by_key: dict[str, FirestoreModel] = {}
        for snapshot in snapshots:
            key = f"{collection}/{snapshot.id}"
            if key in self._deleted:
                continue
            data = snapshot.to_dict() or {}
            data.setdefault("id", snapshot.id)
            try:
                record = model(**data)
                object.__setattr__(record, "_session", self)
                by_key[key] = record
            except Exception:
                continue

        for key, obj in self._dirty.items():
            if key.startswith(f"{collection}/") and key not in self._deleted:
                by_key[key] = obj
        for key, obj in self._pending.items():
            if key.startswith(f"{collection}/") and key not in self._deleted:
                by_key[key] = obj

        records: list[FirestoreModel] = []
        for record in by_key.values():
            if all(self._eval_condition(record, condition) for condition in conditions):
                records.append(record)
        return records

    @classmethod
    def _eval_condition(cls, record: FirestoreModel, condition: Any) -> bool:
        if isinstance(condition, FirestoreConditionGroup):
            if condition.operator == "not":
                return not all(cls._eval_condition(record, c) for c in condition.conditions)
            if not condition.conditions:
                return True
            if condition.operator == "and":
                return all(cls._eval_condition(record, c) for c in condition.conditions)
            return any(cls._eval_condition(record, c) for c in condition.conditions)
        return cls._condition_matches(record, condition)

    @staticmethod
    def _condition_matches(record: FirestoreModel, condition: FirestoreCondition) -> bool:
        actual = getattr(record, condition.field, None)
        if getattr(condition, "transform", None) == "lower" and isinstance(actual, str):
            actual = actual.lower()
        target = condition.value
        if getattr(condition, "transform", None) == "lower" and isinstance(target, str):
            target = target.lower()

        if isinstance(actual, (dict, list)):
            if condition.operator == "==":
                return actual == target
            if condition.operator == "!=":
                return actual != target
            return False
        if condition.operator == "==":
            return _values_equal(actual, target)
        if condition.operator == "!=":
            return not _values_equal(actual, target)
        if condition.operator == "in":
            return any(_values_equal(actual, v) for v in target)
        if condition.operator == "not-in":
            return not any(_values_equal(actual, v) for v in target)
        if condition.operator == "ilike":
            if not isinstance(actual, str) or not isinstance(target, str):
                return False
            return bool(_like_to_regex(target, case_insensitive=True).match(actual))
        if condition.operator == "like":
            if not isinstance(actual, str) or not isinstance(target, str):
                return False
            return bool(_like_to_regex(target, case_insensitive=False).match(actual))
        if condition.operator == "contains":
            if not isinstance(actual, str) or not isinstance(target, str):
                return False
            return target in actual
        if actual is None or target is None:
            return False
        norm_actual = _normalize_dt(actual)
        norm_target = _normalize_dt(target)
        try:
            if condition.operator == ">":
                return norm_actual > norm_target
            if condition.operator == ">=":
                return norm_actual >= norm_target
            if condition.operator == "<":
                return norm_actual < norm_target
            if condition.operator == "<=":
                return norm_actual <= norm_target
        except TypeError:
            return False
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
