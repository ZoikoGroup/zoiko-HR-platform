/*
 * Organization Chart › Reporting lines: who reports to whom, as a chart (boxes joined by lines) or as one box per manager.
 * Pointing at a person lights up their line: everyone above them and the people who report to them.
 */
import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { AlertTriangle, CheckCircle2, ChevronDown, ChevronUp, GitBranch, LayoutGrid, Minus, Pencil, Plus, Search, Users, X } from "lucide-react";
import { kpiTheme } from "../../../components/ui/kpiTheme";
import { departmentTones, lineOf, peopleOfDepartment, peopleText, searchPeople, treeOf } from "../../../utils/orgStructure";
import { Avatar, Card, DetailPanel, EmptyState, PrimaryButton, SecondaryButton, WithDetail } from "../recruitment/ui";
import { EditButton, PersonCard, SearchBox, ToneBox, cardGrid } from "./chartUi";

const ADMINS = ["admin", "billing_admin"];
const MANY = 9;                                                   // a manager's people shown before "Show all"
const ZOOMS = [0.5, 0.6, 0.75, 0.9, 1];
const SMALLEST_FIT = 0.6;                                         // smaller than this cannot be read: the chart scrolls instead
const LINE = "bg-slate-300 dark:bg-slate-600";
const narrowScreen = () => typeof window !== "undefined" && !!window.matchMedia?.("(max-width: 767px)")?.matches;

/** One box of the chart with everybody below it. People who manage nobody share one light box under their manager. */
function ChartNode({ node, depth, ctx }) {
  const [all, setAll] = useState(false);
  const open = ctx.searching || (ctx.toggled.has(node.id) ? depth >= 2 : depth < 2);
  const branches = node.children.filter((c) => c.children.length);
  const single = node.children.filter((c) => !c.children.length);
  const shown = all || ctx.searching ? single : single.slice(0, MANY);
  const columns = [...branches.map((b) => ({ key: b.id, branch: b })), ...(single.length ? [{ key: "people" }] : [])];
  const wide = branches.length || depth ? Math.min(2, Math.ceil(single.length / 6)) : Math.min(3, single.length);   // stacked under lower managers, so the chart stays narrow
  const Arrow = open ? ChevronUp : ChevronDown;
  return (
    <div className="flex flex-col items-center">
      <div className="w-56">{ctx.card(node)}</div>
      {node.children.length > 0 && (
        <button type="button" aria-expanded={open} onClick={() => ctx.toggle(node.id)} aria-label={`${open ? "Hide" : "Show"} the people who report to ${node.name}`}
          className="relative z-10 -mt-2.5 inline-flex items-center gap-1 rounded-full border border-slate-300 bg-white px-2.5 py-0.5 text-[11px] font-semibold text-slate-700 shadow-sm transition hover:border-blue-500 hover:bg-blue-600 hover:text-white focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-500">
          {node.children.length}<Arrow className="h-3 w-3" aria-hidden="true" />
        </button>
      )}
      {open && columns.length > 0 && (
        <>
          <span aria-hidden="true" className={`h-5 w-0.5 ${LINE}`} />
          <ul className="flex items-start" aria-label={`Reports to ${node.name}`}>
            {columns.map(({ key, branch }, i) => (
              <li key={key} className="relative flex flex-col items-center px-2.5 pt-5">
                {columns.length > 1 && <span aria-hidden="true" className={`absolute top-0 h-0.5 ${LINE} ${i === 0 ? "left-1/2 right-0" : i === columns.length - 1 ? "left-0 right-1/2" : "inset-x-0"}`} />}
                <span aria-hidden="true" className={`absolute left-1/2 top-0 h-5 w-0.5 -translate-x-1/2 ${LINE}`} />
                {branch ? <ChartNode node={branch} depth={depth + 1} ctx={ctx} /> : (
                  <div className={`rounded-2xl border p-2.5 ${kpiTheme(ctx.tone(node)).card}`}>
                    <ul className="grid gap-2.5" style={{ gridTemplateColumns: `repeat(${wide}, 13rem)` }}>
                      {shown.map((c) => <li key={c.id} className="flex [&>*]:w-full">{ctx.card(c)}</li>)}
                    </ul>
                    {single.length > shown.length && (
                      <button type="button" onClick={() => setAll(true)} className="mt-2.5 w-full rounded-lg border border-slate-200 bg-white py-1.5 text-xs font-semibold text-blue-700 hover:bg-blue-50 focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-500">Show all {single.length}</button>
                    )}
                  </div>
                )}
              </li>
            ))}
          </ul>
        </>
      )}
    </div>
  );
}

