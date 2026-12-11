from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

EmergencyType = Literal["stroke", "cardiac", "trauma", "diabetic", "accident", "other"]

DepartmentStatus = Literal["ACTIVE", "INACTIVE", "LIMITED"]
CapabilityCategory = str
HospitalStatus = Literal["DRAFT", "SUBMITTED", "UNDER_REVIEW", "VERIFIED", "REJECTED", "SUSPENDED", "INACTIVE"]
HospitalType = Literal["GENERAL", "TERTIARY_CARE", "TRAUMA_CENTER", "SPECIALTY", "COMMUNITY", "OTHER"]
CapabilityAvailability = Literal["24_7", "ON_CALL", "BUSINESS_HOURS", "CONDITIONAL"]
VerificationStatus = Literal["UNVERIFIED", "PENDING_REVIEW", "REVIEWED", "VERIFIED", "REJECTED", "SUPERSEDED", "SUSPENDED", "EXPIRED"]
ResourceOperationalStatus = Literal["FUNCTIONAL", "LIMITED", "MAINTENANCE", "NON_OPERATIONAL", "UNSTAFFED", "UNKNOWN"]
SpecialistStatus = Literal["AVAILABLE", "ON_CALL", "BUSY", "OFF_DUTY", "UNAVAILABLE", "UNKNOWN"]
FactType = Literal["CONDITION", "ALLERGY", "MEDICATION", "SURGERY", "DEVICE", "RISK", "OTHER"]
ProvenanceSourceType = Literal[
    "PATIENT_ENTERED",
    "FAMILY_REPORTED",
    "OCR_EXTRACTED",
    "HOSPITAL_IMPORTED",
    "DOCTOR_VERIFIED",
    "OTHER",
    "LEGACY_IMPORT",
]
ReferralStatus = Literal[
    "DRAFT",
    "SENT",
    "REVIEWING",
    "ACCEPTED",
    "DECLINED",
    "CLARIFICATION_REQUIRED",
    "EXPIRED",
    "CANCELLED",
]
ReferralResponseType = Literal[
    "ACCEPT",
    "DECLINE",
    "REQUEST_CLARIFICATION",
    "CLARIFICATION_PROVIDED",
    "WITHDRAW",
]
ReservationStatus = Literal["HELD", "CONFIRMED", "RELEASED", "EXPIRED", "CONSUMED"]
IncidentReporterType = Literal[
    "PATIENT", "FAMILY", "BYSTANDER", "AMBULANCE", "DISPATCHER", "HOSPITAL_STAFF",
    "PHYSICIAN", "DOCTOR", "FAMILY_WITNESS", "PATIENT_WITNESS", "OTHER",
]
IncidentReportType = Literal[
    "TEXT", "VOICE_TRANSCRIPTION", "VITALS", "OBSERVATION",
    "CLINICAL_OBSERVATION", "SYMPTOM_UPDATE", "VITALS_REPORT", "HANDOVER_NOTE", "FAMILY_OBSERVATION", "OTHER",
]


class RegisterIn(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8, max_length=72)
    full_name: str = Field(min_length=2, max_length=120)
    role: Literal["patient", "family", "applicant"] = "patient"
    phone: str | None = None
    dob: str | None = None
    gender: str | None = None
    blood_group: str | None = None
    family_code: str | None = Field(default=None, description="Required for role=family (from the patient's profile)")


class LoginIn(BaseModel):
    email: EmailStr
    password: str


class GoogleLoginIn(BaseModel):
    id_token: str = Field(..., min_length=20)
    role: Literal["patient", "family", "applicant"] = "family"
    allow_create: bool = True


class GoogleLinkIn(BaseModel):
    id_token: str = Field(..., min_length=20)


class EmergencyContact(BaseModel):
    name: str
    phone: str
    relation: str | None = None


class PatientUpdate(BaseModel):
    full_name: str | None = None
    phone: str | None = None
    dob: str | None = None
    gender: str | None = None
    blood_group: str | None = None
    address: str | None = None
    known_conditions: str | None = None
    known_allergies: str | None = None
    current_medications: str | None = None
    consent_ai_summary: bool | None = None
    emergency_contacts: list[EmergencyContact] | None = None


class EmergencyIn(BaseModel):
    lat: float = Field(ge=-90, le=90)
    lng: float = Field(ge=-180, le=180)
    emergency_type: EmergencyType
    symptoms: str | None = Field(default=None, max_length=500)


class LocationIn(BaseModel):
    lat: float = Field(ge=-90, le=90)
    lng: float = Field(ge=-180, le=180)


class AssignIn(BaseModel):
    case_id: int
    doctor_id: int


class ReserveIn(BaseModel):
    case_id: int
    resource_type: Literal["ER_BED", "ICU_BED", "OT", "CT_SCANNER", "CATH_LAB", "VENTILATOR"]


class CaseRef(BaseModel):
    case_id: int


class ChecklistIn(BaseModel):
    index: int = Field(ge=0)
    done: bool


# --- Prompt 03: Domain Schemas ---

# Hospital Registry & Profile Schemas
class HospitalOut(BaseModel):
    id: int
    name: str
    address: str
    city: str
    phone: str | None = None
    lat: float
    lng: float
    status: HospitalStatus = "VERIFIED"
    hospital_type: str = "GENERAL"
    contact_email: str | None = None
    verification_notes: str | None = None
    verified_at: datetime | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None
    department_count: int = 0
    capability_count: int = 0
    model_config = ConfigDict(from_attributes=True)


class HospitalProfileUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=160)
    legal_name: str | None = Field(default=None, max_length=200)
    registration_reference: str | None = Field(default=None, max_length=120)
    address: str | None = Field(default=None, max_length=255)
    city: str | None = Field(default=None, max_length=80)
    state: str | None = Field(default=None, max_length=80)
    postal_code: str | None = Field(default=None, max_length=24)
    phone: str | None = Field(default=None, max_length=30)
    emergency_phone: str | None = Field(default=None, max_length=30)
    contact_email: EmailStr | None = None
    website: str | None = Field(default=None, max_length=255)
    hospital_type: str | None = Field(default=None, max_length=50)
    lat: float | None = Field(default=None, ge=-90, le=90)
    lng: float | None = Field(default=None, ge=-180, le=180)


# Hospital Department Schemas
class HospitalDepartmentBase(BaseModel):
    department_name: str = Field(min_length=2, max_length=120)
    department_code: str = Field(min_length=2, max_length=40)
    description: str | None = None
    operational_status: DepartmentStatus = "ACTIVE"
    contact_information: str | None = Field(default=None, max_length=100)


class HospitalDepartmentCreate(HospitalDepartmentBase):
    hospital_id: int


class HospitalDepartmentUserCreate(BaseModel):
    department_name: str = Field(min_length=2, max_length=120)
    department_code: str = Field(min_length=2, max_length=40)
    description: str | None = None
    operational_status: DepartmentStatus = "ACTIVE"
    contact_information: str | None = Field(default=None, max_length=100)


class HospitalDepartmentUpdate(BaseModel):
    department_name: str | None = Field(default=None, min_length=2, max_length=120)
    description: str | None = None
    operational_status: DepartmentStatus | None = None
    contact_information: str | None = Field(default=None, max_length=100)


class HospitalDepartmentOut(HospitalDepartmentBase):
    id: int
    hospital_id: int
    created_at: datetime
    updated_at: datetime
    model_config = ConfigDict(from_attributes=True)


# Hospital Capability Schemas
class HospitalCapabilityBase(BaseModel):
    capability_code: str = Field(min_length=2, max_length=60)
    capability_name: str = Field(min_length=2, max_length=120)
    capability_category: CapabilityCategory = "DIAGNOSTIC"
    description: str | None = None
    availability_mode: CapabilityAvailability = "24_7"
    verification_status: VerificationStatus = "UNVERIFIED"


class HospitalCapabilityCreate(HospitalCapabilityBase):
    hospital_id: int
    department_id: int | None = None


class HospitalCapabilityUserCreate(BaseModel):
    capability_code: str = Field(min_length=2, max_length=60)
    capability_name: str = Field(min_length=2, max_length=120)
    capability_category: CapabilityCategory = "DIAGNOSTIC"
    department_id: int | None = None
    description: str | None = None
    availability_mode: CapabilityAvailability = "24_7"


class HospitalCapabilityUpdate(BaseModel):
    capability_name: str | None = Field(default=None, min_length=2, max_length=120)
    capability_category: CapabilityCategory | None = None
    department_id: int | None = None
    description: str | None = None
    availability_mode: CapabilityAvailability | None = None


