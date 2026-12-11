import { useEffect, useState } from "react";
import {
  ApiError,
  DiscoveredHospitalItem,
  EmergencyHospitalDiscoveryResponse,
  EmergencyWorkspaceResponse,
  ReferralItem,
  TravelEstimateResponse,
  emergencyOrchApi,
} from "../../lib/api";
import { timeAgo } from "../../lib/format";
import Banner from "../Banner";

export const EMERGENCY_SHARE_CATEGORIES = [
  { key: "PATIENT_IDENTITY_CONTACT", label: "Identity & Emergency Contact" },
  { key: "EMERGENCY_INCIDENT", label: "Current Incident & Updates" },
  { key: "ALLERGIES", label: "Known Allergies" },
  { key: "CONDITIONS", label: "Medical Conditions" },
  { key: "MEDICATIONS", label: "Active Medications" },
  { key: "EMERGENCY_AUDIO", label: "Voice Recordings" },
];

const OPERATIONAL_STATUSES = new Set(["FUNCTIONAL", "ACTIVE", "LIMITED"]);

interface SharingProps {
  workspace: EmergencyWorkspaceResponse;
  approvedCats: string[];
  onApprovedCatsChange: (updater: (prev: string[]) => string[]) => void;
  approvedReportIds: number[];
  onApprovedReportIdsChange: (updater: (prev: number[]) => number[]) => void;
  onRefresh: () => void;
}

export function EmergencySharingSettingsCard({
  workspace,
  approvedCats,
  onApprovedCatsChange,
  approvedReportIds,
  onApprovedReportIdsChange,
  onRefresh,
}: SharingProps) {
  const c = workspace.emergency_case;
  const ctx = workspace.patient_context;
  const scopes = new Set(ctx.granted_scopes || []);
  const canShare = scopes.has("EMERGENCY_INFORMATION_SHARE");
  const activeGrants = (workspace.sharing_grants || []).filter((g) => g.grant_status === "ACTIVE");

  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [okMsg, setOkMsg] = useState<string | null>(null);

  async function handleRevokeGrant(grantId: number) {
    setBusy(true);
    setError(null);
    setOkMsg(null);
    try {
      await emergencyOrchApi.revokeInformationSharing(c.id, grantId, "Revoked from Patient Emergency Workspace");
      setOkMsg("Hospital information sharing grant revoked.");
      onRefresh();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to revoke sharing grant");
    } finally {
      setBusy(false);
    }
  }

  return (
    <details className="card p-4 space-y-3 text-xs">
      <summary className="cursor-pointer font-semibold text-navy-900">
        Emergency Information-Sharing Settings ({activeGrants.length} active grant{activeGrants.length === 1 ? "" : "s"})
      </summary>
      <p className="text-navy-900/65">
        Only explicitly approved categories and selected records are visible to recipient hospitals. You may revoke sharing anytime.
      </p>
      {error && <Banner>{error}</Banner>}
      {okMsg && (
        <div className="rounded-lg border border-emerald-200 bg-emerald-50 px-3 py-2 text-xs text-emerald-900">
          {okMsg}
        </div>
      )}

      {canShare ? (
        <div className="space-y-3">
          <div className="flex flex-wrap gap-2">
            {EMERGENCY_SHARE_CATEGORIES.map((cat) => (
              <label key={cat.key} className="flex items-center gap-1.5 rounded border border-navy-900/15 bg-slate-50 px-2.5 py-1">
                <input
                  type="checkbox"
                  checked={approvedCats.includes(cat.key)}
                  onChange={() =>
                    onApprovedCatsChange((prev) =>
                      prev.includes(cat.key) ? prev.filter((x) => x !== cat.key) : [...prev, cat.key]
                    )
                  }
                />
                <span>{cat.label}</span>
              </label>
            ))}
          </div>
          {ctx.reports.length > 0 && (
            <div className="space-y-1">
              <span className="font-bold text-navy-900/70 block">Optional Specific Health Reports to Share:</span>
              <div className="flex flex-wrap gap-2">
                {ctx.reports.map((rep) => (
                  <label key={rep.id} className="flex items-center gap-1.5 rounded border border-navy-900/10 px-2 py-1">
                    <input
                      type="checkbox"
                      checked={approvedReportIds.includes(rep.id)}
                      onChange={() =>
                        onApprovedReportIdsChange((prev) =>
                          prev.includes(rep.id) ? prev.filter((x) => x !== rep.id) : [...prev, rep.id]
                        )
                      }
                    />
                    <span>
                      {rep.title} ({rep.report_type})
                    </span>
                  </label>
                ))}
              </div>
            </div>
          )}
        </div>
      ) : (
        <div className="rounded border border-amber-200 bg-amber-50 p-2.5 text-amber-900">
          Information sharing requires explicit <strong>EMERGENCY_INFORMATION_SHARE</strong> caregiver permission.
        </div>
      )}

      {activeGrants.length > 0 && (
        <div className="space-y-1.5 pt-2 border-t border-navy-900/10">
          <span className="font-bold text-navy-900/75 block">Active Hospital Sharing Grants</span>
          {activeGrants.map((g) => (
            <div
              key={g.id}
              className="flex flex-wrap items-center justify-between gap-2 rounded border border-emerald-200 bg-emerald-50/50 p-2"
            >
              <span>
                <strong>{g.recipient_hospital_name || `Hospital #${g.recipient_hospital_id}`}</strong> · Categories:{" "}
                {g.approved_categories.join(", ")}
              </span>
              {canShare && (
                <button
                  type="button"
                  onClick={() => handleRevokeGrant(g.id)}
                  disabled={busy}
                  className="text-coral-700 font-semibold hover:underline"
                >
                  Revoke Sharing
                </button>
              )}
            </div>
          ))}
        </div>
      )}
    </details>
  );
}

