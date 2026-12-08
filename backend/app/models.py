from datetime import datetime, timezone

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .db import Base

STATUS_FLOW = [
    "CREATED",
    "INITIATED",
    "PATIENT_IDENTIFIED",
    "INTAKE_IN_PROGRESS",
    "SUMMARY_GENERATED",
    "COORDINATION_ACTIVE",
    "DOCTOR_ASSIGNED",
    "ROOM_RESERVED",
    "REFERRAL_IN_PROGRESS",
    "HOSPITAL_ACCEPTED",
    "IN_TRANSIT",
    "PATIENT_ARRIVED",
    "ARRIVED",
    "HANDOVER_COMPLETED",
    "COMPLETED",
    "CLOSED",
    "CANCELLED",
]


def now() -> datetime:
    return datetime.now(timezone.utc)


class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    password_hash: Mapped[str] = mapped_column(String(255))
    full_name: Mapped[str] = mapped_column(String(120))
    role: Mapped[str] = mapped_column(String(20), index=True)  # patient | doctor | hospital | family
    phone: Mapped[str | None] = mapped_column(String(30))
    hospital_id: Mapped[int | None] = mapped_column(ForeignKey("hospitals.id"))  # hospital staff
    linked_patient_id: Mapped[int | None] = mapped_column(ForeignKey("patients.id"))  # family members
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class Hospital(Base):
    __tablename__ = "hospitals"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(160))
    address: Mapped[str] = mapped_column(String(255))
    city: Mapped[str] = mapped_column(String(80))
    lat: Mapped[float | None] = mapped_column(Float)
    lng: Mapped[float | None] = mapped_column(Float)
    phone: Mapped[str | None] = mapped_column(String(30))
    capabilities: Mapped[list] = mapped_column(JSON, default=list)  # legacy JSON capabilities
    status: Mapped[str] = mapped_column(String(30), default="VERIFIED", index=True)  # DRAFT | SUBMITTED | UNDER_REVIEW | VERIFIED | REJECTED | SUSPENDED | INACTIVE
    operational_status: Mapped[str] = mapped_column(String(30), default="ACTIVE")  # ACTIVE | SUSPENDED | INACTIVE
    hospital_type: Mapped[str] = mapped_column(String(50), default="GENERAL")  # GENERAL | TERTIARY_CARE | TRAUMA_CENTER | SPECIALTY
    legal_name: Mapped[str | None] = mapped_column(String(200))
    registration_reference: Mapped[str | None] = mapped_column(String(120))
    state: Mapped[str | None] = mapped_column(String(80))
    postal_code: Mapped[str | None] = mapped_column(String(20))
    emergency_phone: Mapped[str | None] = mapped_column(String(30))
    website: Mapped[str | None] = mapped_column(String(255))
    contact_email: Mapped[str | None] = mapped_column(String(120))
    verification_notes: Mapped[str | None] = mapped_column(Text)
    verified_by_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    verification_notes: Mapped[str | None] = mapped_column(Text)
    verification_source: Mapped[str | None] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, onupdate=now)

    resources: Mapped[list["HospitalResource"]] = relationship(back_populates="hospital")
    verified_by: Mapped["User | None"] = relationship(foreign_keys=[verified_by_user_id])

    # New Domain Relationships
    departments: Mapped[list["HospitalDepartment"]] = relationship(back_populates="hospital", cascade="all, delete-orphan")
    capabilities_rel: Mapped[list["HospitalCapability"]] = relationship(back_populates="hospital", cascade="all, delete-orphan")


class HospitalDepartment(Base):
    __tablename__ = "hospital_departments"
    __table_args__ = (UniqueConstraint("hospital_id", "department_code", name="uq_hospital_dept_code"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    hospital_id: Mapped[int] = mapped_column(ForeignKey("hospitals.id", ondelete="CASCADE"), index=True)
    department_name: Mapped[str] = mapped_column(String(120))
    department_code: Mapped[str] = mapped_column(String(40))
    description: Mapped[str | None] = mapped_column(Text)
    operational_status: Mapped[str] = mapped_column(String(30), default="ACTIVE")  # ACTIVE | INACTIVE | LIMITED
    contact_information: Mapped[str | None] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, onupdate=now)

    hospital: Mapped["Hospital"] = relationship(back_populates="departments")
    capabilities: Mapped[list["HospitalCapability"]] = relationship(back_populates="department")
    resources: Mapped[list["HospitalResource"]] = relationship(back_populates="department")
    specialist_availabilities: Mapped[list["SpecialistAvailability"]] = relationship(back_populates="department")


class HospitalCapability(Base):
    __tablename__ = "hospital_capabilities"
    __table_args__ = (UniqueConstraint("hospital_id", "capability_code", name="uq_hospital_capability"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    hospital_id: Mapped[int] = mapped_column(ForeignKey("hospitals.id", ondelete="CASCADE"), index=True)
    department_id: Mapped[int | None] = mapped_column(ForeignKey("hospital_departments.id", ondelete="SET NULL"), index=True)
    capability_code: Mapped[str] = mapped_column(String(60), index=True)
    capability_name: Mapped[str] = mapped_column(String(120))
    capability_category: Mapped[str] = mapped_column(String(60), index=True)  # DIAGNOSTIC | SURGICAL | CRITICAL_CARE | STABILIZATION
    description: Mapped[str | None] = mapped_column(Text)
    availability_mode: Mapped[str] = mapped_column(String(30), default="24_7")  # 24_7 | ON_CALL | BUSINESS_HOURS | CONDITIONAL
    verification_status: Mapped[str] = mapped_column(String(30), default="UNVERIFIED")  # UNVERIFIED | REVIEWED | VERIFIED | SUSPENDED
    verified_by_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    verification_notes: Mapped[str | None] = mapped_column(Text)
    verification_source: Mapped[str | None] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, onupdate=now)

    hospital: Mapped["Hospital"] = relationship(back_populates="capabilities_rel")
    department: Mapped["HospitalDepartment | None"] = relationship(back_populates="capabilities")
    verified_by: Mapped["User | None"] = relationship(foreign_keys=[verified_by_user_id])


class Doctor(Base):
    __tablename__ = "doctors"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), unique=True)
    hospital_id: Mapped[int] = mapped_column(ForeignKey("hospitals.id"), index=True)
    department_id: Mapped[int | None] = mapped_column(ForeignKey("hospital_departments.id", ondelete="SET NULL"), index=True)
    specialty: Mapped[str] = mapped_column(String(80), index=True)
    qualification: Mapped[str | None] = mapped_column(String(120))
    registration_reference: Mapped[str | None] = mapped_column(String(120))
    registration_authority: Mapped[str | None] = mapped_column(String(160))
    credential_status: Mapped[str] = mapped_column(String(30), default="PENDING_REVIEW", index=True)  # PENDING_REVIEW | UNDER_REVIEW | VERIFIED | REJECTED | SUSPENDED | EXPIRED
    designation: Mapped[str | None] = mapped_column(String(40), index=True)  # JUNIOR_DOCTOR | RESIDENT | MEDICAL_OFFICER | SPECIALIST | SENIOR_SPECIALIST | CONSULTANT
    experience_years: Mapped[int | None] = mapped_column(Integer)
    designation_reviewed_by_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    designation_reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    is_available: Mapped[bool] = mapped_column(Boolean, default=True)
    user: Mapped[User] = relationship(foreign_keys=[user_id])
    department: Mapped["HospitalDepartment | None"] = relationship()


class SpecialistAvailability(Base):
    __tablename__ = "specialist_availabilities"
    __table_args__ = (
        Index("ix_specialist_avail_lookup", "hospital_id", "doctor_id", "availability_status"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    doctor_id: Mapped[int] = mapped_column(ForeignKey("doctors.id", ondelete="CASCADE"), index=True)
    hospital_id: Mapped[int] = mapped_column(ForeignKey("hospitals.id", ondelete="CASCADE"), index=True)
    department_id: Mapped[int | None] = mapped_column(ForeignKey("hospital_departments.id", ondelete="SET NULL"), index=True)
    availability_status: Mapped[str] = mapped_column(String(30), default="AVAILABLE")  # AVAILABLE | ON_CALL | BUSY | OFF_DUTY | UNAVAILABLE | UNKNOWN
    shift_start: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    shift_end: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    shift_type: Mapped[str] = mapped_column(String(30), default="CUSTOM")  # MORNING | AFTERNOON | NIGHT | ON_CALL | CUSTOM
    shift_status: Mapped[str] = mapped_column(String(24), default="SCHEDULED", index=True)  # SCHEDULED | ACTIVE | COMPLETED | CANCELLED
    timezone_name: Mapped[str] = mapped_column(String(64), default="UTC")
    notes: Mapped[str | None] = mapped_column(Text)
    on_call: Mapped[bool] = mapped_column(Boolean, default=False)
    last_verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    verified_by_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    created_by_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, onupdate=now)

    doctor: Mapped["Doctor"] = relationship()
    department: Mapped["HospitalDepartment | None"] = relationship()
    hospital: Mapped["Hospital"] = relationship()
    department: Mapped["HospitalDepartment | None"] = relationship(back_populates="specialist_availabilities")
    verified_by: Mapped["User | None"] = relationship(foreign_keys=[verified_by_user_id])


class Patient(Base):
    __tablename__ = "patients"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), unique=True, nullable=True)
    full_name: Mapped[str | None] = mapped_column(String(120))
    phone: Mapped[str | None] = mapped_column(String(30))
    dob: Mapped[str | None] = mapped_column(String(10))
    gender: Mapped[str | None] = mapped_column(String(20))
    blood_group: Mapped[str | None] = mapped_column(String(5))
    address: Mapped[str | None] = mapped_column(String(255))
    emergency_contacts: Mapped[list] = mapped_column(JSON, default=list)  # [{name, phone, relation}]
    known_conditions: Mapped[str | None] = mapped_column(Text)  # self-declared, shown separately from AI brief
    known_allergies: Mapped[str | None] = mapped_column(Text)
    current_medications: Mapped[str | None] = mapped_column(Text)
    consent_ai_summary: Mapped[bool] = mapped_column(Boolean, default=True)
    # Deprecated legacy column retained for migration audit only; no longer authorizes access.
    family_code: Mapped[str | None] = mapped_column(String(10), unique=True, nullable=True)

    # Prompt 03 Individual Health Identity & Dependent Authority Metadata
    profile_type: Mapped[str] = mapped_column(String(30), default="ADULT_SELF")  # ADULT_SELF | DEPENDENT | REPRESENTATIVE_MANAGED
    managed_by_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), index=True)
    authority_type: Mapped[str] = mapped_column(String(40), default="SELF_OWNED")  # SELF_OWNED | PARENT_GUARDIAN | REPRESENTATIVE_DECLARED
    authority_verification_status: Mapped[str] = mapped_column(String(30), default="SELF_ASSERTED")  # SELF_ASSERTED | UNVERIFIED_DECLARATION | DOCUMENTED_PROTOTYPE | VERIFIED
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, onupdate=now)

    user: Mapped["User | None"] = relationship(foreign_keys=[user_id])
    managed_by: Mapped["User | None"] = relationship(foreign_keys=[managed_by_user_id])

    @property
    def display_name(self) -> str:
        return (self.user.full_name if self.user else None) or self.full_name or f"Patient #{self.id}"

    @property
    def contact_phone(self) -> str | None:
        return (self.user.phone if self.user else None) or self.phone

    # Structured Clinical Facts
    clinical_facts: Mapped[list["PatientClinicalFact"]] = relationship(back_populates="patient", cascade="all, delete-orphan")


class PatientClinicalFact(Base):
    __tablename__ = "patient_clinical_facts"

    id: Mapped[int] = mapped_column(primary_key=True)
    patient_id: Mapped[int] = mapped_column(ForeignKey("patients.id", ondelete="CASCADE"), index=True)
    fact_type: Mapped[str] = mapped_column(String(50), index=True)  # CONDITION | ALLERGY | MEDICATION | SURGERY | DEVICE | RISK
    fact_code: Mapped[str | None] = mapped_column(String(80))
    fact_value: Mapped[str] = mapped_column(String(255))
    normalized_value: Mapped[str | None] = mapped_column(String(255))
    clinical_status: Mapped[str] = mapped_column(String(30), default="ACTIVE")  # ACTIVE | RESOLVED | INACTIVE | SUSPECTED
    effective_from: Mapped[str | None] = mapped_column(String(20))
    effective_to: Mapped[str | None] = mapped_column(String(20))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, onupdate=now)

    patient: Mapped["Patient"] = relationship(back_populates="clinical_facts")
    provenance_records: Mapped[list["ClinicalProvenance"]] = relationship(back_populates="clinical_fact", cascade="all, delete-orphan")


class ClinicalProvenance(Base):
    __tablename__ = "clinical_provenance"

    id: Mapped[int] = mapped_column(primary_key=True)
    clinical_fact_id: Mapped[int] = mapped_column(ForeignKey("patient_clinical_facts.id", ondelete="CASCADE"), index=True)
    source_type: Mapped[str] = mapped_column(String(40))  # PATIENT_ENTERED | FAMILY_REPORTED | OCR_EXTRACTED | HOSPITAL_IMPORTED | DOCTOR_VERIFIED | OTHER | LEGACY_IMPORT
    source_report_id: Mapped[int | None] = mapped_column(ForeignKey("medical_reports.id", ondelete="SET NULL"), index=True)
    source_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    source_reference: Mapped[str | None] = mapped_column(String(255))
    source_excerpt: Mapped[str | None] = mapped_column(Text)
    extracted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    verification_status: Mapped[str] = mapped_column(String(30), default="UNVERIFIED")  # UNVERIFIED | REVIEWED | VERIFIED | REJECTED | SUPERSEDED
    verified_by_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    verification_notes: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)

    clinical_fact: Mapped["PatientClinicalFact"] = relationship(back_populates="provenance_records")
    source_report: Mapped["MedicalReport | None"] = relationship()
    source_user: Mapped["User | None"] = relationship(foreign_keys=[source_user_id])
    verified_by: Mapped["User | None"] = relationship(foreign_keys=[verified_by_user_id])


