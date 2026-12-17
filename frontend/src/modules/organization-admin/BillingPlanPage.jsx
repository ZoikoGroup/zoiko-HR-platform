import { organizationIdOf, BILLING_REQUIRED_KEY } from "../../service/api";
import React, { useState, useEffect, useCallback } from "react";
import { BillingSkeleton } from "../../components/OrgAdminSkeleton";
import { useSearchParams } from "react-router-dom";
import { useAuth } from "../../context/AuthContext";
import { billingService } from "../../service/billingService";
import {
  CreditCard, ShieldCheck, ShieldX, Package,
  Loader2, CheckCircle2, XCircle, AlertTriangle, Clock, RotateCcw,
  BadgeCheck, Ban, Info, Zap, ExternalLink, Check, X, ArrowRight,
} from "lucide-react";
import zoikoIcon from "../../assets/zoikohr-icon-svg.svg";
import PlanComparison from "../../components/PlanComparison";
import { formatDate } from "../../utils/dateTime";
import { requestPricing } from "../../service/pricingService";
import { COMPANY_SIZES, EMPTY_FORM, TIMELINES, validatePricingForm, buildPricingPayload, serverFieldErrors } from "../../utils/pricingRequestForm";
import { REGISTRATION_COUNTRIES } from "../../utils/registrationRegions";
import KpiBox from "../../components/ui/KpiBox";
import { toneFromColor } from "../../components/ui/kpiTheme";

const BLUE = "#3B82F6";
const EMERALD = "#10B981";
const AMBER = "#F59E0B";
const RED = "#EF4444";
const INK = "#0A1128";
const INK_SOFT = "#475569";
const BLUE_100 = "#DBEAFE";
const EMERALD_100 = "#D1FAE5";
const AMBER_100 = "#FEF3C7";
const RED_100 = "#FEE2E2";
const LINE = "rgba(10,17,40,0.08)";

// Backend role values (match _get_billing_role / _me_billing_actor).
const OWNER_ROLES = ["super_admin", "admin", "hr_admin", "billing_admin"];
const ACTOR_ROLES = ["super_admin", "admin", "hr_admin", "billing_admin"];

const STATE_META = {
  ENTITLED_AVAILABLE: { label: "Enabled", color: EMERALD, bg: EMERALD_100, Icon: CheckCircle2 },
  NOT_ENTITLED: { label: "Not in plan", color: AMBER, bg: AMBER_100, Icon: XCircle },
  ENTITLED_NOT_CONFIGURED: { label: "Not configured", color: "#64748B", bg: "#F1F5F9", Icon: Info },
  ENTITLED_POLICY_BLOCKED: { label: "Policy blocked", color: RED, bg: RED_100, Icon: ShieldX },
};

function fmtPlanLabel(planCode) {
  if (!planCode) return "—";
  return String(planCode).replace(/_/g, " ").toUpperCase();
}

function fmtDate(value) {
  if (!value) return "—";
  const d = new Date(value);
  return Number.isNaN(d.getTime())
    ? "—"
    : formatDate(d);
}

function StatTile({ icon: Icon, color, label, value, sub, tone, onClick, actionLabel, testId }) {
  // BUG-45: every summary card opens the part of the page it summarises (pointer, hover lift, keyboard focus)
  return (
    <KpiBox tone={tone || toneFromColor(color || BLUE)} icon={Icon} label={label} value={value} testId={testId}
      hint={sub || actionLabel ? (
        <>
          {sub ? <span className="block">{sub}</span> : null}
          {onClick && actionLabel ? <span className="mt-1 inline-flex items-center gap-1 font-semibold text-blue-700">{actionLabel} <ArrowRight className="h-3 w-3" aria-hidden="true" /></span> : null}
        </>
      ) : undefined}
      onClick={onClick}
      className={onClick ? "cursor-pointer transition hover:-translate-y-0.5 hover:shadow-md focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-400" : ""} />
  );
}

function ActionButton({ Icon, label, color, bg, onClick, disabled, busy, title }) {
  return (
    <button
      onClick={onClick}
      disabled={disabled || busy}
      title={title}
      className="inline-flex items-center gap-2 px-4 py-2 rounded-[11px] text-[12.5px] font-semibold cursor-pointer disabled:opacity-50 disabled:cursor-not-allowed transition"
      style={{ color, background: bg }}
    >
      {busy ? <Loader2 className="w-4 h-4 animate-spin" strokeWidth={2.5} /> : <Icon className="w-4 h-4" strokeWidth={2.5} />}
      {label}
    </button>
  );
}

// For now the organization admin is offered three plans only, always in this order.
const OFFERED_PLAN_CODES = ["core", "advanced", "enterprise"];
/**
 * The third summary card (QA bug 35): on the free evaluation, when it ends and how many days are left; on a paid plan,
 * the next renewal date; otherwise say that nothing is scheduled instead of showing "—".
 */
export function renewalCard(sub, now = new Date()) {
  const s = sub || {};
  const onEvaluation = String(s.status || "").toLowerCase() === "evaluation";
  const ended = String(s.status || "").toLowerCase() === "evaluation_ended";
  const ends = s.evaluation_ends_at ? new Date(s.evaluation_ends_at) : null;
  if ((onEvaluation || ended) && ends && !Number.isNaN(ends.getTime())) {
    const msLeft = ends.getTime() - now.getTime();
    const days = Math.ceil(msLeft / 86400000);
    if (ended || msLeft <= 0) {
      return { label: "Free evaluation ended", value: fmtDate(ends), sub: "Pick a plan below to continue using Zoiko HR." };
    }
    return { label: "Free evaluation ends", value: fmtDate(ends),
      sub: days <= 1 ? "Ends today · pick a plan below to keep everything running."
        : `${days} days left · pick a plan below to keep everything running.` };
  }
  if (onEvaluation) {
    return { label: "Free evaluation", value: "14 days", sub: "No card needed. Pick a plan below before it ends." };
  }
  if (String(s.status || "").toLowerCase() === "cancel_at_period_end") {        // BUG-47: when access ends, not "Not scheduled"
    return { label: "Access until", value: s.renewal_anchor_date ? fmtDate(s.renewal_anchor_date) : "End of this period",
      sub: "Your plan won't renew. Resume your subscription to keep it.", scheduled: true };
  }
  if (s.renewal_anchor_date) return { label: "Renews on", value: fmtDate(s.renewal_anchor_date), sub: "Next renewal date", scheduled: true };
  return { label: "Renews on", value: "Not scheduled", sub: "A renewal date is set when you subscribe to a plan.", scheduled: false };
}

/**
 * BUG-47: the Status card and header badge in words, never the raw value ("cancel at period end"). A cancellation that
 * is scheduled is still Active until the paid period ends.
 */
