"""Hospital & Physician Clinical Coordination Router (Prompt 07):
Doctor Roster & Shifts, Operational Availability & Location, Clinical Assignments,
Clinician-Authored Assessments, Specialist Consultations, Junior-to-Senior Escalation & Transfer Auth.
"""
from fastapi import APIRouter, Depends, HTTPException, Query, status
from ..db import FirestoreSession as Session

from ..db import get_db
from ..models import (
    Doctor,
    DoctorAssignment,
    PatientEncounter,
    SpecialistConsultationRequest,
    User,
)
from ..schemas import (
    ClinicalAssessmentAmendIn,
    ClinicalAssessmentCreateIn,
    ClinicalAssessmentUpdateIn,
    ClinicalTransferAuthCreateIn,
    ClinicalTransferAuthRevokeIn,
    DoctorAssignmentCancelIn,
    DoctorAssignmentCompleteIn,
    DoctorAssignmentCreateIn,
    DoctorAssignmentDeclineIn,
    DoctorAvailabilityUpdateIn,
    DoctorDesignationUpdateIn,
    DoctorShiftCreateIn,
    DoctorShiftUpdateIn,
    SpecialistConsultationAssignIn,
    SpecialistConsultationClarifyIn,
    SpecialistConsultationCompleteIn,
    SpecialistConsultationCreateIn,
    SpecialistConsultationDeclineIn,
)
from ..security import require_clinical_authority, require_hospital_permission
from ..services import (
    access_service,
    clinical_assessment_service,
    clinical_transfer_authorization_service,
    consultation_service,
    doctor_assignment_service,
    doctor_availability_service,
    doctor_roster_service,
    institution_access_service,
)
from ..services.serialize import (
    clinical_assessment_dict,
    clinical_transfer_auth_dict,
    consultation_request_dict,
    doctor_assignment_dict,
    doctor_dict,
    doctor_operational_status_dict,
    shift_dict,
)

router = APIRouter(tags=["Clinical Coordination"])


# ==============================================================================
# 1. Doctor Professional Designation, Roster & Shift Scheduling
# ==============================================================================


@router.patch("/hospital/doctors/{doctor_id}/designation")
def update_doctor_designation(
    doctor_id: int,
    body: DoctorDesignationUpdateIn,
    user: User = Depends(require_hospital_permission("DOCTOR_ROSTER_MANAGE")),
    db: Session = Depends(get_db),
):
    """Assign verified institutional clinical designation and department for a hospital doctor."""
    _, hosp = institution_access_service.require_hospital_permission(db, user, "DOCTOR_ROSTER_MANAGE")
    doc = doctor_roster_service.update_doctor_designation(
        db,
        hospital=hosp,
        doctor_id=doctor_id,
        actor_user=user,
        payload=body,
    )
    return doctor_dict(doc)


@router.get("/hospital/doctor-roster")
def get_hospital_doctor_roster(
    doctor_id: int | None = Query(None),
    department_id: int | None = Query(None),
    specialty: str | None = Query(None),
    include_cancelled: bool = Query(False),
    user: User = Depends(require_hospital_permission("DOCTOR_ROSTER_READ")),
    db: Session = Depends(get_db),
):
    """View scheduled shifts (daily/weekly roster) alongside operational availability for the hospital."""
    _, hosp = institution_access_service.require_hospital_permission(db, user, "DOCTOR_ROSTER_READ")
    shifts = doctor_roster_service.list_hospital_shifts(
        db,
        hospital_id=hosp.id,
        doctor_id=doctor_id,
        department_id=department_id,
        include_cancelled=include_cancelled,
    )
    doctors = doctor_availability_service.list_hospital_doctor_availability(
        db,
        hospital_id=hosp.id,
        department_id=department_id,
        specialty=specialty,
        only_verified=False,
    )
    return {
        "hospital_id": hosp.id,
        "shifts": [shift_dict(s) for s in shifts],
        "doctors": doctors,
    }