class MedicalReport(Base):
    __tablename__ = "medical_reports"
    id: Mapped[int] = mapped_column(primary_key=True)
    patient_id: Mapped[int] = mapped_column(ForeignKey("patients.id"), index=True)
    emergency_case_id: Mapped[int | None] = mapped_column(ForeignKey("emergency_cases.id", ondelete="SET NULL"), index=True)
    patient_encounter_id: Mapped[int | None] = mapped_column(ForeignKey("patient_encounters.id", ondelete="SET NULL"), index=True)
    title: Mapped[str] = mapped_column(String(200))
    report_type: Mapped[str] = mapped_column(String(40))
    original_filename: Mapped[str | None] = mapped_column(String(255))
    storage_url: Mapped[str | None] = mapped_column(String(500))
    extracted_text: Mapped[str | None] = mapped_column(Text)
    ocr_status: Mapped[str] = mapped_column(String(30), default="ok")
    processing_status: Mapped[str] = mapped_column(String(24), default="UPLOADED", index=True)  # UPLOADED | PROCESSING | PROCESSED | FAILED | UNSUPPORTED
    extraction_method: Mapped[str | None] = mapped_column(String(40))  # TEXT_READ | PDF_TEXT | TESSERACT_OCR | DOCTR_OCR | NONE
    page_count: Mapped[int | None] = mapped_column(Integer)
    processed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    processing_error: Mapped[str | None] = mapped_column(Text)
    content_hash: Mapped[str | None] = mapped_column(String(64), index=True)
    source_version: Mapped[int] = mapped_column(Integer, default=1)
    report_date: Mapped[str | None] = mapped_column(String(10))
    uploaded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class HospitalResource(Base):
    __tablename__ = "hospital_resources"
    __table_args__ = (
        UniqueConstraint("hospital_id", "resource_type", name="uq_hospital_resource_type"),
        CheckConstraint("total >= 0", name="ck_hospital_resource_total_non_negative"),
        CheckConstraint("available >= 0", name="ck_hospital_resource_available_non_negative"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    hospital_id: Mapped[int] = mapped_column(ForeignKey("hospitals.id"), index=True)
    resource_type: Mapped[str] = mapped_column(String(30))
    total: Mapped[int] = mapped_column(Integer)
    available: Mapped[int] = mapped_column(Integer)

    # Operational status and verification additions
    department_id: Mapped[int | None] = mapped_column(ForeignKey("hospital_departments.id", ondelete="SET NULL"), index=True)
    tracking_mode: Mapped[str] = mapped_column(String(24), default="AGGREGATE_ONLY")  # AGGREGATE_ONLY | UNIT_TRACKED
    operational_status: Mapped[str] = mapped_column(String(30), default="FUNCTIONAL")  # FUNCTIONAL | LIMITED | MAINTENANCE | NON_OPERATIONAL | UNSTAFFED | UNKNOWN
    staffed_capacity: Mapped[int | None] = mapped_column(Integer)
    occupied_count: Mapped[int] = mapped_column(Integer, default=0)
    maintenance_count: Mapped[int] = mapped_column(Integer, default=0)
    cleaning_count: Mapped[int] = mapped_column(Integer, default=0)
    last_verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    verified_by_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    status_source: Mapped[str] = mapped_column(String(40), default="MANUAL")  # MANUAL | INTEGRATION | SENSOR | AUDIT
    freshness_window_minutes: Mapped[int] = mapped_column(Integer, default=60)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, onupdate=now)

    hospital: Mapped[Hospital] = relationship(back_populates="resources")
    department: Mapped["HospitalDepartment | None"] = relationship(back_populates="resources")
    status_history: Mapped[list["ResourceStatusHistory"]] = relationship(back_populates="resource", cascade="all, delete-orphan")
    reservations: Mapped[list["ResourceReservation"]] = relationship(back_populates="hospital_resource")
    verified_by: Mapped["User | None"] = relationship(foreign_keys=[verified_by_user_id])


class ResourceStatusHistory(Base):
    __tablename__ = "resource_status_history"

    id: Mapped[int] = mapped_column(primary_key=True)
    hospital_resource_id: Mapped[int | None] = mapped_column(ForeignKey("hospital_resources.id", ondelete="CASCADE"), index=True)
    physical_resource_unit_id: Mapped[int | None] = mapped_column(
        ForeignKey("physical_resource_units.id", ondelete="CASCADE"), index=True
    )
    previous_status: Mapped[str | None] = mapped_column(String(30))
    new_status: Mapped[str] = mapped_column(String(30))
    previous_staffing_status: Mapped[str | None] = mapped_column(String(20))
    new_staffing_status: Mapped[str | None] = mapped_column(String(20))
    previous_available_count: Mapped[int | None] = mapped_column(Integer)
    new_available_count: Mapped[int] = mapped_column(Integer)
    verification_source: Mapped[str] = mapped_column(String(40), default="MANUAL")
    verified_by_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    verified_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    remarks: Mapped[str | None] = mapped_column(Text)
    reason: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, index=True)

    resource: Mapped["HospitalResource | None"] = relationship(back_populates="status_history")
    physical_unit: Mapped["PhysicalResourceUnit | None"] = relationship(
        back_populates="status_history",
        foreign_keys=[physical_resource_unit_id],
    )
    verified_by: Mapped["User | None"] = relationship(foreign_keys=[verified_by_user_id])


class EmergencyCase(Base):
    __tablename__ = "emergency_cases"
    id: Mapped[int] = mapped_column(primary_key=True)
    patient_id: Mapped[int] = mapped_column(ForeignKey("patients.id"), index=True)
    hospital_id: Mapped[int | None] = mapped_column(ForeignKey("hospitals.id"), index=True)
    doctor_id: Mapped[int | None] = mapped_column(ForeignKey("doctors.id"), index=True)
    status: Mapped[str] = mapped_column(String(30), default="CREATED", index=True)
    priority: Mapped[int] = mapped_column(Integer, default=3)
    emergency_type: Mapped[str] = mapped_column(String(20))
    symptoms: Mapped[str | None] = mapped_column(Text)
    lat: Mapped[float | None] = mapped_column(Float, nullable=True)
    lng: Mapped[float | None] = mapped_column(Float, nullable=True)
    current_lat: Mapped[float | None] = mapped_column(Float)
    current_lng: Mapped[float | None] = mapped_column(Float)
    eta_minutes: Mapped[int | None] = mapped_column(Integer)
    initial_eta_minutes: Mapped[int | None] = mapped_column(Integer)
    specialty: Mapped[str | None] = mapped_column(String(80))
    ai_summary: Mapped[dict | None] = mapped_column(JSON)
    checklist: Mapped[list] = mapped_column(JSON, default=list)
    reserved_resources: Mapped[list] = mapped_column(JSON, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, onupdate=now)
    arrived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    # Prompt 03 Additive Extensions
    origin_type: Mapped[str] = mapped_column(String(40), default="PATIENT_SOS")  # PATIENT_SOS | FAMILY_ASSISTED | BYSTANDER_REPORTED | CLINIC_REFERRAL | AUTHORIZED_EMERGENCY_REFERRAL
    referral_round: Mapped[int] = mapped_column(Integer, default=1)
    case_closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    handover_status: Mapped[str] = mapped_column(String(30), default="PENDING")  # PENDING | IN_TRANSIT | ARRIVED | HANDOVER_COMPLETE | REFERRED_OUT
    handover_signed_by: Mapped[str | None] = mapped_column(String(120))

    # Prompt 08 Additive Extensions: Idempotency, Location Context & Handover Link
    idempotency_key: Mapped[str | None] = mapped_column(String(100), unique=True, index=True)
    location_source: Mapped[str] = mapped_column(String(40), default="UNAVAILABLE")  # PATIENT_DEVICE | CAREGIVER_DEVICE | MANUAL_PIN | MANUAL_ADDRESS | UNAVAILABLE
    location_accuracy_meters: Mapped[float | None] = mapped_column(Float)
    current_handover_id: Mapped[int | None] = mapped_column(ForeignKey("clinical_handovers.id", ondelete="SET NULL"), index=True)

    # Prompt 03 Additive Extensions: Initiator & Household Context
    initiated_by_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), index=True)
    household_id: Mapped[int | None] = mapped_column(ForeignKey("households.id", ondelete="SET NULL"), index=True)
    authorization_context: Mapped[str | None] = mapped_column(String(60))

    patient: Mapped[Patient] = relationship()
    initiated_by: Mapped[User | None] = relationship(foreign_keys=[initiated_by_user_id])
    hospital: Mapped[Hospital | None] = relationship()
    doctor: Mapped[Doctor | None] = relationship()

    # Referral, Incident Report & Clinical Handover Relationships
    referral_requests: Mapped[list["ReferralRequest"]] = relationship(back_populates="emergency_case", cascade="all, delete-orphan")
    incident_reports: Mapped[list["EmergencyIncidentReport"]] = relationship(back_populates="emergency_case", cascade="all, delete-orphan")
    handovers: Mapped[list["ClinicalHandover"]] = relationship(
        back_populates="emergency_case",
        cascade="all, delete-orphan",
        foreign_keys="ClinicalHandover.emergency_case_id",
    )
    current_handover: Mapped["ClinicalHandover | None"] = relationship(
        foreign_keys=[current_handover_id],
        post_update=True,
    )

    # Prompt 10 Post-Emergency Continuity Relationships
    outcomes: Mapped[list["EmergencyOutcome"]] = relationship(
        back_populates="emergency_case", cascade="all, delete-orphan", foreign_keys="EmergencyOutcome.emergency_case_id"
    )
    discharge_summaries: Mapped[list["DischargeSummary"]] = relationship(
        back_populates="emergency_case", cascade="all, delete-orphan", foreign_keys="DischargeSummary.emergency_case_id"
    )
    medication_reconciliations: Mapped[list["MedicationReconciliation"]] = relationship(
        back_populates="emergency_case", cascade="all, delete-orphan", foreign_keys="MedicationReconciliation.emergency_case_id"
    )
    follow_up_plans: Mapped[list["FollowUpPlan"]] = relationship(
        back_populates="emergency_case", cascade="all, delete-orphan", foreign_keys="FollowUpPlan.emergency_case_id"
    )


class ReferralRequest(Base):
    __tablename__ = "referral_requests"
    __table_args__ = (
        UniqueConstraint("emergency_case_id", "hospital_id", "request_round", name="uq_case_hosp_round"),
        # Enforce that only one referral per emergency case can have status = 'ACCEPTED'
        Index(
            "uq_case_single_active_accepted",
            "emergency_case_id",
            unique=True,
            sqlite_where=text("status = 'ACCEPTED'"),
            postgresql_where=text("status = 'ACCEPTED'"),
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    emergency_case_id: Mapped[int] = mapped_column(ForeignKey("emergency_cases.id", ondelete="CASCADE"), index=True)
    hospital_id: Mapped[int] = mapped_column(ForeignKey("hospitals.id", ondelete="CASCADE"), index=True)
    request_reference: Mapped[str] = mapped_column(String(60), unique=True, index=True)
    request_round: Mapped[int] = mapped_column(Integer, default=1)
    status: Mapped[str] = mapped_column(String(30), default="SENT", index=True)  # DRAFT | SENT | REVIEWING | ACCEPTED | DECLINED | CLARIFICATION_REQUIRED | EXPIRED | CANCELLED
    requested_by_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    requested_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    response_deadline: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    responded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    accepted_by_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    decline_reason_code: Mapped[str | None] = mapped_column(String(60))  # NO_BEDS | NO_SPECIALIST | DIVERT | RESOURCE_UNAVAILABLE | OTHER
    clarification_notes: Mapped[str | None] = mapped_column(Text)
    is_active_acceptance: Mapped[bool] = mapped_column(Boolean, default=False)
    requested_resource_type: Mapped[str | None] = mapped_column(String(40))
    request_origin: Mapped[str] = mapped_column(String(40), default="CLINICIAN_REFERRAL", index=True)  # PATIENT_PREARRIVAL | CAREGIVER_PREARRIVAL | CLINICIAN_REFERRAL | INTER_HOSPITAL_TRANSFER
    initiated_by_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), index=True)
    is_general_intake: Mapped[bool] = mapped_column(Boolean, default=False)
    sharing_grant_id: Mapped[int | None] = mapped_column(
        ForeignKey("emergency_information_sharing_grants.id", ondelete="SET NULL"), index=True
    )
    priority: Mapped[int | None] = mapped_column(Integer)
    notes: Mapped[str | None] = mapped_column(Text)
    idempotency_key: Mapped[str | None] = mapped_column(String(100), unique=True, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, onupdate=now)

    emergency_case: Mapped["EmergencyCase"] = relationship(back_populates="referral_requests")
    hospital: Mapped["Hospital"] = relationship()
    requested_by: Mapped["User | None"] = relationship(foreign_keys=[requested_by_user_id])
    initiated_by: Mapped["User | None"] = relationship(foreign_keys=[initiated_by_user_id])
    accepted_by: Mapped["User | None"] = relationship(foreign_keys=[accepted_by_user_id])
    sharing_grant: Mapped["EmergencyInformationSharingGrant | None"] = relationship(foreign_keys=[sharing_grant_id])
    responses: Mapped[list["ReferralResponse"]] = relationship(back_populates="referral_request", cascade="all, delete-orphan")
    reservations: Mapped[list["ResourceReservation"]] = relationship(back_populates="referral_request")


class ReferralResponse(Base):
    __tablename__ = "referral_responses"

    id: Mapped[int] = mapped_column(primary_key=True)
    referral_request_id: Mapped[int] = mapped_column(ForeignKey("referral_requests.id", ondelete="CASCADE"), index=True)
    responding_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    response_type: Mapped[str] = mapped_column(String(30))  # ACCEPT | DECLINE | REQUEST_CLARIFICATION | CLARIFICATION_PROVIDED | WITHDRAW
    response_notes: Mapped[str | None] = mapped_column(Text)
    reason_code: Mapped[str | None] = mapped_column(String(60))
    responded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)

    referral_request: Mapped["ReferralRequest"] = relationship(back_populates="responses")
    responding_user: Mapped["User | None"] = relationship(foreign_keys=[responding_user_id])


