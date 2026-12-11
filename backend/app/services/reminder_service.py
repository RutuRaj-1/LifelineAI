"""Medication Reminder Scheduling, Occurrence Generation & Delivery Service (Prompt 04).

Architecture Notes:
- Schedules and occurrences are stored persistently in UTC with explicit local IANA timezone metadata.
- Uniqueness constraint `uq_reminder_schedule_due_at(schedule_id, due_at)` prevents duplicate occurrences.
- `dedupe_key` unique index on `notifications` prevents duplicate delivery across restarts or worker ticks.
- Active caregiver access (`MEDICATION_REMINDER_READ`) is re-evaluated before delivering any due notification.
- Reminder acknowledgement strictly distinguishes dismissal vs patient/caregiver reported intake;
  it never implies clinically verified adherence or generates dosage changes.
- In single-process prototype mode, `reminder_worker_loop()` runs in-process; multi-worker deployments
  require an external durable job scheduler/lock.
"""
import asyncio
from datetime import date, datetime, time, timedelta, timezone
import logging
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import HTTPException, status
from ..sqlalchemy_compat import IntegrityError
from ..db import FirestoreSession as Session

from ..db import SessionLocal
from ..events import hub
from ..models import (
    Appointment,
    MedicationReminderOccurrence,
    MedicationReminderSchedule,
    Notification,
    Patient,
    PatientClinicalFact,
    PrescriptionRecord,
    User,
)
from . import access_service, runner

logger = logging.getLogger("lifeline.reminders")


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _as_utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)


def _validate_timezone(tz_name: str) -> ZoneInfo:
    try:
        return ZoneInfo(tz_name)
    except (ZoneInfoNotFoundError, KeyError, ValueError) as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"Invalid IANA timezone: {tz_name}") from exc


def _parse_hhmm(raw: str) -> time:
    parts = raw.strip().split(":")
    if len(parts) != 2:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"Invalid time format '{raw}'; expected HH:MM")
    try:
        hh, mm = int(parts[0]), int(parts[1])
        return time(hour=hh, minute=mm)
    except ValueError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"Invalid HH:MM time '{raw}'") from exc


def _parse_ymd(raw: str) -> date:
    try:
        return date.fromisoformat(raw.strip())
    except ValueError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"Invalid date '{raw}'; expected YYYY-MM-DD") from exc


def _emit_reminder_event(event: str, patient_id: int, schedule_id: int, **extra) -> None:
    try:
        runner.spawn(
            hub.emit(
                event,
                {
                    "patient_id": patient_id,
                    "schedule_id": schedule_id,
                    "required_scope": "MEDICATION_REMINDER_READ",
                },
                **extra,
            )
        )
    except Exception:
        pass


def serialize_schedule(s: MedicationReminderSchedule) -> dict:
    return {
        "id": s.id,
        "patient_id": s.patient_id,
        "prescription_record_id": s.prescription_record_id,
        "medication_clinical_fact_id": s.medication_clinical_fact_id,
        "medication_name": s.medication_name,
        "display_instructions": s.display_instructions,
        "scheduled_local_time": s.scheduled_local_time,
        "reminder_times": s.reminder_times or [s.scheduled_local_time],
        "timezone": s.timezone,
        "recurrence_type": s.recurrence_type,
        "recurrence_days": s.recurrence_days,
        "start_date": s.start_date,
        "end_date": s.end_date,
        "status": s.status,
        "review_flagged": s.review_flagged,
        "review_reason": s.review_reason,
        "effective_date": getattr(s, "effective_date", None),
        "sync_notice": getattr(s, "sync_notice", None),
        "source_reconciliation_id": getattr(s, "source_reconciliation_id", None),
        "created_by_user_id": s.created_by_user_id,
        "created_by_name": s.created_by.full_name if s.created_by else None,
        "created_at": s.created_at,
        "updated_at": s.updated_at,
    }