@router.post("/hospital/doctors/{doctor_id}/shifts", status_code=status.HTTP_201_CREATED)
def create_doctor_shift(
    doctor_id: int,
    body: DoctorShiftCreateIn,
    user: User = Depends(require_hospital_permission("DOCTOR_ROSTER_MANAGE")),
    db: Session = Depends(get_db),
):
    """Schedule a morning/afternoon/night/on-call/custom shift for a verified hospital doctor."""
    _, hosp = institution_access_service.require_hospital_permission(db, user, "DOCTOR_ROSTER_MANAGE")
    shift = doctor_roster_service.create_doctor_shift(
        db,
        hospital=hosp,
        doctor_id=doctor_id,
        actor_user=user,
        payload=body,
    )
    return shift_dict(shift)


@router.patch("/hospital/doctor-shifts/{shift_id}")
def update_doctor_shift(
    shift_id: int,
    body: DoctorShiftUpdateIn,
    user: User = Depends(require_hospital_permission("DOCTOR_ROSTER_MANAGE")),
    db: Session = Depends(get_db),
):
    """Modify or cancel a scheduled/active doctor shift."""
    _, hosp = institution_access_service.require_hospital_permission(db, user, "DOCTOR_ROSTER_MANAGE")
    shift = doctor_roster_service.update_doctor_shift(
        db,
        hospital=hosp,
        shift_id=shift_id,
        actor_user=user,
        payload=body,
    )
    return shift_dict(shift)


@router.get("/doctor/shifts")
def get_my_doctor_shifts(
    include_cancelled: bool = Query(False),
    user: User = Depends(require_hospital_permission("DOCTOR_ROSTER_READ")),
    db: Session = Depends(get_db),
):
    """Authenticated doctor retrieves their own scheduled shifts."""
    _, hosp = institution_access_service.require_hospital_permission(db, user, "DOCTOR_ROSTER_READ")
    doc = db.query(Doctor).filter(Doctor.user_id == user.id, Doctor.hospital_id == hosp.id).first()
    if not doc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Doctor clinical profile not found.")
    shifts = doctor_roster_service.list_hospital_shifts(
        db,
        hospital_id=hosp.id,
        doctor_id=doc.id,
        include_cancelled=include_cancelled,
    )
    return [shift_dict(s) for s in shifts]


# ==============================================================================
# 2. Doctor Operational Availability & Location Board
# ==============================================================================


@router.get("/hospital/doctor-availability")
def get_hospital_doctor_availability(
    department_id: int | None = Query(None),
    specialty: str | None = Query(None),
    designation: str | None = Query(None),
    only_verified: bool = Query(False),
    user: User = Depends(require_hospital_permission("DOCTOR_AVAILABILITY_READ")),
    db: Session = Depends(get_db),
):
    """Authoritative live operational availability & eligibility board for hospital clinicians."""
    _, hosp = institution_access_service.require_hospital_permission(db, user, "DOCTOR_AVAILABILITY_READ")
    return doctor_availability_service.list_hospital_doctor_availability(
        db,
        hospital_id=hosp.id,
        department_id=department_id,
        specialty=specialty,
        designation=designation,
        only_verified=only_verified,
    )


@router.patch("/doctor/availability")
def update_my_doctor_availability(
    body: DoctorAvailabilityUpdateIn,
    user: User = Depends(require_hospital_permission("DOCTOR_AVAILABILITY_MANAGE")),
    db: Session = Depends(get_db),
):
    """Clinician updates their own operational availability & reported internal hospital location."""
    doc = institution_access_service.require_doctor_clinical_authority(db, user)
    _, hosp = institution_access_service.require_hospital_permission(db, user, "DOCTOR_AVAILABILITY_MANAGE")
    st = doctor_availability_service.update_operational_status(
        db,
        hospital=hosp,
        doctor=doc,
        actor_user=user,
        payload=body,
    )
    return doctor_operational_status_dict(st)