class VerificationActionIn(BaseModel):
    notes: str | None = None
    verification_source: str | None = None


class HospitalCapabilityOut(HospitalCapabilityBase):
    id: int
    hospital_id: int
    department_id: int | None = None
    verified_by_user_id: int | None = None
    verified_at: datetime | None = None
    verification_notes: str | None = None
    verification_source: str | None = None
    created_at: datetime
    updated_at: datetime
    model_config = ConfigDict(from_attributes=True)


# Hospital Resource & Operational Schemas
class ResourceAttestationIn(BaseModel):
    staffed_capacity: int | None = Field(default=None, ge=0)
    occupied_count: int = Field(default=0, ge=0)
    maintenance_count: int = Field(default=0, ge=0)
    operational_status: ResourceOperationalStatus = "FUNCTIONAL"
    status_source: str = Field(default="MANUAL", max_length=40)
    remarks: str | None = None
    notes: str | None = None
    freshness_window_minutes: int | None = Field(default=None, gt=0)


class ResourceConfigUpdate(BaseModel):
    department_id: int | None = None
    total: int | None = Field(default=None, ge=0)
    freshness_window_minutes: int | None = Field(default=None, gt=0)


class HospitalResourceUpdate(BaseModel):
    operational_status: ResourceOperationalStatus | None = None
    staffed_capacity: int | None = Field(default=None, ge=0)
    occupied_count: int | None = Field(default=None, ge=0)
    maintenance_count: int | None = Field(default=None, ge=0)
    available: int | None = Field(default=None, ge=0)
    total: int | None = Field(default=None, ge=0)
    status_source: str | None = Field(default=None, max_length=40)
    freshness_window_minutes: int | None = Field(default=None, gt=0)
    remarks: str | None = None


class OperationalResourceOut(BaseModel):
    id: int
    hospital_id: int
    department_id: int | None = None
    department_name: str | None = None
    resource_type: str
    total: int
    physical_capacity: int
    staffed_capacity: int | None = None
    occupied_count: int
    maintenance_count: int
    active_reserved_holds: int
    usable_capacity: int
    available: int
    operational_status: str
    freshness_status: str
    status_source: str
    last_verified_at: datetime | None = None
    freshness_window_minutes: int
    updated_at: datetime | None = None
    model_config = ConfigDict(from_attributes=True)


class PublicResourceOut(BaseModel):
    resource_type: str
    usable_capacity: int
    operational_status: str
    freshness_status: str
    last_verified_at: datetime | None = None
    is_confirmed_fresh: bool = False
    disclaimer: str = (
        "Operational resource capacity reflects latest hospital attestation and may fluctuate. "
        "Real-time allocation is confirmed only during emergency referral coordination."
    )


class ResourceStatusHistoryOut(BaseModel):
    id: int
    hospital_resource_id: int
    previous_status: str | None
    new_status: str
    previous_available_count: int | None
    new_available_count: int
    verification_source: str
    verified_by_user_id: int | None
    verified_at: datetime
    remarks: str | None
    created_at: datetime
    model_config = ConfigDict(from_attributes=True)


class HospitalResourceOut(BaseModel):
    id: int
    hospital_id: int
    department_id: int | None
    resource_type: str
    total: int
    available: int
    operational_status: ResourceOperationalStatus
    staffed_capacity: int | None
    occupied_count: int
    maintenance_count: int
    last_verified_at: datetime | None
    verified_by_user_id: int | None
    status_source: str
    freshness_window_minutes: int
    updated_at: datetime
    model_config = ConfigDict(from_attributes=True)


# Specialist Availability Schemas
class SpecialistAvailabilityBase(BaseModel):
    doctor_id: int
    hospital_id: int
    department_id: int | None = None
    availability_status: SpecialistStatus = "AVAILABLE"
    shift_start: datetime
    shift_end: datetime
    on_call: bool = False


class SpecialistAvailabilityCreate(SpecialistAvailabilityBase):
    pass


class SpecialistAvailabilityOut(SpecialistAvailabilityBase):
    id: int
    last_verified_at: datetime | None = None
    verified_by_user_id: int | None = None
    created_at: datetime
    updated_at: datetime
    model_config = ConfigDict(from_attributes=True)


# Patient Clinical Fact & Provenance Schemas
class ClinicalProvenanceCreate(BaseModel):
    source_type: ProvenanceSourceType
    source_report_id: int | None = None
    source_reference: str | None = Field(default=None, max_length=255)
    source_excerpt: str | None = None
    verification_status: VerificationStatus = "UNVERIFIED"
    verification_notes: str | None = None


class ClinicalProvenanceOut(BaseModel):
    id: int
    clinical_fact_id: int
    source_type: str
    source_report_id: int | None
    source_user_id: int | None
    source_reference: str | None
    source_excerpt: str | None
    extracted_at: datetime
    verification_status: str
    verified_by_user_id: int | None
    verified_at: datetime | None
    verification_notes: str | None
    created_at: datetime
    model_config = ConfigDict(from_attributes=True)


class PatientClinicalFactCreate(BaseModel):
    patient_id: int
    fact_type: FactType
    fact_code: str | None = Field(default=None, max_length=80)
    fact_value: str = Field(min_length=1, max_length=255)
    normalized_value: str | None = Field(default=None, max_length=255)
    clinical_status: str = Field(default="ACTIVE", max_length=30)
    effective_from: str | None = None
    effective_to: str | None = None
    provenance: ClinicalProvenanceCreate | None = None


class PatientSelfFactCreate(BaseModel):
    fact_type: FactType = "CONDITION"
    fact_code: str | None = Field(default=None, max_length=80)
    fact_value: str = Field(min_length=1, max_length=255)
    normalized_value: str | None = Field(default=None, max_length=255)
    clinical_status: str = Field(default="ACTIVE", max_length=30)
    effective_from: str | None = None
    effective_to: str | None = None
    notes: str | None = None


class PatientClinicalFactOut(BaseModel):
    id: int
    patient_id: int
    fact_type: str
    fact_code: str | None
    fact_value: str
    normalized_value: str | None
    clinical_status: str
    effective_from: str | None
    effective_to: str | None
    created_at: datetime
    updated_at: datetime
    provenance_records: list[ClinicalProvenanceOut] = []
    model_config = ConfigDict(from_attributes=True)


class PatientClinicalFactUpdate(BaseModel):
    fact_value: str | None = Field(default=None, min_length=1, max_length=255)
    normalized_value: str | None = None
    clinical_status: str | None = Field(default=None, max_length=30)
    effective_from: str | None = None
    effective_to: str | None = None
    update_notes: str | None = None


class HealthTimelineEvent(BaseModel):
    id: str
    event_type: str  # REPORT_UPLOADED, CLINICAL_FACT, EMERGENCY_INCIDENT, EMERGENCY_VISIT, PROFILE_UPDATE
    title: str
    description: str
    event_date: str | None = None
    recorded_at: str
    source_reference: str | None = None
    provenance_source: str | None = None
    verification_status: str | None = None
    has_supporting_document: bool = False
    report_id: int | None = None
    metadata: dict = {}


class HealthTimelineResponse(BaseModel):
    events: list[HealthTimelineEvent]
    total: int
    limit: int
    offset: int


# Referral Schemas
class ReferralRequestCreate(BaseModel):
    emergency_case_id: int
    hospital_id: int
    request_reference: str = Field(min_length=3, max_length=60)
    request_round: int = Field(default=1, ge=1)
    response_deadline: datetime | None = None
    clarification_notes: str | None = None


class ReferralResponseCreate(BaseModel):
    response_type: ReferralResponseType
    response_notes: str | None = None
    reason_code: str | None = Field(default=None, max_length=60)


class ReferralResponseOut(BaseModel):
    id: int
    referral_request_id: int
    responding_user_id: int | None
    response_type: str
    response_notes: str | None
    reason_code: str | None
    responded_at: datetime
    created_at: datetime
    model_config = ConfigDict(from_attributes=True)


class ReferralRequestOut(BaseModel):
    id: int
    emergency_case_id: int
    hospital_id: int
    request_reference: str
    request_round: int
    status: ReferralStatus
    requested_by_user_id: int | None
    requested_at: datetime
    response_deadline: datetime | None
    responded_at: datetime | None
    accepted_by_user_id: int | None
    decline_reason_code: str | None
    clarification_notes: str | None
    is_active_acceptance: bool
    created_at: datetime
    updated_at: datetime
    responses: list[ReferralResponseOut] = []
    model_config = ConfigDict(from_attributes=True)


