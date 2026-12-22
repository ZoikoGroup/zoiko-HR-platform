/**
 * M6/M7 workflow agent plan, shown under the Copilot's answer ("Prepare the onboarding for Jane",
 * "Coordinate the offboarding for Sam", "Send reminders for overdue tasks", "Escalate overdue work",
 * "Chase pending approvals", "Update the employee record for Jane").
 *
 * Nothing has run when this appears. The HR person chooses the steps, ticks "Yes, send it" for each step that e-mails or
 * notifies someone, and confirms; only then do the steps run, one by one, each through the product's own service. Steps
 * already done or not possible yet are shown with the reason and cannot be chosen. After the run each step shows what
 * happened; steps that did not complete can be retried (a done step never runs twice).
 */
import { useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { AlertTriangle, Ban, CheckCircle2, CircleDashed, ListChecks, Loader2, Mail, MinusCircle, XCircle } from "lucide-react";
import { agentErrorText, cancelPlan, confirmPlan, getPlan, runPlan, stopText } from "../../../service/copilotAgentService";

const OPEN = ["proposed"];
const RETRYABLE = ["partial", "failed", "stopped"];
const OVER = { expired: "This plan expired before it was confirmed.", stale: "This plan is out of date: the record changed or a newer plan was made.",
               cancelled: "This plan was cancelled.", blocked: "Nothing in this plan can be done yet (see why below)." };

// where a done step's result can be seen (fixed in-app paths, never from the server's text)
const RESULT_LINK = {
  assign_checklists: { to: "/zoiko-hr/onboarding/checklists", label: "Checklists" },
  request_documents: { to: "/zoiko-hr/onboarding/documents", label: "Documents" },
  prepare_welcome_letter: { to: "/zoiko-hr/documents/generated", label: "Generated documents" },
  send_portal_invite: { to: "/zoiko-hr/onboarding/pre-onboarding", label: "Pre-onboarding" },
  refresh_assets: { to: "/zoiko-hr/offboarding/assets", label: "Asset returns" },
  chase_overdue: { to: "/zoiko-hr/offboarding/clearance", label: "Clearance" },
  send_exit_interview: { to: "/zoiko-hr/offboarding/interviews", label: "Exit interviews" },
  send_document_link: { to: "/zoiko-hr/offboarding/cases", label: "Exit cases" },
  prepare_experience_letter: { to: "/zoiko-hr/documents/ai-drafts", label: "AI Drafts" },
  remind_onboarding_tasks: { to: "/zoiko-hr/onboarding/checklists", label: "Checklists" },
  remind_clearance_tasks: { to: "/zoiko-hr/offboarding/clearance", label: "Clearance" },
  remind_probation_reviewers: { to: "/zoiko-hr/performance/probation", label: "Probation" },
  remind_leave_approvers: { to: "/zoiko-hr/leave/requests", label: "Leave requests" },
  remind_document_approvers: { to: "/zoiko-hr/documents/approvals", label: "Document approvals" },
  fill_from_onboarding: { to: "/zoiko-hr/employee-management/employees", label: "Employees" },
};

// a line under the title, per goal: what the plan is for and what it never does
const GOAL_NOTE = {
  coordinate_offboarding: "For an approved exit only: the Copilot does not decide exits, and it never closes the case. Final settlement and closing stay with HR.",
  send_reminders: "In-app reminders to the people who own the overdue work, at most once a day per item. Nothing is completed or reassigned.",
  escalate_delays: "Tells the owner's manager about work overdue by 3 days or more, at most once a week per item. Nothing is reassigned.",
  chase_approvals: "Reminds the people who approve, at most once a day per item. The Copilot never approves or rejects anything.",
  update_employee_record: "Only empty fields are filled, from what the person gave during onboarding. Pay, job title, role and status are never changed.",
};

const RESULT_STATE = {
  done: { icon: CheckCircle2, cls: "text-emerald-600", text: "Done" },
  skipped: { icon: MinusCircle, cls: "text-slate-500", text: "Already done elsewhere" },
  refused: { icon: XCircle, cls: "text-rose-600", text: "Not done" },
  failed: { icon: XCircle, cls: "text-rose-600", text: "Not done" },
  blocked: { icon: Ban, cls: "text-amber-600", text: "Waiting for an earlier step" },
  not_run: { icon: Ban, cls: "text-amber-600", text: "Not run" },
  pending: { icon: CircleDashed, cls: "text-slate-500", text: "To run" },
  not_selected: { icon: MinusCircle, cls: "text-slate-400", text: "Not chosen" },
  not_needed: { icon: MinusCircle, cls: "text-slate-400", text: "Not needed" },
  unavailable: { icon: AlertTriangle, cls: "text-amber-600", text: "Can't be done yet" },
};

export default function AgentPlanPanel({ planId }) {
  const [plan, setPlan] = useState(null);
  const [chosen, setChosen] = useState({});
  const [sendOk, setSendOk] = useState({});
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);

  const adopt = (p) => {
    setPlan(p);
    const pick = {};
    (p.steps || []).forEach((s) => { if (s.state === "proposed") pick[s.step_id] = true; });
    setChosen(pick);
    setSendOk({});
  };

  useEffect(() => {
    let live = true;
    getPlan(planId).then((p) => live && adopt(p)).catch((e) => live && setError(agentErrorText(e)));
    return () => { live = false; };
  }, [planId]);

  const steps = plan?.steps || [];
  const selected = steps.filter((s) => s.state === "proposed" && chosen[s.step_id]);
  const needsSendOk = selected.filter((s) => s.kind === "outward" && !sendOk[s.step_id]);
  const missingPrereq = useMemo(() => {
    const ok = new Set(steps.filter((s) => s.state === "not_needed" || chosen[s.step_id]).map((s) => s.step_id));
    return selected.flatMap((s) => (s.requires || []).filter((r) => !ok.has(r)).map((r) => ({ step: s, needs: r })));
  }, [steps, chosen, selected]);
  const titleOf = (id) => steps.find((s) => s.step_id === id)?.title || id;

  const act = async (fn) => {
    setBusy(true);
    setError(null);
    try {
      adopt(await fn());
    } catch (e) {
      setError(agentErrorText(e));
      if (["STALE_PLAN", "RECORD_CHANGED", "PLAN_EXPIRED", "INVALID_STATE"].includes(e?.code)) {
        try { adopt(await getPlan(planId)); } catch { /* the message above stands */ }
      }
    } finally {
      setBusy(false);
    }
  };

  const confirmAndRun = () => act(async () => {
    const confirmed = await confirmPlan(plan, selected.map((s) => s.step_id),
                                        selected.filter((s) => s.kind === "outward").map((s) => s.step_id));
    return runPlan(confirmed);
  });

  if (!plan) {
    return error
      ? <p role="alert" className="mt-3 text-xs font-semibold text-rose-600">{error}</p>
      : <div className="mt-3 flex items-center gap-2 text-xs text-[var(--zhr-text-muted)]"><Loader2 className="h-3.5 w-3.5 animate-spin" /> Loading the plan...</div>;
  }

  const isOpen = OPEN.includes(plan.state);
  const canRetry = RETRYABLE.includes(plan.state);
  const stop = stopText(plan.stop_code !== "NOTHING_TO_DO" && plan.stop_code !== "NOTHING_RUNNABLE" ? plan.stop_code : null);

  return (
    <section aria-label={`Plan: ${plan.goal_title}`} className="mt-3 rounded-2xl border border-[var(--zhr-border-default)] bg-[var(--zhr-surface-overlay)] p-4 text-sm">
      <div className="mb-3 flex items-start justify-between gap-2">
        <h4 className="flex items-center gap-1.5 font-bold text-[var(--zhr-text-primary)]">
          <ListChecks className="h-4 w-4 text-[var(--zhr-action-primary)]" aria-hidden="true" />
          {plan.goal_title}{plan.subject_label ? `: ${plan.subject_label}` : ""}
        </h4>
        <span className="shrink-0 rounded-full bg-[var(--zhr-action-secondary)] px-2 py-0.5 text-[10px] font-bold uppercase text-[var(--zhr-text-secondary)]">{plan.state.replace(/_/g, " ")}</span>
      </div>

      {GOAL_NOTE[plan.goal_id] && <p className="mb-2 text-[11px] text-[var(--zhr-text-muted)]">{GOAL_NOTE[plan.goal_id]}</p>}
      {isOpen && <p className="mb-2 text-xs text-[var(--zhr-text-secondary)]">Nothing has been done yet. Choose the steps to run, then confirm.</p>}
      {OVER[plan.state] && <p role="status" className="mb-2 text-xs font-semibold text-amber-700">{OVER[plan.state]}{plan.state !== "blocked" && plan.state !== "cancelled" ? " Ask the Copilot again for a fresh plan." : ""}</p>}

      <ul className="space-y-2">
        {steps.map((s) => {
          const choosable = isOpen && s.state === "proposed";
          const st = RESULT_STATE[s.state] || RESULT_STATE.pending;
          const Icon = st.icon;
          const link = s.state === "done" ? RESULT_LINK[s.step_id] : null;
          return (
            <li key={s.step_id} className="rounded-xl border border-slate-100 bg-white px-3 py-2">
              <div className="flex items-start gap-2">
                {choosable ? (
                  <input id={`agent-${planId}-${s.step_id}`} type="checkbox" className="mt-0.5" checked={!!chosen[s.step_id]} disabled={busy}
                         onChange={(e) => setChosen((c) => ({ ...c, [s.step_id]: e.target.checked }))} />
                ) : (
                  <Icon className={`mt-0.5 h-4 w-4 shrink-0 ${st.cls}`} aria-hidden="true" />
                )}
                <div className="min-w-0 flex-1">
                  <label htmlFor={choosable ? `agent-${planId}-${s.step_id}` : undefined} className="block text-xs font-semibold text-[var(--zhr-text-primary)]">
                    {s.title}
                    {!choosable && <span className={`ml-1.5 font-normal ${st.cls}`}>· {st.text}</span>}
                  </label>
                  {s.detail && <p className="text-[11px] text-[var(--zhr-text-secondary)]">{s.detail}</p>}
                  {s.failure_message && <p className="text-[11px] font-semibold text-rose-600">{s.failure_message}</p>}
                  {link && <Link to={link.to} className="text-[11px] font-semibold text-indigo-700 underline">Open {link.label}</Link>}
                  {choosable && s.kind === "outward" && chosen[s.step_id] && (
                    <label className="mt-1 flex items-center gap-1.5 text-[11px] font-semibold text-amber-800">
                      <input type="checkbox" checked={!!sendOk[s.step_id]} disabled={busy}
                             onChange={(e) => setSendOk((c) => ({ ...c, [s.step_id]: e.target.checked }))} />
                      <Mail className="h-3.5 w-3.5" aria-hidden="true" /> Yes, send it: this step e-mails or notifies people
                    </label>
                  )}
                </div>
              </div>
            </li>
          );
        })}
      </ul>

      {Array.isArray(plan.notes) && plan.notes.length > 0 && (
        <div className="mt-3 rounded-xl border border-amber-200 bg-amber-50 px-3 py-2">
          <p className="text-[11px] font-bold text-amber-900">Still for you to handle (the Copilot does not do these)</p>
          <ul className="mt-1 list-disc space-y-0.5 pl-4 text-[11px] text-amber-900">
            {plan.notes.map((n, i) => <li key={i}>{String(n)}</li>)}
          </ul>
        </div>
      )}
      {stop && <p role="status" className="mt-3 text-xs font-semibold text-amber-700">{stop}</p>}
      {plan.state === "completed" && plan.stop_code !== "NOTHING_TO_DO" && (
        <p role="status" className="mt-3 flex items-center gap-1.5 text-xs font-semibold text-emerald-600"><CheckCircle2 className="h-4 w-4" aria-hidden="true" /> All chosen steps are done.</p>
      )}
      {plan.state === "partial" && <p role="status" className="mt-3 text-xs font-semibold text-amber-700">Some steps are done; the others did not complete (see why above).</p>}
      {missingPrereq.length > 0 && isOpen && (
        <p className="mt-2 text-[11px] font-semibold text-amber-700">
          {missingPrereq.map(({ step, needs }) => `“${step.title}” needs “${titleOf(needs)}”.`).join(" ")}
        </p>
      )}
      {error && <p role="alert" className="mt-2 text-[11px] font-semibold text-rose-600">{error}</p>}

      {(isOpen || canRetry || plan.state === "confirmed") && (
        <div className="mt-3 flex flex-wrap gap-2">
          {isOpen && (
            <button type="button" onClick={confirmAndRun}
                    disabled={busy || !selected.length || needsSendOk.length > 0 || missingPrereq.length > 0}
                    className="rounded-full bg-[var(--zhr-action-primary)] px-3.5 py-1.5 text-xs font-bold text-white hover:bg-[var(--zhr-action-primary-hover)] disabled:opacity-50">
              {busy ? "Running..." : `Confirm and run ${selected.length} step${selected.length === 1 ? "" : "s"}`}
            </button>
          )}
          {(canRetry || plan.state === "confirmed") && (
            <button type="button" onClick={() => act(() => runPlan(plan))} disabled={busy}
                    className="rounded-full bg-[var(--zhr-action-primary)] px-3.5 py-1.5 text-xs font-bold text-white disabled:opacity-50">
              {busy ? "Running..." : plan.state === "confirmed" ? "Run the confirmed steps" : "Retry the steps that did not complete"}
            </button>
          )}
          <button type="button" onClick={() => act(() => cancelPlan(plan))} disabled={busy}
                  className="rounded-full border border-[var(--zhr-border-default)] px-3.5 py-1.5 text-xs font-bold text-[var(--zhr-text-secondary)] disabled:opacity-50">
            Cancel plan
          </button>
        </div>
      )}
      {isOpen && needsSendOk.length > 0 && (
        <p className="mt-2 text-[11px] text-[var(--zhr-text-muted)]">Tick “Yes, send it” for: {needsSendOk.map((s) => s.title).join(", ")}.</p>
      )}
    </section>
  );
}
