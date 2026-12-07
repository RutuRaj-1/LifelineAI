import { FormEvent, useCallback, useEffect, useState } from "react";
import {
  ApiError,
  clinicalCoordinationApi,
  ClinicalTransferAuthItem,
  DoctorAssignmentItem,
  DoctorEligibilityItem,
  DoctorShiftItem,
  HospitalDepartment,
  hospitalEncountersApi,
  PatientEncounterItem,
  SpecialistConsultationItem,
} from "../../lib/api";

interface Props {
  departments: HospitalDepartment[];
  perms: string[];
  onRefreshParent?: () => void;
}

type SubView = "roster" | "assignments" | "consultations" | "transfers";

const DESIGNATIONS = [
  "JUNIOR_DOCTOR",
  "RESIDENT",
  "MEDICAL_OFFICER",
  "SPECIALIST",
  "SENIOR_SPECIALIST",
  "CONSULTANT",
];

const SHIFT_TYPES = ["MORNING", "AFTERNOON", "NIGHT", "ON_CALL", "CUSTOM"];
const AVAIL_STATES = [
  "AVAILABLE",
  "ON_CALL",
  "EXAMINING_PATIENT",
  "IN_CONSULTATION",
  "IN_PROCEDURE",
  "IN_OPERATION_THEATRE",
  "TEMPORARILY_UNAVAILABLE",
  "OFF_DUTY",
];

