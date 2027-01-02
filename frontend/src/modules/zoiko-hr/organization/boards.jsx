/* Organization Chart › Departments and teams, and Positions: light coloured boxes, one colour per department. */
import { useState } from "react";
import { Link } from "react-router-dom";
import { ArrowRight, BadgeCheck, Building2, Plus, UserCircle2, Users } from "lucide-react";
import { KPI_ICON, kpiTheme } from "../../../components/ui/kpiTheme";
import { departmentTones, peopleText, treeOf } from "../../../utils/orgStructure";
import { AvatarStack, Card, EmptyState, PrimaryButton, SecondaryButton, StatusPill } from "../recruitment/ui";
import { EditButton, Off, SearchBox, ToneBox, cardGrid } from "./chartUi";

const lift = "transition-all duration-200 hover:-translate-y-0.5 hover:shadow-lg motion-reduce:transform-none motion-reduce:transition-none";
const Faces = ({ people }) => (people.length ? <AvatarStack names={people.map((p) => p.name)} max={4} /> : <span className="text-xs text-slate-500 dark:text-slate-300">Nobody yet</span>);

function TeamRow({ team, lead, edit, onEdit }) {
  return (
    <li className="flex items-center gap-2 rounded-xl border border-slate-200/80 bg-white/90 px-2.5 py-2 transition hover:border-blue-300 hover:bg-white dark:bg-slate-800">
      <Users className="h-4 w-4 shrink-0 text-slate-400" aria-hidden="true" />
      <div className="min-w-0 flex-1">
        <p className="flex flex-wrap items-center gap-x-2 text-sm font-medium text-slate-900 dark:text-white"><span className="break-words">{team.name}</span>{!team.is_active && <Off />}</p>
        <p className="break-words text-xs text-slate-500 dark:text-slate-300">{peopleText(team.people)}{lead ? ` · led by ${lead}` : ""}</p>
      </div>
      {edit && <EditButton label={`team ${team.name}`} compact onClick={() => onEdit(team)} />}
    </li>
  );
}

export function Departments({ structure, onDepartment, onTeam, onPeople }) {
  const edit = structure.can_edit;
  const person = new Map(structure.people.map((p) => [p.id, p.name]));
  const name = new Map(structure.departments.map((d) => [d.id, d.name]));
  const tones = departmentTones(structure.departments);
  const ordered = [];
  const walk = (d) => { ordered.push(d); d.children.forEach(walk); };
  treeOf(structure.departments, "parent_id").forEach(walk);       // a sub-department comes right after the one it is part of
  const loose = structure.teams.filter((t) => !name.has(t.department_id));
  const team = (t) => <TeamRow key={t.id} team={t} lead={person.get(t.lead_employee_id)} edit={edit} onEdit={onTeam} />;
  return (
    <Card title="Departments and teams" bodyClass="space-y-4 p-3 sm:p-5" action={edit && (
      <div className="flex flex-wrap justify-end gap-2">
        <SecondaryButton icon={Plus} onClick={() => onTeam(null)}>Add team</SecondaryButton>
        <PrimaryButton icon={Plus} onClick={() => onDepartment(null)}>Add department</PrimaryButton>
      </div>
    )}>
      {ordered.length === 0 && loose.length === 0 && (
        <EmptyState icon={Building2} title="No departments yet">{edit ? "Add your first department. It is then offered on every ZoikoHR form." : "HR has not added any yet."}</EmptyState>
      )}
      {ordered.length > 0 && (
        <div className={cardGrid}>
          {ordered.map((d) => {
            const t = kpiTheme(tones.get(d.id));
            const people = structure.people.filter((p) => p.department_id === d.id);
            const teams = structure.teams.filter((x) => x.department_id === d.id);
            const head = person.get(d.head_employee_id) || d.head_name;
            return (
              <ToneBox key={d.id} tone={d.is_active ? tones.get(d.id) : "slate"} aria-label={d.name} className={`group flex flex-col ${lift}`}>
                <div className="flex items-start gap-3">
                  <span aria-hidden="true" className={`${KPI_ICON} ${d.is_active ? t.icon : kpiTheme("slate").icon}`}><Building2 className="h-5 w-5" /></span>
                  <div className="min-w-0 flex-1">
                    <h3 className="break-words text-sm font-semibold text-slate-900 dark:text-white">{d.name}</h3>
                    <p className="mt-0.5 flex flex-wrap items-center gap-1.5 text-xs text-slate-600 dark:text-slate-300"><span>{d.code}</span>{name.has(d.parent_id) && <span>· Part of {name.get(d.parent_id)}</span>}{!d.is_active && <Off />}</p>
                  </div>
                  {edit && <EditButton label={`department ${d.name}`} compact onClick={() => onDepartment(d)} />}
                </div>
                <p className="mt-3 flex items-center gap-1.5 text-xs text-slate-600 dark:text-slate-300"><UserCircle2 className="h-4 w-4 shrink-0" aria-hidden="true" />{head ? <span className="min-w-0 break-words">Headed by <strong className="font-semibold text-slate-900 dark:text-white">{head}</strong></span> : "No head of department"}</p>
                {teams.length > 0 && <div className="mt-3"><p className="mb-1.5 text-xs font-semibold text-slate-600 dark:text-slate-300">Teams ({teams.length})</p><ul className="space-y-1.5">{teams.map(team)}</ul></div>}
                <div className="mt-auto flex flex-wrap items-center justify-between gap-2 pt-4">
                  <Faces people={people} />
                  {people.length > 0 && <button type="button" onClick={() => onPeople(d.id)} aria-label={`See the ${peopleText(people.length)} in ${d.name}`}
                    className={`inline-flex items-center gap-1 rounded-lg px-2 py-1 text-xs font-semibold hover:bg-white focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-500 ${t.accent}`}>{peopleText(people.length)}<ArrowRight className="h-3.5 w-3.5 transition-transform group-hover:translate-x-0.5" aria-hidden="true" /></button>}
                </div>
              </ToneBox>
            );
          })}
        </div>
      )}
      {loose.length > 0 && <ToneBox tone="slate"><h3 className="mb-2 text-sm font-semibold text-slate-900 dark:text-white">Teams not in a department</h3><ul className={cardGrid}>{loose.map(team)}</ul></ToneBox>}
      {edit && <p className="text-xs text-slate-500">Budgets and figures are on the <Link to="/zoiko-hr/departments" className="font-medium text-blue-700 hover:underline">Departments</Link> pages. They use these same departments.</p>}
    </Card>
  );
}

