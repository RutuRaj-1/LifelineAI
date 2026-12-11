"""Institutional onboarding, verification lifecycle, and hospital suspension service."""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from pathlib import Path

from fastapi import HTTPException, status
from ..db import FirestoreSession as Session

from ..models import (
    Hospital,
    HospitalOnboardingApplication,
    HospitalStaffMembership,
    InstitutionalVerificationDocument,
    Notification,
    User,
)
from ..schemas import (
    ApplicationClarificationResponseIn,
    HospitalApplicationCreateIn,
    HospitalApplicationUpdateIn,
)
from ..security import hash_password
from . import institution_access_service, storage, upload_security

logger = logging.getLogger(__name__)

EDITABLE_APP_STATUSES = {"DRAFT", "CLARIFICATION_REQUIRED", "REJECTED"}
SUBMITTABLE_APP_STATUSES = {"DRAFT", "CLARIFICATION_REQUIRED", "REJECTED"}
REVIEWABLE_APP_STATUSES = {"SUBMITTED", "UNDER_REVIEW"}
ALLOWED_DOC_TYPES = {
    "REGISTRATION_CERTIFICATE",
    "CLINICAL_LICENSE",
    "ACCREDITATION",
    "DIRECTOR_AUTHORIZATION",
    "AUTHORIZATION_LETTER",
    "FACILITY_PROOF",
    "OTHER",
}
ALLOWED_DOC_EXTENSIONS = {".pdf", ".png", ".jpg", ".jpeg", ".webp", ".txt"}
MAX_DOC_BYTES = 15 * 1024 * 1024


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _notify_admins(db: Session, title: str, message: str) -> None:
    for admin in db.query(User).filter(User.role == "admin").all():
        db.add(Notification(user_id=admin.id, title=title, message=message, channel="dashboard"))


def _notify_user(db: Session, user_id: int | None, title: str, message: str) -> None:
    if not user_id:
        return
    db.add(Notification(user_id=user_id, title=title, message=message, channel="dashboard"))


def _emit_ws_event(event_name: str, payload: dict) -> None:
    try:
        from ..events import hub
        from . import runner

        if runner._loop is not None:
            runner.spawn(hub.emit(event_name, payload))
    except Exception as exc:  # pragma: no cover
        logger.warning("Failed to broadcast WS event %s: %s", event_name, exc)


def create_application(
    db: Session,
    *,
    payload: HospitalApplicationCreateIn,
    current_user: User | None = None,
) -> tuple[HospitalOnboardingApplication, User, bool]:
    """Create a hospital onboarding draft application aligned with HospitalOnboardingApplication schema."""
    now = utc_now()
    created_new_user = False

    if current_user is not None:
        if current_user.role == "admin":
            raise HTTPException(
                status.HTTP_403_FORBIDDEN,
                "Platform administrators cannot submit hospital onboarding applications.",
            )
        existing_staff = institution_access_service.get_active_staff_membership(db, current_user)
        if existing_staff:
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                "Authenticated user already holds an active hospital staff membership.",
            )
        if current_user.role not in ("applicant", "patient", "family"):
            raise HTTPException(
                status.HTTP_403_FORBIDDEN,
                "Existing institutional staff or doctor accounts cannot initiate new onboarding applications.",
            )
        applicant_user = current_user
        rep_name = payload.applicant_full_name or current_user.full_name
    else:
        if not payload.applicant_email or not payload.applicant_password or not payload.applicant_full_name:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_ENTITY,
                "applicant_full_name, applicant_email, and applicant_password are required when starting unauthenticated onboarding.",
            )
        normalized_email = payload.applicant_email.strip().lower()
        existing_u = db.query(User).filter(User.email == normalized_email).first()
        if existing_u:
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                "An account with this applicant e-mail already exists. Sign in to continue.",
            )
        applicant_user = User(
            email=normalized_email,
            password_hash=hash_password(payload.applicant_password),
            full_name=payload.applicant_full_name.strip(),
            role="applicant",
            phone=payload.applicant_phone or payload.official_phone,
        )
        db.add(applicant_user)
        db.flush()
        created_new_user = True
        rep_name = applicant_user.full_name

    app = HospitalOnboardingApplication(
        applicant_user_id=applicant_user.id,
        legal_name=(payload.legal_entity_name or payload.institution_name).strip(),
        public_name=payload.institution_name.strip(),
        institution_type=payload.hospital_type,
        registration_reference=payload.registration_number.strip(),
        address=payload.address_line.strip(),
        city=payload.city.strip(),
        state=payload.state.strip() if payload.state else None,
        postal_code=payload.postal_code.strip() if payload.postal_code else None,
        phone=payload.official_phone.strip(),
        emergency_phone=payload.emergency_contact_phone.strip() if payload.emergency_contact_phone else None,
        official_email=payload.official_email.strip().lower(),
        website=payload.website.strip() if payload.website else None,
        lat=payload.lat,
        lng=payload.lng,
        representative_name=rep_name,
        representative_designation=payload.applicant_designation.strip(),
        representative_contact=(payload.applicant_phone or applicant_user.phone or payload.official_phone).strip(),
        representative_relationship="AUTHORIZED_REPRESENTATIVE",
        acknowledge_authority=True,
        application_status="DRAFT",
        created_at=now,
        updated_at=now,
    )
    db.add(app)
    db.flush()

    institution_access_service.log_institution_audit(
        db,
        event_type="APPLICATION_CREATED",
        actor_user=applicant_user,
        application_id=app.id,
        previous_status=None,
        new_status="DRAFT",
        notes=f"Created onboarding draft for {app.public_name} (Ref HAPP-{app.id:05d}).",
    )
    db.commit()
    db.refresh(app)
    return app, applicant_user, created_new_user


