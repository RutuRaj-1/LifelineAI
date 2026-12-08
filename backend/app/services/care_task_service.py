"""Shared Care Task Management Service (Prompt 04).

Manages person-scoped caregiving tasks with validated assignees, derived operational overdue state,
actor attribution, and minimal permission-checked task notifications.
"""
from datetime import datetime, timezone
from fastapi import HTTPException, status
from ..db import FirestoreSession as Session

from ..events import hub
from ..models import CareTask, HouseholdAccountMembership, Notification, Patient, User
from . import access_service, runner


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _as_utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)


def _emit_task_event(event: str, task: CareTask) -> None:
    try:
        runner.spawn(
            hub.emit(
                event,
                {
                    "patient_id": task.patient_id,
                    "task_id": task.id,
                    "required_scope": "CARE_TASK_READ",
                },
                status=task.status,
            )
        )
    except Exception:
        pass


def serialize_care_task(t: CareTask, *, now: datetime | None = None) -> dict:
    ref_now = _as_utc(now) or utc_now()
    due_utc = _as_utc(t.due_at)
    is_overdue = bool(t.status in ("PENDING", "IN_PROGRESS") and due_utc and due_utc < ref_now)
    return {
        "id": t.id,
        "patient_id": t.patient_id,
        "household_id": t.household_id,
        "title": t.title,
        "description": t.description,
        "category": t.category,
        "assigned_to_user_id": t.assigned_to_user_id,
        "assigned_to_name": t.assigned_to.full_name if t.assigned_to else None,
        "created_by_user_id": t.created_by_user_id,
        "created_by_name": t.created_by.full_name if t.created_by else None,
        "due_at": t.due_at,
        "priority": t.priority,
        "status": t.status,
        "is_overdue": is_overdue,  # Derived operational due flag; never clinical risk
        "completed_at": t.completed_at,
        "completed_by_user_id": t.completed_by_user_id,
        "completed_by_name": t.completed_by.full_name if t.completed_by else None,
        "completion_notes": t.completion_notes,
        "created_at": t.created_at,
        "updated_at": t.updated_at,
    }


def _validate_assignee(db: Session, patient_id: int, assignee_user_id: int) -> User:
    u = db.get(User, assignee_user_id)
    if not u:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Assignee user not found")
    scopes = access_service.get_granted_scopes(db, u.id, patient_id)
    if not (scopes & {"CARE_TASK_READ", "CARE_TASK_COMPLETE", "CARE_TASK_MANAGE"}):
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            "Assignee must be an authorized caregiver with care task permission for this member",
        )
    return u


def _notify_assignee(db: Session, task: CareTask, *, suffix: str) -> None:
    if not task.assigned_to_user_id:
        return
    p = db.get(Patient, task.patient_id)
    pname = p.display_name if p else f"Member #{task.patient_id}"
    dedupe = f"task:{task.id}:assignee:{task.assigned_to_user_id}:{suffix}"
    if not db.query(Notification.id).filter(Notification.dedupe_key == dedupe).first():
        db.add(
            Notification(
                user_id=task.assigned_to_user_id,
                patient_id=task.patient_id,
                entity_type="CARE_TASK",
                entity_id=task.id,
                dedupe_key=dedupe,
                title="Care Task Assigned",
                message=f"You were assigned task '{task.title}' for {pname}.",
                channel="dashboard",
            )
        )


def list_tasks(
    db: Session,
    user: User,
    patient_id: int,
    *,
    status_filter: str | None = None,
    assigned_to_me: bool = False,
) -> list[CareTask]:
    p = db.get(Patient, patient_id)
    if not p:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Patient profile not found")
    access_service.require_patient_scope(db, user, patient_id, "CARE_TASK_READ")

    q = db.query(CareTask).filter(CareTask.patient_id == patient_id)
    if status_filter:
        q = q.filter(CareTask.status == status_filter.upper())
    if assigned_to_me:
        q = q.filter(CareTask.assigned_to_user_id == user.id)
    return q.order_by(CareTask.due_at.asc().nullslast(), CareTask.created_at.desc()).all()


