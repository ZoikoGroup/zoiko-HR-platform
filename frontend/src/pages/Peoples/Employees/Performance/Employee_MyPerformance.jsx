// ESS "My performance": everything about me in one place, and what I have to do.
// - Overview: what is waiting for me, my goals' progress, my latest rating.
// - Goals: update the progress of my goals and add my own (my manager is told).
// - Reviews: write my self-assessment when a review cycle opens; see the outcome when it is final; comment on it.
// - Probation & PIPs: comment on a probation review before it is issued; read and respond to an improvement plan.
// - Feedback: what colleagues and managers wrote, and earlier reviews.
// - Internal move: ask HR for an internal transfer.
// Acknowledging a review or appraisal (in Documents) confirms you have read it; it never means you agree with it.
import { useCallback, useEffect, useState } from "react";
import { CheckCircle2, Loader2, Plus, Send, Target } from "lucide-react";
import EmployeePageShell from "../../../../components/employee/EmployeePageShell";
import {
  addMyGoal, commentOnMyAppraisal, commentOnMyPip, commentOnMyProbationReview, getMyPerformance, listMyTransferRequests,
  requestTransfer, submitSelfAssessment, updateMyGoalProgress,
} from "../../../../service/goLiveService";
import { getDepartments } from "../../../../service/hrService";

const input = "mt-1 w-full rounded-xl border border-slate-300 px-3 py-2 text-sm focus:border-blue-500 focus:outline-none focus:ring-1 focus:ring-blue-500";
const RECOMMEND = { on_track: "On track", concerns: "Concerns raised", recommend_confirm: "Recommend confirmation",
  recommend_extend: "Recommend extension", recommend_end: "Recommend ending employment" };
const GOAL_STATUS = [["not_started", "Not started"], ["on_track", "On track"], ["at_risk", "At risk"], ["completed", "Completed"]];
const STAGE_PILL = { self_review: "bg-amber-50 text-amber-700", manager_review: "bg-sky-50 text-sky-700", calibration: "bg-violet-50 text-violet-700",
  finalise: "bg-indigo-50 text-indigo-700", completed: "bg-emerald-50 text-emerald-700" };
const PIP_STATUS = { ACTIVE: "In progress", EXTENDED: "Extended", COMPLETED_SUCCESSFUL: "Completed successfully", COMPLETED_UNSUCCESSFUL: "Ended" };
const TABS = [["overview", "Overview"], ["goals", "Goals"], ["reviews", "Reviews"], ["probation", "Probation & PIPs"], ["feedback", "Feedback"], ["move", "Internal move"]];

const Card = ({ title, children, label, className = "" }) => (
  <section aria-label={label || title} className={`rounded-2xl border border-slate-200 bg-white p-4 ${className}`}>
    {title && <h2 className="mb-3 text-base font-semibold text-slate-900">{title}</h2>}
    {children}
  </section>
);

function Notice({ notice }) {
  if (!notice) return null;
  return <p role={notice.ok ? "status" : "alert"} className={`mb-3 rounded-xl border p-3 text-sm ${notice.ok ? "border-emerald-200 bg-emerald-50 text-emerald-900" : "border-red-200 bg-red-50 text-red-800"}`}>{notice.text}</p>;
}