@router.patch("/hospital/doctors/{doctor_id}/availability")
def update_hospital_doctor_availability(
    doctor_id: int,
    body: DoctorAvailabilityUpdateIn,
    user: User = Depends(require_hospital_permission("DOCTOR_AVAILABILITY_MANAGE")),
    db: Session = Depends(get_db),
):
    """Coordinator/Hospital Admin updates a clinician's operational status & assigned location."""
    _, hosp = institution_access_service.require_hospital_permission(db, user, "DOCTOR_AVAILABILITY_MANAGE")
    doc = db.get(Doctor, doctor_id)
    if not doc or doc.hospital_id != hosp.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Doctor not found at your hospital.")
    st = doctor_availability_service.update_operational_status(
        db,
        hospital=hosp,
        doctor=doc,
        actor_user=user,
        payload=body,
    )
    return doctor_operational_status_dict(st)


# ==============================================================================
# 3. Clinical Assignments (Hospital Coordination & Doctor Queue)
# ==============================================================================


@router.get("/hospital/doctor-assignments")
def list_hospital_doctor_assignments(
    encounter_id: int | None = Query(None),
    doctor_id: int | None = Query(None),
    status_filter: str | None = Query(None),
    user: User = Depends(require_hospital_permission("DOCTOR_ASSIGNMENT_READ")),
    db: Session = Depends(get_db),
):
    """Operational assignment board & assignment history for the hospital."""
    _, hosp = institution_access_service.require_hospital_permission(db, user, "DOCTOR_ASSIGNMENT_READ")
    q = db.query(DoctorAssignment).filter(DoctorAssignment.hospital_id == hosp.id)
    if encounter_id is not None:
        q = q.filter(DoctorAssignment.patient_encounter_id == encounter_id)
    if doctor_id is not None:
        q = q.filter(DoctorAssignment.doctor_id == doctor_id)
    if status_filter:
        q = q.filter(DoctorAssignment.assignment_status == status_filter.strip().upper())
    rows = q.order_by(DoctorAssignment.assigned_at.desc()).limit(150).all()
    return [doctor_assignment_dict(a, detail=True) for a in rows]


@router.post("/hospital/doctor-assignments", status_code=status.HTTP_201_CREATED)
def create_hospital_doctor_assignment(
    body: DoctorAssignmentCreateIn,
    user: User = Depends(require_hospital_permission("DOCTOR_ASSIGNMENT_COORDINATE")),
    db: Session = Depends(get_db),
):
    """Explicitly assign an eligible verified doctor to an arrived/registered patient encounter."""
    _, hosp = institution_access_service.require_hospital_permission(db, user, "DOCTOR_ASSIGNMENT_COORDINATE")
    assign = doctor_assignment_service.create_assignment(
        db,
        hospital=hosp,
        actor_user=user,
        payload=body,
    )
    return doctor_assignment_dict(assign, detail=True)


@router.post("/hospital/doctor-assignments/{assignment_id}/cancel")
def cancel_hospital_doctor_assignment(
    assignment_id: int,
    body: DoctorAssignmentCancelIn,
    user: User = Depends(require_hospital_permission("DOCTOR_ASSIGNMENT_COORDINATE")),
    db: Session = Depends(get_db),
):
    """Cancel an uncompleted assignment with reason."""
    _, hosp = institution_access_service.require_hospital_permission(db, user, "DOCTOR_ASSIGNMENT_COORDINATE")
    assign = doctor_assignment_service.cancel_assignment(
        db,
        hospital=hosp,
        assignment_id=assignment_id,
        actor_user=user,
        reason=body.reason,
    )
    return doctor_assignment_dict(assign, detail=True)


@router.get("/doctor/assignments")
def list_my_doctor_assignments(
    status_filter: str | None = Query(None),
    user: User = Depends(require_hospital_permission("DOCTOR_ASSIGNMENT_READ")),
    db: Session = Depends(get_db),
):
    """Retrieve clinical assignments owned by the authenticated hospital doctor."""
    _, hosp = institution_access_service.require_hospital_permission(db, user, "DOCTOR_ASSIGNMENT_READ")
    doc = db.query(Doctor).filter(Doctor.user_id == user.id, Doctor.hospital_id == hosp.id).first()
    if not doc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Doctor clinical profile not found.")
    q = db.query(DoctorAssignment).filter(DoctorAssignment.doctor_id == doc.id, DoctorAssignment.hospital_id == hosp.id)
    if status_filter:
        q = q.filter(DoctorAssignment.assignment_status == status_filter.strip().upper())
    rows = q.order_by(DoctorAssignment.assigned_at.desc()).limit(100).all()
    return [doctor_assignment_dict(a, detail=True) for a in rows]


