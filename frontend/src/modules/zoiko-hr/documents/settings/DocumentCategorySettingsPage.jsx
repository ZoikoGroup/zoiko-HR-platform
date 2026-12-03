import { useRef, useState } from "react";
import { Check, Loader2, Plus, Trash2 } from "lucide-react";
import { OrganizationDocumentsLayout } from "../ui";
import SectionState from "../components/SectionState";
import DocsBreadcrumb from "../components/DocsBreadcrumb";
import { useCreateEmployeeCategory, useDeleteEmployeeCategory, useEmployeeCategories, useUpdateEmployeeCategory } from "../hooks/useEmployeeDocuments";

/**
 * Employee document categories (docs/new_docs/ZHR-DOCS-ARCH-001 §17 A5): which containers exist, which are required,
 * which need an expiry date and which identity-number check (by jurisdiction) applies. Built-in containers can be turned
 * off but not deleted; identity, address and education uploads always need a person to approve them.
 */
export default function DocumentCategorySettingsPage() {
  const query = useEmployeeCategories();
  const update = useUpdateEmployeeCategory();
  const create = useCreateEmployeeCategory();
  const remove = useDeleteEmployeeCategory();
  const [newName, setNewName] = useState("");
  const [error, setError] = useState(null);

  // Per-row save state (BUG-14): "saving" while the request runs, then "saved" for a moment, so a tick is never in doubt.
  const [rowState, setRowState] = useState({});
  const inflight = useRef({});
  const timers = useRef({});
  const mark = (id, state) => setRowState((s) => ({ ...s, [id]: state }));
  const save = async (id, data) => {
    setError(null);
    clearTimeout(timers.current[id]);
    inflight.current[id] = (inflight.current[id] || 0) + 1;
    mark(id, "saving");
    try {
      await update.mutateAsync({ id, data });
      inflight.current[id] -= 1;
      if (!inflight.current[id]) {
        mark(id, "saved");
        timers.current[id] = setTimeout(() => mark(id, null), 2000);
      }
    } catch (e) {
      inflight.current[id] -= 1;
      mark(id, "error");
      setError(e?.message || "That change was not saved, so it has been put back.");
    }
  };
  const existing = query.data?.items || [];
  const duplicate = Boolean(newName.trim()) && existing.some((c) => (c.name || "").trim().toLowerCase() === newName.trim().toLowerCase());
  const canAdd = Boolean(newName.trim()) && !duplicate && !create.isPending;
  const add = async (e) => {
    e.preventDefault();
    if (!canAdd) return;
    setError(null);
    try { await create.mutateAsync({ name: newName.trim(), is_required: false }); setNewName(""); } catch (err) { setError(err?.message || "The category was not added."); }
  };
  const del = async (c) => {
    setError(null);
    try { await remove.mutateAsync(c.id); } catch (e) { setError(e?.message || "The category was not deleted."); }
  };

  return (
    <OrganizationDocumentsLayout title="Category Settings" subtitle="Manage the document categories employees upload into: which are required, which need an expiry date, and which are active.">
      <div className="space-y-5">
        <DocsBreadcrumb items={[{ label: "Documents", to: "/zoiko-hr/documents" }, { label: "Employee Documents", to: "/zoiko-hr/documents/employees" }, { label: "Categories" }]} />
        {error && <p role="alert" className="rounded-xl bg-rose-50 px-4 py-2 text-sm text-rose-800">{error}</p>}
        <SectionState query={query} label="Loading categories" isEmpty={(d) => !d?.items?.length} empty={{ title: "No categories" }}>
          {(data) => (
            <div className="overflow-x-auto rounded-2xl border border-gray-200/80 bg-white shadow-sm dark:border-[#334155] dark:bg-[#1e293b]">
              <table className="min-w-full text-sm">
                <thead className="bg-slate-50 text-left text-xs uppercase tracking-wide text-slate-500">
                  <tr><th className="px-4 py-3">Category</th><th className="px-4 py-3">Required</th><th className="px-4 py-3">Needs expiry date</th>
                    <th className="px-4 py-3">Active</th><th className="px-4 py-3"><span className="sr-only">Delete</span></th></tr>
                </thead>
                <tbody className="divide-y divide-gray-100">
                  {data.items.map((c) => (
                    <tr key={c.id}>
                      <td className="px-4 py-3">
                        <p className="font-medium text-slate-900 dark:text-[#f1f5f9]">{c.name}</p>
                        <p className="text-xs text-slate-500">{c.uploader === "employee" ? "Employees upload" : "Issued by HR"}
                          {c.human_approval_required && " · Always reviewed by a person"}</p>
                        {/* BUG-19: the identity-number check is shown only where it matters (Identity Proof), or where one is
                            already switched on so it can be turned off; there is no column for it any more. */}
                        {(c.key === "identity_proof" || c.id_number_field) && (
                          <label className="mt-1.5 flex items-center gap-2 text-xs text-slate-600">
                            <span>ID number check</span>
                            <select aria-label={`${c.name} identity-number check`} value={c.id_number_field || ""} onChange={(e) => save(c.id, { id_number_field: e.target.value || "" })}
                              title="Checks the ID number typed with the upload has the right format"
                              className="cursor-pointer rounded-md border border-slate-300 bg-white px-2 py-0.5 text-xs transition-colors hover:border-blue-400 focus:border-blue-600 focus:outline-none focus:ring-2 focus:ring-blue-200">
                              <option value="">None</option>
                              {data.id_number_checks.map((k) => <option key={k.key} value={k.key}>{k.label}</option>)}
                            </select>
                          </label>
                        )}
                        <p role="status" aria-live="polite" className="mt-0.5 h-4 text-xs">
                          {rowState[c.id] === "saving" && <span className="inline-flex items-center gap-1 text-slate-500"><Loader2 size={12} className="animate-spin" aria-hidden="true" />Saving…</span>}
                          {rowState[c.id] === "saved" && <span className="inline-flex items-center gap-1 text-emerald-600"><Check size={12} aria-hidden="true" />Saved</span>}
                          {rowState[c.id] === "error" && <span className="text-rose-600">Not saved</span>}
                        </p>
                      </td>
                      <td className="px-4 py-3"><input type="checkbox" className="h-4 w-4 cursor-pointer" aria-label={`${c.name} is required`} checked={c.is_required} onChange={(e) => save(c.id, { is_required: e.target.checked })} /></td>
                      <td className="px-4 py-3"><input type="checkbox" className="h-4 w-4 cursor-pointer" aria-label={`${c.name} needs an expiry date`} checked={c.requires_expiry} onChange={(e) => save(c.id, { requires_expiry: e.target.checked })} /></td>
                      <td className="px-4 py-3"><input type="checkbox" className="h-4 w-4 cursor-pointer" aria-label={`${c.name} is active`} checked={c.is_active} onChange={(e) => save(c.id, { is_active: e.target.checked })} /></td>
                      <td className="px-4 py-3">
                        {!c.is_system && (
                          <button type="button" onClick={() => del(c)} aria-label={`Delete ${c.name}`} className="rounded-lg p-1.5 text-rose-700 hover:bg-rose-50"><Trash2 size={16} aria-hidden="true" /></button>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </SectionState>
        {/* BUG-15: the button is greyed (not a faded blue) only while there is nothing to add, and says why. */}
        <form onSubmit={add} className="flex flex-wrap items-start gap-3">
          <label className="min-w-[240px] flex-1 text-sm">
            <span className="block text-xs font-semibold text-slate-700 dark:text-slate-300">New category</span>
            <input value={newName} onChange={(e) => setNewName(e.target.value)} maxLength={120} placeholder="e.g. Work permit"
              aria-describedby="new-category-help"
              className="mt-1 w-full rounded-lg border-[1.5px] border-slate-400 bg-white px-3 py-2 text-sm text-slate-900 shadow-sm placeholder:text-slate-400 transition-colors hover:border-blue-400 focus:border-blue-600 focus:outline-none focus:ring-2 focus:ring-blue-200 dark:border-slate-500 dark:bg-[#0f172a] dark:text-[#f1f5f9] dark:hover:border-blue-400 dark:focus:border-blue-400" />
            <span id="new-category-help" className={`mt-1 block text-xs ${duplicate ? "text-rose-600" : "text-slate-500"}`}>
              {duplicate ? `A category called "${newName.trim()}" already exists.`
                : newName.trim() ? "Press Add category or Enter to add it." : "Enter a category name to enable Add category."}
            </span>
          </label>
          <button type="submit" disabled={!canAdd}
            title={canAdd ? `Add "${newName.trim()}"` : duplicate ? "That category already exists" : "Enter a category name to enable"}
            className={`mt-5 inline-flex items-center gap-2 rounded-xl px-4 py-2 text-sm font-semibold transition-colors focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-300 ${
              canAdd ? "cursor-pointer bg-blue-600 text-white shadow-sm hover:bg-blue-700"
                : create.isPending ? "cursor-wait bg-blue-600 text-white"
                : "cursor-not-allowed border border-slate-200 bg-slate-100 text-slate-400"}`}>
            {create.isPending ? <Loader2 size={16} className="animate-spin" aria-hidden="true" /> : <Plus size={16} aria-hidden="true" />}
            {create.isPending ? "Adding…" : "Add category"}
          </button>
        </form>
      </div>
    </OrganizationDocumentsLayout>
  );
}
