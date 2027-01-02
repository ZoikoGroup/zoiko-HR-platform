/*
 * Company Profile › Employment types: the organisation's own list of the kinds of staff it employs, and the only place they
 * are managed. Notice period rules, offers, new hires, employee records and engagement profiles all choose from it.
 * A type somebody uses can be renamed or deactivated, never removed.
 */
import { useEffect, useRef } from "react";
import { ArrowDown, ArrowUp, Plus, Trash2 } from "lucide-react";
import { StatusPill } from "../recruitment/ui";
import { newTypeId } from "../../../utils/employmentTypes";

const inputCls = "w-full rounded-xl border border-gray-200 bg-white px-3 py-2 text-sm text-gray-900 focus:border-blue-400 focus:outline-none focus:ring-2 focus:ring-blue-100";
const iconBtn = "grid h-8 w-8 place-items-center rounded-lg text-gray-500 hover:bg-gray-100 hover:text-gray-800 focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-500 disabled:opacity-30 disabled:hover:bg-transparent";
const USES = [["employees", "employee"], ["hires", "new hire"], ["offers", "offer"], ["requisitions", "requisition"], ["profiles", "engagement profile"], ["rules", "notice rule"]];

/** "2 employees, 1 notice rule", or "" when the type is not used. */
export const usedBy = (counts) => USES.filter(([k]) => counts?.[k]).map(([k, label]) => `${counts[k]} ${label}${counts[k] === 1 ? "" : "s"}`).join(", ");

export default function EmploymentTypes({ types, rules, options, onChange, error }) {
  const list = Array.isArray(types) ? types : [];
  const bases = options?.bases || [];
  const suggestions = (options?.suggestions || []).filter((s) => !list.some((t) => t.id === s.id
    || String(t.name || "").trim().toLowerCase() === s.name.toLowerCase()));
  const justAdded = useRef(null);
  useEffect(() => {                                         // the cursor goes to the name of a type added by hand
    if (!justAdded.current) return;
    document.getElementById(`et-name-${justAdded.current}`)?.focus();
    justAdded.current = null;
  });
  const update = (i, patch) => onChange(list.map((t, j) => (j === i ? { ...t, ...patch } : t)));
  const move = (i, by) => {
    const next = [...list];
    [next[i], next[i + by]] = [next[i + by], next[i]];
    onChange(next);
  };
  const addOwn = () => {
    const id = newTypeId();
    justAdded.current = id;
    onChange([...list, { id, name: "", basis: "full_time", active: true }]);
  };
  // rules as they are in the form now; everything else as it is saved
  const counts = (t) => ({ ...(options?.usage?.[t.id] || {}), rules: (rules || []).filter((r) => r.employee_type === t.id).length });

  return (
    <div id="cp-employment_types">
      {list.length === 0 && (
        <p className="rounded-xl border border-dashed border-gray-300 px-3 py-3 text-sm text-gray-500">
          No employment types yet. Add the ones your organisation uses.
        </p>
      )}
      {list.length > 0 && (
        <div className="mb-2 hidden gap-2 px-3 text-xs font-semibold text-gray-600 md:grid md:grid-cols-[minmax(0,1.4fr)_minmax(0,1fr)_84px_200px]" aria-hidden="true">
          <span>Name</span><span>Counts as</span><span>Status</span><span />
        </div>
      )}
      <ul className="space-y-2">
        {list.map((t, i) => {
          const n = counts(t);
          const used = usedBy(n);
          const fixed = !!usedBy({ ...n, rules: 0 });
          const active = t.active !== false;
          const name = String(t.name || "").trim() || `Employment type ${i + 1}`;
          return (
            <li key={t.id} className="grid items-center gap-2 rounded-xl border border-gray-200 bg-white p-3 md:grid-cols-[minmax(0,1.4fr)_minmax(0,1fr)_84px_200px]">
              <input id={`et-name-${t.id}`} aria-label={`Employment type ${i + 1}: name`} className={inputCls} maxLength={60} value={t.name || ""}
                placeholder="e.g. Seasonal employees" onChange={(e) => update(i, { name: e.target.value })} />
              <select aria-label={`Employment type ${i + 1}: counts as`} className={`${inputCls} disabled:bg-gray-50 disabled:text-gray-500`} value={t.basis}
                disabled={fixed} title={fixed ? "People or records use this type, so what it counts as cannot change." : undefined}
                onChange={(e) => update(i, { basis: e.target.value })}>
                {bases.map((b) => <option key={b.value} value={b.value}>{b.label}</option>)}
              </select>
              <span>{active ? <StatusPill tone="green">Active</StatusPill> : <StatusPill tone="gray">Inactive</StatusPill>}</span>
              <span className="flex items-center gap-0.5 md:justify-end">
                <button type="button" className={iconBtn} disabled={i === 0} aria-label={`Move ${name} up`} onClick={() => move(i, -1)}><ArrowUp className="h-4 w-4" /></button>
                <button type="button" className={iconBtn} disabled={i === list.length - 1} aria-label={`Move ${name} down`} onClick={() => move(i, 1)}><ArrowDown className="h-4 w-4" /></button>
                <button type="button" aria-label={`${active ? "Deactivate" : "Activate"} ${name}`} onClick={() => update(i, { active: !active })}
                  className="rounded-lg px-2 py-1.5 text-xs font-medium text-blue-700 hover:bg-blue-50 focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-500">
                  {active ? "Deactivate" : "Activate"}
                </button>
                <button type="button" className={iconBtn} disabled={!!used} aria-label={`Remove ${name}`}
                  title={used ? "In use: deactivate it instead" : "Remove"} onClick={() => onChange(list.filter((_, j) => j !== i))}>
                  <Trash2 className="h-4 w-4" />
                </button>
              </span>
              {(used || !active) && (
                <p className="text-xs text-gray-500 md:col-span-4">
                  {used && `Used by ${used}. `}
                  {!active && "Cannot be chosen any more; people and rules already on it keep it."}
                </p>
              )}
            </li>
          );
        })}
      </ul>
      {error && <p id="cp-employment_types-err" role="alert" className="mt-2 text-xs text-rose-600">{error}</p>}
      <div className="mt-3 flex flex-wrap items-center gap-2" role="group" aria-label="Add an employment type">
        {suggestions.map((s) => (
          <button key={s.id} type="button" onClick={() => onChange([...list, { ...s }])}
            className="inline-flex items-center gap-1.5 rounded-full border border-gray-200 bg-white px-3 py-1.5 text-sm text-gray-700 hover:border-blue-300 focus:outline-none focus:ring-2 focus:ring-blue-200">
            <Plus className="h-3.5 w-3.5" aria-hidden="true" />{s.name}
          </button>
        ))}
        <button type="button" onClick={addOwn}
          className="inline-flex items-center gap-1.5 rounded-xl border border-blue-200 bg-white px-3 py-2 text-sm font-medium text-blue-700 hover:bg-blue-50">
          <Plus className="h-4 w-4" aria-hidden="true" />Add your own type
        </button>
      </div>
    </div>
  );
}