interface Props {
  workspace: EmergencyWorkspaceResponse;
  onRefresh: () => void;
  discovery: EmergencyHospitalDiscoveryResponse | null;
  loadingHosp: boolean;
  discoveryError?: string | null;
  radiusKm: number | null;
  onRadiusChange: (r: number | null) => void;
  cityFilter: string;
  onCityFilterChange: (v: string) => void;
  capabilityFilter: string;
  onCapabilityFilterChange: (v: string) => void;
  onRefreshDiscovery: () => void;
  selectedHospitalId: number | null;
  onSelectHospital: (hid: number) => void;
  highlightedHospitalId?: number | null;
  travel: TravelEstimateResponse | null;
  travelFailed: boolean;
  onOpenManualLocation?: () => void;
  onTogglePickPin?: () => void;
  approvedCats: string[];
  approvedReportIds: number[];
}

export default function HospitalCoordinationPanel({
  workspace,
  onRefresh,
  discovery,
  loadingHosp,
  discoveryError,
  radiusKm,
  onRadiusChange,
  cityFilter,
  onCityFilterChange,
  capabilityFilter,
  onCapabilityFilterChange,
  onRefreshDiscovery,
  selectedHospitalId,
  onSelectHospital,
  highlightedHospitalId,
  travel,
  travelFailed,
  onOpenManualLocation,
  onTogglePickPin,
  approvedCats,
  approvedReportIds,
}: Props) {
  const c = workspace.emergency_case;
  const ctx = workspace.patient_context;
  const scopes = new Set(ctx.granted_scopes || []);
  const canShare = scopes.has("EMERGENCY_INFORMATION_SHARE");
  const canTrigger = scopes.has("EMERGENCY_TRIGGER");

  const [notifiedRequest, setNotifiedRequest] = useState<ReferralItem>();
  const [requestType, setRequestType] = useState("GENERAL_EMERGENCY");
  const [requestNotes, setRequestNotes] = useState("");
  const [shareOnSubmit, setShareOnSubmit] = useState(false);
  const [shareJourneyLocation, setShareJourneyLocation] = useState(true);
  const [confirmSwitch, setConfirmSwitch] = useState(false);
  const [submitIdempotencyKey, setSubmitIdempotencyKey] = useState<string>(() => crypto.randomUUID());

  const selectedHospitalIds = selectedHospitalId != null ? [selectedHospitalId] : [];
  const [preview, setPreview] = useState<{
    key: string;
    packets: Awaited<ReturnType<typeof emergencyOrchApi.previewPreArrivalRequests>>["previews"];
  }>();
  const previewKey = JSON.stringify([c.id, shareOnSubmit, selectedHospitalIds, approvedCats, approvedReportIds]);
  const reviewedPackets = preview?.key === previewKey ? preview.packets : undefined;
  const [clarifyInputs, setClarifyInputs] = useState<Record<number, string>>({});

  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [okMsg, setOkMsg] = useState<string | null>(null);

  useEffect(() => {
    setConfirmSwitch(false);
    setSubmitIdempotencyKey(crypto.randomUUID());
  }, [selectedHospitalId]);

  useEffect(() => {
    if (highlightedHospitalId != null) {
      const el = document.getElementById(`hospital-card-${highlightedHospitalId}`);
      if (el) {
        el.scrollIntoView({ behavior: "smooth", block: "nearest" });
      }
    }
  }, [highlightedHospitalId]);

  async function handleGrantHospitalShare(hospitalId: number) {
    setBusy(true);
    setError(null);
    setOkMsg(null);
    try {
      await emergencyOrchApi.createInformationSharing(c.id, {
        recipient_hospital_id: hospitalId,
        approved_categories: approvedCats,
        approved_report_ids: approvedReportIds,
        purpose: "Explicit pre-arrival emergency hospital review",
      });
      setOkMsg(`Pre-arrival sharing grant activated for Hospital #${hospitalId}.`);
      onRefresh();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to grant hospital information sharing");
    } finally {
      setBusy(false);
    }
  }

  async function dispatchJourneyOrSwitch(switchHospital: boolean) {
    if (!selectedHospitalId) {
      setError("Select a verified hospital from the map or list first.");
      return;
    }
    setBusy(true);
    setError(null);
    setOkMsg(null);
    try {
      const sharing = canShare && shareOnSubmit;
      if (sharing && !reviewedPackets) {
        const result = await emergencyOrchApi.previewPreArrivalRequests(c.id, {
          hospital_ids: selectedHospitalIds,
          approved_categories: approvedCats,
          approved_report_ids: approvedReportIds,
        });
        setPreview({ key: previewKey, packets: result.previews });
        return;
      }
      const matchedRev = reviewedPackets?.find((p) => p.packet.recipient_hospital_id === selectedHospitalId)?.revision;
      const result = await emergencyOrchApi.startJourney(c.id, {
        hospital_id: selectedHospitalId,
        requested_resource_type: requestType,
        is_general_intake: requestType === "GENERAL_EMERGENCY",
        notes: requestNotes.trim() || undefined,
        share_with_requested_hospital: canShare && shareOnSubmit,
        share_journey_location: shareJourneyLocation,
        approved_categories: approvedCats,
        approved_report_ids: approvedReportIds,
        idempotency_key: submitIdempotencyKey,
        preview_revision: sharing ? matchedRev : undefined,
        switch_hospital: switchHospital,
        switch_reason: switchHospital ? "Switched destination from Patient Emergency Workspace" : undefined,
      });
      setNotifiedRequest(result.requests[0]);
      setConfirmSwitch(false);
      setRequestNotes("");
      setOkMsg(
        switchHospital
          ? "Destination switched. Previous request/hold released and newly selected hospital notified."
          : "Hospital notified and emergency journey started. Travelling does not confirm acceptance until hospital responds."
      );
      onRefresh();
      onRefreshDiscovery();
    } catch (err) {
      setPreview(undefined);
      setError(err instanceof ApiError ? err.message : "Failed to notify hospital and start journey");
    } finally {
      setBusy(false);
    }
  }

  async function handleSendPreArrival(e: React.FormEvent) {
    e.preventDefault();
    await dispatchJourneyOrSwitch(false);
  }

  async function handleJourneyControl(action: "PAUSE" | "RESUME" | "REPORT_ARRIVAL") {
    setBusy(true);
    setError(null);
    setOkMsg(null);
    try {
      if (action === "PAUSE") {
        await emergencyOrchApi.pauseJourney(c.id, "Paused by acting user");
        setOkMsg("Live location tracking paused cleanly. Previous coordinates are no longer broadcast to hospitals.");
      } else if (action === "RESUME") {
        await emergencyOrchApi.resumeJourney(c.id);
        setOkMsg("Live location tracking resumed.");
      } else {
        await emergencyOrchApi.reportArrival(c.id, "Reported arrival at hospital entrance");
        setOkMsg("Arrival reported to reception. Hospital staff will confirm physical arrival upon check-in.");
      }
      onRefresh();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not update journey tracking status");
    } finally {
      setBusy(false);
    }
  }

  async function handleSimulateStep() {
    if (!targetHospital?.lat || !targetHospital?.lng) return;
    setBusy(true);
    setError(null);
    try {
      const curLat = c.current_lat ?? targetHospital.lat - 0.015;
      const curLng = c.current_lng ?? targetHospital.lng - 0.015;
      // Move 60% closer toward hospital (crosses 250m approaching threshold in 2-3 steps)
      const nextLat = curLat + (targetHospital.lat - curLat) * 0.65;
      const nextLng = curLng + (targetHospital.lng - curLng) * 0.65;
      const res = await emergencyOrchApi.updateLocation(c.id, {
        lat: nextLat,
        lng: nextLng,
        location_source: "SIMULATED_DEMO",
        location_accuracy_meters: 15,
        subject_type: "PATIENT",
        location_note: "Simulated demonstration step toward hospital",
        client_timestamp_ms: Date.now(),
        journey_id: workspace.journey?.journey_id || undefined,
      });
      setOkMsg(
        res.approaching_triggered
          ? "Simulated Demo Location: Approaching destination triggered (<250m)."
          : "Simulated Demo Location sent (strictly labeled SIMULATED_DEMO)."
      );
      onRefresh();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to send simulated movement step");
    } finally {
      setBusy(false);
    }
  }

  async function handleCancelRequest(reqId: number) {
    setBusy(true);
    setError(null);
    try {
      await emergencyOrchApi.cancelPreArrivalRequest(c.id, reqId, "Cancelled from Patient Emergency Workspace");
      setNotifiedRequest(undefined);
      setOkMsg("Pre-arrival request cancelled.");
      onRefreshDiscovery();
      onRefresh();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to cancel pre-arrival request");
    } finally {
      setBusy(false);
    }
  }

  async function handleClarifyReply(reqId: number) {
    const answer = (clarifyInputs[reqId] || "").trim();
    if (!answer) return;
    setBusy(true);
    setError(null);
    try {
      await emergencyOrchApi.clarifyPreArrivalRequest(c.id, reqId, answer);
      setClarifyInputs((prev) => ({ ...prev, [reqId]: "" }));
      setOkMsg("Clarification sent to hospital.");
      onRefresh();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to send clarification response");
    } finally {
      setBusy(false);
    }
  }

  const activeGrants = (workspace.sharing_grants || []).filter((g) => g.grant_status === "ACTIVE");
  const requests = workspace.prearrival_requests || [];
  const activeRequests = requests.filter((r) => ["SENT", "REVIEWING", "CLARIFICATION_REQUIRED", "ACCEPTED"].includes(r.status));
  const acceptedExists =
    Boolean(c.hospital) || Boolean(workspace.confirmed_receiving_hospital) || requests.some((r) => r.status === "ACCEPTED");
  const hasArrivedOrEncounter =
    ["ARRIVED", "PATIENT_ARRIVED", "HANDOVER_COMPLETED", "COMPLETED", "CANCELLED"].includes(c.status) ||
    Boolean(workspace.confirmed_receiving_hospital?.encounter_status && workspace.confirmed_receiving_hospital.encounter_status !== "CANCELLED");
  const journey = workspace.journey;
  const activeOtherHospitalRequest = activeRequests.find((r) => selectedHospitalId != null && r.hospital_id !== selectedHospitalId);
  const currentTargetHospitalId = journey?.target_hospital_id ?? activeRequests[0]?.hospital_id ?? selectedHospitalId;

  useEffect(() => {
    if (notifiedRequest && workspace.prearrival_requests?.some((request) => request.id === notifiedRequest.id)) {
      setNotifiedRequest(undefined);
    }
  }, [notifiedRequest, workspace.prearrival_requests]);

  const hospitals = discovery?.hospitals || [];
  const selectedHospital = hospitals.find((h) => h.hospital_id === selectedHospitalId) || null;
  const targetHospital = hospitals.find((h) => h.hospital_id === currentTargetHospitalId) || selectedHospital;

  const radiusOptions: Array<{ label: string; value: number | null }> = [
    { label: "6 km", value: 6 },
    { label: "10 km", value: 10 },
    { label: "20 km", value: 20 },
    { label: "All Verified", value: null },
  ];

  return (
    <div className="space-y-5">
      {(error || discoveryError) && <Banner>{error || discoveryError || ""}</Banner>}
      {okMsg && (
        <div className="rounded-lg border border-emerald-200 bg-emerald-50 px-3 py-2 text-xs text-emerald-900">
          {okMsg}
        </div>
      )}

      {/* Section C: Nearby Hospitals & Operational Resources */}
      <div className="card p-5 space-y-4 text-xs">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <h2 className="font-display text-lg font-bold text-navy-900">
              C. Nearby Hospitals &amp; Operational Resources
            </h2>
            <p className="text-navy-900/60 mt-0.5">
              {discovery?.disclaimer ||
                "Only verified, operationally active hospitals are listed. Selecting a hospital checks road distance before notification."}
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-1.5">
            {radiusOptions.map((opt) => (
              <button
                key={opt.label}
                type="button"
                onClick={() => onRadiusChange(opt.value)}
                className={`rounded-full px-3 py-1 text-[11px] font-bold border transition ${
                  radiusKm === opt.value
                    ? "bg-navy-900 text-white border-navy-900"
                    : "bg-slate-50 text-navy-900 border-navy-900/15 hover:bg-slate-100"
                }`}
              >
                {opt.label}
              </button>
            ))}
          </div>
        </div>

        <div className="flex flex-wrap gap-2">
          <input
            className="input text-xs flex-1 min-w-[140px]"
            placeholder="Filter city…"
            value={cityFilter}
            onChange={(e) => onCityFilterChange(e.target.value)}
          />
          <input
            className="input text-xs flex-1 min-w-[170px]"
            placeholder="Capability (e.g. STROKE, TRAUMA)"
            value={capabilityFilter}
            onChange={(e) => onCapabilityFilterChange(e.target.value)}
          />
          <button type="button" onClick={onRefreshDiscovery} disabled={loadingHosp} className="btn-secondary text-xs">
            {loadingHosp ? "Searching…" : "Refresh Hospitals"}
          </button>
        </div>

        <form onSubmit={handleSendPreArrival} className="space-y-4">
          <div className="space-y-3 max-h-[460px] overflow-y-auto pr-1">
            {hospitals.map((h: DiscoveredHospitalItem) => {
              const checked = selectedHospitalId === h.hospital_id;
              const isHighlighted = highlightedHospitalId === h.hospital_id;
              const hasActiveGrant = activeGrants.some((g) => g.recipient_hospital_id === h.hospital_id);
              const bedCategories = [
                ["ER Beds", ["ER_BED"]],
                ["ICU Beds", ["ICU_BED"]],
                ["General Beds", ["GENERAL_BED", "WARD_BED", "GENERAL_WARD_BED"]],
                ["Ventilators", ["VENTILATOR"]],
              ] as const;

              const oxygenResource = h.resource_summaries.find((r) =>
                ["OXYGEN_BED", "OXYGEN_UNIT", "OXYGEN_CYLINDER"].includes(r.resource_type)
              );

              return (
                <div
                  key={h.hospital_id}
                  id={`hospital-card-${h.hospital_id}`}
                  className={`rounded-xl border p-3.5 transition ${
                    checked
                      ? "border-teal-600 bg-teal-50/40 ring-1 ring-teal-500"
                      : isHighlighted
                      ? "border-sky-500 bg-sky-50/40"
                      : "border-navy-900/10 bg-white hover:border-navy-900/25"
                  }`}
                >
                  <div className="flex flex-wrap items-start justify-between gap-2">
                    <label className="flex items-start gap-2.5 cursor-pointer flex-1">
                      <input
                        type="radio"
                        name="receiving-hospital"
                        checked={checked}
                        disabled={hasArrivedOrEncounter || !canTrigger}
                        onChange={() => onSelectHospital(h.hospital_id)}
                        className="mt-1"
                      />
                      <div className="space-y-1">
                        <div className="flex flex-wrap items-center gap-1.5">
                          <p className="font-bold text-sm text-navy-900">{h.hospital_name}</p>
                          <span className="pill bg-slate-100 text-slate-700 text-[10px] font-semibold">
                            {h.hospital_type.replaceAll("_", " ")}
                          </span>
                          {(h.ranking_labels || []).map((lbl) => (
                            <span
                              key={lbl}
                              className="pill bg-indigo-50 text-indigo-800 border border-indigo-200 text-[10px] font-semibold"
                            >
                              {lbl}
                            </span>
                          ))}
                        </div>
                        <p className="text-navy-900/65">
                          {h.city || "City unknown"} · {h.address || "Address N/A"}
                          {h.emergency_phone || h.phone ? ` · Tel: ${h.emergency_phone || h.phone}` : ""}
                        </p>
                      </div>
                    </label>
                    <div className="text-right space-y-1 shrink-0">
                      <span className="pill bg-navy-900/5 text-navy-900 font-semibold">
                        {h.distance_km != null ? `${h.distance_km} km straight-line` : "Distance unavailable"}
                      </span>
                      <span
                        className={`block text-[10px] font-bold ${
                          h.readiness_status === "FRESH"
                            ? "text-emerald-700"
                            : h.readiness_status === "STALE"
                            ? "text-amber-700"
                            : "text-navy-900/55"
                        }`}
                      >
                        Readiness: {h.readiness_status}
                        {h.last_verified_at ? ` (${timeAgo(h.last_verified_at)})` : " (Not verified recently)"}
                      </span>
                    </div>
                  </div>

                  {/* Operational Bed & Resource Breakdown */}
                  <dl className="mt-3 grid gap-2 sm:grid-cols-3 lg:grid-cols-6 rounded-lg bg-slate-50/90 p-2.5 border border-navy-900/10">
                    {bedCategories.map(([label, types]) => {
                      const resource = h.resource_summaries.find((row) => types.some((t) => t === row.resource_type));
                      const isFunctional = resource && OPERATIONAL_STATUSES.has(resource.operational_status);
                      return (
                        <div key={label} className="space-y-0.5">
                          <dt className="font-bold text-navy-900/70 text-[11px]">{label}</dt>
                          <dd className="text-[11px] text-navy-900">
                            {!resource ? (
                              <span className="text-navy-900/45">Not reported</span>
                            ) : !isFunctional ? (
                              <span className="text-rose-700 font-semibold">{resource.operational_status}</span>
                            ) : (
                              <>
                                <span className="font-bold text-teal-800">{resource.usable_capacity} usable</span>
                                {resource.total != null ? ` / ${resource.staffed_capacity ?? resource.total}` : ""}
                                <span className="block text-[10px] text-navy-900/55">
                                  {resource.occupied_count ? `Occ ${resource.occupied_count} · ` : ""}
                                  {resource.active_holds ? `Hold ${resource.active_holds} · ` : ""}
                                  {resource.cleaning_count ? `Clean ${resource.cleaning_count} · ` : ""}
                                  {resource.maintenance_count ? `Maint ${resource.maintenance_count} · ` : ""}
                                  {resource.freshness_status === "FRESH" ? "Fresh" : "Verify"}
                                </span>
                              </>
                            )}
                          </dd>
                        </div>
                      );
                    })}
                    <div className="space-y-0.5">
                      <dt className="font-bold text-navy-900/70 text-[11px]">Oxygen Units</dt>
                      <dd className="text-[11px] text-navy-900">
                        {h.oxygen_units_usable != null && h.oxygen_units_usable > 0 ? (
                          <span className="font-bold text-teal-800">{h.oxygen_units_usable} usable</span>
                        ) : oxygenResource ? (
                          <span>
                            {OPERATIONAL_STATUSES.has(oxygenResource.operational_status)
                              ? `${oxygenResource.usable_capacity} usable`
                              : oxygenResource.operational_status}
                          </span>
                        ) : (
                          <span className="text-navy-900/45">Not reported</span>
                        )}
                      </dd>
                    </div>
                    <div className="space-y-0.5">
                      <dt className="font-bold text-navy-900/70 text-[11px]">Staffing</dt>
                      <dd className="text-[11px] text-navy-900">
                        {h.staffing_readiness ? (
                          <>
                            <span
                              className={`font-bold ${
                                h.staffing_readiness.status === "AVAILABLE"
                                  ? "text-emerald-700"
                                  : h.staffing_readiness.status === "ON_CALL"
                                  ? "text-amber-700"
                                  : "text-navy-900/55"
                              }`}
                            >
                              {h.staffing_readiness.status}
                            </span>
                            <span className="block text-[10px] text-navy-900/60">
                              {h.staffing_readiness.available_doctors} avail / {h.staffing_readiness.verified_doctors} doctors
                            </span>
                          </>
                        ) : (
                          <span className="text-navy-900/45">Unknown</span>
                        )}
                      </dd>
                    </div>
                  </dl>

                  <div className="mt-2.5 flex flex-wrap items-center justify-between gap-2 text-[11px] text-navy-900/70">
                    <div>
                      <span className="font-semibold text-navy-900">Capabilities: </span>
                      {h.verified_capabilities.length
                        ? h.verified_capabilities.map((cap) => cap.name).join(", ")
                        : "General services / none individually attested"}
                    </div>
                    <div className="flex flex-wrap items-center gap-3">
                      {!hasArrivedOrEncounter && canTrigger && (
                        <button
                          type="button"
                          onClick={() => onSelectHospital(h.hospital_id)}
                          className={`font-bold ${checked ? "text-teal-800" : "text-navy-900 hover:text-teal-700 underline"}`}
                        >
                          {checked ? "Selected for Route" : "Select & Preview Route"}
                        </button>
                      )}
                      {canShare && (
                        <button
                          type="button"
                          onClick={() => handleGrantHospitalShare(h.hospital_id)}
                          className="text-teal-700 font-semibold hover:underline"
                        >
                          {hasActiveGrant ? "Update Shared Packet" : "Share Emergency Packet"}
                        </button>
                      )}
                    </div>
                  </div>
                </div>
              );
            })}

            {!hospitals.length && !loadingHosp && (
              <div className="rounded-xl border border-dashed border-navy-900/20 bg-slate-50/70 p-6 text-center space-y-3">
                <p className="font-semibold text-sm text-navy-900">
                  No verified, operationally active hospitals match{" "}
                  {radiusKm != null ? `within ${radiusKm} km` : "current filters"}.
                </p>
                <p className="text-xs text-navy-900/65 max-w-xl mx-auto">
                  {discovery?.has_patient_coordinates
                    ? "Try expanding your search radius, clearing city or capability filters, or calling India Emergency 112 immediately."
                    : "GPS coordinates are not set yet. Provide your location or expand to All Verified Cities to view verified hospitals."}
                </p>
                <div className="flex flex-wrap items-center justify-center gap-2 pt-1">
                  {radiusKm === 6 && (
                    <button type="button" onClick={() => onRadiusChange(10)} className="btn-secondary text-xs">
                      Expand to 10 km
                    </button>
                  )}
                  {(radiusKm === 6 || radiusKm === 10) && (
                    <button type="button" onClick={() => onRadiusChange(20)} className="btn-secondary text-xs">
                      Expand to 20 km
                    </button>
                  )}
                  {radiusKm !== null && (
                    <button type="button" onClick={() => onRadiusChange(null)} className="btn-secondary text-xs">
                      Show All Verified Hospitals
                    </button>
                  )}
                  {onTogglePickPin && (
                    <button type="button" onClick={onTogglePickPin} className="btn-secondary text-xs">
                      Pick Location on Map
                    </button>
                  )}
                  {onOpenManualLocation && (
                    <button type="button" onClick={onOpenManualLocation} className="btn-secondary text-xs">
                      Enter Manual Coordinates
                    </button>
                  )}
                  <a href="tel:112" className="btn-danger text-xs">
                    Call 112 Now
                  </a>
                </div>
              </div>
            )}
          </div>

          {/* Section D: Selected Hospital Route, Active Journey Controls & Switch Destination */}
          {!hasArrivedOrEncounter && (
            <div className="rounded-xl border border-teal-200 bg-teal-50/35 p-4 space-y-3">
              <div className="flex flex-wrap items-start justify-between gap-2">
                <div>
                  <div className="flex flex-wrap items-center gap-2">
                    <h3 className="font-display text-base font-bold text-navy-900">
                      D. Selected Hospital Route &amp; Journey Action
                    </h3>
                    {journey && journey.journey_state !== "NOT_STARTED" && (
                      <span
                        className={`pill text-[10px] font-bold ${
                          journey.journey_state === "APPROACHING"
                            ? "bg-amber-100 text-amber-950 border border-amber-300"
                            : journey.journey_state === "LOCATION_STALE" || journey.journey_state === "TRACKING_PAUSED"
                            ? "bg-amber-50 text-amber-800 border border-amber-200"
                            : journey.journey_state === "ARRIVAL_REPORTED" || journey.journey_state === "ARRIVAL_CONFIRMED"
                            ? "bg-emerald-100 text-emerald-900"
                            : "bg-sky-100 text-sky-900"
                        }`}
                      >
                        Journey: {journey.journey_state.replaceAll("_", " ")}
                      </span>
                    )}
                    {acceptedExists && (
                      <span className="pill bg-emerald-100 text-emerald-900 text-[10px] font-bold">
                        Hospital Accepted · Reservation Held
                      </span>
                    )}
                  </div>
                  <p className="text-[11px] text-navy-900/65 mt-0.5">
                    {selectedHospital
                      ? `Selected: ${selectedHospital.hospital_name} (${selectedHospital.city || "Verified hospital"})`
                      : workspace.confirmed_receiving_hospital
                      ? `Receiving: ${workspace.confirmed_receiving_hospital.name}`
                      : "Select a verified hospital from the map or list above to preview road route and notify reception."}
                  </p>
                </div>
                {(selectedHospital?.lat != null || workspace.confirmed_receiving_hospital?.lat != null) && (
                  <a
                    className="btn-secondary !py-1 !px-2.5 text-xs shrink-0"
                    href={`https://www.google.com/maps/dir/?api=1&destination=${encodeURIComponent(
                      `${selectedHospital?.lat ?? workspace.confirmed_receiving_hospital?.lat},${
                        selectedHospital?.lng ?? workspace.confirmed_receiving_hospital?.lng
                      }`
                    )}`}
                    target="_blank"
                    rel="noopener noreferrer"
                  >
                    Open External Directions
                  </a>
                )}
              </div>

              {(selectedHospitalId != null || workspace.confirmed_receiving_hospital != null) && (
                <div aria-live="polite" className="rounded-lg border border-navy-900/10 bg-white p-3 space-y-1">
                  {travelFailed ? (
                    <p className="text-amber-900 font-medium">
                      Route estimate unavailable right now. You can still notify the hospital or open external directions.
                    </p>
                  ) : !travel ? (
                    <p className="text-navy-900/65">Calculating road route estimate (no patient data sent to routing provider)…</p>
                  ) : travel.distance_type === "ROUTE_DISTANCE" ? (
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div>
                        <p className="text-lg font-bold text-navy-900">
                          {travel.route_distance_km} km road route
                          {travel.eta_minutes != null && (
                            <span className="ml-2 text-teal-800 text-sm font-semibold">(~{travel.eta_minutes} min drive)</span>
                          )}
                        </p>
                        <p className="text-[11px] text-emerald-800 font-medium">
                          Provider: {travel.routing_provider || travel.eta_source}
                          {travel.calculated_at ? ` · Calculated ${timeAgo(travel.calculated_at)}` : ""}
                        </p>
                      </div>
                      {journey && journey.journey_state !== "NOT_STARTED" && (
                        <div className="text-right text-[11px] text-navy-900/75">
                          <span className="block font-semibold">
                            Location Sharing: {journey.location_sharing_authorized ? "Active for destination" : "Paused / Off"}
                          </span>
                          {journey.last_location_at && (
                            <span>Last update {timeAgo(journey.last_location_at)}</span>
                          )}
                        </div>
                      )}
                    </div>
                  ) : travel.available && travel.straight_line_km != null ? (
                    <div>
                      <p className="text-base font-bold text-navy-900">
                        {travel.straight_line_km} km <span className="text-xs font-semibold text-navy-900/60">(Straight-line distance)</span>
                      </p>
                      <p className="text-[11px] text-amber-900">
                        {travel.notice}
                        {travel.route_error ? ` (${travel.route_error})` : ""}
                      </p>
                    </div>
                  ) : (
                    <p className="text-[11px] text-amber-900">{travel.notice}</p>
                  )}
                </div>
              )}

              {/* Live Journey Controls (Pause / Resume / Report Arrival / Demo Waypoint Step) */}
              {journey && ["TRAVELLING", "APPROACHING", "LOCATION_STALE", "TRACKING_PAUSED", "ARRIVAL_REPORTED"].includes(journey.journey_state) && canTrigger && (
                <div className="rounded-lg border border-sky-200 bg-sky-50/60 p-3 space-y-2.5">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <span className="font-bold text-navy-900">
                      {journey.is_approaching
                        ? "Patient Approaching Destination (<250 m)"
                        : journey.journey_state === "LOCATION_STALE"
                        ? "Tracking Stale (>30s without GPS update) — Resume or Report Arrival"
                        : journey.journey_state === "TRACKING_PAUSED"
                        ? "Location Tracking Paused — New updates are withheld from hospitals"
                        : journey.journey_state === "ARRIVAL_REPORTED"
                        ? "Arrival Reported by User — Awaiting Hospital Reception Confirmation"
                        : "Live Emergency Journey Active (Coordination Only — Not EMS Dispatch)"}
                    </span>
                    <div className="flex flex-wrap gap-2">
                      {journey.journey_state === "TRACKING_PAUSED" || journey.journey_state === "LOCATION_STALE" ? (
                        <button
                          type="button"
                          disabled={busy}
                          onClick={() => void handleJourneyControl("RESUME")}
                          className="btn-secondary !py-1 !px-2.5 text-xs"
                        >
                          Resume Tracking
                        </button>
                      ) : journey.journey_state !== "ARRIVAL_REPORTED" ? (
                        <button
                          type="button"
                          disabled={busy}
                          onClick={() => void handleJourneyControl("PAUSE")}
                          className="btn-secondary !py-1 !px-2.5 text-xs"
                        >
                          Pause Tracking
                        </button>
                      ) : null}
                      {journey.journey_state !== "ARRIVAL_REPORTED" && (
                        <button
                          type="button"
                          disabled={busy}
                          onClick={() => void handleJourneyControl("REPORT_ARRIVAL")}
                          className="btn-primary !py-1 !px-2.5 text-xs"
                        >
                          Report Arrival at Entrance
                        </button>
                      )}
                    </div>
                  </div>
                  {targetHospital?.lat != null && targetHospital?.lng != null && journey.journey_state !== "ARRIVAL_REPORTED" && (
                    <details className="text-[11px] text-navy-900/70">
                      <summary className="cursor-pointer font-semibold">Academic Testing: Simulated Geolocation Step</summary>
                      <div className="mt-1.5 flex flex-wrap items-center justify-between gap-2 rounded border border-navy-900/10 bg-white p-2">
                        <span>Moves coordinates toward destination labeled explicitly as SIMULATED_DEMO (not real physical movement).</span>
                        <button type="button" disabled={busy} onClick={() => void handleSimulateStep()} className="btn-secondary !py-1 !px-2 text-[11px]">
                          Simulate Next Step
                        </button>
                      </div>
                    </details>
                  )}
                </div>
              )}

              {/* Switch Hospital Confirmation (if selecting another verified hospital pre-arrival) */}
              {canTrigger && activeOtherHospitalRequest && selectedHospital && (
                <div className="rounded-lg border border-amber-300 bg-amber-50 p-3 space-y-2">
                  <p className="font-bold text-amber-950">
                    Active pre-arrival request targets {activeOtherHospitalRequest.hospital_name || `Hospital #${activeOtherHospitalRequest.hospital_id}`}.
                  </p>
                  <p className="text-[11px] text-amber-900">
                    Switching to <strong>{selectedHospital.hospital_name}</strong> cancels the previous request, releases any held reservation, revokes previous hospital data &amp; location access, and notifies the new hospital.
                  </p>
                  {!confirmSwitch ? (
                    <button type="button" onClick={() => setConfirmSwitch(true)} className="btn-secondary text-xs">
                      Switch Destination to {selectedHospital.hospital_name}
                    </button>
                  ) : (
                    <div className="flex flex-wrap gap-2">
                      <button
                        type="button"
                        disabled={busy}
                        onClick={() => void dispatchJourneyOrSwitch(true)}
                        className="btn-primary text-xs"
                      >
                        {busy ? "Switching Destination…" : `Confirm Switch to ${selectedHospital.hospital_name}`}
                      </button>
                      <button type="button" disabled={busy} onClick={() => setConfirmSwitch(false)} className="btn-secondary text-xs">
                        Keep Current Hospital
                      </button>
                    </div>
                  )}
                </div>
              )}

              {/* Notify Hospital & Start Journey CTA (new destination) */}
              {canTrigger && hospitals.length > 0 && !activeOtherHospitalRequest && !acceptedExists && (
                <>
                  <details className="space-y-2 rounded-lg border border-navy-900/10 bg-white p-2.5">
                    <summary className="cursor-pointer font-medium text-navy-900">Optional arrival details</summary>
                    <div className="grid gap-2 sm:grid-cols-2 pt-2">
                      <div>
                        <label className="font-semibold text-navy-900 block mb-1">Request Type</label>
                        <select className="input text-xs" value={requestType} onChange={(e) => setRequestType(e.target.value)}>
                          <option value="GENERAL_EMERGENCY">
                            General Emergency Reception (Hospital Determines Bed/Specialty)
                          </option>
                          <option value="ER_BED">Emergency Bay (ER Bed)</option>
                        </select>
                      </div>
                      <div>
                        <label className="font-semibold text-navy-900 block mb-1">Arrival Notes (Optional)</label>
                        <input
                          className="input text-xs"
                          placeholder="e.g. Arriving by private vehicle in ~20 mins…"
                          value={requestNotes}
                          onChange={(e) => setRequestNotes(e.target.value)}
                        />
                      </div>
                    </div>
                  </details>

                  <label className="flex items-center gap-2 font-medium text-navy-900/85">
                    <input
                      type="checkbox"
                      checked={shareJourneyLocation}
                      onChange={(e) => setShareJourneyLocation(e.target.checked)}
                    />
                    <span>Share live journey location &amp; ETA updates with selected receiving hospital</span>
                  </label>

                  {canShare && (
                    <label className="flex items-center gap-2 font-medium text-navy-900/85">
                      <input
                        type="checkbox"
                        checked={shareOnSubmit}
                        onChange={(e) => setShareOnSubmit(e.target.checked)}
                      />
                      <span>Also authorize approved emergency medical information sharing with selected hospital</span>
                    </label>
                  )}

                  {shareOnSubmit &&
                    reviewedPackets?.map(({ hospital_name, packet }) => (
                      <details key={packet.recipient_hospital_id} open className="rounded border border-navy-900/10 bg-white p-2">
                        <summary className="cursor-pointer font-semibold">Information for {hospital_name}</summary>
                        <pre className="max-h-60 overflow-auto whitespace-pre-wrap break-words text-[11px] mt-1">
                          {JSON.stringify(packet, null, 2)}
                        </pre>
                      </details>
                    ))}

                  <button
                    type="submit"
                    disabled={
                      busy ||
                      selectedHospitalIds.length === 0 ||
                      (journey?.journey_state === "TRAVELLING" && notifiedRequest?.hospital_id === selectedHospitalId) ||
                      (requests.some(
                        (request) =>
                          selectedHospitalIds.includes(request.hospital_id) &&
                          ["SENT", "REVIEWING", "CLARIFICATION_REQUIRED"].includes(request.status)
                      ) &&
                        journey?.journey_state !== "NOT_STARTED")
                    }
                    className="btn-primary text-sm w-full py-2.5 font-bold"
                  >
                    {busy
                      ? "Notifying Hospital & Starting Journey…"
                      : canShare && shareOnSubmit && !reviewedPackets
                      ? "Preview Information Before Sending"
                      : "Notify Hospital & Start Journey"}
                  </button>
                </>
              )}
            </div>
          )}
        </form>
      </div>

      {/* Hospital Pre-Arrival Response Timeline */}
      {requests.length > 0 && (
        <div className="card p-5 space-y-3 text-xs">
          <h3 className="font-display text-base font-bold text-navy-900">
            Hospital Pre-Arrival Responses ({requests.length})
          </h3>
          {requests.map((r: ReferralItem) => (
            <div key={r.id} className="rounded-lg border border-navy-900/10 p-3 space-y-2">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div>
                  <span className="font-bold text-navy-900">{r.hospital_name || `Hospital #${r.hospital_id}`}</span>
                  <span className="ml-2 text-navy-900/55">
                    Ref {r.request_reference} · {r.requested_resource_type}
                  </span>
                </div>
                <span
                  className={`pill text-[10px] font-bold ${
                    r.status === "ACCEPTED"
                      ? "bg-emerald-100 text-emerald-800"
                      : r.status === "DECLINED"
                      ? "bg-rose-100 text-rose-800"
                      : r.status === "CLARIFICATION_REQUIRED"
                      ? "bg-amber-100 text-amber-800"
                      : r.status === "CANCELLED"
                      ? "bg-slate-200 text-slate-700"
                      : "bg-sky-100 text-sky-800"
                  }`}
                >
                  {r.status}
                </span>
              </div>

              {r.decline_reason_code && <p className="text-rose-700">Decline reason: {r.decline_reason_code}</p>}

              {r.clarification_notes && (
                <div className="rounded bg-amber-50 border border-amber-200 p-2 text-amber-950 whitespace-pre-wrap">
                  {r.clarification_notes}
                </div>
              )}

              {r.status === "CLARIFICATION_REQUIRED" && (
                <div className="flex gap-2">
                  <input
                    className="input text-xs flex-1"
                    placeholder="Reply to hospital clarification question…"
                    value={clarifyInputs[r.id] || ""}
                    onChange={(e) => setClarifyInputs((prev) => ({ ...prev, [r.id]: e.target.value }))}
                  />
                  <button
                    type="button"
                    onClick={() => handleClarifyReply(r.id)}
                    disabled={busy}
                    className="btn-primary text-xs"
                  >
                    Send Reply
                  </button>
                </div>
              )}

              {["SENT", "REVIEWING", "CLARIFICATION_REQUIRED"].includes(r.status) && canTrigger && (
                <div className="flex justify-between items-center pt-1">
                  <span className="text-navy-900/50">Sent {timeAgo(r.requested_at || r.created_at)}</span>
                  <button
                    type="button"
                    onClick={() => handleCancelRequest(r.id)}
                    disabled={busy}
                    className="text-coral-700 font-semibold hover:underline"
                  >
                    Cancel Request
                  </button>
                </div>
              )}
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
