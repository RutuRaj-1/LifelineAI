import { useCallback, useEffect, useState } from "react";
import {
  adminApi,
  api,
  ApiError,
  DoctorCredentialItem,
  HospitalCapability,
  HospitalOnboardingApplicationItem,
  HospitalProfile,
  VerificationEventItem,
} from "../lib/api";
import Banner from "../components/Banner";

type AdminTab = "applications" | "hospitals" | "credentials" | "audit";

export default function AdminConsole() {
  const [tab, setTab] = useState<AdminTab>("applications");
  const [applications, setApplications] = useState<HospitalOnboardingApplicationItem[]>([]);
  const [hospitals, setHospitals] = useState<HospitalProfile[]>([]);
  const [pendingCaps, setPendingCaps] = useState<HospitalCapability[]>([]);
  const [credentials, setCredentials] = useState<DoctorCredentialItem[]>([]);
  const [events, setEvents] = useState<VerificationEventItem[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [actionNotes, setActionNotes] = useState<Record<number, string>>({});

  const loadAll = useCallback(async () => {
    setError(null);
    try {
      const [apps, hosps, revs, creds, evs] = await Promise.all([
        adminApi.listApplications(),
        adminApi.listHospitals(),
        adminApi.listPendingReviews(),
        adminApi.listDoctorCredentials(),
        adminApi.listVerificationEvents(),
      ]);
      setApplications(apps);
      setHospitals(hosps);
      setPendingCaps(revs.pending_capabilities || []);
      setCredentials(creds);
      setEvents(evs);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to load admin governance queues");
    }
  }, []);

  useEffect(() => {
    loadAll();
  }, [loadAll]);

  async function downloadWithAuth(path: string, filename: string) {
    const token = api.getToken();
    const res = await fetch(`/api${path}`, {
      headers: token ? { Authorization: `Bearer ${token}` } : {},
    });
    if (!res.ok) {
      setError("Failed to download private verification evidence");
      return;
    }
    const blob = await res.blob();
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = filename;
    a.click();
    URL.revokeObjectURL(url);
  }

  async function runAction(fn: () => Promise<unknown>, successMsg: string) {
    setError(null);
    setNotice(null);
    try {
      await fn();
      setNotice(successMsg);
      await loadAll();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Administrative action failed");
    }
  }

  return (
    <div className="mx-auto max-w-7xl px-4 py-8 sm:px-6 space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-navy-900/10 pb-4">
        <div>
          <h1 className="font-display text-2xl font-bold text-navy-900">
            Platform Governance & Verification Console
          </h1>
          <p className="text-xs text-navy-900/60">
            Institutional Onboarding Review · Hospital Verification & Suspension · Doctor Credential Approval
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          {([
            ["applications", `Applications (${applications.filter((a) => ["SUBMITTED", "UNDER_REVIEW", "CLARIFICATION_REQUIRED"].includes(a.status)).length})`],
            ["hospitals", `Hospitals & Caps (${hospitals.length})`],
            ["credentials", `Doctor Credentials (${credentials.filter((c) => ["PENDING_REVIEW", "UNDER_REVIEW"].includes(c.status)).length})`],
            ["audit", `Audit Trail (${events.length})`],
          ] as [AdminTab, string][]).map(([key, label]) => (
            <button
              key={key}
              onClick={() => setTab(key)}
              className={`rounded-lg px-3 py-1.5 text-xs font-semibold transition ${
                tab === key ? "bg-teal-700 text-white" : "bg-navy-900/5 text-navy-900/70"
              }`}
            >
              {label}
            </button>
          ))}
        </div>
      </div>

      {error && <Banner>{error}</Banner>}
      {notice && (
        <div className="rounded-lg border border-emerald-200 bg-emerald-50 px-4 py-2.5 text-xs font-medium text-emerald-900">
          ✓ {notice}
        </div>
      )}

      {tab === "applications" && (
        <div className="space-y-4">
          {applications.length === 0 && (
            <p className="card p-6 text-center text-xs text-navy-900/50">No hospital onboarding applications submitted yet.</p>
          )}
          {applications.map((app) => (
            <div key={app.id} className="card p-5 space-y-3">
              <div className="flex flex-wrap items-start justify-between gap-3">
                <div>
                  <h3 className="font-semibold text-base text-navy-900">{app.institution_name}</h3>
                  <p className="text-xs text-navy-900/60 font-mono">
                    {app.application_reference} · Reg: {app.registration_number} · Auth: {app.licensing_authority}
                  </p>
                  <p className="text-xs text-navy-900/70 mt-1">
                    {app.address_line}, {app.city}, {app.state} {app.postal_code} · {app.official_email} · {app.official_phone}
                  </p>
                  <p className="text-xs text-navy-900/60">
                    Applicant: {app.applicant_full_name || app.applicant_email} ({app.applicant_designation})
                  </p>
                </div>
                <span className="pill bg-navy-900/10 text-navy-900 font-semibold">{app.status}</span>
              </div>

              {(app.documents || []).length > 0 && (
                <div className="rounded bg-navy-900/5 p-3 space-y-1.5">
                  <p className="text-[11px] font-semibold uppercase tracking-wide text-navy-900/60">Supporting Verification Evidence</p>
                  {(app.documents || []).map((doc) => (
                    <div key={doc.id} className="flex items-center justify-between text-xs">
                      <span>{doc.document_type}: {doc.title} ({doc.original_filename})</span>
                      <button
                        type="button"
                        onClick={() => downloadWithAuth(`/institution-onboarding/documents/${doc.id}/download`, doc.original_filename)}
                        className="text-teal-700 hover:underline font-medium"
                      >
                        Inspect Document ↓
                      </button>
                    </div>
                  ))}
                </div>
              )}

              {app.clarification_response && (
                <p className="text-xs bg-sky-50 border border-sky-200 rounded p-2 text-sky-900">
                  <span className="font-semibold">Applicant Clarification Response:</span> {app.clarification_response}
                </p>
              )}

              {["SUBMITTED", "UNDER_REVIEW", "CLARIFICATION_REQUIRED"].includes(app.status) && (
                <div className="space-y-2 border-t border-navy-900/10 pt-3">
                  <input
                    className="input text-xs"
                    placeholder="Review notes / clarification request / rejection reason..."
                    value={actionNotes[app.id] || ""}
                    onChange={(e) => setActionNotes((prev) => ({ ...prev, [app.id]: e.target.value }))}
                  />
                  <div className="flex flex-wrap gap-2">
                    {app.status === "SUBMITTED" && (
                      <button
                        type="button"
                        onClick={() => runAction(() => adminApi.startReview(app.id, actionNotes[app.id]), "Moved to UNDER_REVIEW")}
                        className="btn-secondary text-xs"
                      >
                        Start Review
                      </button>
                    )}
                    {["SUBMITTED", "UNDER_REVIEW"].includes(app.status) && (
                      <>
                        <button
                          type="button"
                          onClick={() => runAction(() => adminApi.approveApplication(app.id, actionNotes[app.id]), `Approved ${app.institution_name}`)}
                          className="btn-primary text-xs"
                        >
                          Approve & Activate Hospital
                        </button>
                        <button
                          type="button"
                          onClick={() => runAction(
                            () => adminApi.requestClarification(app.id, actionNotes[app.id] || "Additional license clarification required."),
                            "Clarification requested from applicant"
                          )}
                          className="btn-secondary text-xs"
                        >
                          Request Clarification
                        </button>
                      </>
                    )}
                    <button
                      type="button"
                      onClick={() => runAction(
                        () => adminApi.rejectApplication(app.id, actionNotes[app.id] || "Verification requirements not satisfied."),
                        "Application rejected"
                      )}
                      className="rounded-lg bg-rose-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-rose-700"
                    >
                      Reject Application
                    </button>
                  </div>
                </div>
              )}
            </div>
          ))}
        </div>
      )}

      {tab === "hospitals" && (
        <div className="space-y-6">
          <div className="space-y-3">
            <h2 className="font-display text-base font-semibold text-navy-900">Registered Institutions</h2>
            {hospitals.map((h) => (
              <div key={h.id} className="card p-4 flex flex-wrap items-center justify-between gap-3">
                <div>
                  <p className="font-semibold text-navy-900">{h.name} (#{h.id})</p>
                  <p className="text-xs text-navy-900/60">
                    {h.city} · Status: <span className="font-semibold">{h.status}</span> · Operational: <span className="font-semibold">{h.operational_status || "ACTIVE"}</span>
                  </p>
                </div>
                <div className="flex items-center gap-2">
                  {h.status !== "SUSPENDED" ? (
                    <button
                      type="button"
                      onClick={() => runAction(() => adminApi.suspendHospital(h.id, "Suspended during compliance audit."), `${h.name} suspended`)}
                      className="rounded-lg bg-rose-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-rose-700"
                    >
                      Suspend Institution
                    </button>
                  ) : (
                    <button
                      type="button"
                      onClick={() => runAction(() => adminApi.restoreHospital(h.id, "Restored after compliance clearance."), `${h.name} restored`)}
                      className="btn-primary text-xs"
                    >
                      Restore Institution
                    </button>
                  )}
                </div>
              </div>
            ))}
          </div>

          <div className="space-y-3">
            <h2 className="font-display text-base font-semibold text-navy-900">Pending Clinical Capability Claims</h2>
            {pendingCaps.length === 0 && <p className="text-xs text-navy-900/50">No pending capabilities to review.</p>}
            {pendingCaps.map((cap) => (
              <div key={cap.id} className="card p-4 flex flex-wrap items-center justify-between gap-3">
                <div>
                  <p className="font-semibold text-sm text-navy-900">{cap.capability_name} ({cap.capability_code})</p>
                  <p className="text-xs text-navy-900/60">Hospital #{cap.hospital_id} · {cap.capability_category} · {cap.verification_status}</p>
                </div>
                <div className="flex gap-2">
                  <button
                    type="button"
                    onClick={() => runAction(() => adminApi.verifyCapability(cap.id, "Verified by admin"), "Capability verified")}
                    className="btn-primary text-xs"
                  >
                    Verify
                  </button>
                  <button
                    type="button"
                    onClick={() => runAction(() => adminApi.rejectCapability(cap.id, "Rejected by admin"), "Capability rejected")}
                    className="btn-secondary text-xs"
                  >
                    Reject
                  </button>
                </div>
              </div>
            ))}
          </div>
        </div>
      )}

      {tab === "credentials" && (
        <div className="space-y-3">
          {credentials.length === 0 && (
            <p className="card p-6 text-center text-xs text-navy-900/50">No doctor clinical credential submissions recorded yet.</p>
          )}
          {credentials.map((cred) => (
            <div key={cred.id} className="card p-5 space-y-3">
              <div className="flex flex-wrap items-start justify-between gap-3">
                <div>
                  <p className="font-semibold text-navy-900">
                    {cred.doctor_name || `Doctor #${cred.doctor_id}`} · {cred.specialty} ({cred.qualification})
                  </p>
                  <p className="text-xs text-navy-900/60">
                    Hospital: {cred.hospital_name || `#${cred.hospital_id}`} · Reg #{cred.medical_registration_number} ({cred.issuing_council_or_authority})
                  </p>
                </div>
                <span className="pill bg-navy-900/10 text-navy-900 font-semibold">{cred.status}</span>
              </div>
              {cred.has_evidence_file && (
                <button
                  type="button"
                  onClick={() => downloadWithAuth(`/admin/doctor-credentials/${cred.id}/evidence`, cred.evidence_filename || "credential.pdf")}
                  className="text-xs font-medium text-teal-700 hover:underline"
                >
                  Inspect Credential Evidence ({cred.evidence_filename}) ↓
                </button>
              )}
              {["PENDING_REVIEW", "UNDER_REVIEW"].includes(cred.status) && (
                <div className="flex flex-wrap gap-2 pt-2 border-t border-navy-900/10">
                  <button
                    type="button"
                    onClick={() => runAction(() => adminApi.verifyCredential(cred.id, "Verified medical registration."), "Doctor credential verified")}
                    className="btn-primary text-xs"
                  >
                    Verify Clinical Authority
                  </button>
                  <button
                    type="button"
                    onClick={() => runAction(() => adminApi.rejectCredential(cred.id, "Medical license documentation insufficient."), "Doctor credential rejected")}
                    className="btn-secondary text-xs"
                  >
                    Reject
                  </button>
                </div>
              )}
              {cred.status === "VERIFIED" && (
                <button
                  type="button"
                  onClick={() => runAction(() => adminApi.suspendCredential(cred.id, "Clinical credential suspended pending review."), "Doctor credential suspended")}
                  className="rounded-lg bg-rose-600 px-3 py-1 text-xs font-semibold text-white"
                >
                  Suspend Clinical Authority
                </button>
              )}
            </div>
          ))}
        </div>
      )}

      {tab === "audit" && (
        <div className="card divide-y divide-navy-900/10">
          {events.length === 0 && (
            <p className="p-6 text-center text-xs text-navy-900/50">No institutional verification events logged yet.</p>
          )}
          {events.map((ev) => (
            <div key={ev.id} className="p-3.5 text-xs flex flex-wrap items-center justify-between gap-2">
              <div>
                <span className="font-semibold text-navy-900">{ev.event_type}</span>
                {ev.notes && <span className="ml-2 text-navy-900/70">{ev.notes}</span>}
              </div>
              <span className="font-mono text-[11px] text-navy-900/50">
                {ev.previous_status || "—"} → {ev.new_status || "—"}
              </span>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