# Resource Reservation Schemas
class ResourceReservationCreate(BaseModel):
    referral_request_id: int
    hospital_resource_id: int
    quantity: int = Field(default=1, gt=0)
    expires_at: datetime | None = None
    idempotency_key: str = Field(min_length=8, max_length=100)


class ResourceReservationOut(BaseModel):
    id: int
    referral_request_id: int
    hospital_resource_id: int
    quantity: int
    reservation_status: ReservationStatus
    held_at: datetime
    expires_at: datetime | None
    confirmed_at: datetime | None
    confirmed_by_user_id: int | None
    released_at: datetime | None
    release_reason: str | None
    idempotency_key: str
    created_at: datetime
    updated_at: datetime
    model_config = ConfigDict(from_attributes=True)


# Emergency Incident Report Schemas
class EmergencyIncidentReportCreate(BaseModel):
    emergency_case_id: int
    reporter_type: IncidentReporterType = "PATIENT"
    report_type: IncidentReportType = "TEXT"
    reported_text: str = Field(min_length=1)
    observed_at: datetime | None = None
    location_latitude: float | None = Field(default=None, ge=-90, le=90)
    location_longitude: float | None = Field(default=None, ge=-180, le=180)


class EmergencyIncidentReportOut(BaseModel):
    id: int
    emergency_case_id: int
    reporter_user_id: int | None
    reporter_type: str
    report_type: str
    reported_text: str
    observed_at: datetime | None
    received_at: datetime
    location_latitude: float | None
    location_longitude: float | None
    verification_status: str
    created_at: datetime
    model_config = ConfigDict(from_attributes=True)


# Multi-Hospital Referral Engine Schemas (Prompt 07)
ReferralDeclineReasonCode = Literal[
    "NO_BEDS",
    "NO_SPECIALIST",
    "DIVERT",
    "RESOURCE_UNAVAILABLE",
    "CLINICAL_REVIEW_DECLINED",
    "CAPACITY_UNAVAILABLE",
    "REQUIRED_SPECIALIST_UNAVAILABLE",
    "REQUIRED_RESOURCE_UNAVAILABLE",
    "DEPARTMENT_UNAVAILABLE",
    "OTHER",
]


class ReferralBroadcastIn(BaseModel):
    hospital_ids: list[int] = Field(min_length=1)
    requested_resource_type: str = Field(default="ICU_BED", min_length=2, max_length=40)
    priority: int | None = Field(default=None, ge=1, le=5)
    notes: str | None = None
    response_timeout_minutes: int = Field(default=15, ge=1, le=1440)
    idempotency_key: str | None = Field(default=None, max_length=100)


class ReferralAcceptIn(BaseModel):
    notes: str | None = None
    allocated_resource_type: str | None = Field(default=None, max_length=40)


class ReferralDeclineIn(BaseModel):
    reason_code: str = Field(default="OTHER", max_length=60)
    notes: str | None = None


class ReferralClarificationIn(BaseModel):
    question: str = Field(min_length=3, max_length=1000)


class ReferralClarificationAnswerIn(BaseModel):
    answer: str = Field(min_length=1, max_length=2000)


class ReferralCancelIn(BaseModel):
    reason: str | None = None


class ReferralResponseOut(BaseModel):
    id: int
    referral_request_id: int
    responding_user_id: int | None
    responding_user_name: str | None = None
    response_type: str
    response_notes: str | None
    reason_code: str | None
    responded_at: datetime
    created_at: datetime
    model_config = ConfigDict(from_attributes=True)


class ReferralOut(BaseModel):
    id: int
    emergency_case_id: int
    hospital_id: int
    hospital_name: str | None = None
    hospital_city: str | None = None
    request_reference: str
    request_round: int
    status: str
    requested_resource_type: str | None
    priority: int | None
    requested_at: datetime
    response_deadline: datetime | None
    responded_at: datetime | None
    is_active_acceptance: bool
    decline_reason_code: str | None
    clarification_notes: str | None
    notes: str | None
    responses: list[ReferralResponseOut] = []
    patient_summary: dict | None = None
    created_at: datetime
    updated_at: datetime
    model_config = ConfigDict(from_attributes=True)


class EligibleHospitalResourceSummary(BaseModel):
    resource_type: str
    usable_capacity: int
    staffed_capacity: int | None = None
    operational_status: str
    freshness_status: str
    is_confirmed_fresh: bool


class EligibleHospitalItem(BaseModel):
    hospital_id: int
    hospital_name: str
    city: str | None = None
    address: str | None = None
    phone: str | None = None
    eligibility_status: str
    is_eligible: bool
    reasons: list[str] = []
    verified_capabilities: list[str] = []
    resource_summary: EligibleHospitalResourceSummary | None = None
    is_dispatched: bool = False
    referral_request_id: int | None = None
    current_referral_status: str | None = None


class ReferralEligibilityOut(BaseModel):
    emergency_case_id: int
    emergency_type: str
    specialty: str | None = None
    requested_resource_type: str
    referral_round: int
    eligible_hospitals: list[EligibleHospitalItem] = []


# ==============================================================================
# Prompt 08: Emergency Orchestration & Clinical Handover Schemas
# ==============================================================================

class SOSInitiateIn(BaseModel):
    emergency_type: str = Field(..., description="Emergency type, e.g. stroke, cardiac, trauma, etc.")
    symptoms: str | None = None
    lat: float | None = Field(default=None, ge=-90.0, le=90.0)
    lng: float | None = Field(default=None, ge=-180.0, le=180.0)
    origin_type: str = "PATIENT_SOS"
    patient_id: int | None = None
    household_id: int | None = None
    location_source: str = "UNAVAILABLE"
    location_accuracy_meters: float | None = None
    idempotency_key: str | None = None


class EmergencyLocationUpdateIn(BaseModel):
    lat: float = Field(..., ge=-90.0, le=90.0)
    lng: float = Field(..., ge=-180.0, le=180.0)
    location_source: str = "PATIENT_DEVICE"
    location_accuracy_meters: float | None = Field(default=None, gt=0.0, le=50000.0)
    subject_type: str = "PATIENT"
    location_note: str | None = Field(default=None, max_length=300)
    client_timestamp_ms: int | None = None
    journey_id: str | None = Field(default=None, max_length=64)


class JourneyStartIn(BaseModel):
    hospital_id: int
    requested_resource_type: str | None = Field(default="GENERAL_EMERGENCY", max_length=40)
    is_general_intake: bool = True
    notes: str | None = Field(default=None, max_length=2000)
    response_timeout_minutes: int = Field(default=20, ge=5, le=1440)
    share_with_requested_hospital: bool = False
    share_journey_location: bool = False
    approved_categories: list[str] = Field(default_factory=list)
    approved_report_ids: list[int] = Field(default_factory=list)
    sharing_expires_in_minutes: int | None = Field(default=360, ge=5, le=10080)
    idempotency_key: str | None = Field(default=None, max_length=100)
    preview_revision: str | None = None
    switch_hospital: bool = False
    switch_reason: str | None = Field(default=None, max_length=300)


class JourneyActionIn(BaseModel):
    reason: str | None = Field(default=None, max_length=300)


class EmergencySharingGrantCreateIn(BaseModel):
    recipient_hospital_id: int
    approved_categories: list[str] = Field(
        default_factory=lambda: [
            "PATIENT_IDENTITY_CONTACT",
            "EMERGENCY_INCIDENT",
            "ALLERGIES",
            "CONDITIONS",
            "MEDICATIONS",
        ]
    )
    approved_report_ids: list[int] = Field(default_factory=list)
    purpose: str | None = Field(default="Emergency pre-arrival hospital coordination", max_length=500)
    expires_in_minutes: int | None = Field(default=360, ge=5, le=10080)


class EmergencySharingGrantRevokeIn(BaseModel):
    reason: str | None = Field(default=None, max_length=500)


class PreArrivalRequestCreateIn(BaseModel):
    hospital_ids: list[int] = Field(min_length=1, max_length=10)
    requested_resource_type: str | None = Field(default="GENERAL_EMERGENCY", max_length=40)
    is_general_intake: bool = True
    notes: str | None = Field(default=None, max_length=2000)
    response_timeout_minutes: int = Field(default=20, ge=5, le=1440)
    share_with_requested_hospitals: bool = False
    approved_categories: list[str] = Field(default_factory=list)
    approved_report_ids: list[int] = Field(default_factory=list)
    sharing_expires_in_minutes: int | None = Field(default=360, ge=5, le=10080)
    idempotency_key: str | None = Field(default=None, max_length=100)
    preview_revisions: dict[int, str] = Field(default_factory=dict, max_length=10)


