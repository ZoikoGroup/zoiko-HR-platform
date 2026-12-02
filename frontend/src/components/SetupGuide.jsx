/**
 * components/SetupGuide.jsx
 * -------------------------
 * "Set up your documents": the info panel a new organisation sees on its dashboards. It says, step by step, which
 * settings to change before offer letters and onboarding documents come out right, links straight to each one, and
 * ticks a step off when the organisation has done it:
 *
 *   1. Company profile (onboarding settings)        – done when the profile is complete
 *   2. Your own offer letter (recruitment settings) – done when an uploaded offer letter is in use
 *   3. Onboarding documents (documents setup)       – done when a setup has been applied
 *   4. Pre-onboarding (checklists, requested files) – a pointer only, nothing to check
 *
 * It disappears once 1–3 are done. "Hide" folds it into a one-line reminder (remembered per organisation in this
 * browser), so it never nags. Statuses are read lazily: a status that can't be read (no access, module off) simply
 * shows the step as "To do" with its instructions.
 */
import { useEffect, useMemo, useState } from "react";
import { NavLink } from "react-router-dom";
import { Building2, CheckCircle2, ChevronDown, ChevronUp, ClipboardList, FileSignature, FileStack, Info, ArrowRight } from "lucide-react";

const STEPS = [
  {
    key: "profile", icon: Building2, title: "Complete your company profile",
    where: "Zoiko HR › Onboarding › Settings › Onboarding documents › Company profile",
    what: "Add your legal name, registered address, logo, HR contact and the person who signs letters. Every offer letter and onboarding document takes these details from here.",
    href: "/zoiko-hr/onboarding/settings#documents", cta: "Open company profile",
  },
  {
    key: "offer", icon: FileSignature, title: "Set up your own offer letter",
    where: "Zoiko HR › Recruitment › Settings › Set up your offer letter",
    what: "Required before any offer letter can be made: there is no default letter. Upload your offer letter (PDF or Word). Confirm which parts are the candidate's details; every offer letter is then generated on exactly your design with those details filled in.",
    href: "/zoiko-hr/recruitment/settings", cta: "Set up offer letter",
  },
  {
    key: "docs", icon: FileStack, title: "Set up your onboarding documents",
    where: "Zoiko HR › Onboarding › Settings › Documents setup",
    what: "Choose the documents new hires receive (contract, NDA, policies …), add your own wording and clauses, then apply the setup. Until then the standard Zoiko HR documents are used.",
    href: "/zoiko-hr/onboarding/settings/docs-setup", cta: "Start documents setup",
  },
  {
    key: "preonboarding", icon: ClipboardList, title: "Review pre-onboarding settings",
    where: "Zoiko HR › Onboarding › Settings › New-hire automation",
    what: "Pick the checklists every new hire gets, the documents they must upload and the reminders they receive.",
    href: "/zoiko-hr/onboarding/settings#automation", cta: "Review settings", optional: true,
  },
];

// the signed-in person as service/api.js stores it (read here directly so this panel adds no import other screens mock)
function storedUser() {
  try {
    const raw = localStorage.getItem("zoiko_user");
    return raw ? JSON.parse(raw) : null;
  } catch {
    return null;
  }
}
function storageKey() {
  const u = storedUser();
  return `zhr.setupGuide.hidden.${u?.organizationId ?? u?.organization_id ?? "org"}`;
}
// settings are changed by organisation admins and HR admins; nobody else sees the guide
const SETUP_ROLES = new Set(["admin", "hr_admin"]);
function readHidden(key) {
  try { return localStorage.getItem(key) === "1"; } catch { return false; }
}
function writeHidden(key, v) {
  try { if (v) localStorage.setItem(key, "1"); else localStorage.removeItem(key); } catch { /* not remembered */ }
}

/** Live status of steps 1–3 (true = done, false = to do, null = could not be read). Loaded on demand. */
async function loadStatus() {
  const out = { profile: null, offer: null, docs: null };
  const hr = await import("../service/hrService.js").catch(() => ({}));
  const ol = await import("../service/offerLetterTemplateService.js").catch(() => ({}));
  const ds = await import("../service/docsSetupService.js").catch(() => ({}));
  const tasks = [
    typeof hr.getCompanyProfile === "function" && hr.getCompanyProfile()
      .then((v) => { out.profile = !!(v?.data ?? v)?.completeness?.complete; }).catch(() => {}),
    typeof ol.getOfferLetterTemplate === "function" && ol.getOfferLetterTemplate()
      .then((v) => { out.offer = !!(v?.data ?? v)?.active; }).catch(() => {}),
    typeof ds.getDocsSetupStatus === "function" && ds.getDocsSetupStatus()
      .then((v) => { const s = (v?.data ?? v)?.last_session; out.docs = !!(s && (s.applied_at || s.status === "applied")); }).catch(() => {}),
  ].filter(Boolean);
  await Promise.all(tasks);
  return out;
}

