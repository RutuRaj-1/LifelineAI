from datetime import datetime, timezone
from pathlib import Path
from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import FileResponse
from ..db import FirestoreSession as Session

from ..db import get_db
from ..models import (
    DoctorCredential,
    Hospital,
    HospitalCapability,
    HospitalDepartment,
    HospitalOnboardingApplication,
    HospitalVerificationEvent,
    User,
)
from ..schemas import (
    AdminApplicationDecisionIn,
    AdminApplicationReviewIn,
    DoctorCredentialReviewIn,
    HospitalRestoreIn,
    HospitalSuspensionIn,
    VerificationActionIn,
)
from ..security import require_roles
from ..services import hospital_staff_service, institution_onboarding_service, storage
from ..services.serialize import (
    application_dict,
    capability_dict,
    doctor_credential_dict,
    hospital_dict,
    verification_event_dict,
)

router = APIRouter(prefix="/admin", tags=["Administration & Review"])


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


@router.get("/hospital-reviews")
def list_pending_reviews(
    user: User = Depends(require_roles("admin")),
    db: Session = Depends(get_db),
):
    """
    List hospitals and capability submissions currently pending administrative review.
    Protected strictly for admin / reviewer role.
    """
    pending_hospitals = (
        db.query(Hospital)
        .filter(Hospital.status.in_(["SUBMITTED", "UNDER_REVIEW"]))
        .order_by(Hospital.updated_at.desc())
        .all()
    )
    pending_capabilities = (
        db.query(HospitalCapability)
        .filter(HospitalCapability.verification_status.in_(["PENDING_REVIEW", "UNVERIFIED"]))
        .order_by(HospitalCapability.updated_at.desc())
        .all()
    )

    return {
        "pending_hospitals": [hospital_dict(h, detail=True) for h in pending_hospitals],
        "pending_capabilities": [capability_dict(c) for c in pending_capabilities],
        "pending_hospital_count": len(pending_hospitals),
        "pending_capability_count": len(pending_capabilities),
    }


@router.post("/hospital-capabilities/{capability_id}/verify")
def verify_capability(
    capability_id: int,
    body: VerificationActionIn,
    user: User = Depends(require_roles("admin")),
    db: Session = Depends(get_db),
):
    """Approve and formally verify a clinical capability claim."""
    cap = db.get(HospitalCapability, capability_id)
    if not cap:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Capability not found.")

    cap.verification_status = "VERIFIED"
    cap.verified_by_user_id = user.id
    cap.verified_at = utc_now()
    cap.verification_notes = body.notes or "Capability verified by administrative review."
    cap.verification_source = body.verification_source or "ADMINISTRATIVE_AUDIT"
    cap.updated_at = utc_now()

    db.commit()
    db.refresh(cap)
    return capability_dict(cap)


@router.post("/hospital-capabilities/{capability_id}/reject")
def reject_capability(
    capability_id: int,
    body: VerificationActionIn,
    user: User = Depends(require_roles("admin")),
    db: Session = Depends(get_db),
):
    """Reject a capability submission with required audit rationale."""
    cap = db.get(HospitalCapability, capability_id)
    if not cap:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Capability not found.")

    cap.verification_status = "REJECTED"
    cap.verified_by_user_id = user.id
    cap.verified_at = utc_now()
    cap.verification_notes = body.notes or "Capability claim rejected during administrative review."
    cap.updated_at = utc_now()

    db.commit()
    db.refresh(cap)
    return capability_dict(cap)


@router.post("/hospitals/{hospital_id}/verify")
def verify_hospital_profile(
    hospital_id: int,
    body: VerificationActionIn,
    user: User = Depends(require_roles("admin")),
    db: Session = Depends(get_db),
):
    """Verify a hospital registry profile."""
    h = db.get(Hospital, hospital_id)
    if not h:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Hospital not found.")

    h.status = "VERIFIED"
    h.verified_by_user_id = user.id
    h.verified_at = utc_now()
    h.verification_notes = body.notes or "Hospital registry profile verified."
    h.updated_at = utc_now()

    db.commit()
    db.refresh(h)
    return hospital_dict(h, detail=True)