def serialize_occurrence(o: MedicationReminderOccurrence) -> dict:
    return {
        "id": o.id,
        "schedule_id": o.schedule_id,
        "patient_id": o.patient_id,
        "medication_name": o.schedule.medication_name if o.schedule else None,
        "display_instructions": o.schedule.display_instructions if o.schedule else None,
        "timezone": o.schedule.timezone if o.schedule else "UTC",
        "due_at": o.due_at,
        "local_date": o.local_date,
        "local_time": o.local_time,
        "status": o.status,
        "acknowledgement_type": o.acknowledgement_type,
        "notified_at": o.notified_at,
        "acknowledged_at": o.acknowledged_at,
        "acknowledged_by_user_id": o.acknowledged_by_user_id,
        "acknowledged_by_name": o.acknowledged_by.full_name if o.acknowledged_by else None,
        "notes": o.notes,
        "created_at": o.created_at,
    }


def _generate_occurrences_for_schedule(
    db: Session,
    sched: MedicationReminderSchedule,
    *,
    now: datetime,
    horizon_hours: int = 24,
) -> int:
    """Materializes SCHEDULED occurrences for `sched` from `now - 24h` (within schedule bounds) up to `now + horizon_hours`."""
    if sched.status != "ACTIVE" or sched.review_flagged:
        return 0

    tz = _validate_timezone(sched.timezone or "UTC")
    start_d = _parse_ymd(sched.start_date)
    end_d = _parse_ymd(sched.end_date) if sched.end_date else None
    times_list = sched.reminder_times or [sched.scheduled_local_time]

    local_now = now.astimezone(tz)
    window_start_date = max(start_d, (local_now - timedelta(days=1)).date())
    window_end_date = (local_now + timedelta(hours=horizon_hours)).date()
    if end_d and window_end_date > end_d:
        window_end_date = end_d
    if window_end_date < window_start_date:
        return 0

    created = 0
    cur_date = window_start_date
    while cur_date <= window_end_date:
        if sched.recurrence_type == "ONCE" and cur_date != start_d:
            cur_date += timedelta(days=1)
            continue
        if sched.recurrence_type == "WEEKDAYS":
            allowed_days = set(sched.recurrence_days or [])
            if cur_date.weekday() not in allowed_days:
                cur_date += timedelta(days=1)
                continue

        for t_str in times_list:
            t_parsed = _parse_hhmm(t_str)
            local_dt = datetime.combine(cur_date, t_parsed, tzinfo=tz)
            due_utc = local_dt.astimezone(timezone.utc)
            if due_utc > now + timedelta(hours=horizon_hours):
                continue

            exists = (
                db.query(MedicationReminderOccurrence.id)
                .filter(
                    MedicationReminderOccurrence.schedule_id == sched.id,
                    MedicationReminderOccurrence.due_at == due_utc,
                )
                .first()
            )
            if exists:
                continue

            try:
                with db.begin_nested():
                    occ = MedicationReminderOccurrence(
                        schedule_id=sched.id,
                        patient_id=sched.patient_id,
                        due_at=due_utc,
                        local_date=cur_date.isoformat(),
                        local_time=t_parsed.strftime("%H:%M"),
                        status="DUE" if due_utc <= now else "SCHEDULED",
                        created_at=now,
                    )
                    db.add(occ)
                    db.flush()
                    created += 1
            except IntegrityError:
                pass
        cur_date += timedelta(days=1)
    return created


def list_schedules(db: Session, user: User, patient_id: int) -> list[MedicationReminderSchedule]:
    p = db.get(Patient, patient_id)
    if not p:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Patient profile not found")
    access_service.require_patient_scope(db, user, patient_id, "MEDICATION_REMINDER_READ")
    return (
        db.query(MedicationReminderSchedule)
        .filter(MedicationReminderSchedule.patient_id == patient_id)
        .order_by(MedicationReminderSchedule.created_at.desc())
        .all()
    )


