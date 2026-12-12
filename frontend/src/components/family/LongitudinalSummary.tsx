import { useEffect, useState } from "react";
import { householdApi, LongitudinalSummaryView } from "../../lib/api";

export default function LongitudinalSummary({ patientId, refresh }: { patientId: number; refresh: number }) {
  const [view, setView] = useState<LongitudinalSummaryView>();
  const [error, setError] = useState(false);
  const [requesting, setRequesting] = useState(false);
  const [reload, setReload] = useState(0);
  const pending = view?.status === "QUEUED" || view?.status === "RUNNING";

  useEffect(() => {
    let active = true;
    let timer: number | undefined;
    async function load() {
      try {
        const next = await householdApi.getLongitudinalSummary(patientId);
        if (!active) return;
        setView(next);
        setError(false);
        if (next.status === "QUEUED" || next.status === "RUNNING") timer = window.setTimeout(load, 2500);
      } catch {
        if (active) {
          setView(undefined);
          setError(true);
        }
      }
    }
    void load();
    return () => {
      active = false;
      window.clearTimeout(timer);
    };
  }, [patientId, refresh, reload]);

  async function generate() {
    setRequesting(true);
    try {
      await householdApi.refreshLongitudinalSummary(patientId);
      setReload((value) => value + 1);
    } catch {
      setError(true);
    } finally {
      setRequesting(false);
    }
  }

  const current = view?.current;
  return (
    <section className="space-y-2 border-b border-navy-900/10 pb-3">
      <button type="button" className="btn-secondary text-xs" onClick={() => void generate()} disabled={requesting || pending}>
        {current || view?.stale ? "Refresh Summary" : "Generate Summary"}
      </button>
      {error && <p role="alert">The longitudinal summary is unavailable.</p>}
      {(!view && !error || pending) && <p role="status">{pending ? "Generating summary…" : "Loading summary status…"}</p>}
      {view?.stale && <p>New evidence is available. Refresh to generate a current summary.</p>}
      {view?.status === "FAILED" && <p role="alert">Summary generation failed. You can retry.</p>}
      {current && (
        <>
          <p className="text-xs text-navy-900/70">Version {current.version} · {new Date(current.generated_at).toLocaleString()} · {current.review_status}</p>
          <p className="text-xs font-medium text-teal-800">{current.model ? `Evidence selected by ${current.model}` : "Deterministic fallback"}</p>
          {current.highlights.map((row) => (
            <details key={row.id} className="rounded-lg border border-navy-900/10 bg-navy-900/[0.015] p-3 space-y-1.5">
              <summary className="cursor-pointer font-semibold text-navy-900">{row.title}</summary>
              <blockquote className="mt-1.5 medical-prose text-navy-900/90 border-l-2 border-teal-200 pl-3">{row.excerpt}</blockquote>
              <p className="text-xs text-navy-900/65">{row.report_title}{row.page ? ` · Page ${row.page}` : ""}</p>
            </details>
          ))}
        </>
      )}
      {!!view?.history.length && (
        <details>
          <summary>Summary History</summary>
          <ul className="space-y-1">
            {view.history.map((entry) => <li key={entry.version}>Version {entry.version} · {new Date(entry.created_at).toLocaleString()} · {entry.generation_mode.replaceAll("_", " ")}</li>)}
          </ul>
        </details>
      )}
    </section>
  );
}
