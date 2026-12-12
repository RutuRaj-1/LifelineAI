import { useEffect, useRef, useState } from "react";
import L from "leaflet";
import "leaflet/dist/leaflet.css";
import {
  HospitalIncomingJourneyItem,
  HospitalIncomingJourneyResponse,
  HospitalPrearrivalPacketResponse,
  ReferralItem,
} from "../../lib/api";
import { timeAgo, TYPE_LABEL } from "../../lib/format";
import AgentExecutionTracePanel from "../AgentExecutionTracePanel";

interface LiveIncomingMapProps {
  hospitalName?: string | null;
  hospitalLat?: number | null;
  hospitalLng?: number | null;
  journeys: HospitalIncomingJourneyItem[];
  selectedCaseId?: number | null;
  loading?: boolean;
  error?: string | null;
  onSelectCase: (caseId: number) => void;
  onRefresh: () => void;
}

export function HospitalLiveIncomingMap({
  hospitalName,
  hospitalLat,
  hospitalLng,
  journeys,
  selectedCaseId,
  loading,
  error,
  onSelectCase,
  onRefresh,
}: LiveIncomingMapProps) {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const mapRef = useRef<L.Map | null>(null);
  const layerRef = useRef<L.LayerGroup | null>(null);

  useEffect(() => {
    if (!containerRef.current || mapRef.current) return;
    const hasHosp = hospitalLat != null && hospitalLng != null;
    const center: [number, number] = hasHosp ? [hospitalLat!, hospitalLng!] : [18.52, 73.85];
    const map = L.map(containerRef.current, { zoomControl: true }).setView(center, hasHosp ? 12 : 5);
    L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", {
      attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>',
      maxZoom: 19,
    }).addTo(map);
    layerRef.current = L.layerGroup().addTo(map);
    mapRef.current = map;
    return () => {
      map.remove();
      mapRef.current = null;
      layerRef.current = null;
    };
  }, [hospitalLat, hospitalLng]);

  useEffect(() => {
    const map = mapRef.current;
    const group = layerRef.current;
    if (!map || !group) return;
    group.clearLayers();

    const bounds: [number, number][] = [];
    if (hospitalLat != null && hospitalLng != null) {
      bounds.push([hospitalLat, hospitalLng]);
      const hIcon = L.divIcon({
        className: "ll-hosp-command-center",
        html: `<div style="background:#0f172a;color:#fff;border:2px solid #14b8a6;border-radius:9999px;width:32px;height:32px;display:flex;align-items:center;justify-content:center;font-weight:700;font-size:14px;box-shadow:0 2px 6px rgba(0,0,0,.35);">★</div>`,
        iconSize: [32, 32],
        iconAnchor: [16, 16],
      });
      const hPopup = document.createElement("div");
      hPopup.innerHTML = `<strong>${hospitalName || "Authenticated Hospital"}</strong><br/><span>Command Centre Location</span>`;
      L.marker([hospitalLat, hospitalLng], { icon: hIcon }).bindPopup(hPopup).addTo(group);
    }

    for (const j of journeys) {
      if (j.location_sharing_status !== "ACTIVE" || j.latest_lat == null || j.latest_lng == null) {
        continue;
      }
      bounds.push([j.latest_lat, j.latest_lng]);
      const isFocused = selectedCaseId === j.emergency_case_id;
      const color = j.is_approaching ? "#dc2626" : isFocused ? "#0d9488" : "#e11d48";
      const pIcon = L.divIcon({
        className: "ll-incoming-patient-marker",
        html: `<div style="background:${color};color:#fff;border:2px solid #fff;border-radius:9999px;width:${isFocused ? 30 : 24}px;height:${isFocused ? 30 : 24}px;display:flex;align-items:center;justify-content:center;font-weight:700;font-size:11px;box-shadow:0 2px 6px rgba(0,0,0,.3);">#${j.emergency_case_id}</div>`,
        iconSize: [isFocused ? 30 : 24, isFocused ? 30 : 24],
        iconAnchor: [isFocused ? 15 : 12, isFocused ? 15 : 12],
      });
      const pop = document.createElement("div");
      const titleEl = document.createElement("strong");
      titleEl.textContent = j.patient_display_name || `Case #${j.emergency_case_id}`;
      const infoEl = document.createElement("div");
      infoEl.textContent = `${j.request_reference || ""} · ${j.journey_state.replaceAll("_", " ")}${
        j.remaining_distance_km != null ? ` · ${j.remaining_distance_km} km` : ""
      }${j.eta_minutes != null ? ` (~${j.eta_minutes} min)` : ""}`;
      const srcEl = document.createElement("div");
      srcEl.textContent = `Source: ${j.location_source || "Unknown"}${j.is_stale ? " (Stale)" : ""}`;
      pop.appendChild(titleEl);
      pop.appendChild(infoEl);
      pop.appendChild(srcEl);

      const marker = L.marker([j.latest_lat, j.latest_lng], { icon: pIcon })
        .bindPopup(pop)
        .addTo(group);
      marker.on("click", () => onSelectCase(j.emergency_case_id));
      if (isFocused) {
        marker.openPopup();
      }

      if (j.accuracy_meters != null && j.accuracy_meters > 0) {
        L.circle([j.latest_lat, j.latest_lng], {
          radius: Math.min(j.accuracy_meters, 2000),
          color,
          weight: 1,
          fillOpacity: 0.1,
        }).addTo(group);
      }

      if (hospitalLat != null && hospitalLng != null) {
        L.polyline(
          [
            [j.latest_lat, j.latest_lng],
            [hospitalLat, hospitalLng],
          ],
          {
            color: isFocused ? "#0d9488" : "#64748b",
            dashArray: "6 6",
            weight: isFocused ? 3.5 : 2,
          }
        ).addTo(group);
      }
    }

    if (selectedCaseId != null) {
      const sel = journeys.find((x) => x.emergency_case_id === selectedCaseId);
      if (sel && sel.location_sharing_status === "ACTIVE" && sel.latest_lat != null && sel.latest_lng != null) {
        if (hospitalLat != null && hospitalLng != null) {
          map.fitBounds(
            [
              [sel.latest_lat, sel.latest_lng],
              [hospitalLat, hospitalLng],
            ],
            { padding: [45, 45], maxZoom: 15 }
          );
          return;
        }
        map.setView([sel.latest_lat, sel.latest_lng], 14);
        return;
      }
    }
    if (bounds.length >= 2) {
      map.fitBounds(bounds, { padding: [40, 40], maxZoom: 14 });
    } else if (bounds.length === 1) {
      map.setView(bounds[0], 13);
    }
  }, [hospitalName, hospitalLat, hospitalLng, journeys, selectedCaseId, onSelectCase]);

  const activeShared = journeys.filter((j) => j.location_sharing_status === "ACTIVE" && j.latest_lat != null);

  return (
    <div className="card p-4 space-y-3 text-xs border border-navy-900/10">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h3 className="font-display text-base font-bold text-navy-900">
            C. Live Incoming Patient Map ({journeys.length} authorized request{journeys.length === 1 ? "" : "s"})
          </h3>
          <p className="text-[11px] text-navy-900/60">
            Centered on {hospitalName || "hospital coordinates"}. Only active incoming requests with permitted location sharing appear on map.
          </p>
        </div>
        <button type="button" onClick={onRefresh} disabled={loading} className="btn-secondary text-xs">
          {loading ? "Refreshing…" : "Refresh Live Map"}
        </button>
      </div>

      {error && (
        <div className="rounded border border-rose-200 bg-rose-50 px-3 py-2 text-rose-900">
          {error}
        </div>
      )}

      {hospitalLat == null || hospitalLng == null ? (
        <div className="rounded border border-amber-200 bg-amber-50 px-3 py-2 text-amber-950">
          Hospital latitude/longitude are not configured yet. Configure coordinates under <strong>Hospital Profile</strong> to center the live map.
        </div>
      ) : null}

      <div
        ref={containerRef}
        className="w-full h-[380px] rounded-xl border border-navy-900/15 overflow-hidden z-0"
        aria-label="Hospital Live Incoming Patient Map"
      />

      {journeys.length > 0 ? (
        <div className="flex flex-wrap gap-2 pt-1">
          {journeys.map((j) => {
            const focused = selectedCaseId === j.emergency_case_id;
            const shared = j.location_sharing_status === "ACTIVE" && j.latest_lat != null;
            return (
              <button
                key={j.emergency_case_id}
                type="button"
                onClick={() => onSelectCase(j.emergency_case_id)}
                className={`rounded-lg border px-2.5 py-1.5 text-left transition ${
                  focused ? "border-teal-700 bg-teal-50 ring-1 ring-teal-600" : "border-navy-900/15 bg-slate-50 hover:bg-slate-100"
                }`}
              >
                <div className="flex items-center gap-1.5 font-semibold text-navy-900">
                  <span>{j.patient_display_name || `Case #${j.emergency_case_id}`}</span>
                  {j.is_approaching && (
                    <span className="pill bg-coral-100 text-coral-900 text-[10px]">Approaching</span>
                  )}
                  {j.is_stale && (
                    <span className="pill bg-amber-100 text-amber-900 text-[10px]">Stale</span>
                  )}
                </div>
                <div className="text-[11px] text-navy-900/65">
                  {j.journey_state.replaceAll("_", " ")} ·{" "}
                  {shared
                    ? `${j.remaining_distance_km ?? "?"} km${j.eta_minutes != null ? ` (~${j.eta_minutes}m)` : ""} · ${
                        j.location_source === "SIMULATED_ACADEMIC" ? "Simulated GPS" : j.location_source || "Device GPS"
                      }`
                    : `Location ${j.location_sharing_status.toLowerCase().replaceAll("_", " ")}`}
                </div>
              </button>
            );
          })}
        </div>
      ) : (
        <p className="text-[11px] text-navy-900/55">
          No active pre-arrival incoming journeys right now ({activeShared.length} sharing coordinates).
        </p>
      )}
    </div>
  );
}