@router.post("/hospitals/{hospital_id}/reject")
def reject_hospital_profile(
    hospital_id: int,
    body: VerificationActionIn,
    user: User = Depends(require_roles("admin")),
    db: Session = Depends(get_db),
):
    """Reject a hospital registry profile submission with rationale."""
    h = db.get(Hospital, hospital_id)
    if not h:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Hospital not found.")

    h.status = "REJECTED"
    h.verified_by_user_id = user.id
    h.verified_at = utc_now()
    h.verification_notes = body.notes or "Hospital profile rejected during administrative review."
    h.updated_at = utc_now()

    db.commit()
    db.refresh(h)
    return hospital_dict(h, detail=True)


# --- Institutional Onboarding & Verification Review (Prompt 05) ---


@router.get("/hospitals")
def list_all_hospitals_admin(
    status_filter: str | None = Query(None),
    operational_status: str | None = Query(None),
    user: User = Depends(require_roles("admin")),
    db: Session = Depends(get_db),
):
    """List all registered hospitals regardless of verification or suspension status (admin only)."""
    q = db.query(Hospital)
    if status_filter:
        q = q.filter(Hospital.status == status_filter.strip().upper())
    if operational_status:
        q = q.filter(Hospital.operational_status == operational_status.strip().upper())
    rows = q.order_by(Hospital.created_at.desc()).all()
    return [hospital_dict(h, detail=True) for h in rows]


@router.get("/onboarding-applications")
def list_onboarding_applications_admin(
    status_filter: str | None = Query(None),
    user: User = Depends(require_roles("admin")),
    db: Session = Depends(get_db),
):
    """List institutional hospital onboarding applications for administrative review."""
    q = db.query(HospitalOnboardingApplication)
    if status_filter:
        q = q.filter(HospitalOnboardingApplication.application_status == status_filter.strip().upper())
    apps = q.order_by(HospitalOnboardingApplication.updated_at.desc()).all()
    return [application_dict(a, detail=True) for a in apps]


@router.get("/onboarding-applications/{application_id}")
def get_onboarding_application_admin(
    application_id: int,
    user: User = Depends(require_roles("admin")),
    db: Session = Depends(get_db),
):
    """Retrieve complete details, evidence documents, and audit log for an onboarding application."""
    app = institution_onboarding_service.get_application_for_actor(db, app_id=application_id, user=user)
    return application_dict(app, detail=True)


@router.post("/onboarding-applications/{application_id}/start-review")
def start_onboarding_review(
    application_id: int,
    body: AdminApplicationReviewIn | None = None,
    user: User = Depends(require_roles("admin")),
    db: Session = Depends(get_db),
):
    """Move a SUBMITTED onboarding application into UNDER_REVIEW."""
    app = institution_onboarding_service.start_review(
        db,
        app_id=application_id,
        admin_user=user,
        notes=body.notes if body else None,
    )
    return application_dict(app, detail=True)


@router.post("/onboarding-applications/{application_id}/request-clarification")
def request_onboarding_clarification(
    application_id: int,
    body: AdminApplicationDecisionIn,
    user: User = Depends(require_roles("admin")),
    db: Session = Depends(get_db),
):
    """Request clarification or additional evidence from a hospital onboarding applicant."""
    clar_notes = body.clarification_request_notes or body.notes or ""
    app = institution_onboarding_service.request_clarification(
        db,
        app_id=application_id,
        admin_user=user,
        clarification_notes=clar_notes,
    )
    return application_dict(app, detail=True)


@router.post("/onboarding-applications/{application_id}/approve")
def approve_onboarding_application(
    application_id: int,
    body: AdminApplicationDecisionIn | None = None,
    user: User = Depends(require_roles("admin")),
    db: Session = Depends(get_db),
):
    """Approve onboarding application and atomically provision verified Hospital + initial HOSPITAL_ADMIN."""
    app, hosp = institution_onboarding_service.approve_application(
        db,
        app_id=application_id,
        admin_user=user,
        notes=body.notes if body else None,
    )
    return {
        "application": application_dict(app, detail=True),
        "hospital": hospital_dict(hosp, detail=True),
    }


@router.post("/onboarding-applications/{application_id}/reject")
def reject_onboarding_application(
    application_id: int,
    body: AdminApplicationDecisionIn,
    user: User = Depends(require_roles("admin")),
    db: Session = Depends(get_db),
):
    """Reject a hospital onboarding application with explicit reason."""
    reason = body.rejection_reason or body.notes or ""
    app = institution_onboarding_service.reject_application(
        db,
        app_id=application_id,
        admin_user=user,
        rejection_reason=reason,
        notes=body.notes,
    )
    return application_dict(app, detail=True)