class ResourceReservation(Base):
    __tablename__ = "resource_reservations"
    __table_args__ = (
        CheckConstraint("quantity > 0", name="ck_reservation_positive_quantity"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    referral_request_id: Mapped[int] = mapped_column(ForeignKey("referral_requests.id", ondelete="CASCADE"), index=True)
    hospital_resource_id: Mapped[int] = mapped_column(ForeignKey("hospital_resources.id", ondelete="CASCADE"), index=True)
    quantity: Mapped[int] = mapped_column(Integer, default=1)
    reservation_status: Mapped[str] = mapped_column(String(30), default="HELD")  # HELD | CONFIRMED | RELEASED | EXPIRED | CONSUMED
    held_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    confirmed_by_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    released_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    release_reason: Mapped[str | None] = mapped_column(String(120))
    idempotency_key: Mapped[str] = mapped_column(String(100), unique=True, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, onupdate=now)

    referral_request: Mapped["ReferralRequest"] = relationship(back_populates="reservations")
    hospital_resource: Mapped["HospitalResource"] = relationship(back_populates="reservations")
    confirmed_by: Mapped["User | None"] = relationship(foreign_keys=[confirmed_by_user_id])


class EmergencyIncidentReport(Base):
    __tablename__ = "emergency_incident_reports"

    id: Mapped[int] = mapped_column(primary_key=True)
    emergency_case_id: Mapped[int] = mapped_column(ForeignKey("emergency_cases.id", ondelete="CASCADE"), index=True)
    reporter_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    reporter_type: Mapped[str] = mapped_column(String(30), default="PATIENT")  # PATIENT | FAMILY | BYSTANDER | AMBULANCE | DISPATCHER | HOSPITAL_STAFF | OTHER
    report_type: Mapped[str] = mapped_column(String(30), default="TEXT")  # TEXT | VOICE_TRANSCRIPTION | VITALS | OBSERVATION | OTHER
    reported_text: Mapped[str] = mapped_column(Text)
    observed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    location_latitude: Mapped[float | None] = mapped_column(Float)
    location_longitude: Mapped[float | None] = mapped_column(Float)
    verification_status: Mapped[str] = mapped_column(String(30), default="UNVERIFIED")  # UNVERIFIED | REVIEWED | CLINICIAN_CONFIRMED | REJECTED
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)

    # Prompt 08 Extensions: Versioning/corrections, Idempotency, Audio & Provenance
    parent_report_id: Mapped[int | None] = mapped_column(ForeignKey("emergency_incident_reports.id", ondelete="SET NULL"), index=True)
    idempotency_key: Mapped[str | None] = mapped_column(String(100), unique=True, index=True)
    reporter_role: Mapped[str | None] = mapped_column(String(40))
    audio_storage_url: Mapped[str | None] = mapped_column(String(500))
    audio_mime_type: Mapped[str | None] = mapped_column(String(80))
    audio_duration_seconds: Mapped[float | None] = mapped_column(Float)
    transcribed_text: Mapped[str | None] = mapped_column(Text)
    transcription_status: Mapped[str] = mapped_column(String(30), default="NONE")  # NONE | PENDING | TRANSCRIBED | MANUAL_ENTERED | UNAVAILABLE
    transcription_provenance: Mapped[str | None] = mapped_column(String(40))  # NONE | DEVICE_ASR | SERVER_TRANSCRIPTION | MANUAL_USER_ENTERED | UNAVAILABLE
    location_accuracy_meters: Mapped[float | None] = mapped_column(Float)

    emergency_case: Mapped["EmergencyCase"] = relationship(back_populates="incident_reports")
    reporter_user: Mapped["User | None"] = relationship(foreign_keys=[reporter_user_id])
    parent_report: Mapped["EmergencyIncidentReport | None"] = relationship(remote_side=[id])


class ClinicalHandover(Base):
    __tablename__ = "clinical_handovers"
    __table_args__ = (
        UniqueConstraint("emergency_case_id", "version", name="uq_case_handover_version"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    emergency_case_id: Mapped[int] = mapped_column(ForeignKey("emergency_cases.id", ondelete="CASCADE"), index=True)
    version: Mapped[int] = mapped_column(Integer, default=1)
    status: Mapped[str] = mapped_column(String(30), default="PENDING_REVIEW", index=True)  # DRAFT | GENERATED | PENDING_REVIEW | APPROVED | SUPERSEDED | REJECTED
    handover_data: Mapped[dict] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    approved_by_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    approval_notes: Mapped[str | None] = mapped_column(Text)
    rejection_reason: Mapped[str | None] = mapped_column(Text)
    is_current_approved: Mapped[bool] = mapped_column(Boolean, default=False)

    emergency_case: Mapped["EmergencyCase"] = relationship(
        back_populates="handovers",
        foreign_keys=[emergency_case_id],
    )
    approved_by: Mapped["User | None"] = relationship(foreign_keys=[approved_by_user_id])
    acknowledgements: Mapped[list["HandoverAcknowledgement"]] = relationship(back_populates="handover", cascade="all, delete-orphan")


class HandoverAcknowledgement(Base):
    __tablename__ = "handover_acknowledgements"

    id: Mapped[int] = mapped_column(primary_key=True)
    emergency_case_id: Mapped[int] = mapped_column(ForeignKey("emergency_cases.id", ondelete="CASCADE"), index=True)
    hospital_id: Mapped[int] = mapped_column(ForeignKey("hospitals.id", ondelete="CASCADE"), index=True)
    handover_id: Mapped[int] = mapped_column(ForeignKey("clinical_handovers.id", ondelete="CASCADE"), index=True)
    acknowledged_by_user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    acknowledged_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    status: Mapped[str] = mapped_column(String(30), default="ACKNOWLEDGED")
    operational_remarks: Mapped[str | None] = mapped_column(Text)

    emergency_case: Mapped["EmergencyCase"] = relationship()
    hospital: Mapped["Hospital"] = relationship()
    handover: Mapped["ClinicalHandover"] = relationship(back_populates="acknowledgements")
    acknowledged_by: Mapped["User"] = relationship(foreign_keys=[acknowledged_by_user_id])


class Notification(Base):
    __tablename__ = "notifications"
    __table_args__ = (
        Index(
            "uq_notifications_dedupe_key",
            "dedupe_key",
            unique=True,
            sqlite_where=text("dedupe_key IS NOT NULL"),
            postgresql_where=text("dedupe_key IS NOT NULL"),
        ),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    case_id: Mapped[int | None] = mapped_column(ForeignKey("emergency_cases.id"))
    patient_id: Mapped[int | None] = mapped_column(ForeignKey("patients.id", ondelete="SET NULL"), index=True)
    entity_type: Mapped[str | None] = mapped_column(String(40))
    entity_id: Mapped[int | None] = mapped_column(Integer)
    dedupe_key: Mapped[str | None] = mapped_column(String(160))
    title: Mapped[str] = mapped_column(String(160))
    message: Mapped[str] = mapped_column(Text)
    channel: Mapped[str] = mapped_column(String(20), default="dashboard")  # dashboard | browser
    is_read: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class ActivityLog(Base):
    __tablename__ = "activity_logs"
    id: Mapped[int] = mapped_column(primary_key=True)
    case_id: Mapped[int] = mapped_column(ForeignKey("emergency_cases.id"), index=True)
    event: Mapped[str] = mapped_column(String(60))
    detail: Mapped[str] = mapped_column(Text)
    actor: Mapped[str] = mapped_column(String(60), default="system")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


# ==============================================================================
# Prompt 10: Post-Emergency Continuity, Outcomes, Discharges & Longitudinal Follow-Up
# ==============================================================================

class EmergencyOutcome(Base):
    __tablename__ = "emergency_outcomes"

    id: Mapped[int] = mapped_column(primary_key=True)
    emergency_case_id: Mapped[int] = mapped_column(ForeignKey("emergency_cases.id", ondelete="CASCADE"), index=True)
    encounter_id: Mapped[int | None] = mapped_column(ForeignKey("patient_encounters.id", ondelete="SET NULL"), index=True)
    patient_id: Mapped[int] = mapped_column(ForeignKey("patients.id", ondelete="CASCADE"), index=True)
    hospital_id: Mapped[int] = mapped_column(ForeignKey("hospitals.id", ondelete="CASCADE"), index=True)
    disposition: Mapped[str] = mapped_column(String(40), index=True)  # DISCHARGED | ADMITTED | TRANSFERRED | OBSERVATION | DECEASED | LEFT_AGAINST_ADVICE | OTHER
    disposition_notes: Mapped[str | None] = mapped_column(Text)
    admitted_department: Mapped[str | None] = mapped_column(String(120))
    transferred_to_facility: Mapped[str | None] = mapped_column(String(160))
    outcome_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    verification_status: Mapped[str] = mapped_column(String(30), default="UNVERIFIED", index=True)  # UNVERIFIED | REVIEWED | CLINICIAN_VERIFIED | AMENDED | SUPERSEDED
    recorded_by_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    verified_by_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    version: Mapped[int] = mapped_column(Integer, default=1)
    parent_outcome_id: Mapped[int | None] = mapped_column(ForeignKey("emergency_outcomes.id", ondelete="SET NULL"), index=True)
    amendment_reason: Mapped[str | None] = mapped_column(Text)
    source_references: Mapped[list | None] = mapped_column(JSON, default=list)
    idempotency_key: Mapped[str | None] = mapped_column(String(80), unique=True, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, onupdate=now)

    emergency_case: Mapped["EmergencyCase"] = relationship(back_populates="outcomes")
    encounter: Mapped["PatientEncounter | None"] = relationship()
    patient: Mapped["Patient"] = relationship()
    hospital: Mapped["Hospital"] = relationship()
    recorded_by: Mapped["User | None"] = relationship(foreign_keys=[recorded_by_user_id])
    verified_by: Mapped["User | None"] = relationship(foreign_keys=[verified_by_user_id])
    parent_outcome: Mapped["EmergencyOutcome | None"] = relationship(remote_side=[id])


class DischargeSummary(Base):
    __tablename__ = "discharge_summaries"
    __table_args__ = (
        UniqueConstraint("emergency_case_id", "version", name="uq_case_discharge_version"),
        Index(
            "uq_case_current_approved_discharge",
            "emergency_case_id",
            unique=True,
            sqlite_where=text("is_current_approved = 1"),
            postgresql_where=text("is_current_approved = true"),
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    emergency_case_id: Mapped[int] = mapped_column(ForeignKey("emergency_cases.id", ondelete="CASCADE"), index=True)
    encounter_id: Mapped[int | None] = mapped_column(ForeignKey("patient_encounters.id", ondelete="SET NULL"), index=True)
    patient_id: Mapped[int] = mapped_column(ForeignKey("patients.id", ondelete="CASCADE"), index=True)
    hospital_id: Mapped[int] = mapped_column(ForeignKey("hospitals.id", ondelete="CASCADE"), index=True)
    source_report_id: Mapped[int | None] = mapped_column(ForeignKey("medical_reports.id", ondelete="SET NULL"), index=True)
    source_ai_draft_id: Mapped[int | None] = mapped_column(ForeignKey("ai_context_drafts.id", ondelete="SET NULL"), index=True)
    generation_mode: Mapped[str | None] = mapped_column(String(32))
    source_version_snapshot: Mapped[dict | None] = mapped_column(JSON)
    version: Mapped[int] = mapped_column(Integer, default=1)
    status: Mapped[str] = mapped_column(String(30), default="DRAFT", index=True)  # DRAFT | PENDING_REVIEW | APPROVED | REJECTED | SUPERSEDED | AMENDED
    admission_date: Mapped[str | None] = mapped_column(String(30))
    discharge_date: Mapped[str | None] = mapped_column(String(30))
    primary_diagnosis: Mapped[str | None] = mapped_column(String(255))
    secondary_diagnoses: Mapped[list | None] = mapped_column(JSON, default=list)
    procedures_performed: Mapped[list | None] = mapped_column(JSON, default=list)
    clinical_course: Mapped[str | None] = mapped_column(Text)
    discharge_condition: Mapped[str | None] = mapped_column(String(80))  # STABLE | AMBULATORY | CRITICAL | TRANSFERRED | IMPROVED
    precautions: Mapped[list | None] = mapped_column(JSON, default=list)
    summary_data: Mapped[dict] = mapped_column(JSON)
    author_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    approved_by_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    approval_notes: Mapped[str | None] = mapped_column(Text)
    rejection_reason: Mapped[str | None] = mapped_column(Text)
    amendment_reason: Mapped[str | None] = mapped_column(Text)
    parent_summary_id: Mapped[int | None] = mapped_column(ForeignKey("discharge_summaries.id", ondelete="SET NULL"), index=True)
    is_current_approved: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, onupdate=now)

    emergency_case: Mapped["EmergencyCase"] = relationship(back_populates="discharge_summaries")
    encounter: Mapped["PatientEncounter | None"] = relationship()
    patient: Mapped["Patient"] = relationship()
    hospital: Mapped["Hospital"] = relationship()
    source_report: Mapped["MedicalReport | None"] = relationship()
    author_user: Mapped["User | None"] = relationship(foreign_keys=[author_user_id])
    approved_by: Mapped[User | None] = relationship(foreign_keys=[approved_by_user_id])
    parent_summary: Mapped["DischargeSummary | None"] = relationship(remote_side=[id])


class MedicationReconciliation(Base):
    __tablename__ = "medication_reconciliations"

    id: Mapped[int] = mapped_column(primary_key=True)
    emergency_case_id: Mapped[int] = mapped_column(ForeignKey("emergency_cases.id", ondelete="CASCADE"), index=True)
    encounter_id: Mapped[int | None] = mapped_column(ForeignKey("patient_encounters.id", ondelete="SET NULL"), index=True)
    patient_id: Mapped[int] = mapped_column(ForeignKey("patients.id", ondelete="CASCADE"), index=True)
    hospital_id: Mapped[int] = mapped_column(ForeignKey("hospitals.id", ondelete="CASCADE"), index=True)
    discharge_summary_id: Mapped[int | None] = mapped_column(ForeignKey("discharge_summaries.id", ondelete="SET NULL"), index=True)
    previous_prescription_id: Mapped[int | None] = mapped_column(ForeignKey("prescription_records.id", ondelete="SET NULL"), index=True)
    previous_fact_id: Mapped[int | None] = mapped_column(ForeignKey("patient_clinical_facts.id", ondelete="SET NULL"), index=True)
    promoted_prescription_id: Mapped[int | None] = mapped_column(ForeignKey("prescription_records.id", ondelete="SET NULL"), index=True)
    supersedes_reconciliation_id: Mapped[int | None] = mapped_column(ForeignKey("medication_reconciliations.id", ondelete="SET NULL"), index=True)
    medication_name: Mapped[str] = mapped_column(String(160))
    dosage: Mapped[str | None] = mapped_column(String(80))
    route: Mapped[str | None] = mapped_column(String(40))  # ORAL | IV | IM | SUBCUTANEOUS | INHALATION | TOPICAL | OTHER
    frequency: Mapped[str | None] = mapped_column(String(80))  # ONCE_DAILY | TWICE_DAILY | THRICE_DAILY | AS_NEEDED | CONTINUOUS
    reconciliation_status: Mapped[str] = mapped_column(String(30))  # CONTINUE | START | STOP | CHANGE | NOT_RECONCILED
    source_type: Mapped[str] = mapped_column(String(40))  # PATIENT_REPORTED | HISTORICAL_RECORD | DISCHARGE_ORDER | CLINICIAN_ENTERED | OCR_EXTRACTED
    clinical_reason: Mapped[str | None] = mapped_column(Text)
    effective_date: Mapped[str | None] = mapped_column(String(30))
    ambiguous_match_flagged: Mapped[bool] = mapped_column(Boolean, default=False)
    verification_status: Mapped[str] = mapped_column(String(30), default="UNVERIFIED")  # UNVERIFIED | REVIEWED | CLINICIAN_VERIFIED | REJECTED
    verification_notes: Mapped[str | None] = mapped_column(Text)
    verified_by_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    promoted_fact_id: Mapped[int | None] = mapped_column(ForeignKey("patient_clinical_facts.id", ondelete="SET NULL"), index=True)
    idempotency_key: Mapped[str | None] = mapped_column(String(80), unique=True, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, onupdate=now)

    emergency_case: Mapped["EmergencyCase"] = relationship(back_populates="medication_reconciliations")
    encounter: Mapped["PatientEncounter | None"] = relationship()
    patient: Mapped["Patient"] = relationship()
    hospital: Mapped["Hospital"] = relationship()
    discharge_summary: Mapped["DischargeSummary | None"] = relationship()
    verified_by: Mapped["User | None"] = relationship(foreign_keys=[verified_by_user_id])
    promoted_fact: Mapped["PatientClinicalFact | None"] = relationship(foreign_keys=[promoted_fact_id])
    previous_fact: Mapped["PatientClinicalFact | None"] = relationship(foreign_keys=[previous_fact_id])
    previous_prescription: Mapped["PrescriptionRecord | None"] = relationship(foreign_keys=[previous_prescription_id])
    promoted_prescription: Mapped["PrescriptionRecord | None"] = relationship(foreign_keys=[promoted_prescription_id])
    supersedes_reconciliation: Mapped["MedicationReconciliation | None"] = relationship(remote_side=[id])


class FollowUpPlan(Base):
    __tablename__ = "follow_up_plans"

    id: Mapped[int] = mapped_column(primary_key=True)
    emergency_case_id: Mapped[int] = mapped_column(ForeignKey("emergency_cases.id", ondelete="CASCADE"), index=True)
    encounter_id: Mapped[int | None] = mapped_column(ForeignKey("patient_encounters.id", ondelete="SET NULL"), index=True)
    patient_id: Mapped[int] = mapped_column(ForeignKey("patients.id", ondelete="CASCADE"), index=True)
    hospital_id: Mapped[int] = mapped_column(ForeignKey("hospitals.id", ondelete="CASCADE"), index=True)
    discharge_summary_id: Mapped[int | None] = mapped_column(ForeignKey("discharge_summaries.id", ondelete="SET NULL"), index=True)
    department_id: Mapped[int | None] = mapped_column(ForeignKey("hospital_departments.id", ondelete="SET NULL"), index=True)
    specialty: Mapped[str] = mapped_column(String(80))
    provider_name: Mapped[str | None] = mapped_column(String(160))
    timeframe_text: Mapped[str | None] = mapped_column(String(120))
    scheduled_date: Mapped[str | None] = mapped_column(String(40))
    instructions: Mapped[str] = mapped_column(Text)
    coordinating_party: Mapped[str] = mapped_column(String(30), default="SHARED")  # HOSPITAL | FAMILY | SHARED
    source_references: Mapped[list | None] = mapped_column(JSON, default=list)
    status: Mapped[str] = mapped_column(String(30), default="PLANNED", index=True)  # PLANNED | APPOINTMENT_REQUESTED | SCHEDULED | COMPLETED | CANCELLED | MISSED | RESCHEDULED
    created_by_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    verified_by_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    completion_notes: Mapped[str | None] = mapped_column(Text)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, onupdate=now)

    emergency_case: Mapped["EmergencyCase"] = relationship(back_populates="follow_up_plans")
    encounter: Mapped["PatientEncounter | None"] = relationship()
    patient: Mapped["Patient"] = relationship()
    hospital: Mapped["Hospital"] = relationship()
    department: Mapped["HospitalDepartment | None"] = relationship()
    discharge_summary: Mapped["DischargeSummary | None"] = relationship()
    created_by: Mapped["User | None"] = relationship(foreign_keys=[created_by_user_id])
    verified_by: Mapped["User | None"] = relationship(foreign_keys=[verified_by_user_id])


# ==============================================================================
# Development Series 2.0 — Prompt 03: Household Architecture, Health Identity &
# Granular Caregiver Access Control
# ==============================================================================

class Household(Base):
    __tablename__ = "households"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    created_by_user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    status: Mapped[str] = mapped_column(String(20), default="ACTIVE", index=True)  # ACTIVE | ARCHIVED
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, onupdate=now)
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    created_by: Mapped["User"] = relationship(foreign_keys=[created_by_user_id])
    account_memberships: Mapped[list["HouseholdAccountMembership"]] = relationship(
        back_populates="household", cascade="all, delete-orphan"
    )
    members: Mapped[list["HouseholdMember"]] = relationship(
        back_populates="household", cascade="all, delete-orphan"
    )
    invitations: Mapped[list["HouseholdInvitation"]] = relationship(
        back_populates="household", cascade="all, delete-orphan"
    )


class HouseholdAccountMembership(Base):
    """Connects a registered User account to a Household workspace (OWNER | MEMBER).
    Workspace membership NEVER implies permission to read members' confidential medical records."""
    __tablename__ = "household_account_memberships"
    __table_args__ = (
        Index(
            "uq_household_active_account",
            "household_id",
            "user_id",
            unique=True,
            sqlite_where=text("status = 'ACTIVE'"),
            postgresql_where=text("status = 'ACTIVE'"),
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    household_id: Mapped[int] = mapped_column(ForeignKey("households.id", ondelete="CASCADE"), index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    household_role: Mapped[str] = mapped_column(String(20), default="MEMBER")  # OWNER | MEMBER
    status: Mapped[str] = mapped_column(String(20), default="ACTIVE", index=True)  # ACTIVE | LEFT | REMOVED
    joined_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    removed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, onupdate=now)

    household: Mapped["Household"] = relationship(back_populates="account_memberships")
    user: Mapped["User"] = relationship()


class HouseholdMember(Base):
    """Connects a Household with an individual canonical Patient health identity."""
    __tablename__ = "household_members"
    __table_args__ = (
        Index(
            "uq_household_active_patient_member",
            "household_id",
            "patient_id",
            unique=True,
            sqlite_where=text("membership_status = 'ACTIVE'"),
            postgresql_where=text("membership_status = 'ACTIVE'"),
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    household_id: Mapped[int] = mapped_column(ForeignKey("households.id", ondelete="CASCADE"), index=True)
    patient_id: Mapped[int] = mapped_column(ForeignKey("patients.id", ondelete="CASCADE"), index=True)
    relationship_label: Mapped[str] = mapped_column(String(40), default="OTHER")  # SELF | SPOUSE | PARENT | CHILD | SIBLING | GRANDPARENT | GUARDIAN | OTHER
    membership_type: Mapped[str] = mapped_column(String(30), default="SELF_MANAGED")  # SELF_MANAGED | DEPENDENT_MANAGED
    membership_status: Mapped[str] = mapped_column(String(20), default="ACTIVE", index=True)  # ACTIVE | REMOVED
    invited_by_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    joined_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    removed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)

    household: Mapped["Household"] = relationship(back_populates="members")
    patient: Mapped["Patient"] = relationship()
    invited_by: Mapped["User | None"] = relationship(foreign_keys=[invited_by_user_id])


class HouseholdInvitation(Base):
    """Consent-based household invitation using single-use expiring SHA-256 token hashes."""
    __tablename__ = "household_invitations"

    id: Mapped[int] = mapped_column(primary_key=True)
    household_id: Mapped[int] = mapped_column(ForeignKey("households.id", ondelete="CASCADE"), index=True)
    invited_email: Mapped[str] = mapped_column(String(255), index=True)
    intended_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), index=True)
    token_hash: Mapped[str] = mapped_column(String(128), unique=True, index=True)
    invited_by_user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    intended_membership_role: Mapped[str] = mapped_column(String(20), default="MEMBER")  # OWNER | MEMBER
    relationship_label: Mapped[str] = mapped_column(String(40), default="OTHER")
    status: Mapped[str] = mapped_column(String(20), default="PENDING", index=True)  # PENDING | ACCEPTED | EXPIRED | REVOKED | DECLINED
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    accepted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    declined_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)

    household: Mapped["Household"] = relationship(back_populates="invitations")
    intended_user: Mapped["User | None"] = relationship(foreign_keys=[intended_user_id])
    invited_by: Mapped["User"] = relationship(foreign_keys=[invited_by_user_id])


class CaregiverRelationship(Base):
    """Represents a caregiving or representative relationship with an individual Patient profile.
    Does not grant medical access on its own without explicit PatientAccessGrant scopes."""
    __tablename__ = "caregiver_relationships"
    __table_args__ = (
        Index(
            "uq_patient_caregiver_active_rel",
            "patient_id",
            "caregiver_user_id",
            unique=True,
            sqlite_where=text("status = 'ACTIVE'"),
            postgresql_where=text("status = 'ACTIVE'"),
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    patient_id: Mapped[int] = mapped_column(ForeignKey("patients.id", ondelete="CASCADE"), index=True)
    caregiver_user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    relationship_type: Mapped[str] = mapped_column(String(40), default="CAREGIVER")  # SELF | PARENT | CHILD | SPOUSE | SIBLING | CAREGIVER | GUARDIAN | OTHER
    status: Mapped[str] = mapped_column(String(20), default="PENDING", index=True)  # PENDING | ACTIVE | REJECTED | REVOKED
    authority_type: Mapped[str] = mapped_column(String(40), default="PATIENT_DELEGATED")  # SELF_AUTHORIZED | PATIENT_DELEGATED | REPRESENTATIVE_MANAGED
    requested_by_user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    accepted_by_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    requested_scopes: Mapped[list] = mapped_column(JSON, default=list)
    request_notes: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    patient: Mapped["Patient"] = relationship()
    caregiver_user: Mapped["User"] = relationship(foreign_keys=[caregiver_user_id])
    requested_by: Mapped["User"] = relationship(foreign_keys=[requested_by_user_id])
    accepted_by: Mapped["User | None"] = relationship(foreign_keys=[accepted_by_user_id])


class PatientAccessGrant(Base):
    """Explicit, scoped, expirable, revocable authorization on an individual Patient health identity."""
    __tablename__ = "patient_access_grants"
    __table_args__ = (
        Index(
            "uq_patient_grantee_active_scope",
            "patient_id",
            "grantee_user_id",
            "scope",
            unique=True,
            sqlite_where=text("status = 'ACTIVE'"),
            postgresql_where=text("status = 'ACTIVE'"),
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    patient_id: Mapped[int] = mapped_column(ForeignKey("patients.id", ondelete="CASCADE"), index=True)
    grantee_user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    caregiver_relationship_id: Mapped[int | None] = mapped_column(ForeignKey("caregiver_relationships.id", ondelete="SET NULL"), index=True)
    granted_by_user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    scope: Mapped[str] = mapped_column(String(50), index=True)
    status: Mapped[str] = mapped_column(String(20), default="ACTIVE", index=True)  # ACTIVE | REVOKED | EXPIRED
    valid_from: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    valid_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revoked_by_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    revocation_reason: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, onupdate=now)

    patient: Mapped["Patient"] = relationship()
    grantee_user: Mapped["User"] = relationship(foreign_keys=[grantee_user_id])
    granted_by: Mapped["User"] = relationship(foreign_keys=[granted_by_user_id])
    caregiver_relationship: Mapped["CaregiverRelationship | None"] = relationship()


class ConsentRecord(Base):
    """Immutable append-only consent & revocation event log for individual health identity delegation."""
    __tablename__ = "consent_records"

    id: Mapped[int] = mapped_column(primary_key=True)
    patient_id: Mapped[int] = mapped_column(ForeignKey("patients.id", ondelete="CASCADE"), index=True)
    actor_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), index=True)
    grantee_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), index=True)
    access_grant_id: Mapped[int | None] = mapped_column(ForeignKey("patient_access_grants.id", ondelete="SET NULL"), index=True)
    consent_type: Mapped[str] = mapped_column(String(50), index=True)
    consent_version: Mapped[str] = mapped_column(String(20), default="1.0")
    action: Mapped[str] = mapped_column(String(30), index=True)  # REQUESTED | GRANTED | MODIFIED | REJECTED | REVOKED | EXPIRED | ACKNOWLEDGED
    recorded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, index=True)
    purpose: Mapped[str | None] = mapped_column(String(160))
    notes: Mapped[str | None] = mapped_column(Text)

    patient: Mapped["Patient"] = relationship()
    actor_user: Mapped["User | None"] = relationship(foreign_keys=[actor_user_id])
    grantee_user: Mapped["User | None"] = relationship(foreign_keys=[grantee_user_id])


class AccessAuditEvent(Base):
    """Security audit log for household membership, invitation, caregiver, and access enforcement events.
    Never stores PHI payloads or plaintext invitation tokens."""
    __tablename__ = "access_audit_events"

    id: Mapped[int] = mapped_column(primary_key=True)
    actor_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), index=True)
    patient_id: Mapped[int | None] = mapped_column(ForeignKey("patients.id", ondelete="SET NULL"), index=True)
    household_id: Mapped[int | None] = mapped_column(ForeignKey("households.id", ondelete="SET NULL"), index=True)
    action: Mapped[str] = mapped_column(String(60), index=True)
    permission_scope: Mapped[str | None] = mapped_column(String(50))
    outcome: Mapped[str] = mapped_column(String(20), default="ALLOWED")  # ALLOWED | DENIED | REVOKED | RECORDED
    entity_type: Mapped[str | None] = mapped_column(String(50))
    entity_id: Mapped[int | None] = mapped_column(Integer)
    detail: Mapped[str | None] = mapped_column(String(255))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, index=True)