@router.get("/doctor/assignments/{assignment_id}")
def get_my_doctor_assignment_detail(
    assignment_id: int,
    user: User = Depends(require_hospital_permission("DOCTOR_ASSIGNMENT_READ")),
    db: Session = Depends(get_db),
):
    _, hosp = institution_access_service.require_hospital_permission(db, user, "DOCTOR_ASSIGNMENT_READ")
    doc = db.query(Doctor).filter(Doctor.user_id == user.id, Doctor.hospital_id == hosp.id).first()
    if not doc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Doctor clinical profile not found.")
    assign = db.get(DoctorAssignment, assignment_id)
    if not assign or assign.hospital_id != hosp.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Assignment not found.")
    if assign.doctor_id != doc.id:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Assignment belongs to another clinician.")
    return doctor_assignment_dict(assign, detail=True)


@router.post("/doctor/assignments/{assignment_id}/acknowledge")
def acknowledge_doctor_assignment(
    assignment_id: int,
    user: User = Depends(require_clinical_authority),
    db: Session = Depends(get_db),
):
    institution_access_service.require_hospital_permission(db, user, "DOCTOR_ASSIGNMENT_ACKNOWLEDGE")
    doc = institution_access_service.require_doctor_clinical_authority(db, user)
    assign = doctor_assignment_service.acknowledge_assignment(db, assignment_id=assignment_id, doctor=doc, actor_user=user)
    return doctor_assignment_dict(assign, detail=True)


@router.post("/doctor/assignments/{assignment_id}/decline")
def decline_doctor_assignment(
    assignment_id: int,
    body: DoctorAssignmentDeclineIn,
    user: User = Depends(require_clinical_authority),
    db: Session = Depends(get_db),
):
    institution_access_service.require_hospital_permission(db, user, "DOCTOR_ASSIGNMENT_ACKNOWLEDGE")
    doc = institution_access_service.require_doctor_clinical_authority(db, user)
    assign = doctor_assignment_service.decline_assignment(
        db, assignment_id=assignment_id, doctor=doc, actor_user=user, reason=body.reason
    )
    return doctor_assignment_dict(assign, detail=True)


@router.post("/doctor/assignments/{assignment_id}/start")
def start_doctor_assignment(
    assignment_id: int,
    user: User = Depends(require_clinical_authority),
    db: Session = Depends(get_db),
):
    institution_access_service.require_hospital_permission(db, user, "DOCTOR_ASSIGNMENT_ACKNOWLEDGE")
    doc = institution_access_service.require_doctor_clinical_authority(db, user)
    assign = doctor_assignment_service.start_assignment(db, assignment_id=assignment_id, doctor=doc, actor_user=user)
    return doctor_assignment_dict(assign, detail=True)


@router.post("/doctor/assignments/{assignment_id}/complete")
def complete_doctor_assignment(
    assignment_id: int,
    body: DoctorAssignmentCompleteIn | None = None,
    user: User = Depends(require_clinical_authority),
    db: Session = Depends(get_db),
):
    institution_access_service.require_hospital_permission(db, user, "DOCTOR_ASSIGNMENT_ACKNOWLEDGE")
    doc = institution_access_service.require_doctor_clinical_authority(db, user)
    assign = doctor_assignment_service.complete_assignment(
        db,
        assignment_id=assignment_id,
        doctor=doc,
        actor_user=user,
        notes=body.notes if body else None,
    )
    return doctor_assignment_dict(assign, detail=True)


# ==============================================================================
# 4. Clinician-Authored Structured Assessments
# ==============================================================================


@router.get("/encounters/{encounter_id}/assessments")
def list_encounter_assessments(
    encounter_id: int,
    user: User = Depends(require_hospital_permission("CLINICAL_ASSESSMENT_READ")),
    db: Session = Depends(get_db),
):
    rows = clinical_assessment_service.list_encounter_assessments(db, actor_user=user, encounter_id=encounter_id)
    return [clinical_assessment_dict(ca) for ca in rows]