def get_application_for_actor(
    db: Session,
    *,
    app_id: int,
    user: User,
) -> HospitalOnboardingApplication:
    app = db.get(HospitalOnboardingApplication, app_id)
    if not app:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Onboarding application not found.")
    if user.role != "admin" and app.applicant_user_id != user.id:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Not authorized to access this onboarding application.")
    return app


def update_application_draft(
    db: Session,
    *,
    app_id: int,
    payload: HospitalApplicationUpdateIn,
    user: User,
) -> HospitalOnboardingApplication:
    app = db.get(HospitalOnboardingApplication, app_id)
    if not app:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Onboarding application not found.")
    if app.applicant_user_id != user.id:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Only the applicant owner can edit this application.")
    if app.application_status not in EDITABLE_APP_STATUSES:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"Application in status '{app.application_status}' cannot be edited.",
        )

    field_map = {
        "institution_name": "public_name",
        "legal_entity_name": "legal_name",
        "hospital_type": "institution_type",
        "registration_number": "registration_reference",
        "official_email": "official_email",
        "official_phone": "phone",
        "emergency_contact_phone": "emergency_phone",
        "address_line": "address",
        "city": "city",
        "state": "state",
        "postal_code": "postal_code",
        "lat": "lat",
        "lng": "lng",
        "website": "website",
        "applicant_designation": "representative_designation",
        "applicant_phone": "representative_contact",
    }
    data = payload.model_dump(exclude_unset=True)
    for src_key, model_key in field_map.items():
        if src_key in data and data[src_key] is not None:
            val = data[src_key]
            if isinstance(val, str):
                val = val.strip()
            setattr(app, model_key, val)
    if "official_email" in data and data["official_email"]:
        app.official_email = str(data["official_email"]).strip().lower()

    app.updated_at = utc_now()
    institution_access_service.log_institution_audit(
        db,
        event_type="APPLICATION_UPDATED",
        actor_user=user,
        application_id=app.id,
        previous_status=app.application_status,
        new_status=app.application_status,
        notes="Applicant updated onboarding application details.",
    )
    db.commit()
    db.refresh(app)
    return app


