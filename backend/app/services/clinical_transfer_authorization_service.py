"""Explicit Authenticated Clinician Transfer Authorization Service (Prompt 07)."""
from datetime import datetime, timedelta, timezone
import logging
from fastapi import HTTPException, status
from ..db import FirestoreSession as Session

from ..models import (
    ClinicalAssessment,
    ClinicalTransferAuthorization,
    Doctor,
    HospitalDepartment,
    HospitalWard,
    PatientEncounter,
    User,
)
from ..schemas import ClinicalTransferAuthCreateIn
from . import access_service, institution_access_service

logger = logging.getLogger("lifeline.clinical_transfer_auth")


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _as_utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)


def _emit_transfer_auth_ws(*, hospital_id: int, encounter_id: int, auth_id: int, case_id: int | None) -> None:
    try:
        from ..events import hub
        from . import runner

        if runner._loop is not None:
            runner.spawn(
                hub.emit(
                    "CLINICAL_TRANSFER_AUTHORIZED",
                    {"hospital_id": hospital_id, "encounter_id": encounter_id, "case_id": case_id, "patient_id": None},
                    authorization_id=auth_id,
                    encounter_id=encounter_id,
                )
            )
    except Exception as exc:  # pragma: no cover
        logger.warning("Failed to emit WS CLINICAL_TRANSFER_AUTHORIZED: %s", exc)


def list_transfer_authorizations(db: Session, *, actor_user: User, encounter_id: int) -> list[ClinicalTransferAuthorization]:
    enc = db.get(PatientEncounter, encounter_id)
    if not enc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Patient encounter not found.")

    _, hosp = institution_access_service.require_hospital_permission(db, actor_user, "ENCOUNTER_READ_OPERATIONAL")
    if enc.hospital_id != hosp.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Encounter not found at your hospital.")
    if actor_user.role == "doctor" and not access_service.can_doctor_access_encounter(db, actor_user, enc):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Active encounter participation required.")

    rows = (
        db.query(ClinicalTransferAuthorization)
        .filter(ClinicalTransferAuthorization.patient_encounter_id == enc.id)
        .order_by(ClinicalTransferAuthorization.authorized_at.desc())
        .all()
    )
    now = utc_now()
    changed = False
    for r in rows:
        exp = _as_utc(r.expires_at)
        if r.authorization_status == "APPROVED" and exp and exp <= now:
            r.authorization_status = "EXPIRED"
            changed = True
    if changed:
        db.commit()
    return rows


def create_transfer_authorization(
    db: Session,
    *,
    encounter_id: int,
    actor_user: User,
    payload: ClinicalTransferAuthCreateIn,
) -> ClinicalTransferAuthorization:
    """Create explicit authenticated clinician authorization for high-acuity internal patient movement."""
    doc = institution_access_service.require_doctor_clinical_authority(db, actor_user)
    enc = db.get(PatientEncounter, encounter_id)
    if not enc or enc.hospital_id != doc.hospital_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Patient encounter not found at your hospital.")
    if not access_service.can_doctor_access_encounter(db, actor_user, enc):
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            "Access denied: Only an actively participating clinician on this encounter may authorize clinical transfers.",
        )

    if payload.target_department_id is not None:
        dept = db.get(HospitalDepartment, payload.target_department_id)
        if not dept or dept.hospital_id != doc.hospital_id:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "Target department does not belong to your hospital.")
    if payload.target_ward_id is not None:
        ward = db.get(HospitalWard, payload.target_ward_id)
        if not ward or ward.hospital_id != doc.hospital_id:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "Target ward does not belong to your hospital.")
    if payload.source_assessment_id is not None:
        ca = db.get(ClinicalAssessment, payload.source_assessment_id)
        if not ca or ca.patient_encounter_id != enc.id:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "Source clinical assessment does not belong to this encounter.")

    now = utc_now()
    exp = (now + timedelta(minutes=payload.expires_in_minutes)) if payload.expires_in_minutes else None
    auth = ClinicalTransferAuthorization(
        hospital_id=enc.hospital_id,
        patient_encounter_id=enc.id,
        authorized_by_doctor_id=doc.id,
        authorized_by_user_id=actor_user.id,
        source_assessment_id=payload.source_assessment_id,
        target_department_id=payload.target_department_id,
        target_ward_id=payload.target_ward_id,
        target_resource_type=payload.target_resource_type,
        clinical_reason=payload.clinical_reason.strip(),
        authorization_status="APPROVED",
        authorized_at=now,
        expires_at=exp,
        created_at=now,
        updated_at=now,
    )
    db.add(auth)
    db.commit()
    db.refresh(auth)
    _emit_transfer_auth_ws(
        hospital_id=auth.hospital_id,
        encounter_id=auth.patient_encounter_id,
        auth_id=auth.id,
        case_id=enc.emergency_case_id,
    )
    return auth


def revoke_transfer_authorization(
    db: Session,
    *,
    authorization_id: int,
    actor_user: User,
    reason: str,
) -> ClinicalTransferAuthorization:
    doc = institution_access_service.require_doctor_clinical_authority(db, actor_user)
    auth = db.get(ClinicalTransferAuthorization, authorization_id)
    if not auth or auth.hospital_id != doc.hospital_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Transfer authorization not found.")
    if auth.authorized_by_doctor_id != doc.id:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Only the authorizing clinician may revoke this transfer authorization.")
    if auth.authorization_status != "APPROVED":
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"Only active APPROVED authorizations can be revoked (current: {auth.authorization_status}).",
        )
    now = utc_now()
    auth.authorization_status = "REVOKED"
    auth.revoked_at = now
    auth.revoked_by_user_id = actor_user.id
    auth.revocation_reason = reason.strip()
    auth.updated_at = now
    db.commit()
    db.refresh(auth)
    return auth
