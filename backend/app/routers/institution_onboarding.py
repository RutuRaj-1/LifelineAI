"""Hospital onboarding applications and private verification document router."""
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, status
from fastapi.responses import FileResponse
from ..db import FirestoreSession as Session

from ..db import get_db
from ..models import HospitalOnboardingApplication, User
from ..schemas import (
    ApplicationClarificationResponseIn,
    ApplicationWithdrawIn,
    HospitalApplicationCreateIn,
    HospitalApplicationUpdateIn,
)
from ..security import create_token, current_user, optional_current_user
from ..services import institution_onboarding_service, storage
from ..services.serialize import application_dict, verification_document_dict
from .auth import user_dict

router = APIRouter(prefix="/institution-onboarding", tags=["Institutional Onboarding"])


@router.post("/applications", status_code=status.HTTP_201_CREATED)
def create_onboarding_application(
    body: HospitalApplicationCreateIn,
    user: User | None = Depends(optional_current_user),
    db: Session = Depends(get_db),
):
    """Create a hospital onboarding draft application.

    Unauthenticated applicants may provide applicant_full_name, applicant_email,
    and applicant_password to create a restricted 'applicant' session simultaneously.
    """
    app, applicant_user, created_new = institution_onboarding_service.create_application(
        db,
        payload=body,
        current_user=user,
    )
    resp: dict = {
        "application": application_dict(app, detail=True),
        "user": user_dict(db, applicant_user),
    }
    if created_new:
        resp["access_token"] = create_token(applicant_user)
    return resp


@router.get("/applications")
def list_my_applications(
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    """List onboarding applications owned by the authenticated applicant (or all if admin)."""
    q = db.query(HospitalOnboardingApplication)
    if user.role != "admin":
        q = q.filter(HospitalOnboardingApplication.applicant_user_id == user.id)
    apps = q.order_by(HospitalOnboardingApplication.updated_at.desc()).all()
    return [application_dict(a, detail=True) for a in apps]


@router.get("/applications/{application_id}")
def get_application_detail(
    application_id: int,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    """Retrieve a single onboarding application (applicant owner or platform admin only)."""
    app = institution_onboarding_service.get_application_for_actor(db, app_id=application_id, user=user)
    return application_dict(app, detail=True)


@router.patch("/applications/{application_id}")
def update_application(
    application_id: int,
    body: HospitalApplicationUpdateIn,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    """Update draft or clarification-pending institutional onboarding details."""
    app = institution_onboarding_service.update_application_draft(
        db,
        app_id=application_id,
        payload=body,
        user=user,
    )
    return application_dict(app, detail=True)


@router.post("/applications/{application_id}/documents", status_code=status.HTTP_201_CREATED)
async def upload_verification_document(
    application_id: int,
    document_type: str = Form("REGISTRATION_CERTIFICATE"),
    title: str = Form("Verification Document"),
    file: UploadFile = File(...),
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    """Upload supporting institutional verification documentation into isolated private storage."""
    raw = await file.read()
    doc = institution_onboarding_service.upload_verification_document(
        db,
        app_id=application_id,
        document_type=document_type,
        title=title,
        file_bytes=raw,
        original_filename=file.filename or "verification.pdf",
        mime_type=file.content_type,
        user=user,
    )
    return verification_document_dict(doc)


@router.get("/documents/{document_id}/download")
def download_verification_document(
    document_id: int,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    """Download institutional verification document (strictly restricted to owner or admin)."""
    doc = institution_onboarding_service.get_verification_document_for_actor(
        db,
        doc_id=document_id,
        user=user,
    )
    full_path: Path | None = storage.local_path(doc.storage_reference)
    if not full_path or not full_path.exists() or not full_path.is_file():
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Stored verification document file not found.")
    return FileResponse(
        path=str(full_path),
        filename=doc.original_filename,
        media_type="application/octet-stream",
    )


@router.post("/applications/{application_id}/create-hospital")
def create_hospital_profile(
    application_id: int, user: User = Depends(current_user), db: Session = Depends(get_db),
):
    app = institution_onboarding_service.create_hospital_profile(db, app_id=application_id, user=user)
    return application_dict(app, detail=True)


@router.post("/applications/{application_id}/submit")
def submit_application(
    application_id: int,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    """Submit completed onboarding application and supporting evidence for platform admin review."""
    app = institution_onboarding_service.submit_application(db, app_id=application_id, user=user)
    return application_dict(app, detail=True)


@router.post("/applications/{application_id}/clarification-response")
def submit_clarification_response(
    application_id: int,
    body: ApplicationClarificationResponseIn,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    """Provide clarification requested by platform administration and return application to review."""
    app = institution_onboarding_service.respond_to_clarification(
        db,
        app_id=application_id,
        payload=body,
        user=user,
    )
    return application_dict(app, detail=True)


@router.post("/applications/{application_id}/withdraw")
def withdraw_application(
    application_id: int,
    body: ApplicationWithdrawIn | None = None,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    """Withdraw a non-terminal hospital onboarding application."""
    app = institution_onboarding_service.withdraw_application(
        db,
        app_id=application_id,
        reason=body.reason if body else None,
        user=user,
    )
    return application_dict(app, detail=True)