class PreArrivalCancelIn(BaseModel):
    reason: str | None = Field(default=None, max_length=500)


class EmergencyIncidentReportIn(BaseModel):
    reported_text: str = Field(..., min_length=2)
    reporter_type: str = "PATIENT"  # PATIENT | FAMILY | BYSTANDER | AMBULANCE | DISPATCHER | DOCTOR | OTHER
    report_type: str = "TEXT"  # TEXT | VOICE_TRANSCRIPTION | VITALS | OBSERVATION | OTHER
    observed_at: datetime | None = None
    location_latitude: float | None = None
    location_longitude: float | None = None
    location_accuracy_meters: float | None = None
    audio_storage_url: str | None = None
    transcription_status: str = "NONE"
    parent_report_id: int | None = None
    idempotency_key: str | None = None


class EmergencyIncidentReportOut(BaseModel):
    id: int
    emergency_case_id: int
    reporter_user_id: int | None = None
    reporter_user_name: str | None = None
    reporter_type: str
    report_type: str
    reported_text: str
    observed_at: datetime | None = None
    received_at: datetime
    location_latitude: float | None = None
    location_longitude: float | None = None
    location_accuracy_meters: float | None = None
    verification_status: str
    parent_report_id: int | None = None
    idempotency_key: str | None = None
    audio_storage_url: str | None = None
    transcription_status: str
    created_at: datetime
    model_config = ConfigDict(from_attributes=True)


class EmergencyStatusUpdateIn(BaseModel):
    status: str
    reason: str | None = None


class ClinicalHandoverGenerateIn(BaseModel):
    notes: str | None = None


class ClinicalHandoverApproveIn(BaseModel):
    approval_notes: str | None = None


class ClinicalHandoverRejectIn(BaseModel):
    rejection_reason: str = Field(..., min_length=2)


class ClinicalHandoverOut(BaseModel):
    id: int
    emergency_case_id: int
    version: int
    status: str
    handover_data: dict
    created_at: datetime
    approved_by_user_id: int | None = None
    approved_by_name: str | None = None
    approved_at: datetime | None = None
    approval_notes: str | None = None
    rejection_reason: str | None = None
    is_current_approved: bool
    acknowledgements_count: int = 0
    model_config = ConfigDict(from_attributes=True)


class EmergencyArrivalIn(BaseModel):
    remarks: str | None = None


class HandoverAcknowledgeIn(BaseModel):
    handover_id: int
    operational_remarks: str | None = None


class HandoverAcknowledgementOut(BaseModel):
    id: int
    emergency_case_id: int
    hospital_id: int
    hospital_name: str | None = None
    handover_id: int
    handover_version: int | None = None
    acknowledged_by_user_id: int
    acknowledged_by_name: str | None = None
    acknowledged_at: datetime
    status: str
    operational_remarks: str | None = None
    model_config = ConfigDict(from_attributes=True)


# ==============================================================================
# Prompt 10: Post-Emergency Continuity, Outcomes, Discharges & Follow-Up Schemas
# ==============================================================================

OutcomeDisposition = Literal[
    "DISCHARGED",
    "ADMITTED",
    "TRANSFERRED",
    "OBSERVATION",
    "DECEASED",
    "LEFT_AGAINST_ADVICE",
    "OTHER",
]

DischargeCondition = Literal["STABLE", "AMBULATORY", "CRITICAL", "TRANSFERRED", "IMPROVED", "OTHER"]

MedReconciliationStatus = Literal["CONTINUE", "START", "STOP", "CHANGE", "NOT_RECONCILED"]

FollowUpStatus = Literal[
    "PLANNED",
    "APPOINTMENT_REQUESTED",
    "SCHEDULED",
    "COMPLETED",
    "CANCELLED",
    "MISSED",
    "RESCHEDULED",
]


class EmergencyOutcomeCreate(BaseModel):
    disposition: OutcomeDisposition
    disposition_notes: str | None = None
    admitted_department: str | None = None
    transferred_to_facility: str | None = None
    encounter_id: int | None = None
    outcome_at: datetime | None = None
    confirm_physical_departure: bool | None = None
    idempotency_key: str | None = None


class EmergencyOutcomeVerifyIn(BaseModel):
    approved: bool = True
    verification_notes: str | None = None
    confirm_physical_departure: bool | None = None


class EmergencyOutcomeAmend(BaseModel):
    disposition: OutcomeDisposition
    disposition_notes: str | None = None
    admitted_department: str | None = None
    transferred_to_facility: str | None = None
    encounter_id: int | None = None
    amendment_reason: str = Field(..., min_length=3)
    confirm_physical_departure: bool | None = None
    idempotency_key: str | None = None


class EmergencyOutcomeOut(BaseModel):
    id: int
    emergency_case_id: int
    encounter_id: int | None = None
    patient_id: int
    hospital_id: int
    hospital_name: str | None = None
    disposition: str
    disposition_notes: str | None = None
    admitted_department: str | None = None
    transferred_to_facility: str | None = None
    outcome_at: datetime
    verification_status: str
    recorded_by_user_id: int | None = None
    recorded_by_name: str | None = None
    verified_by_user_id: int | None = None
    verified_by_name: str | None = None
    verified_at: datetime | None = None
    version: int
    parent_outcome_id: int | None = None
    amendment_reason: str | None = None
    source_references: list | None = None
    created_at: datetime
    updated_at: datetime
    model_config = ConfigDict(from_attributes=True)


class DischargeSummaryGenerateIn(BaseModel):
    primary_diagnosis: str | None = None
    treatment_summary: str | None = None
    clinical_course: str | None = None
    discharge_condition: str = "STABLE"
    follow_up_instructions: str | None = None
    precautions: list[str] = Field(default_factory=list)
    dietary_restrictions: list[str] = Field(default_factory=list)
    secondary_diagnoses: list[str] = Field(default_factory=list)
    procedures_performed: list[str] = Field(default_factory=list)
    source_report_id: int | None = None
    encounter_id: int | None = None
    notes: str | None = None


class DischargeSummaryApproveIn(BaseModel):
    approval_notes: str | None = None


class DischargeSummaryRejectIn(BaseModel):
    rejection_reason: str = Field(..., min_length=3)


class DischargeSummaryOut(BaseModel):
    id: int
    emergency_case_id: int
    encounter_id: int | None = None
    patient_id: int
    hospital_id: int
    hospital_name: str | None = None
    source_report_id: int | None = None
    source_ai_draft_id: int | None = None
    generation_mode: str | None = None
    source_version_snapshot: dict | None = None
    version: int
    status: str
    admission_date: str | None = None
    discharge_date: str | None = None
    primary_diagnosis: str | None = None
    secondary_diagnoses: list[str] | None = None
    procedures_performed: list[str] | None = None
    clinical_course: str | None = None
    discharge_condition: str | None = None
    precautions: list[str] | None = None
    summary_data: dict
    treatment_summary: str | None = None
    follow_up_instructions: str | None = None
    dietary_restrictions: list[str] | None = None
    evidence_citations: list[dict] | None = None
    missing_data_warnings: list[str] | None = None
    non_diagnostic_disclaimer: str | None = None
    author_user_id: int | None = None
    author_name: str | None = None
    approved_by_user_id: int | None = None
    approved_by_name: str | None = None
    approved_at: datetime | None = None
    approval_notes: str | None = None
    rejection_reason: str | None = None
    amendment_reason: str | None = None
    is_current_approved: bool
    created_at: datetime
    updated_at: datetime
    model_config = ConfigDict(from_attributes=True)


class MedicationReconciliationCreate(BaseModel):
    medication_name: str = Field(..., min_length=1, max_length=160)
    dosage: str | None = None
    route: str | None = "ORAL"
    frequency: str | None = "ONCE_DAILY"
    reconciliation_status: MedReconciliationStatus | None = None
    action: MedReconciliationStatus | None = None
    source_type: str | None = None
    source: str | None = None
    clinical_reason: str | None = None
    clinical_indication: str | None = None
    discharge_summary_id: int | None = None
    encounter_id: int | None = None
    previous_prescription_id: int | None = None
    previous_fact_id: int | None = None
    effective_date: str | None = None
    idempotency_key: str | None = None


class MedicationReconciliationVerifyIn(BaseModel):
    verification_status: Literal["VERIFIED", "CLINICIAN_VERIFIED", "REJECTED"] | None = None
    approved: bool | None = None
    clinical_reason: str | None = None
    verification_notes: str | None = None
    previous_prescription_id: int | None = None
    previous_fact_id: int | None = None