@router.post("/encounters/{encounter_id}/assessments", status_code=status.HTTP_201_CREATED)
def create_encounter_assessment(
    encounter_id: int,
    body: ClinicalAssessmentCreateIn,
    user: User = Depends(require_clinical_authority),
    db: Session = Depends(get_db),
):
    institution_access_service.require_hospital_permission(db, user, "CLINICAL_ASSESSMENT_WRITE")
    ca = clinical_assessment_service.create_assessment(db, encounter_id=encounter_id, actor_user=user, payload=body)
    return clinical_assessment_dict(ca)


@router.patch("/clinical-assessments/{assessment_id}")
def update_draft_clinical_assessment(
    assessment_id: int,
    body: ClinicalAssessmentUpdateIn,
    user: User = Depends(require_clinical_authority),
    db: Session = Depends(get_db),
):
    institution_access_service.require_hospital_permission(db, user, "CLINICAL_ASSESSMENT_WRITE")
    ca = clinical_assessment_service.update_draft_assessment(db, assessment_id=assessment_id, actor_user=user, payload=body)
    return clinical_assessment_dict(ca)


@router.post("/clinical-assessments/{assessment_id}/sign")
def sign_clinical_assessment(
    assessment_id: int,
    user: User = Depends(require_clinical_authority),
    db: Session = Depends(get_db),
):
    institution_access_service.require_hospital_permission(db, user, "CLINICAL_ASSESSMENT_SIGN")
    ca = clinical_assessment_service.sign_assessment(db, assessment_id=assessment_id, actor_user=user)
    return clinical_assessment_dict(ca)


@router.post("/clinical-assessments/{assessment_id}/amend", status_code=status.HTTP_201_CREATED)
def amend_clinical_assessment(
    assessment_id: int,
    body: ClinicalAssessmentAmendIn,
    user: User = Depends(require_clinical_authority),
    db: Session = Depends(get_db),
):
    institution_access_service.require_hospital_permission(db, user, "CLINICAL_ASSESSMENT_SIGN")
    ca = clinical_assessment_service.amend_assessment(db, assessment_id=assessment_id, actor_user=user, payload=body)
    return clinical_assessment_dict(ca)


# ==============================================================================
# 5. Specialist Consultation & Junior-to-Senior Escalation
# ==============================================================================


@router.post("/encounters/{encounter_id}/consultations", status_code=status.HTTP_201_CREATED)
def create_encounter_consultation(
    encounter_id: int,
    body: SpecialistConsultationCreateIn,
    user: User = Depends(require_clinical_authority),
    db: Session = Depends(get_db),
):
    institution_access_service.require_hospital_permission(db, user, "SPECIALIST_CONSULTATION_REQUEST")
    cr = consultation_service.create_consultation_request(db, encounter_id=encounter_id, actor_user=user, payload=body)
    return consultation_request_dict(cr, include_clinical_detail=True)


@router.get("/encounters/{encounter_id}/consultations")
def list_encounter_consultations(
    encounter_id: int,
    user: User = Depends(require_hospital_permission("ENCOUNTER_READ_OPERATIONAL")),
    db: Session = Depends(get_db),
):
    _, hosp = institution_access_service.require_hospital_permission(db, user, "ENCOUNTER_READ_OPERATIONAL")
    enc = db.get(PatientEncounter, encounter_id)
    if not enc or enc.hospital_id != hosp.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Patient encounter not found at your hospital.")
    include_clinical = user.role == "doctor"
    if user.role == "doctor" and not access_service.can_doctor_access_encounter(db, user, enc):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Active encounter participation required.")
    rows = (
        db.query(SpecialistConsultationRequest)
        .filter(SpecialistConsultationRequest.patient_encounter_id == enc.id)
        .order_by(SpecialistConsultationRequest.requested_at.desc())
        .all()
    )
    return [consultation_request_dict(cr, include_clinical_detail=include_clinical) for cr in rows]


