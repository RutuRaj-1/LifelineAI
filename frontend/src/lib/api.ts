const BASE = "/api";

export class ApiError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

function token(): string | null {
  return localStorage.getItem("ll_token");
}

async function req<T>(path: string, opts: RequestInit = {}): Promise<T> {
  const headers: Record<string, string> = { ...(opts.headers as Record<string, string>) };
  const t = token();
  if (t) headers["Authorization"] = `Bearer ${t}`;
  const isForm = opts.body instanceof FormData;
  if (!isForm && opts.body) headers["Content-Type"] = "application/json";
  const controller = opts.signal ? null : new AbortController();
  const timeoutId = controller ? window.setTimeout(() => controller.abort(), 20000) : null;
  let res: Response;
  try {
    res = await fetch(`${BASE}${path}`, {
      ...opts,
      headers,
      signal: opts.signal || controller?.signal,
    });
  } catch (err) {
    if (err instanceof DOMException && err.name === "AbortError") {
      throw new ApiError(504, "Server request timed out. Check backend / Cloud Firestore availability.");
    }
    throw err;
  } finally {
    if (timeoutId !== null) window.clearTimeout(timeoutId);
  }
  if (res.status === 204) return undefined as T;
  const data = await res.json().catch(() => null);
  if (!res.ok) {
    const rawDetail = data && (data.detail ?? data.message);
    let msg = `Request failed (${res.status})`;
    if (typeof rawDetail === "string" && rawDetail.trim()) {
      msg = rawDetail;
    } else if (Array.isArray(rawDetail) && rawDetail.length > 0) {
      msg = rawDetail
        .map((item: any) => {
          if (typeof item === "string") return item;
          const loc = Array.isArray(item?.loc) ? item.loc.slice(1).join(".") : "";
          return loc && item?.msg ? `${loc}: ${item.msg}` : item?.msg || JSON.stringify(item);
        })
        .join("; ");
    } else if (rawDetail && typeof rawDetail === "object") {
      msg = JSON.stringify(rawDetail);
    }
    throw new ApiError(res.status, msg);
  }
  return data as T;
}

export const api = {
  get: <T,>(path: string) => req<T>(path),
  post: <T,>(path: string, body?: unknown) => req<T>(path, { method: "POST", body: body ? JSON.stringify(body) : undefined }),
  put: <T,>(path: string, body?: unknown) => req<T>(path, { method: "PUT", body: body ? JSON.stringify(body) : undefined }),
  patch: <T,>(path: string, body?: unknown) => req<T>(path, { method: "PATCH", body: body ? JSON.stringify(body) : undefined }),
  delete: <T,>(path: string) => req<T>(path, { method: "DELETE" }),
  postForm: <T,>(path: string, form: FormData) => req<T>(path, { method: "POST", body: form }),
  setToken: (t: string | null) => (t ? localStorage.setItem("ll_token", t) : localStorage.removeItem("ll_token")),
  getToken: token,
};

export type Role = "patient" | "doctor" | "hospital" | "family" | "applicant" | "admin";
export type EmergencyType = "stroke" | "cardiac" | "trauma" | "diabetic" | "accident" | "other";
export type CaseStatus =
  | "CREATED"
  | "INITIATED"
  | "INTAKE_IN_PROGRESS"
  | "COORDINATION_ACTIVE"
  | "REFERRAL_IN_PROGRESS"
  | "ACCEPTED"
  | "IN_TRANSIT"
  | "ARRIVED"
  | "HANDOVER_COMPLETED"
  | "COMPLETED"
  | "CLOSED"
  | "PATIENT_IDENTIFIED"
  | "SUMMARY_GENERATED"
  | "DOCTOR_ASSIGNED"
  | "ROOM_RESERVED"
  | "PATIENT_ARRIVED"
  | string;

export interface Me {
  id: number;
  email: string;
  google_email?: string | null;
  full_name: string;
  role: Role;
  patient_id: number | null;
  doctor_id: number | null;
  hospital_id: number | null;
  staff_role?: string | null;
  membership_status?: string | null;
  institutional_permissions?: string[];
  doctor_credential_status?: string | null;
}

export interface BriefItem { text: string; evidence: { report_id: number; title: string; date?: string; snippet: string; score?: number }[]; }
export interface AiSummary {
  major_diseases: BriefItem[]; current_medicines: BriefItem[]; allergies: BriefItem[];
  previous_surgeries: BriefItem[]; critical_risks: BriefItem[];
  reported_by_patient: { emergency_type: string; symptoms: string };
  sources: { report_id: number; title: string; date?: string }[];
  insufficient_records: boolean; generated_by: string; embedder: string; disclaimer: string;
}
export interface ChecklistItem { item: string; done: boolean; }
export interface CaseDetail {
  id: number; status: CaseStatus; priority: number; emergency_type: EmergencyType;
  lat: number; lng: number; current_lat: number | null; current_lng: number | null;
  eta_minutes: number | null; initial_eta_minutes: number | null; specialty: string | null;
  reserved_resources: string[]; created_at: string; updated_at: string;
  patient: { id: number; full_name: string; age?: number; gender?: string; blood_group?: string; phone?: string; emergency_contacts?: { name: string; phone: string; relation?: string }[] };
  hospital: { id: number; name: string; address: string; lat: number; lng: number; phone?: string } | null;
  doctor: { id: number; name: string; specialty: string } | null;
  summary_ready: boolean; symptoms?: string; checklist?: ChecklistItem[]; ai_summary?: AiSummary | null;
  encounter?: PatientEncounterItem | null;
}
export interface TimelineEntry { event: string; detail: string; actor: string; at: string; }
export interface PatientProfile {
  id: number; user_id?: number | null; full_name: string; email?: string | null; phone?: string; dob?: string; age?: number; gender?: string;
  blood_group?: string; address?: string; known_conditions?: string; known_allergies?: string;
  current_medications?: string; consent_ai_summary: boolean;
  emergency_contacts: { name: string; phone: string; relation?: string }[];
  family_code?: string | null;
  profile_type?: string;
  authority_type?: string;
  authority_verification_status?: string;
  managed_by_user_id?: number | null;
  is_dependent?: boolean;
  granted_scopes?: string[];
  can_manage_consent?: boolean;
  is_self_owner?: boolean;
  is_representative_manager?: boolean;
}
export interface ReportSummary {
  id: number;
  patient_id: number;
  title: string;
  report_type: string;
  report_date?: string;
  ocr_status: string;
  processing_status?: string;
  extraction_method?: string;
  page_count?: number | null;
  processed_at?: string | null;
  processing_error?: string | null;
  source_version?: number;
  chunk_count?: number;
  medical_extraction_status?: string | null;
  document_task_status?: string | null;
  medical_event_count?: number | null;
  document_summary_status?: string | null;
  document_highlights?: string[] | null;
  original_filename?: string;
  uploaded_at: string;
}

export const MEDICAL_REPORT_TYPES = {
  MEDICAL_HISTORY: "Medical History",
  PRESCRIPTION: "Prescription",
  LAB_REPORT: "Lab Report",
  RADIOLOGY_REPORT: "Radiology Report",
  DISCHARGE_SUMMARY: "Discharge Summary",
  CONSULTATION_REPORT: "Consultation Report",
  CLINICAL_ASSESSMENT: "Clinical Assessment",
  VACCINATION_RECORD: "Vaccination Record",
  OTHER: "Other",
} as const;

export interface DocumentHealthSummary {
  event_count: number;
  coverage_start: string | null;
  coverage_end: string | null;
  method: "EXTRACTIVE";
  delivery_history?: Array<{ id: number; case_id: number; hospital_name: string; created_at: string; status: string; categories: string[] }> | null;
  sharing_history: Array<{
    id: number;
    case_id: number;
    hospital_name: string | null;
    granted_at: string | null;
    categories: string[];
    approved_report_ids: number[];
    status: string;
  }> | null;
  evidence: Array<{
    id: number;
    category: string;
    excerpt: string;
    title: string;
    report_id: number;
    report_title: string;
    page: number | null;
    status: string;
    review_status: string;
    event_date: string | null;
  }>;
}

export interface LongitudinalSummaryView {
  status: string | null;
  stale: boolean;
  history: Array<{ version: number; created_at: string; generation_mode: string }>;
  current: {
    version: number;
    generated_at: string;
    generation_mode: "CONFIGURED_LLM" | "DETERMINISTIC_FALLBACK";
    model: string | null;
    review_status: string;
    highlights: Array<{ id: number; report_id?: number; report_title: string; excerpt: string; page?: number | null; title: string }>;
  } | null;
}
export interface DoctorSummary {
  id: number;
  user_id: number;
  name: string;
  specialty: string;
  qualification?: string;
  hospital_id: number;
  department_id?: number | null;
  department_name?: string | null;
  designation?: string | null;
  experience_years?: number | null;
  credential_status?: string | null;
  is_available: boolean;
}
export interface NotificationItem {
  id: number; case_id: number | null; patient_id?: number | null; entity_type?: string | null; entity_id?: number | null;
  title: string; message: string; channel: string; is_read: boolean; created_at: string;
}

// --- Prompt 04: Patient Health Vault Interfaces ---
export interface ClinicalProvenance {
  id: number;
  clinical_fact_id: number;
  source_type: "PATIENT_ENTERED" | "FAMILY_REPORTED" | "OCR_EXTRACTED" | "HOSPITAL_IMPORTED" | "DOCTOR_VERIFIED" | "OTHER" | "LEGACY_IMPORT";
  source_report_id?: number | null;
  source_reference?: string | null;
  source_excerpt?: string | null;
  extracted_at?: string;
  verification_status: "UNVERIFIED" | "REVIEWED" | "VERIFIED" | "REJECTED" | "SUPERSEDED";
  verified_by_user_id?: number | null;
  verified_at?: string | null;
  verification_notes?: string | null;
}

export interface ClinicalFact {
  id: number;
  patient_id: number;
  fact_type: "CONDITION" | "ALLERGY" | "MEDICATION" | "SURGERY" | "DEVICE" | "RISK" | "OTHER";
  fact_code?: string | null;
  fact_value: string;
  normalized_value?: string | null;
  clinical_status: string;
  effective_from?: string | null;
  effective_to?: string | null;
  created_at?: string;
  updated_at?: string;
  provenance_records: ClinicalProvenance[];
}

export interface HealthTimelineEvent {
  id: string;
  event_type: "REPORT_UPLOADED" | "CLINICAL_FACT" | "EMERGENCY_VISIT" | "EMERGENCY_INCIDENT" | string;
  title: string;
  description: string;
  event_date: string | null;
  event_end_date?: string | null;
  date_precision?: string;
  approximate_date?: boolean;
  original_date_text?: string;
  source_page?: number | null;
  supporting_sources?: Array<{ report_id: number; title: string; page: number | null; excerpt: string; event_id: number }>;
  recorded_at: string;
  source_reference?: string | null;
  provenance_source?: string | null;
  verification_status?: string | null;
  has_supporting_document: boolean;
  report_id?: number | null;
  metadata?: Record<string, unknown>;
}

export interface HealthTimelineResponse {
  events: HealthTimelineEvent[];
  total: number;
  limit: number;
  offset: number;
}

export interface HealthVaultOverview {
  patient: PatientProfile;
  total_reports: number;
  total_facts: number;
  conditions_count: number;
  allergies_count: number;
  medications_count: number;
  surgeries_count: number;
  latest_report_date?: string | null;
  latest_timeline_event?: string | null;
  verification_summary: Record<string, number>;
  recent_reports: ReportSummary[];
  recent_facts: ClinicalFact[];
  health_summary: {
    recorded_conditions: string[];
    recorded_allergies: string[];
    recorded_medications: string[];
    recorded_surgeries: string[];
    total_source_documents: number;
    disclaimer: string;
  };
}

export interface HospitalProfile {
  id: number;
  name: string;
  address: string;
  city: string;
  phone?: string | null;
  lat?: number | null;
  lng?: number | null;
  status: "DRAFT" | "SUBMITTED" | "UNDER_REVIEW" | "VERIFIED" | "REJECTED" | "SUSPENDED" | "INACTIVE";
  operational_status?: string;
  hospital_type: string;
  contact_email?: string | null;
  verification_notes?: string | null;
  verified_at?: string | null;
  created_at?: string | null;
  updated_at?: string | null;
  department_count: number;
  capability_count: number;
}

export interface HospitalDepartment {
  id: number;
  hospital_id: number;
  department_name: string;
  department_code: string;
  description?: string | null;
  operational_status: "ACTIVE" | "INACTIVE" | "LIMITED";
  contact_information?: string | null;
  created_at?: string | null;
  updated_at?: string | null;
}

export interface HospitalCapability {
  id: number;
  hospital_id: number;
  department_id?: number | null;
  department_name?: string | null;
  capability_code: string;
  capability_name: string;
  capability_category: string;
  description?: string | null;
  availability_mode: "24_7" | "ON_CALL" | "BUSINESS_HOURS" | "CONDITIONAL";
  verification_status: "UNVERIFIED" | "PENDING_REVIEW" | "REVIEWED" | "VERIFIED" | "REJECTED" | "SUPERSEDED" | "SUSPENDED";
  verified_by_user_id?: number | null;
  verified_at?: string | null;
  verification_notes?: string | null;
  verification_source?: string | null;
  created_at?: string | null;
  updated_at?: string | null;
}

export interface HospitalRegistryResponse {
  total: number;
  limit: number;
  offset: number;
  items: HospitalProfile[];
  disclaimer: string;
}

export interface OperationalResource {
  id: number;
  hospital_id: number;
  department_id?: number | null;
  department_name?: string | null;
  resource_type: string;
  total: number;
  physical_capacity: number;
  tracking_mode?: string;
  staffed_capacity: number | null;
  occupied_count: number;
  cleaning_count?: number;
  maintenance_count: number;
  active_reserved_holds: number;
  usable_capacity: number;
  available: number;
  operational_status: "FUNCTIONAL" | "LIMITED" | "MAINTENANCE" | "NON_OPERATIONAL" | "UNSTAFFED" | "UNKNOWN" | string;
  freshness_status: "FRESH" | "STALE" | "UNKNOWN" | "SUSPENDED";
  status_source: string;
  last_verified_at?: string | null;
  freshness_window_minutes: number;
  updated_at?: string | null;
}

export interface ResourceStatusHistory {
  id: number;
  hospital_resource_id?: number | null;
  physical_resource_unit_id?: number | null;
  previous_status?: string | null;
  new_status: string;
  previous_staffing_status?: string | null;
  new_staffing_status?: string | null;
  previous_available_count?: number | null;
  new_available_count: number;
  verification_source: string;
  verified_by_user_id?: number | null;
  verified_at?: string | null;
  remarks?: string | null;
  reason?: string | null;
  created_at?: string | null;
}

export interface ResourceHistoryResponse {
  resource_id: number;
  resource_type: string;
  total: number;
  limit: number;
  offset: number;
  items: ResourceStatusHistory[];
}


