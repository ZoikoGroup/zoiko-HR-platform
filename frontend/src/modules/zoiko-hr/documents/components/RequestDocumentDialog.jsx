import { useEffect, useId, useRef, useState } from "react";
import { FilePlus2, Loader2, X } from "lucide-react";

export const DUE_OPTIONS = [[1, "Tomorrow"], [3, "In 3 days"], [7, "In a week"], [14, "In 2 weeks"], [30, "In 30 days"], ["", "No due date"]];
const STATE_NOTE = {
  not_uploaded: "not uploaded yet",
  approved: "approved: ask for a new copy",
  rejected: "rejected: ask for a new copy",
  reupload_requested: "new copy already asked for",
  expired: "expired: ask for a valid copy",
  pending_approval: "a copy is waiting for review",
};

/**
 * Ask ONE employee for ONE document (BUG-32): which document, a short message and when it is due. The employee is notified
 * (in the app and by email), it appears in their Documents to Action, and it closes by itself when they upload.
 *
 * @param {{ open: boolean, who: string, categories: Array<{id:number, name:string, status?:string, can_upload?:boolean,
 *           uploader?:string, request?: {state:string}|null}>, initialCategoryId?: number,
 *           onSubmit: (v: { categoryId:number, message?:string, dueInDays:number|null }) => Promise<any>, onClose: () => void }} props
 */
