import { useCallback, useEffect, useState } from "react";
import {
  api,
  ApiError,
  CaregiverRelationshipItem,
  CaseDetail,
  ClinicalFact,
  ConsentRecordItem,
  EmergencyOutcome,
  EmergencyType,
  emergencyOrchApi,
  FollowUpPlanItem,
  HealthVaultOverview,
  householdApi,
  HouseholdDetail,
  HouseholdInvitationItem,
  IncidentReportItem,
  PatientAccessGrantItem,
  PatientProfile,
  postEmergencyApi,
  ReportSummary,
  TimelineEntry,
} from "../lib/api";
import { useAuth } from "../lib/auth";
import { useEmergencyEvents } from "../lib/ws";
import { TYPE_LABEL, timeAgo } from "../lib/format";
import StatusStepper from "../components/StatusStepper";
import EtaCard from "../components/EtaCard";
import Banner from "../components/Banner";

const TYPES: EmergencyType[] = ["stroke", "cardiac", "trauma", "diabetic", "accident", "other"];

const SCOPE_OPTIONS = [
  { key: "PROFILE_READ", label: "View Profile" },
  { key: "PROFILE_EDIT", label: "Edit Profile" },
  { key: "MEDICAL_REPORT_READ", label: "View Reports" },
  { key: "MEDICAL_REPORT_UPLOAD", label: "Upload Reports" },
  { key: "CLINICAL_FACT_READ", label: "View Conditions/Meds" },
  { key: "CLINICAL_FACT_MANAGE", label: "Add Caregiver Notes/Facts" },
  { key: "HEALTH_TIMELINE_READ", label: "View Health Timeline" },
  { key: "EMERGENCY_TRIGGER", label: "Trigger Emergency SOS" },
  { key: "EMERGENCY_STATUS_READ", label: "Monitor Live Emergency" },
  { key: "INCIDENT_REPORT_CREATE", label: "Post Bystander Updates" },
  { key: "CARE_CONTINUITY_READ", label: "View Follow-Ups & Continuity" },
];

type PortalTab = "emergency" | "households" | "profiles" | "access";

