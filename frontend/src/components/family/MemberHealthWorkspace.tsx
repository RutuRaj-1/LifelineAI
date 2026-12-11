import { useCallback, useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import {
  api,
  ApiError,
  AppointmentItem,
  CaregiverRelationshipItem,
  CareNoteItem,
  CareTaskItem,
  CaseDetail,
  ClinicalFact,
  ConsentRecordItem,
  DischargeSummary,
  EmergencyHistoryItem,
  emergencyOrchApi,
  EmergencyType,
  familyCareApi,
  FollowUpPlanItem,
  HealthTimelineEvent,
  HealthVaultOverview,
  householdApi,
  HouseholdAccountMembershipItem,
  MedicationReconciliationItem,
  MedicationReminderScheduleItem,
  MEDICAL_REPORT_TYPES,
  MemberOverviewResponse,
  PatientAccessGrantItem,
  PatientProfile,
  postEmergencyApi,
  PrescriptionRecordItem,
  ReminderOccurrenceItem,
  ReportSummary,
} from "../../lib/api";
import { useEmergencyEvents } from "../../lib/ws";
import { TYPE_LABEL } from "../../lib/format";
import Banner from "../Banner";
import PrescriptionManager from "./PrescriptionManager";
import MedicationReminderManager from "./MedicationReminderManager";
import AppointmentManager from "./AppointmentManager";
import CareNotesManager from "./CareNotesManager";
import CareTasksManager from "./CareTasksManager";
import DocumentHealthSummaryPanel from "./DocumentHealthSummaryPanel";

type MemberTab =
  | "overview"
  | "vault"
  | "prescriptions"
  | "reminders"
  | "appointments"
  | "notes"
  | "tasks"
  | "timeline"
  | "continuity"
  | "permissions"
  | "health-summary";

const SCOPE_OPTIONS = [
  { key: "PROFILE_READ", label: "View Profile" },
  { key: "PROFILE_EDIT", label: "Edit Profile" },
  { key: "MEDICAL_REPORT_READ", label: "View Reports" },
  { key: "MEDICAL_REPORT_UPLOAD", label: "Upload Reports" },
  { key: "CLINICAL_FACT_READ", label: "View Conditions/Meds" },
  { key: "CLINICAL_FACT_MANAGE", label: "Add Caregiver Facts" },
  { key: "HEALTH_TIMELINE_READ", label: "View Timeline" },
  { key: "PRESCRIPTION_READ", label: "View Prescriptions" },
  { key: "PRESCRIPTION_MANAGE", label: "Manage Prescriptions" },
  { key: "MEDICATION_REMINDER_READ", label: "View Reminders" },
  { key: "MEDICATION_REMINDER_MANAGE", label: "Manage Schedules" },
  { key: "MEDICATION_REMINDER_ACKNOWLEDGE", label: "Log Taken/Dismiss" },
  { key: "APPOINTMENT_READ", label: "View Appointments" },
  { key: "APPOINTMENT_MANAGE", label: "Manage Appointments" },
  { key: "CARE_NOTE_READ", label: "View Care Notes" },
  { key: "CARE_NOTE_MANAGE", label: "Write Care Notes" },
  { key: "CARE_TASK_READ", label: "View Care Tasks" },
  { key: "CARE_TASK_MANAGE", label: "Assign Care Tasks" },
  { key: "CARE_TASK_COMPLETE", label: "Complete Tasks" },
  { key: "EMERGENCY_TRIGGER", label: "Trigger SOS" },
  { key: "EMERGENCY_STATUS_READ", label: "Monitor Emergency" },
  { key: "INCIDENT_REPORT_CREATE", label: "Post Incident Updates" },
  { key: "EMERGENCY_INFORMATION_SHARE", label: "Share Emergency Packet" },
  { key: "CARE_CONTINUITY_READ", label: "View Continuity & Follow-Ups" },
];

const SOS_TYPES: EmergencyType[] = ["stroke", "cardiac", "trauma", "diabetic", "accident", "other"];

interface Props {
  profile: PatientProfile;
  householdId?: number;
  householdAccounts: HouseholdAccountMembershipItem[];
  myUserId?: number;
  activeCase: CaseDetail | null;
  onWorkspaceChanged: () => void;
}

export default function MemberHealthWorkspace({
  profile,
  householdId,
  householdAccounts,
  myUserId,
  activeCase,
  onWorkspaceChanged,
}: Props) {
  const navigate = useNavigate();
  const [tab, setTab] = useState<MemberTab>("overview");
  const requestSeqRef = useRef(0);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [okMsg, setOkMsg] = useState<string | null>(null);

  // Strict member-scoped state (cleared on patient change!)
  const [overview, setOverview] = useState<MemberOverviewResponse | null>(null);
  const [vault, setVault] = useState<HealthVaultOverview | null>(null);
  const [facts, setFacts] = useState<ClinicalFact[]>([]);
  const [reports, setReports] = useState<ReportSummary[]>([]);
  const [prescriptions, setPrescriptions] = useState<PrescriptionRecordItem[]>([]);
  const [schedules, setSchedules] = useState<MedicationReminderScheduleItem[]>([]);
  const [occurrences, setOccurrences] = useState<ReminderOccurrenceItem[]>([]);
  const [appointments, setAppointments] = useState<AppointmentItem[]>([]);
  const [notes, setNotes] = useState<CareNoteItem[]>([]);
  const [tasks, setTasks] = useState<CareTaskItem[]>([]);
  const [timeline, setTimeline] = useState<HealthTimelineEvent[]>([]);
  const [timelineCategory, setTimelineCategory] = useState("");
  const [timelineSort, setTimelineSort] = useState("newest");
  const [emHistory, setEmHistory] = useState<EmergencyHistoryItem[]>([]);
  const [dischargeSummaries, setDischargeSummaries] = useState<DischargeSummary[]>([]);
  const [medReconciliations, setMedReconciliations] = useState<MedicationReconciliationItem[]>([]);
  const [followUps, setFollowUps] = useState<FollowUpPlanItem[]>([]);
  const [creatingApptPlanId, setCreatingApptPlanId] = useState<number | null>(null);
  const [caregivers, setCaregivers] = useState<CaregiverRelationshipItem[]>([]);
  const [grants, setGrants] = useState<PatientAccessGrantItem[]>([]);
  const [consents, setConsents] = useState<ConsentRecordItem[]>([]);

  // Vault upload/fact state
  const [factType, setFactType] = useState("ALLERGY");
  const [factValue, setFactValue] = useState("");
  const [repTitle, setRepTitle] = useState("");
  const [repType, setRepType] = useState("MEDICAL_HISTORY");
  const [repDate, setRepDate] = useState("");
  const [repFile, setRepFile] = useState<File | null>(null);
  const [uploadingReport, setUploadingReport] = useState(false);
  const [documentRevision, setDocumentRevision] = useState(0);
  const [extractedText, setExtractedText] = useState<{ reportId: number; text?: string }>();
  const repFileInputRef = useRef<HTMLInputElement | null>(null);

  // Permissions form state
  const [grantUserId, setGrantUserId] = useState<number | "">("");
  const [grantScopes, setGrantScopes] = useState<string[]>(["PROFILE_READ", "CARE_NOTE_READ", "APPOINTMENT_READ"]);
  const [grantExpiry, setGrantExpiry] = useState("");

  // Selected member SOS panel
  const [showSosBox, setShowSosBox] = useState(false);
  const [sosType, setSosType] = useState<EmergencyType>("other");
  const [sosSymptoms, setSosSymptoms] = useState("");
  const [sosLat, setSosLat] = useState("");
  const [sosLng, setSosLng] = useState("");
  const [gpsNeeded, setGpsNeeded] = useState(false);
  const [sosBusy, setSosBusy] = useState(false);
  const [sosError, setSosError] = useState<string | null>(null);

  const scopes = new Set(profile.granted_scopes || []);

  const loadMemberData = useCallback(async () => {
    const seq = ++requestSeqRef.current;
    setLoading(true);
    setError(null);

    try {
      const ov = await familyCareApi.getMemberOverview(profile.id).catch(() => null);
      if (seq !== requestSeqRef.current) return;
      setOverview(ov);

      const s = new Set(ov?.granted_scopes || profile.granted_scopes || []);

      const [vRes, fRes, rRes, rxRes, schRes, occRes, apRes, nRes, tRes, tlRes, ehRes, dsRes, mrRes, fuRes, cgRes, gRes, cRes] =
        await Promise.all([
          s.has("PROFILE_READ") ? householdApi.getVault(profile.id).catch(() => null) : Promise.resolve(null),
          s.has("CLINICAL_FACT_READ") ? householdApi.getFacts(profile.id).catch(() => []) : Promise.resolve([]),
          s.has("MEDICAL_REPORT_READ") ? householdApi.getReports(profile.id).catch(() => []) : Promise.resolve([]),
          s.has("PRESCRIPTION_READ") ? familyCareApi.listPrescriptions(profile.id, true).catch(() => []) : Promise.resolve([]),
          s.has("MEDICATION_REMINDER_READ") ? familyCareApi.listReminderSchedules(profile.id).catch(() => []) : Promise.resolve([]),
          s.has("MEDICATION_REMINDER_READ") ? familyCareApi.listReminderOccurrences(profile.id).catch(() => []) : Promise.resolve([]),
          s.has("APPOINTMENT_READ") ? familyCareApi.listAppointments(profile.id).catch(() => []) : Promise.resolve([]),
          s.has("CARE_NOTE_READ") ? familyCareApi.listCareNotes(profile.id).catch(() => []) : Promise.resolve([]),
          s.has("CARE_TASK_READ") ? familyCareApi.listCareTasks(profile.id).catch(() => []) : Promise.resolve([]),
          s.has("HEALTH_TIMELINE_READ")
            ? householdApi.getTimeline(profile.id, timelineCategory || undefined, 100, timelineSort).then((x) => x.events).catch(() => [])
            : Promise.resolve([]),
          s.has("CARE_CONTINUITY_READ") ? householdApi.getEmergencyHistory(profile.id).catch(() => []) : Promise.resolve([]),
          s.has("CARE_CONTINUITY_READ") ? postEmergencyApi.getPatientDischargeSummaries(profile.id).catch(() => []) : Promise.resolve([]),
          s.has("CARE_CONTINUITY_READ") ? postEmergencyApi.getPatientMedications(profile.id).catch(() => []) : Promise.resolve([]),
          s.has("CARE_CONTINUITY_READ") ? householdApi.getFollowUps(profile.id).catch(() => []) : Promise.resolve([]),
          householdApi.listCaregivers(profile.id).catch(() => []),
          householdApi.listAccessGrants(profile.id).catch(() => []),
          profile.can_manage_consent ? householdApi.listConsentHistory(profile.id).catch(() => []) : Promise.resolve([]),
        ]);

      if (seq !== requestSeqRef.current) return; // Ignore stale response after rapid profile switch
      setVault(vRes);
      setFacts(fRes);
      setReports(rRes);
      setPrescriptions(rxRes);
      setSchedules(schRes);
      setOccurrences(occRes);
      setAppointments(apRes);
      setNotes(nRes);
      setTasks(tRes);
      setTimeline(tlRes);
      setEmHistory(ehRes);
      setDischargeSummaries(dsRes);
      setMedReconciliations(mrRes);
      setFollowUps(fuRes);
      setCaregivers(cgRes);
      setGrants(gRes);
      setConsents(cRes);
    } catch (err) {
      if (seq !== requestSeqRef.current) return;
      setError(err instanceof ApiError ? err.message : "Failed to load selected member workspace");
    } finally {
      if (seq === requestSeqRef.current) setLoading(false);
    }
  }, [profile.id, timelineCategory, timelineSort]);

  const documentWorkPending = reports.some((report) => ["QUEUED", "RUNNING"].includes(report.document_task_status ?? ""));
  useEffect(() => {
    if (!documentWorkPending) return;
    const timer = window.setTimeout(() => {
      void loadMemberData().then(() => setDocumentRevision((value) => value + 1));
    }, 2500);
    return () => window.clearTimeout(timer);
  }, [documentWorkPending, reports, loadMemberData]);

  // Clear ALL sensitive member state immediately when switching profile
  useEffect(() => {
    setOverview(null);
    setVault(null);
    setFacts([]);
    setReports([]);
    setPrescriptions([]);
    setSchedules([]);
    setOccurrences([]);
    setAppointments([]);
    setNotes([]);
    setTasks([]);
    setTimeline([]);
    setEmHistory([]);
    setFollowUps([]);
    setCaregivers([]);
    setGrants([]);
    setConsents([]);
    setShowSosBox(false);
    setOkMsg(null);
    loadMemberData();
  }, [profile.id, loadMemberData]);

  useEmergencyEvents((msg) => {
    if (!msg?.patient_id || Number(msg.patient_id) === profile.id) {
      loadMemberData();
    }
  });

  async function handleAddFact(e: React.FormEvent) {
    e.preventDefault();
    if (!factValue.trim()) return;
    setError(null);
    try {
      await householdApi.createFact(profile.id, { fact_type: factType, fact_value: factValue.trim() });
      setFactValue("");
      setOkMsg("Clinical observation saved with caregiver/self provenance.");
      loadMemberData();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to save clinical fact");
    }
  }

  async function handleUploadReport(e: React.FormEvent) {
    e.preventDefault();
    if (uploadingReport || !repTitle.trim() || !repFile) return;
    setUploadingReport(true);
    setError(null);
    setOkMsg(null);
    try {
      const fd = new FormData();
      fd.append("title", repTitle.trim());
      fd.append("report_type", repType);
      fd.append("background", "true");
      if (repDate) fd.append("report_date", repDate);
      fd.append("file", repFile);
      await householdApi.uploadReport(profile.id, fd);
      setRepTitle("");
      setRepDate("");
      setRepFile(null);
      if (repFileInputRef.current) repFileInputRef.current.value = "";
      setOkMsg("Document uploaded.");
      setDocumentRevision((value) => value + 1);
      await loadMemberData();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to upload document");
    } finally {
      setUploadingReport(false);
    }
  }

  async function handleViewReportFile(reportId: number) {
    setError(null);
    try {
      const tok = localStorage.getItem("ll_token");
      const res = await fetch(`/api/report/${reportId}/file`, {
        headers: tok ? { Authorization: `Bearer ${tok}` } : {},
      });
      if (!res.ok) {
        const body = await res.json().catch(() => null);
        throw new Error(body?.detail || `Could not open document (${res.status})`);
      }
      const blob = await res.blob();
      const url = URL.createObjectURL(blob);
      window.open(url, "_blank", "noopener,noreferrer");
      window.setTimeout(() => URL.revokeObjectURL(url), 60_000);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to open document");
    }
  }

  async function handleRetryReportProcessing(reportId: number, reportType?: string) {
    setError(null);
    setOkMsg(null);
    setExtractedText(undefined);
    try {
      await householdApi.retryReportProcessing(reportId, reportType);
      setOkMsg("Document reprocessing requested.");
      setDocumentRevision((value) => value + 1);
      loadMemberData();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to re-process document");
    }
  }

  async function handleViewExtractedText(reportId: number) {
    setError(null);
    setExtractedText({ reportId });
    try {
      const detail = await householdApi.getReport(profile.id, reportId);
      setExtractedText((current) => current?.reportId === reportId
        ? { reportId, text: detail.extracted_text ?? "" }
        : current);
    } catch (err) {
      setExtractedText((current) => current?.reportId === reportId ? undefined : current);
      setError(err instanceof ApiError ? err.message : "Failed to load extracted text");
    }
  }

  async function handleApproveCaregiver(req: CaregiverRelationshipItem) {
    try {
      await householdApi.approveCaregiverRequest(req.id, { granted_scopes: req.requested_scopes });
      setOkMsg(`Approved caregiver access for ${req.caregiver_name || req.caregiver_email}.`);
      loadMemberData();
      onWorkspaceChanged();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not approve request");
    }
  }

  async function handleDirectGrant(e: React.FormEvent) {
    e.preventDefault();
    if (!grantUserId || grantScopes.length === 0) return;
    try {
      await householdApi.grantAccess(profile.id, {
        grantee_user_id: Number(grantUserId),
        scopes: grantScopes,
        valid_until: grantExpiry ? new Date(grantExpiry).toISOString() : undefined,
      });
      setOkMsg("Granular caregiver scopes granted.");
      loadMemberData();
      onWorkspaceChanged();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not grant access");
    }
  }

  async function handleRevokeGrant(grantId: number) {
    try {
      await householdApi.revokeAccessGrant(grantId, "Revoked by consent authority");
      setOkMsg("Caregiver access grant revoked.");
      loadMemberData();
      onWorkspaceChanged();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not revoke grant");
    }
  }

  function handleTriggerSos() {
    setSosBusy(true);
    setSosError(null);
    const submitSos = (lat?: number | null, lng?: number | null, source = "UNAVAILABLE", accuracy?: number) => {
      emergencyOrchApi
        .triggerSos({
          patient_id: profile.id,
          household_id: householdId,
          emergency_type: sosType,
          symptoms: sosSymptoms.trim() || undefined,
          lat: lat ?? undefined,
          lng: lng ?? undefined,
          origin_type: profile.is_self_owner ? "PATIENT_SELF" : "FAMILY_DELEGATE",
          location_source: source,
          location_accuracy_meters: accuracy,
          idempotency_key: crypto.randomUUID(),
        })
        .then((created) => {
          setShowSosBox(false);
          setSosSymptoms("");
          onWorkspaceChanged();
          navigate(`/patient/emergency/${created.id}`);
        })
        .catch(async (err) => {
          if (err instanceof ApiError && err.status === 409) {
            try {
              const active = await api.get<CaseDetail | null>(`/emergency/active?patient_id=${profile.id}`);
              if (active?.id) {
                setShowSosBox(false);
                navigate(`/patient/emergency/${active.id}`);
                return;
              }
            } catch {
              // Fall through to error banner
            }
          }
          setSosError(err instanceof ApiError ? err.message : "SOS initiation failed");
        })
        .finally(() => setSosBusy(false));
    };

    const pLat = Number(sosLat);
    const pLng = Number(sosLng);
    if (sosLat.trim() !== "" && sosLng.trim() !== "" && !Number.isNaN(pLat) && !Number.isNaN(pLng)) {
      return submitSos(pLat, pLng, "MANUAL_PIN");
    }
    if (!navigator.geolocation) {
      return submitSos(null, null, "UNAVAILABLE");
    }
    // Never block SOS initiation on slow GPS permission: 1.5s fast check, then create immediately without coords
    let settled = false;
    const timer = window.setTimeout(() => {
      if (!settled) {
        settled = true;
        submitSos(null, null, "UNAVAILABLE");
      }
    }, 1500);
    navigator.geolocation.getCurrentPosition(
      (pos) => {
        if (!settled) {
          settled = true;
          window.clearTimeout(timer);
          submitSos(
            pos.coords.latitude,
            pos.coords.longitude,
            profile.is_self_owner ? "PATIENT_DEVICE" : "CAREGIVER_DEVICE",
            pos.coords.accuracy
          );
        }
      },
      () => {
        if (!settled) {
          settled = true;
          window.clearTimeout(timer);
          submitSos(null, null, "UNAVAILABLE");
        }
      },
      { timeout: 1400 }
    );
  }

  const coMembers = householdAccounts.filter((m) => m.user_id !== myUserId && m.user_id !== profile.user_id);

  const TABS: Array<{ id: MemberTab; label: string; visible: boolean }> = [
    { id: "overview", label: "Overview", visible: true },
    { id: "vault", label: "Health Vault", visible: scopes.has("PROFILE_READ") || scopes.has("MEDICAL_REPORT_READ") || scopes.has("CLINICAL_FACT_READ") },
    { id: "prescriptions", label: `Prescriptions (${prescriptions.filter((r) => r.status === "ACTIVE").length})`, visible: scopes.has("PRESCRIPTION_READ") || scopes.has("PRESCRIPTION_MANAGE") },
    { id: "reminders", label: `Reminders (${schedules.filter((s) => s.status === "ACTIVE").length})`, visible: scopes.has("MEDICATION_REMINDER_READ") || scopes.has("MEDICATION_REMINDER_MANAGE") },
    { id: "appointments", label: `Appointments (${appointments.filter((a) => a.status !== "CANCELLED").length})`, visible: scopes.has("APPOINTMENT_READ") || scopes.has("APPOINTMENT_MANAGE") },
    { id: "notes", label: `Care Notes (${notes.length})`, visible: scopes.has("CARE_NOTE_READ") || scopes.has("CARE_NOTE_MANAGE") },
    { id: "tasks", label: `Care Tasks (${tasks.filter((t) => t.status === "PENDING" || t.status === "IN_PROGRESS").length})`, visible: scopes.has("CARE_TASK_READ") || scopes.has("CARE_TASK_MANAGE") },
    { id: "timeline", label: "Timeline", visible: scopes.has("HEALTH_TIMELINE_READ") },
    { id: "continuity", label: "Emergency & Continuity", visible: scopes.has("CARE_CONTINUITY_READ") || scopes.has("EMERGENCY_STATUS_READ") },
    { id: "permissions", label: "Caregiver Access", visible: true },
    { id: "health-summary", label: "AI Health Summary", visible: scopes.has("MEDICAL_REPORT_READ") },
  ];

  return (
    <div className="space-y-5">
      {/* Prominent Selected Member Banner */}
      <div className="card border-teal-200 bg-white p-5 space-y-4">
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div>
            <div className="flex items-center gap-2">
              <span className="text-xs font-bold uppercase tracking-wider text-teal-700">
                Active Healthcare Workspace
              </span>
              <span className="pill bg-navy-900/5 text-[10px]">{profile.profile_type || "SELF_OWNED"}</span>
              {profile.authority_type && (
                <span className="pill bg-indigo-50 text-indigo-800 text-[10px]">{profile.authority_type}</span>
              )}
            </div>
            <h2 className="font-display text-2xl font-bold text-navy-900 mt-1">{profile.full_name}</h2>
            <p className="text-xs text-navy-900/60 mt-0.5">
              Blood Group: {profile.blood_group || "Not recorded"} · DOB: {profile.dob || "Not recorded"}
              {overview?.active_emergency && (
                <span className="ml-2 font-bold text-coral-700">
                  · ACTIVE EMERGENCY #{overview.active_emergency.case_id} ({overview.active_emergency.status})
                </span>
              )}
            </p>
          </div>

          <div className="flex flex-wrap gap-2">
            {overview?.active_emergency && (
              <button
                type="button"
                onClick={() => navigate(`/patient/emergency/${overview.active_emergency!.case_id}`)}
                className="btn-primary text-xs font-bold"
              >
                🚑 Open Emergency Dashboard #{overview.active_emergency.case_id}
              </button>
            )}
            {scopes.has("EMERGENCY_TRIGGER") ? (
              !overview?.active_emergency && (
                <button type="button" onClick={handleTriggerSos} disabled={sosBusy} className="btn-danger text-xs font-bold">
                  {sosBusy ? "Opening emergency workspace…" : `SOS for ${profile.full_name}`}
                </button>
              )
            ) : (
              <span className="pill bg-amber-50 text-amber-800 text-xs border border-amber-200">
                SOS Disabled (No EMERGENCY_TRIGGER scope)
              </span>
            )}
          </div>
        </div>

        {scopes.has("EMERGENCY_TRIGGER") && !overview?.active_emergency && (
          <p className="text-xs text-navy-900/75">
            Call local emergency services immediately when urgent assistance is needed. LifeLine AI coordinates hospital communication.
            {" "}<button type="button" className="font-semibold underline" onClick={() => setShowSosBox((value) => !value)}>
              {showSosBox ? "Hide SOS details" : "Add optional SOS details"}
            </button>
          </p>
        )}
        {sosError && <Banner>{sosError}</Banner>}
        {showSosBox && scopes.has("EMERGENCY_TRIGGER") && (
          <div className="rounded-lg border border-coral-300 bg-coral-50/40 p-4 space-y-3">
            <div className="rounded border border-amber-200 bg-amber-50 px-3 py-2 text-[11px] font-medium text-amber-900">
              For life-threatening emergencies, call local emergency services (EMS / ambulance) immediately.
              SOS coordinates pre-arrival communication and does not dispatch ambulances.
            </div>
            <p className="text-xs font-bold text-coral-900">
              Confirm Emergency Initiation for <span className="underline">{profile.full_name}</span>
            </p>
            <div className="grid grid-cols-3 gap-2 sm:grid-cols-6">
              {SOS_TYPES.map((t) => (
                <button
                  key={t}
                  type="button"
                  onClick={() => setSosType(t)}
                  className={`rounded border px-2 py-1.5 text-xs font-semibold capitalize ${
                    sosType === t ? "border-coral-600 bg-coral-100 text-coral-900" : "border-navy-900/15 bg-white text-navy-900/75"
                  }`}
                >
                  {TYPE_LABEL[t]}
                </button>
              ))}
            </div>
            <input
              className="input text-xs"
              placeholder="Observed emergency symptoms or circumstances (optional)…"
              value={sosSymptoms}
              onChange={(e) => setSosSymptoms(e.target.value)}
            />
            <div className="flex items-center justify-between text-[11px] text-navy-900/65">
              <span>Optional: enter coordinates manually or add location on the next screen.</span>
              <button type="button" onClick={() => setGpsNeeded((v) => !v)} className="underline text-teal-700 font-semibold">
                {gpsNeeded ? "Hide coordinates" : "Enter manual coordinates"}
              </button>
            </div>
            {gpsNeeded && (
              <div className="grid grid-cols-2 gap-2">
                <input type="number" step="any" className="input text-xs" placeholder="Latitude (e.g. 18.52)" value={sosLat} onChange={(e) => setSosLat(e.target.value)} />
                <input type="number" step="any" className="input text-xs" placeholder="Longitude (e.g. 73.85)" value={sosLng} onChange={(e) => setSosLng(e.target.value)} />
              </div>
            )}
            <button type="button" onClick={handleTriggerSos} disabled={sosBusy} className="btn-danger text-xs w-full py-2 font-bold">
              {sosBusy ? "Creating Emergency Workspace…" : `Confirm & Open Emergency Dashboard for ${profile.full_name}`}
            </button>
          </div>
        )}

        {/* Sub-Navigation */}
        <div className="flex flex-wrap gap-1.5 border-t border-navy-900/10 pt-3">
          {TABS.filter((t) => t.visible).map((t) => (
            <button
              key={t.id}
              type="button"
              onClick={() => setTab(t.id)}
              className={`rounded-md px-3 py-1.5 text-xs font-semibold transition ${
                tab === t.id ? "bg-teal-600 text-white" : "bg-navy-900/5 text-navy-900/75 hover:bg-navy-900/10"
              }`}
            >
              {t.label}
            </button>
          ))}
        </div>
      </div>

      {error && <Banner>{error}</Banner>}
      {okMsg && (
        <div className="rounded-lg border border-emerald-200 bg-emerald-50 px-4 py-2.5 text-xs font-medium text-emerald-900">
          {okMsg}
        </div>
      )}

      {loading && !overview ? (
        <div className="card p-8 text-center text-xs text-navy-900/50">Loading {profile.full_name}'s workspace…</div>
      ) : (
        <>
          {/* TAB: OVERVIEW */}
          {tab === "overview" && (
            <div className="grid gap-4 md:grid-cols-2">
              <div className="card p-5 space-y-3">
                <h3 className="font-display text-base font-bold text-navy-900">Authorized Care Summary</h3>
                <div className="grid grid-cols-2 gap-2 text-xs">
                  <div className="rounded bg-navy-900/[0.03] p-2.5">
                    <span className="text-navy-900/55">Active Prescriptions</span>
                    <p className="text-lg font-bold text-navy-900">{overview?.counts.active_prescriptions ?? "Restricted"}</p>
                  </div>
                  <div className="rounded bg-navy-900/[0.03] p-2.5">
                    <span className="text-navy-900/55">Active Reminders</span>
                    <p className="text-lg font-bold text-navy-900">{overview?.counts.active_reminder_schedules ?? "Restricted"}</p>
                  </div>
                  <div className="rounded bg-navy-900/[0.03] p-2.5">
                    <span className="text-navy-900/55">Upcoming Visits</span>
                    <p className="text-lg font-bold text-navy-900">{overview?.counts.upcoming_appointments ?? "Restricted"}</p>
                  </div>
                  <div className="rounded bg-navy-900/[0.03] p-2.5">
                    <span className="text-navy-900/55">Open Care Tasks</span>
                    <p className="text-lg font-bold text-navy-900">{overview?.counts.open_tasks ?? "Restricted"}</p>
                  </div>
                </div>
                {activeCase && activeCase.patient.id === profile.id && (
                  <div className="rounded border border-coral-200 bg-coral-50/40 p-3 text-xs">
                    <p className="font-bold text-coral-800">Active Emergency #{activeCase.id} · {activeCase.status}</p>
                    <p className="text-navy-900/70">
                      {activeCase.hospital ? `Receiving: ${activeCase.hospital.name}` : "Awaiting hospital referral acceptance"}
                    </p>
                  </div>
                )}
              </div>

              <div className="card p-5 space-y-3 text-xs">
                <h3 className="font-display text-base font-bold text-navy-900">Upcoming Due Items</h3>
                {(overview?.upcoming_reminders || []).map((r) => (
                  <div key={r.id} className="flex justify-between border-b border-navy-900/5 pb-1.5">
                    <span>💊 {r.medication_name}</span>
                    <span className="font-semibold text-teal-800">{r.local_date} {r.local_time} ({r.status})</span>
                  </div>
                ))}
                {(overview?.upcoming_appointments || []).map((a) => (
                  <div key={a.id} className="flex justify-between border-b border-navy-900/5 pb-1.5">
                    <span>📅 {a.appointment_title}</span>
                    <span className="text-navy-900/60">{new Date(a.appointment_at).toLocaleDateString()}</span>
                  </div>
                ))}
                {(overview?.open_tasks || []).map((t) => (
                  <div key={t.id} className="flex justify-between border-b border-navy-900/5 pb-1.5">
                    <span>✅ {t.title}</span>
                    <span className="text-navy-900/60">{t.status}</span>
                  </div>
                ))}
                {!overview?.upcoming_reminders.length && !overview?.upcoming_appointments.length && !overview?.open_tasks.length && (
                  <p className="text-navy-900/50 italic">No upcoming reminders, appointments, or open tasks visible under current permissions.</p>
                )}
              </div>
            </div>
          )}

          {/* TAB: HEALTH VAULT */}
          {tab === "vault" && (
            <div className="grid gap-5 md:grid-cols-2">
              <div className="card p-5 space-y-3 text-xs">
                <h3 className="font-display text-base font-bold text-navy-900">Clinical Facts & Allergies</h3>
                {scopes.has("CLINICAL_FACT_READ") ? (
                  <>
                    {facts.map((f) => (
                      <div key={f.id} className="rounded border border-navy-900/10 p-2.5 flex justify-between">
                        <span><strong>{f.fact_type}:</strong> {f.fact_value} ({f.clinical_status})</span>
                        <span className="text-navy-900/55">{f.provenance_records?.[0]?.source_type || "UNVERIFIED"}</span>
                      </div>
                    ))}
                    {!facts.length && <p className="text-navy-900/50 italic">No structured clinical facts recorded yet.</p>}
                  </>
                ) : (
                  <p className="text-amber-800">🔒 Requires CLINICAL_FACT_READ scope.</p>
                )}
                {scopes.has("CLINICAL_FACT_MANAGE") && (
                  <form onSubmit={handleAddFact} className="flex gap-2 pt-2 border-t border-navy-900/10">
                    <select className="input text-xs w-32" value={factType} onChange={(e) => setFactType(e.target.value)}>
                      <option value="ALLERGY">ALLERGY</option>
                      <option value="CONDITION">CONDITION</option>
                      <option value="MEDICATION">MEDICATION</option>
                    </select>
                    <input className="input text-xs" placeholder="Add fact…" value={factValue} onChange={(e) => setFactValue(e.target.value)} />
                    <button type="submit" className="btn-primary text-xs">Add</button>
                  </form>
                )}
              </div>

              <div className="card p-5 space-y-3 text-xs">
                <h3 className="font-display text-base font-bold text-navy-900">Medical Reports & Documents</h3>
                {scopes.has("MEDICAL_REPORT_READ") ? (
                  <>
                    {reports.map((r) => (
                      <div key={r.id} className="rounded border border-navy-900/10 p-2.5 space-y-1.5">
                        <div className="flex justify-between items-start gap-2">
                          <div>
                            <p className="font-semibold text-navy-900">{r.title}</p>
                            <p className="text-[11px] text-navy-900/55">
                              {MEDICAL_REPORT_TYPES[r.report_type as keyof typeof MEDICAL_REPORT_TYPES] ?? r.report_type}
                              {" · "}{r.report_date || "Report date unavailable"}
                            </p>
                            <p>Medical extraction: {(r.medical_extraction_status ?? "Not analyzed").replaceAll("_", " ").toLowerCase()}</p>
                            {r.document_task_status && <p>Background processing {r.document_task_status.toLowerCase()}</p>}
                            {typeof r.medical_event_count === "number" && <p>{r.medical_event_count} extracted events</p>}
                          </div>
                          <div className="flex items-center gap-2 shrink-0">
                            {scopes.has("MEDICAL_REPORT_UPLOAD") && (
                              <button
                                type="button"
                                onClick={() => handleRetryReportProcessing(r.id)}
                                className="rounded border border-navy-900/15 px-2 py-0.5 text-[10px] font-semibold text-navy-900/80 hover:bg-navy-900/5"
                              >
                                Reprocess document
                              </button>
                            )}
                            <button
                              type="button"
                              onClick={() => handleViewReportFile(r.id)}
                              className="text-teal-700 font-semibold hover:underline"
                            >
                              View
                            </button>
                          </div>
                        </div>
                        <button
                          type="button"
                          className="text-teal-700 font-semibold hover:underline"
                          onClick={() => extractedText?.reportId === r.id ? setExtractedText(undefined) : void handleViewExtractedText(r.id)}
                        >
                          {extractedText?.reportId === r.id ? "Hide extracted text" : "View extracted text"}
                        </button>
                        {extractedText?.reportId === r.id && (
                          <pre className="max-h-72 overflow-auto whitespace-pre-wrap break-words rounded bg-slate-50 p-2">
                            {extractedText.text === undefined ? "Loading…" : extractedText.text || "No extracted text is available."}
                          </pre>
                        )}
                        {!!r.document_highlights?.length && (
                          <details>
                            <summary>Document highlights</summary>
                            <ul className="list-disc space-y-1 pl-5 pt-1">
                              {r.document_highlights.map((highlight, index) => <li key={index}>{highlight}</li>)}
                            </ul>
                          </details>
                        )}
                        <details>
                          <summary>Processing details</summary>
                          <p>Text processing: {r.processing_status || r.ocr_status} · {r.extraction_method || "Method unavailable"}</p>
                          <p>Pages: {r.page_count ?? "Unknown"} · Indexed chunks: {r.chunk_count ?? "Unknown"}</p>
                          {scopes.has("MEDICAL_REPORT_UPLOAD") && (
                            <form className="mt-2 flex flex-wrap gap-2" onSubmit={(event) => {
                              event.preventDefault();
                              const category = new FormData(event.currentTarget).get("category");
                              if (typeof category === "string" && category) void handleRetryReportProcessing(r.id, category);
                            }}>
                              <select name="category" className="input text-xs" aria-label="Corrected document category" required defaultValue="">
                                <option value="">Select corrected category</option>
                                {Object.entries(MEDICAL_REPORT_TYPES).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
                              </select>
                              <button type="submit" className="btn-secondary text-xs">Save category and reprocess</button>
                            </form>
                          )}
                        </details>
                        {r.processing_error && (
                          <p className="text-[11px] text-coral-700 bg-coral-50/60 rounded px-2 py-1">
                            Extraction note: {r.processing_error}
                          </p>
                        )}
                      </div>
                    ))}
                    {!reports.length && <p className="text-navy-900/50 italic">No medical documents uploaded yet.</p>}
                  </>
                ) : (
                  <p className="text-amber-800">🔒 Requires MEDICAL_REPORT_READ scope.</p>
                )}
                {scopes.has("MEDICAL_REPORT_UPLOAD") && (
                  <form onSubmit={handleUploadReport} className="space-y-2 pt-2 border-t border-navy-900/10">
                    <div className="flex flex-col sm:flex-row gap-2">
                      <input
                        className="input text-xs flex-1"
                        placeholder="Document / report title"
                        value={repTitle}
                        disabled={uploadingReport}
                        onChange={(e) => setRepTitle(e.target.value)}
                      />
                      <select
                        className="input text-xs sm:w-40"
                        value={repType}
                        disabled={uploadingReport}
                        onChange={(e) => setRepType(e.target.value)}
                      >
                        {Object.entries(MEDICAL_REPORT_TYPES).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
                      </select>
                      <input className="input text-xs" aria-label="Report date" type="date" value={repDate} onChange={(e) => setRepDate(e.target.value)} />
                    </div>
                    <input
                      ref={repFileInputRef}
                      type="file"
                      accept=".pdf,.png,.jpg,.jpeg,.txt"
                      disabled={uploadingReport}
                      className="text-xs"
                      onChange={(e) => setRepFile(e.target.files?.[0] || null)}
                    />
                    <button
                      type="submit"
                      disabled={uploadingReport || !repTitle.trim() || !repFile}
                      className="btn-secondary text-xs disabled:opacity-50"
                    >
                      {uploadingReport ? "Uploading & Indexing…" : "Upload Document"}
                    </button>
                  </form>
                )}
                {vault && (
                  <p className="text-[11px] text-navy-900/50 pt-2">{vault.health_summary.disclaimer}</p>
                )}
              </div>
              {scopes.has("MEDICAL_REPORT_READ") && (
                <DocumentHealthSummaryPanel
                  key={profile.id}
                  patientId={profile.id}
                  refresh={documentRevision}
                  canReview={scopes.has("CLINICAL_FACT_MANAGE")}
                  vault
                  onReview={() => void loadMemberData()}
                />
              )}
            </div>
          )}

          {tab === "prescriptions" && (
            <PrescriptionManager
              patientId={profile.id}
              canManage={scopes.has("PRESCRIPTION_MANAGE")}
              prescriptions={prescriptions}
              reports={reports}
              facts={facts}
              onRefresh={loadMemberData}
            />
          )}

          {tab === "reminders" && (
            <MedicationReminderManager
              patientId={profile.id}
              canManage={scopes.has("MEDICATION_REMINDER_MANAGE")}
              canAcknowledge={scopes.has("MEDICATION_REMINDER_ACKNOWLEDGE")}
              schedules={schedules}
              occurrences={occurrences}
              prescriptions={prescriptions}
              onRefresh={loadMemberData}
            />
          )}

          {tab === "appointments" && (
            <AppointmentManager
              patientId={profile.id}
              householdId={householdId}
              canManage={scopes.has("APPOINTMENT_MANAGE")}
              appointments={appointments}
              followUps={followUps}
              reports={reports}
              onRefresh={loadMemberData}
            />
          )}

          {tab === "notes" && (
            <CareNotesManager
              patientId={profile.id}
              householdId={householdId}
              canManage={scopes.has("CARE_NOTE_MANAGE")}
              notes={notes}
              onRefresh={loadMemberData}
            />
          )}

          {tab === "tasks" && (
            <CareTasksManager
              patientId={profile.id}
              householdId={householdId}
              canManage={scopes.has("CARE_TASK_MANAGE")}
              canComplete={scopes.has("CARE_TASK_COMPLETE")}
              tasks={tasks}
              householdAccounts={householdAccounts}
              onRefresh={loadMemberData}
            />
          )}

          {tab === "health-summary" && scopes.has("MEDICAL_REPORT_READ") && (
            <DocumentHealthSummaryPanel key={profile.id} patientId={profile.id} refresh={documentRevision} />
          )}
          {tab === "timeline" && (
            <div className="card p-5 space-y-3 text-xs">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <h3 className="font-display text-base font-bold text-navy-900">Longitudinal Health Timeline</h3>
                <select className="input text-xs w-56" aria-label="Timeline category" value={timelineCategory} onChange={(e) => setTimelineCategory(e.target.value)}>
                  <option value="">All medical events</option>
                  <option value="CONDITIONS">Conditions and symptoms</option>
                  <option value="ALLERGIES">Allergies and reactions</option>
                  <option value="INVESTIGATIONS">Investigations and lab results</option>
                  <option value="INJURIES_PROCEDURES">Injuries and procedures</option>
                  <option value="ADMISSIONS_DISCHARGES">Outcomes, Admissions & Discharges</option>
                  <option value="EMERGENCIES">Emergencies & Follow-Ups</option>
                  <option value="MEDICATIONS">Medication records</option>
                  <option value="DOCUMENTS">Document activity</option>
                  <option value="FOLLOW_UPS">Follow-Up Care Plans</option>
                  <option value="CARE_OBSERVATIONS">Care observations</option>
                  <option value="UNDATED">Undated events</option>
                  <option value="PERSONAL_CARE">Personal Notes, Visits & Reminders</option>
                </select>
                <select className="input text-xs w-40" aria-label="Timeline sort" value={timelineSort} onChange={(e) => setTimelineSort(e.target.value)}>
                  <option value="newest">Newest first</option>
                  <option value="oldest">Oldest first</option>
                </select>
              </div>
              {timeline.map((ev) => (
                <div key={ev.id} className="rounded border border-navy-900/10 p-3 flex flex-wrap justify-between gap-2">
                  <div>
                    <p className="font-bold text-navy-900">{ev.title}</p>
                    <p className="text-navy-900/75">{ev.description}</p>
                    <p className="text-[10px] text-navy-900/70 mt-0.5">
                      {ev.source_reference || ev.provenance_source}{ev.source_page ? ` · Page ${ev.source_page}` : ""} · {ev.verification_status}
                    </p>
                    {ev.event_type === "DOCUMENT_CLINICAL_EVENT" && ev.report_id != null && (
                      <button type="button" className="text-teal-700 font-semibold hover:underline" onClick={() => handleViewReportFile(ev.report_id!)}>
                        View source document
                      </button>
                    )}
                    {ev.supporting_sources && ev.supporting_sources.length > 1 && (
                      <details>
                        <summary>{ev.supporting_sources.length} supporting excerpts</summary>
                        {ev.supporting_sources.map((source) => (
                          <blockquote key={source.event_id} className="my-1">
                            {source.excerpt} · {source.title}{source.page ? ` · Page ${source.page}` : ""}
                          </blockquote>
                        ))}
                      </details>
                    )}
                  </div>
                  <span className="text-navy-900/70">
                    {ev.approximate_date ? "Approx. " : ""}{ev.event_date || "Undated"}{ev.event_end_date ? ` to ${ev.event_end_date}` : ""}
                  </span>
                </div>
              ))}
              {!timeline.length && <p className="text-navy-900/50 italic">No timeline events match the current filter.</p>}
            </div>
          )}

          {tab === "continuity" && (
            <div className="space-y-5 text-xs">
              {schedules.some((s) => s.review_flagged) && (
                <div className="rounded-lg border border-amber-300 bg-amber-50 p-3 flex flex-wrap items-center justify-between gap-2">
                  <div>
                    <p className="font-bold text-amber-950">⚠ Medication Reminder Updates Required</p>
                    <p className="text-amber-900/80">
                      {schedules.filter((s) => s.review_flagged).map((s) => `${s.medication_name}: ${s.review_reason || "Updated at discharge"}`).join(" · ")}
                    </p>
                  </div>
                  <button type="button" onClick={() => setTab("reminders")} className="btn-secondary text-xs">
                    Review Reminders
                  </button>
                </div>
              )}

              <div className="grid gap-5 md:grid-cols-2">
                <div className="card p-5 space-y-2.5">
                  <h3 className="font-display text-base font-bold text-navy-900">Emergency Outcomes & Encounters ({emHistory.length})</h3>
                  {emHistory.map((h) => (
                    <div key={h.case_id} className="rounded border border-navy-900/10 p-3 space-y-1">
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <p className="font-bold text-navy-900">Case #{h.case_id} · {h.emergency_type.toUpperCase()}</p>
                        <span className={`pill text-[10px] font-bold ${
                          h.outcome?.disposition === "DISCHARGED"
                            ? "bg-teal-100 text-teal-900"
                            : h.outcome?.disposition === "ADMITTED"
                            ? "bg-indigo-100 text-indigo-900"
                            : "bg-navy-900/10 text-navy-900"
                        }`}>
                          {h.outcome ? `${h.outcome.disposition} (${h.outcome.verification_status})` : h.status}
                        </span>
                      </div>
                      <p className="text-navy-900/65">{h.hospital_name || "Unassigned"}</p>
                      {h.outcome?.disposition_notes && <p className="text-navy-900/80">{h.outcome.disposition_notes}</p>}
                    </div>
                  ))}
                  {!emHistory.length && <p className="text-navy-900/50 italic">No historical emergencies recorded.</p>}
                </div>

                <div className="card p-5 space-y-2.5">
                  <h3 className="font-display text-base font-bold text-navy-900">Approved Discharge Summaries ({dischargeSummaries.length})</h3>
                  {dischargeSummaries.map((ds) => (
                    <div key={ds.id} className="rounded border border-teal-200 bg-teal-50/40 p-3 space-y-1">
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <span className="font-bold text-teal-950">{ds.primary_diagnosis || "Clinician-Approved Summary"}</span>
                        <span className="pill bg-teal-100 text-teal-900 text-[10px]">✓ Approved v{ds.version}</span>
                      </div>
                      <p className="text-navy-900/70">{ds.hospital_name || "Treating Hospital"} · Discharged {ds.discharge_date}</p>
                      {ds.clinical_course && <p className="text-navy-900/80">{ds.clinical_course}</p>}
                      {ds.precautions && ds.precautions.length > 0 && (
                        <p className="text-rose-800 font-medium">Precautions: {ds.precautions.join("; ")}</p>
                      )}
                    </div>
                  ))}
                  {!dischargeSummaries.length && <p className="text-navy-900/50 italic">No approved discharge summaries yet.</p>}
                </div>
              </div>

              <div className="grid gap-5 md:grid-cols-2">
                <div className="card p-5 space-y-2.5">
                  <h3 className="font-display text-base font-bold text-navy-900">Verified Medication Reconciliations ({medReconciliations.length})</h3>
                  {medReconciliations.map((m) => (
                    <div key={m.id} className="rounded border border-navy-900/10 p-2.5 flex flex-wrap items-center justify-between gap-2">
                      <div>
                        <p className="font-bold text-navy-900">{m.medication_name} {m.dosage || ""}</p>
                        <p className="text-navy-900/65">{m.frequency || "As directed"} · {m.clinical_indication || m.clinical_reason || "Discharge verification"}</p>
                      </div>
                      <span className={`pill text-[10px] font-bold ${
                        (m.action || m.reconciliation_status) === "STOP"
                          ? "bg-rose-100 text-rose-800"
                          : (m.action || m.reconciliation_status) === "CHANGE"
                          ? "bg-purple-100 text-purple-800"
                          : "bg-teal-100 text-teal-800"
                      }`}>
                        {m.action || m.reconciliation_status}
                      </span>
                    </div>
                  ))}
                  {!medReconciliations.length && <p className="text-navy-900/50 italic">No verified medication reconciliation records.</p>}
                </div>

                <div className="card p-5 space-y-2.5">
                  <h3 className="font-display text-base font-bold text-navy-900">Clinical Follow-Up Plans ({followUps.length})</h3>
                  {followUps.map((f) => {
                    const alreadyLinked = appointments.some((a) => a.source_follow_up_plan_id === f.id && a.status !== "CANCELLED");
                    return (
                      <div key={f.id} className="rounded border border-navy-900/10 p-2.5 space-y-1.5">
                        <div className="flex flex-wrap items-center justify-between gap-2">
                          <p className="font-bold text-navy-900">{f.specialty} ({f.status})</p>
                          <span className="pill bg-indigo-50 text-indigo-800 text-[10px]">{f.timeframe || f.timeframe_text || "Scheduled follow-up"}</span>
                        </div>
                        <p className="text-navy-900/75">{f.instructions}</p>
                        {scopes.has("APPOINTMENT_MANAGE") && !alreadyLinked && f.status !== "COMPLETED" && (
                          <button
                            type="button"
                            disabled={creatingApptPlanId === f.id}
                            onClick={async () => {
                              setCreatingApptPlanId(f.id);
                              try {
                                const dt = f.scheduled_date ? new Date(`${f.scheduled_date.slice(0, 10)}T09:00:00Z`) : new Date(Date.now() + 7 * 86400000);
                                await familyCareApi.createAppointment(profile.id, {
                                  household_id: householdId,
                                  source_follow_up_plan_id: f.id,
                                  specialty: f.specialty,
                                  provider_name: f.provider_name || f.hospital_name || undefined,
                                  location: f.hospital_name || undefined,
                                  appointment_title: `Follow-up: ${f.specialty}`,
                                  appointment_at: dt.toISOString(),
                                  timezone: Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC",
                                  notes: f.instructions,
                                });
                                await loadMemberData();
                              } finally {
                                setCreatingApptPlanId(null);
                              }
                            }}
                            className="btn-secondary !py-1 !px-2 text-[11px]"
                          >
                            {creatingApptPlanId === f.id ? "Creating Appointment..." : "+ Create Personal Appointment"}
                          </button>
                        )}
                        {alreadyLinked && (
                          <p className="text-[11px] font-semibold text-teal-800">✓ Linked to Family Appointment</p>
                        )}
                      </div>
                    );
                  })}
                  {!followUps.length && <p className="text-navy-900/50 italic">No post-emergency follow-up plans recorded.</p>}
                </div>
              </div>
            </div>
          )}

          {tab === "permissions" && (
            <div className="grid gap-5 md:grid-cols-2 text-xs">
              <div className="card p-5 space-y-3">
                <h3 className="font-display text-base font-bold text-navy-900">Caregiver Requests & Active Grants</h3>
                {caregivers.filter((c) => c.status === "PENDING").map((c) => (
                  <div key={c.id} className="rounded border border-amber-200 bg-amber-50/40 p-2.5 space-y-1.5">
                    <p className="font-bold">{c.caregiver_name || c.caregiver_email} requests: {(c.requested_scopes || []).join(", ")}</p>
                    {profile.can_manage_consent && (
                      <div className="flex gap-2">
                        <button type="button" onClick={() => handleApproveCaregiver(c)} className="btn-primary !py-1 !px-2 text-xs">Approve</button>
                        <button type="button" onClick={() => householdApi.rejectCaregiverRequest(c.id).then(loadMemberData)} className="btn-secondary !py-1 !px-2 text-xs">Reject</button>
                      </div>
                    )}
                  </div>
                ))}
                {grants.map((g) => (
                  <div key={g.id} className="flex items-center justify-between rounded border border-navy-900/10 p-2">
                    <span><strong>{g.scope}</strong> · {g.grantee_name || `User #${g.grantee_user_id}`} ({g.status})</span>
                    {g.status === "ACTIVE" && profile.can_manage_consent && (
                      <button type="button" onClick={() => handleRevokeGrant(g.id)} className="text-coral-600 font-semibold hover:underline">
                        Revoke
                      </button>
                    )}
                  </div>
                ))}
                {!grants.length && <p className="text-navy-900/50 italic">No explicit caregiver grants recorded.</p>}
              </div>

              {profile.can_manage_consent && (
                <form onSubmit={handleDirectGrant} className="card p-5 space-y-3">
                  <div className="flex items-center justify-between gap-2">
                    <h3 className="font-display text-base font-bold text-navy-900">Control Member Visibility & Scopes</h3>
                    <div className="flex gap-2 text-[11px]">
                      <button
                        type="button"
                        onClick={() => setGrantScopes(SCOPE_OPTIONS.map((s) => s.key))}
                        className="font-semibold text-teal-700 hover:underline"
                      >
                        Select All
                      </button>
                      <button
                        type="button"
                        onClick={() => setGrantScopes([])}
                        className="font-semibold text-navy-900/60 hover:underline"
                      >
                        Clear
                      </button>
                    </div>
                  </div>
                  <select className="input text-xs" value={grantUserId} onChange={(e) => setGrantUserId(e.target.value ? Number(e.target.value) : "")}>
                    <option value="">Select household member…</option>
                    {coMembers.map((m) => (
                      <option key={m.user_id} value={m.user_id}>{m.user_name} ({m.user_email})</option>
                    ))}
                  </select>
                  <div className="grid grid-cols-2 gap-1.5 max-h-48 overflow-y-auto">
                    {SCOPE_OPTIONS.map((s) => (
                      <label key={s.key} className="flex items-center gap-1.5">
                        <input
                          type="checkbox"
                          checked={grantScopes.includes(s.key)}
                          onChange={() =>
                            setGrantScopes(grantScopes.includes(s.key) ? grantScopes.filter((x) => x !== s.key) : [...grantScopes, s.key])
                          }
                        />
                        <span>{s.label}</span>
                      </label>
                    ))}
                  </div>
                  <input type="datetime-local" className="input text-xs" value={grantExpiry} onChange={(e) => setGrantExpiry(e.target.value)} />
                  <button type="submit" disabled={!grantUserId || grantScopes.length === 0} className="btn-primary text-xs w-full">
                    Save Member Permissions
                  </button>
                  {consents.length > 0 && (
                    <div className="border-t border-navy-900/10 pt-2 max-h-28 overflow-y-auto space-y-1">
                      <p className="font-bold text-navy-900/60">Recent Consent Ledger</p>
                      {consents.slice(0, 6).map((c) => (
                        <p key={c.id} className="text-[11px] text-navy-900/70">{c.action} — {c.scope_snapshot || c.consent_type}</p>
                      ))}
                    </div>
                  )}
                </form>
              )}
            </div>
          )}
        </>
      )}
    </div>
  );
}
