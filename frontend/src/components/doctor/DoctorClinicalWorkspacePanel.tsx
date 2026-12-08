import { FormEvent, useCallback, useEffect, useState } from "react";
import {
  AiContextDraftInfo,
  aiIntelApi,
  api,
  ApiError,
  ClinicalAssessmentItem,
  clinicalCoordinationApi,
  ClinicalTransferAuthItem,
  DoctorAssignmentItem,
  DoctorShiftItem,
  HospitalDepartment,
  SpecialistConsultationItem,
} from "../../lib/api";

interface Props {
  credStatus: string;
  onRefreshParent?: () => void;
}

const MY_STATUSES = [
  "AVAILABLE",
  "EXAMINING_PATIENT",
  "IN_CONSULTATION",
  "IN_PROCEDURE",
  "IN_OPERATION_THEATRE",
  "ON_CALL",
  "TEMPORARILY_UNAVAILABLE",
  "OFF_DUTY",
];

export default function DoctorClinicalWorkspacePanel({ credStatus, onRefreshParent }: Props) {
  const [shifts, setShifts] = useState<DoctorShiftItem[]>([]);
  const [assignments, setAssignments] = useState<DoctorAssignmentItem[]>([]);
  const [consultations, setConsultations] = useState<SpecialistConsultationItem[]>([]);
  const [departments, setDepartments] = useState<HospitalDepartment[]>([]);
  const [selectedAssign, setSelectedAssign] = useState<DoctorAssignmentItem | null>(null);

  // Scoped workspace state for selected encounter
  const [assessments, setAssessments] = useState<ClinicalAssessmentItem[]>([]);
  const [encConsultations, setEncConsultations] = useState<SpecialistConsultationItem[]>([]);
  const [transferAuths, setTransferAuths] = useState<ClinicalTransferAuthItem[]>([]);
  const [consultAiDraft, setConsultAiDraft] = useState<{ consultId: number; draft: AiContextDraftInfo | null } | null>(null);
  const [consultAiBusyId, setConsultAiBusyId] = useState<number | null>(null);

  // Operational availability state
  const [availForm, setAvailForm] = useState({
    availability_status: "AVAILABLE",
    reported_location_label: "",
    reason: "",
  });

  // Assessment form state
  const [assessForm, setAssessForm] = useState({
    assessment_type: "INITIAL_ASSESSMENT",
    presenting_complaint: "",
    reported_history: "",
    caregiver_observations: "",
    examination_observations: "",
    bp_systolic: "",
    bp_diastolic: "",
    heart_rate: "",
    spo2: "",
    temp_c: "",
    clinician_findings: "",
    clinician_recorded_priority: "2",
    assessment_notes: "",
    consultation_requirements: "",
  });
  const [amendModalItem, setAmendModalItem] = useState<ClinicalAssessmentItem | null>(null);
  const [amendReason, setAmendReason] = useState("");
  const [amendFindings, setAmendFindings] = useState("");

  // Request consultation form state
  const [consultReqForm, setConsultReqForm] = useState({
    requested_specialty: "Cardiology",
    requested_department_id: "",
    requested_designation: "",
    clinician_recorded_urgency: "URGENT",
    clinical_reason: "",
    handover_notes: "",
    transfer_of_primary_care: false,
  });

  // Transfer authorization form
  const [xferAuthForm, setXferAuthForm] = useState({
    target_department_id: "",
    target_resource_type: "ICU_BED",
    clinical_reason: "",
  });

  // Incoming consultation review modal / completion
  const [handoverPreview, setHandoverPreview] = useState<Awaited<
    ReturnType<typeof clinicalCoordinationApi.getConsultationHandover>
  > | null>(null);
  const [completeConsultModal, setCompleteConsultModal] = useState<SpecialistConsultationItem | null>(null);
  const [completeConsultFindings, setCompleteConsultFindings] = useState("");
  const [completeConsultNotes, setCompleteConsultNotes] = useState("");
  const [acceptTransfer, setAcceptTransfer] = useState(false);

  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const loadWorkspace = useCallback(async () => {
    try {
      const [sh, asg, cons, depts] = await Promise.all([
        clinicalCoordinationApi.getMyShifts().catch(() => []),
        clinicalCoordinationApi.listMyAssignments().catch(() => []),
        clinicalCoordinationApi.listMyConsultations().catch(() => []),
        api.get<HospitalDepartment[]>("/hospital/departments").catch(() => []),
      ]);
      setShifts(sh);
      setAssignments(asg);
      setConsultations(cons);
      setDepartments(depts);
      setSelectedAssign((cur) => {
        if (!cur) return asg.find((a) => !["COMPLETED", "DECLINED", "CANCELLED"].includes(a.assignment_status)) || asg[0] || null;
        return asg.find((a) => a.id === cur.id) || asg[0] || null;
      });
    } catch {
      /* handled by individual calls */
    }
  }, []);

  const loadSelectedEncounterData = useCallback(async (encounterId: number) => {
    try {
      const [assRows, cRows, tRows] = await Promise.all([
        clinicalCoordinationApi.listAssessments(encounterId).catch(() => []),
        clinicalCoordinationApi.listEncounterConsultations(encounterId).catch(() => []),
        clinicalCoordinationApi.listTransferAuthorizations(encounterId).catch(() => []),
      ]);
      setAssessments(assRows);
      setEncConsultations(cRows);
      setTransferAuths(tRows);
    } catch {
      setAssessments([]);
    }
  }, []);

  useEffect(() => {
    loadWorkspace();
  }, [loadWorkspace]);

  useEffect(() => {
    if (selectedAssign?.patient_encounter_id) {
      loadSelectedEncounterData(selectedAssign.patient_encounter_id);
    } else {
      setAssessments([]);
      setEncConsultations([]);
      setTransferAuths([]);
    }
  }, [selectedAssign?.patient_encounter_id, loadSelectedEncounterData]);

  async function handleUpdateAvailability(e: FormEvent) {
    e.preventDefault();
    setError(null);
    try {
      await clinicalCoordinationApi.updateMyAvailability({
        availability_status: availForm.availability_status,
        reported_location_label: availForm.reported_location_label || undefined,
        reason: availForm.reason || undefined,
      });
      setNotice(`Operational availability updated to ${availForm.availability_status}.`);
      await loadWorkspace();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to update availability");
    }
  }

  async function handleSaveAssessmentDraft(e: FormEvent) {
    e.preventDefault();
    if (!selectedAssign) return;
    setError(null);
    try {
      const vitals: Record<string, string | number> = {};
      if (assessForm.bp_systolic) vitals.bp_systolic = Number(assessForm.bp_systolic);
      if (assessForm.bp_diastolic) vitals.bp_diastolic = Number(assessForm.bp_diastolic);
      if (assessForm.heart_rate) vitals.heart_rate = Number(assessForm.heart_rate);
      if (assessForm.spo2) vitals.spo2 = Number(assessForm.spo2);
      if (assessForm.temp_c) vitals.temp_c = Number(assessForm.temp_c);

      await clinicalCoordinationApi.createAssessment(selectedAssign.patient_encounter_id, {
        doctor_assignment_id: selectedAssign.id,
        assessment_type: assessForm.assessment_type,
        presenting_complaint: assessForm.presenting_complaint || undefined,
        reported_history: assessForm.reported_history || undefined,
        caregiver_observations: assessForm.caregiver_observations || undefined,
        examination_observations: assessForm.examination_observations || undefined,
        documented_vitals: Object.keys(vitals).length ? vitals : undefined,
        clinician_findings: assessForm.clinician_findings || undefined,
        clinician_recorded_priority: Number(assessForm.clinician_recorded_priority),
        assessment_notes: assessForm.assessment_notes || undefined,
        consultation_requirements: assessForm.consultation_requirements || undefined,
      });
      setNotice("Clinical assessment DRAFT saved. Review and Sign when ready.");
      setAssessForm((f) => ({ ...f, presenting_complaint: "", examination_observations: "", clinician_findings: "", assessment_notes: "" }));
      await loadSelectedEncounterData(selectedAssign.patient_encounter_id);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to save assessment draft");
    }
  }

  async function handleRequestConsult(e: FormEvent) {
    e.preventDefault();
    if (!selectedAssign) return;
    setError(null);
    try {
      const signedSrc = assessments.find((a) => ["SIGNED", "AMENDED"].includes(a.assessment_status));
      const created = await clinicalCoordinationApi.requestConsultation(selectedAssign.patient_encounter_id, {
        source_assessment_id: signedSrc?.id,
        requested_specialty: consultReqForm.requested_specialty,
        requested_department_id: consultReqForm.requested_department_id ? Number(consultReqForm.requested_department_id) : undefined,
        requested_designation: consultReqForm.requested_designation || undefined,
        clinician_recorded_urgency: consultReqForm.clinician_recorded_urgency,
        clinical_reason: consultReqForm.clinical_reason,
        handover_notes: consultReqForm.handover_notes || undefined,
        transfer_of_primary_care: consultReqForm.transfer_of_primary_care,
      });
      setNotice(`Specialist consultation #${created.id} submitted (${created.request_status}).`);
      setConsultReqForm((f) => ({ ...f, clinical_reason: "", handover_notes: "" }));
      await Promise.all([loadWorkspace(), loadSelectedEncounterData(selectedAssign.patient_encounter_id)]);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to request consultation");
    }
  }

  async function handleAuthorizeTransfer(e: FormEvent) {
    e.preventDefault();
    if (!selectedAssign) return;
    setError(null);
    try {
      const signedSrc = assessments.find((a) => ["SIGNED", "AMENDED"].includes(a.assessment_status));
      const auth = await clinicalCoordinationApi.createTransferAuthorization(selectedAssign.patient_encounter_id, {
        source_assessment_id: signedSrc?.id,
        target_department_id: xferAuthForm.target_department_id ? Number(xferAuthForm.target_department_id) : undefined,
        target_resource_type: xferAuthForm.target_resource_type || undefined,
        clinical_reason: xferAuthForm.clinical_reason,
      });
      setNotice(`Transfer Authorization #${auth.id} approved for coordination staff.`);
      setXferAuthForm((f) => ({ ...f, clinical_reason: "" }));
      await loadSelectedEncounterData(selectedAssign.patient_encounter_id);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to authorize transfer");
    }
  }

  return (
    <div className="space-y-6 mb-6">
      <div className="card p-5 space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-navy-900/10 pb-3">
          <div>
            <h2 className="font-display text-lg font-bold text-navy-900">
              Clinician Roster, Operational Availability & Encounter Coordination
            </h2>
            <p className="text-xs text-navy-900/60">
              Manage live shift readiness, acknowledge encounter assignments (referral & walk-in), author signed assessments, and coordinate specialist escalation.
            </p>
          </div>
          <div className="flex gap-2 text-xs">
            <span className="pill bg-amber-50 text-amber-800">
              Pending Ack: {assignments.filter((a) => ["ASSIGNED", "REQUESTED"].includes(a.assignment_status)).length}
            </span>
            <span className="pill bg-teal-50 text-teal-900">
              Incoming Consults: {consultations.filter((c) => ["ASSIGNED", "ACKNOWLEDGED", "IN_PROGRESS"].includes(c.request_status)).length}
            </span>
          </div>
        </div>

        {error && <div className="rounded bg-rose-50 border border-rose-200 px-3 py-2 text-xs text-rose-800">{error}</div>}
        {notice && <div className="rounded bg-teal-50 border border-teal-200 px-3 py-2 text-xs text-teal-900">{notice}</div>}

        {/* Shift & Operational Availability Row */}
        <div className="grid gap-4 lg:grid-cols-2">
          <form onSubmit={handleUpdateAvailability} className="rounded-lg border border-navy-900/10 p-3.5 space-y-2.5">
            <h3 className="text-xs font-bold uppercase tracking-wider text-navy-900/70">
              My Operational Status & Location
            </h3>
            <div className="grid gap-2 sm:grid-cols-2">
              <select
                className="input text-xs"
                disabled={credStatus !== "VERIFIED"}
                value={availForm.availability_status}
                onChange={(e) => setAvailForm((f) => ({ ...f, availability_status: e.target.value }))}
              >
                {MY_STATUSES.map((s) => (
                  <option key={s} value={s}>{s}</option>
                ))}
              </select>
              <input
                className="input text-xs"
                disabled={credStatus !== "VERIFIED"}
                placeholder="Current hospital area (e.g. ER Triage, ICU Pod)"
                value={availForm.reported_location_label}
                onChange={(e) => setAvailForm((f) => ({ ...f, reported_location_label: e.target.value }))}
              />
            </div>
            <button type="submit" disabled={credStatus !== "VERIFIED"} className="btn-primary text-xs">
              Update Operational Status
            </button>
          </form>

          <div className="rounded-lg border border-navy-900/10 p-3.5 space-y-2">
            <h3 className="text-xs font-bold uppercase tracking-wider text-navy-900/70">
              My Scheduled Roster Shifts ({shifts.length})
            </h3>
            {shifts.length === 0 ? (
              <p className="text-xs text-navy-900/50">No shifts scheduled by Hospital Administration yet.</p>
            ) : (
              <div className="space-y-1 max-h-28 overflow-y-auto text-xs">
                {shifts.map((s) => (
                  <p key={s.id} className="text-navy-900/80">
                    <strong>{s.shift_type}{s.on_call ? " (ON-CALL)" : ""}</strong> · {new Date(s.shift_start).toLocaleString()} – {new Date(s.shift_end).toLocaleString()} · <span className="font-mono text-[10px]">{s.shift_status}</span>
                  </p>
                ))}
              </div>
            )}
          </div>
        </div>

        {/* Assigned Encounters Queue + Clinical Workspace */}
        <div className="grid gap-4 lg:grid-cols-[320px_1fr]">
          <div className="space-y-2">
            <h3 className="text-xs font-bold uppercase tracking-wider text-navy-900/70">
              My Encounter Assignments ({assignments.length})
            </h3>
            {assignments.length === 0 && (
              <p className="rounded border border-navy-900/10 p-3 text-xs text-navy-900/50">
                No encounter clinical assignments assigned to you yet.
              </p>
            )}
            {assignments.map((a) => (
              <div
                key={a.id}
                onClick={() => setSelectedAssign(a)}
                className={`cursor-pointer rounded-lg border p-3 text-xs space-y-1.5 transition ${
                  selectedAssign?.id === a.id ? "border-teal-600 bg-teal-50/30" : "border-navy-900/10 hover:border-navy-900/25"
                }`}
              >
                <div className="flex items-center justify-between gap-1">
                  <span className="font-semibold text-navy-900">{a.patient_display_name || "Patient"}</span>
                  <span className="pill bg-slate-100 text-slate-800 text-[10px]">{a.assignment_status}</span>
                </div>
                <p className="text-[11px] text-navy-900/60">
                  <span className="font-mono">{a.encounter_reference}</span> · {a.assignment_type}
                </p>
                {a.encounter_location && <p className="text-[11px] text-teal-800">📍 {a.encounter_location}</p>}
                <div className="flex flex-wrap gap-1.5 pt-1" onClick={(e) => e.stopPropagation()}>
                  {["REQUESTED", "ASSIGNED"].includes(a.assignment_status) && (
                    <>
                      <button
                        type="button"
                        onClick={async () => {
                          await clinicalCoordinationApi.acknowledgeAssignment(a.id);
                          loadWorkspace();
                          onRefreshParent?.();
                        }}
                        className="rounded bg-teal-600 px-2 py-1 text-[10px] font-semibold text-white"
                      >
                        Acknowledge
                      </button>
                      <button
                        type="button"
                        onClick={async () => {
                          const reason = window.prompt("Decline reason:", "Schedule conflict / unavailable");
                          if (!reason) return;
                          await clinicalCoordinationApi.declineAssignment(a.id, reason);
                          loadWorkspace();
                        }}
                        className="rounded bg-rose-100 px-2 py-1 text-[10px] font-semibold text-rose-800"
                      >
                        Decline
                      </button>
                    </>
                  )}
                  {["ASSIGNED", "ACKNOWLEDGED"].includes(a.assignment_status) && (
                    <button
                      type="button"
                      onClick={async () => {
                        await clinicalCoordinationApi.startAssignment(a.id);
                        loadWorkspace();
                      }}
                      className="rounded bg-indigo-600 px-2 py-1 text-[10px] font-semibold text-white"
                    >
                      Start Exam
                    </button>
                  )}
                  {["ACKNOWLEDGED", "IN_PROGRESS"].includes(a.assignment_status) && (
                    <button
                      type="button"
                      onClick={async () => {
                        await clinicalCoordinationApi.completeAssignment(a.id, "Clinical assignment completed");
                        loadWorkspace();
                        onRefreshParent?.();
                      }}
                      className="rounded bg-emerald-700 px-2 py-1 text-[10px] font-semibold text-white"
                    >
                      Complete
                    </button>
                  )}
                </div>
              </div>
            ))}
          </div>

          {selectedAssign ? (
            <div className="space-y-4 rounded-lg border border-navy-900/10 p-4">
              <div className="flex flex-wrap items-center justify-between gap-2 border-b border-navy-900/10 pb-2">
                <div>
                  <h4 className="font-display text-base font-bold text-navy-900">
                    Encounter Clinical Workspace — {selectedAssign.encounter_reference} ({selectedAssign.patient_display_name})
                  </h4>
                  <p className="text-[11px] text-navy-900/60">
                    Role: {selectedAssign.assignment_type} · Location: {selectedAssign.encounter_location || "Registered at reception"}
                  </p>
                </div>
              </div>

              {/* 1. Initial / Reassessment Form */}
              <form onSubmit={handleSaveAssessmentDraft} className="space-y-2.5 bg-slate-50/70 rounded-lg p-3 border border-slate-200">
                <p className="text-xs font-bold uppercase tracking-wider text-navy-900/70">
                  Structured Clinician Assessment (Draft → Explicit Physician Sign)
                </p>
                <div className="grid gap-2 sm:grid-cols-2">
                  <select
                    className="input text-xs"
                    value={assessForm.assessment_type}
                    onChange={(e) => setAssessForm((f) => ({ ...f, assessment_type: e.target.value }))}
                  >
                    <option value="INITIAL_ASSESSMENT">INITIAL_ASSESSMENT</option>
                    <option value="SPECIALIST_FINDINGS">SPECIALIST_FINDINGS</option>
                    <option value="REASSESSMENT">REASSESSMENT</option>
                  </select>
                  <select
                    className="input text-xs"
                    value={assessForm.clinician_recorded_priority}
                    onChange={(e) => setAssessForm((f) => ({ ...f, clinician_recorded_priority: e.target.value }))}
                  >
                    <option value="1">Priority 1 (Immediate)</option>
                    <option value="2">Priority 2 (Urgent)</option>
                    <option value="3">Priority 3 (Standard)</option>
                  </select>
                  <input
                    className="input text-xs sm:col-span-2"
                    placeholder="Presenting complaint *"
                    value={assessForm.presenting_complaint}
                    onChange={(e) => setAssessForm((f) => ({ ...f, presenting_complaint: e.target.value }))}
                  />
                  <input
                    className="input text-xs"
                    placeholder="Patient/caregiver reported history"
                    value={assessForm.reported_history}
                    onChange={(e) => setAssessForm((f) => ({ ...f, reported_history: e.target.value }))}
                  />
                  <input
                    className="input text-xs"
                    placeholder="Documented vitals (BP sys/dia, HR, SpO2, Temp) — e.g. below"
                    disabled
                    value="Raw vitals documented below (never AI-diagnosed)"
                  />
                </div>
                <div className="grid grid-cols-5 gap-2">
                  <input type="number" className="input text-xs" placeholder="BP Sys" value={assessForm.bp_systolic} onChange={(e) => setAssessForm((f) => ({ ...f, bp_systolic: e.target.value }))} />
                  <input type="number" className="input text-xs" placeholder="BP Dia" value={assessForm.bp_diastolic} onChange={(e) => setAssessForm((f) => ({ ...f, bp_diastolic: e.target.value }))} />
                  <input type="number" className="input text-xs" placeholder="HR bpm" value={assessForm.heart_rate} onChange={(e) => setAssessForm((f) => ({ ...f, heart_rate: e.target.value }))} />
                  <input type="number" className="input text-xs" placeholder="SpO2 %" value={assessForm.spo2} onChange={(e) => setAssessForm((f) => ({ ...f, spo2: e.target.value }))} />
                  <input type="number" step="0.1" className="input text-xs" placeholder="Temp °C" value={assessForm.temp_c} onChange={(e) => setAssessForm((f) => ({ ...f, temp_c: e.target.value }))} />
                </div>
                <textarea
                  rows={2}
                  className="input text-xs w-full"
                  placeholder="Examination observations & clinician findings *"
                  value={assessForm.examination_observations}
                  onChange={(e) => setAssessForm((f) => ({ ...f, examination_observations: e.target.value }))}
                />
                <input
                  className="input text-xs w-full"
                  placeholder="Clinician clinical findings summary"
                  value={assessForm.clinician_findings}
                  onChange={(e) => setAssessForm((f) => ({ ...f, clinician_findings: e.target.value }))}
                />
                <button type="submit" className="btn-primary text-xs">
                  Save Assessment Draft
                </button>
              </form>

              {/* Existing Assessments + Sign / Amend */}
              {assessments.length > 0 && (
                <div className="space-y-2 text-xs">
                  <p className="font-bold uppercase tracking-wider text-navy-900/70">Clinical Assessments ({assessments.length})</p>
                  {assessments.map((ca) => (
                    <div key={ca.id} className="rounded border border-navy-900/10 p-2.5 space-y-1">
                      <div className="flex items-center justify-between">
                        <span className="font-semibold text-navy-900">
                          v{ca.version} · {ca.assessment_type} · {ca.assessment_status} (Dr. {ca.assessed_by_name})
                        </span>
                        <div className="flex gap-1.5">
                          {ca.assessment_status === "DRAFT" && (
                            <button
                              type="button"
                              onClick={async () => {
                                await clinicalCoordinationApi.signAssessment(ca.id);
                                loadSelectedEncounterData(selectedAssign.patient_encounter_id);
                              }}
                              className="rounded bg-emerald-700 px-2 py-0.5 text-[10px] font-semibold text-white"
                            >
                              Sign Assessment
                            </button>
                          )}
                          {["SIGNED", "AMENDED"].includes(ca.assessment_status) && (
                            <button
                              type="button"
                              onClick={() => {
                                setAmendModalItem(ca);
                                setAmendReason("");
                                setAmendFindings(ca.clinician_findings || "");
                              }}
                              className="btn-secondary text-[10px] py-0.5 px-2"
                            >
                              Amend
                            </button>
                          )}
                        </div>
                      </div>
                      {ca.presenting_complaint && <p>Complaint: {ca.presenting_complaint}</p>}
                      {ca.examination_observations && <p className="text-navy-900/75">Exam: {ca.examination_observations}</p>}
                      {ca.clinician_findings && <p className="text-navy-900/80 font-medium">Findings: {ca.clinician_findings}</p>}
                    </div>
                  ))}
                </div>
              )}

              {/* 2. Request Specialist Consultation / Junior-to-Senior Escalation + Transfer Authorization */}
              <div className="grid gap-3 md:grid-cols-2">
                <form onSubmit={handleRequestConsult} className="rounded-lg border border-navy-900/10 p-3 space-y-2 text-xs">
                  <p className="font-bold uppercase tracking-wider text-navy-900/70">Request Specialist Consultation</p>
                  <input
                    required
                    className="input text-xs w-full"
                    placeholder="Requested specialty (e.g. Cardiology)"
                    value={consultReqForm.requested_specialty}
                    onChange={(e) => setConsultReqForm((f) => ({ ...f, requested_specialty: e.target.value }))}
                  />
                  <div className="grid grid-cols-2 gap-2">
                    <select
                      className="input text-xs"
                      value={consultReqForm.requested_designation}
                      onChange={(e) => setConsultReqForm((f) => ({ ...f, requested_designation: e.target.value }))}
                    >
                      <option value="">Any Designation</option>
                      <option value="SPECIALIST">SPECIALIST+</option>
                      <option value="SENIOR_SPECIALIST">SENIOR_SPECIALIST+</option>
                      <option value="CONSULTANT">CONSULTANT</option>
                    </select>
                    <select
                      className="input text-xs"
                      value={consultReqForm.clinician_recorded_urgency}
                      onChange={(e) => setConsultReqForm((f) => ({ ...f, clinician_recorded_urgency: e.target.value }))}
                    >
                      <option value="ROUTINE">ROUTINE</option>
                      <option value="URGENT">URGENT</option>
                      <option value="EMERGENT">EMERGENT</option>
                    </select>
                  </div>
                  <input
                    required
                    className="input text-xs w-full"
                    placeholder="Clinical reason for consultation *"
                    value={consultReqForm.clinical_reason}
                    onChange={(e) => setConsultReqForm((f) => ({ ...f, clinical_reason: e.target.value }))}
                  />
                  <label className="flex items-center gap-2 text-[11px]">
                    <input
                      type="checkbox"
                      checked={consultReqForm.transfer_of_primary_care}
                      onChange={(e) => setConsultReqForm((f) => ({ ...f, transfer_of_primary_care: e.target.checked }))}
                    />
                    Request transfer of primary care responsibility
                  </label>
                  <button type="submit" className="btn-primary text-xs">Submit Consultation Request</button>
                </form>

                <form onSubmit={handleAuthorizeTransfer} className="rounded-lg border border-navy-900/10 p-3 space-y-2 text-xs">
                  <p className="font-bold uppercase tracking-wider text-navy-900/70">Authorize Clinical Transfer (ICU / OT)</p>
                  <select
                    className="input text-xs w-full"
                    value={xferAuthForm.target_department_id}
                    onChange={(e) => setXferAuthForm((f) => ({ ...f, target_department_id: e.target.value }))}
                  >
                    <option value="">Target Department (optional)</option>
                    {departments.map((d) => (
                      <option key={d.id} value={d.id}>{d.department_name}</option>
                    ))}
                  </select>
                  <select
                    className="input text-xs w-full"
                    value={xferAuthForm.target_resource_type}
                    onChange={(e) => setXferAuthForm((f) => ({ ...f, target_resource_type: e.target.value }))}
                  >
                    <option value="ICU_BED">ICU_BED</option>
                    <option value="OT">OT</option>
                    <option value="CATH_LAB">CATH_LAB</option>
                    <option value="ER_BED">ER_BED</option>
                  </select>
                  <input
                    required
                    className="input text-xs w-full"
                    placeholder="Clinical reason for escalated transfer *"
                    value={xferAuthForm.clinical_reason}
                    onChange={(e) => setXferAuthForm((f) => ({ ...f, clinical_reason: e.target.value }))}
                  />
                  <button type="submit" className="btn-primary text-xs">Approve Transfer Authorization</button>
                  {transferAuths.length > 0 && (
                    <div className="pt-1 text-[11px] text-navy-900/60">
                      Active Auths: {transferAuths.map((a) => `#${a.id} (${a.authorization_status})`).join(", ")}
                    </div>
                  )}
                </form>
              </div>

              {encConsultations.length > 0 && (
                <div className="text-xs space-y-1.5 border-t border-navy-900/10 pt-2">
                  <p className="font-bold uppercase tracking-wider text-navy-900/70">
                    Encounter Consultations ({encConsultations.length})
                  </p>
                  {encConsultations.map((c) => (
                    <p key={c.id}>
                      Consult #{c.id} ({c.requested_specialty}) · <strong>{c.request_status}</strong>
                      {c.assigned_doctor_name ? ` · Dr. ${c.assigned_doctor_name}` : ""}
                      {c.specialist_findings ? ` — Findings: ${c.specialist_findings}` : ""}
                    </p>
                  ))}
                </div>
              )}
            </div>
          ) : (
            <div className="rounded-lg border border-navy-900/10 p-6 text-center text-xs text-navy-900/50">
              Select an active assignment from your queue to document assessments, request specialist reviews, or authorize ICU transfers.
            </div>
          )}
        </div>

        {/* Incoming Specialist Consultations Queue */}
        {consultations.length > 0 && (
          <div className="border-t border-navy-900/10 pt-4 space-y-2.5">
            <h3 className="font-display text-sm font-bold text-navy-900">
              Incoming Specialist Consultations & Doctor-to-Doctor Handovers
            </h3>
            <div className="grid gap-3 md:grid-cols-2 text-xs">
              {consultations.map((c) => (
                <div key={c.id} className="rounded-lg border border-navy-900/10 p-3 space-y-1.5">
                  <div className="flex items-center justify-between">
                    <span className="font-semibold text-navy-900">
                      Consult #{c.id} · {c.encounter_reference} ({c.requested_specialty})
                    </span>
                    <span className="pill bg-indigo-50 text-indigo-800 text-[10px]">{c.request_status}</span>
                  </div>
                  <p className="text-navy-900/70">Requested by Dr. {c.requesting_doctor_name}: {c.clinical_reason}</p>
                  <div className="flex flex-wrap gap-1.5 pt-1">
                    <button
                      type="button"
                      onClick={async () => {
                        const ctx = await clinicalCoordinationApi.getConsultationHandover(c.id);
                        setHandoverPreview(ctx);
                      }}
                      className="btn-secondary text-[11px]"
                    >
                      Inspect Clinical Handover
                    </button>
                    <button
                      type="button"
                      disabled={consultAiBusyId === c.id}
                      onClick={async () => {
                        setConsultAiBusyId(c.id);
                        try {
                          const res = await aiIntelApi.generateConsultationAiPacket(c.id);
                          setConsultAiDraft({ consultId: c.id, draft: res.draft });
                        } finally {
                          setConsultAiBusyId(null);
                        }
                      }}
                      className="rounded border border-teal-300 bg-teal-50 px-2.5 py-1 text-[11px] font-semibold text-teal-900 hover:bg-teal-100"
                    >
                      {consultAiBusyId === c.id ? "Preparing Packet…" : "⚡ Prepare AI Consult Packet"}
                    </button>
                    {c.request_status === "ASSIGNED" && (
                      <button
                        type="button"
                        onClick={async () => {
                          await clinicalCoordinationApi.acknowledgeConsultation(c.id);
                          loadWorkspace();
                        }}
                        className="rounded bg-teal-600 px-2.5 py-1 text-[11px] font-semibold text-white"
                      >
                        Acknowledge
                      </button>
                    )}
                    {["ASSIGNED", "ACKNOWLEDGED", "CLARIFICATION_REQUIRED"].includes(c.request_status) && (
                      <button
                        type="button"
                        onClick={async () => {
                          await clinicalCoordinationApi.startConsultation(c.id);
                          loadWorkspace();
                        }}
                        className="rounded bg-indigo-600 px-2.5 py-1 text-[11px] font-semibold text-white"
                      >
                        Start Consult
                      </button>
                    )}
                    {["ACKNOWLEDGED", "IN_PROGRESS"].includes(c.request_status) && (
                      <button
                        type="button"
                        onClick={() => {
                          setCompleteConsultModal(c);
                          setCompleteConsultFindings("");
                          setCompleteConsultNotes("");
                          setAcceptTransfer(c.transfer_of_primary_care);
                        }}
                        className="rounded bg-emerald-700 px-2.5 py-1 text-[11px] font-semibold text-white"
                      >
                        Record Findings & Complete
                      </button>
                    )}
                  </div>
                </div>
              ))}
            </div>
          </div>
        )}
      </div>

      {/* Amend Signed Assessment Modal */}
      {amendModalItem && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-navy-900/40 p-4">
          <form
            onSubmit={async (e) => {
              e.preventDefault();
              await clinicalCoordinationApi.amendAssessment(amendModalItem.id, {
                amendment_reason: amendReason,
                clinician_findings: amendFindings,
              });
              setAmendModalItem(null);
              if (selectedAssign) loadSelectedEncounterData(selectedAssign.patient_encounter_id);
            }}
            className="card w-full max-w-md p-5 space-y-3"
          >
            <h3 className="font-display text-base font-bold text-navy-900">
              Amend Signed Assessment v{amendModalItem.version}
            </h3>
            <input
              required
              className="input text-xs w-full"
              placeholder="Amendment reason *"
              value={amendReason}
              onChange={(e) => setAmendReason(e.target.value)}
            />
            <textarea
              rows={3}
              className="input text-xs w-full"
              placeholder="Updated clinician findings"
              value={amendFindings}
              onChange={(e) => setAmendFindings(e.target.value)}
            />
            <div className="flex justify-end gap-2">
              <button type="button" onClick={() => setAmendModalItem(null)} className="btn-secondary text-xs">Cancel</button>
              <button type="submit" className="btn-primary text-xs">Sign Amended Version</button>
            </div>
          </form>
        </div>
      )}

      {/* Handover Preview Modal */}
      {handoverPreview && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-navy-900/40 p-4">
          <div className="card w-full max-w-2xl max-h-[85vh] overflow-y-auto p-5 space-y-3 text-xs">
            <div className="flex items-center justify-between border-b border-navy-900/10 pb-2">
              <h3 className="font-display text-base font-bold text-navy-900">
                Doctor-to-Doctor Handover Context (Consult #{handoverPreview.consultation.id})
              </h3>
              <button type="button" onClick={() => setHandoverPreview(null)} className="text-sm font-bold">✕</button>
            </div>
            <p><strong>Encounter:</strong> {handoverPreview.encounter?.encounter_reference} · Location: {handoverPreview.encounter?.current_ward_name || "Registered"} {handoverPreview.encounter?.current_bed_code || ""}</p>
            <p><strong>Reason:</strong> {handoverPreview.consultation.clinical_reason}</p>
            {handoverPreview.source_assessment && (
              <div className="rounded bg-slate-50 p-2.5 border border-slate-200">
                <p className="font-semibold">Initial Assessment v{handoverPreview.source_assessment.version} ({handoverPreview.source_assessment.assessment_status})</p>
                <p>{handoverPreview.source_assessment.examination_observations || handoverPreview.source_assessment.clinician_findings}</p>
              </div>
            )}
            {handoverPreview.ai_draft_handover && (
              <div className="rounded bg-amber-50 p-2.5 border border-amber-200">
                <p className="font-semibold text-amber-900">{handoverPreview.ai_draft_handover.notice}</p>
              </div>
            )}
          </div>
        </div>
      )}

      {/* Consultation AI Packet Modal */}
      {consultAiDraft && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-navy-900/40 p-4">
          <div className="card w-full max-w-2xl max-h-[85vh] overflow-y-auto p-5 space-y-3 text-xs">
            <div className="flex items-center justify-between border-b border-navy-900/10 pb-2">
              <h3 className="font-display text-base font-bold text-navy-900">
                AI Specialist Consultation Packet (Consult #{consultAiDraft.consultId})
              </h3>
              <button type="button" onClick={() => setConsultAiDraft(null)} className="text-sm font-bold">✕</button>
            </div>
            {consultAiDraft.draft ? (
              <div className="space-y-2.5">
                <p className="text-[11px] text-navy-900/60">
                  Draft v{consultAiDraft.draft.version} · {consultAiDraft.draft.generation_mode} · {consultAiDraft.draft.validation_status}
                </p>
                <div className="rounded border border-amber-300 bg-amber-50 p-2 text-[11px] text-amber-950">
                  {consultAiDraft.draft.structured_content?.disclaimer || "Information-only clinical packet; specialist physician review required."}
                </div>
                {consultAiDraft.draft.structured_content?.section_a_current_emergency && (
                  <div className="rounded border border-navy-900/10 p-2">
                    <span className="text-[10px] font-bold uppercase text-teal-800">CURRENT INCIDENT</span>
                    <p className="mt-0.5 text-navy-900">
                      {consultAiDraft.draft.structured_content.section_a_current_emergency.emergency_type || "Emergency"} —{" "}
                      {consultAiDraft.draft.structured_content.section_a_current_emergency.initial_symptoms || "No initial symptoms"}
                    </p>
                  </div>
                )}
                {(consultAiDraft.draft.structured_content?.section_d_medications_and_allergies?.allergies || []).map((st, idx) => (
                  <div key={`alg-${idx}`} className="rounded border border-coral-200 bg-coral-50/40 p-2">
                    <span className="text-[10px] font-bold uppercase text-coral-800">{st.evidence_category}</span>
                    <p className="mt-0.5 text-navy-900">{st.statement}</p>
                  </div>
                ))}
                {(consultAiDraft.draft.structured_content?.section_d_medications_and_allergies?.medications || []).map((st, idx) => (
                  <div key={`med-${idx}`} className="rounded border border-navy-900/10 p-2">
                    <span className="text-[10px] font-bold uppercase text-indigo-800">{st.evidence_category}</span>
                    <p className="mt-0.5 text-navy-900">{st.statement}</p>
                  </div>
                ))}
              </div>
            ) : (
              <p className="italic text-navy-900/60">No structured draft generated.</p>
            )}
          </div>
        </div>
      )}

      {/* Complete Consultation Modal */}
      {completeConsultModal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-navy-900/40 p-4">
          <form
            onSubmit={async (e) => {
              e.preventDefault();
              await clinicalCoordinationApi.completeConsultation(completeConsultModal.id, {
                specialist_findings: completeConsultFindings,
                completion_notes: completeConsultNotes || undefined,
                accept_primary_care_transfer: acceptTransfer,
              });
              setCompleteConsultModal(null);
              loadWorkspace();
              onRefreshParent?.();
            }}
            className="card w-full max-w-md p-5 space-y-3"
          >
            <h3 className="font-display text-base font-bold text-navy-900">
              Complete Specialist Consultation #{completeConsultModal.id}
            </h3>
            <textarea
              required
              rows={3}
              className="input text-xs w-full"
              placeholder="Independent specialist findings *"
              value={completeConsultFindings}
              onChange={(e) => setCompleteConsultFindings(e.target.value)}
            />
            <input
              className="input text-xs w-full"
              placeholder="Recommendations / coordination notes"
              value={completeConsultNotes}
              onChange={(e) => setCompleteConsultNotes(e.target.value)}
            />
            {completeConsultModal.transfer_of_primary_care && (
              <label className="flex items-center gap-2 text-xs font-medium text-navy-900">
                <input type="checkbox" checked={acceptTransfer} onChange={(e) => setAcceptTransfer(e.target.checked)} />
                Accept transfer of primary treating responsibility
              </label>
            )}
            <div className="flex justify-end gap-2">
              <button type="button" onClick={() => setCompleteConsultModal(null)} className="btn-secondary text-xs">Cancel</button>
              <button type="submit" className="btn-primary text-xs">Complete Consultation</button>
            </div>
          </form>
        </div>
      )}
    </div>
  );
}