def create_schedule(
    db: Session,
    user: User,
    patient_id: int,
    *,
    medication_name: str,
    display_instructions: str | None = None,
    reminder_times: list[str] | None = None,
    scheduled_local_time: str = "08:00",
    timezone_name: str = "UTC",
    recurrence_type: str = "DAILY",
    recurrence_days: list[int] | None = None,
    start_date: str | None = None,
    end_date: str | None = None,
    prescription_record_id: int | None = None,
    medication_clinical_fact_id: int | None = None,
    now: datetime | None = None,
) -> MedicationReminderSchedule:
    p = db.get(Patient, patient_id)
    if not p:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Patient profile not found")
    access_service.require_patient_scope(db, user, patient_id, "MEDICATION_REMINDER_MANAGE")

    tz = _validate_timezone(timezone_name)
    raw_times = reminder_times if reminder_times else [scheduled_local_time]
    normalized_times = sorted({_parse_hhmm(t).strftime("%H:%M") for t in raw_times})
    if not normalized_times:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "At least one reminder time is required")

    ref_now = _as_utc(now) or utc_now()
    s_date = _parse_ymd(start_date) if start_date else ref_now.astimezone(tz).date()
    e_date = _parse_ymd(end_date) if end_date else None
    if e_date and e_date < s_date:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "end_date cannot precede start_date")

    if recurrence_type == "WEEKDAYS":
        if not recurrence_days or any(d < 0 or d > 6 for d in recurrence_days):
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "WEEKDAYS recurrence requires weekday indices 0..6")

    if prescription_record_id is not None:
        rx = db.get(PrescriptionRecord, prescription_record_id)
        if not rx or rx.patient_id != patient_id:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "Linked prescription must belong to selected patient")
        if rx.status in ("STOPPED", "REPLACED", "ARCHIVED"):
            raise HTTPException(status.HTTP_400_BAD_REQUEST, f"Cannot create reminder for {rx.status} prescription")

    if medication_clinical_fact_id is not None:
        fact = db.get(PatientClinicalFact, medication_clinical_fact_id)
        if not fact or fact.patient_id != patient_id:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "Linked clinical fact must belong to selected patient")

    sched = MedicationReminderSchedule(
        patient_id=patient_id,
        prescription_record_id=prescription_record_id,
        medication_clinical_fact_id=medication_clinical_fact_id,
        medication_name=medication_name.strip(),
        display_instructions=display_instructions.strip() if display_instructions else None,
        scheduled_local_time=normalized_times[0],
        reminder_times=normalized_times,
        timezone=timezone_name,
        recurrence_type=recurrence_type,
        recurrence_days=sorted(set(recurrence_days)) if recurrence_days else None,
        start_date=s_date.isoformat(),
        end_date=e_date.isoformat() if e_date else None,
        status="ACTIVE",
        created_by_user_id=user.id,
        created_at=ref_now,
        updated_at=ref_now,
    )
    db.add(sched)
    db.flush()
    _generate_occurrences_for_schedule(db, sched, now=ref_now)
    db.commit()
    db.refresh(sched)
    _emit_reminder_event("MEDICATION_REMINDER_CREATED", patient_id, sched.id)
    return sched


def update_schedule(
    db: Session,
    user: User,
    schedule_id: int,
    *,
    display_instructions: str | None = None,
    reminder_times: list[str] | None = None,
    timezone_name: str | None = None,
    end_date: str | None = None,
    recurrence_days: list[int] | None = None,
) -> MedicationReminderSchedule:
    sched = db.get(MedicationReminderSchedule, schedule_id)
    if not sched:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Reminder schedule not found")
    access_service.require_patient_scope(db, user, sched.patient_id, "MEDICATION_REMINDER_MANAGE")

    if timezone_name is not None:
        _validate_timezone(timezone_name)
        sched.timezone = timezone_name
    if reminder_times is not None:
        normalized = sorted({_parse_hhmm(t).strftime("%H:%M") for t in reminder_times})
        sched.reminder_times = normalized
        sched.scheduled_local_time = normalized[0]
    if display_instructions is not None:
        sched.display_instructions = display_instructions.strip() or None
    if end_date is not None:
        _parse_ymd(end_date)
        sched.end_date = end_date
    if recurrence_days is not None:
        sched.recurrence_days = sorted(set(recurrence_days))

    now = utc_now()
    sched.updated_at = now
    _generate_occurrences_for_schedule(db, sched, now=now)
    db.commit()
    db.refresh(sched)
    _emit_reminder_event("MEDICATION_REMINDER_UPDATED", sched.patient_id, sched.id)
    return sched


