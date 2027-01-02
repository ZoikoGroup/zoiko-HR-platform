/*
 * The Organization Chart's dialogs: a department, a team, a position, and one person's place. Each saves the master record
 * every other screen reads, so a change here shows everywhere.
 */
import { useEffect, useId, useRef, useState } from "react";
import { AlertTriangle, Loader2, X } from "lucide-react";
import SearchableSelect from "../../../components/SearchableSelect";
import { departmentCodeFor } from "../../../components/NewDepartmentDialog";
import {
  createDepartment, createDesignation, createTeam, deleteTeam, getStructurePerson, saveStructurePerson,
  updateDepartment, updateDesignation, updateTeam,
} from "../../../service/hrService";
import { belowIds, managerChoices } from "../../../utils/orgStructure";
import { typeChoices } from "../../../utils/employmentTypes";
import { PrimaryButton, SecondaryButton } from "../recruitment/ui";

const box = (bad) => `w-full rounded-xl border bg-white px-3 py-2 text-sm text-gray-900 focus:outline-none focus:ring-2 disabled:bg-gray-50 ${
  bad ? "border-rose-300 focus:border-rose-400 focus:ring-rose-100" : "border-gray-200 focus:border-blue-400 focus:ring-blue-100"}`;

/** What the server said, in words: one message, whichever shape it came in. */
export function saidBy(e, fallback) {
  const first = Array.isArray(e?.validation) ? e.validation[0]?.msg : null;
  return String(first || e?.message || fallback).replace(/^Value error,\s*/i, "");
}

function Row({ id, label, required, hint, children }) {
  return (
    <div>
      <label htmlFor={id} className="mb-1 block text-sm font-medium text-gray-700">{label}{required && <span className="text-rose-600"> *</span>}</label>
      {children}
      {hint && <p className="mt-1 text-xs text-gray-500">{hint}</p>}
    </div>
  );
}

/** The frame of every dialog here: title, error, the form, and Cancel / Save. Escape closes; focus stays inside. */
function Dialog({ title, subtitle, error, busy, saveLabel = "Save", onSave, onClose, extra, children }) {
  const titleId = useId();
  const ref = useRef(null);
  const close = useRef(onClose);
  close.current = busy ? () => {} : onClose;
  useEffect(() => {
    const opener = document.activeElement;
    const t = setTimeout(() => ref.current?.querySelector("input, select, button[id]")?.focus(), 30);
    const onKey = (e) => {
      if (e.key === "Escape" && !e.defaultPrevented) { e.preventDefault(); close.current(); return; }
      if (e.key !== "Tab" || !ref.current) return;
      const nodes = [...ref.current.querySelectorAll("button:not([disabled]), input:not([disabled]), select:not([disabled])")];
      if (!nodes.length || (document.activeElement && !ref.current.contains(document.activeElement) && document.activeElement !== document.body)) return;
      if (e.shiftKey && document.activeElement === nodes[0]) { e.preventDefault(); nodes[nodes.length - 1].focus(); }
      else if (!e.shiftKey && document.activeElement === nodes[nodes.length - 1]) { e.preventDefault(); nodes[0].focus(); }
    };
    document.addEventListener("keydown", onKey);
    return () => { clearTimeout(t); document.removeEventListener("keydown", onKey); opener?.focus?.(); };
  }, []);
  return (
    <div className="fixed inset-0 z-[120] flex items-center justify-center bg-slate-900/40 p-3 sm:p-4" onMouseDown={(e) => { if (e.target === e.currentTarget) close.current(); }}>
      <form ref={ref} role="dialog" aria-modal="true" aria-labelledby={titleId} noValidate onSubmit={(e) => { e.preventDefault(); onSave(); }}
        className="flex max-h-[92vh] w-full max-w-lg flex-col overflow-hidden rounded-2xl bg-white shadow-2xl">
        <div className="flex items-start justify-between gap-3 border-b border-gray-100 px-5 py-4">
          <div className="min-w-0">
            <h2 id={titleId} className="break-words text-base font-semibold text-gray-900">{title}</h2>
            {subtitle && <p className="mt-0.5 text-xs text-gray-600">{subtitle}</p>}
          </div>
          <button type="button" onClick={onClose} disabled={busy} aria-label="Close" className="rounded-lg p-1 text-gray-500 hover:bg-gray-100"><X className="h-4 w-4" /></button>
        </div>
        <div className="flex-1 space-y-4 overflow-y-auto px-5 py-4">
          {error && <p role="alert" className="rounded-xl border border-rose-200 bg-rose-50 px-3 py-2 text-sm text-rose-700">{error}</p>}
          {children}
        </div>
        <div className="flex flex-wrap items-center justify-end gap-2 border-t border-gray-100 px-5 py-3">
          {extra}
          <SecondaryButton onClick={onClose} disabled={busy}>Cancel</SecondaryButton>
          <PrimaryButton type="submit" icon={busy ? Loader2 : undefined} disabled={busy}>{busy ? "Saving…" : saveLabel}</PrimaryButton>
        </div>
      </form>
    </div>
  );
}