class EmergencyCaseAccessGrant(Base):
    """Explicit, revocable, expiring case-level coordination grant for pre-hospital clinicians
    when an emergency case is not yet accepted by a receiving hospital."""
    __tablename__ = "emergency_case_access_grants"
    __table_args__ = (
        Index(
            "uq_case_doctor_active_grant",
            "emergency_case_id",
            "doctor_user_id",
            unique=True,
            sqlite_where=text("status = 'ACTIVE'"),
            postgresql_where=text("status = 'ACTIVE'"),
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    emergency_case_id: Mapped[int] = mapped_column(ForeignKey("emergency_cases.id", ondelete="CASCADE"), index=True)
    doctor_user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    granted_by_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    purpose: Mapped[str] = mapped_column(String(80), default="PRE_HOSPITAL_COORDINATION")
    status: Mapped[str] = mapped_column(String(20), default="ACTIVE", index=True)  # ACTIVE | REVOKED | EXPIRED
    valid_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)

    emergency_case: Mapped["EmergencyCase"] = relationship()
    doctor_user: Mapped["User"] = relationship(foreign_keys=[doctor_user_id])
    granted_by: Mapped["User | None"] = relationship(foreign_keys=[granted_by_user_id])


# ==============================================================================
# Development Series 2.0 — Prompt 04: Personalized Family Workspace,
# Prescriptions, Medication Reminders, Care Notes, Care Tasks & Appointments
# ==============================================================================

class PrescriptionRecord(Base):
    """Documents an existing personal prescription or clinician-verified medication reference.
    Patient/caregiver entries remain strictly UNVERIFIED unless promoted from a clinician workflow."""
    __tablename__ = "prescription_records"

    id: Mapped[int] = mapped_column(primary_key=True)
    patient_id: Mapped[int] = mapped_column(ForeignKey("patients.id", ondelete="CASCADE"), index=True)
    source_report_id: Mapped[int | None] = mapped_column(ForeignKey("medical_reports.id", ondelete="SET NULL"), index=True)
    medication_reconciliation_id: Mapped[int | None] = mapped_column(
        ForeignKey("medication_reconciliations.id", ondelete="SET NULL"), index=True
    )
    medication_clinical_fact_id: Mapped[int | None] = mapped_column(
        ForeignKey("patient_clinical_facts.id", ondelete="SET NULL"), index=True
    )
    recorded_by_user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    medication_name: Mapped[str] = mapped_column(String(160))
    dosage: Mapped[str | None] = mapped_column(String(80))
    frequency: Mapped[str | None] = mapped_column(String(80))
    route: Mapped[str | None] = mapped_column(String(40))
    instructions: Mapped[str | None] = mapped_column(Text)
    prescribing_clinician_name: Mapped[str | None] = mapped_column(String(120))
    prescription_date: Mapped[str | None] = mapped_column(String(30))
    source_type: Mapped[str] = mapped_column(String(40), default="PATIENT_REPORTED", index=True)
    verification_status: Mapped[str] = mapped_column(String(30), default="UNVERIFIED", index=True)  # UNVERIFIED | CLINICIAN_VERIFIED
    status: Mapped[str] = mapped_column(String(20), default="ACTIVE", index=True)  # ACTIVE | STOPPED | REPLACED | ARCHIVED
    review_required: Mapped[bool] = mapped_column(Boolean, default=False)
    notes: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, onupdate=now)
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    patient: Mapped["Patient"] = relationship()
    source_report: Mapped["MedicalReport | None"] = relationship()
    medication_reconciliation: Mapped["MedicationReconciliation | None"] = relationship(
        foreign_keys=[medication_reconciliation_id]
    )
    medication_clinical_fact: Mapped["PatientClinicalFact | None"] = relationship()
    recorded_by: Mapped["User"] = relationship(foreign_keys=[recorded_by_user_id])


