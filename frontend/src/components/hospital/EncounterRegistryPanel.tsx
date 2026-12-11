import { FormEvent, useCallback, useEffect, useState } from "react";
import {
  ApiError,
  clinicalCoordinationApi,
  ClinicalTransferAuthItem,
  DoctorSummary,
  HospitalDepartment,
  hospitalEncountersApi,
  hospitalInventoryApi,
  HospitalWardItem,
  PatientEncounterItem,
  PhysicalResourceUnitItem,
} from "../../lib/api";

interface Props {
  departments: HospitalDepartment[];
  doctors: DoctorSummary[];
  perms: string[];
  onRefreshParent?: () => void;
}

export default function EncounterRegistryPanel({ departments, perms, onRefreshParent }: Props) {
  const hasPerm = (p: string) => perms.includes(p);

  const [encounters, setEncounters] = useState<PatientEncounterItem[]>([]);
  const [selected, setSelected] = useState<PatientEncounterItem | null>(null);
  const [wards, setWards] = useState<HospitalWardItem[]>([]);
  const [availableBeds, setAvailableBeds] = useState<PhysicalResourceUnitItem[]>([]);
  const [transferAuths, setTransferAuths] = useState<ClinicalTransferAuthItem[]>([]);
  const [search, setSearch] = useState("");
  const [statusFilter, setStatusFilter] = useState("");
  const [deptFilter, setDeptFilter] = useState("");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  // Walk-in registration state
  const [showWalkIn, setShowWalkIn] = useState(false);
  const [walkIn, setWalkIn] = useState({
    encounter_type: "EMERGENCY_WALK_IN",
    patient_id: "",
    temporary_display_name: "",
    temporary_phone: "",
    department_id: "",
    operational_notes: "",
  });

  // Internal Movement / Transfer state
  const [transferForm, setTransferForm] = useState({
    to_department_id: "",
    to_ward_id: "",
    to_bed_id: "",
    movement_reason: "",
    clinical_transfer_authorization_id: "",
    clinical_authorization_ref: "",
  });
  const [transferring, setTransferring] = useState(false);
  const [feeSelection, setFeeSelection] = useState<string>("NOT_RECORDED");
  const [dispositionChoice, setDispositionChoice] = useState<"UNDER_OBSERVATION" | "ADMITTED" | "NOT_ADMITTED" | "TRANSFERRED">("ADMITTED");
  const [dispositionReason, setDispositionReason] = useState("");
  const [savingDisp, setSavingDisp] = useState(false);

  const loadData = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [encRows, wardRows, unitResp] = await Promise.all([
        hospitalEncountersApi.list({
          status_filter: statusFilter || undefined,
          department_id: deptFilter ? Number(deptFilter) : undefined,
          search: search || undefined,
        }),
        hasPerm("PHYSICAL_RESOURCE_READ") ? hospitalInventoryApi.listWards() : Promise.resolve([]),
        hasPerm("PHYSICAL_RESOURCE_READ")
          ? hospitalInventoryApi.listPhysicalUnits({ display_status: "Available" })
          : Promise.resolve({ hospital_id: 0, summary: {} as any, items: [] }),
      ]);
      setEncounters(encRows);
      setWards(wardRows);
      setAvailableBeds(unitResp.items);
      setSelected((cur) => (cur ? encRows.find((r) => r.id === cur.id) || encRows[0] || null : encRows[0] || null));
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to load patient encounters");
    } finally {
      setLoading(false);
    }
  }, [statusFilter, deptFilter, search]);

  useEffect(() => {
    loadData();
  }, [loadData]);

  useEffect(() => {
    if (!selected?.id) {
      setTransferAuths([]);
      return;
    }
    setFeeSelection(selected.fee_status || "NOT_RECORDED");
    clinicalCoordinationApi.listTransferAuthorizations(selected.id)
      .then((rows) => setTransferAuths(rows.filter((a) => a.authorization_status === "APPROVED")))
      .catch(() => setTransferAuths([]));
  }, [selected?.id, selected?.fee_status]);

  async function handleWalkInSubmit(e: FormEvent) {
    e.preventDefault();
    setError(null);
    try {
      const created = await hospitalEncountersApi.create({
        encounter_type: walkIn.encounter_type,
        patient_id: walkIn.patient_id ? Number(walkIn.patient_id) : undefined,
        temporary_display_name: walkIn.temporary_display_name || undefined,
        temporary_phone: walkIn.temporary_phone || undefined,
        department_id: walkIn.department_id ? Number(walkIn.department_id) : undefined,
        operational_notes: walkIn.operational_notes || undefined,
      });
      setShowWalkIn(false);
      setWalkIn({
        encounter_type: "EMERGENCY_WALK_IN",
        patient_id: "",
        temporary_display_name: "",
        temporary_phone: "",
        department_id: "",
        operational_notes: "",
      });
      setNotice(`Registered walk-in encounter ${created.encounter_reference}.`);
      await loadData();
      onRefreshParent?.();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to register encounter");
    }
  }

  async function handleTransferSubmit(e: FormEvent) {
    e.preventDefault();
    if (!selected) return;
    setError(null);
    setTransferring(true);
    try {
      const res = await hospitalEncountersApi.transfer(selected.id, {
        to_department_id: transferForm.to_department_id ? Number(transferForm.to_department_id) : undefined,
        to_ward_id: transferForm.to_ward_id ? Number(transferForm.to_ward_id) : undefined,
        to_bed_id: transferForm.to_bed_id ? Number(transferForm.to_bed_id) : undefined,
        movement_reason: transferForm.movement_reason,
        clinical_transfer_authorization_id: transferForm.clinical_transfer_authorization_id
          ? Number(transferForm.clinical_transfer_authorization_id)
          : undefined,
        clinical_authorization_ref: transferForm.clinical_authorization_ref || undefined,
      });
      setNotice(`Transferred ${res.encounter.encounter_reference} cleanly.`);
      setTransferForm({
        to_department_id: "",
        to_ward_id: "",
        to_bed_id: "",
        movement_reason: "",
        clinical_transfer_authorization_id: "",
        clinical_authorization_ref: "",
      });
      await loadData();
      onRefreshParent?.();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to execute internal transfer");
    } finally {
      setTransferring(false);
    }
  }

  return (
    <div className="space-y-5">
      {error && (
        <div className="rounded-lg border border-rose-200 bg-rose-50 px-4 py-2.5 text-xs font-medium text-rose-900">
          ⚠️ {error}
        </div>
      )}
      {notice && (
        <div className="rounded-lg border border-emerald-200 bg-emerald-50 px-4 py-2.5 text-xs font-medium text-emerald-900">
          ✓ {notice}
        </div>
      )}

      {/* Search & Register Bar */}
      <div className="card p-4 flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-center gap-2">
          <input
            className="input text-xs py-1.5"
            placeholder="Search reference or name..."
            value={search}
            onChange={(e) => setSearch(e.target.value)}
          />
          <select className="input text-xs py-1.5" value={statusFilter} onChange={(e) => setStatusFilter(e.target.value)}>
            <option value="">All Encounter States</option>
            {["EXPECTED", "ARRIVED", "REGISTERED", "ACTIVE", "ADMITTED", "TRANSFERRED", "DISCHARGED", "CLOSED"].map((s) => (
              <option key={s} value={s}>{s}</option>
            ))}
          </select>
          <select className="input text-xs py-1.5" value={deptFilter} onChange={(e) => setDeptFilter(e.target.value)}>
            <option value="">All Departments</option>
            {departments.map((d) => (
              <option key={d.id} value={d.id}>{d.department_name}</option>
            ))}
          </select>
        </div>
        {hasPerm("ENCOUNTER_REGISTER") && (
          <button onClick={() => setShowWalkIn((v) => !v)} className="btn-primary text-xs">
            + Register Walk-In Encounter
          </button>
        )}
      </div>

      {/* Walk-In Form */}
      {showWalkIn && (
        <form onSubmit={handleWalkInSubmit} className="card p-4 space-y-3 bg-teal-50/20">
          <h3 className="text-sm font-semibold text-navy-900">Reception Walk-In / Arrival Registration</h3>
          <div className="grid gap-3 sm:grid-cols-3">
            <select className="input text-xs" value={walkIn.encounter_type} onChange={(e) => setWalkIn((f) => ({ ...f, encounter_type: e.target.value }))}>
              <option value="EMERGENCY_WALK_IN">EMERGENCY_WALK_IN</option>
              <option value="OBSERVATION">OBSERVATION</option>
              <option value="INPATIENT">INPATIENT</option>
              <option value="TRANSFER">TRANSFER</option>
            </select>
            <input
              className="input text-xs"
              placeholder="Patient Name / Unidentified Label *"
              required={!walkIn.patient_id}
              value={walkIn.temporary_display_name}
              onChange={(e) => setWalkIn((f) => ({ ...f, temporary_display_name: e.target.value }))}
            />
            <input
              className="input text-xs"
              placeholder="Canonical Patient ID (if verified)"
              value={walkIn.patient_id}
              onChange={(e) => setWalkIn((f) => ({ ...f, patient_id: e.target.value }))}
            />
            <input
              className="input text-xs"
              placeholder="Contact Phone"
              value={walkIn.temporary_phone}
              onChange={(e) => setWalkIn((f) => ({ ...f, temporary_phone: e.target.value }))}
            />
            <select className="input text-xs" value={walkIn.department_id} onChange={(e) => setWalkIn((f) => ({ ...f, department_id: e.target.value }))}>
              <option value="">Initial Department</option>
              {departments.map((d) => (
                <option key={d.id} value={d.id}>{d.department_name}</option>
              ))}
            </select>
            <input
              className="input text-xs"
              placeholder="Reception Intake Notes"
              value={walkIn.operational_notes}
              onChange={(e) => setWalkIn((f) => ({ ...f, operational_notes: e.target.value }))}
            />
          </div>
          <div className="flex justify-end gap-2">
            <button type="button" onClick={() => setShowWalkIn(false)} className="btn-secondary text-xs">Cancel</button>
            <button type="submit" className="btn-primary text-xs">Complete Operational Registration</button>
          </div>
        </form>
      )}

      {/* Encounters List + Detail */}
      <div className="grid gap-5 lg:grid-cols-[360px_1fr]">
        <div className="space-y-2.5">
          {loading ? (
            <p className="card p-4 text-xs text-navy-900/50">Loading patient encounter registry…</p>
          ) : encounters.length === 0 ? (
            <p className="card p-4 text-xs text-navy-900/50">No hospital encounters registered yet.</p>
          ) : (
            encounters.map((e) => (
              <button
                key={e.id}
                onClick={() => setSelected(e)}
                className={`card block w-full p-3.5 text-left text-xs transition ${
                  selected?.id === e.id ? "ring-2 ring-teal-600 bg-teal-50/20" : ""
                }`}
              >
                <div className="flex items-center justify-between gap-2">
                  <span className="font-semibold text-navy-900">{e.patient_display_name}</span>
                  <span className="pill bg-navy-900/10 text-navy-900 text-[10px]">{e.encounter_status}</span>
                </div>
                <p className="font-mono text-[11px] text-navy-900/60 mt-0.5">{e.encounter_reference} · {e.encounter_type}</p>
                <p className="text-[11px] text-navy-900/70 mt-1">
                  Location: {e.current_department_name || "Intake"}
                  {e.current_ward_name ? ` / ${e.current_ward_name}` : ""}
                  {e.current_bed_code ? ` / Bed ${e.current_bed_code}` : ""}
                </p>
              </button>
            ))
          )}
        </div>

        {selected && (
          <div className="card p-5 space-y-4">
            <div className="flex flex-wrap items-start justify-between gap-2 border-b border-navy-900/10 pb-3">
              <div>
                <h3 className="font-display text-lg font-semibold text-navy-900">
                  {selected.patient_display_name}
                </h3>
                <p className="text-xs font-mono text-navy-900/60">
                  {selected.encounter_reference} · {selected.encounter_type} · Identity: {selected.identity_status}
                </p>
              </div>
              <span className="pill bg-teal-100 text-teal-900 font-semibold text-xs">{selected.encounter_status}</span>
            </div>

            <div className="grid gap-3 sm:grid-cols-2 text-xs bg-navy-900/5 rounded-lg p-3">
              <div>
                <p className="text-navy-900/60">Current Physical Location</p>
                <p className="font-semibold text-navy-900">
                  {selected.current_department_name || "Unassigned"}
                  {selected.current_ward_name ? ` → ${selected.current_ward_name}` : ""}
                  {selected.current_room_number ? ` → ${selected.current_room_number}` : ""}
                  {selected.current_bed_code ? ` → Bed ${selected.current_bed_code}` : " (No bed assigned)"}
                </p>
              </div>
              <div>
                <p className="text-navy-900/60">Arrival &amp; Reception Token</p>
                <p className="font-medium text-navy-900">
                  Token: <strong className="font-mono">{selected.reception_token || "Pending"}</strong> · Fee:{" "}
                  <strong>{selected.fee_status || "NOT_RECORDED"}</strong>
                </p>
                <p className="text-[11px] text-navy-900/65">
                  Arrived: {selected.arrival_at ? new Date(selected.arrival_at).toLocaleString() : "Pending"}
                  {selected.admission_disposition ? ` · Disposition: ${selected.admission_disposition}` : ""}
                </p>
              </div>
            </div>

            {/* Reception Registration, Token & Fee Status (never blocks clinical care) */}
            {hasPerm("ENCOUNTER_REGISTER") && !["CLOSED", "CANCELLED"].includes(selected.encounter_status) && (
              <div className="flex flex-wrap items-center gap-2 rounded-lg border border-navy-900/10 bg-slate-50 p-3 text-xs">
                <button
                  type="button"
                  onClick={async () => {
                    try {
                      await hospitalEncountersApi.register(selected.id, {
                        encounter_status: selected.encounter_status === "ARRIVED" ? "REGISTERED" : undefined,
                        generate_reception_token: true,
                        fee_status: feeSelection,
                      });
                      setNotice(`Reception registration & fee status updated for ${selected.encounter_reference}.`);
                      await loadData();
                      onRefreshParent?.();
                    } catch (err) {
                      setError(err instanceof ApiError ? err.message : "Failed to update registration");
                    }
                  }}
                  className="btn-secondary text-xs"
                >
                  {selected.encounter_status === "ARRIVED" ? "Complete Reception Registration" : "Update Reception / Token"}
                </button>
                <select
                  className="input text-xs py-1"
                  value={feeSelection}
                  onChange={(e) => setFeeSelection(e.target.value)}
                  aria-label="Administrative fee status"
                >
                  <option value="NOT_RECORDED">Fee: Not Recorded</option>
                  <option value="PENDING">Fee: Pending</option>
                  <option value="RECORDED">Fee: Recorded</option>
                  <option value="NOT_APPLICABLE">Fee: Not Applicable</option>
                </select>
                {selected.active_allocation && selected.active_allocation.allocation_status !== "OCCUPIED" && hasPerm("BED_ASSIGN") && (
                  <button
                    type="button"
                    onClick={async () => {
                      try {
                        await hospitalInventoryApi.occupyAllocation(selected.active_allocation!.id, selected.id);
                        setNotice(`Physical bed ${selected.active_allocation!.unit_code || ""} marked OCCUPIED.`);
                        await loadData();
                        onRefreshParent?.();
                      } catch (err) {
                        setError(err instanceof ApiError ? err.message : "Failed to mark bed occupied");
                      }
                    }}
                    className="btn-primary text-xs"
                  >
                    Mark Physical Bed Occupied
                  </button>
                )}
                <span className="text-[10px] text-navy-900/55">
                  Payment status is administrative only and never delays emergency care.
                </span>
              </div>
            )}

            {/* Admission Disposition (Clinician / Coordinator gated; releases bed on NOT_ADMITTED) */}
            {!["CLOSED", "CANCELLED"].includes(selected.encounter_status) && (
              <div className="rounded-lg border border-indigo-200 bg-indigo-50/30 p-3 space-y-2 text-xs">
                <h4 className="font-bold uppercase tracking-wider text-indigo-950 text-[11px]">
                  Admission Disposition
                </h4>
                <div className="grid gap-2 sm:grid-cols-[200px_1fr_auto]">
                  <select
                    className="input text-xs py-1"
                    value={dispositionChoice}
                    onChange={(e) => setDispositionChoice(e.target.value as any)}
                  >
                    <option value="UNDER_OBSERVATION">UNDER_OBSERVATION</option>
                    <option value="ADMITTED">ADMITTED</option>
                    <option value="NOT_ADMITTED">NOT_ADMITTED (Release Bed)</option>
                    <option value="TRANSFERRED">TRANSFERRED</option>
                  </select>
                  <input
                    className="input text-xs py-1"
                    placeholder="Reason / clinical disposition authorization notes *"
                    value={dispositionReason}
                    onChange={(e) => setDispositionReason(e.target.value)}
                  />
                  <button
                    type="button"
                    disabled={savingDisp || dispositionReason.trim().length < 2}
                    onClick={async () => {
                      setSavingDisp(true);
                      setError(null);
                      try {
                        await hospitalEncountersApi.recordDisposition(selected.id, {
                          admission_disposition: dispositionChoice,
                          disposition_reason: dispositionReason.trim(),
                          release_allocated_bed: true,
                          turnaround_state: "CLEANING",
                        });
                        setNotice(`Admission disposition '${dispositionChoice}' recorded.`);
                        setDispositionReason("");
                        await loadData();
                        onRefreshParent?.();
                      } catch (err) {
                        setError(err instanceof ApiError ? err.message : "Failed to record disposition");
                      } finally {
                        setSavingDisp(false);
                      }
                    }}
                    className="btn-primary text-xs"
                  >
                    {savingDisp ? "Saving…" : "Record Disposition"}
                  </button>
                </div>
              </div>
            )}

            {/* Internal Movement / Transfer Form */}
            {hasPerm("ENCOUNTER_MOVEMENT_COORDINATE") && !["CLOSED", "CANCELLED"].includes(selected.encounter_status) && (
              <form onSubmit={handleTransferSubmit} className="space-y-3 border-t border-navy-900/10 pt-3">
                <h4 className="text-xs font-bold uppercase tracking-wider text-navy-900/70">
                  Coordinate Internal Patient Movement
                </h4>
                <div className="grid gap-2.5 sm:grid-cols-2">
                  <select
                    className="input text-xs"
                    value={transferForm.to_department_id}
                    onChange={(e) => setTransferForm((f) => ({ ...f, to_department_id: e.target.value }))}
                  >
                    <option value="">Target Department (auto from bed/ward)</option>
                    {departments.map((d) => (
                      <option key={d.id} value={d.id}>{d.department_name}</option>
                    ))}
                  </select>
                  <select
                    className="input text-xs"
                    value={transferForm.to_ward_id}
                    onChange={(e) => setTransferForm((f) => ({ ...f, to_ward_id: e.target.value }))}
                  >
                    <option value="">Target Ward (optional)</option>
                    {wards.map((w) => (
                      <option key={w.id} value={w.id}>{w.ward_name} ({w.ward_type})</option>
                    ))}
                  </select>
                  <select
                    className="input text-xs"
                    value={transferForm.to_bed_id}
                    onChange={(e) => setTransferForm((f) => ({ ...f, to_bed_id: e.target.value }))}
                  >
                    <option value="">Target Available Bed (optional)</option>
                    {availableBeds.map((b) => (
                      <option key={b.id} value={b.id}>
                        {b.unit_code} ({b.resource_type} · {b.ward_name || b.department_name})
                      </option>
                    ))}
                  </select>
                  <select
                    className="input text-xs"
                    value={transferForm.clinical_transfer_authorization_id}
                    onChange={(e) => setTransferForm((f) => ({ ...f, clinical_transfer_authorization_id: e.target.value }))}
                  >
                    <option value="">Physician Transfer Authorization (required for ICU/OT)</option>
                    {transferAuths.map((a) => (
                      <option key={a.id} value={a.id}>
                        Auth #{a.id} · Dr. {a.authorized_by_doctor_name} → {a.target_department_name || a.target_resource_type || "Clinical Escalation"}
                      </option>
                    ))}
                  </select>
                  <input
                    required
                    className="input text-xs sm:col-span-2"
                    placeholder="Movement / escalation reason (e.g. Post-stabilization transfer to ICU)"
                    value={transferForm.movement_reason}
                    onChange={(e) => setTransferForm((f) => ({ ...f, movement_reason: e.target.value }))}
                  />
                </div>
                <button type="submit" disabled={transferring} className="btn-primary text-xs">
                  {transferring ? "Recording Movement…" : "Execute Audited Movement"}
                </button>
              </form>
            )}

            {/* Movement History Timeline */}
            <div className="border-t border-navy-900/10 pt-3 space-y-2">
              <h4 className="text-xs font-bold uppercase tracking-wider text-navy-900/70">
                Internal Movement Audit Trail ({selected.movements?.length || 0})
              </h4>
              {!selected.movements || selected.movements.length === 0 ? (
                <p className="text-xs text-navy-900/50">No internal movements recorded yet.</p>
              ) : (
                <div className="space-y-1.5 text-xs">
                  {selected.movements.map((mv) => (
                    <div key={mv.id} className="rounded border border-navy-900/10 p-2.5">
                      <p className="font-semibold text-navy-900">
                        {mv.from_bed_code || mv.from_ward_name || mv.from_department_name || "Arrival"} →{" "}
                        {mv.to_bed_code || mv.to_ward_name || mv.to_department_name || "Updated Location"}
                      </p>
                      <p className="text-navy-900/70">{mv.movement_reason}</p>
                      <p className="text-[11px] text-navy-900/50">
                        By {mv.recorded_by_name || "Staff"}
                        {mv.authorized_by_doctor_name ? ` · Authorized by Dr. ${mv.authorized_by_doctor_name}` : ""} ·{" "}
                        {mv.moved_at ? new Date(mv.moved_at).toLocaleString() : ""}
                      </p>
                    </div>
                  ))}
                </div>
              )}
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
