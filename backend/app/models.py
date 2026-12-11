"""Firestore document model compatibility surface.

These stable Python types mirror the former relational entities while preserving
the existing API-facing integer identifiers. Documents live in the named
Firestore collections and contain no SQLAlchemy mappings or relationships.
"""
from __future__ import annotations

from datetime import datetime, timezone

from .db import FirestoreModel, model_class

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


_collections = {
    "User": "users",
    "Hospital": "hospitals",
    "HospitalDepartment": "hospital_departments",
    "HospitalCapability": "hospital_capabilities",
    "Doctor": "doctors",
    "SpecialistAvailability": "specialist_availabilities",
    "Patient": "patients",
    "PatientClinicalFact": "patient_clinical_facts",
    "ClinicalProvenance": "clinical_provenance",
    "MedicalReport": "medical_reports",
    "HospitalResource": "hospital_resources",
    "ResourceStatusHistory": "resource_status_history",
    "EmergencyCase": "emergency_cases",
    "ReferralRequest": "referral_requests",
    "ReferralResponse": "referral_responses",
    "ResourceReservation": "resource_reservations",
    "EmergencyIncidentReport": "emergency_incident_reports",
    "ClinicalHandover": "clinical_handovers",
    "HandoverAcknowledgement": "handover_acknowledgements",
    "Notification": "notifications",
    "ActivityLog": "activity_logs",
    "EmergencyOutcome": "emergency_outcomes",
    "DischargeSummary": "discharge_summaries",
    "MedicationReconciliation": "medication_reconciliations",
    "FollowUpPlan": "follow_up_plans",
    "Household": "households",
    "HouseholdAccountMembership": "household_account_memberships",
    "HouseholdMember": "household_members",
    "HouseholdInvitation": "household_invitations",
    "CaregiverRelationship": "caregiver_relationships",
    "PatientAccessGrant": "patient_access_grants",
    "ConsentRecord": "consent_records",
    "AccessAuditEvent": "access_audit_events",
    "EmergencyCaseAccessGrant": "emergency_case_access_grants",
    "PrescriptionRecord": "prescriptions",
    "MedicationReminderSchedule": "medication_reminder_schedules",
    "MedicationReminderOccurrence": "medication_reminder_occurrences",
    "CareNote": "care_notes",
    "CareTask": "care_tasks",
    "Appointment": "appointments",
    "HospitalOnboardingApplication": "hospital_onboarding_applications",
    "InstitutionalVerificationDocument": "institutional_verification_documents",
    "HospitalVerificationEvent": "hospital_verification_events",
    "HospitalStaffMembership": "hospital_staff_memberships",
    "HospitalStaffInvitation": "hospital_staff_invitations",
    "DoctorCredential": "doctor_credentials",
    "HospitalWard": "hospital_wards",
    "HospitalRoom": "hospital_rooms",
    "PhysicalResourceUnit": "physical_resource_units",
    "PatientEncounter": "patient_encounters",
    "ResourceAllocation": "resource_allocations",
    "PatientMovementHistory": "patient_movement_history",
    "DoctorOperationalStatus": "doctor_operational_status",
    "DoctorAssignment": "doctor_assignments",
    "DoctorAssignmentHistory": "doctor_assignment_history",
    "ClinicalAssessment": "clinical_assessments",
    "SpecialistConsultationRequest": "specialist_consultation_requests",
    "ClinicalTransferAuthorization": "clinical_transfer_authorizations",
    "EmergencyInformationSharingGrant": "emergency_information_sharing_grants",
    "EmergencySharingDelivery": "emergency_sharing_deliveries",
    "EmergencyLocationUpdate": "emergency_location_updates",
    "MedicalDocumentChunk": "medical_document_chunks",
    "MedicalTimelineEvent": "medical_timeline_events",
    "MedicalTimelineReview": "medical_timeline_reviews",
    "AiIntelligenceTask": "ai_intelligence_tasks",
    "AiContextDraft": "ai_context_drafts",
}

for _name, _collection in _collections.items():
    globals()[_name] = model_class(_name, _collection)
