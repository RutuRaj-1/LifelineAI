from datetime import datetime, timezone
from pathlib import Path
from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile, status
from fastapi.responses import FileResponse
from ..sqlalchemy_compat import or_
from ..db import FirestoreSession as Session

from ..db import get_db
from ..models import (
    Doctor,
    DoctorAssignment,
    DoctorCredential,
    EmergencyCase,
    EmergencyCaseAccessGrant,
    Hospital,
    PatientEncounter,
    SpecialistConsultationRequest,
    User,
)
from ..schemas import AssignIn, DoctorCredentialSubmitIn
from ..security import current_user, doctor_of, require_hospital_permission, require_roles
from ..services import access_service, emergency_service, hospital_staff_service, institution_access_service, storage
from ..services.serialize import case_dict, doctor_credential_dict, doctor_dict

router = APIRouter(tags=["Doctor"])


@router.get("/doctors")
def list_doctors(
    hospital_id: int | None = None,
    specialty: str | None = None,
    only_verified: bool = Query(True, description="When true, return only doctors with VERIFIED credentials and ACTIVE staff membership"),
    user: User = Depends(require_roles("hospital", "doctor")),
    db: Session = Depends(get_db),
):
    _, hosp = institution_access_service.require_hospital_permission(
        db,
        user,
        "DOCTOR_ASSIGNMENT_COORDINATE" if user.role == "hospital" else "CLINICAL_CASE_READ",
    )
    target_hosp_id = hospital_id or hosp.id
    if target_hosp_id != hosp.id:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Cannot enumerate doctors outside your affiliated hospital.")

    q = db.query(Doctor).filter(Doctor.hospital_id == target_hosp_id)
    if specialty:
        q = q.filter(Doctor.specialty == specialty)
    if only_verified:
        q = q.filter(Doctor.credential_status == "VERIFIED")

    docs = q.all()
    if only_verified:
        filtered = []
        for d in docs:
            m = institution_access_service.get_active_staff_membership(db, d.user) if d.user else None
            if m and m.hospital_id == target_hosp_id and m.staff_role == "DOCTOR":
                filtered.append(d)
        docs = filtered
    return [doctor_dict(d) for d in docs]


@router.post("/doctor/assign")
def assign_doctor(
    body: AssignIn,
    user: User = Depends(require_hospital_permission("DOCTOR_ASSIGNMENT_COORDINATE")),
    db: Session = Depends(get_db),
):
    case = emergency_service.assign_doctor(db, body.case_id, body.doctor_id, user)
    return case_dict(case, "hospital", detail=True)


@router.get("/doctor/cases")
def my_cases(
    user: User = Depends(require_hospital_permission("CLINICAL_CASE_READ")),
    db: Session = Depends(get_db),
):
    access_service.expire_stale_case_grants(db)
    now = datetime.now(timezone.utc)
    d = doctor_of(db, user)
    granted_case_ids = [
        cid
        for (cid,) in db.query(EmergencyCaseAccessGrant.emergency_case_id)
        .filter(
            EmergencyCaseAccessGrant.doctor_user_id == user.id,
            EmergencyCaseAccessGrant.status == "ACTIVE",
            or_(EmergencyCaseAccessGrant.valid_until.is_(None), EmergencyCaseAccessGrant.valid_until > now),
        )
        .all()
    ]
    conds = []
    if d:
        conds.append(EmergencyCase.doctor_id == d.id)
        assigned_enc_ids = [
            eid
            for (eid,) in db.query(DoctorAssignment.patient_encounter_id)
            .filter(
                DoctorAssignment.doctor_id == d.id,
                DoctorAssignment.assignment_status.in_(["REQUESTED", "ASSIGNED", "ACKNOWLEDGED", "IN_PROGRESS"]),
            )
            .all()
        ]
        assigned_case_ids = (
            [
                cid
                for (cid,) in db.query(PatientEncounter.emergency_case_id)
                .filter(
                    PatientEncounter.id.in_(assigned_enc_ids),
                    PatientEncounter.emergency_case_id.isnot(None),
                )
                .all()
            ]
            if assigned_enc_ids
            else []
        )
        consult_case_ids = [
            cid
            for (cid,) in db.query(SpecialistConsultationRequest.emergency_case_id)
            .filter(
                SpecialistConsultationRequest.assigned_doctor_id == d.id,
                SpecialistConsultationRequest.request_status.in_(
                    ["ASSIGNED", "ACKNOWLEDGED", "CLARIFICATION_REQUIRED", "IN_PROGRESS"]
                ),
                SpecialistConsultationRequest.emergency_case_id.isnot(None),
            )
            .all()
        ]
        all_part_ids = list(set(assigned_case_ids + consult_case_ids))
        if all_part_ids:
            conds.append(EmergencyCase.id.in_(all_part_ids))
    if granted_case_ids:
        conds.append(EmergencyCase.id.in_(granted_case_ids))
    if not conds:
        return []
    cases = db.query(EmergencyCase).filter(or_(*conds)).order_by(EmergencyCase.created_at.desc()).all()
    return [case_dict(c, "doctor", detail=True) for c in cases]