def transition_schedule(
    db: Session,
    user: User,
    schedule_id: int,
    target_status: str,
    *,
    now: datetime | None = None,
) -> MedicationReminderSchedule:
    sched = db.get(MedicationReminderSchedule, schedule_id)
    if not sched:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Reminder schedule not found")
    access_service.require_patient_scope(db, user, sched.patient_id, "MEDICATION_REMINDER_MANAGE")

    ref_now = _as_utc(now) or utc_now()
    if sched.status == "CANCELLED" and target_status != "CANCELLED":
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Cancelled reminder schedules cannot be resumed")
    if target_status == "ACTIVE" and sched.review_flagged:
        sched.review_flagged = False
        sched.review_reason = None

    sched.status = target_status
    sched.updated_at = ref_now
    if target_status == "CANCELLED":
        pending = (
            db.query(MedicationReminderOccurrence)
            .filter(
                MedicationReminderOccurrence.schedule_id == sched.id,
                MedicationReminderOccurrence.status.in_(["SCHEDULED", "DUE"]),
            )
            .all()
        )
        for o in pending:
            o.status = "CANCELLED"
    elif target_status == "ACTIVE":
        _generate_occurrences_for_schedule(db, sched, now=ref_now)

    db.commit()
    db.refresh(sched)
    _emit_reminder_event("MEDICATION_REMINDER_UPDATED", sched.patient_id, sched.id, status=sched.status)
    return sched


def list_occurrences(
    db: Session,
    user: User,
    patient_id: int,
    *,
    status_filter: str | None = None,
    limit: int = 50,
    now: datetime | None = None,
) -> list[MedicationReminderOccurrence]:
    p = db.get(Patient, patient_id)
    if not p:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Patient profile not found")
    access_service.require_patient_scope(db, user, patient_id, "MEDICATION_REMINDER_READ")

    # Materialize/advance due occurrences cleanly on read as well so single-request tests/views see accurate state
    ref_now = _as_utc(now) or utc_now()
    for s in (
        db.query(MedicationReminderSchedule)
        .filter(MedicationReminderSchedule.patient_id == patient_id, MedicationReminderSchedule.status == "ACTIVE")
        .all()
    ):
        _generate_occurrences_for_schedule(db, s, now=ref_now)
    db.commit()

    q = db.query(MedicationReminderOccurrence).filter(MedicationReminderOccurrence.patient_id == patient_id)
    if status_filter:
        q = q.filter(MedicationReminderOccurrence.status == status_filter.upper())
    return q.order_by(MedicationReminderOccurrence.due_at.desc()).limit(limit).all()


def acknowledge_occurrence(
    db: Session,
    user: User,
    occurrence_id: int,
    *,
    action: str = "ACKNOWLEDGED",
    acknowledgement_type: str = "TAKEN_REPORTED",
    notes: str | None = None,
    now: datetime | None = None,
) -> MedicationReminderOccurrence:
    occ = db.get(MedicationReminderOccurrence, occurrence_id)
    if not occ:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Reminder occurrence not found")
    access_service.require_patient_scope(db, user, occ.patient_id, "MEDICATION_REMINDER_ACKNOWLEDGE")

    if occ.status == "CANCELLED":
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Cannot acknowledge a cancelled occurrence")

    ref_now = _as_utc(now) or utc_now()
    occ.status = action
    occ.acknowledgement_type = acknowledgement_type if action == "ACKNOWLEDGED" else None
    occ.acknowledged_at = ref_now
    occ.acknowledged_by_user_id = user.id
    occ.notes = notes.strip()[:255] if notes else None
    db.commit()
    db.refresh(occ)
    _emit_reminder_event("MEDICATION_REMINDER_ACKNOWLEDGED", occ.patient_id, occ.schedule_id, occurrence_id=occ.id)
    return occ