export default function FamilyPortal() {
  const { me } = useAuth();
  const [tab, setTab] = useState<PortalTab>("emergency");

  // Household & Profile Workspace State
  const [households, setHouseholds] = useState<HouseholdDetail[]>([]);
  const [selectedHouseholdId, setSelectedHouseholdId] = useState<number | null>(null);
  const [invitations, setInvitations] = useState<HouseholdInvitationItem[]>([]);
  const [pendingInvites, setPendingInvites] = useState<HouseholdInvitationItem[]>([]);
  const [profiles, setProfiles] = useState<PatientProfile[]>([]);
  const [selectedPatientId, setSelectedPatientId] = useState<number | null>(null);

  // Selected Profile Scoped Health Data
  const [vault, setVault] = useState<HealthVaultOverview | null>(null);
  const [facts, setFacts] = useState<ClinicalFact[]>([]);
  const [reports, setReports] = useState<ReportSummary[]>([]);
  const [followUps, setFollowUps] = useState<FollowUpPlanItem[]>([]);
  const [caregivers, setCaregivers] = useState<CaregiverRelationshipItem[]>([]);
  const [grants, setGrants] = useState<PatientAccessGrantItem[]>([]);
  const [consents, setConsents] = useState<ConsentRecordItem[]>([]);

  // Live Emergency State
  const [active, setActive] = useState<CaseDetail | null | undefined>(undefined);
  const [timeline, setTimeline] = useState<TimelineEntry[]>([]);
  const [incidents, setIncidents] = useState<IncidentReportItem[]>([]);
  const [familyOutcome, setFamilyOutcome] = useState<EmergencyOutcome | null>(null);
  const [loading, setLoading] = useState(true);
  const [actionBanner, setActionBanner] = useState<string | null>(null);
  const [actionSuccess, setActionSuccess] = useState<string | null>(null);

  // Forms: Household & Invitation
  const [newHouseholdName, setNewHouseholdName] = useState("");
  const [includeSelfInHouse, setIncludeSelfInHouse] = useState(true);
  const [inviteEmail, setInviteEmail] = useState("");
  const [inviteRole, setInviteRole] = useState<"MEMBER" | "OWNER">("MEMBER");
  const [inviteRel, setInviteRel] = useState("SPOUSE");
  const [createdToken, setCreatedToken] = useState<string | null>(null);
  const [tokenInput, setTokenInput] = useState("");

  // Forms: Self & Dependent Health Profiles
  const [selfDob, setSelfDob] = useState("");
  const [selfBlood, setSelfBlood] = useState("");
  const [depName, setDepName] = useState("");
  const [depRel, setDepRel] = useState("CHILD");
  const [depType, setDepType] = useState<"DEPENDENT" | "REPRESENTATIVE_MANAGED">("DEPENDENT");
  const [depAuthority, setDepAuthority] = useState<"PARENT_GUARDIAN" | "REPRESENTATIVE_DECLARED">("PARENT_GUARDIAN");
  const [depAck, setDepAck] = useState(false);
  const [depBlood, setDepBlood] = useState("");
  const [depConditions, setDepConditions] = useState("");

  // Forms: Fact / Report Upload for Selected Profile
  const [factType, setFactType] = useState("ALLERGY");
  const [factValue, setFactValue] = useState("");
  const [reportTitle, setReportTitle] = useState("");
  const [reportFile, setReportFile] = useState<File | null>(null);

  // Forms: Caregiver Request & Direct Grant
  const [reqTargetPatientId, setReqTargetPatientId] = useState<number | "">("");
  const [reqScopes, setReqScopes] = useState<string[]>(["EMERGENCY_STATUS_READ", "EMERGENCY_TRIGGER"]);
  const [reqNotes, setReqNotes] = useState("");
  const [grantUserId, setGrantUserId] = useState<number | "">("");
  const [grantScopes, setGrantScopes] = useState<string[]>(["EMERGENCY_STATUS_READ"]);
  const [grantExpiry, setGrantExpiry] = useState("");

  // Forms: Family-Assisted SOS & Incident Update
  const [emergencyType, setEmergencyType] = useState<EmergencyType>("stroke");
  const [symptoms, setSymptoms] = useState("");
  const [manualLat, setManualLat] = useState("");
  const [manualLng, setManualLng] = useState("");
  const [gpsUnavailable, setGpsUnavailable] = useState(false);
  const [triggeringSos, setTriggeringSos] = useState(false);
  const [sosError, setSosError] = useState<string | null>(null);
  const [familyNote, setFamilyNote] = useState("");
  const [submittingNote, setSubmittingNote] = useState(false);

  const selectedHousehold = households.find((h) => h.id === selectedHouseholdId) || households[0] || null;
  const selectedProfile = profiles.find((p) => p.id === selectedPatientId) || profiles[0] || null;
  const activeScopes = new Set(selectedProfile?.granted_scopes || []);
  const hasSelfProfile = profiles.some((p) => p.is_self_owner);

  const loadWorkspace = useCallback(async () => {
    try {
      const [hs, profs, pending, activeCase] = await Promise.all([
        householdApi.listHouseholds().catch(() => [] as HouseholdDetail[]),
        householdApi.listHealthProfiles().catch(() => [] as PatientProfile[]),
        householdApi.listPendingInvitations().catch(() => [] as HouseholdInvitationItem[]),
        api.get<CaseDetail | null>("/emergency/active").catch(() => null),
      ]);
      setHouseholds(hs);
      setProfiles(profs);
      setPendingInvites(pending);
      setActive(activeCase);

      setSelectedHouseholdId((prev) => (prev && hs.some((h) => h.id === prev) ? prev : hs[0]?.id ?? null));
      setSelectedPatientId((prev) => (prev && profs.some((p) => p.id === prev) ? prev : profs[0]?.id ?? null));
    } finally {
      setLoading(false);
    }
  }, []);

  // Reset state when authenticated identity changes
  useEffect(() => {
    setHouseholds([]);
    setProfiles([]);
    setSelectedHouseholdId(null);
    setSelectedPatientId(null);
    setActive(null);
    setVault(null);
    setFacts([]);
    setReports([]);
    setFollowUps([]);
    setCaregivers([]);
    setGrants([]);
    setConsents([]);
    setActionBanner(null);
    setActionSuccess(null);
    loadWorkspace();
  }, [me?.id, loadWorkspace]);

  const loadSelectedHouseholdDetails = useCallback(async (hid: number | null) => {
    if (!hid) {
      setInvitations([]);
      return;
    }
    try {
      const invs = await householdApi.listInvitations(hid);
      setInvitations(invs);
    } catch {
      setInvitations([]);
    }
  }, []);

  const loadSelectedProfileDetails = useCallback(async (prof: PatientProfile | null) => {
    if (!prof) {
      setVault(null);
      setFacts([]);
      setReports([]);
      setFollowUps([]);
      setCaregivers([]);
      setGrants([]);
      setConsents([]);
      return;
    }
    const scopes = new Set(prof.granted_scopes || []);

    if (scopes.has("PROFILE_READ")) {
      householdApi.getVault(prof.id).then(setVault).catch(() => setVault(null));
    } else {
      setVault(null);
    }

    if (scopes.has("CLINICAL_FACT_READ")) {
      householdApi.getFacts(prof.id).then(setFacts).catch(() => setFacts([]));
    } else {
      setFacts([]);
    }

    if (scopes.has("MEDICAL_REPORT_READ")) {
      householdApi.getReports(prof.id).then(setReports).catch(() => setReports([]));
    } else {
      setReports([]);
    }

    if (scopes.has("CARE_CONTINUITY_READ")) {
      householdApi.getFollowUps(prof.id).then(setFollowUps).catch(() => setFollowUps([]));
    } else {
      setFollowUps([]);
    }

    householdApi.listCaregivers(prof.id).then(setCaregivers).catch(() => setCaregivers([]));
    householdApi.listAccessGrants(prof.id).then(setGrants).catch(() => setGrants([]));

    if (prof.can_manage_consent) {
      householdApi.listConsentHistory(prof.id).then(setConsents).catch(() => setConsents([]));
    } else {
      setConsents([]);
    }
  }, []);

  useEffect(() => {
    loadSelectedHouseholdDetails(selectedHousehold?.id ?? null);
  }, [selectedHousehold?.id, loadSelectedHouseholdDetails]);

  useEffect(() => {
    loadSelectedProfileDetails(selectedProfile);
  }, [selectedProfile?.id, selectedProfile?.granted_scopes?.join(","), loadSelectedProfileDetails]);

  useEmergencyEvents(() => {
    loadWorkspace();
    loadSelectedHouseholdDetails(selectedHousehold?.id ?? null);
    loadSelectedProfileDetails(selectedProfile);
  });

  useEffect(() => {
    if (!active) {
      setTimeline([]);
      setIncidents([]);
      setFamilyOutcome(null);
      return;
    }
    api.get<TimelineEntry[]>(`/emergency/${active.id}/timeline`).then(setTimeline).catch(() => setTimeline([]));
    emergencyOrchApi.getIncidents(active.id).then(setIncidents).catch(() => setIncidents([]));
    postEmergencyApi.getOutcome(active.id).then(setFamilyOutcome).catch(() => setFamilyOutcome(null));
  }, [active?.id, active?.updated_at]);

  function flashError(err: unknown, fallback: string) {
    setActionSuccess(null);
    setActionBanner(err instanceof ApiError ? err.message : fallback);
  }

  function flashOk(msg: string) {
    setActionBanner(null);
    setActionSuccess(msg);
  }

  async function handleCreateHousehold(e: React.FormEvent) {
    e.preventDefault();
    if (!newHouseholdName.trim()) return;
    try {
      const h = await householdApi.createHousehold({
        name: newHouseholdName.trim(),
        include_self_profile: includeSelfInHouse,
        relationship_label: "SELF",
      });
      setNewHouseholdName("");
      setSelectedHouseholdId(h.id);
      flashOk(`Household "${h.name}" created.`);
      await loadWorkspace();
    } catch (err) {
      flashError(err, "Failed to create household");
    }
  }

  async function handleCreateInvitation(e: React.FormEvent) {
    e.preventDefault();
    if (!selectedHousehold || !inviteEmail.trim()) return;
    try {
      const inv = await householdApi.createInvitation(selectedHousehold.id, {
        invited_email: inviteEmail.trim(),
        intended_membership_role: inviteRole,
        relationship_label: inviteRel,
      });
      setInviteEmail("");
      setCreatedToken(inv.invitation_token || null);
      flashOk(`Invitation sent to ${inv.invited_email}. Share the one-time token shown below.`);
      await loadSelectedHouseholdDetails(selectedHousehold.id);
    } catch (err) {
      flashError(err, "Failed to send household invitation");
    }
  }

  async function handleAcceptToken(token: string) {
    try {
      await householdApi.acceptInvitation({ token: token.trim(), attach_self_profile: true });
      setTokenInput("");
      flashOk("Joined household. Note: household membership does not automatically unlock medical data until access scopes are granted.");
      await loadWorkspace();
    } catch (err) {
      flashError(err, "Failed to accept invitation");
    }
  }

  async function handleDeclineToken(token: string) {
    try {
      await householdApi.declineInvitation(token.trim());
      flashOk("Invitation declined.");
      await loadWorkspace();
    } catch (err) {
      flashError(err, "Failed to decline invitation");
    }
  }

  async function handleCreateSelfProfile(e: React.FormEvent) {
    e.preventDefault();
    try {
      const p = await householdApi.createSelfProfile({
        dob: selfDob || undefined,
        blood_group: selfBlood || undefined,
      });
      setSelectedPatientId(p.id);
      flashOk("Personal health identity created.");
      await loadWorkspace();
    } catch (err) {
      flashError(err, "Failed to create health identity");
    }
  }

  async function handleCreateDependent(e: React.FormEvent) {
    e.preventDefault();
    if (!selectedHousehold) return;
    try {
      const res = await householdApi.createDependentProfile(selectedHousehold.id, {
        full_name: depName.trim(),
        relationship_label: depRel,
        profile_type: depType,
        authority_type: depAuthority,
        acknowledge_authority: depAck,
        blood_group: depBlood || undefined,
        known_conditions: depConditions || undefined,
      });
      setDepName("");
      setDepBlood("");
      setDepConditions("");
      setDepAck(false);
      setSelectedPatientId(res.patient.id);
      flashOk(`Dependent health profile created for ${res.patient.full_name}.`);
      await loadWorkspace();
      await loadSelectedHouseholdDetails(selectedHousehold.id);
    } catch (err) {
      flashError(err, "Failed to create dependent profile");
    }
  }

  async function handleAddFact(e: React.FormEvent) {
    e.preventDefault();
    if (!selectedProfile || !factValue.trim()) return;
    try {
      await householdApi.createFact(selectedProfile.id, {
        fact_type: factType,
        fact_value: factValue.trim(),
      });
      setFactValue("");
      flashOk("Observation recorded with caregiver/self attribution.");
      await loadSelectedProfileDetails(selectedProfile);
    } catch (err) {
      flashError(err, "Unable to record observation");
    }
  }

  async function handleUploadReport(e: React.FormEvent) {
    e.preventDefault();
    if (!selectedProfile || !reportTitle.trim() || !reportFile) return;
    try {
      const form = new FormData();
      form.append("title", reportTitle.trim());
      form.append("report_type", "lab");
      form.append("file", reportFile);
      await householdApi.uploadReport(selectedProfile.id, form);
      setReportTitle("");
      setReportFile(null);
      flashOk("Medical report uploaded to selected profile.");
      await loadSelectedProfileDetails(selectedProfile);
    } catch (err) {
      flashError(err, "Report upload failed");
    }
  }

  async function handleRequestCaregiverAccess(e: React.FormEvent) {
    e.preventDefault();
    if (!reqTargetPatientId || reqScopes.length === 0) return;
    try {
      await householdApi.requestCaregiverAccess(Number(reqTargetPatientId), {
        relationship_type: "CAREGIVER",
        requested_scopes: reqScopes,
        request_notes: reqNotes.trim() || undefined,
      });
      setReqNotes("");
      flashOk("Caregiver access request submitted. The profile owner or authorized manager must approve it.");
      await loadWorkspace();
    } catch (err) {
      flashError(err, "Failed to request caregiver access");
    }
  }

  async function handleApproveRequest(req: CaregiverRelationshipItem) {
    try {
      await householdApi.approveCaregiverRequest(req.id, {
        granted_scopes: req.requested_scopes,
        notes: "Approved in Family & Household Portal",
      });
      flashOk(`Approved caregiver request from ${req.caregiver_name || "caregiver"}.`);
      await loadWorkspace();
      await loadSelectedProfileDetails(selectedProfile);
    } catch (err) {
      flashError(err, "Failed to approve request");
    }
  }

  async function handleRejectRequest(req: CaregiverRelationshipItem) {
    try {
      await householdApi.rejectCaregiverRequest(req.id, "Declined by owner");
      flashOk("Caregiver request rejected.");
      await loadSelectedProfileDetails(selectedProfile);
    } catch (err) {
      flashError(err, "Failed to reject request");
    }
  }

  async function handleDirectGrant(e: React.FormEvent) {
    e.preventDefault();
    if (!selectedProfile || !grantUserId || grantScopes.length === 0) return;
    try {
      await householdApi.grantAccess(selectedProfile.id, {
        grantee_user_id: Number(grantUserId),
        scopes: grantScopes,
        valid_until: grantExpiry ? new Date(grantExpiry).toISOString() : undefined,
      });
      flashOk("Access scopes granted.");
      await loadSelectedProfileDetails(selectedProfile);
    } catch (err) {
      flashError(err, "Failed to grant access");
    }
  }

  async function handleRevokeGrant(grantId: number) {
    try {
      await householdApi.revokeAccessGrant(grantId, "Revoked in Portal");
      flashOk("Access grant revoked immediately.");
      await loadWorkspace();
      await loadSelectedProfileDetails(selectedProfile);
    } catch (err) {
      flashError(err, "Failed to revoke grant");
    }
  }

  function handleTriggerFamilySos() {
    if (!selectedProfile) {
      setSosError("Select or create an accessible health profile before triggering SOS.");
      return;
    }
    if (!activeScopes.has("EMERGENCY_TRIGGER")) {
      setSosError(`You do not hold EMERGENCY_TRIGGER permission for ${selectedProfile.full_name}. Request caregiver permission first.`);
      return;
    }
    setTriggeringSos(true);
    setSosError(null);
    const submitSos = (lat: number, lng: number, source: string, accuracy?: number) => {
      emergencyOrchApi
        .triggerSos({
          patient_id: selectedProfile.id,
          household_id: selectedHousehold?.id,
          emergency_type: emergencyType,
          symptoms: symptoms.trim() || undefined,
          lat,
          lng,
          origin_type: selectedProfile.is_self_owner ? "PATIENT_SELF" : "FAMILY_DELEGATE",
          location_source: source,
          location_accuracy_meters: accuracy,
          idempotency_key: crypto.randomUUID(),
        })
        .then(() => {
          setSymptoms("");
          loadWorkspace();
        })
        .catch((e) => setSosError(e instanceof ApiError ? e.message : "Failed to initiate emergency SOS"))
        .finally(() => setTriggeringSos(false));
    };

    const parsedLat = Number(manualLat);
    const parsedLng = Number(manualLng);
    if (
      manualLat.trim() !== "" &&
      manualLng.trim() !== "" &&
      !Number.isNaN(parsedLat) &&
      !Number.isNaN(parsedLng) &&
      parsedLat >= -90 &&
      parsedLat <= 90 &&
      parsedLng >= -180 &&
      parsedLng <= 180
    ) {
      return submitSos(parsedLat, parsedLng, "MANUAL_PIN");
    }

    if (!navigator.geolocation) {
      setGpsUnavailable(true);
      setSosError("Device GPS location is unavailable in this browser. Enter valid latitude and longitude coordinates manually below.");
      setTriggeringSos(false);
      return;
    }

    navigator.geolocation.getCurrentPosition(
      (pos) => submitSos(pos.coords.latitude, pos.coords.longitude, "FAMILY_DEVICE_GEOLOCATION", pos.coords.accuracy),
      () => {
        setGpsUnavailable(true);
        setSosError("Location permission denied or unavailable. Enable GPS access or enter manual coordinates below.");
        setTriggeringSos(false);
      },
      { timeout: 4000 }
    );
  }

  async function handleSendFamilyUpdate(e: React.FormEvent) {
    e.preventDefault();
    if (!active || !familyNote.trim()) return;
    setSubmittingNote(true);
    try {
      await emergencyOrchApi.submitIncident(active.id, {
        reported_text: familyNote.trim(),
        reporter_type: "FAMILY_WITNESS",
        report_type: "FAMILY_OBSERVATION",
        idempotency_key: crypto.randomUUID(),
      });
      setFamilyNote("");
      emergencyOrchApi.getIncidents(active.id).then(setIncidents).catch(() => {});
    } catch (err) {
      flashError(err, "Not permitted to submit incident update for this case");
    } finally {
      setSubmittingNote(false);
    }
  }

  function toggleScope(list: string[], setter: (v: string[]) => void, scope: string) {
    setter(list.includes(scope) ? list.filter((x) => x !== scope) : [...list, scope]);
  }

  if (loading) {
    return (
      <div className="mx-auto max-w-4xl px-5 py-16 text-center text-navy-900/50 text-sm">
        Loading household identity & caregiver portal…
      </div>
    );
  }

  const coMembersForGrant = (selectedHousehold?.account_memberships || []).filter((m) => m.user_id !== me?.id);
  const nonSelfHouseholdProfiles = (selectedHousehold?.members || []).filter(
    (hm) => !profiles.some((p) => p.id === hm.patient_id && (p.is_self_owner || p.is_representative_manager))
  );

  return (
    <div className="mx-auto max-w-5xl space-y-6 px-4 py-8 sm:px-6">
      {/* Header & Workspace Switchers */}
      <div className="card p-5 space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h1 className="font-display text-2xl font-bold text-navy-900">Household & Caregiver Coordination Portal</h1>
            <p className="text-xs text-navy-900/60">
              Individual health identities, explicit caregiver permission scopes, and emergency delegation.
            </p>
          </div>
          <div className="flex flex-wrap gap-2">
            {(
              [
                ["emergency", "Emergency Station"],
                ["households", `Households (${households.length})`],
                ["profiles", `Health Profiles (${profiles.length})`],
                ["access", "Caregiver Access & Consent"],
              ] as const
            ).map(([k, lbl]) => (
              <button
                key={k}
                type="button"
                onClick={() => setTab(k)}
                className={`btn text-xs ${tab === k ? "btn-primary" : "btn-secondary"}`}
              >
                {lbl}
              </button>
            ))}
          </div>
        </div>

        {/* Active Profile Switcher */}
        <div className="flex flex-wrap items-center justify-between gap-3 border-t border-navy-900/10 pt-3">
          <div className="flex items-center gap-2 text-xs">
            <span className="font-semibold text-navy-900/70">Active Health Profile:</span>
            {profiles.length > 0 ? (
              <select
                className="input !py-1 text-xs"
                value={selectedProfile?.id || ""}
                onChange={(e) => setSelectedPatientId(Number(e.target.value))}
              >
                {profiles.map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.full_name} ({p.profile_type || "SELF_OWNED"})
                  </option>
                ))}
              </select>
            ) : (
              <span className="text-navy-900/50 italic">No health profiles accessible yet</span>
            )}
          </div>

          {selectedProfile && (
            <div className="flex flex-wrap gap-1">
              {(selectedProfile.granted_scopes || []).map((s) => (
                <span key={s} className="pill bg-teal-50 text-teal-800 border border-teal-200 text-[10px]">
                  {s}
                </span>
              ))}
              {(!selectedProfile.granted_scopes || selectedProfile.granted_scopes.length === 0) && (
                <span className="pill bg-amber-50 text-amber-800 text-[10px]">No active scopes</span>
              )}
            </div>
          )}
        </div>
      </div>

      {actionBanner && <Banner>{actionBanner}</Banner>}
      {actionSuccess && (
        <div className="rounded-lg border border-emerald-200 bg-emerald-50 px-4 py-3 text-xs font-medium text-emerald-900">
          {actionSuccess}
        </div>
      )}

      {/* Pending Invitations Banner */}
      {pendingInvites.length > 0 && (
        <div className="card border-indigo-200 bg-indigo-50/40 p-4 space-y-2">
          <h2 className="text-sm font-bold text-indigo-950">Pending Household Invitations for {me?.email}</h2>
          <p className="text-xs text-indigo-900/75">
            An invitation was sent to your email. Accepting joins the household using the one-time token provided by the household owner.
          </p>
          <div className="flex flex-wrap gap-2">
            {pendingInvites.map((inv) => (
              <span key={inv.id} className="pill bg-white text-indigo-900 border border-indigo-200 text-xs">
                {inv.household_name || `Household #${inv.household_id}`} · {inv.intended_membership_role} ({inv.relationship_label})
              </span>
            ))}
          </div>
        </div>
      )}

      {/* TAB 1: EMERGENCY STATION */}
      {tab === "emergency" && (
        <div className="space-y-6">
          {active ? (
            <div className="space-y-5">
              <div className="card p-6 space-y-3">
                <div className="flex flex-wrap items-center justify-between gap-2 border-b border-navy-900/10 pb-3">
                  <div>
                    <span className="text-xs font-bold uppercase tracking-wider text-coral-600">
                      Active Emergency Case #{active.id}
                    </span>
                    <h2 className="font-display text-xl font-bold text-navy-900">
                      {active.patient.full_name} · {TYPE_LABEL[active.emergency_type] || active.emergency_type}
                    </h2>
                  </div>
                  <span className="pill bg-coral-50 text-coral-700 font-bold text-xs border border-coral-200">
                    Live Emergency Tracking
                  </span>
                </div>
                <StatusStepper status={active.status} />
              </div>

              <div className="grid gap-5 sm:grid-cols-2">
                <EtaCard c={active} />
                <div className="card p-5 space-y-2">
                  <h3 className="font-display text-base font-semibold text-navy-900">Receiving Hospital</h3>
                  {active.hospital ? (
                    <div className="text-sm text-navy-900/80 space-y-1">
                      <span className="pill bg-emerald-100 text-emerald-800 text-[11px] font-bold">✓ Confirmed Destination</span>
                      <p className="font-bold text-navy-900 text-base">{active.hospital.name}</p>
                      <p className="text-xs text-navy-900/70">{active.hospital.address}</p>
                      {active.doctor && (
                        <p className="text-xs text-navy-900/60 pt-1 border-t border-navy-900/10">
                          Attending: Dr. {active.doctor.name} ({active.doctor.specialty})
                        </p>
                      )}
                    </div>
                  ) : (
                    <p className="text-sm text-navy-900/50 italic">
                      Awaiting hospital referral coordination and explicit acceptance…
                    </p>
                  )}
                </div>
              </div>

              {familyOutcome && (
                <div className="card p-5 border-teal-200 bg-teal-50/30 space-y-2">
                  <div className="flex items-center justify-between">
                    <span className="text-xs font-bold uppercase tracking-wider text-teal-800">Care Disposition</span>
                    <span className="pill bg-teal-100 text-teal-900 text-[10px] font-bold">{familyOutcome.disposition}</span>
                  </div>
                  <p className="text-xs text-navy-900/80">{familyOutcome.disposition_notes}</p>
                </div>
              )}

              <div className="card p-5 space-y-3">
                <h3 className="font-display text-base font-semibold text-navy-900">Provide Bystander / Caregiver Update</h3>
                <form onSubmit={handleSendFamilyUpdate} className="flex gap-2">
                  <input
                    className="input text-xs"
                    placeholder="Enter observation or location update..."
                    value={familyNote}
                    onChange={(e) => setFamilyNote(e.target.value)}
                  />
                  <button type="submit" disabled={submittingNote || !familyNote.trim()} className="btn-primary text-xs shrink-0">
                    {submittingNote ? "Submitting…" : "Post Update"}
                  </button>
                </form>
                {incidents.length > 0 && (
                  <div className="space-y-2 max-h-40 overflow-y-auto pt-2 border-t border-navy-900/10">
                    {incidents.map((inc) => (
                      <div key={inc.id} className="rounded bg-navy-900/[0.03] p-2.5 text-xs">
                        <div className="flex justify-between text-[10px] text-navy-900/50 mb-0.5">
                          <span className="font-semibold uppercase">{inc.reporter_type.replace(/_/g, " ")}</span>
                          <span>{timeAgo(inc.received_at)}</span>
                        </div>
                        <p className="text-navy-900">{inc.reported_text}</p>
                      </div>
                    ))}
                  </div>
                )}
              </div>

              <div className="card p-5">
                <h3 className="font-display text-base font-semibold text-navy-900">Progress Timeline</h3>
                <ul className="mt-3 space-y-2">
                  {timeline.map((t, i) => (
                    <li key={i} className="flex justify-between gap-4 text-sm">
                      <span className="text-navy-900/80">{t.detail}</span>
                      <span className="shrink-0 text-navy-900/40 text-xs">{timeAgo(t.at)}</span>
                    </li>
                  ))}
                  {!timeline.length && <li className="text-xs text-navy-900/40 italic">Waiting for updates…</li>}
                </ul>
              </div>
            </div>
          ) : (
            <div className="card p-6 border-coral-200 bg-coral-50/20 space-y-4">
              {!selectedProfile ? (
                <div className="text-center py-6 space-y-2">
                  <p className="text-2xl">🏠</p>
                  <h2 className="font-display text-lg font-bold text-navy-900">No Authorized Health Profile Selected</h2>
                  <p className="text-xs text-navy-900/60 max-w-md mx-auto">
                    Create a household, accept an invitation, create your own or dependent profile, or ask a family member to grant caregiver scopes before triggering SOS.
                  </p>
                  <div className="pt-2 flex justify-center gap-2">
                    <button type="button" onClick={() => setTab("households")} className="btn-secondary text-xs">Go to Households</button>
                    <button type="button" onClick={() => setTab("profiles")} className="btn-primary text-xs">Manage Health Profiles</button>
                  </div>
                </div>
              ) : !activeScopes.has("EMERGENCY_TRIGGER") ? (
                <div className="rounded-lg border border-amber-200 bg-amber-50 p-4 text-xs text-amber-900 space-y-1">
                  <p className="font-bold">EMERGENCY_TRIGGER scope not granted for {selectedProfile.full_name}</p>
                  <p>Ask the profile owner to grant `EMERGENCY_TRIGGER` access in Caregiver Access & Consent before you can initiate SOS on their behalf.</p>
                </div>
              ) : (
                <>
                  <div>
                    <h2 className="font-display text-lg font-bold text-navy-900">
                      Trigger Emergency SOS for {selectedProfile.full_name}
                    </h2>
                    <p className="text-xs text-navy-900/60">
                      Initiating as {selectedProfile.is_self_owner ? "self-owner" : "authorized caregiver / representative"}.
                    </p>
                  </div>
                  {sosError && <Banner>{sosError}</Banner>}
                  <div className="grid grid-cols-3 gap-2 sm:grid-cols-6">
                    {TYPES.map((t) => (
                      <button
                        key={t}
                        type="button"
                        onClick={() => setEmergencyType(t)}
                        className={`rounded-md border px-3 py-2 text-xs font-semibold capitalize transition ${
                          emergencyType === t ? "border-coral-600 bg-coral-50 text-coral-700 font-bold" : "border-navy-900/15 bg-white text-navy-900/70"
                        }`}
                      >
                        {TYPE_LABEL[t]}
                      </button>
                    ))}
                  </div>
                  <textarea
                    className="input text-xs w-full"
                    rows={2}
                    placeholder="Observed symptoms or situation (optional)"
                    value={symptoms}
                    onChange={(e) => setSymptoms(e.target.value)}
                  />
                  {gpsUnavailable && (
                    <div className="grid grid-cols-2 gap-3 rounded-lg border border-amber-200 bg-amber-50/40 p-3">
                      <input type="number" step="any" className="input text-xs" placeholder="Latitude (e.g. 18.5204)" value={manualLat} onChange={(e) => setManualLat(e.target.value)} />
                      <input type="number" step="any" className="input text-xs" placeholder="Longitude (e.g. 73.8567)" value={manualLng} onChange={(e) => setManualLng(e.target.value)} />
                    </div>
                  )}
                  <button onClick={handleTriggerFamilySos} disabled={triggeringSos} className="btn-danger w-full py-2.5 text-sm font-bold">
                    {triggeringSos ? "Broadcasting Emergency SOS…" : `🆘 Trigger SOS for ${selectedProfile.full_name}`}
                  </button>
                </>
              )}
            </div>
          )}
        </div>
      )}

      {/* TAB 2: HOUSEHOLDS & INVITATIONS */}
      {tab === "households" && (
        <div className="grid gap-5 md:grid-cols-2">
          <div className="card p-5 space-y-4">
            <h2 className="font-display text-base font-bold text-navy-900">Create or Select Household</h2>
            <form onSubmit={handleCreateHousehold} className="space-y-3">
              <input
                className="input text-xs"
                required
                placeholder="Household name (e.g. Sharma Family)"
                value={newHouseholdName}
                onChange={(e) => setNewHouseholdName(e.target.value)}
              />
              <label className="flex items-center gap-2 text-xs text-navy-900/75">
                <input type="checkbox" checked={includeSelfInHouse} onChange={(e) => setIncludeSelfInHouse(e.target.checked)} />
                Include my personal health profile in this household (if present)
              </label>
              <button type="submit" className="btn-primary text-xs w-full">Create Household</button>
            </form>

            <div className="border-t border-navy-900/10 pt-3 space-y-2">
              <h3 className="text-xs font-bold uppercase tracking-wider text-navy-900/60">My Households</h3>
              {households.map((h) => (
                <button
                  key={h.id}
                  type="button"
                  onClick={() => setSelectedHouseholdId(h.id)}
                  className={`w-full text-left rounded-lg border p-3 text-xs transition ${
                    selectedHousehold?.id === h.id ? "border-teal-500 bg-teal-50/40" : "border-navy-900/10 hover:bg-navy-50"
                  }`}
                >
                  <div className="flex items-center justify-between font-bold text-navy-900">
                    <span>{h.name}</span>
                    <span className="pill bg-navy-900/5 text-[10px]">{h.my_membership_role || "MEMBER"}</span>
                  </div>
                  <p className="text-navy-900/60 mt-1">
                    {h.member_count} health member(s) · {h.account_count} registered account(s)
                  </p>
                </button>
              ))}
              {!households.length && <p className="text-xs text-navy-900/50 italic">You do not belong to any household yet.</p>}
            </div>

            <div className="border-t border-navy-900/10 pt-3 space-y-2">
              <h3 className="text-xs font-bold uppercase tracking-wider text-navy-900/60">Respond to Invitation Token</h3>
              <input
                className="input text-xs font-mono"
                placeholder="Paste invitation token..."
                value={tokenInput}
                onChange={(e) => setTokenInput(e.target.value)}
              />
              <div className="flex gap-2">
                <button type="button" disabled={!tokenInput.trim()} onClick={() => handleAcceptToken(tokenInput)} className="btn-primary text-xs flex-1">
                  Accept & Join
                </button>
                <button type="button" disabled={!tokenInput.trim()} onClick={() => handleDeclineToken(tokenInput)} className="btn-secondary text-xs">
                  Decline
                </button>
              </div>
            </div>
          </div>

          <div className="card p-5 space-y-4">
            <h2 className="font-display text-base font-bold text-navy-900">
              {selectedHousehold ? `${selectedHousehold.name} — Members & Invitations` : "Select a Household"}
            </h2>
            {selectedHousehold ? (
              <>
                <div className="space-y-2">
                  <h3 className="text-xs font-bold uppercase tracking-wider text-navy-900/60">Household Members (Directory Only)</h3>
                  {(selectedHousehold.members || []).map((m) => (
                    <div key={m.id} className="flex items-center justify-between rounded border border-navy-900/10 p-2.5 text-xs">
                      <div>
                        <p className="font-semibold text-navy-900">{m.display_name || `Member #${m.patient_id}`}</p>
                        <p className="text-[11px] text-navy-900/60">
                          {m.relationship_label} · {m.profile_type}
                        </p>
                      </div>
                      <span className="pill bg-navy-900/5 text-[10px]">Profile #{m.patient_id}</span>
                    </div>
                  ))}
                  {!(selectedHousehold.members || []).length && (
                    <p className="text-xs text-navy-900/50 italic">No health profiles added to this household yet.</p>
                  )}
                </div>

                {selectedHousehold.my_membership_role === "OWNER" && (
                  <form onSubmit={handleCreateInvitation} className="border-t border-navy-900/10 pt-3 space-y-2">
                    <h3 className="text-xs font-bold uppercase tracking-wider text-navy-900/60">Invite Registered Account</h3>
                    <input className="input text-xs" type="email" required placeholder="Invitee email" value={inviteEmail} onChange={(e) => setInviteEmail(e.target.value)} />
                    <div className="grid grid-cols-2 gap-2">
                      <select className="input text-xs" value={inviteRole} onChange={(e) => setInviteRole(e.target.value as "MEMBER" | "OWNER")}>
                        <option value="MEMBER">MEMBER</option>
                        <option value="OWNER">OWNER</option>
                      </select>
                      <select className="input text-xs" value={inviteRel} onChange={(e) => setInviteRel(e.target.value)}>
                        {["SPOUSE", "PARENT", "CHILD", "SIBLING", "GRANDPARENT", "GUARDIAN", "CAREGIVER", "OTHER"].map((r) => (
                          <option key={r} value={r}>{r}</option>
                        ))}
                      </select>
                    </div>
                    <button type="submit" className="btn-primary text-xs w-full">Send Invitation</button>
                  </form>
                )}

                {createdToken && (
                  <div className="rounded border border-amber-300 bg-amber-50 p-3 text-xs space-y-1">
                    <p className="font-bold text-amber-950">One-Time Invitation Token (share directly with invitee):</p>
                    <p className="font-mono break-all select-all text-amber-900">{createdToken}</p>
                  </div>
                )}

                {invitations.length > 0 && (
                  <div className="border-t border-navy-900/10 pt-3 space-y-1.5">
                    <h3 className="text-xs font-bold uppercase tracking-wider text-navy-900/60">Invitations</h3>
                    {invitations.map((inv) => (
                      <div key={inv.id} className="flex items-center justify-between text-xs border border-navy-900/10 rounded p-2">
                        <div>
                          <span className="font-medium">{inv.invited_email}</span>
                          <span className="ml-2 text-navy-900/50">({inv.status})</span>
                        </div>
                        {inv.status === "PENDING" && selectedHousehold.my_membership_role === "OWNER" && (
                          <button
                            type="button"
                            onClick={() => householdApi.revokeInvitation(inv.id).then(() => loadSelectedHouseholdDetails(selectedHousehold.id))}
                            className="text-coral-600 font-semibold hover:underline"
                          >
                            Revoke
                          </button>
                        )}
                      </div>
                    ))}
                  </div>
                )}
              </>
            ) : (
              <p className="text-xs text-navy-900/50 italic">Create or select a household on the left.</p>
            )}
          </div>
        </div>
      )}

      {/* TAB 3: HEALTH PROFILES & SCOPED VAULT */}
      {tab === "profiles" && (
        <div className="grid gap-5 md:grid-cols-2">
          <div className="space-y-5">
            {!hasSelfProfile && (
              <form onSubmit={handleCreateSelfProfile} className="card p-5 space-y-3">
                <h2 className="font-display text-base font-bold text-navy-900">Create My Personal Health Identity</h2>
                <p className="text-xs text-navy-900/60">Create your own individual patient health profile if you want one under your account.</p>
                <div className="grid grid-cols-2 gap-2">
                  <input className="input text-xs" type="date" value={selfDob} onChange={(e) => setSelfDob(e.target.value)} />
                  <input className="input text-xs" placeholder="Blood group (e.g. O+)" value={selfBlood} onChange={(e) => setSelfBlood(e.target.value)} />
                </div>
                <button type="submit" className="btn-primary text-xs w-full">Create Personal Health Profile</button>
              </form>
            )}

            <form onSubmit={handleCreateDependent} className="card p-5 space-y-3">
              <h2 className="font-display text-base font-bold text-navy-900">Add Dependent / Representative Profile</h2>
              {!selectedHousehold ? (
                <p className="text-xs text-amber-800">Create or join a household first before adding a dependent.</p>
              ) : (
                <>
                  <input className="input text-xs" required placeholder="Dependent full name (e.g. Aarav or Grandmother)" value={depName} onChange={(e) => setDepName(e.target.value)} />
                  <div className="grid grid-cols-2 gap-2">
                    <select className="input text-xs" value={depRel} onChange={(e) => setDepRel(e.target.value)}>
                      {["CHILD", "PARENT", "GRANDPARENT", "SPOUSE", "GUARDIAN", "OTHER"].map((r) => (
                        <option key={r} value={r}>{r}</option>
                      ))}
                    </select>
                    <select className="input text-xs" value={depType} onChange={(e) => setDepType(e.target.value as "DEPENDENT" | "REPRESENTATIVE_MANAGED")}>
                      <option value="DEPENDENT">DEPENDENT</option>
                      <option value="REPRESENTATIVE_MANAGED">REPRESENTATIVE_MANAGED</option>
                    </select>
                  </div>
                  <div className="grid grid-cols-2 gap-2">
                    <select className="input text-xs" value={depAuthority} onChange={(e) => setDepAuthority(e.target.value as "PARENT_GUARDIAN" | "REPRESENTATIVE_DECLARED")}>
                      <option value="PARENT_GUARDIAN">PARENT_GUARDIAN</option>
                      <option value="REPRESENTATIVE_DECLARED">REPRESENTATIVE_DECLARED</option>
                    </select>
                    <input className="input text-xs" placeholder="Blood group (optional)" value={depBlood} onChange={(e) => setDepBlood(e.target.value)} />
                  </div>
                  <input className="input text-xs" placeholder="Known baseline conditions (optional)" value={depConditions} onChange={(e) => setDepConditions(e.target.value)} />
                  <label className="flex items-start gap-2 text-xs text-navy-900/80">
                    <input type="checkbox" required checked={depAck} onChange={(e) => setDepAck(e.target.checked)} />
                    <span>I acknowledge parent, guardian, or declared representative caregiving authority to manage this non-account profile.</span>
                  </label>
                  <button type="submit" disabled={!depAck} className="btn-primary text-xs w-full">Create Dependent Profile</button>
                </>
              )}
            </form>
          </div>

          {/* Selected Profile Health Workspace */}
          <div className="card p-5 space-y-4">
            <h2 className="font-display text-base font-bold text-navy-900">
              {selectedProfile ? `Scoped Vault: ${selectedProfile.full_name}` : "Select an Accessible Profile"}
            </h2>
            {selectedProfile ? (
              <div className="space-y-4 text-xs">
                <div className="rounded bg-navy-900/[0.03] p-3 space-y-1">
                  <p><strong>Profile Type:</strong> {selectedProfile.profile_type} · <strong>Authority:</strong> {selectedProfile.authority_type}</p>
                  <p><strong>Blood Group:</strong> {selectedProfile.blood_group || "Not recorded"} · <strong>Phone:</strong> {selectedProfile.phone || "Not recorded"}</p>
                  {vault && (
                    <p className="text-navy-900/70">
                      Reports: {vault.total_reports} · Clinical Facts: {vault.total_facts}
                    </p>
                  )}
                </div>

                {/* Facts */}
                {activeScopes.has("CLINICAL_FACT_READ") ? (
                  <div className="space-y-2">
                    <h3 className="font-bold text-navy-900">Conditions, Allergies & Medications</h3>
                    {facts.map((f) => (
                      <div key={f.id} className="rounded border border-navy-900/10 p-2 flex justify-between">
                        <span><strong>{f.fact_type}:</strong> {f.fact_value}</span>
                        <span className="text-navy-900/50">{f.provenance_records?.[0]?.source_type || "UNVERIFIED"}</span>
                      </div>
                    ))}
                    {!facts.length && <p className="text-navy-900/50 italic">No clinical facts recorded yet.</p>}
                  </div>
                ) : (
                  <p className="rounded border border-amber-200 bg-amber-50 p-2 text-amber-900">
                    🔒 Conditions/facts hidden (requires `CLINICAL_FACT_READ`).
                  </p>
                )}

                {activeScopes.has("CLINICAL_FACT_MANAGE") && (
                  <form onSubmit={handleAddFact} className="flex gap-2">
                    <select className="input text-xs w-32" value={factType} onChange={(e) => setFactType(e.target.value)}>
                      <option value="ALLERGY">ALLERGY</option>
                      <option value="CONDITION">CONDITION</option>
                      <option value="MEDICATION">MEDICATION</option>
                    </select>
                    <input className="input text-xs" placeholder="Add observation..." value={factValue} onChange={(e) => setFactValue(e.target.value)} />
                    <button type="submit" className="btn-primary text-xs">Add</button>
                  </form>
                )}

                {/* Reports */}
                {activeScopes.has("MEDICAL_REPORT_READ") ? (
                  <div className="space-y-1.5 border-t border-navy-900/10 pt-3">
                    <h3 className="font-bold text-navy-900">Medical Reports</h3>
                    {reports.map((r) => (
                      <div key={r.id} className="rounded border border-navy-900/10 p-2 flex justify-between">
                        <span>{r.title} ({r.report_type})</span>
                        <span className="text-navy-900/50">OCR: {r.ocr_status}</span>
                      </div>
                    ))}
                    {!reports.length && <p className="text-navy-900/50 italic">No reports uploaded yet.</p>}
                  </div>
                ) : (
                  <p className="rounded border border-amber-200 bg-amber-50 p-2 text-amber-900">
                    🔒 Reports hidden (requires `MEDICAL_REPORT_READ`).
                  </p>
                )}

                {activeScopes.has("MEDICAL_REPORT_UPLOAD") && (
                  <form onSubmit={handleUploadReport} className="space-y-2 border-t border-navy-900/10 pt-3">
                    <h4 className="font-semibold text-navy-900">Upload Medical Report</h4>
                    <input className="input text-xs" placeholder="Report title" value={reportTitle} onChange={(e) => setReportTitle(e.target.value)} />
                    <input type="file" className="text-xs" onChange={(e) => setReportFile(e.target.files?.[0] || null)} />
                    <button type="submit" disabled={!reportTitle.trim() || !reportFile} className="btn-secondary text-xs">Upload Report</button>
                  </form>
                )}

                {activeScopes.has("CARE_CONTINUITY_READ") && followUps.length > 0 && (
                  <div className="border-t border-navy-900/10 pt-3 space-y-1">
                    <h3 className="font-bold text-navy-900">Post-Emergency Follow-Ups ({followUps.length})</h3>
                    {followUps.map((fu) => (
                      <p key={fu.id} className="text-navy-900/75">{fu.specialty}: {fu.instructions} ({fu.status})</p>
                    ))}
                  </div>
                )}
              </div>
            ) : (
              <p className="text-xs text-navy-900/50 italic">No profile selected.</p>
            )}
          </div>
        </div>
      )}

      {/* TAB 4: CAREGIVER ACCESS & CONSENT MANAGEMENT */}
      {tab === "access" && (
        <div className="grid gap-5 md:grid-cols-2">
          {/* Left: Request Caregiver Access */}
          <div className="card p-5 space-y-4">
            <h2 className="font-display text-base font-bold text-navy-900">Request Caregiver Access</h2>
            <p className="text-xs text-navy-900/60">
              Select another household member profile and request specific permission scopes. Sharing household membership alone never grants access.
            </p>
            <form onSubmit={handleRequestCaregiverAccess} className="space-y-3">
              <select
                className="input text-xs"
                value={reqTargetPatientId}
                onChange={(e) => setReqTargetPatientId(e.target.value ? Number(e.target.value) : "")}
              >
                <option value="">Select household member profile…</option>
                {nonSelfHouseholdProfiles.map((m) => (
                  <option key={m.patient_id} value={m.patient_id}>
                    {m.display_name || `Member #${m.patient_id}`} ({m.relationship_label})
                  </option>
                ))}
              </select>
              <div className="grid grid-cols-2 gap-1.5 text-xs">
                {SCOPE_OPTIONS.map((s) => (
                  <label key={s.key} className="flex items-center gap-1.5">
                    <input
                      type="checkbox"
                      checked={reqScopes.includes(s.key)}
                      onChange={() => toggleScope(reqScopes, setReqScopes, s.key)}
                    />
                    <span>{s.label}</span>
                  </label>
                ))}
              </div>
              <input className="input text-xs" placeholder="Reason or caregiving note (optional)" value={reqNotes} onChange={(e) => setReqNotes(e.target.value)} />
              <button type="submit" disabled={!reqTargetPatientId || reqScopes.length === 0} className="btn-primary text-xs w-full">
                Submit Caregiver Request
              </button>
            </form>
          </div>

          {/* Right: Manage Caregivers & Active Grants for Selected Profile */}
          <div className="card p-5 space-y-4">
            <h2 className="font-display text-base font-bold text-navy-900">
              {selectedProfile ? `Consent & Access Grants for ${selectedProfile.full_name}` : "Select a Profile"}
            </h2>
            {selectedProfile ? (
              <div className="space-y-4 text-xs">
                {/* Caregiver Requests */}
                <div className="space-y-2">
                  <h3 className="font-bold uppercase tracking-wider text-navy-900/60">Caregiver Requests</h3>
                  {caregivers.map((c) => (
                    <div key={c.id} className="rounded border border-navy-900/10 p-2.5 space-y-1.5">
                      <div className="flex justify-between font-semibold">
                        <span>{c.caregiver_name || c.caregiver_email || `User #${c.caregiver_user_id}`}</span>
                        <span className="pill bg-navy-900/5 text-[10px]">{c.status}</span>
                      </div>
                      <p className="text-navy-900/60">Scopes: {(c.requested_scopes || []).join(", ")}</p>
                      {c.status === "PENDING" && selectedProfile.can_manage_consent && (
                        <div className="flex gap-2">
                          <button type="button" onClick={() => handleApproveRequest(c)} className="btn-primary text-xs py-1 px-2.5">Approve</button>
                          <button type="button" onClick={() => handleRejectRequest(c)} className="btn-secondary text-xs py-1 px-2.5">Reject</button>
                        </div>
                      )}
                    </div>
                  ))}
                  {!caregivers.length && <p className="text-navy-900/50 italic">No caregiver requests yet.</p>}
                </div>

                {/* Direct Grant by Consent Owner */}
                {selectedProfile.can_manage_consent && coMembersForGrant.length > 0 && (
                  <form onSubmit={handleDirectGrant} className="border-t border-navy-900/10 pt-3 space-y-2">
                    <h3 className="font-bold uppercase tracking-wider text-navy-900/60">Direct Scope Grant to Household Account</h3>
                    <select className="input text-xs" value={grantUserId} onChange={(e) => setGrantUserId(e.target.value ? Number(e.target.value) : "")}>
                      <option value="">Select household account…</option>
                      {coMembersForGrant.map((m) => (
                        <option key={m.user_id} value={m.user_id}>
                          {m.user_name} ({m.user_email})
                        </option>
                      ))}
                    </select>
                    <div className="grid grid-cols-2 gap-1.5">
                      {SCOPE_OPTIONS.map((s) => (
                        <label key={s.key} className="flex items-center gap-1.5">
                          <input type="checkbox" checked={grantScopes.includes(s.key)} onChange={() => toggleScope(grantScopes, setGrantScopes, s.key)} />
                          <span>{s.label}</span>
                        </label>
                      ))}
                    </div>
                    <input className="input text-xs" type="datetime-local" value={grantExpiry} onChange={(e) => setGrantExpiry(e.target.value)} />
                    <button type="submit" disabled={!grantUserId || grantScopes.length === 0} className="btn-primary text-xs w-full">
                      Grant Scoped Access
                    </button>
                  </form>
                )}

                {/* Active & Revoked Grants */}
                <div className="border-t border-navy-900/10 pt-3 space-y-1.5">
                  <h3 className="font-bold uppercase tracking-wider text-navy-900/60">Access Grants</h3>
                  {grants.map((g) => (
                    <div key={g.id} className="flex items-center justify-between rounded border border-navy-900/10 p-2">
                      <div>
                        <span className="font-semibold">{g.scope}</span> · {g.grantee_name || `User #${g.grantee_user_id}`}
                        <span className="ml-2 text-navy-900/50">({g.status})</span>
                      </div>
                      {g.status === "ACTIVE" && selectedProfile.can_manage_consent && (
                        <button type="button" onClick={() => handleRevokeGrant(g.id)} className="text-coral-600 font-semibold hover:underline">
                          Revoke
                        </button>
                      )}
                    </div>
                  ))}
                  {!grants.length && <p className="text-navy-900/50 italic">No explicit grants recorded.</p>}
                </div>

                {/* Consent Ledger */}
                {selectedProfile.can_manage_consent && consents.length > 0 && (
                  <div className="border-t border-navy-900/10 pt-3 space-y-1 max-h-40 overflow-y-auto">
                    <h3 className="font-bold uppercase tracking-wider text-navy-900/60">Consent History</h3>
                    {consents.map((c) => (
                      <p key={c.id} className="text-[11px] text-navy-900/70">
                        {c.consent_type} ({c.action}) — {c.scope_snapshot || c.authority_basis}
                      </p>
                    ))}
                  </div>
                )}
              </div>
            ) : (
              <p className="text-xs text-navy-900/50 italic">No profile selected.</p>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