class MedicationReminderSchedule(Base):
    """Durable database-backed reminder rule for documented existing medications."""
    __tablename__ = "medication_reminder_schedules"

    id: Mapped[int] = mapped_column(primary_key=True)
    patient_id: Mapped[int] = mapped_column(ForeignKey("patients.id", ondelete="CASCADE"), index=True)
    prescription_record_id: Mapped[int | None] = mapped_column(
        ForeignKey("prescription_records.id", ondelete="SET NULL"), index=True
    )
    medication_clinical_fact_id: Mapped[int | None] = mapped_column(
        ForeignKey("patient_clinical_facts.id", ondelete="SET NULL"), index=True
    )
    medication_name: Mapped[str] = mapped_column(String(160))
    display_instructions: Mapped[str | None] = mapped_column(Text)
    scheduled_local_time: Mapped[str] = mapped_column(String(10), default="08:00")
    reminder_times: Mapped[list] = mapped_column(JSON, default=list)  # list of HH:MM strings
    timezone: Mapped[str] = mapped_column(String(64), default="UTC")
    recurrence_type: Mapped[str] = mapped_column(String(20), default="DAILY")  # ONCE | DAILY | WEEKDAYS
    recurrence_days: Mapped[list | None] = mapped_column(JSON)  # ints 0..6 (Mon..Sun) for WEEKDAYS
    start_date: Mapped[str] = mapped_column(String(10))  # YYYY-MM-DD
    end_date: Mapped[str | None] = mapped_column(String(10))
    status: Mapped[str] = mapped_column(String(20), default="ACTIVE", index=True)  # ACTIVE | PAUSED | CANCELLED | COMPLETED
    review_flagged: Mapped[bool] = mapped_column(Boolean, default=False)
    review_reason: Mapped[str | None] = mapped_column(String(255))
    effective_date: Mapped[str | None] = mapped_column(String(30))
    sync_notice: Mapped[str | None] = mapped_column(Text)
    source_reconciliation_id: Mapped[int | None] = mapped_column(
        ForeignKey("medication_reconciliations.id", ondelete="SET NULL"), index=True
    )
    created_by_user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, onupdate=now)

    patient: Mapped["Patient"] = relationship()
    prescription_record: Mapped["PrescriptionRecord | None"] = relationship()
    medication_clinical_fact: Mapped["PatientClinicalFact | None"] = relationship()
    created_by: Mapped["User"] = relationship(foreign_keys=[created_by_user_id])
    occurrences: Mapped[list["MedicationReminderOccurrence"]] = relationship(
        back_populates="schedule", cascade="all, delete-orphan"
    )


class MedicationReminderOccurrence(Base):
    """Individual UTC-anchored reminder occurrence with uniqueness guard preventing duplicates."""
    __tablename__ = "medication_reminder_occurrences"
    __table_args__ = (
        UniqueConstraint("schedule_id", "due_at", name="uq_reminder_schedule_due_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    schedule_id: Mapped[int] = mapped_column(
        ForeignKey("medication_reminder_schedules.id", ondelete="CASCADE"), index=True
    )
    patient_id: Mapped[int] = mapped_column(ForeignKey("patients.id", ondelete="CASCADE"), index=True)
    due_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    local_date: Mapped[str] = mapped_column(String(10))
    local_time: Mapped[str] = mapped_column(String(10))
    status: Mapped[str] = mapped_column(String(20), default="SCHEDULED", index=True)  # SCHEDULED | DUE | ACKNOWLEDGED | SKIPPED | MISSED | CANCELLED
    acknowledgement_type: Mapped[str | None] = mapped_column(String(30))  # DISMISSED | TAKEN_REPORTED
    notified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    acknowledged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    acknowledged_by_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    notes: Mapped[str | None] = mapped_column(String(255))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)

    schedule: Mapped["MedicationReminderSchedule"] = relationship(back_populates="occurrences")
    patient: Mapped["Patient"] = relationship()
    acknowledged_by: Mapped["User | None"] = relationship(foreign_keys=[acknowledged_by_user_id])


class CareNote(Base):
    """Attributed personal caregiver observation or preparation note (never a clinician diagnosis)."""
    __tablename__ = "care_notes"

    id: Mapped[int] = mapped_column(primary_key=True)
    patient_id: Mapped[int] = mapped_column(ForeignKey("patients.id", ondelete="CASCADE"), index=True)
    household_id: Mapped[int | None] = mapped_column(ForeignKey("households.id", ondelete="SET NULL"), index=True)
    created_by_user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    updated_by_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    title: Mapped[str] = mapped_column(String(160))
    content: Mapped[str] = mapped_column(Text)
    category: Mapped[str] = mapped_column(String(40), default="GENERAL", index=True)  # GENERAL | CARE_OBSERVATION | APPOINTMENT_PREPARATION | FOLLOW_UP | DOCUMENTATION | OTHER
    visibility: Mapped[str] = mapped_column(String(30), default="SHARED_CAREGIVERS")  # PRIVATE_AUTHOR | SHARED_CAREGIVERS
    status: Mapped[str] = mapped_column(String(20), default="ACTIVE", index=True)  # ACTIVE | ARCHIVED
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, onupdate=now)
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    patient: Mapped["Patient"] = relationship()
    created_by: Mapped["User"] = relationship(foreign_keys=[created_by_user_id])
    updated_by: Mapped["User | None"] = relationship(foreign_keys=[updated_by_user_id])


class CareTask(Base):
    """Shared caregiving operational responsibility linked to an individual Patient profile."""
    __tablename__ = "care_tasks"

    id: Mapped[int] = mapped_column(primary_key=True)
    patient_id: Mapped[int] = mapped_column(ForeignKey("patients.id", ondelete="CASCADE"), index=True)
    household_id: Mapped[int | None] = mapped_column(ForeignKey("households.id", ondelete="SET NULL"), index=True)
    title: Mapped[str] = mapped_column(String(160))
    description: Mapped[str | None] = mapped_column(Text)
    category: Mapped[str] = mapped_column(String(40), default="CAREGIVING_SUPPORT")  # DOCUMENT_UPLOAD | APPOINTMENT_COORDINATION | RECORD_REVIEW | CAREGIVING_SUPPORT | FOLLOW_UP | OTHER
    assigned_to_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), index=True)
    created_by_user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)
    priority: Mapped[str] = mapped_column(String(20), default="NORMAL")  # LOW | NORMAL | HIGH | URGENT
    status: Mapped[str] = mapped_column(String(20), default="PENDING", index=True)  # PENDING | IN_PROGRESS | COMPLETED | CANCELLED
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    completed_by_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    completion_notes: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, onupdate=now)

    patient: Mapped["Patient"] = relationship()
    assigned_to: Mapped["User | None"] = relationship(foreign_keys=[assigned_to_user_id])
    created_by: Mapped["User"] = relationship(foreign_keys=[created_by_user_id])
    completed_by: Mapped["User | None"] = relationship(foreign_keys=[completed_by_user_id])


class Appointment(Base):
    """Personally planned/managed medical appointment with optional FollowUpPlan linkage (never implies provider confirmation)."""
    __tablename__ = "appointments"
    __table_args__ = (
        Index(
            "uq_appointment_follow_up",
            "source_follow_up_plan_id",
            unique=True,
            sqlite_where=text("source_follow_up_plan_id IS NOT NULL AND status != 'CANCELLED'"),
            postgresql_where=text("source_follow_up_plan_id IS NOT NULL AND status != 'CANCELLED'"),
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    patient_id: Mapped[int] = mapped_column(ForeignKey("patients.id", ondelete="CASCADE"), index=True)
    household_id: Mapped[int | None] = mapped_column(ForeignKey("households.id", ondelete="SET NULL"), index=True)
    source_follow_up_plan_id: Mapped[int | None] = mapped_column(
        ForeignKey("follow_up_plans.id", ondelete="SET NULL"), index=True
    )
    linked_report_id: Mapped[int | None] = mapped_column(
        ForeignKey("medical_reports.id", ondelete="SET NULL"), index=True
    )
    provider_name: Mapped[str | None] = mapped_column(String(160))
    hospital_id: Mapped[int | None] = mapped_column(ForeignKey("hospitals.id", ondelete="SET NULL"), index=True)
    specialty: Mapped[str | None] = mapped_column(String(80))
    appointment_title: Mapped[str] = mapped_column(String(160))
    appointment_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    timezone: Mapped[str] = mapped_column(String(64), default="UTC")
    location: Mapped[str | None] = mapped_column(String(255))
    notes: Mapped[str | None] = mapped_column(Text)
    source_type: Mapped[str] = mapped_column(String(40), default="HOUSEHOLD_ENTERED")  # HOUSEHOLD_ENTERED | FOLLOW_UP_LINKED | PROVIDER_CONFIRMED
    status: Mapped[str] = mapped_column(String(20), default="SCHEDULED", index=True)  # PLANNED | SCHEDULED | COMPLETED | CANCELLED
    reminder_minutes_before: Mapped[int | None] = mapped_column(Integer)
    reminder_sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_by_user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, onupdate=now)

    patient: Mapped["Patient"] = relationship()
    source_follow_up_plan: Mapped["FollowUpPlan | None"] = relationship()
    linked_report: Mapped["MedicalReport | None"] = relationship()
    hospital: Mapped["Hospital | None"] = relationship()
    created_by: Mapped["User"] = relationship(foreign_keys=[created_by_user_id])


# ==============================================================================
# Development Series 2.0 — Prompt 05: Institutional Onboarding, Verification,
# Staff Access Control & Doctor Credential Review
# ==============================================================================

class HospitalOnboardingApplication(Base):
    """Public/representative application to onboard and verify a healthcare institution."""
    __tablename__ = "hospital_onboarding_applications"

    id: Mapped[int] = mapped_column(primary_key=True)
    applicant_user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    hospital_id: Mapped[int | None] = mapped_column(ForeignKey("hospitals.id", ondelete="SET NULL"), index=True)
    legal_name: Mapped[str] = mapped_column(String(200))
    public_name: Mapped[str] = mapped_column(String(160))
    institution_type: Mapped[str] = mapped_column(String(50), default="GENERAL")  # GENERAL | TERTIARY_CARE | TRAUMA_CENTER | SPECIALTY
    registration_reference: Mapped[str | None] = mapped_column(String(120), index=True)
    address: Mapped[str] = mapped_column(String(255))
    city: Mapped[str] = mapped_column(String(80))
    state: Mapped[str | None] = mapped_column(String(80))
    postal_code: Mapped[str | None] = mapped_column(String(20))
    phone: Mapped[str] = mapped_column(String(30))
    emergency_phone: Mapped[str | None] = mapped_column(String(30))
    official_email: Mapped[str] = mapped_column(String(160), index=True)
    website: Mapped[str | None] = mapped_column(String(255))
    lat: Mapped[float | None] = mapped_column(Float)
    lng: Mapped[float | None] = mapped_column(Float)
    representative_name: Mapped[str] = mapped_column(String(120))
    representative_designation: Mapped[str] = mapped_column(String(120))
    representative_contact: Mapped[str] = mapped_column(String(60))
    representative_relationship: Mapped[str] = mapped_column(String(80), default="AUTHORIZED_REPRESENTATIVE")
    acknowledge_authority: Mapped[bool] = mapped_column(Boolean, default=False)
    application_status: Mapped[str] = mapped_column(String(30), default="DRAFT", index=True)  # DRAFT | SUBMITTED | UNDER_REVIEW | CLARIFICATION_REQUIRED | APPROVED | REJECTED | WITHDRAWN
    clarification_request_notes: Mapped[str | None] = mapped_column(Text)
    clarification_response_notes: Mapped[str | None] = mapped_column(Text)
    review_notes: Mapped[str | None] = mapped_column(Text)
    rejection_reason: Mapped[str | None] = mapped_column(Text)
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    reviewed_by_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, onupdate=now)

    applicant: Mapped["User"] = relationship(foreign_keys=[applicant_user_id])
    hospital: Mapped["Hospital | None"] = relationship(foreign_keys=[hospital_id])
    reviewed_by: Mapped["User | None"] = relationship(foreign_keys=[reviewed_by_user_id])
    documents: Mapped[list["InstitutionalVerificationDocument"]] = relationship(
        back_populates="application", cascade="all, delete-orphan"
    )
    events: Mapped[list["HospitalVerificationEvent"]] = relationship(
        back_populates="application", cascade="all, delete-orphan"
    )


