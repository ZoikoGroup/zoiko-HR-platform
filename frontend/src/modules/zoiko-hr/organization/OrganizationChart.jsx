/*
 * Organization Chart: the one place to set up departments, teams, positions and who reports to whom. Every other screen
 * (Company Profile, employee records, recruitment, onboarding, assets, learning) reads these same records.
 * HR admins and organization admins edit; a manager sees the chart only.
 */
import { useCallback, useEffect, useState } from "react";
import { AlertTriangle, ArrowRight, BadgeCheck, Building2, CheckCircle2, GitBranch, Link2, Loader2, Plus, X } from "lucide-react";
import SearchableSelect from "../../../components/SearchableSelect";
import { getOrgStructure, getStructureMatches, resolveStructureMatch } from "../../../service/hrService";
import { notifyDepartmentsUpdated } from "../departments/DepartmentLayout";
import { KPI_CARD, KPI_ICON, KPI_VALUE, kpiTheme } from "../../../components/ui/kpiTheme";
import { peopleText } from "../../../utils/orgStructure";
import { Card, EmptyState, PrimaryButton, SecondaryButton } from "../recruitment/ui";
import { Departments, Positions } from "./boards";
import { DepartmentDialog, PersonDialog, PositionDialog, TeamDialog, saidBy } from "./dialogs";
import ReportingLines from "./ReportingLines";

// ── names to match ──────────────────────────────────────────────────────────────────────────────────────────────────

const KIND = { department: ["department", "departments"], team: ["team", "teams"], designation: ["position", "positions"] };

function MatchRow({ row, structure, onDone }) {
  const manager = row.kind === "manager";
  const [target, setTarget] = useState(row.suggestion ? String(row.suggestion.id) : "");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [one, many] = KIND[row.kind] || ["manager", "people"];
  const send = async (payload, message) => {
    setBusy(true);
    setError("");
    try {
      await resolveStructureMatch({ kind: row.kind, name: row.name, ...(manager ? { employee_id: row.employee_id } : {}), ...payload });
      onDone(message);
    } catch (e) {
      setError(saidBy(e, "This could not be saved. Try again."));
      setBusy(false);
    }
  };
  if (manager) {
    return (
      <li className="rounded-2xl border border-amber-200/80 bg-gradient-to-br from-amber-50 to-white p-4 shadow-sm">
        <p className="text-sm text-gray-900"><strong className="font-semibold">{row.name}</strong>: who is their manager?</p>
        <p className="mt-0.5 text-xs text-gray-500">Their record says {row.current || "nobody"}. An older chart entry says {row.suggestion.name}.</p>
        {error && <p role="alert" className="mt-2 text-xs text-rose-600">{error}</p>}
        <div className="mt-2 flex flex-wrap gap-2">
          <PrimaryButton disabled={busy} onClick={() => send({ target_id: row.suggestion.id }, `${row.name} now reports to ${row.suggestion.name}.`)}>Use {row.suggestion.name}</PrimaryButton>
          <SecondaryButton disabled={busy} onClick={() => send({}, `${row.name}'s record was kept as it is.`)}>Keep {row.current || "no manager"}</SecondaryButton>
        </div>
      </li>
    );
  }
  const records = { department: structure.departments, team: structure.teams, designation: structure.positions }[row.kind].filter((r) => r.is_active);
  const id = `match-${row.kind}-${row.name}`;
  const chosen = records.find((r) => String(r.id) === target);
  return (
    <li className="rounded-2xl border border-amber-200/80 bg-gradient-to-br from-amber-50 to-white p-4 shadow-sm">
      <p className="text-sm text-gray-900"><strong className="break-words font-semibold">“{row.name}”</strong> is not one of your {many}</p>
      <p className="mt-0.5 text-xs text-gray-500">Used in {row.where.map((w) => `${w.label} (${w.count})`).join(", ")}</p>
      {error && <p role="alert" className="mt-2 text-xs text-rose-600">{error}</p>}
      <div className="mt-2 flex flex-wrap items-end gap-2">
        {records.length > 0 && (
          <>
            <div className="w-full sm:w-64">
              <label htmlFor={id} className="mb-1 block text-xs font-medium text-gray-600">It is the same as</label>
              <SearchableSelect id={id} value={target} onChange={setTarget} placeholder={`Choose a ${one}`} listLabel={many} searchPlaceholder={`Type a ${one}`}
                options={records.map((r) => ({ value: String(r.id), label: r.name ?? r.title }))} className="w-full rounded-xl border border-gray-200 bg-white px-3 py-2 text-sm" />
            </div>
            <PrimaryButton icon={Link2} disabled={busy || !chosen} onClick={() => send({ target_id: Number(target) }, `“${row.name}” now uses ${chosen.name ?? chosen.title}.`)}>Use this {one}</PrimaryButton>
          </>
        )}
        <SecondaryButton icon={Plus} disabled={busy} onClick={() => send({ create: true }, `“${row.name}” was added to your ${many}.`)}>Add as a new {one}</SecondaryButton>
      </div>
    </li>
  );
}

