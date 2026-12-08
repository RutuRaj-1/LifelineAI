import { useCallback, useEffect, useMemo, useState } from "react";
import {
  aiIntelApi,
  ApiError,
  DoctorAiWorkspaceResponse,
  EvidenceInspectionResponse,
  EvidenceSourceRef,
  EvidenceStatement,
} from "../../lib/api";

interface Props {
  caseId: number;
  onOpenHandoverTab?: () => void;
}

function VerificationTag({ category }: { category: string }) {
  const cls =
    category === "CLINICIAN_VERIFIED" || category === "VERIFIED"
      ? "bg-teal-100 text-teal-900 border-teal-300"
      : category === "OCR_EXTRACTED_UNVERIFIED"
      ? "bg-indigo-50 text-indigo-800 border-indigo-200"
      : category === "AI_SYNTHESIZED_DRAFT"
      ? "bg-amber-50 text-amber-800 border-amber-200"
      : category === "CONFLICTING"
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

export default function AiMedicalIntelligencePanel({ caseId, onOpenHandoverTab }: Props) {
  const [workspace, setWorkspace] = useState<DoctorAiWorkspaceResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [generating, setGenerating] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [inspected, setInspected] = useState<EvidenceInspectionResponse | null>(null);
  const [inspectError, setInspectError] = useState<string | null>(null);

  const loadWorkspace = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const data = await aiIntelApi.getDoctorAiWorkspace(caseId);
      setWorkspace(data);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not load AI medical intelligence workspace");
    } finally {
      setLoading(false);
    }
  }, [caseId]);

  useEffect(() => {
    loadWorkspace();
  }, [loadWorkspace]);

  const draft = workspace?.ai_context.current_draft;
  const latestTask = workspace?.ai_context.latest_task;
  const content = draft?.structured_content;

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
  const medAndAllergies = [
    ...(content?.section_d_medications_and_allergies?.allergies || []),
    ...(content?.section_d_medications_and_allergies?.medications || []),
    ...(content?.section_d_medications_and_allergies?.reconciled_medications || []),
  ];

  return (
    <div className="space-y-4">
      {/* Header & Generation Mode / Version Provenance */}
      <div className="card p-4 space-y-3 text-xs">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <div className="flex flex-wrap items-center gap-2">
              <h3 className="font-display text-base font-bold text-navy-900">
                AI Medical Intelligence Workspace (Evidence-Grounded)
              </h3>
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
              {latestTask?.agent_trace?.length
                ? ` · Pipeline: ${latestTask.agent_trace.map((t) => t.agent).join(" → ")}`
                : ""}
            </p>
          </div>
          <button
            type="button"
            onClick={handleGenerateContext}
            disabled={generating}
            className="btn-primary text-xs"
          >
            {generating ? "Synthesizing Context…" : draft ? "🔄 Refresh AI Context Draft" : "⚡ Generate Evidence Context"}
          </button>
        </div>

        {/* Section 10: Prominent Non-Diagnostic Disclaimer */}
        <div className="rounded border border-amber-300 bg-amber-50 p-2.5 text-[11px] text-amber-950 font-medium">
          ⚠️ {content?.disclaimer || "AI-assisted information synthesis for clinical situational awareness only. Not a diagnosis, prescription, severity score, or clinical directive."}
        </div>

        {error && <p className="text-coral-700 font-semibold">{error}</p>}
        {inspectError && <p className="text-coral-700 font-semibold">{inspectError}</p>}
      </div>

      {/* Section 9: Missing or Conflicting Information Flags */}
      {(content?.section_e_missing_and_conflicting || []).length > 0 && (
        <div className="rounded-lg border border-rose-200 bg-rose-50/70 p-4 space-y-1.5 text-xs">
          <h4 className="font-display text-sm font-bold text-rose-900">
            9. Missing or Conflicting Information Flags
          </h4>
          {(content?.section_e_missing_and_conflicting || []).map((item, idx) => (
            <p key={idx} className="text-rose-900">
              • <strong>[{item.category}]</strong> {item.detail}
            </p>
          ))}
        </div>
      )}

      {/* Safety-Critical Allergies & Active Medications Snapshot */}
      {workspace && (
        <div className="card p-4 space-y-2.5 text-xs">
          <h4 className="font-display text-sm font-bold text-navy-900">
            Active Allergies & Prescriptions Snapshot
          </h4>
          <div className="flex flex-wrap gap-2">
            {workspace.active_allergies.length > 0 ? (
              workspace.active_allergies.map((a) => (
                <span key={a.id} className="rounded bg-coral-100 border border-coral-300 px-2 py-0.5 text-[11px] font-bold text-coral-900">
                  ALLERGY: {a.value}
                </span>
              ))
            ) : (
              <span className="text-navy-900/50 italic">No active allergy clinical facts recorded.</span>
            )}
          </div>
          {workspace.medications.length > 0 && (
            <div className="grid gap-1.5 sm:grid-cols-2 pt-1">
              {workspace.medications.slice(0, 8).map((m) => (
                <div key={m.id} className="rounded border border-navy-900/10 px-2.5 py-1.5 flex justify-between items-center">
                  <span>
                    <strong>{m.medication_name}</strong> {m.dosage || ""} {m.frequency ? `(${m.frequency})` : ""}
                  </span>
                  <span className={`text-[10px] font-bold ${m.is_currently_active ? "text-teal-700" : "text-amber-700"}`}>
                    {m.is_currently_active ? "ACTIVE" : "HISTORICAL"}
                  </span>
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      {/* Sections 1, 2, 3, 4, 5: Evidence-Cited Synthesis Panels */}
      {content ? (
        <div className="grid gap-4 lg:grid-cols-2">
          <div className="card p-4 space-y-2.5 text-xs">
            <h4 className="font-display text-sm font-bold text-navy-900">
              1. Current Emergency Incident & Updates
            </h4>
            <p className="text-navy-900">
              <strong>Type:</strong> {incident?.emergency_type || "—"} ·{" "}
              <strong>Initial Symptoms:</strong> {incident?.initial_symptoms || "None recorded"}
            </p>
            {(incident?.incident_updates || []).length === 0 ? (
              <p className="italic text-navy-900/50">No follow-up incident updates recorded yet.</p>
            ) : (
              <div className="space-y-2">
                {(incident?.incident_updates || []).map((u, idx) => (
                  <div key={idx} className="rounded border border-navy-900/10 bg-navy-900/[0.015] p-2 space-y-1">
                    <div className="flex justify-between">
                      <VerificationTag category={u.verification_category || "UNVERIFIED"} />
                      <span className="text-[10px] text-navy-900/50">{u.reporter_type}</span>
                    </div>
                    <p className="text-navy-900">{u.statement}</p>
                    {u.source_ref_id && refMap[u.source_ref_id] && (
                      <button
                        type="button"
                        onClick={() => handleInspectRef(refMap[u.source_ref_id!])}
                        className="rounded border border-teal-300 bg-teal-50 px-2 py-0.5 text-[10px] font-semibold text-teal-900"
                      >
                        🔍 Inspect {u.source_ref_id}
                      </button>
                    )}
                  </div>
                ))}
              </div>
            )}
          </div>

          <StatementList
            title="2. Previous Emergency Episodes"
            emptyText="No prior emergency episodes found for this patient."
            items={content.section_b_previous_emergencies || []}
            refMap={refMap}
            onInspectRef={handleInspectRef}
          />
          <StatementList
            title="3. Documented Longitudinal History & OCR Reports"
            emptyText="No longitudinal records indexed yet."
            items={content.section_c_longitudinal_history || []}
            refMap={refMap}
            onInspectRef={handleInspectRef}
          />
          <StatementList
            title="4. Medications, Allergies & Contraindication Signals"
            emptyText="No medication or allergy context extracted."
            items={medAndAllergies}
            refMap={refMap}
            onInspectRef={handleInspectRef}
          />
        </div>
      ) : (
        <div className="card p-5 text-center text-xs text-navy-900/60">
          No evidence-grounded AI draft generated yet for this case. Click &quot;Generate Evidence Context&quot; above.
        </div>
      )}

      {/* Section 5: Clickable All-Evidence Sources Index */}
      {(content?.section_f_evidence_references || []).length > 0 && (
        <div className="card p-4 space-y-2 text-xs">
          <h4 className="font-display text-sm font-bold text-navy-900">
            5. Grounded Evidence Citations (Click to Inspect Original Record)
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

      {/* Sections 6 & 7: Clinician Assessments & Handover Approval Gate */}
      {workspace && (
        <div className="grid gap-4 lg:grid-cols-2 text-xs">
          <div className="card p-4 space-y-2">
            <h4 className="font-display text-sm font-bold text-navy-900">
              6. Recorded Clinician Assessments ({workspace.clinician_assessments.length})
            </h4>
            {workspace.clinician_assessments.length === 0 ? (
              <p className="italic text-navy-900/50">No clinician encounter assessments recorded yet.</p>
            ) : (
              workspace.clinician_assessments.map((a) => (
                <div key={a.id} className="rounded border border-navy-900/10 p-2.5 space-y-1">
                  <div className="flex justify-between font-semibold">
                    <span>v{a.version} · {a.assessment_status}</span>
                    <span>{a.signed_at ? "Signed" : "Draft"}</span>
                  </div>
                  <p className="text-navy-900/80">{a.clinician_findings || a.examination_observations || a.assessment_notes || "Assessment recorded"}</p>
                </div>
              ))
            )}
          </div>

          <div className="card p-4 space-y-2">
            <div className="flex items-center justify-between">
              <h4 className="font-display text-sm font-bold text-navy-900">
                7 & 10. Draft Handover & Physician Approval Gate
              </h4>
              {onOpenHandoverTab && (
                <button type="button" onClick={onOpenHandoverTab} className="text-teal-700 font-semibold hover:underline">
                  Open Handover Sign-Off →
                </button>
              )}
            </div>
            {workspace.handovers.length === 0 ? (
              <p className="italic text-navy-900/50">No formal ClinicalHandover record drafted yet.</p>
            ) : (
              workspace.handovers.map((h) => (
                <div key={h.id} className="rounded border border-navy-900/10 p-2.5 flex justify-between items-center">
                  <span>Handover v{h.version}</span>
                  <span className={`pill text-[10px] font-bold ${
                    h.status === "APPROVED" ? "bg-teal-100 text-teal-900" :
                    h.status === "REJECTED" ? "bg-rose-100 text-rose-900" : "bg-amber-100 text-amber-900"
                  }`}>
                    {h.status}
                  </span>
                </div>
              ))
            )}
          </div>
        </div>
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
                <a href={inspected.download_path} target="_blank" rel="noreferrer" className="text-teal-700 font-semibold hover:underline">
                  Download Original File ↗
                </a>
              ) : <span />}
              <button type="button" onClick={() => setInspected(null)} className="btn-primary text-xs">Close</button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