def upload_verification_document(
    db: Session,
    *,
    app_id: int,
    document_type: str,
    title: str,
    file_bytes: bytes,
    original_filename: str,
    mime_type: str | None,
    user: User,
) -> InstitutionalVerificationDocument:
    app = db.get(HospitalOnboardingApplication, app_id)
    if not app:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Onboarding application not found.")
    if app.applicant_user_id != user.id:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Only the applicant owner may upload verification documents.")
    if app.application_status in ("APPROVED", "WITHDRAWN"):
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"Cannot upload documents to application in terminal state '{app.application_status}'.",
        )

    norm_doc_type = (document_type or "OTHER").strip().upper()
    if norm_doc_type not in ALLOWED_DOC_TYPES:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            f"Unsupported document_type '{document_type}'. Allowed: {', '.join(sorted(ALLOWED_DOC_TYPES))}.",
        )
    if not file_bytes:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Uploaded verification document cannot be empty.")
    ext = upload_security.validate_document_upload(
        original_filename,
        file_bytes,
        ALLOWED_DOC_EXTENSIONS,
        max_bytes=MAX_DOC_BYTES,
        ext_error_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
    )

    _, storage_ref = storage.save_institutional_document(app.id, original_filename or f"doc{ext}", file_bytes)
    now = utc_now()
    doc = InstitutionalVerificationDocument(
        application_id=app.id,
        document_type=norm_doc_type,
        original_filename=original_filename or f"document{ext}",
        storage_reference=storage_ref,
        uploaded_by_user_id=user.id,
        uploaded_at=now,
        verification_status="UNVERIFIED",
    )
    db.add(doc)
    db.flush()

    institution_access_service.log_institution_audit(
        db,
        event_type="DOCUMENT_UPLOADED",
        actor_user=user,
        application_id=app.id,
        previous_status=app.application_status,
        new_status=app.application_status,
        notes=f"Uploaded {norm_doc_type}: {title or doc.original_filename}",
    )
    db.commit()
    db.refresh(doc)
    return doc


def get_verification_document_for_actor(
    db: Session,
    *,
    doc_id: int,
    user: User,
) -> InstitutionalVerificationDocument:
    doc = db.get(InstitutionalVerificationDocument, doc_id)
    if not doc or not doc.application:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Verification document not found.")
    if user.role != "admin" and doc.application.applicant_user_id != user.id:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Not authorized to view this verification document.")
    return doc


def submit_application(
    db: Session,
    *,
    app_id: int,
    user: User,
) -> HospitalOnboardingApplication:
    app = db.get(HospitalOnboardingApplication, app_id)
    if not app:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Onboarding application not found.")
    if app.applicant_user_id != user.id:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Only the applicant owner can submit this application.")
    if app.application_status not in SUBMITTABLE_APP_STATUSES:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"Cannot submit application from status '{app.application_status}'.",
        )

    doc_count = (
        db.query(InstitutionalVerificationDocument)
        .filter(InstitutionalVerificationDocument.application_id == app.id)
        .count()
    )
    if doc_count < 1:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            "At least one institutional verification document must be uploaded before submission.",
        )

    prev = app.application_status
    now = utc_now()
    app.application_status = "SUBMITTED"
    app.submitted_at = now
    app.updated_at = now
    if prev == "REJECTED":
        app.rejection_reason = None

    institution_access_service.log_institution_audit(
        db,
        event_type="APPLICATION_SUBMITTED",
        actor_user=user,
        application_id=app.id,
        previous_status=prev,
        new_status="SUBMITTED",
        notes=f"Application submitted with {doc_count} supporting verification document(s).",
    )
    _notify_admins(
        db,
        "New Hospital Onboarding Application",
        f"{app.public_name} (HAPP-{app.id:05d}) submitted for institutional verification.",
    )
    db.commit()
    db.refresh(app)
    _emit_ws_event(
        "INSTITUTION_APPLICATION_SUBMITTED",
        {
            "application_id": app.id,
            "applicant_user_id": app.applicant_user_id,
            "status": app.application_status,
            "roles": ["admin"],
            "user_ids": [app.applicant_user_id],
        },
    )
    return app


