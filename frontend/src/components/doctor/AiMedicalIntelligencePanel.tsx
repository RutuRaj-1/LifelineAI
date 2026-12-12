import { useCallback, useEffect, useMemo, useState } from "react";
import {
  aiIntelApi,
  ApiError,
  DoctorAiWorkspaceResponse,
  EvidenceInspectionResponse,
  EvidenceSourceRef,
  EvidenceStatement,
} from "../../lib/api";
import AgentExecutionTracePanel from "../AgentExecutionTracePanel";

export type AiPanelSection =
  | "quick"
  | "detailed"
  | "timeline"
  | "medications"
  | "investigations"
  | "documents"
  | "agents";

interface Props {
  caseId: number;
  onOpenHandoverTab?: () => void;
  initialSection?: AiPanelSection;
  onWorkspaceLoaded?: (ws: DoctorAiWorkspaceResponse) => void;
}

function VerificationTag({ category }: { category: string }) {
  const cls =
    category === "CLINICIAN_VERIFIED" || category === "VERIFIED"
      ? "bg-teal-100 text-teal-900 border-teal-300"
      : category === "OCR_EXTRACTED_UNVERIFIED"
      ? "bg-indigo-50 text-indigo-800 border-indigo-200"
      : category === "AI_SYNTHESIZED_DRAFT"
      ? "bg-amber-50 text-amber-800 border-amber-200"
      : category === "CONFLICTING" || category === "SUSPECTED"
      ? "bg-rose-50 text-rose-800 border-rose-200"
      : "bg-slate-100 text-slate-700 border-slate-200";
  return (
    <span className={`inline-block rounded border px-1.5 py-0.5 text-[10px] font-bold uppercase ${cls}`}>
      {category.replace(/_/g, " ")}
    </span>
  );
}

