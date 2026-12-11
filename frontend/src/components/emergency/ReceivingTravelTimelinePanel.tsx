import { useEffect, useState } from "react";
import { EmergencyWorkspaceResponse, TravelEstimateResponse, emergencyOrchApi } from "../../lib/api";
import { timeAgo } from "../../lib/format";

interface Props {
  workspace: EmergencyWorkspaceResponse;
}

export default function ReceivingTravelTimelinePanel({ workspace }: Props) {
  const c = workspace.emergency_case;
  const confirmed = workspace.confirmed_receiving_hospital;
  const [travel, setTravel] = useState<TravelEstimateResponse | null>(null);
  const [travelFailed, setTravelFailed] = useState(false);

  useEffect(() => {
    setTravel(null);
    setTravelFailed(false);
    if (!confirmed?.hospital_id) {
      return;
    }
    let active = true;
    emergencyOrchApi
      .getTravelEstimate(c.id, confirmed.hospital_id)
      .then((result) => { if (active) setTravel(result); })
      .catch(() => { if (active) setTravelFailed(true); });
    return () => { active = false; };
  }, [c.id, confirmed?.hospital_id, c.current_lat, c.current_lng]);

  return (
    <div className="space-y-5">
      {/* 1. Confirmed Receiving Hospital Card & Honest Travel Estimate */}
      <div className="grid gap-5 md:grid-cols-2">
        <div className="card p-5 space-y-2 text-xs">
          <h3 className="font-display text-base font-bold text-navy-900">Confirmed Receiving Hospital</h3>
          {confirmed ? (
            <div className="space-y-1.5">
              <span className="pill bg-emerald-100 text-emerald-800 text-[10px] font-bold">
                {confirmed.accepted_referral_reference ? "Hospital accepted" : "Receiving hospital assigned"}
              </span>
              {confirmed.reserved_resource_type && (
                <p className="font-semibold text-emerald-800">Reservation confirmed · {confirmed.reserved_resource_type.replaceAll("_", " ")}</p>
              )}
              <p className="text-base font-bold text-navy-900">{confirmed.name}</p>
              <p className="text-navy-900/75">{confirmed.address || confirmed.city || "Address on file"}</p>
              {(confirmed.emergency_phone || confirmed.phone) && (
                <p className="font-semibold text-teal-800">
                  Emergency Reception Phone: {confirmed.emergency_phone || confirmed.phone}
                </p>
              )}
              {confirmed.encounter_status && (
                <p className="font-semibold text-navy-900">
                  Hospital Encounter Status: <span className="text-teal-700">{confirmed.encounter_status}</span>
                  {confirmed.ward_bed_label ? ` · ${confirmed.ward_bed_label}` : ""}
                </p>
              )}
              {confirmed.assigned_doctor_name && (
                <p className="font-semibold text-navy-900">
                  Assigned Treating Clinician: <span className="text-indigo-800">{confirmed.assigned_doctor_name}</span>
                </p>
              )}
            </div>
          ) : (
            <p className="text-navy-900/60">
              No hospital has accepted this emergency yet. Hospitals listed in discovery have not committed care or beds until acceptance is confirmed.
            </p>
          )}
        </div>

        <div className="card p-5 space-y-2 text-xs">
          <h3 className="font-display text-base font-bold text-navy-900">Travel & Distance Status</h3>
          {!confirmed ? (
            <p className="text-navy-900/60">Select a hospital to check its route and travel estimate.</p>
          ) : travelFailed ? (
            <p className="text-amber-900">Travel estimate unavailable.</p>
          ) : !travel ? (
            <p className="text-navy-900/60">Checking travel calculation availability…</p>
          ) : !travel.available ? (
            <div className="rounded border border-amber-200 bg-amber-50 p-2.5 text-amber-900">
              <strong>Unavailable:</strong> {travel.notice}
            </div>
          ) : (
            <div className="space-y-1.5">
              {travel.distance_type === "ROUTE_DISTANCE" ? (
                <>
                  <p className="text-2xl font-bold text-navy-900">
                    {travel.route_distance_km} km{" "}
                    {travel.eta_minutes != null && <span className="text-base font-normal text-teal-700">(~{travel.eta_minutes} min)</span>}
                  </p>
                  <p className="text-emerald-800 font-semibold">
                    Provider: {travel.routing_provider || travel.eta_source}
                    {travel.calculated_at ? ` · Calculated ${timeAgo(travel.calculated_at)}` : ""}
                  </p>
                </>
              ) : (
                <>
                  <p className="text-2xl font-bold text-navy-900">
                    {travel.straight_line_km} km <span className="text-sm font-semibold text-navy-900/60">(Straight-line)</span>
                  </p>
                  <p className="text-amber-900">
                    {travel.notice}
                    {travel.route_error ? ` (${travel.route_error})` : ""}
                  </p>
                </>
              )}
            </div>
          )}
        </div>
      </div>

      {/* Section G & H: Emergency Progress & Milestones + Expandable Technical Audit Activity */}
      <div className="card p-5 space-y-4 text-xs">
        <h3 className="font-display text-base font-bold text-navy-900">G. Emergency Progress &amp; Milestones</h3>
        <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-5 gap-2">
          {workspace.milestones.map((m) => (
            <div
              key={m.key}
              className={`rounded-lg border p-2.5 text-center ${
                m.done ? "border-emerald-300 bg-emerald-50 text-emerald-900" : "border-navy-900/10 bg-slate-50 text-navy-900/50"
              }`}
            >
              <span className="block text-sm font-bold">{m.done ? "✓" : "○"}</span>
              <span className="font-semibold">{m.label}</span>
            </div>
          ))}
        </div>

        <details className="border-t border-navy-900/10 pt-3">
          <summary className="cursor-pointer font-bold text-navy-900">
            H. Emergency Activity ({workspace.activity_timeline.length})
          </summary>
          <div className="mt-3 space-y-1.5 max-h-56 overflow-y-auto">
            {workspace.activity_timeline.map((ev) => (
              <div key={ev.id} className="flex justify-between gap-3 border-b border-navy-900/5 pb-1">
                <span>
                  <strong className="text-navy-900">{ev.event}:</strong> {ev.detail}
                </span>
                <span className="shrink-0 text-navy-900/45">{timeAgo(ev.created_at)}</span>
              </div>
            ))}
            {!workspace.activity_timeline.length && <p className="text-navy-900/50 italic">No activity logged yet.</p>}
          </div>
        </details>
      </div>
    </div>
  );
}
