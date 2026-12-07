import { useState } from "react";
import { ApiError, CareTaskItem, familyCareApi, HouseholdAccountMembershipItem } from "../../lib/api";
import Banner from "../Banner";

interface Props {
  patientId: number;
  householdId?: number;
  canManage: boolean;
  canComplete: boolean;
  tasks: CareTaskItem[];
  householdAccounts: HouseholdAccountMembershipItem[];
  onRefresh: () => void;
}

const CATEGORIES = ["CAREGIVING_SUPPORT", "DOCUMENT_UPLOAD", "APPOINTMENT_COORDINATION", "RECORD_REVIEW", "FOLLOW_UP", "OTHER"];
const PRIORITIES = ["LOW", "NORMAL", "HIGH", "URGENT"];

export default function CareTasksManager({
  patientId,
  householdId,
  canManage,
  canComplete,
  tasks,
  householdAccounts,
  onRefresh,
}: Props) {
  const [title, setTitle] = useState("");
  const [description, setDescription] = useState("");
  const [category, setCategory] = useState("CAREGIVING_SUPPORT");
  const [priority, setPriority] = useState("NORMAL");
  const [assigneeId, setAssigneeId] = useState("");
  const [dueLocal, setDueLocal] = useState("");
  const [statusFilter, setStatusFilter] = useState("OPEN");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const visible = tasks.filter((t) => {
    if (statusFilter === "OPEN") return t.status === "PENDING" || t.status === "IN_PROGRESS";
    if (statusFilter === "COMPLETED") return t.status === "COMPLETED";
    if (statusFilter === "CANCELLED") return t.status === "CANCELLED";
    return true;
  });

  async function handleCreate(e: React.FormEvent) {
    e.preventDefault();
    if (!title.trim()) return;
    setBusy(true);
    setError(null);
    try {
      await familyCareApi.createCareTask(patientId, {
        title: title.trim(),
        description: description.trim() || undefined,
        category,
        priority,
        assigned_to_user_id: assigneeId ? Number(assigneeId) : undefined,
        household_id: householdId,
        due_at: dueLocal ? new Date(dueLocal).toISOString() : undefined,
      });
      setTitle("");
      setDescription("");
      setAssigneeId("");
      setDueLocal("");
      onRefresh();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not create care task");
    } finally {
      setBusy(false);
    }
  }

  async function handleComplete(taskId: number) {
    setError(null);
    try {
      await familyCareApi.completeCareTask(taskId);
      onRefresh();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not complete task");
    }
  }

  async function handleCancel(taskId: number) {
    setError(null);
    try {
      await familyCareApi.updateCareTask(taskId, { status: "CANCELLED" });
      onRefresh();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not cancel task");
    }
  }

  return (
    <div className="space-y-5">
      {error && <Banner>{error}</Banner>}

      {canManage && (
        <form onSubmit={handleCreate} className="card p-5 space-y-3">
          <h3 className="font-display text-base font-bold text-navy-900">Create Care Responsibility Task</h3>
          <div className="grid gap-3 sm:grid-cols-3">
            <input className="input text-xs sm:col-span-2" required placeholder="Task title (e.g. Upload latest lab report)" value={title} onChange={(e) => setTitle(e.target.value)} />
            <select className="input text-xs" value={category} onChange={(e) => setCategory(e.target.value)}>
              {CATEGORIES.map((c) => <option key={c} value={c}>{c.replace(/_/g, " ")}</option>)}
            </select>
          </div>
          <div className="grid gap-3 sm:grid-cols-3">
            <select className="input text-xs" value={assigneeId} onChange={(e) => setAssigneeId(e.target.value)}>
              <option value="">Assign to authorized caregiver (optional)…</option>
              {householdAccounts.map((a) => (
                <option key={a.user_id} value={a.user_id}>{a.user_name || a.user_email}</option>
              ))}
            </select>
            <select className="input text-xs" value={priority} onChange={(e) => setPriority(e.target.value)}>
              {PRIORITIES.map((p) => <option key={p} value={p}>{p}</option>)}
            </select>
            <input type="datetime-local" className="input text-xs" value={dueLocal} onChange={(e) => setDueLocal(e.target.value)} />
          </div>
          <input className="input text-xs" placeholder="Instructions or handoff details (optional)" value={description} onChange={(e) => setDescription(e.target.value)} />
          <button type="submit" disabled={busy} className="btn-primary text-xs">
            {busy ? "Creating…" : "Create Care Task"}
          </button>
        </form>
      )}

      <div className="card p-5 space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h3 className="font-display text-base font-bold text-navy-900">Care Tasks ({visible.length})</h3>
          <div className="flex gap-1.5 text-xs">
            {["OPEN", "COMPLETED", "CANCELLED", "ALL"].map((st) => (
              <button key={st} type="button" onClick={() => setStatusFilter(st)} className={`btn !py-1 !px-2.5 text-xs ${statusFilter === st ? "btn-primary" : "btn-secondary"}`}>
                {st}
              </button>
            ))}
          </div>
        </div>

        {visible.map((t) => (
          <div key={t.id} className="rounded-lg border border-navy-900/10 p-3.5 text-xs space-y-1.5">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <span className="font-bold text-navy-900 text-sm">{t.title}</span>
              <div className="flex flex-wrap gap-1.5">
                {t.is_overdue && (
                  <span className="pill bg-coral-100 text-coral-800 text-[10px] font-bold">Past Due Date</span>
                )}
                <span className="pill bg-navy-900/5 text-[10px]">{t.priority}</span>
                <span className="pill bg-teal-50 text-teal-800 text-[10px] font-bold">{t.status}</span>
              </div>
            </div>
            {t.description && <p className="text-navy-900/75">{t.description}</p>}
            <p className="text-[11px] text-navy-900/55">
              Category: {t.category.replace(/_/g, " ")}
              {t.assigned_to_name && ` · Assigned to ${t.assigned_to_name}`}
              {t.due_at && ` · Due ${new Date(t.due_at).toLocaleString()}`}
              {t.completed_by_name && ` · Completed by ${t.completed_by_name}`}
            </p>
            {(t.status === "PENDING" || t.status === "IN_PROGRESS") && (
              <div className="flex gap-3 pt-1">
                {(canComplete || canManage) && (
                  <button type="button" onClick={() => handleComplete(t.id)} className="btn-primary !py-1 !px-2.5 text-xs">
                    Mark Completed
                  </button>
                )}
                {canManage && (
                  <button type="button" onClick={() => handleCancel(t.id)} className="text-coral-600 font-semibold hover:underline">
                    Cancel
                  </button>
                )}
              </div>
            )}
          </div>
        ))}
        {!visible.length && <p className="text-xs text-navy-900/50 italic">No tasks in this category.</p>}
      </div>
    </div>
  );
}
