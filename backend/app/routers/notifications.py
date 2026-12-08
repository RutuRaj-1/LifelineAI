from fastapi import APIRouter, Depends
from ..db import FirestoreSession as Session

from ..db import get_db
from ..models import Notification, User
from ..security import current_user
from ..services import access_service

router = APIRouter(prefix="/notifications", tags=["Notifications"])

_ENTITY_SCOPE_MAP = {
    "REMINDER_OCCURRENCE": "MEDICATION_REMINDER_READ",
    "APPOINTMENT": "APPOINTMENT_READ",
    "CARE_TASK": "CARE_TASK_READ",
    "CARE_NOTE": "CARE_NOTE_READ",
    "PRESCRIPTION": "PRESCRIPTION_READ",
}


def _notification_permitted(db: Session, user: User, n: Notification) -> bool:
    if n.patient_id is None or user.role not in ("patient", "family"):
        return True
    req_scope = _ENTITY_SCOPE_MAP.get(n.entity_type or "", "EMERGENCY_STATUS_READ")
    return access_service.has_patient_scope(db, user, n.patient_id, req_scope)


@router.get("")
def list_notifications(unread_only: bool = False, user: User = Depends(current_user), db: Session = Depends(get_db)):
    q = db.query(Notification).filter(Notification.user_id == user.id)
    q = q.filter(Notification.is_read.is_(False)) if unread_only else q
    rows = q.order_by(Notification.created_at.desc()).limit(100).all()
    permitted = [n for n in rows if _notification_permitted(db, user, n)]
    return [
        {
            "id": n.id,
            "case_id": n.case_id,
            "patient_id": n.patient_id,
            "entity_type": n.entity_type,
            "entity_id": n.entity_id,
            "title": n.title,
            "message": n.message,
            "channel": n.channel,
            "is_read": n.is_read,
            "created_at": n.created_at.isoformat(),
        }
        for n in permitted
    ]


@router.post("/{notification_id}/read")
def mark_read(notification_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    n = db.get(Notification, notification_id)
    if n and n.user_id == user.id:
        n.is_read = True
        db.commit()
    return {"ok": True}