def _deliver_due_notification_safe(
    db: Session,
    *,
    user_id: int,
    patient_id: int,
    entity_type: str,
    entity_id: int,
    dedupe_key: str,
    title: str,
    message: str,
) -> bool:
    existing = db.query(Notification.id).filter(Notification.dedupe_key == dedupe_key).first()
    if existing:
        return False
    try:
        with db.begin_nested():
            db.add(
                Notification(
                    user_id=user_id,
                    patient_id=patient_id,
                    entity_type=entity_type,
                    entity_id=entity_id,
                    dedupe_key=dedupe_key,
                    title=title[:160],
                    message=message,
                    channel="dashboard",
                )
            )
            db.flush()
        return True
    except IntegrityError:
        return False


def process_due_reminders(db: Session, *, now: datetime | None = None) -> dict[str, int]:
    """Idempotent scheduler pass recovering missed restarts, generating occurrences,
    promoting DUE states, and dispatching strictly permission-checked in-app notifications."""
    ref_now = _as_utc(now) or utc_now()
    generated = 0
    transitioned_due = 0
    notifications_sent = 0
    pending_ws: list[tuple[str, int, int]] = []

    # 1. Revalidate active linked prescriptions/facts, complete expired schedules & generate occurrences
    active_schedules = (
        db.query(MedicationReminderSchedule)
        .filter(MedicationReminderSchedule.status == "ACTIVE")
        .all()
    )
    for sched in active_schedules:
        if sched.prescription_record_id:
            rx = db.get(PrescriptionRecord, sched.prescription_record_id)
            if not rx or rx.status != "ACTIVE":
                sched.status = "PAUSED"
                sched.review_flagged = True
                sched.review_reason = f"Linked prescription is '{rx.status if rx else 'MISSING'}' (stopped/replaced)."
                sched.sync_notice = sched.review_reason
                sched.updated_at = ref_now
                for occ in (
                    db.query(MedicationReminderOccurrence)
                    .filter(
                        MedicationReminderOccurrence.schedule_id == sched.id,
                        MedicationReminderOccurrence.status.in_(["SCHEDULED", "DUE"]),
                    )
                    .all()
                ):
                    occ.status = "CANCELLED"
                    occ.updated_at = ref_now
                continue
        if sched.medication_clinical_fact_id:
            fact = db.get(PatientClinicalFact, sched.medication_clinical_fact_id)
            if not fact or fact.clinical_status != "ACTIVE":
                sched.status = "PAUSED"
                sched.review_flagged = True
                sched.review_reason = "Linked clinical medication fact is no longer ACTIVE."
                sched.sync_notice = sched.review_reason
                sched.updated_at = ref_now
                for occ in (
                    db.query(MedicationReminderOccurrence)
                    .filter(
                        MedicationReminderOccurrence.schedule_id == sched.id,
                        MedicationReminderOccurrence.status.in_(["SCHEDULED", "DUE"]),
                    )
                    .all()
                ):
                    occ.status = "CANCELLED"
                    occ.updated_at = ref_now
                continue

        tz = ZoneInfo(sched.timezone or "UTC")
        today_local = ref_now.astimezone(tz).date()
        if getattr(sched, "effective_date", None):
            try:
                eff_d = _parse_ymd(sched.effective_date[:10])
                if today_local < eff_d:
                    continue
            except Exception:
                pass
        if sched.end_date and today_local > _parse_ymd(sched.end_date):
            sched.status = "COMPLETED"
            sched.updated_at = ref_now
            continue
        generated += _generate_occurrences_for_schedule(db, sched, now=ref_now)
    db.flush()

    # 2. Promote SCHEDULED -> DUE
    active_sched_ids = [
        s.id
        for s in db.query(MedicationReminderSchedule)
        .filter(
            MedicationReminderSchedule.status == "ACTIVE",
            MedicationReminderSchedule.review_flagged.is_(False),
        )
        .all()
    ]
    scheduled_due = (
        db.query(MedicationReminderOccurrence)
        .filter(
            MedicationReminderOccurrence.status == "SCHEDULED",
            MedicationReminderOccurrence.due_at <= ref_now,
            MedicationReminderOccurrence.schedule_id.in_(active_sched_ids),
        )
        .all()
        if active_sched_ids
        else []
    )
    for occ in scheduled_due:
        occ.status = "DUE"
        transitioned_due += 1
    db.flush()

    # 3. Dispatch notifications for DUE occurrences with live access & status verification
    due_unnotified = (
        db.query(MedicationReminderOccurrence)
        .filter(
            MedicationReminderOccurrence.status == "DUE",
            MedicationReminderOccurrence.notified_at.is_(None),
            MedicationReminderOccurrence.schedule_id.in_(active_sched_ids),
        )
        .all()
        if active_sched_ids
        else []
    )
    for occ in due_unnotified:
        patient = db.get(Patient, occ.patient_id)
        pname = patient.display_name if patient else f"Member #{occ.patient_id}"
        recipients = access_service.users_with_patient_scope(db, occ.patient_id, "MEDICATION_REMINDER_READ")
        for uid in recipients:
            sent = _deliver_due_notification_safe(
                db,
                user_id=uid,
                patient_id=occ.patient_id,
                entity_type="REMINDER_OCCURRENCE",
                entity_id=occ.id,
                dedupe_key=f"rem_occ:{occ.id}:user:{uid}",
                title="Medication Reminder Due",
                message=f"Scheduled reminder due for {pname} ({occ.local_time}).",
            )
            if sent:
                notifications_sent += 1
        occ.notified_at = ref_now
        pending_ws.append(("MEDICATION_REMINDER_DUE", occ.patient_id, occ.schedule_id))

    # 4. Appointment reminders
    upcoming_appts = (
        db.query(Appointment)
        .filter(
            Appointment.status.in_(["PLANNED", "SCHEDULED"]),
            Appointment.reminder_minutes_before.isnot(None),
            Appointment.reminder_sent_at.is_(None),
        )
        .all()
    )
    for appt in upcoming_appts:
        appt_at = _as_utc(appt.appointment_at)
        if not appt_at:
            continue
        trigger_at = appt_at - timedelta(minutes=appt.reminder_minutes_before or 0)
        if trigger_at <= ref_now <= appt_at + timedelta(hours=1):
            patient = db.get(Patient, appt.patient_id)
            pname = patient.display_name if patient else f"Member #{appt.patient_id}"
            recipients = access_service.users_with_patient_scope(db, appt.patient_id, "APPOINTMENT_READ")
            for uid in recipients:
                sent = _deliver_due_notification_safe(
                    db,
                    user_id=uid,
                    patient_id=appt.patient_id,
                    entity_type="APPOINTMENT",
                    entity_id=appt.id,
                    dedupe_key=f"appt_rem:{appt.id}:user:{uid}",
                    title="Upcoming Appointment Reminder",
                    message=f"Appointment reminder for {pname}: {appt.appointment_title}.",
                )
                if sent:
                    notifications_sent += 1
            appt.reminder_sent_at = ref_now

    db.commit()

    for ev, pid, sid in pending_ws:
        _emit_reminder_event(ev, pid, sid)

    return {
        "generated_occurrences": generated,
        "transitioned_due": transitioned_due,
        "notifications_sent": notifications_sent,
    }


async def reminder_worker_loop(interval_seconds: int = 180) -> None:
    """Single-process background reminder ticker (runs blocking DB I/O off the event loop)."""
    def _tick():
        with SessionLocal() as db:
            process_due_reminders(db)

    await asyncio.sleep(15)
    while True:
        try:
            await asyncio.to_thread(_tick)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # pragma: no cover
            if "Quota" in str(exc) or "ResourceExhausted" in type(exc).__name__:
                logger.warning("Reminder worker backed off due to Firestore quota limit")
                await asyncio.sleep(300)
            else:
                logger.warning("Reminder worker pass failed: %s", exc)
        await asyncio.sleep(interval_seconds)