def respond_to_clarification(
    db: Session,
    *,
    app_id: int,
    payload: ApplicationClarificationResponseIn,
    user: User,
) -> HospitalOnboardingApplication:
    app = db.get(HospitalOnboardingApplication, app_id)
    if not app:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Onboarding application not found.")
    if app.applicant_user_id != user.id:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Only the applicant owner can respond to clarifications.")
    if app.application_status != "CLARIFICATION_REQUIRED":
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"Clarification response is only allowed when status is CLARIFICATION_REQUIRED (current: {app.application_status}).",
        )

    now = utc_now()
    app.clarification_response_notes = payload.clarification_response.strip()
    app.application_status = "SUBMITTED"
    app.submitted_at = now
    app.updated_at = now

    institution_access_service.log_institution_audit(
        db,
        event_type="CLARIFICATION_RESPONDED",
        actor_user=user,
        application_id=app.id,
        previous_status="CLARIFICATION_REQUIRED",
        new_status="SUBMITTED",
        notes=app.clarification_response_notes,
    )
    _notify_admins(
        db,
        "Hospital Clarification Submitted",
        f"{app.public_name} (HAPP-{app.id:05d}) provided requested clarification.",
    )
    db.commit()
    db.refresh(app)
    _emit_ws_event(
        "INSTITUTION_CLARIFICATION_RESPONDED",
        {
            "application_id": app.id,
            "status": app.application_status,
            "roles": ["admin"],
            "user_ids": [app.applicant_user_id],
        },
    )
    return app


def withdraw_application(
    db: Session,
    *,
    app_id: int,
    reason: str | None,
    user: User,
) -> HospitalOnboardingApplication:
    app = db.get(HospitalOnboardingApplication, app_id)
    if not app:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Onboarding application not found.")
    if app.applicant_user_id != user.id:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Only the applicant owner can withdraw this application.")
    if app.application_status in ("APPROVED", "REJECTED", "WITHDRAWN"):
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"Cannot withdraw application in terminal status '{app.application_status}'.",
        )

    prev = app.application_status
    app.application_status = "WITHDRAWN"
    app.updated_at = utc_now()
    institution_access_service.log_institution_audit(
        db,
        event_type="APPLICATION_WITHDRAWN",
        actor_user=user,
        application_id=app.id,
        previous_status=prev,
        new_status="WITHDRAWN",
        notes=reason or "Withdrawn by applicant.",
    )
    db.commit()
    db.refresh(app)
    return app


# --- Admin Review Lifecycle ---


def _ensure_admin_reviewer(admin_user: User, app: HospitalOnboardingApplication) -> None:
    if admin_user.role != "admin":
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Platform administrator role is required.")
    if app.applicant_user_id == admin_user.id:
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            "Conflict of interest: an applicant cannot review or approve their own application.",
        )


def start_review(
    db: Session,
    *,
    app_id: int,
    admin_user: User,
    notes: str | None = None,
) -> HospitalOnboardingApplication:
    app = db.get(HospitalOnboardingApplication, app_id)
    if not app:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Onboarding application not found.")
    _ensure_admin_reviewer(admin_user, app)

    if app.application_status == "UNDER_REVIEW":
        return app
    if app.application_status != "SUBMITTED":
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"Can only start review on SUBMITTED applications (current: {app.application_status}).",
        )

    now = utc_now()
    app.application_status = "UNDER_REVIEW"
    app.reviewed_by_user_id = admin_user.id
    app.reviewed_at = now
    if notes:
        app.review_notes = notes.strip()
    app.updated_at = now

    institution_access_service.log_institution_audit(
        db,
        event_type="REVIEW_STARTED",
        actor_user=admin_user,
        application_id=app.id,
        previous_status="SUBMITTED",
        new_status="UNDER_REVIEW",
        notes=notes or "Platform administrator began verification review.",
    )
    db.commit()
    db.refresh(app)
    return app


