"""Family Dashboard Everyday Healthcare Management Router (Prompt 04).

Exposes strictly authorized endpoints for:
- Permission-filtered household & member overviews
- Prescription records (source-tracked, never AI-prescribed)
- Medication reminder schedules & occurrence acknowledgements
- Caregiver notes (author-attributed, private vs shared)
- Shared care tasks
- Personally planned appointments & FollowUpPlan linkage
"""
from fastapi import APIRouter, Depends, Query
from ..db import FirestoreSession as Session

from ..db import get_db
from ..models import User
from ..schemas import (
    AppointmentCreateIn,
    AppointmentUpdateIn,
    CareNoteCreateIn,
    CareNoteUpdateIn,
    CareTaskCompleteIn,
    CareTaskCreateIn,
    CareTaskUpdateIn,
    PrescriptionCreateIn,
    PrescriptionUpdateIn,
    ReminderAcknowledgeIn,
    ReminderScheduleCreateIn,
    ReminderScheduleUpdateIn,
    ReminderSkipIn,
)
from ..security import require_roles
from ..services import (
    appointment_service,
    care_note_service,
    care_task_service,
    family_overview_service,
    prescription_service,
    reminder_service,
)

router = APIRouter(tags=["Family Care Workspace"])


# ==============================================================================
# 1. Household & Member Care Overviews
# ==============================================================================

@router.get("/households/{household_id}/care-overview")
def get_household_care_overview(
    household_id: int,
    user: User = Depends(require_roles("patient", "family", "admin")),
    db: Session = Depends(get_db),
):
    """Returns permission-filtered upcoming reminders, appointments, tasks, and member statuses."""
    return family_overview_service.get_household_overview(db, user, household_id)


@router.get("/health-profiles/{patient_id}/overview")
def get_member_care_overview(
    patient_id: int,
    user: User = Depends(require_roles("patient", "family")),
    db: Session = Depends(get_db),
):
    """Returns strictly scope-filtered everyday care summary for a single household member."""
    return family_overview_service.get_member_overview(db, user, patient_id)


# ==============================================================================
# 2. Prescription Records
# ==============================================================================

@router.get("/health-profiles/{patient_id}/prescriptions")
def list_prescriptions_endpoint(
    patient_id: int,
    include_archived: bool = Query(False),
    user: User = Depends(require_roles("patient", "family")),
    db: Session = Depends(get_db),
):
    rows = prescription_service.list_prescriptions(db, user, patient_id, include_archived=include_archived)
    return [prescription_service.serialize_prescription(r) for r in rows]


@router.post("/health-profiles/{patient_id}/prescriptions", status_code=201)
def create_prescription_endpoint(
    patient_id: int,
    body: PrescriptionCreateIn,
    user: User = Depends(require_roles("patient", "family")),
    db: Session = Depends(get_db),
):
    rx = prescription_service.create_prescription(
        db,
        user,
        patient_id,
        medication_name=body.medication_name,
        dosage=body.dosage,
        frequency=body.frequency,
        route=body.route,
        instructions=body.instructions,
        prescribing_clinician_name=body.prescribing_clinician_name,
        prescription_date=body.prescription_date,
        source_report_id=body.source_report_id,
        medication_reconciliation_id=body.medication_reconciliation_id,
        medication_clinical_fact_id=body.medication_clinical_fact_id,
        notes=body.notes,
    )
    return prescription_service.serialize_prescription(rx)


@router.patch("/prescriptions/{prescription_id}")
def update_prescription_endpoint(
    prescription_id: int,
    body: PrescriptionUpdateIn,
    user: User = Depends(require_roles("patient", "family")),
    db: Session = Depends(get_db),
):
    rx = prescription_service.update_prescription(
        db,
        user,
        prescription_id,
        status_val=body.status,
        instructions=body.instructions,
        notes=body.notes,
        dosage=body.dosage,
        frequency=body.frequency,
    )
    return prescription_service.serialize_prescription(rx)


# ==============================================================================
# 3. Medication Reminder Schedules & Occurrences
# ==============================================================================

@router.get("/health-profiles/{patient_id}/medication-reminders")
def list_reminder_schedules_endpoint(
    patient_id: int,
    user: User = Depends(require_roles("patient", "family")),
    db: Session = Depends(get_db),
):
    rows = reminder_service.list_schedules(db, user, patient_id)
    return [reminder_service.serialize_schedule(s) for s in rows]


@router.post("/health-profiles/{patient_id}/medication-reminders", status_code=201)
def create_reminder_schedule_endpoint(
    patient_id: int,
    body: ReminderScheduleCreateIn,
    user: User = Depends(require_roles("patient", "family")),
    db: Session = Depends(get_db),
):
    sched = reminder_service.create_schedule(
        db,
        user,
        patient_id,
        medication_name=body.medication_name,
        display_instructions=body.display_instructions,
        scheduled_local_time=body.scheduled_local_time,
        reminder_times=body.reminder_times,
        timezone_name=body.timezone,
        recurrence_type=body.recurrence_type,
        recurrence_days=body.recurrence_days,
        start_date=body.start_date,
        end_date=body.end_date,
        prescription_record_id=body.prescription_record_id,
        medication_clinical_fact_id=body.medication_clinical_fact_id,
    )
    return reminder_service.serialize_schedule(sched)


