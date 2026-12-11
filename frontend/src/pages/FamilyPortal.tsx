import { useCallback, useEffect, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import {
  api,
  ApiError,
  CaseDetail,
  familyCareApi,
  householdApi,
  HouseholdCareOverviewResponse,
  HouseholdDetail,
  HouseholdInvitationItem,
  NotificationItem,
  PatientProfile,
} from "../lib/api";
import { useAuth } from "../lib/auth";
import { useEmergencyEvents } from "../lib/ws";
import Banner from "../components/Banner";
import MemberHealthWorkspace from "../components/family/MemberHealthWorkspace";

const REQUESTABLE_SCOPES = [
  "PROFILE_READ",
  "PRESCRIPTION_READ",
  "MEDICATION_REMINDER_READ",
  "MEDICATION_REMINDER_ACKNOWLEDGE",
  "APPOINTMENT_READ",
  "CARE_NOTE_READ",
  "CARE_NOTE_MANAGE",
  "CARE_TASK_READ",
  "CARE_TASK_COMPLETE",
  "EMERGENCY_TRIGGER",
  "EMERGENCY_STATUS_READ",
  "CARE_CONTINUITY_READ",
];

type TopView = "overview" | "member" | "households";

export default function FamilyPortal() {
  const { me } = useAuth();
  const { householdId: paramHhId, patientId: paramPatId } = useParams();
  const navigate = useNavigate();

  const [view, setView] = useState<TopView>(paramPatId ? "member" : "overview");
  const [households, setHouseholds] = useState<HouseholdDetail[]>([]);
  const [selectedHouseholdId, setSelectedHouseholdId] = useState<number | null>(paramHhId ? Number(paramHhId) : null);
  const [householdOverview, setHouseholdOverview] = useState<HouseholdCareOverviewResponse | null>(null);
  const [profiles, setProfiles] = useState<PatientProfile[]>([]);
  const [selectedPatientId, setSelectedPatientId] = useState<number | null>(paramPatId ? Number(paramPatId) : null);
  const [invitations, setInvitations] = useState<HouseholdInvitationItem[]>([]);
  const [pendingInvites, setPendingInvites] = useState<HouseholdInvitationItem[]>([]);
  const [notifications, setNotifications] = useState<NotificationItem[]>([]);
  const [activeCase, setActiveCase] = useState<CaseDetail | null>(null);
  const [loading, setLoading] = useState(true);
  const [errorBanner, setErrorBanner] = useState<string | null>(null);
  const [successBanner, setSuccessBanner] = useState<string | null>(null);

  // Forms: Household, Invite, Profiles, Request Caregiver Access
  const [newHouseName, setNewHouseName] = useState("");
  const [includeSelf, setIncludeSelf] = useState(true);
  const [createdToken, setCreatedToken] = useState<{ token: string; reusable: boolean } | null>(null);
  const [tokenInput, setTokenInput] = useState("");

  const [depName, setDepName] = useState("");
  const [depRel, setDepRel] = useState("CHILD");
  const [depAuthority, setDepAuthority] = useState<"PARENT_GUARDIAN" | "REPRESENTATIVE_DECLARED">("PARENT_GUARDIAN");
  const [depAck, setDepAck] = useState(false);

  const [reqTargetId, setReqTargetId] = useState<number | "">("");
  const [reqScopes, setReqScopes] = useState<string[]>(["PROFILE_READ", "MEDICATION_REMINDER_READ", "CARE_TASK_READ"]);

  const selectedHousehold = households.find((h) => h.id === selectedHouseholdId) || households[0] || null;
  const selectedProfile = profiles.find((p) => p.id === selectedPatientId) || null;
  const hasSelfProfile = profiles.some((p) => p.is_self_owner);

  const loadWorkspace = useCallback(async () => {
    try {
      const [hs, profs, pending, notifs, actCase] = await Promise.all([
        householdApi.listHouseholds().catch(() => [] as HouseholdDetail[]),
        householdApi.listHealthProfiles().catch(() => [] as PatientProfile[]),
        householdApi.listPendingInvitations().catch(() => [] as HouseholdInvitationItem[]),
        api.get<NotificationItem[]>("/notifications?unread_only=true").catch(() => [] as NotificationItem[]),
        api.get<CaseDetail | null>("/emergency/active").catch(() => null),
      ]);
      setHouseholds(hs);
      setProfiles(profs);
      setPendingInvites(pending);
      setNotifications(notifs);
      setActiveCase(actCase);

      const resolvedHhId =
        paramHhId && hs.some((h) => h.id === Number(paramHhId))
          ? Number(paramHhId)
          : selectedHouseholdId && hs.some((h) => h.id === selectedHouseholdId)
          ? selectedHouseholdId
          : hs[0]?.id ?? null;
      setSelectedHouseholdId(resolvedHhId);

      if (paramPatId && profs.some((p) => p.id === Number(paramPatId))) {
        setSelectedPatientId(Number(paramPatId));
        setView("member");
      } else if (selectedPatientId && profs.some((p) => p.id === selectedPatientId)) {
        setSelectedPatientId(selectedPatientId);
      } else if (profs.length > 0 && !selectedPatientId) {
        setSelectedPatientId(profs[0].id);
      } else if (profs.length === 0) {
        setSelectedPatientId(null);
      }
    } finally {
      setLoading(false);
    }
  }, [paramHhId, paramPatId, selectedHouseholdId, selectedPatientId]);

  useEffect(() => {
    setHouseholds([]);
    setProfiles([]);
    setHouseholdOverview(null);
    setNotifications([]);
    setActiveCase(null);
    setErrorBanner(null);
    setSuccessBanner(null);
    loadWorkspace();
  }, [me?.id]);

  const loadHouseholdOverview = useCallback(async (hid: number | null) => {
    if (!hid) {
      setHouseholdOverview(null);
      setInvitations([]);
      return;
    }
    const [ov, invs] = await Promise.all([
      familyCareApi.getHouseholdOverview(hid).catch(() => null),
      householdApi.listInvitations(hid).catch(() => [] as HouseholdInvitationItem[]),
    ]);
    setHouseholdOverview(ov);
    setInvitations(invs);
  }, []);

  useEffect(() => {
    loadHouseholdOverview(selectedHousehold?.id ?? null);
  }, [selectedHousehold?.id, loadHouseholdOverview]);

  useEmergencyEvents(() => {
    loadWorkspace();
    loadHouseholdOverview(selectedHousehold?.id ?? null);
  });

  function selectHousehold(hid: number) {
    setSelectedHouseholdId(hid);
    setView("overview");
    navigate(`/family/households/${hid}`);
  }

  function selectMember(pid: number) {
    setSelectedPatientId(pid);
    setView("member");
    if (selectedHousehold) {
      navigate(`/family/households/${selectedHousehold.id}/members/${pid}`);
    }
  }

  async function handleCreateHousehold(e: React.FormEvent) {
    e.preventDefault();
    if (!newHouseName.trim()) return;
    setErrorBanner(null);
    try {
      const h = await householdApi.createHousehold({ name: newHouseName.trim(), include_self_profile: includeSelf });
      setNewHouseName("");
      setSuccessBanner(`Household "${h.name}" created.`);
      await loadWorkspace();
      selectHousehold(h.id);
    } catch (err) {
      setErrorBanner(err instanceof ApiError ? err.message : "Could not create household");
    }
  }

  async function handleGenerateOpenToken() {
    if (!selectedHousehold) return;
    setErrorBanner(null);
    try {
      const inv = await householdApi.createInvitation(selectedHousehold.id, {
        invited_email: null,
        reusable: true,
        intended_membership_role: "MEMBER",
        relationship_label: "OTHER",
      });
      setCreatedToken(inv.invitation_token ? { token: inv.invitation_token, reusable: true } : null);
      setSuccessBanner(`Reusable multi-member token generated for ${selectedHousehold.name}. Any family account can join with it.`);
      loadHouseholdOverview(selectedHousehold.id);
    } catch (err) {
      setErrorBanner(err instanceof ApiError ? err.message : "Could not generate token");
    }
  }

  async function handleRevokeInvite(invitationId: number) {
    if (!selectedHousehold) return;
    setErrorBanner(null);
    try {
      await householdApi.revokeInvitation(invitationId);
      setSuccessBanner("Invitation token revoked.");
      loadHouseholdOverview(selectedHousehold.id);
    } catch (err) {
      setErrorBanner(err instanceof ApiError ? err.message : "Could not revoke invitation");
    }
  }

  async function handleAcceptToken() {
    if (!tokenInput.trim()) return;
    setErrorBanner(null);
    try {
      await householdApi.acceptInvitation({ token: tokenInput.trim(), attach_self_profile: true });
      setTokenInput("");
      setSuccessBanner("Joined household cleanly. Request explicit caregiver permissions to access another member's records.");
      await loadWorkspace();
    } catch (err) {
      setErrorBanner(err instanceof ApiError ? err.message : "Failed to accept invitation token");
    }
  }

  async function handleCreateDependent(e: React.FormEvent) {
    e.preventDefault();
    if (!selectedHousehold || !depName.trim() || !depAck) return;
    setErrorBanner(null);
    try {
      const res = await householdApi.createDependentProfile(selectedHousehold.id, {
        full_name: depName.trim(),
        relationship_label: depRel,
        profile_type: "DEPENDENT",
        authority_type: depAuthority,
        acknowledge_authority: depAck,
      });
      setDepName("");
      setDepAck(false);
      setSuccessBanner(`Created individual dependent profile for ${res.patient.full_name}.`);
      await loadWorkspace();
      selectMember(res.patient.id);
    } catch (err) {
      setErrorBanner(err instanceof ApiError ? err.message : "Could not create dependent profile");
    }
  }

  async function handleInitializeMemberProfile(targetUserId: number) {
    if (!selectedHousehold) return;
    setErrorBanner(null);
    try {
      const res = await householdApi.initializeMemberProfile(selectedHousehold.id, targetUserId);
      setSuccessBanner(`Health profile enabled for ${res.patient.full_name}. You now have full caregiver and permission control.`);
      await loadWorkspace();
      await loadHouseholdOverview(selectedHousehold.id);
    } catch (err) {
      setErrorBanner(err instanceof ApiError ? err.message : "Could not initialize member health profile");
    }
  }

  async function handleRequestCaregiverAccess(e: React.FormEvent) {
    e.preventDefault();
    if (!reqTargetId || reqScopes.length === 0) return;
    setErrorBanner(null);
    try {
      await householdApi.requestCaregiverAccess(Number(reqTargetId), {
        relationship_type: "CAREGIVER",
        requested_scopes: reqScopes,
      });
      setReqTargetId("");
      setSuccessBanner("Caregiver permission request sent to profile owner.");
      loadHouseholdOverview(selectedHousehold?.id ?? null);
    } catch (err) {
      setErrorBanner(err instanceof ApiError ? err.message : "Request failed");
    }
  }

  async function handleMarkNotificationRead(id: number) {
    await api.post(`/notifications/${id}/read`, {}).catch(() => {});
    setNotifications((prev) => prev.filter((n) => n.id !== id));
  }

  if (loading) {
    return <div className="mx-auto max-w-6xl px-5 py-16 text-center text-sm text-navy-900/50">Loading personalized family workspace…</div>;
  }

  const nonAccessibleDirectoryMembers = (householdOverview?.members || []).filter((m) => !m.has_any_access);

  return (
    <div className="mx-auto max-w-6xl space-y-6 px-4 py-6 sm:px-6">
      {/* Top Level Household Header */}
      <div className="card p-5 space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h1 className="font-display text-2xl font-bold text-navy-900">
              {selectedHousehold ? selectedHousehold.name : "Family Healthcare Workspace"}
            </h1>
            <p className="text-xs text-navy-900/60">
              Personalized individual health profiles, medication reminders, care tasks, notes, and appointments.
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            {households.length > 0 && (
              <select
                className="input !py-1.5 text-xs"
                value={selectedHousehold?.id || ""}
                onChange={(e) => selectHousehold(Number(e.target.value))}
              >
                {households.map((h) => (
                  <option key={h.id} value={h.id}>{h.name} ({h.my_membership_role})</option>
                ))}
              </select>
            )}
            <button type="button" onClick={() => setView("overview")} className={`btn text-xs ${view === "overview" ? "btn-primary" : "btn-secondary"}`}>
              Household Overview
            </button>
            <button
              type="button"
              onClick={() => {
                if (!selectedProfile && profiles.length > 0) setSelectedPatientId(profiles[0].id);
                setView("member");
              }}
              className={`btn text-xs ${view === "member" ? "btn-primary" : "btn-secondary"}`}
            >
              Member Workspace
            </button>
            <button type="button" onClick={() => setView("households")} className={`btn text-xs ${view === "households" ? "btn-primary" : "btn-secondary"}`}>
              Manage Households
            </button>
          </div>
        </div>

        {/* Member Selector Pills */}
        <div className="flex flex-wrap items-center gap-2 border-t border-navy-900/10 pt-3">
          <span className="text-xs font-semibold text-navy-900/65">Switch Member Profile:</span>
          {profiles.map((p) => (
            <button
              key={p.id}
              type="button"
              onClick={() => selectMember(p.id)}
              className={`rounded-full px-3 py-1 text-xs font-semibold border transition ${
                selectedProfile?.id === p.id && view === "member"
                  ? "border-teal-600 bg-teal-600 text-white"
                  : "border-navy-900/15 bg-white text-navy-900 hover:bg-navy-50"
              }`}
            >
              {p.full_name} ({p.profile_type === "DEPENDENT" ? "Dependent" : p.is_self_owner ? "Me" : "Caregiver"})
            </button>
          ))}
          {profiles.length === 0 && (
            <span className="text-xs text-navy-900/50 italic">No accessible member health profiles yet — create or request access below.</span>
          )}
        </div>
      </div>

      {errorBanner && <Banner>{errorBanner}</Banner>}
      {successBanner && (
        <div className="rounded-lg border border-emerald-200 bg-emerald-50 px-4 py-2.5 text-xs font-medium text-emerald-900">
          {successBanner}
        </div>
      )}

      {/* VIEW 1: HOUSEHOLD OVERVIEW */}
      {view === "overview" && (
        <div className="space-y-5">
          {!selectedHousehold ? (
            <div className="card p-8 text-center space-y-3">
              <p className="text-3xl">🏡</p>
              <h2 className="font-display text-xl font-bold text-navy-900">Create or Join a Household</h2>
              <p className="text-xs text-navy-900/65 max-w-md mx-auto">
                Households organize family relationships while preserving individual medical privacy through explicit permission grants.
              </p>
              <button type="button" onClick={() => setView("households")} className="btn-primary text-xs">
                Get Started
              </button>
            </div>
          ) : (
            <>
              {householdOverview && householdOverview.active_emergencies.length > 0 && (
                <div className="card border-coral-300 bg-coral-50/40 p-4 space-y-2">
                  <p className="text-xs font-bold uppercase text-coral-800">Active Authorized Household Emergencies</p>
                  {householdOverview.active_emergencies.map((em) => (
                    <div key={em.case_id} className="flex justify-between text-xs">
                      <span className="font-semibold text-navy-900">{em.patient_name} — Case #{em.case_id} ({em.emergency_type})</span>
                      <button type="button" onClick={() => selectMember(em.patient_id)} className="text-coral-700 font-bold underline">
                        Open Member Workspace
                      </button>
                    </div>
                  ))}
                </div>
              )}

              {/* Member Directory Cards */}
              <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
                {(householdOverview?.members || []).map((m) => (
                  <div key={m.household_member_id} className="card p-4 flex flex-col justify-between gap-3">
                    <div>
                      <div className="flex items-center justify-between">
                        <span className="font-display text-base font-bold text-navy-900">{m.display_name}</span>
                        <span className="pill bg-navy-900/5 text-[10px]">{m.relationship_label}</span>
                      </div>
                      <p className="text-[11px] text-navy-900/60 mt-1">
                        {m.profile_type} · {m.has_any_access ? `${m.granted_scopes.length} active scope(s)` : "No health access granted"}
                      </p>
                    </div>
                    {m.has_any_access ? (
                      <button type="button" onClick={() => selectMember(m.patient_id)} className="btn-primary text-xs w-full">
                        Open Personalized Workspace
                      </button>
                    ) : (
                      <button
                        type="button"
                        onClick={() => { setReqTargetId(m.patient_id); setView("households"); }}
                        className="btn-secondary text-xs w-full"
                      >
                        Request Caregiver Access
                      </button>
                    )}
                  </div>
                ))}
                {(householdOverview?.account_members || [])
                  .filter((am) => !am.has_household_profile_card)
                  .map((am) => (
                    <div key={`acc-${am.user_id}`} className="card p-4 flex flex-col justify-between gap-3">
                      <div>
                        <div className="flex items-center justify-between">
                          <span className="font-display text-base font-bold text-navy-900">{am.full_name}</span>
                          <span className="pill bg-navy-900/5 text-[10px]">{am.household_role}</span>
                        </div>
                        <p className="text-[11px] text-navy-900/60 mt-1">
                          {am.has_health_profile
                            ? am.user_id === me?.id
                              ? "Your personal health profile"
                              : "Personal health profile active"
                            : "Joined account · Health profile not created yet"}
                        </p>
                      </div>
                      {am.user_id === me?.id && am.patient_id ? (
                        <button type="button" onClick={() => selectMember(am.patient_id!)} className="btn-primary text-xs w-full">
                          Open Personalized Workspace
                        </button>
                      ) : selectedHousehold.my_membership_role === "OWNER" && !am.has_health_profile ? (
                        <button
                          type="button"
                          onClick={() => handleInitializeMemberProfile(am.user_id)}
                          className="btn-primary text-xs w-full"
                        >
                          Enable Health Profile
                        </button>
                      ) : (
                        <div className="rounded bg-navy-900/5 px-3 py-2 text-[11px] text-navy-900/65 text-center">
                          {am.has_health_profile
                            ? "Health profile linked to household"
                            : "Ask member to click Create My Health Profile under Manage Households"}
                        </div>
                      )}
                    </div>
                  ))}
              </div>

              {/* Aggregated Permission-Filtered Feeds */}
              <div className="grid gap-5 md:grid-cols-3 text-xs">
                <div className="card p-4 space-y-2">
                  <h3 className="font-display text-sm font-bold text-navy-900">Upcoming Authorized Reminders</h3>
                  {(householdOverview?.upcoming_reminders || []).map((r) => (
                    <div key={r.id} className="border-b border-navy-900/5 pb-1.5">
                      <p className="font-semibold text-navy-900">{r.patient_name}: {r.medication_name}</p>
                      <p className="text-navy-900/60">{r.local_date} {r.local_time} · {r.status}</p>
                    </div>
                  ))}
                  {!householdOverview?.upcoming_reminders.length && <p className="text-navy-900/50 italic">No upcoming reminders.</p>}
                </div>

                <div className="card p-4 space-y-2">
                  <h3 className="font-display text-sm font-bold text-navy-900">Upcoming Appointments</h3>
                  {(householdOverview?.upcoming_appointments || []).map((a) => (
                    <div key={a.id} className="border-b border-navy-900/5 pb-1.5">
                      <p className="font-semibold text-navy-900">{a.patient_name}: {a.appointment_title}</p>
                      <p className="text-navy-900/60">{new Date(a.appointment_at).toLocaleString()}</p>
                    </div>
                  ))}
                  {!householdOverview?.upcoming_appointments.length && <p className="text-navy-900/50 italic">No upcoming appointments.</p>}
                </div>

                <div className="card p-4 space-y-2">
                  <h3 className="font-display text-sm font-bold text-navy-900">Outstanding Care Tasks & Alerts</h3>
                  {(householdOverview?.outstanding_tasks || []).map((t) => (
                    <div key={t.id} className="border-b border-navy-900/5 pb-1.5">
                      <p className="font-semibold text-navy-900">{t.patient_name}: {t.title}</p>
                      <p className="text-navy-900/60">{t.priority} {t.is_overdue ? "· Past Due" : ""}</p>
                    </div>
                  ))}
                  {notifications.slice(0, 4).map((n) => (
                    <div key={n.id} className="flex justify-between gap-2 rounded bg-teal-50/60 p-2">
                      <span><strong>{n.title}:</strong> {n.message}</span>
                      <button type="button" onClick={() => handleMarkNotificationRead(n.id)} className="text-teal-700 font-semibold">Done</button>
                    </div>
                  ))}
                  {!householdOverview?.outstanding_tasks.length && !notifications.length && (
                    <p className="text-navy-900/50 italic">No open tasks or unread alerts.</p>
                  )}
                </div>
              </div>
            </>
          )}
        </div>
      )}

      {/* VIEW 2: INDIVIDUAL MEMBER WORKSPACE */}
      {view === "member" && (
        selectedProfile ? (
          <MemberHealthWorkspace
            key={selectedProfile.id}
            profile={selectedProfile}
            householdId={selectedHousehold?.id}
            householdAccounts={selectedHousehold?.account_memberships || []}
            myUserId={me?.id}
            activeCase={activeCase}
            onWorkspaceChanged={() => {
              loadWorkspace();
              loadHouseholdOverview(selectedHousehold?.id ?? null);
            }}
          />
        ) : (
          <div className="card p-8 text-center text-xs text-navy-900/60">
            Select an accessible household member above or create a health profile in Manage Households.
          </div>
        )
      )}

      {/* VIEW 3: MANAGE HOUSEHOLDS, PROFILES & ACCESS REQUESTS */}
      {view === "households" && (
        <div className="grid gap-5 md:grid-cols-2 text-xs">
          <div className="space-y-5">
            {households.length === 0 && (
              <form onSubmit={handleCreateHousehold} className="card p-5 space-y-3">
                <h2 className="font-display text-base font-bold text-navy-900">Create New Household</h2>
                <input className="input text-xs" required placeholder="Household name (e.g. Deshmukh Family)" value={newHouseName} onChange={(e) => setNewHouseName(e.target.value)} />
                <label className="flex items-center gap-2">
                  <input type="checkbox" checked={includeSelf} onChange={(e) => setIncludeSelf(e.target.checked)} />
                  <span>Include my personal health identity</span>
                </label>
                <button type="submit" className="btn-primary text-xs w-full">Create Household</button>
              </form>
            )}

            {selectedHousehold && selectedHousehold.my_membership_role !== "OWNER" && (
              <div className="card p-5 space-y-2">
                <h2 className="font-display text-base font-bold text-navy-900">Household Membership</h2>
                <p className="text-navy-900/70">
                  You are an active <span className="font-semibold text-navy-900">{selectedHousehold.my_membership_role}</span> of{" "}
                  <span className="font-semibold text-navy-900">{selectedHousehold.name}</span>.
                </p>
                <p className="text-[11px] text-navy-900/55">
                  Creating another household, joining multiple households, generating invite tokens, and adding dependent profiles are restricted to the primary Caregiver (Owner).
                </p>
              </div>
            )}

            {!hasSelfProfile && (
              <div className="card p-5 space-y-2">
                <h2 className="font-display text-base font-bold text-navy-900">Create Personal Health Identity</h2>
                <button
                  type="button"
                  onClick={() => householdApi.createSelfProfile({}).then(loadWorkspace)}
                  className="btn-primary text-xs w-full"
                >
                  Create My Health Profile
                </button>
              </div>
            )}

            {households.length === 0 && (
              <div className="card p-5 space-y-3">
                <h2 className="font-display text-base font-bold text-navy-900">Accept Household Invitation</h2>
                {pendingInvites.map((inv) => (
                  <p key={inv.id} className="text-indigo-900 bg-indigo-50 p-2 rounded">
                    Pending invite from {inv.household_name} ({inv.relationship_label})
                  </p>
                ))}
                <div className="flex gap-2">
                  <input className="input text-xs font-mono" placeholder="Paste invitation token…" value={tokenInput} onChange={(e) => setTokenInput(e.target.value)} />
                  <button type="button" onClick={handleAcceptToken} className="btn-primary text-xs shrink-0">Join</button>
                </div>
              </div>
            )}
          </div>

          <div className="space-y-5">
            {selectedHousehold && selectedHousehold.my_membership_role === "OWNER" && (
              <div className="card p-5 space-y-3">
                <h2 className="font-display text-base font-bold text-navy-900">Invite Family Members to {selectedHousehold.name}</h2>
                <button
                  type="button"
                  onClick={handleGenerateOpenToken}
                  className="btn-primary text-xs w-full"
                >
                  Generate Token
                </button>
                {createdToken && (
                  <div className="rounded bg-amber-50 border border-amber-200 p-2.5 space-y-1.5">
                    <p className="font-mono break-all select-all text-navy-900">{createdToken.token}</p>
                    <div className="flex items-center justify-between gap-2 text-[11px] text-amber-900/80">
                      <span>Reusable across all test members · paste under Accept Household Invitation</span>
                      <button
                        type="button"
                        onClick={() => {
                          navigator.clipboard?.writeText(createdToken.token);
                          setSuccessBanner("Invitation token copied to clipboard.");
                        }}
                        className="font-semibold text-teal-700 hover:underline shrink-0"
                      >
                        Copy Token
                      </button>
                    </div>
                  </div>
                )}
                {invitations.some((i) => i.status === "PENDING") && (
                  <div className="pt-2 border-t border-navy-900/10 space-y-1">
                    {invitations
                      .filter((i) => i.status === "PENDING")
                      .map((i) => (
                        <div key={i.id} className="flex items-center justify-between gap-2 text-navy-900/70">
                          <span>
                            Reusable Household Token — ACTIVE ({i.accepted_count || 0} joined)
                          </span>
                          <button
                            type="button"
                            onClick={() => handleRevokeInvite(i.id)}
                            className="text-rose-700 font-semibold hover:underline shrink-0"
                          >
                            Revoke
                          </button>
                        </div>
                      ))}
                  </div>
                )}
              </div>
            )}

            {selectedHousehold && selectedHousehold.my_membership_role === "OWNER" && (
              <form onSubmit={handleCreateDependent} className="card p-5 space-y-3">
                <h2 className="font-display text-base font-bold text-navy-900">Add Dependent Profile to {selectedHousehold.name}</h2>
                <input className="input text-xs" required placeholder="Full name (e.g. Grandmother or Child)" value={depName} onChange={(e) => setDepName(e.target.value)} />
                <div className="grid grid-cols-2 gap-2">
                  <select className="input text-xs" value={depRel} onChange={(e) => setDepRel(e.target.value)}>
                    {["CHILD", "GRANDPARENT", "PARENT", "SPOUSE", "GUARDIAN", "OTHER"].map((r) => <option key={r} value={r}>{r}</option>)}
                  </select>
                  <select className="input text-xs" value={depAuthority} onChange={(e) => setDepAuthority(e.target.value as "PARENT_GUARDIAN" | "REPRESENTATIVE_DECLARED")}>
                    <option value="PARENT_GUARDIAN">PARENT_GUARDIAN</option>
                    <option value="REPRESENTATIVE_DECLARED">REPRESENTATIVE_DECLARED</option>
                  </select>
                </div>
                <label className="flex items-start gap-2">
                  <input type="checkbox" required checked={depAck} onChange={(e) => setDepAck(e.target.checked)} />
                  <span>I acknowledge lawful guardian/representative authority for this non-account profile.</span>
                </label>
                <button type="submit" disabled={!depAck} className="btn-primary text-xs w-full">Create Dependent Profile</button>
              </form>
            )}

            {nonAccessibleDirectoryMembers.length > 0 && (
              <form onSubmit={handleRequestCaregiverAccess} className="card p-5 space-y-3">
                <h2 className="font-display text-base font-bold text-navy-900">Request Scoped Caregiver Access</h2>
                <select className="input text-xs" value={reqTargetId} onChange={(e) => setReqTargetId(e.target.value ? Number(e.target.value) : "")}>
                  <option value="">Select household member…</option>
                  {nonAccessibleDirectoryMembers.map((m) => (
                    <option key={m.patient_id} value={m.patient_id}>{m.display_name} ({m.relationship_label})</option>
                  ))}
                </select>
                <div className="grid grid-cols-2 gap-1.5">
                  {REQUESTABLE_SCOPES.map((s) => (
                    <label key={s} className="flex items-center gap-1.5">
                      <input
                        type="checkbox"
                        checked={reqScopes.includes(s)}
                        onChange={() => setReqScopes(reqScopes.includes(s) ? reqScopes.filter((x) => x !== s) : [...reqScopes, s])}
                      />
                      <span>{s}</span>
                    </label>
                  ))}
                </div>
                <button type="submit" disabled={!reqTargetId || reqScopes.length === 0} className="btn-primary text-xs w-full">
                  Request Access
                </button>
              </form>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