export function Positions({ structure, onPosition }) {
  const [query, setQuery] = useState("");
  const edit = structure.can_edit;
  const dept = new Map(structure.departments.map((d) => [d.id, d.name]));
  const tones = departmentTones(structure.departments);
  const q = query.trim().toLowerCase();
  const shown = structure.positions.filter((p) => !q || `${p.title} ${dept.get(p.department_id) || ""}`.toLowerCase().includes(q));
  const groups = [...structure.departments.map((d) => [d.id, d.name]), [null, "Any department"]]
    .map(([id, name]) => [id, name, shown.filter((p) => (dept.has(p.department_id) ? p.department_id : null) === id)]).filter(([, , list]) => list.length);
  return (
    <Card title="Positions" bodyClass="space-y-4 p-3 sm:p-5" action={edit && <PrimaryButton icon={Plus} onClick={() => onPosition(null)}>Add position</PrimaryButton>}>
      {structure.positions.length > 8 && <SearchBox label="Search positions" placeholder="Search a position or department" value={query} onChange={setQuery} />}
      {shown.length === 0 && (
        <EmptyState icon={BadgeCheck} title={q ? "No position matches this search" : "No positions yet"}>{!q && edit ? "Add your job titles. They are then offered in recruitment, onboarding and employee records." : null}</EmptyState>
      )}
      {groups.map(([id, name, list]) => (
        <ToneBox key={id ?? "any"} tone={tones.get(id) || "slate"} aria-label={`Positions: ${name}`}>
          <h3 className="mb-3 flex items-center gap-2 text-sm font-semibold text-slate-900 dark:text-white"><span aria-hidden="true" className={`h-2.5 w-2.5 rounded-full ${kpiTheme(tones.get(id) || "slate").bar}`} />{name}<span className="text-xs font-medium text-slate-500 dark:text-slate-300">{list.length} position{list.length === 1 ? "" : "s"}</span></h3>
          <ul className={cardGrid}>
            {list.map((p) => (
              <li key={p.id} className={`flex flex-col gap-3 rounded-xl border border-slate-200 bg-white p-3 shadow-sm hover:border-blue-400 dark:bg-slate-800 ${lift}`}>
                <div className="flex items-start gap-2">
                  <div className="min-w-0 flex-1"><p className="break-words text-sm font-semibold text-slate-900 dark:text-white">{p.title}</p><p className="text-xs text-slate-500 dark:text-slate-300">{peopleText(p.people)}</p></div>
                  {edit && <EditButton label={`position ${p.title}`} compact onClick={() => onPosition(p)} />}
                </div>
                <div className="mt-auto flex flex-wrap items-center justify-between gap-2"><Faces people={structure.people.filter((x) => x.designation_id === p.id)} />
                  {p.awaiting_approval ? <StatusPill tone="amber">Waiting for approval</StatusPill> : !p.is_active && <Off />}</div>
              </li>
            ))}
          </ul>
        </ToneBox>
      ))}
      {edit && <p className="text-xs text-slate-500">Levels and salary ranges are on the <Link to="/zoiko-hr/designations" className="font-medium text-blue-700 hover:underline">Designations</Link> pages. They use these same positions.</p>}
    </Card>
  );
}
