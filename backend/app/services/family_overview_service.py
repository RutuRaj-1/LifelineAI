"""Permission-Filtered Household & Individual Member Overview Aggregation Service (Prompt 04).

Enforces strict privacy and isolation invariants:
- No health scores, wellness analytics, or AI risk percentages.
- Every count and preview item is strictly filtered by caller's active granted scopes.
- Household membership alone never exposes protected care records for other members.
"""
from datetime import datetime, timezone
from fastapi import HTTPException, status
from ..sqlalchemy_compat import or_
from ..db import FirestoreSession as Session

from ..models import (
    Appointment,
    CareNote,
    CareTask,
    EmergencyCase,
    FollowUpPlan,
    Household,
    HouseholdAccountMembership,
    HouseholdInvitation,
    HouseholdMember,
    MedicalReport,
    MedicationReminderOccurrence,
    MedicationReminderSchedule,
    Patient,
    PatientClinicalFact,
    PrescriptionRecord,
    User,
)
from . import (
    access_service,
    appointment_service,
    care_note_service,
    care_task_service,
    household_service,
    prescription_service,
    reminder_service,
)
from .serialize import patient_dict


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def get_member_overview(db: Session, user: User, patient_id: int) -> dict:
    p = db.get(Patient, patient_id)
    if not p:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Patient profile not found")

    scopes = access_service.get_granted_scopes(db, user.id, patient_id)
    if not scopes:
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            "Access denied: You hold no active permission scopes for this household member.",
        )

    now = utc_now()
    can_profile = "PROFILE_READ" in scopes
    can_reports = "MEDICAL_REPORT_READ" in scopes
    can_facts = "CLINICAL_FACT_READ" in scopes
    can_rx = "PRESCRIPTION_READ" in scopes
    can_rem = "MEDICATION_REMINDER_READ" in scopes
    can_appt = "APPOINTMENT_READ" in scopes
    can_notes = "CARE_NOTE_READ" in scopes
    can_tasks = "CARE_TASK_READ" in scopes
    can_em_status = "EMERGENCY_STATUS_READ" in scopes
    can_continuity = "CARE_CONTINUITY_READ" in scopes

    profile_summary = (
        patient_dict(p)
        if can_profile
        else {"id": p.id, "full_name": p.display_name, "profile_type": p.profile_type}
    )

    upcoming_reminders = []
    if can_rem:
        occs = reminder_service.list_occurrences(db, user, patient_id, limit=10, now=now)
        upcoming_reminders = [
            reminder_service.serialize_occurrence(o)
            for o in occs
            if o.status in ("SCHEDULED", "DUE")
        ][:5]

    upcoming_appointments = []
    if can_appt:
        appts = (
            db.query(Appointment)
            .filter(
                Appointment.patient_id == patient_id,
                Appointment.status.in_(["PLANNED", "SCHEDULED"]),
                Appointment.appointment_at >= now,
            )
            .order_by(Appointment.appointment_at.asc())
            .limit(5)
            .all()
        )
        upcoming_appointments = [appointment_service.serialize_appointment(a) for a in appts]

    open_tasks = []
    if can_tasks:
        tasks = (
            db.query(CareTask)
            .filter(CareTask.patient_id == patient_id, CareTask.status.in_(["PENDING", "IN_PROGRESS"]))
            .order_by(CareTask.due_at.asc().nullslast(), CareTask.created_at.desc())
            .limit(5)
            .all()
        )
        open_tasks = [care_task_service.serialize_care_task(t, now=now) for t in tasks]

    recent_notes = []
    if can_notes:
        notes = (
            db.query(CareNote)
            .filter(
                CareNote.patient_id == patient_id,
                CareNote.status == "ACTIVE",
                or_(CareNote.visibility == "SHARED_CAREGIVERS", CareNote.created_by_user_id == user.id),
            )
            .order_by(CareNote.updated_at.desc())
            .limit(5)
            .all()
        )
        recent_notes = [care_note_service.serialize_care_note(n) for n in notes]

    active_prescriptions = []
    if can_rx:
        rxs = (
            db.query(PrescriptionRecord)
            .filter(PrescriptionRecord.patient_id == patient_id, PrescriptionRecord.status == "ACTIVE")
            .order_by(PrescriptionRecord.created_at.desc())
            .limit(5)
            .all()
        )
        active_prescriptions = [prescription_service.serialize_prescription(r) for r in rxs]

    active_emergency = None
    if can_em_status:
        c = (
            db.query(EmergencyCase)
            .filter(
                EmergencyCase.patient_id == patient_id,
                EmergencyCase.status.notin_(access_service.TERMINAL_CASE_STATUSES),
            )
            .order_by(EmergencyCase.created_at.desc())
            .first()
        )
        if c:
            active_emergency = {
                "case_id": c.id,
                "status": c.status,
                "emergency_type": c.emergency_type,
                "created_at": c.created_at,
                "hospital_name": c.hospital.name if c.hospital else None,
            }

    follow_ups_count = (
        db.query(FollowUpPlan).filter(FollowUpPlan.patient_id == patient_id).count()
        if can_continuity
        else None
    )

    return {
        "patient": profile_summary,
        "granted_scopes": sorted(scopes),
        "can_manage_consent": access_service.can_manage_consent(db, user, patient_id),
        "counts": {
            "reports": db.query(MedicalReport).filter(
                MedicalReport.patient_id == patient_id,
                MedicalReport.processing_status != "SUPERSEDED",
            ).count() if can_reports else None,
            "clinical_facts": db.query(PatientClinicalFact).filter(PatientClinicalFact.patient_id == patient_id).count() if can_facts else None,
            "active_prescriptions": len(active_prescriptions) if can_rx else None,
            "active_reminder_schedules": db.query(MedicationReminderSchedule).filter(
                MedicationReminderSchedule.patient_id == patient_id,
                MedicationReminderSchedule.status == "ACTIVE",
            ).count() if can_rem else None,
            "upcoming_appointments": len(upcoming_appointments) if can_appt else None,
            "open_tasks": db.query(CareTask).filter(
                CareTask.patient_id == patient_id,
                CareTask.status.in_(["PENDING", "IN_PROGRESS"]),
            ).count() if can_tasks else None,
            "active_notes": db.query(CareNote).filter(
                CareNote.patient_id == patient_id,
                CareNote.status == "ACTIVE",
                or_(CareNote.visibility == "SHARED_CAREGIVERS", CareNote.created_by_user_id == user.id),
            ).count() if can_notes else None,
            "follow_ups": follow_ups_count,
        },
        "upcoming_reminders": upcoming_reminders,
        "upcoming_appointments": upcoming_appointments,
        "open_tasks": open_tasks,
        "recent_notes": recent_notes,
        "active_prescriptions": active_prescriptions,
        "active_emergency": active_emergency,
    }


