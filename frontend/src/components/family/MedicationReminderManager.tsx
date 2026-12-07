import { useState } from "react";
import {
  ApiError,
  familyCareApi,
  MedicationReminderScheduleItem,
  PrescriptionRecordItem,
  ReminderOccurrenceItem,
} from "../../lib/api";
import Banner from "../Banner";

interface Props {
  patientId: number;
  canManage: boolean;
  canAcknowledge: boolean;
  schedules: MedicationReminderScheduleItem[];
  occurrences: ReminderOccurrenceItem[];
  prescriptions: PrescriptionRecordItem[];
  onRefresh: () => void;
}

const WEEKDAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];

export default function MedicationReminderManager({
  patientId,
  canManage,
  canAcknowledge,
  schedules,
  occurrences,
  prescriptions,
  onRefresh,
}: Props) {
  const browserTz = Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC";
  const [medName, setMedName] = useState("");
  const [rxId, setRxId] = useState("");
  const [instructions, setInstructions] = useState("");
  const [timesRaw, setTimesRaw] = useState("08:00, 20:00");
  const [tz, setTz] = useState(browserTz);
  const [recurrence, setRecurrence] = useState<"DAILY" | "ONCE" | "WEEKDAYS">("DAILY");
  const [days, setDays] = useState<number[]>([0, 2, 4]);
  const [startDate, setStartDate] = useState(new Date().toISOString().slice(0, 10));
  const [endDate, setEndDate] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [browserPerm, setBrowserPerm] = useState(
    typeof Notification !== "undefined" ? Notification.permission : "unsupported"
  );

  async function enableBrowserNotifications() {
    if (typeof Notification === "undefined") return;
    const res = await Notification.requestPermission();
    setBrowserPerm(res);
  }

  async function handleCreate(e: React.FormEvent) {
    e.preventDefault();
    const times = timesRaw
      .split(",")
      .map((s) => s.trim())
      .filter(Boolean);
    if (!medName.trim() || times.length === 0) return;
    setBusy(true);
    setError(null);
    try {
      await familyCareApi.createReminderSchedule(patientId, {
        medication_name: medName.trim(),
        display_instructions: instructions.trim() || undefined,
        reminder_times: times,
        timezone: tz.trim() || "UTC",
        recurrence_type: recurrence,
        recurrence_days: recurrence === "WEEKDAYS" ? days : undefined,
        start_date: startDate || undefined,
        end_date: endDate || undefined,
        prescription_record_id: rxId ? Number(rxId) : undefined,
      });
      setMedName("");
      setInstructions("");
      setRxId("");
      onRefresh();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to create reminder schedule");
    } finally {
      setBusy(false);
    }
  }

  async function handleAction(fn: () => Promise<unknown>) {
    setError(null);
    try {
      await fn();
      onRefresh();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Reminder action failed");
    }
  }

  const dueOrScheduled = occurrences.filter((o) => o.status === "DUE" || o.status === "SCHEDULED");
  const pastOccurrences = occurrences.filter((o) => o.status !== "DUE" && o.status !== "SCHEDULED");

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-navy-900/10 bg-navy-900/[0.02] p-3 text-xs">
        <div className="text-navy-900/75">
          <strong>Delivery Status:</strong> In-app & WebSocket notifications active while backend is running.
          Browser alerts:{" "}
          <span className="font-semibold uppercase">{browserPerm}</span> · Remote mobile Push/SMS: unavailable.
          Acknowledgement records self/caregiver report only and never substitutes for clinical dosing guidance.
        </div>
        {browserPerm === "default" && (
          <button type="button" onClick={enableBrowserNotifications} className="btn-secondary text-xs shrink-0">
            Enable Browser Alerts
          </button>
        )}
      </div>

      {error && <Banner>{error}</Banner>}

      {canManage && (
        <form onSubmit={handleCreate} className="card p-5 space-y-3">
          <h3 className="font-display text-base font-bold text-navy-900">Configure Medication Reminder Schedule</h3>
          <div className="grid gap-3 sm:grid-cols-2">
            <select
              className="input text-xs"
              value={rxId}
              onChange={(e) => {
                const v = e.target.value;
                setRxId(v);
                const found = prescriptions.find((r) => String(r.id) === v);
                if (found) {
                  setMedName(found.medication_name);
                  if (!instructions && found.instructions) setInstructions(found.instructions);
                }
              }}
            >
              <option value="">Link documented prescription (optional)…</option>
              {prescriptions.filter((r) => r.status === "ACTIVE").map((r) => (
                <option key={r.id} value={r.id}>{r.medication_name} ({r.dosage || r.verification_status})</option>
              ))}
            </select>
            <input
              className="input text-xs"
              required
              placeholder="Medication name"
              value={medName}
              onChange={(e) => setMedName(e.target.value)}
            />
          </div>
          <div className="grid gap-3 sm:grid-cols-3">
            <div>
              <label className="label text-[11px]">Times (HH:MM, comma-separated)</label>
              <input className="input text-xs" required value={timesRaw} onChange={(e) => setTimesRaw(e.target.value)} />
            </div>
            <div>
              <label className="label text-[11px]">Timezone (IANA)</label>
              <input className="input text-xs" required value={tz} onChange={(e) => setTz(e.target.value)} />
            </div>
            <div>
              <label className="label text-[11px]">Recurrence</label>
              <select className="input text-xs" value={recurrence} onChange={(e) => setRecurrence(e.target.value as "DAILY" | "ONCE" | "WEEKDAYS")}>
                <option value="DAILY">Daily</option>
                <option value="WEEKDAYS">Selected Weekdays</option>
                <option value="ONCE">One-Time</option>
              </select>
            </div>
          </div>
          {recurrence === "WEEKDAYS" && (
            <div className="flex flex-wrap gap-2 text-xs">
              {WEEKDAYS.map((lbl, idx) => (
                <label key={lbl} className="flex items-center gap-1 rounded border border-navy-900/15 px-2 py-1">
                  <input
                    type="checkbox"
                    checked={days.includes(idx)}
                    onChange={() =>
                      setDays(days.includes(idx) ? days.filter((d) => d !== idx) : [...days, idx])
                    }
                  />
                  <span>{lbl}</span>
                </label>
              ))}
            </div>
          )}
          <div className="grid gap-3 sm:grid-cols-3">
            <div>
              <label className="label text-[11px]">Start Date</label>
              <input className="input text-xs" type="date" required value={startDate} onChange={(e) => setStartDate(e.target.value)} />
            </div>
            <div>
              <label className="label text-[11px]">End Date (optional)</label>
              <input className="input text-xs" type="date" value={endDate} onChange={(e) => setEndDate(e.target.value)} />
            </div>
            <div>
              <label className="label text-[11px]">Display Note</label>
              <input className="input text-xs" placeholder="e.g. Take after meal" value={instructions} onChange={(e) => setInstructions(e.target.value)} />
            </div>
          </div>
          <button type="submit" disabled={busy} className="btn-primary text-xs">
            {busy ? "Scheduling…" : "Save Persistent Schedule"}
          </button>
        </form>
      )}

      {/* Due / Upcoming Occurrences */}
      <div className="card p-5 space-y-3">
        <h3 className="font-display text-base font-bold text-navy-900">Today & Upcoming Occurrences ({dueOrScheduled.length})</h3>
        {dueOrScheduled.map((o) => (
          <div key={o.id} className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-navy-900/10 p-3 text-xs">
            <div>
              <p className="font-bold text-navy-900">
                {o.medication_name} · {o.local_date} at {o.local_time} ({o.timezone})
              </p>
              {o.display_instructions && <p className="text-navy-900/70">{o.display_instructions}</p>}
            </div>
            <div className="flex flex-wrap items-center gap-2">
              <span className={`pill text-[10px] font-bold ${o.status === "DUE" ? "bg-coral-100 text-coral-800" : "bg-teal-50 text-teal-800"}`}>
                {o.status}
              </span>
              {canAcknowledge && (
                <>
                  <button
                    type="button"
                    onClick={() => handleAction(() => familyCareApi.acknowledgeReminder(o.id, "TAKEN_REPORTED"))}
                    className="btn-primary !py-1 !px-2 text-[11px]"
                  >
                    Mark Taken (Reported)
                  </button>
                  <button
                    type="button"
                    onClick={() => handleAction(() => familyCareApi.acknowledgeReminder(o.id, "DISMISSED"))}
                    className="btn-secondary !py-1 !px-2 text-[11px]"
                  >
                    Dismiss
                  </button>
                  <button
                    type="button"
                    onClick={() => handleAction(() => familyCareApi.skipReminder(o.id))}
                    className="text-navy-900/60 hover:underline text-[11px]"
                  >
                    Skip
                  </button>
                </>
              )}
            </div>
          </div>
        ))}
        {!dueOrScheduled.length && (
          <p className="text-xs text-navy-900/50 italic">No due or scheduled occurrences in the current window.</p>
        )}
      </div>

      {/* Active / Paused / Cancelled Schedules */}
      <div className="card p-5 space-y-3">
        <h3 className="font-display text-base font-bold text-navy-900">Reminder Schedules ({schedules.length})</h3>
        {schedules.map((s) => (
          <div key={s.id} className="flex flex-wrap items-center justify-between gap-2 rounded border border-navy-900/10 p-3 text-xs">
            <div>
              <p className="font-bold text-navy-900">
                {s.medication_name} · {(s.reminder_times || []).join(", ")} ({s.timezone})
              </p>
              <p className="text-navy-900/60">
                {s.recurrence_type} · Start {s.start_date} {s.end_date ? `→ ${s.end_date}` : ""}
              </p>
              {s.review_flagged && (
                <p className="text-coral-700 font-semibold mt-0.5">⚠ {s.review_reason || "Flagged for authorized review"}</p>
              )}
            </div>
            <div className="flex items-center gap-2">
              <span className="pill bg-navy-900/5 text-[10px] font-bold">{s.status}</span>
              {canManage && s.status === "ACTIVE" && (
                <button type="button" onClick={() => handleAction(() => familyCareApi.pauseReminder(s.id))} className="btn-secondary !py-1 !px-2 text-[11px]">
                  Pause
                </button>
              )}
              {canManage && s.status === "PAUSED" && (
                <button type="button" onClick={() => handleAction(() => familyCareApi.resumeReminder(s.id))} className="btn-primary !py-1 !px-2 text-[11px]">
                  Resume
                </button>
              )}
              {canManage && (s.status === "ACTIVE" || s.status === "PAUSED") && (
                <button type="button" onClick={() => handleAction(() => familyCareApi.cancelReminder(s.id))} className="text-coral-600 font-semibold hover:underline text-[11px]">
                  Cancel
                </button>
              )}
            </div>
          </div>
        ))}
        {!schedules.length && <p className="text-xs text-navy-900/50 italic">No reminder schedules configured yet.</p>}
      </div>

      {pastOccurrences.length > 0 && (
        <div className="card p-5 space-y-2">
          <h3 className="font-display text-sm font-bold text-navy-900">Recent Reminder History</h3>
          {pastOccurrences.slice(0, 8).map((o) => (
            <div key={o.id} className="flex justify-between text-xs border-b border-navy-900/5 pb-1.5">
              <span>{o.medication_name} ({o.local_date} {o.local_time})</span>
              <span className="text-navy-900/70">
                {o.status} {o.acknowledgement_type ? `· ${o.acknowledgement_type}` : ""} {o.acknowledged_by_name ? `by ${o.acknowledged_by_name}` : ""}
              </span>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