/** The dotted area one chart sits on. `zoom` null: as large as fits the page. It opens centred on the top person. */
function ChartCanvas({ label, zoom, children }) {
  const area = useRef(null);
  const chart = useRef(null);
  const [fit, setFit] = useState(1);
  const scale = zoom ?? fit;
  const shown = useRef(scale);
  shown.current = scale;
  useLayoutEffect(() => {
    const measure = () => {
      if (!area.current || !chart.current) return;
      const css = getComputedStyle(area.current);
      const room = area.current.clientWidth - (parseFloat(css.paddingLeft) || 0) - (parseFloat(css.paddingRight) || 0);
      const width = chart.current.getBoundingClientRect().width / shown.current;
      if (room > 0 && width > 0) setFit(Math.max(SMALLEST_FIT, Math.min(1, Math.floor((room / width) * 100) / 100)));
    };
    measure();
    if (typeof ResizeObserver === "undefined") return undefined;
    const watch = new ResizeObserver(measure);
    watch.observe(area.current);
    watch.observe(chart.current);
    return () => watch.disconnect();
  }, []);
  useLayoutEffect(() => { const a = area.current; if (a) a.scrollLeft = (a.scrollWidth - a.clientWidth) / 2; }, [scale]);
  return (
    <div ref={area} tabIndex={0} role="region" aria-label={label} className="overflow-x-auto rounded-2xl border border-slate-200 bg-slate-50/70 p-4 focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-500 sm:p-6 dark:bg-slate-900/30"
      style={{ backgroundImage: "radial-gradient(rgb(148 163 184 / 0.25) 1px, transparent 1px)", backgroundSize: "18px 18px" }}>
      <div ref={chart} className="mx-auto w-max" style={{ zoom: scale }}>{children}</div>
    </div>
  );
}

/** Every manager as one light box across the page, with the people who report to them as cards inside. */
function ManagerBoxes({ roots, ctx }) {
  const managers = [];
  const walk = (n, above) => { if (n.children.length) { managers.push([n, above]); n.children.forEach((c) => walk(c, n)); } };
  roots.forEach((r) => walk(r, null));
  return (
    <div className="space-y-4">
      {managers.map(([m, above]) => (
        <ToneBox key={m.id} tone={ctx.tone(m)} aria-label={`People who report to ${m.name}`}>
          <div className="mb-3 flex flex-wrap items-center gap-3">
            <Avatar name={m.name} size="md" />
            <div className="min-w-0 flex-1">
              <h3 className="break-words text-sm font-semibold text-slate-900 dark:text-white">
                <button type="button" onClick={() => ctx.open(m.id)} className="rounded text-left hover:text-blue-700 hover:underline focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-500">{m.name}</button>
              </h3>
              <p className="break-words text-xs text-slate-600 dark:text-slate-300">{[m.job_title, above ? `Reports to ${above.name}` : "Top of the chart"].filter(Boolean).join(" · ")}</p>
            </div>
            <span className="rounded-full bg-white/80 px-2.5 py-1 text-xs font-semibold text-slate-700 ring-1 ring-slate-200">{peopleText(m.children.length)}</span>
            {ctx.onEdit && <EditButton label={m.name} compact onClick={() => ctx.onEdit(m.id)} />}
          </div>
          <div className={cardGrid}>{m.children.map((c) => <div key={c.id} className="flex [&>*]:w-full">{ctx.card(c)}</div>)}</div>
        </ToneBox>
      ))}
    </div>
  );
}

