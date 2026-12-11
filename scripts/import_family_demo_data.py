"""Controlled, idempotent Family Dashboard synthetic demonstration data importer.

Safety & Governance Rules:
- Dry-run is ALWAYS the default mode; pass `--apply` to persist writes.
- Validates the structured JSON manifest against existing Pydantic schemas before any DB call.
- Uses existing backend domain services and RBAC/scope checks rather than bypassing business logic.
- Never runs automatically on server startup, login, or build.
- Never deletes existing documents; overlapping consolidated reports are only superseded when
  `--reconcile-consolidated` is explicitly requested with `--apply`.
"""
from __future__ import annotations

import argparse
import asyncio
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sys
from typing import Any
import uuid

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if str(ROOT / "backend") not in sys.path:
    sys.path.insert(0, str(ROOT / "backend"))

from ai.ocr import extract_document  # noqa: E402
from backend.app.db import SessionLocal  # noqa: E402
from backend.app.security import decode_token  # noqa: E402
from backend.app.models import (  # noqa: E402
    Appointment,
    CareNote,
    CareTask,
    ClinicalProvenance,
    Household,
    HouseholdAccountMembership,
    HouseholdMember,
    MedicalDocumentChunk,
    MedicalReport,
    MedicalTimelineEvent,
    MedicationReminderSchedule,
    Patient,
    PatientClinicalFact,
    PrescriptionRecord,
    User,
)
from backend.app.schemas import (  # noqa: E402
    AppointmentCreateIn,
    CareNoteCreateIn,
    CareTaskCreateIn,
    PatientSelfFactCreate,
    PrescriptionCreateIn,
    ReminderScheduleCreateIn,
)
from backend.app.services import (  # noqa: E402
    access_service,
    appointment_service,
    care_note_service,
    care_task_service,
    document_ingestion_service,
    document_intelligence,
    longitudinal_summary,
    prescription_service,
    reminder_service,
    runner,
    storage,
    upload_security,
)

DEFAULT_MANIFEST = ROOT / "demo_dataset" / "family_import_manifest.json"
MAX_REPORT_BYTES = 10 * 1024 * 1024
ALLOWED_EXTENSIONS = {".pdf", ".png", ".jpg", ".jpeg", ".txt"}


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for block in iter(lambda: fh.read(65536), b""):
            h.update(block)
    return h.hexdigest()


def _norm(value: str | None) -> str:
    return " ".join((value or "").casefold().split())


def _parse_iso_dt(raw: str) -> datetime:
    dt = datetime.fromisoformat(raw)
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)


def load_and_validate_manifest(manifest_path: Path) -> dict[str, Any]:
    """Loads the JSON manifest and validates every item against existing backend Pydantic schemas."""
    if not manifest_path.is_file():
        raise FileNotFoundError(f"Manifest not found: {manifest_path}")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))

    for member in manifest.get("members", []):
        for rep in member.get("reports", []):
            fpath = ROOT / rep["file_path"]
            if not fpath.is_file():
                raise FileNotFoundError(f"Source report missing on disk: {fpath}")
            rtype = document_intelligence.canonical_report_type(rep["report_type"])
            if rtype not in document_intelligence.REPORT_TYPES:
                raise ValueError(f"Unsupported report_type {rep['report_type']} in {member['demo_ref']}")

        for fact in member.get("clinical_facts", []):
            PatientSelfFactCreate(
                fact_type=fact["fact_type"],
                fact_value=fact["fact_value"],
                clinical_status=fact["clinical_status"],
                effective_from=fact.get("effective_from"),
                effective_to=fact.get("effective_to"),
                notes=fact.get("notes"),
            )

        for rx in member.get("prescriptions", []):
            PrescriptionCreateIn(
                medication_name=rx["medication_name"],
                dosage=rx.get("dosage"),
                frequency=rx.get("frequency"),
                route=rx.get("route"),
                instructions=rx.get("instructions"),
                prescription_date=rx.get("prescription_date"),
                notes=rx.get("notes"),
            )

        for rem in member.get("reminders", []):
            ReminderScheduleCreateIn(
                medication_name=rem["medication_name"],
                display_instructions=rem.get("display_instructions"),
                scheduled_local_time=rem["scheduled_local_time"],
                reminder_times=rem.get("reminder_times"),
                timezone=rem["timezone"],
                recurrence_type=rem["recurrence_type"],
                start_date=rem.get("start_date"),
            )

        for appt in member.get("appointments", []):
            AppointmentCreateIn(
                appointment_title=appt["appointment_title"],
                appointment_at=_parse_iso_dt(appt["appointment_at"]),
                timezone=appt["timezone"],
                specialty=appt.get("specialty"),
                provider_name=appt.get("provider_name"),
                notes=appt.get("notes"),
                status=appt.get("status", "SCHEDULED"),
            )

        for note in member.get("care_notes", []):
            CareNoteCreateIn(
                title=note["title"],
                content=note["content"],
                category=note["category"],
                visibility=note["visibility"],
                household_id=manifest["household"]["id"],
            )

        for task in member.get("care_tasks", []):
            CareTaskCreateIn(
                title=task["title"],
                description=task.get("description"),
                category=task["category"],
                assigned_to_user_id=task["assigned_to_user_id"],
                household_id=manifest["household"]["id"],
                due_at=_parse_iso_dt(task["due_at"]) if task.get("due_at") else None,
                priority=task.get("priority", "NORMAL"),
            )

    return manifest