class InstitutionalVerificationDocument(Base):
    """Verification documents uploaded strictly for institutional onboarding review.
    Stored separately from patient medical reports."""
    __tablename__ = "institutional_verification_documents"

    id: Mapped[int] = mapped_column(primary_key=True)
    application_id: Mapped[int] = mapped_column(
        ForeignKey("hospital_onboarding_applications.id", ondelete="CASCADE"), index=True
    )
    document_type: Mapped[str] = mapped_column(String(60))  # REGISTRATION_CERTIFICATE | AUTHORIZATION_LETTER | ACCREDITATION | OTHER
    original_filename: Mapped[str] = mapped_column(String(255))
    storage_reference: Mapped[str] = mapped_column(String(255))
    uploaded_by_user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    uploaded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    verification_status: Mapped[str] = mapped_column(String(30), default="UNVERIFIED")  # UNVERIFIED | VERIFIED | REJECTED
    reviewed_by_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    review_notes: Mapped[str | None] = mapped_column(Text)

    application: Mapped["HospitalOnboardingApplication"] = relationship(back_populates="documents")
    uploaded_by: Mapped["User"] = relationship(foreign_keys=[uploaded_by_user_id])


class HospitalVerificationEvent(Base):
    """Append-only verification lifecycle event history for hospitals and applications."""
    __tablename__ = "hospital_verification_events"

    id: Mapped[int] = mapped_column(primary_key=True)
    application_id: Mapped[int | None] = mapped_column(
        ForeignKey("hospital_onboarding_applications.id", ondelete="SET NULL"), index=True
    )
    hospital_id: Mapped[int | None] = mapped_column(ForeignKey("hospitals.id", ondelete="CASCADE"), index=True)
    actor_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), index=True)
    event_type: Mapped[str] = mapped_column(String(50), index=True)
    previous_status: Mapped[str | None] = mapped_column(String(40))
    new_status: Mapped[str] = mapped_column(String(40))
    notes: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, index=True)

    application: Mapped["HospitalOnboardingApplication | None"] = relationship(back_populates="events")
    hospital: Mapped["Hospital | None"] = relationship()
    actor: Mapped["User | None"] = relationship(foreign_keys=[actor_user_id])


class HospitalStaffMembership(Base):
    """Authoritative live institution affiliation and sub-role for hospital staff and doctors."""
    __tablename__ = "hospital_staff_memberships"
    __table_args__ = (
        Index(
            "uq_hospital_active_staff_user",
            "user_id",
            unique=True,
            sqlite_where=text("membership_status IN ('PENDING_ACTIVATION', 'ACTIVE', 'SUSPENDED')"),
            postgresql_where=text("membership_status IN ('PENDING_ACTIVATION', 'ACTIVE', 'SUSPENDED')"),
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    hospital_id: Mapped[int] = mapped_column(ForeignKey("hospitals.id", ondelete="CASCADE"), index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    staff_role: Mapped[str] = mapped_column(String(40), index=True)  # HOSPITAL_ADMIN | RECEPTIONIST | RESOURCE_MANAGER | EMERGENCY_COORDINATOR | DOCTOR
    employee_reference: Mapped[str | None] = mapped_column(String(80))
    department_id: Mapped[int | None] = mapped_column(ForeignKey("hospital_departments.id", ondelete="SET NULL"), index=True)
    membership_status: Mapped[str] = mapped_column(String(30), default="ACTIVE", index=True)  # INVITED | PENDING_ACTIVATION | ACTIVE | SUSPENDED | REVOKED
    invited_by_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    approved_by_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    activated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    suspended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    status_reason: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, onupdate=now)

    hospital: Mapped["Hospital"] = relationship()
    user: Mapped["User"] = relationship(foreign_keys=[user_id])
    department: Mapped["HospitalDepartment | None"] = relationship()


class HospitalStaffInvitation(Base):
    """Expiring single-use hashed invitation to join an institution in a specific sub-role."""
    __tablename__ = "hospital_staff_invitations"

    id: Mapped[int] = mapped_column(primary_key=True)
    hospital_id: Mapped[int] = mapped_column(ForeignKey("hospitals.id", ondelete="CASCADE"), index=True)
    intended_email: Mapped[str] = mapped_column(String(255), index=True)
    intended_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), index=True)
    staff_role: Mapped[str] = mapped_column(String(40))  # HOSPITAL_ADMIN | RECEPTIONIST | RESOURCE_MANAGER | EMERGENCY_COORDINATOR | DOCTOR
    department_id: Mapped[int | None] = mapped_column(ForeignKey("hospital_departments.id", ondelete="SET NULL"), index=True)
    token_hash: Mapped[str] = mapped_column(String(128), unique=True, index=True)
    invited_by_user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    status: Mapped[str] = mapped_column(String(20), default="PENDING", index=True)  # PENDING | ACCEPTED | EXPIRED | REVOKED
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    accepted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    accepted_by_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)

    hospital: Mapped["Hospital"] = relationship()
    department: Mapped["HospitalDepartment | None"] = relationship()
    invited_by: Mapped["User"] = relationship(foreign_keys=[invited_by_user_id])


class DoctorCredential(Base):
    """Clinical credential submission & platform review state linked to canonical Doctor identity."""
    __tablename__ = "doctor_credentials"

    id: Mapped[int] = mapped_column(primary_key=True)
    doctor_id: Mapped[int] = mapped_column(ForeignKey("doctors.id", ondelete="CASCADE"), index=True)
    hospital_id: Mapped[int] = mapped_column(ForeignKey("hospitals.id", ondelete="CASCADE"), index=True)
    registration_reference: Mapped[str] = mapped_column(String(120))
    registration_authority: Mapped[str] = mapped_column(String(160))
    documented_qualification: Mapped[str] = mapped_column(String(160))
    documented_specialty: Mapped[str] = mapped_column(String(100))
    credential_status: Mapped[str] = mapped_column(String(30), default="PENDING_REVIEW", index=True)  # PENDING_REVIEW | UNDER_REVIEW | VERIFIED | REJECTED | SUSPENDED | EXPIRED
    evidence_reference: Mapped[str | None] = mapped_column(String(255))
    evidence_filename: Mapped[str | None] = mapped_column(String(255))
    submitted_by_user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    reviewed_by_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    review_notes: Mapped[str | None] = mapped_column(Text)
    rejection_reason: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, onupdate=now)

    doctor: Mapped["Doctor"] = relationship()
    hospital: Mapped["Hospital"] = relationship()
    submitted_by: Mapped["User"] = relationship(foreign_keys=[submitted_by_user_id])
    reviewed_by: Mapped["User | None"] = relationship(foreign_keys=[reviewed_by_user_id])


# ==============================================================================
# Physical Hospital Resources, Bed Allocation & Patient Encounters (Prompt 06)
# ==============================================================================


