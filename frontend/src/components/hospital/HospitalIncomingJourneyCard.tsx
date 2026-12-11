import { useEffect, useRef } from "react";
import L from "leaflet";
import "leaflet/dist/leaflet.css";
import {
  HospitalIncomingJourneyResponse,
  HospitalPrearrivalPacketResponse,
  ReferralItem,
} from "../../lib/api";
import { timeAgo, TYPE_LABEL } from "../../lib/format";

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
  const sc = packet?.current_draft?.structured_content;

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-navy-950/60 p-4 backdrop-blur-sm">
      <div className="card max-h-[88vh] w-full max-w-3xl overflow-y-auto p-5 space-y-3 text-xs shadow-2xl">
        <div className="flex items-start justify-between border-b border-navy-900/10 pb-2.5">
          <div>
            <h3 className="font-display text-base font-bold text-navy-900">
              {packet
                ? `Authorized Pre-Arrival Medical Brief (A–H) — Case #${packet.emergency_case_id}`
                : "Pre-Arrival Medical Brief"}
            </h3>
            {packet && (
              <p className="text-[11px] text-navy-900/60">
                {packet.recipient_hospital_name} ·{" "}
                {packet.is_accepting_hospital ? "Accepting Hospital" : "Candidate Hospital (Consent-Scoped)"}
              </p>
            )}
          </div>
          <button type="button" onClick={onClose} className="btn-secondary text-xs">
            ✕ Close
          </button>
        </div>

        {error ? (
          <div className="rounded border border-rose-200 bg-rose-50 p-3 text-rose-900">{error}</div>
        ) : packet ? (
          <div className="space-y-2.5">
            <div className="rounded border border-amber-300 bg-amber-50 p-2.5 text-[11px] text-amber-950">
              {sc?.disclaimer ||
                "Information-only pre-arrival synthesis scoped by explicit patient/representative consent. AI does not diagnose, treat, or confirm allergies."}
            </div>

            {/* A. Current Reported Incident */}
            <div className="rounded border border-navy-900/10 p-2.5">
              <span className="text-[10px] font-bold uppercase text-teal-800">A. Current Reported Incident</span>
              <p className="mt-0.5 text-navy-900 font-medium">
                {sc?.section_a_current_emergency
                  ? `${sc.section_a_current_emergency.emergency_type || "Emergency"}: ${
                      sc.section_a_current_emergency.initial_symptoms || "No initial symptoms documented"
                    }`
                  : sharedPacket?.emergency_incident?.symptoms || "No AI draft synthesized yet; review incident packet if shared."}
              </p>
            </div>

            {/* B. Relevant Documented Conditions */}
            <div className="rounded border border-navy-900/10 p-2.5 space-y-1">
              <span className="text-[10px] font-bold uppercase text-indigo-800">B. Relevant Documented Conditions</span>
              {(sc?.section_c_longitudinal_history || []).length > 0 ? (
                sc!.section_c_longitudinal_history.map((st, idx) => (
                  <p key={`cond-${idx}`} className="text-navy-900">
                    • <span className="font-semibold">[{st.evidence_status}]</span> {st.statement}
                  </p>
                ))
              ) : (sharedPacket?.conditions?.structured_facts || []).length > 0 ? (
                sharedPacket!.conditions.structured_facts.map((f: any) => (
                  <p key={f.id} className="text-navy-900">
                    • <span className="font-semibold">[{f.clinical_status || "ACTIVE"}]</span> {f.value}
                  </p>
                ))
              ) : (
                <p className="text-navy-900/55">None documented in shared scope.</p>
              )}
            </div>

            {/* C. Significant Historical Medical Events */}
            <div className="rounded border border-navy-900/10 p-2.5 space-y-1">
              <span className="text-[10px] font-bold uppercase text-indigo-800">C. Significant Historical Medical Events</span>
              {(sc?.section_b_previous_emergencies || []).length > 0 ? (
                sc!.section_b_previous_emergencies.map((st, idx) => (
                  <p key={`hist-${idx}`} className="text-navy-900">
                    • <span className="font-semibold">[{st.evidence_status}]</span> {st.statement}
                  </p>
                ))
              ) : (
                <p className="text-navy-900/55">No prior emergencies retrieved in scope.</p>
              )}
            </div>

            {/* D. Reported Allergies and Reactions */}
            <div className="rounded border border-coral-200 bg-coral-50/40 p-2.5 space-y-1">
              <span className="text-[10px] font-bold uppercase text-coral-800">D. Reported Allergies &amp; Reactions</span>
              {(sc?.section_d_medications_and_allergies?.allergies || []).length > 0 ? (
                sc!.section_d_medications_and_allergies.allergies.map((st, idx) => (
                  <p key={`all-${idx}`} className="text-navy-900">
                    • <span className="font-bold">[{st.evidence_status}]</span> {st.statement}
                  </p>
                ))
              ) : (sharedPacket?.allergies?.structured_facts || []).length > 0 ? (
                sharedPacket!.allergies.structured_facts.map((f: any) => (
                  <p key={f.id} className="text-navy-900">
                    • <span className="font-bold">[{f.clinical_status || "REPORTED"}]</span> {f.value}
                  </p>
                ))
              ) : (
                <p className="text-navy-900/55">No known allergies shared or recorded.</p>
              )}
            </div>

            {/* E. Last Documented Medication Information */}
            <div className="rounded border border-navy-900/10 p-2.5 space-y-1">
              <span className="text-[10px] font-bold uppercase text-navy-900/75">E. Last Documented Medication Information</span>
              {(sc?.section_d_medications_and_allergies?.medications || []).length > 0 ? (
                sc!.section_d_medications_and_allergies.medications.map((st, idx) => (
                  <p key={`med-${idx}`} className="text-navy-900">
                    • <span className="font-semibold">[{st.evidence_status}]</span> {st.statement}
                  </p>
                ))
              ) : (sharedPacket?.medications?.active_prescriptions || []).length > 0 ? (
                <>
                  {sharedPacket!.medications.active_prescriptions.map((m: any) => (
                    <p key={`rx-a-${m.id}`} className="text-navy-900">
                      • <strong>[ACTIVE]</strong> {m.medication_name} {m.dosage ? `(${m.dosage})` : ""}
                    </p>
                  ))}
                  {(sharedPacket!.medications.stopped_or_historical_prescriptions || []).map((m: any) => (
                    <p key={`rx-s-${m.id}`} className="text-navy-900/65">
                      • <strong>[STOPPED / HISTORICAL]</strong> {m.medication_name} {m.dosage ? `(${m.dosage})` : ""}
                    </p>
                  ))}
                </>
              ) : (
                <p className="text-navy-900/55">None documented in shared scope.</p>
              )}
            </div>

            {/* F. Functional & Care Requirements */}
            <div className="rounded border border-navy-900/10 p-2.5">
              <span className="text-[10px] font-bold uppercase text-navy-900/75">F. Functional &amp; Care Requirements</span>
              <p className="mt-0.5 text-navy-900">
                {sharedPacket?.patient_identity_contact
                  ? `Blood Group: ${sharedPacket.patient_identity_contact.blood_group || "Not recorded"} · Gender: ${
                      sharedPacket.patient_identity_contact.gender || "Not recorded"
                    }`
                  : "Patient demographic/contact care requirements restricted or not separately noted."}
              </p>
            </div>

            {/* G. Missing or Unconfirmed Information */}
            <div className="rounded border border-amber-200 bg-amber-50/70 p-2.5 space-y-1">
              <span className="text-[10px] font-bold uppercase text-amber-900">G. Missing or Unconfirmed Information</span>
              {(sc?.section_e_missing_and_conflicting || []).length > 0 ? (
                sc!.section_e_missing_and_conflicting.map((g, idx) => (
                  <p key={`gap-${idx}`} className="text-amber-950">
                    • <strong>{g.category}:</strong> {g.detail}
                  </p>
                ))
              ) : (
                <p className="text-amber-900/75">No additional missing-field flags recorded.</p>
              )}
            </div>

            {/* H. Source References (Expandable) */}
            <details className="rounded border border-navy-900/10 p-2.5">
              <summary className="cursor-pointer font-bold text-navy-900">
                H. Source References ({(sc?.section_f_evidence_references || []).length})
              </summary>
              <div className="mt-2 space-y-1 max-h-48 overflow-y-auto">
                {(sc?.section_f_evidence_references || []).map((ref) => (
                  <div key={ref.source_ref_id} className="rounded bg-slate-50 px-2 py-1 border border-navy-900/10">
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
          </div>
        ) : null}
      </div>
    </div>
  );
}
