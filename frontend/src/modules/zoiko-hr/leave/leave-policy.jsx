/**
 * Leave → Leave Policy. Upload the organisation's leave policy or employee handbook; the AI reads it and drafts the leave
 * set-up (leave types and their rules, holidays, working days, organisation rules). HR reviews and edits every value — each
 * one shows the sentence it came from — and Apply configures leave for real: types and rules, holidays, settings and this
 * year's balances. The rules then decide applications (notice, longest stretch, eligibility, weekends and holidays).
 */
import { useEffect, useMemo, useState } from "react";
import { NavLink } from "react-router-dom";
import { AlertTriangle, CheckCircle2, Download, FileText, Loader2, Sparkles, Trash2, Upload } from "lucide-react";
import HRPage from "../../../components/HRPage";
import { analyzeLeavePolicy, applyLeavePolicy, discardLeavePolicy, downloadLeavePolicyFile, getLeavePolicy,
  getLeavePolicyImport } from "../../../service/hrService";

export const NAV_ITEMS = [
  { label: "Dashboard", href: "/zoiko-hr/leave" },
  { label: "Requests", href: "/zoiko-hr/leave/requests" },
  { label: "Calendar", href: "/zoiko-hr/leave/calendar" },
  { label: "Reports", href: "/zoiko-hr/leave/reports" },
  { label: "Leave Policy", href: "/zoiko-hr/leave/policy" },
];
const DAYS = [["mon", "Mon"], ["tue", "Tue"], ["wed", "Wed"], ["thu", "Thu"], ["fri", "Fri"], ["sat", "Sat"], ["sun", "Sun"]];
const WORKFLOWS = [["manager", "Reporting manager"], ["hr", "HR"], ["manager_hr", "Manager, then HR"]];
const HOLIDAY_TYPES = ["public", "optional", "restricted", "company"];
const ACCRUALS = [["", "—"], ["yearly", "Yearly"], ["monthly", "Monthly"], ["quarterly", "Quarterly"], ["none", "No accrual"]];
const GENDERS = [["", "Everyone"], ["female", "Women"], ["male", "Men"]];
const ACCEPT = ".pdf,.docx,.txt,.md";
const input = "w-full rounded-lg border border-gray-200 px-2.5 py-1.5 text-sm focus:outline-none focus:ring-2 focus:ring-teal-500 dark:border-[#334155] dark:bg-[#0f172a] dark:text-[#f1f5f9]";
const label = "mb-1 block text-xs font-medium text-gray-500 dark:text-[#94a3b8]";

function SubNav() {
  return (
    <div className="mb-6 flex gap-1 overflow-x-auto border-b border-gray-100 pb-1">
      {NAV_ITEMS.map((item) => (
        <NavLink key={item.href} to={item.href} end={item.href === "/zoiko-hr/leave"}
          className={({ isActive }) => `whitespace-nowrap rounded-t-lg px-3 py-2 text-sm font-medium transition-colors ${
            isActive ? "border-b-2 border-teal-600 bg-teal-50/50 text-teal-600" : "text-gray-500 hover:bg-gray-50 hover:text-gray-700"}`}>
          {item.label}
        </NavLink>
      ))}
    </div>
  );
}

const num = (v) => (v === "" || v == null ? null : Number(v));
const Quote = ({ text }) => (text ? <p className="mt-2 border-l-2 border-teal-200 pl-2 text-[11px] italic text-gray-500">From the policy: “{text}”</p> : null);