// --- Prompt 07 Multi-Hospital Referral Interfaces & Endpoints ---

export interface ReferralResponseItem {
  id: number;
  referral_request_id: number;
  responding_user_id?: number | null;
  responding_user_name?: string | null;
  response_type: "DISPATCHED" | "ACCEPT" | "DECLINE" | "REQUEST_CLARIFICATION" | "CLARIFICATION_PROVIDED" | "CANCEL" | "EXPIRED" | string;
  response_notes?: string | null;
  reason_code?: string | null;
  responded_at?: string | null;
  created_at?: string | null;
}

export interface ReferralPatientSummary {
  full_name?: string | null;
  age?: number | null;
  gender?: string | null;
  blood_group?: string | null;
  emergency_type?: string | null;
  priority?: number | null;
  symptoms?: string | null;
  specialty?: string | null;
  sharing_status?: string | null;
  shared_categories?: string[];
  clinical_facts?: Array<{
    fact_type: string;
    fact_value: string;
    provenance_sources: string[];
  }>;
}

export interface ReferralJourneySummary {
  journey_state: string;
  location_sharing_status: string;
  is_approaching: boolean;
  is_stale: boolean;
  last_location_at?: string | null;
  accuracy_meters?: number | null;
  remaining_distance_km?: number | null;
  eta_minutes?: number | null;
}

export interface HospitalIncomingJourneyItem extends HospitalIncomingJourneyResponse {
  referral_id?: number;
  request_reference?: string;
  patient_display_name?: string;
  emergency_type?: string;
}

export interface HospitalIncomingJourneysListResponse {
  hospital_id: number;
  hospital_name?: string | null;
  hospital_city?: string | null;
  hospital_lat?: number | null;
  hospital_lng?: number | null;
  journeys: HospitalIncomingJourneyItem[];
}

export interface CommandCentreCategoryMetric {
  resource_type: string;
  usable: number | null;
  physical: number | null;
  occupied: number;
  reserved: number;
  cleaning: number;
  freshness_status: string;
  operational_status: string;
}

export interface HospitalCommandCentreSummaryResponse {
  hospital: {
    id: number;
    name: string;
    city?: string | null;
    lat?: number | null;
    lng?: number | null;
    status: string;
    operational_status: string;
  };
  beds_summary: {
    total_physical_beds: number;
    occupied_beds: number;
    reserved_beds: number;
    cleaning_beds: number;
    unavailable_or_unstaffed_beds: number;
  };
  categories: {
    ER_BED: CommandCentreCategoryMetric;
    ICU_BED: CommandCentreCategoryMetric;
    GENERAL_BED: CommandCentreCategoryMetric;
    VENTILATOR: CommandCentreCategoryMetric;
    OXYGEN_SUPPORT: CommandCentreCategoryMetric;
  };
  incoming_requests_count: number;
  pending_requests_count: number;
  active_encounters_count: number;
  any_stale_resources: boolean;
  last_attested_at?: string | null;
  resources: OperationalResource[];
}

export interface HospitalIncomingJourneyResponse {
  emergency_case_id: number;
  hospital_id: number;
  hospital_name?: string | null;
  hospital_lat?: number | null;
  hospital_lng?: number | null;
  request_status?: string | null;
  reservation_status?: string | null;
  journey_state: string;
  is_stale: boolean;
  is_approaching: boolean;
  location_sharing_status: "ACTIVE" | "STOPPED_OR_REVOKED" | string;
  latest_lat?: number | null;
  latest_lng?: number | null;
  accuracy_meters?: number | null;
  location_source?: string | null;
  last_location_at?: string | null;
  remaining_distance_km?: number | null;
  eta_minutes?: number | null;
}

export interface ReferralItem {
  id: number;
  emergency_case_id: number;
  hospital_id: number;
  hospital_name?: string | null;
  hospital_city?: string | null;
  hospital_address?: string | null;
  hospital_phone?: string | null;
  hospital_emergency_phone?: string | null;
  hospital_lat?: number | null;
  hospital_lng?: number | null;
  request_reference: string;
  request_round: number;
  request_origin?: "PATIENT_PREARRIVAL" | "CAREGIVER_PREARRIVAL" | "CLINICIAN_REFERRAL" | "INTER_HOSPITAL_TRANSFER" | string;
  initiated_by_user_id?: number | null;
  is_general_intake?: boolean;
  sharing_grant_id?: number | null;
  status: "DRAFT" | "SENT" | "REVIEWING" | "CLARIFICATION_REQUIRED" | "ACCEPTED" | "DECLINED" | "CANCELLED" | "EXPIRED" | string;
  requested_resource_type?: string | null;
  priority?: number | null;
  notes?: string | null;
  requested_at?: string | null;
  response_deadline?: string | null;
  responded_at?: string | null;
  is_active_acceptance: boolean;
  decline_reason_code?: string | null;
  clarification_notes?: string | null;
  responses: ReferralResponseItem[];
  patient_summary?: ReferralPatientSummary | null;
  journey_summary?: ReferralJourneySummary | null;
  shared_packet?: Record<string, any> | null;
  active_reservation_id?: number | null;
  active_reservation_status?: string | null;
  physical_allocation?: ResourceAllocationItem | null;
  created_at?: string | null;
  updated_at?: string | null;
}

export interface IncomingReferralsResponse {
  hospital_id: number;
  total: number;
  limit: number;
  offset: number;
  items: ReferralItem[];
}

export interface EligibleHospitalResourceSummary {
  resource_type: string;
  usable_capacity: number;
  staffed_capacity?: number | null;
  operational_status: string;
  freshness_status: "FRESH" | "STALE" | "UNKNOWN" | "SUSPENDED";
  is_confirmed_fresh: boolean;
}

export interface EligibleHospitalItem {
  hospital_id: number;
  hospital_name: string;
  city?: string | null;
  address?: string | null;
  phone?: string | null;
  eligibility_status: string;
  is_eligible: boolean;
  reasons: string[];
  verified_capabilities: string[];
  resource_summary?: EligibleHospitalResourceSummary | null;
  is_dispatched: boolean;
  referral_request_id?: number | null;
  current_referral_status?: string | null;
}

export interface ReferralEligibilityResponse {
  emergency_case_id: number;
  emergency_type: string;
  specialty?: string | null;
  requested_resource_type: string;
  referral_round: number;
  total_hospitals_evaluated: number;
  eligible_hospitals: EligibleHospitalItem[];
}

export const referralApi = {
  getEligibility: (emergencyId: number, requestedResourceType = "ICU_BED") =>
    api.get<ReferralEligibilityResponse>(`/emergency/${emergencyId}/referral-eligibility?requested_resource_type=${encodeURIComponent(requestedResourceType)}`),

  broadcast: (emergencyId: number, payload: {
    hospital_ids: number[];
    requested_resource_type?: string;
    priority?: number;
    notes?: string;
    response_timeout_minutes?: number;
    idempotency_key?: string;
  }) => api.post<{ emergency_case_id: number; dispatched_count: number; referrals: ReferralItem[] }>(`/emergency/${emergencyId}/referrals`, payload),

  getCaseReferrals: (emergencyId: number) =>
    api.get<{ emergency_case_id: number; referral_round: number; total: number; referrals: ReferralItem[] }>(`/emergency/${emergencyId}/referrals`),

  getIncoming: (statusFilter?: string, limit = 50, offset = 0) => {
    const params = new URLSearchParams();
    if (statusFilter) params.append("status_filter", statusFilter);
    params.append("limit", String(limit));
    params.append("offset", String(offset));
    return api.get<IncomingReferralsResponse>(`/hospital/referrals/incoming?${params.toString()}`);
  },

  getDetail: (referralId: number) =>
    api.get<ReferralItem>(`/hospital/referrals/${referralId}`),

  review: (referralId: number) =>
    api.post<ReferralItem>(`/hospital/referrals/${referralId}/review`),

  accept: (referralId: number, notes?: string, allocatedResourceType?: string) =>
    api.post<ReferralItem>(`/hospital/referrals/${referralId}/accept`, {
      notes,
      allocated_resource_type: allocatedResourceType || undefined,
    }),

  decline: (referralId: number, reason_code: string, notes?: string) =>
    api.post<ReferralItem>(`/hospital/referrals/${referralId}/decline`, { reason_code, notes }),

  requestClarification: (referralId: number, question: string) =>
    api.post<ReferralItem>(`/hospital/referrals/${referralId}/clarification`, { question }),

  respondClarification: (referralId: number, answer: string) =>
    api.post<ReferralItem>(`/referrals/${referralId}/clarifications/respond`, { answer }),

  cancel: (referralId: number, reason?: string) =>
    api.post<ReferralItem>(`/referrals/${referralId}/cancel`, { reason }),

  getIncomingJourney: (caseId: number) =>
    api.get<HospitalIncomingJourneyResponse>(`/hospital/cases/${caseId}/journey`),

  getAllIncomingJourneys: () =>
    api.get<HospitalIncomingJourneysListResponse>("/hospital/incoming-journeys"),

  getCommandCentreSummary: () =>
    api.get<HospitalCommandCentreSummaryResponse>("/hospital/command-centre/summary"),
};

// ==============================================================================
// Prompt 08: Emergency Orchestration & Clinical Handover API
// ==============================================================================

export interface IncidentReportItem {
  id: number;
  emergency_case_id: number;
  reporter_user_id?: number | null;
  reporter_user_name?: string | null;
  reporter_type: string;
  reporter_role?: string | null;
  report_type: string;
  reported_text: string;
  observed_at?: string | null;
  received_at: string;
  location_latitude?: number | null;
  location_longitude?: number | null;
  location_accuracy_meters?: number | null;
  verification_status: string;
  parent_report_id?: number | null;
  idempotency_key?: string | null;
  audio_storage_url?: string | null;
  audio_download_path?: string | null;
  audio_mime_type?: string | null;
  audio_duration_seconds?: number | null;
  transcribed_text?: string | null;
  transcription_status?: string | null;
  transcription_provenance?: string | null;
  created_at: string;
}

export interface EmergencySharingGrantItem {
  id: number;
  emergency_case_id: number;
  patient_id: number;
  recipient_hospital_id: number;
  recipient_hospital_name?: string | null;
  granted_by_user_id?: number | null;
  granted_by_name?: string | null;
  approved_categories: string[];
  approved_report_ids: number[];
  purpose?: string | null;
  grant_status: "ACTIVE" | "REVOKED" | "EXPIRED" | string;
  granted_at: string;
  expires_at?: string | null;
  revoked_at?: string | null;
  revoked_by_user_id?: number | null;
  revocation_reason?: string | null;
}

export interface DiscoveredHospitalItem {
  hospital_id: number;
  hospital_name: string;
  hospital_type: string;
  verification_status?: string;
  operational_status?: string;
  city?: string | null;
  address?: string | null;
  phone?: string | null;
  emergency_phone?: string | null;
  lat?: number | null;
  lng?: number | null;
  distance_km?: number | null;
  distance_type: "STRAIGHT_LINE_DISTANCE" | "UNAVAILABLE" | string;
  readiness_status: "FRESH" | "STALE" | "UNKNOWN" | "LIMITED_OR_UNAVAILABLE" | string;
  last_verified_at?: string | null;
  oxygen_units_usable?: number;
  staffing_readiness?: {
    available_doctors: number;
    verified_doctors: number;
    active_staff_count: number;
    status: "AVAILABLE" | "ON_CALL" | "UNKNOWN" | string;
  };
  ranking_labels?: string[];
  active_departments: string[];
  verified_capabilities: Array<{ code: string; name: string; category: string }>;
  resource_summaries: Array<{
    resource_type: string;
    total?: number;
    staffed_capacity?: number | null;
    occupied_count?: number;
    maintenance_count?: number;
    cleaning_count?: number;
    active_holds?: number;
    usable_capacity: number;
    operational_status: string;
    freshness_status: string;
    last_verified_at?: string | null;
  }>;
  latest_request_id?: number | null;
  latest_request_status?: string | null;
}

export interface EmergencyHospitalDiscoveryResponse {
  emergency_case_id: number;
  has_patient_coordinates: boolean;
  patient_lat?: number | null;
  patient_lng?: number | null;
  location_source?: string | null;
  total: number;
  hospitals: DiscoveredHospitalItem[];
  disclaimer: string;
}

export interface TravelEstimateResponse {
  emergency_case_id: number;
  hospital_id?: number | null;
  hospital_name?: string | null;
  patient_lat?: number | null;
  patient_lng?: number | null;
  hospital_lat?: number | null;
  hospital_lng?: number | null;
  available: boolean;
  distance_type: "ROUTE_DISTANCE" | "STRAIGHT_LINE_DISTANCE" | "UNAVAILABLE" | string;
  eta_source: "GEOAPIFY_ROUTING" | "OSRM_ROUTING" | "LIVE_TRAFFIC_API" | "ROUTING_API" | "UNAVAILABLE" | string;
  routing_provider?: string;
  straight_line_km?: number | null;
  route_distance_km?: number | null;
  eta_minutes?: number | null;
  route_geometry?: Array<[number, number]> | null;
  calculated_at?: string | null;
  route_error?: string | null;
  notice: string;
}

export interface JourneySnapshot {
  journey_id?: string | null;
  journey_state:
    | "NOT_STARTED"
    | "TRAVELLING"
    | "APPROACHING"
    | "LOCATION_STALE"
    | "TRACKING_PAUSED"
    | "ARRIVAL_REPORTED"
    | "ARRIVAL_CONFIRMED"
    | "CANCELLED"
    | "ENDED"
    | string;
  raw_journey_state?: string;
  target_hospital_id?: number | null;
  location_sharing_authorized: boolean;
  journey_started_at?: string | null;
  journey_ended_at?: string | null;
  journey_tracking_paused_at?: string | null;
  last_location_at?: string | null;
  accuracy_meters?: number | null;
  location_source?: string | null;
  subject_type?: string | null;
  remaining_distance_km?: number | null;
  is_stale: boolean;
  is_approaching: boolean;
  approaching_notified_at?: string | null;
  stale_threshold_seconds?: number;
  approaching_threshold_meters?: number;
}