interface BannerProps {
  referrals: ReferralItem[];
  onInspectJourneyMap: (r: ReferralItem) => void;
  onInspectBrief: (r: ReferralItem) => void;
  onOpenInbox: () => void;
}

export function HospitalIncomingBanner({
  referrals,
  onInspectJourneyMap,
  onInspectBrief,
  onOpenInbox,
}: BannerProps) {
  const active = referrals.filter((r) =>
    ["SENT", "REVIEWING", "CLARIFICATION_REQUIRED", "ACCEPTED"].includes(r.status)
  );
  if (active.length === 0) return null;

  return (
    <div className="mb-5 rounded-xl border border-coral-300 bg-coral-50/75 p-4 space-y-3 text-xs">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap items-center gap-2">
          <span className="pill bg-coral-600 text-white font-bold text-[10px]">
            INCOMING EMERGENCY ALERTS ({active.length})
          </span>
          <span className="font-semibold text-navy-900">
            Active pre-arrival coordination &amp; incoming journeys
          </span>
        </div>
        <button
          type="button"
          onClick={onOpenInbox}
          className="text-teal-800 font-bold hover:underline"
        >
          Open Referrals Inbox →
        </button>
      </div>

      <div className="grid gap-2.5 md:grid-cols-2">
        {active.slice(0, 4).map((r) => {
          const p = r.patient_summary;
          const j = r.journey_summary;
          const isPending = ["SENT", "REVIEWING", "CLARIFICATION_REQUIRED"].includes(r.status);
          return (
            <div
              key={r.id}
              className="rounded-lg border border-navy-900/15 bg-white p-3 space-y-2 shadow-sm"
            >
              <div className="flex flex-wrap items-start justify-between gap-2">
                <div>
                  <div className="flex flex-wrap items-center gap-1.5">
                    <span className="font-bold text-sm text-navy-900">
                      {p?.full_name || `Emergency Case #${r.emergency_case_id}`}
                    </span>
                    {p?.age != null && (
                      <span className="pill bg-slate-100 text-slate-700 text-[10px]">
                        Age {p.age}
                      </span>
                    )}
                    <span
                      className={`pill text-[10px] font-bold ${
                        r.status === "ACCEPTED"
                          ? "bg-emerald-100 text-emerald-800"
                          : isPending
                          ? "bg-amber-100 text-amber-900"
                          : "bg-slate-100 text-slate-700"
                      }`}
                    >
                      {r.status}
                    </span>
                    {j?.is_approaching && (
                      <span className="pill bg-coral-100 text-coral-900 border border-coral-300 text-[10px] font-bold">
                        Approaching Destination
                      </span>
                    )}
                  </div>
                  <p className="text-[11px] text-navy-900/65 mt-0.5">
                    Ref {r.request_reference} ·{" "}
                    {TYPE_LABEL[p?.emergency_type || ""] || p?.emergency_type || "Emergency"} ·{" "}
                    {p?.symptoms || "No narrative reported"}
                  </p>
                </div>
              </div>

              <div className="flex flex-wrap items-center gap-3 text-[11px] text-navy-900/75">
                <span>
                  Journey: <strong>{j?.journey_state?.replaceAll("_", " ") || "NOT STARTED"}</strong>
                </span>
                {j?.location_sharing_status === "ACTIVE" ? (
                  <span>
                    {j.remaining_distance_km != null ? `${j.remaining_distance_km} km away` : "Location shared"}
                    {j.eta_minutes != null ? ` · ~${j.eta_minutes} min` : ""}
                    {j.last_location_at ? ` (${timeAgo(j.last_location_at)})` : ""}
                  </span>
                ) : (
                  <span className="text-navy-900/55">Location sharing off / paused</span>
                )}
                <span>
                  Brief: <strong>{p?.sharing_status === "ACTIVE_GRANT" ? "Authorized" : "Restricted"}</strong>
                </span>
                {r.active_reservation_id && (
                  <span className="text-emerald-800 font-semibold">
                    Hold: {r.active_reservation_status || "HELD"}
                  </span>
                )}
              </div>

              <div className="flex flex-wrap gap-2 pt-1">
                <button
                  type="button"
                  onClick={() => onInspectJourneyMap(r)}
                  className="btn-secondary !py-1 !px-2.5 text-[11px]"
                >
                  Incoming Journey Map
                </button>
                <button
                  type="button"
                  onClick={() => onInspectBrief(r)}
                  className="rounded border border-indigo-200 bg-indigo-50 px-2.5 py-1 text-[11px] font-semibold text-indigo-900 hover:bg-indigo-100"
                >
                  Medical Brief (A–H)
                </button>
              </div>
            </div>
          );
        })}
      </div>
    </div>
  );
}