def request_clarification(
    db: Session,
    *,
    app_id: int,
    admin_user: User,
    clarification_notes: str,
) -> HospitalOnboardingApplication:
    if not clarification_notes or not clarification_notes.strip():
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Clarification notes are required.")
    app = db.get(HospitalOnboardingApplication, app_id)
    if not app:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Onboarding application not found.")
    _ensure_admin_reviewer(admin_user, app)

    if app.application_status not in REVIEWABLE_APP_STATUSES:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"Cannot request clarification for application in status '{app.application_status}'.",
        )

    prev = app.application_status
    now = utc_now()
    app.application_status = "CLARIFICATION_REQUIRED"
    app.clarification_request_notes = clarification_notes.strip()
    app.reviewed_by_user_id = admin_user.id
    app.reviewed_at = now
    app.updated_at = now

    institution_access_service.log_institution_audit(
        db,
        event_type="CLARIFICATION_REQUESTED",
        actor_user=admin_user,
        application_id=app.id,
        previous_status=prev,
        new_status="CLARIFICATION_REQUIRED",
        notes=app.clarification_request_notes,
    )
    _notify_user(
        db,
        app.applicant_user_id,
        "Hospital Application Clarification Required",
        f"Admin requested clarification for {app.public_name}: {app.clarification_request_notes}",
    )
    db.commit()
    db.refresh(app)
    _emit_ws_event(
        "INSTITUTION_CLARIFICATION_REQUIRED",
        {
            "application_id": app.id,
            "applicant_user_id": app.applicant_user_id,
            "status": app.application_status,
            "roles": ["admin"],
            "user_ids": [app.applicant_user_id],
        },
    )
    return app


def _hospital_profile_fields(app: HospitalOnboardingApplication) -> dict:
    return {
        "name": app.public_name,
        "legal_name": app.legal_name,
        "registration_reference": app.registration_reference,
        "address": app.address,
        "city": app.city,
        "state": app.state,
        "postal_code": app.postal_code,
        "phone": app.phone,
        "emergency_phone": app.emergency_phone,
        "contact_email": app.official_email,
        "website": app.website,
        "lat": app.lat,
        "lng": app.lng,
        "hospital_type": app.institution_type,
    }


def create_hospital_profile(db: Session, *, app_id: int, user: User) -> HospitalOnboardingApplication:
    app = db.get(HospitalOnboardingApplication, app_id)
    if not app:
        raise HTTPException(404, "Onboarding application not found.")
    if app.applicant_user_id != user.id:
        raise HTTPException(403, "Only the application owner may create this hospital profile.")
    if app.hospital_id:
        return app
    if app.application_status != "DRAFT":
        raise HTTPException(409, "A hospital profile can be created from a draft application.")
    now = utc_now()
    hospital = Hospital(
        **_hospital_profile_fields(app), status="DRAFT", operational_status="INACTIVE",
        created_at=now, updated_at=now,
    )
    db.add(hospital)
    app.hospital_id = hospital.id
    app.updated_at = now
    db.commit()
    return app