@router.patch("/medication-reminders/{schedule_id}")
def update_reminder_schedule_endpoint(
    schedule_id: int,
    body: ReminderScheduleUpdateIn,
    user: User = Depends(require_roles("patient", "family")),
    db: Session = Depends(get_db),
):
    sched = reminder_service.update_schedule(
        db,
        user,
        schedule_id,
        display_instructions=body.display_instructions,
        reminder_times=body.reminder_times,
        timezone_name=body.timezone,
        end_date=body.end_date,
        recurrence_days=body.recurrence_days,
    )
    return reminder_service.serialize_schedule(sched)


@router.post("/medication-reminders/{schedule_id}/pause")
def pause_reminder_schedule_endpoint(
    schedule_id: int,
    user: User = Depends(require_roles("patient", "family")),
    db: Session = Depends(get_db),
):
    return reminder_service.serialize_schedule(reminder_service.transition_schedule(db, user, schedule_id, "PAUSED"))


@router.post("/medication-reminders/{schedule_id}/resume")
def resume_reminder_schedule_endpoint(
    schedule_id: int,
    user: User = Depends(require_roles("patient", "family")),
    db: Session = Depends(get_db),
):
    return reminder_service.serialize_schedule(reminder_service.transition_schedule(db, user, schedule_id, "ACTIVE"))


@router.post("/medication-reminders/{schedule_id}/cancel")
def cancel_reminder_schedule_endpoint(
    schedule_id: int,
    user: User = Depends(require_roles("patient", "family")),
    db: Session = Depends(get_db),
):
    return reminder_service.serialize_schedule(reminder_service.transition_schedule(db, user, schedule_id, "CANCELLED"))


@router.get("/health-profiles/{patient_id}/reminder-occurrences")
def list_reminder_occurrences_endpoint(
    patient_id: int,
    status_filter: str | None = Query(None),
    limit: int = Query(50, ge=1, le=200),
    user: User = Depends(require_roles("patient", "family")),
    db: Session = Depends(get_db),
):
    rows = reminder_service.list_occurrences(db, user, patient_id, status_filter=status_filter, limit=limit)
    return [reminder_service.serialize_occurrence(o) for o in rows]


@router.post("/reminder-occurrences/{occurrence_id}/acknowledge")
def acknowledge_reminder_occurrence_endpoint(
    occurrence_id: int,
    body: ReminderAcknowledgeIn | None = None,
    user: User = Depends(require_roles("patient", "family")),
    db: Session = Depends(get_db),
):
    payload = body or ReminderAcknowledgeIn()
    occ = reminder_service.acknowledge_occurrence(
        db,
        user,
        occurrence_id,
        action="ACKNOWLEDGED",
        acknowledgement_type=payload.acknowledgement_type,
        notes=payload.notes,
    )
    return reminder_service.serialize_occurrence(occ)


@router.post("/reminder-occurrences/{occurrence_id}/skip")
def skip_reminder_occurrence_endpoint(
    occurrence_id: int,
    body: ReminderSkipIn | None = None,
    user: User = Depends(require_roles("patient", "family")),
    db: Session = Depends(get_db),
):
    payload = body or ReminderSkipIn()
    occ = reminder_service.acknowledge_occurrence(
        db,
        user,
        occurrence_id,
        action="SKIPPED",
        notes=payload.notes,
    )
    return reminder_service.serialize_occurrence(occ)


# ==============================================================================
# 4. Caregiver Notes
# ==============================================================================

@router.get("/health-profiles/{patient_id}/care-notes")
def list_care_notes_endpoint(
    patient_id: int,
    category: str | None = Query(None),
    search: str | None = Query(None),
    include_archived: bool = Query(False),
    user: User = Depends(require_roles("patient", "family")),
    db: Session = Depends(get_db),
):
    rows = care_note_service.list_notes(
        db, user, patient_id, category=category, search=search, include_archived=include_archived
    )
    return [care_note_service.serialize_care_note(n) for n in rows]


@router.post("/health-profiles/{patient_id}/care-notes", status_code=201)
def create_care_note_endpoint(
    patient_id: int,
    body: CareNoteCreateIn,
    user: User = Depends(require_roles("patient", "family")),
    db: Session = Depends(get_db),
):
    note = care_note_service.create_note(
        db,
        user,
        patient_id,
        title=body.title,
        content=body.content,
        category=body.category,
        visibility=body.visibility,
        household_id=body.household_id,
    )
    return care_note_service.serialize_care_note(note)


