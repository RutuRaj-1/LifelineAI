import { useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { ApiError, EmergencyWorkspaceResponse, emergencyOrchApi } from "../../lib/api";
import { TYPE_LABEL } from "../../lib/format";
import Banner from "../Banner";
import StatusStepper from "../StatusStepper";

interface Props {
  workspace: EmergencyWorkspaceResponse;
  userRole: string;
  onRefresh: () => void;
  pickingPin?: boolean;
  onTogglePickPin?: () => void;
  showManualLoc?: boolean;
  onToggleManualLoc?: (next?: boolean) => void;
}

type GeoUiState =
  | "LOCATION_AVAILABLE"
  | "ACQUIRING"
  | "PERMISSION_REQUIRED"
  | "PERMISSION_DENIED"
  | "LOCATION_UNAVAILABLE";

function statusTone(status?: string | null): string {
  const s = (status || "").toUpperCase();
  if (s === "SUSPECTED" || s === "REPORTED") return "bg-amber-100 text-amber-900 border-amber-200";
  if (s === "HISTORICAL" || s === "RESOLVED" || s === "STOPPED") return "bg-slate-200 text-slate-700 border-slate-300";
  return "bg-emerald-100 text-emerald-900 border-emerald-200";
}

export default function EmergencyWorkspaceHeader({
  workspace,
  userRole,
  onRefresh,
  pickingPin = false,
  onTogglePickPin,
  showManualLoc: controlledShowManualLoc,
  onToggleManualLoc,
}: Props) {
  const navigate = useNavigate();
  const c = workspace.emergency_case;
  const ctx = workspace.patient_context;

  const [localShowManualLoc, setLocalShowManualLoc] = useState(false);
  const showManualLoc = controlledShowManualLoc !== undefined ? controlledShowManualLoc : localShowManualLoc;
  const setShowManualLoc = (next: boolean | ((prev: boolean) => boolean)) => {
    const resolved = typeof next === "function" ? next(showManualLoc) : next;
    if (onToggleManualLoc) {
      onToggleManualLoc(resolved);
    } else {
      setLocalShowManualLoc(resolved);
    }
  };

  const [latInput, setLatInput] = useState(c.current_lat != null ? String(c.current_lat) : "");
  const [lngInput, setLngInput] = useState(c.current_lng != null ? String(c.current_lng) : "");
  const [locNote, setLocNote] = useState("");
  const [subjectType, setSubjectType] = useState(userRole === "family" ? "CAREGIVER_DEVICE" : "PATIENT");
  const [busyLoc, setBusyLoc] = useState(false);
  const [locError, setLocError] = useState<string | null>(null);
  const [locOk, setLocOk] = useState<string | null>(null);
  const [permissionState, setPermissionState] = useState<"granted" | "prompt" | "denied" | "unsupported" | "unknown">("unknown");
  const [geoState, setGeoState] = useState<GeoUiState>(
    c.current_lat != null && c.current_lng != null ? "LOCATION_AVAILABLE" : "PERMISSION_REQUIRED"
  );
  const [localCapturedAt, setLocalCapturedAt] = useState<string | null>(null);
  const [localAccuracyMeters, setLocalAccuracyMeters] = useState<number | null>(null);
  const autoAttemptedRef = useRef<number | null>(null);

  const scopes = new Set(ctx.granted_scopes || []);
  const canUpdateLocation =
    userRole === "patient" || userRole === "admin" || scopes.has("EMERGENCY_TRIGGER") || scopes.has("EMERGENCY_STATUS_READ");
  const isTerminal = c.status === "CANCELLED" || c.status === "COMPLETED";

  const latestUpdate = workspace.location_updates.length > 0 ? workspace.location_updates[0] : null;
  const effectiveAccuracy =
    localAccuracyMeters != null ? localAccuracyMeters : latestUpdate?.accuracy_meters ?? null;
  const effectiveTimestamp = localCapturedAt || latestUpdate?.recorded_at || null;
  const isLowAccuracy = effectiveAccuracy != null && effectiveAccuracy > 150;
  const isStalePosition = (() => {
    if (!effectiveTimestamp) return false;
    const ms = Date.parse(effectiveTimestamp);
    if (Number.isNaN(ms)) return false;
    return Date.now() - ms > 10 * 60 * 1000;
  })();

  useEffect(() => {
    if (c.current_lat != null && c.current_lng != null) {
      setGeoState("LOCATION_AVAILABLE");
      setLatInput((prev) => (prev === "" ? String(c.current_lat) : prev));
      setLngInput((prev) => (prev === "" ? String(c.current_lng) : prev));
    }
  }, [c.current_lat, c.current_lng]);

  async function acquireDeviceLocation(isAutomatic: boolean) {
    if (!navigator.geolocation) {
      setPermissionState("unsupported");
      setGeoState(c.current_lat != null ? "LOCATION_AVAILABLE" : "LOCATION_UNAVAILABLE");
      if (!isAutomatic) {
        setShowManualLoc(true);
        setLocError("Browser geolocation unavailable. Use Pick Pin on Map or enter coordinates manually.");
      }
      return;
    }

    setBusyLoc(true);
    setGeoState("ACQUIRING");
    if (!isAutomatic) {
      setLocError(null);
      setLocOk(null);
    }

    navigator.geolocation.getCurrentPosition(
      async (pos) => {
        const nowIso = new Date().toISOString();
        setPermissionState("granted");
        setLocalCapturedAt(nowIso);
        setLocalAccuracyMeters(pos.coords.accuracy);
        try {
          await emergencyOrchApi.updateLocation(c.id, {
            lat: pos.coords.latitude,
            lng: pos.coords.longitude,
            location_source: userRole === "family" ? "CAREGIVER_DEVICE" : "PATIENT_DEVICE",
            location_accuracy_meters: pos.coords.accuracy,
            subject_type: userRole === "family" ? "CAREGIVER_DEVICE" : "PATIENT",
          });
          setLatInput(String(pos.coords.latitude));
          setLngInput(String(pos.coords.longitude));
          setGeoState("LOCATION_AVAILABLE");
          setLocOk(
            `Device GPS updated (±${Math.round(pos.coords.accuracy)} m). Not shared with hospitals until referral/sharing is enabled.`
          );
          onRefresh();
        } catch (err) {
          setGeoState(c.current_lat != null ? "LOCATION_AVAILABLE" : "LOCATION_UNAVAILABLE");
          setLocError(err instanceof ApiError ? err.message : "Failed to save GPS coordinates");
        } finally {
          setBusyLoc(false);
        }
      },
      (geoErr) => {
        setBusyLoc(false);
        if (geoErr.code === 1) {
          setPermissionState("denied");
          setGeoState(c.current_lat != null ? "LOCATION_AVAILABLE" : "PERMISSION_DENIED");
          if (!isAutomatic) {
            setShowManualLoc(true);
            setLocError("Location permission denied. Pick a pin on the map or enter coordinates manually.");
          }
        } else {
          setGeoState(c.current_lat != null ? "LOCATION_AVAILABLE" : "LOCATION_UNAVAILABLE");
          if (!isAutomatic) {
            setShowManualLoc(true);
            setLocError(
              geoErr.code === 3
                ? "Device GPS timed out. Retry GPS, pick a pin on the map, or enter coordinates manually."
                : "Device location unavailable. Pick a pin on the map or enter coordinates manually."
            );
          }
        }
      },
      { enableHighAccuracy: true, timeout: 8000, maximumAge: 60000 }
    );
  }

  // Automatic non-blocking geolocation acquisition on workspace open (never overwrites existing MANUAL_PIN)
  useEffect(() => {
    if (autoAttemptedRef.current === c.id) return;
    autoAttemptedRef.current = c.id;

    let cancelled = false;
    async function initGeo() {
      if (!navigator.geolocation) {
        setPermissionState("unsupported");
        if (c.current_lat == null) setGeoState("LOCATION_UNAVAILABLE");
        return;
      }

      let perm: "granted" | "prompt" | "denied" | "unknown" = "unknown";
      try {
        if (navigator.permissions && navigator.permissions.query) {
          const status = await navigator.permissions.query({ name: "geolocation" as PermissionName });
          if (cancelled) return;
          if (status.state === "granted" || status.state === "prompt" || status.state === "denied") {
            perm = status.state;
            setPermissionState(status.state);
          }
        }
      } catch {
        // Safari/older browsers may not support permissions.query for geolocation
      }

      if (cancelled) return;
      if (perm === "denied") {
        if (c.current_lat == null) setGeoState("PERMISSION_DENIED");
        return;
      }

      const shouldAutoAcquire =
        canUpdateLocation &&
        !isTerminal &&
        workspace.location_source !== "MANUAL_PIN" &&
        (c.current_lat == null || c.current_lng == null);

      if (shouldAutoAcquire) {
        acquireDeviceLocation(true);
      } else if (perm === "prompt" && c.current_lat == null) {
        setGeoState("PERMISSION_REQUIRED");
      }
    }

    initGeo();
    return () => {
      cancelled = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [c.id]);

  async function handleManualLocation(e: React.FormEvent) {
    e.preventDefault();
    const lat = Number(latInput);
    const lng = Number(lngInput);
    if (latInput.trim() === "" || lngInput.trim() === "" || Number.isNaN(lat) || Number.isNaN(lng)) {
      setLocError("Valid latitude and longitude numbers are required.");
      return;
    }
    if (lat < -90 || lat > 90 || lng < -180 || lng > 180) {
      setLocError("Latitude must be between -90 and 90, and longitude between -180 and 180.");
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
      setLocalCapturedAt(new Date().toISOString());
      setLocalAccuracyMeters(null);
      setGeoState("LOCATION_AVAILABLE");
      setLocOk(`Location set manually (${subjectType}). Not shared with hospitals until you choose a hospital.`);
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
      <div className="rounded-xl border border-amber-300 bg-amber-50 px-4 py-3 text-xs font-medium text-amber-950 flex flex-wrap items-center justify-between gap-3">
        <span>{workspace.non_replacement_notice}</span>
        <a
          href="tel:112"
          className="inline-flex items-center gap-1.5 rounded-lg bg-coral-600 px-3 py-1.5 text-xs font-bold text-white hover:bg-coral-700 shrink-0"
        >
          Call India Emergency 112
        </a>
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
              {(workspace.sharing_grants || []).some((g) => g.grant_status === "ACTIVE") && (
                <span className="pill bg-emerald-100 text-emerald-800 text-[11px] font-semibold">
                  Sharing with Receiving Hospital
                </span>
              )}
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
              <ul className="space-y-1">
                {ctx.allergies.map((a) => (
                  <li key={a.id} className="text-navy-900 font-medium flex flex-wrap items-center gap-1">
                    <span>• {a.value}</span>
                    {a.clinical_status && (
                      <span className={`px-1.5 py-0.5 rounded border text-[9px] font-bold ${statusTone(a.clinical_status)}`}>
                        {a.clinical_status}
                      </span>
                    )}
                    <span className="text-[10px] text-navy-900/55">({a.source})</span>
                  </li>
                ))}
              </ul>
            ) : (
              <span className="text-navy-900/60">{ctx.known_allergies || "None shared or restricted"}</span>
            )}
          </div>
          <div>
            <span className="font-bold text-navy-900/60 block mb-1">Conditions</span>
            {ctx.conditions.length > 0 ? (
              <ul className="space-y-1">
                {ctx.conditions.map((cond) => (
                  <li key={cond.id} className="text-navy-900 font-medium flex flex-wrap items-center gap-1">
                    <span>• {cond.value}</span>
                    {cond.clinical_status && (
                      <span className={`px-1.5 py-0.5 rounded border text-[9px] font-bold ${statusTone(cond.clinical_status)}`}>
                        {cond.clinical_status}
                      </span>
                    )}
                  </li>
                ))}
              </ul>
            ) : (
              <span className="text-navy-900/60">{ctx.known_conditions || "None shared or restricted"}</span>
            )}
          </div>
          <div>
            <span className="font-bold text-navy-900/60 block mb-1">Medications</span>
            {ctx.medications.length > 0 ? (
              <ul className="space-y-1">
                {ctx.medications.map((m) => (
                  <li key={m.id} className="text-navy-900 font-medium flex flex-wrap items-center gap-1">
                    <span>• {m.medication_name} {m.dosage ? `(${m.dosage})` : ""}</span>
                    {m.status && (
                      <span className={`px-1.5 py-0.5 rounded border text-[9px] font-bold ${statusTone(m.status)}`}>
                        {m.status}
                      </span>
                    )}
                  </li>
                ))}
              </ul>
            ) : (
              <span className="text-navy-900/60">{ctx.current_medications || "None shared or restricted"}</span>
            )}
          </div>
        </div>

        {/* Location Controls Bar (non-blocking SOS; explicit device-vs-patient & local-vs-shared distinction) */}
        <div className="rounded-lg border border-navy-900/10 bg-slate-50/80 p-3 space-y-2 text-xs">
          <div className="flex flex-wrap items-start justify-between gap-2">
            <div className="space-y-1">
              <div className="flex flex-wrap items-center gap-1.5">
                <span className="font-bold text-navy-900">Emergency Location:</span>
                {c.current_lat != null && c.current_lng != null ? (
                  <>
                    <span className="font-mono text-navy-900/85">
                      {c.current_lat.toFixed(5)}, {c.current_lng.toFixed(5)}
                    </span>
                    <span className="pill bg-emerald-100 text-emerald-800 text-[10px] font-bold">
                      Location Available · {workspace.location_source || latestUpdate?.location_source || "RECORDED"}
                    </span>
                    {effectiveAccuracy != null && (
                      <span
                        className={`pill text-[10px] font-semibold ${
                          isLowAccuracy ? "bg-amber-100 text-amber-900" : "bg-teal-50 text-teal-800"
                        }`}
                      >
                        {isLowAccuracy ? `Low Accuracy (±${Math.round(effectiveAccuracy)} m)` : `±${Math.round(effectiveAccuracy)} m`}
                      </span>
                    )}
                    {isStalePosition && (
                      <span className="pill bg-amber-100 text-amber-900 text-[10px] font-semibold">
                        Stale Position (&gt;10m)
                      </span>
                    )}
                  </>
                ) : (
                  <span className="font-semibold text-amber-900">
                    {geoState === "ACQUIRING" && "Requesting browser location…"}
                    {geoState === "PERMISSION_DENIED" && "Location permission denied — pick a pin on the map or enter coordinates manually."}
                    {geoState === "PERMISSION_REQUIRED" && "Location permission needed for nearest hospital distance (SOS remains active)."}
                    {geoState === "LOCATION_UNAVAILABLE" && "Device GPS unavailable — pick a pin on the map or enter coordinates manually."}
                    {geoState === "LOCATION_AVAILABLE" && "Location recorded."}
                  </span>
                )}
              </div>
              <p className="text-[11px] text-navy-900/65">
                {effectiveTimestamp ? `Captured: ${new Date(effectiveTimestamp).toLocaleTimeString()} · ` : ""}
                {permissionState !== "unknown" ? `Browser Permission: ${permissionState} · ` : ""}
                {latestUpdate?.subject_type === "PATIENT" || latestUpdate?.subject_type === "INCIDENT"
                  ? "Subject recorded as patient/incident position."
                  : "Device coordinates reflect this device's location, not automatically the patient's physical location unless travelling together."}{" "}
                {(workspace.sharing_grants || []).some((g) => g.grant_status === "ACTIVE")
                  ? "Hospital sharing grant is active for emergency review."
                  : "Local coordinates are used only to find hospitals until you notify or share with a hospital."}
              </p>
            </div>

            {canUpdateLocation && !isTerminal && (
              <div className="flex flex-wrap gap-2">
                <button
                  type="button"
                  onClick={() => acquireDeviceLocation(false)}
                  disabled={busyLoc}
                  className="btn-secondary !py-1 !px-2.5 text-xs"
                >
                  {busyLoc
                    ? "Locating…"
                    : geoState === "PERMISSION_DENIED" || geoState === "LOCATION_UNAVAILABLE"
                    ? "Retry Location"
                    : "Use My Location"}
                </button>
                {onTogglePickPin && (
                  <button
                    type="button"
                    onClick={onTogglePickPin}
                    className={`!py-1 !px-2.5 text-xs ${
                      pickingPin ? "btn-primary bg-amber-600 hover:bg-amber-700" : "btn-secondary"
                    }`}
                  >
                    {pickingPin ? "Cancel Map Pin" : "Pick Pin on Map"}
                  </button>
                )}
                <button
                  type="button"
                  onClick={() => setShowManualLoc((v) => !v)}
                  className="btn-secondary !py-1 !px-2.5 text-xs"
                >
                  {showManualLoc ? "Close Manual Entry" : "Set Manual Coordinates"}
                </button>
              </div>
            )}
          </div>

          {pickingPin && (
            <div className="rounded border border-amber-300 bg-amber-50 px-3 py-1.5 text-[11px] font-semibold text-amber-950">
              Map pin selection active — click any location on the map below to set coordinates manually.
            </div>
          )}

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
                <option value="CAREGIVER_DEVICE">Caregiver Device Location</option>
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
