import { useCallback, useEffect, useRef, useState } from "react";
import {
  aiIntelApi,
  api,
  ApiError,
  CaseDetail,
  ClinicalHandoverItem,
  DoctorSummary,
  emergencyOrchApi,
  HospitalAiReadinessResponse,
  HospitalCapability,
  HospitalCommandCentreSummaryResponse,
  HospitalDepartment,
  HospitalIncomingJourneyItem,
  HospitalIncomingJourneyResponse,
  HospitalPrearrivalPacketResponse,
  HospitalProfile,
  OperationalResource,
  referralApi,
  ReferralItem,
  ResourceHistoryResponse,
  ResourceStatusHistory,
  postEmergencyApi,
  EmergencyOutcome,
  DischargeSummary,
  hospitalStaffApi,
  StaffMembershipItem,
  StaffInvitationItem,
  VerificationEventItem,
  hospitalInventoryApi,
  PhysicalResourceUnitItem,
} from "../lib/api";
import { useAuth } from "../lib/auth";
import HospitalApplicantDashboard from "./HospitalApplicantDashboard";
import { useEmergencyEvents, useWsConnectionStatus } from "../lib/ws";
import { TYPE_LABEL, priorityLabel, timeAgo } from "../lib/format";
import {
  HospitalIncomingBanner,
  HospitalIncomingJourneyMapModal,
  HospitalLiveIncomingMap,
  HospitalMedicalBriefModal,
} from "../components/hospital/HospitalIncomingJourneyCard";
import StatusStepper from "../components/StatusStepper";
import PhysicalBedBoardPanel from "../components/hospital/PhysicalBedBoardPanel";
import EncounterRegistryPanel from "../components/hospital/EncounterRegistryPanel";
import ClinicalCoordinationPanel from "../components/hospital/ClinicalCoordinationPanel";
import {
  HandoverStatusBadge,
} from "../components/StatusBadges";

type TabKey =
  | "queue"
  | "referrals"
  | "resources"
  | "bed_board"
  | "encounters"
  | "clinical"
  | "profile"
  | "departments"
  | "capabilities"
  | "staff";

export default function HospitalDashboard() {
  const { me } = useAuth();
  return me?.role === "applicant" ? <HospitalApplicantDashboard /> : <HospitalOperationsDashboard />;
}

