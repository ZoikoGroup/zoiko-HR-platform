/*
 * What the Organization Chart's tabs share: the edit button, a person's card, the coloured boxes and the search box.
 * Colours come from components/ui/kpiTheme, one per department (departmentTones), so a department looks the same everywhere.
 */
import { memo } from "react";
import { AlertTriangle, Pencil, Search, Users } from "lucide-react";
import { kpiTheme } from "../../../components/ui/kpiTheme";
import { Avatar, StatusPill } from "../recruitment/ui";

const ring = "focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-500";

export function EditButton({ label, onClick, compact }) {
  return (
    <button type="button" onClick={onClick} aria-label={`Edit ${label}`} title={`Edit ${label}`}
      className={`relative z-10 inline-flex shrink-0 items-center gap-1 rounded-lg border border-slate-200 bg-white text-xs font-medium text-slate-600 shadow-sm transition hover:border-blue-300 hover:bg-blue-600 hover:text-white ${ring} ${compact ? "p-1.5" : "px-2.5 py-1.5"}`}>
      <Pencil className="h-3.5 w-3.5" aria-hidden="true" />{!compact && <span>Edit</span>}
    </button>
  );
}

export function SearchBox({ label, placeholder, value, onChange }) {
  return (
    <div className="relative min-w-0 flex-1">
      <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400" aria-hidden="true" />
      <input type="search" aria-label={label} value={value} onChange={(e) => onChange(e.target.value)} placeholder={placeholder}
        className="w-full rounded-xl border border-slate-200 bg-white py-2.5 pl-9 pr-3 text-sm text-slate-900 placeholder:text-slate-400 focus:border-blue-400 focus:outline-none focus:ring-2 focus:ring-blue-100" />
    </div>
  );
}

/** A light coloured box across the full width: a heading row, then whatever is in it. */
export function ToneBox({ tone, children, className = "", ...rest }) {
  return <section {...rest} className={`min-w-0 rounded-2xl border p-3 shadow-[0_2px_10px_rgba(10,17,40,0.04)] sm:p-4 ${kpiTheme(tone).card} ${className}`}>{children}</section>;
}

export const cardGrid = "grid grid-cols-1 gap-3 sm:grid-cols-2 xl:grid-cols-3 min-[1700px]:grid-cols-4";
export const Off = () => <StatusPill tone="gray">Not in use</StatusPill>;

/** One person. The whole card opens their details; `state` is how it takes part in a hovered line or a search. */
export const PersonCard = memo(function PersonCard({ person, department, team, tone = "slate", state = "", edit, blocked, onOpen, onEdit, onHover, className = "" }) {
  const t = kpiTheme(tone);
  const look = { on: "border-blue-400 shadow-md ring-2 ring-blue-200", hit: "border-amber-400 ring-2 ring-amber-200", dim: "border-slate-200 opacity-40" }[state] || "border-slate-200";
  return (
    <div onMouseEnter={onHover && (() => onHover(person.id))} onMouseLeave={onHover && (() => onHover(null))}
      onFocus={onHover && (() => onHover(person.id))} onBlur={onHover && (() => onHover(null))}
      className={`group relative flex min-w-0 flex-col overflow-hidden rounded-xl border bg-white text-left shadow-sm transition-all duration-200 hover:-translate-y-0.5 hover:border-blue-400 hover:shadow-lg motion-reduce:transform-none motion-reduce:transition-none dark:bg-slate-800 ${look} ${className}`}>
      <span aria-hidden="true" className={`h-1 w-full ${t.bar}`} />
      <div className="flex min-w-0 flex-1 items-start gap-2.5 p-3">
        <Avatar name={person.name} size="md" />
        <div className="min-w-0 flex-1">
          <button type="button" onClick={() => onOpen(person.id)} aria-label={`See ${person.name}'s details`}
            className="block w-full break-words text-left text-sm font-semibold leading-snug text-slate-900 after:absolute after:inset-0 after:rounded-xl focus:outline-none focus-visible:after:ring-2 focus-visible:after:ring-inset focus-visible:after:ring-blue-500 dark:text-white">{person.name}</button>
          <p className="mt-0.5 break-words text-xs text-slate-600 dark:text-slate-300">{person.job_title || "No position yet"}</p>
        </div>
        {edit && <EditButton label={person.name} compact onClick={() => onEdit(person.id)} />}
      </div>
      <div className="flex flex-wrap items-center gap-1.5 px-3 pb-3">
        <span className={`inline-flex max-w-full items-center gap-1.5 rounded-md px-2 py-0.5 text-[11px] font-medium ${t.track} ${t.accent}`}>
          <span aria-hidden="true" className={`h-1.5 w-1.5 shrink-0 rounded-full ${t.bar}`} /><span className="truncate">{department || "No department"}{team ? ` · ${team}` : ""}</span>
        </span>
        {person.reports > 0 && <span className="inline-flex items-center gap-1 text-[11px] font-medium text-slate-500 dark:text-slate-300" title={`${person.reports} report to ${person.name}`}><Users className="h-3 w-3" aria-hidden="true" />{person.reports}<span className="sr-only"> report to them</span></span>}
        {person.leaving && <StatusPill tone="amber">Leaving</StatusPill>}
        {blocked && <StatusPill tone="amber" icon={AlertTriangle}>Cannot approve yet</StatusPill>}
      </div>
    </div>
  );
});