def _verify_target_member(db, member: dict[str, Any], household_id: int) -> tuple[Patient, User]:
    pat = db.get(Patient, member["target_patient_id"])
    usr = db.get(User, member["target_user_id"])
    if not pat or not usr:
        raise RuntimeError(
            f"Target identity missing for {member['demo_ref']}: patient_id={member['target_patient_id']} user_id={member['target_user_id']}"
        )
    if _norm(usr.email) != _norm(member["email"]) or pat.user_id != usr.id:
        raise RuntimeError(
            f"Target identity mismatch for {member['demo_ref']}: expected email={member['email']} user_id={member['target_user_id']}, "
            f"got user.email={usr.email} patient.user_id={pat.user_id}"
        )
    if _norm(pat.display_name) != _norm(member["display_name"]):
        raise RuntimeError(
            f"Target patient display name mismatch for {member['demo_ref']}: expected '{member['display_name']}', got '{pat.display_name}'"
        )
    hm = (
        db.query(HouseholdMember)
        .filter(
            HouseholdMember.household_id == household_id,
            HouseholdMember.patient_id == pat.id,
            HouseholdMember.membership_status == "ACTIVE",
        )
        .first()
    )
    if not hm:
        raise RuntimeError(f"Patient #{pat.id} ({member['demo_ref']}) is not an ACTIVE member of household #{household_id}")
    return pat, usr


