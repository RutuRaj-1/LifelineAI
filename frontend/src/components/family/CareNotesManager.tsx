import { useState } from "react";
import { ApiError, CareNoteItem, familyCareApi } from "../../lib/api";
import Banner from "../Banner";

interface Props {
  patientId: number;
  householdId?: number;
  canManage: boolean;
  notes: CareNoteItem[];
  onRefresh: () => void;
}

const CATEGORIES = ["GENERAL", "CARE_OBSERVATION", "APPOINTMENT_PREPARATION", "FOLLOW_UP", "DOCUMENTATION", "OTHER"];

export default function CareNotesManager({ patientId, householdId, canManage, notes, onRefresh }: Props) {
  const [title, setTitle] = useState("");
  const [content, setContent] = useState("");
  const [category, setCategory] = useState("CARE_OBSERVATION");
  const [visibility, setVisibility] = useState<"SHARED_CAREGIVERS" | "PRIVATE_AUTHOR">("SHARED_CAREGIVERS");
  const [filterCat, setFilterCat] = useState("");
  const [search, setSearch] = useState("");
  const [editingId, setEditingId] = useState<number | null>(null);
  const [editContent, setEditContent] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const visibleNotes = notes.filter((n) => {
    if (filterCat && n.category !== filterCat) return false;
    if (search.trim()) {
      const q = search.trim().toLowerCase();
      if (!n.title.toLowerCase().includes(q) && !n.content.toLowerCase().includes(q)) return false;
    }
    return true;
  });

  async function handleCreate(e: React.FormEvent) {
    e.preventDefault();
    if (!title.trim() || !content.trim()) return;
    setBusy(true);
    setError(null);
    try {
      await familyCareApi.createCareNote(patientId, {
        title: title.trim(),
        content: content.trim(),
        category,
        visibility,
        household_id: householdId,
      });
      setTitle("");
      setContent("");
      onRefresh();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to save care note");
    } finally {
      setBusy(false);
    }
  }

  async function handleSaveEdit(noteId: number) {
    if (!editContent.trim()) return;
    setError(null);
    try {
      await familyCareApi.updateCareNote(noteId, { content: editContent.trim() });
      setEditingId(null);
      setEditContent("");
      onRefresh();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to update note");
    }
  }

  async function handleArchive(noteId: number) {
    setError(null);
    try {
      await familyCareApi.archiveCareNote(noteId);
      onRefresh();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to archive note");
    }
  }

  return (
    <div className="space-y-5">
      <div className="rounded-lg border border-navy-900/10 bg-navy-900/[0.02] p-3 text-xs text-navy-900/75">
        <strong>Attribution Notice:</strong> Care notes record personal caregiver or patient observations and preparation
        points. They are not physician diagnoses or verified clinical facts.
      </div>

      {error && <Banner>{error}</Banner>}

      {canManage && (
        <form onSubmit={handleCreate} className="card p-5 space-y-3">
          <h3 className="font-display text-base font-bold text-navy-900">Add Caregiver / Personal Note</h3>
          <div className="grid gap-3 sm:grid-cols-3">
            <input className="input text-xs sm:col-span-2" required placeholder="Note title (e.g. Felt dizzy after lunch)" value={title} onChange={(e) => setTitle(e.target.value)} />
            <select className="input text-xs" value={category} onChange={(e) => setCategory(e.target.value)}>
              {CATEGORIES.map((c) => <option key={c} value={c}>{c.replace(/_/g, " ")}</option>)}
            </select>
          </div>
          <textarea className="input text-xs w-full" rows={3} required placeholder="Write personal observation or preparation note…" value={content} onChange={(e) => setContent(e.target.value)} />
          <div className="flex flex-wrap items-center justify-between gap-2">
            <select className="input text-xs w-56" value={visibility} onChange={(e) => setVisibility(e.target.value as "SHARED_CAREGIVERS" | "PRIVATE_AUTHOR")}>
              <option value="SHARED_CAREGIVERS">Shared with authorized caregivers</option>
              <option value="PRIVATE_AUTHOR">Private to me only</option>
            </select>
            <button type="submit" disabled={busy} className="btn-primary text-xs">
              {busy ? "Saving…" : "Save Note"}
            </button>
          </div>
        </form>
      )}

      <div className="card p-5 space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h3 className="font-display text-base font-bold text-navy-900">Care Notes ({visibleNotes.length})</h3>
          <div className="flex flex-wrap gap-2">
            <input className="input text-xs w-40" placeholder="Search notes…" value={search} onChange={(e) => setSearch(e.target.value)} />
            <select className="input text-xs w-40" value={filterCat} onChange={(e) => setFilterCat(e.target.value)}>
              <option value="">All Categories</option>
              {CATEGORIES.map((c) => <option key={c} value={c}>{c.replace(/_/g, " ")}</option>)}
            </select>
          </div>
        </div>

        {visibleNotes.map((n) => (
          <div key={n.id} className="rounded-lg border border-navy-900/10 p-3.5 text-xs space-y-1.5">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <span className="font-bold text-navy-900 text-sm">{n.title}</span>
              <div className="flex gap-1.5">
                <span className="pill bg-navy-900/5 text-[10px]">{n.category}</span>
                <span className="pill bg-amber-50 text-amber-900 text-[10px]">
                  {n.visibility === "PRIVATE_AUTHOR" ? "Private Note" : "Shared Caregivers"}
                </span>
              </div>
            </div>
            {editingId === n.id ? (
              <div className="space-y-2 pt-1">
                <textarea className="input text-xs w-full" rows={2} value={editContent} onChange={(e) => setEditContent(e.target.value)} />
                <div className="flex gap-2">
                  <button type="button" onClick={() => handleSaveEdit(n.id)} className="btn-primary !py-1 !px-2.5 text-xs">Save</button>
                  <button type="button" onClick={() => setEditingId(null)} className="btn-secondary !py-1 !px-2.5 text-xs">Cancel</button>
                </div>
              </div>
            ) : (
              <p className="text-navy-900/80 whitespace-pre-wrap">{n.content}</p>
            )}
            <div className="flex flex-wrap items-center justify-between gap-2 text-[11px] text-navy-900/55 pt-1 border-t border-navy-900/5">
              <span>Author: {n.created_by_name || `User #${n.created_by_user_id}`} · Updated {new Date(n.updated_at).toLocaleString()}</span>
              {canManage && editingId !== n.id && (
                <div className="flex gap-3">
                  <button type="button" onClick={() => { setEditingId(n.id); setEditContent(n.content); }} className="text-teal-700 font-semibold hover:underline">Edit</button>
                  <button type="button" onClick={() => handleArchive(n.id)} className="text-coral-600 font-semibold hover:underline">Archive</button>
                </div>
              )}
            </div>
          </div>
        ))}
        {!visibleNotes.length && <p className="text-xs text-navy-900/50 italic">No care notes match the current filter.</p>}
      </div>
    </div>
  );
}
