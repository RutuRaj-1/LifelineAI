import { useState } from "react";
import {
  ApiError,
  ClinicalFact,
  familyCareApi,
  MedicationReconciliationItem,
  PrescriptionRecordItem,
  ReportSummary,
} from "../../lib/api";
import Banner from "../Banner";

interface Props {
  patientId: number;
  canManage: boolean;
  prescriptions: PrescriptionRecordItem[];
  reports: ReportSummary[];
  facts: ClinicalFact[];
  medReconciliations?: MedicationReconciliationItem[];
  onRefresh: () => void;
}

export default function PrescriptionManager({
  patientId,
  canManage,
  prescriptions,
  reports,
  facts,
  medReconciliations = [],
  onRefresh,
}: Props) {
  const [showArchived, setShowArchived] = useState(false);
  const [medName, setMedName] = useState("");
  const [dosage, setDosage] = useState("");
  const [frequency, setFrequency] = useState("");
  const [route, setRoute] = useState("ORAL");
  const [instructions, setInstructions] = useState("");
  const [prescriber, setPrescriber] = useState("");
  const [sourceReportId, setSourceReportId] = useState<string>("");
  const [linkedFactId, setLinkedFactId] = useState<string>("");
  const [linkedMedRecId, setLinkedMedRecId] = useState<string>("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const visibleList = showArchived ? prescriptions : prescriptions.filter((r) => r.status !== "ARCHIVED");
  const medFacts = facts.filter((f) => f.fact_type === "MEDICATION");

  async function handleCreate(e: React.FormEvent) {
    e.preventDefault();
    if (!medName.trim()) return;
    setBusy(true);
    setError(null);
    try {
      await familyCareApi.createPrescription(patientId, {
        medication_name: medName.trim(),
        dosage: dosage.trim() || undefined,
        frequency: frequency.trim() || undefined,
        route: route || undefined,
        instructions: instructions.trim() || undefined,
        prescribing_clinician_name: prescriber.trim() || undefined,
        source_report_id: sourceReportId ? Number(sourceReportId) : undefined,
        medication_clinical_fact_id: linkedFactId ? Number(linkedFactId) : undefined,
        medication_reconciliation_id: linkedMedRecId ? Number(linkedMedRecId) : undefined,
      });
      setMedName("");
      setDosage("");
      setFrequency("");
      setInstructions("");
      setPrescriber("");
      setSourceReportId("");
      setLinkedFactId("");
      setLinkedMedRecId("");
      onRefresh();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not record prescription reference");
    } finally {
      setBusy(false);
    }
  }

  async function handleStatus(id: number, status: string) {
    setError(null);
    try {
      await familyCareApi.updatePrescription(id, { status });
      onRefresh();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to update prescription status");
    }
  }

  return (
    <div className="space-y-5">
      <div className="rounded-lg border border-navy-900/10 bg-navy-900/[0.02] p-3 text-xs text-navy-900/75">
        <strong>Governance Notice:</strong> Personal or caregiver prescription entries remain{" "}
        <span className="font-semibold">UNVERIFIED</span> unless linked directly to a clinician-verified discharge
        reconciliation. AI never prescribes, infers missing dosages, or alters clinician orders.
      </div>

      {error && <Banner>{error}</Banner>}

      {canManage && (
        <form onSubmit={handleCreate} className="card p-5 space-y-3">
          <h3 className="font-display text-base font-bold text-navy-900">Record Existing Prescription Reference</h3>
          <div className="grid gap-3 sm:grid-cols-3">
            <input
              className="input text-xs"
              required
              placeholder="Medication name (e.g. Amlodipine)"
              value={medName}
              onChange={(e) => setMedName(e.target.value)}
            />
            <input
              className="input text-xs"
              placeholder="Documented dosage (e.g. 5 mg)"
              value={dosage}
              onChange={(e) => setDosage(e.target.value)}
            />
            <input
              className="input text-xs"
              placeholder="Frequency (e.g. Once daily)"
              value={frequency}
              onChange={(e) => setFrequency(e.target.value)}
            />
          </div>
          <div className="grid gap-3 sm:grid-cols-3">
            <select className="input text-xs" value={route} onChange={(e) => setRoute(e.target.value)}>
              {["ORAL", "IV", "SUBCUTANEOUS", "INHALATION", "TOPICAL", "OTHER"].map((rt) => (
                <option key={rt} value={rt}>{rt}</option>
              ))}
            </select>
            <input
              className="input text-xs"
              placeholder="Prescribing clinician (if stated on Rx)"
              value={prescriber}
              onChange={(e) => setPrescriber(e.target.value)}
            />
            <select className="input text-xs" value={sourceReportId} onChange={(e) => setSourceReportId(e.target.value)}>
              <option value="">Link uploaded document (optional)…</option>
              {reports.map((r) => (
                <option key={r.id} value={r.id}>{r.title}</option>
              ))}
            </select>
          </div>
          {(medFacts.length > 0 || medReconciliations.length > 0) && (
            <div className="grid gap-3 sm:grid-cols-2">
              {medFacts.length > 0 && (
                <select className="input text-xs" value={linkedFactId} onChange={(e) => setLinkedFactId(e.target.value)}>
                  <option value="">Link medication clinical fact (optional)…</option>
                  {medFacts.map((f) => (
                    <option key={f.id} value={f.id}>{f.fact_value} ({f.clinical_status})</option>
                  ))}
                </select>
              )}
              {medReconciliations.length > 0 && (
                <select className="input text-xs" value={linkedMedRecId} onChange={(e) => setLinkedMedRecId(e.target.value)}>
                  <option value="">Link discharge reconciliation (optional)…</option>
                  {medReconciliations.map((m) => (
                    <option key={m.id} value={m.id}>{m.medication_name} ({m.status})</option>
                  ))}
                </select>
              )}
            </div>
          )}
          <input
            className="input text-xs"
            placeholder="Documented instructions from prescription label"
            value={instructions}
            onChange={(e) => setInstructions(e.target.value)}
          />
          <button type="submit" disabled={busy} className="btn-primary text-xs">
            {busy ? "Saving…" : "Save Prescription Reference"}
          </button>
        </form>
      )}

      <div className="card p-5 space-y-3">
        <div className="flex items-center justify-between">
          <h3 className="font-display text-base font-bold text-navy-900">Prescription Records ({visibleList.length})</h3>
          <label className="flex items-center gap-1.5 text-xs text-navy-900/70">
            <input type="checkbox" checked={showArchived} onChange={(e) => setShowArchived(e.target.checked)} />
            Show archived
          </label>
        </div>
        {visibleList.map((rx) => (
          <div key={rx.id} className="rounded-lg border border-navy-900/10 p-3.5 text-xs space-y-1.5">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="font-bold text-navy-900 text-sm">
                {rx.medication_name} {rx.dosage && <span className="text-teal-700">· {rx.dosage}</span>}
              </div>
              <div className="flex flex-wrap gap-1.5">
                <span className={`pill text-[10px] font-bold ${
                  rx.verification_status === "CLINICIAN_VERIFIED"
                    ? "bg-emerald-100 text-emerald-800"
                    : "bg-amber-100 text-amber-900"
                }`}>
                  {rx.verification_status}
                </span>
                <span className="pill bg-navy-900/5 text-[10px]">{rx.source_type}</span>
                <span className="pill bg-navy-900/5 text-[10px]">{rx.status}</span>
                {rx.review_required && (
                  <span className="pill bg-coral-100 text-coral-800 text-[10px] font-bold">Review Required</span>
                )}
              </div>
            </div>
            {(rx.frequency || rx.route || rx.prescribing_clinician_name) && (
              <p className="text-navy-900/75">
                {rx.frequency || "Frequency unspecified"} · {rx.route || "Route unspecified"}
                {rx.prescribing_clinician_name && ` · Clinician: ${rx.prescribing_clinician_name}`}
              </p>
            )}
            {rx.instructions && <p className="text-navy-900/70">{rx.instructions}</p>}
            {canManage && rx.status === "ACTIVE" && (
              <div className="flex gap-3 pt-1">
                <button type="button" onClick={() => handleStatus(rx.id, "STOPPED")} className="text-amber-700 font-semibold hover:underline">
                  Mark Stopped
                </button>
                <button type="button" onClick={() => handleStatus(rx.id, "ARCHIVED")} className="text-navy-900/60 font-semibold hover:underline">
                  Archive
                </button>
              </div>
            )}
          </div>
        ))}
        {!visibleList.length && (
          <p className="text-xs text-navy-900/50 italic">No prescription records recorded for this member yet.</p>
        )}
      </div>
    </div>
  );
}