function useSaver(onDone) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const run = async (work, message) => {
    setBusy(true);
    setError("");
    try {
      await work();
      onDone(message);
    } catch (e) {
      setError(saidBy(e, "This could not be saved. Try again."));
      setBusy(false);
    }
  };
  return { busy, error, setError, run };
}

const option = (r) => ({ value: String(r.id), label: r.name ?? r.title });
const personOption = (p) => ({ value: String(p.id), label: p.job_title ? `${p.name} (${p.job_title})` : p.name, keywords: [p.employee_code].filter(Boolean) });
const num = (v) => (v ? Number(v) : null);
const str = (v) => (v ? String(v) : "");
/** The active records, plus the one already chosen even when it is switched off. */
const offered = (list, current) => list.filter((r) => r.is_active || String(r.id) === String(current));
const RENAME = "A new name shows everywhere it is used. Signed letters and finished records keep the old one.";

function ActiveBox({ checked, onChange, what }) {
  return (
    <label className="flex items-start gap-2 text-sm text-gray-700">
      <input type="checkbox" checked={checked} onChange={(e) => onChange(e.target.checked)} className="mt-0.5 rounded border-gray-300 text-blue-600" />
      <span>In use<span className="block text-xs text-gray-500">Switch this off to stop offering the {what} in lists. Nothing is deleted.</span></span>
    </label>
  );
}

export function DepartmentDialog({ structure, record, onDone, onClose }) {
  const [f, setF] = useState({ name: record?.name || "", code: record?.code || "", parent_id: str(record?.parent_id),
    head_employee_id: str(record?.head_employee_id), is_active: record?.is_active ?? true });
  const [codeTyped, setCodeTyped] = useState(!!record);
  const { busy, error, setError, run } = useSaver(onDone);
  const set = (k) => (v) => setF((p) => ({ ...p, [k]: v }));
  const taken = structure.departments.filter((d) => d.id !== record?.id).map((d) => d.code);
  const code = codeTyped ? f.code : departmentCodeFor(f.name, taken);
  const below = record ? belowIds(structure.departments, "parent_id", record.id) : new Set();
  const parents = offered(structure.departments, f.parent_id).filter((d) => d.id !== record?.id && !below.has(d.id));
  const save = () => {
    if (f.name.trim().length < 2) { setError("Enter the department's name."); return; }
    if (!code.trim()) { setError("Enter a short code, e.g. ENG."); return; }
    const body = { name: f.name.trim(), code: code.trim(), parent_id: num(f.parent_id) };
    if (!record || num(f.head_employee_id) !== (record.head_employee_id ?? null)) body.head_employee_id = num(f.head_employee_id);
    if (record && f.is_active !== record.is_active) body.is_active = f.is_active;
    run(() => (record ? updateDepartment(record.id, body) : createDepartment(body)), record ? `“${body.name}” was saved.` : `“${body.name}” was added to your departments.`);
  };
  return (
    <Dialog title={record ? `Edit ${record.name}` : "Add a department"} subtitle={record ? RENAME : "You can then choose it on every ZoikoHR form."} error={error} busy={busy}
      saveLabel={record ? "Save" : "Add department"} onSave={save} onClose={onClose}>
      <Row id="org-dept-name" label="Department name" required>
        <input id="org-dept-name" className={box()} value={f.name} maxLength={100} autoComplete="off" placeholder="e.g. Finance" onChange={(e) => set("name")(e.target.value)} />
      </Row>
      <Row id="org-dept-code" label="Short code" required hint="Filled in from the name. You can change it.">
        <input id="org-dept-code" className={box()} value={code} maxLength={20} autoComplete="off"
          onChange={(e) => { setCodeTyped(true); set("code")(e.target.value.toUpperCase().replace(/\s+/g, "")); }} />
      </Row>
      <Row id="org-dept-parent" label="Part of" hint="Leave as it is when this department is at the top level.">
        <SearchableSelect id="org-dept-parent" className={box()} value={f.parent_id} onChange={set("parent_id")} options={parents.map(option)}
          allowEmpty emptyLabel="Top level (no parent)" listLabel="Departments" searchPlaceholder="Type a department name" />
      </Row>
      <Row id="org-dept-head" label="Head of department">
        <SearchableSelect id="org-dept-head" className={box()} value={f.head_employee_id} onChange={set("head_employee_id")}
          options={structure.people.filter((p) => !p.leaving || String(p.id) === f.head_employee_id).map(personOption)}
          allowEmpty emptyLabel="Nobody yet" listLabel="People" searchPlaceholder="Type a name or job title" />
      </Row>
      {record && <ActiveBox checked={f.is_active} onChange={set("is_active")} what="department" />}
    </Dialog>
  );
}