export function statusSummary(sub) {
  const s = sub || {};
  const key = String(s.status || "").toLowerCase();
  const until = s.renewal_anchor_date ? fmtDate(s.renewal_anchor_date) : null;
  switch (key) {
    case "active":
      return { value: "Active", badge: "Active",
        hint: until ? `Renews automatically on ${until}.` : "Your subscription is active and renews automatically." };
    case "cancel_at_period_end":
      return { value: until ? `Active · cancels on ${until}` : "Cancellation scheduled", badge: until ? `Cancels on ${until}` : "Cancellation scheduled",
        hint: `You keep full access${until ? ` until ${until}` : " until the end of the current billing period"}, then the plan ends. Resume your subscription to keep it.` };
    case "past_due":
      return { value: "Payment overdue", badge: "Payment overdue", hint: "The last payment did not go through. Pay or update your card to keep access." };
    case "evaluation":
      return { value: "Free evaluation", badge: "Free evaluation", hint: "No card needed. Pick a plan before it ends." };
    case "evaluation_ended":
      return { value: "Evaluation ended", badge: "Evaluation ended", hint: "Pick a plan to continue using Zoiko HR." };
    case "suspended":
      return { value: "Suspended", badge: "Suspended", hint: "Access is paused. Contact support or pay any open invoice to restore it." };
    case "restricted":
      return { value: "Restricted", badge: "Restricted", hint: "Some features are limited until billing is sorted out." };
    case "canceled":
    case "cancelled":
      return { value: "Cancelled", badge: "Cancelled", hint: "Your subscription has ended. Pick a plan to start again." };
    default: {
      const words = key ? key.split("_").join(" ") : "—";
      const label = words.charAt(0).toUpperCase() + words.slice(1);
      return { value: label, badge: label, hint: undefined };
    }
  }
}

export function offeredPlans(list) {
  const byCode = new Map();
  (Array.isArray(list) ? list : []).forEach((p) => { const c = String(p?.code || "").toLowerCase(); if (!byCode.has(c)) byCode.set(c, p); });
  return OFFERED_PLAN_CODES.map((c) => byCode.get(c)).filter(Boolean);
}

// The catalog codes are the product names (CORE / ADVANCED / ENTERPRISE). The free-text `name`
// column once carried a "Core plam" typo in live data, so the page never trusts it for these
// codes: the label always comes from the code, and `name` is only a fallback for unknown plans.
const CODE_LABELS = { core: "Core", advanced: "Advanced", enterprise: "Enterprise" };
export function planDisplayName(plan) {
  const code = String(plan?.code || "").toLowerCase();
  if (CODE_LABELS[code]) return CODE_LABELS[code];
  if (plan?.name) return plan.name;
  return fmtPlanLabel(code);
}

// Contact Sales: a real request, not a dead-end message. It posts an Enterprise pricing
// request (stored, confirmed by email, visible to sales in super-admin Pricing Requests),
// prefilled with the signed-in org admin's details.
const salesInput = "w-full px-3.5 py-2.5 rounded-xl border bg-white text-slate-800 text-[13px] focus:outline-none focus:ring-2 focus:ring-blue-500 transition";

function SalesField({ id, label, required, error, children }) {
  return (
    <div>
      <label htmlFor={id} className="block text-[11.5px] font-semibold text-slate-600 mb-1">
        {label}{required ? <span className="text-red-500"> *</span> : null}
      </label>
      {children}
      {error ? <p id={`${id}-error`} role="alert" className="text-xs text-red-600 mt-1">{error}</p> : null}
    </div>
  );
}