export interface EmergencyWorkspaceResponse {
  emergency_case: CaseDetail;
  journey?: JourneySnapshot;
  can_cancel_emergency?: boolean;
  initiated_by_user_id?: number | null;
  location_source?: string | null;
  patient_context: {
    patient_id: number;
    full_name?: string | null;
    granted_scopes: string[];
    dob?: string | null;
    gender?: string | null;
    blood_group?: string | null;
    contact_phone?: string | null;
    known_allergies?: string | null;
    known_conditions?: string | null;
    current_medications?: string | null;
    allergies: Array<{ id: number; value: string; clinical_status?: string; source: string }>;
    conditions: Array<{ id: number; value: string; clinical_status?: string; effective_from?: string | null; source: string }>;
    medications: Array<{ id: number; medication_name: string; dosage?: string | null; frequency?: string | null; status?: string }>;
    reports: Array<{ id: number; title: string; report_type: string; report_date?: string | null }>;
  };
  incidents: IncidentReportItem[];
  location_updates: Array<{
    id: number;
    lat: number;
    lng: number;
    accuracy_meters?: number | null;
    location_source: string;
    subject_type: string;
    location_note?: string | null;
    recorded_at: string;
    reported_by_name?: string | null;
  }>;
  sharing_grants: EmergencySharingGrantItem[];
  prearrival_requests: ReferralItem[];
  confirmed_receiving_hospital?: {
    hospital_id: number;
    name: string;
    address?: string | null;
    city?: string | null;
    phone?: string | null;
    emergency_phone?: string | null;
    lat?: number | null;
    lng?: number | null;
    accepted_referral_reference?: string | null;
    reserved_resource_type?: string | null;
    assigned_doctor_name?: string | null;
    encounter_status?: string | null;
    ward_bed_label?: string | null;
  } | null;
  milestones: Array<{ key: string; label: string; done: boolean }>;
  activity_timeline: Array<{ id: number; event: string; detail: string; actor?: string | null; created_at: string }>;
  non_replacement_notice: string;
}

export interface ClinicalHandoverItem {
  id: number;
  emergency_case_id: number;
  version: number;
  status: string;
  handover_data: Record<string, any>;
  is_current_approved: boolean;
  approved_by_user_id?: number | null;
  approved_by_name?: string | null;
  approved_at?: string | null;
  approval_notes?: string | null;
  rejection_reason?: string | null;
  acknowledgements_count?: number;
  created_at: string;
}

export interface HandoverAcknowledgementItem {
  id: number;
  emergency_case_id: number;
  hospital_id: number;
  hospital_name?: string | null;
  handover_id: number;
  handover_version?: number | null;
  acknowledged_by_user_id: number;
  acknowledged_by_name?: string | null;
  acknowledged_at: string;
  status: string;
  operational_remarks?: string | null;
}

export const emergencyOrchApi = {
  triggerSos: (data: {
    emergency_type: string;
    symptoms?: string;
    lat?: number | null;
    lng?: number | null;
    patient_id?: number;
    household_id?: number;
    origin_type?: string;
    location_source?: string;
    location_accuracy_meters?: number;
    idempotency_key?: string;
  }) => api.post<CaseDetail>("/emergency/sos", data),

  getWorkspace: (caseId: number) =>
    api.get<EmergencyWorkspaceResponse>(`/emergency/${caseId}/workspace`),

  updateLocation: (
    caseId: number,
    data: {
      lat: number;
      lng: number;
      location_source?: string;
      location_accuracy_meters?: number;
      subject_type?: string;
      location_note?: string;
      client_timestamp_ms?: number;
      journey_id?: string | null;
    }
  ) =>
    api.patch<{
      ok: boolean;
      accepted?: boolean;
      throttled?: boolean;
      reason?: string | null;
      approaching_triggered?: boolean;
      lat: number;
      lng: number;
      source: string;
      accuracy_meters?: number | null;
      journey?: JourneySnapshot;
    }>(`/emergency/${caseId}/location`, data),

  getJourney: (caseId: number) =>
    api.get<{ emergency_case_id: number; journey: JourneySnapshot }>(`/emergency/${caseId}/journey`),

  startJourney: (
    caseId: number,
    data: {
      hospital_id: number;
      requested_resource_type?: string;
      is_general_intake?: boolean;
      notes?: string;
      response_timeout_minutes?: number;
      share_with_requested_hospital?: boolean;
      share_journey_location?: boolean;
      approved_categories?: string[];
      approved_report_ids?: number[];
      sharing_expires_in_minutes?: number;
      idempotency_key?: string;
      preview_revision?: string;
      switch_hospital?: boolean;
      switch_reason?: string;
    }
  ) =>
    api.post<{ emergency_case_id: number; journey: JourneySnapshot; requests: ReferralItem[] }>(
      `/emergency/${caseId}/journey/start`,
      data
    ),

  pauseJourney: (caseId: number, reason?: string) =>
    api.post<{ emergency_case_id: number; journey: JourneySnapshot }>(`/emergency/${caseId}/journey/pause`, { reason }),

  resumeJourney: (caseId: number, reason?: string) =>
    api.post<{ emergency_case_id: number; journey: JourneySnapshot }>(`/emergency/${caseId}/journey/resume`, { reason }),

  reportArrival: (caseId: number, reason?: string) =>
    api.post<{ emergency_case_id: number; journey: JourneySnapshot }>(
      `/emergency/${caseId}/journey/report-arrival`,
      { reason }
    ),

  discoverHospitals: (
    caseId: number,
    params?: { radius_km?: number; city?: string; capability?: string; resource_type?: string; limit?: number }
  ) => {
    const sp = new URLSearchParams();
    if (params?.radius_km) sp.append("radius_km", String(params.radius_km));
    if (params?.city) sp.append("city", params.city);
    if (params?.capability) sp.append("capability", params.capability);
    if (params?.resource_type) sp.append("resource_type", params.resource_type);
    if (params?.limit) sp.append("limit", String(params.limit));
    const qs = sp.toString();
    return api.get<EmergencyHospitalDiscoveryResponse>(`/emergency/${caseId}/hospital-discovery${qs ? `?${qs}` : ""}`);
  },

  getTravelEstimate: (caseId: number, hospitalId?: number) => {
    const qs = hospitalId ? `?hospital_id=${hospitalId}` : "";
    return api.get<TravelEstimateResponse>(`/emergency/${caseId}/travel-estimate${qs}`);
  },

  uploadAudioIncident: (caseId: number, formData: FormData) =>
    api.postForm<IncidentReportItem>(`/emergency/${caseId}/incidents/audio`, formData),

  getInformationSharing: (caseId: number) =>
    api.get<{ emergency_case_id: number; grants: EmergencySharingGrantItem[] }>(`/emergency/${caseId}/information-sharing`),

  createInformationSharing: (
    caseId: number,
    data: {
      recipient_hospital_id: number;
      approved_categories: string[];
      approved_report_ids?: number[];
      purpose?: string;
      expires_in_minutes?: number;
    }
  ) => api.post<EmergencySharingGrantItem>(`/emergency/${caseId}/information-sharing`, data),

  revokeInformationSharing: (caseId: number, grantId: number, reason?: string) =>
    api.post<EmergencySharingGrantItem>(`/emergency/${caseId}/information-sharing/${grantId}/revoke`, { reason }),

  sendPreArrivalRequests: (
    caseId: number,
    data: {
      hospital_ids: number[];
      requested_resource_type?: string;
      is_general_intake?: boolean;
      notes?: string;
      response_timeout_minutes?: number;
      share_with_requested_hospitals?: boolean;
      approved_categories?: string[];
      approved_report_ids?: number[];
      sharing_expires_in_minutes?: number;
      idempotency_key?: string;
      preview_revisions?: Record<number, string>;
    }
  ) => api.post<{ emergency_case_id: number; count: number; requests: ReferralItem[] }>(`/emergency/${caseId}/prearrival-requests`, data),

  previewPreArrivalRequests: (caseId: number, data: {
    hospital_ids: number[];
    approved_categories: string[];
    approved_report_ids: number[];
  }) => api.post<{ previews: Array<{ hospital_name: string; revision: string; packet: Record<string, unknown> & { recipient_hospital_id: number } }> }>(
    `/emergency/${caseId}/prearrival-requests/preview`, data,
  ),

  cancelPreArrivalRequest: (caseId: number, referralId: number, reason?: string) =>
    api.post<ReferralItem>(`/emergency/${caseId}/prearrival-requests/${referralId}/cancel`, { reason }),

  cancelEmergency: (caseId: number, reason?: string) =>
    api.post<CaseDetail>(`/emergency/${caseId}/cancel`, { reason }),

  clarifyPreArrivalRequest: (caseId: number, referralId: number, answer: string) =>
    api.post<ReferralItem>(`/emergency/${caseId}/prearrival-requests/${referralId}/clarify`, { answer }),

  submitIncident: (
    caseId: number,
    data: {
      reported_text: string;
      reporter_type?: string;
      report_type?: string;
      observed_at?: string;
      location_latitude?: number;
      location_longitude?: number;
      location_accuracy_meters?: number;
      parent_report_id?: number;
      idempotency_key?: string;
    }
  ) => api.post<IncidentReportItem>(`/emergency/${caseId}/incidents`, data),

  getIncidents: (caseId: number) =>
    api.get<IncidentReportItem[]>(`/emergency/${caseId}/incidents`),

  generateHandover: (caseId: number, notes?: string) =>
    api.post<ClinicalHandoverItem>(`/emergency/${caseId}/handover/generate`, { notes }),

  getHandover: (caseId: number) =>
    api.get<ClinicalHandoverItem>(`/emergency/${caseId}/handover`),

  getHandoverVersion: (caseId: number, handoverId: number) =>
    api.get<ClinicalHandoverItem>(`/emergency/${caseId}/handover/${handoverId}`),

  approveHandover: (caseId: number, handoverId: number, notes?: string) =>
    api.post<ClinicalHandoverItem>(`/emergency/${caseId}/handover/${handoverId}/approve`, { approval_notes: notes }),

  rejectHandover: (caseId: number, handoverId: number, reason: string) =>
    api.post<ClinicalHandoverItem>(`/emergency/${caseId}/handover/${handoverId}/reject`, { rejection_reason: reason }),

  recordArrival: (caseId: number, remarks?: string) =>
    api.post<CaseDetail>(`/emergency/${caseId}/arrival`, { remarks }),

  acknowledgeHandover: (caseId: number, handoverId: number, remarks?: string) =>
    api.post<HandoverAcknowledgementItem>(`/emergency/${caseId}/handover/acknowledge`, {
      handover_id: handoverId,
      operational_remarks: remarks,
    }),
};

// --- Prompt 10: Post-Emergency Continuity & Outcome Interfaces ---
export interface EmergencyOutcome {
  id: number;
  emergency_case_id: number;
  encounter_id?: number | null;
  hospital_id?: number | null;
  hospital_name?: string | null;
  disposition: "DISCHARGED" | "ADMITTED" | "TRANSFERRED" | "OBSERVATION" | "DECEASED" | "LEFT_AGAINST_ADVICE" | "OTHER" | string;
  disposition_notes?: string | null;
  admitted_department?: string | null;
  transferred_to_facility?: string | null;
  outcome_at: string;
  recorded_by_user_id?: number | null;
  recorded_by_name?: string | null;
  verified_by_user_id?: number | null;
  verified_by_name?: string | null;
  verified_at?: string | null;
  verification_status: "UNVERIFIED" | "REVIEWED" | "CLINICIAN_VERIFIED" | "VERIFIED" | "AMENDED" | "SUPERSEDED" | string;
  version: number;
  amendment_reason?: string | null;
  source_references?: Array<Record<string, unknown>>;
  created_at: string;
  updated_at: string;
}

export interface DischargeSummary {
  id: number;
  emergency_case_id: number;
  encounter_id?: number | null;
  patient_id: number;
  hospital_id?: number | null;
  hospital_name?: string | null;
  version: number;
  status: "DRAFT" | "PENDING_REVIEW" | "PENDING_PHYSICIAN_APPROVAL" | "APPROVED" | "REJECTED" | "SUPERSEDED" | string;
  source_report_id?: number | null;
  source_ai_draft_id?: number | null;
  generation_mode?: string | null;
  primary_diagnosis?: string | null;
  secondary_diagnoses?: string[];
  procedures_performed?: string[];
  treatment_summary?: string | null;
  clinical_course?: string | null;
  discharge_condition?: string | null;
  precautions?: string[];
  dietary_restrictions?: string[];
  follow_up_instructions?: string | null;
  discharge_date?: string | null;
  summary_data?: Record<string, any>;
  evidence_citations?: { source: string; text?: string }[];
  missing_data_warnings?: string[];
  non_diagnostic_disclaimer?: string;
  approved_by_user_id?: number | null;
  approved_by_doctor_id?: number | null;
  approved_by_name?: string | null;
  approved_at?: string | null;
  approval_notes?: string | null;
  rejection_reason?: string | null;
  is_current_approved: boolean;
  created_at: string;
  updated_at: string;
}

export interface MedicationReconciliationItem {
  id: number;
  emergency_case_id: number;
  encounter_id?: number | null;
  patient_id?: number;
  hospital_name?: string | null;
  medication_name: string;
  dosage?: string | null;
  route?: string | null;
  frequency?: string | null;
  reconciliation_status?: "CONTINUE" | "START" | "STOP" | "CHANGE" | string;
  action?: "CONTINUE" | "START" | "STOP" | "CHANGE" | string;
  clinical_reason?: string | null;
  clinical_indication?: string | null;
  source_type?: string;
  source?: string;
  effective_date?: string | null;
  promoted_prescription_id?: number | null;
  promoted_fact_id?: number | null;
  ambiguous_match_flagged?: boolean;
  verification_status?: string;
  status?: "PROPOSED" | "VERIFIED" | "REJECTED" | string;
  verified_by_user_id?: number | null;
  verified_by_doctor_id?: number | null;
  verified_by_name?: string | null;
  verified_at?: string | null;
  verification_notes?: string | null;
  promoted_clinical_fact_id?: number | null;
  created_at?: string;
  updated_at?: string;
}

export interface FollowUpPlanItem {
  id: number;
  emergency_case_id: number;
  encounter_id?: number | null;
  patient_id?: number;
  hospital_id?: number | null;
  hospital_name?: string | null;
  department_name?: string | null;
  specialty: string;
  provider_name?: string | null;
  timeframe?: string | null;
  timeframe_text?: string | null;
  scheduled_date?: string | null;
  instructions: string;
  coordinating_party?: string;
  status: "PLANNED" | "APPOINTMENT_REQUESTED" | "SCHEDULED" | "COMPLETED" | "CANCELLED" | string;
  verified_by_user_id?: number | null;
  verified_by_name?: string | null;
  verified_at?: string | null;
  completion_notes?: string | null;
  completed_at?: string | null;
  created_at?: string;
  updated_at?: string;
}

export interface EmergencyHistoryItem {
  case_id: number;
  emergency_type: string;
  status: string;
  priority: number;
  created_at: string;
  completed_at?: string | null;
  hospital_id?: number | null;
  hospital_name?: string | null;
  hospital_address?: string | null;
  outcome?: {
    id: number;
    disposition: string;
    disposition_notes: string;
    outcome_at: string;
    verification_status: string;
    version: number;
  } | null;
  discharge_summary?: {
    id: number;
    version: number;
    status: string;
    primary_diagnosis: string;
    discharge_condition: string;
    discharge_date: string;
    precautions?: string[];
    is_current_approved: boolean;
  } | null;
  follow_up_count: number;
  medication_count: number;
}