@router.get("/hospital/consultation-requests")
def list_hospital_consultation_requests(
    status_filter: str | None = Query(None),
    user: User = Depends(require_hospital_permission("SPECIALIST_CONSULTATION_COORDINATE")),
    db: Session = Depends(get_db),
):
    """Hospital coordinator queue of clinician-authored specialist consultation requests (operational view)."""
    _, hosp = institution_access_service.require_hospital_permission(db, user, "SPECIALIST_CONSULTATION_COORDINATE")
    q = db.query(SpecialistConsultationRequest).filter(SpecialistConsultationRequest.hospital_id == hosp.id)
    if status_filter:
        q = q.filter(SpecialistConsultationRequest.request_status == status_filter.strip().upper())
    rows = q.order_by(SpecialistConsultationRequest.requested_at.desc()).limit(100).all()
    return [consultation_request_dict(cr, include_clinical_detail=False) for cr in rows]


@router.get("/hospital/consultation-requests/{consultation_id}/eligible-doctors")
def get_consultation_eligible_doctors(
    consultation_id: int,
    user: User = Depends(require_hospital_permission("SPECIALIST_CONSULTATION_COORDINATE")),
    db: Session = Depends(get_db),
):
    _, hosp = institution_access_service.require_hospital_permission(db, user, "SPECIALIST_CONSULTATION_COORDINATE")
    return consultation_service.get_eligible_doctors_for_consultation(db, hospital=hosp, consultation_id=consultation_id)


@router.post("/hospital/consultation-requests/{consultation_id}/assign")
def assign_consultation_specialist(
    consultation_id: int,
    body: SpecialistConsultationAssignIn,
    user: User = Depends(require_hospital_permission("SPECIALIST_CONSULTATION_COORDINATE")),
    db: Session = Depends(get_db),
):
    _, hosp = institution_access_service.require_hospital_permission(db, user, "SPECIALIST_CONSULTATION_COORDINATE")
    cr, assign = consultation_service.assign_consultation_doctor(
        db,
        hospital=hosp,
        consultation_id=consultation_id,
        actor_user=user,
        payload=body,
    )
    return {
        "consultation": consultation_request_dict(cr, include_clinical_detail=False),
        "assignment": doctor_assignment_dict(assign),
    }


@router.get("/doctor/consultations")
def list_my_doctor_consultations(
    status_filter: str | None = Query(None),
    user: User = Depends(require_clinical_authority),
    db: Session = Depends(get_db),
):
    """Incoming specialist consultations and requests authored by the authenticated physician."""
    institution_access_service.require_hospital_permission(db, user, "SPECIALIST_CONSULTATION_RESPOND")
    doc = institution_access_service.require_doctor_clinical_authority(db, user)
    q = db.query(SpecialistConsultationRequest).filter(
        SpecialistConsultationRequest.hospital_id == doc.hospital_id,
        (SpecialistConsultationRequest.assigned_doctor_id == doc.id)
        | (SpecialistConsultationRequest.requesting_doctor_id == doc.id),
    )
    if status_filter:
        q = q.filter(SpecialistConsultationRequest.request_status == status_filter.strip().upper())
    rows = q.order_by(SpecialistConsultationRequest.requested_at.desc()).limit(100).all()
    return [consultation_request_dict(cr, include_clinical_detail=True) for cr in rows]


@router.get("/consultations/{consultation_id}/handover")
def get_consultation_handover(
    consultation_id: int,
    user: User = Depends(require_clinical_authority),
    db: Session = Depends(get_db),
):
    institution_access_service.require_hospital_permission(db, user, "CLINICAL_HANDOVER_INTERNAL")
    return consultation_service.get_consultation_handover_context(db, consultation_id=consultation_id, actor_user=user)


@router.post("/consultations/{consultation_id}/acknowledge")
def acknowledge_consultation(
    consultation_id: int,
    user: User = Depends(require_clinical_authority),
    db: Session = Depends(get_db),
):
    institution_access_service.require_hospital_permission(db, user, "SPECIALIST_CONSULTATION_RESPOND")
    cr = consultation_service.acknowledge_consultation(db, consultation_id=consultation_id, actor_user=user)
    return consultation_request_dict(cr, include_clinical_detail=True)