export default function ClinicalCoordinationPanel({ departments, perms, onRefreshParent }: Props) {
  const hasPerm = useCallback((p: string) => perms.includes(p), [perms]);

  const [subView, setSubView] = useState<SubView>("roster");
  const [shifts, setShifts] = useState<DoctorShiftItem[]>([]);
  const [doctors, setDoctors] = useState<DoctorEligibilityItem[]>([]);
  const [encounters, setEncounters] = useState<PatientEncounterItem[]>([]);
  const [assignments, setAssignments] = useState<DoctorAssignmentItem[]>([]);
  const [consultations, setConsultations] = useState<SpecialistConsultationItem[]>([]);
  const [transferAuths, setTransferAuths] = useState<ClinicalTransferAuthItem[]>([]);
  const [deptFilter, setDeptFilter] = useState("");
  const [specFilter, setSpecFilter] = useState("");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  // Roster forms
  const [showShiftModal, setShowShiftModal] = useState(false);
  const [shiftForm, setShiftForm] = useState({
    doctor_id: "",
    department_id: "",
    shift_start: "",
    shift_end: "",
    shift_type: "MORNING",
    on_call: false,
    notes: "",
  });
  const [desigModalDoc, setDesigModalDoc] = useState<DoctorEligibilityItem | null>(null);
  const [desigForm, setDesigForm] = useState({ designation: "SPECIALIST", department_id: "", experience_years: "" });
  const [availModalDoc, setAvailModalDoc] = useState<DoctorEligibilityItem | null>(null);
  const [availForm, setAvailForm] = useState({
    availability_status: "AVAILABLE",
    current_department_id: "",
    assigned_location_label: "",
    reason: "",
  });

  // Initial Clinician Assignment form
  const [assignForm, setAssignForm] = useState({
    patient_encounter_id: "",
    doctor_id: "",
    assignment_type: "INITIAL_ASSESSMENT",
    assignment_reason: "",
  });

  // Consultation assignment modal
  const [consultAssignTarget, setConsultAssignTarget] = useState<SpecialistConsultationItem | null>(null);
  const [consultEligibleDocs, setConsultEligibleDocs] = useState<DoctorEligibilityItem[]>([]);
  const [selectedConsultDocId, setSelectedConsultDocId] = useState("");

  const loadAll = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const rosterPromise = hasPerm("DOCTOR_ROSTER_READ")
        ? clinicalCoordinationApi.getHospitalRoster({
            department_id: deptFilter ? Number(deptFilter) : undefined,
            specialty: specFilter || undefined,
          })
        : hasPerm("DOCTOR_AVAILABILITY_READ")
        ? clinicalCoordinationApi
            .getHospitalAvailability({
              department_id: deptFilter ? Number(deptFilter) : undefined,
              specialty: specFilter || undefined,
            })
            .then((docs) => ({ hospital_id: 0, shifts: [], doctors: docs }))
        : Promise.resolve({ hospital_id: 0, shifts: [], doctors: [] });

      const encPromise = hasPerm("ENCOUNTER_READ_OPERATIONAL")
        ? hospitalEncountersApi.list()
        : Promise.resolve([]);
      const assignPromise = hasPerm("DOCTOR_ASSIGNMENT_READ")
        ? clinicalCoordinationApi.listHospitalAssignments()
        : Promise.resolve([]);
      const consultPromise = hasPerm("SPECIALIST_CONSULTATION_COORDINATE")
        ? clinicalCoordinationApi.listHospitalConsultations()
        : Promise.resolve([]);

      const [rosterRes, encRows, assignRows, consultRows] = await Promise.all([
        rosterPromise,
        encPromise,
        assignPromise,
        consultPromise,
      ]);
      setShifts(rosterRes.shifts);
      setDoctors(rosterRes.doctors);
      setEncounters(encRows);
      setAssignments(assignRows);
      setConsultations(consultRows);

      if (encRows.length && hasPerm("ENCOUNTER_READ_OPERATIONAL")) {
        const activeEncs = encRows.filter((e) => !["CLOSED", "CANCELLED"].includes(e.encounter_status)).slice(0, 12);
        const authLists = await Promise.all(
          activeEncs.map((e) => clinicalCoordinationApi.listTransferAuthorizations(e.id).catch(() => []))
        );
        setTransferAuths(authLists.flat());
      } else {
        setTransferAuths([]);
      }
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to load clinical coordination data");
    } finally {
      setLoading(false);
    }
  }, [deptFilter, specFilter, hasPerm]);

  useEffect(() => {
    loadAll();
  }, [loadAll]);

  async function handleCreateShift(e: FormEvent) {
    e.preventDefault();
    setError(null);
    try {
      await clinicalCoordinationApi.createShift(Number(shiftForm.doctor_id), {
        department_id: shiftForm.department_id ? Number(shiftForm.department_id) : undefined,
        shift_start: new Date(shiftForm.shift_start).toISOString(),
        shift_end: new Date(shiftForm.shift_end).toISOString(),
        shift_type: shiftForm.shift_type,
        availability_status: shiftForm.on_call ? "ON_CALL" : "AVAILABLE",
        timezone_name: Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC",
        on_call: shiftForm.on_call,
        notes: shiftForm.notes || undefined,
      });
      setShowShiftModal(false);
      setNotice("Doctor roster shift scheduled.");
      await loadAll();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to schedule shift");
    }
  }

  async function handleSaveDesignation(e: FormEvent) {
    e.preventDefault();
    if (!desigModalDoc) return;
    setError(null);
    try {
      await clinicalCoordinationApi.updateDesignation(desigModalDoc.doctor.id, {
        designation: desigForm.designation,
        department_id: desigForm.department_id ? Number(desigForm.department_id) : undefined,
        experience_years: desigForm.experience_years ? Number(desigForm.experience_years) : undefined,
      });
      setDesigModalDoc(null);
      setNotice(`Updated designation for Dr. ${desigModalDoc.doctor.name}.`);
      await loadAll();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to update designation");
    }
  }

  async function handleSaveDoctorAvailability(e: FormEvent) {
    e.preventDefault();
    if (!availModalDoc) return;
    setError(null);
    try {
      await clinicalCoordinationApi.updateHospitalDoctorAvailability(availModalDoc.doctor.id, {
        availability_status: availForm.availability_status,
        current_department_id: availForm.current_department_id ? Number(availForm.current_department_id) : undefined,
        assigned_location_label: availForm.assigned_location_label || undefined,
        reason: availForm.reason || undefined,
      });
      setAvailModalDoc(null);
      setNotice(`Updated operational status for Dr. ${availModalDoc.doctor.name}.`);
      await loadAll();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to update operational availability");
    }
  }

  async function handleAssignClinician(e: FormEvent) {
    e.preventDefault();
    setError(null);
    try {
      const res = await clinicalCoordinationApi.createAssignment({
        patient_encounter_id: Number(assignForm.patient_encounter_id),
        doctor_id: Number(assignForm.doctor_id),
        assignment_type: assignForm.assignment_type,
        assignment_reason: assignForm.assignment_reason || undefined,
      });
      setNotice(`Assigned Dr. ${res.doctor_name} (${res.assignment_type}) to ${res.encounter_reference}.`);
      setAssignForm({ patient_encounter_id: "", doctor_id: "", assignment_type: "INITIAL_ASSESSMENT", assignment_reason: "" });
      await loadAll();
      onRefreshParent?.();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to assign clinician");
    }
  }

  async function openConsultAssignModal(c: SpecialistConsultationItem) {
    setConsultAssignTarget(c);
    setSelectedConsultDocId("");
    try {
      const elig = await clinicalCoordinationApi.getEligibleDoctorsForConsultation(c.id);
      setConsultEligibleDocs(elig);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to evaluate eligible specialists");
    }
  }

  async function handleAssignSpecialist(e: FormEvent) {
    e.preventDefault();
    if (!consultAssignTarget || !selectedConsultDocId) return;
    setError(null);
    try {
      await clinicalCoordinationApi.assignConsultationDoctor(
        consultAssignTarget.id,
        Number(selectedConsultDocId),
        "Assigned via hospital clinical coordination queue"
      );
      setConsultAssignTarget(null);
      setNotice(`Specialist assigned for Consultation #${consultAssignTarget.id}.`);
      await loadAll();
      onRefreshParent?.();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to assign specialist");
    }
  }

  const arrivedAwaitingAssignment = encounters.filter(
    (e) =>
      !["CLOSED", "CANCELLED", "DISCHARGED"].includes(e.encounter_status) &&
      !assignments.some(
        (a) =>
          a.patient_encounter_id === e.id &&
          ["REQUESTED", "ASSIGNED", "ACKNOWLEDGED", "IN_PROGRESS"].includes(a.assignment_status)
      )
  );

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="font-display text-xl font-bold text-navy-900">
            Hospital Clinical Coordination, Doctor Roster & Consultations
          </h2>
          <p className="text-xs text-navy-900/60">
            Shift schedules, live clinician availability & location, initial clinical assignments, specialist escalation, and physician-authorized transfers.
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          {([
            ["roster", `👨‍⚕️ Roster & Operational Board (${doctors.length})`],
            ["assignments", `📋 Clinical Assignments (${assignments.length})`],
            ["consultations", `🩺 Specialist Consults (${consultations.filter((c) => !["COMPLETED", "CANCELLED", "DECLINED"].includes(c.request_status)).length})`],
            ["transfers", `🚑 Clinical Transfer Auths (${transferAuths.filter((a) => a.authorization_status === "APPROVED").length})`],
          ] as [SubView, string][]).map(([key, label]) => (
            <button
              key={key}
              type="button"
              onClick={() => setSubView(key)}
              className={`rounded-lg px-3 py-1.5 text-xs font-semibold transition ${
                subView === key ? "bg-teal-700 text-white" : "bg-navy-900/5 text-navy-900/70 hover:bg-navy-900/10"
              }`}
            >
              {label}
            </button>
          ))}
        </div>
      </div>

      {error && (
        <div className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-800">{error}</div>
      )}
      {notice && (
        <div className="rounded-lg border border-teal-200 bg-teal-50 px-3 py-2 text-xs text-teal-900">{notice}</div>
      )}

      {/* Filter Bar */}
      <div className="card p-3 flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap gap-2">
          <select
            className="input text-xs"
            value={deptFilter}
            onChange={(e) => setDeptFilter(e.target.value)}
          >
            <option value="">All Departments</option>
            {departments.map((d) => (
              <option key={d.id} value={d.id}>{d.department_name}</option>
            ))}
          </select>
          <input
            className="input text-xs"
            placeholder="Filter specialty…"
            value={specFilter}
            onChange={(e) => setSpecFilter(e.target.value)}
          />
        </div>
        <div className="flex gap-2">
          {hasPerm("DOCTOR_ROSTER_MANAGE") && (
            <button type="button" onClick={() => setShowShiftModal(true)} className="btn-primary text-xs">
              + Schedule Doctor Shift
            </button>
          )}
          <button type="button" onClick={loadAll} className="btn-secondary text-xs">
            🔄 Refresh
          </button>
        </div>
      </div>

      {loading && <div className="card p-6 text-center text-xs text-navy-900/50">Loading clinical coordination board…</div>}

      {/* SUBVIEW 1: DOCTOR ROSTER & OPERATIONAL AVAILABILITY BOARD */}
      {!loading && subView === "roster" && (
        <div className="space-y-4">
          <div className="card p-4 space-y-3">
            <h3 className="font-display text-sm font-bold text-navy-900">
              Clinician Operational Readiness & Location Board
            </h3>
            {doctors.length === 0 ? (
              <p className="text-xs text-navy-900/50">No hospital physicians registered yet.</p>
            ) : (
              <div className="grid gap-3 md:grid-cols-2">
                {doctors.map((item) => {
                  const doc = item.doctor;
                  const op = item.operational_status;
                  return (
                    <div key={doc.id} className="rounded-lg border border-navy-900/10 p-3.5 space-y-2">
                      <div className="flex items-start justify-between gap-2">
                        <div>
                          <p className="font-semibold text-sm text-navy-900">
                            Dr. {doc.name}
                            {doc.designation && (
                              <span className="ml-2 rounded bg-navy-900/5 px-1.5 py-0.5 text-[10px] font-mono text-navy-900/80">
                                {doc.designation}
                              </span>
                            )}
                          </p>
                          <p className="text-xs text-navy-900/60">
                            {doc.specialty} · {doc.department_name || "Unassigned Dept"} · Credential: <strong>{doc.credential_status}</strong>
                          </p>
                        </div>
                        <span
                          className={`pill text-[10px] font-semibold ${
                            item.eligibility_code === "ELIGIBLE"
                              ? "bg-emerald-100 text-emerald-800"
                              : item.eligibility_code === "ON_CALL_CONFIRMATION_REQUIRED"
                              ? "bg-amber-100 text-amber-800"
                              : "bg-slate-100 text-slate-700"
                          }`}
                        >
                          {item.eligibility_code}
                        </span>
                      </div>

                      <div className="grid grid-cols-2 gap-2 text-[11px] bg-slate-50 rounded p-2">
                        <div>
                          <span className="text-navy-900/50">Operational State:</span>
                          <p className="font-semibold text-navy-900">{op?.availability_status || "UNKNOWN"}</p>
                        </div>
                        <div>
                          <span className="text-navy-900/50">Location ({op?.location_source || "UNKNOWN"}):</span>
                          <p className="font-medium text-navy-900">
                            {op?.reported_location_label || op?.assigned_location_label || "Location unknown"}
                          </p>
                        </div>
                        <div>
                          <span className="text-navy-900/50">Active Shift:</span>
                          <p className="font-medium text-navy-900">
                            {item.active_shift
                              ? `${item.active_shift.shift_type}${item.active_shift.on_call ? " (ON-CALL)" : ""}`
                              : "No active shift"}
                          </p>
                        </div>
                        <div>
                          <span className="text-navy-900/50">Active Assignments:</span>
                          <p className="font-semibold text-navy-900">{item.active_assignment_count}</p>
                        </div>
                      </div>

                      <div className="flex flex-wrap gap-2 pt-1">
                        {hasPerm("DOCTOR_ROSTER_MANAGE") && (
                          <button
                            type="button"
                            onClick={() => {
                              setDesigModalDoc(item);
                              setDesigForm({
                                designation: doc.designation || "SPECIALIST",
                                department_id: doc.department_id ? String(doc.department_id) : "",
                                experience_years: doc.experience_years ? String(doc.experience_years) : "",
                              });
                            }}
                            className="btn-secondary text-[11px]"
                          >
                            Set Designation
                          </button>
                        )}
                        {hasPerm("DOCTOR_AVAILABILITY_MANAGE") && (
                          <button
                            type="button"
                            onClick={() => {
                              setAvailModalDoc(item);
                              setAvailForm({
                                availability_status: op?.availability_status || "AVAILABLE",
                                current_department_id: op?.current_department_id ? String(op.current_department_id) : "",
                                assigned_location_label: op?.assigned_location_label || "",
                                reason: "",
                              });
                            }}
                            className="btn-secondary text-[11px]"
                          >
                            Update Operational Status
                          </button>
                        )}
                      </div>
                    </div>
                  );
                })}
              </div>
            )}
          </div>

          <div className="card p-4 space-y-3">
            <h3 className="font-display text-sm font-bold text-navy-900">
              Scheduled Roster Shifts ({shifts.length})
            </h3>
            {shifts.length === 0 ? (
              <p className="text-xs text-navy-900/50">No shifts scheduled yet. Create shifts to populate the daily/weekly roster.</p>
            ) : (
              <div className="space-y-2 text-xs">
                {shifts.map((s) => (
                  <div key={s.id} className="flex flex-wrap items-center justify-between gap-2 rounded border border-navy-900/10 p-2.5">
                    <div>
                      <p className="font-semibold text-navy-900">
                        Dr. {s.doctor_name} ({s.specialty}) · {s.shift_type}{s.on_call ? " · ON-CALL" : ""}
                      </p>
                      <p className="text-navy-900/60">
                        {s.department_name || "Hospital-wide"} · {new Date(s.shift_start).toLocaleString()} → {new Date(s.shift_end).toLocaleString()} ({s.timezone_name})
                      </p>
                    </div>
                    <div className="flex items-center gap-2">
                      <span className="pill bg-slate-100 text-slate-800 text-[10px]">{s.shift_status}</span>
                      {hasPerm("DOCTOR_ROSTER_MANAGE") && !["CANCELLED", "COMPLETED"].includes(s.shift_status) && (
                        <button
                          type="button"
                          onClick={async () => {
                            await clinicalCoordinationApi.updateShift(s.id, { shift_status: "CANCELLED" });
                            loadAll();
                          }}
                          className="rounded bg-rose-50 px-2 py-1 text-[10px] font-semibold text-rose-700"
                        >
                          Cancel Shift
                        </button>
                      )}
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>
      )}

      {/* SUBVIEW 2: INITIAL & CLINICAL ASSIGNMENT QUEUE + HISTORY */}
      {!loading && subView === "assignments" && (
        <div className="space-y-4">
          {hasPerm("DOCTOR_ASSIGNMENT_COORDINATE") && (
            <form onSubmit={handleAssignClinician} className="card p-4 space-y-3">
              <div className="flex items-center justify-between">
                <h3 className="font-display text-sm font-bold text-navy-900">
                  Coordinate Clinician Assignment (Referral & Walk-In Encounters)
                </h3>
                <span className="text-[11px] text-amber-800 font-medium">
                  {arrivedAwaitingAssignment.length} active encounter(s) awaiting clinician assignment
                </span>
              </div>
              <div className="grid gap-2.5 sm:grid-cols-2 lg:grid-cols-4">
                <select
                  required
                  className="input text-xs"
                  value={assignForm.patient_encounter_id}
                  onChange={(e) => setAssignForm((f) => ({ ...f, patient_encounter_id: e.target.value }))}
                >
                  <option value="">Select Patient Encounter…</option>
                  {encounters
                    .filter((e) => !["CLOSED", "CANCELLED", "DISCHARGED"].includes(e.encounter_status))
                    .map((e) => (
                      <option key={e.id} value={e.id}>
                        {e.encounter_reference} · {e.patient_display_name} ({e.encounter_status})
                      </option>
                    ))}
                </select>
                <select
                  required
                  className="input text-xs"
                  value={assignForm.doctor_id}
                  onChange={(e) => setAssignForm((f) => ({ ...f, doctor_id: e.target.value }))}
                >
                  <option value="">Select Eligible Verified Doctor…</option>
                  {doctors.map((item) => (
                    <option key={item.doctor.id} value={item.doctor.id} disabled={!item.is_eligible}>
                      Dr. {item.doctor.name} ({item.doctor.specialty}) — {item.eligibility_code}
                    </option>
                  ))}
                </select>
                <select
                  className="input text-xs"
                  value={assignForm.assignment_type}
                  onChange={(e) => setAssignForm((f) => ({ ...f, assignment_type: e.target.value }))}
                >
                  <option value="INITIAL_ASSESSMENT">INITIAL_ASSESSMENT</option>
                  <option value="PRIMARY_TREATING">PRIMARY_TREATING</option>
                  <option value="CLINICAL_HANDOVER">CLINICAL_HANDOVER</option>
                </select>
                <input
                  className="input text-xs"
                  placeholder="Coordination notes / reason"
                  value={assignForm.assignment_reason}
                  onChange={(e) => setAssignForm((f) => ({ ...f, assignment_reason: e.target.value }))}
                />
              </div>
              <button type="submit" className="btn-primary text-xs">
                Assign Selected Clinician
              </button>
            </form>
          )}

          <div className="card p-4 space-y-2.5">
            <h3 className="font-display text-sm font-bold text-navy-900">
              Clinical Assignment History & Active Responsibilities ({assignments.length})
            </h3>
            {assignments.length === 0 ? (
              <p className="text-xs text-navy-900/50">No clinical assignments recorded yet.</p>
            ) : (
              <div className="space-y-2 text-xs">
                {assignments.map((a) => (
                  <div key={a.id} className="rounded border border-navy-900/10 p-3 space-y-1">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <p className="font-semibold text-navy-900">
                        <span className="font-mono">{a.encounter_reference}</span> · {a.patient_display_name} → Dr. {a.doctor_name} ({a.doctor_specialty})
                      </p>
                      <span className="pill bg-teal-50 text-teal-900 text-[10px] font-semibold">
                        {a.assignment_type} · {a.assignment_status}
                      </span>
                    </div>
                    <p className="text-[11px] text-navy-900/60">
                      Location: {a.encounter_location || "Registered"} · Assigned by {a.assigned_by_name || "Coordinator"} · {a.assigned_at ? new Date(a.assigned_at).toLocaleString() : ""}
                    </p>
                    {a.decline_reason && <p className="text-rose-700 text-[11px]">Declined reason: {a.decline_reason}</p>}
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>
      )}

      {/* SUBVIEW 3: SPECIALIST CONSULTATION QUEUE */}
      {!loading && subView === "consultations" && (
        <div className="card p-4 space-y-3">
          <h3 className="font-display text-sm font-bold text-navy-900">
            Clinician-Requested Specialist Consultations ({consultations.length})
          </h3>
          {consultations.length === 0 ? (
            <p className="text-xs text-navy-900/50">No specialist consultations requested.</p>
          ) : (
            <div className="space-y-2 text-xs">
              {consultations.map((c) => (
                <div key={c.id} className="rounded-lg border border-navy-900/10 p-3 flex flex-wrap items-center justify-between gap-3">
                  <div className="space-y-0.5">
                    <p className="font-semibold text-navy-900">
                      Consult #{c.id} · <span className="font-mono">{c.encounter_reference}</span> ({c.patient_display_name})
                    </p>
                    <p className="text-navy-900/70">
                      Requested: <strong>{c.requested_specialty}</strong>
                      {c.requested_designation ? ` (${c.requested_designation}+)` : ""} · Urgency: <strong>{c.clinician_recorded_urgency}</strong> · By Dr. {c.requesting_doctor_name}
                    </p>
                    <p className="text-[11px] text-navy-900/50">
                      Status: <strong>{c.request_status}</strong>
                      {c.assigned_doctor_name ? ` · Assigned: Dr. ${c.assigned_doctor_name}` : ""}
                    </p>
                  </div>
                  {hasPerm("SPECIALIST_CONSULTATION_COORDINATE") &&
                    ["REQUESTED", "ASSIGNMENT_PENDING", "DECLINED"].includes(c.request_status) && (
                      <button type="button" onClick={() => openConsultAssignModal(c)} className="btn-primary text-xs">
                        Evaluate & Assign Specialist
                      </button>
                    )}
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      {/* SUBVIEW 4: CLINICAL TRANSFER AUTHORIZATION COORDINATION */}
      {!loading && subView === "transfers" && (
        <div className="card p-4 space-y-3">
          <h3 className="font-display text-sm font-bold text-navy-900">
            Authenticated Physician Transfer Authorizations ({transferAuths.length})
          </h3>
          <p className="text-[11px] text-navy-900/60">
            Reception & coordinators execute internal ICU/OT movements under Reception & Encounters using an APPROVED authorization below.
          </p>
          {transferAuths.length === 0 ? (
            <p className="text-xs text-navy-900/50">No clinical transfer authorizations issued yet.</p>
          ) : (
            <div className="space-y-2 text-xs">
              {transferAuths.map((a) => (
                <div key={a.id} className="rounded border border-navy-900/10 p-3 flex flex-wrap items-center justify-between gap-2">
                  <div>
                    <p className="font-semibold text-navy-900">
                      Auth #{a.id} · {a.encounter_reference} → {a.target_department_name || a.target_ward_name || a.target_resource_type || "Escalated Care"}
                    </p>
                    <p className="text-navy-900/70">
                      Authorized by Dr. {a.authorized_by_doctor_name} · Reason: {a.clinical_reason}
                    </p>
                  </div>
                  <span className="pill bg-slate-100 text-slate-800 text-[10px] font-semibold">{a.authorization_status}</span>
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      {/* Schedule Shift Modal */}
      {showShiftModal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-navy-900/40 p-4">
          <form onSubmit={handleCreateShift} className="card w-full max-w-md p-5 space-y-3">
            <h3 className="font-display text-base font-bold text-navy-900">Schedule Doctor Roster Shift</h3>
            <select
              required
              className="input text-xs w-full"
              value={shiftForm.doctor_id}
              onChange={(e) => setShiftForm((f) => ({ ...f, doctor_id: e.target.value }))}
            >
              <option value="">Select Verified Doctor…</option>
              {doctors
                .filter((d) => d.doctor.credential_status === "VERIFIED")
                .map((d) => (
                  <option key={d.doctor.id} value={d.doctor.id}>
                    Dr. {d.doctor.name} ({d.doctor.specialty})
                  </option>
                ))}
            </select>
            <select
              className="input text-xs w-full"
              value={shiftForm.department_id}
              onChange={(e) => setShiftForm((f) => ({ ...f, department_id: e.target.value }))}
            >
              <option value="">Department (default doctor department)</option>
              {departments.map((d) => (
                <option key={d.id} value={d.id}>{d.department_name}</option>
              ))}
            </select>
            <div className="grid grid-cols-2 gap-2">
              <div>
                <label className="label">Shift Start *</label>
                <input
                  type="datetime-local"
                  required
                  className="input text-xs w-full"
                  value={shiftForm.shift_start}
                  onChange={(e) => setShiftForm((f) => ({ ...f, shift_start: e.target.value }))}
                />
              </div>
              <div>
                <label className="label">Shift End *</label>
                <input
                  type="datetime-local"
                  required
                  className="input text-xs w-full"
                  value={shiftForm.shift_end}
                  onChange={(e) => setShiftForm((f) => ({ ...f, shift_end: e.target.value }))}
                />
              </div>
            </div>
            <div className="grid grid-cols-2 gap-2 items-center">
              <select
                className="input text-xs"
                value={shiftForm.shift_type}
                onChange={(e) => setShiftForm((f) => ({ ...f, shift_type: e.target.value }))}
              >
                {SHIFT_TYPES.map((t) => (
                  <option key={t} value={t}>{t}</option>
                ))}
              </select>
              <label className="flex items-center gap-2 text-xs font-medium text-navy-900">
                <input
                  type="checkbox"
                  checked={shiftForm.on_call}
                  onChange={(e) => setShiftForm((f) => ({ ...f, on_call: e.target.checked }))}
                />
                On-Call Coverage
              </label>
            </div>
            <div className="flex justify-end gap-2 pt-2">
              <button type="button" onClick={() => setShowShiftModal(false)} className="btn-secondary text-xs">Cancel</button>
              <button type="submit" className="btn-primary text-xs">Save Shift</button>
            </div>
          </form>
        </div>
      )}

      {/* Designation Modal */}
      {desigModalDoc && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-navy-900/40 p-4">
          <form onSubmit={handleSaveDesignation} className="card w-full max-w-sm p-5 space-y-3">
            <h3 className="font-display text-base font-bold text-navy-900">
              Designation: Dr. {desigModalDoc.doctor.name}
            </h3>
            <select
              className="input text-xs w-full"
              value={desigForm.designation}
              onChange={(e) => setDesigForm((f) => ({ ...f, designation: e.target.value }))}
            >
              {DESIGNATIONS.map((d) => (
                <option key={d} value={d}>{d}</option>
              ))}
            </select>
            <select
              className="input text-xs w-full"
              value={desigForm.department_id}
              onChange={(e) => setDesigForm((f) => ({ ...f, department_id: e.target.value }))}
            >
              <option value="">Keep current department</option>
              {departments.map((d) => (
                <option key={d.id} value={d.id}>{d.department_name}</option>
              ))}
            </select>
            <input
              type="number"
              min={0}
              max={70}
              className="input text-xs w-full"
              placeholder="Documented experience (years, optional)"
              value={desigForm.experience_years}
              onChange={(e) => setDesigForm((f) => ({ ...f, experience_years: e.target.value }))}
            />
            <div className="flex justify-end gap-2">
              <button type="button" onClick={() => setDesigModalDoc(null)} className="btn-secondary text-xs">Cancel</button>
              <button type="submit" className="btn-primary text-xs">Save Designation</button>
            </div>
          </form>
        </div>
      )}

      {/* Operational Availability Update Modal */}
      {availModalDoc && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-navy-900/40 p-4">
          <form onSubmit={handleSaveDoctorAvailability} className="card w-full max-w-sm p-5 space-y-3">
            <h3 className="font-display text-base font-bold text-navy-900">
              Operational Status: Dr. {availModalDoc.doctor.name}
            </h3>
            <select
              className="input text-xs w-full"
              value={availForm.availability_status}
              onChange={(e) => setAvailForm((f) => ({ ...f, availability_status: e.target.value }))}
            >
              {AVAIL_STATES.map((s) => (
                <option key={s} value={s}>{s}</option>
              ))}
            </select>
            <input
              className="input text-xs w-full"
              placeholder="Assigned Hospital Location (e.g. ER Bay 1, ICU Pod)"
              value={availForm.assigned_location_label}
              onChange={(e) => setAvailForm((f) => ({ ...f, assigned_location_label: e.target.value }))}
            />
            <input
              className="input text-xs w-full"
              placeholder="Reason / operational note"
              value={availForm.reason}
              onChange={(e) => setAvailForm((f) => ({ ...f, reason: e.target.value }))}
            />
            <div className="flex justify-end gap-2">
              <button type="button" onClick={() => setAvailModalDoc(null)} className="btn-secondary text-xs">Cancel</button>
              <button type="submit" className="btn-primary text-xs">Update Status</button>
            </div>
          </form>
        </div>
      )}

      {/* Eligible Specialist Assignment Modal */}
      {consultAssignTarget && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-navy-900/40 p-4">
          <form onSubmit={handleAssignSpecialist} className="card w-full max-w-lg p-5 space-y-3">
            <h3 className="font-display text-base font-bold text-navy-900">
              Assign Specialist for Consult #{consultAssignTarget.id} ({consultAssignTarget.requested_specialty})
            </h3>
            <p className="text-xs text-navy-900/60">
              Deterministic roster & credential filter. Only verified, matching, non-conflicting clinicians may be selected.
            </p>
            <div className="space-y-1.5 max-h-60 overflow-y-auto">
              {consultEligibleDocs.map((ed) => (
                <label
                  key={ed.doctor.id}
                  className={`flex items-start gap-2 rounded border p-2.5 text-xs ${
                    ed.is_eligible ? "border-emerald-200 bg-emerald-50/30 cursor-pointer" : "border-slate-200 bg-slate-50 opacity-75"
                  }`}
                >
                  <input
                    type="radio"
                    name="specialistDoc"
                    disabled={!ed.is_eligible}
                    checked={selectedConsultDocId === String(ed.doctor.id)}
                    onChange={() => setSelectedConsultDocId(String(ed.doctor.id))}
                  />
                  <div className="flex-1">
                    <p className="font-semibold text-navy-900">
                      Dr. {ed.doctor.name} ({ed.doctor.specialty}{ed.doctor.designation ? ` · ${ed.doctor.designation}` : ""})
                    </p>
                    <p className="text-[11px] text-navy-900/70">
                      <strong>{ed.eligibility_code}</strong> — {ed.reason}
                    </p>
                  </div>
                </label>
              ))}
            </div>
            <div className="flex justify-end gap-2 pt-2">
              <button type="button" onClick={() => setConsultAssignTarget(null)} className="btn-secondary text-xs">Cancel</button>
              <button type="submit" disabled={!selectedConsultDocId} className="btn-primary text-xs">
                Assign Verified Specialist
              </button>
            </div>
          </form>
        </div>
      )}
    </div>
  );
}