def approve_application(
    db: Session,
    *,
    app_id: int,
    admin_user: User,
    notes: str | None = None,
) -> tuple[HospitalOnboardingApplication, Hospital]:
    app = db.get(HospitalOnboardingApplication, app_id)
    if not app:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Onboarding application not found.")
    _ensure_admin_reviewer(admin_user, app)

    if app.application_status == "APPROVED" and app.hospital_id:
        existing_hosp = db.get(Hospital, app.hospital_id)
        if existing_hosp:
            return app, existing_hosp

    if app.application_status not in REVIEWABLE_APP_STATUSES:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"Only SUBMITTED or UNDER_REVIEW applications may be approved (current: {app.application_status}).",
        )

    docs = (
        db.query(InstitutionalVerificationDocument)
        .filter(InstitutionalVerificationDocument.application_id == app.id)
        .all()
    )
    if not docs:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            "Cannot approve institutional onboarding without supporting verification documentation.",
        )

    applicant_user = db.get(User, app.applicant_user_id)
    if not applicant_user:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Linked applicant user account does not exist.")

    existing_membership = institution_access_service.get_active_staff_membership(db, applicant_user)
    if existing_membership:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "Applicant user already holds an active staff membership at another hospital.",
        )

    now = utc_now()
    prev = app.application_status

    fields = {
        **_hospital_profile_fields(app), "status": "VERIFIED", "operational_status": "ACTIVE",
        "verification_notes": notes or "Institutional onboarding approved.",
        "verified_by_user_id": admin_user.id, "verified_at": now, "updated_at": now,
    }
    if app.hospital_id:
        hosp = db.get(Hospital, app.hospital_id)
        if not hosp or hosp.status != "DRAFT":
            raise HTTPException(409, "The linked hospital draft is unavailable.")
        for field, value in fields.items():
            setattr(hosp, field, value)
    else:
        hosp = Hospital(**fields, created_at=now)
        db.add(hosp)
    db.flush()

    app.application_status = "APPROVED"
    app.hospital_id = hosp.id
    app.reviewed_by_user_id = admin_user.id
    app.reviewed_at = now
    app.review_notes = notes.strip() if notes else "Approved."
    app.updated_at = now

    for doc in docs:
        if doc.verification_status in ("UNVERIFIED", "PENDING"):
            doc.verification_status = "VERIFIED"
            doc.reviewed_by_user_id = admin_user.id
            doc.reviewed_at = now
            doc.review_notes = "Verified with application approval."

    applicant_user.role = "hospital"
    applicant_user.hospital_id = hosp.id

    membership = HospitalStaffMembership(
        hospital_id=hosp.id,
        user_id=applicant_user.id,
        staff_role="HOSPITAL_ADMIN",
        membership_status="ACTIVE",
        invited_by_user_id=admin_user.id,
        approved_by_user_id=admin_user.id,
        activated_at=now,
        created_at=now,
        updated_at=now,
    )
    db.add(membership)
    db.flush()

    institution_access_service.log_institution_audit(
        db,
        event_type="APPLICATION_APPROVED",
        actor_user=admin_user,
        hospital_id=hosp.id,
        application_id=app.id,
        previous_status=prev,
        new_status="APPROVED",
        notes=app.review_notes,
    )
    institution_access_service.log_institution_audit(
        db,
        event_type="HOSPITAL_VERIFIED",
        actor_user=admin_user,
        hospital_id=hosp.id,
        application_id=app.id,
        previous_status=None,
        new_status="VERIFIED",
        notes="Hospital provisioned cleanly without synthetic departments or resources.",
    )
    _notify_user(
        db,
        applicant_user.id,
        "Hospital Onboarding Approved",
        f"{hosp.name} has been verified and activated. Your account now holds HOSPITAL_ADMIN access.",
    )
    db.commit()
    db.refresh(app)
    db.refresh(hosp)

    _emit_ws_event(
        "INSTITUTION_APPROVED",
        {
            "application_id": app.id,
            "hospital_id": hosp.id,
            "hospital_name": hosp.name,
            "roles": ["admin"],
            "user_ids": [applicant_user.id],
        },
    )
    return app, hosp


def reject_application(
    db: Session,
    *,
    app_id: int,
    admin_user: User,
    rejection_reason: str,
    notes: str | None = None,
) -> HospitalOnboardingApplication:
    if not rejection_reason or not rejection_reason.strip():
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Rejection reason is required.")
    app = db.get(HospitalOnboardingApplication, app_id)
    if not app:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Onboarding application not found.")
    _ensure_admin_reviewer(admin_user, app)

    if app.application_status not in ("SUBMITTED", "UNDER_REVIEW", "CLARIFICATION_REQUIRED"):
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"Cannot reject application in status '{app.application_status}'.",
        )

    prev = app.application_status
    now = utc_now()
    app.application_status = "REJECTED"
    app.rejection_reason = rejection_reason.strip()
    app.review_notes = notes.strip() if notes else app.rejection_reason
    app.reviewed_by_user_id = admin_user.id
    app.reviewed_at = now
    app.updated_at = now

    institution_access_service.log_institution_audit(
        db,
        event_type="APPLICATION_REJECTED",
        actor_user=admin_user,
        application_id=app.id,
        previous_status=prev,
        new_status="REJECTED",
        notes=app.rejection_reason,
    )
    _notify_user(
        db,
        app.applicant_user_id,
        "Hospital Onboarding Rejected",
        f"Application HAPP-{app.id:05d} for {app.public_name} was rejected: {app.rejection_reason}",
    )
    db.commit()
    db.refresh(app)
    _emit_ws_event(
        "INSTITUTION_REJECTED",
        {
            "application_id": app.id,
            "roles": ["admin"],
            "user_ids": [app.applicant_user_id],
        },
    )
    return app