class HospitalWard(Base):
    """Physical or operational ward inside a hospital department."""
    __tablename__ = "hospital_wards"
    __table_args__ = (
        UniqueConstraint("hospital_id", "ward_code", name="uq_hospital_ward_code"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    hospital_id: Mapped[int] = mapped_column(ForeignKey("hospitals.id", ondelete="CASCADE"), index=True)
    department_id: Mapped[int] = mapped_column(ForeignKey("hospital_departments.id", ondelete="CASCADE"), index=True)
    ward_name: Mapped[str] = mapped_column(String(120))
    ward_code: Mapped[str] = mapped_column(String(40))
    ward_type: Mapped[str] = mapped_column(String(30), default="GENERAL")  # EMERGENCY | ICU | GENERAL | OBSERVATION | SPECIALTY | OTHER
    floor: Mapped[str | None] = mapped_column(String(40))
    operational_status: Mapped[str] = mapped_column(String(30), default="ACTIVE", index=True)  # ACTIVE | LIMITED | CLOSED | ARCHIVED
    created_by_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, onupdate=now)
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    hospital: Mapped["Hospital"] = relationship()
    department: Mapped["HospitalDepartment"] = relationship()
    rooms: Mapped[list["HospitalRoom"]] = relationship(back_populates="ward", cascade="all, delete-orphan")


class HospitalRoom(Base):
    """Identifiable room, treatment bay, or pod inside a ward."""
    __tablename__ = "hospital_rooms"
    __table_args__ = (
        UniqueConstraint("ward_id", "room_number", name="uq_ward_room_number"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    hospital_id: Mapped[int] = mapped_column(ForeignKey("hospitals.id", ondelete="CASCADE"), index=True)
    ward_id: Mapped[int] = mapped_column(ForeignKey("hospital_wards.id", ondelete="CASCADE"), index=True)
    room_number: Mapped[str] = mapped_column(String(40))
    room_name: Mapped[str] = mapped_column(String(120))
    room_type: Mapped[str] = mapped_column(String(40), default="BAY")  # BAY | ISOLATION | PRIVATE | SEMI_PRIVATE | ICU_POD | PROCEDURE | WARD_AREA | OTHER
    operational_status: Mapped[str] = mapped_column(String(30), default="ACTIVE", index=True)  # ACTIVE | CLEANING | MAINTENANCE | CLOSED | ARCHIVED
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, onupdate=now)
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    hospital: Mapped["Hospital"] = relationship()
    ward: Mapped["HospitalWard"] = relationship(back_populates="rooms")
    units: Mapped[list["PhysicalResourceUnit"]] = relationship(back_populates="room")


class PhysicalResourceUnit(Base):
    """Individually identifiable bed or tracked clinical resource unit."""
    __tablename__ = "physical_resource_units"
    __table_args__ = (
        UniqueConstraint("hospital_id", "unit_code", name="uq_hospital_physical_unit_code"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    hospital_id: Mapped[int] = mapped_column(ForeignKey("hospitals.id", ondelete="CASCADE"), index=True)
    hospital_resource_id: Mapped[int | None] = mapped_column(
        ForeignKey("hospital_resources.id", ondelete="SET NULL"), index=True
    )
    department_id: Mapped[int] = mapped_column(ForeignKey("hospital_departments.id", ondelete="CASCADE"), index=True)
    ward_id: Mapped[int | None] = mapped_column(ForeignKey("hospital_wards.id", ondelete="SET NULL"), index=True)
    room_id: Mapped[int | None] = mapped_column(ForeignKey("hospital_rooms.id", ondelete="SET NULL"), index=True)
    unit_code: Mapped[str] = mapped_column(String(60))
    unit_name: Mapped[str] = mapped_column(String(120))
    resource_type: Mapped[str] = mapped_column(String(30), index=True)  # ER_BED | ICU_BED | OT | CT_SCANNER | CATH_LAB | VENTILATOR
    operational_status: Mapped[str] = mapped_column(String(30), default="OPERATIONAL", index=True)  # OPERATIONAL | CLEANING | MAINTENANCE | NON_OPERATIONAL | CLOSED | SUSPENDED
    staffing_status: Mapped[str] = mapped_column(String(20), default="UNKNOWN", index=True)  # STAFFED | UNSTAFFED | UNKNOWN
    allocation_state: Mapped[str] = mapped_column(String(20), default="UNALLOCATED", index=True)  # UNALLOCATED | HELD | RESERVED | OCCUPIED
    freshness_window_minutes: Mapped[int] = mapped_column(Integer, default=60)
    last_verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    verified_by_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    notes: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, onupdate=now)
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    hospital: Mapped["Hospital"] = relationship()
    hospital_resource: Mapped["HospitalResource | None"] = relationship()
    department: Mapped["HospitalDepartment"] = relationship()
    ward: Mapped["HospitalWard | None"] = relationship()
    room: Mapped["HospitalRoom | None"] = relationship(back_populates="units")
    verified_by: Mapped["User | None"] = relationship(foreign_keys=[verified_by_user_id])
    status_history: Mapped[list["ResourceStatusHistory"]] = relationship(
        back_populates="physical_unit",
        foreign_keys="ResourceStatusHistory.physical_resource_unit_id",
        cascade="all, delete-orphan",
    )


class PatientEncounter(Base):
    """Hospital-specific operational visit or admission episode linked to canonical Patient."""
    __tablename__ = "patient_encounters"
    __table_args__ = (
        UniqueConstraint("hospital_id", "encounter_reference", name="uq_hospital_encounter_ref"),
        Index(
            "uq_hospital_case_encounter",
            "hospital_id",
            "emergency_case_id",
            unique=True,
            sqlite_where=text("emergency_case_id IS NOT NULL AND encounter_status != 'CANCELLED'"),
            postgresql_where=text("emergency_case_id IS NOT NULL AND encounter_status != 'CANCELLED'"),
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    hospital_id: Mapped[int] = mapped_column(ForeignKey("hospitals.id", ondelete="CASCADE"), index=True)
    patient_id: Mapped[int | None] = mapped_column(ForeignKey("patients.id", ondelete="SET NULL"), index=True)
    emergency_case_id: Mapped[int | None] = mapped_column(
        ForeignKey("emergency_cases.id", ondelete="SET NULL"), index=True
    )
    encounter_reference: Mapped[str] = mapped_column(String(60))
    encounter_type: Mapped[str] = mapped_column(String(30), default="EMERGENCY_WALK_IN")  # EMERGENCY_REFERRAL | EMERGENCY_WALK_IN | OBSERVATION | INPATIENT | TRANSFER
    encounter_status: Mapped[str] = mapped_column(String(30), default="ARRIVED", index=True)  # EXPECTED | ARRIVED | REGISTERED | ACTIVE | ADMITTED | TRANSFERRED | DISCHARGED | CLOSED | CANCELLED
    identity_status: Mapped[str] = mapped_column(String(30), default="LINKED")  # LINKED | TEMPORARY_UNIDENTIFIED | RECONCILED
    temporary_display_name: Mapped[str | None] = mapped_column(String(160))
    temporary_phone: Mapped[str | None] = mapped_column(String(40))
    temporary_demographics_notes: Mapped[str | None] = mapped_column(Text)
    current_department_id: Mapped[int | None] = mapped_column(
        ForeignKey("hospital_departments.id", ondelete="SET NULL"), index=True
    )
    current_ward_id: Mapped[int | None] = mapped_column(
        ForeignKey("hospital_wards.id", ondelete="SET NULL"), index=True
    )
    current_room_id: Mapped[int | None] = mapped_column(
        ForeignKey("hospital_rooms.id", ondelete="SET NULL"), index=True
    )
    current_bed_id: Mapped[int | None] = mapped_column(
        ForeignKey("physical_resource_units.id", ondelete="SET NULL"), index=True
    )
    arrival_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    registered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    registered_by_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    operational_notes: Mapped[str | None] = mapped_column(Text)
    discharge_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, index=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, onupdate=now)

    hospital: Mapped["Hospital"] = relationship()
    patient: Mapped["Patient | None"] = relationship()
    emergency_case: Mapped["EmergencyCase | None"] = relationship()
    current_department: Mapped["HospitalDepartment | None"] = relationship()
    current_ward: Mapped["HospitalWard | None"] = relationship()
    current_room: Mapped["HospitalRoom | None"] = relationship()
    current_bed: Mapped["PhysicalResourceUnit | None"] = relationship(foreign_keys=[current_bed_id])
    registered_by: Mapped["User | None"] = relationship(foreign_keys=[registered_by_user_id])
    allocations: Mapped[list["ResourceAllocation"]] = relationship(
        back_populates="encounter", cascade="all, delete-orphan"
    )
    movements: Mapped[list["PatientMovementHistory"]] = relationship(
        back_populates="encounter", cascade="all, delete-orphan"
    )


class ResourceAllocation(Base):
    """Physical bed/equipment allocation bound to a reservation, emergency case, or encounter."""
    __tablename__ = "resource_allocations"
    __table_args__ = (
        Index(
            "uq_unit_single_active_allocation",
            "physical_resource_unit_id",
            unique=True,
            sqlite_where=text("allocation_status IN ('HELD', 'RESERVED', 'OCCUPIED')"),
            postgresql_where=text("allocation_status IN ('HELD', 'RESERVED', 'OCCUPIED')"),
        ),
        Index(
            "uq_reservation_single_active_unit",
            "resource_reservation_id",
            unique=True,
            sqlite_where=text("resource_reservation_id IS NOT NULL AND allocation_status IN ('HELD', 'RESERVED', 'OCCUPIED')"),
            postgresql_where=text("resource_reservation_id IS NOT NULL AND allocation_status IN ('HELD', 'RESERVED', 'OCCUPIED')"),
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    hospital_id: Mapped[int] = mapped_column(ForeignKey("hospitals.id", ondelete="CASCADE"), index=True)
    physical_resource_unit_id: Mapped[int] = mapped_column(
        ForeignKey("physical_resource_units.id", ondelete="CASCADE"), index=True
    )
    patient_encounter_id: Mapped[int | None] = mapped_column(
        ForeignKey("patient_encounters.id", ondelete="SET NULL"), index=True
    )
    emergency_case_id: Mapped[int | None] = mapped_column(
        ForeignKey("emergency_cases.id", ondelete="SET NULL"), index=True
    )
    resource_reservation_id: Mapped[int | None] = mapped_column(
        ForeignKey("resource_reservations.id", ondelete="SET NULL"), index=True
    )
    allocation_status: Mapped[str] = mapped_column(String(24), default="RESERVED", index=True)  # HELD | RESERVED | OCCUPIED | RELEASED | CANCELLED | EXPIRED
    assigned_by_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    assigned_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    occupied_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    released_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    released_by_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    release_reason: Mapped[str | None] = mapped_column(String(160))
    notes: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, onupdate=now)

    hospital: Mapped["Hospital"] = relationship()
    physical_unit: Mapped["PhysicalResourceUnit"] = relationship()
    encounter: Mapped["PatientEncounter | None"] = relationship(back_populates="allocations")
    emergency_case: Mapped["EmergencyCase | None"] = relationship()
    reservation: Mapped["ResourceReservation | None"] = relationship()
    assigned_by: Mapped["User | None"] = relationship(foreign_keys=[assigned_by_user_id])
    released_by: Mapped["User | None"] = relationship(foreign_keys=[released_by_user_id])


class PatientMovementHistory(Base):
    """Append-only internal hospital location transfer ledger."""
    __tablename__ = "patient_movement_histories"

    id: Mapped[int] = mapped_column(primary_key=True)
    hospital_id: Mapped[int] = mapped_column(ForeignKey("hospitals.id", ondelete="CASCADE"), index=True)
    patient_encounter_id: Mapped[int] = mapped_column(
        ForeignKey("patient_encounters.id", ondelete="CASCADE"), index=True
    )
    from_department_id: Mapped[int | None] = mapped_column(ForeignKey("hospital_departments.id", ondelete="SET NULL"))
    to_department_id: Mapped[int | None] = mapped_column(ForeignKey("hospital_departments.id", ondelete="SET NULL"))
    from_ward_id: Mapped[int | None] = mapped_column(ForeignKey("hospital_wards.id", ondelete="SET NULL"))
    to_ward_id: Mapped[int | None] = mapped_column(ForeignKey("hospital_wards.id", ondelete="SET NULL"))
    from_room_id: Mapped[int | None] = mapped_column(ForeignKey("hospital_rooms.id", ondelete="SET NULL"))
    to_room_id: Mapped[int | None] = mapped_column(ForeignKey("hospital_rooms.id", ondelete="SET NULL"))
    from_bed_id: Mapped[int | None] = mapped_column(ForeignKey("physical_resource_units.id", ondelete="SET NULL"))
    to_bed_id: Mapped[int | None] = mapped_column(ForeignKey("physical_resource_units.id", ondelete="SET NULL"))
    movement_reason: Mapped[str] = mapped_column(String(255))
    clinical_authorization_ref: Mapped[str | None] = mapped_column(String(120))
    clinical_transfer_authorization_id: Mapped[int | None] = mapped_column(
        ForeignKey("clinical_transfer_authorizations.id", ondelete="SET NULL"), index=True
    )
    authorized_by_doctor_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    recorded_by_user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    moved_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, index=True)

    encounter: Mapped["PatientEncounter"] = relationship(back_populates="movements")
    from_department: Mapped["HospitalDepartment | None"] = relationship(foreign_keys=[from_department_id])
    to_department: Mapped["HospitalDepartment | None"] = relationship(foreign_keys=[to_department_id])
    from_ward: Mapped["HospitalWard | None"] = relationship(foreign_keys=[from_ward_id])
    to_ward: Mapped["HospitalWard | None"] = relationship(foreign_keys=[to_ward_id])
    from_room: Mapped["HospitalRoom | None"] = relationship(foreign_keys=[from_room_id])
    to_room: Mapped["HospitalRoom | None"] = relationship(foreign_keys=[to_room_id])
    from_bed: Mapped["PhysicalResourceUnit | None"] = relationship(foreign_keys=[from_bed_id])
    to_bed: Mapped["PhysicalResourceUnit | None"] = relationship(foreign_keys=[to_bed_id])
    authorized_by_doctor: Mapped["User | None"] = relationship(foreign_keys=[authorized_by_doctor_user_id])
    recorded_by: Mapped["User"] = relationship(foreign_keys=[recorded_by_user_id])


# ==============================================================================
# Development Series 2.0 — Prompt 07: Doctor Roster, Operational Availability,
# Clinical Assignments, Assessments, Specialist Escalation & Transfer Auth
# ==============================================================================


class DoctorOperationalStatus(Base):
    """Authoritative live operational availability & internal location per clinician."""
    __tablename__ = "doctor_operational_statuses"

    id: Mapped[int] = mapped_column(primary_key=True)
    doctor_id: Mapped[int] = mapped_column(ForeignKey("doctors.id", ondelete="CASCADE"), unique=True, index=True)
    hospital_id: Mapped[int] = mapped_column(ForeignKey("hospitals.id", ondelete="CASCADE"), index=True)
    availability_status: Mapped[str] = mapped_column(String(32), default="UNKNOWN", index=True)  # AVAILABLE | ASSIGNMENT_PENDING | EXAMINING_PATIENT | IN_CONSULTATION | IN_PROCEDURE | IN_OPERATION_THEATRE | ON_CALL | TEMPORARILY_UNAVAILABLE | OFF_DUTY | UNKNOWN
    current_department_id: Mapped[int | None] = mapped_column(
        ForeignKey("hospital_departments.id", ondelete="SET NULL"), index=True
    )
    assigned_location_label: Mapped[str | None] = mapped_column(String(160))
    reported_location_label: Mapped[str | None] = mapped_column(String(160))
    location_source: Mapped[str] = mapped_column(String(32), default="UNKNOWN")  # CLINICIAN_UPDATED | OPERATIONAL_ASSIGNMENT | MOVEMENT_EVENT | UNKNOWN
    status_source: Mapped[str] = mapped_column(String(32), default="UNKNOWN")  # CLINICIAN_REPORTED | STAFF_COORDINATED | SYSTEM_RECONCILED | UNKNOWN
    reason: Mapped[str | None] = mapped_column(Text)
    last_confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    updated_by_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, onupdate=now)

    doctor: Mapped["Doctor"] = relationship()
    hospital: Mapped["Hospital"] = relationship()
    current_department: Mapped["HospitalDepartment | None"] = relationship()
    updated_by: Mapped["User | None"] = relationship(foreign_keys=[updated_by_user_id])


class DoctorAssignment(Base):
    """Explicit clinical responsibility binding a verified doctor to a PatientEncounter."""
    __tablename__ = "doctor_assignments"
    __table_args__ = (
        Index(
            "uq_active_doctor_encounter_assignment",
            "doctor_id",
            "patient_encounter_id",
            "assignment_type",
            unique=True,
            sqlite_where=text("assignment_status IN ('REQUESTED', 'ASSIGNED', 'ACKNOWLEDGED', 'IN_PROGRESS')"),
            postgresql_where=text("assignment_status IN ('REQUESTED', 'ASSIGNED', 'ACKNOWLEDGED', 'IN_PROGRESS')"),
        ),
        Index(
            "uq_doctor_single_exclusive_assignment",
            "doctor_id",
            unique=True,
            sqlite_where=text(
                "is_exclusive_commitment = 1 AND assignment_status IN ('REQUESTED', 'ASSIGNED', 'ACKNOWLEDGED', 'IN_PROGRESS')"
            ),
            postgresql_where=text(
                "is_exclusive_commitment IS TRUE AND assignment_status IN ('REQUESTED', 'ASSIGNED', 'ACKNOWLEDGED', 'IN_PROGRESS')"
            ),
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    hospital_id: Mapped[int] = mapped_column(ForeignKey("hospitals.id", ondelete="CASCADE"), index=True)
    doctor_id: Mapped[int] = mapped_column(ForeignKey("doctors.id", ondelete="CASCADE"), index=True)
    patient_encounter_id: Mapped[int] = mapped_column(
        ForeignKey("patient_encounters.id", ondelete="CASCADE"), index=True
    )
    emergency_case_id: Mapped[int | None] = mapped_column(
        ForeignKey("emergency_cases.id", ondelete="SET NULL"), index=True
    )
    consultation_request_id: Mapped[int | None] = mapped_column(
        ForeignKey("specialist_consultation_requests.id", ondelete="SET NULL"), index=True
    )
    department_id: Mapped[int | None] = mapped_column(
        ForeignKey("hospital_departments.id", ondelete="SET NULL"), index=True
    )
    assignment_type: Mapped[str] = mapped_column(String(32), default="INITIAL_ASSESSMENT", index=True)  # INITIAL_ASSESSMENT | PRIMARY_TREATING | SPECIALIST_CONSULTATION | SENIOR_REVIEW | CLINICAL_HANDOVER
    assignment_status: Mapped[str] = mapped_column(String(24), default="ASSIGNED", index=True)  # REQUESTED | ASSIGNED | ACKNOWLEDGED | IN_PROGRESS | COMPLETED | DECLINED | CANCELLED | TRANSFERRED
    is_exclusive_commitment: Mapped[bool] = mapped_column(Boolean, default=False)
    assignment_reason: Mapped[str | None] = mapped_column(Text)
    requested_by_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    assigned_by_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    assigned_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, index=True)
    acknowledged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    declined_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    decline_reason: Mapped[str | None] = mapped_column(Text)
    cancellation_reason: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, onupdate=now)

    hospital: Mapped["Hospital"] = relationship()
    doctor: Mapped["Doctor"] = relationship()
    encounter: Mapped["PatientEncounter"] = relationship()
    emergency_case: Mapped["EmergencyCase | None"] = relationship()
    department: Mapped["HospitalDepartment | None"] = relationship()
    requested_by: Mapped["User | None"] = relationship(foreign_keys=[requested_by_user_id])
    assigned_by: Mapped["User | None"] = relationship(foreign_keys=[assigned_by_user_id])
    history: Mapped[list["DoctorAssignmentHistory"]] = relationship(
        back_populates="assignment", cascade="all, delete-orphan"
    )


class DoctorAssignmentHistory(Base):
    """Append-only state transition ledger for DoctorAssignment lifecycle."""
    __tablename__ = "doctor_assignment_histories"

    id: Mapped[int] = mapped_column(primary_key=True)
    assignment_id: Mapped[int] = mapped_column(ForeignKey("doctor_assignments.id", ondelete="CASCADE"), index=True)
    previous_status: Mapped[str | None] = mapped_column(String(24))
    new_status: Mapped[str] = mapped_column(String(24))
    actor_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    reason: Mapped[str | None] = mapped_column(Text)
    changed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, index=True)

    assignment: Mapped["DoctorAssignment"] = relationship(back_populates="history")
    actor: Mapped["User | None"] = relationship(foreign_keys=[actor_user_id])


class ClinicalAssessment(Base):
    """Structured clinician-authored initial assessment, examination observations, and findings."""
    __tablename__ = "clinical_assessments"

    id: Mapped[int] = mapped_column(primary_key=True)
    hospital_id: Mapped[int] = mapped_column(ForeignKey("hospitals.id", ondelete="CASCADE"), index=True)
    patient_encounter_id: Mapped[int] = mapped_column(
        ForeignKey("patient_encounters.id", ondelete="CASCADE"), index=True
    )
    doctor_assignment_id: Mapped[int | None] = mapped_column(
        ForeignKey("doctor_assignments.id", ondelete="SET NULL"), index=True
    )
    assessed_by_doctor_id: Mapped[int] = mapped_column(ForeignKey("doctors.id", ondelete="CASCADE"), index=True)
    assessed_by_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    parent_assessment_id: Mapped[int | None] = mapped_column(
        ForeignKey("clinical_assessments.id", ondelete="SET NULL"), index=True
    )
    assessment_type: Mapped[str] = mapped_column(String(32), default="INITIAL_ASSESSMENT")  # INITIAL_ASSESSMENT | SPECIALIST_FINDINGS | REASSESSMENT | HANDOVER_REVIEW
    assessment_status: Mapped[str] = mapped_column(String(24), default="DRAFT", index=True)  # DRAFT | SIGNED | AMENDED | SUPERSEDED
    version: Mapped[int] = mapped_column(Integer, default=1)
    presenting_complaint: Mapped[str | None] = mapped_column(Text)
    reported_history: Mapped[str | None] = mapped_column(Text)
    caregiver_observations: Mapped[str | None] = mapped_column(Text)
    historical_context_notes: Mapped[str | None] = mapped_column(Text)
    examination_observations: Mapped[str | None] = mapped_column(Text)
    documented_vitals: Mapped[dict | None] = mapped_column(JSON)
    clinician_findings: Mapped[str | None] = mapped_column(Text)
    clinician_recorded_priority: Mapped[int | None] = mapped_column(Integer)
    assessment_notes: Mapped[str | None] = mapped_column(Text)
    consultation_requirements: Mapped[str | None] = mapped_column(Text)
    next_coordination_actions: Mapped[str | None] = mapped_column(Text)
    amendment_reason: Mapped[str | None] = mapped_column(Text)
    signed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, index=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, onupdate=now)

    hospital: Mapped["Hospital"] = relationship()
    encounter: Mapped["PatientEncounter"] = relationship()
    assignment: Mapped["DoctorAssignment | None"] = relationship()
    doctor: Mapped["Doctor"] = relationship()
    assessed_by_user: Mapped["User | None"] = relationship(foreign_keys=[assessed_by_user_id])


class SpecialistConsultationRequest(Base):
    """Clinician-authored specialist review or junior-to-senior escalation request."""
    __tablename__ = "specialist_consultation_requests"

    id: Mapped[int] = mapped_column(primary_key=True)
    hospital_id: Mapped[int] = mapped_column(ForeignKey("hospitals.id", ondelete="CASCADE"), index=True)
    patient_encounter_id: Mapped[int] = mapped_column(
        ForeignKey("patient_encounters.id", ondelete="CASCADE"), index=True
    )
    emergency_case_id: Mapped[int | None] = mapped_column(
        ForeignKey("emergency_cases.id", ondelete="SET NULL"), index=True
    )
    requesting_doctor_id: Mapped[int] = mapped_column(ForeignKey("doctors.id", ondelete="CASCADE"), index=True)
    source_assessment_id: Mapped[int | None] = mapped_column(
        ForeignKey("clinical_assessments.id", ondelete="SET NULL"), index=True
    )
    requested_specialty: Mapped[str] = mapped_column(String(80), index=True)
    requested_department_id: Mapped[int | None] = mapped_column(
        ForeignKey("hospital_departments.id", ondelete="SET NULL"), index=True
    )
    requested_designation: Mapped[str | None] = mapped_column(String(40))
    clinician_recorded_urgency: Mapped[str] = mapped_column(String(24), default="URGENT")  # ROUTINE | URGENT | EMERGENT
    clinical_reason: Mapped[str] = mapped_column(Text)
    handover_notes: Mapped[str | None] = mapped_column(Text)
    transfer_of_primary_care: Mapped[bool] = mapped_column(Boolean, default=False)
    request_status: Mapped[str] = mapped_column(String(30), default="REQUESTED", index=True)  # REQUESTED | ASSIGNMENT_PENDING | ASSIGNED | ACKNOWLEDGED | CLARIFICATION_REQUIRED | IN_PROGRESS | COMPLETED | DECLINED | CANCELLED
    assigned_doctor_id: Mapped[int | None] = mapped_column(
        ForeignKey("doctors.id", ondelete="SET NULL"), index=True
    )
    clarification_notes: Mapped[str | None] = mapped_column(Text)
    specialist_findings: Mapped[str | None] = mapped_column(Text)
    completion_notes: Mapped[str | None] = mapped_column(Text)
    cancellation_reason: Mapped[str | None] = mapped_column(Text)
    requested_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, index=True)
    acknowledged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, onupdate=now)

    hospital: Mapped["Hospital"] = relationship()
    encounter: Mapped["PatientEncounter"] = relationship()
    requesting_doctor: Mapped["Doctor"] = relationship(foreign_keys=[requesting_doctor_id])
    assigned_doctor: Mapped["Doctor | None"] = relationship(foreign_keys=[assigned_doctor_id])
    requested_department: Mapped["HospitalDepartment | None"] = relationship()
    source_assessment: Mapped["ClinicalAssessment | None"] = relationship()