function StatementList({
  title,
  emptyText,
  items,
  refMap,
  onInspectRef,
}: {
  title: string;
  emptyText: string;
  items: EvidenceStatement[];
  refMap: Record<string, EvidenceSourceRef>;
  onInspectRef: (ref: EvidenceSourceRef) => void;
}) {
  return (
    <div className="card p-4 space-y-2.5 text-xs">
      <div className="flex items-center justify-between border-b border-navy-900/10 pb-2">
        <h4 className="font-display text-sm font-bold text-navy-900">{title}</h4>
        <span className="text-[11px] text-navy-900/50">{items.length} item(s)</span>
      </div>
      {items.length === 0 ? (
        <p className="italic text-navy-900/50">{emptyText}</p>
      ) : (
        <div className="space-y-2.5">
          {items.map((st, idx) => (
            <div key={idx} className="rounded border border-navy-900/10 bg-navy-900/[0.015] p-2.5 space-y-1.5">
              <div className="flex flex-wrap items-center justify-between gap-1.5">
                <div className="flex flex-wrap items-center gap-1.5">
                  <VerificationTag category={st.evidence_category} />
                  <VerificationTag category={st.evidence_status} />
                </div>
                {st.source_date && <span className="text-[10px] text-navy-900/50">{st.source_date}</span>}
              </div>
              <p className="text-navy-900 font-medium leading-relaxed">{st.statement}</p>
              {st.source_ref_ids && st.source_ref_ids.length > 0 && (
                <div className="flex flex-wrap gap-1.5 pt-0.5">
                  {st.source_ref_ids.map((refId) => {
                    const ref = refMap[refId];
                    if (!ref) return null;
                    return (
                      <button
                        key={refId}
                        type="button"
                        onClick={() => onInspectRef(ref)}
                        className="rounded border border-teal-300 bg-teal-50/70 px-2 py-0.5 text-[10px] font-semibold text-teal-900 hover:bg-teal-100"
                      >
                        🔍 {ref.source_ref_id}
                        {ref.page_number ? ` p.${ref.page_number}` : ""}
                        {ref.title ? ` — ${ref.title.slice(0, 28)}` : ""}
                      </button>
                    );
                  })}
                </div>
              )}
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

async function openAuthenticatedReport(downloadPath: string, filename?: string) {
  const t = localStorage.getItem("ll_token");
  const res = await fetch(downloadPath, {
    headers: t ? { Authorization: `Bearer ${t}` } : {},
  });
  if (!res.ok) {
    throw new Error(`Could not load document (${res.status})`);
  }
  const blob = await res.blob();
  const url = URL.createObjectURL(blob);
  const w = window.open(url, "_blank", "noopener,noreferrer");
  if (!w) {
    const a = document.createElement("a");
    a.href = url;
    a.download = filename || "medical_report.pdf";
    a.click();
  }
  setTimeout(() => URL.revokeObjectURL(url), 60000);
}

export default function AiMedicalIntelligencePanel({
  caseId,
  onOpenHandoverTab,
  initialSection = "quick",
  onWorkspaceLoaded,
}: Props) {
  const [workspace, setWorkspace] = useState<DoctorAiWorkspaceResponse | null>(null);
  const [section, setSection] = useState<AiPanelSection>(initialSection);
  const [loading, setLoading] = useState(true);
  const [generating, setGenerating] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [inspected, setInspected] = useState<EvidenceInspectionResponse | null>(null);
  const [inspectError, setInspectError] = useState<string | null>(null);

  useEffect(() => {
    setSection(initialSection);
  }, [initialSection]);

  const loadWorkspace = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const data = await aiIntelApi.getDoctorAiWorkspace(caseId);
      setWorkspace(data);
      onWorkspaceLoaded?.(data);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not load AI medical intelligence workspace");
    } finally {
      setLoading(false);
    }
  }, [caseId, onWorkspaceLoaded]);

  useEffect(() => {
    loadWorkspace();
  }, [loadWorkspace]);

  const draft = workspace?.ai_context.current_draft;
  const latestTask = workspace?.ai_context.latest_task;
  const content = draft?.structured_content;
  const detailed = content?.hospital_detailed_summary;
  const priority = workspace?.doctor_priority_groups;

  const refMap = useMemo(() => {
    const out: Record<string, EvidenceSourceRef> = {};
    for (const r of content?.section_f_evidence_references || draft?.evidence_references || []) {
      out[r.source_ref_id] = r;
    }
    return out;
  }, [content, draft]);

  async function handleGenerateContext() {
    setGenerating(true);
    setError(null);
    try {
      await aiIntelApi.generateContext({
        emergency_case_id: caseId,
        operation_type: "DOCTOR_REVIEW",
        purpose: "Doctor evidence-grounded clinical context synthesis",
        run_async: false,
      });
      await loadWorkspace();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to synthesize AI clinical context");
    } finally {
      setGenerating(false);
    }
  }

  async function handleInspectRef(ref: EvidenceSourceRef) {
    setInspectError(null);
    try {
      const detail = await aiIntelApi.inspectEvidence(caseId, ref.source_type, ref.source_id);
      setInspected(detail);
    } catch (err) {
      setInspectError(err instanceof ApiError ? err.message : "Failed to inspect source evidence");
    }
  }

  if (loading && !workspace) {
    return <div className="card p-6 text-center text-xs text-navy-900/50">Loading AI Medical Intelligence Workspace…</div>;
  }

  const incident = content?.section_a_current_emergency;
  const activeMeds = detailed?.F_medication_information?.active || [];
  const stoppedMeds = detailed?.F_medication_information?.historical_or_stopped || [];
  const prnMeds = detailed?.F_medication_information?.prn || [];
  const medAndAllergies = [
    ...(content?.section_d_medications_and_allergies?.allergies || []),
    ...(content?.section_d_medications_and_allergies?.medications || []),
    ...(content?.section_d_medications_and_allergies?.reconciled_medications || []),
  ];

  const sectionButtons: { id: AiPanelSection; label: string }[] = [
    { id: "quick", label: "Quick Medical Brief" },
    { id: "detailed", label: "Detailed Case Analysis (A–K)" },
    { id: "timeline", label: `Medical Timeline (${workspace?.timeline_events?.length || 0})` },
    { id: "medications", label: `Medications & Reactions (${workspace?.medications?.length || medAndAllergies.length})` },
    { id: "investigations", label: `Investigations (${detailed?.H_relevant_investigation_findings?.length || 0})` },
    { id: "documents", label: `Source Documents (${workspace?.reports?.length || 0})` },
    { id: "agents", label: "AI Agent Activity (6 Agents)" },
  ];

  return (
    <div className="space-y-4">
      {/* Header & Generation Mode / Version Provenance */}
      <div className="card p-4 space-y-3 text-xs">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <div className="flex flex-wrap items-center gap-2">
              <h3 className="font-display text-base font-bold text-navy-900">
                Clinical Intelligence & Evidence Workspace
              </h3>
              {workspace?.generation_status && (
                <span className="pill bg-navy-900/5 text-navy-900 text-[10px] font-bold">
                  {workspace.generation_status.replace(/_/g, " ")}
                </span>
              )}
              {draft && (
                <span className="pill bg-teal-100 text-teal-900 text-[10px] font-bold">
                  Draft v{draft.version} · {draft.generation_mode}
                </span>
              )}
              {draft?.validation_status && (
                <span
                  className={`pill text-[10px] font-bold ${
                    draft.validation_status === "VALID"
                      ? "bg-emerald-100 text-emerald-800"
                      : "bg-amber-100 text-amber-800"
                  }`}
                >
                  {draft.validation_status}
                </span>
              )}
            </div>
            <p className="text-[11px] text-navy-900/60 mt-0.5">
              Task Status: <strong>{latestTask?.task_status || "NOT_RUN"}</strong>
              {content?.generation_metadata?.model ? ` · Model: ${String(content.generation_metadata.model)}` : ""}
              {workspace?.encounter
                ? ` · Encounter ${workspace.encounter.encounter_reference}${
                    workspace.encounter.bed_code ? ` · Bed ${workspace.encounter.bed_code}` : ""
                  }`
                : ""}
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              onClick={handleGenerateContext}
              disabled={generating}
              className="btn-primary text-xs"
            >
              {generating ? "Synthesizing Context…" : draft ? "🔄 Refresh Doctor AI Brief" : "⚡ Generate Evidence Context"}
            </button>
            {onOpenHandoverTab && (
              <button type="button" onClick={onOpenHandoverTab} className="btn-secondary text-xs">
                Open Handover Sign-Off →
              </button>
            )}
          </div>
        </div>

        {/* Non-Diagnostic Disclaimer */}
        <div className="rounded border border-amber-300 bg-amber-50 p-2.5 text-[11px] text-amber-950 font-medium">
          ⚠️ {content?.disclaimer || "AI-assisted information synthesis for clinical situational awareness only. Not a diagnosis, prescription, severity score, or clinical directive."}
        </div>

        {/* Section Sub-Navigation */}
        <div className="flex flex-wrap gap-1.5 border-t border-navy-900/10 pt-2.5">
          {sectionButtons.map((b) => (
            <button
              key={b.id}
              type="button"
              onClick={() => setSection(b.id)}
              className={`rounded-md px-2.5 py-1 text-[11px] font-semibold transition ${
                section === b.id
                  ? "bg-navy-900 text-white shadow-sm"
                  : "bg-navy-900/5 text-navy-900/75 hover:bg-navy-900/10"
              }`}
            >
              {b.label}
            </button>
          ))}
        </div>

        {error && <p className="text-coral-700 font-semibold">{error}</p>}
        {inspectError && <p className="text-coral-700 font-semibold">{inspectError}</p>}
      </div>

      {/* SECTION: QUICK MEDICAL BRIEF */}
      {section === "quick" && (
        <div className="space-y-4">
          {/* Missing / Conflicting Warnings */}
          {(content?.section_e_missing_and_conflicting || []).length > 0 && (
            <div className="rounded-lg border border-rose-200 bg-rose-50/70 p-4 space-y-1.5 text-xs">
              <h4 className="font-display text-sm font-bold text-rose-900">
                Missing or Conflicting Information Flags
              </h4>
              {(content?.section_e_missing_and_conflicting || []).map((item, idx) => (
                <p key={idx} className="text-rose-900">
                  • <strong>[{item.category}]</strong> {item.detail}
                </p>
              ))}
            </div>
          )}

          {/* Top Priority Summary Card: Immediate Handover */}
          <div className="card p-4 space-y-3 text-xs border-l-4 border-l-teal-600">
            <div className="flex items-center justify-between border-b border-navy-900/10 pb-2">
              <h4 className="font-display text-sm font-bold text-navy-900">
                1. Immediate Handover Priority Brief
              </h4>
              <span className="text-[11px] text-navy-900/55">
                Separated from historical &amp; unverified records
              </span>
            </div>
            <div className="grid gap-3 sm:grid-cols-2">
              <div className="rounded bg-navy-900/[0.02] p-3 border border-navy-900/10 space-y-1">
                <p className="text-[10px] font-bold uppercase text-navy-900/60">Current Emergency Presentation</p>
                <p className="font-semibold text-navy-900">
                  {incident?.emergency_type || "—"} · {incident?.initial_symptoms || "No initial narrative recorded"}
                </p>
                {(incident?.incident_updates || []).slice(0, 3).map((u, idx) => (
                  <p key={idx} className="text-[11px] text-navy-900/80">
                    • [{u.reporter_type}] {u.statement}
                  </p>
                ))}
              </div>
              <div className="rounded bg-rose-50/50 p-3 border border-rose-200 space-y-1.5">
                <p className="text-[10px] font-bold uppercase text-rose-900">Critical Allergies &amp; Risk Alerts</p>
                {(priority?.immediate_handover?.critical_allergies || content?.section_d_medications_and_allergies?.allergies || []).length > 0 ? (
                  (priority?.immediate_handover?.critical_allergies || content?.section_d_medications_and_allergies?.allergies || []).map((a, idx) => (
                    <p key={idx} className="font-semibold text-rose-900">
                      ⚠️ {a.statement}
                    </p>
                  ))
                ) : (
                  <p className="italic text-navy-900/50">No allergy clinical facts confirmed yet (absence ≠ no allergy).</p>
                )}
              </div>
            </div>

            {workspace && (
              <div className="grid gap-3 sm:grid-cols-2">
                <div className="rounded border border-navy-900/10 p-3 space-y-1">
                  <p className="text-[10px] font-bold uppercase text-navy-900/60">
                    Active Medications ({activeMeds.length || workspace.medications.filter((m) => m.is_currently_active).length})
                  </p>
                  {activeMeds.length > 0 ? (
                    activeMeds.map((m, idx) => <p key={idx}>• {m.statement}</p>)
                  ) : workspace.medications.filter((m) => m.is_currently_active).length > 0 ? (
                    workspace.medications
                      .filter((m) => m.is_currently_active)
                      .map((m) => (
                        <p key={m.id}>
                          • <strong>{m.medication_name}</strong> {m.dosage || ""} {m.frequency ? `(${m.frequency})` : ""}
                        </p>
                      ))
                  ) : (
                    <p className="italic text-navy-900/50">No active medications recorded.</p>
                  )}
                </div>
                <div className="rounded border border-navy-900/10 p-3 space-y-1">
                  <p className="text-[10px] font-bold uppercase text-navy-900/60">
                    Bedside Assessments ({workspace.clinician_assessments.length}) &amp; Significant Events
                  </p>
                  {workspace.clinician_assessments.slice(0, 2).map((a) => (
                    <p key={a.id}>
                      • <strong>v{a.version} ({a.assessment_status}):</strong>{" "}
                      {a.clinician_findings || a.examination_observations || a.assessment_notes || "Recorded"}
                    </p>
                  ))}
                  {(priority?.immediate_handover?.significant_events || []).slice(0, 3).map((ev, idx) => (
                    <p key={idx}>• {ev.statement}</p>
                  ))}
                  {!workspace.clinician_assessments.length && !(priority?.immediate_handover?.significant_events || []).length && (
                    <p className="italic text-navy-900/50">Awaiting bedside assessment notes.</p>
                  )}
                </div>
              </div>
            )}
          </div>

          {content && (
            <div className="grid gap-4 lg:grid-cols-2">
              <StatementList
                title="2. Significant Historical Context & Prior Episodes"
                emptyText="No longitudinal history or prior emergency episodes recorded."
                items={[
                  ...(priority?.significant_historical?.medical_history || content.section_c_longitudinal_history || []),
                  ...(content.section_b_previous_emergencies || []),
                ]}
                refMap={refMap}
                onInspectRef={handleInspectRef}
              />
              <StatementList
                title="3. Investigations & Functional Requirements"
                emptyText="No explicit investigation or functional care notes recorded."
                items={[
                  ...(priority?.significant_historical?.investigation_findings || []),
                  ...(priority?.significant_historical?.functional_care_requirements || []),
                ]}
                refMap={refMap}
                onInspectRef={handleInspectRef}
              />
            </div>
          )}
        </div>
      )}

      {/* SECTION: DETAILED CASE ANALYSIS (A–K) */}
      {section === "detailed" && (
        <div className="space-y-4 text-xs">
          {detailed ? (
            <>
              <div className="card p-4 space-y-2">
                <h4 className="font-display text-sm font-bold text-navy-900">A. Patient Profile Overview</h4>
                <p className="text-navy-900/85 leading-relaxed">{detailed.A_patient_profile_overview}</p>
              </div>
              <div className="card p-4 space-y-2">
                <h4 className="font-display text-sm font-bold text-navy-900">B. Current Reported Incident (Separated from History)</h4>
                <p className="text-navy-900">
                  <strong>Emergency Type:</strong> {String(detailed.B_current_reported_incident?.emergency_type || "—")} ·{" "}
                  <strong>Symptoms:</strong> {String(detailed.B_current_reported_incident?.reported_symptoms || "None recorded")}
                </p>
                {!!detailed.B_current_reported_incident?.historical_separation_note && (
                  <p className="text-[11px] italic text-navy-900/60">
                    {String(detailed.B_current_reported_incident.historical_separation_note)}
                  </p>
                )}
              </div>
              <div className="grid gap-4 lg:grid-cols-2">
                <StatementList
                  title="C. Detailed Documented Medical History"
                  emptyText="No longitudinal history items recorded."
                  items={detailed.C_detailed_documented_medical_history || []}
                  refMap={refMap}
                  onInspectRef={handleInspectRef}
                />
                <StatementList
                  title="D. Significant Medical Events"
                  emptyText="No significant hospital or clinical events recorded."
                  items={detailed.D_significant_medical_events || []}
                  refMap={refMap}
                  onInspectRef={handleInspectRef}
                />
                <StatementList
                  title="E. Reported Allergies & Reactions"
                  emptyText="No allergies documented in current evidence."
                  items={detailed.E_reported_allergies_and_reactions || []}
                  refMap={refMap}
                  onInspectRef={handleInspectRef}
                />
                <StatementList
                  title="G. Functional & Care Requirements"
                  emptyText="No functional or mobility assistance flags documented."
                  items={detailed.G_functional_and_care_requirements || []}
                  refMap={refMap}
                  onInspectRef={handleInspectRef}
                />
                <StatementList
                  title="H. Relevant Investigation Findings"
                  emptyText="No structured investigation or lab findings extracted."
                  items={detailed.H_relevant_investigation_findings || []}
                  refMap={refMap}
                  onInspectRef={handleInspectRef}
                />
                <StatementList
                  title="I. Previous Approved Outcomes"
                  emptyText="No previous emergency outcomes recorded."
                  items={detailed.I_previous_approved_outcomes || []}
                  refMap={refMap}
                  onInspectRef={handleInspectRef}
                />
              </div>
            </>
          ) : (
            <div className="card p-6 text-center text-navy-900/60">
              Click <strong>Refresh Doctor AI Brief</strong> above to synthesize the complete Sections A–K Detailed Clinical Analysis for this encounter.
            </div>
          )}
        </div>
      )}

      {/* SECTION: MEDICAL TIMELINE */}
      {section === "timeline" && (
        <div className="card p-4 space-y-3 text-xs">
          <h4 className="font-display text-sm font-bold text-navy-900">
            Longitudinal Medical Timeline ({workspace?.timeline_events?.length || 0} chronological events)
          </h4>
          {workspace?.timeline_events && workspace.timeline_events.length > 0 ? (
            <div className="space-y-2 border-l-2 border-teal-200 pl-3">
              {workspace.timeline_events.map((ev) => (
                <div key={ev.id} className="rounded border border-navy-900/10 bg-navy-900/[0.015] p-2.5 space-y-1">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <span className="font-bold text-navy-900">
                      {ev.event_start_date || "Date unknown"} · {ev.title}
                    </span>
                    <div className="flex items-center gap-1.5">
                      <VerificationTag category={ev.clinical_status || "DOCUMENTED"} />
                      {ev.review_status && <VerificationTag category={ev.review_status} />}
                    </div>
                  </div>
                  <p className="text-navy-900/80">{ev.source_excerpt}</p>
                </div>
              ))}
            </div>
          ) : (
            <p className="italic text-navy-900/50">No longitudinal timeline events available for this patient.</p>
          )}
        </div>
      )}

      {/* SECTION: MEDICATIONS & REACTIONS */}
      {section === "medications" && (
        <div className="space-y-4 text-xs">
          <StatementList
            title="Allergies & Adverse Reactions"
            emptyText="No allergies documented (absence does not confirm no allergy)."
            items={detailed?.E_reported_allergies_and_reactions || content?.section_d_medications_and_allergies?.allergies || []}
            refMap={refMap}
            onInspectRef={handleInspectRef}
          />
          <div className="grid gap-4 lg:grid-cols-3">
            <StatementList
              title="Active Regular Medications"
              emptyText="No active regular medications listed."
              items={activeMeds}
              refMap={refMap}
              onInspectRef={handleInspectRef}
            />
            <StatementList
              title="PRN / As-Needed Medications"
              emptyText="No PRN medications listed."
              items={prnMeds}
              refMap={refMap}
              onInspectRef={handleInspectRef}
            />
            <StatementList
              title="Stopped / Historical Medications"
              emptyText="No discontinued or historical medications recorded."
              items={stoppedMeds}
              refMap={refMap}
              onInspectRef={handleInspectRef}
            />
          </div>
        </div>
      )}

      {/* SECTION: INVESTIGATIONS */}
      {section === "investigations" && (
        <StatementList
          title="Documented Investigations, Labs & Vital Findings"
          emptyText="No investigation findings retrieved yet."
          items={detailed?.H_relevant_investigation_findings || []}
          refMap={refMap}
          onInspectRef={handleInspectRef}
        />
      )}

      {/* SECTION: SOURCE DOCUMENTS */}
      {section === "documents" && (
        <div className="space-y-4 text-xs">
          <div className="card p-4 space-y-2.5">
            <h4 className="font-display text-sm font-bold text-navy-900">
              Authorized Source Medical Reports ({workspace?.reports?.length || 0})
            </h4>
            {workspace?.reports && workspace.reports.length > 0 ? (
              <div className="divide-y divide-navy-900/10 rounded border border-navy-900/10">
                {workspace.reports.map((r) => (
                  <div key={r.id} className="p-3 flex flex-wrap items-center justify-between gap-2">
                    <div>
                      <p className="font-semibold text-navy-900">
                        RPT-{r.id} · {r.title}
                      </p>
                      <p className="text-[11px] text-navy-900/55">
                        {r.report_date || "Undated"} · {r.report_type || "REPORT"} ·{" "}
                        {r.extraction_method || "OCR/Text"} · {r.page_count || 1} page(s)
                      </p>
                    </div>
                    <button
                      type="button"
                      onClick={() => openAuthenticatedReport(r.download_path, `${r.title}.pdf`).catch((e) => setError(e.message))}
                      className="btn-secondary text-[11px]"
                    >
                      📄 Open Source PDF
                    </button>
                  </div>
                ))}
              </div>
            ) : (
              <p className="italic text-navy-900/50">No uploaded medical source documents available.</p>
            )}
          </div>

          {(content?.section_f_evidence_references || []).length > 0 && (
            <div className="card p-4 space-y-2">
              <h4 className="font-display text-sm font-bold text-navy-900">
                Grounded Evidence Citations (Inspect Excerpt)
              </h4>
              <div className="flex flex-wrap gap-2">
                {(content?.section_f_evidence_references || []).map((ref) => (
                  <button
                    key={ref.source_ref_id}
                    type="button"
                    onClick={() => handleInspectRef(ref)}
                    className="rounded border border-navy-900/15 bg-white px-2.5 py-1 text-[11px] font-semibold text-navy-900 hover:border-teal-500 hover:bg-teal-50/40"
                  >
                    🔍 {ref.source_ref_id} · {ref.title}
                    {ref.page_number ? ` (p.${ref.page_number})` : ""}
                  </button>
                ))}
              </div>
            </div>
          )}
        </div>
      )}

      {/* SECTION: SIX-AGENT AI ACTIVITY */}
      {section === "agents" && (
        <AgentExecutionTracePanel
          agents={workspace?.six_agent_activity || workspace?.ai_context.six_agent_activity || []}
          latestTask={latestTask}
          generationStatus={workspace?.generation_status}
          defaultExpanded={true}
        />
      )}

      {/* Evidence Source Inspector Modal */}
      {inspected && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-navy-950/60 p-4">
          <div className="card max-h-[85vh] w-full max-w-2xl overflow-y-auto p-5 space-y-3 text-xs">
            <div className="flex items-start justify-between border-b border-navy-900/10 pb-2">
              <div>
                <h3 className="font-display text-base font-bold text-navy-900">{inspected.title}</h3>
                <p className="text-[11px] text-navy-900/55">
                  {inspected.source_type} #{inspected.source_id}
                  {inspected.date ? ` · ${inspected.date}` : ""}
                  {inspected.extraction_method ? ` · ${inspected.extraction_method}` : ""}
                  {inspected.page_count ? ` · ${inspected.page_count} page(s)` : ""}
                </p>
              </div>
              <button type="button" onClick={() => setInspected(null)} className="btn-secondary text-xs">✕ Close</button>
            </div>
            {inspected.verification_category && <VerificationTag category={inspected.verification_category} />}
            <div className="rounded bg-navy-900/5 p-3 font-mono whitespace-pre-wrap leading-relaxed max-h-80 overflow-y-auto text-navy-900">
              {inspected.content || "No text content available."}
            </div>
            <div className="flex justify-between items-center pt-1">
              {inspected.download_path ? (
                <button
                  type="button"
                  onClick={() => openAuthenticatedReport(inspected.download_path!, `${inspected.title}.pdf`).catch((e) => setInspectError(e.message))}
                  className="text-teal-700 font-semibold hover:underline"
                >
                  Open Original Document ↗
                </button>
              ) : <span />}
              <button type="button" onClick={() => setInspected(null)} className="btn-primary text-xs">Close</button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
