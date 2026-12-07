import { useState } from "react";
import { ApiError, AppointmentItem, familyCareApi, FollowUpPlanItem, ReportSummary } from "../../lib/api";
import Banner from "../Banner";

interface Props {
  patientId: number;
  householdId?: number;
  canManage: boolean;
  appointments: AppointmentItem[];
  followUps: FollowUpPlanItem[];
  reports: ReportSummary[];
  onRefresh: () => void;
}

export default function AppointmentManager({
  patientId,
  householdId,
  canManage,
  appointments,
  followUps,
  reports,
  onRefresh,
}: Props) {
  const browserTz = Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC";
  const [viewMode, setViewMode] = useState<"list" | "calendar">("list");
  const [filterScope, setFilterScope] = useState<"all" | "upcoming" | "past">("all");
  const [title, setTitle] = useState("");
  const [apptLocalDt, setApptLocalDt] = useState("");
  const [provider, setProvider] = useState("");
  const [specialty, setSpecialty] = useState("");
  const [location, setLocation] = useState("");
  const [followUpId, setFollowUpId] = useState("");
  const [reportId, setReportId] = useState("");
  const [notes, setNotes] = useState("");
  const [rescheduleId, setRescheduleId] = useState<number | null>(null);
  const [rescheduleDt, setRescheduleDt] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const nowMs = Date.now();
  const filtered = appointments.filter((a) => {
    const ms = new Date(a.appointment_at).getTime();
    if (filterScope === "upcoming") return (a.status === "SCHEDULED" || a.status === "PLANNED") && ms >= nowMs;
    if (filterScope === "past") return ms < nowMs || a.status === "COMPLETED" || a.status === "CANCELLED";
    return true;
  });

  // Group by YYYY-MM-DD for calendar view
  const groupedByDay = filtered.reduce<Record<string, AppointmentItem[]>>((acc, a) => {
    const day = new Date(a.appointment_at).toISOString().slice(0, 10);
    (acc[day] ||= []).push(a);
    return acc;
  }, {});

  const linkedFollowUpIds = new Set(
    appointments.filter((a) => a.source_follow_up_plan_id && a.status !== "CANCELLED").map((a) => a.source_follow_up_plan_id)
  );
  const availableFollowUps = followUps.filter((f) => !linkedFollowUpIds.has(f.id));

  async function handleCreate(e: React.FormEvent) {
    e.preventDefault();
    if (!title.trim() || !apptLocalDt) return;
    setBusy(true);
    setError(null);
    try {
      await familyCareApi.createAppointment(patientId, {
        appointment_title: title.trim(),
        appointment_at: new Date(apptLocalDt).toISOString(),
        timezone: browserTz,
        provider_name: provider.trim() || undefined,
        specialty: specialty.trim() || undefined,
        location: location.trim() || undefined,
        notes: notes.trim() || undefined,
        source_follow_up_plan_id: followUpId ? Number(followUpId) : undefined,
        linked_report_id: reportId ? Number(reportId) : undefined,
        household_id: householdId,
        reminder_minutes_before: 60,
      });
      setTitle("");
      setApptLocalDt("");
      setProvider("");
      setSpecialty("");
      setLocation("");
      setNotes("");
      setFollowUpId("");
      setReportId("");
      onRefresh();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to save appointment");
    } finally {
      setBusy(false);
    }
  }

  async function handleStatus(id: number, status: string) {
    setError(null);
    try {
      await familyCareApi.updateAppointment(id, { status });
      onRefresh();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to update appointment");
    }
  }

  async function handleReschedule(id: number) {
    if (!rescheduleDt) return;
    setError(null);
    try {
      await familyCareApi.updateAppointment(id, { appointment_at: new Date(rescheduleDt).toISOString(), status: "SCHEDULED" });
      setRescheduleId(null);
      setRescheduleDt("");
      onRefresh();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to reschedule appointment");
    }
  }

  return (
    <div className="space-y-5">
      <div className="rounded-lg border border-navy-900/10 bg-navy-900/[0.02] p-3 text-xs text-navy-900/75">
        <strong>Scheduling Notice:</strong> Appointments entered here are personally managed household schedules and
        do not imply real-time provider booking confirmation.
      </div>

      {error && <Banner>{error}</Banner>}

      {canManage && (
        <form onSubmit={handleCreate} className="card p-5 space-y-3">
          <h3 className="font-display text-base font-bold text-navy-900">Plan / Schedule Appointment</h3>
          <div className="grid gap-3 sm:grid-cols-2">
            <input className="input text-xs" required placeholder="Appointment title (e.g. Cardiology Review)" value={title} onChange={(e) => setTitle(e.target.value)} />
            <input className="input text-xs" type="datetime-local" required value={apptLocalDt} onChange={(e) => setApptLocalDt(e.target.value)} />
          </div>
          <div className="grid gap-3 sm:grid-cols-3">
            <input className="input text-xs" placeholder="Doctor / clinic name (optional)" value={provider} onChange={(e) => setProvider(e.target.value)} />
            <input className="input text-xs" placeholder="Specialty (optional)" value={specialty} onChange={(e) => setSpecialty(e.target.value)} />
            <input className="input text-xs" placeholder="Clinic address / location (optional)" value={location} onChange={(e) => setLocation(e.target.value)} />
          </div>
          <div className="grid gap-3 sm:grid-cols-2">
            {availableFollowUps.length > 0 && (
              <select className="input text-xs" value={followUpId} onChange={(e) => setFollowUpId(e.target.value)}>
                <option value="">Link post-emergency follow-up plan (optional)…</option>
                {availableFollowUps.map((f) => (
                  <option key={f.id} value={f.id}>{f.specialty}: {f.instructions.slice(0, 50)}</option>
                ))}
              </select>
            )}
            {reports.length > 0 && (
              <select className="input text-xs" value={reportId} onChange={(e) => setReportId(e.target.value)}>
                <option value="">Attach reference report (optional)…</option>
                {reports.map((r) => (
                  <option key={r.id} value={r.id}>{r.title}</option>
                ))}
              </select>
            )}
          </div>
          <input className="input text-xs" placeholder="Preparation notes (optional)" value={notes} onChange={(e) => setNotes(e.target.value)} />
          <button type="submit" disabled={busy} className="btn-primary text-xs">
            {busy ? "Saving…" : "Save Appointment"}
          </button>
        </form>
      )}

      <div className="card p-5 space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h3 className="font-display text-base font-bold text-navy-900">Appointments ({filtered.length})</h3>
          <div className="flex flex-wrap gap-2 text-xs">
            {(["all", "upcoming", "past"] as const).map((f) => (
              <button key={f} type="button" onClick={() => setFilterScope(f)} className={`btn !py-1 !px-2.5 text-xs capitalize ${filterScope === f ? "btn-primary" : "btn-secondary"}`}>
                {f}
              </button>
            ))}
            <button type="button" onClick={() => setViewMode(viewMode === "list" ? "calendar" : "list")} className="btn-secondary !py-1 !px-2.5 text-xs">
              {viewMode === "list" ? "Calendar View" : "List View"}
            </button>
          </div>
        </div>

        {viewMode === "list" ? (
          <div className="space-y-2.5">
            {filtered.map((a) => (
              <div key={a.id} className="rounded-lg border border-navy-900/10 p-3.5 text-xs space-y-1.5">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <span className="font-bold text-navy-900 text-sm">{a.appointment_title}</span>
                  <div className="flex gap-1.5">
                    <span className="pill bg-navy-900/5 text-[10px]">
                      {a.is_provider_confirmed ? "Provider Confirmed" : "Household Entered"}
                    </span>
                    <span className="pill bg-teal-50 text-teal-800 text-[10px] font-bold">{a.status}</span>
                  </div>
                </div>
                <p className="text-navy-900/75">
                  {new Date(a.appointment_at).toLocaleString()} ({a.timezone})
                  {a.provider_name && ` · ${a.provider_name}`}
                  {a.location && ` · ${a.location}`}
                </p>
                {a.notes && <p className="text-navy-900/60">{a.notes}</p>}
                {canManage && a.status !== "CANCELLED" && a.status !== "COMPLETED" && (
                  <div className="flex flex-wrap gap-3 pt-1">
                    <button type="button" onClick={() => { setRescheduleId(a.id); setRescheduleDt(""); }} className="text-teal-700 font-semibold hover:underline">
                      Reschedule
                    </button>
                    <button type="button" onClick={() => handleStatus(a.id, "COMPLETED")} className="text-emerald-700 font-semibold hover:underline">
                      Mark Completed
                    </button>
                    <button type="button" onClick={() => handleStatus(a.id, "CANCELLED")} className="text-coral-600 font-semibold hover:underline">
                      Cancel
                    </button>
                  </div>
                )}
                {rescheduleId === a.id && (
                  <div className="flex gap-2 pt-2">
                    <input type="datetime-local" className="input text-xs" value={rescheduleDt} onChange={(e) => setRescheduleDt(e.target.value)} />
                    <button type="button" onClick={() => handleReschedule(a.id)} className="btn-primary !py-1 !px-2.5 text-xs">Save</button>
                    <button type="button" onClick={() => setRescheduleId(null)} className="btn-secondary !py-1 !px-2.5 text-xs">Close</button>
                  </div>
                )}
              </div>
            ))}
          </div>
        ) : (
          <div className="space-y-3">
            {Object.entries(groupedByDay).sort(([d1], [d2]) => d1.localeCompare(d2)).map(([day, items]) => (
              <div key={day} className="rounded-lg border border-navy-900/10 p-3 space-y-1.5">
                <p className="font-bold text-xs text-teal-800">{day}</p>
                {items.map((a) => (
                  <div key={a.id} className="flex justify-between text-xs pl-2 border-l-2 border-teal-400">
                    <span>{a.appointment_title} ({a.provider_name || a.specialty || "Visit"})</span>
                    <span className="text-navy-900/60">{new Date(a.appointment_at).toLocaleTimeString()} · {a.status}</span>
                  </div>
                ))}
              </div>
            ))}
          </div>
        )}

        {!filtered.length && <p className="text-xs text-navy-900/50 italic">No appointments match the selected filter.</p>}
      </div>
    </div>
  );
}