function Matches({ structure, onDone }) {
  const [rows, setRows] = useState(null);
  const [error, setError] = useState("");
  useEffect(() => {
    let live = true;
    getStructureMatches().then((r) => live && setRows(r || [])).catch((e) => live && setError(saidBy(e, "The names could not be loaded.")));
    return () => { live = false; };
  }, [structure]);
  return (
    <Card title="Names to match">
      <p className="mb-4 text-sm text-gray-600">These names were typed in before, and we could not tell which department, team or position they mean. Choose the right one, or add it as new. Nothing is changed until you do.</p>
      {error ? <p role="alert" className="text-sm text-rose-600">{error}</p>
        : rows === null ? <p className="flex items-center gap-2 text-sm text-gray-500"><Loader2 className="h-4 w-4 animate-spin" />Loading…</p>
        : rows.length === 0 ? <EmptyState icon={CheckCircle2} title="Everything is matched" />
        : <ul className="grid gap-3 xl:grid-cols-2">{rows.map((r) => <MatchRow key={`${r.kind}-${r.employee_id || ""}-${r.name}`} row={r} structure={structure} onDone={onDone} />)}</ul>}
    </Card>
  );
}

// ── the page ────────────────────────────────────────────────────────────────────────────────────────────────────────

const TABS = [["people", "Reporting lines", GitBranch, "blue"], ["departments", "Departments and teams", Building2, "violet"], ["positions", "Positions", BadgeCheck, "teal"], ["matches", "Names to match", Link2, "amber"]];
const tabFromHash = () => { const h = typeof window === "undefined" ? "" : window.location.hash.slice(1); return TABS.some(([k]) => k === h) ? h : "people"; };