export const postEmergencyApi = {
  // Outcomes
  recordOutcome: (caseId: number, data: { disposition: string; disposition_notes: string; admitted_department?: string; transferred_to_facility?: string; encounter_id?: number; idempotency_key?: string }) =>
    api.post<EmergencyOutcome>(`/emergency/${caseId}/outcome`, data),
  verifyOutcome: (caseId: number, outcomeId: number, verificationNotes?: string) =>
    api.post<EmergencyOutcome>(`/emergency/${caseId}/outcome/${outcomeId}/verify`, { approved: true, verification_notes: verificationNotes }),
  amendOutcome: (caseId: number, data: { disposition: string; disposition_notes: string; amendment_reason: string; admitted_department?: string; transferred_to_facility?: string }) =>
    api.patch<EmergencyOutcome>(`/emergency/${caseId}/outcome`, data),
  getOutcome: (caseId: number) =>
    api.get<EmergencyOutcome | null>(`/emergency/${caseId}/outcome`),

  // Discharge Documents & Summaries
  uploadDischargeDocument: (caseId: number, form: FormData) =>
    api.postForm<{ report_id: number; title: string; ocr_status: string; processing_status?: string; extraction_method?: string; page_count?: number; processing_error?: string; discharge_summary_id: number; version: number; status: string }>(`/emergency/${caseId}/discharge-documents`, form),
  listDischargeDocuments: (caseId: number) =>
    api.get<{ id: number; title: string; report_type: string; original_filename?: string; ocr_status: string; report_date?: string; uploaded_at: string }[]>(`/emergency/${caseId}/discharge-documents`),
  generateDischargeSummary: (caseId: number, data?: { primary_diagnosis?: string; treatment_summary?: string; clinical_course?: string; discharge_condition?: string; follow_up_instructions?: string; precautions?: string[]; dietary_restrictions?: string[]; source_report_id?: number }) =>
    api.post<DischargeSummary>(`/emergency/${caseId}/discharge-summary/generate`, data || {}),
  getDischargeSummary: (caseId: number) =>
    api.get<DischargeSummary | null>(`/emergency/${caseId}/discharge-summary`),
  approveDischargeSummary: (caseId: number, summaryId: number, notes?: string) =>
    api.post<DischargeSummary>(`/emergency/${caseId}/discharge-summary/${summaryId}/approve`, { approval_notes: notes }),
  rejectDischargeSummary: (caseId: number, summaryId: number, reason: string) =>
    api.post<DischargeSummary>(`/emergency/${caseId}/discharge-summary/${summaryId}/reject`, { rejection_reason: reason }),

  // Medication Reconciliation
  createMedicationReconciliation: (caseId: number, data: { medication_name: string; dosage: string; route?: string; frequency?: string; action: string; clinical_indication?: string; source?: string }) =>
    api.post<MedicationReconciliationItem>(`/emergency/${caseId}/medication-reconciliation`, data),
  listMedicationReconciliations: (caseId: number) =>
    api.get<MedicationReconciliationItem[]>(`/emergency/${caseId}/medication-reconciliation`),
  verifyMedicationReconciliation: (caseId: number, itemId: number, approved: boolean, notes?: string) =>
    api.post<MedicationReconciliationItem>(`/emergency/${caseId}/medication-reconciliation/${itemId}/verify`, { approved, verification_notes: notes }),

  // Follow-Up Plans
  createFollowUpPlan: (caseId: number, data: { specialty: string; instructions: string; provider_name?: string; timeframe?: string; scheduled_date?: string }) =>
    api.post<FollowUpPlanItem>(`/emergency/${caseId}/follow-ups`, data),
  listFollowUpPlans: (caseId: number) =>
    api.get<FollowUpPlanItem[]>(`/emergency/${caseId}/follow-ups`),
  updateFollowUpStatus: (followUpId: number, data: { status: string; completion_notes?: string; scheduled_date?: string }) =>
    api.patch<FollowUpPlanItem>(`/follow-ups/${followUpId}`, data),

  // Longitudinal Patient Continuity Views
  getPatientEmergencyHistory: (patientId?: number) =>
    api.get<EmergencyHistoryItem[]>(`/patient/emergency-history${patientId ? `?patient_id=${patientId}` : ""}`),
  getPatientDischargeSummaries: (patientId?: number) =>
    api.get<DischargeSummary[]>(`/patient/discharge-summaries${patientId ? `?patient_id=${patientId}` : ""}`),
  getPatientMedications: (patientId?: number) =>
    api.get<MedicationReconciliationItem[]>(`/patient/medication-reconciliation${patientId ? `?patient_id=${patientId}` : ""}`),
  getPatientFollowUps: (patientId?: number) =>
    api.get<FollowUpPlanItem[]>(`/patient/follow-ups${patientId ? `?patient_id=${patientId}` : ""}`),
};

// ==============================================================================
// Development Series 2.0 — Prompt 03: Households, Identities & Caregiver Access
// ==============================================================================

export interface HouseholdAccountMembershipItem {
  id: number;
  household_id: number;
  user_id: number;
  user_name?: string | null;
  user_email?: string | null;
  membership_role: "OWNER" | "MEMBER" | string;
  status: string;
  joined_at: string;
  left_at?: string | null;
}

export interface HouseholdMemberItem {
  id: number;
  household_id: number;
  patient_id: number;
  display_name?: string | null;
  profile_type?: string | null;
  user_id?: number | null;
  managed_by_user_id?: number | null;
  relationship_label: string;
  is_primary_member: boolean;
  status: string;
  added_by_user_id?: number | null;
  created_at: string;
}

export interface HouseholdDetail {
  id: number;
  name: string;
  created_by_user_id?: number | null;
  status: string;
  my_membership_role?: "OWNER" | "MEMBER" | null;
  member_count: number;
  account_count: number;
  created_at: string;
  updated_at: string;
  account_memberships?: HouseholdAccountMembershipItem[];
  members?: HouseholdMemberItem[];
}

export interface HouseholdInvitationItem {
  id: number;
  household_id: number;
  household_name?: string | null;
  invited_email: string | null;
  reusable?: boolean;
  accepted_count?: number;
  intended_membership_role: "OWNER" | "MEMBER" | string;
  relationship_label: string;
  status: "PENDING" | "ACCEPTED" | "DECLINED" | "REVOKED" | "EXPIRED" | string;
  expires_at: string;
  invited_by_user_id: number;
  accepted_by_user_id?: number | null;
  accepted_at?: string | null;
  declined_at?: string | null;
  revoked_at?: string | null;
  created_at: string;
  invitation_token?: string;
}

export interface CaregiverRelationshipItem {
  id: number;
  patient_id: number;
  caregiver_user_id: number;
  caregiver_name?: string | null;
  caregiver_email?: string | null;
  relationship_type: string;
  status: "PENDING_APPROVAL" | "ACTIVE" | "REJECTED" | "REVOKED" | string;
  requested_scopes: string[];
  request_notes?: string | null;
  requested_by_user_id: number;
  approved_by_user_id?: number | null;
  approved_at?: string | null;
  rejected_by_user_id?: number | null;
  rejected_at?: string | null;
  rejection_reason?: string | null;
  revoked_at?: string | null;
  created_at: string;
}

export interface PatientAccessGrantItem {
  id: number;
  patient_id: number;
  grantee_user_id: number;
  grantee_name?: string | null;
  grantee_email?: string | null;
  caregiver_relationship_id?: number | null;
  scope: string;
  status: "ACTIVE" | "REVOKED" | "EXPIRED" | string;
  granted_by_user_id: number;
  granted_at: string;
  valid_from: string;
  valid_until?: string | null;
  revoked_at?: string | null;
  revocation_reason?: string | null;
  notes?: string | null;
}

export interface ConsentRecordItem {
  id: number;
  patient_id: number;
  actor_user_id?: number | null;
  subject_user_id?: number | null;
  consent_type: string;
  action: string;
  scope_snapshot?: string | null;
  authority_basis?: string | null;
  notes?: string | null;
  created_at: string;
}

export const householdApi = {
  getScopes: () => api.get<{ implemented_scopes: string[]; reserved_future_scopes: string[] }>("/access-scopes"),

  listHouseholds: () => api.get<HouseholdDetail[]>("/households"),
  createHousehold: (data: { name: string; include_self_profile?: boolean; relationship_label?: string }) =>
    api.post<HouseholdDetail>("/households", data),
  getHousehold: (id: number) => api.get<HouseholdDetail>(`/households/${id}`),
  updateHousehold: (id: number, data: { name?: string; status?: string }) =>
    api.patch<HouseholdDetail>(`/households/${id}`, data),
  addSelfMember: (householdId: number, relationship_label = "SELF") =>
    api.post<HouseholdMemberItem>(`/households/${householdId}/members/self`, { relationship_label }),
  removeMember: (householdId: number, memberId: number) =>
    api.delete<HouseholdMemberItem>(`/households/${householdId}/members/${memberId}`),

  listInvitations: (householdId: number) =>
    api.get<HouseholdInvitationItem[]>(`/households/${householdId}/invitations`),
  listPendingInvitations: () => api.get<HouseholdInvitationItem[]>("/household-invitations/pending"),
  createInvitation: (
    householdId: number,
    data: { invited_email?: string | null; reusable?: boolean; intended_membership_role?: "OWNER" | "MEMBER"; relationship_label?: string; expires_in_hours?: number }
  ) => api.post<HouseholdInvitationItem>(`/households/${householdId}/invitations`, data),
  acceptInvitation: (data: { token: string; attach_self_profile?: boolean; relationship_label?: string }) =>
    api.post<{ invitation: HouseholdInvitationItem; membership: HouseholdAccountMembershipItem }>("/household-invitations/accept", data),
  declineInvitation: (token: string) =>
    api.post<HouseholdInvitationItem>("/household-invitations/decline", { token }),
  revokeInvitation: (invitationId: number) =>
    api.post<HouseholdInvitationItem>(`/household-invitations/${invitationId}/revoke`, {}),

  listHealthProfiles: () => api.get<PatientProfile[]>("/health-profiles"),
  createSelfProfile: (data: { full_name?: string; phone?: string; dob?: string; gender?: string; blood_group?: string; address?: string }) =>
    api.post<PatientProfile>("/health-profiles/self", data),
  initializeMemberProfile: (householdId: number, targetUserId: number) =>
    api.post<{ patient: PatientProfile; household_member: HouseholdMemberItem }>(
      `/households/${householdId}/account-members/${targetUserId}/initialize-profile`,
      {}
    ),
  createDependentProfile: (
    householdId: number,
    data: {
      full_name: string;
      relationship_label: string;
      profile_type?: "DEPENDENT" | "REPRESENTATIVE_MANAGED";
      authority_type?: "PARENT_GUARDIAN" | "REPRESENTATIVE_DECLARED";
      acknowledge_authority: boolean;
      dob?: string;
      gender?: string;
      blood_group?: string;
      phone?: string;
      address?: string;
      known_conditions?: string;
      known_allergies?: string;
      current_medications?: string;
    }
  ) => api.post<{ patient: PatientProfile; household_member: HouseholdMemberItem }>(`/households/${householdId}/dependents`, data),
  updateHealthProfile: (patientId: number, data: Partial<PatientProfile>) =>
    api.patch<PatientProfile>(`/health-profiles/${patientId}`, data),

  listCaregivers: (patientId: number) =>
    api.get<CaregiverRelationshipItem[]>(`/health-profiles/${patientId}/caregivers`),
  requestCaregiverAccess: (
    patientId: number,
    data: { relationship_type: string; requested_scopes: string[]; request_notes?: string }
  ) => api.post<CaregiverRelationshipItem>(`/health-profiles/${patientId}/caregiver-requests`, data),
  approveCaregiverRequest: (
    requestId: number,
    data: { granted_scopes?: string[]; valid_until?: string | null; notes?: string }
  ) => api.post<{ relationship: CaregiverRelationshipItem; grants: PatientAccessGrantItem[] }>(`/caregiver-requests/${requestId}/approve`, data),
  rejectCaregiverRequest: (requestId: number, reason?: string) =>
    api.post<CaregiverRelationshipItem>(`/caregiver-requests/${requestId}/reject`, { reason }),

  listAccessGrants: (patientId: number) =>
    api.get<PatientAccessGrantItem[]>(`/health-profiles/${patientId}/access-grants`),
  grantAccess: (
    patientId: number,
    data: { grantee_user_id: number; scopes: string[]; relationship_type?: string; valid_until?: string | null; notes?: string }
  ) => api.post<PatientAccessGrantItem[]>(`/health-profiles/${patientId}/access-grants`, data),
  modifyAccessGrant: (grantId: number, data: { valid_until?: string | null; clear_expiry?: boolean; notes?: string }) =>
    api.patch<PatientAccessGrantItem>(`/access-grants/${grantId}`, data),
  revokeAccessGrant: (grantId: number, reason?: string) =>
    api.post<PatientAccessGrantItem>(`/access-grants/${grantId}/revoke`, { reason }),
  listConsentHistory: (patientId: number) =>
    api.get<ConsentRecordItem[]>(`/health-profiles/${patientId}/consent-history`),

  // Scoped Health Vault & Continuity Helpers
  getVault: (patientId: number) => api.get<HealthVaultOverview>(`/patient/health-vault?patient_id=${patientId}`),
  getFacts: (patientId: number) => api.get<ClinicalFact[]>(`/patient/clinical-facts?patient_id=${patientId}`),
  createFact: (patientId: number, data: { fact_type: string; fact_value: string; notes?: string }) =>
    api.post<ClinicalFact>(`/patient/clinical-facts?patient_id=${patientId}`, data),
  getReports: (patientId: number) => api.get<ReportSummary[]>(`/patient/medical-reports?patient_id=${patientId}`),
  getReport: (patientId: number, reportId: number) =>
    api.get<ReportSummary & { extracted_text?: string }>(`/patient/medical-reports/${reportId}?patient_id=${patientId}`),
  getDocumentHealthSummary: (patientId: number) =>
    api.get<DocumentHealthSummary>(`/patient/document-health-summary?patient_id=${patientId}`),
  getLongitudinalSummary: (patientId: number) =>
    api.get<LongitudinalSummaryView>(`/patient/longitudinal-summary?patient_id=${patientId}`),
  refreshLongitudinalSummary: (patientId: number) =>
    api.post(`/patient/longitudinal-summary?patient_id=${patientId}`, {}),
  reviewDocumentEvent: (patientId: number, eventId: number, decision: string, correctedTitle?: string) =>
    api.post(`/patient/document-events/${eventId}/review?patient_id=${patientId}`, {
      decision,
      corrected_title: correctedTitle,
    }),
  getReportProcessing: (reportId: number) =>
    api.get<{ report_id: number; processing_status: string; extraction_method: string; page_count?: number; processing_error?: string; chunk_count: number }>(
      `/patient/medical-reports/${reportId}/processing`
    ),
  retryReportProcessing: (reportId: number, reportType?: string) =>
    api.post<ReportSummary & { extracted_text?: string }>(`/patient/medical-reports/${reportId}/retry-processing?background=true`, { report_type: reportType }),
  uploadReport: (patientId: number, form: FormData) => {
    form.set("patient_id", String(patientId));
    return api.postForm<ReportSummary>("/report/upload", form);
  },
  getEmergencyHistory: (patientId: number) => api.get<EmergencyHistoryItem[]>(`/patient/emergency-history?patient_id=${patientId}`),
  getFollowUps: (patientId: number) => api.get<FollowUpPlanItem[]>(`/patient/follow-ups?patient_id=${patientId}`),
  getTimeline: (patientId: number, category?: string, limit = 40, sort = "newest") => {
    const q = new URLSearchParams({ patient_id: String(patientId), limit: String(limit), sort });
    if (category) q.set("category", category);
    return api.get<{ events: HealthTimelineEvent[]; total: number }>(`/patient/health-timeline?${q.toString()}`);
  },
};