function Card({ title, subtitle, action, children }) {
  return (
    <section className="rounded-xl border border-gray-100 bg-white p-5 shadow-sm dark:border-[#334155] dark:bg-[#1e293b]">
      <div className="mb-4 flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 className="text-base font-semibold text-gray-900 dark:text-[#f1f5f9]">{title}</h2>
          {subtitle && <p className="mt-0.5 text-sm text-gray-500 dark:text-[#94a3b8]">{subtitle}</p>}
        </div>
        {action}
      </div>
      {children}
    </section>
  );
}

function ruleText(t) {
  const r = t.rules || {};
  return [
    t.min_notice_days ? `${t.min_notice_days}d notice` : null,
    t.max_consecutive_days ? `max ${t.max_consecutive_days} in a row` : null,
    t.carry_forward_allowed ? `carry ${t.carry_forward_max_days ?? "all"}` : null,
    r.eligible_after_months ? `after ${r.eligible_after_months} months` : null,
    r.applies_to_gender && r.applies_to_gender !== "all" ? (r.applies_to_gender === "female" ? "women" : "men") : null,
    r.accrual && r.accrual !== "yearly" ? `${r.accrual} accrual` : null,
    r.document_required_after_days ? `proof after ${r.document_required_after_days}d` : null,
  ].filter(Boolean).join(" · ") || "—";
}

function CurrentSetup({ current, imports, onDownload }) {
  const s = current?.settings;
  const rules = s?.policy_rules || {};
  const lastApplied = imports.find((i) => i.status === "applied");
  return (
    <Card title="Your leave set-up now" subtitle="What applies when employees request leave."
      action={lastApplied && (
        <button type="button" onClick={() => onDownload(lastApplied)} className="inline-flex items-center gap-1.5 rounded-lg border border-gray-200 px-3 py-1.5 text-xs font-medium text-gray-600 hover:bg-gray-50">
          <Download size={13} />Policy: {lastApplied.filename}
        </button>)}>
      {!current?.leave_types?.length ? (
        <p className="text-sm text-gray-500">No leave types are configured yet. Upload your leave policy below to set them up.</p>
      ) : (
        <ul aria-label="Configured leave types" className="divide-y divide-gray-50 dark:divide-[#334155]">
          {current.leave_types.map((t) => (
            <li key={t.id} className="flex flex-wrap items-center gap-x-4 gap-y-1 py-2 text-sm">
              <span className="min-w-[140px] font-medium text-gray-800 dark:text-[#f1f5f9]">{t.name}</span>
              <span className="text-gray-600">{t.days_per_year} days/year</span>
              <span className="text-xs text-gray-500">{ruleText(t)}</span>
              {!t.is_active && <span className="rounded-full bg-gray-100 px-2 py-0.5 text-[11px] text-gray-500">Off</span>}
            </li>
          ))}
        </ul>
      )}
      {s && (
        <dl className="mt-4 grid grid-cols-1 gap-3 text-sm sm:grid-cols-3">
          <div><dt className={label}>Working days</dt><dd>{(s.working_days || []).length ? s.working_days.map((d) => d[0].toUpperCase() + d.slice(1)).join(", ") : "Not set"}</dd></div>
          <div><dt className={label}>Leave year starts</dt><dd>{s.leave_year_start || "Not set"}</dd></div>
          <div><dt className={label}>Approved by</dt><dd>{(WORKFLOWS.find(([v]) => v === s.approval_workflow) || [null, s.approval_workflow])[1]}</dd></div>
          <div className="sm:col-span-3"><dt className={label}>Counting</dt>
            <dd>{rules.exclude_non_working_days ? "Weekends and holidays inside a leave are not counted." : "Every calendar day of a leave counts."}</dd></div>
          {rules.other_rules?.length > 0 && (
            <div className="sm:col-span-3"><dt className={label}>Other rules</dt>
              <dd><ul className="list-disc pl-5 text-gray-700">{rules.other_rules.map((r) => <li key={r}>{r}</li>)}</ul></dd></div>
          )}
        </dl>
      )}
    </Card>
  );
}

function LeaveTypeEditor({ t, codes, duplicate, onChange }) {
  const set = (k) => (e) => onChange({ ...t, [k]: e.target.type === "checkbox" ? e.target.checked : e.target.value });
  const id = (k) => `lt-${t._key}-${k}`;
  return (
    <li className={`rounded-lg border p-4 ${t.include ? "border-gray-200 dark:border-[#334155]" : "border-dashed border-gray-200 opacity-60"}`}>
      {/* grid columns, not widths on the controls: the app's global form styles make inputs full width */}
      <div className="grid grid-cols-1 items-center gap-3 sm:grid-cols-[auto_minmax(0,1fr)_auto_minmax(0,12rem)_auto]">
        <label className="flex items-center gap-2 text-sm font-medium">
          <input type="checkbox" checked={t.include} onChange={set("include")} aria-label={`Include ${t.name}`} />Include
        </label>
        <input aria-label="Leave type name" value={t.name} onChange={set("name")} className={`${input} font-medium`} />
        <span className="text-xs text-gray-400">counts as</span>
        <select aria-label={`${t.name} maps to`} value={t.code} onChange={set("code")} className={`${input} ${duplicate ? "border-red-300" : ""}`}>
          {codes.map((c) => <option key={c.code} value={c.code}>{c.label}</option>)}
        </select>
        {t.current ? <span className="rounded-full bg-amber-50 px-2 py-0.5 text-[11px] font-medium text-amber-700">Updates “{t.current.name}” ({t.current.days_per_year} days)</span>
          : <span className="rounded-full bg-emerald-50 px-2 py-0.5 text-[11px] font-medium text-emerald-700">New</span>}
      </div>
      {duplicate && <p role="alert" className="mt-1 text-xs text-red-600">Another included type also counts as this. Choose a different one or leave one out.</p>}
      {t.include && (
        <div className="mt-3 grid grid-cols-2 gap-3 sm:grid-cols-4 lg:grid-cols-6">
          <div><label htmlFor={id("days")} className={label}>Days a year</label><input id={id("days")} type="number" min={0} max={365} value={t.days_per_year ?? ""} onChange={set("days_per_year")} className={input} /></div>
          <div><label htmlFor={id("acc")} className={label}>Accrual</label>
            <select id={id("acc")} value={t.accrual ?? ""} onChange={set("accrual")} className={input}>{ACCRUALS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select></div>
          <div><label htmlFor={id("notice")} className={label}>Notice (days)</label><input id={id("notice")} type="number" min={0} value={t.min_notice_days ?? ""} onChange={set("min_notice_days")} className={input} /></div>
          <div><label htmlFor={id("max")} className={label}>Max in a row</label><input id={id("max")} type="number" min={1} value={t.max_consecutive_days ?? ""} onChange={set("max_consecutive_days")} className={input} /></div>
          <div><label htmlFor={id("elig")} className={label}>Eligible after (months)</label><input id={id("elig")} type="number" min={0} value={t.eligible_after_months ?? ""} onChange={set("eligible_after_months")} className={input} /></div>
          <div><label htmlFor={id("who")} className={label}>Applies to</label>
            <select id={id("who")} value={t.applies_to_gender === "all" ? "" : t.applies_to_gender ?? ""} onChange={set("applies_to_gender")} className={input}>{GENDERS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select></div>
          <div><label htmlFor={id("cfmax")} className={label}>Carry forward (days)</label>
            <input id={id("cfmax")} type="number" min={0} disabled={!t.carry_forward_allowed} value={t.carry_forward_max_days ?? ""} onChange={set("carry_forward_max_days")} className={input} /></div>
          <div><label htmlFor={id("proof")} className={label}>Proof after (days)</label><input id={id("proof")} type="number" min={1} value={t.document_required_after_days ?? ""} onChange={set("document_required_after_days")} className={input} /></div>
          <div className="col-span-2 flex flex-wrap items-end gap-x-4 gap-y-1 pb-1 text-sm sm:col-span-4">
            {[["carry_forward_allowed", "Carries forward"], ["requires_approval", "Needs approval"], ["paid", "Paid"], ["half_day_allowed", "Half days"], ["encashable", "Encashable"]].map(([k, l]) => (
              <label key={k} className="flex items-center gap-1.5"><input type="checkbox" checked={k === "requires_approval" ? t[k] !== false : !!t[k]} onChange={set(k)} />{l}</label>
            ))}
          </div>
        </div>
      )}
      {t.notes && <p className="mt-2 text-xs text-gray-600">Note: {t.notes}</p>}
      <Quote text={t.quote} />
    </li>
  );
}

function Review({ imp, onApplied, onDiscarded }) {
  const draft = imp.draft || {};
  const [types, setTypes] = useState(() => (draft.leave_types || []).map((t, i) => ({ ...t, _key: i })));
  const [holidays, setHolidays] = useState(() => (draft.holidays || []).map((h, i) => ({ ...h, _key: i })));
  const [settings, setSettings] = useState(() => ({ ...(draft.settings || {}) }));
  const [rules, setRules] = useState(() => (draft.other_rules || []).map((r, i) => ({ ...r, _key: i })));
  const [deactivateOthers, setDeactivateOthers] = useState(false);
  const [updateBalances, setUpdateBalances] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const codes = draft.codes || [];
  const dupes = useMemo(() => {
    const seen = {};
    types.filter((t) => t.include).forEach((t) => { seen[t.code] = (seen[t.code] || 0) + 1; });
    return new Set(Object.keys(seen).filter((c) => seen[c] > 1));
  }, [types]);
  const setS = (k, v) => setSettings((s) => ({ ...s, [k]: v }));
  const workingDays = settings.working_days || [];

  const apply = async () => {
    setError("");
    if (dupes.size) { setError("Two included leave types count as the same platform type. Fix them first."); return; }
    if (settings.working_days && !settings.working_days.length) { setError("Choose at least one working day."); return; }
    setBusy(true);
    try {
      const body = {
        leave_types: types.map(({ _key, quote, current, ...t }) => ({
          ...t, days_per_year: num(t.days_per_year), min_notice_days: num(t.min_notice_days), max_consecutive_days: num(t.max_consecutive_days),
          eligible_after_months: num(t.eligible_after_months), carry_forward_max_days: num(t.carry_forward_max_days),
          document_required_after_days: num(t.document_required_after_days), accrual: t.accrual || null, applies_to_gender: t.applies_to_gender || null,
        })),
        holidays: holidays.map(({ _key, quote, exists, ...h }) => h),
        settings: { working_days: settings.working_days || null, leave_year_start: settings.leave_year_start || null,
          approval_workflow: settings.approval_workflow || null, carry_forward_limit: num(settings.carry_forward_limit),
          max_consecutive_days: num(settings.max_consecutive_days), exclude_non_working_days: !!settings.exclude_non_working_days,
          sandwich_rule: !!settings.sandwich_rule, notice_rule: settings.notice_rule || null },
        other_rules: rules.map(({ _key, quote, ...r }) => r),
        deactivate_others: deactivateOthers, update_balances: updateBalances,
      };
      const res = await applyLeavePolicy(imp.id, body);
      onApplied(res);
    } catch (e) {
      setError(e?.message || "The policy could not be applied.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="space-y-5" aria-label="Review the AI's draft">
      <Card title={`Review: ${imp.filename}`} subtitle="The AI's reading of your policy. Check every value against the policy; nothing changes until you apply."
        action={<span className="inline-flex items-center gap-1 rounded-full bg-violet-50 px-2.5 py-1 text-xs font-semibold text-violet-700"><Sparkles size={13} />AI draft</span>}>
        {draft.summary && <p className="text-sm text-gray-700 dark:text-[#e2e8f0]">{draft.summary}</p>}
        {(draft.warnings || []).map((w) => (
          <p key={w} className="mt-2 flex items-start gap-2 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-sm text-amber-800"><AlertTriangle size={15} className="mt-0.5 shrink-0" />{w}</p>
        ))}
      </Card>

      <Card title={`Leave types (${types.filter((t) => t.include).length})`} subtitle="Each type counts as one of the platform's leave types, so balances and requests use it.">
        {types.length === 0 ? <p className="text-sm text-gray-500">No leave types were found in the policy.</p> : (
          <ul className="space-y-3">
            {types.map((t) => (
              <LeaveTypeEditor key={t._key} t={t} codes={codes} duplicate={t.include && dupes.has(t.code)}
                onChange={(n) => setTypes((all) => all.map((x) => (x._key === t._key ? n : x)))} />
            ))}
          </ul>
        )}
      </Card>

      <Card title={`Holidays (${holidays.filter((h) => h.include).length})`} subtitle="Added to the holiday calendar. A date already in the calendar is not added again.">
        {holidays.length === 0 ? <p className="text-sm text-gray-500">No dated holidays were found in the policy.</p> : (
          <ul className="divide-y divide-gray-50 dark:divide-[#334155]" aria-label="Holidays">
            {holidays.map((h) => {
              const set = (k, v) => setHolidays((all) => all.map((x) => (x._key === h._key ? { ...x, [k]: v } : x)));
              return (
                <li key={h._key} className={`grid grid-cols-[auto_minmax(0,1fr)] items-center gap-3 py-2 sm:grid-cols-[auto_minmax(0,1fr)_10rem_9rem_auto_auto] ${h.include ? "" : "opacity-60"}`}>
                  <input type="checkbox" checked={h.include} onChange={(e) => set("include", e.target.checked)} aria-label={`Include ${h.name}`} />
                  <input aria-label="Holiday name" value={h.name} onChange={(e) => set("name", e.target.value)} className={input} />
                  <input aria-label={`${h.name} date`} type="date" value={h.date} onChange={(e) => set("date", e.target.value)} className={`${input} col-start-2 sm:col-start-auto`} />
                  <select aria-label={`${h.name} type`} value={h.type} onChange={(e) => set("type", e.target.value)} className={`${input} col-start-2 capitalize sm:col-start-auto`}>
                    {HOLIDAY_TYPES.map((v) => <option key={v} value={v}>{v}</option>)}
                  </select>
                  <label className="col-start-2 flex items-center gap-1.5 whitespace-nowrap text-sm sm:col-start-auto"><input type="checkbox" checked={!!h.is_recurring} onChange={(e) => set("is_recurring", e.target.checked)} />Every year</label>
                  <span className="col-start-2 sm:col-start-auto">{h.exists && <span className="whitespace-nowrap rounded-full bg-gray-100 px-2 py-0.5 text-[11px] text-gray-500">Already in the calendar</span>}</span>
                </li>
              );
            })}
          </ul>
        )}
      </Card>

      <Card title="Working days and rules" subtitle="How leave is counted and approved across the organisation.">
        <div className="space-y-4 text-sm">
          <fieldset>
            <legend className={label}>Working days</legend>
            <div className="flex flex-wrap gap-3">
              {DAYS.map(([v, l]) => (
                <label key={v} className="flex items-center gap-1.5"><input type="checkbox" checked={workingDays.includes(v)}
                  onChange={(e) => setS("working_days", e.target.checked ? DAYS.map(([d]) => d).filter((d) => d === v || workingDays.includes(d)) : workingDays.filter((d) => d !== v))} />{l}</label>
              ))}
            </div>
          </fieldset>
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-4">
            <div><label htmlFor="lp-year" className={label}>Leave year starts</label><input id="lp-year" type="date" value={settings.leave_year_start || ""} onChange={(e) => setS("leave_year_start", e.target.value)} className={input} /></div>
            <div><label htmlFor="lp-flow" className={label}>Approved by</label>
              <select id="lp-flow" value={settings.approval_workflow || ""} onChange={(e) => setS("approval_workflow", e.target.value)} className={input}>
                <option value="">Keep the current setting</option>{WORKFLOWS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
              </select></div>
            <div><label htmlFor="lp-cf" className={label}>Carry-forward limit (days)</label><input id="lp-cf" type="number" min={0} value={settings.carry_forward_limit ?? ""} onChange={(e) => setS("carry_forward_limit", e.target.value)} className={input} /></div>
            <div><label htmlFor="lp-max" className={label}>Longest leave (days)</label><input id="lp-max" type="number" min={1} value={settings.max_consecutive_days ?? ""} onChange={(e) => setS("max_consecutive_days", e.target.value)} className={input} /></div>
          </div>
          <label className="flex items-start gap-2"><input type="checkbox" className="mt-0.5" checked={!!settings.exclude_non_working_days} onChange={(e) => setS("exclude_non_working_days", e.target.checked)} />
            <span>Weekends and holidays inside a leave are not counted <span className="text-gray-500">(otherwise every calendar day counts)</span></span></label>
          <label className="flex items-start gap-2"><input type="checkbox" className="mt-0.5" checked={!!settings.sandwich_rule} onChange={(e) => setS("sandwich_rule", e.target.checked)} />
            <span>Sandwich rule: a weekend or holiday between two leave days counts as leave</span></label>
          <Quote text={settings.quote} />
        </div>
      </Card>

      <Card title={`Other rules (${rules.filter((r) => r.include).length})`} subtitle="Shown with your leave set-up for HR and managers.">
        {rules.length === 0 ? <p className="text-sm text-gray-500">No other rules were found.</p> : (
          <ul className="space-y-2">
            {rules.map((r) => (
              <li key={r._key} className="flex items-start gap-2">
                <input type="checkbox" className="mt-2" checked={r.include} aria-label={`Include rule ${r._key + 1}`}
                  onChange={(e) => setRules((all) => all.map((x) => (x._key === r._key ? { ...x, include: e.target.checked } : x)))} />
                <textarea rows={2} aria-label={`Rule ${r._key + 1}`} value={r.text} className={input}
                  onChange={(e) => setRules((all) => all.map((x) => (x._key === r._key ? { ...x, text: e.target.value } : x)))} />
              </li>
            ))}
          </ul>
        )}
      </Card>

      <Card title="Apply">
        <div className="space-y-2 text-sm">
          <label className="flex items-center gap-2"><input type="checkbox" checked={updateBalances} onChange={(e) => setUpdateBalances(e.target.checked)} />
            Update this year's leave balances for every employee to the new yearly days (days already used stay)</label>
          <label className="flex items-center gap-2"><input type="checkbox" checked={deactivateOthers} onChange={(e) => setDeactivateOthers(e.target.checked)} />
            Switch off leave types the policy does not mention</label>
        </div>
        {error && <p role="alert" className="mt-3 rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-700">{error}</p>}
        <div className="mt-4 flex flex-wrap justify-end gap-3">
          <button type="button" disabled={busy} onClick={async () => { await discardLeavePolicy(imp.id); onDiscarded(); }}
            className="inline-flex items-center gap-1.5 rounded-lg border border-gray-200 px-4 py-2 text-sm text-gray-600 hover:bg-gray-50"><Trash2 size={14} />Discard draft</button>
          <button type="button" disabled={busy} onClick={apply}
            className="inline-flex items-center gap-2 rounded-lg bg-teal-600 px-4 py-2 text-sm font-semibold text-white hover:bg-teal-700 disabled:bg-teal-300">
            {busy ? <Loader2 size={14} className="animate-spin" /> : <CheckCircle2 size={14} />}{busy ? "Applying…" : "Apply to leave set-up"}
          </button>
        </div>
      </Card>
    </div>
  );
}

export default function LeavePolicyPage() {
  const [overview, setOverview] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [file, setFile] = useState(null);
  const [reading, setReading] = useState(false);
  const [review, setReview] = useState(null);           // the import being reviewed (with its draft)
  const [done, setDone] = useState(null);               // counts of the last apply

  const load = async () => {
    setLoading(true);
    try { setOverview(await getLeavePolicy()); setError(""); }
    catch (e) { setError(e?.message || "The leave policy could not be loaded."); }
    finally { setLoading(false); }
  };
  useEffect(() => { load(); }, []);

  const analyse = async () => {
    if (!file) return;
    if (!/\.(pdf|docx|txt|md)$/i.test(file.name)) { setError("Upload the policy as a PDF, Word (.docx) or text file."); return; }
    if (file.size > 10 * 1024 * 1024) { setError("The file is larger than 10 MB."); return; }
    setReading(true); setError(""); setDone(null);
    try {
      const imp = await analyzeLeavePolicy(file);
      setReview(imp); setFile(null);
      load();
    } catch (e) {
      setError(e?.message || "The policy could not be read.");
    } finally {
      setReading(false);
    }
  };

  const openDraft = async (i) => {
    try { setReview(await getLeavePolicyImport(i.id)); setDone(null); window.scrollTo?.(0, 0); }
    catch (e) { setError(e?.message || "The draft could not be opened."); }
  };
  const download = async (i) => {
    try {
      const { blob, filename } = await downloadLeavePolicyFile(i.id, i.filename);
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url; a.download = filename || i.filename; a.click();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
    } catch (e) { setError(e?.message || "The file could not be downloaded."); }
  };

  const ai = overview?.ai;
  const imports = overview?.imports || [];
  return (
    <HRPage title="Leave Policy" subtitle="Upload your leave policy or handbook: AI sets up leave types, holidays and rules for you to review and apply.">
      <SubNav />
      {error && <p role="alert" className="mb-4 rounded-lg border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-700">{error}</p>}
      {done && (
        <p role="status" className="mb-4 flex items-start gap-2 rounded-lg border border-emerald-200 bg-emerald-50 px-4 py-3 text-sm text-emerald-800">
          <CheckCircle2 size={16} className="mt-0.5 shrink-0" />
          Leave policy applied: {done.types_created} leave type(s) added, {done.types_updated} updated
          {done.types_deactivated ? `, ${done.types_deactivated} switched off` : ""}; {done.holidays_added} holiday(s) added
          {done.holidays_skipped ? ` (${done.holidays_skipped} already in the calendar)` : ""}; {done.balances_updated} balance(s) updated.
          The rules apply to new leave requests from now on.
        </p>
      )}
      {loading && !overview ? (
        <div className="flex items-center justify-center py-16 text-gray-500"><Loader2 className="mr-2 h-5 w-5 animate-spin" />Loading…</div>
      ) : review ? (
        <>
          <button type="button" onClick={() => setReview(null)} className="mb-4 text-sm font-medium text-teal-700 hover:underline">← Back to Leave Policy</button>
          <Review key={review.id} imp={review}
            onApplied={(res) => { setReview(null); setDone(res.counts); load(); }}
            onDiscarded={() => { setReview(null); load(); }} />
        </>
      ) : (
        <div className="space-y-5">
          <Card title="Upload your leave policy" subtitle="PDF, Word (.docx) or text, up to 10 MB. The AI reads it and drafts the set-up; you review every value before anything changes.">
            {ai && !ai.on && (
              <p role="status" className="mb-3 flex items-start gap-2 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-sm text-amber-800">
                <AlertTriangle size={15} className="mt-0.5 shrink-0" />AI is not available: {ai.reason} You can still set up leave types and holidays by hand.
              </p>
            )}
            <div className="flex flex-col gap-3 rounded-lg border border-dashed border-gray-300 bg-gray-50/60 p-5 sm:flex-row sm:items-center">
              <FileText className="h-8 w-8 shrink-0 text-teal-600" aria-hidden="true" />
              <div className="min-w-0 flex-1">
                <label htmlFor="lp-file" className="text-sm font-medium text-gray-800">{file ? file.name : "Choose the policy or handbook"}</label>
                <input id="lp-file" type="file" accept={ACCEPT} aria-label="Leave policy file" className="mt-1 block w-full text-sm text-gray-600 file:mr-3 file:rounded-lg file:border-0 file:bg-teal-50 file:px-3 file:py-1.5 file:text-sm file:font-medium file:text-teal-700"
                  onChange={(e) => { setFile(e.target.files?.[0] || null); setError(""); }} />
              </div>
              <button type="button" onClick={analyse} disabled={!file || reading || (ai && !ai.on)}
                className="inline-flex items-center justify-center gap-2 rounded-lg bg-teal-600 px-4 py-2 text-sm font-semibold text-white hover:bg-teal-700 disabled:bg-teal-300">
                {reading ? <Loader2 size={15} className="animate-spin" /> : <Upload size={15} />}{reading ? "Reading your policy…" : "Analyse with AI"}
              </button>
            </div>
            {reading && <p className="mt-2 text-xs text-gray-500">This can take up to a minute for a long handbook.</p>}
          </Card>

          <CurrentSetup current={overview?.current} imports={imports} onDownload={download} />

          {imports.length > 0 && (
            <Card title="Uploads">
              <ul className="divide-y divide-gray-50 dark:divide-[#334155]" aria-label="Uploads">
                {imports.map((i) => (
                  <li key={i.id} className="flex flex-wrap items-center gap-3 py-2 text-sm">
                    <span className="min-w-0 flex-1 truncate font-medium text-gray-800 dark:text-[#f1f5f9]">{i.filename}</span>
                    <span className="text-xs text-gray-500">{String(i.created_at || "").slice(0, 10)}</span>
                    <span className={`rounded-full px-2 py-0.5 text-[11px] font-semibold ${i.status === "applied" ? "bg-emerald-50 text-emerald-700" : i.status === "draft" ? "bg-violet-50 text-violet-700" : "bg-gray-100 text-gray-500"}`}>
                      {i.status === "applied" ? "Applied" : i.status === "draft" ? "Draft" : "Discarded"}
                    </span>
                    {i.status === "draft" && <button type="button" onClick={() => openDraft(i)} className="text-xs font-semibold text-teal-700 hover:underline">Review draft</button>}
                    <button type="button" onClick={() => download(i)} aria-label={`Download ${i.filename}`} className="text-gray-400 hover:text-gray-700"><Download size={14} /></button>
                  </li>
                ))}
              </ul>
            </Card>
          )}
        </div>
      )}
    </HRPage>
  );
}