function HospitalOperationsDashboard() {
  const { me } = useAuth();
  const perms = me?.institutional_permissions || [];
  const hasPerm = (p: string) => perms.includes(p);

  const [activeTab, setActiveTab] = useState<TabKey>("queue");

  // Queue state
  const [queue, setQueue] = useState<CaseDetail[]>([]);
  const [loadingQueue, setLoadingQueue] = useState(true);
  const [queueError, setQueueError] = useState<string | null>(null);
  const [resourcesUnavailable, setResourcesUnavailable] = useState(false);
  const [selected, setSelected] = useState<CaseDetail | null>(null);
  const [doctors, setDoctors] = useState<DoctorSummary[]>([]);

  // Registry state
  const [profile, setProfile] = useState<HospitalProfile | null>(null);
  const [departments, setDepartments] = useState<HospitalDepartment[]>([]);
  const [capabilities, setCapabilities] = useState<HospitalCapability[]>([]);
  const [registryMessage, setRegistryMessage] = useState<string | null>(null);

  // Incoming Referrals State (Prompt 07)
  const [incomingReferrals, setIncomingReferrals] = useState<ReferralItem[]>([]);
  const [loadingReferrals, setLoadingReferrals] = useState(false);
  const [incomingReferralsError, setIncomingReferralsError] = useState<string | null>(null);
  const [referralFilter, setReferralFilter] = useState<string>("ALL");
  const [selectedReferral, setSelectedReferral] = useState<ReferralItem | null>(null);
  const [acceptModalRef, setAcceptModalRef] = useState<ReferralItem | null>(null);
  const [acceptNotes, setAcceptNotes] = useState("");
  const [acceptResourceType, setAcceptResourceType] = useState("ER_BED");
  const [declineModalRef, setDeclineModalRef] = useState<ReferralItem | null>(null);
  const [declineReason, setDeclineReason] = useState("NO_BEDS");
  const [declineNotes, setDeclineNotes] = useState("");
  const [clarifyModalRef, setClarifyModalRef] = useState<ReferralItem | null>(null);
  const [clarifyQuestion, setClarifyQuestion] = useState("");
  const [actionInProgress, setActionInProgress] = useState(false);
  const [actionError, setActionError] = useState<string | null>(null);
  const [bindBedRef, setBindBedRef] = useState<ReferralItem | null>(null);
  const [availableBedsForBind, setAvailableBedsForBind] = useState<PhysicalResourceUnitItem[]>([]);
  const [selectedBedToBind, setSelectedBedToBind] = useState<string>("");
  const [bindingBed, setBindingBed] = useState(false);

  // Operational Resource Intelligence (Prompt 06)
  const [operationalResources, setOperationalResources] = useState<OperationalResource[]>([]);
  const [resourceFilter, setResourceFilter] = useState<string>("ALL");
  const [attestModalResource, setAttestModalResource] = useState<OperationalResource | null>(null);
  const [attestForm, setAttestForm] = useState({
    staffed_capacity: 0,
    occupied_count: 0,
    maintenance_count: 0,
    operational_status: "FUNCTIONAL",
    status_source: "STAFF_ATTESTED",
    remarks: "",
  });
  const [historyModalResource, setHistoryModalResource] = useState<OperationalResource | null>(null);
  const [historyData, setHistoryData] = useState<ResourceStatusHistory[]>([]);
  const [loadingHistory, setLoadingHistory] = useState(false);

  // Handover review & acknowledgement state
  const [viewHandoverCaseId, setViewHandoverCaseId] = useState<number | null>(null);
  const [hospReadiness, setHospReadiness] = useState<HospitalAiReadinessResponse | null>(null);
  const [aiPrearrivalPacket, setAiPrearrivalPacket] = useState<HospitalPrearrivalPacketResponse | null>(null);
  const [aiPrearrivalSharedPacket, setAiPrearrivalSharedPacket] = useState<Record<string, any> | null>(null);
  const [aiPrearrivalError, setAiPrearrivalError] = useState<string | null>(null);
  const [incomingJourneyMap, setIncomingJourneyMap] = useState<HospitalIncomingJourneyResponse | null>(null);
  const [loadingJourneyMap, setLoadingJourneyMap] = useState(false);
  const [journeyMapError, setJourneyMapError] = useState<string | null>(null);
  const [journeyMapOpenCaseId, setJourneyMapOpenCaseId] = useState<number | null>(null);
  const [commandSummary, setCommandSummary] = useState<HospitalCommandCentreSummaryResponse | null>(null);
  const [allIncomingJourneys, setAllIncomingJourneys] = useState<HospitalIncomingJourneyItem[]>([]);
  const [loadingAllJourneys, setLoadingAllJourneys] = useState(false);
  const [allJourneysError, setAllJourneysError] = useState<string | null>(null);
  const [focusedMapCaseId, setFocusedMapCaseId] = useState<number | null>(null);
  const journeyRequest = useRef(0);
  const wsStatus = useWsConnectionStatus();
  const [handoverDetail, setHandoverDetail] = useState<ClinicalHandoverItem | null>(null);
  const [handoverAckRemarks, setHandoverAckRemarks] = useState<string>("");
  const [acknowledging, setAcknowledging] = useState<boolean>(false);

  // Post-Emergency Continuity State (Prompt 10)
  const [selectedOutcome, setSelectedOutcome] = useState<EmergencyOutcome | null>(null);
  const [selectedDischarge, setSelectedDischarge] = useState<DischargeSummary | null>(null);
  const [outcomeModalOpen, setOutcomeModalOpen] = useState(false);
  const [hospOutcomeDisposition, setHospOutcomeDisposition] = useState("DISCHARGED");
  const [hospOutcomeNotes, setHospOutcomeNotes] = useState("");
  const [hospOutcomeDept, setHospOutcomeDept] = useState("");
  const [hospOutcomeFacility, setHospOutcomeFacility] = useState("");
  const [hospAmendmentReason, setHospAmendmentReason] = useState("");
  const [savingHospOutcome, setSavingHospOutcome] = useState(false);

  const [uploadDocModalOpen, setUploadDocModalOpen] = useState(false);
  const [uploadDocFile, setUploadDocFile] = useState<File | null>(null);
  const [uploadDocTitle, setUploadDocTitle] = useState("Hospital Discharge Summary Record");
  const [uploadDocType, setUploadDocType] = useState("Discharge Summary");
  const [uploadingDoc, setUploadingDoc] = useState(false);

  // Department creation form state
  const [deptForm, setDeptForm] = useState({
    department_name: "",
    department_code: "",
    description: "",
    contact_information: "",
  });
  const [showDeptModal, setShowDeptModal] = useState(false);

  // Capability creation form state
  const [capForm, setCapForm] = useState({
    capability_code: "",
    capability_name: "",
    capability_category: "DIAGNOSTIC",
    department_id: "",
    description: "",
    availability_mode: "24_7" as const,
  });
  const [showCapModal, setShowCapModal] = useState(false);

  // Profile edit state
  const [editingProfile, setEditingProfile] = useState(false);
  const [profileForm, setProfileForm] = useState({
    name: "",
    phone: "",
    contact_email: "",
    hospital_type: "GENERAL",
    address: "",
    city: "",
    lat: "",
    lng: "",
  });

  const refreshQueue = useCallback(() => {
    setLoadingQueue(true);
    setQueueError(null);
    api.get<CaseDetail[]>("/hospital/queue").then((rows) => {
      setQueue(rows);
      setSelected((cur) => (cur ? rows.find((r) => r.id === cur.id) || cur : rows[0] || null));
    }).catch((err: unknown) => {
      setQueueError(err instanceof Error ? err.message : "Failed to load hospital emergency queue");
    }).finally(() => {
      setLoadingQueue(false);
    });
  }, []);

  const loadOperationalResources = useCallback(() => {
    api.get<OperationalResource[]>("/hospital/resources")
      .then((rows) => {
        setOperationalResources(rows);
        setResourcesUnavailable(false);
      })
      .catch(() => setResourcesUnavailable(true));
    if (perms.includes("RESOURCE_READ")) {
      referralApi.getCommandCentreSummary()
        .then(setCommandSummary)
        .catch(() => {});
    }
  }, [perms]);

  const loadRegistry = useCallback(() => {
    Promise.all([
      api.get<HospitalProfile>("/hospital/profile"),
      api.get<HospitalDepartment[]>("/hospital/departments"),
      api.get<HospitalCapability[]>("/hospital/capabilities"),
    ])
      .then(([prof, depts, caps]) => {
        setProfile(prof);
        setDepartments(depts);
        setCapabilities(caps);
        setProfileForm({
          name: prof.name || "",
          phone: prof.phone || "",
          contact_email: prof.contact_email || "",
          hospital_type: prof.hospital_type || "GENERAL",
          address: prof.address || "",
          city: prof.city || "",
          lat: prof.lat != null ? String(prof.lat) : "",
          lng: prof.lng != null ? String(prof.lng) : "",
        });
      })
      .catch((err) => {
        setRegistryMessage(`Unable to load registry: ${err.message}`);
      });
  }, []);

  const loadAllIncomingJourneys = useCallback(() => {
    if (!perms.includes("REFERRAL_REVIEW")) return;
    setLoadingAllJourneys(true);
    setAllJourneysError(null);
    referralApi.getAllIncomingJourneys()
      .then((res) => setAllIncomingJourneys(res.journeys || []))
      .catch((err) => setAllJourneysError(err instanceof ApiError ? err.message : "Could not load live incoming map"))
      .finally(() => setLoadingAllJourneys(false));
  }, [perms]);

  const loadIncomingReferrals = useCallback(() => {
    setLoadingReferrals(true);
    referralApi
      .getIncoming(referralFilter === "ALL" ? undefined : referralFilter)
      .then((res) => {
        setIncomingReferrals(res.items);
        setIncomingReferralsError(null);
      })
      .catch((err) => {
        setIncomingReferralsError(err instanceof ApiError ? err.message : "Incoming referrals are unavailable.");
      })
      .finally(() => setLoadingReferrals(false));
    aiIntelApi.getHospitalReadiness().then(setHospReadiness).catch(() => {});
    loadAllIncomingJourneys();
  }, [referralFilter, loadAllIncomingJourneys]);

  async function handleAcceptReferral() {
    if (!acceptModalRef) return;
    setActionInProgress(true);
    setActionError(null);
    try {
      await referralApi.accept(acceptModalRef.id, acceptNotes || undefined, acceptResourceType);
      setAcceptModalRef(null);
      setAcceptNotes("");
      loadIncomingReferrals();
      refreshQueue();
      loadOperationalResources();
      setRegistryMessage("Referral successfully accepted! Bed/resource reserved.");
    } catch (err: any) {
      setActionError(err.message || "Failed to accept referral.");
    } finally {
      setActionInProgress(false);
    }
  }

  async function handleDeclineReferral() {
    if (!declineModalRef) return;
    setActionInProgress(true);
    setActionError(null);
    try {
      await referralApi.decline(declineModalRef.id, declineReason, declineNotes || undefined);
      setDeclineModalRef(null);
      setDeclineNotes("");
      loadIncomingReferrals();
      setRegistryMessage("Referral declined.");
    } catch (err: any) {
      setActionError(err.message || "Failed to decline referral.");
    } finally {
      setActionInProgress(false);
    }
  }

  async function handleRequestClarification() {
    if (!clarifyModalRef || !clarifyQuestion.trim()) return;
    setActionInProgress(true);
    setActionError(null);
    try {
      await referralApi.requestClarification(clarifyModalRef.id, clarifyQuestion.trim());
      setClarifyModalRef(null);
      setClarifyQuestion("");
      loadIncomingReferrals();
      setRegistryMessage("Clarification question sent to emergency coordinator.");
    } catch (err: any) {
      setActionError(err.message || "Failed to submit clarification question.");
    } finally {
      setActionInProgress(false);
    }
  }

  async function openBindBedPicker(refItem: ReferralItem) {
    setBindBedRef(refItem);
    setSelectedBedToBind("");
    try {
      const res = await hospitalInventoryApi.listPhysicalUnits({ display_status: "Available" });
      setAvailableBedsForBind(res.items);
    } catch {
      setAvailableBedsForBind([]);
    }
  }

  async function handleBindBedToReferral() {
    if (!bindBedRef || !selectedBedToBind || !bindBedRef.active_reservation_id) return;
    setBindingBed(true);
    try {
      await hospitalInventoryApi.createAllocation({
        physical_resource_unit_id: Number(selectedBedToBind),
        resource_reservation_id: bindBedRef.active_reservation_id,
        emergency_case_id: bindBedRef.emergency_case_id,
      });
      setBindBedRef(null);
      setSelectedBedToBind("");
      loadIncomingReferrals();
      loadOperationalResources();
      refreshQueue();
      setRegistryMessage(`Physical bed bound to Referral #${bindBedRef.id}.`);
    } catch (err: unknown) {
      setActionError(err instanceof Error ? err.message : "Failed to bind physical bed");
    } finally {
      setBindingBed(false);
    }
  }

  useEffect(() => {
    if (!perms.length) return;
    if (perms.includes("ENCOUNTER_OPERATIONAL_READ")) refreshQueue();
    if (perms.includes("RESOURCE_READ") || perms.includes("PHYSICAL_RESOURCE_READ")) {
      loadOperationalResources();
      loadRegistry();
    }
    if (perms.includes("REFERRAL_REVIEW")) loadIncomingReferrals();
  }, [perms, refreshQueue, loadOperationalResources, loadIncomingReferrals, loadRegistry]);

  useEffect(() => {
    if (!perms.length) return;
    if (activeTab === "resources" && perms.includes("RESOURCE_READ")) {
      loadOperationalResources();
    } else if (activeTab === "referrals" && perms.includes("REFERRAL_REVIEW")) {
      loadIncomingReferrals();
    } else if (activeTab === "bed_board" || activeTab === "encounters" || activeTab === "clinical") {
      loadRegistry();
      if (perms.includes("RESOURCE_READ")) loadOperationalResources();
    } else if (activeTab !== "queue" && activeTab !== "staff") {
      loadRegistry();
    }
  }, [activeTab, perms, loadRegistry, loadOperationalResources, loadIncomingReferrals]);

  const refreshIncomingJourneyMap = useCallback(async (caseId: number) => {
    const request = ++journeyRequest.current;
    setIncomingJourneyMap((current) => current?.emergency_case_id === caseId ? current : null);
    setLoadingJourneyMap(true);
    setJourneyMapError(null);
    try {
      const res = await referralApi.getIncomingJourney(caseId);
      if (request === journeyRequest.current) setIncomingJourneyMap(res);
    } catch (err) {
      if (request === journeyRequest.current) {
        setIncomingJourneyMap(null);
        setJourneyMapError(err instanceof ApiError ? err.message : "Could not load incoming journey map");
      }
    } finally {
      if (request === journeyRequest.current) setLoadingJourneyMap(false);
    }
  }, []);

  const openMedicalBriefForReferral = useCallback(async (r: ReferralItem) => {
    setAiPrearrivalError(null);
    setAiPrearrivalSharedPacket(r.shared_packet || null);
    try {
      const pkt = await aiIntelApi.getHospitalPrearrivalPacket(r.emergency_case_id);
      setAiPrearrivalPacket(pkt);
    } catch (err) {
      setAiPrearrivalPacket(null);
      setAiPrearrivalError(
        err instanceof ApiError ? err.message : "Pre-arrival AI packet unavailable without active grant"
      );
    }
  }, []);

  useEmergencyEvents((msg) => {
    const cid = msg?.case_id ?? msg?.data?.emergency_case_id;
    if (msg?.type === "INCIDENT_LOCATION_UPDATED") {
      if (perms.includes("REFERRAL_REVIEW")) {
        loadAllIncomingJourneys();
      }
      if (journeyMapOpenCaseId != null && Number(cid) === journeyMapOpenCaseId) {
        void refreshIncomingJourneyMap(journeyMapOpenCaseId);
      }
      return;
    }
    if (perms.includes("ENCOUNTER_OPERATIONAL_READ")) refreshQueue();
    if (perms.includes("RESOURCE_READ")) loadOperationalResources();
    if (perms.includes("REFERRAL_REVIEW")) loadIncomingReferrals();
    if (journeyMapOpenCaseId != null && (!cid || Number(cid) === journeyMapOpenCaseId)) {
      void refreshIncomingJourneyMap(journeyMapOpenCaseId);
    }
  });

  useEffect(() => {
    if (journeyMapOpenCaseId == null) return;
    if (wsStatus === "CONNECTED" || wsStatus === "DISCONNECTED") {
      void refreshIncomingJourneyMap(journeyMapOpenCaseId);
    } else if (wsStatus === "RECONNECTING") {
      ++journeyRequest.current;
      setIncomingJourneyMap(null);
      setLoadingJourneyMap(false);
      setJourneyMapError("Live connection interrupted. Rechecking access when it reconnects.");
    }
  }, [wsStatus, journeyMapOpenCaseId, refreshIncomingJourneyMap]);

  useEffect(() => {
    if (journeyMapOpenCaseId != null) document.getElementById("incoming-journey-map")?.scrollIntoView({ block: "start" });
  }, [journeyMapOpenCaseId]);

  useEffect(() => {
    api.get<DoctorSummary[]>("/doctors").then(setDoctors).catch(() => {});
  }, [selected?.id]);

  async function assign(doctorId: number) {
    if (!selected) return;
    setQueueError(null);
    try {
      await api.post("/doctor/assign", { case_id: selected.id, doctor_id: doctorId });
      refreshQueue();
    } catch (err: unknown) {
      setQueueError(err instanceof Error ? err.message : "Failed to assign doctor");
    }
  }

  async function handleSaveProfile(e: React.FormEvent) {
    e.preventDefault();
    try {
      const payload: Record<string, unknown> = {
        name: profileForm.name,
        phone: profileForm.phone || undefined,
        contact_email: profileForm.contact_email || undefined,
        hospital_type: profileForm.hospital_type,
        address: profileForm.address || undefined,
        city: profileForm.city || undefined,
      };
      if (profileForm.lat.trim() !== "") payload.lat = Number(profileForm.lat);
      if (profileForm.lng.trim() !== "") payload.lng = Number(profileForm.lng);
      const updated = await api.patch<HospitalProfile>("/hospital/profile", payload);
      setProfile(updated);
      setEditingProfile(false);
      setRegistryMessage("Hospital profile successfully updated.");
      setTimeout(() => setRegistryMessage(null), 3500);
    } catch (err: unknown) {
      alert(err instanceof Error ? err.message : "Failed to update profile");
    }
  }

  async function handleSubmitProfileForReview() {
    if (!confirm("Submit this hospital profile for administrative verification?")) return;
    try {
      await api.post("/hospital/profile/submit");
      loadRegistry();
      setRegistryMessage("Profile submitted for state health administrative review.");
      setTimeout(() => setRegistryMessage(null), 4000);
    } catch (err: unknown) {
      alert(err instanceof Error ? err.message : "Failed to submit profile");
    }
  }

  async function handleCreateDepartment(e: React.FormEvent) {
    e.preventDefault();
    try {
      await api.post("/hospital/departments", deptForm);
      setShowDeptModal(false);
      setDeptForm({ department_name: "", department_code: "", description: "", contact_information: "" });
      loadRegistry();
      setRegistryMessage("Department added successfully.");
      setTimeout(() => setRegistryMessage(null), 3500);
    } catch (err: unknown) {
      alert(err instanceof Error ? err.message : "Failed to create department");
    }
  }

  async function handleDeactivateDepartment(id: number) {
    if (!confirm("Deactivate this department? Existing resources will remain linked for historical audit.")) return;
    try {
      await api.delete(`/hospital/departments/${id}`);
      loadRegistry();
    } catch (err: unknown) {
      alert(err instanceof Error ? err.message : "Failed to deactivate department");
    }
  }

  async function handleCreateCapability(e: React.FormEvent) {
    e.preventDefault();
    try {
      const payload = {
        ...capForm,
        department_id: capForm.department_id ? parseInt(capForm.department_id, 10) : undefined,
      };
      await api.post("/hospital/capabilities", payload);
      setShowCapModal(false);
      setCapForm({
        capability_code: "",
        capability_name: "",
        capability_category: "DIAGNOSTIC",
        department_id: "",
        description: "",
        availability_mode: "24_7",
      });
      loadRegistry();
      setRegistryMessage("Clinical capability registered in UNVERIFIED state.");
      setTimeout(() => setRegistryMessage(null), 3500);
    } catch (err: unknown) {
      alert(err instanceof Error ? err.message : "Failed to register capability");
    }
  }

  async function handleSubmitCapabilityForReview(id: number) {
    try {
      await api.post(`/hospital/capabilities/${id}/submit-review`);
      loadRegistry();
      setRegistryMessage("Capability submitted for administrative review.");
      setTimeout(() => setRegistryMessage(null), 3500);
    } catch (err: unknown) {
      alert(err instanceof Error ? err.message : "Failed to submit capability");
    }
  }

  useEffect(() => {
    if (!selected) {
      setSelectedOutcome(null);
      setSelectedDischarge(null);
      return;
    }
    postEmergencyApi.getOutcome(selected.id)
      .then((o) => {
        setSelectedOutcome(o);
        if (o) {
          setHospOutcomeDisposition(o.disposition);
          setHospOutcomeNotes(o.disposition_notes || "");
          setHospOutcomeDept(o.admitted_department || "");
          setHospOutcomeFacility(o.transferred_to_facility || "");
        }
      })
      .catch(() => setSelectedOutcome(null));
    postEmergencyApi.getDischargeSummary(selected.id)
      .then(setSelectedDischarge)
      .catch(() => setSelectedDischarge(null));
  }, [selected?.id]);

  async function handleSaveHospOutcome() {
    if (!selected || !hospOutcomeNotes.trim()) return;
    setSavingHospOutcome(true);
    try {
      if (selectedOutcome) {
        const updated = await postEmergencyApi.amendOutcome(selected.id, {
          disposition: hospOutcomeDisposition,
          disposition_notes: hospOutcomeNotes.trim(),
          amendment_reason: hospAmendmentReason.trim() || "Hospital records disposition update",
          admitted_department: hospOutcomeDept.trim() || undefined,
          transferred_to_facility: hospOutcomeFacility.trim() || undefined,
        });
        setSelectedOutcome(updated);
      } else {
        const created = await postEmergencyApi.recordOutcome(selected.id, {
          disposition: hospOutcomeDisposition,
          disposition_notes: hospOutcomeNotes.trim(),
          admitted_department: hospOutcomeDept.trim() || undefined,
          transferred_to_facility: hospOutcomeFacility.trim() || undefined,
        });
        setSelectedOutcome(created);
      }
      setOutcomeModalOpen(false);
      refreshQueue();
    } catch (err: any) {
      alert(err.message || "Failed to record outcome");
    } finally {
      setSavingHospOutcome(false);
    }
  }

  async function handleUploadDischargeDoc(e: React.FormEvent) {
    e.preventDefault();
    if (!selected || !uploadDocFile) return;
    setUploadingDoc(true);
    try {
      const form = new FormData();
      form.append("file", uploadDocFile);
      form.append("title", uploadDocTitle.trim() || "Hospital Discharge Document");
      form.append("document_type", uploadDocType.trim() || "Discharge Summary");
      const res = await postEmergencyApi.uploadDischargeDocument(selected.id, form);
      setUploadDocModalOpen(false);
      setUploadDocFile(null);
      // Reload discharge summary
      const ds = await postEmergencyApi.getDischargeSummary(selected.id);
      setSelectedDischarge(ds);
      setRegistryMessage(
        `Discharge document processed (${res.processing_status || res.ocr_status}${res.extraction_method ? ` via ${res.extraction_method}` : ""}). Draft v${res.version} synthesized.`
      );
    } catch (err: any) {
      alert(err.message || "Failed to upload discharge document");
    } finally {
      setUploadingDoc(false);
    }
  }

  function openAttestModal(r: OperationalResource) {
    setAttestModalResource(r);
    setAttestForm({
      staffed_capacity: r.staffed_capacity ?? 0,
      occupied_count: r.occupied_count,
      maintenance_count: r.maintenance_count,
      operational_status: r.operational_status,
      status_source: "STAFF_ATTESTED",
      remarks: "",
    });
  }

  async function handleAttestSubmit(e: React.FormEvent) {
    e.preventDefault();
    if (!attestModalResource) return;
    try {
      await api.post(`/hospital/resources/${attestModalResource.id}/attest`, attestForm);
      setAttestModalResource(null);
      loadOperationalResources();
      refreshQueue();
      setRegistryMessage(`Operational attestation recorded for ${attestModalResource.resource_type}.`);
      setTimeout(() => setRegistryMessage(null), 4000);
    } catch (err: unknown) {
      alert(err instanceof Error ? err.message : "Failed to submit attestation");
    }
  }

  async function openHistoryModal(r: OperationalResource) {
    setHistoryModalResource(r);
    setLoadingHistory(true);
    try {
      const resp = await api.get<ResourceHistoryResponse>(`/hospital/resources/${r.id}/history`);
      setHistoryData(resp.items);
    } catch (err: unknown) {
      alert(err instanceof Error ? err.message : "Failed to fetch history");
    } finally {
      setLoadingHistory(false);
    }
  }

  const filteredResources = operationalResources.filter((r) => {
    if (resourceFilter === "FUNCTIONAL") return r.operational_status === "FUNCTIONAL";
    if (resourceFilter === "FRESH") return r.freshness_status === "FRESH";
    if (resourceFilter === "STALE") return r.freshness_status === "STALE" || r.freshness_status === "UNKNOWN";
    return true;
  });

  // Institutional Staff Management State (Prompt 05)
  const [staffMembers, setStaffMembers] = useState<StaffMembershipItem[]>([]);
  const [staffInvites, setStaffInvites] = useState<StaffInvitationItem[]>([]);
  const [staffAudit, setStaffAudit] = useState<VerificationEventItem[]>([]);
  const [issuedTokenHint, setIssuedTokenHint] = useState<string | null>(null);
  const [inviteForm, setInviteForm] = useState({
    invited_full_name: "",
    email: "",
    staff_role: "EMERGENCY_COORDINATOR",
    specialty: "",
    qualification: "",
  });
  const [invitingStaff, setInvitingStaff] = useState(false);

  const loadStaffDirectory = useCallback(() => {
    if (!perms.includes("HOSPITAL_STAFF_MANAGE")) return;
    Promise.all([
      hospitalStaffApi.listStaff(),
      hospitalStaffApi.listInvitations(),
      hospitalStaffApi.auditLog(),
    ])
      .then(([members, invs, evs]) => {
        setStaffMembers(members);
        setStaffInvites(invs);
        setStaffAudit(evs);
      })
      .catch(() => {});
  }, [perms]);

  useEffect(() => {
    loadStaffDirectory();
  }, [loadStaffDirectory]);

  useEffect(() => {
    if (!perms.length) return;
    if (activeTab === "queue" && !perms.includes("ENCOUNTER_OPERATIONAL_READ")) {
      if (perms.includes("ENCOUNTER_READ_OPERATIONAL")) setActiveTab("encounters");
      else if (perms.includes("PHYSICAL_RESOURCE_READ")) setActiveTab("bed_board");
      else if (perms.includes("REFERRAL_REVIEW")) setActiveTab("referrals");
      else if (perms.includes("RESOURCE_READ")) setActiveTab("resources");
      else if (perms.includes("HOSPITAL_STAFF_MANAGE")) setActiveTab("staff");
    }
  }, [perms, activeTab]);

  async function handleInviteStaff(e: React.FormEvent) {
    e.preventDefault();
    setInvitingStaff(true);
    setIssuedTokenHint(null);
    try {
      const res = await hospitalStaffApi.createInvitation({
        invited_full_name: inviteForm.invited_full_name,
        email: inviteForm.email,
        staff_role: inviteForm.staff_role,
        specialty: inviteForm.staff_role === "DOCTOR" ? inviteForm.specialty || undefined : undefined,
        qualification: inviteForm.staff_role === "DOCTOR" ? inviteForm.qualification || undefined : undefined,
      });
      setIssuedTokenHint(`Single-use token for ${res.invitation.email} (${res.invitation.staff_role}): ${res.invitation_token}`);
      setInviteForm({ invited_full_name: "", email: "", staff_role: "EMERGENCY_COORDINATOR", specialty: "", qualification: "" });
      loadStaffDirectory();
    } catch (err: unknown) {
      alert(err instanceof Error ? err.message : "Failed to issue staff invitation");
    } finally {
      setInvitingStaff(false);
    }
  }

  return (
    <div className="mx-auto max-w-6xl px-5 py-8">
      {(me?.membership_status && me.membership_status !== "ACTIVE") && (
        <div className="mb-4 rounded-lg border border-rose-300 bg-rose-50 px-4 py-3 text-xs font-medium text-rose-900">
          ⚠️ Institutional staff membership status is <strong>{me.membership_status}</strong>. Operational permissions are disabled.
        </div>
      )}
      {(profile?.operational_status === "SUSPENDED" || profile?.status === "SUSPENDED") && (
        <div className="mb-4 rounded-lg border border-rose-300 bg-rose-50 px-4 py-3 text-xs font-medium text-rose-900">
          ⚠️ Institution operational privileges are currently <strong>SUSPENDED</strong> by Platform Administration.
        </div>
      )}
      {journeyMapOpenCaseId != null && hasPerm("REFERRAL_REVIEW") && (
        <section id="incoming-journey-map" className="mb-5">
          <HospitalIncomingJourneyMapModal
            journey={incomingJourneyMap?.emergency_case_id === journeyMapOpenCaseId ? incomingJourneyMap : null}
            loading={loadingJourneyMap}
            error={journeyMapError}
            onRefresh={() => void refreshIncomingJourneyMap(journeyMapOpenCaseId)}
            onClose={() => {
              ++journeyRequest.current;
              setJourneyMapOpenCaseId(null);
              setIncomingJourneyMap(null);
              setJourneyMapError(null);
            }}
          />
        </section>
      )}
      {hasPerm("REFERRAL_REVIEW") && (
        <HospitalIncomingBanner
          referrals={incomingReferrals}
          onInspectJourneyMap={(r) => {
            setJourneyMapOpenCaseId(r.emergency_case_id);
          }}
          onInspectBrief={(r) => void openMedicalBriefForReferral(r)}
          onOpenInbox={() => setActiveTab("referrals")}
        />
      )}
      {hasPerm("REFERRAL_REVIEW") && incomingReferralsError && (
        <p role="status" className="mb-4 rounded border border-amber-200 bg-amber-50 p-3 text-xs text-amber-900">
          Incoming referrals could not be refreshed. {incomingReferralsError}
        </p>
      )}
      {/* Top Banner / Navigation */}
      <div className="mb-6 flex flex-wrap items-center justify-between gap-4 border-b border-navy-900/10 pb-4">
        <div>
          <h1 className="page-title">
            {profile?.name || "Hospital Command Center"}
          </h1>
          <p className="text-sm text-navy-900/70 mt-1">
            {profile ? `${profile.city} · Type: ${profile.hospital_type} · Registry: ${profile.status}` : "Emergency Readiness & Hospital Intelligence"}
            {me?.staff_role ? ` · Your Role: ${me.staff_role}` : ""}
          </p>
        </div>

        {/* Tab Controls */}
        <div className="flex flex-wrap gap-2">
          {hasPerm("ENCOUNTER_OPERATIONAL_READ") && (
            <button
              onClick={() => setActiveTab("queue")}
              className={`rounded-lg px-3.5 py-1.5 text-xs font-semibold transition ${
                activeTab === "queue"
                  ? "bg-teal-700 text-white shadow-sm"
                  : "bg-navy-900/5 text-navy-900/70 hover:bg-navy-900/10"
              }`}
            >
              🚨 Emergency Queue ({queue.length})
            </button>
          )}
          {hasPerm("REFERRAL_REVIEW") && (
            <button
              onClick={() => setActiveTab("referrals")}
              className={`rounded-lg px-3.5 py-1.5 text-xs font-semibold transition ${
                activeTab === "referrals"
                  ? "bg-teal-700 text-white shadow-sm"
                  : "bg-navy-900/5 text-navy-900/70 hover:bg-navy-900/10"
              }`}
            >
              📨 Referrals Inbox ({incomingReferrals.filter(r => r.status === "SENT" || r.status === "REVIEWING" || r.status === "CLARIFICATION_REQUIRED").length})
            </button>
          )}
          {hasPerm("RESOURCE_READ") && (
            <button
              onClick={() => setActiveTab("resources")}
              className={`rounded-lg px-3.5 py-1.5 text-xs font-semibold transition ${
                activeTab === "resources"
                  ? "bg-teal-700 text-white shadow-sm"
                  : "bg-navy-900/5 text-navy-900/70 hover:bg-navy-900/10"
              }`}
            >
              🩺 Operational Resources ({operationalResources.length})
            </button>
          )}
          {hasPerm("PHYSICAL_RESOURCE_READ") && (
            <button
              onClick={() => setActiveTab("bed_board")}
              className={`rounded-lg px-3.5 py-1.5 text-xs font-semibold transition ${
                activeTab === "bed_board"
                  ? "bg-teal-700 text-white shadow-sm"
                  : "bg-navy-900/5 text-navy-900/70 hover:bg-navy-900/10"
              }`}
            >
              🛏️ Bed Board & Wards
            </button>
          )}
          {hasPerm("ENCOUNTER_READ_OPERATIONAL") && (
            <button
              onClick={() => setActiveTab("encounters")}
              className={`rounded-lg px-3.5 py-1.5 text-xs font-semibold transition ${
                activeTab === "encounters"
                  ? "bg-teal-700 text-white shadow-sm"
                  : "bg-navy-900/5 text-navy-900/70 hover:bg-navy-900/10"
              }`}
            >
              🗂️ Reception & Encounters
            </button>
          )}
          {(hasPerm("DOCTOR_ROSTER_READ") ||
            hasPerm("DOCTOR_AVAILABILITY_READ") ||
            hasPerm("DOCTOR_ASSIGNMENT_READ") ||
            hasPerm("SPECIALIST_CONSULTATION_COORDINATE")) && (
            <button
              onClick={() => setActiveTab("clinical")}
              className={`rounded-lg px-3.5 py-1.5 text-xs font-semibold transition ${
                activeTab === "clinical"
                  ? "bg-teal-700 text-white shadow-sm"
                  : "bg-navy-900/5 text-navy-900/70 hover:bg-navy-900/10"
              }`}
            >
              👩‍⚕️ Clinical Roster & Consults
            </button>
          )}
          {hasPerm("HOSPITAL_PROFILE_MANAGE") && (
            <button
              onClick={() => setActiveTab("profile")}
              className={`rounded-lg px-3.5 py-1.5 text-xs font-semibold transition ${
                activeTab === "profile"
                  ? "bg-teal-700 text-white shadow-sm"
                  : "bg-navy-900/5 text-navy-900/70 hover:bg-navy-900/10"
              }`}
            >
              🏥 Hospital Profile
            </button>
          )}
          {(hasPerm("HOSPITAL_DEPARTMENT_MANAGE") || hasPerm("RESOURCE_READ")) && (
            <button
              onClick={() => setActiveTab("departments")}
              className={`rounded-lg px-3.5 py-1.5 text-xs font-semibold transition ${
                activeTab === "departments"
                  ? "bg-teal-700 text-white shadow-sm"
                  : "bg-navy-900/5 text-navy-900/70 hover:bg-navy-900/10"
              }`}
            >
              🏢 Departments ({departments.length})
            </button>
          )}
          {(hasPerm("HOSPITAL_CAPABILITY_MANAGE") || hasPerm("RESOURCE_READ")) && (
            <button
              onClick={() => setActiveTab("capabilities")}
              className={`rounded-lg px-3.5 py-1.5 text-xs font-semibold transition ${
                activeTab === "capabilities"
                  ? "bg-teal-700 text-white shadow-sm"
                  : "bg-navy-900/5 text-navy-900/70 hover:bg-navy-900/10"
              }`}
            >
              ⚡ Capabilities ({capabilities.length})
            </button>
          )}
          {hasPerm("HOSPITAL_STAFF_MANAGE") && (
            <button
              onClick={() => { setActiveTab("staff"); loadStaffDirectory(); }}
              className={`rounded-lg px-3.5 py-1.5 text-xs font-semibold transition ${
                activeTab === "staff"
                  ? "bg-teal-700 text-white shadow-sm"
                  : "bg-navy-900/5 text-navy-900/70 hover:bg-navy-900/10"
              }`}
            >
              👥 Staff & Access ({staffMembers.filter((m) => m.membership_status === "ACTIVE").length})
            </button>
          )}
        </div>
      </div>

      {registryMessage && (
        <div className="mb-4 rounded-lg bg-teal-50 p-3 text-xs font-medium text-teal-800 border border-teal-200">
          ℹ️ {registryMessage}
        </div>
      )}

      {/* --- TAB 1: COMMAND CENTRE (SECTIONS A-H) --- */}
      {activeTab === "queue" && (
        <div className="space-y-6">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div>
              <h2 className="section-title">B. Resource Command Centre</h2>
              <p className="text-xs text-navy-900/70 mt-0.5">
                Authoritative capacity metrics · Last attested:{" "}
                {commandSummary?.last_attested_at ? timeAgo(commandSummary.last_attested_at) : "Not attested yet"} · WebSocket:{" "}
                <strong>{wsStatus}</strong>
              </p>
            </div>
            <div className="flex gap-2">
              <button
                type="button"
                onClick={() => {
                  refreshQueue();
                  loadOperationalResources();
                  if (hasPerm("REFERRAL_REVIEW")) loadIncomingReferrals();
                }}
                className="btn-secondary text-xs"
              >
                🔄 Refresh Command Centre
              </button>
            </div>
          </div>

          {queueError && (
            <div className="rounded-lg bg-rose-50 p-3 text-xs font-medium text-rose-800 border border-rose-200">
              ⚠️ {queueError}
            </div>
          )}
          {resourcesUnavailable && (
            <p role="status" className="rounded border border-amber-200 bg-amber-50 p-2.5 text-xs text-amber-950">
              Resource data could not be refreshed. Usable availability is unconfirmed.
            </p>
          )}

          {/* Authoritative 12-tile Command Centre KPI grid */}
          {commandSummary && (
            <div className="grid gap-3 grid-cols-2 sm:grid-cols-3 lg:grid-cols-6 text-xs">
              {[
                { label: "Total Physical Beds", val: commandSummary.beds_summary.total_physical_beds, tone: "border-navy-900/15" },
                {
                  label: "Usable Emergency Beds",
                  val: commandSummary.categories.ER_BED.freshness_status === "FRESH"
                    ? commandSummary.categories.ER_BED.usable
                    : "Unconfirmed",
                  sub: commandSummary.categories.ER_BED.freshness_status,
                  tone: "border-teal-300 bg-teal-50/40",
                },
                {
                  label: "Usable ICU Beds",
                  val: commandSummary.categories.ICU_BED.freshness_status === "FRESH"
                    ? commandSummary.categories.ICU_BED.usable
                    : "Unconfirmed",
                  sub: commandSummary.categories.ICU_BED.freshness_status,
                  tone: "border-teal-300 bg-teal-50/40",
                },
                {
                  label: "Usable General Beds",
                  val: commandSummary.categories.GENERAL_BED.freshness_status === "FRESH"
                    ? commandSummary.categories.GENERAL_BED.usable
                    : "Unconfirmed",
                  sub: commandSummary.categories.GENERAL_BED.freshness_status,
                  tone: "border-teal-200",
                },
                { label: "Occupied Beds", val: commandSummary.beds_summary.occupied_beds, tone: "border-indigo-200 bg-indigo-50/30" },
                { label: "Temporarily Reserved", val: commandSummary.beds_summary.reserved_beds, tone: "border-sky-200 bg-sky-50/40" },
                { label: "Awaiting Cleaning", val: commandSummary.beds_summary.cleaning_beds, tone: "border-amber-200 bg-amber-50/40" },
                { label: "Unavailable / Unstaffed", val: commandSummary.beds_summary.unavailable_or_unstaffed_beds, tone: "border-rose-200 bg-rose-50/30" },
                {
                  label: "Usable Ventilators",
                  val: commandSummary.categories.VENTILATOR.freshness_status === "FRESH"
                    ? commandSummary.categories.VENTILATOR.usable
                    : "Unconfirmed",
                  sub: commandSummary.categories.VENTILATOR.freshness_status,
                  tone: "border-navy-900/15",
                },
                {
                  label: "Oxygen-Supported",
                  val: commandSummary.categories.OXYGEN_SUPPORT.freshness_status === "FRESH"
                    ? commandSummary.categories.OXYGEN_SUPPORT.usable
                    : "Unconfirmed",
                  sub: commandSummary.categories.OXYGEN_SUPPORT.freshness_status,
                  tone: "border-navy-900/15",
                },
                { label: "Incoming Requests", val: commandSummary.incoming_requests_count, tone: "border-coral-300 bg-coral-50/40" },
                { label: "Active Encounters", val: commandSummary.active_encounters_count, tone: "border-emerald-200 bg-emerald-50/40" },
              ].map((card) => (
                <div key={card.label} className={`card h-full flex flex-col justify-between p-3.5 border overflow-hidden ${card.tone}`}>
                  <p className="text-[11px] font-bold uppercase tracking-wide text-navy-900/70 leading-snug">{card.label}</p>
                  <p
                    className={`mt-1.5 ${
                      typeof card.val === "number"
                        ? "metric-value"
                        : "text-sm sm:text-base font-bold text-amber-900 break-words leading-snug"
                    }`}
                  >
                    {card.val ?? "Unknown"}
                  </p>
                  {card.sub && (
                    <p className={`text-[10px] font-semibold mt-0.5 ${card.sub === "STALE" ? "text-amber-800" : "text-navy-900/60"}`}>
                      {card.sub}
                    </p>
                  )}
                </div>
              ))}
            </div>
          )}

          {/* Per-resource aggregate readiness cards */}
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
            {operationalResources.map((r) => (
              <div key={r.id} className="card space-y-1 p-3 text-xs">
                <p className="font-semibold text-navy-900">{r.resource_type.replaceAll("_", " ")}</p>
                <p className="text-lg font-semibold text-navy-900">
                  {resourcesUnavailable || r.freshness_status !== "FRESH" ? "Usable count unconfirmed" : `${r.usable_capacity} usable`}
                </p>
                <p>{r.freshness_status} · {r.operational_status}</p>
                <p>Physical capacity {r.physical_capacity ?? "Unknown"} · Occupied {r.occupied_count}</p>
                <p>Reserved {r.active_reserved_holds} · Cleaning {r.cleaning_count ?? "Unknown"}</p>
              </div>
            ))}
            {!operationalResources.length && !loadingQueue && !resourcesUnavailable && (
              <p className="card col-span-full p-3 text-center text-xs text-navy-900/50">
                No hospital resources configured yet. Add or attest capacities in the Operational Resources tab.
              </p>
            )}
          </div>

          {/* C. Live Incoming Patient Map */}
          {hasPerm("REFERRAL_REVIEW") && (
            <HospitalLiveIncomingMap
              hospitalName={profile?.name}
              hospitalLat={profile?.lat}
              hospitalLng={profile?.lng}
              journeys={allIncomingJourneys}
              selectedCaseId={focusedMapCaseId ?? selected?.id ?? null}
              loading={loadingAllJourneys}
              error={allJourneysError}
              onSelectCase={(cid) => {
                setFocusedMapCaseId(cid);
                const matchQueue = queue.find((q) => q.id === cid);
                if (matchQueue) setSelected(matchQueue);
              }}
              onRefresh={loadAllIncomingJourneys}
            />
          )}

          {/* D. Incoming Cases & AI Medical Intelligence */}
          <div className="space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h2 className="font-display text-lg font-bold text-navy-900">
                D. Incoming Cases &amp; AI Medical Intelligence
              </h2>
              {hasPerm("REFERRAL_REVIEW") && (
                <button type="button" onClick={() => setActiveTab("referrals")} className="btn-secondary text-xs">
                  Open Full Referrals Inbox ({incomingReferrals.length}) →
                </button>
              )}
            </div>
            {hasPerm("REFERRAL_REVIEW") && incomingReferrals.filter((r) => ["SENT", "REVIEWING", "CLARIFICATION_REQUIRED", "ACCEPTED"].includes(r.status)).length > 0 && (
              <div className="grid gap-3 md:grid-cols-2">
                {incomingReferrals
                  .filter((r) => ["SENT", "REVIEWING", "CLARIFICATION_REQUIRED", "ACCEPTED"].includes(r.status))
                  .map((r) => {
                    const p = r.patient_summary;
                    const j = r.journey_summary;
                    const isFocused = (focusedMapCaseId ?? selected?.id) === r.emergency_case_id;
                    const isPending = ["SENT", "REVIEWING", "CLARIFICATION_REQUIRED"].includes(r.status);
                    return (
                      <div
                        key={`cc-ref-${r.id}`}
                        className={`card p-4 space-y-2.5 text-xs border transition ${
                          isFocused ? "ring-2 ring-teal-600 border-teal-500 bg-teal-50/15" : "border-navy-900/10"
                        }`}
                      >
                        <div className="flex flex-wrap items-start justify-between gap-2">
                          <div>
                            <div className="flex flex-wrap items-center gap-1.5">
                              <strong className="text-sm text-navy-900">{p?.full_name || `Emergency Case #${r.emergency_case_id}`}</strong>
                              {p?.age != null && <span className="pill bg-slate-100 text-slate-700 text-[10px]">Age {p.age}</span>}
                              <span className="pill bg-navy-900/10 text-navy-900 font-mono text-[10px]">{r.request_reference}</span>
                              <span className={`pill text-[10px] font-bold ${
                                r.status === "ACCEPTED" ? "bg-emerald-100 text-emerald-800" : "bg-sky-100 text-sky-800"
                              }`}>{r.status}</span>
                            </div>
                            <p className="text-[11px] text-navy-900/70 mt-0.5">
                              {TYPE_LABEL[p?.emergency_type || ""] || p?.emergency_type || "Emergency"} ·{" "}
                              {p?.symptoms || "No incident narrative recorded"}
                            </p>
                          </div>
                        </div>

                        <div className="flex flex-wrap gap-3 text-[11px] text-navy-900/75">
                          <span>Journey: <strong>{j?.journey_state?.replaceAll("_", " ") || "NOT STARTED"}</strong></span>
                          {j?.location_sharing_status === "ACTIVE" ? (
                            <span>
                              {j.remaining_distance_km != null ? `${j.remaining_distance_km} km` : "GPS Active"}
                              {j.eta_minutes != null ? ` (~${j.eta_minutes}m)` : ""}
                              {j.last_location_at ? ` · ${timeAgo(j.last_location_at)}` : ""}
                            </span>
                          ) : (
                            <span className="text-navy-900/50">Location withheld / paused</span>
                          )}
                          <span>
                            Hold: <strong>{r.physical_allocation ? `${r.physical_allocation.unit_code} (${r.physical_allocation.allocation_status})` : r.active_reservation_status || "None"}</strong>
                          </span>
                        </div>

                        <div className="flex flex-wrap gap-1.5 pt-1 border-t border-navy-900/5">
                          <button
                            type="button"
                            onClick={() => {
                              setFocusedMapCaseId(r.emergency_case_id);
                              void openMedicalBriefForReferral(r);
                            }}
                            className="rounded border border-indigo-200 bg-indigo-50 px-2.5 py-1 text-[11px] font-semibold text-indigo-900 hover:bg-indigo-100"
                          >
                            View Medical Case (A–K)
                          </button>
                          <button
                            type="button"
                            onClick={() => setFocusedMapCaseId(r.emergency_case_id)}
                            className="btn-secondary !py-1 !px-2 text-[11px]"
                          >
                            Focus on Map
                          </button>
                          {isPending && hasPerm("REFERRAL_RESPOND") && (
                            <>
                              <button
                                type="button"
                                onClick={() => {
                                  setAcceptModalRef(r);
                                  setActionError(null);
                                  setAcceptNotes("");
                                  setAcceptResourceType(
                                    r.is_general_intake || !r.requested_resource_type || r.requested_resource_type === "GENERAL_EMERGENCY"
                                      ? "ER_BED"
                                      : r.requested_resource_type
                                  );
                                }}
                                className="btn-primary !py-1 !px-2.5 text-[11px]"
                              >
                                Accept &amp; Reserve
                              </button>
                              <button
                                type="button"
                                onClick={() => {
                                  setDeclineModalRef(r);
                                  setDeclineReason("NO_BEDS");
                                  setDeclineNotes("");
                                }}
                                className="rounded border border-rose-200 bg-rose-50 px-2 py-1 text-[11px] font-semibold text-rose-800 hover:bg-rose-100"
                              >
                                Decline
                              </button>
                            </>
                          )}
                          {r.status === "ACCEPTED" && r.active_reservation_id && !r.physical_allocation && hasPerm("BED_ASSIGN") && (
                            <button
                              type="button"
                              onClick={() => openBindBedPicker(r)}
                              className="btn-secondary !py-1 !px-2 text-[11px]"
                            >
                              Reserve Physical Bed
                            </button>
                          )}
                          {r.status === "ACCEPTED" && hasPerm("ARRIVAL_CONFIRM") && (
                            <button
                              type="button"
                              onClick={async () => {
                                try {
                                  await emergencyOrchApi.recordArrival(r.emergency_case_id, "Physical patient arrival confirmed.");
                                  loadIncomingReferrals();
                                  loadOperationalResources();
                                  refreshQueue();
                                  setRegistryMessage(`Physical arrival confirmed for Case #${r.emergency_case_id}.`);
                                } catch (e: any) {
                                  setActionError(e.message || "Failed to confirm arrival");
                                }
                              }}
                              className="rounded bg-teal-600 px-2.5 py-1 text-[11px] font-semibold text-white hover:bg-teal-700"
                            >
                              Confirm Physical Arrival
                            </button>
                          )}
                        </div>
                      </div>
                    );
                  })}
              </div>
            )}
          </div>

          <h3 className="font-display text-base font-bold text-navy-900">
            E–H. Active Case Operations, Reception &amp; Clinical Handover
          </h3>
          <div className="grid gap-5 lg:grid-cols-[380px_1fr]">
            <div className="space-y-3">
              {queue.map((c) => {
                const prio = priorityLabel(c.priority);
                return (
                  <button
                    key={c.id}
                    onClick={() => {
                      setSelected(c);
                      setFocusedMapCaseId(c.id);
                    }}
                    className={`card block w-full p-4 text-left transition ${
                      selected?.id === c.id ? "ring-2 ring-teal-600 bg-teal-50/20" : ""
                    }`}
                  >
                    <div className="flex items-center justify-between">
                      <span className="font-medium text-navy-900">{c.patient.full_name}</span>
                      <span className={`pill ${prio.className}`}>{prio.label}</span>
                    </div>
                    <p className="mt-1 text-sm text-navy-900/60">
                      {TYPE_LABEL[c.emergency_type]} · ETA {c.eta_minutes ?? "—"} min
                    </p>
                    <p className="mt-1 text-xs text-navy-900/40">{timeAgo(c.created_at)}</p>
                  </button>
                );
              })}
              {!queue.length && loadingQueue && (
                <p className="card p-4 text-sm text-navy-900/50">
                  Loading emergency queue…
                </p>
              )}
              {!queue.length && !loadingQueue && (
                <p className="card p-4 text-sm text-navy-900/50">
                  No active accepted emergency encounters at this facility yet.
                </p>
              )}
            </div>

            {selected && (
              <div className="card space-y-4 p-6">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div>
                    <h2 className="font-display text-lg font-semibold text-navy-900">
                      {selected.patient.full_name}
                    </h2>
                    <p className="text-sm text-navy-900/60">
                      {selected.patient.age ? `${selected.patient.age}y` : ""} {selected.patient.gender} · {selected.patient.blood_group}
                    </p>
                  </div>
                  <span className={`pill ${priorityLabel(selected.priority).className}`}>
                    {priorityLabel(selected.priority).label}
                  </span>
                </div>
                <StatusStepper status={selected.status} />
                {selected.encounter && (
                  <div className="rounded-lg border border-teal-200 bg-teal-50/60 px-3 py-2 text-xs text-teal-950 flex flex-wrap items-center justify-between gap-2">
                    <div>
                      <span className="font-semibold font-mono">{selected.encounter.encounter_reference}</span>
                      {" · "}
                      <span className="uppercase">{selected.encounter.encounter_status}</span>
                      {selected.encounter.active_allocation ? (
                        <span className="ml-2 font-medium">
                          · Bed: <span className="font-mono">{selected.encounter.active_allocation.unit_code || `Unit #${selected.encounter.active_allocation.physical_resource_unit_id}`}</span>
                          {selected.encounter.active_allocation.ward_name ? ` (${selected.encounter.active_allocation.ward_name}${selected.encounter.active_allocation.room_number ? ` / ${selected.encounter.active_allocation.room_number}` : ""})` : ""}
                          {" ["}{selected.encounter.active_allocation.allocation_status}{"]"}
                        </span>
                      ) : (
                        <span className="ml-2 text-amber-800">· No physical bed assigned yet</span>
                      )}
                    </div>
                    {hasPerm("ENCOUNTER_READ_OPERATIONAL") && (
                      <button
                        type="button"
                        onClick={() => setActiveTab("encounters")}
                        className="text-[11px] font-semibold text-teal-800 underline"
                      >
                        Manage Bed / Transfer →
                      </button>
                    )}
                  </div>
                )}
                <p className="text-sm text-navy-900/80">
                  <span className="font-medium">Reported symptoms:</span> {selected.symptoms || "—"}</p>

                {selected.checklist && selected.checklist.length > 0 && (
                  <div>
                    <p className="mb-1 text-xs font-semibold uppercase tracking-wide text-navy-900/50">Checklist</p>
                    <ul className="space-y-1">
                      {selected.checklist.map((it, i) => (
                        <li key={i} className="flex items-center gap-2 text-sm">
                          <input
                            type="checkbox"
                            checked={it.done}
                            onChange={async (e) => {
                              await api.post(`/emergency/${selected.id}/checklist`, { index: i, done: e.target.checked });
                              refreshQueue();
                            }}
                            className="h-4 w-4 rounded border-navy-900/30 text-teal-600"
                          />
                          <span className={it.done ? "text-navy-900/40 line-through" : "text-navy-900"}>{it.item}</span>
                        </li>
                      ))}
                    </ul>
                  </div>
                )}

                {/* Arrival Confirmation & Handover Acknowledgment Actions */}
                <div className="flex flex-wrap items-center gap-2 pt-3 border-t border-navy-900/10">
                  {(selected.status === "ACCEPTED" || selected.status === "IN_TRANSIT" || selected.status === "ROOM_RESERVED") && (
                    <button
                      onClick={async () => {
                        try {
                          await emergencyOrchApi.recordArrival(selected.id, "Patient arrived at hospital emergency triage.");
                          refreshQueue();
                          loadOperationalResources();
                          setRegistryMessage(`Arrival confirmed for Case #${selected.id}. Resource reservation consumed.`);
                        } catch (err: any) {
                          alert(err.message || "Failed to confirm arrival");
                        }
                      }}
                      className="rounded-lg bg-teal-600 px-3.5 py-2 text-xs font-semibold text-white hover:bg-teal-700 shadow-sm"
                    >
                      🏥 Confirm Patient Arrival
                    </button>
                  )}

                  {(selected.status === "ARRIVED" || selected.status === "PATIENT_ARRIVED" || selected.status === "ACCEPTED" || selected.status === "IN_TRANSIT") && (
                    <button
                      onClick={async () => {
                        try {
                          const h = await emergencyOrchApi.getHandover(selected.id);
                          setHandoverDetail(h);
                          setViewHandoverCaseId(selected.id);
                        } catch {
                          alert("No approved clinical handover found for this case yet.");
                        }
                      }}
                      className="rounded-lg bg-navy-900 px-3.5 py-2 text-xs font-semibold text-white hover:bg-navy-800 shadow-sm"
                    >
                      📋 View & Acknowledge Handover
                    </button>
                  )}

                  {/* Post-Emergency Care & Continuity Actions (Prompt 10) */}
                  <div className="w-full pt-3 mt-2 border-t border-navy-900/10 space-y-3">
                    <div className="flex items-center justify-between">
                      <span className="text-xs font-bold uppercase tracking-wide text-navy-900/70">
                        Post-Emergency Care & Disposition
                      </span>
                      {selectedOutcome && (
                        <div className="flex flex-wrap items-center gap-1.5">
                          <span className={`pill text-[10px] font-bold ${
                            selectedOutcome.disposition === "DISCHARGED"
                              ? "bg-teal-100 text-teal-900"
                              : selectedOutcome.disposition === "ADMITTED"
                              ? "bg-indigo-100 text-indigo-900"
                              : "bg-amber-100 text-amber-900"
                          }`}>
                            {selectedOutcome.disposition} (v{selectedOutcome.version})
                          </span>
                          <span className={`pill text-[10px] font-semibold ${
                            selectedOutcome.verification_status === "CLINICIAN_VERIFIED" || selectedOutcome.verification_status === "VERIFIED"
                              ? "bg-teal-50 text-teal-800 border border-teal-200"
                              : "bg-amber-50 text-amber-800 border border-amber-200"
                          }`}>
                            {selectedOutcome.verification_status}
                          </span>
                        </div>
                      )}
                    </div>

                    {selectedOutcome ? (
                      <div className="rounded-lg bg-navy-900/[0.02] p-3 text-xs border border-navy-900/5 space-y-1">
                        <p className="font-semibold text-navy-900">
                          Disposition: {selectedOutcome.disposition}
                          {selectedOutcome.admitted_department && ` · Dept: ${selectedOutcome.admitted_department}`}
                          {selectedOutcome.transferred_to_facility && ` · Transferred to: ${selectedOutcome.transferred_to_facility}`}
                        </p>
                        <p className="text-navy-900/70">{selectedOutcome.disposition_notes}</p>
                        {selectedOutcome.disposition === "ADMITTED" && (
                          <p className="text-[11px] font-medium text-indigo-800">
                            🏥 Inpatient admission active — occupied physical bed remains allocated until explicit discharge/release.
                          </p>
                        )}
                        {selectedOutcome.disposition === "DISCHARGED" && (
                          <p className="text-[11px] font-medium text-teal-800">
                            🛏 Discharged — released physical units transition through CLEANING/MAINTENANCE turnaround.
                          </p>
                        )}
                        <p className="text-[10px] text-navy-900/40">Recorded: {new Date(selectedOutcome.outcome_at).toLocaleString()}</p>
                      </div>
                    ) : (
                      <p className="text-[11px] text-navy-900/50 italic">
                        No final outcome recorded yet. Distinguish inpatient admission, outpatient release, or transfer.
                      </p>
                    )}

                    {selectedDischarge && (
                      <div className="rounded-lg bg-teal-50/50 p-3 text-xs border border-teal-200/50 space-y-1">
                        <div className="flex items-center justify-between">
                          <span className="font-bold text-teal-900 text-[11px]">Discharge Summary (v{selectedDischarge.version})</span>
                          <span className={`pill text-[10px] ${
                            selectedDischarge.status === "APPROVED" ? "bg-teal-100 text-teal-900" : "bg-amber-100 text-amber-900"
                          }`}>
                            {selectedDischarge.status}
                          </span>
                        </div>
                        <p className="text-navy-900/80 text-[11px]">{selectedDischarge.primary_diagnosis}</p>
                      </div>
                    )}

                    <div className="flex flex-wrap gap-2 pt-1">
                      <button
                        onClick={() => setOutcomeModalOpen(true)}
                        className="rounded-lg bg-indigo-700 px-3 py-1.5 text-xs font-semibold text-white hover:bg-indigo-800 shadow-sm"
                      >
                        {selectedOutcome ? "📝 Amend Emergency Outcome" : "📋 Record Emergency Outcome"}
                      </button>
                      <button
                        onClick={() => setUploadDocModalOpen(true)}
                        className="rounded-lg bg-teal-700 px-3 py-1.5 text-xs font-semibold text-white hover:bg-teal-800 shadow-sm"
                      >
                        📄 Upload Discharge Document (OCR)
                      </button>
                    </div>
                  </div>

                  {!selected.doctor && (
                    <div className="w-full mt-2">
                      <p className="mb-1 text-xs font-semibold uppercase tracking-wide text-navy-900/50">Assign a doctor</p>
                      <div className="flex flex-wrap gap-2">
                        {doctors.filter((d) => d.is_available).map((d) => (
                          <button key={d.id} onClick={() => assign(d.id)} className="btn-secondary text-xs">
                            {d.name} · {d.specialty}
                          </button>
                        ))}
                        {!doctors.filter((d) => d.is_available).length && (
                          <p className="text-xs text-navy-900/50">No available doctors registered at this hospital.</p>
                        )}
                      </div>
                    </div>
                  )}

                  {selected.status !== "COMPLETED" && (
                    <button
                      className="btn-secondary text-xs mt-2"
                      onClick={async () => {
                        await api.post(`/emergency/${selected.id}/complete`);
                        refreshQueue();
                      }}
                    >
                      Mark case complete
                    </button>
                  )}
                </div>
              </div>
            )}
          </div>

          {/* H. Expandable Operational Activity & Audit History */}
          <details className="card p-4 text-xs border border-navy-900/10">
            <summary className="cursor-pointer font-bold text-navy-900">
              H. Expandable Operational Activity &amp; Audit History ({staffAudit.length} staff/institution event
              {staffAudit.length === 1 ? "" : "s"} · {selected?.encounter?.movements?.length ?? 0} case movement
              {(selected?.encounter?.movements?.length ?? 0) === 1 ? "" : "s"})
            </summary>
            <div className="mt-3 grid gap-3 md:grid-cols-2">
              <div className="space-y-1.5">
                <p className="font-semibold text-navy-900/75">Selected Case / Encounter Operational History</p>
                {selected?.encounter?.movements?.length ? (
                  selected.encounter.movements.slice(0, 10).map((mv) => (
                    <div key={`mv-${mv.id}`} className="rounded bg-slate-50 px-2.5 py-1.5 border border-navy-900/10">
                      <span className="font-mono font-bold text-teal-900">
                        {mv.from_bed_code || mv.from_ward_name || "Arrival"} → {mv.to_bed_code || mv.to_ward_name || "Updated"}
                      </span>{" "}
                      · <span>{mv.movement_reason}</span>
                      <span className="block text-[10px] text-navy-900/50">
                        {mv.recorded_by_name || "Staff"} · {mv.moved_at ? new Date(mv.moved_at).toLocaleString() : ""}
                      </span>
                    </div>
                  ))
                ) : (
                  <p className="text-navy-900/50">
                    {selected ? `Case #${selected.id} (${selected.status}) — no internal bed movements logged yet.` : "Select an active case to inspect its operational history."}
                  </p>
                )}
              </div>
              <div className="space-y-1.5">
                <p className="font-semibold text-navy-900/75">Hospital Institutional &amp; Staff Audit Trail</p>
                {staffAudit.length ? (
                  staffAudit.slice(0, 10).map((ev) => (
                    <div key={`sa-${ev.id}`} className="rounded bg-slate-50 px-2.5 py-1.5 border border-navy-900/10">
                      <span className="font-mono font-bold text-navy-900">{ev.event_type}</span> ·{" "}
                      <span>{ev.notes || ev.new_status || "Recorded"}</span>
                      <span className="block text-[10px] text-navy-900/50">
                        {ev.created_at ? new Date(ev.created_at).toLocaleString() : ""}
                      </span>
                    </div>
                  ))
                ) : (
                  <p className="text-navy-900/50">Staff/institutional audit events load for Hospital Administrators.</p>
                )}
              </div>
            </div>
          </details>
        </div>
      )}

      {/* --- TAB: INCOMING REFERRALS (Prompt 07) --- */}
      {activeTab === "referrals" && (
        <div className="space-y-6">
          <div className="flex flex-wrap items-center justify-between gap-4">
            <div>
              <h2 className="font-display text-xl font-bold text-navy-900">Incoming Emergency Referrals</h2>
              <p className="text-xs text-navy-900/60">
                Multi-hospital broadcast inbox, clinical handover evaluation, and explicit resource-backed acceptance.
              </p>
            </div>
            <div className="flex items-center gap-2">
              <span className="text-xs text-navy-900/60 font-medium">Filter:</span>
              <select
                value={referralFilter}
                onChange={(e) => setReferralFilter(e.target.value)}
                className="rounded border border-navy-900/20 p-1.5 text-xs bg-white text-navy-900"
              >
                <option value="ALL">All Referrals ({incomingReferrals.length})</option>
                <option value="PENDING">Pending Action (Sent / Reviewing)</option>
                <option value="CLARIFICATION_REQUIRED">Clarification Required</option>
                <option value="ACCEPTED">Accepted ({incomingReferrals.filter(r => r.status === "ACCEPTED").length})</option>
                <option value="DECLINED">Declined ({incomingReferrals.filter(r => r.status === "DECLINED").length})</option>
              </select>
              <button
                onClick={() => {
                  loadIncomingReferrals();
                  aiIntelApi.getHospitalReadiness().then(setHospReadiness).catch(() => {});
                }}
                className="btn-secondary text-xs"
              >
                🔄 Refresh
              </button>
            </div>
          </div>

          {hospReadiness && (
            <div className="rounded-lg bg-navy-900/[0.03] border border-navy-900/10 p-3 text-xs space-y-1">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span className="font-bold text-navy-900">HospitalAgent Read-Only Readiness Summary</span>
                <span className="text-[11px] text-navy-900/60">
                  {hospReadiness.verification_status} · {hospReadiness.operational_status} · {hospReadiness.readiness_summary}
                </span>
              </div>
              <div className="flex flex-wrap gap-2">
                {(hospReadiness.resources || []).map((rs) => (
                  <span key={rs.resource_type} className="rounded bg-white border border-navy-900/10 px-2 py-0.5 text-[11px]">
                    {rs.resource_type}: <strong>{rs.usable_capacity}</strong> ({rs.operational_status}, {rs.freshness_status})
                  </span>
                ))}
              </div>
              <p className="text-[10px] text-navy-900/55">{hospReadiness.read_only_notice}</p>
            </div>
          )}

          <div className="rounded-lg bg-teal-50 p-3.5 text-xs text-teal-900 border border-teal-200">
            <strong>Referral Coordination Policy:</strong> Recommending a hospital does not commit it.
            Acceptance is explicit and authenticated, and atomically validates and reserves verified operational capacity.
          </div>

          {/* Referral Cards Grid */}
          <div className="space-y-4">
            {incomingReferrals.map((r) => {
              const p = r.patient_summary;
              const prio = priorityLabel(r.priority || 3);
              return (
                <div key={r.id} className="card p-5 border border-navy-900/10 hover:border-teal-600/40 transition">
                  <div className="flex flex-wrap items-start justify-between gap-3 border-b border-navy-900/10 pb-3">
                    <div>
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="font-mono text-sm font-bold text-navy-900">{r.request_reference}</span>
                        <span className={`pill ${prio.className}`}>{prio.label}</span>
                        {r.request_origin && (
                          <span className="pill bg-indigo-50 text-indigo-800 text-[10px] font-bold">
                            {r.request_origin.replace(/_/g, " ")}
                          </span>
                        )}
                        <span className={`rounded-full px-2 py-0.5 text-[10px] font-bold uppercase tracking-wider ${
                          r.status === "ACCEPTED" ? "bg-emerald-100 text-emerald-800" :
                          r.status === "DECLINED" ? "bg-rose-100 text-rose-800" :
                          r.status === "CLARIFICATION_REQUIRED" ? "bg-amber-100 text-amber-800" :
                          "bg-sky-100 text-sky-800"
                        }`}>
                          {r.status}
                        </span>
                      </div>
                      <p className="mt-1 text-xs text-navy-900/60">
                        Emergency Case #{r.emergency_case_id} · Round {r.request_round} · Dispatched {timeAgo(r.requested_at)}
                      </p>
                    </div>

                    <div className="text-right">
                      <span className="text-xs text-navy-900/50">Requested Resource</span>
                      <p className="text-sm font-bold text-teal-800">{r.requested_resource_type?.replace(/_/g, " ") || "ICU BED"}</p>
                      {r.response_deadline && (
                        <p className="text-[10px] text-navy-900/40">
                          Deadline: {new Date(r.response_deadline).toLocaleTimeString()}
                        </p>
                      )}
                    </div>
                  </div>

                  {/* Patient & Incident Brief */}
                  {p && (
                    <div className="my-3 grid gap-3 sm:grid-cols-3 rounded-lg bg-navy-900/[0.02] p-3 text-xs">
                      <div>
                        <span className="text-navy-900/50 block">Patient Context</span>
                        <span className="font-semibold text-navy-900">{p.age ?? "—"}y · {p.gender ?? "—"} · Blood: {p.blood_group ?? "—"}</span>
                      </div>
                      <div>
                        <span className="text-navy-900/50 block">Emergency Type</span>
                        <span className="font-semibold text-navy-900">{TYPE_LABEL[p.emergency_type || ""] || p.emergency_type}</span>
                      </div>
                      <div>
                        <span className="text-navy-900/50 block">Reported Symptoms</span>
                        <span className="font-medium text-navy-900/80">{p.symptoms || "None reported"}</span>
                      </div>
                    </div>
                  )}

                  {/* Scoped Pre-Arrival Information Packet Notice */}
                  {r.shared_packet ? (
                    <div className="my-2 rounded-lg border border-emerald-200 bg-emerald-50/40 p-2.5 text-xs space-y-1">
                      <span className="font-bold text-emerald-900">
                        Shared Pre-Arrival Packet ({(r.shared_packet.approved_categories || []).join(", ")})
                      </span>
                      {r.shared_packet.allergies && (
                        <p className="text-navy-900/80">
                          Allergies: {r.shared_packet.allergies.patient_reported || r.shared_packet.allergies.structured_facts?.map((f: any) => f.value).join(", ") || "None noted"}
                        </p>
                      )}
                      {r.shared_packet.medications && (
                        <p className="text-navy-900/80">
                          Medications: {r.shared_packet.medications.active_prescriptions?.map((m: any) => m.medication_name).join(", ") || r.shared_packet.medications.patient_reported_summary || "None"}
                        </p>
                      )}
                      {r.shared_packet.conditions && (
                        <p className="text-navy-900/80">
                          Reported conditions: {r.shared_packet.conditions.patient_reported || r.shared_packet.conditions.structured_facts?.map((fact: { value: string }) => fact.value).join(", ") || "None recorded in this packet"}
                        </p>
                      )}
                      {r.shared_packet.selected_reports?.length > 0 && (
                        <details>
                          <summary className="cursor-pointer font-semibold">Source reports ({r.shared_packet.selected_reports.length})</summary>
                          <ul className="ml-4 list-disc">
                            {r.shared_packet.selected_reports.map((report: { id: number; title: string; report_date?: string }) => (
                              <li key={report.id}>{report.title} · Report #{report.id}{report.report_date ? ` · ${report.report_date}` : ""}</li>
                            ))}
                          </ul>
                        </details>
                      )}
                    </div>
                  ) : p?.sharing_status === "NOT_SHARED_OR_REVOKED" ? (
                    <p className="my-1 text-[11px] text-amber-800 bg-amber-50 rounded px-2.5 py-1 border border-amber-200">
                      Limited Pre-Arrival Notice: full health records not shared with this hospital.
                    </p>
                  ) : null}

                  {/* Clarification Notes */}
                  {r.clarification_notes && (
                    <div className="my-2 rounded bg-amber-50 p-2.5 text-xs text-amber-900 border border-amber-200">
                      <strong>Clarification Exchange:</strong>
                      <p className="mt-0.5 whitespace-pre-wrap">{r.clarification_notes}</p>
                    </div>
                  )}

                  {/* Action Buttons */}
                  <div className="mt-4 flex flex-wrap items-center justify-between gap-3 pt-3 border-t border-navy-900/5">
                    <div className="flex flex-wrap items-center gap-3">
                      <button
                        onClick={() => {
                          setSelectedReferral(r);
                          if (r.status === "SENT") {
                            referralApi.review(r.id).then(() => loadIncomingReferrals()).catch(() => {});
                          }
                        }}
                        className="text-xs font-medium text-teal-700 hover:text-teal-900 hover:underline"
                      >
                        📜 View Handover Details & Audit Trail ({r.responses?.length || 0})
                      </button>
                      <button
                        type="button"
                        onClick={() => void openMedicalBriefForReferral(r)}
                        className="rounded border border-indigo-200 bg-indigo-50 px-2.5 py-1 text-[11px] font-semibold text-indigo-900 hover:bg-indigo-100"
                      >
                        🤖 Medical Brief (A–H)
                      </button>
                      <button
                        type="button"
                        onClick={() => {
                          setJourneyMapOpenCaseId(r.emergency_case_id);
                        }}
                        className="rounded border border-teal-200 bg-teal-50 px-2.5 py-1 text-[11px] font-semibold text-teal-900 hover:bg-teal-100"
                      >
                        📍 Incoming Journey Map
                      </button>
                    </div>

                    {(r.status === "SENT" || r.status === "REVIEWING" || r.status === "CLARIFICATION_REQUIRED") && (
                      <div className="flex flex-wrap gap-2">
                        <button
                          onClick={() => {
                            setClarifyModalRef(r);
                            setClarifyQuestion("");
                          }}
                          className="btn-secondary text-xs"
                        >
                          ❓ Clarify
                        </button>
                        <button
                          onClick={() => {
                            setDeclineModalRef(r);
                            setDeclineReason("NO_BEDS");
                            setDeclineNotes("");
                          }}
                          className="rounded-lg bg-rose-50 px-3 py-1.5 text-xs font-semibold text-rose-700 hover:bg-rose-100 border border-rose-200"
                        >
                          ✕ Decline
                        </button>
                        <button
                          onClick={() => {
                            setAcceptModalRef(r);
                            setActionError(null);
                            setAcceptNotes("");
                            setAcceptResourceType(
                              r.is_general_intake || !r.requested_resource_type || r.requested_resource_type === "GENERAL_EMERGENCY"
                                ? "ER_BED"
                                : r.requested_resource_type
                            );
                          }}
                          className="btn-primary text-xs"
                        >
                          ✓ Accept & Reserve Bed
                        </button>
                      </div>
                    )}

                    {r.status === "ACCEPTED" && (
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="text-xs font-semibold text-emerald-700 bg-emerald-50 px-2.5 py-1 rounded border border-emerald-200">
                          ✓ Accepted & Capacity Reserved
                        </span>
                        {r.physical_allocation ? (
                          <span className="text-xs font-semibold text-teal-800 bg-teal-50 px-2.5 py-1 rounded border border-teal-200">
                            🛏️ {r.physical_allocation.unit_code || `Unit #${r.physical_allocation.physical_resource_unit_id}`} ({r.physical_allocation.allocation_status})
                          </span>
                        ) : (
                          r.active_reservation_id && hasPerm("BED_ASSIGN") && (
                            <button
                              type="button"
                              onClick={() => openBindBedPicker(r)}
                              className="btn-secondary text-xs"
                            >
                              🛏️ Bind Physical Bed
                            </button>
                          )
                        )}
                        <button
                          onClick={async () => {
                            try {
                              await emergencyOrchApi.recordArrival(r.emergency_case_id, "Physical patient arrival confirmed at emergency reception.");
                              loadIncomingReferrals();
                              refreshQueue();
                              setRegistryMessage(`Patient arrival confirmed for Case #${r.emergency_case_id}. Resource reservation consumed.`);
                            } catch (e: any) {
                              setActionError(e.message || "Failed to confirm arrival");
                            }
                          }}
                          className="rounded-lg bg-teal-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-teal-700 shadow-sm"
                        >
                          🏥 Confirm Arrival
                        </button>
                      </div>
                    )}

                    {r.status === "DECLINED" && (
                      <span className="text-xs font-medium text-rose-700 bg-rose-50 px-2.5 py-1 rounded border border-rose-200">
                        Declined: {r.decline_reason_code || "Reason not specified"}
                      </span>
                    )}
                  </div>
                </div>
              );
            })}

            {!incomingReferrals.length && !loadingReferrals && (
              <div className="card p-8 text-center text-navy-900/50">
                <p className="text-base font-semibold">No referrals found.</p>
                <p className="text-xs mt-1">Incoming emergency referral requests directed to your hospital will appear here.</p>
              </div>
            )}
          </div>
        </div>
      )}

      {/* --- TAB 2: OPERATIONAL RESOURCES (Prompt 06) --- */}
      {activeTab === "resources" && (
        <div className="space-y-6">
          <div className="flex flex-wrap items-center justify-between gap-4">
            <div>
              <h2 className="font-display text-xl font-bold text-navy-900">Live Resource Availability & Readiness</h2>
              <p className="text-xs text-navy-900/60">
                Staffed capacity, active emergency holds, maintenance deductions, and freshness audit trails.
              </p>
            </div>
            <div className="flex items-center gap-2">
              <span className="text-xs text-navy-900/60 font-medium">Filter:</span>
              <select
                value={resourceFilter}
                onChange={(e) => setResourceFilter(e.target.value)}
                className="rounded border border-navy-900/20 p-1.5 text-xs bg-white text-navy-900"
              >
                <option value="ALL">All Resources ({operationalResources.length})</option>
                <option value="FUNCTIONAL">Functional Only</option>
                <option value="FRESH">Fresh Attestation Only</option>
                <option value="STALE">Stale / Unverified Only</option>
              </select>
              <button onClick={loadOperationalResources} className="btn-secondary text-xs">
                🔄 Refresh
              </button>
            </div>
          </div>

          <div className="rounded-lg bg-teal-50 p-3.5 text-xs text-teal-900 border border-teal-200">
            <strong>Clinical Safety Principle:</strong> A vacant bed is not automatically usable.
            Usable capacity is calculated strictly as: <span className="font-mono font-semibold">Usable = Staffed - Occupied - Maintenance - Active Holds</span>.
            Resources with expired freshness windows require staff re-attestation before accepting emergency referrals.
          </div>

          {/* Operational Resources Cards Grid */}
          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
            {filteredResources.map((r) => {
              const isFresh = r.freshness_status === "FRESH";
              const isSuspended = r.freshness_status === "SUSPENDED" || r.operational_status === "MAINTENANCE";
              return (
                <div key={r.id} className="card p-5 space-y-4 border border-navy-900/10">
                  <div className="flex items-start justify-between gap-2">
                    <div>
                      <h3 className="font-display text-base font-bold text-navy-900">
                        {r.resource_type.replace(/_/g, " ")}
                      </h3>
                      <p className="text-[11px] text-navy-900/60">
                        Dept: {r.department_name || "General Facility"}
                      </p>
                    </div>
                    <div className="flex flex-col items-end gap-1">
                      <span
                        className={`pill text-[10px] font-semibold ${
                          isFresh
                            ? "bg-emerald-100 text-emerald-800 border border-emerald-300"
                            : isSuspended
                            ? "bg-red-100 text-red-800 border border-red-300"
                            : "bg-amber-100 text-amber-800 border border-amber-300"
                        }`}
                      >
                        {r.freshness_status}
                      </span>
                      <span className="text-[10px] text-navy-900/50">
                        Status: {r.operational_status}
                      </span>
                    </div>
                  </div>

                  {/* Capacity Dashboard Stats */}
                  <div className="rounded-lg bg-slate-50 p-3 border border-slate-200 grid grid-cols-2 gap-2 text-center">
                    <div className="border-r border-slate-200 pr-2">
                      <p className="text-2xl font-bold text-teal-700">{r.usable_capacity}</p>
                      <p className="text-[10px] uppercase font-semibold text-navy-900/60">Usable Now</p>
                    </div>
                    <div className="pl-2">
                      <p className="text-lg font-semibold text-navy-900">{r.staffed_capacity}<span className="text-xs text-navy-900/40">/{r.physical_capacity}</span></p>
                      <p className="text-[10px] uppercase font-semibold text-navy-900/60">Staffed / Total</p>
                    </div>
                  </div>

                  {/* Deductions Breakdown */}
                  <div className="space-y-1 text-xs text-navy-900/70 border-t border-navy-900/10 pt-2">
                    <div className="flex justify-between">
                      <span>Occupied Beds / Units:</span>
                      <span className="font-medium">{r.occupied_count}</span>
                    </div>
                    <div className="flex justify-between">
                      <span>Under Maintenance:</span>
                      <span className="font-medium text-amber-700">{r.maintenance_count}</span>
                    </div>
                    <div className="flex justify-between">
                      <span>Active Referral Holds:</span>
                      <span className="font-medium text-teal-700">{r.active_reserved_holds}</span>
                    </div>
                    <div className="flex justify-between text-[11px] text-navy-900/50 pt-1">
                      <span>Last Attested:</span>
                      <span>{r.last_verified_at ? timeAgo(r.last_verified_at) : "Never"} ({r.status_source})</span>
                    </div>
                  </div>

                  {/* Action Controls */}
                  <div className="flex gap-2 pt-2 border-t border-navy-900/10">
                    <button
                      onClick={() => openAttestModal(r)}
                      className="btn-primary text-xs flex-1 text-center"
                    >
                      ✍️ Attest Status
                    </button>
                    <button
                      onClick={() => openHistoryModal(r)}
                      className="btn-secondary text-xs flex-1 text-center"
                    >
                      📜 Audit History
                    </button>
                  </div>
                </div>
              );
            })}
            {!filteredResources.length && (
              <p className="card p-6 text-sm text-navy-900/50 sm:col-span-3 text-center">
                {operationalResources.length === 0
                  ? "No hospital resources configured yet. Operational availability is unverified until resources are configured and attested."
                  : "No resources match the selected filter."}
              </p>
            )}
          </div>

          {/* Attestation Modal */}
          {attestModalResource && (
            <div className="fixed inset-0 z-50 flex items-center justify-center bg-navy-900/40 backdrop-blur-sm p-4">
              <div className="card w-full max-w-lg p-6 space-y-4">
                <div className="flex items-center justify-between border-b border-navy-900/10 pb-3">
                  <div>
                    <h3 className="font-display text-lg font-bold text-navy-900">
                      Attest Operational Capacity
                    </h3>
                    <p className="text-xs text-navy-900/60">
                      Resource: {attestModalResource.resource_type} (Physical: {attestModalResource.physical_capacity})
                    </p>
                  </div>
                  <button
                    onClick={() => setAttestModalResource(null)}
                    className="text-navy-900/50 hover:text-navy-900 text-sm font-bold"
                  >
                    ✕
                  </button>
                </div>

                <form onSubmit={handleAttestSubmit} className="space-y-4">
                  <div className="grid grid-cols-3 gap-3">
                    <div>
                      <label className="text-xs font-semibold text-navy-900">Staffed Capacity</label>
                      <input
                        type="number"
                        min="0"
                        max={attestModalResource.physical_capacity}
                        value={attestForm.staffed_capacity}
                        onChange={(e) => setAttestForm({ ...attestForm, staffed_capacity: parseInt(e.target.value, 10) || 0 })}
                        className="mt-1 w-full rounded border border-navy-900/20 p-2 text-sm text-center"
                        required
                      />
                      <p className="text-[10px] text-navy-900/40 mt-0.5">Max: {attestModalResource.physical_capacity}</p>
                    </div>

                    <div>
                      <label className="text-xs font-semibold text-navy-900">Occupied Units</label>
                      <input
                        type="number"
                        min="0"
                        value={attestForm.occupied_count}
                        onChange={(e) => setAttestForm({ ...attestForm, occupied_count: parseInt(e.target.value, 10) || 0 })}
                        className="mt-1 w-full rounded border border-navy-900/20 p-2 text-sm text-center"
                        required
                      />
                    </div>

                    <div>
                      <label className="text-xs font-semibold text-navy-900">Under Maintenance</label>
                      <input
                        type="number"
                        min="0"
                        value={attestForm.maintenance_count}
                        onChange={(e) => setAttestForm({ ...attestForm, maintenance_count: parseInt(e.target.value, 10) || 0 })}
                        className="mt-1 w-full rounded border border-navy-900/20 p-2 text-sm text-center"
                        required
                      />
                    </div>
                  </div>

                  <div>
                    <label className="text-xs font-semibold text-navy-900">Operational Status</label>
                    <select
                      value={attestForm.operational_status}
                      onChange={(e) => setAttestForm({ ...attestForm, operational_status: e.target.value })}
                      className="mt-1 w-full rounded border border-navy-900/20 p-2 text-sm bg-white"
                    >
                      <option value="FUNCTIONAL">Functional (Fully Operational)</option>
                      <option value="LIMITED">Limited (Staffed with Constraints)</option>
                      <option value="MAINTENANCE">Maintenance (Offline for Servicing)</option>
                      <option value="NON_OPERATIONAL">Non-Operational (Emergency Divert)</option>
                      <option value="UNSTAFFED">Unstaffed (No Clinical Personnel)</option>
                    </select>
                  </div>

                  <div>
                    <label className="text-xs font-semibold text-navy-900">Attestation Rationale / Remarks</label>
                    <textarea
                      placeholder="e.g. Shift turnover completed, 2 beds sanitized and ready for triage..."
                      value={attestForm.remarks}
                      onChange={(e) => setAttestForm({ ...attestForm, remarks: e.target.value })}
                      className="mt-1 w-full rounded border border-navy-900/20 p-2 text-xs"
                      rows={2}
                    />
                  </div>

                  {/* Live Formula Preview */}
                  <div className="rounded bg-teal-50/60 p-2.5 text-xs text-teal-900 border border-teal-200">
                    <span className="font-semibold">Calculated Usable Capacity: </span>
                    <span className="font-mono font-bold text-sm">
                      {attestForm.operational_status === "FUNCTIONAL" || attestForm.operational_status === "LIMITED"
                        ? Math.max(0, attestForm.staffed_capacity - attestForm.occupied_count - attestForm.maintenance_count - attestModalResource.active_reserved_holds)
                        : 0}
                    </span>
                    <span className="text-[11px] text-navy-900/60 block mt-0.5">
                      Formula: {attestForm.staffed_capacity} (staffed) - {attestForm.occupied_count} (occupied) - {attestForm.maintenance_count} (maint) - {attestModalResource.active_reserved_holds} (holds)
                    </span>
                  </div>

                  <div className="flex justify-end gap-2 pt-2">
                    <button
                      type="button"
                      onClick={() => setAttestModalResource(null)}
                      className="btn-secondary text-xs"
                    >
                      Cancel
                    </button>
                    <button type="submit" className="btn-primary text-xs">
                      Submit Official Attestation
                    </button>
                  </div>
                </form>
              </div>
            </div>
          )}

          {/* Audit History Modal */}
          {historyModalResource && (
            <div className="fixed inset-0 z-50 flex items-center justify-center bg-navy-900/40 backdrop-blur-sm p-4">
              <div className="card w-full max-w-2xl p-6 space-y-4 max-h-[85vh] flex flex-col">
                <div className="flex items-center justify-between border-b border-navy-900/10 pb-3">
                  <div>
                    <h3 className="font-display text-lg font-bold text-navy-900">
                      Audit Trail: {historyModalResource.resource_type}
                    </h3>
                    <p className="text-xs text-navy-900/60">
                      Immutable append-only log of historical capacity attestations.
                    </p>
                  </div>
                  <button
                    onClick={() => setHistoryModalResource(null)}
                    className="text-navy-900/50 hover:text-navy-900 text-sm font-bold"
                  >
                    ✕
                  </button>
                </div>

                <div className="overflow-y-auto space-y-2 flex-1 pr-1">
                  {loadingHistory && <p className="text-xs text-navy-900/50 p-4 text-center">Loading audit history...</p>}
                  {!loadingHistory && !historyData.length && (
                    <p className="text-xs text-navy-900/50 p-6 text-center">No previous attestation history found.</p>
                  )}
                  {historyData.map((h) => (
                    <div key={h.id} className="p-3 bg-slate-50 rounded border border-slate-200 text-xs space-y-1">
                      <div className="flex items-center justify-between">
                        <span className="font-semibold text-navy-900">
                          {h.previous_status || "INIT"} ➔ {h.new_status}
                        </span>
                        <span className="text-[11px] text-navy-900/40">
                          {h.created_at ? new Date(h.created_at).toLocaleString() : "—"}
                        </span>
                      </div>
                      <div className="flex items-center gap-3 text-navy-900/70">
                        <span>Capacity: <span className="font-mono">{h.previous_available_count ?? "—"} ➔ {h.new_available_count}</span></span>
                        <span>Source: <span className="pill text-[9px]">{h.verification_source}</span></span>
                        {h.verified_by_user_id && <span>Staff ID: #{h.verified_by_user_id}</span>}
                      </div>
                      {h.remarks && <p className="text-[11px] text-navy-900/60 italic">"{h.remarks}"</p>}
                    </div>
                  ))}
                </div>

                <div className="border-t border-navy-900/10 pt-3 flex justify-end">
                  <button
                    onClick={() => setHistoryModalResource(null)}
                    className="btn-secondary text-xs"
                  >
                    Close History
                  </button>
                </div>
              </div>
            </div>
          )}
        </div>
      )}

      {/* --- TAB: BED BOARD & WARDS (Prompt 06) --- */}
      {activeTab === "bed_board" && (
        <PhysicalBedBoardPanel
          departments={departments}
          perms={perms}
          operationalResources={operationalResources}
          onRefreshParent={() => {
            loadOperationalResources();
            if (hasPerm("ENCOUNTER_OPERATIONAL_READ")) refreshQueue();
          }}
        />
      )}

      {/* --- TAB: RECEPTION & PATIENT ENCOUNTERS (Prompt 06) --- */}
      {activeTab === "encounters" && (
        <EncounterRegistryPanel
          departments={departments}
          doctors={doctors}
          perms={perms}
          onRefreshParent={() => {
            if (hasPerm("RESOURCE_READ")) loadOperationalResources();
            if (hasPerm("ENCOUNTER_OPERATIONAL_READ")) refreshQueue();
          }}
        />
      )}

      {/* --- TAB: CLINICAL ROSTER, ASSIGNMENTS & CONSULTATIONS (Prompt 07) --- */}
      {activeTab === "clinical" && (
        <ClinicalCoordinationPanel
          departments={departments}
          perms={perms}
          onRefreshParent={() => {
            if (hasPerm("ENCOUNTER_OPERATIONAL_READ")) refreshQueue();
          }}
        />
      )}

      {bindBedRef && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-navy-900/40 p-4">
          <div className="card w-full max-w-md p-5 space-y-4">
            <h3 className="font-display text-lg font-bold text-navy-900">Bind Physical Bed to Referral #{bindBedRef.id}</h3>
            <p className="text-xs text-navy-900/70">
              Select an operational, staffed, available physical unit to bind to Reservation #{bindBedRef.active_reservation_id}.
            </p>
            <select
              className="input text-xs w-full"
              value={selectedBedToBind}
              onChange={(e) => setSelectedBedToBind(e.target.value)}
            >
              <option value="">Select available physical unit…</option>
              {availableBedsForBind.map((u) => (
                <option key={u.id} value={u.id}>
                  {u.unit_code} ({u.resource_type} · {u.unit_name})
                </option>
              ))}
            </select>
            <div className="flex justify-end gap-2">
              <button type="button" onClick={() => setBindBedRef(null)} className="btn-secondary text-xs">Cancel</button>
              <button
                type="button"
                disabled={!selectedBedToBind || bindingBed}
                onClick={handleBindBedToReferral}
                className="btn-primary text-xs"
              >
                {bindingBed ? "Binding..." : "Confirm Physical Binding"}
              </button>
            </div>
          </div>
        </div>
      )}

      {/* --- TAB 3: HOSPITAL PROFILE --- */}
      {activeTab === "profile" && (
        <div className="card space-y-6 p-6">
          <div className="flex flex-wrap items-center justify-between gap-4 border-b border-navy-900/10 pb-4">
            <div>
              <h2 className="font-display text-xl font-bold text-navy-900">Hospital Institutional Registry</h2>
              <p className="text-xs text-navy-900/60">
                Official establishment details registered in state referral network.
              </p>
            </div>
            <div className="flex items-center gap-2">
              <span
                className={`pill ${
                  profile?.status === "VERIFIED"
                    ? "bg-green-100 text-green-800"
                    : profile?.status === "UNDER_REVIEW"
                    ? "bg-amber-100 text-amber-800"
                    : "bg-slate-100 text-slate-700"
                }`}
              >
                Verification: {profile?.status || "UNKNOWN"}
              </span>
              {profile?.status !== "VERIFIED" && profile?.status !== "UNDER_REVIEW" && (
                <button onClick={handleSubmitProfileForReview} className="btn-primary text-xs">
                  Submit for Verification
                </button>
              )}
            </div>
          </div>

          {editingProfile ? (
            <form onSubmit={handleSaveProfile} className="grid max-w-xl gap-4">
              <div>
                <label className="text-xs font-semibold text-navy-900">Hospital Name</label>
                <input
                  type="text"
                  value={profileForm.name}
                  onChange={(e) => setProfileForm({ ...profileForm, name: e.target.value })}
                  className="mt-1 w-full rounded border border-navy-900/20 p-2 text-sm"
                  required
                />
              </div>
              <div>
                <label className="text-xs font-semibold text-navy-900">Hospital Type</label>
                <select
                  value={profileForm.hospital_type}
                  onChange={(e) => setProfileForm({ ...profileForm, hospital_type: e.target.value })}
                  className="mt-1 w-full rounded border border-navy-900/20 p-2 text-sm"
                >
                  <option value="GENERAL">General Hospital</option>
                  <option value="TERTIARY_CARE">Tertiary Care Center</option>
                  <option value="TRAUMA_CENTER">Level 1 Trauma Center</option>
                  <option value="SPECIALTY">Specialty Hospital</option>
                </select>
              </div>
              <div>
                <label className="text-xs font-semibold text-navy-900">Contact Email</label>
                <input
                  type="email"
                  value={profileForm.contact_email}
                  onChange={(e) => setProfileForm({ ...profileForm, contact_email: e.target.value })}
                  className="mt-1 w-full rounded border border-navy-900/20 p-2 text-sm"
                />
              </div>
              <div>
                <label className="text-xs font-semibold text-navy-900">Emergency Phone</label>
                <input
                  type="text"
                  value={profileForm.phone}
                  onChange={(e) => setProfileForm({ ...profileForm, phone: e.target.value })}
                  className="mt-1 w-full rounded border border-navy-900/20 p-2 text-sm"
                />
              </div>
              <div>
                <label className="text-xs font-semibold text-navy-900">Full Address</label>
                <input
                  type="text"
                  value={profileForm.address}
                  onChange={(e) => setProfileForm({ ...profileForm, address: e.target.value })}
                  className="mt-1 w-full rounded border border-navy-900/20 p-2 text-sm"
                />
              </div>
              <div className="grid gap-3 sm:grid-cols-3">
                <div>
                  <label className="text-xs font-semibold text-navy-900">City</label>
                  <input
                    type="text"
                    value={profileForm.city}
                    onChange={(e) => setProfileForm({ ...profileForm, city: e.target.value })}
                    className="mt-1 w-full rounded border border-navy-900/20 p-2 text-sm"
                  />
                </div>
                <div>
                  <label className="text-xs font-semibold text-navy-900">Latitude</label>
                  <input
                    type="number"
                    step="any"
                    placeholder="e.g. 18.4575"
                    value={profileForm.lat}
                    onChange={(e) => setProfileForm({ ...profileForm, lat: e.target.value })}
                    className="mt-1 w-full rounded border border-navy-900/20 p-2 text-sm"
                  />
                </div>
                <div>
                  <label className="text-xs font-semibold text-navy-900">Longitude</label>
                  <input
                    type="number"
                    step="any"
                    placeholder="e.g. 73.8508"
                    value={profileForm.lng}
                    onChange={(e) => setProfileForm({ ...profileForm, lng: e.target.value })}
                    className="mt-1 w-full rounded border border-navy-900/20 p-2 text-sm"
                  />
                </div>
              </div>
              <div className="flex gap-2">
                <button type="submit" className="btn-primary text-xs">Save Changes</button>
                <button type="button" onClick={() => setEditingProfile(false)} className="btn-secondary text-xs">Cancel</button>
              </div>
            </form>
          ) : (
            <div className="grid gap-4 sm:grid-cols-2">
              <div className="space-y-2 text-sm">
                <p><span className="font-semibold text-navy-900">Hospital ID:</span> {profile?.id}</p>
                <p><span className="font-semibold text-navy-900">Name:</span> {profile?.name}</p>
                <p><span className="font-semibold text-navy-900">Type:</span> {profile?.hospital_type}</p>
                <p><span className="font-semibold text-navy-900">Contact Email:</span> {profile?.contact_email || "—"}</p>
                <p><span className="font-semibold text-navy-900">Emergency Contact:</span> {profile?.phone || "—"}</p>
              </div>
              <div className="space-y-2 text-sm">
                <p><span className="font-semibold text-navy-900">City / Region:</span> {profile?.city}</p>
                <p><span className="font-semibold text-navy-900">Address:</span> {profile?.address}</p>
                <p><span className="font-semibold text-navy-900">Coordinates:</span> {profile?.lat}, {profile?.lng}</p>
                <p><span className="font-semibold text-navy-900">Active Departments:</span> {profile?.department_count}</p>
                <p><span className="font-semibold text-navy-900">Registered Capabilities:</span> {profile?.capability_count}</p>
              </div>
              <div className="sm:col-span-2 pt-2">
                <button onClick={() => setEditingProfile(true)} className="btn-secondary text-xs">
                  ✏️ Edit Profile Information
                </button>
              </div>
            </div>
          )}

          {profile?.verification_notes && (
            <div className="rounded-lg bg-slate-50 p-3 text-xs text-navy-900/70 border border-slate-200">
              <span className="font-semibold">Reviewer Audit Notes:</span> {profile.verification_notes}
            </div>
          )}
        </div>
      )}

      {/* --- TAB 4: DEPARTMENTS WORKSPACE --- */}
      {activeTab === "departments" && (
        <div className="space-y-6">
          <div className="flex flex-wrap items-center justify-between gap-4">
            <div>
              <h2 className="font-display text-xl font-bold text-navy-900">Department Hierarchy</h2>
              <p className="text-xs text-navy-900/60">
                Institutional clinical departments and organizational divisions.
              </p>
            </div>
            <button onClick={() => setShowDeptModal(true)} className="btn-primary text-xs">
              + Add Department
            </button>
          </div>

          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
            {departments.map((d) => (
              <div key={d.id} className="card p-4 space-y-2">
                <div className="flex items-center justify-between">
                  <span className="font-semibold text-navy-900">{d.department_name}</span>
                  <span
                    className={`pill text-[10px] ${
                      d.operational_status === "ACTIVE"
                        ? "bg-green-100 text-green-800"
                        : "bg-slate-100 text-slate-700"
                    }`}
                  >
                    {d.operational_status}
                  </span>
                </div>
                <p className="font-mono text-xs text-teal-700 bg-teal-50 inline-block px-1.5 py-0.5 rounded">
                  CODE: {d.department_code}
                </p>
                <p className="text-xs text-navy-900/70">{d.description || "No description provided."}</p>
                {d.contact_information && (
                  <p className="text-xs text-navy-900/50">📞 {d.contact_information}</p>
                )}
                {d.operational_status === "ACTIVE" && (
                  <div className="pt-2">
                    <button
                      onClick={() => handleDeactivateDepartment(d.id)}
                      className="text-[11px] font-medium text-red-600 hover:underline"
                    >
                      Deactivate
                    </button>
                  </div>
                )}
              </div>
            ))}
            {!departments.length && (
              <p className="card p-6 text-sm text-navy-900/50 sm:col-span-3 text-center">
                No departments registered yet. Use the button above to create one.
              </p>
            )}
          </div>

          {/* Add Department Modal */}
          {showDeptModal && (
            <div className="fixed inset-0 z-50 flex items-center justify-center bg-navy-900/40 backdrop-blur-sm p-4">
              <div className="card w-full max-w-md p-6 space-y-4">
                <h3 className="font-display text-lg font-bold text-navy-900">Add Clinical Department</h3>
                <form onSubmit={handleCreateDepartment} className="space-y-3">
                  <div>
                    <label className="text-xs font-semibold text-navy-900">Department Name</label>
                    <input
                      type="text"
                      placeholder="e.g. Cardiology & Cath Lab"
                      value={deptForm.department_name}
                      onChange={(e) => setDeptForm({ ...deptForm, department_name: e.target.value })}
                      className="mt-1 w-full rounded border border-navy-900/20 p-2 text-xs"
                      required
                    />
                  </div>
                  <div>
                    <label className="text-xs font-semibold text-navy-900">Department Code (Unique)</label>
                    <input
                      type="text"
                      placeholder="e.g. CARDIO"
                      value={deptForm.department_code}
                      onChange={(e) => setDeptForm({ ...deptForm, department_code: e.target.value })}
                      className="mt-1 w-full rounded border border-navy-900/20 p-2 text-xs uppercase"
                      required
                    />
                  </div>
                  <div>
                    <label className="text-xs font-semibold text-navy-900">Description</label>
                    <textarea
                      placeholder="Scope of clinical care..."
                      value={deptForm.description}
                      onChange={(e) => setDeptForm({ ...deptForm, description: e.target.value })}
                      className="mt-1 w-full rounded border border-navy-900/20 p-2 text-xs"
                      rows={2}
                    />
                  </div>
                  <div>
                    <label className="text-xs font-semibold text-navy-900">Internal Extension / Phone</label>
                    <input
                      type="text"
                      placeholder="e.g. Ext 4210"
                      value={deptForm.contact_information}
                      onChange={(e) => setDeptForm({ ...deptForm, contact_information: e.target.value })}
                      className="mt-1 w-full rounded border border-navy-900/20 p-2 text-xs"
                    />
                  </div>
                  <div className="flex justify-end gap-2 pt-2">
                    <button type="button" onClick={() => setShowDeptModal(false)} className="btn-secondary text-xs">
                      Cancel
                    </button>
                    <button type="submit" className="btn-primary text-xs">
                      Save Department
                    </button>
                  </div>
                </form>
              </div>
            </div>
          )}
        </div>
      )}

      {/* --- TAB 5: CAPABILITIES WORKSPACE --- */}
      {activeTab === "capabilities" && (
        <div className="space-y-6">
          <div className="flex flex-wrap items-center justify-between gap-4">
            <div>
              <h2 className="font-display text-xl font-bold text-navy-900">Registered Clinical Capabilities</h2>
              <p className="text-xs text-navy-900/60">
                Institutional clinical service readiness claims and administrative verification statuses.
              </p>
            </div>
            <button onClick={() => setShowCapModal(true)} className="btn-primary text-xs">
              + Register Capability
            </button>
          </div>

          <div className="rounded-lg bg-amber-50 p-3 text-xs text-amber-900 border border-amber-200">
            ⚠️ <strong>Clinical Notice:</strong> A registered capability demonstrates verified clinical capacity
            to deliver a specialized pathway. It does <em>not</em> represent real-time staffed bed or operative availability.
          </div>

          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
            {capabilities.map((c) => (
              <div key={c.id} className="card p-4 space-y-3">
                <div className="flex items-center justify-between">
                  <span className="font-semibold text-navy-900">{c.capability_name}</span>
                  <span
                    className={`pill text-[10px] ${
                      c.verification_status === "VERIFIED"
                        ? "bg-green-100 text-green-800"
                        : c.verification_status === "PENDING_REVIEW"
                        ? "bg-amber-100 text-amber-800"
                        : "bg-slate-100 text-slate-700"
                    }`}
                  >
                    {c.verification_status}
                  </span>
                </div>

                <div className="flex flex-wrap gap-1 text-[11px]">
                  <span className="rounded bg-navy-900/5 px-1.5 py-0.5 text-navy-900/70">
                    Category: {c.capability_category}
                  </span>
                  <span className="rounded bg-teal-50 px-1.5 py-0.5 text-teal-700">
                    Mode: {c.availability_mode}
                  </span>
                </div>

                <p className="text-xs text-navy-900/70">{c.description || "No description provided."}</p>

                {c.department_name && (
                  <p className="text-[11px] text-navy-900/50">🏢 Dept: {c.department_name}</p>
                )}

                {c.verification_status === "UNVERIFIED" && (
                  <div className="pt-2 border-t border-navy-900/10">
                    <button
                      onClick={() => handleSubmitCapabilityForReview(c.id)}
                      className="btn-secondary text-[11px] w-full"
                    >
                      Submit for Verification
                    </button>
                  </div>
                )}
              </div>
            ))}
            {!capabilities.length && (
              <p className="card p-6 text-sm text-navy-900/50 sm:col-span-3 text-center">
                No clinical capabilities registered yet. Register institutional capabilities using the button above.
              </p>
            )}
          </div>

          {/* Add Capability Modal */}
          {showCapModal && (
            <div className="fixed inset-0 z-50 flex items-center justify-center bg-navy-900/40 backdrop-blur-sm p-4">
              <div className="card w-full max-w-md p-6 space-y-4">
                <h3 className="font-display text-lg font-bold text-navy-900">Register Clinical Capability</h3>
                <form onSubmit={handleCreateCapability} className="space-y-3">
                  <div>
                    <label className="text-xs font-semibold text-navy-900">Capability Code</label>
                    <input
                      type="text"
                      placeholder="e.g. CATH_LAB_PRIMARY_PCI"
                      value={capForm.capability_code}
                      onChange={(e) => setCapForm({ ...capForm, capability_code: e.target.value })}
                      className="mt-1 w-full rounded border border-navy-900/20 p-2 text-xs uppercase"
                      required
                    />
                  </div>
                  <div>
                    <label className="text-xs font-semibold text-navy-900">Capability Name</label>
                    <input
                      type="text"
                      placeholder="e.g. Primary Percutaneous Coronary Intervention"
                      value={capForm.capability_name}
                      onChange={(e) => setCapForm({ ...capForm, capability_name: e.target.value })}
                      className="mt-1 w-full rounded border border-navy-900/20 p-2 text-xs"
                      required
                    />
                  </div>
                  <div className="grid grid-cols-2 gap-2">
                    <div>
                      <label className="text-xs font-semibold text-navy-900">Category</label>
                      <select
                        value={capForm.capability_category}
                        onChange={(e) => setCapForm({ ...capForm, capability_category: e.target.value })}
                        className="mt-1 w-full rounded border border-navy-900/20 p-2 text-xs"
                      >
                        <option value="DIAGNOSTIC">Diagnostic</option>
                        <option value="SURGICAL">Surgical</option>
                        <option value="CRITICAL_CARE">Critical Care</option>
                        <option value="STABILIZATION">Stabilization</option>
                        <option value="CARDIOLOGY">Cardiology</option>
                        <option value="NEUROLOGY">Neurology</option>
                        <option value="TRAUMA_CARE">Trauma Care</option>
                      </select>
                    </div>
                    <div>
                      <label className="text-xs font-semibold text-navy-900">Availability Mode</label>
                      <select
                        value={capForm.availability_mode}
                        onChange={(e) => setCapForm({ ...capForm, availability_mode: e.target.value as any })}
                        className="mt-1 w-full rounded border border-navy-900/20 p-2 text-xs"
                      >
                        <option value="24_7">24/7 Available</option>
                        <option value="ON_CALL">On-Call Specialist</option>
                        <option value="BUSINESS_HOURS">Business Hours Only</option>
                        <option value="CONDITIONAL">Conditional</option>
                      </select>
                    </div>
                  </div>
                  <div>
                    <label className="text-xs font-semibold text-navy-900">Associated Department (Optional)</label>
                    <select
                      value={capForm.department_id}
                      onChange={(e) => setCapForm({ ...capForm, department_id: e.target.value })}
                      className="mt-1 w-full rounded border border-navy-900/20 p-2 text-xs"
                    >
                      <option value="">None (Hospital Wide)</option>
                      {departments.map((d) => (
                        <option key={d.id} value={d.id}>
                          {d.department_name} ({d.department_code})
                        </option>
                      ))}
                    </select>
                  </div>
                  <div>
                    <label className="text-xs font-semibold text-navy-900">Clinical Scope / Description</label>
                    <textarea
                      placeholder="Protocol, diagnostic equipment, or specialist coverage..."
                      value={capForm.description}
                      onChange={(e) => setCapForm({ ...capForm, description: e.target.value })}
                      className="mt-1 w-full rounded border border-navy-900/20 p-2 text-xs"
                      rows={2}
                    />
                  </div>
                  <div className="flex justify-end gap-2 pt-2">
                    <button type="button" onClick={() => setShowCapModal(false)} className="btn-secondary text-xs">
                      Cancel
                    </button>
                    <button type="submit" className="btn-primary text-xs">
                      Register Capability
                    </button>
                  </div>
                </form>
              </div>
            </div>
          )}
        </div>
      )}

      {/* --- Referral Decision Modals (Prompt 07) --- */}

      {/* 1. Accept Referral Modal */}
      {acceptModalRef && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-navy-900/40 p-4 backdrop-blur-sm">
          <div className="card w-full max-w-md p-6 shadow-xl">
            <h3 className="font-display text-lg font-bold text-navy-900">Confirm Referral Acceptance</h3>
            <p className="mt-1 text-xs text-navy-900/60">
              Accepting will explicitly commit your hospital to receive this patient and atomically secure a confirmed reservation.
            </p>

            <div className="my-4 rounded-lg bg-teal-50 p-3 text-xs text-teal-900 border border-teal-200 space-y-2">
              <p><strong>Referral:</strong> {acceptModalRef.request_reference}</p>
              <p><strong>Requested Intake:</strong> {acceptModalRef.requested_resource_type?.replace(/_/g, " ") || "GENERAL EMERGENCY"} (1 unit)</p>
              <p><strong>Emergency Priority:</strong> P{acceptModalRef.priority || 3}</p>
              <div>
                <label className="text-[11px] font-bold text-teal-950 block mb-1">Operational Resource to Reserve:</label>
                <select
                  className="input text-xs bg-white"
                  value={acceptResourceType}
                  onChange={(e) => setAcceptResourceType(e.target.value)}
                >
                  {Array.from(
                    new Set([
                      ...operationalResources.map((res) => res.resource_type),
                      "ER_BED",
                      "ICU_BED",
                      "GENERAL_BED",
                      acceptResourceType,
                    ])
                  )
                    .filter((rt) => Boolean(rt) && rt !== "GENERAL_WARD_BED")
                    .map((rt) => {
                      const matched = operationalResources.find((res) => res.resource_type === rt);
                      const usable = matched ? Math.max(0, (matched.usable_capacity ?? matched.available ?? 0)) : null;
                      const fresh = matched?.freshness_status || "UNCONFIGURED";
                      return (
                        <option key={rt} value={rt}>
                          {rt.replace(/_/g, " ")}
                          {matched ? ` (${usable} usable · ${fresh})` : " (Not configured)"}
                        </option>
                      );
                    })}
                </select>
              </div>
            </div>

            {actionError && (
              <div className="mb-3 rounded bg-rose-50 p-2 text-xs text-rose-700 border border-rose-200">
                ⚠️ {actionError}
              </div>
            )}

            <div className="space-y-3">
              <div>
                <label className="text-xs font-semibold text-navy-900">Handover / Admitting Notes (Optional)</label>
                <textarea
                  placeholder="e.g. Bed 4 prepared in Cardiac ICU, Dr. Rao on call..."
                  value={acceptNotes}
                  onChange={(e) => setAcceptNotes(e.target.value)}
                  className="mt-1 w-full rounded border border-navy-900/20 p-2 text-xs"
                  rows={2}
                />
              </div>

              <div className="flex justify-end gap-2 pt-2">
                <button
                  type="button"
                  onClick={() => {
                    setAcceptModalRef(null);
                    setActionError(null);
                  }}
                  disabled={actionInProgress}
                  className="btn-secondary text-xs"
                >
                  Cancel
                </button>
                <button
                  type="button"
                  onClick={handleAcceptReferral}
                  disabled={actionInProgress}
                  className="btn-primary text-xs"
                >
                  {actionInProgress ? "Securing Reservation..." : "Confirm Acceptance & Reserve"}
                </button>
              </div>
            </div>
          </div>
        </div>
      )}

      {/* 2. Decline Referral Modal */}
      {declineModalRef && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-navy-900/40 p-4 backdrop-blur-sm">
          <div className="card w-full max-w-md p-6 shadow-xl">
            <h3 className="font-display text-lg font-bold text-navy-900">Decline Referral Request</h3>
            <p className="mt-1 text-xs text-navy-900/60">
              Structured reason codes are recorded in the audit trail to assist the emergency coordination network.
            </p>

            <div className="my-3 space-y-3">
              <div>
                <label className="text-xs font-semibold text-navy-900">Structured Reason</label>
                <select
                  value={declineReason}
                  onChange={(e) => setDeclineReason(e.target.value)}
                  className="mt-1 w-full rounded border border-navy-900/20 p-2 text-xs"
                >
                  <option value="NO_BEDS">No Beds / Usable Capacity Unavailable</option>
                  <option value="NO_SPECIALIST">Required Specialist Unavailable</option>
                  <option value="DIVERT">Emergency Divert Active</option>
                  <option value="RESOURCE_UNAVAILABLE">Required Equipment / Diagnostic Offline</option>
                  <option value="CLINICAL_REVIEW_DECLINED">Clinical Review Declined</option>
                  <option value="OTHER">Other Operational Constraint</option>
                </select>
              </div>

              <div>
                <label className="text-xs font-semibold text-navy-900">Additional Remarks (Optional)</label>
                <textarea
                  placeholder="Details for coordinator..."
                  value={declineNotes}
                  onChange={(e) => setDeclineNotes(e.target.value)}
                  className="mt-1 w-full rounded border border-navy-900/20 p-2 text-xs"
                  rows={2}
                />
              </div>

              {actionError && (
                <div className="rounded bg-rose-50 p-2 text-xs text-rose-700 border border-rose-200">
                  ⚠️ {actionError}
                </div>
              )}

              <div className="flex justify-end gap-2 pt-2">
                <button
                  type="button"
                  onClick={() => {
                    setDeclineModalRef(null);
                    setActionError(null);
                  }}
                  disabled={actionInProgress}
                  className="btn-secondary text-xs"
                >
                  Cancel
                </button>
                <button
                  type="button"
                  onClick={handleDeclineReferral}
                  disabled={actionInProgress}
                  className="rounded-lg bg-rose-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-rose-700"
                >
                  {actionInProgress ? "Submitting..." : "Submit Decline"}
                </button>
              </div>
            </div>
          </div>
        </div>
      )}

      {/* 3. Clarification Modal */}
      {clarifyModalRef && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-navy-900/40 p-4 backdrop-blur-sm">
          <div className="card w-full max-w-md p-6 shadow-xl">
            <h3 className="font-display text-lg font-bold text-navy-900">Request Clinical Clarification</h3>
            <p className="mt-1 text-xs text-navy-900/60">
              Submit a direct question to the attending emergency coordinator or doctor regarding this patient.
            </p>

            <div className="my-3 space-y-3">
              <div>
                <label className="text-xs font-semibold text-navy-900">Your Question</label>
                <textarea
                  placeholder="e.g. Has patient received thrombolysis? What is current GCS score?..."
                  value={clarifyQuestion}
                  onChange={(e) => setClarifyQuestion(e.target.value)}
                  className="mt-1 w-full rounded border border-navy-900/20 p-2 text-xs"
                  rows={3}
                />
              </div>

              {actionError && (
                <div className="rounded bg-rose-50 p-2 text-xs text-rose-700 border border-rose-200">
                  ⚠️ {actionError}
                </div>
              )}

              <div className="flex justify-end gap-2 pt-2">
                <button
                  type="button"
                  onClick={() => {
                    setClarifyModalRef(null);
                    setActionError(null);
                  }}
                  disabled={actionInProgress}
                  className="btn-secondary text-xs"
                >
                  Cancel
                </button>
                <button
                  type="button"
                  onClick={handleRequestClarification}
                  disabled={actionInProgress || !clarifyQuestion.trim()}
                  className="btn-primary text-xs"
                >
                  {actionInProgress ? "Submitting..." : "Submit Question"}
                </button>
              </div>
            </div>
          </div>
        </div>
      )}

      {/* 4. Referral Handover Detail & History Modal */}
      {selectedReferral && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-navy-900/40 p-4 backdrop-blur-sm">
          <div className="card w-full max-w-2xl max-h-[85vh] overflow-y-auto p-6 shadow-xl">
            <div className="flex items-center justify-between border-b border-navy-900/10 pb-3">
              <div>
                <h3 className="font-display text-lg font-bold text-navy-900">
                  Referral Handover #{selectedReferral.request_reference}
                </h3>
                <p className="text-xs text-navy-900/60">
                  Case #{selectedReferral.emergency_case_id} · Dispatched {timeAgo(selectedReferral.requested_at)}
                </p>
              </div>
              <button
                onClick={() => setSelectedReferral(null)}
                className="rounded p-1 text-navy-900/50 hover:bg-navy-900/5"
              >
                ✕
              </button>
            </div>

            <div className="my-4 space-y-4 text-xs">
              {/* Patient Handover Data */}
              {selectedReferral.patient_summary && (
                <div className="rounded-lg bg-navy-900/[0.03] p-3.5">
                  <h4 className="font-bold text-navy-900 uppercase tracking-wider text-[11px] mb-2">
                    Patient Clinical Context
                  </h4>
                  <div className="grid grid-cols-2 sm:grid-cols-4 gap-2">
                    <div>
                      <span className="text-navy-900/50 block">Age / Gender</span>
                      <span className="font-semibold text-navy-900">{selectedReferral.patient_summary.age ?? "—"}y / {selectedReferral.patient_summary.gender ?? "—"}</span>
                    </div>
                    <div>
                      <span className="text-navy-900/50 block">Blood Group</span>
                      <span className="font-semibold text-navy-900">{selectedReferral.patient_summary.blood_group ?? "—"}</span>
                    </div>
                    <div>
                      <span className="text-navy-900/50 block">Emergency Type</span>
                      <span className="font-semibold text-navy-900">{selectedReferral.patient_summary.emergency_type ?? "—"}</span>
                    </div>
                    <div>
                      <span className="text-navy-900/50 block">Specialty</span>
                      <span className="font-semibold text-navy-900">{selectedReferral.patient_summary.specialty ?? "—"}</span>
                    </div>
                  </div>
                  <div className="mt-2 pt-2 border-t border-navy-900/10">
                    <span className="text-navy-900/50 block">Symptoms</span>
                    <p className="font-medium text-navy-900">{selectedReferral.patient_summary.symptoms || "None"}</p>
                  </div>
                </div>
              )}

              {/* Verified Clinical Facts Provenance */}
              {selectedReferral.patient_summary?.clinical_facts && selectedReferral.patient_summary.clinical_facts.length > 0 && (
                <div className="rounded-lg bg-teal-50/50 p-3.5 border border-teal-200">
                  <h4 className="font-bold text-teal-900 uppercase tracking-wider text-[11px] mb-2">
                    Verified Structured Facts & Provenance
                  </h4>
                  <div className="space-y-1.5">
                    {selectedReferral.patient_summary.clinical_facts.map((f, idx) => (
                      <div key={idx} className="flex items-center justify-between text-xs py-1 border-b border-teal-100 last:border-0">
                        <span className="font-semibold text-navy-900">{f.fact_type}: {f.fact_value}</span>
                        <span className="text-[10px] bg-teal-100 text-teal-800 px-2 py-0.5 rounded font-mono">
                          {f.provenance_sources.join(", ")}
                        </span>
                      </div>
                    ))}
                  </div>
                </div>
              )}

              {/* Response Event Audit Trail */}
              <div>
                <h4 className="font-bold text-navy-900 uppercase tracking-wider text-[11px] mb-2">
                  Referral Audit Trail & Decision History
                </h4>
                <div className="space-y-2">
                  {selectedReferral.responses?.map((resp) => (
                    <div key={resp.id} className="rounded border border-navy-900/10 p-2.5">
                      <div className="flex items-center justify-between">
                        <span className="font-semibold text-navy-900 uppercase text-[11px]">{resp.response_type}</span>
                        <span className="text-navy-900/40 text-[10px]">{timeAgo(resp.responded_at || resp.created_at)}</span>
                      </div>
                      <p className="text-navy-900/80 mt-1">{resp.response_notes || resp.reason_code}</p>
                      {resp.responding_user_name && (
                        <p className="text-[10px] text-navy-900/40 mt-0.5">By: {resp.responding_user_name}</p>
                      )}
                    </div>
                  ))}
                  {(!selectedReferral.responses || selectedReferral.responses.length === 0) && (
                    <p className="text-navy-900/40">No response events logged.</p>
                  )}
                </div>
              </div>
            </div>

            <div className="flex flex-wrap items-center justify-between gap-2 pt-3 border-t border-navy-900/10">
              {selectedReferral.status === "ACCEPTED" && (
                <button
                  onClick={async () => {
                    try {
                      const h = await emergencyOrchApi.getHandover(selectedReferral.emergency_case_id);
                      setHandoverDetail(h);
                      setViewHandoverCaseId(selectedReferral.emergency_case_id);
                    } catch {
                      alert("No approved clinical handover brief found for this case.");
                    }
                  }}
                  className="rounded-lg bg-teal-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-teal-700 shadow-sm"
                >
                  📋 Review & Acknowledge Clinical Handover
                </button>
              )}
              <button
                onClick={() => setSelectedReferral(null)}
                className="btn-secondary text-xs ml-auto"
              >
                Close
              </button>
            </div>
          </div>
        </div>
      )}

      {/* 5. Hospital Clinical Handover Inspection & Acknowledgement Modal */}
      {viewHandoverCaseId && handoverDetail && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-navy-900/40 p-4 backdrop-blur-sm">
          <div className="card w-full max-w-2xl max-h-[85vh] overflow-y-auto p-6 shadow-xl space-y-4">
            <div className="flex items-center justify-between border-b border-navy-900/10 pb-3">
              <div>
                <div className="flex items-center gap-2">
                  <h3 className="font-display text-lg font-bold text-navy-900">
                    Clinical Handover Brief (v{handoverDetail.version})
                  </h3>
                  <HandoverStatusBadge status={handoverDetail.status} />
                </div>
                <p className="text-xs text-navy-900/60 mt-0.5">
                  Emergency Case #{viewHandoverCaseId} · Created {timeAgo(handoverDetail.created_at)}
                </p>
              </div>
              <button
                onClick={() => {
                  setViewHandoverCaseId(null);
                  setHandoverDetail(null);
                  setHandoverAckRemarks("");
                }}
                className="rounded p-1 text-navy-900/50 hover:bg-navy-900/5"
              >
                ✕
              </button>
            </div>

            {/* Disclaimer */}
            <div className="rounded-lg bg-navy-900/5 p-3 text-xs text-navy-900/80 border border-navy-900/10">
              <strong>Clinical Handover Document:</strong> Grounded non-diagnostic factual record transmitted to attending receiving team.
            </div>

            {/* Structured Handover Data */}
            <div className="space-y-3 text-xs">
              <div className="rounded-lg bg-rose-50 p-3.5 border border-rose-200">
                <h4 className="font-bold text-rose-900 uppercase text-[11px] mb-1">Critical Allergies</h4>
                <ul className="space-y-0.5">
                  {handoverDetail.handover_data?.known_allergies?.map((a: any, idx: number) => (
                    <li key={idx} className="font-semibold text-rose-800">⚠️ {typeof a === "string" ? a : a.fact_value || a.value}</li>
                  ))}
                  {(!handoverDetail.handover_data?.known_allergies || !handoverDetail.handover_data.known_allergies.length) && (
                    <li className="text-navy-900/50">No verified drug allergies on record</li>
                  )}
                </ul>
              </div>

              <div className="rounded-lg bg-navy-900/[0.03] p-3.5 space-y-2">
                <div>
                  <span className="font-bold text-navy-900 uppercase text-[11px] block">Recorded Chronic Conditions</span>
                  <p className="mt-0.5 text-navy-900/80">
                    {handoverDetail.handover_data?.known_conditions?.map((c: any) => typeof c === "string" ? c : c.fact_value || c.value).join(", ") || "None"}
                  </p>
                </div>
                <div>
                  <span className="font-bold text-navy-900 uppercase text-[11px] block">Active Prescriptions</span>
                  <p className="mt-0.5 text-navy-900/80">
                    {handoverDetail.handover_data?.current_medications?.map((m: any) => typeof m === "string" ? m : m.fact_value || m.value).join(", ") || "None"}
                  </p>
                </div>
              </div>

              {handoverDetail.approved_by_name && (
                <div className="rounded bg-teal-50 p-2.5 text-teal-900 border border-teal-200">
                  <span className="font-bold">Attending Doctor Approval:</span> Approved by {handoverDetail.approved_by_name} ({timeAgo(handoverDetail.approved_at)})
                  {handoverDetail.approval_notes && <p className="mt-0.5 italic">"{handoverDetail.approval_notes}"</p>}
                </div>
              )}
            </div>

            {/* Operational Acknowledgement Form */}
            <div className="rounded-lg bg-navy-900/[0.02] p-4 border border-navy-900/10 space-y-3">
              <h4 className="font-bold text-navy-900 text-xs uppercase tracking-wider">
                Hospital Reception Acknowledgement
              </h4>
              <p className="text-xs text-navy-900/60">
                Confirm clinical handover reception by entering operational remarks (e.g. Bed assignment, receiving trauma lead).
              </p>
              <input
                className="input text-xs w-full"
                placeholder="Operational remarks (e.g. Admitted to ICU Bay 2, handover verified)"
                value={handoverAckRemarks}
                onChange={(e) => setHandoverAckRemarks(e.target.value)}
              />
              <div className="flex justify-end gap-2">
                <button
                  onClick={() => {
                    setViewHandoverCaseId(null);
                    setHandoverDetail(null);
                  }}
                  className="btn-secondary text-xs"
                >
                  Close
                </button>
                <button
                  onClick={async () => {
                    setAcknowledging(true);
                    try {
                      await emergencyOrchApi.acknowledgeHandover(
                        viewHandoverCaseId,
                        handoverDetail.id,
                        handoverAckRemarks.trim() || undefined
                      );
                      setViewHandoverCaseId(null);
                      setHandoverDetail(null);
                      setHandoverAckRemarks("");
                      refreshQueue();
                      loadIncomingReferrals();
                      setRegistryMessage(`Handover successfully acknowledged for Case #${viewHandoverCaseId}.`);
                    } catch (err: any) {
                      alert(err.message || "Failed to acknowledge handover");
                    } finally {
                      setAcknowledging(false);
                    }
                  }}
                  disabled={acknowledging}
                  className="btn-primary text-xs"
                >
                  {acknowledging ? "Acknowledging…" : "✓ Confirm Handover Acknowledged"}
                </button>
              </div>
            </div>
          </div>
        </div>
      )}
      {/* Record / Amend Outcome Modal (Prompt 10) */}
      {outcomeModalOpen && selected && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-navy-900/50 p-4 backdrop-blur-sm">
          <div className="card w-full max-w-lg p-6 space-y-4">
            <h3 className="font-display text-base font-bold text-navy-900">
              {selectedOutcome ? "Amend Emergency Outcome Disposition" : "Record Emergency Outcome Disposition"}
            </h3>
            <p className="text-xs text-navy-900/60">
              Distinguishes outpatient discharge, continued inpatient admission, or specialized hospital transfer.
            </p>

            <div className="space-y-3">
              <div>
                <label className="text-xs font-semibold text-navy-900">Disposition</label>
                <select
                  value={hospOutcomeDisposition}
                  onChange={(e) => setHospOutcomeDisposition(e.target.value)}
                  className="input text-xs w-full mt-1"
                >
                  <option value="DISCHARGED">DISCHARGED (Outpatient release from emergency)</option>
                  <option value="ADMITTED">ADMITTED (Inpatient admission to ward/ICU)</option>
                  <option value="TRANSFERRED">TRANSFERRED (Transferred to higher-level institution)</option>
                  <option value="OTHER">OTHER (Clinical documentation)</option>
                </select>
              </div>

              {hospOutcomeDisposition === "ADMITTED" && (
                <div>
                  <label className="text-xs font-semibold text-navy-900">Admitting Department</label>
                  <input
                    type="text"
                    placeholder="e.g. Cardiology Ward, CCU, Surgical ICU"
                    value={hospOutcomeDept}
                    onChange={(e) => setHospOutcomeDept(e.target.value)}
                    className="input text-xs w-full mt-1"
                  />
                </div>
              )}

              {hospOutcomeDisposition === "TRANSFERRED" && (
                <div>
                  <label className="text-xs font-semibold text-navy-900">Receiving Transfer Institution</label>
                  <input
                    type="text"
                    placeholder="e.g. Apex Multi-Specialty Heart Center"
                    value={hospOutcomeFacility}
                    onChange={(e) => setHospOutcomeFacility(e.target.value)}
                    className="input text-xs w-full mt-1"
                  />
                </div>
              )}

              <div>
                <label className="text-xs font-semibold text-navy-900">Clinical & Operational Notes</label>
                <textarea
                  rows={3}
                  placeholder="Clinical condition at release/admission, vital stability, discharge instructions..."
                  value={hospOutcomeNotes}
                  onChange={(e) => setHospOutcomeNotes(e.target.value)}
                  className="input text-xs w-full mt-1"
                  required
                />
              </div>

              {selectedOutcome && (
                <div>
                  <label className="text-xs font-semibold text-navy-900">Amendment Justification</label>
                  <input
                    type="text"
                    placeholder="Reason for modifying outcome disposition..."
                    value={hospAmendmentReason}
                    onChange={(e) => setHospAmendmentReason(e.target.value)}
                    className="input text-xs w-full mt-1"
                  />
                </div>
              )}
            </div>

            <div className="flex justify-end gap-2 pt-2">
              <button
                onClick={() => setOutcomeModalOpen(false)}
                className="btn-secondary text-xs"
              >
                Cancel
              </button>
              <button
                onClick={handleSaveHospOutcome}
                disabled={savingHospOutcome || !hospOutcomeNotes.trim()}
                className="btn-primary text-xs"
              >
                {savingHospOutcome ? "Saving..." : "Confirm Outcome"}
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Upload Discharge Document Modal (Prompt 10) */}
      {uploadDocModalOpen && selected && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-navy-900/50 p-4 backdrop-blur-sm">
          <form onSubmit={handleUploadDischargeDoc} className="card w-full max-w-lg p-6 space-y-4">
            <h3 className="font-display text-base font-bold text-navy-900">
              Upload Official Hospital Discharge Document
            </h3>
            <p className="text-xs text-navy-900/60">
              Upload physical discharge card, summary sheet, or treatment order. Preserves OCR text and creates an evidence-grounded draft summary.
            </p>

            <div className="space-y-3">
              <div>
                <label className="text-xs font-semibold text-navy-900">Document Title</label>
                <input
                  type="text"
                  placeholder="e.g. CCU Discharge Summary & Orders"
                  value={uploadDocTitle}
                  onChange={(e) => setUploadDocTitle(e.target.value)}
                  className="input text-xs w-full mt-1"
                  required
                />
              </div>

              <div>
                <label className="text-xs font-semibold text-navy-900">Document Type</label>
                <select
                  value={uploadDocType}
                  onChange={(e) => setUploadDocType(e.target.value)}
                  className="input text-xs w-full mt-1"
                >
                  <option value="Discharge Summary">Discharge Summary</option>
                  <option value="Discharge Prescription">Discharge Prescription</option>
                  <option value="Clinical Lab Summary">Clinical Lab Summary</option>
                  <option value="Physician Orders">Physician Orders</option>
                </select>
              </div>

              <div>
                <label className="text-xs font-semibold text-navy-900">Select File (PDF, PNG, JPG, TXT)</label>
                <input
                  type="file"
                  accept=".pdf,.png,.jpg,.jpeg,.txt,.tif"
                  onChange={(e) => setUploadDocFile(e.target.files?.[0] || null)}
                  className="input text-xs w-full mt-1"
                  required
                />
              </div>
            </div>

            <div className="flex justify-end gap-2 pt-2">
              <button
                type="button"
                onClick={() => setUploadDocModalOpen(false)}
                className="btn-secondary text-xs"
              >
                Cancel
              </button>
              <button
                type="submit"
                disabled={uploadingDoc || !uploadDocFile}
                className="btn-primary text-xs"
              >
                {uploadingDoc ? "Processing OCR..." : "Upload & Run OCR Synthesis"}
              </button>
            </div>
          </form>
        </div>
      )}

      {/* --- TAB 7: STAFF & ACCESS MANAGEMENT (Prompt 05) --- */}
      {activeTab === "staff" && hasPerm("HOSPITAL_STAFF_MANAGE") && (
        <div className="space-y-6">
          {issuedTokenHint && (
            <div className="rounded-lg border border-teal-300 bg-teal-50 p-4 text-xs text-teal-950 font-mono break-all">
              <p className="font-sans font-semibold mb-1">✓ Staff Invitation Issued (Share Privately Once):</p>
              {issuedTokenHint}
            </div>
          )}

          <div className="grid gap-6 lg:grid-cols-2">
            <form onSubmit={handleInviteStaff} className="card p-5 space-y-3">
              <h2 className="font-display text-base font-semibold text-navy-900">Invite Hospital Staff Member</h2>
              <div className="grid gap-3 sm:grid-cols-2">
                <div>
                  <label className="label">Full Name *</label>
                  <input className="input text-xs" required value={inviteForm.invited_full_name} onChange={(e) => setInviteForm((f) => ({ ...f, invited_full_name: e.target.value }))} />
                </div>
                <div>
                  <label className="label">Email *</label>
                  <input className="input text-xs" type="email" required value={inviteForm.email} onChange={(e) => setInviteForm((f) => ({ ...f, email: e.target.value }))} />
                </div>
              </div>
              <div>
                <label className="label">Institutional Sub-Role *</label>
                <select className="input text-xs" value={inviteForm.staff_role} onChange={(e) => setInviteForm((f) => ({ ...f, staff_role: e.target.value }))}>
                  <option value="HOSPITAL_ADMIN">HOSPITAL_ADMIN (Org, Depts, Staff)</option>
                  <option value="EMERGENCY_COORDINATOR">EMERGENCY_COORDINATOR (Referrals & Dispatch)</option>
                  <option value="RESOURCE_MANAGER">RESOURCE_MANAGER (Attestation & Holds)</option>
                  <option value="RECEPTIONIST">RECEPTIONIST (Queue & Arrivals)</option>
                  <option value="DOCTOR">DOCTOR (Requires Credential Verification)</option>
                </select>
              </div>
              {inviteForm.staff_role === "DOCTOR" && (
                <div className="grid gap-3 sm:grid-cols-2">
                  <div>
                    <label className="label">Specialty</label>
                    <input className="input text-xs" placeholder="e.g. Emergency Medicine" value={inviteForm.specialty} onChange={(e) => setInviteForm((f) => ({ ...f, specialty: e.target.value }))} />
                  </div>
                  <div>
                    <label className="label">Qualification</label>
                    <input className="input text-xs" placeholder="e.g. MD" value={inviteForm.qualification} onChange={(e) => setInviteForm((f) => ({ ...f, qualification: e.target.value }))} />
                  </div>
                </div>
              )}
              <button type="submit" disabled={invitingStaff} className="btn-primary text-xs">
                {invitingStaff ? "Issuing Token…" : "Issue Single-Use Staff Invitation"}
              </button>
            </form>

            <div className="card p-5 space-y-3">
              <h2 className="font-display text-base font-semibold text-navy-900">Pending & Past Invitations</h2>
              {staffInvites.length === 0 && <p className="text-xs text-navy-900/50">No invitations issued yet.</p>}
              <div className="space-y-2 max-h-72 overflow-y-auto">
                {staffInvites.map((inv) => (
                  <div key={inv.id} className="rounded border border-navy-900/10 p-2.5 text-xs flex items-center justify-between gap-2">
                    <div>
                      <p className="font-semibold text-navy-900">{inv.invited_full_name} ({inv.email})</p>
                      <p className="text-navy-900/60">{inv.staff_role} · Status: {inv.status}</p>
                    </div>
                    {inv.status === "PENDING" && (
                      <button
                        type="button"
                        onClick={async () => { await hospitalStaffApi.revokeInvitation(inv.id); loadStaffDirectory(); }}
                        className="rounded bg-rose-100 px-2 py-1 text-[11px] font-semibold text-rose-800"
                      >
                        Revoke
                      </button>
                    )}
                  </div>
                ))}
              </div>
            </div>
          </div>

          <div className="card p-5 space-y-3">
            <h2 className="font-display text-base font-semibold text-navy-900">Active & Historical Staff Directory</h2>
            <div className="space-y-2">
              {staffMembers.map((m) => (
                <div key={m.id} className="rounded border border-navy-900/10 p-3 text-xs flex flex-wrap items-center justify-between gap-3">
                  <div>
                    <p className="font-semibold text-navy-900">{m.full_name} ({m.email})</p>
                    <p className="text-navy-900/60">
                      Role: <span className="font-semibold">{m.staff_role}</span> · Status: <span className="font-semibold">{m.membership_status}</span>
                    </p>
                  </div>
                  <div className="flex flex-wrap items-center gap-2">
                    {m.membership_status === "ACTIVE" && (
                      <>
                        <select
                          className="input text-[11px] py-1"
                          value={m.staff_role}
                          onChange={async (e) => {
                            try {
                              await hospitalStaffApi.updateRole(m.id, e.target.value);
                              loadStaffDirectory();
                            } catch (err: unknown) {
                              alert(err instanceof Error ? err.message : "Failed to update role");
                            }
                          }}
                        >
                          <option value="HOSPITAL_ADMIN">HOSPITAL_ADMIN</option>
                          <option value="EMERGENCY_COORDINATOR">EMERGENCY_COORDINATOR</option>
                          <option value="RESOURCE_MANAGER">RESOURCE_MANAGER</option>
                          <option value="RECEPTIONIST">RECEPTIONIST</option>
                          <option value="DOCTOR">DOCTOR</option>
                        </select>
                        <button
                          type="button"
                          onClick={async () => {
                            try {
                              await hospitalStaffApi.suspendMember(m.id, "Suspended by Hospital Admin");
                              loadStaffDirectory();
                            } catch (err: unknown) {
                              alert(err instanceof Error ? err.message : "Cannot suspend member");
                            }
                          }}
                          className="rounded bg-amber-100 px-2.5 py-1 text-[11px] font-semibold text-amber-900"
                        >
                          Suspend
                        </button>
                        <button
                          type="button"
                          onClick={async () => {
                            try {
                              await hospitalStaffApi.revokeMember(m.id, "Revoked by Hospital Admin");
                              loadStaffDirectory();
                            } catch (err: unknown) {
                              alert(err instanceof Error ? err.message : "Cannot revoke member");
                            }
                          }}
                          className="rounded bg-rose-100 px-2.5 py-1 text-[11px] font-semibold text-rose-900"
                        >
                          Revoke
                        </button>
                      </>
                    )}
                    {m.membership_status === "SUSPENDED" && (
                      <button
                        type="button"
                        onClick={async () => { await hospitalStaffApi.restoreMember(m.id); loadStaffDirectory(); }}
                        className="btn-primary text-[11px] py-1"
                      >
                        Restore
                      </button>
                    )}
                  </div>
                </div>
              ))}
            </div>
          </div>

          {staffAudit.length > 0 && (
            <div className="card p-5 space-y-2">
              <h3 className="font-display text-sm font-semibold text-navy-900">Institutional Access & Verification Audit</h3>
              <div className="space-y-1.5 max-h-56 overflow-y-auto text-xs">
                {staffAudit.map((ev) => (
                  <div key={ev.id} className="flex justify-between border-b border-navy-900/5 pb-1">
                    <span><strong>{ev.event_type}</strong> {ev.notes ? `— ${ev.notes}` : ""}</span>
                    <span className="font-mono text-navy-900/50">{ev.previous_status || "—"} → {ev.new_status || "—"}</span>
                  </div>
                ))}
              </div>
            </div>
          )}
        </div>
      )}

      {/* Scoped AI Pre-Arrival Medical Brief (A-H) & Incoming Journey Map Modals */}
      {(aiPrearrivalPacket || aiPrearrivalError) && (
        <HospitalMedicalBriefModal
          packet={aiPrearrivalPacket}
          sharedPacket={aiPrearrivalSharedPacket}
          error={aiPrearrivalError}
          onClose={() => {
            setAiPrearrivalPacket(null);
            setAiPrearrivalSharedPacket(null);
            setAiPrearrivalError(null);
          }}
        />
      )}

    </div>
  );
}
