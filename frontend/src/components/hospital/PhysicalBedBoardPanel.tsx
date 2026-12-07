import { FormEvent, useCallback, useEffect, useState } from "react";
import {
  ApiError,
  BedBoardSummary,
  HospitalDepartment,
  hospitalInventoryApi,
  HospitalRoomItem,
  HospitalWardItem,
  OperationalResource,
  PatientEncounterItem,
  PhysicalResourceUnitItem,
  ResourceStatusHistory,
} from "../../lib/api";

interface Props {
  departments: HospitalDepartment[];
  perms: string[];
  operationalResources: OperationalResource[];
  onRefreshParent?: () => void;
}

const DISPLAY_BADGE: Record<string, string> = {
  Available: "bg-emerald-100 text-emerald-800 border-emerald-200",
  Reserved: "bg-sky-100 text-sky-800 border-sky-200",
  Occupied: "bg-indigo-100 text-indigo-800 border-indigo-200",
  Cleaning: "bg-amber-100 text-amber-800 border-amber-200",
  Maintenance: "bg-rose-100 text-rose-800 border-rose-200",
  Unstaffed: "bg-orange-100 text-orange-800 border-orange-200",
  Unknown: "bg-slate-100 text-slate-700 border-slate-200",
  Unavailable: "bg-slate-200 text-slate-700 border-slate-300",
};