// ==============================================================================
// Development Series 2.0 — Prompt 04: Everyday Family Care API
// ==============================================================================

export interface PrescriptionRecordItem {
  id: number;
  patient_id: number;
  source_report_id?: number | null;
  medication_reconciliation_id?: number | null;
  medication_clinical_fact_id?: number | null;
  recorded_by_user_id: number;
  recorded_by_name?: string | null;
  medication_name: string;
  dosage?: string | null;
  frequency?: string | null;
  route?: string | null;
  instructions?: string | null;
  prescribing_clinician_name?: string | null;
  prescription_date?: string | null;
  source_type: string;
  verification_status: "UNVERIFIED" | "CLINICIAN_VERIFIED" | string;
  status: "ACTIVE" | "STOPPED" | "REPLACED" | "ARCHIVED" | string;
  review_required: boolean;
  notes?: string | null;
  created_at: string;
  updated_at: string;
}

export interface MedicationReminderScheduleItem {
  id: number;
  patient_id: number;
  prescription_record_id?: number | null;
  medication_clinical_fact_id?: number | null;
  medication_name: string;
  display_instructions?: string | null;
  scheduled_local_time: string;
  reminder_times: string[];
  timezone: string;
  recurrence_type: "ONCE" | "DAILY" | "WEEKDAYS" | string;
  recurrence_days?: number[] | null;
  start_date: string;
  end_date?: string | null;
  status: "ACTIVE" | "PAUSED" | "CANCELLED" | "COMPLETED" | string;
  review_flagged: boolean;
  review_reason?: string | null;
  effective_date?: string | null;
  sync_notice?: string | null;
  source_reconciliation_id?: number | null;
  created_by_user_id: number;
  created_by_name?: string | null;
  created_at: string;
}

export interface ReminderOccurrenceItem {
  id: number;
  schedule_id: number;
  patient_id: number;
  patient_name?: string | null;
  medication_name?: string | null;
  display_instructions?: string | null;
  timezone: string;
  due_at: string;
  local_date: string;
  local_time: string;
  status: "SCHEDULED" | "DUE" | "ACKNOWLEDGED" | "SKIPPED" | "MISSED" | "CANCELLED" | string;
  acknowledgement_type?: "DISMISSED" | "TAKEN_REPORTED" | null;
  notified_at?: string | null;
  acknowledged_at?: string | null;
  acknowledged_by_user_id?: number | null;
  acknowledged_by_name?: string | null;
  notes?: string | null;
}

export interface CareNoteItem {
  id: number;
  patient_id: number;
  household_id?: number | null;
  created_by_user_id: number;
  created_by_name?: string | null;
  updated_by_user_id?: number | null;
  updated_by_name?: string | null;
  title: string;
  content: string;
  category: string;
  visibility: "PRIVATE_AUTHOR" | "SHARED_CAREGIVERS" | string;
  status: "ACTIVE" | "ARCHIVED" | string;
  is_clinical_fact: boolean;
  provenance_source: string;
  created_at: string;
  updated_at: string;
}

export interface CareTaskItem {
  id: number;
  patient_id: number;
  patient_name?: string | null;
  household_id?: number | null;
  title: string;
  description?: string | null;
  category: string;
  assigned_to_user_id?: number | null;
  assigned_to_name?: string | null;
  created_by_user_id: number;
  created_by_name?: string | null;
  due_at?: string | null;
  priority: "LOW" | "NORMAL" | "HIGH" | "URGENT" | string;
  status: "PENDING" | "IN_PROGRESS" | "COMPLETED" | "CANCELLED" | string;
  is_overdue: boolean;
  completed_at?: string | null;
  completed_by_user_id?: number | null;
  completed_by_name?: string | null;
  completion_notes?: string | null;
  created_at: string;
}

export interface AppointmentItem {
  id: number;
  patient_id: number;
  patient_name?: string | null;
  household_id?: number | null;
  source_follow_up_plan_id?: number | null;
  linked_report_id?: number | null;
  provider_name?: string | null;
  hospital_id?: number | null;
  hospital_name?: string | null;
  specialty?: string | null;
  appointment_title: string;
  appointment_at: string;
  timezone: string;
  location?: string | null;
  notes?: string | null;
  source_type: string;
  is_provider_confirmed: boolean;
  status: "PLANNED" | "SCHEDULED" | "COMPLETED" | "CANCELLED" | string;
  reminder_minutes_before?: number | null;
  reminder_sent_at?: string | null;
  created_by_user_id: number;
  created_by_name?: string | null;
}

export interface MemberOverviewResponse {
  patient: PatientProfile;
  granted_scopes: string[];
  can_manage_consent: boolean;
  counts: Record<string, number | null>;
  upcoming_reminders: ReminderOccurrenceItem[];
  upcoming_appointments: AppointmentItem[];
  open_tasks: CareTaskItem[];
  recent_notes: CareNoteItem[];
  active_prescriptions: PrescriptionRecordItem[];
  active_emergency?: {
    case_id: number;
    status: string;
    emergency_type: string;
    created_at: string;
    hospital_name?: string | null;
  } | null;
}

export interface HouseholdCareOverviewResponse {
  household: {
    id: number;
    name: string;
    status: string;
    my_membership_role?: string | null;
    pending_invitations_count: number;
  };
  members: Array<{
    household_member_id: number;
    patient_id: number;
    display_name: string;
    relationship_label: string;
    profile_type: string;
    granted_scopes: string[];
    has_any_access: boolean;
  }>;
  account_members?: Array<{
    user_id: number;
    full_name: string;
    household_role: string;
    has_health_profile: boolean;
    has_household_profile_card?: boolean;
    patient_id?: number | null;
  }>;
  upcoming_appointments: AppointmentItem[];
  upcoming_reminders: ReminderOccurrenceItem[];
  outstanding_tasks: CareTaskItem[];
  active_emergencies: Array<{
    case_id: number;
    patient_id: number;
    patient_name: string;
    status: string;
    emergency_type: string;
    created_at: string;
  }>;
}

export const familyCareApi = {
  getHouseholdOverview: (householdId: number) =>
    api.get<HouseholdCareOverviewResponse>(`/households/${householdId}/care-overview`),
  getMemberOverview: (patientId: number) =>
    api.get<MemberOverviewResponse>(`/health-profiles/${patientId}/overview`),

  listPrescriptions: (patientId: number, includeArchived = false) =>
    api.get<PrescriptionRecordItem[]>(`/health-profiles/${patientId}/prescriptions?include_archived=${includeArchived}`),
  createPrescription: (patientId: number, data: {
    medication_name: string; dosage?: string; frequency?: string; route?: string;
    instructions?: string; prescribing_clinician_name?: string; prescription_date?: string;
    source_report_id?: number; medication_reconciliation_id?: number; medication_clinical_fact_id?: number; notes?: string;
  }) => api.post<PrescriptionRecordItem>(`/health-profiles/${patientId}/prescriptions`, data),
  updatePrescription: (prescriptionId: number, data: { status?: string; instructions?: string; notes?: string; dosage?: string; frequency?: string }) =>
    api.patch<PrescriptionRecordItem>(`/prescriptions/${prescriptionId}`, data),

  listReminderSchedules: (patientId: number) =>
    api.get<MedicationReminderScheduleItem[]>(`/health-profiles/${patientId}/medication-reminders`),
  createReminderSchedule: (patientId: number, data: {
    medication_name: string; display_instructions?: string; scheduled_local_time?: string;
    reminder_times?: string[]; timezone: string; recurrence_type: string;
    recurrence_days?: number[]; start_date?: string; end_date?: string;
    prescription_record_id?: number; medication_clinical_fact_id?: number;
  }) => api.post<MedicationReminderScheduleItem>(`/health-profiles/${patientId}/medication-reminders`, data),
  pauseReminder: (scheduleId: number) => api.post<MedicationReminderScheduleItem>(`/medication-reminders/${scheduleId}/pause`, {}),
  resumeReminder: (scheduleId: number) => api.post<MedicationReminderScheduleItem>(`/medication-reminders/${scheduleId}/resume`, {}),
  cancelReminder: (scheduleId: number) => api.post<MedicationReminderScheduleItem>(`/medication-reminders/${scheduleId}/cancel`, {}),
  listReminderOccurrences: (patientId: number, statusFilter?: string) => {
    const q = statusFilter ? `?status_filter=${encodeURIComponent(statusFilter)}` : "";
    return api.get<ReminderOccurrenceItem[]>(`/health-profiles/${patientId}/reminder-occurrences${q}`);
  },
  acknowledgeReminder: (occurrenceId: number, acknowledgement_type: "TAKEN_REPORTED" | "DISMISSED" = "TAKEN_REPORTED", notes?: string) =>
    api.post<ReminderOccurrenceItem>(`/reminder-occurrences/${occurrenceId}/acknowledge`, { acknowledgement_type, notes }),
  skipReminder: (occurrenceId: number, notes?: string) =>
    api.post<ReminderOccurrenceItem>(`/reminder-occurrences/${occurrenceId}/skip`, { notes }),

  listCareNotes: (patientId: number, category?: string, search?: string, includeArchived = false) => {
    const q = new URLSearchParams({ include_archived: String(includeArchived) });
    if (category) q.set("category", category);
    if (search) q.set("search", search);
    return api.get<CareNoteItem[]>(`/health-profiles/${patientId}/care-notes?${q.toString()}`);
  },
  createCareNote: (patientId: number, data: { title: string; content: string; category: string; visibility: string; household_id?: number }) =>
    api.post<CareNoteItem>(`/health-profiles/${patientId}/care-notes`, data),
  updateCareNote: (noteId: number, data: { title?: string; content?: string; category?: string; visibility?: string }) =>
    api.patch<CareNoteItem>(`/care-notes/${noteId}`, data),
  archiveCareNote: (noteId: number) => api.delete<CareNoteItem>(`/care-notes/${noteId}`),

  listCareTasks: (patientId: number, statusFilter?: string) => {
    const q = statusFilter ? `?status_filter=${encodeURIComponent(statusFilter)}` : "";
    return api.get<CareTaskItem[]>(`/health-profiles/${patientId}/care-tasks${q}`);
  },
  createCareTask: (patientId: number, data: {
    title: string; description?: string; category: string; assigned_to_user_id?: number;
    household_id?: number; due_at?: string; priority: string;
  }) => api.post<CareTaskItem>(`/health-profiles/${patientId}/care-tasks`, data),
  updateCareTask: (taskId: number, data: { status?: string; assigned_to_user_id?: number; priority?: string }) =>
    api.patch<CareTaskItem>(`/care-tasks/${taskId}`, data),
  completeCareTask: (taskId: number, completion_notes?: string) =>
    api.post<CareTaskItem>(`/care-tasks/${taskId}/complete`, { completion_notes }),

  listAppointments: (patientId: number, scopeFilter?: "upcoming" | "past") => {
    const q = scopeFilter ? `?scope_filter=${scopeFilter}` : "";
    return api.get<AppointmentItem[]>(`/health-profiles/${patientId}/appointments${q}`);
  },
  createAppointment: (patientId: number, data: {
    appointment_title: string; appointment_at: string; timezone: string;
    provider_name?: string; specialty?: string; location?: string; notes?: string;
    status?: string; source_follow_up_plan_id?: number; linked_report_id?: number;
    household_id?: number; reminder_minutes_before?: number;
  }) => api.post<AppointmentItem>(`/health-profiles/${patientId}/appointments`, data),
  updateAppointment: (appointmentId: number, data: {
    appointment_title?: string; appointment_at?: string; status?: string; notes?: string; location?: string;
  }) => api.patch<AppointmentItem>(`/appointments/${appointmentId}`, data),
};

// ==============================================================================
// Institutional Onboarding, Verification & Staff Management (Prompt 05)
// ==============================================================================

export interface InstitutionalVerificationDocumentItem {
  id: number;
  application_id: number;
  document_type: string;
  title: string;
  original_filename: string;
  mime_type?: string | null;
  file_size_bytes: number;
  verification_status: string;
  review_notes?: string | null;
  created_at?: string | null;
}

export interface VerificationEventItem {
  id: number;
  hospital_id?: number | null;
  application_id?: number | null;
  doctor_credential_id?: number | null;
  event_type: string;
  actor_user_id?: number | null;
  actor_role?: string | null;
  previous_status?: string | null;
  new_status?: string | null;
  notes?: string | null;
  created_at?: string | null;
}

export interface HospitalOnboardingApplicationItem {
  id: number;
  application_reference: string;
  status: string;
  institution_name: string;
  legal_entity_name?: string | null;
  hospital_type: string;
  registration_number: string;
  licensing_authority: string;
  official_email: string;
  official_phone: string;
  emergency_contact_phone?: string | null;
  address_line: string;
  city: string;
  state: string;
  postal_code: string;
  country: string;
  lat?: number | null;
  lng?: number | null;
  website?: string | null;
  applicant_user_id: number;
  applicant_full_name?: string | null;
  applicant_designation: string;
  applicant_email: string;
  applicant_phone?: string | null;
  initial_departments: string[];
  requested_capabilities: string[];
  application_notes?: string | null;
  submitted_at?: string | null;
  review_notes?: string | null;
  clarification_request_notes?: string | null;
  clarification_response?: string | null;
  rejection_reason?: string | null;
  approved_hospital_id?: number | null;
  hospital_id?: number | null;
  document_count: number;
  documents?: InstitutionalVerificationDocumentItem[];
  audit_events?: VerificationEventItem[];
  created_at?: string | null;
  updated_at?: string | null;
}

export interface StaffMembershipItem {
  id: number;
  hospital_id: number;
  user_id: number;
  full_name?: string | null;
  email?: string | null;
  phone?: string | null;
  user_role?: string | null;
  staff_role: string;
  department_id?: number | null;
  department_name?: string | null;
  membership_status: string;
  activated_at?: string | null;
  suspended_at?: string | null;
  suspension_reason?: string | null;
  revoked_at?: string | null;
  revocation_reason?: string | null;
  created_at?: string | null;
}