interface JourneyMapModalProps {
  journey: HospitalIncomingJourneyResponse | null;
  loading: boolean;
  error: string | null;
  onRefresh: () => void;
  onClose: () => void;
}

export function HospitalIncomingJourneyMapModal({
  journey,
  loading,
  error,
  onRefresh,
  onClose,
}: JourneyMapModalProps) {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const mapRef = useRef<L.Map | null>(null);
  const layerRef = useRef<L.LayerGroup | null>(null);

  useEffect(() => {
    if (!containerRef.current || mapRef.current) return;
    const center: [number, number] =
      journey?.hospital_lat != null && journey?.hospital_lng != null
        ? [journey.hospital_lat, journey.hospital_lng]
        : [0, 0];
    const map = L.map(containerRef.current, { zoomControl: true }).setView(center, journey?.hospital_lat != null && journey?.hospital_lng != null ? 13 : 2);
    L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", {
      attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>',
      maxZoom: 19,
    }).addTo(map);
    layerRef.current = L.layerGroup().addTo(map);
    mapRef.current = map;
    return () => {
      map.remove();
      mapRef.current = null;
      layerRef.current = null;
    };
  }, [journey?.emergency_case_id]);

  useEffect(() => {
    const map = mapRef.current;
    const group = layerRef.current;
    if (!map || !group || !journey) return;
    group.clearLayers();

    const bounds: [number, number][] = [];
    if (journey.hospital_lat != null && journey.hospital_lng != null) {
      bounds.push([journey.hospital_lat, journey.hospital_lng]);
      const hIcon = L.divIcon({
        className: "ll-hosp-dest",
        html: `<div style="background:#0f172a;color:#fff;border:2px solid #14b8a6;border-radius:9999px;width:30px;height:30px;display:flex;align-items:center;justify-content:center;font-weight:700;font-size:13px;">★</div>`,
        iconSize: [30, 30],
        iconAnchor: [15, 15],
      });
      const hospitalLabel = document.createElement("strong");
      hospitalLabel.textContent = journey.hospital_name || "Receiving hospital";
      L.marker([journey.hospital_lat, journey.hospital_lng], { icon: hIcon })
        .bindPopup(hospitalLabel)
        .addTo(group);
    }

    if (
      journey.location_sharing_status === "ACTIVE" &&
      journey.latest_lat != null &&
      journey.latest_lng != null
    ) {
      bounds.push([journey.latest_lat, journey.latest_lng]);
      const pIcon = L.divIcon({
        className: "ll-incoming-device",
        html: `<div style="background:#e11d48;color:#fff;border:2px solid #fff;border-radius:9999px;width:24px;height:24px;display:flex;align-items:center;justify-content:center;font-weight:700;font-size:11px;">●</div>`,
        iconSize: [24, 24],
        iconAnchor: [12, 12],
      });
      const deviceLabel = document.createElement("span");
      deviceLabel.textContent = `Incoming device · ${journey.location_source || "Source unavailable"}`;
      L.marker([journey.latest_lat, journey.latest_lng], { icon: pIcon })
        .bindPopup(deviceLabel)
        .addTo(group);

      if (journey.accuracy_meters != null && journey.accuracy_meters > 0) {
        L.circle([journey.latest_lat, journey.latest_lng], {
          radius: Math.min(journey.accuracy_meters, 2000),
          color: "#e11d48",
          weight: 1,
          fillOpacity: 0.12,
        }).addTo(group);
      }

      if (journey.hospital_lat != null && journey.hospital_lng != null) {
        L.polyline(
          [
            [journey.latest_lat, journey.latest_lng],
            [journey.hospital_lat, journey.hospital_lng],
          ],
          { color: "#0d9488", dashArray: "6 6", weight: 3 }
        ).addTo(group);
      }
    }

    if (bounds.length === 2) {
      map.fitBounds(bounds, { padding: [36, 36], maxZoom: 15 });
    } else if (bounds.length === 1) {
      map.setView(bounds[0], 14);
    }
  }, [journey]);

  return (
    <div>
      <div className="card w-full bg-white p-5 space-y-4 text-xs">
        <div className="flex flex-wrap items-start justify-between gap-2 border-b border-navy-900/10 pb-3">
          <div>
            <h3 className="font-display text-base font-bold text-navy-900">
              Incoming Patient Journey Map {journey ? `— Case #${journey.emergency_case_id}` : ""}
            </h3>
            <p className="text-[11px] text-navy-900/60">
              Scoped strictly to this hospital&apos;s authorized incoming request. Does not confirm physical arrival.
            </p>
          </div>
          <div className="flex gap-2">
            <button type="button" onClick={onRefresh} disabled={loading} className="btn-secondary text-xs">
              {loading ? "Refreshing…" : "Refresh"}
            </button>
            <button type="button" onClick={onClose} className="btn-secondary text-xs">
              ✕ Close
            </button>
          </div>
        </div>

        {error && <div className="rounded border border-rose-200 bg-rose-50 p-3 text-rose-900">{error}</div>}

        {journey && (
          <>
            {journey.is_approaching && (
              <div className="rounded-lg border border-amber-300 bg-amber-50 px-3 py-2 font-bold text-amber-950">
                Patient Approaching Destination — Reception confirmation &amp; bed allocation still require authorized staff action.
              </div>
            )}

            {journey.location_sharing_status !== "ACTIVE" && (
              <div className="rounded-lg border border-slate-200 bg-slate-50 px-3 py-2 text-navy-900/80">
                Live location sharing is currently <strong>{journey.location_sharing_status}</strong> (paused, revoked, or not authorized). New device coordinates are withheld.
              </div>
            )}

            <div className="grid gap-2 sm:grid-cols-4 rounded-lg bg-slate-50 p-3 border border-navy-900/10">
              <div>
                <span className="text-navy-900/55 block">Journey State</span>
                <strong className="text-navy-900">
                  {journey.journey_state.replaceAll("_", " ")}
                  {journey.is_stale ? " (Stale >30s)" : ""}
                </strong>
              </div>
              <div>
                <span className="text-navy-900/55 block">Request / Hold</span>
                <strong className="text-navy-900">
                  {journey.request_status || "—"} / {journey.reservation_status || "None"}
                </strong>
              </div>
              <div>
                <span className="text-navy-900/55 block">Distance &amp; ETA</span>
                <strong className="text-navy-900">
                  {journey.location_sharing_status === "ACTIVE" && journey.remaining_distance_km != null
                    ? `${journey.remaining_distance_km} km${journey.eta_minutes != null ? ` (~${journey.eta_minutes}m)` : ""}`
                    : "Not shared"}
                </strong>
              </div>
              <div>
                <span className="text-navy-900/55 block">Accuracy &amp; Last Ping</span>
                <strong className="text-navy-900">
                  {journey.location_sharing_status === "ACTIVE" && journey.last_location_at
                    ? `${timeAgo(journey.last_location_at)}${journey.accuracy_meters ? ` (±${Math.round(journey.accuracy_meters)}m)` : ""}`
                    : "Withheld"}
                </strong>
              </div>
            </div>

            <div
              ref={containerRef}
              className="w-full h-[380px] rounded-xl border border-navy-900/15 overflow-hidden z-0"
              aria-label="Hospital incoming journey map"
            />
            <p className="text-navy-900/60">The dashed line shows straight-line direction. Road distance and ETA, when available, come from routing.</p>
          </>
        )}
      </div>
    </div>
  );
}

