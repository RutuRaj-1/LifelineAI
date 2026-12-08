"""Caregiver Notes Service (Prompt 04).

Maintains attributed personal observations and appointment preparation notes linked to
an individual Patient profile. Notes NEVER promote automatically to clinician diagnoses
or verified clinical facts.
"""
from datetime import datetime, timezone
from fastapi import HTTPException, status
from ..sqlalchemy_compat import or_
from ..db import FirestoreSession as Session

from ..events import hub
from ..models import CareNote, HouseholdAccountMembership, Patient, User
from . import access_service, runner


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _emit_note_event(event: str, note: CareNote) -> None:
    try:
        info: dict = {
            "patient_id": note.patient_id,
            "note_id": note.id,
            "required_scope": "CARE_NOTE_READ",
        }
        if note.visibility == "PRIVATE_AUTHOR":
            info["allowed_user_ids"] = [note.created_by_user_id]
        runner.spawn(hub.emit(event, info, status=note.status))
    except Exception:
        pass


def serialize_care_note(n: CareNote) -> dict:
    return {
        "id": n.id,
        "patient_id": n.patient_id,
        "household_id": n.household_id,
        "created_by_user_id": n.created_by_user_id,
        "created_by_name": n.created_by.full_name if n.created_by else None,
        "updated_by_user_id": n.updated_by_user_id,
        "updated_by_name": n.updated_by.full_name if n.updated_by else None,
        "title": n.title,
        "content": n.content,
        "category": n.category,
        "visibility": n.visibility,
        "status": n.status,
        "is_clinical_fact": False,
        "provenance_source": "CAREGIVER_REPORTED",
        "created_at": n.created_at,
        "updated_at": n.updated_at,
        "archived_at": n.archived_at,
    }


def list_notes(
    db: Session,
    user: User,
    patient_id: int,
    *,
    category: str | None = None,
    search: str | None = None,
    include_archived: bool = False,
) -> list[CareNote]:
    p = db.get(Patient, patient_id)
    if not p:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Patient profile not found")
    access_service.require_patient_scope(db, user, patient_id, "CARE_NOTE_READ")

    q = db.query(CareNote).filter(
        CareNote.patient_id == patient_id,
        or_(
            CareNote.visibility == "SHARED_CAREGIVERS",
            CareNote.created_by_user_id == user.id,
        ),
    )
    if not include_archived:
        q = q.filter(CareNote.status == "ACTIVE")
    if category:
        q = q.filter(CareNote.category == category.upper())
    if search and search.strip():
        term = f"%{search.strip()}%"
        q = q.filter(or_(CareNote.title.ilike(term), CareNote.content.ilike(term)))
    return q.order_by(CareNote.updated_at.desc(), CareNote.created_at.desc()).all()


def create_note(
    db: Session,
    user: User,
    patient_id: int,
    *,
    title: str,
    content: str,
    category: str = "GENERAL",
    visibility: str = "SHARED_CAREGIVERS",
    household_id: int | None = None,
) -> CareNote:
    p = db.get(Patient, patient_id)
    if not p:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Patient profile not found")
    access_service.require_patient_scope(db, user, patient_id, "CARE_NOTE_MANAGE")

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

    now = utc_now()
    note = CareNote(
        patient_id=patient_id,
        household_id=household_id,
        created_by_user_id=user.id,
        updated_by_user_id=user.id,
        title=title.strip(),
        content=content.strip(),
        category=category,
        visibility=visibility,
        status="ACTIVE",
        created_at=now,
        updated_at=now,
    )
    db.add(note)
    db.flush()
    access_service.log_access_audit(
        db,
        user.id,
        "CARE_NOTE_CREATED",
        patient_id=patient_id,
        household_id=household_id,
        permission_scope="CARE_NOTE_MANAGE",
        outcome="RECORDED",
        entity_type="care_note",
        entity_id=note.id,
        detail=f"Care note recorded ({category}, {visibility})",
    )
    db.commit()
    db.refresh(note)
    _emit_note_event("CARE_NOTE_UPDATED", note)
    return note


def update_note(
    db: Session,
    user: User,
    note_id: int,
    *,
    title: str | None = None,
    content: str | None = None,
    category: str | None = None,
    visibility: str | None = None,
) -> CareNote:
    note = db.get(CareNote, note_id)
    if not note:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Care note not found")
    access_service.require_patient_scope(db, user, note.patient_id, "CARE_NOTE_MANAGE")

    if note.visibility == "PRIVATE_AUTHOR" and note.created_by_user_id != user.id:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Private care note belongs to another author")

    if title is not None:
        note.title = title.strip()
    if content is not None:
        note.content = content.strip()
    if category is not None:
        note.category = category
    if visibility is not None:
        note.visibility = visibility

    note.updated_by_user_id = user.id
    note.updated_at = utc_now()
    db.commit()
    db.refresh(note)
    _emit_note_event("CARE_NOTE_UPDATED", note)
    return note


def archive_note(db: Session, user: User, note_id: int) -> CareNote:
    note = db.get(CareNote, note_id)
    if not note:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Care note not found")
    access_service.require_patient_scope(db, user, note.patient_id, "CARE_NOTE_MANAGE")

    if note.visibility == "PRIVATE_AUTHOR" and note.created_by_user_id != user.id:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Private care note belongs to another author")

    now = utc_now()
    note.status = "ARCHIVED"
    note.archived_at = now
    note.updated_by_user_id = user.id
    note.updated_at = now
    db.commit()
    db.refresh(note)
    _emit_note_event("CARE_NOTE_UPDATED", note)
    return note