export interface StaffInvitationItem {
  id: number;
  hospital_id: number;
  hospital_name?: string | null;
  email: string;
  invited_full_name: string;
  staff_role: string;
  department_id?: number | null;
  department_name?: string | null;
  specialty?: string | null;
  qualification?: string | null;
  status: string;
  expires_at: string;
  accepted_at?: string | null;
  created_at?: string | null;
}

export interface DoctorCredentialItem {
  id: number;
  doctor_id: number;
  doctor_name?: string | null;
  doctor_email?: string | null;
  hospital_id: number;
  hospital_name?: string | null;
  medical_registration_number: string;
  issuing_council_or_authority: string;
  specialty: string;
  qualification: string;
  valid_from?: string | null;
  valid_until?: string | null;
  evidence_filename?: string | null;
  has_evidence_file: boolean;
  status: string;
  submitted_at?: string | null;
  review_notes?: string | null;
}

export const onboardingApi = {
  createApplication: (data: Record<string, unknown>) =>
    api.post<{ application: HospitalOnboardingApplicationItem; user: Me; access_token?: string }>(
      "/institution-onboarding/applications",
      data
    ),
  listMyApplications: () =>
    api.get<HospitalOnboardingApplicationItem[]>("/institution-onboarding/applications"),
  getApplication: (id: number) =>
    api.get<HospitalOnboardingApplicationItem>(`/institution-onboarding/applications/${id}`),
  updateApplication: (id: number, data: Record<string, unknown>) =>
    api.patch<HospitalOnboardingApplicationItem>(`/institution-onboarding/applications/${id}`, data),
  uploadDocument: (id: number, form: FormData) =>
    api.postForm<InstitutionalVerificationDocumentItem>(`/institution-onboarding/applications/${id}/documents`, form),
  submitApplication: (id: number) =>
    api.post<HospitalOnboardingApplicationItem>(`/institution-onboarding/applications/${id}/submit`, {}),
  createHospitalProfile: (id: number) =>
    api.post<HospitalOnboardingApplicationItem>(`/institution-onboarding/applications/${id}/create-hospital`, {}),
  respondClarification: (id: number, clarification_response: string, application_notes?: string) =>
    api.post<HospitalOnboardingApplicationItem>(
      `/institution-onboarding/applications/${id}/clarification-response`,
      { clarification_response, application_notes }
    ),
  withdrawApplication: (id: number, reason?: string) =>
    api.post<HospitalOnboardingApplicationItem>(`/institution-onboarding/applications/${id}/withdraw`, { reason }),
};

export const hospitalStaffApi = {
  listStaff: (staffRole?: string, membershipStatus?: string) => {
    const q = new URLSearchParams();
    if (staffRole) q.set("staff_role", staffRole);
    if (membershipStatus) q.set("membership_status", membershipStatus);
    const qs = q.toString();
    return api.get<StaffMembershipItem[]>(`/hospital/staff${qs ? `?${qs}` : ""}`);
  },
  listInvitations: (statusFilter?: string) => {
    const q = statusFilter ? `?status_filter=${encodeURIComponent(statusFilter)}` : "";
    return api.get<StaffInvitationItem[]>(`/hospital/staff/invitations${q}`);
  },
  createInvitation: (data: {
    email: string; invited_full_name: string; staff_role: string;
    department_id?: number; specialty?: string; qualification?: string; expires_in_hours?: number;
  }) => api.post<{ invitation: StaffInvitationItem; invitation_token: string; accept_path: string }>(
    "/hospital/staff/invitations",
    data
  ),
  acceptInvitation: (data: {
    token: string; full_name?: string; password?: string; phone?: string; specialty?: string; qualification?: string;
  }) => api.post<{ membership: StaffMembershipItem; access_token: string; user: Me }>(
    "/hospital/staff/invitations/accept",
    data
  ),
  revokeInvitation: (invitationId: number) =>
    api.post<StaffInvitationItem>(`/hospital/staff/invitations/${invitationId}/revoke`, {}),
  updateRole: (membershipId: number, staff_role: string, department_id?: number) =>
    api.patch<StaffMembershipItem>(`/hospital/staff/${membershipId}/role`, { staff_role, department_id }),
  suspendMember: (membershipId: number, reason?: string) =>
    api.post<StaffMembershipItem>(`/hospital/staff/${membershipId}/suspend`, { reason }),
  restoreMember: (membershipId: number) =>
    api.post<StaffMembershipItem>(`/hospital/staff/${membershipId}/restore`, {}),
  revokeMember: (membershipId: number, reason?: string) =>
    api.post<StaffMembershipItem>(`/hospital/staff/${membershipId}/revoke`, { reason }),
  auditLog: () => api.get<VerificationEventItem[]>("/hospital/staff/audit-log"),
};

export const doctorCredentialApi = {
  getMine: () => api.get<{
    doctor: DoctorSummary & { credential_status?: string; registration_reference?: string; registration_authority?: string };
    membership_status?: string | null;
    hospital_name?: string | null;
    credentials: DoctorCredentialItem[];
  }>("/doctor/credentials"),
  submit: (form: FormData) => api.postForm<DoctorCredentialItem>("/doctor/credentials", form),
};

export const adminApi = {
  listHospitals: (statusFilter?: string) => {
    const q = statusFilter ? `?status_filter=${encodeURIComponent(statusFilter)}` : "";
    return api.get<HospitalProfile[]>(`/admin/hospitals${q}`);
  },
  listApplications: (statusFilter?: string) => {
    const q = statusFilter ? `?status_filter=${encodeURIComponent(statusFilter)}` : "";
    return api.get<HospitalOnboardingApplicationItem[]>(`/admin/onboarding-applications${q}`);
  },
  startReview: (appId: number, notes?: string) =>
    api.post<HospitalOnboardingApplicationItem>(`/admin/onboarding-applications/${appId}/start-review`, { notes }),
  requestClarification: (appId: number, clarification_request_notes: string) =>
    api.post<HospitalOnboardingApplicationItem>(`/admin/onboarding-applications/${appId}/request-clarification`, {
      clarification_request_notes,
    }),
  approveApplication: (appId: number, notes?: string) =>
    api.post<{ application: HospitalOnboardingApplicationItem; hospital: HospitalProfile }>(
      `/admin/onboarding-applications/${appId}/approve`,
      { notes }
    ),
  rejectApplication: (appId: number, rejection_reason: string) =>
    api.post<HospitalOnboardingApplicationItem>(`/admin/onboarding-applications/${appId}/reject`, {
      rejection_reason,
    }),
  suspendHospital: (hospitalId: number, reason: string) =>
    api.post<HospitalProfile>(`/admin/hospitals/${hospitalId}/suspend`, { reason }),
  restoreHospital: (hospitalId: number, notes?: string) =>
    api.post<HospitalProfile>(`/admin/hospitals/${hospitalId}/restore`, { notes }),
  listPendingReviews: () =>
    api.get<{
      pending_hospitals: HospitalProfile[];
      pending_capabilities: HospitalCapability[];
    }>("/admin/hospital-reviews"),
  verifyCapability: (capId: number, notes?: string) =>
    api.post<HospitalCapability>(`/admin/hospital-capabilities/${capId}/verify`, { notes }),
  rejectCapability: (capId: number, notes?: string) =>
    api.post<HospitalCapability>(`/admin/hospital-capabilities/${capId}/reject`, { notes }),
  listDoctorCredentials: (statusFilter?: string) => {
    const q = statusFilter ? `?status_filter=${encodeURIComponent(statusFilter)}` : "";
    return api.get<DoctorCredentialItem[]>(`/admin/doctor-credentials${q}`);
  },
  verifyCredential: (credId: number, review_notes?: string) =>
    api.post<DoctorCredentialItem>(`/admin/doctor-credentials/${credId}/verify`, { review_notes }),
  rejectCredential: (credId: number, review_notes: string) =>
    api.post<DoctorCredentialItem>(`/admin/doctor-credentials/${credId}/reject`, { review_notes }),
  suspendCredential: (credId: number, review_notes: string) =>
    api.post<DoctorCredentialItem>(`/admin/doctor-credentials/${credId}/suspend`, { review_notes }),
  listVerificationEvents: () =>
    api.get<VerificationEventItem[]>("/admin/verification-events"),
};

// ==============================================================================
// Physical Hospital Resources, Bed Board & Patient Encounters (Prompt 06)
// ==============================================================================

export interface HospitalWardItem {
  id: number;
  hospital_id: number;
  department_id: number;
  department_name?: string | null;
  ward_name: string;
  ward_code: string;
  ward_type: string;
  floor?: string | null;
  operational_status: string;
  room_count: number;
  unit_counts: Record<string, number>;
  created_at?: string | null;
}

export interface HospitalRoomItem {
  id: number;
  hospital_id: number;
  ward_id: number;
  ward_name?: string | null;
  department_id?: number | null;
  room_number: string;
  room_name: string;
  room_type: string;
  operational_status: string;
  unit_count: number;
}

export interface PhysicalResourceUnitItem {
  id: number;
  hospital_id: number;
  hospital_resource_id?: number | null;
  department_id: number;
  department_name?: string | null;
  ward_id?: number | null;
  ward_name?: string | null;
  room_id?: number | null;
  room_number?: string | null;
  room_name?: string | null;
  unit_code: string;
  unit_name: string;
  resource_type: string;
  operational_status: string;
  staffing_status: string;
  allocation_state: string;
  freshness_status: string;
  display_status: string;
  is_eligible: boolean;
  eligibility_reason: string;
  freshness_window_minutes: number;
  last_verified_at?: string | null;
  notes?: string | null;
  active_allocation_id?: number | null;
  current_encounter_reference?: string | null;
}

export interface BedBoardSummary {
  total_configured: number;
  operational_staffed: number;
  available: number;
  reserved: number;
  occupied: number;
  cleaning: number;
  maintenance: number;
  unstaffed: number;
  unavailable_or_unknown: number;
}

export interface ResourceAllocationItem {
  id: number;
  hospital_id: number;
  physical_resource_unit_id: number;
  unit_code?: string | null;
  unit_name?: string | null;
  resource_type?: string | null;
  department_id?: number | null;
  department_name?: string | null;
  ward_id?: number | null;
  ward_name?: string | null;
  room_id?: number | null;
  room_number?: string | null;
  patient_encounter_id?: number | null;
  encounter_reference?: string | null;
  emergency_case_id?: number | null;
  resource_reservation_id?: number | null;
  allocation_status: string;
  assigned_at?: string | null;
  occupied_at?: string | null;
  released_at?: string | null;
  release_reason?: string | null;
  notes?: string | null;
}

export interface PatientMovementItem {
  id: number;
  hospital_id: number;
  patient_encounter_id: number;
  from_department_id?: number | null;
  from_department_name?: string | null;
  to_department_id?: number | null;
  to_department_name?: string | null;
  from_ward_name?: string | null;
  to_ward_name?: string | null;
  from_room_number?: string | null;
  to_room_number?: string | null;
  from_bed_code?: string | null;
  to_bed_code?: string | null;
  movement_reason: string;
  clinical_authorization_ref?: string | null;
  authorized_by_doctor_name?: string | null;
  recorded_by_name?: string | null;
  moved_at?: string | null;
}

export interface PatientEncounterItem {
  id: number;
  hospital_id: number;
  patient_id?: number | null;
  emergency_case_id?: number | null;
  encounter_reference: string;
  encounter_type: string;
  encounter_status: string;
  identity_status: string;
  patient_display_name: string;
  contact_phone?: string | null;
  current_department_id?: number | null;
  current_department_name?: string | null;
  current_ward_id?: number | null;
  current_ward_name?: string | null;
  current_room_id?: number | null;
  current_room_number?: string | null;
  current_bed_id?: number | null;
  current_bed_code?: string | null;
  arrival_at?: string | null;
  registered_at?: string | null;
  reception_token?: string | null;
  fee_status?: "NOT_RECORDED" | "PENDING" | "RECORDED" | "NOT_APPLICABLE" | string;
  admission_disposition?: string | null;
  disposition_reason?: string | null;
  disposition_decided_by_user_id?: number | null;
  disposition_decided_at?: string | null;
  operational_notes?: string | null;
  active_allocation?: ResourceAllocationItem | null;
  allocations?: ResourceAllocationItem[];
  movements?: PatientMovementItem[];
  created_at?: string | null;
}

export const hospitalInventoryApi = {
  listWards: (departmentId?: number) => {
    const q = departmentId ? `?department_id=${departmentId}` : "";
    return api.get<HospitalWardItem[]>(`/hospital/wards${q}`);
  },
  createWard: (data: {
    department_id: number; ward_name: string; ward_code: string;
    ward_type: string; floor?: string; operational_status?: string;
  }) => api.post<HospitalWardItem>("/hospital/wards", data),
  updateWard: (wardId: number, data: { ward_name?: string; operational_status?: string; floor?: string }) =>
    api.patch<HospitalWardItem>(`/hospital/wards/${wardId}`, data),

  listRooms: (wardId?: number) => {
    const q = wardId ? `?ward_id=${wardId}` : "";
    return api.get<HospitalRoomItem[]>(`/hospital/rooms${q}`);
  },
  createRoom: (data: {
    ward_id: number; room_number: string; room_name: string; room_type: string; operational_status?: string;
  }) => api.post<HospitalRoomItem>("/hospital/rooms", data),
  updateRoom: (roomId: number, data: { room_name?: string; operational_status?: string }) =>
    api.patch<HospitalRoomItem>(`/hospital/rooms/${roomId}`, data),

  switchTrackingMode: (resourceId: number, tracking_mode: "AGGREGATE_ONLY" | "UNIT_TRACKED") =>
    api.patch<OperationalResource>(`/hospital/resources/${resourceId}/tracking-mode`, { tracking_mode }),

  listPhysicalUnits: (params?: {
    department_id?: number; ward_id?: number; display_status?: string; resource_type?: string;
  }) => {
    const q = new URLSearchParams();
    if (params?.department_id) q.set("department_id", String(params.department_id));
    if (params?.ward_id) q.set("ward_id", String(params.ward_id));
    if (params?.display_status) q.set("display_status", params.display_status);
    if (params?.resource_type) q.set("resource_type", params.resource_type);
    const qs = q.toString();
    return api.get<{ hospital_id: number; summary: BedBoardSummary; items: PhysicalResourceUnitItem[] }>(
      `/hospital/physical-resources${qs ? `?${qs}` : ""}`
    );
  },
  createPhysicalUnit: (data: {
    department_id: number; ward_id?: number; room_id?: number;
    unit_code: string; unit_name: string; resource_type: string;
    operational_status?: string; staffing_status?: string; notes?: string;
  }) => api.post<PhysicalResourceUnitItem>("/hospital/physical-resources", data),
  attestPhysicalUnit: (unitId: number, data: {
    operational_status: string; staffing_status: string; reason?: string; notes?: string;
  }) => api.post<PhysicalResourceUnitItem>(`/hospital/physical-resources/${unitId}/attest`, data),
  archivePhysicalUnit: (unitId: number) =>
    api.delete<PhysicalResourceUnitItem>(`/hospital/physical-resources/${unitId}`),
  getUnitHistory: (unitId: number) =>
    api.get<ResourceStatusHistory[]>(`/hospital/physical-resources/${unitId}/history`),

  listAllocations: (statusFilter?: string) => {
    const q = statusFilter ? `?status_filter=${encodeURIComponent(statusFilter)}` : "";
    return api.get<ResourceAllocationItem[]>(`/hospital/allocations${q}`);
  },
  createAllocation: (data: {
    physical_resource_unit_id: number;
    patient_encounter_id?: number;
    emergency_case_id?: number;
    resource_reservation_id?: number;
    occupy_immediately?: boolean;
    notes?: string;
  }) => api.post<ResourceAllocationItem>("/hospital/allocations", data),
  occupyAllocation: (allocationId: number, patientEncounterId?: number) => {
    const q = patientEncounterId ? `?patient_encounter_id=${patientEncounterId}` : "";
    return api.post<ResourceAllocationItem>(`/hospital/allocations/${allocationId}/occupy${q}`, {});
  },
  reassignAllocation: (allocationId: number, new_physical_resource_unit_id: number, reason: string) =>
    api.post<ResourceAllocationItem>(`/hospital/allocations/${allocationId}/reassign`, {
      new_physical_resource_unit_id,
      reason,
    }),
  releaseAllocation: (allocationId: number, data: {
    release_reason: string; mark_cleaning?: boolean; mark_maintenance?: boolean; notes?: string;
  }) => api.post<ResourceAllocationItem>(`/hospital/allocations/${allocationId}/release`, data),
};