@router.get("/doctor/credentials")
def get_my_doctor_credentials(
    user: User = Depends(require_roles("doctor")),
    db: Session = Depends(get_db),
):
    """Retrieve the authenticated doctor's affiliation and clinical credential submissions."""
    membership = institution_access_service.get_any_staff_membership(db, user)
    d = doctor_of(db, user)
    if not d:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Doctor profile not found.")
    creds = (
        db.query(DoctorCredential)
        .filter(DoctorCredential.doctor_id == d.id)
        .order_by(DoctorCredential.created_at.desc())
        .all()
    )
    hosp = db.get(Hospital, d.hospital_id) if d.hospital_id else None
    return {
        "doctor": doctor_dict(d),
        "membership_status": membership.membership_status if membership else None,
        "hospital_name": hosp.name if hosp else None,
        "credentials": [doctor_credential_dict(c) for c in creds],
    }


@router.post("/doctor/credentials", status_code=status.HTTP_201_CREATED)
async def submit_my_doctor_credentials(
    medical_registration_number: str = Form(...),
    issuing_council_or_authority: str = Form(...),
    specialty: str = Form(...),
    qualification: str = Form(...),
    department_id: int | None = Form(None),
    valid_from: str | None = Form(None),
    valid_until: str | None = Form(None),
    notes: str | None = Form(None),
    file: UploadFile | None = File(None),
    user: User = Depends(require_roles("doctor")),
    db: Session = Depends(get_db),
):
    """Submit medical license/credential details and optional evidence for verification review."""
    payload = DoctorCredentialSubmitIn(
        medical_registration_number=medical_registration_number,
        issuing_council_or_authority=issuing_council_or_authority,
        specialty=specialty,
        qualification=qualification,
        department_id=department_id,
        valid_from=valid_from,
        valid_until=valid_until,
        notes=notes,
    )
    raw = await file.read() if file is not None else None
    cred = hospital_staff_service.submit_doctor_credential(
        db,
        doctor_user=user,
        payload=payload,
        evidence_bytes=raw,
        evidence_filename=file.filename if file is not None else None,
        evidence_mime_type=file.content_type if file is not None else None,
    )
    return doctor_credential_dict(cred)


@router.get("/doctor/credentials/{credential_id}/evidence")
def download_doctor_credential_evidence(
    credential_id: int,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    """Download credential evidence (doctor owner, hospital admin, or platform admin only)."""
    cred = hospital_staff_service.get_doctor_credential_for_actor(db, credential_id=credential_id, user=user)
    if not cred.evidence_reference:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No evidence file attached to this credential record.")
    full_path: Path | None = storage.local_path(cred.evidence_reference)
    if not full_path or not full_path.exists() or not full_path.is_file():
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Credential evidence file missing on disk.")
    return FileResponse(
        path=str(full_path),
        filename=cred.evidence_filename or "evidence.pdf",
        media_type="application/octet-stream",
    )
