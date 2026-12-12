import { useState } from "react";
import {
  aiIntelApi,
  ApiError,
  CaseAiContextResponse,
  EmergencyWorkspaceResponse,
  EvidenceInspectionResponse,
} from "../../lib/api";

interface Props {
  caseId: number;
  workspace: EmergencyWorkspaceResponse;
  aiCtx: CaseAiContextResponse | null;
  refreshing: boolean;
  refreshWarning?: string | null;
  onRefreshContext: () => void;
}

function resolveStatusBadge(aiCtx: CaseAiContextResponse | null): {
  label: string;
  tone: string;
} {
  const draft = aiCtx?.current_draft;
  const task = aiCtx?.latest_task;
  if (task?.task_status === "QUEUED") {
    return { label: "Queued", tone: "bg-sky-100 text-sky-900" };
  }
  if (task?.task_status === "RUNNING") {
    return { label: "Processing", tone: "bg-sky-100 text-sky-900" };
  }
  const taskStatusStr = String(task?.task_status || "");
  if (draft) {
    if (draft.validation_status && draft.validation_status !== "VALID") {
      return { label: "Validation Failed", tone: "bg-rose-100 text-rose-900" };
    }
    if (draft.generation_mode === "DETERMINISTIC_FALLBACK") {
      return { label: "Deterministic Fallback", tone: "bg-amber-100 text-amber-900" };
    }
    if (taskStatusStr === "PARTIAL") {
      return { label: "Partial", tone: "bg-amber-100 text-amber-900" };
    }
    if (taskStatusStr === "FAILED") {
      return { label: "Stale (Last Valid Brief Preserved)", tone: "bg-amber-100 text-amber-900" };
    }
    return { label: "Ready", tone: "bg-emerald-100 text-emerald-900" };
  }
  if (taskStatusStr === "FAILED") {
    return { label: "Failed", tone: "bg-rose-100 text-rose-900" };
  }
  if (taskStatusStr === "SUPERSEDED" || taskStatusStr === "CANCELLED") {
    return { label: "Stale", tone: "bg-amber-100 text-amber-900" };
  }
  return { label: "Unavailable", tone: "bg-slate-100 text-slate-800" };
}