export default function SetupGuide({ className = "" }) {
  const key = useMemo(storageKey, []);
  const [status, setStatus] = useState(null);
  const [hidden, setHidden] = useState(() => readHidden(key));

  const allowed = SETUP_ROLES.has(String(storedUser()?.role || "").toLowerCase());

  useEffect(() => {
    if (!allowed) return undefined;
    let live = true;
    loadStatus().then((s) => { if (live) setStatus(s); }).catch(() => { if (live) setStatus({ profile: null, offer: null, docs: null }); });
    return () => { live = false; };
  }, [allowed]);

  if (!allowed || !status) return null;
  const tracked = ["profile", "offer", "docs"];
  const done = tracked.filter((k) => status[k] === true).length;
  if (done === tracked.length) return null;          // all set up: the guide goes away by itself

  const toggle = (v) => { setHidden(v); writeHidden(key, v); };

  if (hidden) {
    return (
      <div role="note" className={`flex flex-wrap items-center justify-between gap-2 rounded-2xl border border-blue-200/80 bg-blue-50/70 px-4 py-2.5 text-sm text-blue-900 dark:border-blue-900/60 dark:bg-blue-950/30 dark:text-blue-100 ${className}`}>
        <span className="inline-flex items-center gap-2"><Info className="h-4 w-4 text-blue-600" aria-hidden="true" />
          Setup: {done} of {tracked.length} steps done. Offer letters and onboarding documents use standard wording until you finish.</span>
        <button type="button" onClick={() => toggle(false)} className="inline-flex items-center gap-1 font-semibold text-blue-700 hover:underline">
          Show setup guide <ChevronDown className="h-4 w-4" aria-hidden="true" />
        </button>
      </div>
    );
  }

  return (
    <section aria-labelledby="setup-guide-title" className={`overflow-hidden rounded-2xl border border-blue-200/80 bg-white shadow-sm dark:border-blue-900/60 dark:bg-[#1e293b] ${className}`}>
      <div className="flex flex-wrap items-start justify-between gap-3 border-b border-blue-100 bg-gradient-to-r from-blue-50 via-white to-white px-5 py-4 dark:border-blue-900/50 dark:from-blue-950/40 dark:via-[#1e293b] dark:to-[#1e293b]">
        <div className="flex min-w-0 items-start gap-3">
          <span className="grid h-10 w-10 shrink-0 place-items-center rounded-xl bg-blue-600 text-white shadow-md shadow-blue-600/30"><Info className="h-5 w-5" aria-hidden="true" /></span>
          <div className="min-w-0">
            <h2 id="setup-guide-title" className="text-base font-bold text-slate-900 dark:text-white">Set up your offer letters and onboarding documents</h2>
            <p className="mt-0.5 text-sm text-slate-600 dark:text-slate-300">
              New organisation? Change these settings first, so the letters and documents you send carry your company&apos;s details, design and wording.
            </p>
          </div>
        </div>
        <div className="flex items-center gap-3">
          <span className="rounded-full bg-blue-100 px-2.5 py-1 text-xs font-bold text-blue-800 dark:bg-blue-900/50 dark:text-blue-200">{done} of {tracked.length} done</span>
          <button type="button" onClick={() => toggle(true)} className="inline-flex items-center gap-1 text-xs font-semibold text-slate-500 hover:text-slate-800 dark:hover:text-white">
            Hide <ChevronUp className="h-4 w-4" aria-hidden="true" />
          </button>
        </div>
      </div>
      <div className="h-1.5 bg-blue-100 dark:bg-blue-950/50" aria-hidden="true">
        <div className="h-full bg-blue-600 transition-all duration-500" style={{ width: `${Math.round((done / tracked.length) * 100)}%` }} />
      </div>
      <ol className="divide-y divide-slate-100 dark:divide-slate-700/60">
        {STEPS.map((step, i) => {
          const state = step.optional ? "optional" : status[step.key] ? "done" : "todo";
          const Icon = step.icon;
          return (
            <li key={step.key} className={`flex flex-col gap-3 px-5 py-4 sm:flex-row sm:items-center ${state === "done" ? "bg-emerald-50/40 dark:bg-emerald-950/10" : ""}`}>
              <div className="flex min-w-0 flex-1 items-start gap-3">
                <span className={`grid h-9 w-9 shrink-0 place-items-center rounded-full text-sm font-bold ${
                  state === "done" ? "bg-emerald-600 text-white" : "bg-blue-50 text-blue-700 ring-1 ring-inset ring-blue-200 dark:bg-blue-950/40 dark:text-blue-200 dark:ring-blue-800"}`}>
                  {state === "done" ? <CheckCircle2 className="h-5 w-5" aria-hidden="true" /> : i + 1}
                </span>
                <div className="min-w-0">
                  <p className="flex flex-wrap items-center gap-2 text-sm font-semibold text-slate-900 dark:text-white">
                    <Icon className="h-4 w-4 text-slate-400" aria-hidden="true" />{step.title}
                    <span className={`rounded-full px-2 py-0.5 text-[10.5px] font-bold uppercase tracking-wide ${
                      state === "done" ? "bg-emerald-100 text-emerald-700" : state === "optional" ? "bg-slate-100 text-slate-600" : "bg-amber-100 text-amber-800"}`}>
                      {state === "done" ? "Done" : state === "optional" ? "Review" : "To do"}
                    </span>
                  </p>
                  <p className="mt-1 text-[12.5px] font-medium text-blue-700 dark:text-blue-300">{step.where}</p>
                  <p className="mt-0.5 text-[13px] leading-relaxed text-slate-600 dark:text-slate-300">{step.what}</p>
                </div>
              </div>
              <NavLink to={step.href} className={`inline-flex shrink-0 items-center justify-center gap-1.5 rounded-xl px-3.5 py-2 text-xs font-semibold transition sm:self-center ${
                state === "done" ? "border border-slate-200 text-slate-600 hover:bg-slate-50 dark:border-slate-600 dark:text-slate-300"
                  : "bg-blue-600 text-white shadow-sm hover:bg-blue-700"}`}>
                {state === "done" ? "Change" : step.cta}<ArrowRight className="h-3.5 w-3.5" aria-hidden="true" />
              </NavLink>
            </li>
          );
        })}
      </ol>
    </section>
  );
}