class MedicationReconciliationOut(BaseModel):
    id: int
    emergency_case_id: int
    encounter_id: int | None = None
    patient_id: int
    hospital_id: int
    hospital_name: str | None = None
    discharge_summary_id: int | None = None
    previous_prescription_id: int | None = None
    previous_fact_id: int | None = None
    promoted_prescription_id: int | None = None
    supersedes_reconciliation_id: int | None = None
    medication_name: str
    dosage: str | None = None
    route: str | None = None
    frequency: str | None = None
    reconciliation_status: str
    action: str | None = None
    source_type: str
    source: str | None = None
    clinical_reason: str | None = None
    clinical_indication: str | None = None
    effective_date: str | None = None
    ambiguous_match_flagged: bool = False
    verification_status: str
    status: str | None = None
    verification_notes: str | None = None
    verified_by_user_id: int | None = None
    verified_by_name: str | None = None
    verified_at: datetime | None = None
    promoted_fact_id: int | None = None
    created_at: datetime
    updated_at: datetime
    model_config = ConfigDict(from_attributes=True)


class FollowUpPlanCreate(BaseModel):
    specialty: str = Field(..., min_length=2, max_length=80)
    department_id: int | None = None
    encounter_id: int | None = None
    provider_name: str | None = None
    timeframe: str | None = None
    scheduled_date: str | None = None
    instructions: str = Field(..., min_length=2)
    coordinating_party: Literal["HOSPITAL", "FAMILY", "SHARED"] = "SHARED"
    discharge_summary_id: int | None = None


class FollowUpPlanUpdateIn(BaseModel):
    status: FollowUpStatus
    completion_notes: str | None = None
    scheduled_date: str | None = None


class FollowUpPlanOut(BaseModel):
    id: int
    emergency_case_id: int
    encounter_id: int | None = None
    patient_id: int
    hospital_id: int
    hospital_name: str | None = None
    department_id: int | None = None
    department_name: str | None = None
    discharge_summary_id: int | None = None
    specialty: str
    provider_name: str | None = None
    timeframe_text: str | None = None
    timeframe: str | None = None
    scheduled_date: str | None = None
    instructions: str
    coordinating_party: str = "SHARED"
    source_references: list | None = None
    status: str
    created_by_user_id: int | None = None
    created_by_name: str | None = None
    verified_by_user_id: int | None = None
    verified_by_name: str | None = None
    verified_at: datetime | None = None
    completion_notes: str | None = None
    completed_at: datetime | None = None
    created_at: datetime
    updated_at: datetime
    model_config = ConfigDict(from_attributes=True)


class EmergencyHistoryItemOut(BaseModel):
    case_id: int
    emergency_type: str
    status: str
    priority: int
    created_at: datetime
    completed_at: datetime | None = None
    hospital_id: int | None = None
    hospital_name: str | None = None
    hospital_address: str | None = None
    outcome: EmergencyOutcomeOut | None = None
    discharge_summary: DischargeSummaryOut | None = None
    follow_up_count: int = 0
    medication_count: int = 0
    model_config = ConfigDict(from_attributes=True)


# ==============================================================================
# Development Series 2.0 — Prompt 03: Household, Identity & Caregiver Schemas
# ==============================================================================

RelationshipLabel = Literal["SELF", "SPOUSE", "PARENT", "CHILD", "SIBLING", "GRANDPARENT", "GUARDIAN", "CAREGIVER", "OTHER"]
DependentProfileType = Literal["DEPENDENT", "REPRESENTATIVE_MANAGED"]
DependentAuthorityType = Literal["PARENT_GUARDIAN", "REPRESENTATIVE_DECLARED"]


class HouseholdCreateIn(BaseModel):
    name: str = Field(..., min_length=2, max_length=120)
    include_self_profile: bool = True
    relationship_label: RelationshipLabel = "SELF"


class HouseholdUpdateIn(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=120)
    status: Literal["ACTIVE", "ARCHIVED"] | None = None


class HouseholdMemberSelfAddIn(BaseModel):
    relationship_label: RelationshipLabel = "SELF"


class HouseholdTransferOwnershipIn(BaseModel):
    new_owner_user_id: int


class HouseholdInvitationCreateIn(BaseModel):
    invited_email: EmailStr | None = None
    reusable: bool = False
    intended_membership_role: Literal["OWNER", "MEMBER"] = "MEMBER"
    relationship_label: RelationshipLabel = "OTHER"
    expires_in_hours: int = Field(default=72, ge=1, le=720)

    @field_validator("invited_email", mode="before")
    @classmethod
    def _empty_email_to_none(cls, v):
        if isinstance(v, str) and not v.strip():
            return None
        return v


class HouseholdInvitationTokenIn(BaseModel):
    token: str = Field(..., min_length=10)
    attach_self_profile: bool = True
    relationship_label: RelationshipLabel | None = None


class SelfHealthProfileCreateIn(BaseModel):
    full_name: str | None = Field(default=None, min_length=2, max_length=120)
    phone: str | None = None
    dob: str | None = None
    gender: str | None = None
    blood_group: str | None = None
    address: str | None = None
    consent_ai_summary: bool = True


class DependentProfileCreateIn(BaseModel):
    full_name: str = Field(..., min_length=2, max_length=120)
    relationship_label: RelationshipLabel = "CHILD"
    profile_type: DependentProfileType = "DEPENDENT"
    authority_type: DependentAuthorityType = "PARENT_GUARDIAN"
    acknowledge_authority: bool = Field(..., description="Must acknowledge claimed caregiving authority")
    dob: str | None = None
    gender: str | None = None
    blood_group: str | None = None
    phone: str | None = None
    address: str | None = None
    known_conditions: str | None = None
    known_allergies: str | None = None
    current_medications: str | None = None
    consent_ai_summary: bool = True


class CaregiverRequestCreateIn(BaseModel):
    relationship_type: RelationshipLabel = "CAREGIVER"
    requested_scopes: list[str] = Field(..., min_length=1)
    request_notes: str | None = None


class CaregiverRequestReviewIn(BaseModel):
    granted_scopes: list[str] | None = None
    valid_until: datetime | None = None
    notes: str | None = None


class CaregiverRequestRejectIn(BaseModel):
    reason: str | None = None


class PatientAccessGrantCreateIn(BaseModel):
    grantee_user_id: int
    scopes: list[str] = Field(..., min_length=1)
    relationship_type: RelationshipLabel = "CAREGIVER"
    valid_until: datetime | None = None
    notes: str | None = None


class PatientAccessGrantModifyIn(BaseModel):
    valid_until: datetime | None = None
    clear_expiry: bool = False
    notes: str | None = None


class PatientAccessGrantRevokeIn(BaseModel):
    reason: str | None = None


class ClinicianCaseAccessGrantIn(BaseModel):
    doctor_user_id: int
    purpose: str = Field(default="PRE_HOSPITAL_COORDINATION", max_length=80)
    valid_hours: int = Field(default=4, ge=1, le=72)


# ==============================================================================
# Development Series 2.0 — Prompt 04: Family Care Workspace Schemas
# ==============================================================================

PrescriptionStatus = Literal["ACTIVE", "STOPPED", "REPLACED", "ARCHIVED"]
ReminderRecurrenceType = Literal["ONCE", "DAILY", "WEEKDAYS"]
ReminderAckType = Literal["TAKEN_REPORTED", "DISMISSED"]
CareNoteCategory = Literal["GENERAL", "CARE_OBSERVATION", "APPOINTMENT_PREPARATION", "FOLLOW_UP", "DOCUMENTATION", "OTHER"]
CareNoteVisibility = Literal["PRIVATE_AUTHOR", "SHARED_CAREGIVERS"]
CareTaskCategory = Literal["DOCUMENT_UPLOAD", "APPOINTMENT_COORDINATION", "RECORD_REVIEW", "CAREGIVING_SUPPORT", "FOLLOW_UP", "OTHER"]
CareTaskPriority = Literal["LOW", "NORMAL", "HIGH", "URGENT"]
CareTaskStatus = Literal["PENDING", "IN_PROGRESS", "COMPLETED", "CANCELLED"]
AppointmentStatus = Literal["PLANNED", "SCHEDULED", "COMPLETED", "CANCELLED"]