def create_task(
    db: Session,
    user: User,
    patient_id: int,
    *,
    title: str,
    description: str | None = None,
    category: str = "CAREGIVING_SUPPORT",
    assigned_to_user_id: int | None = None,
    household_id: int | None = None,
    due_at: datetime | None = None,
    priority: str = "NORMAL",
) -> CareTask:
    p = db.get(Patient, patient_id)
    if not p:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Patient profile not found")
    access_service.require_patient_scope(db, user, patient_id, "CARE_TASK_MANAGE")

    if household_id is not None:
        mem = (
            db.query(HouseholdAccountMembership)
            .filter(
                HouseholdAccountMembership.household_id == household_id,
                HouseholdAccountMembership.user_id == user.id,
                HouseholdAccountMembership.status == "ACTIVE",
            )
            .first()
        )
        if not mem:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Not an active member of target household")

    if assigned_to_user_id is not None:
        _validate_assignee(db, patient_id, assigned_to_user_id)

    now = utc_now()
    task = CareTask(
        patient_id=patient_id,
        household_id=household_id,
        title=title.strip(),
        description=description.strip() if description else None,
        category=category,
        assigned_to_user_id=assigned_to_user_id,
        created_by_user_id=user.id,
        due_at=_as_utc(due_at),
        priority=priority,
        status="PENDING",
        created_at=now,
        updated_at=now,
    )
    db.add(task)
    db.flush()
    _notify_assignee(db, task, suffix="create")
    access_service.log_access_audit(
        db,
        user.id,
        "CARE_TASK_CREATED",
        patient_id=patient_id,
        household_id=household_id,
        permission_scope="CARE_TASK_MANAGE",
        outcome="RECORDED",
        entity_type="care_task",
        entity_id=task.id,
        detail=f"Care task created (assignee={assigned_to_user_id})",
    )
    db.commit()
    db.refresh(task)
    _emit_task_event("CARE_TASK_ASSIGNED" if assigned_to_user_id else "CARE_TASK_UPDATED", task)
    return task


def update_task(
    db: Session,
    user: User,
    task_id: int,
    *,
    title: str | None = None,
    description: str | None = None,
    category: str | None = None,
    assigned_to_user_id: int | None = None,
    clear_assignee: bool = False,
    due_at: datetime | None = None,
    priority: str | None = None,
    status_val: str | None = None,
) -> CareTask:
    task = db.get(CareTask, task_id)
    if not task:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Care task not found")
    access_service.require_patient_scope(db, user, task.patient_id, "CARE_TASK_MANAGE")

    reassigned = False
    if clear_assignee:
        task.assigned_to_user_id = None
    elif assigned_to_user_id is not None and assigned_to_user_id != task.assigned_to_user_id:
        _validate_assignee(db, task.patient_id, assigned_to_user_id)
        task.assigned_to_user_id = assigned_to_user_id
        reassigned = True

    if title is not None:
        task.title = title.strip()
    if description is not None:
        task.description = description.strip() or None
    if category is not None:
        task.category = category
    if due_at is not None:
        task.due_at = _as_utc(due_at)
    if priority is not None:
        task.priority = priority
    if status_val is not None:
        if status_val == "COMPLETED":
            task.completed_at = utc_now()
            task.completed_by_user_id = user.id
        task.status = status_val

    task.updated_at = utc_now()
    if reassigned:
        _notify_assignee(db, task, suffix=f"u{int(utc_now().timestamp())}")
    db.commit()
    db.refresh(task)
    _emit_task_event("CARE_TASK_ASSIGNED" if reassigned else "CARE_TASK_UPDATED", task)
    return task


def complete_task(
    db: Session,
    user: User,
    task_id: int,
    *,
    completion_notes: str | None = None,
) -> CareTask:
    task = db.get(CareTask, task_id)
    if not task:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Care task not found")

    # Either CARE_TASK_COMPLETE or CARE_TASK_MANAGE authorizes completion
    scopes = access_service.get_granted_scopes(db, user.id, task.patient_id)
    if user.role not in ("patient", "family") or not (scopes & {"CARE_TASK_COMPLETE", "CARE_TASK_MANAGE"}):
        access_service.log_access_audit(
            db,
            user.id,
            "PATIENT_ACCESS_DENIED",
            patient_id=task.patient_id,
            permission_scope="CARE_TASK_COMPLETE",
            outcome="DENIED",
            entity_type="care_task",
            entity_id=task.id,
            detail="Missing CARE_TASK_COMPLETE or CARE_TASK_MANAGE permission",
        )
        db.commit()
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Missing permission to complete this care task")

    if task.status == "CANCELLED":
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Cannot complete a cancelled care task")

    now = utc_now()
    task.status = "COMPLETED"
    task.completed_at = now
    task.completed_by_user_id = user.id
    if completion_notes is not None:
        task.completion_notes = completion_notes.strip() or None
    task.updated_at = now
    db.commit()
    db.refresh(task)
    _emit_task_event("CARE_TASK_COMPLETED", task)
    return task