class ClinicalTransferAuthorization(Base):
    """Explicit authenticated clinician approval required for ICU/OT/specialty escalations."""
    __tablename__ = "clinical_transfer_authorizations"

    id: Mapped[int] = mapped_column(primary_key=True)
    hospital_id: Mapped[int] = mapped_column(ForeignKey("hospitals.id", ondelete="CASCADE"), index=True)
    patient_encounter_id: Mapped[int] = mapped_column(
        ForeignKey("patient_encounters.id", ondelete="CASCADE"), index=True
    )
    authorized_by_doctor_id: Mapped[int] = mapped_column(ForeignKey("doctors.id", ondelete="CASCADE"), index=True)
    authorized_by_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    source_assessment_id: Mapped[int | None] = mapped_column(
        ForeignKey("clinical_assessments.id", ondelete="SET NULL"), index=True
    )
    target_department_id: Mapped[int | None] = mapped_column(
        ForeignKey("hospital_departments.id", ondelete="SET NULL"), index=True
    )
    target_ward_id: Mapped[int | None] = mapped_column(ForeignKey("hospital_wards.id", ondelete="SET NULL"))
    target_resource_type: Mapped[str | None] = mapped_column(String(40))
    clinical_reason: Mapped[str] = mapped_column(Text)
    authorization_status: Mapped[str] = mapped_column(String(24), default="APPROVED", index=True)  # APPROVED | CONSUMED | REVOKED | EXPIRED
    authorized_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, index=True)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    consumed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    consumed_movement_id: Mapped[int | None] = mapped_column(Integer)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revoked_by_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    revocation_reason: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, onupdate=now)

    hospital: Mapped["Hospital"] = relationship()
    encounter: Mapped["PatientEncounter"] = relationship()
    doctor: Mapped["Doctor"] = relationship()
    authorized_by_user: Mapped["User | None"] = relationship(foreign_keys=[authorized_by_user_id])
    target_department: Mapped["HospitalDepartment | None"] = relationship()
    target_ward: Mapped["HospitalWard | None"] = relationship()
    source_assessment: Mapped["ClinicalAssessment | None"] = relationship()


class EmergencyInformationSharingGrant(Base):
    """Explicit patient/representative-authorized pre-arrival information sharing grant to a specific hospital."""
    __tablename__ = "emergency_information_sharing_grants"

    id: Mapped[int] = mapped_column(primary_key=True)
    emergency_case_id: Mapped[int] = mapped_column(ForeignKey("emergency_cases.id", ondelete="CASCADE"), index=True)
    patient_id: Mapped[int] = mapped_column(ForeignKey("patients.id", ondelete="CASCADE"), index=True)
    recipient_hospital_id: Mapped[int] = mapped_column(ForeignKey("hospitals.id", ondelete="CASCADE"), index=True)
    granted_by_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), index=True)
    approved_categories: Mapped[list] = mapped_column(JSON, default=list)
    approved_report_ids: Mapped[list] = mapped_column(JSON, default=list)
    purpose: Mapped[str | None] = mapped_column(Text)
    grant_status: Mapped[str] = mapped_column(String(24), default="ACTIVE", index=True)  # ACTIVE | REVOKED | EXPIRED
    granted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, index=True)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revoked_by_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    revocation_reason: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, onupdate=now)

    emergency_case: Mapped["EmergencyCase"] = relationship()
    patient: Mapped["Patient"] = relationship()
    recipient_hospital: Mapped["Hospital"] = relationship()
    granted_by: Mapped["User | None"] = relationship(foreign_keys=[granted_by_user_id])
    revoked_by: Mapped["User | None"] = relationship(foreign_keys=[revoked_by_user_id])


class EmergencyLocationUpdate(Base):
    """Append-only GPS / manual location updates with explicit device/subject provenance."""
    __tablename__ = "emergency_location_updates"

    id: Mapped[int] = mapped_column(primary_key=True)
    emergency_case_id: Mapped[int] = mapped_column(ForeignKey("emergency_cases.id", ondelete="CASCADE"), index=True)
    reported_by_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), index=True)
    lat: Mapped[float] = mapped_column(Float)
    lng: Mapped[float] = mapped_column(Float)
    accuracy_meters: Mapped[float | None] = mapped_column(Float)
    location_source: Mapped[str] = mapped_column(String(40), default="PATIENT_DEVICE")  # PATIENT_DEVICE | CAREGIVER_DEVICE | MANUAL_PIN | MANUAL_ADDRESS
    subject_type: Mapped[str] = mapped_column(String(30), default="PATIENT")  # PATIENT | INCIDENT | CAREGIVER_DEVICE
    location_note: Mapped[str | None] = mapped_column(String(300))
    recorded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)

    emergency_case: Mapped["EmergencyCase"] = relationship()
    reported_by: Mapped["User | None"] = relationship(foreign_keys=[reported_by_user_id])


class MedicalDocumentChunk(Base):
    """Patient-isolated chunk & embedding metadata indexed from authorized medical reports."""
    __tablename__ = "medical_document_chunks"

    id: Mapped[int] = mapped_column(primary_key=True)
    patient_id: Mapped[int] = mapped_column(ForeignKey("patients.id", ondelete="CASCADE"), index=True)
    medical_report_id: Mapped[int] = mapped_column(ForeignKey("medical_reports.id", ondelete="CASCADE"), index=True)
    chunk_index: Mapped[int] = mapped_column(Integer)
    chunk_text: Mapped[str] = mapped_column(Text)
    page_number: Mapped[int | None] = mapped_column(Integer)
    source_version: Mapped[int] = mapped_column(Integer, default=1)
    extraction_method: Mapped[str | None] = mapped_column(String(40))
    embedding_model: Mapped[str | None] = mapped_column(String(80))
    embedding_vector: Mapped[list | None] = mapped_column(JSON)
    token_count: Mapped[int | None] = mapped_column(Integer)
    metadata_json: Mapped[dict] = mapped_column(JSON, default=dict)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, index=True)
    indexed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, index=True)

    patient: Mapped["Patient"] = relationship()
    medical_report: Mapped["MedicalReport"] = relationship()


class AiIntelligenceTask(Base):
    """Tracked asynchronous or on-demand AI intelligence job decoupled from operational EmergencyCase.status."""
    __tablename__ = "ai_intelligence_tasks"

    id: Mapped[int] = mapped_column(primary_key=True)
    emergency_case_id: Mapped[int | None] = mapped_column(ForeignKey("emergency_cases.id", ondelete="SET NULL"), index=True)
    patient_id: Mapped[int] = mapped_column(ForeignKey("patients.id", ondelete="CASCADE"), index=True)
    consultation_request_id: Mapped[int | None] = mapped_column(
        ForeignKey("specialist_consultation_requests.id", ondelete="SET NULL"), index=True
    )
    requested_by_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), index=True)
    operation_type: Mapped[str] = mapped_column(String(40), default="SOS_CONTEXT")  # SOS_CONTEXT | INCIDENT_REFRESH | CASE_SUMMARY | CONSULTATION_PACKET | HANDOVER_DRAFT | DOCUMENT_PROCESS
    workflow_path: Mapped[str] = mapped_column(String(40), default="PATH_A_SOS")  # PATH_A_SOS | PATH_B_INCIDENT | PATH_E_DOCTOR_REVIEW | PATH_F_CONSULTATION | ON_DEMAND
    purpose: Mapped[str | None] = mapped_column(String(255))
    recipient_hospital_id: Mapped[int | None] = mapped_column(ForeignKey("hospitals.id", ondelete="SET NULL"))
    task_status: Mapped[str] = mapped_column(String(24), default="QUEUED", index=True)  # QUEUED | RUNNING | COMPLETED | FAILED | CANCELLED
    generation_mode: Mapped[str] = mapped_column(String(32), default="DETERMINISTIC_FALLBACK")  # CONFIGURED_LLM | DETERMINISTIC_FALLBACK | UNAVAILABLE
    validation_status: Mapped[str] = mapped_column(String(24), default="PENDING")  # PENDING | VALID | FLAGGED | REJECTED
    source_version_snapshot: Mapped[dict] = mapped_column(JSON, default=dict)
    attempt_count: Mapped[int] = mapped_column(Integer, default=0)
    error_code: Mapped[str | None] = mapped_column(String(60))
    error_detail: Mapped[str | None] = mapped_column(Text)
    idempotency_key: Mapped[str | None] = mapped_column(String(100), unique=True, index=True)
    output_draft_id: Mapped[int | None] = mapped_column(Integer)
    agent_trace: Mapped[list] = mapped_column(JSON, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, index=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    emergency_case: Mapped["EmergencyCase | None"] = relationship()
    patient: Mapped["Patient"] = relationship()
    requested_by: Mapped["User | None"] = relationship(foreign_keys=[requested_by_user_id])


class AiContextDraft(Base):
    """Versioned, evidence-grounded, non-diagnostic AI medical context draft."""
    __tablename__ = "ai_context_drafts"

    id: Mapped[int] = mapped_column(primary_key=True)
    emergency_case_id: Mapped[int | None] = mapped_column(ForeignKey("emergency_cases.id", ondelete="SET NULL"), index=True)
    patient_id: Mapped[int] = mapped_column(ForeignKey("patients.id", ondelete="CASCADE"), index=True)
    consultation_request_id: Mapped[int | None] = mapped_column(
        ForeignKey("specialist_consultation_requests.id", ondelete="SET NULL"), index=True
    )
    task_id: Mapped[int | None] = mapped_column(ForeignKey("ai_intelligence_tasks.id", ondelete="SET NULL"), index=True)
    version: Mapped[int] = mapped_column(Integer, default=1)
    draft_type: Mapped[str] = mapped_column(String(40), default="EMERGENCY_CONTEXT")  # EMERGENCY_CONTEXT | HANDOVER_BRIEF | CONSULTATION_PACKET | HOSPITAL_PREARRIVAL
    generation_mode: Mapped[str] = mapped_column(String(32), default="DETERMINISTIC_FALLBACK")
    validation_status: Mapped[str] = mapped_column(String(24), default="VALID")  # VALID | FLAGGED | REJECTED
    structured_content: Mapped[dict] = mapped_column(JSON, default=dict)
    evidence_references: Mapped[list] = mapped_column(JSON, default=list)
    source_version_snapshot: Mapped[dict] = mapped_column(JSON, default=dict)
    is_current: Mapped[bool] = mapped_column(Boolean, default=True, index=True)
    invalidated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    invalidation_reason: Mapped[str | None] = mapped_column(Text)
    created_by_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, index=True)

    emergency_case: Mapped["EmergencyCase | None"] = relationship()
    patient: Mapped["Patient"] = relationship()
    task: Mapped["AiIntelligenceTask | None"] = relationship(foreign_keys=[task_id])
    created_by: Mapped["User | None"] = relationship(foreign_keys=[created_by_user_id])