function ContactSalesDialog({ user, planName, onClose, notify }) {
  const prefill = () => ({
    ...EMPTY_FORM,
    fullName: user?.full_name || [user?.first_name, user?.last_name].filter(Boolean).join(" ") || "",
    workEmail: user?.email || "",
    planInterest: "enterprise",
  });
  const [form, setForm] = useState(prefill);
  const [errors, setErrors] = useState({});
  const [formError, setFormError] = useState("");
  const [sending, setSending] = useState(false);
  const [done, setDone] = useState(null);

  const set = (name, value) => {
    setForm((f) => ({ ...f, [name]: value }));
    if (errors[name]) setErrors((e) => ({ ...e, [name]: undefined }));
  };
  const props = (id, name) => ({
    id, value: form[name], "aria-invalid": errors[name] ? "true" : undefined, "aria-describedby": errors[name] ? `${id}-error` : undefined,
    className: `${salesInput} ${errors[name] ? "border-red-400" : "border-slate-200"}`,
    onChange: (e) => set(name, e.target.value),
  });

  async function submit(e) {
    e.preventDefault();
    setFormError("");
    const found = validatePricingForm({ ...form, planInterest: "enterprise" });
    setErrors(found);
    if (Object.keys(found).length) return;
    setSending(true);
    try {
      const res = await requestPricing(buildPricingPayload({ ...form, planInterest: "enterprise" }));
      setDone({ reference: res.reference, emailed: res.confirmation_email_sent, email: form.workEmail.trim().toLowerCase(),
        phone: String(form.phone || "").trim() });
      notify("Your sales request was sent. Our team will reply within one business day.", "success");
    } catch (err) {
      const fields = serverFieldErrors(err?.validation);
      if (Object.keys(fields).length) setErrors(fields);
      else setFormError(err?.status === 429 ? "You have sent several requests in a short time. Please try again in a little while." : err?.message || "We could not send your request. Please try again.");
    } finally {
      setSending(false);
    }
  }

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/40 p-4" role="dialog" aria-modal="true" aria-label="Contact sales">
      <div className="bg-white rounded-2xl shadow-xl w-full max-w-lg max-h-[90vh] overflow-y-auto">
        <div className="flex items-start justify-between px-6 py-4 border-b border-slate-100">
          <div>
            <h2 className="text-[15px] font-bold" style={{ color: INK }}>Contact sales</h2>
            <p className="text-[12px]" style={{ color: INK_SOFT }}>{planName || "Enterprise"} is priced by contract — tell us where to reach you.</p>
          </div>
          <button type="button" onClick={onClose} aria-label="Close" className="text-slate-400 hover:text-slate-700 text-xl leading-none">&times;</button>
        </div>
        {done ? (
          <div className="p-6 text-center" role="status">
            <div className="w-14 h-14 rounded-full bg-emerald-50 text-emerald-600 flex items-center justify-center mx-auto"><CheckCircle2 className="w-8 h-8" /></div>
            <h3 className="mt-4 text-[15px] font-bold" style={{ color: INK }}>Thank you, we have your request</h3>
            <p className="mt-1.5 text-[13px]" style={{ color: INK_SOFT }}>Your reference is <span className="font-mono font-bold" style={{ color: INK }}>{done.reference}</span>. Our team will reply within one business day.</p>
            {/* QA bug 37: say exactly where the answer arrives and where to look for it */}
            <div className="mt-4 rounded-xl border border-slate-200 bg-slate-50 p-4 text-left text-[12.5px]" style={{ color: INK_SOFT }}>
              <p className="mb-2 text-[12px] font-bold uppercase tracking-wide" style={{ color: INK }}>Where you'll hear from us</p>
              <ul className="space-y-2">
                <li><b style={{ color: INK }}>Email</b> – {done.emailed
                  ? <>a confirmation is on its way to <b>{done.email}</b> with the subject “We received your pricing request ({done.reference}) | Zoiko HR”. </>
                  : <>we saved your request but could not send the confirmation email right now. </>}
                  Our sales team replies to <b>{done.email}</b> too. If you don't see it, check your spam or promotions folder.</li>
                <li><b style={{ color: INK }}>Phone</b> – {done.phone
                  ? <>our sales team may also call you on <b>{done.phone}</b>.</>
                  : <>you didn't give a number, so we'll reply by email only.</>}</li>
                <li><b style={{ color: INK }}>SMS</b> – no text messages are sent.</li>
              </ul>
              <p className="mt-2">Quote <span className="font-mono font-bold" style={{ color: INK }}>{done.reference}</span> if you reply or call us.</p>
            </div>
            <button type="button" onClick={onClose} className="mt-5 px-5 py-2.5 rounded-xl bg-blue-600 hover:bg-blue-700 text-white text-[13px] font-bold">Done</button>
          </div>
        ) : (
          <form onSubmit={submit} noValidate className="p-6 space-y-4">
            {formError ? <div role="alert" className="rounded-xl bg-red-50 border border-red-200 text-red-700 text-[13px] px-4 py-3">{formError}</div> : null}
            <div className="grid sm:grid-cols-2 gap-4">
              <SalesField id="sales-fullName" label="Full name" required error={errors.fullName}><input {...props("sales-fullName", "fullName")} autoComplete="name" /></SalesField>
              <SalesField id="sales-workEmail" label="Work email" required error={errors.workEmail}><input {...props("sales-workEmail", "workEmail")} type="email" autoComplete="email" /></SalesField>
              <SalesField id="sales-phone" label="Phone" error={errors.phone}><input {...props("sales-phone", "phone")} type="tel" autoComplete="tel" /></SalesField>
              <SalesField id="sales-company" label="Company" required error={errors.company}><input {...props("sales-company", "company")} autoComplete="organization" /></SalesField>
              <SalesField id="sales-country" label="Country" required error={errors.country}>
                <select {...props("sales-country", "country")}>
                  <option value="">Select country</option>
                  {REGISTRATION_COUNTRIES.map((c) => <option key={c} value={c}>{c}</option>)}
                </select>
              </SalesField>
              <SalesField id="sales-companySize" label="Company size (employees)" required error={errors.companySize}>
                <select {...props("sales-companySize", "companySize")}>
                  <option value="">Select size</option>
                  {COMPANY_SIZES.map((s) => <option key={s} value={s}>{s}</option>)}
                </select>
              </SalesField>
            </div>
            <SalesField id="sales-timeline" label="When do you want to start?" error={errors.timeline}>
              <select {...props("sales-timeline", "timeline")}>
                <option value="">Select</option>
                {TIMELINES.map((t) => <option key={t.value} value={t.value}>{t.label}</option>)}
              </select>
            </SalesField>
            <SalesField id="sales-message" label="Anything we should know?" error={errors.message}>
              <textarea {...props("sales-message", "message")} rows={3} maxLength={2000} placeholder="For example: number of entities, countries, or must-have terms." />
            </SalesField>
            <div>
              <label className="flex items-start gap-2 text-[13px] cursor-pointer" style={{ color: INK_SOFT }}>
                <input type="checkbox" checked={form.consent} onChange={(e) => set("consent", e.target.checked)} className="mt-0.5 w-4 h-4 rounded border-slate-300" />
                <span>I agree that Zoiko HR may contact me about this request.</span>
              </label>
              {errors.consent ? <p role="alert" className="text-xs text-red-600 mt-1">{errors.consent}</p> : null}
            </div>
            <p className="text-[12px]" style={{ color: INK_SOFT }}>
              We reply by email to your work email; we call only if you add a phone number. No SMS is sent.
            </p>
            <div className="flex justify-end gap-3 pt-1">
              <button type="button" onClick={onClose} className="px-4 py-2.5 rounded-xl border border-slate-200 text-[13px] font-bold text-slate-600 hover:bg-slate-50">Cancel</button>
              <button type="submit" disabled={sending} className="px-5 py-2.5 rounded-xl bg-slate-900 hover:bg-slate-800 disabled:opacity-60 text-white text-[13px] font-bold flex items-center gap-2">
                {sending ? <Loader2 className="w-4 h-4 animate-spin" /> : <ExternalLink className="w-4 h-4" />} {sending ? "Sending..." : "Send request"}
              </button>
            </div>
          </form>
        )}
      </div>
    </div>
  );
}

/**
 * BUG-48: the downgrade confirmation is a popup over the page (it used to open far below the plan cards, so the
 * click looked dead). It says when the change happens, which features stop working, and anything blocking it.
 */