def plan_or_apply_import(
    db,
    manifest: dict[str, Any],
    *,
    apply: bool = False,
    member_filter: str | None = None,
    reconcile_consolidated: bool = False,
    refresh_summaries: bool = False,
    member_actors: dict[str, User] | None = None,
) -> dict[str, Any]:
    """Executes dry-run inventory + planning or applies validated entries through existing services."""
    hh_cfg = manifest["household"]
    hh = db.get(Household, hh_cfg["id"])
    owner = db.get(User, hh_cfg["owner_user_id"])
    owner_mem = (
        db.query(HouseholdAccountMembership)
        .filter(
            HouseholdAccountMembership.household_id == hh_cfg["id"],
            HouseholdAccountMembership.user_id == hh_cfg["owner_user_id"],
            HouseholdAccountMembership.household_role == "OWNER",
            HouseholdAccountMembership.status == "ACTIVE",
        )
        .first()
        if hh and owner
        else None
    )
    if not hh or not owner or not owner_mem:
        raise RuntimeError(f"Household #{hh_cfg['id']} or OWNER membership #{hh_cfg['owner_user_id']} verification failed.")

    consolidated_hashes: dict[str, str] = {}
    for rel in manifest.get("consolidated_histories", []):
        p = ROOT / rel
        if p.is_file():
            consolidated_hashes[_sha256_file(p)] = p.name

    selected = [
        m for m in manifest["members"]
        if not member_filter or m["demo_ref"].upper() == member_filter.upper()
    ]
    if not selected:
        raise ValueError(f"No manifest members matched filter '{member_filter}'.")

    report_out: dict[str, Any] = {
        "import_run_id": f"import-{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}-{uuid.uuid4().hex[:8]}",
        "mode": "APPLY" if apply else "DRY_RUN",
        "reconcile_consolidated": reconcile_consolidated,
        "household": {"id": hh.id, "name": hh.name, "owner_user_id": owner.id},
        "members": {},
    }

    for member in selected:
        pat, mem_user = _verify_target_member(db, member, hh.id)
        existing_reports = db.query(MedicalReport).filter(MedicalReport.patient_id == pat.id).all()
        existing_facts = db.query(PatientClinicalFact).filter(PatientClinicalFact.patient_id == pat.id).all()
        existing_rx = db.query(PrescriptionRecord).filter(PrescriptionRecord.patient_id == pat.id).all()
        existing_rem = db.query(MedicationReminderSchedule).filter(MedicationReminderSchedule.patient_id == pat.id).all()
        existing_appts = db.query(Appointment).filter(Appointment.patient_id == pat.id).all()
        existing_notes = db.query(CareNote).filter(CareNote.patient_id == pat.id).all()
        existing_tasks = db.query(CareTask).filter(CareTask.patient_id == pat.id).all()

        # Reconcile/inspect pre-existing overlapping consolidated documents
        consolidated_matches = [
            r for r in existing_reports
            if (r.content_hash in consolidated_hashes) or ("synthetic_medical_history" in _norm(r.original_filename))
        ]
        consolidated_plan = []
        for r in consolidated_matches:
            already_superseded = getattr(r, "processing_status", None) == "SUPERSEDED"
            consolidated_plan.append({
                "report_id": r.id,
                "title": r.title,
                "filename": r.original_filename,
                "processing_status": r.processing_status,
                "action": (
                    "ALREADY_SUPERSEDED" if already_superseded
                    else ("RECONCILE_SUPERSEDE" if (apply and reconcile_consolidated) else "FLAG_OVERLAP_CONSOLIDATED")
                ),
            })
            if apply and reconcile_consolidated and not already_superseded:
                r.processing_status = "SUPERSEDED"
                db.query(MedicalDocumentChunk).filter(
                    MedicalDocumentChunk.medical_report_id == r.id,
                    MedicalDocumentChunk.is_active == True,  # noqa: E712
                ).update({"is_active": False}, synchronize_session=False)
                db.query(MedicalTimelineEvent).filter(
                    MedicalTimelineEvent.report_id == r.id,
                    MedicalTimelineEvent.is_current == True,  # noqa: E712
                ).update({"is_current": False}, synchronize_session=False)
                db.commit()

        # Reload after reconciliation if applied
        existing_reports = db.query(MedicalReport).filter(MedicalReport.patient_id == pat.id).all()
        by_hash = {r.content_hash: r for r in existing_reports if r.content_hash and r.processing_status != "SUPERSEDED"}
        by_title = {_norm(r.title): r for r in existing_reports if r.processing_status != "SUPERSEDED"}

        m_summary: dict[str, Any] = {
            "patient_id": pat.id,
            "user_id": mem_user.id,
            "display_name": pat.display_name,
            "existing_inventory": {
                "reports": len(existing_reports),
                "active_processed_reports": sum(1 for r in existing_reports if r.processing_status == "PROCESSED"),
                "clinical_facts": len(existing_facts),
                "prescriptions": len(existing_rx),
                "reminders": len(existing_rem),
                "appointments": len(existing_appts),
                "care_notes": len(existing_notes),
                "care_tasks": len(existing_tasks),
            },
            "consolidated_overlap": consolidated_plan,
            "reports": [],
            "clinical_facts": [],
            "prescriptions": [],
            "reminders": [],
            "appointments": [],
            "care_notes": [],
            "care_tasks": [],
            "expected_timeline_reference_count": len(member.get("expected_timeline_events", [])),
            "timeline_extraction_check": None,
            "longitudinal_summary": None,
        }

        # 1. Medical Reports
        source_report_map: dict[str, MedicalReport] = {}
        for rep in member["reports"]:
            fpath = ROOT / rep["file_path"]
            fhash = _sha256_file(fpath)
            match = by_hash.get(fhash) or by_title.get(_norm(rep["title"]))
            if match:
                source_report_map[rep["source_code"]] = match
                m_summary["reports"].append({"source_code": rep["source_code"], "action": "REUSE", "report_id": match.id, "title": rep["title"]})
                continue
            if not apply:
                preview_ext = extract_document(fpath)
                preview_cands, _ = document_intelligence.extract_candidates(preview_ext["pages"], rep["report_date"])
                m_summary["reports"].append({
                    "source_code": rep["source_code"],
                    "action": "IMPORT",
                    "title": rep["title"],
                    "report_type": rep["report_type"],
                    "report_date": rep["report_date"],
                    "preview_extracted_events": len(preview_cands),
                })
                continue

            access_service.require_patient_scope(db, owner, pat.id, "MEDICAL_REPORT_UPLOAD")
            raw_bytes = fpath.read_bytes()
            upload_security.validate_document_upload(fpath.name, raw_bytes, ALLOWED_EXTENSIONS, max_bytes=MAX_REPORT_BYTES)
            saved_path, ref = storage.save_report_file(pat.id, fpath.name, raw_bytes)
            r_obj = MedicalReport(
                patient_id=pat.id,
                title=rep["title"][:200],
                report_type=document_intelligence.canonical_report_type(rep["report_type"]),
                original_filename=fpath.name,
                storage_url=ref,
                ocr_status="pending",
                processing_status="UPLOADED",
                report_date=rep["report_date"],
                source_version=1,
                uploaded_at=datetime.now(timezone.utc),
            )
            db.add(r_obj)
            db.flush()
            document_ingestion_service.process_report_document(
                db, r_obj, file_path=saved_path, actor_user=owner, require_upload_scope=True,
                requested_report_type=r_obj.report_type,
            )
            source_report_map[rep["source_code"]] = r_obj
            m_summary["reports"].append({
                "source_code": rep["source_code"],
                "action": "IMPORTED",
                "report_id": r_obj.id,
                "processing_status": r_obj.processing_status,
                "medical_event_count": getattr(r_obj, "medical_event_count", 0),
            })

        # 2. Clinical Facts
        fact_vals = {_norm(f.fact_value): f for f in existing_facts}
        for fact in member["clinical_facts"]:
            existing_f = fact_vals.get(_norm(fact["fact_value"]))
            if existing_f:
                m_summary["clinical_facts"].append({"action": "REUSE", "fact_id": existing_f.id, "value": fact["fact_value"][:80]})
                continue
            if not apply:
                m_summary["clinical_facts"].append({
                    "action": "IMPORT",
                    "fact_type": fact["fact_type"],
                    "clinical_status": fact["clinical_status"],
                    "value": fact["fact_value"][:80],
                })
                continue

            access_service.require_patient_scope(db, owner, pat.id, "CLINICAL_FACT_MANAGE")
            primary_src = fact.get("source_code", "").split(",")[0].strip()
            src_rep = source_report_map.get(primary_src)
            is_caregiver = pat.user_id != owner.id
            f_obj = PatientClinicalFact(
                patient_id=pat.id,
                fact_type=fact["fact_type"],
                fact_value=fact["fact_value"].strip(),
                normalized_value=fact["fact_value"].strip(),
                clinical_status=fact["clinical_status"],
                effective_from=fact.get("effective_from"),
                effective_to=fact.get("effective_to"),
            )
            db.add(f_obj)
            db.flush()
            db.add(ClinicalProvenance(
                clinical_fact_id=f_obj.id,
                source_type="FAMILY_REPORTED" if is_caregiver else "PATIENT_ENTERED",
                source_user_id=owner.id,
                source_report_id=src_rep.id if src_rep else None,
                source_reference=f"Source {fact.get('source_code')} (Demo Health Vault)",
                source_excerpt=fact.get("notes") or fact["fact_value"],
                verification_status="UNVERIFIED",
                verification_notes="Synthetic demonstration fact; unverified and requires clinician review.",
            ))
            db.commit()
            db.refresh(f_obj)
            fact_vals[_norm(f_obj.fact_value)] = f_obj
            m_summary["clinical_facts"].append({"action": "IMPORTED", "fact_id": f_obj.id, "value": f_obj.fact_value[:80]})

        # 3. Prescriptions
        rx_by_key = {(_norm(r.medication_name), r.prescription_date or ""): r for r in existing_rx}
        rx_by_name = {_norm(r.medication_name): r for r in existing_rx}
        for rx in member["prescriptions"]:
            key = (_norm(rx["medication_name"]), rx.get("prescription_date") or "")
            existing_r = rx_by_key.get(key) or rx_by_name.get(_norm(rx["medication_name"]))
            if existing_r:
                rx_by_name[_norm(rx["medication_name"])] = existing_r
                m_summary["prescriptions"].append({"action": "REUSE", "rx_id": existing_r.id, "name": rx["medication_name"], "status": existing_r.status})
                continue
            if not apply:
                m_summary["prescriptions"].append({"action": "IMPORT", "name": rx["medication_name"], "target_status": rx.get("target_status", "ACTIVE")})
                continue

            src_rep = source_report_map.get(rx.get("source_code", ""))
            r_created = prescription_service.create_prescription(
                db,
                owner,
                pat.id,
                medication_name=rx["medication_name"],
                dosage=rx.get("dosage"),
                frequency=rx.get("frequency"),
                route=rx.get("route"),
                instructions=rx.get("instructions"),
                prescription_date=rx.get("prescription_date"),
                source_report_id=src_rep.id if src_rep else None,
                notes=rx.get("notes"),
            )
            target_st = rx.get("target_status", "ACTIVE")
            if target_st != "ACTIVE":
                r_created = prescription_service.update_prescription(db, owner, r_created.id, status_val=target_st)
            rx_by_name[_norm(r_created.medication_name)] = r_created
            m_summary["prescriptions"].append({"action": "IMPORTED", "rx_id": r_created.id, "name": r_created.medication_name, "status": r_created.status})

        # 4. Medication Reminders (never PRN!)
        rem_keys = {(_norm(s.medication_name), s.scheduled_local_time): s for s in existing_rem}
        for rem in member["reminders"]:
            key = (_norm(rem["medication_name"]), rem["scheduled_local_time"])
            if key in rem_keys:
                m_summary["reminders"].append({"action": "REUSE", "schedule_id": rem_keys[key].id, "name": rem["medication_name"], "time": rem["scheduled_local_time"]})
                continue
            if not apply:
                m_summary["reminders"].append({"action": "IMPORT", "name": rem["medication_name"], "time": rem["scheduled_local_time"], "timezone": rem["timezone"]})
                continue

            linked_rx = rx_by_name.get(_norm(rem.get("linked_prescription_name") or rem["medication_name"]))
            s_created = reminder_service.create_schedule(
                db,
                owner,
                pat.id,
                medication_name=rem["medication_name"],
                display_instructions=rem.get("display_instructions"),
                scheduled_local_time=rem["scheduled_local_time"],
                reminder_times=rem.get("reminder_times"),
                timezone_name=rem["timezone"],
                recurrence_type=rem["recurrence_type"],
                start_date=rem.get("start_date"),
                prescription_record_id=linked_rx.id if linked_rx else None,
            )
            rem_keys[key] = s_created
            m_summary["reminders"].append({"action": "IMPORTED", "schedule_id": s_created.id, "name": s_created.medication_name, "time": s_created.scheduled_local_time})

        # 5. Appointments
        appt_keys = {(_norm(a.appointment_title), a.appointment_at.astimezone(timezone.utc).isoformat() if a.appointment_at else ""): a for a in existing_appts}
        for appt in member["appointments"]:
            at_dt = _parse_iso_dt(appt["appointment_at"])
            key = (_norm(appt["appointment_title"]), at_dt.astimezone(timezone.utc).isoformat())
            if key in appt_keys:
                m_summary["appointments"].append({"action": "REUSE", "appointment_id": appt_keys[key].id, "title": appt["appointment_title"]})
                continue
            if not apply:
                m_summary["appointments"].append({"action": "IMPORT", "title": appt["appointment_title"], "at": appt["appointment_at"]})
                continue

            a_created = appointment_service.create_appointment(
                db,
                owner,
                pat.id,
                appointment_title=appt["appointment_title"],
                appointment_at=at_dt,
                timezone_name=appt["timezone"],
                provider_name=appt.get("provider_name"),
                specialty=appt.get("specialty"),
                notes=appt.get("notes"),
                status_val=appt.get("status", "SCHEDULED"),
                household_id=hh.id,
            )
            appt_keys[key] = a_created
            m_summary["appointments"].append({"action": "IMPORTED", "appointment_id": a_created.id, "title": a_created.appointment_title})

        # 6. Care Notes (strictly NO user impersonation: use authorized owner for SHARED_CAREGIVERS, require verified self session for another member's PRIVATE_AUTHOR)
        note_keys = {(_norm(n.title), n.visibility): n for n in existing_notes}
        session_actor = (member_actors or {}).get(member["demo_ref"])
        for note in member["care_notes"]:
            key = (_norm(note["title"]), note["visibility"])
            if key in note_keys:
                m_summary["care_notes"].append({"action": "REUSE", "note_id": note_keys[key].id, "title": note["title"], "visibility": note["visibility"]})
                continue
            target_author_id = note.get("actor_user_id", owner.id)
            if note["visibility"] == "PRIVATE_AUTHOR" and target_author_id != owner.id:
                if not session_actor or session_actor.id != target_author_id:
                    m_summary["care_notes"].append({
                        "action": "DEFERRED_REQUIRES_MEMBER_SESSION",
                        "title": note["title"],
                        "visibility": note["visibility"],
                        "required_user_id": target_author_id,
                    })
                    continue
                actor = session_actor
            else:
                actor = session_actor if (session_actor and session_actor.id == target_author_id) else owner
            if not apply:
                m_summary["care_notes"].append({"action": "IMPORT", "title": note["title"], "visibility": note["visibility"], "actor_user_id": actor.id})
                continue

            n_created = care_note_service.create_note(
                db,
                actor,
                pat.id,
                title=note["title"],
                content=note["content"],
                category=note["category"],
                visibility=note["visibility"],
                household_id=hh.id,
            )
            note_keys[key] = n_created
            m_summary["care_notes"].append({"action": "IMPORTED", "note_id": n_created.id, "title": n_created.title, "visibility": n_created.visibility, "actor_user_id": actor.id})

        # 7. Care Tasks (created strictly as authorized household caregiver/owner, assigned cleanly to target assignee)
        task_keys = {(_norm(t.title), t.due_at.astimezone(timezone.utc).isoformat() if t.due_at else ""): t for t in existing_tasks}
        for task in member["care_tasks"]:
            due_dt = _parse_iso_dt(task["due_at"]) if task.get("due_at") else None
            key = (_norm(task["title"]), due_dt.astimezone(timezone.utc).isoformat() if due_dt else "")
            if key in task_keys:
                m_summary["care_tasks"].append({"action": "REUSE", "task_id": task_keys[key].id, "title": task["title"]})
                continue
            target_creator_id = task.get("actor_user_id", owner.id)
            actor = session_actor if (session_actor and session_actor.id == target_creator_id) else owner
            if not apply:
                m_summary["care_tasks"].append({"action": "IMPORT", "title": task["title"], "assigned_to_user_id": task["assigned_to_user_id"], "actor_user_id": actor.id, "due_at": task.get("due_at")})
                continue

            t_created = care_task_service.create_task(
                db,
                actor,
                pat.id,
                title=task["title"],
                description=task.get("description"),
                category=task["category"],
                assigned_to_user_id=task["assigned_to_user_id"],
                household_id=hh.id,
                due_at=due_dt,
                priority=task.get("priority", "NORMAL"),
            )
            task_keys[key] = t_created
            m_summary["care_tasks"].append({"action": "IMPORTED", "task_id": t_created.id, "title": t_created.title, "actor_user_id": actor.id})

        # 8. Post-apply checks: timeline reconstruction count & longitudinal summary refresh
        if apply:
            active_reps = db.query(MedicalReport).filter(MedicalReport.patient_id == pat.id).all()
            current_ev = document_intelligence.current_events(db, pat.id, active_reps)
            reconciled_ev = document_intelligence.reconcile_events(current_ev)
            m_summary["timeline_extraction_check"] = {
                "expected_count": len(member.get("expected_timeline_events", [])),
                "extracted_current_count": len(current_ev),
                "reconciled_count": len(reconciled_ev),
            }
            if refresh_summaries:
                req_user = mem_user if access_service.has_patient_scope(db, mem_user, pat.id, "MEDICAL_REPORT_READ") else owner
                t_obj, created = longitudinal_summary.request(db, pat.id, req_user.id)
                if created:
                    asyncio.run(runner.execute_ai_task(t_obj.id))
                view = longitudinal_summary.view(db, pat.id, req_user.id)
                cur = view.get("current") or {}
                m_summary["longitudinal_summary"] = {
                    "task_id": t_obj.id,
                    "status": view.get("status"),
                    "generation_mode": (cur.get("generation_mode") if cur else None),
                    "model": (cur.get("model") if cur else None),
                    "highlights_count": len(cur.get("highlights") or []),
                    "evidence_count": cur.get("evidence_count"),
                }

        report_out["members"][member["demo_ref"]] = m_summary

    return report_out