export default function RequestDocumentDialog({ open, who, categories = [], initialCategoryId, onSubmit, onClose }) {
  const titleId = useId();
  const [categoryId, setCategoryId] = useState("");
  const [message, setMessage] = useState("");
  const [due, setDue] = useState(7);
  const [errors, setErrors] = useState({});
  const [serverError, setServerError] = useState(null);
  const [busy, setBusy] = useState(false);
  const first = useRef(null);
  const closeRef = useRef(onClose);
  closeRef.current = onClose;

  useEffect(() => {
    if (!open) return undefined;
    setCategoryId(initialCategoryId ? String(initialCategoryId) : ""); setMessage(""); setDue(7);
    setErrors({}); setServerError(null); setBusy(false);
    const back = document.activeElement;
    first.current?.focus();
    const onKey = (e) => { if (e.key === "Escape") closeRef.current?.(); };
    document.addEventListener("keydown", onKey);
    return () => { document.removeEventListener("keydown", onKey); back?.focus?.(); };
  }, [open, initialCategoryId]);

  if (!open) return null;
  // only what the employee uploads themselves; a copy waiting for review or an open request can't be asked for again
  const options = categories.filter((c) => c.can_upload !== false && (c.uploader ? c.uploader === "employee" : true));
  const unavailable = (c) => c.status === "pending_approval" || ["waiting", "overdue"].includes(c.request?.state);
  const chosen = options.find((c) => String(c.id) === String(categoryId));

  const submit = async (e) => {
    e.preventDefault();
    const found = {};
    if (!chosen) found.categoryId = "Choose the document to ask for.";
    else if (unavailable(chosen)) found.categoryId = chosen.status === "pending_approval"
      ? "A copy is already waiting for review. Decide on it in Approval Workflow instead." : "This document was already requested.";
    if (message.length > 500) found.message = "Keep the message under 500 characters.";
    setErrors(found);
    if (Object.keys(found).length) return;
    setBusy(true);
    setServerError(null);
    try {
      await onSubmit({ categoryId: Number(categoryId), message: message.trim() || undefined, dueInDays: due === "" ? null : Number(due) });
      closeRef.current?.();
    } catch (err) {
      setServerError(err?.message || "That didn't work. Please try again.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4" onClick={onClose}>
      <form role="dialog" aria-modal="true" aria-labelledby={titleId} onSubmit={submit} noValidate onClick={(e) => e.stopPropagation()}
        className="w-full max-w-md rounded-2xl border border-gray-200/80 bg-white p-6 shadow-xl dark:border-[#334155] dark:bg-[#1e293b]">
        <div className="mb-1 flex items-start justify-between gap-3">
          <h2 id={titleId} className="flex items-center gap-2 text-lg font-semibold text-slate-900 dark:text-[#f1f5f9]">
            <FilePlus2 size={18} className="text-blue-600" aria-hidden="true" /> Request a document
          </h2>
          <button type="button" onClick={onClose} aria-label="Close" className="rounded-lg p-1 text-slate-500 hover:bg-slate-100">
            <X size={18} aria-hidden="true" />
          </button>
        </div>
        <p className="mb-4 text-sm text-slate-600">From <strong>{who}</strong>. They are notified and it appears in their Documents to Action until they upload it.</p>

        <label className="block text-sm font-medium text-slate-700" htmlFor={`${titleId}-cat`}>Document</label>
        <select id={`${titleId}-cat`} ref={first} value={categoryId} onChange={(e) => setCategoryId(e.target.value)} aria-invalid={Boolean(errors.categoryId)}
          className="mt-1.5 w-full rounded-lg border border-slate-200 px-3 py-2 text-sm dark:border-[#334155] dark:bg-[#0f172a]">
          <option value="">Choose a document…</option>
          {options.map((c) => (
            <option key={c.id} value={c.id} disabled={unavailable(c)}>
              {c.name}{c.status && STATE_NOTE[c.status] ? ` (${["waiting", "overdue"].includes(c.request?.state) ? "already requested" : STATE_NOTE[c.status]})` : ""}
            </option>
          ))}
        </select>
        {errors.categoryId && <p role="alert" className="mt-1 text-xs font-medium text-rose-700">{errors.categoryId}</p>}
        {chosen && chosen.status && chosen.status !== "not_uploaded" && !unavailable(chosen) && (
          <p className="mt-1 text-xs text-slate-500">They already have a copy; they will be asked to upload a new one.</p>
        )}

        <label className="mt-4 block text-sm font-medium text-slate-700" htmlFor={`${titleId}-due`}>Due</label>
        <select id={`${titleId}-due`} value={due} onChange={(e) => setDue(e.target.value === "" ? "" : Number(e.target.value))}
          className="mt-1.5 w-full rounded-lg border border-slate-200 px-3 py-2 text-sm dark:border-[#334155] dark:bg-[#0f172a]">
          {DUE_OPTIONS.map(([v, l]) => <option key={l} value={v}>{l}</option>)}
        </select>

        <label className="mt-4 block text-sm font-medium text-slate-700" htmlFor={`${titleId}-msg`}>Message (optional)</label>
        <textarea id={`${titleId}-msg`} rows={3} value={message} maxLength={500} onChange={(e) => setMessage(e.target.value)}
          placeholder="e.g. The current copy is blurred; please upload a clear scan." aria-invalid={Boolean(errors.message)}
          className="mt-1.5 w-full rounded-lg border border-slate-200 px-3 py-2 text-sm dark:border-[#334155] dark:bg-[#0f172a]" />
        <p className="mt-1 text-right text-[11px] text-slate-400">{message.length}/500</p>
        {errors.message && <p role="alert" className="text-xs font-medium text-rose-700">{errors.message}</p>}
        {serverError && <p role="alert" className="mt-3 rounded-lg bg-rose-50 px-3 py-2 text-sm text-rose-800">{serverError}</p>}

        <div className="mt-5 flex justify-end gap-2">
          <button type="button" onClick={onClose} className="rounded-xl border border-slate-200 px-4 py-2 text-sm font-semibold text-slate-700 hover:bg-slate-50">Cancel</button>
          <button type="submit" disabled={busy}
            className="inline-flex items-center gap-2 rounded-xl bg-blue-600 px-4 py-2 text-sm font-semibold text-white hover:bg-blue-700 disabled:opacity-60">
            {busy && <Loader2 size={16} className="animate-spin" aria-hidden="true" />} Send request
          </button>
        </div>
      </form>
    </div>
  );
}