export function TeamDialog({ structure, record, onDone, onClose }) {
  const [f, setF] = useState({ name: record?.name || "", department_id: str(record?.department_id), lead_employee_id: str(record?.lead_employee_id), is_active: record?.is_active ?? true });
  const { busy, error, setError, run } = useSaver(onDone);
  const set = (k) => (v) => setF((p) => ({ ...p, [k]: v }));
  const save = () => {
    if (!f.name.trim()) { setError("Enter the team's name."); return; }
    const body = { name: f.name.trim(), department_id: num(f.department_id), lead_employee_id: num(f.lead_employee_id) };
    if (record && f.is_active !== record.is_active) body.is_active = f.is_active;
    run(() => (record ? updateTeam(record.id, body) : createTeam(body)), record ? `“${body.name}” was saved.` : `“${body.name}” was added to your teams.`);
  };
  const remove = () => {
    if (!window.confirm(`Delete the team “${record.name}”? This cannot be undone.`)) return;
    run(() => deleteTeam(record.id), `“${record.name}” was deleted.`);
  };
  return (
    <Dialog title={record ? `Edit ${record.name}` : "Add a team"} subtitle={record ? RENAME : "A team is a group of people inside a department, such as Frontend in Engineering."}
      error={error} busy={busy} saveLabel={record ? "Save" : "Add team"} onSave={save} onClose={onClose}
      extra={record && record.people === 0 && (
        <button type="button" onClick={remove} disabled={busy} className="mr-auto rounded-lg px-2 py-2 text-sm font-medium text-rose-600 hover:bg-rose-50">Delete team</button>
      )}>
      <Row id="org-team-name" label="Team name" required>
        <input id="org-team-name" className={box()} value={f.name} maxLength={100} autoComplete="off" placeholder="e.g. Frontend" onChange={(e) => set("name")(e.target.value)} />
      </Row>
      <Row id="org-team-dept" label="Department">
        <SearchableSelect id="org-team-dept" className={box()} value={f.department_id} onChange={set("department_id")} options={offered(structure.departments, f.department_id).map(option)}
          allowEmpty emptyLabel="Not in one department" listLabel="Departments" searchPlaceholder="Type a department name" />
      </Row>
      <Row id="org-team-lead" label="Team lead" hint="Shown on the chart. Approvals still go to each person's manager.">
        <SearchableSelect id="org-team-lead" className={box()} value={f.lead_employee_id} onChange={set("lead_employee_id")}
          options={structure.people.filter((p) => !p.leaving || String(p.id) === f.lead_employee_id).map(personOption)}
          allowEmpty emptyLabel="Nobody yet" listLabel="People" searchPlaceholder="Type a name or job title" />
      </Row>
      {record && <ActiveBox checked={f.is_active} onChange={set("is_active")} what="team" />}
    </Dialog>
  );
}