def suspend_hospital(
    db: Session,
    *,
    hospital_id: int,
    admin_user: User,
    reason: str,
) -> Hospital:
    if admin_user.role != "admin":
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Platform administrator role required.")
    if not reason or not reason.strip():
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Suspension reason is required.")

    hosp = db.get(Hospital, hospital_id)
    if not hosp:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Hospital not found.")

    if hosp.operational_status == "SUSPENDED" and hosp.status == "SUSPENDED":
        return hosp

    prev_status = f"{hosp.status}/{hosp.operational_status}"
    now = utc_now()
    hosp.status = "SUSPENDED"
    hosp.operational_status = "SUSPENDED"
    hosp.verification_notes = reason.strip()
    hosp.updated_at = now

    institution_access_service.log_institution_audit(
        db,
        event_type="HOSPITAL_SUSPENDED",
        actor_user=admin_user,
        hospital_id=hosp.id,
        previous_status=prev_status,
        new_status="SUSPENDED/SUSPENDED",
        notes=reason.strip(),
    )

    staff_user_ids = [
        m.user_id
        for m in db.query(HospitalStaffMembership)
        .filter(
            HospitalStaffMembership.hospital_id == hosp.id,
            HospitalStaffMembership.membership_status == "ACTIVE",
        )
        .all()
    ]
    for uid in staff_user_ids:
        _notify_user(
            db,
            uid,
            "Hospital Operations Suspended",
            f"{hosp.name} institutional privileges have been suspended by Platform Administration: {reason.strip()}",
        )

    db.commit()
    db.refresh(hosp)
    _emit_ws_event(
        "HOSPITAL_SUSPENDED",
        {
            "hospital_id": hosp.id,
            "hospital_name": hosp.name,
            "reason": reason.strip(),
            "roles": ["admin"],
            "user_ids": staff_user_ids,
        },
    )
    return hosp


def restore_hospital(
    db: Session,
    *,
    hospital_id: int,
    admin_user: User,
    notes: str | None = None,
) -> Hospital:
    if admin_user.role != "admin":
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Platform administrator role required.")

    hosp = db.get(Hospital, hospital_id)
    if not hosp:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Hospital not found.")
    if hosp.status != "SUSPENDED" and hosp.operational_status != "SUSPENDED":
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"Hospital is not suspended (status: {hosp.status}, operational_status: {hosp.operational_status}).",
        )

    prev_status = f"{hosp.status}/{hosp.operational_status}"
    now = utc_now()
    hosp.status = "VERIFIED"
    hosp.operational_status = "ACTIVE"
    hosp.verified_by_user_id = admin_user.id
    hosp.verified_at = now
    hosp.verification_notes = notes.strip() if notes else "Institutional privileges restored."
    hosp.updated_at = now

    institution_access_service.log_institution_audit(
        db,
        event_type="HOSPITAL_RESTORED",
        actor_user=admin_user,
        hospital_id=hosp.id,
        previous_status=prev_status,
        new_status="VERIFIED/ACTIVE",
        notes=hosp.verification_notes,
    )

    staff_user_ids = [
        m.user_id
        for m in db.query(HospitalStaffMembership)
        .filter(
            HospitalStaffMembership.hospital_id == hosp.id,
            HospitalStaffMembership.membership_status == "ACTIVE",
        )
        .all()
    ]
    for uid in staff_user_ids:
        _notify_user(
            db,
            uid,
            "Hospital Operations Restored",
            f"{hosp.name} has been restored to VERIFIED / ACTIVE status.",
        )

    db.commit()
    db.refresh(hosp)
    _emit_ws_event(
        "HOSPITAL_RESTORED",
        {
            "hospital_id": hosp.id,
            "hospital_name": hosp.name,
            "roles": ["admin"],
            "user_ids": staff_user_ids,
        },
    )
    return hosp