export default function AiEmergencyMedicalBrief({
  caseId,
  workspace,
  aiCtx,
  refreshing,
  refreshWarning,
  onRefreshContext,
}: Props) {
  const ctx = workspace.patient_context;
  const draft = aiCtx?.current_draft;
  const sc = draft?.structured_content;
  const task = aiCtx?.latest_task;
  const badge = resolveStatusBadge(aiCtx);

  const [inspected, setInspected] = useState<EvidenceInspectionResponse | null>(null);
  const [inspectBusy, setInspectBusy] = useState(false);
  const [inspectError, setInspectError] = useState<string | null>(null);

  async function inspectSource(sourceType: string, sourceId: number) {
    setInspectBusy(true);
    setInspectError(null);
    try {
      const res = await aiIntelApi.inspectEvidence(caseId, sourceType, sourceId);
      setInspected(res);
    } catch (err) {
      setInspectError(err instanceof ApiError ? err.message : "Could not inspect evidence source");
    } finally {
      setInspectBusy(false);
    }
  }

  const allergies = sc?.section_d_medications_and_allergies?.allergies || [];
  const medications = sc?.section_d_medications_and_allergies?.medications || [];
  const reconciled = sc?.section_d_medications_and_allergies?.reconciled_medications || [];
  const history = sc?.section_c_longitudinal_history || [];
  const prevEmergencies = sc?.section_b_previous_emergencies || [];
  const missing = sc?.section_e_missing_and_conflicting || draft?.missing_and_conflicting || [];
  const refs = sc?.section_f_evidence_references || draft?.evidence_references || [];
  const isFallback = draft?.generation_mode === "DETERMINISTIC_FALLBACK";
  const modelName = draft?.generation_mode === "CONFIGURED_LLM" ? "Ollama LLM" : "Deterministic Fallback";

  return (
    <section aria-label="AI Emergency Medical Brief" className="card p-5 sm:p-6 space-y-5 text-sm">
      <div className="flex flex-wrap items-start justify-between gap-3 border-b border-navy-900/10 pb-3">
        <div>
          <div className="flex flex-wrap items-center gap-2">
            <h2 className="section-title">AI Emergency Medical Brief</h2>
            <span className={`pill text-[11px] font-bold ${badge.tone}`}>{badge.label}</span>
            {draft && (
              <span className="pill bg-navy-900/5 text-navy-900 text-[11px] font-semibold">
                v{draft.version} · {refs.length} source{refs.length === 1 ? "" : "s"}
              </span>
            )}
          </div>
          <p className="text-navy-900/65 mt-1">
            Patient: <strong>{ctx.full_name || `Patient #${ctx.patient_id}`}</strong>
            {draft?.created_at ? ` · Generated ${new Date(draft.created_at).toLocaleString()}` : ""}
            {draft ? ` · Mode: ${draft.generation_mode}${isFallback ? "" : ` (${modelName})`}` : ""}
          </p>
        </div>
        <button
          type="button"
          onClick={onRefreshContext}
          disabled={refreshing}
          className="btn-secondary text-xs shrink-0"
        >
          {refreshing ? "Refreshing Brief…" : "Refresh Context"}
        </button>
      </div>

      {refreshWarning && (
        <div className="rounded-lg border border-amber-200 bg-amber-50 p-2.5 text-amber-950">
          {refreshWarning} Showing last validated brief below.
        </div>
      )}

      {!draft ? (
        <div className="rounded-lg border border-dashed border-navy-900/20 p-4 text-navy-900/65">
          {task?.task_status === "QUEUED" || task?.task_status === "RUNNING"
            ? "Emergency context synthesis is currently running. Hospital selection and notification remain immediately available."
            : "No generated emergency brief is available yet. Use Refresh Context or inspect the authorized clinical context above."}
        </div>
      ) : (
        <div className="space-y-4">
          {/* Current Incident Summary */}
          <div className="rounded-lg border border-navy-900/10 bg-slate-50/70 p-3 space-y-1">
            <p className="font-bold text-navy-900 uppercase tracking-wide text-[11px]">Reported Current Emergency</p>
            <p className="medical-prose text-navy-900">
              {sc?.section_a_current_emergency?.initial_symptoms ||
                workspace.emergency_case.symptoms ||
                "No initial symptom description recorded."}
            </p>
            {(sc?.section_a_current_emergency?.incident_updates?.length || 0) > 0 && (
              <ul className="mt-1.5 space-y-0.5 text-navy-900/80">
                {sc?.section_a_current_emergency?.incident_updates?.slice(0, 4).map((inc, idx) => (
                  <li key={idx}>
                    • [{inc.reporter_type || "REPORT"}] {inc.statement}
                  </li>
                ))}
              </ul>
            )}
          </div>

          <div className="grid gap-4 md:grid-cols-2">
            {/* Allergies & Suspected Reactions */}
            <div className="rounded-lg border border-coral-200 bg-coral-50/35 p-3 space-y-1.5">
              <p className="font-bold text-coral-950 uppercase tracking-wide text-[11px]">
                Allergies & Suspected Reactions
              </p>
              {allergies.length > 0 ? (
                <ul className="space-y-1.5">
                  {allergies.map((al, i) => (
                    <li key={i} className="text-navy-900">
                      <span className="font-semibold">{al.statement}</span>
                      <span className="ml-1.5 inline-block rounded bg-coral-100 px-1.5 py-0.5 text-[10px] font-semibold text-coral-900">
                        {al.evidence_category.replaceAll("_", " ")} · {al.source_ref_ids.join(", ")}
                      </span>
                    </li>
                  ))}
                </ul>
              ) : (
                <p className="text-navy-900/60 italic">No documented allergy or drug reaction found in available records.</p>
              )}
            </div>

            {/* Medications */}
            <div className="rounded-lg border border-teal-200 bg-teal-50/35 p-3 space-y-1.5">
              <p className="font-bold text-teal-950 uppercase tracking-wide text-[11px]">
                Documented & Reconciled Medications
              </p>
              {reconciled.length > 0 || medications.length > 0 ? (
                <ul className="space-y-1.5">
                  {reconciled.map((m, i) => (
                    <li key={`rec-${i}`} className="text-navy-900">
                      <span>{m.statement}</span>
                      <span className="ml-1.5 inline-block rounded bg-teal-100 px-1.5 py-0.5 text-[10px] font-semibold text-teal-900">
                        RECONCILED · {m.source_ref_ids.join(", ")}
                      </span>
                    </li>
                  ))}
                  {medications.map((m, i) => (
                    <li key={`med-${i}`} className="text-navy-900">
                      <span>{m.statement}</span>
                      <span className="ml-1.5 inline-block rounded bg-navy-900/5 px-1.5 py-0.5 text-[10px] font-semibold text-navy-900/75">
                        {m.source_ref_ids.join(", ")}
                      </span>
                    </li>
                  ))}
                </ul>
              ) : (
                <p className="text-navy-900/60 italic">No active or recent medications documented.</p>
              )}
            </div>
          </div>

          {/* Documented Conditions, Care Limitations & Historical Events */}
          <div className="rounded-lg border border-navy-900/10 bg-white p-3 space-y-1.5">
            <p className="font-bold text-navy-900 uppercase tracking-wide text-[11px]">
              Documented Conditions, Limitations & Historical Medical Events
            </p>
            {history.length > 0 ? (
              <ul className="space-y-1.5 max-h-60 overflow-y-auto pr-1">
                {history.map((item, i) => (
                  <li key={i} className="flex flex-wrap items-baseline justify-between gap-2 border-b border-navy-900/5 pb-1">
                    <span className="medical-prose text-navy-900">{item.statement}</span>
                    <span className="shrink-0 text-[10px] text-navy-900/55">
                      {item.source_date ? `${item.source_date} · ` : ""}
                      {item.source_ref_ids.join(", ")}
                    </span>
                  </li>
                ))}
              </ul>
            ) : (
              <p className="text-navy-900/60 italic">No longitudinal conditions or events retrieved.</p>
            )}
          </div>

          {/* Previous Authorized Emergency Outcomes */}
          {prevEmergencies.length > 0 && (
            <div className="rounded-lg border border-indigo-200 bg-indigo-50/35 p-3 space-y-1.5">
              <p className="font-bold text-indigo-950 uppercase tracking-wide text-[11px]">
                Previous Authorized Emergency Episodes
              </p>
              <ul className="space-y-1">
                {prevEmergencies.map((pe, i) => (
                  <li key={i} className="text-navy-900">
                    • {pe.statement} <span className="text-[10px] text-indigo-900/70">[{pe.source_ref_ids.join(", ")}]</span>
                  </li>
                ))}
              </ul>
            </div>
          )}

          {/* Missing & Unconfirmed Info */}
          {missing.length > 0 && (
            <div className="rounded-lg border border-amber-300 bg-amber-50/85 p-3.5 space-y-1.5">
              <p className="font-bold text-amber-950 uppercase tracking-wide text-xs">
                ⚠ Missing or Unconfirmed Information
              </p>
              {missing.map((m, idx) => (
                <p key={idx} className="medical-prose text-amber-950">
                  • <strong>{m.category}:</strong> {m.detail}
                </p>
              ))}
            </div>
          )}

          {/* Expandable Supporting Evidence References */}
          <details className="rounded-lg border border-navy-900/10 p-3">
            <summary className="cursor-pointer font-semibold text-navy-900">
              Supporting Evidence References ({refs.length})
            </summary>
            <div className="mt-2 space-y-1.5 max-h-56 overflow-y-auto">
              {refs.map((r) => (
                <div key={r.source_ref_id} className="flex flex-wrap items-center justify-between gap-2 rounded bg-slate-50 px-2.5 py-1.5">
                  <div>
                    <span className="font-mono font-bold text-navy-900">{r.source_ref_id}</span>
                    <span className="ml-2 font-semibold text-navy-900">{r.title}</span>
                    <span className="ml-2 text-navy-900/60">
                      {r.source_date || "Undated"} · {r.verification_category.replaceAll("_", " ")}
                    </span>
                  </div>
                  <button
                    type="button"
                    onClick={() => inspectSource(r.source_type, r.source_id)}
                    disabled={inspectBusy}
                    className="text-teal-700 font-semibold hover:underline"
                  >
                    Inspect Source
                  </button>
                </div>
              ))}
            </div>
          </details>

          {/* Expandable Processing Details */}
          <details className="rounded-lg border border-navy-900/10 p-3 text-navy-900/75">
            <summary className="cursor-pointer font-semibold text-navy-900">Processing Details</summary>
            <div className="mt-2 grid gap-2 sm:grid-cols-2">
              <p><strong>Task Status:</strong> {task?.task_status || "AVAILABLE"}</p>
              <p><strong>Validation Status:</strong> {draft.validation_status}</p>
              <p><strong>Generation Mode:</strong> {draft.generation_mode}</p>
              <p><strong>Draft Version:</strong> v{draft.version}</p>
              <p><strong>Task ID:</strong> {task?.id ?? draft.task_id ?? "N/A"}</p>
              <p><strong>Evidence Count:</strong> {refs.length}</p>
            </div>
          </details>
        </div>
      )}

      {inspectError && <p className="text-coral-700">{inspectError}</p>}

      {inspected && (
        <div className="rounded-lg border border-teal-300 bg-teal-50/40 p-3 space-y-1.5">
          <div className="flex items-center justify-between">
            <p className="font-bold text-navy-900">
              Source Detail: {inspected.title} ({inspected.source_type} #{inspected.source_id})
            </p>
            <button type="button" onClick={() => setInspected(null)} className="text-navy-900/60 hover:text-navy-900 font-semibold">
              ✕ Close
            </button>
          </div>
          <p className="text-navy-900/65">
            {inspected.date || "Undated"} · {inspected.verification_category || inspected.clinical_status || "UNVERIFIED"}
            {inspected.page_count ? ` · ${inspected.page_count} page(s)` : ""}
          </p>
          <pre className="max-h-48 overflow-auto whitespace-pre-wrap rounded bg-white p-2 border border-navy-900/10 text-[11px] text-navy-900">
            {inspected.content}
          </pre>
        </div>
      )}

      <p className="text-xs text-navy-900/65 leading-relaxed">
        {sc?.disclaimer ||
          "AI-generated emergency context is informational support only and requires clinician verification."}
      </p>
    </section>
  );
}