export function PositionDialog({ structure, record, onDone, onClose }) {
  const deptName = (id) => structure.departments.find((d) => String(d.id) === String(id))?.name || null;
  const [f, setF] = useState({ title: record?.title || "", department_id: str(record?.department_id), is_active: record?.is_active ?? true });
  const { busy, error, setError, run } = useSaver(onDone);
  const set = (k) => (v) => setF((p) => ({ ...p, [k]: v }));
  const save = () => {
    const title = f.title.trim();
    if (!title) { setError("Enter the position's title."); return; }
    const body = { title };
    if (!record || str(record.department_id) !== f.department_id) body.department_name = deptName(f.department_id);
    if (record && f.is_active !== record.is_active) body.status = f.is_active ? "active" : "inactive";
    run(() => (record ? updateDesignation(record.id, body) : createDesignation(body)), record ? `“${title}” was saved.` : `“${title}” was added to your positions.`);
  };
  return (
    <Dialog title={record ? `Edit ${record.title}` : "Add a position"} subtitle={record ? RENAME : "A position is a job title your organization uses. You can then choose it on every ZoikoHR form."}
      error={error} busy={busy} saveLabel={record ? "Save" : "Add position"} onSave={save} onClose={onClose}>
      <Row id="org-pos-title" label="Position title" required>
        <input id="org-pos-title" className={box()} value={f.title} maxLength={100} autoComplete="off" placeholder="e.g. Payroll Specialist" onChange={(e) => set("title")(e.target.value)} />
      </Row>
      <Row id="org-pos-dept" label="Department">
        <SearchableSelect id="org-pos-dept" className={box()} value={f.department_id} onChange={set("department_id")} options={offered(structure.departments, f.department_id).map(option)}
          allowEmpty emptyLabel="Any department" listLabel="Departments" searchPlaceholder="Type a department name" />
      </Row>
      {record && (record.awaiting_approval
        ? <p className="rounded-xl border border-amber-200 bg-amber-50 px-3 py-2 text-sm text-amber-900">This position is waiting for approval. Approve it under Designations.</p>
        : <ActiveBox checked={f.is_active} onChange={set("is_active")} what="position" />)}
    </Dialog>
  );
}