function GoalRow({ g, busy, onSave }) {
  const [progress, setProgress] = useState(g.progress);
  const [status, setStatus] = useState(g.status);
  const dirty = progress !== g.progress || status !== g.status;
  return (
    <li className="rounded-xl border border-slate-100 p-3">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="min-w-0">
          <p className="font-medium text-slate-900">{g.title}</p>
          {g.description && <p className="text-xs text-slate-600">{g.description}</p>}
          <p className="text-xs text-slate-400">{[g.quarter, g.year].filter(Boolean).join(" ")}{g.due_date ? ` · due ${g.due_date}` : ""}</p>
        </div>
        <span className="text-sm font-semibold text-slate-700">{progress}%</span>
      </div>
      <div className="mt-2 grid grid-cols-1 items-center gap-3 sm:grid-cols-[minmax(0,1fr)_10rem_auto]">
        <input type="range" min={0} max={100} step={5} value={progress} aria-label={`Progress of ${g.title}`} onChange={(e) => setProgress(Number(e.target.value))} className="w-full accent-blue-600" />
        <select aria-label={`Status of ${g.title}`} value={status} onChange={(e) => setStatus(e.target.value)} className="rounded-lg border border-slate-300 px-2 py-1.5 text-sm">
          {GOAL_STATUS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
        </select>
        <button type="button" disabled={!dirty || busy} onClick={() => onSave(g, { progress, status })}
          className="rounded-lg bg-blue-600 px-3 py-1.5 text-sm font-semibold text-white disabled:opacity-40">Save</button>
      </div>
    </li>
  );
}

function SelfAssessmentForm({ a, goals, busy, onSubmit }) {
  const [f, setF] = useState({ went_well: "", difficult: "", support: "", development: "", wellbeing: "" });
  const [ach, setAch] = useState({});
  const submit = () => onSubmit(a, { ...f, goals: goals.map((g) => ({ goal: g.title, achievement: (ach[g.id] || "").trim() })).filter((x) => x.achievement) });
  return (
    <div className="mt-3 rounded-xl bg-amber-50/40 p-3" aria-label={`Self-assessment for ${a.cycle}`}>
      <p className="mb-2 text-sm font-medium text-slate-800">Your self-assessment</p>
      {goals.length > 0 && (
        <fieldset className="mb-2">
          <legend className="text-sm text-slate-700">What you achieved on each goal</legend>
          {goals.map((g) => (
            <label key={g.id} className="mt-1 block text-xs text-slate-600">{g.title}
              <input className={input} value={ach[g.id] || ""} onChange={(e) => setAch({ ...ach, [g.id]: e.target.value })} />
            </label>
          ))}
        </fieldset>
      )}
      {[["went_well", "What went well *"], ["difficult", "What was difficult, and why"], ["support", "Support that would help"],
        ["development", "Development interests"], ["wellbeing", "Wellbeing and workload (optional, seen by your manager and HR only)"]].map(([k, l]) => (
        <label key={k} className="mb-2 block text-sm">{l}
          <textarea rows={2} className={input} value={f[k]} onChange={(e) => setF({ ...f, [k]: e.target.value })} />
        </label>
      ))}
      <button type="button" disabled={busy || !f.went_well.trim()} onClick={submit}
        className="inline-flex items-center gap-1.5 rounded-xl bg-blue-600 px-3 py-1.5 text-sm font-semibold text-white disabled:opacity-50">
        <Send size={14} aria-hidden="true" /> Submit self-assessment</button>
    </div>
  );
}

function AppraisalCard({ a, goals, busy, onSelf, onComment }) {
  const [comment, setComment] = useState(a.employee_comments || "");
  const final = a.stage === "completed";
  return (
    <li className="rounded-xl border border-slate-100 p-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="font-medium text-slate-900">{a.cycle}</p>
        <span className={`rounded-full px-2.5 py-0.5 text-xs font-semibold ${STAGE_PILL[a.stage]}`}>{a.stage_label}</span>
      </div>
      <p className="text-xs text-slate-500">Reviewer: {a.reviewer_name || "HR"}</p>
      {a.stage === "self_review" && <SelfAssessmentForm a={a} goals={goals} busy={busy} onSubmit={onSelf} />}
      {!final && a.stage !== "self_review" && (
        <p className="mt-2 text-sm text-slate-600">Your self-assessment is in. {a.stage === "manager_review" ? "Your manager is assessing it." : "Your review is being finalised."} You will be told when it is shared with you.</p>
      )}
      {final && (
        <div className="mt-3 rounded-xl bg-emerald-50 p-3 text-sm">
          <p className="flex items-center gap-1.5 font-semibold text-emerald-800"><CheckCircle2 size={15} />{a.overall_rating_label}</p>
          {a.manager_summary && <p className="mt-1 whitespace-pre-line text-slate-800">{a.manager_summary}</p>}
          {(a.goals_assessment || []).length > 0 && (
            <ul className="mt-2 list-disc pl-5 text-slate-700">{a.goals_assessment.map((g, i) => <li key={i}><span className="font-medium">{g.goal}</span>: {g.rating}{g.evidence ? ` — ${g.evidence}` : ""}</li>)}</ul>
          )}
          {(a.development_priorities || []).length > 0 && <p className="mt-2 text-slate-700">Development priorities: {a.development_priorities.join("; ")}</p>}
          <p className="mt-1 text-xs text-slate-600">{[a.final_score != null && `Score ${a.final_score}/5`, a.salary_hike != null && `Salary increase ${a.salary_hike}%`,
            a.recommendation && `Outcome: ${a.recommendation.replace("_", " ")}`].filter(Boolean).join(" · ")}</p>
          <p className="mt-2 text-xs text-slate-500">Acknowledge it in Documents to action. Acknowledging confirms you have read it, not that you agree.</p>
        </div>
      )}
      {!final && a.stage !== "self_review" && (
        <div className="mt-3">
          <label className="block text-sm">Comments for your reviewer (optional)
            <textarea rows={2} className={input} value={comment} onChange={(e) => setComment(e.target.value)} />
          </label>
          <button type="button" disabled={busy || !comment.trim()} onClick={() => onComment(a, comment)} className="mt-2 rounded-xl border border-slate-300 px-3 py-1.5 text-sm font-medium">Save comments</button>
        </div>
      )}
    </li>
  );
}

export default function EmployeeMyPerformance() {
  const [tab, setTab] = useState("overview");
  const [data, setData] = useState(null);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState(null);
  const [busy, setBusy] = useState(false);
  const [newGoal, setNewGoal] = useState(null);           // { title, description, due_date } while adding
  const [comments, setComments] = useState({});
  const [transfers, setTransfers] = useState([]);
  const [departments, setDepartments] = useState([]);
  const [transfer, setTransfer] = useState({ requested_department_id: "", requested_role: "", requested_location: "", preferred_start: "",
    reason: "", manager_informed: false, supporting_information: "" });

  const load = useCallback(() => {
    getMyPerformance().then((d) => { setData(d); setError(""); }).catch((e) => { setError(e?.message || "Your performance could not be loaded."); setData((x) => x || { summary: {}, goals: [], appraisals: [], probation_reviews: [], pips: [], feedback: [], reviews: [] }); });
    listMyTransferRequests().then((r) => setTransfers(r?.items || [])).catch(() => setTransfers([]));
  }, []);
  useEffect(() => {
    load();
    getDepartments().then((r) => { const d = r?.data; setDepartments(Array.isArray(d) ? d : d?.items || []); }).catch(() => setDepartments([]));
  }, [load]);

  const run = async (fn, ok) => {
    setBusy(true); setNotice(null);
    try { await fn(); setNotice({ ok: true, text: ok }); load(); return true; }
    catch (e) { setNotice({ ok: false, text: e?.message || "That did not work." }); return false; }
    finally { setBusy(false); }
  };

  if (!data) {
    return <EmployeePageShell title="My performance" subtitle="Goals, reviews, appraisals, probation and improvement plans."><div className="flex justify-center py-16"><Loader2 className="animate-spin text-slate-400" /></div></EmployeePageShell>;
  }
  const s = data.summary || {};
  const openAppraisals = data.appraisals.filter((a) => a.stage === "self_review");
  const openProbation = data.probation_reviews.filter((r) => r.can_comment);
  const openPips = data.pips.filter((p) => p.can_comment && !p.employee_comments);
  const openGoals = data.goals.filter((g) => g.status !== "completed");

  return (
    <EmployeePageShell title="My performance" subtitle="Goals, reviews, appraisals, probation and improvement plans.">
      <div role="tablist" aria-label="My performance" className="mb-4 flex gap-1 overflow-x-auto border-b border-slate-200 pb-1">
        {TABS.map(([k, l]) => (
          <button key={k} type="button" role="tab" aria-selected={tab === k} onClick={() => setTab(k)}
            className={`whitespace-nowrap rounded-t-lg px-3 py-2 text-sm font-medium ${tab === k ? "border-b-2 border-blue-600 text-blue-700" : "text-slate-500 hover:text-slate-700"}`}>
            {l}{k === "reviews" && openAppraisals.length ? ` (${openAppraisals.length})` : ""}{k === "probation" && (openProbation.length + openPips.length) ? ` (${openProbation.length + openPips.length})` : ""}
          </button>
        ))}
      </div>
      {error && <p role="alert" className="mb-3 rounded-xl border border-red-200 bg-red-50 p-3 text-sm text-red-800">{error}</p>}
      <Notice notice={notice} />

      {tab === "overview" && (
        <div className="space-y-4">
          <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
            {[["Waiting for you", s.to_do ?? 0], ["Goals", `${s.goals_completed ?? 0}/${s.goals ?? 0} done`],
              ["Average progress", s.avg_progress == null ? "—" : `${s.avg_progress}%`], ["Latest rating", s.latest_rating || "—"]].map(([k, v]) => (
              <div key={k} className="rounded-2xl border border-slate-200 bg-white p-4"><p className="text-xs text-slate-500">{k}</p><p className="mt-1 text-lg font-semibold text-slate-900">{v}</p></div>
            ))}
          </div>
          <Card title="Waiting for you" label="Waiting for you">
            {!(openAppraisals.length || openProbation.length || openPips.length) ? <p className="text-sm text-slate-600">Nothing to do right now.</p> : (
              <ul className="space-y-2 text-sm">
                {openAppraisals.map((a) => <li key={`a${a.id}`} className="flex items-center justify-between gap-2"><span>Write your self-assessment for <b>{a.cycle}</b></span><button type="button" onClick={() => setTab("reviews")} className="text-blue-600 hover:underline">Open</button></li>)}
                {openProbation.map((r) => <li key={`p${r.id}`} className="flex items-center justify-between gap-2"><span>Comment on probation review {r.review_number}</span><button type="button" onClick={() => setTab("probation")} className="text-blue-600 hover:underline">Open</button></li>)}
                {openPips.map((p) => <li key={`i${p.id}`} className="flex items-center justify-between gap-2"><span>Read and respond to your improvement plan</span><button type="button" onClick={() => setTab("probation")} className="text-blue-600 hover:underline">Open</button></li>)}
              </ul>
            )}
          </Card>
          <Card title="Goals in progress">
            {openGoals.length === 0 ? <p className="text-sm text-slate-600">No open goals.</p> : (
              <ul className="space-y-2">{openGoals.slice(0, 5).map((g) => (
                <li key={g.id}><div className="flex justify-between text-sm"><span>{g.title}</span><span className="text-slate-500">{g.progress}%</span></div>
                  <div className="mt-1 h-1.5 rounded-full bg-slate-100"><div className="h-1.5 rounded-full bg-blue-500" style={{ width: `${g.progress}%` }} /></div></li>
              ))}</ul>
            )}
          </Card>
        </div>
      )}

      {tab === "goals" && (
        <Card title={null} label="My goals">
          <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
            <h2 className="flex items-center gap-2 text-base font-semibold"><Target size={16} />My goals</h2>
            {!newGoal && <button type="button" onClick={() => setNewGoal({ title: "", description: "", due_date: "" })} className="inline-flex items-center gap-1.5 rounded-xl bg-blue-600 px-3 py-1.5 text-sm font-semibold text-white"><Plus size={14} />Add a goal</button>}
          </div>
          {newGoal && (
            <div className="mb-4 rounded-xl border border-blue-100 bg-blue-50/40 p-3" aria-label="New goal">
              <label className="block text-sm">Goal *<input className={input} value={newGoal.title} onChange={(e) => setNewGoal({ ...newGoal, title: e.target.value })} /></label>
              <label className="mt-2 block text-sm">Details<textarea rows={2} className={input} value={newGoal.description} onChange={(e) => setNewGoal({ ...newGoal, description: e.target.value })} /></label>
              <label className="mt-2 block text-sm">Due<input type="date" className={input} value={newGoal.due_date} onChange={(e) => setNewGoal({ ...newGoal, due_date: e.target.value })} /></label>
              <div className="mt-3 flex gap-2">
                <button type="button" disabled={busy || newGoal.title.trim().length < 2} onClick={async () => {
                  if (await run(() => addMyGoal({ title: newGoal.title.trim(), description: newGoal.description || null, due_date: newGoal.due_date || null }), "Goal added. Your manager has been told.")) setNewGoal(null);
                }} className="rounded-xl bg-blue-600 px-3 py-1.5 text-sm font-semibold text-white disabled:opacity-50">Save goal</button>
                <button type="button" onClick={() => setNewGoal(null)} className="rounded-xl border border-slate-300 px-3 py-1.5 text-sm">Cancel</button>
              </div>
            </div>
          )}
          {data.goals.length === 0 ? <p className="text-sm text-slate-600">You have no goals yet. Your manager can set them, or add your own.</p> : (
            <ul className="space-y-3">{data.goals.map((g) => (
              <GoalRow key={`${g.id}-${g.progress}-${g.status}`} g={g} busy={busy}
                onSave={(goal, body) => run(() => updateMyGoalProgress(goal.id, body), "Goal progress saved.")} />
            ))}</ul>
          )}
        </Card>
      )}

      {tab === "reviews" && (
        <Card title="My reviews and appraisals">
          {data.appraisals.length === 0 ? <p className="text-sm text-slate-600">No review has started for you yet. When one opens you will be told, and you will write your self-assessment here.</p> : (
            <ul className="space-y-3">{data.appraisals.map((a) => (
              <AppraisalCard key={`${a.id}-${a.stage}`} a={a} goals={data.goals} busy={busy}
                onSelf={(ap, body) => run(() => submitSelfAssessment(ap.id, body), "Self-assessment sent to your manager.")}
                onComment={(ap, text) => run(() => commentOnMyAppraisal(ap.id, text), "Comments saved.")} />
            ))}</ul>
          )}
        </Card>
      )}

      {tab === "probation" && (
        <div className="grid gap-4 lg:grid-cols-2">
          <Card title="Probation reviews">
            {data.probation_reviews.length === 0 && <p className="text-sm text-slate-600">No probation reviews.</p>}
            {data.probation_reviews.map((r) => (
              <div key={r.id} className="mb-3 rounded-xl border border-slate-100 p-3 text-sm">
                <p className="font-medium">Review {r.review_number} · {RECOMMEND[r.recommendation] || r.recommendation}</p>
                {r.strengths && <p className="text-slate-700">Going well: {r.strengths}</p>}
                {r.concerns && <p className="text-slate-700">To improve: {r.concerns}</p>}
                {r.support_agreed && <p className="text-slate-700">Support agreed: {r.support_agreed}</p>}
                {r.can_comment ? (
                  <>
                    <label className="mt-2 block text-sm">Your comments (optional)
                      <textarea rows={3} className={input} value={comments[`r${r.id}`] || ""} onChange={(e) => setComments({ ...comments, [`r${r.id}`]: e.target.value })} />
                    </label>
                    <p className="mt-1 text-xs text-slate-500">A recommendation is not a final decision. Your comments become part of the review.</p>
                    <button type="button" disabled={busy} onClick={() => run(() => commentOnMyProbationReview(r.id, comments[`r${r.id}`] || ""), "Thank you. The review is now in your documents to acknowledge.")}
                      className="mt-2 inline-flex items-center gap-1.5 rounded-xl bg-blue-600 px-3 py-1.5 text-sm font-semibold text-white disabled:opacity-50"><Send size={14} aria-hidden="true" /> Send comments</button>
                  </>
                ) : <p className="mt-1 text-xs text-slate-500">Issued: acknowledge it in Documents to action.</p>}
              </div>
            ))}
          </Card>
          <Card title="Improvement plans">
            {data.pips.length === 0 && <p className="text-sm text-slate-600">No improvement plan.</p>}
            {data.pips.map((p) => (
              <div key={p.id} className="mb-3 rounded-xl border border-slate-100 p-3 text-sm" aria-label="Improvement plan">
                <p className="font-medium">{PIP_STATUS[p.status] || p.status} · {p.start_date} to {p.end_date}</p>
                <ul className="mt-1 list-disc pl-5 text-slate-700">{(p.objectives || []).map((o, i) => <li key={i}>{o.objective}{o.success_measure ? ` — success looks like: ${o.success_measure}` : ""}</li>)}</ul>
                {(p.support || []).length > 0 && <p className="mt-1 text-slate-700">Support: {p.support.join("; ")}</p>}
                {(p.review_dates || []).length > 0 && <p className="mt-1 text-xs text-slate-500">Check-ins: {p.review_dates.map((d) => d.date || d).join(", ")}</p>}
                {(p.outcomes_log || []).length > 0 && <ul className="mt-1 text-xs text-slate-600">{p.outcomes_log.map((l, i) => <li key={i}>{l.date}: {l.note}</li>)}</ul>}
                {p.outcome && <p className="mt-1 text-slate-700">Outcome: {p.outcome}</p>}
                {p.can_comment ? (
                  <>
                    <label className="mt-2 block text-sm">Your response
                      <textarea rows={3} className={input} value={comments[`p${p.id}`] ?? p.employee_comments ?? ""} onChange={(e) => setComments({ ...comments, [`p${p.id}`]: e.target.value })} />
                    </label>
                    <button type="button" disabled={busy || (comments[`p${p.id}`] ?? p.employee_comments ?? "").trim().length < 2} onClick={() => run(() => commentOnMyPip(p.id, comments[`p${p.id}`] ?? p.employee_comments), "Your response has been shared with your manager and HR.")}
                      className="mt-2 inline-flex items-center gap-1.5 rounded-xl bg-blue-600 px-3 py-1.5 text-sm font-semibold text-white disabled:opacity-50"><Send size={14} aria-hidden="true" /> Save response</button>
                  </>
                ) : p.employee_comments ? <p className="mt-2 text-xs text-slate-500">Your response: {p.employee_comments}</p> : null}
              </div>
            ))}
          </Card>
        </div>
      )}

      {tab === "feedback" && (
        <div className="grid gap-4 lg:grid-cols-2">
          <Card title="Feedback about you">
            {data.feedback.length === 0 ? <p className="text-sm text-slate-600">No feedback yet.</p> : (
              <ul className="space-y-3 text-sm">{data.feedback.map((f) => (
                <li key={f.id} className="rounded-xl border border-slate-100 p-3">
                  <p className="text-xs text-slate-500">{f.from || "A colleague"} · {String(f.type || "").replace("_", " ")}{f.rating ? ` · ${f.rating}/5` : ""}</p>
                  {f.comments && <p className="mt-1 text-slate-800">{f.comments}</p>}
                  {f.strengths && <p className="text-slate-700">Strengths: {f.strengths}</p>}
                  {f.improvements && <p className="text-slate-700">To improve: {f.improvements}</p>}
                </li>
              ))}</ul>
            )}
          </Card>
          <Card title="Earlier reviews">
            {data.reviews.length === 0 ? <p className="text-sm text-slate-600">No earlier reviews.</p> : (
              <ul className="space-y-2 text-sm">{data.reviews.map((r) => (
                <li key={r.id} className="rounded-xl border border-slate-100 p-3"><p className="font-medium">{r.cycle} · {r.rating == null ? "—" : `${r.rating}/5`}</p>{r.comments && <p className="text-slate-700">{r.comments}</p>}</li>
              ))}</ul>
            )}
          </Card>
        </div>
      )}

      {tab === "move" && (
        <Card title="Request an internal transfer">
          <p className="mb-2 text-xs text-slate-500">Requesting a transfer will not affect how you are treated in your current role. Moves to another country need a different process.</p>
          <div className="grid gap-2 sm:grid-cols-3">
            <label className="text-sm">Department *<select className={input} value={transfer.requested_department_id}
              onChange={(e) => setTransfer({ ...transfer, requested_department_id: e.target.value })}>
              <option value="">Choose…</option>{departments.map((d) => <option key={d.id} value={d.id}>{d.name}</option>)}</select></label>
            <label className="text-sm">Role (optional)<input className={input} value={transfer.requested_role} onChange={(e) => setTransfer({ ...transfer, requested_role: e.target.value })} /></label>
            <label className="text-sm">Location (same country)<input className={input} value={transfer.requested_location} onChange={(e) => setTransfer({ ...transfer, requested_location: e.target.value })} /></label>
            <label className="text-sm">Preferred start<input type="date" className={input} value={transfer.preferred_start} onChange={(e) => setTransfer({ ...transfer, preferred_start: e.target.value })} /></label>
            <label className="text-sm sm:col-span-2">Reason *<input className={input} value={transfer.reason} onChange={(e) => setTransfer({ ...transfer, reason: e.target.value })} /></label>
          </div>
          <label className="mt-2 flex items-center gap-2 text-sm"><input type="checkbox" className="accent-blue-600" checked={transfer.manager_informed}
            onChange={(e) => setTransfer({ ...transfer, manager_informed: e.target.checked })} /> I have told my current manager (you can choose not to before HR contacts you)</label>
          <button type="button" disabled={busy || !transfer.requested_department_id || transfer.reason.trim().length < 3}
            onClick={() => run(() => requestTransfer({ ...transfer, requested_department_id: Number(transfer.requested_department_id),
              preferred_start: transfer.preferred_start || null }), "Transfer request sent to HR.")}
            className="mt-3 inline-flex items-center gap-1.5 rounded-xl bg-blue-600 px-3 py-1.5 text-sm font-semibold text-white disabled:opacity-50">
            {busy ? <Loader2 size={14} className="animate-spin" aria-hidden="true" /> : <Send size={14} aria-hidden="true" />} Send request</button>
          {transfers.length > 0 && (
            <ul className="mt-3 text-sm text-slate-700">{transfers.map((t) => <li key={t.id}>To {t.new_value?.department || "—"} · {t.status}
              {t.needs_second_approval ? " (waiting for HR)" : ""}{t.decision_comment ? ` · ${t.decision_comment}` : ""}</li>)}</ul>
          )}
        </Card>
      )}
    </EmployeePageShell>
  );
}