def main() -> int:
    parser = argparse.ArgumentParser(description="Controlled Family Dashboard synthetic demo importer (dry-run by default).")
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST, help="Path to structured JSON manifest.")
    parser.add_argument("--member", default=None, help="Optional single demo_ref (e.g. DEMO-LAT).")
    parser.add_argument("--apply", action="store_true", help="Actually write authorized records to Cloud Firestore (default: dry-run).")
    parser.add_argument("--reconcile-consolidated", action="store_true", help="With --apply, mark overlapping consolidated histories SUPERSEDED and deactivate their chunks/events without deleting them.")
    parser.add_argument("--refresh-summaries", action="store_true", help="With --apply, generate/refresh AI Longitudinal Health Summary per member via Ollama.")
    parser.add_argument("--member-token", action="append", default=[], help="Optional authenticated JWT mapping DEMO-REF=JWT for author-private entries (e.g. DEMO-AKA=<jwt>).")
    parser.add_argument("--report-out", type=Path, default=None, help="Optional file path to save the JSON report.")
    args = parser.parse_args()

    manifest = load_and_validate_manifest(args.manifest)
    with SessionLocal() as db:
        member_actors: dict[str, User] = {}
        for item in args.member_token:
            if "=" not in item:
                raise ValueError("--member-token must be in DEMO-REF=JWT format")
            ref_key, jwt_tok = item.split("=", 1)
            uid = decode_token(jwt_tok.strip())
            u_obj = db.get(User, uid)
            if not u_obj:
                raise RuntimeError(f"Authenticated token user #{uid} not found for {ref_key}")
            member_actors[ref_key.strip().upper()] = u_obj

        result = plan_or_apply_import(
            db,
            manifest,
            apply=args.apply,
            member_filter=args.member,
            reconcile_consolidated=args.reconcile_consolidated,
            refresh_summaries=args.refresh_summaries,
            member_actors=member_actors,
        )

    output = json.dumps(result, indent=2, default=str)
    print(output)
    if args.report_out:
        args.report_out.write_text(output, encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