class PrescriptionCreateIn(BaseModel):
    medication_name: str = Field(..., min_length=1, max_length=160)
    dosage: str | None = Field(default=None, max_length=80)
    frequency: str | None = Field(default=None, max_length=80)
    route: str | None = Field(default=None, max_length=40)
    instructions: str | None = None
    prescribing_clinician_name: str | None = Field(default=None, max_length=120)
    prescription_date: str | None = Field(default=None, max_length=30)
    source_report_id: int | None = None
    medication_reconciliation_id: int | None = None
    medication_clinical_fact_id: int | None = None
    notes: str | None = None


class PrescriptionUpdateIn(BaseModel):
    status: PrescriptionStatus | None = None
    dosage: str | None = Field(default=None, max_length=80)
    frequency: str | None = Field(default=None, max_length=80)
    instructions: str | None = None
    notes: str | None = None


class ReminderScheduleCreateIn(BaseModel):
    medication_name: str = Field(..., min_length=1, max_length=160)
    display_instructions: str | None = None
    scheduled_local_time: str = Field(default="08:00", max_length=10)
    reminder_times: list[str] | None = None
    timezone: str = Field(default="UTC", max_length=64)
    recurrence_type: ReminderRecurrenceType = "DAILY"
    recurrence_days: list[int] | None = None
    start_date: str | None = Field(default=None, max_length=10)
    end_date: str | None = Field(default=None, max_length=10)
    prescription_record_id: int | None = None
    medication_clinical_fact_id: int | None = None


class ReminderScheduleUpdateIn(BaseModel):
    display_instructions: str | None = None
    reminder_times: list[str] | None = None
    timezone: str | None = Field(default=None, max_length=64)
    end_date: str | None = Field(default=None, max_length=10)
    recurrence_days: list[int] | None = None


class ReminderAcknowledgeIn(BaseModel):
    acknowledgement_type: ReminderAckType = "TAKEN_REPORTED"
    notes: str | None = Field(default=None, max_length=255)


class ReminderSkipIn(BaseModel):
    notes: str | None = Field(default=None, max_length=255)


class CareNoteCreateIn(BaseModel):
    title: str = Field(..., min_length=1, max_length=160)
    content: str = Field(..., min_length=1)
    category: CareNoteCategory = "GENERAL"
    visibility: CareNoteVisibility = "SHARED_CAREGIVERS"
    household_id: int | None = None


class CareNoteUpdateIn(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=160)
    content: str | None = Field(default=None, min_length=1)
    category: CareNoteCategory | None = None
    visibility: CareNoteVisibility | None = None


class CareTaskCreateIn(BaseModel):
    title: str = Field(..., min_length=1, max_length=160)
    description: str | None = None
    category: CareTaskCategory = "CAREGIVING_SUPPORT"
    assigned_to_user_id: int | None = None
    household_id: int | None = None
    due_at: datetime | None = None
    priority: CareTaskPriority = "NORMAL"


class CareTaskUpdateIn(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=160)
    description: str | None = None
    category: CareTaskCategory | None = None
    assigned_to_user_id: int | None = None
    clear_assignee: bool = False
    due_at: datetime | None = None
    priority: CareTaskPriority | None = None
    status: CareTaskStatus | None = None


class CareTaskCompleteIn(BaseModel):
    completion_notes: str | None = None


class AppointmentCreateIn(BaseModel):
    appointment_title: str = Field(..., min_length=1, max_length=160)
    appointment_at: datetime
    timezone: str = Field(default="UTC", max_length=64)
    provider_name: str | None = Field(default=None, max_length=160)
    hospital_id: int | None = None
    specialty: str | None = Field(default=None, max_length=80)
    location: str | None = Field(default=None, max_length=255)
    notes: str | None = None
    status: AppointmentStatus = "SCHEDULED"
    source_follow_up_plan_id: int | None = None
    linked_report_id: int | None = None
    household_id: int | None = None
    reminder_minutes_before: int | None = Field(default=60, ge=0, le=10080)


class AppointmentUpdateIn(BaseModel):
    appointment_title: str | None = Field(default=None, min_length=1, max_length=160)
    appointment_at: datetime | None = None
    timezone: str | None = Field(default=None, max_length=64)
    provider_name: str | None = Field(default=None, max_length=160)
    specialty: str | None = Field(default=None, max_length=80)
    location: str | None = Field(default=None, max_length=255)
    notes: str | None = None
    status: AppointmentStatus | None = None
    reminder_minutes_before: int | None = Field(default=None, ge=0, le=10080)


# ==============================================================================
# Hospital Onboarding, Institutional Verification & Staff Access (Prompt 05)
# ==============================================================================

HospitalSubRole = Literal[
    "HOSPITAL_ADMIN",
    "RECEPTIONIST",
    "RESOURCE_MANAGER",
    "EMERGENCY_COORDINATOR",
    "DOCTOR",
]

InstitutionalDocumentType = Literal[
    "REGISTRATION_CERTIFICATE",
    "CLINICAL_LICENSE",
    "ACCREDITATION",
    "DIRECTOR_AUTHORIZATION",
    "FACILITY_PROOF",
    "OTHER",
]

DoctorCredentialStatusType = Literal[
    "PENDING_REVIEW",
    "UNDER_REVIEW",
    "VERIFIED",
    "REJECTED",
    "SUSPENDED",
    "EXPIRED",
]


class HospitalApplicationCreateIn(BaseModel):
    institution_name: str = Field(..., min_length=2, max_length=200)
    legal_entity_name: str | None = Field(default=None, max_length=200)
    hospital_type: HospitalType = "GENERAL"
    registration_number: str = Field(..., min_length=2, max_length=120)
    licensing_authority: str | None = Field(default=None, max_length=160)
    official_email: EmailStr
    official_phone: str = Field(..., min_length=5, max_length=40)
    emergency_contact_phone: str | None = Field(default=None, max_length=40)
    address_line: str = Field(..., min_length=3, max_length=255)
    city: str = Field(..., min_length=2, max_length=80)
    state: str = Field(..., min_length=2, max_length=80)
    postal_code: str = Field(..., min_length=2, max_length=24)
    country: str = Field(default="India", min_length=2, max_length=80)
    lat: float | None = Field(default=None, ge=-90, le=90)
    lng: float | None = Field(default=None, ge=-180, le=180)
    website: str | None = Field(default=None, max_length=255)
    applicant_full_name: str | None = Field(default=None, min_length=2, max_length=120)
    applicant_designation: str = Field(..., min_length=2, max_length=120)
    applicant_email: EmailStr | None = None
    applicant_phone: str | None = Field(default=None, max_length=40)
    applicant_password: str | None = Field(default=None, min_length=8, max_length=72)
    initial_departments: list[str] | None = None
    requested_capabilities: list[str] | None = None
    application_notes: str | None = None


class HospitalApplicationUpdateIn(BaseModel):
    institution_name: str | None = Field(default=None, min_length=2, max_length=200)
    legal_entity_name: str | None = Field(default=None, max_length=200)
    hospital_type: HospitalType | None = None
    registration_number: str | None = Field(default=None, min_length=2, max_length=120)
    licensing_authority: str | None = Field(default=None, min_length=2, max_length=160)
    official_email: EmailStr | None = None
    official_phone: str | None = Field(default=None, min_length=5, max_length=40)
    emergency_contact_phone: str | None = Field(default=None, max_length=40)
    address_line: str | None = Field(default=None, min_length=3, max_length=255)
    city: str | None = Field(default=None, min_length=2, max_length=80)
    state: str | None = Field(default=None, min_length=2, max_length=80)
    postal_code: str | None = Field(default=None, min_length=2, max_length=24)
    country: str | None = Field(default=None, min_length=2, max_length=80)
    lat: float | None = Field(default=None, ge=-90, le=90)
    lng: float | None = Field(default=None, ge=-180, le=180)
    website: str | None = Field(default=None, max_length=255)
    applicant_designation: str | None = Field(default=None, min_length=2, max_length=120)
    applicant_phone: str | None = Field(default=None, max_length=40)
    initial_departments: list[str] | None = None
    requested_capabilities: list[str] | None = None
    application_notes: str | None = None


class ApplicationClarificationResponseIn(BaseModel):
    clarification_response: str = Field(..., min_length=3, max_length=2000)
    application_notes: str | None = None


class ApplicationWithdrawIn(BaseModel):
    reason: str | None = Field(default=None, max_length=500)


class AdminApplicationReviewIn(BaseModel):
    notes: str | None = Field(default=None, max_length=2000)


class AdminApplicationDecisionIn(BaseModel):
    notes: str | None = Field(default=None, max_length=2000)
    rejection_reason: str | None = Field(default=None, max_length=1000)
    clarification_request_notes: str | None = Field(default=None, max_length=2000)


