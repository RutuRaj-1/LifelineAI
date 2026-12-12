import { useEffect, useState } from "react";
import { DocumentHealthSummary, householdApi } from "../../lib/api";
import LongitudinalSummary from "./LongitudinalSummary";

export default function DocumentHealthSummaryPanel({
  patientId, canReview = false, refresh = 0, vault = false, onReview,
}: {
  patientId: number;
  canReview?: boolean;
  refresh?: number;
  vault?: boolean;
  onReview?: () => void;
}) {
  const [summary, setSummary] = useState<DocumentHealthSummary>();
  const [failed, setFailed] = useState(false);
  const [reviewing, setReviewing] = useState<number>();
  const [reviewError, setReviewError] = useState(false);
  const [revision, setRevision] = useState(0);
  useEffect(() => {
    let active = true;
    setFailed(false);
    householdApi.getDocumentHealthSummary(patientId).then((result) => {
      if (active) setSummary(result);
    }).catch(() => {
      if (active) {
        setSummary(undefined);
        setFailed(true);
      }
    });
    return () => { active = false; };
  }, [patientId, refresh, revision]);

  async function review(entryId: number, decision: string, correctedTitle?: string) {
    setReviewing(entryId);
    setReviewError(false);
    try {
      await householdApi.reviewDocumentEvent(patientId, entryId, decision, correctedTitle);
      setRevision((value) => value + 1);
      onReview?.();
    } catch {
      setReviewError(true);
    } finally {
      setReviewing(undefined);
    }
  }

  const entries = summary?.evidence.filter((entry) => vault || entry.review_status !== "REJECTED") ?? [];
  const categories = [...new Set(entries.map((entry) => entry.category))];

  return (
    <section className="card p-5 sm:p-6 space-y-3.5 text-sm">
      <h3 className="card-title">{vault ? "Extracted Medical Information" : "Documented Health Profile"}</h3>
      {!vault && <LongitudinalSummary key={patientId} patientId={patientId} refresh={refresh} />}
      {failed && <p role="alert">Health profile evidence is currently unavailable.</p>}
      {reviewError && <p role="alert">The review could not be saved.</p>}
      {!summary && !failed && <p role="status">Loading health profile evidence…</p>}
      {summary && !summary.event_count && <p>No structured document evidence is available for this member.</p>}
      {summary && summary.event_count > 0 && (
        <>
          <p>{summary.event_count} extracted records. This view uses excerpts from uploaded documents.</p>
          {summary.coverage_start && (
            <p>Documented dates {summary.coverage_start} to {summary.coverage_end}</p>
          )}
          {summary.evidence.length < summary.event_count && <p>Showing the latest {summary.evidence.length} records.</p>}
          {categories.map((category) => (
            <section key={category} className="space-y-2">
              <h4 className="font-semibold capitalize">{category.replaceAll("_", " ").toLowerCase()}</h4>
              {entries.filter((entry) => entry.category === category).map((entry) => (
                <details key={entry.id} className="rounded border border-navy-900/10 p-3">
                  <summary className="cursor-pointer font-semibold text-navy-900">{entry.title}</summary>
                  <p className="mt-2 text-xs text-navy-900/70">
                    {entry.event_date || "Undated"} · {entry.report_title}{entry.page ? ` · Page ${entry.page}` : ""}
                  </p>
                  <blockquote className="mt-1.5 medical-prose text-navy-900/90 border-l-2 border-teal-200 pl-3">{entry.excerpt}</blockquote>
                  <p className="mt-1 text-xs text-navy-900/70">
                    {entry.status.replaceAll("_", " ")} · {entry.review_status.replaceAll("_", " ")}
                  </p>
                  {canReview && (
                    <form className="mt-2 flex flex-wrap gap-2" onSubmit={(event) => {
                      event.preventDefault();
                      const correction = new FormData(event.currentTarget).get("correction");
                      if (typeof correction === "string" && correction.trim()) void review(entry.id, "CORRECTED", correction);
                    }}>
                      <button className="btn-secondary text-xs" type="button" disabled={reviewing != null} onClick={() => void review(entry.id, "TRANSCRIPTION_CONFIRMED")}>Confirm transcription</button>
                      <button className="btn-secondary text-xs" type="button" disabled={reviewing != null} onClick={() => void review(entry.id, "CONFLICT_FLAGGED")}>Flag conflict</button>
                      <button className="btn-secondary text-xs" type="button" disabled={reviewing != null} onClick={() => void review(entry.id, "REJECTED")}>Reject extraction</button>
                      <input className="input text-xs" name="correction" aria-label="Corrected transcription" maxLength={200} required />
                      <button className="btn-secondary text-xs" type="submit" disabled={reviewing != null}>Save correction</button>
                    </form>
                  )}
                </details>
              ))}
            </section>
          ))}
        </>
      )}
      {!vault && summary?.sharing_history && (
        <section className="space-y-2 border-t border-navy-900/10 pt-3">
          <h4 className="font-semibold">Emergency Information Sharing History</h4>
          {summary.delivery_history?.map((delivery) => (
            <div key={delivery.id} className="rounded border border-navy-900/10 p-3">
              <p className="font-semibold">{delivery.hospital_name} · Case #{delivery.case_id}</p>
              <p>{new Date(delivery.created_at).toLocaleString()} · {delivery.status.replaceAll("_", " ").toLowerCase()}</p>
              <p>{delivery.categories.map((value) => value.replaceAll("_", " ").toLowerCase()).join(", ")}</p>
            </div>
          ))}
          <p className="text-xs text-navy-900/70">Recent sharing authorizations</p>
          {!summary.sharing_history.length && <p>No sharing authorizations are available.</p>}
          {summary.sharing_history.map((grant) => (
            <div key={grant.id} className="rounded border border-navy-900/10 p-3">
              <p className="font-semibold">{grant.hospital_name || "Receiving hospital"} · Case #{grant.case_id}</p>
              <p>{grant.granted_at && new Date(grant.granted_at).toLocaleString()} · {grant.status}</p>
              <p>{grant.categories.map((category) => category.replaceAll("_", " ").toLowerCase()).join(", ")}</p>
              {!!grant.approved_report_ids.length && <p>Authorized report IDs {grant.approved_report_ids.join(", ")}</p>}
            </div>
          ))}
        </section>
      )}
    </section>
  );
}
