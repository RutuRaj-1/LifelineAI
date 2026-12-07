import { CaseDetail } from "../lib/api";

export default function EtaCard({ c }: { c: CaseDetail }) {
  const arrived = c.status === "ARRIVED" || c.status === "PATIENT_ARRIVED" || c.status === "HANDOVER_COMPLETED" || c.status === "COMPLETED";

  return (
    <div className="card p-5">
      <div className="flex items-baseline justify-between gap-2">
        <h3 className="font-display text-base font-semibold text-navy-900">Estimated Travel Time</h3>
        {c.hospital && <span className="text-sm text-navy-900/60">to {c.hospital.name}</span>}
      </div>
      {arrived ? (
        <p className="mt-3 text-2xl font-semibold text-teal-700">Arrived (Confirmed)</p>
      ) : c.hospital && c.eta_minutes != null ? (
        <>
          <p className="mt-3 text-4xl font-semibold text-navy-900">
            ~{c.eta_minutes} <span className="text-lg font-normal text-navy-900/50">min est.</span>
          </p>
          <p className="mt-2 text-xs text-navy-900/55">
            Estimated distance-based transit time. Live vehicle GPS telemetry is not connected.
          </p>
        </>
      ) : c.hospital ? (
        <p className="mt-3 text-sm text-navy-900/60">
          Transit ETA unavailable until patient GPS location or route data is provided.
        </p>
      ) : (
        <p className="mt-3 text-sm text-navy-900/60">
          Awaiting receiving hospital referral coordination and explicit acceptance…
        </p>
      )}
    </div>
  );
}