interface MedicalBriefModalProps {
  packet: HospitalPrearrivalPacketResponse | null;
  sharedPacket?: Record<string, any> | null;
  error: string | null;
  onClose: () => void;
}

export function HospitalMedicalBriefModal({
  packet,
  sharedPacket,
  error,
  onClose,
}: MedicalBriefModalProps) {
  const [viewMode, setViewMode] = useState<"quick" | "detailed">("quick");
  const sc = packet?.current_draft?.structured_content;
  const hds = sc?.hospital_detailed_summary;
  const meta = sc?.generation_metadata;

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-navy-950/60 p-4 backdrop-blur-sm">
      <div className="card max-h-[90vh] w-full max-w-4xl overflow-y-auto p-5 space-y-3 text-xs shadow-2xl">
        <div className="flex flex-wrap items-start justify-between gap-2 border-b border-navy-900/10 pb-2.5">
          <div>
            <h3 className="font-display text-base font-bold text-navy-900">
              {packet
                ? `Authorized Medical Intelligence Brief — Case #${packet.emergency_case_id}`
                : "Pre-Arrival Medical Brief"}
            </h3>
            {packet && (
              <p className="text-[11px] text-navy-900/60">
                {packet.recipient_hospital_name} ·{" "}
                {packet.is_accepting_hospital ? "Accepting Hospital" : "Candidate Hospital (Consent-Scoped)"}
                {sc?.summary_mode ? ` · Mode: ${sc.summary_mode}` : ""}
              </p>
            )}
          </div>
          <div className="flex items-center gap-2">
            <div className="inline-flex rounded-lg border border-navy-900/15 bg-slate-100 p-0.5">
              <button
                type="button"
                onClick={() => setViewMode("quick")}
                className={`rounded-md px-2.5 py-1 text-[11px] font-semibold transition ${
                  viewMode === "quick" ? "bg-teal-700 text-white shadow-sm" : "text-navy-900/70"
                }`}
              >
                Quick Medical Brief
              </button>
              <button
                type="button"
                onClick={() => setViewMode("detailed")}
                className={`rounded-md px-2.5 py-1 text-[11px] font-semibold transition ${
                  viewMode === "detailed" ? "bg-teal-700 text-white shadow-sm" : "text-navy-900/70"
                }`}
              >
                Detailed Case Analysis (A–K)
              </button>
            </div>
            <button type="button" onClick={onClose} className="btn-secondary text-xs">
              ✕ Close
            </button>
          </div>
        </div>

        {error ? (
          <div className="rounded border border-rose-200 bg-rose-50 p-3 text-rose-900">{error}</div>
        ) : packet ? (
          <div className="space-y-3">
            <div className="rounded border border-amber-300 bg-amber-50 p-2.5 text-[11px] text-amber-950">
              {sc?.disclaimer ||
                "Information-only medical synthesis based on available authorized records. AI does not diagnose, prescribe, or assign hospital resources."}
            </div>

            {viewMode === "quick" ? (
              <div className="space-y-2.5">
                {/* Profile Overview & Current Incident */}
                <div className="grid gap-2.5 md:grid-cols-2">
                  <div className="rounded-lg border border-blue-200 bg-blue-50/40 p-3 space-y-1">
                    <span className="text-[10px] font-bold uppercase text-blue-900">Patient Overview</span>
                    <p className="text-navy-900">
                      {hds?.A_patient_profile_overview ||
                        (sharedPacket?.patient_identity_contact
                          ? `Blood Group: ${sharedPacket.patient_identity_contact.blood_group || "Not recorded"} · Gender: ${sharedPacket.patient_identity_contact.gender || "Not recorded"}`
                          : "Authorized overview compiled from shared records.")}
                    </p>
                  </div>
                  <div className="rounded-lg border border-navy-900/15 bg-slate-50 p-3 space-y-1">
                    <span className="text-[10px] font-bold uppercase text-navy-900">Reported Current Incident</span>
                    <p className="font-medium text-navy-900">
                      {hds?.B_current_reported_incident?.reported_symptoms ||
                        (sc?.section_a_current_emergency
                          ? `${sc.section_a_current_emergency.emergency_type || "Emergency"}: ${
                              sc.section_a_current_emergency.initial_symptoms || "No initial symptoms documented"
                            }`
                          : sharedPacket?.emergency_incident?.symptoms || "No symptom narrative reported.")}
                    </p>
                  </div>
                </div>

                {/* Red-toned: Allergies & Reactions */}
                <div className="rounded-lg border border-rose-300 bg-rose-50/60 p-3 space-y-1">
                  <span className="text-[10px] font-bold uppercase text-rose-900">
                    Reported Allergies &amp; Suspected Reactions
                  </span>
                  {(hds?.E_reported_allergies_and_reactions || sc?.section_d_medications_and_allergies?.allergies || []).length > 0 ? (
                    (hds?.E_reported_allergies_and_reactions || sc?.section_d_medications_and_allergies?.allergies || []).map((st, idx) => (
                      <p key={`q-all-${idx}`} className="text-rose-950">
                        • <span className="font-bold">[{st.evidence_status}]</span> {st.statement}
                      </p>
                    ))
                  ) : (
                    <p className="text-rose-900/75">No documented allergies in authorized scope (absence does not exclude allergy).</p>
                  )}
                </div>

                {/* Blue-toned: Documented Conditions */}
                <div className="rounded-lg border border-blue-300 bg-blue-50/50 p-3 space-y-1">
                  <span className="text-[10px] font-bold uppercase text-blue-900">
                    Documented Conditions &amp; Medical History
                  </span>
                  {(hds?.C_detailed_documented_medical_history || sc?.section_c_longitudinal_history || []).slice(0, 6).map((st, idx) => (
                    <p key={`q-cond-${idx}`} className="text-navy-900">
                      • <span className="font-semibold">[{st.evidence_status}]</span> {st.statement}
                    </p>
                  ))}
                  {!(hds?.C_detailed_documented_medical_history || sc?.section_c_longitudinal_history || []).length && (
                    <p className="text-blue-900/70">None documented in shared scope.</p>
                  )}
                </div>

                {/* Teal-toned: Medication Information */}
                <div className="rounded-lg border border-teal-300 bg-teal-50/50 p-3 space-y-1">
                  <span className="text-[10px] font-bold uppercase text-teal-900">
                    Medication Information (Active, Stopped &amp; PRN)
                  </span>
                  {(sc?.section_d_medications_and_allergies?.medications || []).map((st, idx) => (
                    <p key={`q-med-${idx}`} className="text-teal-950">
                      • <span className="font-semibold">[{st.evidence_status}]</span> {st.statement}
                    </p>
                  ))}
                  {(sc?.section_d_medications_and_allergies?.reconciled_medications || []).map((st, idx) => (
                    <p key={`q-rmed-${idx}`} className="text-teal-950">
                      • <span className="font-semibold">[RECONCILED]</span> {st.statement}
                    </p>
                  ))}
                  {!(sc?.section_d_medications_and_allergies?.medications || []).length &&
                    !(sc?.section_d_medications_and_allergies?.reconciled_medications || []).length && (
                      <p className="text-teal-900/70">No medication records shared.</p>
                    )}
                </div>

                {/* Amber-toned: Functional Limitations & Missing Information */}
                <div className="rounded-lg border border-amber-300 bg-amber-50/60 p-3 space-y-1">
                  <span className="text-[10px] font-bold uppercase text-amber-950">
                    Functional Requirements &amp; Missing / Unconfirmed Info
                  </span>
                  {(hds?.G_functional_and_care_requirements || []).map((st, idx) => (
                    <p key={`q-fn-${idx}`} className="text-amber-950">
                      • <span className="font-semibold">[CARE NEED]</span> {st.statement}
                    </p>
                  ))}
                  {(hds?.J_missing_and_conflicting_information || sc?.section_e_missing_and_conflicting || []).slice(0, 5).map((g, idx) => (
                    <p key={`q-gap-${idx}`} className="text-amber-950">
                      • <strong>{g.category}:</strong> {g.detail}
                    </p>
                  ))}
                </div>
              </div>
            ) : (
              <div className="space-y-2.5">
                {/* A. Patient Profile Overview */}
                <div className="rounded-lg border border-blue-200 bg-blue-50/35 p-3 space-y-1">
                  <span className="text-[10px] font-bold uppercase text-blue-900">A. Patient Profile Overview</span>
                  <p className="text-navy-900 leading-relaxed">
                    {hds?.A_patient_profile_overview || "Overview compiled from authorized patient evidence."}
                  </p>
                </div>

                {/* B. Current Reported Incident */}
                <div className="rounded-lg border border-navy-900/15 bg-slate-50 p-3 space-y-1">
                  <span className="text-[10px] font-bold uppercase text-navy-900">B. Current Reported Incident</span>
                  <p className="font-medium text-navy-900">
                    {hds?.B_current_reported_incident?.reported_symptoms ||
                      sc?.section_a_current_emergency?.initial_symptoms ||
                      "No incident narrative has been reported."}
                  </p>
                  {hds?.B_current_reported_incident?.historical_separation_note && (
                    <p className="text-[11px] text-navy-900/65">
                      {hds.B_current_reported_incident.historical_separation_note}
                    </p>
                  )}
                </div>

                {/* C. Detailed Documented Medical History (Blue-toned) */}
                <div className="rounded-lg border border-blue-300 bg-blue-50/50 p-3 space-y-1">
                  <span className="text-[10px] font-bold uppercase text-blue-900">
                    C. Detailed Documented Medical History
                  </span>
                  {(hds?.C_detailed_documented_medical_history || sc?.section_c_longitudinal_history || []).map((st, idx) => (
                    <p key={`d-hist-${idx}`} className="text-navy-900">
                      • <span className="font-semibold">[{st.evidence_status}{st.source_date ? ` · ${st.source_date}` : ""}]</span>{" "}
                      {st.statement}{" "}
                      <span className="font-mono text-[10px] text-blue-800">({st.source_ref_ids.join(", ")})</span>
                    </p>
                  ))}
                  {!(hds?.C_detailed_documented_medical_history || sc?.section_c_longitudinal_history || []).length && (
                    <p className="text-blue-900/70">No chronic or historical conditions retrieved in authorized scope.</p>
                  )}
                </div>

                {/* D. Significant Medical Events (Blue-toned) */}
                <div className="rounded-lg border border-blue-200 bg-blue-50/35 p-3 space-y-1">
                  <span className="text-[10px] font-bold uppercase text-blue-900">D. Significant Medical Events</span>
                  {(hds?.D_significant_medical_events || sc?.section_b_previous_emergencies || []).map((st, idx) => (
                    <p key={`d-evt-${idx}`} className="text-navy-900">
                      • <span className="font-semibold">[{st.evidence_status}{st.source_date ? ` · ${st.source_date}` : ""}]</span>{" "}
                      {st.statement}{" "}
                      <span className="font-mono text-[10px] text-blue-800">({st.source_ref_ids.join(", ")})</span>
                    </p>
                  ))}
                  {!(hds?.D_significant_medical_events || sc?.section_b_previous_emergencies || []).length && (
                    <p className="text-blue-900/70">No significant hospitalizations or acute events documented in scope.</p>
                  )}
                </div>

                {/* E. Reported Allergies & Suspected Reactions (Red-toned) */}
                <div className="rounded-lg border border-rose-300 bg-rose-50/60 p-3 space-y-1">
                  <span className="text-[10px] font-bold uppercase text-rose-900">
                    E. Reported Allergies &amp; Suspected Reactions
                  </span>
                  {(hds?.E_reported_allergies_and_reactions || sc?.section_d_medications_and_allergies?.allergies || []).map((st, idx) => (
                    <p key={`d-all-${idx}`} className="text-rose-950">
                      • <span className="font-bold">[{st.evidence_status}]</span> {st.statement}{" "}
                      <span className="font-mono text-[10px] text-rose-800">({st.source_ref_ids.join(", ")})</span>
                    </p>
                  ))}
                  {!(hds?.E_reported_allergies_and_reactions || sc?.section_d_medications_and_allergies?.allergies || []).length && (
                    <p className="text-rose-900/75">No documented allergies or suspected drug reactions in authorized scope.</p>
                  )}
                </div>

                {/* F. Medication Information (Teal-toned) */}
                <div className="rounded-lg border border-teal-300 bg-teal-50/55 p-3 space-y-2">
                  <span className="text-[10px] font-bold uppercase text-teal-900">F. Medication Information</span>
                  {hds?.F_medication_information ? (
                    <div className="space-y-1.5">
                      <div>
                        <strong className="text-teal-900">Active Medications:</strong>
                        {(hds.F_medication_information.active || []).length > 0 ? (
                          hds.F_medication_information.active!.map((m, idx) => (
                            <p key={`fa-${idx}`}>• {m.statement} <span className="font-mono text-[10px]">({m.source_ref_ids.join(", ")})</span></p>
                          ))
                        ) : (
                          <p className="text-teal-900/70">None documented as active.</p>
                        )}
                      </div>
                      <div>
                        <strong className="text-teal-900">PRN (As Needed):</strong>
                        {(hds.F_medication_information.prn || []).length > 0 ? (
                          hds.F_medication_information.prn!.map((m, idx) => (
                            <p key={`fp-${idx}`}>• {m.statement} <span className="font-mono text-[10px]">({m.source_ref_ids.join(", ")})</span></p>
                          ))
                        ) : (
                          <p className="text-teal-900/70">None recorded.</p>
                        )}
                      </div>
                      <div>
                        <strong className="text-teal-900">Historical / Stopped Medications:</strong>
                        {(hds.F_medication_information.historical_or_stopped || []).length > 0 ? (
                          hds.F_medication_information.historical_or_stopped!.map((m, idx) => (
                            <p key={`fs-${idx}`} className="text-navy-900/75">
                              • {m.statement} <span className="font-mono text-[10px]">({m.source_ref_ids.join(", ")})</span>
                            </p>
                          ))
                        ) : (
                          <p className="text-teal-900/70">None recorded.</p>
                        )}
                      </div>
                    </div>
                  ) : (
                    (sc?.section_d_medications_and_allergies?.medications || []).map((st, idx) => (
                      <p key={`fm-${idx}`}>• [{st.evidence_status}] {st.statement}</p>
                    ))
                  )}
                </div>

                {/* G & H & J (Amber-toned: Functional, Investigations, Missing Info) */}
                <div className="rounded-lg border border-amber-300 bg-amber-50/60 p-3 space-y-2">
                  <div>
                    <span className="text-[10px] font-bold uppercase text-amber-950">G. Functional &amp; Care Requirements</span>
                    {(hds?.G_functional_and_care_requirements || []).length > 0 ? (
                      hds!.G_functional_and_care_requirements!.map((st, idx) => (
                        <p key={`dg-${idx}`} className="text-amber-950">
                          • {st.statement} <span className="font-mono text-[10px]">({st.source_ref_ids.join(", ")})</span>
                        </p>
                      ))
                    ) : (
                      <p className="text-amber-900/75">No explicit mobility or care assistance items separately documented.</p>
                    )}
                  </div>
                  <div>
                    <span className="text-[10px] font-bold uppercase text-amber-950">H. Relevant Investigation Findings</span>
                    {(hds?.H_relevant_investigation_findings || []).length > 0 ? (
                      hds!.H_relevant_investigation_findings!.map((st, idx) => (
                        <p key={`dh-${idx}`} className="text-amber-950">
                          • {st.statement} <span className="font-mono text-[10px]">({st.source_ref_ids.join(", ")})</span>
                        </p>
                      ))
                    ) : (
                      <p className="text-amber-900/75">No dated investigation/lab findings extracted in authorized scope.</p>
                    )}
                  </div>
                  <div>
                    <span className="text-[10px] font-bold uppercase text-amber-950">I. Previous Approved Healthcare Outcomes</span>
                    {(hds?.I_previous_approved_outcomes || sc?.section_b_previous_emergencies || []).length > 0 ? (
                      (hds?.I_previous_approved_outcomes || sc?.section_b_previous_emergencies || []).map((st, idx) => (
                        <p key={`di-${idx}`} className="text-amber-950">• {st.statement}</p>
                      ))
                    ) : (
                      <p className="text-amber-900/75">No prior approved hospital emergency outcomes recorded.</p>
                    )}
                  </div>
                  <div>
                    <span className="text-[10px] font-bold uppercase text-amber-950">J. Missing &amp; Conflicting Information</span>
                    {(hds?.J_missing_and_conflicting_information || sc?.section_e_missing_and_conflicting || []).map((g, idx) => (
                      <p key={`dj-${idx}`} className="text-amber-950">
                        • <strong>{g.category}:</strong> {g.detail}
                      </p>
                    ))}
                  </div>
                </div>
              </div>
            )}

            {/* K. Supporting Evidence (Expandable) */}
            <details className="rounded border border-navy-900/15 p-3">
              <summary className="cursor-pointer font-bold text-navy-900">
                K. Supporting Evidence ({(sc?.section_f_evidence_references || []).length} source reference
                {(sc?.section_f_evidence_references || []).length === 1 ? "" : "s"})
              </summary>
              <div className="mt-2 space-y-1.5 max-h-48 overflow-y-auto">
                {(sc?.section_f_evidence_references || []).map((ref) => (
                  <div key={ref.source_ref_id} className="rounded bg-slate-50 px-2.5 py-1.5 border border-navy-900/10">
                    <span className="font-mono font-bold">{ref.source_ref_id}</span> · {ref.title} (
                    {ref.source_date || "Undated"} · {ref.verification_category})
                    {ref.excerpt && <p className="text-[11px] text-navy-900/70 mt-0.5">{ref.excerpt}</p>}
                  </div>
                ))}
                {(sc?.section_f_evidence_references || []).length === 0 && (
                  <p className="text-navy-900/55">No external evidence citations attached to this draft.</p>
                )}
              </div>
            </details>

            {/* Expandable Generation Provenance */}
            <details className="rounded border border-navy-900/15 bg-slate-50 p-3">
              <summary className="cursor-pointer font-bold text-navy-900">
                Generation Provenance &amp; Validation Metadata
              </summary>
              <div className="mt-2 grid gap-2 sm:grid-cols-3 text-[11px] text-navy-900/80">
                <div><strong>Model:</strong> {meta?.model || "Deterministic"}</div>
                <div><strong>Generation Mode:</strong> {packet.current_draft?.generation_mode || meta?.generation_mode || "—"}</div>
                <div><strong>Summary Version:</strong> v{packet.current_draft?.version ?? "—"}</div>
                <div><strong>Generated At:</strong> {packet.current_draft?.created_at ? new Date(packet.current_draft.created_at).toLocaleString() : "—"}</div>
                <div><strong>Retrieved Reports:</strong> {meta?.retrieved_report_count ?? "—"}</div>
                <div><strong>Retrieved Sources:</strong> {meta?.retrieved_source_count ?? (sc?.section_f_evidence_references || []).length}</div>
                {meta?.prompt_source_count != null && <div><strong>Sources Sent to Model:</strong> {meta.prompt_source_count}</div>}
                {meta?.accepted_generated_statements != null && <div><strong>Accepted Model Excerpts:</strong> {meta.accepted_generated_statements}</div>}
                {meta?.rejected_generated_statements != null && <div><strong>Rejected Model Statements:</strong> {meta.rejected_generated_statements}</div>}
                <div><strong>Validation Status:</strong> {packet.current_draft?.validation_status || "—"}</div>
                <div><strong>Latency:</strong> {meta?.latency_ms != null ? `${meta.latency_ms} ms` : "—"}</div>
                <div><strong>Review Status:</strong> {meta?.review_status || "REQUIRES_CLINICIAN_REVIEW"}</div>
                {meta?.truncated != null && <div><strong>Output Truncated:</strong> {meta.truncated ? "Yes" : "No"}</div>}
              </div>
            </details>

            {packet.six_agent_activity && packet.six_agent_activity.length > 0 && (
              <AgentExecutionTracePanel
                agents={packet.six_agent_activity}
                latestTask={packet.latest_task}
                defaultExpanded={false}
                title="Six-Agent AI Execution Trace"
              />
            )}
          </div>
        ) : null}
      </div>
    </div>
  );
}