class HospitalSuspensionIn(BaseModel):
    reason: str = Field(..., min_length=3, max_length=1000)


class HospitalRestoreIn(BaseModel):
    notes: str | None = Field(default=None, max_length=1000)


class StaffInvitationCreateIn(BaseModel):
    email: EmailStr
    invited_full_name: str = Field(..., min_length=2, max_length=120)
    staff_role: HospitalSubRole
    department_id: int | None = None
    specialty: str | None = Field(default=None, max_length=80)
    qualification: str | None = Field(default=None, max_length=120)
    expires_in_hours: int = Field(default=72, ge=1, le=720)


class StaffInvitationAcceptIn(BaseModel):
    token: str = Field(..., min_length=16, max_length=255)
    full_name: str | None = Field(default=None, min_length=2, max_length=120)
    password: str | None = Field(default=None, min_length=8, max_length=72)
    phone: str | None = Field(default=None, max_length=40)
    specialty: str | None = Field(default=None, max_length=80)
    qualification: str | None = Field(default=None, max_length=120)


class StaffMembershipRoleUpdateIn(BaseModel):
    staff_role: HospitalSubRole
    department_id: int | None = None


class StaffMembershipStatusActionIn(BaseModel):
    reason: str | None = Field(default=None, max_length=500)


class DoctorCredentialSubmitIn(BaseModel):
    medical_registration_number: str = Field(..., min_length=2, max_length=120)
    issuing_council_or_authority: str = Field(..., min_length=2, max_length=160)
    specialty: str = Field(..., min_length=2, max_length=80)
    qualification: str = Field(..., min_length=2, max_length=120)
    department_id: int | None = None
    valid_from: str | None = Field(default=None, max_length=40)
    valid_until: str | None = Field(default=None, max_length=40)
    notes: str | None = Field(default=None, max_length=1000)


class DoctorCredentialReviewIn(BaseModel):
    review_notes: str | None = Field(default=None, max_length=1000)


# ==============================================================================
# Physical Hospital Resources, Bed Allocation & Patient Encounters (Prompt 06)
# ==============================================================================

WardType = Literal["EMERGENCY", "ICU", "GENERAL", "OBSERVATION", "SPECIALTY", "OTHER"]
WardOperationalStatus = Literal["ACTIVE", "LIMITED", "CLOSED", "ARCHIVED"]
RoomType = Literal["BAY", "ISOLATION", "PRIVATE", "SEMI_PRIVATE", "ICU_POD", "PROCEDURE", "WARD_AREA", "OTHER"]
RoomOperationalStatus = Literal["ACTIVE", "CLEANING", "MAINTENANCE", "CLOSED", "ARCHIVED"]
PhysicalResourceType = Literal["ER_BED", "ICU_BED", "OT", "CT_SCANNER", "CATH_LAB", "VENTILATOR"]
PhysicalUnitOperationalStatus = Literal[
    "OPERATIONAL", "CLEANING", "MAINTENANCE", "NON_OPERATIONAL", "CLOSED", "SUSPENDED"
]
StaffingStatus = Literal["STAFFED", "UNSTAFFED", "UNKNOWN"]
InventoryTrackingMode = Literal["AGGREGATE_ONLY", "UNIT_TRACKED"]
EncounterType = Literal["EMERGENCY_REFERRAL", "EMERGENCY_WALK_IN", "OBSERVATION", "INPATIENT", "TRANSFER"]
EncounterStatus = Literal[
    "EXPECTED", "ARRIVED", "REGISTERED", "ACTIVE", "ADMITTED", "TRANSFERRED", "DISCHARGED", "CLOSED", "CANCELLED"
]


class WardCreateIn(BaseModel):
    department_id: int
    ward_name: str = Field(..., min_length=2, max_length=120)
    ward_code: str = Field(..., min_length=1, max_length=40)
    ward_type: WardType = "GENERAL"
    floor: str | None = Field(default=None, max_length=40)
    operational_status: Literal["ACTIVE", "LIMITED", "CLOSED"] = "ACTIVE"


class WardUpdateIn(BaseModel):
    ward_name: str | None = Field(default=None, min_length=2, max_length=120)
    ward_type: WardType | None = None
    floor: str | None = Field(default=None, max_length=40)
    operational_status: WardOperationalStatus | None = None


class RoomCreateIn(BaseModel):
    ward_id: int
    room_number: str = Field(..., min_length=1, max_length=40)
    room_name: str = Field(..., min_length=1, max_length=120)
    room_type: RoomType = "BAY"
    operational_status: Literal["ACTIVE", "CLEANING", "MAINTENANCE", "CLOSED"] = "ACTIVE"


class RoomUpdateIn(BaseModel):
    room_name: str | None = Field(default=None, min_length=1, max_length=120)
    room_type: RoomType | None = None
    operational_status: RoomOperationalStatus | None = None


class PhysicalUnitCreateIn(BaseModel):
    department_id: int
    ward_id: int | None = None
    room_id: int | None = None
    unit_code: str = Field(..., min_length=1, max_length=60)
    unit_name: str = Field(..., min_length=1, max_length=120)
    resource_type: PhysicalResourceType
    operational_status: PhysicalUnitOperationalStatus = "OPERATIONAL"
    staffing_status: StaffingStatus = "UNKNOWN"
    freshness_window_minutes: int = Field(default=60, ge=5, le=1440)
    notes: str | None = Field(default=None, max_length=1000)


class PhysicalUnitUpdateIn(BaseModel):
    ward_id: int | None = None
    room_id: int | None = None
    unit_name: str | None = Field(default=None, min_length=1, max_length=120)
    operational_status: PhysicalUnitOperationalStatus | None = None
    staffing_status: StaffingStatus | None = None
    freshness_window_minutes: int | None = Field(default=None, ge=5, le=1440)
    notes: str | None = Field(default=None, max_length=1000)
    reason: str | None = Field(default=None, max_length=500)


class PhysicalUnitAttestIn(BaseModel):
    operational_status: PhysicalUnitOperationalStatus = "OPERATIONAL"
    staffing_status: StaffingStatus = "STAFFED"
    freshness_window_minutes: int | None = Field(default=None, ge=5, le=1440)
    reason: str | None = Field(default=None, max_length=500)
    notes: str | None = Field(default=None, max_length=500)


class InventoryModeUpdateIn(BaseModel):
    tracking_mode: InventoryTrackingMode


FeeStatus = Literal["NOT_RECORDED", "PENDING", "RECORDED", "NOT_APPLICABLE"]
AdmissionDisposition = Literal["UNDER_OBSERVATION", "ADMITTED", "NOT_ADMITTED", "TRANSFERRED", "CANCELLED"]


class EncounterCreateIn(BaseModel):
    patient_id: int | None = None
    emergency_case_id: int | None = None
    encounter_type: EncounterType = "EMERGENCY_WALK_IN"
    temporary_display_name: str | None = Field(default=None, max_length=160)
    temporary_phone: str | None = Field(default=None, max_length=40)
    temporary_demographics_notes: str | None = Field(default=None, max_length=1000)
    department_id: int | None = None
    ward_id: int | None = None
    room_id: int | None = None
    operational_notes: str | None = Field(default=None, max_length=1000)
    fee_status: FeeStatus | None = None


class EncounterRegisterIn(BaseModel):
    patient_id: int | None = None
    temporary_display_name: str | None = Field(default=None, max_length=160)
    temporary_phone: str | None = Field(default=None, max_length=40)
    temporary_demographics_notes: str | None = Field(default=None, max_length=1000)
    department_id: int | None = None
    ward_id: int | None = None
    room_id: int | None = None
    operational_notes: str | None = Field(default=None, max_length=1000)
    encounter_status: EncounterStatus | None = None
    fee_status: FeeStatus | None = None
    generate_reception_token: bool = False


class EncounterDispositionIn(BaseModel):
    admission_disposition: AdmissionDisposition
    disposition_reason: str = Field(..., min_length=2, max_length=500)
    release_allocated_bed: bool = True
    turnaround_state: Literal["AVAILABLE", "CLEANING"] = "CLEANING"


class AllocationCreateIn(BaseModel):
    physical_resource_unit_id: int
    patient_encounter_id: int | None = None
    emergency_case_id: int | None = None
    resource_reservation_id: int | None = None
    occupy_immediately: bool = False
    notes: str | None = Field(default=None, max_length=500)


class AllocationReassignIn(BaseModel):
    new_physical_resource_unit_id: int
    reason: str = Field(..., min_length=2, max_length=500)