export const hospitalEncountersApi = {
  list: (params?: { status_filter?: string; department_id?: number; search?: string }) => {
    const q = new URLSearchParams();
    if (params?.status_filter) q.set("status_filter", params.status_filter);
    if (params?.department_id) q.set("department_id", String(params.department_id));
    if (params?.search) q.set("search", params.search);
    const qs = q.toString();
    return api.get<PatientEncounterItem[]>(`/hospital/encounters${qs ? `?${qs}` : ""}`);
  },
  create: (data: {
    patient_id?: number; emergency_case_id?: number; encounter_type: string;
    temporary_display_name?: string; temporary_phone?: string; temporary_demographics_notes?: string;
    department_id?: number; ward_id?: number; room_id?: number; operational_notes?: string;
  }) => api.post<PatientEncounterItem>("/hospital/encounters", data),
  get: (encounterId: number) =>
    api.get<PatientEncounterItem>(`/hospital/encounters/${encounterId}`),
  register: (encounterId: number, data: {
    patient_id?: number; operational_notes?: string; encounter_status?: string;
    department_id?: number; ward_id?: number; room_id?: number;
    fee_status?: string; generate_reception_token?: boolean;
  }) => api.post<PatientEncounterItem>(`/hospital/encounters/${encounterId}/register`, data),
  recordDisposition: (encounterId: number, data: {
    admission_disposition: "UNDER_OBSERVATION" | "ADMITTED" | "NOT_ADMITTED" | "TRANSFERRED" | "CANCELLED";
    disposition_reason: string;
    release_allocated_bed?: boolean;
    turnaround_state?: "AVAILABLE" | "CLEANING";
  }) => api.post<PatientEncounterItem>(`/hospital/encounters/${encounterId}/disposition`, data),
  transfer: (encounterId: number, data: {
    to_department_id?: number; to_ward_id?: number; to_room_id?: number; to_bed_id?: number;
    movement_reason: string; clinical_authorization_ref?: string;
    clinical_transfer_authorization_id?: number; authorized_by_doctor_user_id?: number;
  }) => api.post<{ encounter: PatientEncounterItem; movement: PatientMovementItem }>(
    `/hospital/encounters/${encounterId}/transfer`,
    data
  ),
};

// ==============================================================================
// Doctor Roster, Operational Availability, Assignments, Assessments & Escalation (Prompt 07)
// ==============================================================================

export interface DoctorShiftItem {
  id: number;
  doctor_id: number;
  doctor_name: string;
  specialty?: string | null;
  designation?: string | null;
  credential_status?: string | null;
  hospital_id: number;
  department_id?: number | null;
  department_name?: string | null;
  shift_start: string;
  shift_end: string;
  shift_type: string;
  shift_status: string;
  availability_status: string;
  timezone_name: string;
  on_call: boolean;
  notes?: string | null;
  last_verified_at?: string | null;
}

export interface DoctorOperationalStatusItem {
  id: number;
  doctor_id: number;
  user_id?: number | null;
  doctor_name: string;
  specialty?: string | null;
  designation?: string | null;
  credential_status?: string | null;
  hospital_id: number;
  availability_status: string;
  current_department_id?: number | null;
  current_department_name?: string | null;
  assigned_location_label?: string | null;
  reported_location_label?: string | null;
  location_source: string;
  status_source: string;
  reason?: string | null;
  last_confirmed_at?: string | null;
  updated_by_name?: string | null;
}

export interface DoctorEligibilityItem {
  doctor: DoctorSummary;
  operational_status?: DoctorOperationalStatusItem | null;
  active_shift?: DoctorShiftItem | null;
  active_assignment_count: number;
  is_eligible: boolean;
  requires_confirmation: boolean;
  eligibility_code: string;
  reason: string;
}

export interface DoctorAssignmentHistoryItem {
  id: number;
  assignment_id: number;
  previous_status?: string | null;
  new_status: string;
  actor_user_id?: number | null;
  actor_name?: string | null;
  reason?: string | null;
  changed_at?: string | null;
}

export interface DoctorAssignmentItem {
  id: number;
  hospital_id: number;
  doctor_id: number;
  doctor_user_id?: number | null;
  doctor_name: string;
  doctor_specialty?: string | null;
  doctor_designation?: string | null;
  patient_encounter_id: number;
  encounter_reference?: string | null;
  patient_display_name?: string | null;
  encounter_location?: string | null;
  emergency_case_id?: number | null;
  consultation_request_id?: number | null;
  department_id?: number | null;
  department_name?: string | null;
  assignment_type: string;
  assignment_status: string;
  is_exclusive_commitment: boolean;
  assignment_reason?: string | null;
  assigned_by_name?: string | null;
  assigned_at?: string | null;
  acknowledged_at?: string | null;
  started_at?: string | null;
  completed_at?: string | null;
  declined_at?: string | null;
  decline_reason?: string | null;
  cancellation_reason?: string | null;
  history?: DoctorAssignmentHistoryItem[];
}

export interface ClinicalAssessmentItem {
  id: number;
  hospital_id: number;
  patient_encounter_id: number;
  doctor_assignment_id?: number | null;
  assessed_by_doctor_id: number;
  assessed_by_name: string;
  assessed_by_specialty?: string | null;
  assessed_by_designation?: string | null;
  parent_assessment_id?: number | null;
  assessment_type: string;
  assessment_status: string;
  version: number;
  presenting_complaint?: string | null;
  reported_history?: string | null;
  caregiver_observations?: string | null;
  historical_context_notes?: string | null;
  examination_observations?: string | null;
  documented_vitals?: Record<string, string | number | null> | null;
  clinician_findings?: string | null;
  clinician_recorded_priority?: number | null;
  assessment_notes?: string | null;
  consultation_requirements?: string | null;
  next_coordination_actions?: string | null;
  amendment_reason?: string | null;
  signed_at?: string | null;
  created_at?: string | null;
  updated_at?: string | null;
}

export interface SpecialistConsultationItem {
  id: number;
  hospital_id: number;
  patient_encounter_id: number;
  encounter_reference?: string | null;
  patient_display_name?: string | null;
  emergency_case_id?: number | null;
  requesting_doctor_id: number;
  requesting_doctor_name: string;
  requesting_doctor_designation?: string | null;
  source_assessment_id?: number | null;
  requested_specialty: string;
  requested_department_id?: number | null;
  requested_department_name?: string | null;
  requested_designation?: string | null;
  clinician_recorded_urgency: string;
  clinical_reason?: string | null;
  handover_notes?: string | null;
  transfer_of_primary_care: boolean;
  request_status: string;
  assigned_doctor_id?: number | null;
  assigned_doctor_name?: string | null;
  clarification_notes?: string | null;
  specialist_findings?: string | null;
  completion_notes?: string | null;
  cancellation_reason?: string | null;
  requested_at?: string | null;
  acknowledged_at?: string | null;
  started_at?: string | null;
  completed_at?: string | null;
}

export interface ClinicalTransferAuthItem {
  id: number;
  hospital_id: number;
  patient_encounter_id: number;
  encounter_reference?: string | null;
  authorized_by_doctor_id: number;
  authorized_by_user_id?: number | null;
  authorized_by_doctor_name: string;
  authorized_by_designation?: string | null;
  source_assessment_id?: number | null;
  target_department_id?: number | null;
  target_department_name?: string | null;
  target_ward_id?: number | null;
  target_ward_name?: string | null;
  target_resource_type?: string | null;
  clinical_reason: string;
  authorization_status: string;
  authorized_at?: string | null;
  expires_at?: string | null;
  consumed_at?: string | null;
  consumed_movement_id?: number | null;
  revoked_at?: string | null;
  revocation_reason?: string | null;
}

export const clinicalCoordinationApi = {
  getHospitalRoster: (params?: { department_id?: number; specialty?: string }) => {
    const q = new URLSearchParams();
    if (params?.department_id) q.set("department_id", String(params.department_id));
    if (params?.specialty) q.set("specialty", params.specialty);
    const qs = q.toString();
    return api.get<{ hospital_id: number; shifts: DoctorShiftItem[]; doctors: DoctorEligibilityItem[] }>(
      `/hospital/doctor-roster${qs ? `?${qs}` : ""}`
    );
  },
  updateDesignation: (doctorId: number, data: { designation: string; department_id?: number; experience_years?: number }) =>
    api.patch<DoctorSummary>(`/hospital/doctors/${doctorId}/designation`, data),
  createShift: (doctorId: number, data: {
    department_id?: number; shift_start: string; shift_end: string;
    shift_type: string; availability_status?: string; timezone_name?: string; on_call?: boolean; notes?: string;
  }) => api.post<DoctorShiftItem>(`/hospital/doctors/${doctorId}/shifts`, data),
  updateShift: (shiftId: number, data: {
    shift_status?: string; availability_status?: string; on_call?: boolean; notes?: string;
  }) => api.patch<DoctorShiftItem>(`/hospital/doctor-shifts/${shiftId}`, data),
  getMyShifts: () => api.get<DoctorShiftItem[]>("/doctor/shifts"),

  getHospitalAvailability: (params?: { department_id?: number; specialty?: string; only_verified?: boolean }) => {
    const q = new URLSearchParams();
    if (params?.department_id) q.set("department_id", String(params.department_id));
    if (params?.specialty) q.set("specialty", params.specialty);
    if (params?.only_verified) q.set("only_verified", "true");
    const qs = q.toString();
    return api.get<DoctorEligibilityItem[]>(`/hospital/doctor-availability${qs ? `?${qs}` : ""}`);
  },
  updateMyAvailability: (data: {
    availability_status: string; current_department_id?: number; reported_location_label?: string; reason?: string;
  }) => api.patch<DoctorOperationalStatusItem>("/doctor/availability", data),
  updateHospitalDoctorAvailability: (doctorId: number, data: {
    availability_status: string; current_department_id?: number; assigned_location_label?: string; reason?: string;
  }) => api.patch<DoctorOperationalStatusItem>(`/hospital/doctors/${doctorId}/availability`, data),

  listHospitalAssignments: (statusFilter?: string) => {
    const q = statusFilter ? `?status_filter=${encodeURIComponent(statusFilter)}` : "";
    return api.get<DoctorAssignmentItem[]>(`/hospital/doctor-assignments${q}`);
  },
  createAssignment: (data: {
    patient_encounter_id: number; doctor_id: number; assignment_type: string;
    department_id?: number; is_exclusive_commitment?: boolean; assignment_reason?: string;
  }) => api.post<DoctorAssignmentItem>("/hospital/doctor-assignments", data),
  cancelAssignment: (assignmentId: number, reason: string) =>
    api.post<DoctorAssignmentItem>(`/hospital/doctor-assignments/${assignmentId}/cancel`, { reason }),

  listMyAssignments: (statusFilter?: string) => {
    const q = statusFilter ? `?status_filter=${encodeURIComponent(statusFilter)}` : "";
    return api.get<DoctorAssignmentItem[]>(`/doctor/assignments${q}`);
  },
  acknowledgeAssignment: (assignmentId: number) =>
    api.post<DoctorAssignmentItem>(`/doctor/assignments/${assignmentId}/acknowledge`, {}),
  declineAssignment: (assignmentId: number, reason: string) =>
    api.post<DoctorAssignmentItem>(`/doctor/assignments/${assignmentId}/decline`, { reason }),
  startAssignment: (assignmentId: number) =>
    api.post<DoctorAssignmentItem>(`/doctor/assignments/${assignmentId}/start`, {}),
  completeAssignment: (assignmentId: number, notes?: string) =>
    api.post<DoctorAssignmentItem>(`/doctor/assignments/${assignmentId}/complete`, { notes }),

  listAssessments: (encounterId: number) =>
    api.get<ClinicalAssessmentItem[]>(`/encounters/${encounterId}/assessments`),
  createAssessment: (encounterId: number, data: Record<string, unknown>) =>
    api.post<ClinicalAssessmentItem>(`/encounters/${encounterId}/assessments`, data),
  updateDraftAssessment: (assessmentId: number, data: Record<string, unknown>) =>
    api.patch<ClinicalAssessmentItem>(`/clinical-assessments/${assessmentId}`, data),
  signAssessment: (assessmentId: number) =>
    api.post<ClinicalAssessmentItem>(`/clinical-assessments/${assessmentId}/sign`, {}),
  amendAssessment: (assessmentId: number, data: Record<string, unknown>) =>
    api.post<ClinicalAssessmentItem>(`/clinical-assessments/${assessmentId}/amend`, data),

  requestConsultation: (encounterId: number, data: {
    source_assessment_id?: number; requested_specialty: string; requested_department_id?: number;
    requested_designation?: string; clinician_recorded_urgency: string; clinical_reason: string;
    handover_notes?: string; transfer_of_primary_care?: boolean;
  }) => api.post<SpecialistConsultationItem>(`/encounters/${encounterId}/consultations`, data),
  listEncounterConsultations: (encounterId: number) =>
    api.get<SpecialistConsultationItem[]>(`/encounters/${encounterId}/consultations`),
  listHospitalConsultations: (statusFilter?: string) => {
    const q = statusFilter ? `?status_filter=${encodeURIComponent(statusFilter)}` : "";
    return api.get<SpecialistConsultationItem[]>(`/hospital/consultation-requests${q}`);
  },
  getEligibleDoctorsForConsultation: (consultationId: number) =>
    api.get<DoctorEligibilityItem[]>(`/hospital/consultation-requests/${consultationId}/eligible-doctors`),
  assignConsultationDoctor: (consultationId: number, doctor_id: number, reason?: string) =>
    api.post<{ consultation: SpecialistConsultationItem; assignment: DoctorAssignmentItem }>(
      `/hospital/consultation-requests/${consultationId}/assign`,
      { doctor_id, reason }
    ),

  listMyConsultations: () => api.get<SpecialistConsultationItem[]>("/doctor/consultations"),
  getConsultationHandover: (consultationId: number) =>
    api.get<{
      consultation: SpecialistConsultationItem;
      encounter: PatientEncounterItem | null;
      requesting_doctor: DoctorSummary | null;
      source_assessment: ClinicalAssessmentItem | null;
      encounter_assessments: ClinicalAssessmentItem[];
      approved_pre_arrival_handover: { id: number; version: number; handover_data: Record<string, unknown> } | null;
      ai_draft_handover: { id: number; version: number; status: string; handover_data: Record<string, unknown>; notice: string } | null;
      relevant_clinical_facts: { id: number; fact_type: string; fact_value: string; clinical_status: string }[];
    }>(`/consultations/${consultationId}/handover`),
  acknowledgeConsultation: (consultationId: number) =>
    api.post<SpecialistConsultationItem>(`/consultations/${consultationId}/acknowledge`, {}),
  clarifyConsultation: (consultationId: number, clarification_notes: string) =>
    api.post<SpecialistConsultationItem>(`/consultations/${consultationId}/clarification`, { clarification_notes }),
  declineConsultation: (consultationId: number, reason: string) =>
    api.post<SpecialistConsultationItem>(`/consultations/${consultationId}/decline`, { reason }),
  startConsultation: (consultationId: number) =>
    api.post<SpecialistConsultationItem>(`/consultations/${consultationId}/start`, {}),
  completeConsultation: (consultationId: number, data: {
    specialist_findings: string; completion_notes?: string; accept_primary_care_transfer?: boolean;
  }) => api.post<SpecialistConsultationItem>(`/consultations/${consultationId}/complete`, data),

  listTransferAuthorizations: (encounterId: number) =>
    api.get<ClinicalTransferAuthItem[]>(`/encounters/${encounterId}/transfer-authorizations`),
  createTransferAuthorization: (encounterId: number, data: {
    source_assessment_id?: number; target_department_id?: number; target_ward_id?: number;
    target_resource_type?: string; clinical_reason: string; expires_in_minutes?: number;
  }) => api.post<ClinicalTransferAuthItem>(`/encounters/${encounterId}/transfer-authorizations`, data),
  revokeTransferAuthorization: (authorizationId: number, reason: string) =>
    api.post<ClinicalTransferAuthItem>(`/transfer-authorizations/${authorizationId}/revoke`, { reason }),
};