export function PersonDialog({ structure, personId, onDone, onClose }) {
  const [person, setPerson] = useState(null);
  const [f, setF] = useState(null);
  const [moveWork, setMoveWork] = useState(true);
  const { busy, error, setError, run } = useSaver(onDone);
  useEffect(() => {
    let live = true;
    getStructurePerson(personId).then((p) => {
      if (!live) return;
      setPerson(p);
      setF({ department_id: str(p.department_id), team_id: str(p.team_id), designation_id: str(p.designation_id), manager_id: str(p.manager_id), employment_type_key: p.employment_type_key || "" });
    }).catch((e) => live && setError(saidBy(e, "This person's details could not be loaded.")));
    return () => { live = false; };
  }, [personId, setError]);
  const set = (k) => (v) => setF((p) => ({ ...p, [k]: v }));
  const chart = structure.people.find((p) => p.id === personId);
  const name = person?.name || chart?.name || "Employee";
  const manager = f && structure.people.find((p) => String(p.id) === f.manager_id);
  const managerChanged = f && num(f.manager_id) !== (person.manager_id ?? null);
  const open = (person?.open_work || []).map((w) => `${w.count} open ${w.label}${w.count === 1 ? "" : "s"}`).join(", ");
  const team = f && structure.teams.find((t) => String(t.id) === f.team_id);
  const teamElsewhere = team?.department_id && f.department_id && String(team.department_id) !== f.department_id;
  const deptName = (id) => structure.departments.find((d) => d.id === id)?.name;
  const save = () => {
    if (!f) return;
    const body = {};
    for (const k of ["department_id", "team_id", "designation_id", "manager_id"]) if (num(f[k]) !== (person[k] ?? null)) body[k] = num(f[k]);
    if ((f.employment_type_key || null) !== (person.employment_type_key || null)) body.employment_type_key = f.employment_type_key || null;
    if (!Object.keys(body).length) { onClose(); return; }
    if (body.manager_id && open) body.move_open_work = moveWork;
    run(() => saveStructurePerson(personId, body), `${name}'s details were saved.`);
  };
  return (
    <Dialog title={name} subtitle="Where they sit in the organization. Their employee record, approvals and new reviews follow this." error={error} busy={busy} onSave={save} onClose={onClose}>
      {!f ? (!error && <p className="flex items-center gap-2 py-6 text-sm text-gray-500"><Loader2 className="h-4 w-4 animate-spin" />Loading…</p>) : (
        <>
          <Row id="org-person-manager" label="Reports to" hint="Leave, expense and review approvals go to this person.">
            <SearchableSelect id="org-person-manager" className={box()} value={f.manager_id} onChange={set("manager_id")}
              options={managerChoices(structure.people, personId, person.manager_id).map(personOption)}
              allowEmpty emptyLabel="No manager" listLabel="People" searchPlaceholder="Type a name or job title" />
            {managerChanged && manager && !manager.can_approve && (
              <p role="status" className="mt-1.5 flex items-start gap-1.5 rounded-lg border border-amber-200 bg-amber-50 px-2.5 py-1.5 text-xs text-amber-900">
                <AlertTriangle className="mt-px h-3.5 w-3.5 shrink-0" aria-hidden="true" />{manager.name} signs in as an employee, so they cannot approve requests yet. Give them the Manager role in User Management.
              </p>
            )}
            {managerChanged && f.manager_id && open && (
              <label className="mt-2 flex items-start gap-2 text-sm text-gray-700">
                <input type="checkbox" checked={moveWork} onChange={(e) => setMoveWork(e.target.checked)} className="mt-0.5 rounded border-gray-300 text-blue-600" />
                <span>Also hand over {open}<span className="block text-xs text-gray-500">Finished ones stay with the previous manager.</span></span>
              </label>
            )}
          </Row>
          <div className="grid gap-4 sm:grid-cols-2">
            <Row id="org-person-dept" label="Department">
              <SearchableSelect id="org-person-dept" className={box()} value={f.department_id} onChange={set("department_id")} options={offered(structure.departments, f.department_id).map(option)}
                allowEmpty emptyLabel="No department" listLabel="Departments" searchPlaceholder="Type a department name" />
            </Row>
            <Row id="org-person-team" label="Team">
              <SearchableSelect id="org-person-team" className={box()} value={f.team_id} listLabel="Teams" searchPlaceholder="Type a team name"
                onChange={(v) => setF((p) => ({ ...p, team_id: v, department_id: p.department_id || str(structure.teams.find((t) => String(t.id) === String(v))?.department_id) }))}
                options={offered(structure.teams, f.team_id).map((t) => ({ value: String(t.id), label: deptName(t.department_id) ? `${t.name} (${deptName(t.department_id)})` : t.name }))}
                allowEmpty emptyLabel="No team" />
              {teamElsewhere && <p className="mt-1 text-xs text-amber-800">This team is part of {deptName(team.department_id)}.</p>}
            </Row>
            <Row id="org-person-position" label="Position" hint="Their job title follows this.">
              <SearchableSelect id="org-person-position" className={box()} value={f.designation_id} onChange={set("designation_id")} options={offered(structure.positions, f.designation_id).map(option)}
                allowEmpty emptyLabel={person.job_title && !person.designation_id ? `${person.job_title} (not matched)` : "No position"} listLabel="Positions" searchPlaceholder="Type a position" />
            </Row>
            <Row id="org-person-type" label="Employment type" hint={!person.employment_types.length ? "Add your employment types in Company Profile."
              : !f.employment_type_key && person.effective_employment_type?.name ? "Worked out from their record. Choose one to fix it." : undefined}>
              <select id="org-person-type" className={box()} value={f.employment_type_key} disabled={!person.employment_types.length} onChange={(e) => set("employment_type_key")(e.target.value)}>
                <option value="">{!person.employment_type_key && person.effective_employment_type?.name ? `Automatic: ${person.effective_employment_type.name}` : "Not chosen"}</option>
                {typeChoices(person.employment_types, f.employment_type_key).map((t) => <option key={t.value} value={t.value}>{t.label}</option>)}
              </select>
            </Row>
          </div>
        </>
      )}
    </Dialog>
  );
}

