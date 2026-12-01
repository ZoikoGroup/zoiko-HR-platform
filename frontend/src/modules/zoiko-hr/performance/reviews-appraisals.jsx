/**
 * Performance → Reviews & Appraisals. Review cycles: HR launches a cycle; each person's appraisal moves through
 * self-assessment → manager assessment (every rating with evidence) → calibration (when required) → final, and the cycle
 * shows where everyone is. Managers assess their team here; HR finalises. The second tab keeps feedback, 360 and one-off
 * reviews.
 */
import { useEffect, useMemo, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { ArrowLeft, Bell, CheckCircle2, Eye, Loader2, Lock, Plus, Rocket, X } from "lucide-react";
import HRPage from "../../../components/HRPage";
import PerformanceTabs from "./PerformanceTabs.jsx";
import PerformanceReviews from "./reviews.jsx";
import { StageBar, STAGE_META } from "./overview.jsx";
import { calibrateAppraisal, closeReviewCycle, finaliseAppraisal, getReviewCycle, launchReviewCycle, listReviewCycles,
  remindReviewCycle, submitManagerAssessment } from "../../../service/goLiveService";
import { getDepartments, getHrEmployees, getPerformanceGoals, updatePerformanceAppraisal } from "../../../service/hrService";

const KINDS = [["annual", "Annual"], ["mid_year", "Mid-year"], ["quarterly", "Quarterly"], ["other", "Other"]];
const RATINGS = ["Exceeds", "Meets", "Partly meets", "Below"];
const OVERALL = ["Outstanding", "Exceeds expectations", "Meets expectations", "Partly meets expectations", "Below expectations"];
const STAGE_PILL = { self_review: "bg-amber-50 text-amber-700", manager_review: "bg-sky-50 text-sky-700", calibration: "bg-violet-50 text-violet-700",
  finalise: "bg-indigo-50 text-indigo-700", completed: "bg-emerald-50 text-emerald-700" };
const input = "w-full rounded-lg border border-gray-200 px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-indigo-500";
const lbl = "mb-1 block text-xs font-medium text-gray-600";
const asList = (r) => (Array.isArray(r) ? r : r?.items || r?.data || []);
const nameOf = (e) => e?.full_name || e?.fullName || [e?.first_name ?? e?.firstName, e?.last_name ?? e?.lastName].filter(Boolean).join(" ") || e?.email || `#${e?.id}`;

function Modal({ title, subtitle, onClose, children, wide }) {
  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4">
      <div role="dialog" aria-label={title} className={`flex max-h-[92vh] w-full flex-col overflow-hidden rounded-xl bg-white shadow-xl ${wide ? "max-w-3xl" : "max-w-lg"}`}>
        <div className="flex items-start justify-between border-b border-gray-100 px-6 py-4">
          <div className="min-w-0"><h2 className="text-lg font-bold text-gray-900">{title}</h2>{subtitle && <p className="truncate text-xs text-gray-500">{subtitle}</p>}</div>
          <button type="button" aria-label="Close" onClick={onClose} className="text-gray-400 hover:text-gray-600"><X size={18} /></button>
        </div>
        <div className="overflow-y-auto px-6 py-5">{children}</div>
      </div>
    </div>
  );
}

const ErrorLine = ({ text }) => (text ? <p role="alert" className="mb-3 rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-700">{text}</p> : null);