@router.post("/consultations/{consultation_id}/clarification")
def clarify_consultation(
    consultation_id: int,
    body: SpecialistConsultationClarifyIn,
    user: User = Depends(require_clinical_authority),
    db: Session = Depends(get_db),
):
    institution_access_service.require_hospital_permission(db, user, "SPECIALIST_CONSULTATION_RESPOND")
    cr = consultation_service.request_clarification(
        db, consultation_id=consultation_id, actor_user=user, payload=body
    )
    return consultation_request_dict(cr, include_clinical_detail=True)


@router.post("/consultations/{consultation_id}/decline")
def decline_consultation(
    consultation_id: int,
    body: SpecialistConsultationDeclineIn,
    user: User = Depends(require_clinical_authority),
    db: Session = Depends(get_db),
):
    institution_access_service.require_hospital_permission(db, user, "SPECIALIST_CONSULTATION_RESPOND")
    cr = consultation_service.decline_consultation(db, consultation_id=consultation_id, actor_user=user, payload=body)
    return consultation_request_dict(cr, include_clinical_detail=True)


@router.post("/consultations/{consultation_id}/start")
def start_consultation(
    consultation_id: int,
    user: User = Depends(require_clinical_authority),
    db: Session = Depends(get_db),
):
    institution_access_service.require_hospital_permission(db, user, "SPECIALIST_CONSULTATION_RESPOND")
    cr = consultation_service.start_consultation(db, consultation_id=consultation_id, actor_user=user)
    return consultation_request_dict(cr, include_clinical_detail=True)


@router.post("/consultations/{consultation_id}/complete")
def complete_consultation(
    consultation_id: int,
    body: SpecialistConsultationCompleteIn,
    user: User = Depends(require_clinical_authority),
    db: Session = Depends(get_db),
):
    institution_access_service.require_hospital_permission(db, user, "SPECIALIST_CONSULTATION_RESPOND")
    cr = consultation_service.complete_consultation(
        db, consultation_id=consultation_id, actor_user=user, payload=body
    )
    return consultation_request_dict(cr, include_clinical_detail=True)


# ==============================================================================
# 6. Explicit Authenticated Clinician Transfer Authorizations
# ==============================================================================


@router.get("/encounters/{encounter_id}/transfer-authorizations")
def list_encounter_transfer_authorizations(
    encounter_id: int,
    user: User = Depends(require_hospital_permission("ENCOUNTER_READ_OPERATIONAL")),
    db: Session = Depends(get_db),
):
    rows = clinical_transfer_authorization_service.list_transfer_authorizations(
        db, actor_user=user, encounter_id=encounter_id
    )
    return [clinical_transfer_auth_dict(a) for a in rows]


@router.post("/encounters/{encounter_id}/transfer-authorizations", status_code=status.HTTP_201_CREATED)
def create_encounter_transfer_authorization(
    encounter_id: int,
    body: ClinicalTransferAuthCreateIn,
    user: User = Depends(require_clinical_authority),
    db: Session = Depends(get_db),
):
    institution_access_service.require_hospital_permission(db, user, "CLINICAL_TRANSFER_AUTHORIZE")
    auth = clinical_transfer_authorization_service.create_transfer_authorization(
        db, encounter_id=encounter_id, actor_user=user, payload=body
    )
    return clinical_transfer_auth_dict(auth)


@router.post("/transfer-authorizations/{authorization_id}/revoke")
def revoke_encounter_transfer_authorization(
    authorization_id: int,
    body: ClinicalTransferAuthRevokeIn,
    user: User = Depends(require_clinical_authority),
    db: Session = Depends(get_db),
):
    institution_access_service.require_hospital_permission(db, user, "CLINICAL_TRANSFER_AUTHORIZE")
    auth = clinical_transfer_authorization_service.revoke_transfer_authorization(
        db, authorization_id=authorization_id, actor_user=user, reason=body.reason
    )
    return clinical_transfer_auth_dict(auth)