@router.post("/hospitals/{hospital_id}/suspend")
def suspend_hospital_admin(
    hospital_id: int,
    body: HospitalSuspensionIn,
    user: User = Depends(require_roles("admin")),
    db: Session = Depends(get_db),
):
    """Suspend a hospital's operational privileges and discovery visibility."""
    hosp = institution_onboarding_service.suspend_hospital(
        db,
        hospital_id=hospital_id,
        admin_user=user,
        reason=body.reason,
    )
    return hospital_dict(hosp, detail=True)


@router.post("/hospitals/{hospital_id}/restore")
def restore_hospital_admin(
    hospital_id: int,
    body: HospitalRestoreIn | None = None,
    user: User = Depends(require_roles("admin")),
    db: Session = Depends(get_db),
):
    """Restore a suspended hospital back to VERIFIED and ACTIVE operational status."""
    hosp = institution_onboarding_service.restore_hospital(
        db,
        hospital_id=hospital_id,
        admin_user=user,
        notes=body.notes if body else None,
    )
    return hospital_dict(hosp, detail=True)


# --- Doctor Clinical Credential Review (Prompt 05) ---


@router.get("/doctor-credentials")
def list_doctor_credentials_admin(
    status_filter: str | None = Query(None),
    user: User = Depends(require_roles("admin")),
    db: Session = Depends(get_db),
):
    """List doctor credential submissions for verification review."""
    q = db.query(DoctorCredential)
    if status_filter:
        q = q.filter(DoctorCredential.credential_status == status_filter.strip().upper())
    creds = q.order_by(DoctorCredential.created_at.desc()).all()
    return [doctor_credential_dict(c) for c in creds]


@router.get("/doctor-credentials/{credential_id}/evidence")
def download_doctor_credential_evidence_admin(
    credential_id: int,
    user: User = Depends(require_roles("admin")),
    db: Session = Depends(get_db),
):
    """Download private credential evidence file for administrative review."""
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


@router.post("/doctor-credentials/{credential_id}/start-review")
def start_doctor_credential_review(
    credential_id: int,
    body: DoctorCredentialReviewIn | None = None,
    user: User = Depends(require_roles("admin")),
    db: Session = Depends(get_db),
):
    cred = hospital_staff_service.review_doctor_credential(
        db,
        credential_id=credential_id,
        admin_user=user,
        action="START_REVIEW",
        notes=body.review_notes if body else None,
    )
    return doctor_credential_dict(cred)


@router.post("/doctor-credentials/{credential_id}/verify")
def verify_doctor_credential(
    credential_id: int,
    body: DoctorCredentialReviewIn | None = None,
    user: User = Depends(require_roles("admin")),
    db: Session = Depends(get_db),
):
    """Formally verify a doctor's medical registration and enable clinical sign-off privileges."""
    cred = hospital_staff_service.review_doctor_credential(
        db,
        credential_id=credential_id,
        admin_user=user,
        action="VERIFY",
        notes=body.review_notes if body else None,
    )
    return doctor_credential_dict(cred)


@router.post("/doctor-credentials/{credential_id}/reject")
def reject_doctor_credential(
    credential_id: int,
    body: DoctorCredentialReviewIn,
    user: User = Depends(require_roles("admin")),
    db: Session = Depends(get_db),
):
    cred = hospital_staff_service.review_doctor_credential(
        db,
        credential_id=credential_id,
        admin_user=user,
        action="REJECT",
        notes=body.review_notes,
    )
    return doctor_credential_dict(cred)


@router.post("/doctor-credentials/{credential_id}/suspend")
def suspend_doctor_credential(
    credential_id: int,
    body: DoctorCredentialReviewIn,
    user: User = Depends(require_roles("admin")),
    db: Session = Depends(get_db),
):
    """Suspend a doctor's verified clinical credential status."""
    cred = hospital_staff_service.review_doctor_credential(
        db,
        credential_id=credential_id,
        admin_user=user,
        action="SUSPEND",
        notes=body.review_notes,
    )
    return doctor_credential_dict(cred)


@router.get("/verification-events")
def list_verification_events_admin(
    limit: int = Query(100, ge=1, le=200),
    user: User = Depends(require_roles("admin")),
    db: Session = Depends(get_db),
):
    """Read immutable institutional verification and governance audit trail."""
    rows = (
        db.query(HospitalVerificationEvent)
        .order_by(HospitalVerificationEvent.created_at.desc())
        .limit(limit)
        .all()
    )
    return [verification_event_dict(ev) for ev in rows]