export default function PhysicalBedBoardPanel({
  departments,
  perms,
  operationalResources,
  onRefreshParent,
}: Props) {
  const hasPerm = (p: string) => perms.includes(p);

  const [wards, setWards] = useState<HospitalWardItem[]>([]);
  const [rooms, setRooms] = useState<HospitalRoomItem[]>([]);
  const [units, setUnits] = useState<PhysicalResourceUnitItem[]>([]);
  const [summary, setSummary] = useState<BedBoardSummary | null>(null);
  const [encounters, setEncounters] = useState<PatientEncounterItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  // Filters
  const [filterDeptId, setFilterDeptId] = useState<string>("");
  const [filterWardId, setFilterWardId] = useState<string>("");
  const [filterDisplay, setFilterDisplay] = useState<string>("ALL");

  // Creation forms
  const [showWardForm, setShowWardForm] = useState(false);
  const [wardForm, setWardForm] = useState({
    department_id: "",
    ward_name: "",
    ward_code: "",
    ward_type: "EMERGENCY",
    floor: "",
  });

  const [showRoomForm, setShowRoomForm] = useState(false);
  const [roomForm, setRoomForm] = useState({
    ward_id: "",
    room_number: "",
    room_name: "",
    room_type: "BAY",
  });

  const [showUnitForm, setShowUnitForm] = useState(false);
  const [unitForm, setUnitForm] = useState({
    department_id: "",
    ward_id: "",
    room_id: "",
    unit_code: "",
    unit_name: "",
    resource_type: "ER_BED",
    staffing_status: "STAFFED",
    notes: "",
  });

  // Modals: Attest / Assign / Release / History
  const [attestUnit, setAttestUnit] = useState<PhysicalResourceUnitItem | null>(null);
  const [attestOp, setAttestOp] = useState("OPERATIONAL");
  const [attestStaff, setAttestStaff] = useState("STAFFED");
  const [attestReason, setAttestReason] = useState("");

  const [assignUnit, setAssignUnit] = useState<PhysicalResourceUnitItem | null>(null);
  const [assignEncounterId, setAssignEncounterId] = useState("");
  const [assignOccupyNow, setAssignOccupyNow] = useState(true);

  const [releaseUnit, setReleaseUnit] = useState<PhysicalResourceUnitItem | null>(null);
  const [releaseReason, setReleaseReason] = useState("Patient discharged / moved");
  const [releaseCleaning, setReleaseCleaning] = useState(true);
  const [releaseMaint, setReleaseMaint] = useState(false);

  const [historyUnit, setHistoryUnit] = useState<PhysicalResourceUnitItem | null>(null);
  const [unitHistory, setUnitHistory] = useState<ResourceStatusHistory[]>([]);

  const loadAll = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [wList, rList, uResp] = await Promise.all([
        hospitalInventoryApi.listWards(filterDeptId ? Number(filterDeptId) : undefined),
        hospitalInventoryApi.listRooms(filterWardId ? Number(filterWardId) : undefined),
        hospitalInventoryApi.listPhysicalUnits({
          department_id: filterDeptId ? Number(filterDeptId) : undefined,
          ward_id: filterWardId ? Number(filterWardId) : undefined,
          display_status: filterDisplay !== "ALL" ? filterDisplay : undefined,
        }),
      ]);
      setWards(wList);
      setRooms(rList);
      setSummary(uResp.summary);
      setUnits(uResp.items);
      if (hasPerm("ENCOUNTER_READ_OPERATIONAL") && hasPerm("BED_ASSIGN")) {
        fetch("/api/hospital/encounters", {
          headers: { Authorization: `Bearer ${localStorage.getItem("ll_token") || ""}` },
        })
          .then((r) => (r.ok ? r.json() : []))
          .then((rows) => setEncounters(Array.isArray(rows) ? rows : []))
          .catch(() => {});
      }
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to load hospital bed board");
    } finally {
      setLoading(false);
    }
  }, [filterDeptId, filterWardId, filterDisplay]);

  useEffect(() => {
    loadAll();
  }, [loadAll]);

  async function handleCreateWard(e: FormEvent) {
    e.preventDefault();
    setError(null);
    try {
      await hospitalInventoryApi.createWard({
        department_id: Number(wardForm.department_id),
        ward_name: wardForm.ward_name,
        ward_code: wardForm.ward_code,
        ward_type: wardForm.ward_type,
        floor: wardForm.floor || undefined,
      });
      setShowWardForm(false);
      setWardForm({ department_id: "", ward_name: "", ward_code: "", ward_type: "EMERGENCY", floor: "" });
      setNotice("Ward configured cleanly.");
      await loadAll();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to create ward");
    }
  }

  async function handleCreateRoom(e: FormEvent) {
    e.preventDefault();
    setError(null);
    try {
      await hospitalInventoryApi.createRoom({
        ward_id: Number(roomForm.ward_id),
        room_number: roomForm.room_number,
        room_name: roomForm.room_name,
        room_type: roomForm.room_type,
      });
      setShowRoomForm(false);
      setRoomForm({ ward_id: "", room_number: "", room_name: "", room_type: "BAY" });
      setNotice("Room / bay configured cleanly.");
      await loadAll();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to create room");
    }
  }

  async function handleCreateUnit(e: FormEvent) {
    e.preventDefault();
    setError(null);
    try {
      await hospitalInventoryApi.createPhysicalUnit({
        department_id: Number(unitForm.department_id),
        ward_id: unitForm.ward_id ? Number(unitForm.ward_id) : undefined,
        room_id: unitForm.room_id ? Number(unitForm.room_id) : undefined,
        unit_code: unitForm.unit_code,
        unit_name: unitForm.unit_name,
        resource_type: unitForm.resource_type,
        operational_status: "OPERATIONAL",
        staffing_status: unitForm.staffing_status,
        notes: unitForm.notes || undefined,
      });
      setShowUnitForm(false);
      setUnitForm({
        department_id: "",
        ward_id: "",
        room_id: "",
        unit_code: "",
        unit_name: "",
        resource_type: "ER_BED",
        staffing_status: "STAFFED",
        notes: "",
      });
      setNotice("Physical resource unit added and reconciled.");
      await loadAll();
      onRefreshParent?.();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to add physical unit");
    }
  }

  async function handleAttestSubmit(e: FormEvent) {
    e.preventDefault();
    if (!attestUnit) return;
    setError(null);
    try {
      await hospitalInventoryApi.attestPhysicalUnit(attestUnit.id, {
        operational_status: attestOp,
        staffing_status: attestStaff,
        reason: attestReason || undefined,
      });
      setNotice(`Updated readiness for ${attestUnit.unit_code}: ${attestOp} / ${attestStaff}.`);
      setAttestUnit(null);
      await loadAll();
      onRefreshParent?.();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to attest unit readiness");
    }
  }

  async function handleAssignSubmit(e: FormEvent) {
    e.preventDefault();
    if (!assignUnit || !assignEncounterId) return;
    setError(null);
    try {
      await hospitalInventoryApi.createAllocation({
        physical_resource_unit_id: assignUnit.id,
        patient_encounter_id: Number(assignEncounterId),
        occupy_immediately: assignOccupyNow,
      });
      setNotice(`Assigned ${assignUnit.unit_code} to encounter.`);
      setAssignUnit(null);
      setAssignEncounterId("");
      await loadAll();
      onRefreshParent?.();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to allocate unit");
    }
  }

  async function handleReleaseSubmit(e: FormEvent) {
    e.preventDefault();
    if (!releaseUnit || !releaseUnit.active_allocation_id) return;
    setError(null);
    try {
      await hospitalInventoryApi.releaseAllocation(releaseUnit.active_allocation_id, {
        release_reason: releaseReason,
        mark_cleaning: releaseCleaning,
        mark_maintenance: releaseMaint,
      });
      setNotice(`Released ${releaseUnit.unit_code} and updated turnaround status.`);
      setReleaseUnit(null);
      await loadAll();
      onRefreshParent?.();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to release unit");
    }
  }

  return (
    <div className="space-y-6">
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

      {/* A. Derived Real-Time Bed Board Metrics */}
      {summary && (
        <div className="grid grid-cols-2 gap-3 sm:grid-cols-4 lg:grid-cols-8">
          {[
            ["Configured", summary.total_configured, "text-navy-900"],
            ["Staffed Op", summary.operational_staffed, "text-teal-700"],
            ["Available", summary.available, "text-emerald-700"],
            ["Reserved", summary.reserved, "text-sky-700"],
            ["Occupied", summary.occupied, "text-indigo-700"],
            ["Cleaning", summary.cleaning, "text-amber-700"],
            ["Maintenance", summary.maintenance, "text-rose-700"],
            ["Unstaffed/Unk", summary.unstaffed + summary.unavailable_or_unknown, "text-slate-600"],
          ].map(([label, val, cls]) => (
            <div key={String(label)} className="card p-3 text-center">
              <p className={`text-xl font-bold ${cls}`}>{val}</p>
              <p className="text-[11px] text-navy-900/60">{label}</p>
            </div>
          ))}
        </div>
      )}

      {/* B. Controls Bar */}
      <div className="card p-4 flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-center gap-2">
          <select
            className="input text-xs py-1.5"
            value={filterDeptId}
            onChange={(e) => {
              setFilterDeptId(e.target.value);
              setFilterWardId("");
            }}
          >
            <option value="">All Departments</option>
            {departments.map((d) => (
              <option key={d.id} value={d.id}>
                {d.department_name}
              </option>
            ))}
          </select>
          <select
            className="input text-xs py-1.5"
            value={filterWardId}
            onChange={(e) => setFilterWardId(e.target.value)}
          >
            <option value="">All Wards</option>
            {wards.map((w) => (
              <option key={w.id} value={w.id}>
                {w.ward_name} ({w.ward_type})
              </option>
            ))}
          </select>
          <select
            className="input text-xs py-1.5"
            value={filterDisplay}
            onChange={(e) => setFilterDisplay(e.target.value)}
          >
            <option value="ALL">All Statuses</option>
            {["Available", "Reserved", "Occupied", "Cleaning", "Maintenance", "Unstaffed", "Unknown", "Unavailable"].map(
              (s) => (
                <option key={s} value={s}>
                  {s}
                </option>
              )
            )}
          </select>
        </div>
        <div className="flex flex-wrap gap-2">
          {hasPerm("WARD_MANAGE") && (
            <button onClick={() => setShowWardForm((v) => !v)} className="btn-secondary text-xs">
              + Add Ward
            </button>
          )}
          {hasPerm("ROOM_MANAGE") && (
            <button onClick={() => setShowRoomForm((v) => !v)} className="btn-secondary text-xs">
              + Add Room / Bay
            </button>
          )}
          {hasPerm("PHYSICAL_RESOURCE_MANAGE") && (
            <button onClick={() => setShowUnitForm((v) => !v)} className="btn-primary text-xs">
              + Add Physical Bed / Unit
            </button>
          )}
        </div>
      </div>

      {/* Ward / Room / Physical Unit Configuration Forms */}
      {showWardForm && (
        <form onSubmit={handleCreateWard} className="card p-4 space-y-3 bg-teal-50/20">
          <h3 className="text-sm font-semibold text-navy-900">Configure Physical Ward</h3>
          <div className="grid gap-3 sm:grid-cols-5">
            <select
              required
              className="input text-xs"
              value={wardForm.department_id}
              onChange={(e) => setWardForm((f) => ({ ...f, department_id: e.target.value }))}
            >
              <option value="">Select Department *</option>
              {departments.map((d) => (
                <option key={d.id} value={d.id}>
                  {d.department_name}
                </option>
              ))}
            </select>
            <input
              required
              className="input text-xs"
              placeholder="Ward Name (e.g. Trauma Bay) *"
              value={wardForm.ward_name}
              onChange={(e) => setWardForm((f) => ({ ...f, ward_name: e.target.value }))}
            />
            <input
              required
              className="input text-xs"
              placeholder="Code (e.g. ER-WARD) *"
              value={wardForm.ward_code}
              onChange={(e) => setWardForm((f) => ({ ...f, ward_code: e.target.value }))}
            />
            <select
              className="input text-xs"
              value={wardForm.ward_type}
              onChange={(e) => setWardForm((f) => ({ ...f, ward_type: e.target.value }))}
            >
              {["EMERGENCY", "ICU", "GENERAL", "OBSERVATION", "SPECIALTY", "OTHER"].map((t) => (
                <option key={t} value={t}>
                  {t}
                </option>
              ))}
            </select>
            <input
              className="input text-xs"
              placeholder="Floor (optional)"
              value={wardForm.floor}
              onChange={(e) => setWardForm((f) => ({ ...f, floor: e.target.value }))}
            />
          </div>
          <div className="flex justify-end gap-2">
            <button type="button" onClick={() => setShowWardForm(false)} className="btn-secondary text-xs">
              Cancel
            </button>
            <button type="submit" className="btn-primary text-xs">
              Create Ward
            </button>
          </div>
        </form>
      )}

      {showRoomForm && (
        <form onSubmit={handleCreateRoom} className="card p-4 space-y-3 bg-teal-50/20">
          <h3 className="text-sm font-semibold text-navy-900">Configure Room / Treatment Bay</h3>
          <div className="grid gap-3 sm:grid-cols-4">
            <select
              required
              className="input text-xs"
              value={roomForm.ward_id}
              onChange={(e) => setRoomForm((f) => ({ ...f, ward_id: e.target.value }))}
            >
              <option value="">Select Ward *</option>
              {wards.map((w) => (
                <option key={w.id} value={w.id}>
                  {w.ward_name} ({w.ward_code})
                </option>
              ))}
            </select>
            <input
              required
              className="input text-xs"
              placeholder="Room / Bay # (e.g. BAY-01) *"
              value={roomForm.room_number}
              onChange={(e) => setRoomForm((f) => ({ ...f, room_number: e.target.value }))}
            />
            <input
              required
              className="input text-xs"
              placeholder="Room Name *"
              value={roomForm.room_name}
              onChange={(e) => setRoomForm((f) => ({ ...f, room_name: e.target.value }))}
            />
            <select
              className="input text-xs"
              value={roomForm.room_type}
              onChange={(e) => setRoomForm((f) => ({ ...f, room_type: e.target.value }))}
            >
              {["BAY", "ICU_POD", "ISOLATION", "PRIVATE", "SEMI_PRIVATE", "PROCEDURE", "WARD_AREA", "OTHER"].map((t) => (
                <option key={t} value={t}>
                  {t}
                </option>
              ))}
            </select>
          </div>
          <div className="flex justify-end gap-2">
            <button type="button" onClick={() => setShowRoomForm(false)} className="btn-secondary text-xs">
              Cancel
            </button>
            <button type="submit" className="btn-primary text-xs">
              Create Room
            </button>
          </div>
        </form>
      )}

      {showUnitForm && (
        <form onSubmit={handleCreateUnit} className="card p-4 space-y-3 bg-teal-50/20">
          <h3 className="text-sm font-semibold text-navy-900">Add Individual Physical Bed or Resource Unit</h3>
          <div className="grid gap-3 sm:grid-cols-3">
            <select
              required
              className="input text-xs"
              value={unitForm.department_id}
              onChange={(e) => setUnitForm((f) => ({ ...f, department_id: e.target.value }))}
            >
              <option value="">Department *</option>
              {departments.map((d) => (
                <option key={d.id} value={d.id}>
                  {d.department_name}
                </option>
              ))}
            </select>
            <select
              className="input text-xs"
              value={unitForm.ward_id}
              onChange={(e) => setUnitForm((f) => ({ ...f, ward_id: e.target.value }))}
            >
              <option value="">Ward (optional)</option>
              {wards
                .filter((w) => !unitForm.department_id || w.department_id === Number(unitForm.department_id))
                .map((w) => (
                  <option key={w.id} value={w.id}>
                    {w.ward_name}
                  </option>
                ))}
            </select>
            <select
              className="input text-xs"
              value={unitForm.room_id}
              onChange={(e) => setUnitForm((f) => ({ ...f, room_id: e.target.value }))}
            >
              <option value="">Room / Bay (optional)</option>
              {rooms
                .filter((r) => !unitForm.ward_id || r.ward_id === Number(unitForm.ward_id))
                .map((r) => (
                  <option key={r.id} value={r.id}>
                    {r.room_number} — {r.room_name}
                  </option>
                ))}
            </select>
            <input
              required
              className="input text-xs"
              placeholder="Unit Code (e.g. ER-BED-01) *"
              value={unitForm.unit_code}
              onChange={(e) => setUnitForm((f) => ({ ...f, unit_code: e.target.value }))}
            />
            <input
              required
              className="input text-xs"
              placeholder="Unit Name (e.g. Resus Bed 1) *"
              value={unitForm.unit_name}
              onChange={(e) => setUnitForm((f) => ({ ...f, unit_name: e.target.value }))}
            />
            <select
              className="input text-xs"
              value={unitForm.resource_type}
              onChange={(e) => setUnitForm((f) => ({ ...f, resource_type: e.target.value }))}
            >
              {["ER_BED", "ICU_BED", "OT", "CT_SCANNER", "CATH_LAB", "VENTILATOR"].map((rt) => (
                <option key={rt} value={rt}>
                  {rt}
                </option>
              ))}
            </select>
            <select
              className="input text-xs"
              value={unitForm.staffing_status}
              onChange={(e) => setUnitForm((f) => ({ ...f, staffing_status: e.target.value }))}
            >
              <option value="STAFFED">STAFFED (Verified Now)</option>
              <option value="UNSTAFFED">UNSTAFFED</option>
              <option value="UNKNOWN">UNKNOWN</option>
            </select>
            <input
              className="input text-xs sm:col-span-2"
              placeholder="Operational notes (optional)"
              value={unitForm.notes}
              onChange={(e) => setUnitForm((f) => ({ ...f, notes: e.target.value }))}
            />
          </div>
          <div className="flex justify-end gap-2">
            <button type="button" onClick={() => setShowUnitForm(false)} className="btn-secondary text-xs">
              Cancel
            </button>
            <button type="submit" className="btn-primary text-xs">
              Create Physical Unit
            </button>
          </div>
        </form>
      )}

      {/* Wards Directory Summary */}
      {wards.length > 0 && (
        <div className="grid gap-3 sm:grid-cols-3">
          {wards.map((w) => (
            <div key={w.id} className="card p-3.5 text-xs flex items-center justify-between gap-2">
              <div>
                <p className="font-semibold text-navy-900">
                  {w.ward_name} ({w.ward_code})
                </p>
                <p className="text-navy-900/60">
                  {w.department_name} · {w.ward_type} {w.floor ? `· Fl ${w.floor}` : ""} · Status: {w.operational_status}
                </p>
                <p className="text-[11px] text-navy-900/55 mt-0.5">
                  Rooms: {w.room_count} · Units: {w.unit_counts?.total ?? 0} (Avail: {w.unit_counts?.available ?? 0})
                </p>
              </div>
              {hasPerm("WARD_MANAGE") && (
                <select
                  className="input text-[11px] py-1"
                  value={w.operational_status}
                  onChange={async (e) => {
                    await hospitalInventoryApi.updateWard(w.id, { operational_status: e.target.value });
                    await loadAll();
                    onRefreshParent?.();
                  }}
                >
                  <option value="ACTIVE">ACTIVE</option>
                  <option value="LIMITED">LIMITED</option>
                  <option value="CLOSED">CLOSED</option>
                </select>
              )}
            </div>
          ))}
        </div>
      )}

      {/* Aggregate Inventory Mode Controls */}
      {operationalResources.length > 0 && hasPerm("RESOURCE_CONFIGURE") && (
        <div className="card p-4 space-y-2">
          <h3 className="text-xs font-bold uppercase tracking-wider text-navy-900/60">
            Inventory Tracking Modes (Aggregate vs Unit-Tracked Reconciliation)
          </h3>
          <div className="flex flex-wrap gap-2">
            {operationalResources.map((r) => (
              <div key={r.id} className="flex items-center gap-2 rounded border border-navy-900/10 px-3 py-1.5 text-xs">
                <span className="font-semibold">{r.resource_type}</span>
                <span className="text-navy-900/60">({r.tracking_mode || "AGGREGATE_ONLY"})</span>
                <button
                  type="button"
                  onClick={async () => {
                    const nextMode = r.tracking_mode === "UNIT_TRACKED" ? "AGGREGATE_ONLY" : "UNIT_TRACKED";
                    try {
                      await hospitalInventoryApi.switchTrackingMode(r.id, nextMode);
                      setNotice(`Switched ${r.resource_type} to ${nextMode}.`);
                      await loadAll();
                      onRefreshParent?.();
                    } catch (err) {
                      setError(err instanceof ApiError ? err.message : "Could not switch tracking mode");
                    }
                  }}
                  className="text-[11px] text-teal-700 hover:underline font-medium"
                >
                  Switch Mode
                </button>
              </div>
            ))}
          </div>
        </div>
      )}

      {/* C. Physical Bed & Equipment Board */}
      {loading ? (
        <p className="card p-6 text-center text-xs text-navy-900/50">Loading physical bed board…</p>
      ) : units.length === 0 ? (
        <div className="card p-8 text-center text-xs text-navy-900/60 space-y-2">
          <p className="font-semibold text-navy-900">No physical beds or tracked equipment configured yet.</p>
          <p>Use "+ Add Ward", "+ Add Room / Bay", and "+ Add Physical Bed / Unit" above to register real institutional inventory.</p>
        </div>
      ) : (
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
          {units.map((u) => (
            <div key={u.id} className="card p-4 space-y-2.5 flex flex-col justify-between">
              <div className="space-y-1.5">
                <div className="flex items-start justify-between gap-2">
                  <div>
                    <p className="font-semibold text-sm text-navy-900">
                      {u.unit_code} — {u.unit_name}
                    </p>
                    <p className="text-[11px] text-navy-900/60">
                      {u.department_name} {u.ward_name ? `· ${u.ward_name}` : ""} {u.room_number ? `· ${u.room_number}` : ""}
                    </p>
                  </div>
                  <span
                    className={`rounded-full border px-2 py-0.5 text-[10px] font-semibold ${
                      DISPLAY_BADGE[u.display_status] || "bg-slate-100"
                    }`}
                  >
                    {u.display_status}
                  </span>
                </div>

                <div className="grid grid-cols-2 gap-1 text-[11px] text-navy-900/70">
                  <span>Type: <strong>{u.resource_type}</strong></span>
                  <span>Freshness: <strong>{u.freshness_status}</strong></span>
                  <span>Operational: <strong>{u.operational_status}</strong></span>
                  <span>Staffing: <strong>{u.staffing_status}</strong></span>
                </div>

                {u.current_encounter_reference && (
                  <p className="rounded bg-indigo-50 px-2 py-1 text-[11px] font-mono text-indigo-900">
                    Encounter: {u.current_encounter_reference} ({u.allocation_state})
                  </p>
                )}
              </div>

              <div className="flex flex-wrap gap-1.5 border-t border-navy-900/10 pt-2">
                {hasPerm("PHYSICAL_RESOURCE_ATTEST") && (
                  <button
                    type="button"
                    onClick={() => {
                      setAttestUnit(u);
                      setAttestOp(u.operational_status === "CLEANING" || u.operational_status === "MAINTENANCE" ? "OPERATIONAL" : u.operational_status);
                      setAttestStaff("STAFFED");
                      setAttestReason("");
                    }}
                    className="rounded bg-teal-50 px-2 py-1 text-[11px] font-semibold text-teal-800 hover:bg-teal-100"
                  >
                    Attest Readiness
                  </button>
                )}
                {hasPerm("BED_ASSIGN") && u.is_eligible && u.allocation_state === "UNALLOCATED" && (
                  <button
                    type="button"
                    onClick={() => setAssignUnit(u)}
                    className="rounded bg-indigo-50 px-2 py-1 text-[11px] font-semibold text-indigo-800 hover:bg-indigo-100"
                  >
                    Assign Encounter
                  </button>
                )}
                {hasPerm("BED_ASSIGN") && u.allocation_state === "RESERVED" && u.active_allocation_id && (
                  <button
                    type="button"
                    onClick={async () => {
                      try {
                        await hospitalInventoryApi.occupyAllocation(u.active_allocation_id!);
                        setNotice(`Marked ${u.unit_code} as OCCUPIED.`);
                        await loadAll();
                        onRefreshParent?.();
                      } catch (err) {
                        setError(err instanceof ApiError ? err.message : "Could not mark occupied");
                      }
                    }}
                    className="rounded bg-emerald-600 px-2 py-1 text-[11px] font-semibold text-white"
                  >
                    Confirm Occupancy
                  </button>
                )}
                {hasPerm("BED_RELEASE") && u.active_allocation_id && (
                  <button
                    type="button"
                    onClick={() => setReleaseUnit(u)}
                    className="rounded bg-amber-100 px-2 py-1 text-[11px] font-semibold text-amber-900 hover:bg-amber-200"
                  >
                    Release Bed
                  </button>
                )}
                <button
                  type="button"
                  onClick={async () => {
                    setHistoryUnit(u);
                    const rows = await hospitalInventoryApi.getUnitHistory(u.id);
                    setUnitHistory(rows);
                  }}
                  className="rounded bg-navy-900/5 px-2 py-1 text-[11px] font-medium text-navy-900/70"
                >
                  History
                </button>
              </div>
            </div>
          ))}
        </div>
      )}

      {/* Modals */}
      {attestUnit && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4">
          <form onSubmit={handleAttestSubmit} className="card max-w-md w-full p-5 space-y-3 bg-white">
            <h3 className="font-semibold text-base text-navy-900">Attest Readiness — {attestUnit.unit_code}</h3>
            <div className="grid gap-3 sm:grid-cols-2">
              <div>
                <label className="label">Operational Status</label>
                <select className="input text-xs" value={attestOp} onChange={(e) => setAttestOp(e.target.value)}>
                  {["OPERATIONAL", "CLEANING", "MAINTENANCE", "NON_OPERATIONAL", "CLOSED", "SUSPENDED"].map((s) => (
                    <option key={s} value={s}>{s}</option>
                  ))}
                </select>
              </div>
              <div>
                <label className="label">Staffing Status</label>
                <select className="input text-xs" value={attestStaff} onChange={(e) => setAttestStaff(e.target.value)}>
                  <option value="STAFFED">STAFFED</option>
                  <option value="UNSTAFFED">UNSTAFFED</option>
                  <option value="UNKNOWN">UNKNOWN</option>
                </select>
              </div>
            </div>
            <div>
              <label className="label">Turnaround / Attestation Reason</label>
              <input className="input text-xs" placeholder="e.g. Sanitization completed" value={attestReason} onChange={(e) => setAttestReason(e.target.value)} />
            </div>
            <div className="flex justify-end gap-2">
              <button type="button" onClick={() => setAttestUnit(null)} className="btn-secondary text-xs">Cancel</button>
              <button type="submit" className="btn-primary text-xs">Save Attestation</button>
            </div>
          </form>
        </div>
      )}

      {assignUnit && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4">
          <form onSubmit={handleAssignSubmit} className="card max-w-md w-full p-5 space-y-3 bg-white">
            <h3 className="font-semibold text-base text-navy-900">Assign {assignUnit.unit_code} to Patient Encounter</h3>
            <div>
              <label className="label">Select Active Encounter *</label>
              <select required className="input text-xs" value={assignEncounterId} onChange={(e) => setAssignEncounterId(e.target.value)}>
                <option value="">Choose patient encounter...</option>
                {encounters
                  .filter((enc) => !["CLOSED", "CANCELLED", "DISCHARGED"].includes(enc.encounter_status))
                  .map((enc) => (
                    <option key={enc.id} value={enc.id}>
                      {enc.encounter_reference} — {enc.patient_display_name} ({enc.encounter_status})
                    </option>
                  ))}
              </select>
            </div>
            <label className="flex items-center gap-2 text-xs">
              <input type="checkbox" checked={assignOccupyNow} onChange={(e) => setAssignOccupyNow(e.target.checked)} />
              Confirm physical occupancy immediately upon assignment
            </label>
            <div className="flex justify-end gap-2">
              <button type="button" onClick={() => setAssignUnit(null)} className="btn-secondary text-xs">Cancel</button>
              <button type="submit" className="btn-primary text-xs">Assign Bed</button>
            </div>
          </form>
        </div>
      )}

      {releaseUnit && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4">
          <form onSubmit={handleReleaseSubmit} className="card max-w-md w-full p-5 space-y-3 bg-white">
            <h3 className="font-semibold text-base text-navy-900">Release {releaseUnit.unit_code} & Start Turnaround</h3>
            <div>
              <label className="label">Release Reason *</label>
              <input required className="input text-xs" value={releaseReason} onChange={(e) => setReleaseReason(e.target.value)} />
            </div>
            <div className="space-y-1 text-xs">
              <label className="flex items-center gap-2">
                <input type="checkbox" checked={releaseCleaning} onChange={(e) => setReleaseCleaning(e.target.checked)} />
                Mark unit CLEANING (blocks new assignments until turnaround complete)
              </label>
              <label className="flex items-center gap-2">
                <input type="checkbox" checked={releaseMaint} onChange={(e) => setReleaseMaint(e.target.checked)} />
                Mark unit MAINTENANCE (overrides cleaning)
              </label>
            </div>
            <div className="flex justify-end gap-2">
              <button type="button" onClick={() => setReleaseUnit(null)} className="btn-secondary text-xs">Cancel</button>
              <button type="submit" className="btn-primary text-xs">Release Bed</button>
            </div>
          </form>
        </div>
      )}

      {historyUnit && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4">
          <div className="card max-w-lg w-full p-5 space-y-3 bg-white max-h-[80vh] overflow-y-auto">
            <div className="flex items-center justify-between">
              <h3 className="font-semibold text-base text-navy-900">Audit History — {historyUnit.unit_code}</h3>
              <button type="button" onClick={() => setHistoryUnit(null)} className="text-xs text-navy-900/60 hover:underline">Close</button>
            </div>
            {unitHistory.length === 0 ? (
              <p className="text-xs text-navy-900/50">No status changes recorded yet.</p>
            ) : (
              <div className="space-y-2 text-xs">
                {unitHistory.map((h) => (
                  <div key={h.id} className="rounded border border-navy-900/10 p-2.5">
                    <p className="font-semibold">{h.previous_status || "NEW"} → {h.new_status} ({h.new_staffing_status || "—"})</p>
                    {h.reason && <p className="text-navy-900/70">{h.reason}</p>}
                    <p className="text-[11px] text-navy-900/50">{h.created_at}</p>
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