export function DowngradeDialog({ target, impact, checking, error, saving, onConfirm, onRetry, onClose }) {
  const closeRef = React.useRef(null);
  useEffect(() => {
    closeRef.current?.focus();
    const onKey = (e) => { if (e.key === "Escape" && !saving) onClose(); };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [onClose, saving]);
  const name = planDisplayName(target);
  const when = impact?.effective_at ? fmtDate(impact.effective_at) : null;
  const lost = impact?.features_lost || [];
  const blockers = (impact?.blockers || []).filter((b) => (b.severity || "blocking") === "blocking");
  const warnings = (impact?.blockers || []).filter((b) => b.severity && b.severity !== "blocking");
  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/50 p-4" onMouseDown={(e) => { if (e.target === e.currentTarget && !saving) onClose(); }}>
      <div role="dialog" aria-modal="true" aria-labelledby="downgrade-title" className="w-full max-w-lg rounded-2xl bg-white p-6 shadow-xl">
        <div className="flex items-start justify-between gap-3">
          <h2 id="downgrade-title" className="font-['Sora',system-ui,sans-serif] text-[17px] font-bold" style={{ color: INK }}>Downgrade to {name}?</h2>
          <button ref={closeRef} type="button" onClick={onClose} disabled={saving} aria-label="Close" className="rounded-lg p-1 text-slate-500 hover:bg-slate-100 disabled:opacity-50"><X className="h-4 w-4" /></button>
        </div>
        {checking ? (
          <p role="status" className="mt-4 flex items-center gap-2 text-[13px]" style={{ color: INK_SOFT }}><Loader2 className="h-4 w-4 animate-spin" /> Checking what would change…</p>
        ) : !impact ? (
          <div role="alert" className="mt-4 rounded-xl border border-red-200 p-3 text-[13px]" style={{ background: RED_100, color: "#991B1B" }}>
            {error || "We couldn't check this downgrade."}
            <button type="button" onClick={onRetry} className="ml-2 font-semibold underline">Try again</button>
          </div>
        ) : (
          <>
            <p className="mt-3 text-[13px]" style={{ color: INK }}>
              {impact.eligible
                ? <>Your plan changes to <b>{name}</b> {when ? <>on <b>{when}</b></> : "at the end of your current billing period"}. Until then you keep everything you have now, and none of your data is deleted.</>
                : <>This downgrade can't be scheduled until the items below are resolved.</>}
            </p>
            {blockers.length > 0 ? (
              <ul className="mt-3 space-y-1.5 rounded-xl border border-red-200 p-3" style={{ background: RED_100 }}>
                {blockers.map((b, i) => (
                  <li key={i} className="flex items-start gap-1.5 text-[12.5px]" style={{ color: "#991B1B" }}>
                    <AlertTriangle className="mt-0.5 h-3.5 w-3.5 flex-shrink-0" /><span>{b.message || b.reason || "This needs attention first."}</span>
                  </li>
                ))}
              </ul>
            ) : null}
            {impact.eligible && lost.length > 0 ? (
              <div className="mt-3">
                <p className="text-[12px] font-bold uppercase tracking-wide" style={{ color: INK_SOFT }}>Features you will lose{when ? ` on ${when}` : ""}</p>
                <ul className="mt-1.5 max-h-48 space-y-1 overflow-y-auto">
                  {lost.map((f) => (
                    <li key={f} className="flex items-start gap-1.5 text-[12.5px]" style={{ color: INK }}><XCircle className="mt-0.5 h-3.5 w-3.5 flex-shrink-0 text-red-500" />{f}</li>
                  ))}
                </ul>
              </div>
            ) : null}
            {warnings.map((b, i) => <p key={i} className="mt-2 text-[12px]" style={{ color: "#92400E" }}>{b.message || b.reason}</p>)}
            {error ? <p role="alert" className="mt-3 rounded-xl border border-red-200 p-3 text-[12.5px]" style={{ background: RED_100, color: "#991B1B" }}>{error}</p> : null}
          </>
        )}
        <div className="mt-5 flex flex-wrap justify-end gap-2">
          <ActionButton Icon={XCircle} label="Keep my current plan" color={INK_SOFT} bg="#F1F5F9" onClick={onClose} disabled={saving} />
          {impact && !checking ? (
            <ActionButton Icon={AlertTriangle} label={saving ? "Scheduling…" : `Confirm downgrade to ${name}`} color={AMBER} bg={AMBER_100}
              onClick={onConfirm} busy={saving} disabled={!impact.eligible}
              title={impact.eligible ? undefined : "Resolve the items above first."} />
          ) : null}
        </div>
      </div>
    </div>
  );
}

export default function OrgAdminBillingPlanPage() {
  const { user } = useAuth();
  const [searchParams, setSearchParams] = useSearchParams();

  const [sub, setSub] = useState(null);
  // Set when the rest of the app sent this admin here because access stopped for a billing reason.
  const [billingRequired, setBillingRequired] = useState(() => {
    try { return sessionStorage.getItem(BILLING_REQUIRED_KEY) || ""; } catch { return ""; }
  });
  const [ent, setEnt] = useState(null);
  const [plans, setPlans] = useState([]);
  const [billingCycle, setBillingCycle] = useState("monthly");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [busy, setBusy] = useState(null);
  const [impact, setImpact] = useState(null);
  const [downgradeTarget, setDowngradeTarget] = useState(null); // the lower plan the customer is considering
  const [pending, setPending] = useState(null); // a downgrade already scheduled for the end of the period
  const [downgradeError, setDowngradeError] = useState(null);
  const [toast, setToast] = useState(null);
  const [confirming, setConfirming] = useState(false);
  const [salesOpen, setSalesOpen] = useState(false); // contract-priced plan: a real sales request dialog
  const [unconfirmed, setUnconfirmed] = useState(null); // a paid Stripe session we could not confirm yet: the id, so it can be retried
  const confirmingRef = React.useRef(null);
  const loadSeq = React.useRef(0);        // only the newest load may write to the page
  const hasPlan = React.useRef(false);
  // Coming back from Stripe the page must settle the payment BEFORE it reads the plan; reading both at once let the
  // older (pre-payment) answer arrive last and put the old plan back on screen.
  const returningFromStripe = React.useRef(!!searchParams.get("session_id") && !!organizationIdOf(user));

  const role = user?.role;
  const isOwner = OWNER_ROLES.includes(role);
  const canAct = ACTOR_ROLES.includes(role);

  // BUG-45: the summary cards jump to (and briefly highlight) the section they summarise
  const [flash, setFlash] = useState(null);
  const goTo = (id) => {
    const el = typeof document !== "undefined" ? document.getElementById(id) : null;
    if (!el) return;
    if (typeof el.scrollIntoView === "function") el.scrollIntoView({ behavior: "smooth", block: "start" });
    el.focus?.({ preventScroll: true });
    setFlash(id);
    setTimeout(() => setFlash((f) => (f === id ? null : f)), 1800);
  };
  const flashRing = (id) => (flash === id ? " ring-4 ring-blue-300/70 transition-shadow" : " transition-shadow");

  const notify = (message, type = "success") => {
    setToast({ message, type });
    setTimeout(() => setToast(null), 4000);
  };

  const load = useCallback(() => {
    const seq = ++loadSeq.current;
    if (!hasPlan.current) setLoading(true);      // the first read shows the spinner; later refreshes keep the page on screen
    setError(null);
    return Promise.all([
      billingService.getMySubscription(),
      billingService.getMyEntitlements(),
      billingService.getPlans().catch(() => ({ list: [] })),
    ])
      .then(([subRes, entRes, plansRes]) => {
        if (seq !== loadSeq.current) return;
        hasPlan.current = true;
        setSub(subRes);
        if (["active", "trialing"].includes(String(subRes?.status || "").toLowerCase())) {
          // paid again: the rest of the app is open, so stop saying otherwise
          try { sessionStorage.removeItem(BILLING_REQUIRED_KEY); } catch { /* ignore */ }
          setBillingRequired("");
        }
        setEnt(entRes);
        setPlans(offeredPlans(plansRes?.list));
      })
      .catch((err) => { if (seq === loadSeq.current) setError(err?.message || "Failed to load billing details."); })
      .finally(() => { if (seq === loadSeq.current) setLoading(false); });
  }, []);

  useEffect(() => {
    if (returningFromStripe.current) return;     // the confirmation below reads the plan once the payment is settled
    load();
  }, [load]);

  // Confirm a Stripe Checkout Session handed back on the redirect.
  //
  // Stripe cannot deliver webhooks to a localhost dev server (or to any host
  // without an ingress), so the redirect is the only channel guaranteed to
  // reach us. The endpoint is idempotent, so a webhook that also arrives is a
  // no-op — this just makes the UI correct even when the webhook never does.
  const confirmSession = useCallback(
    (sessionId, attempt) => {
      const targetOrgId = sub?.organization_id || organizationIdOf(user);
      if (!targetOrgId) {
        // Subscription/identity still loading. Leave the ref unset so this
        // effect runs again once they arrive — dropping it here would abandon
        // a payment the customer already made.
        confirmingRef.current = null;
        setConfirming(false);
        return;
      }
      billingService
        .confirmCheckoutSession({
          organization_id: targetOrgId,
          checkout_session_id: sessionId,
        })
        .then((res) => {
          if (res?.status === "confirmed") {
            setConfirming(false);
            setUnconfirmed(null);
            returningFromStripe.current = false;
            notify(res?.message || "Payment confirmed. Your plan has been updated.", "success");
            load();
          } else if (res?.status === "pending" && attempt < 8) {
            // Session is complete on Stripe but the state transition has not
            // landed yet — retry a few times before giving up.
            setTimeout(() => confirmSession(sessionId, attempt + 1), 1500);
          } else if (res?.status === "pending") {
            setConfirming(false);
            setUnconfirmed(sessionId);
            returningFromStripe.current = false;
            notify(res?.message || "Payment is still being processed. Use \"Check payment again\" in a moment.", "info");
            load();
          } else {
            setConfirming(false);
            setUnconfirmed(res?.status === "failed" && /refunded/i.test(res?.message || "") ? null : sessionId);
            returningFromStripe.current = false;
            notify(res?.message || "Payment could not be confirmed.", "error");
            load();
          }
        })
        .catch((err) => {
          setConfirming(false);
          setUnconfirmed(sessionId);
          returningFromStripe.current = false;
          notify(err?.message || "Payment confirmation failed.", "error");
          load();
        });
    },
    [sub, user, load]
  );

  // Handle URL payment status query params (e.g. ?payment=success)
  const paymentShownRef = React.useRef(false);
  const searchKey = searchParams.toString();
  useEffect(() => {
    const paymentStatus = searchParams.get("payment");
    const sessionId = searchParams.get("session_id");
    let changed = false;

    if (paymentStatus && !paymentShownRef.current) {
      paymentShownRef.current = true;
      notify(
        paymentStatus === "success"
          ? "Stripe payment completed successfully!"
          : "Stripe payment checkout was cancelled.",
        paymentStatus === "success" ? "success" : "error"
      );
      searchParams.delete("payment");
      changed = true;
    }

    if (sessionId && confirmingRef.current !== sessionId) {
      const targetOrgId = sub?.organization_id || organizationIdOf(user);
      if (targetOrgId) {
        // Only consume the session id once it can actually be confirmed.
        // Stripping it while the subscription is still loading would abandon
        // a payment the customer has already made.
        confirmingRef.current = sessionId;
        searchParams.delete("session_id");
        setConfirming(true);
        confirmSession(sessionId, 0);
        changed = true;
      }
    }

    if (changed) setSearchParams(searchParams, { replace: true });
    // searchKey (not the object) — react-router hands back a fresh object on
    // every render, which would otherwise re-run this effect per render.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [searchKey, confirmSession, sub, user]);

  const loadPending = useCallback(() => {
    billingService.getMyPendingPlanChange()
      .then((res) => setPending(res?.pending || null))
      .catch(() => setPending(null));
  }, []);

  useEffect(() => { loadPending(); }, [loadPending]);

  const runAction = (key, fn, successMsg) => {
    setBusy(key);
    fn()
      .then(() => {
        notify(successMsg);
        load();
      })
      .catch((err) => notify(err?.message || "Action failed.", "error"))
      .finally(() => setBusy(null));
  };

  const handleCancel = () => {
    if (!window.confirm("Cancel your subscription at the end of the current period? Your data will be retained.")) return;
    runAction("cancel", () => billingService.cancelMySubscription({ reason: "cancel_at_period_end" }), "Cancellation scheduled. You keep full access until the end of the current billing period.");
  };

  const handleReactivate = () => {
    runAction("reactivate", () => billingService.reactivateMySubscription({ reason: "reactivated-self-serve" }), "Subscription resumed. It will renew as usual.");
  };

  // Picking a lower plan first shows exactly what changes; nothing happens until the customer confirms.
  const openDowngrade = (plan) => {
    setDowngradeTarget(plan);
    setImpact(null);
    setDowngradeError(null);
    setBusy("impact");
    billingService.myDowngradeImpact({ target_plan_code: String(plan.code).toLowerCase() })
      .then((res) => setImpact(res))
      .catch((err) => setDowngradeError(err?.message || "We couldn't check this downgrade. Please try again."))
      .finally(() => setBusy(null));
  };
  const closeDowngrade = useCallback(() => { setDowngradeTarget(null); setImpact(null); setDowngradeError(null); }, []);

  const confirmDowngrade = () => {
    if (!downgradeTarget) return;
    setBusy("downgrade");
    billingService.scheduleMyDowngrade({ target_plan_code: String(downgradeTarget.code).toLowerCase() })
      .then((res) => {
        notify(`Your plan will change to ${planDisplayName(downgradeTarget)} on ${fmtDate(res?.effective_at)}. Until then nothing changes.`, "success");
        closeDowngrade();
        loadPending();
      })
      .catch((err) => setDowngradeError(err?.message || "The downgrade could not be scheduled. Please try again."))
      .finally(() => setBusy(null));
  };

  const keepCurrentPlan = () => {
    setBusy("keep");
    billingService.cancelMyPendingPlanChange()
      .then(() => { notify("Your downgrade was cancelled. You stay on your current plan.", "success"); setPending(null); })
      .catch((err) => notify(err?.message || "Could not cancel the downgrade.", "error"))
      .finally(() => setBusy(null));
  };

  const handleStripeCheckout = (plan) => {
    if (!canAct) {
      notify("Payment changes require an organization billing authority.", "error");
      return;
    }
    const targetOrgId = sub?.organization_id || organizationIdOf(user);
    if (!targetOrgId) {
      notify("Organization context is missing for checkout.", "error");
      return;
    }

    setBusy(`checkout-${plan.id}`);
    const origin = window.location.origin;
    const payload = {
      plan_id: plan.id,
      organization_id: targetOrgId,
      billing_cycle: billingCycle,
      success_url: `${origin}/organization-admin/billing-and-plan?payment=success`,
      cancel_url: `${origin}/organization-admin/billing-and-plan?payment=cancelled`,
    };

    billingService.createCheckoutSession(payload)
      .then((res) => {
        if (res?.checkout_url) {
          notify("Redirecting to Stripe secure checkout...", "success");
          window.location.href = res.checkout_url;
        } else if (res?.unchanged) {
          notify(res?.message || "You are already on this plan.", "info");
          load();
        } else if (res?.updated) {
          notify(res?.message || "Plan updated. A confirmation email is on its way.", "success");
          load();
        } else {
          notify("Checkout session created successfully.", "success");
          load();
        }
      })
      .catch((err) => {
        const msg = err?.message || "Stripe checkout session failed.";
        notify(msg, "error");
      })
      .finally(() => setBusy(null));
  };

  const shellClass = "font-['Inter',system-ui,sans-serif] space-y-6";

  if (loading) {
    return <BillingSkeleton />;
  }

  if (!sub) {
    return (
      <div className={shellClass}>
        <div role="alert" className="max-w-md mx-auto mt-16 rounded-2xl bg-white border border-slate-200 p-8 text-center shadow-sm">
          <AlertTriangle className="w-8 h-8 mx-auto text-amber-500" />
          <p className="mt-3 text-[14px] font-semibold" style={{ color: INK }}>{error || "Unable to load billing details."}</p>
          <button type="button" onClick={load} className="mt-4 px-4 py-2 rounded-xl bg-blue-600 hover:bg-blue-700 text-white text-[12.5px] font-semibold cursor-pointer">Try again</button>
        </div>
      </div>
    );
  }

  const status = sub.status || "—";
  const planCode = sub.plan_code;
  const onEvaluation = String(sub.status || "").toLowerCase() === "evaluation";
  const planName = onEvaluation ? "Free evaluation" : planDisplayName({ code: planCode, name: sub.plan_name });
  const states = ent?.states || {};
  const stateList = Object.entries(states).sort(([a], [b]) => a.localeCompare(b));
  const statusKey = String(status).toLowerCase();
  const statusInfo = statusSummary(sub);
  const renewal = renewalCard(sub);
  const STATUS_TONE = {
    active: "bg-emerald-400/20 text-emerald-200 border-emerald-300/30",
    evaluation: "bg-blue-400/20 text-blue-100 border-blue-300/30",
    past_due: "bg-amber-400/20 text-amber-100 border-amber-300/30",
    cancel_at_period_end: "bg-amber-400/20 text-amber-100 border-amber-300/30",
    suspended: "bg-red-400/20 text-red-100 border-red-300/30",
    restricted: "bg-red-400/20 text-red-100 border-red-300/30",
  };
  const card = "rounded-2xl border border-slate-200 bg-white shadow-sm";

  return (
    <div className={shellClass}>
      {toast ? (
        <div role="status" className="fixed top-4 right-4 z-50 rounded-xl px-4 py-3 text-[12.5px] font-semibold shadow-lg transition-all"
          style={{ background: toast.type === "error" ? RED : toast.type === "info" ? BLUE : EMERALD, color: "#fff" }}>
          {toast.message}
        </div>
      ) : null}

      {downgradeTarget ? (
        <DowngradeDialog target={downgradeTarget} impact={impact} checking={busy === "impact"} error={downgradeError}
          saving={busy === "downgrade"} onConfirm={confirmDowngrade} onRetry={() => openDowngrade(downgradeTarget)} onClose={closeDowngrade} />
      ) : null}

      {salesOpen ? <ContactSalesDialog user={user} planName="Enterprise" onClose={() => setSalesOpen(false)} notify={notify} /> : null}

      {confirming ? (
        <div role="status" className="fixed top-4 left-4 z-50 rounded-xl px-4 py-3 text-[12.5px] font-semibold shadow-lg flex items-center gap-2"
          style={{ background: BLUE, color: "#fff" }}>
          <Loader2 className="w-4 h-4 animate-spin" /> Confirming payment with Stripe...
        </div>
      ) : null}

      {billingRequired && !["active", "trialing", "past_due", "restricted"].includes(String(sub?.status || "").toLowerCase()) ? (
        <div role="alert" className="rounded-2xl border border-amber-300 bg-amber-50 px-5 py-4 text-[13px] text-amber-900">
          <p className="font-bold">Choose a plan to restore access</p>
          <p className="mt-1">{billingRequired}</p>
          <p className="mt-1">Until a plan is active, Billing &amp; Plan is the only page available. Your data is kept.</p>
        </div>
      ) : null}

      {/* Header banner */}
      <header className="relative overflow-hidden rounded-2xl bg-gradient-to-r from-[#0A192F] via-[#0F2942] to-[#1E3A8A] text-white p-6 sm:p-8 shadow-sm min-h-[140px] flex flex-col justify-center">
        <div className="relative z-10">
          <div className="flex flex-col md:flex-row md:items-center justify-between gap-4">
            <div className="flex items-center gap-4 min-w-0">
              <div className="w-12 h-12 rounded-2xl bg-white/10 border border-white/20 flex items-center justify-center flex-shrink-0">
                <img src={zoikoIcon} className="w-8 h-8" alt="ZoikoHR" />
              </div>
              <div className="min-w-0">
                <h1 className="font-['Sora',system-ui,sans-serif] text-2xl sm:text-[26px] font-bold tracking-tight">Billing &amp; Plan</h1>
                <p className="text-xs sm:text-[13px] text-slate-300 mt-0.5">Your plan, payments and subscription in one place.</p>
              </div>
            </div>
            <div className="flex flex-wrap items-center gap-2.5">
              <span className="text-xs font-semibold px-3 py-1.5 rounded-full bg-white/10 border border-white/20 capitalize">{planName}</span>
              <span title={statusInfo.hint} className={`text-xs font-semibold px-3 py-1.5 rounded-full border ${STATUS_TONE[statusKey] || "bg-white/10 border-white/20"}`}>{statusInfo.badge}</span>
              {!isOwner ? <span className="text-[11px] font-semibold px-2.5 py-1 rounded-full bg-amber-400/20 text-amber-100 border border-amber-300/30">View-only for your role</span> : null}
            </div>
          </div>
        </div>
        <div className="absolute -right-10 -bottom-24 w-72 h-72 rounded-full bg-blue-500/10 blur-2xl pointer-events-none" />
        <div className="absolute top-0 right-1/3 w-48 h-48 rounded-full bg-indigo-500/10 blur-xl pointer-events-none" />
      </header>
        {unconfirmed ? (
          <div role="alert" className="rounded-xl px-4 py-3 text-[12.5px] font-semibold flex flex-wrap items-center gap-3 border border-amber-200" style={{ background: AMBER_100, color: "#92400E" }}>
            <span>Your payment went through at Stripe, but we have not been able to confirm it on your plan yet.</span>
            <button
              type="button"
              onClick={() => { const id = unconfirmed; setUnconfirmed(null); setConfirming(true); confirmingRef.current = id; confirmSession(id, 0); }}
              className="underline cursor-pointer"
            >
              Check payment again
            </button>
          </div>
        ) : null}

        {/* Summary */}
        {/* QA bug 34: the Seats tile is gone (it showed "—" on an evaluation); seat use is on Organization › Plan Limit */}
        <div className="grid grid-cols-1 sm:grid-cols-3 gap-4">
          <StatTile icon={CreditCard} color={statusKey === "cancel_at_period_end" || statusKey === "past_due" ? AMBER : BLUE} label="Status" value={statusInfo.value} sub={statusInfo.hint}
            testId="billing-status" onClick={() => goTo("manage-subscription")} actionLabel="Subscription details" />
          <StatTile icon={Package} color={EMERALD} label="Current Plan" value={planName} sub={onEvaluation ? "14 days, no card needed. Pick a plan below to continue." : undefined}
            onClick={() => goTo("choose-plan")} actionLabel="Compare and change plan" />
          <StatTile icon={Clock} color={BLUE} label={renewal.label} value={renewal.value} sub={renewal.sub} testId="billing-renewal"
            onClick={() => goTo(renewal.scheduled ? "manage-subscription" : "choose-plan")}
            actionLabel={renewal.scheduled ? "Renewal details" : "Subscribe to a plan"} />
        </div>

        {/* Plans */}
        <section id="choose-plan" tabIndex={-1} className={`${card} p-6 scroll-mt-4 outline-none${flashRing("choose-plan")}`} aria-labelledby="plans-heading">
          <div className="flex flex-wrap items-center justify-between gap-4 pb-5 mb-6 border-b border-slate-100">
            <div className="flex items-center gap-3">
              <div className="p-2.5 rounded-xl bg-blue-50 text-blue-600"><Zap className="w-5 h-5" /></div>
              <div>
                <h2 id="plans-heading" className="font-['Sora',system-ui,sans-serif] text-[17px] font-bold" style={{ color: INK }}>Choose your plan</h2>
                <p className="text-[12px]" style={{ color: INK_SOFT }}>Pick a plan and billing cycle. Payment is taken on the secure Stripe checkout.</p>
              </div>
            </div>
            <div role="group" aria-label="Billing cycle" className="flex items-center bg-slate-100 p-1 rounded-xl border border-slate-200">
              {[["monthly", "Monthly"], ["annual", "Annual"]].map(([key, label]) => (
                <button
                  key={key}
                  type="button"
                  aria-pressed={billingCycle === key}
                  onClick={() => setBillingCycle(key)}
                  className={`px-4 py-1.5 text-[12px] font-bold rounded-lg transition-all flex items-center gap-1.5 cursor-pointer ${billingCycle === key ? "bg-white text-blue-600 shadow-sm" : "text-slate-600 hover:text-slate-900"}`}
                >
                  {label}
                  {key === "annual" ? <span className="bg-emerald-100 text-emerald-700 text-[10px] px-1.5 py-0.5 rounded-full font-extrabold">Save ~15%</span> : null}
                </button>
              ))}
            </div>
          </div>

          {plans.length === 0 ? (
            <p className="py-10 text-center text-[13px]" style={{ color: INK_SOFT }}>No plans are available right now. Please contact support.</p>
          ) : (
            <div className="grid grid-cols-1 md:grid-cols-3 gap-5 items-stretch">
              {plans.map((p) => {
                const code = String(p.code).toLowerCase();
                const isCurrent = code === String(planCode).toLowerCase();
                const LIVE = ["active", "past_due", "cancel_at_period_end", "suspended", "restricted"];
                // A live subscription already owns this plan: the backend will
                // refuse to re-charge it, so don't offer a pay button at all.
                const currentIsLive = isCurrent && LIVE.includes(statusKey);
                const RANK = { core: 1, advanced: 2, enterprise: 3 };
                const hasLivePlan = LIVE.includes(statusKey) && !!planCode;
                const rel = !hasLivePlan ? "subscribe"
                  : isCurrent ? "current"
                  : (RANK[code] || 0) < (RANK[String(planCode).toLowerCase()] || 0) ? "downgrade" : "upgrade";
                const scheduledHere = !!pending && String(pending.to_plan_code).toLowerCase() === code;
                const price = billingCycle === "annual" ? p.annual_price : p.monthly_price;
                const hasPrice = !p.is_contract_priced && price !== null && price !== undefined;
                const popular = code === "advanced";
                const checkoutBusy = busy === `checkout-${p.id}`;
                // The server refuses checkout for unpublished plans, so never offer the
                // redirect for one: the button stays disabled with the reason attached.
                const unpublished = p.is_published === false;

                return (
                  <div
                    key={p.id}
                    className={`relative rounded-2xl border p-6 flex flex-col transition-all ${
                      isCurrent ? "border-blue-500 bg-blue-50/30 ring-2 ring-blue-400/30 shadow-md"
                      : popular ? "border-indigo-300 bg-white shadow-md" : "border-slate-200 bg-white hover:border-slate-300 hover:shadow-md"
                    }`}
                  >
                    {popular && !isCurrent ? (
                      <span className="absolute -top-3 left-6 bg-indigo-600 text-white text-[10.5px] font-extrabold px-3 py-1 rounded-full tracking-wide">MOST POPULAR</span>
                    ) : null}
                    <div className="flex items-center justify-between mb-2">
                      <h3 className="font-['Sora',system-ui,sans-serif] text-lg font-bold capitalize" style={{ color: INK }}>{planDisplayName(p)}</h3>
                      {isCurrent ? (
                        <span className="bg-blue-100 text-blue-700 text-[10.5px] font-extrabold px-2.5 py-0.5 rounded-full flex items-center gap-1">
                          <Check className="w-3 h-3" /> Your plan
                        </span>
                      ) : null}
                    </div>
                    <p className="text-[12.5px] min-h-[40px]" style={{ color: INK_SOFT }}>
                      {p.description || "Comprehensive HR capabilities for your organization."}
                    </p>
                    <div className="my-5 pb-5 border-b border-slate-100">
                      {p.is_contract_priced ? (
                        <span className="text-[26px] font-extrabold tracking-tight" style={{ color: INK }}>Custom pricing</span>
                      ) : hasPrice ? (
                        <>
                          <span className="text-[32px] font-extrabold tracking-tight" style={{ color: INK }}>${Number(price).toLocaleString()}</span>
                          <span className="text-[13px] font-medium ml-1" style={{ color: INK_SOFT }}>/ {billingCycle === "annual" ? "year" : "month"}</span>
                          <p className="text-[11.5px] mt-1" style={{ color: INK_SOFT }}>billed {billingCycle === "annual" ? "yearly" : "monthly"}</p>
                        </>
                      ) : (
                        <span className="text-[26px] font-extrabold tracking-tight" style={{ color: INK }}>Contact sales</span>
                      )}
                    </div>

                    <div className="mt-auto">
                      {!p.is_contract_priced ? (
                        <button
                          onClick={() => (rel === "downgrade" ? openDowngrade(p) : handleStripeCheckout(p))}
                          disabled={!canAct || currentIsLive || scheduledHere || confirming || checkoutBusy || busy === "impact" || unpublished}
                          title={unpublished ? "This plan is not published for purchase yet. Please contact support." : currentIsLive ? "Your subscription already includes this plan." : undefined}
                          className={`w-full py-3 px-4 rounded-xl text-[13px] font-bold flex items-center justify-center gap-2 transition-all ${
                            !canAct || currentIsLive || scheduledHere || unpublished
                              ? "bg-slate-100 text-slate-500 cursor-not-allowed border border-slate-200"
                              : rel === "downgrade"
                              ? "bg-white text-slate-700 border border-slate-300 hover:bg-slate-50 cursor-pointer"
                              : "bg-blue-600 hover:bg-blue-700 text-white shadow-sm hover:shadow cursor-pointer"
                          }`}
                        >
                          {checkoutBusy || (busy === "impact" && downgradeTarget?.id === p.id) ? <Loader2 className="w-4 h-4 animate-spin" /> : currentIsLive ? <Check className="w-4 h-4" /> : <CreditCard className="w-4 h-4" />}
                          {unpublished
                            ? `${planDisplayName(p)} unavailable`
                            : currentIsLive
                            ? "Currently Subscribed"
                            : scheduledHere
                            ? `Switching on ${fmtDate(pending.effective_at)}`
                            : rel === "downgrade"
                            ? `Downgrade to ${planDisplayName(p)}`
                            : rel === "upgrade"
                            ? `Upgrade to ${planDisplayName(p)} via Stripe`
                            : isCurrent
                            ? "Pay & Renew Active Plan"
                            : `Subscribe to ${planDisplayName(p)} via Stripe`}
                        </button>
                      ) : (
                        <button
                          onClick={() => setSalesOpen(true)}
                          className="w-full py-3 px-4 rounded-xl text-[13px] font-bold bg-slate-900 hover:bg-slate-800 text-white flex items-center justify-center gap-2 cursor-pointer"
                        >
                          <ExternalLink className="w-4 h-4" /> Contact sales
                        </button>
                      )}
                    </div>
                  </div>
                );
              })}
            </div>
          )}
          <p className="mt-5 text-[11.5px] flex items-center gap-1.5" style={{ color: INK_SOFT }}>
            <ShieldCheck className="w-3.5 h-3.5 text-emerald-600" /> Payments are processed by Stripe. Card details never reach our servers.
          </p>
        </section>

        {/* Manage subscription */}
        <section id="manage-subscription" tabIndex={-1} className={`${card} p-6 scroll-mt-4 outline-none${flashRing("manage-subscription")}`} aria-labelledby="manage-heading">
          <div className="flex flex-wrap items-center gap-3">
            <h2 id="manage-heading" className="font-['Sora',system-ui,sans-serif] text-[15px] font-bold" style={{ color: INK }}>Manage subscription</h2>
            {canAct && status === "active" ? (
              <ActionButton Icon={Ban} label="Cancel subscription" title="Ends at the close of the current billing period; you keep access until then." color={RED} bg={RED_100} onClick={handleCancel} busy={busy === "cancel"} disabled={busy} />
            ) : null}
            {canAct && status === "cancel_at_period_end" ? (
              <ActionButton Icon={RotateCcw} label="Resume subscription" title="Undo the cancellation: the plan keeps renewing as before." color={EMERALD} bg={EMERALD_100} onClick={handleReactivate} busy={busy === "reactivate"} disabled={busy} />
            ) : null}
            {!canAct ? (
              <span className="text-[12px] flex items-center gap-1.5" style={{ color: INK_SOFT }}>
                <ShieldCheck className="w-4 h-4" /> Changes require an organization billing authority.
              </span>
            ) : null}
            {canAct && status !== "active" && status !== "cancel_at_period_end" ? (
              <span className="text-[12px]" style={{ color: INK_SOFT }}>Nothing to manage until you have an active subscription.</span>
            ) : null}
          </div>
          {/* BUG-45/47: what the subscription's status means, and its renewal or end date */}
          <dl className="mt-4 grid grid-cols-1 gap-3 sm:grid-cols-3" data-testid="subscription-details">
            <div className="rounded-xl border border-slate-200 bg-slate-50 p-3">
              <dt className="text-[11px] font-bold uppercase tracking-wide" style={{ color: INK_SOFT }}>Status</dt>
              <dd className="mt-1 text-[13px] font-semibold" style={{ color: INK }}>{statusInfo.value}</dd>
              {statusInfo.hint ? <dd className="mt-0.5 text-[12px]" style={{ color: INK_SOFT }}>{statusInfo.hint}</dd> : null}
            </div>
            <div className="rounded-xl border border-slate-200 bg-slate-50 p-3">
              <dt className="text-[11px] font-bold uppercase tracking-wide" style={{ color: INK_SOFT }}>Plan</dt>
              <dd className="mt-1 text-[13px] font-semibold" style={{ color: INK }}>{planName}{sub.billing_cycle && !onEvaluation ? ` · billed ${String(sub.billing_cycle).toLowerCase() === "annual" ? "yearly" : String(sub.billing_cycle).toLowerCase()}` : ""}</dd>
            </div>
            <div className="rounded-xl border border-slate-200 bg-slate-50 p-3">
              <dt className="text-[11px] font-bold uppercase tracking-wide" style={{ color: INK_SOFT }}>{renewal.label}</dt>
              <dd className="mt-1 text-[13px] font-semibold" style={{ color: INK }}>{renewal.value}</dd>
              {renewal.sub ? <dd className="mt-0.5 text-[12px]" style={{ color: INK_SOFT }}>{renewal.sub}</dd> : null}
            </div>
          </dl>
          {pending ? (
            <div className="mt-4 rounded-xl border border-amber-200 p-4 flex flex-wrap items-center justify-between gap-3" style={{ background: AMBER_100 }}>
              <p className="text-[13px]" style={{ color: INK }}>
                <b>Downgrade scheduled.</b> Your plan changes from {String(pending.from_plan_code || "").toUpperCase()} to {String(pending.to_plan_code || "").toUpperCase()} on <b>{fmtDate(pending.effective_at)}</b>. Until then everything stays as it is.
              </p>
              {canAct ? <ActionButton Icon={RotateCcw} label="Keep my current plan" color={EMERALD} bg={EMERALD_100} onClick={keepCurrentPlan} busy={busy === "keep"} disabled={busy} /> : null}
            </div>
          ) : null}
        </section>

        {/* Comparison */}
        <section className={`${card} p-6`}>
          <div className="flex items-center gap-3 mb-5">
            <div className="p-2.5 rounded-xl bg-indigo-50 text-indigo-600"><Package className="w-5 h-5" /></div>
            <div>
              <h2 className="font-['Sora',system-ui,sans-serif] text-[15px] font-bold" style={{ color: INK }}>What each plan includes</h2>
              <p className="text-[12px] mt-0.5" style={{ color: INK_SOFT }}>Your plan: {planName}. Features marked &ldquo;Not included&rdquo; need the Advanced plan.</p>
            </div>
          </div>
          <PlanComparison highlight={planCode === "advanced" ? "advanced" : planCode === "core" ? "core" : null} />
        </section>

        <details className={`${card} p-5`}>
          <summary className="cursor-pointer text-[12.5px] font-semibold" style={{ color: INK_SOFT }}>Technical entitlement status (for support)</summary>
          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-2.5 mt-4">
            {stateList.length > 0 ? stateList.map(([key, state]) => {
              const meta = STATE_META[state] || { label: state, color: INK_SOFT, bg: "#F1F5F9", Icon: Info };
              const Icon = meta.Icon;
              return (
                <div key={key} className="rounded-xl border border-slate-200 p-3 flex items-center gap-2 bg-slate-50">
                  <div className="w-[28px] h-[28px] rounded-lg flex items-center justify-center flex-shrink-0" style={{ background: meta.bg }}>
                    <Icon className="w-3.5 h-3.5" strokeWidth={2.5} style={{ color: meta.color }} />
                  </div>
                  <div className="min-w-0 flex-1">
                    <p className="text-[11.5px] font-semibold truncate" style={{ color: INK }}>{key}</p>
                    <p className="text-[10.5px]" style={{ color: meta.color }}>{meta.label}</p>
                  </div>
                </div>
              );
            }) : (
              <p className="text-[13px]" style={{ color: INK_SOFT }}>No entitlement data returned.</p>
            )}
          </div>
        </details>
    </div>
  );
}
