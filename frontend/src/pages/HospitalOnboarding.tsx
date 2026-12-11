import { FormEvent, useCallback, useEffect, useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import {
  api,
  ApiError,
  HospitalOnboardingApplicationItem,
  hospitalStaffApi,
  onboardingApi,
} from "../lib/api";
import { ROLE_HOME, useAuth } from "../lib/auth";
import Banner from "../components/Banner";

const STATUS_BADGE: Record<string, string> = {
  DRAFT: "bg-slate-100 text-slate-700",
  SUBMITTED: "bg-sky-100 text-sky-800",
  UNDER_REVIEW: "bg-amber-100 text-amber-800",
  CLARIFICATION_REQUIRED: "bg-orange-100 text-orange-800",
  APPROVED: "bg-emerald-100 text-emerald-800",
  REJECTED: "bg-rose-100 text-rose-800",
  WITHDRAWN: "bg-slate-200 text-slate-600",
};

export default function HospitalOnboarding({ mode = "apply" }: { mode?: "apply" | "accept-invite" }) {
  const { me, refreshMe } = useAuth();
  const nav = useNavigate();
  const [searchParams] = useSearchParams();
  const [tab, setTab] = useState<"apply" | "accept-invite">(mode);
  const [apps, setApps] = useState<HospitalOnboardingApplicationItem[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  // Onboarding application form
  const [form, setForm] = useState({
    institution_name: "",
    legal_entity_name: "",
    hospital_type: "GENERAL",
    registration_number: "",
    licensing_authority: "",
    official_email: "",
    official_phone: "",
    emergency_contact_phone: "",
    address_line: "",
    city: "",
    state: "",
    postal_code: "",
    country: "India",
    website: "",
    applicant_full_name: "",
    applicant_designation: "Hospital Administrator",
    applicant_email: "",
    applicant_phone: "",
    applicant_password: "",
    application_notes: "",
  });
  const [creatingApp, setCreatingApp] = useState(false);

  // Document upload per application
  const [selectedAppId, setSelectedAppId] = useState<number | null>(null);
  const [docType, setDocType] = useState("REGISTRATION_CERTIFICATE");
  const [docTitle, setDocTitle] = useState("Institutional Registration Certificate");
  const [docFile, setDocFile] = useState<File | null>(null);
  const [uploadingDoc, setUploadingDoc] = useState(false);

  // Clarification response
  const [clarText, setClarText] = useState("");
  const [submittingClar, setSubmittingClar] = useState(false);

  // Staff Invite Acceptance
  const [inviteToken, setInviteToken] = useState(searchParams.get("token") || "");
  const [inviteFullName, setInviteFullName] = useState("");
  const [invitePassword, setInvitePassword] = useState("");
  const [invitePhone, setInvitePhone] = useState("");
  const [inviteSpecialty, setInviteSpecialty] = useState("");
  const [inviteQualification, setInviteQualification] = useState("");
  const [acceptingInvite, setAcceptingInvite] = useState(false);

  useEffect(() => {
    setTab(mode);
  }, [mode]);

  const loadApplications = useCallback(async () => {
    if (!me) {
      setApps([]);
      return;
    }
    setLoading(true);
    try {
      const list = await onboardingApi.listMyApplications();
      setApps(list);
      if (list.length > 0) {
        setSelectedAppId((prev) => prev || list[0].id);
      }
    } catch {
      // Unauthenticated or non-applicant without applications
    } finally {
      setLoading(false);
    }
  }, [me]);

  useEffect(() => {
    loadApplications();
  }, [loadApplications]);

  function setField<K extends keyof typeof form>(k: K, val: string) {
    setForm((prev) => ({ ...prev, [k]: val }));
  }

  async function handleCreateDraft(e: FormEvent) {
    e.preventDefault();
    setError(null);
    setNotice(null);
    setCreatingApp(true);
    try {
      const payload: Record<string, unknown> = {
        institution_name: form.institution_name,
        legal_entity_name: form.legal_entity_name || undefined,
        hospital_type: form.hospital_type,
        registration_number: form.registration_number,
        licensing_authority: form.licensing_authority,
        official_email: form.official_email,
        official_phone: form.official_phone,
        emergency_contact_phone: form.emergency_contact_phone || undefined,
        address_line: form.address_line,
        city: form.city,
        state: form.state,
        postal_code: form.postal_code,
        country: form.country,
        website: form.website || undefined,
        applicant_designation: form.applicant_designation,
        applicant_phone: form.applicant_phone || undefined,
        application_notes: form.application_notes || undefined,
      };
      if (!me) {
        payload.applicant_full_name = form.applicant_full_name;
        payload.applicant_email = form.applicant_email;
        payload.applicant_password = form.applicant_password;
      }
      const res = await onboardingApi.createApplication(payload);
      if (res.access_token) {
        api.setToken(res.access_token);
        await refreshMe();
      }
      setNotice(`Draft ${res.application.application_reference} created. Upload required verification documents, then submit for review.`);
      setSelectedAppId(res.application.id);
      await loadApplications();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to create onboarding draft");
    } finally {
      setCreatingApp(false);
    }
  }

  async function handleUploadDoc(e: FormEvent) {
    e.preventDefault();
    if (!selectedAppId || !docFile) return;
    setError(null);
    setUploadingDoc(true);
    try {
      const fd = new FormData();
      fd.append("document_type", docType);
      fd.append("title", docTitle || docFile.name);
      fd.append("file", docFile);
      await onboardingApi.uploadDocument(selectedAppId, fd);
      setDocFile(null);
      setNotice("Verification document uploaded cleanly.");
      await loadApplications();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Document upload failed");
    } finally {
      setUploadingDoc(false);
    }
  }

  const [creatingHospital, setCreatingHospital] = useState(false);

  async function handleCreateHospital(appId: number) {
    setCreatingHospital(true);
    setError(null);
    try {
      const updated = await onboardingApi.createHospitalProfile(appId);
      setNotice(`Hospital profile created for ${updated.institution_name}.`);
      await loadApplications();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Hospital profile creation failed");
    } finally {
      setCreatingHospital(false);
    }
  }

  async function handleSubmitApplication(appId: number) {
    setError(null);
    try {
      const updated = await onboardingApi.submitApplication(appId);
      setNotice(`Application ${updated.application_reference} submitted for platform administrator verification.`);
      await loadApplications();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Submission failed");
    }
  }

  async function handleRespondClarification(e: FormEvent, appId: number) {
    e.preventDefault();
    if (!clarText.trim()) return;
    setError(null);
    setSubmittingClar(true);
    try {
      await onboardingApi.respondClarification(appId, clarText.trim());
      setClarText("");
      setNotice("Clarification submitted. Application returned to verification queue.");
      await loadApplications();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to send clarification response");
    } finally {
      setSubmittingClar(false);
    }
  }

  async function handleAcceptInvite(e: FormEvent) {
    e.preventDefault();
    if (!inviteToken.trim()) return;
    setError(null);
    setAcceptingInvite(true);
    try {
      const res = await hospitalStaffApi.acceptInvitation({
        token: inviteToken.trim(),
        full_name: inviteFullName.trim() || undefined,
        password: invitePassword || undefined,
        phone: invitePhone.trim() || undefined,
        specialty: inviteSpecialty.trim() || undefined,
        qualification: inviteQualification.trim() || undefined,
      });
      api.setToken(res.access_token);
      const updatedMe = await refreshMe();
      setNotice(`Staff invitation accepted! Assigned role: ${res.membership.staff_role}.`);
      nav(ROLE_HOME[(updatedMe || res.user).role]);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to accept invitation");
    } finally {
      setAcceptingInvite(false);
    }
  }

  const selectedApp = apps.find((a) => a.id === selectedAppId) || apps[0] || null;

  return (
    <div className="mx-auto max-w-5xl px-4 py-8 sm:px-6 space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-navy-900/10 pb-4">
        <div>
          <h1 className="font-display text-2xl font-bold text-navy-900">
            Hospital Institutional Onboarding & Staff Activation
          </h1>
          <p className="text-xs text-navy-900/60">
            Verified institutions, clinical staff invitations, and audited governance
          </p>
        </div>
        <div className="flex items-center gap-2">
          <button
            onClick={() => setTab("apply")}
            className={`rounded-lg px-3.5 py-1.5 text-xs font-semibold transition ${
              tab === "apply" ? "bg-teal-700 text-white" : "bg-navy-900/5 text-navy-900/70"
            }`}
          >
            Hospital Onboarding Application
          </button>
          <button
            onClick={() => setTab("accept-invite")}
            className={`rounded-lg px-3.5 py-1.5 text-xs font-semibold transition ${
              tab === "accept-invite" ? "bg-teal-700 text-white" : "bg-navy-900/5 text-navy-900/70"
            }`}
          >
            Accept Staff Invitation
          </button>
          {!me && (
            <Link to="/login" className="btn-secondary text-xs">
              Sign in
            </Link>
          )}
        </div>
      </div>

      {error && <Banner>{error}</Banner>}
      {notice && (
        <div className="rounded-lg border border-emerald-200 bg-emerald-50 px-4 py-3 text-xs font-medium text-emerald-900">
          ✓ {notice}
        </div>
      )}

      {me?.role === "hospital" && (
        <div className="rounded-lg border border-teal-200 bg-teal-50 p-4 flex items-center justify-between">
          <div>
            <p className="text-sm font-semibold text-teal-900">Your institution is verified and active.</p>
            <p className="text-xs text-teal-800/80">Proceed to Hospital Operations & Staff Management.</p>
          </div>
          <button onClick={() => nav("/hospital")} className="btn-primary text-xs">
            Open Hospital Dashboard →
          </button>
        </div>
      )}

      {tab === "accept-invite" ? (
        <form onSubmit={handleAcceptInvite} className="card p-6 space-y-4 max-w-xl mx-auto">
          <h2 className="font-display text-lg font-semibold text-navy-900">Accept Hospital Staff Invitation</h2>
          <p className="text-xs text-navy-900/60">
            Enter your single-use staff invitation token provided by your Hospital Administrator. If you do not yet have an
            account for the invited email address, set a password below to activate your staff membership.
          </p>
          <div>
            <label className="label">Invitation Token</label>
            <input
              className="input font-mono text-xs"
              required
              placeholder="Paste single-use invitation token"
              value={inviteToken}
              onChange={(e) => setInviteToken(e.target.value)}
            />
          </div>
          {!me && (
            <>
              <div>
                <label className="label">Full Name (new staff account)</label>
                <input
                  className="input"
                  placeholder="Optional if overriding invited name"
                  value={inviteFullName}
                  onChange={(e) => setInviteFullName(e.target.value)}
                />
              </div>
              <div>
                <label className="label">Account Password (minimum 8 chars)</label>
                <input
                  className="input"
                  type="password"
                  minLength={8}
                  required
                  value={invitePassword}
                  onChange={(e) => setInvitePassword(e.target.value)}
                />
              </div>
              <div>
                <label className="label">Phone</label>
                <input
                  className="input"
                  placeholder="+91-..."
                  value={invitePhone}
                  onChange={(e) => setInvitePhone(e.target.value)}
                />
              </div>
            </>
          )}
          <div className="grid gap-3 sm:grid-cols-2">
            <div>
              <label className="label">Doctor Specialty (if invited as DOCTOR)</label>
              <input
                className="input"
                placeholder="e.g. Cardiology"
                value={inviteSpecialty}
                onChange={(e) => setInviteSpecialty(e.target.value)}
              />
            </div>
            <div>
              <label className="label">Qualification (if DOCTOR)</label>
              <input
                className="input"
                placeholder="e.g. MD, DM"
                value={inviteQualification}
                onChange={(e) => setInviteQualification(e.target.value)}
              />
            </div>
          </div>
          <button type="submit" disabled={acceptingInvite} className="btn-primary w-full">
            {acceptingInvite ? "Activating Membership…" : "Accept Invitation & Activate Access"}
          </button>
        </form>
      ) : (
        <div className="grid gap-6 lg:grid-cols-2">
          {/* Existing applications tracker (when signed in) */}
          <div className="space-y-4">
            <h2 className="font-display text-lg font-semibold text-navy-900">
              {me ? "Your Onboarding Applications" : "Onboarding Verification Lifecycle"}
            </h2>
            {!me && (
              <div className="card p-5 text-xs text-navy-900/75 space-y-2">
                <p className="font-semibold text-navy-900">How Institutional Verification Works</p>
                <ol className="list-decimal list-inside space-y-1">
                  <li>Submit institutional legal, registration, and contact details (creates an isolated applicant account).</li>
                  <li>Upload supporting verification documents (Registration Certificate, Clinical License, Authorization).</li>
                  <li>Submit application for Platform Administrator review & respond to any clarification requests.</li>
                  <li>Once approved, your hospital is provisioned clean & your account activates as initial HOSPITAL_ADMIN.</li>
                </ol>
              </div>
            )}

            {me && loading && <p className="text-xs text-navy-900/50">Loading applications…</p>}
            {me && apps.map((app) => (
              <div
                key={app.id}
                onClick={() => setSelectedAppId(app.id)}
                className={`card p-4 cursor-pointer space-y-2 transition ${
                  selectedApp?.id === app.id ? "ring-2 ring-teal-600" : ""
                }`}
              >
                <div className="flex items-center justify-between gap-2">
                  <div>
                    <p className="font-semibold text-navy-900">{app.institution_name}</p>
                    <p className="text-[11px] font-mono text-navy-900/55">
                      {app.application_reference} · Reg #{app.registration_number}
                    </p>
                  </div>
                  <span className={`rounded-full px-2.5 py-0.5 text-[11px] font-semibold ${STATUS_BADGE[app.status] || "bg-slate-100"}`}>
                    {app.status}
                  </span>
                </div>
                <p className="text-xs text-navy-900/70">
                  {app.city}, {app.state} · Evidence Docs: {app.document_count}
                </p>
                {app.clarification_request_notes && app.status === "CLARIFICATION_REQUIRED" && (
                  <div className="rounded bg-orange-50 border border-orange-200 p-2.5 text-xs text-orange-900">
                    <span className="font-semibold">Admin Clarification Needed:</span> {app.clarification_request_notes}
                  </div>
                )}
                {app.rejection_reason && app.status === "REJECTED" && (
                  <div className="rounded bg-rose-50 border border-rose-200 p-2.5 text-xs text-rose-900">
                    <span className="font-semibold">Rejection Reason:</span> {app.rejection_reason}
                  </div>
                )}
                {app.approved_hospital_id && app.status === "APPROVED" && (
                  <div className="rounded bg-emerald-50 border border-emerald-200 p-2.5 text-xs text-emerald-900 flex items-center justify-between">
                    <span>Approved & Provisioned as Hospital #{app.approved_hospital_id}.</span>
                    <button
                      type="button"
                      onClick={async (ev) => {
                        ev.stopPropagation();
                        await refreshMe();
                        nav("/hospital");
                      }}
                      className="btn-primary text-[11px] py-1 px-2"
                    >
                      Refresh Session →
                    </button>
                  </div>
                )}
              </div>
            ))}

            {/* Selected application document upload & submission controls */}
            {selectedApp && (
              <div className="card p-5 space-y-4">
                <div className="flex items-center justify-between">
                  <h3 className="font-semibold text-sm text-navy-900">
                    Hospital Profile — {selectedApp.application_reference}
                  </h3>
                  {selectedApp.status === "DRAFT" && !selectedApp.hospital_id && (
                    <button
                      type="button"
                      onClick={() => handleCreateHospital(selectedApp.id)}
                      disabled={creatingHospital}
                      className="btn-primary text-xs"
                    >
                      {creatingHospital ? "Creating hospital…" : "Create Hospital"}
                    </button>
                  )}
                </div>
                {selectedApp.hospital_id && selectedApp.status !== "APPROVED" && (
                  <p className="text-xs text-teal-900">Hospital profile created. Emergency referrals require institutional verification.</p>
                )}

                <details className="space-y-3">
                  <summary className="cursor-pointer text-xs font-semibold">Institutional verification</summary>
                  {["DRAFT", "CLARIFICATION_REQUIRED", "REJECTED"].includes(selectedApp.status) && (
                    <button type="button" onClick={() => handleSubmitApplication(selectedApp.id)} className="btn-secondary text-xs">
                      Submit for Verification
                    </button>
                  )}
                {(selectedApp.documents || []).length > 0 ? (
                  <ul className="space-y-1.5 text-xs">
                    {(selectedApp.documents || []).map((d) => (
                      <li key={d.id} className="flex items-center justify-between rounded bg-navy-900/5 px-3 py-1.5">
                        <span>
                          <span className="font-semibold">{d.document_type}:</span> {d.title} ({d.original_filename})
                        </span>
                        <span className="text-[11px] font-medium text-teal-800">{d.verification_status}</span>
                      </li>
                    ))}
                  </ul>
                ) : (
                  <p className="text-xs text-amber-800 bg-amber-50 rounded p-2">
                    Upload at least one verification document before submitting for review.
                  </p>
                )}

                {selectedApp.status !== "APPROVED" && selectedApp.status !== "WITHDRAWN" && (
                  <form onSubmit={handleUploadDoc} className="space-y-2 border-t border-navy-900/10 pt-3">
                    <p className="text-xs font-semibold text-navy-900">Upload Verification Document</p>
                    <div className="grid gap-2 sm:grid-cols-2">
                      <select className="input text-xs" value={docType} onChange={(e) => setDocType(e.target.value)}>
                        <option value="REGISTRATION_CERTIFICATE">Registration Certificate</option>
                        <option value="CLINICAL_LICENSE">Clinical Establishment License</option>
                        <option value="ACCREDITATION">Accreditation Certificate</option>
                        <option value="DIRECTOR_AUTHORIZATION">Director Authorization Letter</option>
                        <option value="FACILITY_PROOF">Facility Proof</option>
                        <option value="OTHER">Other Supporting Proof</option>
                      </select>
                      <input
                        className="input text-xs"
                        placeholder="Document title"
                        value={docTitle}
                        onChange={(e) => setDocTitle(e.target.value)}
                        required
                      />
                    </div>
                    <input
                      type="file"
                      accept=".pdf,.png,.jpg,.jpeg,.webp,.txt"
                      className="input text-xs"
                      onChange={(e) => setDocFile(e.target.files?.[0] || null)}
                      required
                    />
                    <button type="submit" disabled={uploadingDoc || !docFile} className="btn-secondary text-xs">
                      {uploadingDoc ? "Uploading…" : "Upload Verification Document"}
                    </button>
                  </form>
                )}
                </details>

                {selectedApp.status === "CLARIFICATION_REQUIRED" && (
                  <form onSubmit={(e) => handleRespondClarification(e, selectedApp.id)} className="space-y-2 border-t border-navy-900/10 pt-3">
                    <p className="text-xs font-semibold text-orange-900">Respond to Admin Clarification</p>
                    <textarea
                      className="input text-xs w-full"
                      rows={3}
                      required
                      placeholder="Provide clarification details or confirm newly uploaded evidence..."
                      value={clarText}
                      onChange={(e) => setClarText(e.target.value)}
                    />
                    <button type="submit" disabled={submittingClar} className="btn-primary text-xs">
                      {submittingClar ? "Sending…" : "Submit Clarification Response"}
                    </button>
                  </form>
                )}
              </div>
            )}
          </div>

          {/* New Onboarding Application Form */}
          <form onSubmit={handleCreateDraft} className="card p-6 space-y-3">
            <h2 className="font-display text-lg font-semibold text-navy-900">Start New Institutional Application</h2>
            <div className="grid gap-3 sm:grid-cols-2">
              <div>
                <label className="label">Institution Name *</label>
                <input className="input" required value={form.institution_name} onChange={(e) => setField("institution_name", e.target.value)} />
              </div>
              <div>
                <label className="label">Legal Entity Name</label>
                <input className="input" value={form.legal_entity_name} onChange={(e) => setField("legal_entity_name", e.target.value)} />
              </div>
              <div>
                <label className="label">Hospital Type *</label>
                <select className="input" value={form.hospital_type} onChange={(e) => setField("hospital_type", e.target.value)}>
                  <option value="GENERAL">General Hospital</option>
                  <option value="TERTIARY_CARE">Tertiary Care</option>
                  <option value="TRAUMA_CENTER">Trauma Center</option>
                  <option value="SPECIALTY">Specialty</option>
                  <option value="COMMUNITY">Community</option>
                </select>
              </div>
              <div>
                <label className="label">Registration Number *</label>
                <input className="input" required value={form.registration_number} onChange={(e) => setField("registration_number", e.target.value)} />
              </div>
              <div>
                <label className="label">Licensing Authority *</label>
                <input className="input" required placeholder="e.g. State Health Council" value={form.licensing_authority} onChange={(e) => setField("licensing_authority", e.target.value)} />
              </div>
              <div>
                <label className="label">Official Hospital Email *</label>
                <input className="input" type="email" required value={form.official_email} onChange={(e) => setField("official_email", e.target.value)} />
              </div>
              <div>
                <label className="label">Official Phone *</label>
                <input className="input" required value={form.official_phone} onChange={(e) => setField("official_phone", e.target.value)} />
              </div>
              <div>
                <label className="label">Emergency Desk Phone</label>
                <input className="input" value={form.emergency_contact_phone} onChange={(e) => setField("emergency_contact_phone", e.target.value)} />
              </div>
            </div>

            <div>
              <label className="label">Street Address *</label>
              <input className="input" required value={form.address_line} onChange={(e) => setField("address_line", e.target.value)} />
            </div>
            <div className="grid gap-3 sm:grid-cols-3">
              <div>
                <label className="label">City *</label>
                <input className="input" required value={form.city} onChange={(e) => setField("city", e.target.value)} />
              </div>
              <div>
                <label className="label">State *</label>
                <input className="input" required value={form.state} onChange={(e) => setField("state", e.target.value)} />
              </div>
              <div>
                <label className="label">Postal Code *</label>
                <input className="input" required value={form.postal_code} onChange={(e) => setField("postal_code", e.target.value)} />
              </div>
            </div>

            <div className="border-t border-navy-900/10 pt-3 grid gap-3 sm:grid-cols-2">
              <div>
                <label className="label">Applicant Designation *</label>
                <input className="input" required value={form.applicant_designation} onChange={(e) => setField("applicant_designation", e.target.value)} />
              </div>
              {!me && (
                <>
                  <div>
                    <label className="label">Applicant Full Name *</label>
                    <input className="input" required value={form.applicant_full_name} onChange={(e) => setField("applicant_full_name", e.target.value)} />
                  </div>
                  <div>
                    <label className="label">Applicant Login Email *</label>
                    <input className="input" type="email" required value={form.applicant_email} onChange={(e) => setField("applicant_email", e.target.value)} />
                  </div>
                  <div>
                    <label className="label">Applicant Password (min 8 chars) *</label>
                    <input className="input" type="password" minLength={8} required value={form.applicant_password} onChange={(e) => setField("applicant_password", e.target.value)} />
                  </div>
                </>
              )}
            </div>

            <div>
              <label className="label">Application Notes</label>
              <textarea className="input" rows={2} value={form.application_notes} onChange={(e) => setField("application_notes", e.target.value)} />
            </div>
            <button type="submit" disabled={creatingApp} className="btn-primary w-full">
              {creatingApp ? "Creating Application Draft…" : "Save Institutional Onboarding Draft"}
            </button>
          </form>
        </div>
      )}
    </div>
  );
}