def get_household_overview(db: Session, user: User, household_id: int) -> dict:
    h = db.get(Household, household_id)
    if not h:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Household not found")
    if user.role != "admin":
        mem = household_service._require_active_member(db, household_id, user)
        my_role = mem.household_role
    else:
        my_role = "ADMIN"

    now = utc_now()
    members = (
        db.query(HouseholdMember)
        .filter(HouseholdMember.household_id == household_id, HouseholdMember.membership_status == "ACTIVE")
        .all()
    )
    household_service.expire_stale_invitations(db, household_id)
    pending_invites = (
        db.query(HouseholdInvitation)
        .filter(HouseholdInvitation.household_id == household_id, HouseholdInvitation.status == "PENDING")
        .count()
    )

    accessible_members = []
    upcoming_appointments = []
    upcoming_reminders = []
    outstanding_tasks = []
    active_emergencies = []

    for hm in members:
        p = hm.patient
        if not p:
            continue
        scopes = access_service.get_granted_scopes(db, user.id, p.id)
        accessible_members.append(
            {
                "household_member_id": hm.id,
                "patient_id": p.id,
                "display_name": p.display_name,
                "relationship_label": hm.relationship_label,
                "profile_type": p.profile_type,
                "granted_scopes": sorted(scopes),
                "has_any_access": bool(scopes),
            }
        )
        if not scopes:
            continue

        if "APPOINTMENT_READ" in scopes:
            appts = (
                db.query(Appointment)
                .filter(
                    Appointment.patient_id == p.id,
                    Appointment.status.in_(["PLANNED", "SCHEDULED"]),
                    Appointment.appointment_at >= now,
                )
                .order_by(Appointment.appointment_at.asc())
                .limit(5)
                .all()
            )
            for a in appts:
                item = appointment_service.serialize_appointment(a)
                item["patient_name"] = p.display_name
                upcoming_appointments.append(item)

        if "MEDICATION_REMINDER_READ" in scopes:
            occs = (
                db.query(MedicationReminderOccurrence)
                .filter(
                    MedicationReminderOccurrence.patient_id == p.id,
                    MedicationReminderOccurrence.status.in_(["DUE", "SCHEDULED"]),
                )
                .order_by(MedicationReminderOccurrence.due_at.asc())
                .limit(5)
                .all()
            )
            for o in occs:
                item = reminder_service.serialize_occurrence(o)
                item["patient_name"] = p.display_name
                upcoming_reminders.append(item)

        if "CARE_TASK_READ" in scopes:
            tasks = (
                db.query(CareTask)
                .filter(CareTask.patient_id == p.id, CareTask.status.in_(["PENDING", "IN_PROGRESS"]))
                .order_by(CareTask.due_at.asc().nullslast())
                .limit(5)
                .all()
            )
            for t in tasks:
                item = care_task_service.serialize_care_task(t, now=now)
                item["patient_name"] = p.display_name
                outstanding_tasks.append(item)

        if "EMERGENCY_STATUS_READ" in scopes:
            cases = (
                db.query(EmergencyCase)
                .filter(
                    EmergencyCase.patient_id == p.id,
                    EmergencyCase.status.notin_(access_service.TERMINAL_CASE_STATUSES),
                )
                .all()
            )
            for c in cases:
                active_emergencies.append(
                    {
                        "case_id": c.id,
                        "patient_id": p.id,
                        "patient_name": p.display_name,
                        "status": c.status,
                        "emergency_type": c.emergency_type,
                        "created_at": c.created_at,
                    }
                )

    upcoming_appointments.sort(key=lambda x: x["appointment_at"])
    upcoming_reminders.sort(key=lambda x: x["due_at"])

    member_user_ids = {
        hm.patient.user_id
        for hm in members
        if hm.patient and getattr(hm.patient, "user_id", None) is not None
    }
    account_mems = (
        db.query(HouseholdAccountMembership)
        .filter(
            HouseholdAccountMembership.household_id == household_id,
            HouseholdAccountMembership.status == "ACTIVE",
        )
        .all()
    )
    account_members_out = []
    for am in account_mems:
        u_obj = am.user
        linked_pat = db.query(Patient).filter(Patient.user_id == am.user_id).first()
        account_members_out.append(
            {
                "user_id": am.user_id,
                "full_name": u_obj.full_name if u_obj else f"User #{am.user_id}",
                "household_role": am.household_role,
                "has_health_profile": linked_pat is not None,
                "has_household_profile_card": am.user_id in member_user_ids,
                "patient_id": linked_pat.id if linked_pat else None,
            }
        )

    return {
        "household": {
            "id": h.id,
            "name": h.name,
            "status": h.status,
            "my_membership_role": my_role,
            "pending_invitations_count": pending_invites,
        },
        "members": accessible_members,
        "account_members": account_members_out,
        "upcoming_appointments": upcoming_appointments[:15],
        "upcoming_reminders": upcoming_reminders[:15],
        "outstanding_tasks": outstanding_tasks[:15],
        "active_emergencies": active_emergencies,
    }