/** One person's place in the organization, opened from their card. */
function PersonDetails({ person, structure, names, blocked, onOpen, onEdit, onClose }) {
  useEffect(() => {
    const onKey = (e) => { if (e.key === "Escape") onClose(); };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [onClose]);
  const manager = structure.people.find((p) => p.id === person.manager_id);
  const reports = structure.people.filter((p) => p.manager_id === person.id);
  const someone = (p) => (
    <button type="button" onClick={() => onOpen(p.id)} className="flex w-full items-center gap-2.5 rounded-xl border border-slate-200 bg-white p-2 text-left transition hover:border-blue-300 hover:bg-blue-50 focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-500">
      <Avatar name={p.name} size="sm" /><span className="min-w-0"><span className="block break-words text-sm font-medium text-slate-900">{p.name}</span><span className="block break-words text-xs text-slate-500">{p.job_title || "No position yet"}</span></span>
    </button>
  );
  const facts = [["Department", names.dept.get(person.department_id)], ["Team", names.team.get(person.team_id)], ["Employee code", person.employee_code]];
  return (
    <DetailPanel title={`${person.name}'s place in the organization`} onClose={onClose} header={(
      <div className="flex items-center gap-3"><Avatar name={person.name} size="lg" /><div className="min-w-0"><h2 className="break-words text-base font-semibold text-slate-900">{person.name}</h2><p className="break-words text-sm text-slate-600">{person.job_title || "No position yet"}</p></div></div>)}>
      <div className="space-y-5">
        {blocked && <p className="flex gap-2 rounded-xl border border-amber-200 bg-amber-50 p-3 text-xs text-amber-900"><AlertTriangle className="h-4 w-4 shrink-0" aria-hidden="true" />People report to them, but they sign in as an employee, so they cannot approve requests. Give them the Manager role in User Management.</p>}
        <dl className="grid grid-cols-2 gap-2">
          {facts.filter(([k, v]) => v || k !== "Employee code").map(([k, v]) => (
            <div key={k} className="rounded-xl border border-slate-200 bg-slate-50 p-2.5"><dt className="text-xs text-slate-500">{k}</dt><dd className="mt-0.5 break-words text-sm font-medium text-slate-900">{v || "Not set"}</dd></div>
          ))}
        </dl>
        <div><h3 className="mb-1.5 text-xs font-semibold text-slate-600">Reports to</h3>{manager ? someone(manager) : <p className="text-sm text-slate-500">{reports.length ? "Nobody. They are at the top of the chart." : "No manager set."}</p>}</div>
        <div><h3 className="mb-1.5 text-xs font-semibold text-slate-600">People who report to them ({reports.length})</h3>
          {reports.length ? <ul className="space-y-1.5">{reports.map((p) => <li key={p.id}>{someone(p)}</li>)}</ul> : <p className="text-sm text-slate-500">Nobody reports to them.</p>}</div>
        {structure.can_edit && <PrimaryButton icon={Pencil} onClick={() => onEdit(person.id)}>Change their place</PrimaryButton>}
      </div>
    </DetailPanel>
  );
}

const FIX = {
  no_manager: ["People with no manager", "Press the pencil on a card and choose who the person reports to."],
  no_department: ["People with no department", "Press the pencil on a card and choose their department."],
  no_access: ["Managers who cannot approve yet", "People report to them, but they sign in as employees. Give them the Manager role in User Management, or choose another manager."],
};

export default function ReportingLines({ structure, onEdit, filter, setFilter, department, setDepartment }) {
  const [query, setQuery] = useState("");
  const [view, setView] = useState(() => (narrowScreen() ? "boxes" : "chart"));
  const [zoom, setZoom] = useState(null);                         // a step of ZOOMS; null: fit the page
  const [hover, setHover] = useState(null);
  const [opened, setOpened] = useState(null);
  const [toggled, setToggled] = useState(new Set());
  const edit = structure.can_edit;
  const names = useMemo(() => ({ dept: new Map(structure.departments.map((d) => [d.id, d.name])), team: new Map(structure.teams.map((t) => [t.id, t.name])) }), [structure]);
  const tones = useMemo(() => departmentTones(structure.departments), [structure]);
  const found = useMemo(() => peopleOfDepartment(searchPeople(structure, query), department), [structure, query, department]);
  const line = useMemo(() => (hover ? lineOf(found.people, hover) : null), [hover, found]);
  const noAccess = useMemo(() => new Set(structure.attention?.managers_without_access || []), [structure]);
  const close = useCallback(() => setOpened(null), []);
  const tone = (p) => tones.get(p.department_id) || "slate";
  const card = (p, still) => (
    <PersonCard person={p} department={names.dept.get(p.department_id)} team={names.team.get(p.team_id)} tone={tone(p)} edit={edit} blocked={edit && noAccess.has(p.id)}
      state={still ? "" : line ? (line.has(p.id) ? "on" : "dim") : found.hits?.has(p.id) ? "hit" : ""} onOpen={setOpened} onEdit={onEdit} onHover={still || view !== "chart" ? undefined : setHover} />
  );
  const ctx = { card, tone, toggled, open: setOpened, onEdit: edit ? onEdit : null, searching: !!found.hits,
    toggle: (id) => setToggled((s) => { const n = new Set(s); if (!n.delete(id)) n.add(id); return n; }) };
  const isAdmin = (p) => ADMINS.includes(p.role);
  const roots = treeOf(found.people, "manager_id");
  const leads = roots.filter((r) => r.children.length);
  const top = found.hits ? [] : roots.filter((r) => !r.children.length && isAdmin(r));
  const alone = roots.filter((r) => !r.children.length && !isAdmin(r));
  const grid = (list) => <div className={cardGrid}>{list.map((p) => <div key={p.id} className="flex [&>*]:w-full">{card(p, true)}</div>)}</div>;
  const person = opened && structure.people.find((p) => p.id === opened);
  const details = person && <PersonDetails person={person} structure={structure} names={names} blocked={edit && noAccess.has(person.id)} onOpen={setOpened} onEdit={(id) => { close(); onEdit(id); }} onClose={close} />;

  if (filter) {
    const left = structure.people.filter((p) => (filter === "no_access" ? noAccess.has(p.id) : !isAdmin(p) && (filter === "no_manager" ? !p.manager_id && !p.reports : !p.department_id)));
    return (
      <WithDetail detail={details}><ToneBox tone="amber">
        <div className="mb-4 flex flex-wrap items-start justify-between gap-3">
          <div className="min-w-0 flex-1"><h2 className="text-base font-semibold text-slate-900 dark:text-white">{FIX[filter][0]}</h2><p className="mt-0.5 text-sm text-slate-600 dark:text-slate-300">{FIX[filter][1]}</p></div>
          <SecondaryButton icon={X} onClick={() => setFilter(null)}>Show everyone</SecondaryButton>
        </div>
        {left.length ? grid(left) : <EmptyState icon={CheckCircle2} title="Nothing left to fix here" />}
      </ToneBox></WithDetail>
    );
  }
  const used = structure.departments.map((d) => ({ ...d, n: structure.people.filter((p) => p.department_id === d.id).length })).filter((d) => d.n);
  const chip = (on) => `inline-flex items-center gap-1.5 rounded-full border px-3 py-1 text-xs font-medium transition focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-500 ${on ? "border-blue-600 bg-blue-600 text-white" : "border-slate-200 bg-white text-slate-700 hover:border-blue-300 hover:bg-blue-50"}`;
  const small = "grid h-8 w-8 place-items-center rounded-lg text-slate-600 hover:bg-slate-100 disabled:opacity-40 focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-500";
  const many = leads.length > 1;
  return (
    <WithDetail detail={details}><Card title="Who reports to whom" bodyClass="space-y-4 p-3 sm:p-5">
      {structure.people.length === 0 ? (
        <EmptyState icon={Users} title="No people yet">{edit ? "Add your employees first. They then appear here." : "Nobody has been added yet."}</EmptyState>
      ) : (
        <>
          <div className="flex flex-wrap items-center gap-3">
            <div className="flex min-w-[14rem] flex-1"><SearchBox label="Search people" placeholder="Search a name, job title, department or team" value={query} onChange={setQuery} /></div>
            <div role="group" aria-label="How to show people" className="flex rounded-xl border border-slate-200 bg-slate-50 p-1">
              {[["chart", "Chart", GitBranch], ["boxes", "By manager", LayoutGrid]].map(([k, label, Icon]) => (
                <button key={k} type="button" aria-pressed={view === k} onClick={() => { setView(k); setHover(null); }}
                  className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-sm font-medium focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-500 ${view === k ? "bg-white text-blue-700 shadow-sm" : "text-slate-600 hover:text-slate-900"}`}><Icon className="h-4 w-4" aria-hidden="true" />{label}</button>
              ))}
            </div>
            {view === "chart" && (
              <div role="group" aria-label="Chart size" className="flex items-center rounded-xl border border-slate-200 bg-white p-1">
                <button type="button" aria-label="Make the chart smaller" disabled={zoom === 0} onClick={() => setZoom((z) => (z === null ? 2 : z - 1))} className={small}><Minus className="h-4 w-4" /></button>
                <button type="button" onClick={() => setZoom(null)} title="Fit the chart to the page" aria-label={zoom === null ? "The chart fits the page" : `${Math.round(ZOOMS[zoom] * 100)}%. Fit the chart to the page`}
                  className="w-11 rounded-lg py-1.5 text-center text-xs font-medium text-slate-600 hover:bg-slate-100 focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-500">{zoom === null ? "Fit" : `${Math.round(ZOOMS[zoom] * 100)}%`}</button>
                <button type="button" aria-label="Make the chart bigger" disabled={zoom === ZOOMS.length - 1} onClick={() => setZoom((z) => (z === null ? ZOOMS.length - 1 : z + 1))} className={small}><Plus className="h-4 w-4" /></button>
              </div>
            )}
          </div>
          {used.length > 1 && (
            <div role="group" aria-label="Show one department" className="flex flex-wrap gap-2">
              <button type="button" aria-pressed={!department} onClick={() => setDepartment(null)} className={chip(!department)}>All departments</button>
              {used.map((d) => (
                <button key={d.id} type="button" aria-pressed={department === d.id} onClick={() => setDepartment(department === d.id ? null : d.id)} className={chip(department === d.id)}>
                  <span aria-hidden="true" className={`h-2 w-2 rounded-full ring-1 ring-white ${kpiTheme(tones.get(d.id)).bar}`} />{d.name}<span className="opacity-70">{d.n}</span>
                </button>
              ))}
            </div>
          )}
          {found.people.length === 0 ? <EmptyState icon={Search} title="Nobody matches this search" /> : (
            <>
              {view === "boxes" ? <ManagerBoxes roots={roots} ctx={ctx} /> : leads.length > 0 && (
                <>
                  <p className="text-xs text-slate-500">Point at someone to light up their reporting line. Click a card for details.</p>
                  <div className="space-y-4">
                    {leads.map((r) => (
                      <ChartCanvas key={r.id} label={many ? `${r.name}'s chart` : "Chart"} zoom={zoom === null ? null : ZOOMS[zoom]}><ChartNode node={r} depth={0} ctx={ctx} /></ChartCanvas>
                    ))}
                  </div>
                </>
              )}
              {top.length > 0 && (
                <ToneBox tone="slate"><h3 className="mb-3 text-sm font-semibold text-slate-900 dark:text-white">Administrators with nobody reporting to them</h3>{grid(top)}</ToneBox>
              )}
              {(found.hits ? roots.filter((r) => !r.children.length) : alone).length > 0 && (
                <ToneBox tone={found.hits ? "slate" : "amber"}>
                  <h3 className="text-sm font-semibold text-slate-900 dark:text-white">{found.hits ? "Not under a manager" : `No manager set (${alone.length})`}</h3>
                  {edit && !found.hits && <p className="text-xs text-slate-600 dark:text-slate-300">Press the pencil on a card and choose who the person reports to.</p>}
                  <div className="mt-3">{grid(found.hits ? roots.filter((r) => !r.children.length) : alone)}</div>
                </ToneBox>
              )}
            </>
          )}
        </>
      )}
    </Card></WithDetail>
  );
}
