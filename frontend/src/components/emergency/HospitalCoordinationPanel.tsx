import { useCallback, useEffect, useState } from "react";
import {
  ApiError,
  DiscoveredHospitalItem,
  EmergencyHospitalDiscoveryResponse,
  EmergencyWorkspaceResponse,
  ReferralItem,
  emergencyOrchApi,
} from "../../lib/api";
import { timeAgo } from "../../lib/format";
import Banner from "../Banner";

interface Props {
  workspace: EmergencyWorkspaceResponse;
  onRefresh: () => void;
}

const SHARE_CATEGORIES = [
  { key: "PATIENT_IDENTITY_CONTACT", label: "Identity & Emergency Contact" },
  { key: "EMERGENCY_INCIDENT", label: "Current Incident & Updates" },
  { key: "ALLERGIES", label: "Known Allergies" },
  { key: "CONDITIONS", label: "Medical Conditions" },
  { key: "MEDICATIONS", label: "Active Medications" },
  { key: "EMERGENCY_AUDIO", label: "Voice Recordings" },
];

export default function HospitalCoordinationPanel({ workspace, onRefresh }: Props) {
  const c = workspace.emergency_case;
  const ctx = workspace.patient_context;
  const scopes = new Set(ctx.granted_scopes || []);
  const canShare = scopes.has("EMERGENCY_INFORMATION_SHARE") || scopes.size === 0;
  const canTrigger = scopes.has("EMERGENCY_TRIGGER") || scopes.size === 0;

  const [discovery, setDiscovery] = useState<EmergencyHospitalDiscoveryResponse | null>(null);
  const [cityFilter, setCityFilter] = useState("");
  const [capabilityFilter, setCapabilityFilter] = useState("");
  const [loadingHosp, setLoadingHosp] = useState(false);

  const [selectedHospitalIds, setSelectedHospitalIds] = useState<number[]>([]);
  const [requestType, setRequestType] = useState("GENERAL_EMERGENCY");
  const [requestNotes, setRequestNotes] = useState("");
  const [shareOnSubmit, setShareOnSubmit] = useState(false);
  const [approvedCats, setApprovedCats] = useState<string[]>([
    "PATIENT_IDENTITY_CONTACT",
    "EMERGENCY_INCIDENT",
    "ALLERGIES",
    "CONDITIONS",
    "MEDICATIONS",
  ]);
  const [approvedReportIds, setApprovedReportIds] = useState<number[]>([]);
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

  const loadDiscovery = useCallback(async () => {
    setLoadingHosp(true);
    try {
      const res = await emergencyOrchApi.discoverHospitals(c.id, {
        city: cityFilter.trim() || undefined,
        capability: capabilityFilter.trim() || undefined,
      });
      setDiscovery(res);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not load nearby hospitals");
    } finally {
      setLoadingHosp(false);
    }
  }, [c.id, cityFilter, capabilityFilter]);

  useEffect(() => {
    loadDiscovery();
  }, [loadDiscovery, c.current_lat, c.current_lng]);

  function toggleHosp(hid: number) {
    setSelectedHospitalIds((prev) => (prev.includes(hid) ? prev.filter((x) => x !== hid) : [...prev, hid]));
  }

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

  async function handleRevokeGrant(grantId: number) {
    setBusy(true);
    setError(null);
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

  async function handleSendPreArrival(e: React.FormEvent) {
    e.preventDefault();
    if (!selectedHospitalIds.length) {
      setError("Select at least one verified hospital first.");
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
      await emergencyOrchApi.sendPreArrivalRequests(c.id, {
        hospital_ids: selectedHospitalIds,
        requested_resource_type: requestType,
        is_general_intake: requestType === "GENERAL_EMERGENCY",
        notes: requestNotes.trim() || undefined,
        share_with_requested_hospitals: canShare && shareOnSubmit,
        approved_categories: approvedCats,
        approved_report_ids: approvedReportIds,
        idempotency_key: crypto.randomUUID(),
        preview_revisions: sharing && reviewedPackets
          ? Object.fromEntries(reviewedPackets.map(({ packet, revision }) => [packet.recipient_hospital_id, revision]))
          : undefined,
      });
      setSelectedHospitalIds([]);
      setRequestNotes("");
      setOkMsg("Pre-arrival reception request(s) sent to selected verified hospital(s). Awaiting hospital response.");
      await loadDiscovery();
      onRefresh();
    } catch (err) {
      setPreview(undefined);
      setError(err instanceof ApiError ? err.message : "Failed to send pre-arrival requests");
    } finally {
      setBusy(false);
    }
  }

  async function handleCancelRequest(reqId: number) {
    setBusy(true);
    setError(null);
    try {
      await emergencyOrchApi.cancelPreArrivalRequest(c.id, reqId, "Cancelled from Patient Emergency Workspace");
      setOkMsg("Pre-arrival request cancelled.");
      await loadDiscovery();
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
  const acceptedExists = Boolean(c.hospital) || Boolean(workspace.confirmed_receiving_hospital) || requests.some((r) => r.status === "ACCEPTED");

  return (
    <div className="space-y-5">
      {error && <Banner>{error}</Banner>}
      {okMsg && (
        <div className="rounded-lg border border-emerald-200 bg-emerald-50 px-3 py-2 text-xs text-emerald-900">
          {okMsg}
        </div>
      )}

      {/* 1. Explicit Pre-Arrival Information Sharing Control */}
      <div className="card p-5 space-y-3 text-xs">
        <h2 className="font-display text-lg font-bold text-navy-900">Pre-Arrival Information Sharing Control</h2>
        <p className="text-navy-900/65">
          Only explicitly approved categories and selected records are visible to recipient hospitals. You may revoke sharing anytime.
        </p>

        {canShare ? (
          <div className="space-y-3">
            <div className="flex flex-wrap gap-2">
              {SHARE_CATEGORIES.map((cat) => (
                <label key={cat.key} className="flex items-center gap-1.5 rounded border border-navy-900/15 bg-slate-50 px-2.5 py-1">
                  <input
                    type="checkbox"
                    checked={approvedCats.includes(cat.key)}
                    onChange={() =>
                      setApprovedCats((prev) => (prev.includes(cat.key) ? prev.filter((x) => x !== cat.key) : [...prev, cat.key]))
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
                          setApprovedReportIds((prev) => (prev.includes(rep.id) ? prev.filter((x) => x !== rep.id) : [...prev, rep.id]))
                        }
                      />
                      <span>{rep.title} ({rep.report_type})</span>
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
              <div key={g.id} className="flex flex-wrap items-center justify-between gap-2 rounded border border-emerald-200 bg-emerald-50/50 p-2">
                <span>
                  <strong>{g.recipient_hospital_name || `Hospital #${g.recipient_hospital_id}`}</strong> · Categories:{" "}
                  {g.approved_categories.join(", ")}
                </span>
                {canShare && (
                  <button type="button" onClick={() => handleRevokeGrant(g.id)} disabled={busy} className="text-coral-700 font-semibold hover:underline">
                    Revoke Sharing
                  </button>
                )}
              </div>
            ))}
          </div>
        )}
      </div>

      {/* 2. Nearby Verified Hospital Discovery + Pre-Arrival Request Dispatch */}
      <div className="card p-5 space-y-4 text-xs">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h2 className="font-display text-lg font-bold text-navy-900">Verified Hospital Discovery & Pre-Arrival Request</h2>
            <p className="text-navy-900/60">{discovery?.disclaimer}</p>
          </div>
          <div className="flex flex-wrap gap-2">
            <input
              className="input text-xs w-36"
              placeholder="Filter city…"
              value={cityFilter}
              onChange={(e) => setCityFilter(e.target.value)}
            />
            <input
              className="input text-xs w-40"
              placeholder="Capability (e.g. STROKE)"
              value={capabilityFilter}
              onChange={(e) => setCapabilityFilter(e.target.value)}
            />
            <button type="button" onClick={loadDiscovery} disabled={loadingHosp} className="btn-secondary text-xs">
              {loadingHosp ? "Searching…" : "Refresh Hospitals"}
            </button>
          </div>
        </div>

        <form onSubmit={handleSendPreArrival} className="space-y-3">
          <div className="space-y-2 max-h-80 overflow-y-auto">
            {(discovery?.hospitals || []).map((h: DiscoveredHospitalItem) => {
              const checked = selectedHospitalIds.includes(h.hospital_id);
              const hasActiveGrant = activeGrants.some((g) => g.recipient_hospital_id === h.hospital_id);
              return (
                <div
                  key={h.hospital_id}
                  className={`rounded-lg border p-3 transition ${checked ? "border-teal-600 bg-teal-50/40" : "border-navy-900/10 bg-white"}`}
                >
                  <div className="flex flex-wrap items-start justify-between gap-2">
                    <label className="flex items-start gap-2 cursor-pointer">
                      <input
                        type="checkbox"
                        checked={checked}
                        disabled={acceptedExists || !canTrigger}
                        onChange={() => toggleHosp(h.hospital_id)}
                        className="mt-0.5"
                      />
                      <div>
                        <p className="font-bold text-sm text-navy-900">{h.hospital_name}</p>
                        <p className="text-navy-900/60">
                          {h.city || "City unknown"} · {h.address || "Address N/A"}
                        </p>
                      </div>
                    </label>
                    <div className="text-right space-y-1">
                      <span className="pill bg-navy-900/5 text-navy-900 font-semibold">
                        {h.distance_km != null ? `${h.distance_km} km straight-line` : "Distance unavailable"}
                      </span>
                      <span className={`block text-[10px] font-bold ${
                        h.readiness_status === "FRESH" ? "text-emerald-700" :
                        h.readiness_status === "STALE" ? "text-amber-700" : "text-navy-900/50"
                      }`}>
                        Readiness: {h.readiness_status}
                      </span>
                    </div>
                  </div>

                  <div className="mt-2 flex flex-wrap items-center justify-between gap-2 text-[11px] text-navy-900/70">
                    <div>
                      Capabilities:{" "}
                      {h.verified_capabilities.length
                        ? h.verified_capabilities.map((cap) => cap.name).join(", ")
                        : "None verified"}
                    </div>
                    {canShare && (
                      <button
                        type="button"
                        onClick={() => handleGrantHospitalShare(h.hospital_id)}
                        className="text-teal-700 font-semibold hover:underline"
                      >
                        {hasActiveGrant ? "Update Shared Packet" : "Share Emergency Packet with This Hospital"}
                      </button>
                    )}
                  </div>
                </div>
              );
            })}
            {!discovery?.hospitals.length && !loadingHosp && (
              <div className="rounded border border-dashed border-navy-900/20 p-5 text-center text-navy-900/55">
                No verified, operationally active hospitals match the current filter criteria.
              </div>
            )}
          </div>

          {!acceptedExists && canTrigger && (discovery?.hospitals.length || 0) > 0 && (
            <div className="rounded-lg border border-navy-900/10 bg-slate-50 p-3 space-y-2.5">
              <div className="grid gap-2 sm:grid-cols-2">
                <div>
                  <label className="font-semibold text-navy-900 block mb-1">Request Type</label>
                  <select className="input text-xs" value={requestType} onChange={(e) => setRequestType(e.target.value)}>
                    <option value="GENERAL_EMERGENCY">General Emergency Reception (Hospital Determines Bed/Specialty)</option>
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
              {canShare && (
                <label className="flex items-center gap-2 font-medium text-navy-900/80">
                  <input type="checkbox" checked={shareOnSubmit} onChange={(e) => setShareOnSubmit(e.target.checked)} />
                  <span>Also authorize approved emergency information sharing with selected hospital(s)</span>
                </label>
              )}
              {shareOnSubmit && reviewedPackets?.map(({ hospital_name, packet }) => (
                <details key={packet.recipient_hospital_id} open className="rounded border border-navy-900/10 p-2">
                  <summary>Information for {hospital_name}</summary>
                  <pre className="max-h-72 overflow-auto whitespace-pre-wrap break-words">{JSON.stringify(packet, null, 2)}</pre>
                </details>
              ))}
              <button
                type="submit"
                disabled={busy || selectedHospitalIds.length === 0}
                className="btn-primary text-xs w-full py-2 font-bold"
              >
                {busy
                  ? "Sending Pre-Arrival Requests…"
                  : canShare && shareOnSubmit && !reviewedPackets
                    ? "Preview information to share"
                    : `Send Pre-Arrival Request to ${selectedHospitalIds.length} Selected Hospital(s)`}
              </button>
            </div>
          )}
        </form>
      </div>

      {/* 3. Hospital Pre-Arrival Response Timeline */}
      {requests.length > 0 && (
        <div className="card p-5 space-y-3 text-xs">
          <h3 className="font-display text-base font-bold text-navy-900">Hospital Pre-Arrival Responses ({requests.length})</h3>
          {requests.map((r: ReferralItem) => (
            <div key={r.id} className="rounded-lg border border-navy-900/10 p-3 space-y-2">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div>
                  <span className="font-bold text-navy-900">{r.hospital_name || `Hospital #${r.hospital_id}`}</span>
                  <span className="ml-2 text-navy-900/55">Ref {r.request_reference} · {r.requested_resource_type}</span>
                </div>
                <span className={`pill text-[10px] font-bold ${
                  r.status === "ACCEPTED" ? "bg-emerald-100 text-emerald-800" :
                  r.status === "DECLINED" ? "bg-rose-100 text-rose-800" :
                  r.status === "CLARIFICATION_REQUIRED" ? "bg-amber-100 text-amber-800" :
                  r.status === "CANCELLED" ? "bg-slate-200 text-slate-700" : "bg-sky-100 text-sky-800"
                }`}>
                  {r.status}
                </span>
              </div>

              {r.decline_reason_code && (
                <p className="text-rose-700">Decline reason: {r.decline_reason_code}</p>
              )}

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
                  <button type="button" onClick={() => handleClarifyReply(r.id)} disabled={busy} className="btn-primary text-xs">
                    Send Reply
                  </button>
                </div>
              )}

              {["SENT", "REVIEWING", "CLARIFICATION_REQUIRED"].includes(r.status) && canTrigger && (
                <div className="flex justify-between items-center pt-1">
                  <span className="text-navy-900/50">Sent {timeAgo(r.requested_at || r.created_at)}</span>
                  <button type="button" onClick={() => handleCancelRequest(r.id)} disabled={busy} className="text-coral-700 font-semibold hover:underline">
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
