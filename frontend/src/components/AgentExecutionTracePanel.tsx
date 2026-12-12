import { useState } from "react";
import { AiTaskInfo, SixAgentActivityItem } from "../lib/api";

interface Props {
  agents: SixAgentActivityItem[];
  latestTask?: AiTaskInfo | null;
  generationStatus?: string;
  defaultExpanded?: boolean;
  title?: string;
}

const STATUS_STYLE: Record<string, string> = {
  COMPLETED: "bg-emerald-100 text-emerald-900 border-emerald-300",
  RUNNING: "bg-amber-100 text-amber-900 border-amber-300 animate-pulse",
  QUEUED: "bg-slate-100 text-slate-800 border-slate-300",
  FALLBACK: "bg-indigo-100 text-indigo-900 border-indigo-300",
  PARTIAL: "bg-amber-50 text-amber-900 border-amber-300",
  FAILED: "bg-rose-100 text-rose-900 border-rose-300",
  BLOCKED: "bg-rose-100 text-rose-900 border-rose-300",
  NOT_REQUIRED: "bg-navy-900/5 text-navy-900/50 border-navy-900/10",
};

export default function AgentExecutionTracePanel({
  agents,
  latestTask,
  generationStatus,
  defaultExpanded = false,
  title = "Six-Agent AI Execution Trace & Runtime Transparency",
}: Props) {
  const [expanded, setExpanded] = useState(defaultExpanded);

  const completedCount = agents.filter((a) => a.status === "COMPLETED").length;
  const runningCount = agents.filter((a) => a.status === "RUNNING" || a.status === "QUEUED").length;
  const fallbackCount = agents.filter((a) => a.status === "FALLBACK").length;
  const failedCount = agents.filter((a) => a.status === "FAILED" || a.status === "BLOCKED").length;

  return (
    <div className="card p-4 space-y-3 text-xs border border-navy-900/10">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <div className="flex flex-wrap items-center gap-2">
            <h4 className="font-display text-sm font-bold text-navy-900">{title}</h4>
            {generationStatus && (
              <span className="rounded border border-teal-300 bg-teal-50 px-2 py-0.5 text-[10px] font-bold uppercase text-teal-900">
                {generationStatus.replace(/_/g, " ")}
              </span>
            )}
            {latestTask && (
              <span className="rounded border border-navy-900/15 bg-navy-900/[0.03] px-2 py-0.5 text-[10px] font-mono text-navy-900/75">
                {latestTask.workflow_path} · Task #{latestTask.id} ({latestTask.task_status})
              </span>
            )}
          </div>
          <p className="text-[11px] text-navy-900/60 mt-0.5">
            Active trace across 6 agents: {completedCount} completed
            {runningCount > 0 ? ` · ${runningCount} queued/running` : ""}
            {fallbackCount > 0 ? ` · ${fallbackCount} deterministic fallback` : ""}
            {failedCount > 0 ? ` · ${failedCount} failed/blocked` : ""}
            {latestTask?.generation_mode ? ` · Mode: ${latestTask.generation_mode}` : ""}
          </p>
        </div>
        <button
          type="button"
          onClick={() => setExpanded((v) => !v)}
          className="btn-secondary text-xs"
        >
          {expanded ? "Hide 6-Agent Details ▲" : "Inspect 6-Agent Trace ▼"}
        </button>
      </div>

      {/* Compact Horizontal Pipeline Overview Strip */}
      <div className="grid gap-2 sm:grid-cols-3 lg:grid-cols-6">
        {agents.map((ag) => (
          <div
            key={ag.agent}
            className="rounded-lg border border-navy-900/10 bg-navy-900/[0.015] p-2 space-y-1"
          >
            <div className="flex items-center justify-between gap-1">
              <span className="font-bold text-[11px] text-navy-900 truncate">{ag.agent}</span>
              {ag.parallel_branch && (
                <span className="rounded bg-teal-100 px-1 py-0.5 text-[9px] font-bold text-teal-800">
                  PARALLEL
                </span>
              )}
            </div>
            <span
              className={`inline-block rounded border px-1.5 py-0.5 text-[9px] font-bold uppercase ${
                STATUS_STYLE[ag.status] || STATUS_STYLE.NOT_REQUIRED
              }`}
            >
              {ag.status.replace(/_/g, " ")}
            </span>
            <p className="text-[10px] text-navy-900/55 line-clamp-2">{ag.role}</p>
            {ag.duration_ms != null && (
              <p className="text-[10px] font-mono text-navy-900/50">{ag.duration_ms} ms</p>
            )}
          </div>
        ))}
      </div>

      {/* Expanded Detailed Execution Table */}
      {expanded && (
        <div className="space-y-2 border-t border-navy-900/10 pt-3">
          {agents.map((ag) => (
            <div
              key={ag.agent}
              className="rounded-lg border border-navy-900/10 bg-white p-3 space-y-1.5"
            >
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="font-bold text-navy-900">{ag.agent}</span>
                  <span className="text-navy-900/60">— {ag.role}</span>
                  <span
                    className={`rounded border px-1.5 py-0.5 text-[10px] font-bold uppercase ${
                      STATUS_STYLE[ag.status] || STATUS_STYLE.NOT_REQUIRED
                    }`}
                  >
                    {ag.status.replace(/_/g, " ")}
                  </span>
                  {ag.parallel_branch && (
                    <span className="rounded bg-teal-50 border border-teal-200 px-1.5 py-0.5 text-[10px] font-semibold text-teal-800">
                      Parallel Superstep
                    </span>
                  )}
                  {ag.passes > 1 && (
                    <span className="rounded bg-indigo-50 border border-indigo-200 px-1.5 py-0.5 text-[10px] font-semibold text-indigo-800">
                      Conditional Targeted Retry ({ag.passes} passes)
                    </span>
                  )}
                </div>
                <div className="text-[10px] font-mono text-navy-900/55">
                  {ag.duration_ms != null ? `${ag.duration_ms} ms` : "—"}
                  {ag.completed_at ? ` · ${new Date(ag.completed_at).toLocaleTimeString()}` : ""}
                </div>
              </div>
              <p className="text-navy-900/80 leading-relaxed">{ag.detail}</p>
              {(ag.input_categories.length > 0 || ag.output_category) && (
                <p className="text-[10px] text-navy-900/55">
                  <strong>Inputs:</strong>{" "}
                  {ag.input_categories.length ? ag.input_categories.join(", ") : "—"}
                  {ag.output_category ? (
                    <>
                      {" "}
                      → <strong>Output:</strong> {ag.output_category}
                    </>
                  ) : null}
                </p>
              )}
            </div>
          ))}
          {latestTask?.error_detail && (
            <div className="rounded border border-rose-200 bg-rose-50 p-2.5 text-[11px] text-rose-900">
              <strong>Task Diagnostic ({latestTask.error_code || "INFO"}):</strong> {latestTask.error_detail}
            </div>
          )}
        </div>
      )}
    </div>
  );
}