// ==============================================================================
// Development Series 2.0 — Prompt 09: Six-Agent AI Medical Intelligence API
// ==============================================================================

export interface AiTaskInfo {
  id: number;
  emergency_case_id?: number | null;
  patient_id?: number | null;
  consultation_request_id?: number | null;
  operation_type: string;
  workflow_path: string;
  purpose?: string | null;
  recipient_hospital_id?: number | null;
  task_status: "QUEUED" | "RUNNING" | "COMPLETED" | "FAILED" | "CANCELLED";
  generation_mode: string;
  validation_status: string;
  error_code?: string | null;
  error_detail?: string | null;
  output_draft_id?: number | null;
  agent_trace?: { agent: string; status: string; notes?: string }[];
  created_at?: string | null;
  completed_at?: string | null;
}

export interface EvidenceSourceRef {
  source_ref_id: string;
  patient_id: number;
  source_type: string;
  source_id: number;
  title: string;
  source_date?: string | null;
  page_number?: number | null;
  source_version?: number;
  verification_category: string;
  excerpt?: string;
}

export interface EvidenceStatement {
  statement: string;
  source_ref_ids: string[];
  evidence_category: string;
  evidence_status: string;
  source_date?: string | null;
  source_version?: number | null;
}

export interface MissingConflictingItem {
  category: string;
  detail: string;
  requires_confirmation?: boolean;
}

export interface StructuredSummaryContent {
  section_a_current_emergency: {
    emergency_case_id?: number;
    emergency_type?: string;
    initial_symptoms?: string;
    incident_updates?: {
      source_ref_id?: string;
      reporter_type?: string;
      report_type?: string;
      statement?: string;
      verification_category?: string;
      received_at?: string;
    }[];
    missing_information?: string[];
  };
  section_b_previous_emergencies: EvidenceStatement[];
  section_c_longitudinal_history: EvidenceStatement[];
  section_d_medications_and_allergies: {
    allergies: EvidenceStatement[];
    medications: EvidenceStatement[];
    reconciled_medications: EvidenceStatement[];
  };
  section_e_missing_and_conflicting: MissingConflictingItem[];
  section_f_evidence_references: EvidenceSourceRef[];
  summary_mode?: string;
  hospital_detailed_summary?: {
    A_patient_profile_overview?: string;
    B_current_reported_incident?: {
      emergency_type?: string;
      reported_symptoms?: string;
      incident_observations?: {
        reporter_type?: string;
        report_type?: string;
        reported_text?: string;
        received_at?: string | null;
      }[];
      historical_separation_note?: string;
    };
    C_detailed_documented_medical_history?: EvidenceStatement[];
    D_significant_medical_events?: EvidenceStatement[];
    E_reported_allergies_and_reactions?: EvidenceStatement[];
    F_medication_information?: {
      active?: EvidenceStatement[];
      historical_or_stopped?: EvidenceStatement[];
      prn?: EvidenceStatement[];
    };
    G_functional_and_care_requirements?: EvidenceStatement[];
    H_relevant_investigation_findings?: EvidenceStatement[];
    I_previous_approved_outcomes?: EvidenceStatement[];
    J_missing_and_conflicting_information?: MissingConflictingItem[];
    K_supporting_evidence_ids?: string[];
  } | null;
  generation_metadata?: {
    model?: string;
    generation_mode?: string;
    summary_mode?: string;
    truncated?: boolean;
    done_reason?: string | null;
    latency_ms?: number | null;
    prompt_eval_count?: number | null;
    eval_count?: number | null;
    retrieved_report_count?: number;
    retrieved_source_count?: number;
    prompt_source_count?: number;
    accepted_generated_statements?: number;
    rejected_generated_statements?: number;
    review_status?: string;
  } | null;
  disclaimer: string;
}

export interface AiContextDraftInfo {
  id: number;
  emergency_case_id?: number | null;
  patient_id?: number | null;
  consultation_request_id?: number | null;
  task_id?: number | null;
  version: number;
  draft_type: string;
  generation_mode: string;
  validation_status: string;
  is_current: boolean;
  created_at?: string | null;
  structured_content?: StructuredSummaryContent;
  evidence_references?: EvidenceSourceRef[];
  redacted_for_caregiver?: boolean;
  missing_and_conflicting?: MissingConflictingItem[];
  disclaimer?: string;
}

export interface SixAgentActivityItem {
  agent: string;
  role: string;
  status: string;
  started_at?: string | null;
  completed_at?: string | null;
  duration_ms?: number | null;
  detail: string;
  input_categories: string[];
  output_category: string;
  passes: number;
  generation_mode?: string | null;
  validation_status?: string | null;
  authorized_sources?: number | null;
  preindexed_chunks?: number | null;
  parallel_branch?: boolean;
  evidence_gaps_detected?: string[];
}

export interface DoctorOverviewResponse {
  doctor: DoctorSummary & {
    credential_status?: string;
    professional_designation?: string | null;
  };
  hospital_name?: string | null;
  membership_status?: string | null;
  metrics: {
    assigned_patients: number;
    active_encounters: number;
    new_assignments: number;
    pending_clinical_docs: number;
    active_consultations: number;
    completed_encounters: number;
  };
}

export interface CaseAiContextResponse {
  emergency_case_id: number;
  latest_task: AiTaskInfo | null;
  current_draft: AiContextDraftInfo | null;
  six_agent_activity?: SixAgentActivityItem[];
  legacy_summary?: Record<string, unknown> | null;
}

export interface EvidenceInspectionResponse {
  source_type: string;
  source_id: number;
  title: string;
  date?: string | null;
  processing_status?: string | null;
  extraction_method?: string | null;
  page_count?: number | null;
  verification_category?: string | null;
  clinical_status?: string | null;
  content: string;
  download_path?: string | null;
  provenance?: string[];
}

export interface HospitalAiReadinessResponse {
  found: boolean;
  hospital_id: number;
  hospital_name?: string;
  is_verified_and_active?: boolean;
  verification_status?: string;
  operational_status?: string;
  readiness_summary?: string;
  resources: {
    resource_type: string;
    usable_capacity: number;
    operational_status: string;
    freshness_status: string;
    last_verified_at?: string | null;
  }[];
  doctors_available_or_on_call?: number;
  physical_units_unallocated?: number;
  read_only_notice?: string;
}

export interface HospitalPrearrivalPacketResponse {
  emergency_case_id: number;
  recipient_hospital_id: number;
  recipient_hospital_name: string;
  sharing_grant?: Record<string, unknown> | null;
  is_accepting_hospital: boolean;
  readiness_posture: HospitalAiReadinessResponse;
  latest_task: AiTaskInfo | null;
  current_draft: AiContextDraftInfo | null;
  six_agent_activity?: SixAgentActivityItem[];
}

export interface DoctorAiWorkspaceResponse {
  emergency_case_id: number;
  case_status: string;
  generation_status?: string;
  encounter?: {
    id: number;
    encounter_reference: string;
    encounter_status: string;
    reception_token?: string | null;
    fee_status?: string | null;
    bed_code?: string | null;
    bed_name?: string | null;
    ward_name?: string | null;
    room_number?: string | null;
    arrival_at?: string | null;
  } | null;
  active_assignment?: {
    id: number;
    assignment_type: string;
    assignment_status: string;
    assigned_at?: string | null;
    acknowledged_at?: string | null;
  } | null;
  patient: {
    id: number;
    full_name?: string | null;
    age?: number | null;
    dob?: string | null;
    gender?: string | null;
    blood_group?: string | null;
  };
  ai_context: CaseAiContextResponse;
  doctor_priority_groups?: {
    immediate_handover: {
      current_emergency?: Record<string, unknown>;
      encounter_location?: Record<string, unknown> | null;
      signed_assessments?: ClinicalAssessmentItem[];
      critical_allergies?: EvidenceStatement[];
      active_medications?: EvidenceStatement[];
      significant_events?: EvidenceStatement[];
    };
    significant_historical: {
      medical_history?: EvidenceStatement[];
      investigation_findings?: EvidenceStatement[];
      functional_care_requirements?: EvidenceStatement[];
    };
    detailed_supporting: {
      stopped_or_historical_medications?: EvidenceStatement[];
      prn_medications?: EvidenceStatement[];
      previous_outcomes?: EvidenceStatement[];
      missing_and_conflicting?: MissingConflictingItem[];
      supporting_evidence_ids?: string[];
    };
  };
  six_agent_activity?: SixAgentActivityItem[];
  reports?: {
    id: number;
    title: string;
    report_date?: string | null;
    report_type?: string | null;
    processing_status?: string | null;
    extraction_method?: string | null;
    page_count?: number | null;
    download_path: string;
  }[];
  timeline_events?: {
    id: number;
    report_id: number;
    event_type: string;
    title: string;
    clinical_status: string;
    event_start_date?: string | null;
    source_excerpt: string;
    source_page?: number | null;
    review_status?: string | null;
  }[];
  previous_episodes: {
    id: number;
    emergency_type: string;
    status: string;
    symptoms?: string | null;
    created_at?: string | null;
  }[];
  active_allergies: { id: number; value: string; clinical_status: string }[];
  medications: {
    id: number;
    medication_name: string;
    dosage?: string | null;
    frequency?: string | null;
    is_currently_active: boolean;
    verification_status: string;
    prescription_date?: string | null;
  }[];
  clinician_assessments: ClinicalAssessmentItem[];
  handovers: {
    id: number;
    version: number;
    status: string;
    is_current_approved: boolean;
    approved_at?: string | null;
    rejection_reason?: string | null;
    handover_data: Record<string, unknown>;
  }[];
}

export const doctorOverviewApi = {
  getOverview: () => api.get<DoctorOverviewResponse>("/doctor/overview"),
};

export const aiIntelApi = {
  generateContext: (data: {
    emergency_case_id?: number;
    patient_id?: number;
    consultation_request_id?: number;
    operation_type?: string;
    recipient_hospital_id?: number;
    purpose?: string;
    run_async?: boolean;
    idempotency_key?: string;
  }) => api.post<{ task: AiTaskInfo; draft: AiContextDraftInfo | null }>("/ai/context/generate", data),

  getTask: (taskId: number) => api.get<AiTaskInfo>(`/ai/tasks/${taskId}`),
  cancelTask: (taskId: number, reason?: string) =>
    api.post<AiTaskInfo>(`/ai/tasks/${taskId}/cancel`, { reason }),

  getCaseAiContext: (caseId: number) =>
    api.get<CaseAiContextResponse>(`/emergency/${caseId}/ai-context`),
  getCaseAiHistory: (caseId: number) =>
    api.get<{ emergency_case_id: number; drafts: AiContextDraftInfo[]; tasks: AiTaskInfo[] }>(
      `/emergency/${caseId}/ai-context/history`
    ),
  inspectEvidence: (caseId: number, sourceType: string, sourceId: number) =>
    api.get<EvidenceInspectionResponse>(`/emergency/${caseId}/ai-evidence/${encodeURIComponent(sourceType)}/${sourceId}`),

  getHospitalReadiness: (caseId?: number) => {
    const q = caseId ? `?case_id=${caseId}` : "";
    return api.get<HospitalAiReadinessResponse>(`/hospital/ai-readiness${q}`);
  },
  getHospitalPrearrivalPacket: (caseId: number) =>
    api.get<HospitalPrearrivalPacketResponse>(`/hospital/cases/${caseId}/ai-prearrival-packet`),

  getDoctorAiWorkspace: (caseId: number) =>
    api.get<DoctorAiWorkspaceResponse>(`/doctor/cases/${caseId}/ai-workspace`),
  generateConsultationAiPacket: (consultationId: number) =>
    api.post<{ task: AiTaskInfo; draft: AiContextDraftInfo | null }>(`/consultations/${consultationId}/ai-packet`, {}),
};