export default function OrganizationChart() {
  const [structure, setStructure] = useState(null);
  const [error, setError] = useState("");
  const [tab, setTabState] = useState(tabFromHash);
  const [filter, setFilter] = useState(null);
  const [department, setDepartment] = useState(null);
  const [dialog, setDialog] = useState(null);
  const [said, setSaid] = useState("");

  const load = useCallback(() => getOrgStructure().then((s) => { setStructure(s); setError(""); })
    .catch((e) => setError(saidBy(e, "The organization chart could not be loaded."))), []);
  useEffect(() => { load(); }, [load]);
  useEffect(() => {
    const on = () => setTabState(tabFromHash());
    window.addEventListener("hashchange", on);
    return () => window.removeEventListener("hashchange", on);
  }, []);
  const setTab = (key, person = null) => {
    setTabState(key);
    setFilter(person);
    setDepartment(null);
    setSaid("");
    window.history.replaceState(window.history.state, "", `#${key}`);
  };
  const done = (message) => { setDialog(null); setSaid(message); notifyDepartmentsUpdated(); load(); };

  if (!structure) {
    return error ? (
      <div role="alert" className="rounded-2xl border border-rose-200 bg-rose-50 p-5 text-sm text-rose-700">{error}
        <button type="button" onClick={load} className="ml-2 font-semibold underline">Try again</button></div>
    ) : <p className="flex items-center justify-center gap-2 py-16 text-sm text-gray-500"><Loader2 className="h-5 w-5 animate-spin" />Loading the organization chart…</p>;
  }
  const edit = structure.can_edit;
  const todo = structure.attention || {};
  const notes = edit ? [
    todo.no_manager > 0 && [`${peopleText(todo.no_manager)} with no manager`, () => setTab("people", "no_manager")],
    todo.no_department > 0 && [`${peopleText(todo.no_department)} with no department`, () => setTab("people", "no_department")],
    todo.managers_without_access?.length > 0 && [`${todo.managers_without_access.length} manager${todo.managers_without_access.length === 1 ? "" : "s"} who cannot approve yet`, () => setTab("people", "no_access")],
    todo.needs_matching > 0 && [`${todo.needs_matching} name${todo.needs_matching === 1 ? "" : "s"} to match`, () => setTab("matches")],
  ].filter(Boolean) : [];
  const tabs = TABS.filter(([k]) => k !== "matches" || (edit && (todo.needs_matching > 0 || tab === "matches")));
  const shownTab = tabs.some(([k]) => k === tab) ? tab : "people";
  const count = { departments: structure.departments.length, positions: structure.positions.length, matches: todo.needs_matching, people: structure.people.length };
  const managers = structure.people.filter((p) => p.reports > 0).length;
  const plural = (n, word) => `${n} ${word}${n === 1 ? "" : "s"}`;
  const about = { people: `${count.people === 1 ? "person" : "people"}, ${plural(managers, "manager")}`, departments: `${count.departments === 1 ? "department" : "departments"}, ${plural(structure.teams.length, "team")}`,
    positions: count.positions === 1 ? "job title" : "job titles", matches: "typed before, not linked yet" };
  const common = { structure, onDone: done, onClose: () => setDialog(null) };
  return (
    <div className="min-w-0 space-y-5">
      <p className="text-sm text-gray-600">{edit
        ? "Set up departments, teams, positions and managers here once. Company Profile, employee records, recruitment, onboarding and approvals all use them."
        : "See who works where and who reports to whom. HR keeps this up to date."}</p>
      {said && (
        <div role="status" className="flex items-start justify-between gap-2 rounded-xl border border-emerald-200 bg-emerald-50 px-3 py-2 text-sm text-emerald-800">
          <span>{said}</span><button type="button" aria-label="Dismiss message" onClick={() => setSaid("")} className="rounded p-0.5 hover:bg-emerald-100"><X className="h-4 w-4" /></button>
        </div>
      )}
      {error && <p role="alert" className="rounded-xl border border-rose-200 bg-rose-50 px-3 py-2 text-sm text-rose-700">{error}</p>}
      {notes.length > 0 && (
        <section aria-label="To finish" className="rounded-2xl border border-amber-200 bg-amber-50 p-4">
          <h2 className="flex items-center gap-2 text-sm font-semibold text-amber-900"><AlertTriangle className="h-4 w-4" aria-hidden="true" />To finish your organization chart</h2>
          <div className="mt-2 flex flex-wrap gap-2">
            {notes.map(([text, go]) => (
              <button key={text} type="button" onClick={go} className="group inline-flex items-center gap-1.5 rounded-xl border border-amber-300 bg-white px-3 py-1.5 text-sm font-medium text-amber-900 shadow-sm transition hover:-translate-y-0.5 hover:bg-amber-100 hover:shadow-md focus:outline-none focus-visible:ring-2 focus-visible:ring-amber-500">{text}<ArrowRight className="h-3.5 w-3.5 transition-transform group-hover:translate-x-0.5" aria-hidden="true" /></button>
            ))}
          </div>
        </section>
      )}
      <div role="tablist" aria-label="Organization chart sections" className={`grid grid-cols-1 gap-3 sm:grid-cols-2 ${tabs.length === 4 ? "xl:grid-cols-4" : "lg:grid-cols-3"}`}>
        {tabs.map(([k, label, Icon, tone]) => {
          const t = kpiTheme(tone);
          const on = shownTab === k;
          return (
            <button key={k} type="button" role="tab" aria-selected={on} onClick={() => setTab(k)}
              className={`${KPI_CARD} ${t.card} text-left focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-500 ${on ? "ring-2 ring-blue-500 ring-offset-2" : ""}`}>
              <span className="flex w-full items-start justify-between gap-3">
                <span className="min-w-0"><span className="block text-sm font-semibold text-slate-900 dark:text-white">{label}</span>
                  <span className="mt-1 flex flex-wrap items-baseline gap-x-1.5"><span className={KPI_VALUE}>{count[k]}</span><span className="text-xs text-slate-600 dark:text-slate-300">{about[k]}</span></span></span>
                <span aria-hidden="true" className={`${KPI_ICON} ${t.icon}`}><Icon className="h-5 w-5" /></span>
              </span>
            </button>
          );
        })}
      </div>
      {shownTab === "people" && <ReportingLines structure={structure} filter={filter} setFilter={setFilter} department={department} setDepartment={setDepartment} onEdit={(id) => setDialog({ kind: "person", id })} />}
      {shownTab === "departments" && <Departments structure={structure} onDepartment={(record) => setDialog({ kind: "department", record })} onTeam={(record) => setDialog({ kind: "team", record })}
        onPeople={(id) => { setTab("people"); setDepartment(id); }} />}
      {shownTab === "positions" && <Positions structure={structure} onPosition={(record) => setDialog({ kind: "position", record })} />}
      {shownTab === "matches" && <Matches structure={structure} onDone={done} />}
      {dialog?.kind === "person" && <PersonDialog {...common} personId={dialog.id} />}
      {dialog?.kind === "department" && <DepartmentDialog {...common} record={dialog.record} />}
      {dialog?.kind === "team" && <TeamDialog {...common} record={dialog.record} />}
      {dialog?.kind === "position" && <PositionDialog {...common} record={dialog.record} />}
    </div>
  );
}