class AllocationReleaseIn(BaseModel):
    release_reason: str = Field(..., min_length=2, max_length=160)
    mark_cleaning: bool = True
    mark_maintenance: bool = False
    notes: str | None = Field(default=None, max_length=500)


class EncounterTransferIn(BaseModel):
    to_department_id: int | None = None
    to_ward_id: int | None = None
    to_room_id: int | None = None
    to_bed_id: int | None = None
    movement_reason: str = Field(..., min_length=2, max_length=255)
    clinical_authorization_ref: str | None = Field(default=None, max_length=120)
    clinical_transfer_authorization_id: int | None = None
    authorized_by_doctor_user_id: int | None = None


# ==============================================================================
# Doctor Roster, Availability, Clinical Assignment, Assessment & Consultation (Prompt 07)
# ==============================================================================

DoctorDesignation = Literal[
    "JUNIOR_DOCTOR", "RESIDENT", "MEDICAL_OFFICER", "SPECIALIST", "SENIOR_SPECIALIST", "CONSULTANT"
]
ShiftType = Literal["MORNING", "AFTERNOON", "NIGHT", "ON_CALL", "CUSTOM"]
ShiftStatus = Literal["SCHEDULED", "ACTIVE", "COMPLETED", "CANCELLED"]
ShiftAvailabilityStatus = Literal["AVAILABLE", "ON_CALL", "BUSY", "OFF_DUTY", "UNAVAILABLE", "UNKNOWN"]
DoctorOperationalAvailability = Literal[
    "AVAILABLE",
    "ASSIGNMENT_PENDING",
    "EXAMINING_PATIENT",
    "IN_CONSULTATION",
    "IN_PROCEDURE",
    "IN_OPERATION_THEATRE",
    "ON_CALL",
    "TEMPORARILY_UNAVAILABLE",
    "OFF_DUTY",
    "UNKNOWN",
]
AssignmentType = Literal[
    "INITIAL_ASSESSMENT",
    "PRIMARY_TREATING",
    "SPECIALIST_CONSULTATION",
    "SENIOR_REVIEW",
    "CLINICAL_HANDOVER",
]
AssessmentType = Literal["INITIAL_ASSESSMENT", "SPECIALIST_FINDINGS", "REASSESSMENT", "HANDOVER_REVIEW"]
ConsultationUrgency = Literal["ROUTINE", "URGENT", "EMERGENT"]


class DoctorDesignationUpdateIn(BaseModel):
    designation: DoctorDesignation
    department_id: int | None = None
    experience_years: int | None = Field(default=None, ge=0, le=70)


class DoctorShiftCreateIn(BaseModel):
    department_id: int | None = None
    shift_start: datetime
    shift_end: datetime
    shift_type: ShiftType = "CUSTOM"
    availability_status: ShiftAvailabilityStatus = "AVAILABLE"
    timezone_name: str = Field(default="UTC", min_length=1, max_length=64)
    on_call: bool = False
    notes: str | None = Field(default=None, max_length=500)


class DoctorShiftUpdateIn(BaseModel):
    department_id: int | None = None
    shift_start: datetime | None = None
    shift_end: datetime | None = None
    shift_type: ShiftType | None = None
    availability_status: ShiftAvailabilityStatus | None = None
    shift_status: ShiftStatus | None = None
    timezone_name: str | None = Field(default=None, min_length=1, max_length=64)
    on_call: bool | None = None
    notes: str | None = Field(default=None, max_length=500)


class DoctorAvailabilityUpdateIn(BaseModel):
    availability_status: DoctorOperationalAvailability
    current_department_id: int | None = None
    reported_location_label: str | None = Field(default=None, max_length=160)
    assigned_location_label: str | None = Field(default=None, max_length=160)
    reason: str | None = Field(default=None, max_length=500)


class DoctorAssignmentCreateIn(BaseModel):
    patient_encounter_id: int
    doctor_id: int
    assignment_type: AssignmentType = "INITIAL_ASSESSMENT"
    department_id: int | None = None
    is_exclusive_commitment: bool = False
    assignment_reason: str | None = Field(default=None, max_length=500)


class DoctorAssignmentDeclineIn(BaseModel):
    reason: str = Field(..., min_length=2, max_length=500)


class DoctorAssignmentCompleteIn(BaseModel):
    notes: str | None = Field(default=None, max_length=1000)


class DoctorAssignmentCancelIn(BaseModel):
    reason: str = Field(..., min_length=2, max_length=500)


class ClinicalAssessmentCreateIn(BaseModel):
    doctor_assignment_id: int | None = None
    assessment_type: AssessmentType = "INITIAL_ASSESSMENT"
    presenting_complaint: str | None = None
    reported_history: str | None = None
    caregiver_observations: str | None = None
    historical_context_notes: str | None = None
    examination_observations: str | None = None
    documented_vitals: dict | None = None
    clinician_findings: str | None = None
    clinician_recorded_priority: int | None = Field(default=None, ge=1, le=5)
    assessment_notes: str | None = None
    consultation_requirements: str | None = None
    next_coordination_actions: str | None = None


class ClinicalAssessmentUpdateIn(BaseModel):
    presenting_complaint: str | None = None
    reported_history: str | None = None
    caregiver_observations: str | None = None
    historical_context_notes: str | None = None
    examination_observations: str | None = None
    documented_vitals: dict | None = None
    clinician_findings: str | None = None
    clinician_recorded_priority: int | None = Field(default=None, ge=1, le=5)
    assessment_notes: str | None = None
    consultation_requirements: str | None = None
    next_coordination_actions: str | None = None


class ClinicalAssessmentAmendIn(BaseModel):
    amendment_reason: str = Field(..., min_length=3, max_length=500)
    presenting_complaint: str | None = None
    reported_history: str | None = None
    caregiver_observations: str | None = None
    historical_context_notes: str | None = None
    examination_observations: str | None = None
    documented_vitals: dict | None = None
    clinician_findings: str | None = None
    clinician_recorded_priority: int | None = Field(default=None, ge=1, le=5)
    assessment_notes: str | None = None
    consultation_requirements: str | None = None
    next_coordination_actions: str | None = None


class SpecialistConsultationCreateIn(BaseModel):
    source_assessment_id: int | None = None
    requested_specialty: str = Field(..., min_length=2, max_length=80)
    requested_department_id: int | None = None
    requested_designation: DoctorDesignation | None = None
    clinician_recorded_urgency: ConsultationUrgency = "URGENT"
    clinical_reason: str = Field(..., min_length=3, max_length=1500)
    handover_notes: str | None = Field(default=None, max_length=2000)
    transfer_of_primary_care: bool = False


class SpecialistConsultationAssignIn(BaseModel):
    doctor_id: int
    reason: str | None = Field(default=None, max_length=500)


class SpecialistConsultationClarifyIn(BaseModel):
    clarification_notes: str = Field(..., min_length=2, max_length=1000)


class SpecialistConsultationDeclineIn(BaseModel):
    reason: str = Field(..., min_length=2, max_length=500)


class SpecialistConsultationCompleteIn(BaseModel):
    specialist_findings: str = Field(..., min_length=3, max_length=3000)
    completion_notes: str | None = Field(default=None, max_length=1500)
    accept_primary_care_transfer: bool = False


class ClinicalTransferAuthCreateIn(BaseModel):
    source_assessment_id: int | None = None
    target_department_id: int | None = None
    target_ward_id: int | None = None
    target_resource_type: PhysicalResourceType | None = None
    clinical_reason: str = Field(..., min_length=3, max_length=1500)
    expires_in_minutes: int | None = Field(default=180, ge=5, le=1440)


class ClinicalTransferAuthRevokeIn(BaseModel):
    reason: str = Field(..., min_length=2, max_length=500)


# ==============================================================================
# Prompt 09: Six-Agent Evidence-Grounded AI Intelligence Schemas
# ==============================================================================

class AiContextGenerateIn(BaseModel):
    emergency_case_id: int | None = None
    patient_id: int | None = None
    consultation_request_id: int | None = None
    operation_type: str = "CASE_SUMMARY"  # CASE_SUMMARY | INCIDENT_REFRESH | CONSULTATION_PACKET | HANDOVER_DRAFT
    recipient_hospital_id: int | None = None
    purpose: str | None = Field(default="Clinical care coordination", max_length=255)
    run_async: bool = False
    idempotency_key: str | None = Field(default=None, max_length=100)


class AiTaskCancelIn(BaseModel):
    reason: str | None = Field(default="Cancelled by requester", max_length=500)



