import { useEffect, useState } from "react";
import { Landmark, Search, X } from "lucide-react";
import { api } from "../../../service/api";
import { errorMessage, getFinanceViewers, setFinanceViewers } from "../../../service/onboardingPrompt2Service";

export const employeeLabel = (employee) => employee.full_name
  || [employee.first_name, employee.last_name].filter(Boolean).join(" ")
  || employee.email || `Employee #${employee.id}`;

/** The saved viewers as { id, name, active }; older servers only send the ids. */
export const viewersFrom = (result) => (Array.isArray(result?.viewers) ? result.viewers
  : (result?.employee_ids || []).map((id) => ({ id: Number(id), name: `Employee #${id}`, active: true })))
  .map((v) => ({ ...v, id: Number(v.id) }));

export default function FinanceViewersSetting() {
  const [open, setOpen] = useState(false);
  const [selected, setSelected] = useState([]);        // [{ id, name, active }]
  const [savedIds, setSavedIds] = useState("[]");
  const [canEdit, setCanEdit] = useState(true);
  const [query, setQuery] = useState("");
  const [results, setResults] = useState([]);
  const [searching, setSearching] = useState(false);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  const apply = (result) => {
    const list = viewersFrom(result);
    setSelected(list);
    setSavedIds(JSON.stringify(list.map((v) => v.id).sort((a, b) => a - b)));
    if (typeof result?.can_edit === "boolean") setCanEdit(result.can_edit);
  };

  const load = async () => {
    setLoading(true);
    setError("");
    try {
      apply(await getFinanceViewers());
    } catch (err) {
      setError(errorMessage(err, "Finance viewer settings could not be loaded."));
    } finally {
      setLoading(false);
    }
  };
  useEffect(() => { if (open) load(); }, [open]);

  // Search every active employee on the server (the old picker listed only the first 200, with no way to find the rest).
  useEffect(() => {
    if (!open || !canEdit) return undefined;
    let live = true;
    const timer = setTimeout(async () => {
      setSearching(true);
      try {
        const res = await api.get("/hr/employee-management/employees", {
          params: { per_page: 50, include_all_roles: true, status: "active", selectable: true, search: query.trim() || undefined } });
        if (live) setResults(Array.isArray(res?.items) ? res.items : Array.isArray(res) ? res : []);
      } catch (err) {
        if (live) setError(errorMessage(err, "Employees could not be searched."));
      } finally {
        if (live) setSearching(false);
      }
    }, 300);
    return () => { live = false; clearTimeout(timer); };
  }, [open, canEdit, query]);

  const ids = selected.map((v) => v.id);
  const dirty = JSON.stringify([...ids].sort((a, b) => a - b)) !== savedIds;
  const add = (employee) => setSelected((list) => (list.some((v) => v.id === Number(employee.id)) ? list
    : [...list, { id: Number(employee.id), name: employeeLabel(employee), active: true }]));
  const remove = (id) => setSelected((list) => list.filter((v) => v.id !== id));

  const save = async () => {
    setSaving(true);
    setError("");
    setNotice("");
    try {
      apply(await setFinanceViewers(ids));
      setNotice("Finance viewers saved. Only these people can reveal or verify bank and payroll details.");
    } catch (err) {
      setError(errorMessage(err, "Finance viewer settings could not be saved."));
    } finally {
      setSaving(false);
    }
  };

  const candidates = results.filter((e) => !ids.includes(Number(e.id)));

  return (
    <section id="finance-viewers" aria-label="Finance viewer settings" className="scroll-mt-24 rounded-2xl border border-gray-200/80 bg-white p-5 shadow-sm">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="flex min-w-0 items-start gap-3">
          <span className="grid h-9 w-9 shrink-0 place-items-center rounded-xl bg-blue-50 text-blue-600" aria-hidden="true"><Landmark className="h-5 w-5" /></span>
          <div className="min-w-0">
          <h2 className="text-base font-semibold text-gray-900">Finance viewers</h2>
          <p className="mt-1 text-sm text-gray-500">People who may see full (unmasked) bank and payroll details that new hires submit, and verify them. Everyone else sees only the last 4 digits. Changes are audited.</p>
          </div>
        </div>
        <button type="button" onClick={() => setOpen((current) => !current)} aria-expanded={open}
          className="inline-flex min-h-9 items-center rounded-xl border border-gray-200 bg-white px-4 py-2 text-sm font-medium text-gray-700 shadow-sm hover:bg-gray-50">
          {open ? "Hide finance viewer settings" : canEdit ? "Manage finance viewers" : "See finance viewers"}
        </button>
      </div>
      {open && (
        <div className="mt-4 space-y-4">
          {error && <p role="alert" className="rounded-xl border border-rose-200 bg-rose-50 p-3 text-sm text-rose-700">{error}</p>}
          {notice && <p role="status" className="rounded-xl border border-emerald-200 bg-emerald-50 p-3 text-sm text-emerald-800">{notice}</p>}
          {!canEdit && (
            <p className="rounded-xl border border-amber-200 bg-amber-50 p-3 text-sm text-amber-800">
              Only an organisation admin can change who sees bank details. Ask them to add or remove people here.
            </p>
          )}
          {loading ? <p className="text-sm text-gray-500">Loading finance viewers…</p> : (
            <>
              <div>
                <p className="mb-2 text-sm font-medium text-gray-700">Who can see bank details now</p>
                {selected.length ? (
                  <ul className="flex flex-wrap gap-2" aria-label="Finance viewers">
                    {selected.map((v) => (
                      <li key={v.id} className={`inline-flex items-center gap-1.5 rounded-full border px-3 py-1 text-sm ${v.active ? "border-blue-200 bg-blue-50 text-blue-800" : "border-amber-200 bg-amber-50 text-amber-800"}`}>
                        {v.name}{!v.active && <span className="text-xs">(no longer active)</span>}
                        {canEdit && (
                          <button type="button" onClick={() => remove(v.id)} aria-label={`Remove ${v.name}`}
                            className="rounded-full p-0.5 hover:bg-white/70"><X className="h-3.5 w-3.5" /></button>
                        )}
                      </li>
                    ))}
                  </ul>
                ) : <p className="text-sm text-gray-500">Nobody yet: everyone sees only the last 4 digits.</p>}
              </div>
              {canEdit && (
                <div>
                  <label className="relative block">
                    <span className="sr-only">Search employees</span>
                    <Search className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-gray-400" aria-hidden="true" />
                    <input type="search" value={query} onChange={(e) => setQuery(e.target.value)} placeholder="Search by name, e-mail or employee ID"
                      className="w-full rounded-xl border border-gray-200 py-2 pl-9 pr-3 text-sm focus:border-blue-400 focus:outline-none focus:ring-2 focus:ring-blue-100" />
                  </label>
                  <div className="mt-2 grid max-h-60 grid-cols-1 gap-1 overflow-auto rounded-xl border border-gray-100 p-2 sm:grid-cols-2">
                    {searching && !candidates.length ? <p className="px-2 py-2 text-sm text-gray-500">Searching…</p>
                      : candidates.length ? candidates.map((employee) => (
                        <button key={employee.id} type="button" onClick={() => add(employee)}
                          className="rounded-lg px-2 py-2 text-left text-sm text-gray-700 hover:bg-gray-50">+ {employeeLabel(employee)}</button>
                      )) : <p className="px-2 py-2 text-sm text-gray-500">{query.trim() ? "Nobody matches that search." : "No other active employees."}</p>}
                  </div>
                </div>
              )}
            </>
          )}
          {canEdit && (
            <div className="flex items-center justify-end gap-3">
              {dirty && <span className="text-sm text-amber-700">Unsaved changes.</span>}
              <button type="button" onClick={save} disabled={loading || saving || !dirty}
                className="inline-flex min-h-10 items-center rounded-xl bg-blue-600 px-4 py-2.5 text-sm font-semibold text-white shadow-sm hover:bg-blue-700 disabled:cursor-not-allowed disabled:opacity-50">
                {saving ? "Saving…" : "Save finance viewers"}
              </button>
            </div>
          )}
        </div>
      )}
    </section>
  );
}