@router.patch("/care-notes/{note_id}")
def update_care_note_endpoint(
    note_id: int,
    body: CareNoteUpdateIn,
    user: User = Depends(require_roles("patient", "family")),
    db: Session = Depends(get_db),
):
    note = care_note_service.update_note(
        db,
        user,
        note_id,
        title=body.title,
        content=body.content,
        category=body.category,
        visibility=body.visibility,
    )
    return care_note_service.serialize_care_note(note)


@router.delete("/care-notes/{note_id}")
def archive_care_note_endpoint(
    note_id: int,
    user: User = Depends(require_roles("patient", "family")),
    db: Session = Depends(get_db),
):
    note = care_note_service.archive_note(db, user, note_id)
    return care_note_service.serialize_care_note(note)


# ==============================================================================
# 5. Shared Care Tasks
# ==============================================================================

@router.get("/health-profiles/{patient_id}/care-tasks")
def list_care_tasks_endpoint(
    patient_id: int,
    status_filter: str | None = Query(None),
    assigned_to_me: bool = Query(False),
    user: User = Depends(require_roles("patient", "family")),
    db: Session = Depends(get_db),
):
    rows = care_task_service.list_tasks(db, user, patient_id, status_filter=status_filter, assigned_to_me=assigned_to_me)
    return [care_task_service.serialize_care_task(t) for t in rows]


@router.post("/health-profiles/{patient_id}/care-tasks", status_code=201)
def create_care_task_endpoint(
    patient_id: int,
    body: CareTaskCreateIn,
    user: User = Depends(require_roles("patient", "family")),
    db: Session = Depends(get_db),
):
    task = care_task_service.create_task(
        db,
        user,
        patient_id,
        title=body.title,
        description=body.description,
        category=body.category,
        assigned_to_user_id=body.assigned_to_user_id,
        household_id=body.household_id,
        due_at=body.due_at,
        priority=body.priority,
    )
    return care_task_service.serialize_care_task(task)


@router.patch("/care-tasks/{task_id}")
def update_care_task_endpoint(
    task_id: int,
    body: CareTaskUpdateIn,
    user: User = Depends(require_roles("patient", "family")),
    db: Session = Depends(get_db),
):
    task = care_task_service.update_task(
        db,
        user,
        task_id,
        title=body.title,
        description=body.description,
        category=body.category,
        assigned_to_user_id=body.assigned_to_user_id,
        clear_assignee=body.clear_assignee,
        due_at=body.due_at,
        priority=body.priority,
        status_val=body.status,
    )
    return care_task_service.serialize_care_task(task)


@router.post("/care-tasks/{task_id}/complete")
def complete_care_task_endpoint(
    task_id: int,
    body: CareTaskCompleteIn | None = None,
    user: User = Depends(require_roles("patient", "family")),
    db: Session = Depends(get_db),
):
    payload = body or CareTaskCompleteIn()
    task = care_task_service.complete_task(db, user, task_id, completion_notes=payload.completion_notes)
    return care_task_service.serialize_care_task(task)


# ==============================================================================
# 6. Appointments & Follow-Up Integration
# ==============================================================================

@router.get("/health-profiles/{patient_id}/appointments")
def list_appointments_endpoint(
    patient_id: int,
    scope_filter: str | None = Query(None, description="upcoming or past"),
    user: User = Depends(require_roles("patient", "family")),
    db: Session = Depends(get_db),
):
    rows = appointment_service.list_appointments(db, user, patient_id, scope_filter=scope_filter)
    return [appointment_service.serialize_appointment(a) for a in rows]


@router.post("/health-profiles/{patient_id}/appointments", status_code=201)
def create_appointment_endpoint(
    patient_id: int,
    body: AppointmentCreateIn,
    user: User = Depends(require_roles("patient", "family")),
    db: Session = Depends(get_db),
):
    appt = appointment_service.create_appointment(
        db,
        user,
        patient_id,
        appointment_title=body.appointment_title,
        appointment_at=body.appointment_at,
        timezone_name=body.timezone,
        provider_name=body.provider_name,
        hospital_id=body.hospital_id,
        specialty=body.specialty,
        location=body.location,
        notes=body.notes,
        status_val=body.status,
        source_follow_up_plan_id=body.source_follow_up_plan_id,
        linked_report_id=body.linked_report_id,
        household_id=body.household_id,
        reminder_minutes_before=body.reminder_minutes_before,
    )
    return appointment_service.serialize_appointment(appt)


@router.patch("/appointments/{appointment_id}")
def update_appointment_endpoint(
    appointment_id: int,
    body: AppointmentUpdateIn,
    user: User = Depends(require_roles("patient", "family")),
    db: Session = Depends(get_db),
):
    appt = appointment_service.update_appointment(
        db,
        user,
        appointment_id,
        appointment_title=body.appointment_title,
        appointment_at=body.appointment_at,
        timezone_name=body.timezone,
        provider_name=body.provider_name,
        specialty=body.specialty,
        location=body.location,
        notes=body.notes,
        status_val=body.status,
        reminder_minutes_before=body.reminder_minutes_before,
    )
    return appointment_service.serialize_appointment(appt)