// ── launch a cycle ──────────────────────────────────────────────────────────────────────────────────────────────────
function LaunchDialog({ onClose, onLaunched }) {
  const year = new Date().getFullYear();
  const [f, setF] = useState({ name: `${year} Annual Review`, kind: "annual", period_start: `${year}-01-01`, period_end: `${year}-12-31`,
    self_review_due: "", manager_review_due: "", type: "all", ids: [] });
  const [departments, setDepartments] = useState([]);
  const [people, setPeople] = useState([]);
  const [q, setQ] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [picked, setPicked] = useState({});              // id -> name of everyone chosen (they stay chosen while searching)
  useEffect(() => { getDepartments({ per_page: 200 }).then((r) => setDepartments(asList(r?.data ?? r))).catch(() => {}); }, []);
  useEffect(() => {                                      // people are searched on the server, so nobody is out of reach
    if (f.type !== "employees") return undefined;
    const t = setTimeout(() => {
      getHrEmployees({ per_page: 50, include_all_roles: true, search: q.trim() || undefined }).then((r) => setPeople(asList(r))).catch(() => setPeople([]));
    }, 250);
    return () => clearTimeout(t);
  }, [q, f.type]);
  const set = (k) => (e) => setF((x) => ({ ...x, [k]: e.target.value }));
  const toggle = (id, label) => {
    setF((x) => ({ ...x, ids: x.ids.includes(id) ? x.ids.filter((i) => i !== id) : [...x.ids, id] }));
    if (label) setPicked((m) => { const n = { ...m }; if (n[id]) delete n[id]; else n[id] = label; return n; });
  };
  const shown = people;
  const submit = async () => {
    setError("");
    if (f.name.trim().length < 2) { setError("Give the cycle a name."); return; }
    if (f.type !== "all" && !f.ids.length) { setError(f.type === "departments" ? "Choose at least one department." : "Choose at least one person."); return; }
    setBusy(true);
    try {
      const res = await launchReviewCycle({ name: f.name.trim(), kind: f.kind, period_start: f.period_start || null, period_end: f.period_end || null,
        self_review_due: f.self_review_due || null, manager_review_due: f.manager_review_due || null, audience: { type: f.type, ids: f.ids } });
      onLaunched(res);
    } catch (e) { setError(e?.message || "The cycle could not be launched."); } finally { setBusy(false); }
  };
  return (
    <Modal title="Launch a review cycle" subtitle="Everyone in it gets an appraisal, with their manager as reviewer, and is told." onClose={onClose}>
      <ErrorLine text={error} />
      <div className="space-y-4">
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-[minmax(0,1fr)_10rem]">
          <div><label htmlFor="cy-name" className={lbl}>Name</label><input id="cy-name" value={f.name} maxLength={50} onChange={set("name")} className={input} /></div>
          <div><label htmlFor="cy-kind" className={lbl}>Kind</label><select id="cy-kind" value={f.kind} onChange={set("kind")} className={input}>{KINDS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select></div>
        </div>
        <div className="grid grid-cols-2 gap-3">
          <div><label htmlFor="cy-ps" className={lbl}>Period from</label><input id="cy-ps" type="date" value={f.period_start} onChange={set("period_start")} className={input} /></div>
          <div><label htmlFor="cy-pe" className={lbl}>Period to</label><input id="cy-pe" type="date" value={f.period_end} onChange={set("period_end")} className={input} /></div>
          <div><label htmlFor="cy-sd" className={lbl}>Self-assessments due</label><input id="cy-sd" type="date" value={f.self_review_due} onChange={set("self_review_due")} className={input} /></div>
          <div><label htmlFor="cy-md" className={lbl}>Manager assessments due</label><input id="cy-md" type="date" value={f.manager_review_due} onChange={set("manager_review_due")} className={input} /></div>
        </div>
        <fieldset>
          <legend className={lbl}>Who is in it</legend>
          <div className="flex flex-wrap gap-4 text-sm">
            {[["all", "Everyone"], ["departments", "Departments"], ["employees", "Chosen people"]].map(([v, l]) => (
              <label key={v} className="flex items-center gap-1.5"><input type="radio" name="cy-aud" checked={f.type === v} onChange={() => setF((x) => ({ ...x, type: v, ids: [] }))} />{l}</label>
            ))}
          </div>
        </fieldset>
        {f.type === "departments" && (
          <ul aria-label="Departments" className="max-h-48 space-y-1 overflow-y-auto rounded-lg border border-gray-100 p-2 text-sm">
            {departments.map((d) => <li key={d.id}><label className="flex items-center gap-2"><input type="checkbox" checked={f.ids.includes(d.id)} onChange={() => toggle(d.id)} />{d.name}</label></li>)}
            {!departments.length && <li className="text-gray-400">No departments.</li>}
          </ul>
        )}
        {f.type === "employees" && (
          <div>
            <input aria-label="Search people" value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search people…" className={`${input} mb-2`} />
            <ul aria-label="People" className="max-h-48 space-y-1 overflow-y-auto rounded-lg border border-gray-100 p-2 text-sm">
              {shown.map((p) => <li key={p.id}><label className="flex items-center gap-2"><input type="checkbox" checked={f.ids.includes(p.id)} onChange={() => toggle(p.id, nameOf(p))} aria-label={`Include ${nameOf(p)}`} />{nameOf(p)}<span className="truncate text-xs text-gray-400">{p.email}</span></label></li>)}
              {!shown.length && <li className="text-gray-400">Nobody matches.</li>}
            </ul>
            {f.ids.length > 0 && <p className="mt-1 text-xs text-gray-500">Chosen: {f.ids.map((i) => picked[i] || `#${i}`).join(", ")}</p>}
          </div>
        )}
      </div>
      <div className="mt-5 flex justify-end gap-3">
        <button type="button" onClick={onClose} className="rounded-lg border border-gray-200 px-4 py-2 text-sm">Cancel</button>
        <button type="button" onClick={submit} disabled={busy} className="inline-flex items-center gap-2 rounded-lg bg-indigo-600 px-4 py-2 text-sm font-semibold text-white hover:bg-indigo-700 disabled:bg-indigo-300">
          {busy ? <Loader2 size={14} className="animate-spin" /> : <Rocket size={14} />}{busy ? "Launching…" : "Launch cycle"}
        </button>
      </div>
    </Modal>
  );
}

// ── what the employee wrote ─────────────────────────────────────────────────────────────────────────────────────────
function SelfAssessmentView({ sa }) {
  if (!sa) return <p className="text-sm text-gray-500">The self-assessment is not in yet.</p>;
  const rows = [["What went well", sa.went_well], ["What was difficult", sa.difficult], ["Support wanted", sa.support], ["Development", sa.development], ["Wellbeing", sa.wellbeing]];
  return (
    <dl className="space-y-2 text-sm">
      {(sa.goals || []).length > 0 && (
        <div><dt className="text-xs font-medium text-gray-500">Goals</dt>
          <dd><ul className="list-disc pl-5">{sa.goals.map((g, i) => <li key={i}><span className="font-medium">{g.goal}</span>{g.achievement ? `: ${g.achievement}` : ""}</li>)}</ul></dd></div>
      )}
      {rows.filter(([, v]) => v).map(([k, v]) => <div key={k}><dt className="text-xs font-medium text-gray-500">{k}</dt><dd className="whitespace-pre-line text-gray-800">{v}</dd></div>)}
    </dl>
  );
}

// ── manager assessment ──────────────────────────────────────────────────────────────────────────────────────────────
function AssessDialog({ row, onClose, onDone }) {
  const [goals, setGoals] = useState([]);
  const [comps, setComps] = useState([{ name: "Collaboration", rating: "", evidence: "" }, { name: "Ownership", rating: "", evidence: "" }]);
  const [f, setF] = useState({ overall_recommendation: "", strengths: "", development_needs: "" });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  useEffect(() => {
    getPerformanceGoals(row.employee_id).then((r) => {
      const list = asList(r);
      setGoals((list.length ? list.map((g) => g.title) : ["Overall contribution"]).map((g) => ({ goal: g, rating: "", evidence: "" })));
    }).catch(() => setGoals([{ goal: "Overall contribution", rating: "", evidence: "" }]));
  }, [row.employee_id]);
  const setRow = (setter, i, k) => (e) => setter((all) => all.map((x, j) => (j === i ? { ...x, [k]: e.target.value } : x)));
  const submit = async () => {
    setError("");
    const rated = goals.filter((g) => g.rating);
    if (!rated.length) { setError("Rate at least one goal."); return; }
    if (rated.some((g) => !g.evidence.trim())) { setError("Give the evidence for every rating."); return; }
    const c = comps.filter((x) => x.name.trim() && x.rating);
    if (c.some((x) => !x.evidence.trim())) { setError("Give the evidence for every competency rating."); return; }
    if (!f.overall_recommendation.trim()) { setError("Give an overall recommendation."); return; }
    setBusy(true);
    try {
      await submitManagerAssessment(row.id, { goals: rated, competencies: c, ...f });
      onDone("Manager assessment saved. HR has been told it is ready to finalise.");
    } catch (e) { setError(e?.message || "The assessment could not be saved."); } finally { setBusy(false); }
  };
  return (
    <Modal wide title={`Assess ${row.employee_name}`} subtitle={`${row.cycle} · every rating needs evidence`} onClose={onClose}>
      <ErrorLine text={error} />
      <div className="grid gap-5 lg:grid-cols-[minmax(0,1fr)_16rem]">
        <div className="space-y-4">
          <section aria-label="Goal ratings">
            <h3 className="mb-2 text-sm font-semibold text-gray-900">Goals</h3>
            <ul className="space-y-3">
              {goals.map((g, i) => (
                <li key={i} className="rounded-lg border border-gray-100 p-3">
                  <div className="grid grid-cols-1 gap-2 sm:grid-cols-[minmax(0,1fr)_9rem]">
                    <input aria-label={`Goal ${i + 1}`} value={g.goal} onChange={setRow(setGoals, i, "goal")} className={`${input} font-medium`} />
                    <select aria-label={`Rating for ${g.goal}`} value={g.rating} onChange={setRow(setGoals, i, "rating")} className={input}>
                      <option value="">Rating…</option>{RATINGS.map((r) => <option key={r} value={r}>{r}</option>)}
                    </select>
                  </div>
                  <textarea aria-label={`Evidence for ${g.goal}`} rows={2} value={g.evidence} onChange={setRow(setGoals, i, "evidence")} placeholder="Evidence: what they did, with examples" className={`${input} mt-2`} />
                </li>
              ))}
            </ul>
            <button type="button" onClick={() => setGoals((x) => [...x, { goal: "", rating: "", evidence: "" }])} className="mt-2 inline-flex items-center gap-1 text-xs font-semibold text-indigo-600"><Plus size={12} />Add goal</button>
          </section>
          <section aria-label="Competencies">
            <h3 className="mb-2 text-sm font-semibold text-gray-900">Competencies <span className="font-normal text-gray-400">(optional)</span></h3>
            <ul className="space-y-3">
              {comps.map((c, i) => (
                <li key={i} className="grid grid-cols-1 gap-2 sm:grid-cols-[10rem_8rem_minmax(0,1fr)]">
                  <input aria-label={`Competency ${i + 1}`} value={c.name} onChange={setRow(setComps, i, "name")} className={input} />
                  <select aria-label={`Rating for ${c.name}`} value={c.rating} onChange={setRow(setComps, i, "rating")} className={input}><option value="">—</option>{RATINGS.map((r) => <option key={r} value={r}>{r}</option>)}</select>
                  <input aria-label={`Evidence for ${c.name}`} value={c.evidence} onChange={setRow(setComps, i, "evidence")} placeholder="Evidence" className={input} />
                </li>
              ))}
            </ul>
          </section>
          <div className="grid gap-3">
            <div><label htmlFor="as-rec" className={lbl}>Overall recommendation</label><input id="as-rec" value={f.overall_recommendation} maxLength={300} onChange={(e) => setF({ ...f, overall_recommendation: e.target.value })} placeholder="e.g. Ready for a senior role" className={input} /></div>
            <div><label htmlFor="as-str" className={lbl}>Strengths</label><textarea id="as-str" rows={2} value={f.strengths} onChange={(e) => setF({ ...f, strengths: e.target.value })} className={input} /></div>
            <div><label htmlFor="as-dev" className={lbl}>Development needs</label><textarea id="as-dev" rows={2} value={f.development_needs} onChange={(e) => setF({ ...f, development_needs: e.target.value })} className={input} /></div>
          </div>
        </div>
        <aside className="rounded-lg bg-gray-50 p-3" aria-label="Their self-assessment">
          <h3 className="mb-2 text-sm font-semibold text-gray-900">Their self-assessment</h3>
          <SelfAssessmentView sa={row.self_assessment} />
        </aside>
      </div>
      <div className="mt-5 flex justify-end gap-3">
        <button type="button" onClick={onClose} className="rounded-lg border border-gray-200 px-4 py-2 text-sm">Cancel</button>
        <button type="button" onClick={submit} disabled={busy} className="rounded-lg bg-indigo-600 px-4 py-2 text-sm font-semibold text-white hover:bg-indigo-700 disabled:bg-indigo-300">{busy ? "Saving…" : "Submit assessment"}</button>
      </div>
    </Modal>
  );
}

// ── finalise ────────────────────────────────────────────────────────────────────────────────────────────────────────
function FinaliseDialog({ row, onClose, onDone }) {
  const [f, setF] = useState({ overall_rating_label: "", manager_summary: "", development_priorities: "", final_score: "", salary_hike: "", recommendation: "" });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const ma = row.manager_assessment || {};
  const submit = async () => {
    setError("");
    if (!f.overall_rating_label || !f.manager_summary.trim()) { setError("Choose the overall rating and write a summary."); return; }
    setBusy(true);
    try {
      const extra = {};
      if (f.final_score !== "") extra.final_score = Number(f.final_score);
      if (f.salary_hike !== "") extra.salary_hike = Number(f.salary_hike);
      if (f.recommendation) extra.recommendation = f.recommendation;
      if (Object.keys(extra).length) await updatePerformanceAppraisal(row.id, extra);        // the outcome's numbers, before it is final
      await finaliseAppraisal(row.id, { overall_rating_label: f.overall_rating_label, manager_summary: f.manager_summary.trim(),
        development_priorities: f.development_priorities.split("\n").map((x) => x.trim()).filter(Boolean) });
      onDone(`${row.employee_name}'s appraisal is final and has been shared with them.`);
    } catch (e) { setError(e?.message || "The appraisal could not be finalised."); } finally { setBusy(false); }
  };
  return (
    <Modal wide title={`Finalise ${row.employee_name}`} subtitle={`${row.cycle} · shared with the employee once final`} onClose={onClose}>
      <ErrorLine text={error} />
      {ma.overall_recommendation && (
        <div className="mb-4 rounded-lg bg-gray-50 p-3 text-sm">
          <p className="text-xs font-medium text-gray-500">Manager assessment</p>
          <ul className="mt-1 list-disc pl-5">{(ma.goals || []).map((g, i) => <li key={i}><span className="font-medium">{g.goal}</span>: {g.rating} — {g.evidence}</li>)}</ul>
          <p className="mt-1">Recommendation: <span className="font-medium">{ma.overall_recommendation}</span></p>
        </div>
      )}
      <div className="grid gap-3 sm:grid-cols-2">
        <div className="sm:col-span-2"><label htmlFor="fi-rating" className={lbl}>Overall rating</label>
          <select id="fi-rating" value={f.overall_rating_label} onChange={(e) => setF({ ...f, overall_rating_label: e.target.value })} className={input}><option value="">Choose…</option>{OVERALL.map((o) => <option key={o} value={o}>{o}</option>)}</select></div>
        <div className="sm:col-span-2"><label htmlFor="fi-sum" className={lbl}>Summary for the employee</label><textarea id="fi-sum" rows={3} value={f.manager_summary} onChange={(e) => setF({ ...f, manager_summary: e.target.value })} className={input} /></div>
        <div className="sm:col-span-2"><label htmlFor="fi-dev" className={lbl}>Development priorities <span className="font-normal text-gray-400">(one per line)</span></label><textarea id="fi-dev" rows={2} value={f.development_priorities} onChange={(e) => setF({ ...f, development_priorities: e.target.value })} className={input} /></div>
        <div><label htmlFor="fi-score" className={lbl}>Final score (0–5)</label><input id="fi-score" type="number" min={0} max={5} step="0.1" value={f.final_score} onChange={(e) => setF({ ...f, final_score: e.target.value })} className={input} /></div>
        <div><label htmlFor="fi-hike" className={lbl}>Salary increase (%)</label><input id="fi-hike" type="number" min={0} max={100} step="0.5" value={f.salary_hike} onChange={(e) => setF({ ...f, salary_hike: e.target.value })} className={input} /></div>
        <div className="sm:col-span-2"><label htmlFor="fi-rec" className={lbl}>Outcome</label>
          <select id="fi-rec" value={f.recommendation} onChange={(e) => setF({ ...f, recommendation: e.target.value })} className={input}>
            <option value="">None</option><option value="promotion">Promotion</option><option value="bonus">Bonus</option><option value="promotion_bonus">Promotion and bonus</option><option value="improvement_plan">Improvement plan</option>
          </select></div>
      </div>
      <div className="mt-5 flex justify-end gap-3">
        <button type="button" onClick={onClose} className="rounded-lg border border-gray-200 px-4 py-2 text-sm">Cancel</button>
        <button type="button" onClick={submit} disabled={busy} className="inline-flex items-center gap-2 rounded-lg bg-emerald-600 px-4 py-2 text-sm font-semibold text-white hover:bg-emerald-700 disabled:bg-emerald-300"><CheckCircle2 size={14} />{busy ? "Finalising…" : "Finalise and share"}</button>
      </div>
    </Modal>
  );
}

function ViewDialog({ row, onClose }) {
  const ma = row.manager_assessment || {};
  return (
    <Modal wide title={row.employee_name} subtitle={`${row.cycle} · ${row.stage_label}`} onClose={onClose}>
      <div className="grid gap-5 md:grid-cols-2">
        <section><h3 className="mb-2 text-sm font-semibold">Self-assessment</h3><SelfAssessmentView sa={row.self_assessment} /></section>
        <section><h3 className="mb-2 text-sm font-semibold">Manager assessment</h3>
          {ma.overall_recommendation ? (
            <div className="space-y-2 text-sm">
              <ul className="list-disc pl-5">{(ma.goals || []).map((g, i) => <li key={i}><span className="font-medium">{g.goal}</span>: {g.rating} — {g.evidence}</li>)}</ul>
              {(ma.competencies || []).length > 0 && <ul className="list-disc pl-5">{ma.competencies.map((c, i) => <li key={i}>{c.name}: {c.rating} — {c.evidence}</li>)}</ul>}
              <p>Recommendation: <span className="font-medium">{ma.overall_recommendation}</span></p>
              {ma.strengths && <p>Strengths: {ma.strengths}</p>}
              {ma.development_needs && <p>Development: {ma.development_needs}</p>}
            </div>) : <p className="text-sm text-gray-500">Not in yet.</p>}
        </section>
      </div>
      {row.stage === "completed" && (
        <section className="mt-5 rounded-lg bg-emerald-50 p-3 text-sm">
          <p className="font-semibold text-emerald-800">{row.overall_rating_label}</p>
          <p className="mt-1 whitespace-pre-line text-gray-800">{row.manager_summary}</p>
          {(row.development_priorities || []).length > 0 && <ul className="mt-1 list-disc pl-5">{row.development_priorities.map((d) => <li key={d}>{d}</li>)}</ul>}
          <p className="mt-1 text-xs text-gray-600">{[row.final_score != null && `Score ${row.final_score}/5`, row.salary_hike != null && `Increase ${row.salary_hike}%`, row.recommendation && `Outcome: ${row.recommendation.replace("_", " ")}`].filter(Boolean).join(" · ")}</p>
          {row.employee_comments && <p className="mt-2 text-xs text-gray-600">Employee's comments: {row.employee_comments}</p>}
        </section>
      )}
    </Modal>
  );
}

// ── one cycle ───────────────────────────────────────────────────────────────────────────────────────────────────────
function CycleDetail({ id, canManageCycles, onBack }) {
  const [data, setData] = useState(null);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [stage, setStage] = useState("");
  const [q, setQ] = useState("");
  const [dialog, setDialog] = useState(null);           // { kind: assess|finalise|view, row }
  const load = () => getReviewCycle(id).then(setData).catch((e) => setError(e?.message || "The cycle could not be loaded."));
  useEffect(() => { load(); }, [id]);   // eslint-disable-line react-hooks/exhaustive-deps
  const rows = useMemo(() => (data?.appraisals || []).filter((r) => (!stage || r.stage === stage)
    && (!q || `${r.employee_name} ${r.department || ""} ${r.reviewer_name || ""}`.toLowerCase().includes(q.toLowerCase()))), [data, stage, q]);
  const done = (msg) => { setDialog(null); setNotice(msg); load(); };
  const act = async (fn, msg) => { setError(""); try { await fn(); done(msg); } catch (e) { setError(e?.message || "That did not work."); } };
  if (!data) return <div className="py-10 text-center text-gray-500">{error || <Loader2 className="mx-auto animate-spin" />}</div>;
  return (
    <div className="space-y-4">
      <button type="button" onClick={onBack} className="inline-flex items-center gap-1 text-sm font-medium text-indigo-600"><ArrowLeft size={14} />All cycles</button>
      <section className="rounded-xl border border-gray-100 bg-white p-5 shadow-sm">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <h2 className="text-lg font-semibold text-gray-900">{data.name}</h2>
            <p className="text-sm text-gray-500">{data.total} people · {data.completed_pct}% complete{data.self_review_due ? ` · self-assessments due ${data.self_review_due}` : ""}{data.manager_review_due ? ` · manager assessments due ${data.manager_review_due}` : ""}</p>
          </div>
          {canManageCycles && data.status === "active" && (
            <div className="flex flex-wrap gap-2">
              <button type="button" onClick={() => act(() => remindReviewCycle(id), "Reminders sent to everyone with a step to do.")} className="inline-flex items-center gap-1.5 rounded-lg border border-gray-200 px-3 py-1.5 text-sm"><Bell size={14} />Send reminders</button>
              <button type="button" onClick={() => { if (window.confirm("Close this cycle? Appraisals stay as they are.")) act(() => closeReviewCycle(id), "Cycle closed."); }} className="inline-flex items-center gap-1.5 rounded-lg border border-gray-200 px-3 py-1.5 text-sm"><Lock size={14} />Close cycle</button>
            </div>
          )}
          {data.status === "closed" && <span className="rounded-full bg-gray-100 px-2.5 py-1 text-xs font-semibold text-gray-600">Closed</span>}
        </div>
        <div className="mt-3"><StageBar stages={data.stages} total={data.total} /></div>
        <div className="mt-3 flex flex-wrap gap-2" role="group" aria-label="Filter by stage">
          <button type="button" onClick={() => setStage("")} className={`rounded-full px-3 py-1 text-xs font-semibold ${!stage ? "bg-gray-900 text-white" : "bg-gray-100 text-gray-600"}`}>All {data.total}</button>
          {STAGE_META.filter(([k]) => k !== "calibration" || data.calibration_required).map(([k, label]) => (
            <button key={k} type="button" onClick={() => setStage(k)} className={`rounded-full px-3 py-1 text-xs font-semibold ${stage === k ? "bg-gray-900 text-white" : "bg-gray-100 text-gray-600"}`}>{label} {data.stages?.[k] ?? 0}</button>
          ))}
        </div>
      </section>
      {notice && <p role="status" className="rounded-lg border border-emerald-200 bg-emerald-50 px-4 py-2 text-sm text-emerald-800">{notice}</p>}
      <ErrorLine text={error} />
      <input aria-label="Search the cycle" value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search by name, department or reviewer…" className={`${input} max-w-md`} />
      <ul className="divide-y divide-gray-50 rounded-xl border border-gray-100 bg-white shadow-sm" aria-label="Appraisals in this cycle">
        {rows.length === 0 && <li className="p-6 text-center text-sm text-gray-500">Nobody here.</li>}
        {rows.map((r) => (
          <li key={r.id} className="grid grid-cols-1 items-center gap-2 px-4 py-3 sm:grid-cols-[minmax(0,1.4fr)_minmax(0,1fr)_10rem_auto]">
            <div className="min-w-0"><p className="truncate text-sm font-medium text-gray-900">{r.employee_name}</p><p className="truncate text-xs text-gray-500">{r.department || "—"}</p></div>
            <p className="truncate text-xs text-gray-600">Reviewer: {r.reviewer_name || "HR"}</p>
            <div><span className={`inline-block rounded-full px-2.5 py-0.5 text-xs font-semibold ${STAGE_PILL[r.stage]}`}>{r.stage_label}</span>
              {r.overall_rating_label && <p className="mt-0.5 text-xs text-gray-600">{r.overall_rating_label}</p>}</div>
            <div className="flex flex-wrap justify-end gap-2">
              {r.can_assess && <button type="button" onClick={() => setDialog({ kind: "assess", row: r })} className="rounded-lg bg-indigo-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-indigo-700">{r.stage === "self_review" ? "Assess early" : "Assess"}</button>}
              {r.can_calibrate && <button type="button" onClick={() => act(() => calibrateAppraisal(r.id), `${r.employee_name}'s appraisal is calibrated.`)} className="rounded-lg bg-violet-600 px-3 py-1.5 text-xs font-semibold text-white">Calibrate</button>}
              {r.can_finalise && <button type="button" onClick={() => setDialog({ kind: "finalise", row: r })} className="rounded-lg bg-emerald-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-emerald-700">Finalise</button>}
              <button type="button" aria-label={`View ${r.employee_name}`} onClick={() => setDialog({ kind: "view", row: r })} className="rounded-lg border border-gray-200 p-1.5 text-gray-500 hover:bg-gray-50"><Eye size={14} /></button>
            </div>
          </li>
        ))}
      </ul>
      {dialog?.kind === "assess" && <AssessDialog row={dialog.row} onClose={() => setDialog(null)} onDone={done} />}
      {dialog?.kind === "finalise" && <FinaliseDialog row={dialog.row} onClose={() => setDialog(null)} onDone={done} />}
      {dialog?.kind === "view" && <ViewDialog row={dialog.row} onClose={() => setDialog(null)} />}
    </div>
  );
}

function Cycles() {
  const [params, setParams] = useSearchParams();
  const open = Number(params.get("cycle")) || null;
  const [data, setData] = useState(null);
  const [error, setError] = useState("");
  const [launching, setLaunching] = useState(false);
  const [notice, setNotice] = useState("");
  const load = () => listReviewCycles().then(setData).catch((e) => { setData({ items: [] }); setError(e?.message || "Review cycles could not be loaded."); });
  useEffect(() => { load(); }, []);
  const go = (id) => setParams(id ? { cycle: String(id) } : {});
  if (open) return <CycleDetail id={open} canManageCycles={!!data?.can_launch} onBack={() => { go(null); load(); }} />;
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <p className="text-sm text-gray-600">Each person in a cycle writes a self-assessment, their manager assesses it with evidence, and HR finalises and shares the outcome.</p>
        {data?.can_launch && <button type="button" onClick={() => setLaunching(true)} className="inline-flex items-center gap-2 rounded-lg bg-indigo-600 px-4 py-2 text-sm font-semibold text-white hover:bg-indigo-700"><Rocket size={14} />Launch a cycle</button>}
      </div>
      {notice && <p role="status" className="rounded-lg border border-emerald-200 bg-emerald-50 px-4 py-2 text-sm text-emerald-800">{notice}</p>}
      <ErrorLine text={error} />
      {data === null ? <div className="py-10 text-center"><Loader2 className="mx-auto animate-spin text-gray-400" /></div>
        : data.items.length === 0 ? (
          <div className="rounded-xl border border-dashed border-gray-200 p-10 text-center text-sm text-gray-500">No review cycles yet.{data.can_launch ? " Launch the first one to start appraisals." : ""}</div>
        ) : (
          <ul className="grid gap-3 md:grid-cols-2" aria-label="Review cycles">
            {data.items.map((c) => (
              <li key={c.id}>
                <button type="button" onClick={() => go(c.id)} className="w-full rounded-xl border border-gray-100 bg-white p-4 text-left shadow-sm hover:border-indigo-200">
                  <div className="mb-1 flex items-center justify-between gap-2">
                    <span className="font-semibold text-gray-900">{c.name}</span>
                    <span className={`rounded-full px-2 py-0.5 text-[11px] font-semibold ${c.status === "active" ? "bg-emerald-50 text-emerald-700" : "bg-gray-100 text-gray-500"}`}>{c.status === "active" ? "Active" : "Closed"}</span>
                  </div>
                  <p className="mb-2 text-xs text-gray-500">{KINDS.find(([v]) => v === c.kind)?.[1]} · {c.total} people · {c.completed_pct}% complete</p>
                  <StageBar stages={c.stages} total={c.total} />
                  <p className="mt-2 text-xs text-gray-600">{STAGE_META.filter(([k]) => c.stages?.[k]).map(([k, l]) => `${l}: ${c.stages[k]}`).join(" · ")}</p>
                </button>
              </li>
            ))}
          </ul>
        )}
      {launching && <LaunchDialog onClose={() => setLaunching(false)} onLaunched={(res) => { setLaunching(false); setNotice(`“${res.cycle.name}” launched: ${res.created} appraisal(s) created${res.skipped ? `, ${res.skipped} already had one` : ""}. Everyone has been told.`); load(); }} />}
    </div>
  );
}

export default function ReviewsAndAppraisals() {
  const [tab, setTab] = useState("cycles");
  return (
    <HRPage title="Reviews & Appraisals" subtitle="Review cycles from self-assessment to final rating, plus feedback, 360 and one-off reviews.">
      <PerformanceTabs />
      <div role="tablist" aria-label="Reviews and appraisals" className="mb-5 inline-flex rounded-lg bg-gray-100 p-1 text-sm">
        {[["cycles", "Review cycles"], ["feedback", "Feedback & one-off reviews"]].map(([k, l]) => (
          <button key={k} role="tab" type="button" aria-selected={tab === k} onClick={() => setTab(k)}
            className={`rounded-md px-3 py-1.5 font-medium ${tab === k ? "bg-white text-gray-900 shadow-sm" : "text-gray-600"}`}>{l}</button>
        ))}
      </div>
      {tab === "cycles" ? <Cycles /> : <PerformanceReviews embedded />}
    </HRPage>
  );
}
