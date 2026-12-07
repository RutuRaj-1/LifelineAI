import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { ApiError, EmergencyWorkspaceResponse, emergencyOrchApi } from "../../lib/api";
import { TYPE_LABEL } from "../../lib/format";
import Banner from "../Banner";
import StatusStepper from "../StatusStepper";

interface Props {
  workspace: EmergencyWorkspaceResponse;
  userRole: string;
  onRefresh: () => void;
}

export default function EmergencyWorkspaceHeader({ workspace, userRole, onRefresh }: Props) {
  const navigate = useNavigate();
  const c = workspace.emergency_case;
  const ctx = workspace.patient_context;
  const [showManualLoc, setShowManualLoc] = useState(false);
  const [latInput, setLatInput] = useState(c.current_lat != null ? String(c.current_lat) : "");
  const [lngInput, setLngInput] = useState(c.current_lng != null ? String(c.current_lng) : "");
  const [locNote, setLocNote] = useState("");
  const [subjectType, setSubjectType] = useState("PATIENT");
  const [busyLoc, setBusyLoc] = useState(false);
  const [locError, setLocError] = useState<string | null>(null);
  const [locOk, setLocOk] = useState<string | null>(null);

  const scopes = new Set(ctx.granted_scopes || []);
  const canUpdateLocation =
    userRole === "patient" || userRole === "admin" || scopes.has("EMERGENCY_TRIGGER") || scopes.has("EMERGENCY_STATUS_READ");

  async function handleDeviceGps() {
    if (!navigator.geolocation) {
      setShowManualLoc(true);
      setLocError("Browser geolocation unavailable. Enter coordinates manually below.");
      return;
    }
    setBusyLoc(true);
    setLocError(null);
    setLocOk(null);
    navigator.geolocation.getCurrentPosition(
      async (pos) => {
        try {
          await emergencyOrchApi.updateLocation(c.id, {
            lat: pos.coords.latitude,
            lng: pos.coords.longitude,
            location_source: userRole === "family" ? "CAREGIVER_DEVICE" : "PATIENT_DEVICE",
            location_accuracy_meters: pos.coords.accuracy,
            subject_type: userRole === "family" ? "CAREGIVER_DEVICE" : "PATIENT",
          });
          setLocOk("Live location updated from device GPS.");
          onRefresh();
        } catch (err) {
          setLocError(err instanceof ApiError ? err.message : "Failed to update GPS location");
        } finally {
          setBusyLoc(false);
        }
      },
      () => {
        setBusyLoc(false);
        setShowManualLoc(true);
        setLocError("Device GPS blocked or timed out. Enter coordinates manually below.");
      },
      { timeout: 6000 }
    );
  }

  async function handleManualLocation(e: React.FormEvent) {
    e.preventDefault();
    const lat = Number(latInput);
    const lng = Number(lngInput);
    if (latInput.trim() === "" || lngInput.trim() === "" || Number.isNaN(lat) || Number.isNaN(lng)) {
      setLocError("Valid latitude and longitude numbers are required.");
      return;
    }
    setBusyLoc(true);
    setLocError(null);
    setLocOk(null);
    try {
      await emergencyOrchApi.updateLocation(c.id, {
        lat,
        lng,
        location_source: "MANUAL_PIN",
        subject_type: subjectType,
        location_note: locNote.trim() || undefined,
      });
      setLocOk(`Location updated manually (${subjectType}).`);
      setShowManualLoc(false);
      onRefresh();
    } catch (err) {
      setLocError(err instanceof ApiError ? err.message : "Failed to update location");
    } finally {
      setBusyLoc(false);
    }
  }

  return (
    <div className="space-y-4">
      <div className="rounded-xl border border-amber-300 bg-amber-50 px-4 py-3 text-xs font-medium text-amber-950">
        {workspace.non_replacement_notice}
      </div>

      <div className="card border-coral-200 bg-white p-5 space-y-4">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <div className="flex flex-wrap items-center gap-2">
              <span className="pill bg-coral-100 text-coral-800 text-[11px] font-bold">
                SOS EMERGENCY #{c.id}
              </span>
              <span className="pill bg-navy-900/5 text-navy-900 text-[11px] font-semibold">
                {TYPE_LABEL[c.emergency_type] || c.emergency_type.toUpperCase()}
              </span>
              <span className="pill bg-teal-50 text-teal-800 text-[11px] font-semibold">
                Status: {c.status}
              </span>
            </div>
            <h1 className="font-display text-2xl font-bold text-navy-900 mt-2">
              {ctx.full_name || `Patient #${ctx.patient_id}`}
            </h1>
            <p className="text-xs text-navy-900/65 mt-0.5">
              {ctx.blood_group ? `Blood Group: ${ctx.blood_group} · ` : ""}
              {ctx.gender ? `Gender: ${ctx.gender} · ` : ""}
              {ctx.dob ? `DOB: ${ctx.dob}` : "Patient demographic scope restricted or not set"}
            </p>
          </div>

          <div className="flex flex-wrap gap-2">
            <button
              type="button"
              onClick={() => navigate(userRole === "family" ? "/family" : "/patient")}
              className="btn-secondary text-xs"
            >
              ← Back to Dashboard
            </button>
          </div>
        </div>

        <StatusStepper status={c.status} />

        {/* Authorized Medical Context Summary (strictly scope-gated) */}
        <div className="grid gap-3 sm:grid-cols-3 rounded-lg bg-navy-900/[0.025] p-3 text-xs border border-navy-900/10">
          <div>
            <span className="font-bold text-navy-900/60 block mb-1">Allergies</span>
            {ctx.allergies.length > 0 ? (
              <ul className="space-y-0.5">
                {ctx.allergies.map((a) => (
                  <li key={a.id} className="text-navy-900 font-medium">• {a.value} ({a.source})</li>
                ))}
              </ul>
            ) : (
              <span className="text-navy-900/60">{ctx.known_allergies || "None shared or restricted"}</span>
            )}
          </div>
          <div>
            <span className="font-bold text-navy-900/60 block mb-1">Conditions</span>
            {ctx.conditions.length > 0 ? (
              <ul className="space-y-0.5">
                {ctx.conditions.map((cond) => (
                  <li key={cond.id} className="text-navy-900 font-medium">• {cond.value}</li>
                ))}
              </ul>
            ) : (
              <span className="text-navy-900/60">{ctx.known_conditions || "None shared or restricted"}</span>
            )}
          </div>
          <div>
            <span className="font-bold text-navy-900/60 block mb-1">Active Medications</span>
            {ctx.medications.length > 0 ? (
              <ul className="space-y-0.5">
                {ctx.medications.map((m) => (
                  <li key={m.id} className="text-navy-900 font-medium">
                    • {m.medication_name} {m.dosage ? `(${m.dosage})` : ""}
                  </li>
                ))}
              </ul>
            ) : (
              <span className="text-navy-900/60">{ctx.current_medications || "None shared or restricted"}</span>
            )}
          </div>
        </div>

        {/* Location Controls Bar (never blocks SOS; explicit provenance) */}
        <div className="rounded-lg border border-navy-900/10 bg-slate-50/80 p-3 space-y-2 text-xs">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <span className="font-bold text-navy-900">Emergency Location: </span>
              {c.current_lat != null && c.current_lng != null ? (
                <span className="font-mono text-navy-900/80">
                  {c.current_lat.toFixed(5)}, {c.current_lng.toFixed(5)} · Source: <strong>{workspace.location_source || "UNKNOWN"}</strong>
                </span>
              ) : (
                <span className="text-amber-800 font-semibold">
                  Location unavailable (SOS active without GPS — add GPS or manual coordinates below for nearest hospital distances)
                </span>
              )}
            </div>
            {canUpdateLocation && (
              <div className="flex flex-wrap gap-2">
                <button type="button" onClick={handleDeviceGps} disabled={busyLoc} className="btn-secondary !py-1 !px-2.5 text-xs">
                  {busyLoc ? "Locating…" : "📍 Update Device GPS"}
                </button>
                <button
                  type="button"
                  onClick={() => setShowManualLoc((v) => !v)}
                  className="btn-secondary !py-1 !px-2.5 text-xs"
                >
                  {showManualLoc ? "Close Manual Pin" : "✏️ Set Manual Coordinates"}
                </button>
              </div>
            )}
          </div>
          {locError && <Banner>{locError}</Banner>}
          {locOk && <p className="text-emerald-800 font-semibold">{locOk}</p>}
          {showManualLoc && (
            <form onSubmit={handleManualLocation} className="grid gap-2 sm:grid-cols-5 pt-2 border-t border-navy-900/10">
              <input
                type="number"
                step="any"
                className="input text-xs"
                placeholder="Latitude (e.g. 18.5204)"
                value={latInput}
                onChange={(e) => setLatInput(e.target.value)}
                required
              />
              <input
                type="number"
                step="any"
                className="input text-xs"
                placeholder="Longitude (e.g. 73.8567)"
                value={lngInput}
                onChange={(e) => setLngInput(e.target.value)}
                required
              />
              <select className="input text-xs" value={subjectType} onChange={(e) => setSubjectType(e.target.value)}>
                <option value="PATIENT">Patient Location</option>
                <option value="INCIDENT">Incident Scene</option>
                <option value="CAREGIVER_DEVICE">Caregiver Location</option>
              </select>
              <input
                className="input text-xs"
                placeholder="Landmark / floor note (optional)"
                value={locNote}
                onChange={(e) => setLocNote(e.target.value)}
              />
              <button type="submit" disabled={busyLoc} className="btn-primary text-xs">
                Save Location
              </button>
            </form>
          )}
        </div>
      </div>
    </div>
  );
}
