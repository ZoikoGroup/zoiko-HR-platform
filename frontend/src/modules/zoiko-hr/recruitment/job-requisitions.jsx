import { canChangeRecruitment } from "../../../utils/recruitmentAccess";
import { useState, useEffect, useLayoutEffect, useCallback, useRef, useMemo } from "react";
import { fetchAllPages } from "../../../service/fetchAllPages";
import { createPortal } from "react-dom";
import { placeMenu } from "../../../utils/menuPlacement";
import { NavLink, useNavigate, useSearchParams } from "react-router-dom";
import {
  Plus, Briefcase, FileClock, Users, UserCheck, PauseCircle, MoreHorizontal, Eye, Edit2, Send, XCircle, Trash2, ShieldCheck,
  AlertCircle, CheckCircle2, X, Loader2, Building2, MapPin, UserRound, Flag, CalendarDays, Wallet, Download, Pause, Play, ThumbsDown,
  Search, FileText, Globe, CheckSquare,
} from "lucide-react";
import CareersPostingDialog from "./CareersPostingDialog";
import SuggestInput from "../../../components/SuggestInput";
import StructureInput from "../../../components/StructureInput";
import useOwnEmploymentTypes from "../../../hooks/useOwnEmploymentTypes";
import { findType, onlyTypeFor, typeChoices } from "../../../utils/employmentTypes";
import {
  getRequisitions, createRequisition, updateRequisition, deleteRequisition, approveRequisition, rejectRequisition, submitRequisition,
  holdRequisition, resumeRequisition, closeRequisition, getCandidates,
} from "../../../service/hrService";
import { fieldProblem } from "../../../utils/fieldRules";
import NewDepartmentDialog, { departmentCodeFor } from "../../../components/NewDepartmentDialog";
export { departmentCodeFor };
import { notifyDepartmentsUpdated } from "../departments/DepartmentLayout";
import { formatDate as formatDateUtil } from "../../../utils/dateTime";
import { getRequisitionAuthorization } from "../../../service/recruitmentDocumentsService";
import { getEmployees } from "../../../service/employee";
import {
  validateRequisition as checkRequisition, findDepartment, blockKeys, pasteOnly, WHOLE_NUMBER_BLOCKED, WHOLE_NUMBER_PASTE,
  WHOLE_AMOUNT_MESSAGE, ruleProblem, localToday,
} from "./recruitmentRules";
import {
  RecruitmentLayout, PrimaryButton, SecondaryButton, QuickAction, NextStepNotice, KpiCard, KpiGrid, Card, StatusPill, Avatar, SearchInput, FilterSelect,
  UnderlineTabs, ChipTabs, Table, td, EmptyState, Pagination, DetailPanel, WithDetail, DetailSection, relativeTime, shortDate, money, useInsights,
} from "./ui";

function formatDate(dateStr) {
  if (!dateStr) return "—";
  try { return formatDateUtil(dateStr); }
  catch { return dateStr; }
}

export const ACTION_ERROR_MS = 8000;

const STATUS = {
  draft: { label: "Draft", tone: "gray" },
  pending: { label: "Pending Approval", tone: "amber" },
  open: { label: "Open", tone: "green" },
  on_hold: { label: "On Hold", tone: "violet" },
  closed: { label: "Closed", tone: "red" },
};
const PRIORITY = {
  low: { label: "Low", tone: "gray" },
  medium: { label: "Medium", tone: "blue" },
  high: { label: "High", tone: "amber" },
  urgent: { label: "Urgent", tone: "red" },
};
const STATUS_TABS = [
  { value: "", label: "All", key: "all" },
  { value: "draft", label: "Drafts", key: "draft" },
  { value: "pending", label: "Pending Approval", key: "pending" },
  { value: "open", label: "Open", key: "open" },
  { value: "on_hold", label: "On Hold", key: "on_hold" },
  { value: "closed", label: "Closed", key: "closed" },
];
const EMPTY_FORM = { title: "", department: "", location: "", openings: 1, priority: "medium", description: "", requirements: "",
  hiring_manager_id: "", employment_type: "", employment_type_key: "", budget_min: "", budget_max: "", currency: "", target_start_date: "" };
// the employment types the requisition API accepts (input choices, not displayed data)
const EMPLOYMENT_TYPES = [["full_time", "Full-time"], ["part_time", "Part-time"], ["contract", "Fixed-term / contract"],
  ["internship", "Internship"], ["freelance", "Freelance"]];
const personName = (e) => e.full_name || e.fullName || `${e.first_name || e.firstName || ""} ${e.last_name || e.lastName || ""}`.trim() || e.email;
const humanize = (s) => (s ? String(s).replace(/_/g, " ").replace(/\b\w/g, (c) => c.toUpperCase()) : "");
const reqCode = (r) => `REQ-${String(r.id).padStart(4, "0")}`;

function RequisitionStatus({ status }) {
  const s = STATUS[status] || { label: humanize(status) || "—", tone: "gray" };
  return <StatusPill tone={s.tone}>{s.label}</StatusPill>;
}

function ageDays(value) {
  if (!value) return null;
  const t = new Date(value).getTime();
  if (Number.isNaN(t)) return null;
  return Math.max(0, Math.floor((Date.now() - t) / 86400000));
}

/** Which workflow actions a requisition allows in its current status (the backend enforces the same transitions). */
function allowed(r) {
  return {
    submit: r.status === "draft",
    approve: r.status === "pending",               // a draft is submitted first; the server refuses it otherwise
    reject: r.status === "draft" || r.status === "pending",
    hold: r.status === "open",
    resume: r.status === "on_hold",
    close: r.status === "open" || r.status === "on_hold",
    edit: r.status !== "closed",
    careers: r.status === "open" || r.status === "on_hold",   // publish on / manage its careers page job
    remove: !r.candidate_count,
  };
}

/** "…" row menu, rendered fixed on <body> so the table's horizontal scroll container doesn't clip it. BUG-8: it is measured
 *  once drawn and opens upward when there is not enough room below, so every item (Close, Delete…) is on screen. */
function RowMenu({ requisition, busy, onView, items, spotlight }) {
  const [pos, setPos] = useState(null);
  const btn = useRef(null);
  const menu = useRef(null);
  useEffect(() => {
    if (!pos) return undefined;
    const close = (e) => { if (!menu.current?.contains(e.target) && !btn.current?.contains(e.target)) setPos(null); };
    const esc = (e) => { if (e.key === "Escape") setPos(null); };
    const hide = () => setPos(null);
    document.addEventListener("mousedown", close);
    document.addEventListener("keydown", esc);
    window.addEventListener("scroll", hide, true);
    window.addEventListener("resize", hide);
    return () => {
      document.removeEventListener("mousedown", close);
      document.removeEventListener("keydown", esc);
      window.removeEventListener("scroll", hide, true);
      window.removeEventListener("resize", hide);
    };
  }, [pos]);
  const toggle = (e) => {
    e.stopPropagation();
    if (pos) { setPos(null); return; }
    const r = btn.current.getBoundingClientRect();
    setPos({ top: r.bottom + 4, right: Math.max(8, window.innerWidth - r.right), anchorTop: r.top, anchorBottom: r.bottom, placed: false });
  };
  useLayoutEffect(() => {
    if (!pos || pos.placed || !menu.current) return;
    setPos((p) => (p ? { ...p, ...placeMenu(p, menu.current.offsetHeight, window.innerHeight || document.documentElement.clientHeight), placed: true } : p));
  }, [pos]);
  const run = (fn) => (e) => { e.stopPropagation(); setPos(null); fn(); };
  return (
    <div className="flex items-center justify-end gap-1" onClick={(e) => e.stopPropagation()}>
      {busy && <Loader2 className="h-4 w-4 animate-spin text-gray-400" />}
      <button ref={btn} type="button" aria-haspopup="menu" aria-expanded={!!pos} aria-label={`Actions for ${requisition.title}`} onClick={toggle}
        className={`rounded-lg border bg-white p-1.5 text-gray-500 hover:bg-gray-50 hover:text-gray-800 ${spotlight ? "animate-pulse border-amber-400 ring-2 ring-amber-300 text-amber-700" : "border-gray-200"}`}
        title={spotlight ? "Approve is in this menu" : undefined}>
        <MoreHorizontal className="h-4 w-4" />
      </button>
      {pos && createPortal(
        <div ref={menu} role="menu" aria-label={`Actions for ${requisition.title}`} data-placement={pos.up ? "above" : "below"}
          onClick={(e) => e.stopPropagation()} onMouseDown={(e) => e.stopPropagation()}
          style={{ position: "fixed", top: pos.top, right: pos.right, maxHeight: pos.maxHeight, visibility: pos.placed ? "visible" : "hidden" }}
          className="z-[130] w-48 overflow-y-auto rounded-xl border border-gray-200 bg-white py-1 text-sm shadow-xl">
          <button type="button" role="menuitem" onClick={run(onView)} className="flex w-full items-center gap-2 px-3 py-2 text-left text-gray-700 hover:bg-gray-50">
            <Eye className="h-4 w-4 text-gray-400" /> View details
          </button>
          {items.map((it) => (
            <button key={it.label} type="button" role="menuitem" title={it.blocked || it.title} disabled={busy || Boolean(it.blocked)}
              aria-disabled={it.blocked ? true : undefined} onClick={run(it.onClick)}
              className={`flex w-full items-start gap-2 px-3 py-2 text-left hover:bg-gray-50 disabled:cursor-not-allowed disabled:hover:bg-transparent ${
                it.blocked ? "text-gray-400" : busy ? "opacity-40" : ""} ${!it.blocked && it.danger ? "text-rose-600" : !it.blocked ? "text-gray-700" : ""}`}>
              <it.icon className={`mt-0.5 h-4 w-4 shrink-0 ${it.blocked ? "text-gray-300" : it.danger ? "text-rose-500" : "text-gray-400"}`} />
              <span className="min-w-0">
                {it.label}
                {/* BUG-5: why it cannot be used, said before anyone clicks */}
                {it.blocked && <span className="mt-0.5 block text-[11px] leading-snug text-gray-500">{it.blockedShort || it.blocked}</span>}
              </span>
            </button>
          ))}
        </div>,
        document.body,
      )}
    </div>
  );
}

export { placeMenu };

function InfoItem({ icon: Icon, label, children }) {
  return (
    <div className="flex min-w-0 items-start gap-2.5">
      <div className="grid h-8 w-8 shrink-0 place-items-center rounded-lg bg-gray-50 text-gray-500"><Icon className="h-4 w-4" /></div>
      <div className="min-w-0">
        <p className="text-xs text-gray-500">{label}</p>
        <div className="mt-0.5 break-words text-sm font-medium text-gray-900">{children}</div>
      </div>
    </div>
  );
}

function Timeline({ steps }) {
  return (
    <ol className="space-y-4">
      {steps.map((s, i) => (
        <li key={i} className="flex gap-3">
          <span className={`mt-1 h-2.5 w-2.5 shrink-0 rounded-full ${s.done ? "bg-emerald-500" : s.failed ? "bg-rose-500" : "bg-gray-300"}`} />
          <div className="min-w-0">
            <p className="text-sm font-medium text-gray-900">{s.title}</p>
            {s.when && <p className="text-xs text-gray-500">{formatDate(s.when)}{relativeTime(s.when) ? ` · ${relativeTime(s.when)}` : ""}</p>}
            {s.note && <p className="mt-1 break-words text-xs text-gray-600">{s.note}</p>}
          </div>
        </li>
      ))}
    </ol>
  );
}

function RequisitionDetail({ r, managerName, onClose, items = [], approvalAt = 0 }) {
  const [tab, setTab] = useState("overview");
  const approvalRef = useRef(null);
  const [fullDesc, setFullDesc] = useState(false);
  const [cands, setCands] = useState({ items: null, loading: false, error: "" });
  useEffect(() => { setTab("overview"); setFullDesc(false); setCands({ items: null, loading: false, error: "" }); }, [r.id]);
  // BUG-34: "View approval status" opens the approval itself and brings it into view (on wide screens the panel sits beside
  // the list and could be scrolled away, so the button seemed to do nothing)
  useEffect(() => {
    if (!approvalAt) return undefined;
    setTab("approval");
    const t = setTimeout(() => {
      approvalRef.current?.scrollIntoView?.({ block: "center", behavior: "smooth" });
      approvalRef.current?.focus?.({ preventScroll: true });
    }, 60);
    return () => clearTimeout(t);
  }, [approvalAt, r.id]);
  useEffect(() => {
    if (tab !== "candidates" || cands.items || cands.loading) return;
    let live = true;
    setCands({ items: null, loading: true, error: "" });
    fetchAllPages(getCandidates, { requisition_id: r.id })
      .then((res) => live && setCands({ items: Array.isArray(res) ? res : res?.items || res?.data || [], loading: false, error: "" }))
      .catch((e) => live && setCands({ items: [], loading: false, error: e?.message || "Candidates could not be loaded." }));
    return () => { live = false; };
  }, [tab, r.id]); // eslint-disable-line react-hooks/exhaustive-deps

  const pr = PRIORITY[r.priority] || PRIORITY.medium;
  const subParts = [r.employment_type && humanize(r.employment_type), r.department].filter(Boolean);
  const desc = r.description || "";
  const longDesc = desc.length > 220;
  const bMin = r.budget_min != null ? Number(r.budget_min) : null;
  const bMax = r.budget_max != null ? Number(r.budget_max) : null;
  const budgetText = bMin != null && bMax != null ? `${money(bMin, r.currency)} – ${money(bMax, r.currency)}`
    : bMin != null ? `From ${money(bMin, r.currency)}` : bMax != null ? `Up to ${money(bMax, r.currency)}` : null;
  const openings = r.openings || 0;
  const costText = openings && (bMin != null || bMax != null)
    ? (bMin != null && bMax != null && bMin !== bMax ? `${money(bMin * openings, r.currency)} – ${money(bMax * openings, r.currency)}` : money((bMax ?? bMin) * openings, r.currency))
    : null;

  const approval = [
    { title: "Requisition created", when: r.created_at, done: true },
    { title: r.status === "draft" ? "Not yet submitted for approval" : "Submitted for approval", done: r.status !== "draft" },
    r.status === "pending" ? { title: "Awaiting an organization admin's decision" }
      : r.status === "draft" ? { title: "Approval decision", note: "Waiting for the draft to be submitted" }
      : ["open", "on_hold"].includes(r.status) ? { title: "Approved", when: r.decided_at, done: true, note: r.decision_comment }
      : { title: r.decided_at ? "Decision recorded, requisition now closed" : "Closed", when: r.decided_at, done: true, note: r.decision_comment },
  ];
  const activity = [
    { title: "Created", when: r.created_at, done: true },
    r.decided_at && { title: "Approval decision", when: r.decided_at, done: true, note: r.decision_comment },
    r.updated_at && r.updated_at !== r.created_at && { title: `Last updated · now ${STATUS[r.status]?.label || humanize(r.status)}`, when: r.updated_at, done: true },
  ].filter(Boolean);

  const header = (
    <div>
      <div className="flex flex-wrap items-center gap-2">
        <span className="text-xs font-medium text-gray-500">{reqCode(r)}</span>
        <RequisitionStatus status={r.status} />
      </div>
      <h2 className="mt-1.5 break-words text-lg font-bold text-gray-900">{r.title}</h2>
      {subParts.length > 0 && <p className="text-sm text-gray-500">{subParts.join(" · ")}</p>}
    </div>
  );

  return (
    <DetailPanel title={`Requisition ${r.title}`} header={header} onClose={onClose}>
      <UnderlineTabs label="Requisition details" value={tab} onChange={setTab}
        tabs={[{ value: "overview", label: "Overview" }, { value: "approval", label: "Approval Chain" },
          { value: "candidates", label: `Candidates (${r.candidate_count ?? 0})` }, { value: "activity", label: "Activity" }]} />
      <div className="mt-4">
        {tab === "overview" && (
          <>
            <div className="grid grid-cols-2 gap-4 rounded-xl border border-gray-100 p-4">
              <InfoItem icon={Building2} label="Department">{r.department || "—"}</InfoItem>
              <InfoItem icon={MapPin} label="Location">{r.location || "—"}</InfoItem>
              <InfoItem icon={UserRound} label="Hiring Manager">{managerName || "—"}</InfoItem>
              <InfoItem icon={Users} label="Openings">{r.openings ?? "—"}{r.filled ? <span className="ml-1 text-xs font-normal text-gray-500">({r.filled} filled)</span> : null}</InfoItem>
              <InfoItem icon={Flag} label="Priority"><StatusPill tone={pr.tone}>{pr.label}</StatusPill></InfoItem>
              <InfoItem icon={CalendarDays} label="Target Start Date">{r.target_start_date ? shortDate(r.target_start_date) : "—"}</InfoItem>
            </div>
            <DetailSection title="Job Description">
              {desc ? (
                <>
                  <p className="whitespace-pre-line break-words text-sm text-gray-600">{fullDesc || !longDesc ? desc : `${desc.slice(0, 220).trimEnd()}…`}</p>
                  {(longDesc || r.requirements) && (
                    <button type="button" onClick={() => setFullDesc((v) => !v)} className="mt-1 text-sm font-medium text-blue-600 hover:text-blue-800">
                      {fullDesc ? "Show less" : "View full description →"}
                    </button>
                  )}
                </>
              ) : <p className="text-sm text-gray-400">No description provided.</p>}
              {fullDesc && r.requirements && (
                <div className="mt-3">
                  <p className="text-xs font-semibold uppercase tracking-wide text-gray-500">Requirements</p>
                  <p className="mt-1 whitespace-pre-line break-words text-sm text-gray-600">{r.requirements}</p>
                </div>
              )}
            </DetailSection>
            <DetailSection title="Compensation & Budget">
              <div className="rounded-xl border border-gray-100 p-4">
                <div className="flex items-start gap-3">
                  <div className="grid h-8 w-8 shrink-0 place-items-center rounded-lg bg-violet-50 text-violet-600"><Wallet className="h-4 w-4" /></div>
                  <div className="min-w-0">
                    <p className="text-sm font-semibold text-gray-900">{budgetText || "—"}</p>
                    <p className="text-xs text-gray-500">{budgetText ? `Budget range${r.currency ? ` (${r.currency})` : ""}` : "No budget recorded"}</p>
                  </div>
                </div>
                <div className="mt-3 flex flex-wrap items-center justify-between gap-2 border-t border-gray-100 pt-3 text-sm">
                  <span className="text-gray-500">Budgeted Headcount Cost</span>
                  <span className="font-semibold text-gray-900">{costText || "—"}{costText && <span className="ml-1 text-xs font-normal text-gray-500">({openings} opening{openings === 1 ? "" : "s"})</span>}</span>
                </div>
              </div>
            </DetailSection>
          </>
        )}
        {tab === "approval" && (
          <section ref={approvalRef} tabIndex={-1} aria-label="Approval status" className="scroll-mt-24 rounded-xl focus:outline-none">
            {r.status === "draft" && <p className="mb-3 rounded-lg bg-amber-50 px-3 py-2 text-sm text-amber-800">No approval exists yet: this requisition is still a draft. Submit it for approval first.</p>}
            <Timeline steps={approval} />
          </section>
        )}
        {tab === "candidates" && (
          <div>
            {cands.loading && <p role="status" className="py-6 text-center text-sm text-gray-500">Loading candidates…</p>}
            {cands.error && <p role="alert" className="rounded-lg border border-red-200 bg-red-50 p-3 text-sm text-red-700">{cands.error}</p>}
            {cands.items && !cands.items.length && !cands.error && <EmptyState icon={Users} title="No candidates yet" />}
            {cands.items?.length > 0 && (
              <ul className="divide-y divide-gray-100">
                {cands.items.map((c) => (
                  <li key={c.id} className="flex items-center justify-between gap-3 py-2.5">
                    <div className="flex min-w-0 items-center gap-2.5">
                      <Avatar name={c.name} size="sm" />
                      <div className="min-w-0">
                        <p className="truncate text-sm font-medium text-gray-900">{c.name || "—"}</p>
                        {c.email && <p className="truncate text-xs text-gray-500">{c.email}</p>}
                      </div>
                    </div>
                    {c.status && <StatusPill tone="blue">{humanize(c.status)}</StatusPill>}
                  </li>
                ))}
              </ul>
            )}
            <NavLink to={`/zoiko-hr/recruitment/candidates?requisition_id=${r.id}`} className="mt-3 inline-block text-sm font-medium text-blue-600 hover:text-blue-800">
              Open in Candidates →
            </NavLink>
          </div>
        )}
        {tab === "activity" && <Timeline steps={activity} />}
      </div>

      <DetailSection title="Quick Actions">
        <div className="flex flex-wrap gap-2">
          {items.map((it) => (
            <QuickAction key={it.label} icon={it.icon} label={it.label} title={it.blocked || it.title} disabled={it.busy || Boolean(it.blocked)}
              aria-busy={it.busy || undefined} tone={it.danger ? "danger" : it.primary ? "primary" : "default"} onClick={it.onClick} />
          ))}
        </div>
        {items.filter((it) => it.blocked).map((it) => (
          <p key={`why-${it.label}`} className="mt-2 text-xs text-gray-500">{it.label}: {it.blocked}</p>
        ))}
      </DetailSection>
    </DetailPanel>
  );
}

// ── create / edit requisition: right-hand slide-over ────────────────────────────────────────────────────────────────
// Field limits mirror RequisitionCreate / RequisitionUpdate on the backend.
const LIMITS = { title: 100, department: 100, location: 150, description: 10000, requirements: 10000, openings: 1000 };
const FORM_FIELDS = ["title", "department", "employment_type", "employment_type_key", "priority", "openings", "location", "target_start_date",
  "hiring_manager_id", "budget_min", "budget_max", "currency", "description", "requirements"];
const FIELD_IDS = { title: "req-title", department: "req-department", location: "req-location", openings: "req-openings", priority: "req-priority",
  description: "req-description", requirements: "req-requirements", hiring_manager_id: "req-manager", employment_type: "req-type",
  budget_min: "req-budget-min", budget_max: "req-budget-max", currency: "req-currency", target_start_date: "req-start" };
const inputCls = (bad) => `w-full rounded-xl border bg-white px-3 py-2.5 text-sm text-gray-900 placeholder:text-gray-400 focus:outline-none focus:ring-2 disabled:bg-gray-50 ${
  bad ? "border-rose-300 focus:border-rose-400 focus:ring-rose-100" : "border-gray-200 focus:border-blue-400 focus:ring-blue-100"}`;

function formFromRequisition(r) {
  if (!r) return { ...EMPTY_FORM };
  return { title: r.title || "", department: r.department || "", location: r.location || "", openings: r.openings || 1, priority: r.priority || "medium",
    description: r.description || "", requirements: r.requirements || "",
    hiring_manager_id: r.hiring_manager_id ? String(r.hiring_manager_id) : "", employment_type: r.employment_type || "", employment_type_key: r.employment_type_key || "",
    budget_min: r.budget_min ?? "", budget_max: r.budget_max ?? "", currency: r.currency || "", target_start_date: (r.target_start_date || "").slice(0, 10) };
}

/** Client-side checks; returns { field: message } (empty when the form can be sent). Same rules and words as the server. */
const validateRequisition = (form, filled = 0, lists = {}) => checkRequisition(form, filled, lists);

/** The request body the requisition API takes (same shape for create and update). */
function requisitionPayload(form, departments = []) {
  const bMin = form.budget_min === "" ? null : Number(form.budget_min);
  const bMax = form.budget_max === "" ? null : Number(form.budget_max);
  const dept = findDepartment(departments, form.department);
  return {
    department_id: dept ? dept.id : null,
    hiring_manager_id: form.hiring_manager_id ? Number(form.hiring_manager_id) : null,
    employment_type: form.employment_type || null,
    employment_type_key: form.employment_type_key || null,
    budget_min: bMin,
    budget_max: bMax,
    currency: form.currency.trim() ? form.currency.trim().toUpperCase() : null,
    target_start_date: form.target_start_date || null,
    title: form.title.trim(),
    department: dept ? dept.name : form.department.trim(),
    location: form.location.trim() ? form.location.trim().replace(/\s+/g, " ") : null,
    openings: Number(form.openings),
    priority: form.priority,
    description: form.description.trim() || null,
    requirements: form.requirements.trim() || null,
  };
}

/** Plain wording for FastAPI/pydantic validation text. */
function humanizeServerMsg(msg, ctx = {}) {
  const m = String(msg || "").replace(/^Value error,\s*/i, "").trim();
  if (!m) return "This value was not accepted.";
  if (/field required/i.test(m)) return "This field is required.";
  let x = m.match(/at most (\d+) characters?/i);
  if (x) return `Keep this within ${x[1]} characters.`;
  x = m.match(/at least (\d+) characters?/i);
  if (x) return `Enter at least ${x[1]} characters.`;
  x = m.match(/greater than or equal to ([\d.]+)/i);
  if (x) return `Must be ${x[1]} or more.`;
  x = m.match(/less than or equal to ([\d.]+)/i);
  if (x) return `Must be ${x[1]} or less.`;
  if (/valid (integer|number|decimal)/i.test(m)) return "Enter a number.";
  if (/valid date/i.test(m)) return "Enter a valid date.";
  if (/digits/i.test(m)) return ctx?.max_digits ? `Use at most ${ctx.max_digits} digits.` : WHOLE_AMOUNT_MESSAGE;
  return m.charAt(0).toUpperCase() + m.slice(1);
}

/** Field-level messages from an API error, when the API names the field (FastAPI validation `loc`, or a `field` in the detail). */
function serverFieldErrors(err) {
  const out = {};
  for (const v of Array.isArray(err?.validation) ? err.validation : []) {
    const field = [...(v?.loc || [])].reverse().find((p) => FORM_FIELDS.includes(p));
    if (field && !out[field]) out[field] = humanizeServerMsg(v.msg, v.ctx);
  }
  const named = err?.detail?.field;
  if (named && FORM_FIELDS.includes(named) && !out[named]) out[named] = err.detail.message || err.message;
  return out;
}

function Field({ id, label, required, error, hint, counter, children, className = "" }) {
  return (
    <div className={className}>
      <div className="mb-1.5 flex items-baseline justify-between gap-2">
        <label htmlFor={id} className="text-sm font-medium text-gray-700">
          {label}{required && <span className="ml-0.5 text-rose-500" aria-hidden="true">*</span>}
          {required && <span className="sr-only"> (required)</span>}
        </label>
        {counter}
      </div>
      {children}
      {error ? (
        <p id={`${id}-error`} className="mt-1.5 flex items-start gap-1 text-xs text-rose-600"><AlertCircle className="mt-px h-3.5 w-3.5 shrink-0" aria-hidden="true" />{error}</p>
      ) : hint ? <p id={`${id}-hint`} className="mt-1.5 text-xs text-gray-500">{hint}</p> : null}
    </div>
  );
}

function Counter({ value, max }) {
  const n = String(value || "").length;
  const tone = n > max ? "text-rose-600" : n > max * 0.9 ? "text-amber-600" : "text-gray-400";
  return <span className={`text-xs tabular-nums ${tone}`} aria-live="polite">{n.toLocaleString()} / {max.toLocaleString()}</span>;
}

function FormSection({ icon: Icon, title, helper, children }) {
  return (
    <section className="rounded-2xl border border-gray-200/80 bg-white p-4 shadow-sm sm:p-5">
      <div className="mb-4 flex items-start gap-3">
        <span className="grid h-9 w-9 shrink-0 place-items-center rounded-xl bg-blue-50 text-blue-600 ring-1 ring-inset ring-blue-100" aria-hidden="true"><Icon className="h-[18px] w-[18px]" /></span>
        <div className="min-w-0">
          <h3 className="text-sm font-semibold text-gray-900">{title}</h3>
          <p className="mt-0.5 text-xs text-gray-500">{helper}</p>
        </div>
      </div>
      <div className="space-y-4">{children}</div>
    </section>
  );
}

/** Searchable hiring-manager picker (combobox + listbox) over the organization's active people. */
function ManagerPicker({ value, onChange, people, loading, error, describedBy }) {
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState("");
  const [active, setActive] = useState(0);
  const listRef = useRef(null);
  const selected = people.find((p) => String(p.id) === String(value)) || null;
  const q = query.trim().toLowerCase();
  const matches = (q ? people.filter((p) => p.name.toLowerCase().includes(q) || (p.sub || "").toLowerCase().includes(q)) : people).slice(0, 50);
  const choose = (p) => { onChange(p ? String(p.id) : ""); setOpen(false); setQuery(""); };
  useEffect(() => { setActive(0); }, [query]);
  useEffect(() => {
    if (!open || !listRef.current) return;
    listRef.current.querySelector(`[data-index="${active}"]`)?.scrollIntoView?.({ block: "nearest" });
  }, [active, open]);
  const onKeyDown = (e) => {
    if (e.key === "ArrowDown") { e.preventDefault(); setOpen(true); setActive((a) => Math.min(a + 1, Math.max(matches.length - 1, 0))); }
    else if (e.key === "ArrowUp") { e.preventDefault(); setActive((a) => Math.max(a - 1, 0)); }
    else if (e.key === "Enter" && open) { e.preventDefault(); if (matches[active]) choose(matches[active]); }
    else if (e.key === "Escape" && open) { e.preventDefault(); e.stopPropagation(); setOpen(false); setQuery(""); }
  };
  return (
    <div className="relative">
      <div className="relative">
        <span className="pointer-events-none absolute left-2.5 top-1/2 -translate-y-1/2">
          {selected && !open ? <Avatar name={selected.name} size="xs" className="ring-0" /> : <Search className="ml-0.5 h-4 w-4 text-gray-400" aria-hidden="true" />}
        </span>
        <input id="req-manager" role="combobox" aria-expanded={open} aria-controls="req-manager-list" aria-autocomplete="list" autoComplete="off"
          aria-activedescendant={open && matches[active] ? `req-manager-opt-${matches[active].id}` : undefined}
          aria-invalid={error ? true : undefined} aria-describedby={describedBy}
          value={open ? query : selected?.name || ""}
          placeholder={loading ? "Loading people…" : selected ? "" : "Search people by name"}
          onChange={(e) => { setQuery(e.target.value); setOpen(true); }}
          onFocus={() => setOpen(true)}
          onBlur={() => setTimeout(() => { setOpen(false); setQuery(""); }, 120)}
          onKeyDown={onKeyDown}
          className={`${inputCls(error)} pl-10 ${selected ? "pr-10" : ""}`} />
        {selected && (
          <button type="button" onClick={() => choose(null)} aria-label="Clear hiring manager"
            className="absolute right-2 top-1/2 -translate-y-1/2 rounded-lg p-1 text-gray-400 hover:bg-gray-100 hover:text-gray-600"><X className="h-4 w-4" /></button>
        )}
      </div>
      {open && (
        <ul id="req-manager-list" ref={listRef} role="listbox" aria-label="Hiring manager"
          className="absolute z-20 mt-1 max-h-64 w-full overflow-y-auto rounded-xl border border-gray-200 bg-white py-1 shadow-lg">
          {loading ? <li className="flex items-center gap-2 px-3 py-2.5 text-sm text-gray-500"><Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" />Loading people…</li>
            : matches.length === 0 ? <li className="px-3 py-2.5 text-sm text-gray-500">{people.length ? `No one matches “${query.trim()}”.` : "No active people were found."}</li>
            : matches.map((p, i) => (
              <li key={p.id} id={`req-manager-opt-${p.id}`} data-index={i} role="option" aria-selected={String(p.id) === String(value)}
                onMouseDown={(e) => { e.preventDefault(); choose(p); }} onMouseEnter={() => setActive(i)}
                className={`flex cursor-pointer items-center gap-3 px-3 py-2 ${i === active ? "bg-blue-50" : ""}`}>
                <Avatar name={p.name} size="sm" className="ring-0" />
                <span className="min-w-0 flex-1">
                  <span className="block truncate text-sm font-medium text-gray-900">{p.name}</span>
                  {p.sub && <span className="block truncate text-xs text-gray-500">{p.sub}</span>}
                </span>
                {String(p.id) === String(value) && <CheckCircle2 className="h-4 w-4 shrink-0 text-blue-600" aria-hidden="true" />}
              </li>
            ))}
        </ul>
      )}
    </div>
  );
}

/** The value of the "+ Create new department" choice in the Department dropdown (BUG-1). */
const CREATE_DEPARTMENT = "__create_department__";

function RequisitionFormPanel({ editItem, people, peopleLoading, departments, locations, currencies, defaultCurrency, onClose, onSubmit, onDepartmentCreated }) {
  const [creatingDept, setCreatingDept] = useState(false);
  const initial = useMemo(() => {
    const f = formFromRequisition(editItem);
    return editItem || f.currency || !defaultCurrency ? f : { ...f, currency: defaultCurrency };
  }, [editItem]); // eslint-disable-line react-hooks/exhaustive-deps
  const currencyCodes = useMemo(() => (currencies ? currencies.map((c) => c.code) : null), [currencies]);
  const today = localToday();
  const lists = { departments, currencies: currencyCodes, today, keptStartDate: editItem ? initial.target_start_date : "" };
  const [form, setForm] = useState(initial);
  const [errors, setErrors] = useState({});
  const [attempted, setAttempted] = useState(false);
  const [banner, setBanner] = useState(null);
  const [savingAs, setSavingAs] = useState(null); // "draft" | "submit" | "update" while a request is in flight
  const [shown, setShown] = useState(false);
  const panelRef = useRef(null);
  const filled = editItem?.filled || 0;
  const saving = savingAs != null;
  const dirty = useMemo(() => FORM_FIELDS.some((k) => String(form[k] ?? "") !== String(initial[k] ?? "")), [form, initial]);

  const ownTypes = useOwnEmploymentTypes();

  const set = (key) => (e) => {
    const value = e?.target ? e.target.value : e;
    const next = { ...form, [key]: value };
    setForm(next);
    if (attempted) setErrors(validateRequisition(next, filled, lists));
    else if (errors[key]) setErrors((er) => { const { [key]: _drop, ...rest } = er; return rest; });
  };

  const requestClose = useCallback(() => {
    if (saving) return;
    if (dirty && !window.confirm("Discard your unsaved changes to this requisition?")) return;
    onClose();
  }, [saving, dirty, onClose]);

  // focus in on open, back to the opener on close; lock the page scroll behind the panel
  useEffect(() => {
    const opener = document.activeElement;
    const prevOverflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    const raf = requestAnimationFrame(() => setShown(true));
    const t = setTimeout(() => document.getElementById("req-title")?.focus(), 60);
    return () => {
      cancelAnimationFrame(raf);
      clearTimeout(t);
      document.body.style.overflow = prevOverflow;
      if (opener && typeof opener.focus === "function" && document.contains(opener)) opener.focus();
    };
  }, []);

  // Esc closes (with a discard prompt); Tab stays inside the panel
  useEffect(() => {
    const onKey = (e) => {
      if (e.key === "Escape" && !e.defaultPrevented) { e.preventDefault(); requestClose(); return; }
      if (e.key !== "Tab" || !panelRef.current) return;
      const nodes = [...panelRef.current.querySelectorAll('a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])')]
        .filter((n) => n.offsetParent !== null || n === document.activeElement);
      if (!nodes.length) return;
      const first = nodes[0];
      const last = nodes[nodes.length - 1];
      if (!panelRef.current.contains(document.activeElement)) { e.preventDefault(); first.focus(); }
      else if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus(); }
      else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [requestClose]);

  const focusFirst = (errs) => {
    const key = FORM_FIELDS.find((k) => errs[k]);
    const el = key && document.getElementById(FIELD_IDS[key]);
    if (el) { el.focus(); el.scrollIntoView?.({ block: "center", behavior: "smooth" }); }
  };

  const save = async (mode) => {
    setBanner(null);
    setAttempted(true);
    const errs = validateRequisition(form, filled, lists);
    setErrors(errs);
    if (Object.keys(errs).length) {
      const n = Object.keys(errs).length;
      setBanner(`${n} field${n === 1 ? " needs" : "s need"} attention before this can be saved.`);
      focusFirst(errs);
      return;
    }
    setSavingAs(mode);
    try {
      await onSubmit(requisitionPayload(form, departments || []), mode === "submit");
    } catch (err) {
      const fieldErrs = serverFieldErrors(err);
      if (Object.keys(fieldErrs).length) {
        setErrors(fieldErrs);
        setBanner("The server did not accept some values. Check the highlighted fields.");
        focusFirst(fieldErrs);
      } else {
        setBanner(err?.message || "Failed to save requisition.");
      }
      setSavingAs(null);
    }
  };

  const checkOnBlur = (key) => () => {
    const message = validateRequisition(form, filled, lists)[key];
    setErrors((er) => {
      if (message) return { ...er, [key]: message };
      const { [key]: _drop, ...rest } = er;
      return rest;
    });
  };

  const describe = (key, hint) => (errors[key] ? `${FIELD_IDS[key]}-error` : hint ? `${FIELD_IDS[key]}-hint` : undefined);
  const aria = (key, hint) => ({ "aria-invalid": errors[key] ? true : undefined, "aria-describedby": describe(key, hint) });

  // live headcount budget = openings × per-year range
  const openingsN = Number(form.openings);
  const bMin = form.budget_min === "" ? null : Number(form.budget_min);
  const bMax = form.budget_max === "" ? null : Number(form.budget_max);
  const cur = currencyCodes && currencyCodes.includes(String(form.currency).toUpperCase()) ? String(form.currency).toUpperCase() : "";
  const amount = (n) => (cur ? money(n, cur) : Number(n).toLocaleString(undefined, { maximumFractionDigits: 2 }));
  const okNum = (n) => n != null && !Number.isNaN(n) && n >= 0;
  const haveOpenings = Number.isInteger(openingsN) && openingsN >= 1;
  const totalMin = haveOpenings && okNum(bMin) ? bMin * openingsN : null;
  const totalMax = haveOpenings && okNum(bMax) ? bMax * openingsN : null;
  const headcountText = totalMin != null && totalMax != null
    ? (totalMin === totalMax ? amount(totalMin) : `${amount(totalMin)} – ${amount(totalMax)}`)
    : totalMin != null ? `From ${amount(totalMin)}` : totalMax != null ? `Up to ${amount(totalMax)}` : null;

  const selectedManager = people.find((p) => String(p.id) === String(form.hiring_manager_id));
  const title = editItem ? "Edit requisition" : "New requisition";
  const spin = (mode) => (savingAs === mode ? Loader2 : undefined);

  return (
    <div className="fixed inset-0 z-50 flex justify-end">
      <div aria-hidden="true" onClick={requestClose}
        className={`absolute inset-0 bg-[#0A1128]/50 backdrop-blur-[2px] transition-opacity duration-300 ${shown ? "opacity-100" : "opacity-0"}`} />
      <div ref={panelRef} role="dialog" aria-modal="true" aria-labelledby="requisition-form-title" aria-describedby="requisition-form-subtitle"
        className={`relative flex h-full w-full flex-col bg-slate-50 shadow-2xl transition-transform duration-300 ease-out sm:max-w-[640px] sm:rounded-l-3xl sm:overflow-hidden ${shown ? "translate-x-0" : "translate-x-full"}`}>
        {/* sticky header */}
        <header className="relative shrink-0 overflow-hidden bg-gradient-to-r from-[#0A1128] via-[#0E1734] to-[#111A33] px-5 py-4 text-white sm:px-6 sm:py-5">
          <div aria-hidden="true" className="pointer-events-none absolute -right-16 -top-16 h-40 w-40 rounded-full bg-blue-500/15 blur-3xl" />
          <div className="relative flex items-start gap-3">
            <span className="hidden h-11 w-11 shrink-0 place-items-center rounded-2xl bg-white/10 ring-1 ring-white/15 sm:grid" aria-hidden="true">
              {editItem ? <Edit2 className="h-5 w-5 text-blue-300" /> : <Briefcase className="h-5 w-5 text-blue-300" />}
            </span>
            <div className="min-w-0 flex-1">
              <div className="flex flex-wrap items-center gap-2">
                <h2 id="requisition-form-title" className="text-lg font-semibold tracking-tight sm:text-xl">{title}</h2>
                {editItem && <span className="rounded-md bg-white/10 px-1.5 py-0.5 font-mono text-[11px] text-slate-200 ring-1 ring-white/15">{reqCode(editItem)}</span>}
                {editItem && <RequisitionStatus status={editItem.status} />}
              </div>
              <p id="requisition-form-subtitle" className="mt-1 text-sm text-slate-300">
                {editItem
                  ? (editItem.title ? `Changes to “${editItem.title}” apply as soon as you update.` : "Changes apply as soon as you update.")
                  : "Describe the position you need to fill. It opens for candidates once an organization admin approves it."}
              </p>
            </div>
            <button type="button" onClick={requestClose} aria-label="Close form" disabled={saving}
              className="-mr-1 rounded-xl p-2 text-slate-300 hover:bg-white/10 hover:text-white focus:outline-none focus-visible:ring-2 focus-visible:ring-white/40 disabled:opacity-40"><X className="h-5 w-5" /></button>
          </div>
        </header>

        {/* scrolling body */}
        <form noValidate onSubmit={(e) => e.preventDefault()} className="flex min-h-0 flex-1 flex-col">
          <div className="flex-1 space-y-4 overflow-y-auto px-4 py-5 sm:px-6">
            {banner && (
              <div role="alert" className="flex items-start gap-2 rounded-xl border border-rose-200 bg-rose-50 px-3.5 py-3 text-sm text-rose-700">
                <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
                <span className="flex-1">{banner}</span>
                <button type="button" onClick={() => setBanner(null)} aria-label="Dismiss message" className="-m-1 rounded-lg p-1 text-rose-400 hover:bg-rose-100"><X className="h-4 w-4" /></button>
              </div>
            )}

            <FormSection icon={Briefcase} title="Role" helper="What the position is, who it reports into and how many people you need.">
              <Field id="req-title" label="Title" required error={errors.title} counter={<Counter value={form.title} max={LIMITS.title} />}>
                <StructureInput kind="position" id="req-title" value={form.title} onChange={set("title")} onBlur={checkOnBlur("title")} maxLength={LIMITS.title + 50}
                  invalid={!!errors.title} {...aria("title")} className={inputCls(errors.title)} />
              </Field>
              <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
                <Field id="req-department" label="Department" required error={errors.department}
                  hint={departments === null ? "Loading the organization's departments…"
                    : departments.length ? "One of the organization's active departments, or create a new one."
                    : "No active departments yet. Choose “+ Create new department”."}>
                  <select id="req-department" value={form.department} onBlur={checkOnBlur("department")}
                    onChange={(e) => { if (e.target.value === CREATE_DEPARTMENT) setCreatingDept(true); else set("department")(e); }}
                    disabled={departments === null} {...aria("department", true)} className={inputCls(errors.department)}>
                    <option value="">Choose a department</option>
                    {form.department && departments && !findDepartment(departments, form.department) && (
                      <option value={form.department} disabled>{form.department} (not in the department list)</option>
                    )}
                    {(departments || []).map((d) => <option key={d.id} value={d.name}>{d.name}</option>)}
                    {departments !== null && <option value={CREATE_DEPARTMENT}>+ Create new department</option>}
                  </select>
                </Field>
                <Field id="req-type" label="Employment type" error={errors.employment_type}>
                  {ownTypes.length > 0 ? (
                    // the organisation's own employment types (Company Profile); the fixed one follows the choice
                    <select id="req-type" value={form.employment_type_key || onlyTypeFor(ownTypes, form.employment_type)} {...aria("employment_type")} className={inputCls(errors.employment_type)}
                      onChange={(e) => setForm((f) => ({ ...f, employment_type_key: e.target.value, employment_type: findType(ownTypes, e.target.value)?.basis || "" }))}>
                      <option value="">{form.employment_type && !form.employment_type_key ? `${humanize(form.employment_type)} (choose your employment type)` : "Not set"}</option>
                      {typeChoices(ownTypes, form.employment_type_key).map((t) => <option key={t.value} value={t.value}>{t.label}</option>)}
                    </select>
                  ) : (
                    <select id="req-type" value={form.employment_type} onChange={set("employment_type")} {...aria("employment_type")} className={inputCls(errors.employment_type)}>
                      <option value="">Not set</option>
                      {EMPLOYMENT_TYPES.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
                    </select>
                  )}
                </Field>
                <Field id="req-priority" label="Priority" error={errors.priority}>
                  <select id="req-priority" value={form.priority} onChange={set("priority")} {...aria("priority")} className={inputCls(errors.priority)}>
                    <option value="low">Low</option>
                    <option value="medium">Medium</option>
                    <option value="high">High</option>
                    <option value="urgent">Urgent</option>
                  </select>
                </Field>
                <Field id="req-openings" label={`Openings${filled ? ` (${filled} filled)` : ""}`} required error={errors.openings}
                  hint={filled ? `Cannot go below the ${filled} already filled.` : undefined}>
                  <input id="req-openings" type="number" inputMode="numeric" min={Math.max(1, filled)} max={LIMITS.openings} step="1" value={form.openings}
                    onChange={set("openings")} {...aria("openings", filled)} className={inputCls(errors.openings)} />
                </Field>
              </div>
            </FormSection>

            <FormSection icon={MapPin} title="Location & timing" helper="Where the hire will work and when you would like them to start.">
              <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
                <Field id="req-location" label="Location" error={errors.location}
                  hint={locations.length ? "Pick a location already in use or type a new one." : undefined}>
                  <SuggestInput id="req-location" value={form.location} onChange={set("location")} onBlur={checkOnBlur("location")}
                    suggestions={locations} placeholder="e.g. Bengaluru, India" {...aria("location", locations.length)}
                    className={inputCls(errors.location)} />
                </Field>
                <Field id="req-start" label="Target start date" error={errors.target_start_date}>
                  <input id="req-start" type="date" value={form.target_start_date} onChange={set("target_start_date")}
                    onBlur={checkOnBlur("target_start_date")}
                    min={lists.keptStartDate && lists.keptStartDate < today ? lists.keptStartDate : today}
                    {...aria("target_start_date")} className={inputCls(errors.target_start_date)} />
                </Field>
              </div>
            </FormSection>

            <FormSection icon={UserRound} title="Hiring team" helper="The person who owns this hire and signs off on candidates.">
              <Field id="req-manager" label="Hiring manager" error={errors.hiring_manager_id}
                hint={selectedManager ? undefined : "Optional. Search the organization's active people."}>
                <ManagerPicker value={form.hiring_manager_id} onChange={set("hiring_manager_id")} people={people} loading={peopleLoading}
                  error={errors.hiring_manager_id} describedBy={describe("hiring_manager_id", !selectedManager)} />
              </Field>
              {selectedManager && (
                <div className="flex items-center gap-3 rounded-xl border border-blue-100 bg-blue-50/60 px-3 py-2.5">
                  <Avatar name={selectedManager.name} size="md" className="ring-0" />
                  <div className="min-w-0 flex-1">
                    <p className="truncate text-sm font-medium text-gray-900">{selectedManager.name}</p>
                    <p className="truncate text-xs text-gray-500">{selectedManager.sub || "Hiring manager"}</p>
                  </div>
                  <StatusPill tone="blue" icon={UserCheck}>Hiring manager</StatusPill>
                </div>
              )}
            </FormSection>

            <FormSection icon={Wallet} title="Budget" helper="Yearly pay range per hire. Leave blank if the budget is not set yet.">
              <div className="grid grid-cols-2 gap-4 sm:grid-cols-[1fr_1fr_120px]">
                <Field id="req-budget-min" label="Budget from (per year)" error={errors.budget_min}>
                  <input id="req-budget-min" type="number" inputMode="numeric" min="1" step="1" value={form.budget_min} onChange={set("budget_min")}
                    onKeyDown={blockKeys(WHOLE_NUMBER_BLOCKED)} onPaste={pasteOnly(WHOLE_NUMBER_PASTE)} onBlur={checkOnBlur("budget_min")}
                    placeholder="e.g. 600000" {...aria("budget_min")} className={inputCls(errors.budget_min)} />
                </Field>
                <Field id="req-budget-max" label="Budget to (per year)" error={errors.budget_max}>
                  <input id="req-budget-max" type="number" inputMode="numeric" min="1" step="1" value={form.budget_max} onChange={set("budget_max")}
                    onKeyDown={blockKeys(WHOLE_NUMBER_BLOCKED)} onPaste={pasteOnly(WHOLE_NUMBER_PASTE)} onBlur={checkOnBlur("budget_max")}
                    placeholder="e.g. 900000" {...aria("budget_max")} className={inputCls(errors.budget_max)} />
                </Field>
                <Field id="req-currency" label="Currency" error={errors.currency} required={form.budget_min !== "" || form.budget_max !== ""} className="col-span-2 sm:col-span-1">
                  <select id="req-currency" value={form.currency} onChange={set("currency")} onBlur={checkOnBlur("currency")}
                    disabled={currencies === null} {...aria("currency")} className={inputCls(errors.currency)}>
                    <option value="">{currencies === null ? "Loading…" : "Choose"}</option>
                    {form.currency && currencyCodes && !currencyCodes.includes(String(form.currency).toUpperCase()) && (
                      <option value={form.currency} disabled>{form.currency} (not a currency)</option>
                    )}
                    {(currencies || []).map((c) => <option key={c.code} value={c.code}>{c.code} · {c.name}</option>)}
                  </select>
                </Field>
              </div>
              <div className="flex items-center justify-between gap-3 rounded-xl bg-slate-50 px-3.5 py-3 ring-1 ring-inset ring-gray-200" aria-live="polite">
                <div className="min-w-0">
                  <p className="text-xs font-medium uppercase tracking-wide text-gray-500">Headcount budget</p>
                  <p className="text-xs text-gray-500">{haveOpenings ? `${openingsN} opening${openingsN === 1 ? "" : "s"} × yearly range` : "Openings × yearly range"}</p>
                </div>
                <p className={`text-right text-sm font-semibold tabular-nums ${headcountText ? "text-gray-900" : "text-gray-400"}`}>
                  {headcountText ? <>{headcountText}{!cur && <span className="block text-xs font-normal text-amber-600">Add a currency</span>}</> : "Enter a range to see the total"}
                </p>
              </div>
            </FormSection>

            <FormSection icon={FileText} title="Description" helper="Shown to candidates on the posting. Be specific about the work and what success looks like.">
              <Field id="req-description" label="Description" error={errors.description} counter={<Counter value={form.description} max={LIMITS.description} />}>
                <textarea id="req-description" value={form.description} onChange={set("description")} rows={6}
                  {...aria("description")} className={`${inputCls(errors.description)} resize-y leading-relaxed`} />
              </Field>
              <Field id="req-requirements" label="Requirements" error={errors.requirements} counter={<Counter value={form.requirements} max={LIMITS.requirements} />}>
                <textarea id="req-requirements" value={form.requirements} onChange={set("requirements")} rows={5}
                  {...aria("requirements")} className={`${inputCls(errors.requirements)} resize-y leading-relaxed`} />
              </Field>
            </FormSection>
          </div>

          {/* sticky footer */}
          <footer className="shrink-0 border-t border-gray-200 bg-white/95 px-4 py-3 backdrop-blur sm:px-6 sm:py-4">
            <div className="flex flex-col-reverse gap-3 sm:flex-row sm:items-center sm:justify-between">
              <p className="text-xs text-gray-500">
                {dirty ? <span className="inline-flex items-center gap-1.5 font-medium text-amber-700"><span className="h-1.5 w-1.5 rounded-full bg-amber-500" aria-hidden="true" />Unsaved changes</span>
                  : <><span className="text-rose-500" aria-hidden="true">*</span> Required fields</>}
              </p>
              <div className="flex flex-wrap justify-end gap-2">
                <SecondaryButton onClick={requestClose} disabled={saving}>Cancel</SecondaryButton>
                {editItem ? (
                  <PrimaryButton disabled={saving} onClick={() => save("update")} icon={spin("update")} className={savingAs === "update" ? "[&>svg]:animate-spin" : ""}>Update</PrimaryButton>
                ) : (
                  <>
                    <SecondaryButton disabled={saving} onClick={() => save("draft")} icon={spin("draft")} className={savingAs === "draft" ? "[&>svg]:animate-spin" : ""}>Save as draft</SecondaryButton>
                    <PrimaryButton disabled={saving} onClick={() => save("submit")} icon={spin("submit")} className={savingAs === "submit" ? "[&>svg]:animate-spin" : ""}>Submit for approval</PrimaryButton>
                  </>
                )}
              </div>
            </div>
          </footer>
        </form>
      </div>
      {creatingDept && (
        <NewDepartmentDialog departments={departments}
          onClose={() => { setCreatingDept(false); setTimeout(() => document.getElementById("req-department")?.focus(), 0); }}
          onUseExisting={(d) => { setCreatingDept(false); set("department")(d.name); setTimeout(() => document.getElementById("req-department")?.focus(), 0); }}
          onCreated={(d) => {
            onDepartmentCreated?.(d);
            setCreatingDept(false);
            // the parent's list gains the new department in the same render, so the rule check sees it
            const next = { ...form, department: d.name };
            setForm(next);
            setErrors((er) => { const { department: _d, ...rest } = er; return attempted ? validateRequisition(next, filled, { ...lists, departments: [...(departments || []), d] }) : rest; });
            setTimeout(() => document.getElementById("req-department")?.focus(), 0);
          }} />
      )}
    </div>
  );
}

/** How long a success message stays before it closes itself (BUG-4). */
export const NOTICE_MS = 5000;

export default function JobRequisitions() {
  const insights = useInsights("requisitions");
  const ins = insights.data;
  const [requisitions, setRequisitions] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);

  const [search, setSearch] = useState("");
  // BUG-61: the dashboard's "Open Requisitions" card opens this page with ?status=open
  const [searchParams] = useSearchParams();
  const navigate = useNavigate();
  const [statusFilter, setStatusFilter] = useState(() => {
    const wanted = searchParams.get("status") || "";
    return STATUS_TABS.some((t) => t.value === wanted) ? wanted : "";
  });
  const [deptFilter, setDeptFilter] = useState(() => searchParams.get("department") || "");   // ?department= from the dashboard chart
  const [locFilter, setLocFilter] = useState("");
  const [managerFilter, setManagerFilter] = useState("");
  const [priorityFilter, setPriorityFilter] = useState("");
  // BUG-7: a summary card that is not a plain status ("Positions to Fill", "Filled This Month") narrows the list this way
  const [cardFilter, setCardFilter] = useState("");
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(10);
  const [selected, setSelected] = useState(() => new Set());
  // Selection mode: checkboxes stay hidden until "Select" is pressed; Cancel clears the selection and hides them again
  const [selectMode, setSelectMode] = useState(false);
  const cancelSelect = () => { setSelected(new Set()); setSelectMode(false); };
  // ?open=<id> (a notification's link, BUG-6) opens that requisition's details
  const [detailId, setDetailId] = useState(() => (Number(searchParams.get("open")) || null));
  // HR Admin BUG-11: Add Candidate's "Go to approve" opens this page with ?approve=<id>: that requisition is brought into
  // view and highlighted, and its ⋯ menu (where Approve is) pulses for a few seconds.
  const [spotlightId, setSpotlightId] = useState(() => searchParams.get("approve") || null);

  const [showModal, setShowModal] = useState(false);
  const [editItem, setEditItem] = useState(null);
  const [people, setPeople] = useState([]);
  const [peopleLoading, setPeopleLoading] = useState(false);
  const [orgDepartments, setOrgDepartments] = useState(null);         // [{ id, name }] once loaded
  const [regions, setRegions] = useState(null);
  const loadPeople = () => {
    if (people.length || peopleLoading) return;
    setPeopleLoading(true);
    getEmployees({ per_page: 200, include_all_roles: true, status: "active", selectable: true })
      .then((d) => setPeople((Array.isArray(d) ? d : d?.items || []).map((e) => ({ id: e.id, name: personName(e),
        sub: [e.job_title || e.jobTitle, e.department?.name || e.department_name || e.departmentName].filter(Boolean).join(" · ") }))
        .filter((p) => p.name).sort((a, b) => a.name.localeCompare(b.name))))
      .catch(() => setPeople([]))
      .finally(() => setPeopleLoading(false));
  };
  // The organization's real departments, as suggestions (loaded lazily so the page works where hrService lacks the call).
  const loadDepartments = () => {
    if (orgDepartments && orgDepartments.length) return;
    import("../../../service/hrService")
      .then((m) => {
        if (typeof m.getRegions === "function" && !regions) {
          m.getRegions().then((r) => setRegions(r?.data ?? r)).catch(() => setRegions({ currencies: [] }));
        }
        return typeof m.getDepartments === "function" ? m.getDepartments() : null;
      })
      .then((res) => {
        const raw = res?.data?.data ?? res?.data?.items ?? res?.data ?? res ?? [];
        const list = (Array.isArray(raw) ? raw : raw?.items || [])
          .filter((d) => d && typeof d === "object" && d.id && d.is_active !== false && d.status !== "inactive")
          .map((d) => ({ id: d.id, name: d.name || d.department_name || d.title, code: d.code || "" }))
          .filter((d) => d.name)
          .sort((a, b) => a.name.localeCompare(b.name));
        setOrgDepartments(list);
      })
      .catch(() => setOrgDepartments([]));
  };
  // the Department filter lists every department from the start (BUG-7), not only once the form has been opened
  useEffect(() => { loadDepartments(); }, []); // eslint-disable-line react-hooks/exhaustive-deps
  const [actionError, setActionError] = useState(null);
  // BUG-5: an action's error closes itself after a while (× closes it at once); a new error restarts the timer
  useEffect(() => {
    if (!actionError) return undefined;
    const t = setTimeout(() => setActionError(null), ACTION_ERROR_MS);
    return () => clearTimeout(t);
  }, [actionError]);
  // BUG-4: a success message closes itself after 5 s (the × still closes it at once); a new message restarts the timer
  const [flash, setFlash] = useState(null);                            // { text, id }
  const notice = flash?.text || null;
  // next: { label, onClick }: the step that usually follows, offered as a button (Enhancement: highlight the next step)
  const setNotice = useCallback((text, next = null) => setFlash(text ? { text, next, id: Date.now() + Math.random() } : null), []);
  // Every message closes itself after NOTICE_MS (BUG-4); the timer waits while the pointer or focus is on it,
  // so a "Next:" button can always be reached.
  const [noticeHeld, setNoticeHeld] = useState(false);
  useEffect(() => {
    if (!flash || noticeHeld) return undefined;
    const t = setTimeout(() => setFlash((f) => (f && f.id === flash.id ? null : f)), NOTICE_MS);
    return () => clearTimeout(t);
  }, [flash, noticeHeld]);
  const [busyId, setBusyId] = useState(null);
  const [busyAction, setBusyAction] = useState(null);
  const [authorizationFor, setAuthorizationFor] = useState(null);
  const [careersFor, setCareersFor] = useState(null);
  const [authorizationData, setAuthorizationData] = useState(null);
  const [authorizationBusy, setAuthorizationBusy] = useState(false);
  const [authorizationError, setAuthorizationError] = useState("");

  const load = useCallback(() => {
    setLoading(true);
    setError(null);
    fetchAllPages(getRequisitions).then((reqs) => {
      const list = Array.isArray(reqs) ? reqs : reqs?.items || reqs?.data || [];
      setRequisitions(list);
    }).catch((err) => {
      console.error("Requisitions load error:", err);
      setError(err.message || "Failed to load requisitions data.");
    }).finally(() => setLoading(false));
  }, []);

  useEffect(() => { load(); }, [load]);
  const refresh = () => { load(); insights.reload(); };

  const managerNames = useMemo(() => Object.fromEntries((ins?.hiring_managers || []).map((m) => [String(m.id), m.name])), [ins]);
  // BUG-7: every active department of the organization, not only those that already have requisitions
  const depts = useMemo(() => {
    const names = new Map();
    [...(orgDepartments || []).map((d) => d.name), ...(ins?.departments || []), ...requisitions.map((r) => r.department), deptFilter]
      .forEach((n) => { const v = String(n || "").trim(); if (v && !names.has(v.toLowerCase())) names.set(v.toLowerCase(), v); });
    return [...names.values()].sort((a, b) => a.localeCompare(b, undefined, { sensitivity: "base" }));
  }, [orgDepartments, ins, requisitions, deptFilter]);
  useEffect(() => {                                              // ?department=management → the department's own spelling
    const match = deptFilter && depts.find((n) => n.toLowerCase() === deptFilter.trim().toLowerCase());
    if (match && match !== deptFilter) setDeptFilter(match);
  }, [depts, deptFilter]);
  const locs = ins?.locations?.length ? ins.locations : [...new Set(requisitions.map((r) => r.location).filter(Boolean))].sort();
  const managers = (ins?.hiring_managers || []).map((m) => ({ value: String(m.id), label: m.name }));
  const counts = ins?.status_counts;
  // Filter options come from the data: statuses the organization actually has, priorities present on loaded requisitions.
  const statusOptions = [...new Set([...Object.keys(counts || {}).filter((k) => k !== "all" && counts[k] > 0), ...requisitions.map((r) => r.status)].filter(Boolean))]
    .map((v) => ({ value: v, label: STATUS[v]?.label || humanize(v) }));
  const priorityOptions = [...new Set(requisitions.map((r) => r.priority || "medium"))]
    .sort((a, b) => Object.keys(PRIORITY).indexOf(a) - Object.keys(PRIORITY).indexOf(b))
    .map((v) => ({ value: v, label: PRIORITY[v]?.label || humanize(v) }));

  // memoised: the list is filtered once per change, and the spotlight effect below no longer restarts on every render
  const filledThisMonth = useMemo(() => new Set(ins?.filled_this_month_ids || []), [ins]);
  const filteredReqs = useMemo(() => {
    const q = search.trim().toLowerCase();
    const dept = deptFilter.trim().toLowerCase();
    return requisitions.filter((r) => {
      if (q && !r.title?.toLowerCase().includes(q) && !r.department?.toLowerCase().includes(q) && !reqCode(r).toLowerCase().includes(q)) return false;
      if (statusFilter && r.status !== statusFilter) return false;
      if (cardFilter === "to_fill" && !(r.status === "open" && (r.openings || 0) > (r.filled || 0))) return false;
      if (cardFilter === "filled_month" && !filledThisMonth.has(r.id)) return false;
      if (dept && String(r.department || "").trim().toLowerCase() !== dept) return false;
      if (locFilter && r.location !== locFilter) return false;
      if (managerFilter && String(r.hiring_manager_id ?? "") !== managerFilter) return false;
      if (priorityFilter && (r.priority || "medium") !== priorityFilter) return false;
      return true;
    });
  }, [requisitions, search, statusFilter, deptFilter, locFilter, managerFilter, priorityFilter, cardFilter, filledThisMonth]);

  const totalPages = Math.max(1, Math.ceil(filteredReqs.length / pageSize));
  const safePage = Math.min(page, totalPages);
  const paged = filteredReqs.slice((safePage - 1) * pageSize, safePage * pageSize);
  useEffect(() => {
    if (!spotlightId) return undefined;
    const at = filteredReqs.findIndex((r) => String(r.id) === String(spotlightId));
    if (at < 0) return undefined;
    const wantedPage = Math.floor(at / pageSize) + 1;
    if (wantedPage !== safePage) { setPage(wantedPage); return undefined; }
    const show = setTimeout(() => document.querySelector(`[data-req-row="${spotlightId}"]`)?.scrollIntoView?.({ block: "center", behavior: "smooth" }), 60);
    const done = setTimeout(() => setSpotlightId(null), 8000);
    return () => { clearTimeout(show); clearTimeout(done); };
  }, [spotlightId, filteredReqs, pageSize, safePage]);
  const [fetched, setFetched] = useState(null);                  // a requisition the loaded list does not have (yet)
  const [approvalFor, setApprovalFor] = useState(null);          // { id, at }: whose approval to show, and when it was asked
  const detail = requisitions.find((r) => r.id === detailId) || (fetched?.id === detailId ? fetched : null);
  // BUG-34: opens the requisition's approval record, or says why it cannot be shown
  const openApproval = async (id) => {
    setActionError(null);
    try {
      const { getRequisitionById } = await import("../../../service/hrService");
      const res = await getRequisitionById(id);
      const r = res?.data?.id ? res.data : res;
      if (!r?.id) throw Object.assign(new Error("not found"), { status: 404 });
      setFetched(r);
      setRequisitions((list) => list.map((x) => (x.id === r.id ? { ...x, ...r } : x)));
      setApprovalFor({ id: r.id, at: Date.now() });
      setDetailId(r.id);
    } catch (err) {
      setActionError(err?.status === 404 ? "No approval exists for this requisition. It may have been deleted."
        : err?.status === 403 ? "You don't have access to this requisition's approval. Ask an organization admin."
        : "The approval status could not be opened. Please try again.");
      window.scrollTo?.({ top: 0, behavior: "smooth" });
    }
  };
  const f = (setter) => (v) => { setter(v); setCardFilter(""); setPage(1); };
  // BUG-7: each summary card opens its records; clicking the active card again shows everything
  const SUMMARY_CARDS = [
    { key: "open", label: "Open Requisitions", icon: Briefcase, tone: "blue", status: "open", card: "" },
    { key: "pending_approval", label: "Pending Approval", icon: FileClock, tone: "amber", status: "pending", card: "" },
    { key: "positions_to_fill", label: "Positions to Fill", icon: Users, tone: "violet", status: "open", card: "to_fill" },
    { key: "filled_this_month", label: "Filled This Month", icon: UserCheck, tone: "green", status: "", card: "filled_month" },
    { key: "on_hold", label: "On Hold", icon: PauseCircle, tone: "pink", status: "on_hold", card: "" },
  ];
  const cardActive = (c) => statusFilter === c.status && cardFilter === c.card;
  const openCard = (c) => {
    const off = cardActive(c);
    setStatusFilter(off ? "" : c.status);
    setCardFilter(off ? "" : c.card);
    setPage(1);
    if (!off) requestAnimationFrame(() => document.getElementById("requisition-list")?.scrollIntoView?.({ behavior: "smooth", block: "start" }));
  };

  const openCreate = () => { setEditItem(null); loadPeople(); loadDepartments(); setShowModal(true); };
  const openEdit = (r) => { setEditItem(r); loadPeople(); loadDepartments(); setShowModal(true); };

  // Suggestions for the form: only values the organization really has (departments, requisitions, insights).
  const uniqSorted = (xs) => [...new Map(xs.filter(Boolean).map((x) => [String(x).trim().toLowerCase(), String(x).trim()])).values()]
    .filter(Boolean).sort((a, b) => a.localeCompare(b));
  const currencyChoices = regions ? (regions.currencies || []) : null;
  // only suggestions that would pass the location rule themselves (old junk values are not offered)
  const locSuggestions = useMemo(() => uniqSorted([...(ins?.locations || []), ...requisitions.map((r) => r.location)])
    .filter((l) => !ruleProblem("location", l)), [ins, requisitions]);
  // The current hiring manager stays pickable even when they are not in the active-people list.
  const formPeople = useMemo(() => {
    const id = editItem?.hiring_manager_id;
    if (!id || people.some((p) => String(p.id) === String(id))) return people;
    const name = editItem.hiring_manager_name || managerNames[String(id)];
    return name ? [{ id, name, sub: "" }, ...people] : people;
  }, [people, editItem, managerNames]);

  // submitForApproval: create as "pending" (admins are emailed) instead of a draft.
  // The panel validates and builds the payload; errors are rethrown so it can show them beside the fields.
  const handleSave = async (payload, submitForApproval = false) => {
    if (editItem) {
      await updateRequisition(editItem.id, payload);
      setNotice("Requisition updated.");
    } else {
      const created = await createRequisition({ ...payload, status: submitForApproval ? "pending" : "draft" });
      const createdId = created?.id ?? created?.data?.id;
      setNotice(submitForApproval ? "Requisition submitted. Organization admins were emailed for approval." : "Requisition saved as a draft.",
        createdId ? { label: submitForApproval ? "View approval status" : "Review and submit", onClick: () => (submitForApproval ? openApproval(createdId) : setDetailId(createdId)) } : null);
    }
    setShowModal(false);
    refresh();
  };

  const act = async (r, fn, ok, confirmText, label, next = null) => {
    if (confirmText && !window.confirm(confirmText)) return;
    setBusyId(r.id);
    setBusyAction(label || null);
    setActionError(null);
    try {
      await fn(r.id);
      setNotice(ok, next);
      if (fn === deleteRequisition && detailId === r.id) setDetailId(null);
      refresh();
    } catch (err) {
      setActionError(err.message || "The action failed.");
    } finally {
      setBusyId(null);
      setBusyAction(null);
    }
  };

  const actionsFor = (r) => ({
    submit: (label) => act(r, submitRequisition, "Submitted for approval. Admins were emailed.", undefined, label,
      { label: "View approval status", onClick: () => openApproval(r.id) }),
    approve: (label) => act(r, approveRequisition, "Requisition approved and open for candidates.", undefined, label,
      { label: "View on Careers Page", onClick: () => setCareersFor({ ...r, status: "open" }) }),
    reject: (label) => {
      const reason = typeof window !== "undefined" ? window.prompt(`Why is "${r.title}" not approved? The reason is sent to the person who raised it.`) : null;
      if (reason === null) return;
      if (!reason.trim()) { setActionError("Give a reason to reject the requisition."); return; }
      act(r, (id) => rejectRequisition(id, reason.trim()), "Requisition rejected. The reason was sent to the person who raised it.", undefined, label);
    },
    hold: (label) => act(r, holdRequisition, "Requisition put on hold.", undefined, label),
    resume: (label) => act(r, resumeRequisition, "Requisition reopened.", undefined, label),
    close: (label) => act(r, closeRequisition, "Requisition closed.", "Close this requisition? It will stop accepting candidates.", label),
    remove: (label) => act(r, deleteRequisition, "Requisition deleted.", "Delete this requisition permanently?", label),
  });

  // The ONE list of requisition actions: the row's "..." menu and the detail panel's Quick Actions both render it, so they
  // always offer the same actions, with the same names, in the same order, under the same permission rules.
  const menuItems = (r) => {
    if (!canChangeRecruitment()) return [];                 // a manager reads requisitions; the actions are HR's
    const can = allowed(r);
    const a = actionsFor(r);
    return [
      { label: "Authorization", title: "View the hiring authorization record", icon: ShieldCheck, onClick: () => showAuthorization(r) },
      can.edit && { label: "Edit", title: "Edit this requisition", icon: Edit2, onClick: () => openEdit(r) },
      can.careers && { label: "Careers page", title: "Publish this job on your careers page and get links to share it on LinkedIn", icon: Globe, onClick: () => setCareersFor(r) },
      can.submit && { label: "Submit", title: "Submit for approval", icon: Send, onClick: () => a.submit("Submit"), busy: busyAction === "Submit" },
      can.approve && { label: "Approve", title: "Approve and open for candidates", icon: CheckCircle2, onClick: () => a.approve("Approve"), primary: r.can_approve !== false,
        busy: busyAction === "Approve",
        // BUG-5: the server says who may approve (not the person who raised it, while someone else can): disabled with the reason
        blocked: r.can_approve === false ? (r.approve_blocked_reason || "You cannot approve this requisition.") : null,
        blockedShort: r.can_approve === false && r.approve_blocked_reason?.startsWith("You raised") ? "You raised it: another admin approves" : null },
      can.reject && { label: "Reject", title: "Reject this requisition", icon: ThumbsDown, onClick: () => a.reject("Reject"), danger: true, busy: busyAction === "Reject" },
      can.hold && { label: "Hold", title: "Put this requisition on hold", icon: Pause, onClick: () => a.hold("Hold"), busy: busyAction === "Hold" },
      can.resume && { label: "Resume", title: "Reopen this requisition", icon: Play, onClick: () => a.resume("Resume"), busy: busyAction === "Resume" },
      can.close && { label: "Close", title: "Close this requisition", icon: XCircle, onClick: () => a.close("Close"), busy: busyAction === "Close" },
      can.remove && { label: "Delete", title: "Delete this requisition permanently", icon: Trash2, onClick: () => a.remove("Delete"), danger: true, busy: busyAction === "Delete" },
    ].filter(Boolean);
  };

  const showAuthorization = async (requisition) => {
    setAuthorizationFor(requisition);
    setAuthorizationData(null);
    setAuthorizationError("");
    setAuthorizationBusy(true);
    try {
      setAuthorizationData(await getRequisitionAuthorization(requisition.id));
    } catch (e) {
      setAuthorizationError(e?.message || "Authorization record could not be loaded.");
    } finally {
      setAuthorizationBusy(false);
    }
  };

  // Exports the ticked rows when any are selected, otherwise everything matching the current filters.
  const exportCsv = () => {
    const source = selected.size ? filteredReqs.filter((r) => selected.has(r.id)) : filteredReqs;
    const headers = ["Requisition ID", "Title", "Department", "Hiring Manager", "Location", "Status", "Priority", "Openings", "Filled", "Candidates", "Created"];
    const rows = source.map((r) => [reqCode(r), r.title, r.department, managerNames[String(r.hiring_manager_id)] || "", r.location, r.status, r.priority, r.openings, r.filled || 0, r.candidate_count || 0, formatDate(r.created_at)]);
    const csv = [headers.join(","), ...rows.map((row) => row.map((c) => `"${String(c ?? "").replace(/"/g, '""')}"`).join(","))].join("\n");
    const blob = new Blob([csv], { type: "text/csv" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a"); a.href = url; a.download = "requisitions.csv"; a.click();
    URL.revokeObjectURL(url);
  };

  const pageIds = paged.map((r) => r.id);
  const allOnPage = pageIds.length > 0 && pageIds.every((id) => selected.has(id));
  const togglePage = () => setSelected((s) => {
    const n = new Set(s);
    pageIds.forEach((id) => (allOnPage ? n.delete(id) : n.add(id)));
    return n;
  });
  const toggleOne = (id) => setSelected((s) => { const n = new Set(s); n.has(id) ? n.delete(id) : n.add(id); return n; });

  const layoutProps = {
    title: "Job Requisitions",
    subtitle: "Create, approve, publish, and track hiring requests across the organization.",
  };

  if (loading && requisitions.length === 0) return <RecruitmentLayout {...layoutProps}><div className="p-6 text-gray-400">Loading...</div></RecruitmentLayout>;
  if (error && requisitions.length === 0) return (
    <RecruitmentLayout {...layoutProps}>
      <div className="p-6 text-center">
        <div className="inline-flex items-center gap-2 rounded-lg bg-red-50 px-4 py-3 text-red-600"><AlertCircle className="h-5 w-5" />{error}</div>
        <div className="mt-4"><PrimaryButton onClick={load}>Try Again</PrimaryButton></div>
      </div>
    </RecruitmentLayout>
  );

  const kpis = ins?.kpis || {};
  // Seven columns that fit the card without sideways scrolling: related facts share a cell (ID / priority / type under the
  // title, location under the department, candidates under the openings, age under the status). With the detail panel
  // open the hiring manager column steps aside (the panel shows it); on small screens the secondary columns fold into the
  // title cell.
  const compact = Boolean(detail);
  const columns = [
    selectMode && { label: <input type="checkbox" aria-label="Select all requisitions on this page" checked={allOnPage} onChange={togglePage} className="h-4 w-4 rounded border-gray-300" />, className: "w-10" },
    { label: "Requisition" },
    { label: "Department", className: "hidden md:table-cell" },
    { label: "Hiring Manager", className: compact ? "hidden" : "hidden xl:table-cell" },
    { label: "Pipeline", className: "hidden sm:table-cell" },
    { label: "Status" },
    { label: <span className="sr-only">Actions</span>, className: "w-12 text-right" },
  ].filter(Boolean);

  return (
    <RecruitmentLayout {...layoutProps}
      actions={<>
        <SecondaryButton icon={Download} onClick={exportCsv}>Export CSV</SecondaryButton>
        {canChangeRecruitment() && <PrimaryButton icon={Plus} onClick={openCreate}>New Requisition</PrimaryButton>}
      </>}>
      <div className="space-y-6">
        {actionError && (
          <div role="alert" className="flex items-center gap-2 break-words rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-700">
            <AlertCircle className="h-4 w-4 shrink-0" /> {actionError}
            <button onClick={() => setActionError(null)} aria-label="Dismiss error" className="ml-auto shrink-0 -m-1 p-1.5"><X className="h-4 w-4" /></button>
          </div>
        )}
        {notice && <NextStepNotice key={flash.id} text={notice} next={flash.next} onHold={setNoticeHeld}
          onDismiss={() => { setNoticeHeld(false); setNotice(null); }} />}

        <KpiGrid cols={5}>
          {SUMMARY_CARDS.map((c) => (
            <button key={c.key} type="button" aria-pressed={cardActive(c)} onClick={() => openCard(c)}
              title={cardActive(c) ? "Show all requisitions" : `Show ${c.label.toLowerCase()}`}
              className={`cursor-pointer rounded-2xl text-left transition hover:-translate-y-0.5 hover:shadow-md focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-500 ${
                cardActive(c) ? "ring-2 ring-blue-400" : ""}`}>
              <KpiCard label={c.label} icon={c.icon} tone={c.tone} kpi={kpis[c.key]} loading={insights.loading} />
            </button>
          ))}
        </KpiGrid>
        {cardFilter && (
          <p className="text-xs text-gray-500">
            Showing {cardFilter === "to_fill" ? "open requisitions with positions still to fill" : "requisitions with a hire this month"}.{" "}
            <button type="button" onClick={() => { setCardFilter(""); setStatusFilter(""); setPage(1); }} className="font-semibold text-blue-700 hover:underline">Show all</button>
          </p>
        )}
        {insights.error && <p className="text-xs text-gray-400">Summary figures are unavailable right now: {insights.error}</p>}

        <WithDetail detail={detail && (
          <RequisitionDetail r={detail} managerName={managerNames[String(detail.hiring_manager_id)]}
            onClose={() => { setDetailId(null); setApprovalFor(null); }} items={menuItems(detail)}
            approvalAt={approvalFor?.id === detail.id ? approvalFor.at : 0} />
        )}>
          <Card bodyClass="p-0">
            <div id="requisition-list" className="scroll-mt-24 space-y-4 p-4 sm:p-5">
              <div className="flex flex-wrap items-center justify-between gap-3">
                <ChipTabs label="Requisition status" value={statusFilter} onChange={f(setStatusFilter)}
                  tabs={STATUS_TABS.map((t) => ({ value: t.value, label: t.label, count: counts ? counts[t.key] ?? 0 : undefined }))} />
                {!selectMode && paged.length > 0 && (
                  <button type="button" onClick={() => setSelectMode(true)}
                    className="inline-flex items-center gap-1.5 rounded-lg border border-gray-200 bg-white px-3 py-1.5 text-sm font-semibold text-gray-700 hover:bg-gray-50 focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-500">
                    <CheckSquare className="h-4 w-4" aria-hidden="true" />Select
                  </button>
                )}
              </div>
              <div className="flex flex-wrap items-end gap-3">
                <SearchInput value={search} onChange={f(setSearch)} placeholder="Search requisitions by title, ID, or department…" label="Search requisitions" />
                <FilterSelect label="Department" allLabel="All Departments" value={deptFilter} onChange={f(setDeptFilter)} options={depts} />
                <FilterSelect label="Hiring Manager" allLabel="All Hiring Managers" value={managerFilter} onChange={f(setManagerFilter)} options={managers} />
                <FilterSelect label="Location" allLabel="All Locations" value={locFilter} onChange={f(setLocFilter)} options={locs} />
                <FilterSelect label="Status" allLabel="All Statuses" value={statusFilter} onChange={f(setStatusFilter)} options={statusOptions} />
                <FilterSelect label="Priority" allLabel="All Priorities" value={priorityFilter} onChange={f(setPriorityFilter)} options={priorityOptions} />
              </div>
              {selectMode && (
                <div role="toolbar" aria-label="Selected requisitions" className="flex flex-wrap items-center gap-3 rounded-xl bg-blue-50 px-3 py-2 text-sm text-blue-800">
                  <span className="font-semibold">{selected.size} selected</span>
                  <button type="button" onClick={togglePage} className="font-medium hover:underline">{allOnPage ? "Unselect this page" : "Select all on this page"}</button>
                  <button type="button" onClick={exportCsv} disabled={!selected.size} className="font-medium hover:underline disabled:cursor-not-allowed disabled:opacity-50">Export selected</button>
                  {/* the selection only exports: approve, reject, delete … are per requisition, in its ⋯ menu */}
                  <span className="text-xs text-blue-700/80">Bulk selection is for export only. Use ⋯ on a row for other actions.</span>
                  <button type="button" onClick={cancelSelect} className="ml-auto rounded-lg border border-blue-200 bg-white px-2.5 py-1 font-semibold text-blue-800 hover:bg-blue-100">Cancel</button>
                </div>
              )}
            </div>
            <Table columns={columns}
              empty={paged.length === 0 && <EmptyState icon={Briefcase} title="No requisitions found">Try a different filter, or create a new requisition.</EmptyState>}>
              {paged.map((r) => {
                const pr = PRIORITY[r.priority] || PRIORITY.medium;
                const manager = managerNames[String(r.hiring_manager_id)];
                const age = ageDays(r.created_at);
                const active = detailId === r.id;
                return (
                  <tr key={r.id} data-req-row={r.id} onClick={() => setDetailId(r.id)} tabIndex={0} aria-selected={active}
                    onKeyDown={(e) => { if (e.key === "Enter" && e.target === e.currentTarget) setDetailId(r.id); }}
                    className={`cursor-pointer focus:outline-none focus-visible:bg-blue-50/60 ${String(spotlightId) === String(r.id) ? "bg-amber-50 outline outline-2 outline-amber-300" : active ? "bg-blue-50/60" : "hover:bg-gray-50"}`}>
                    {selectMode && (
                      <td className={td} onClick={(e) => e.stopPropagation()}>
                        <input type="checkbox" aria-label={`Select ${r.title}`} checked={selected.has(r.id)} onChange={() => toggleOne(r.id)} className="h-4 w-4 rounded border-gray-300" />
                      </td>
                    )}
                    <td className={td}>
                      <p className="break-words font-medium text-blue-700">{r.title}</p>
                      <p className="mt-0.5 flex flex-wrap items-center gap-x-1.5 text-xs text-gray-500">
                        <span className="font-mono text-[11px] text-gray-400">{reqCode(r)}</span>
                        <span className={`font-medium ${pr.tone === "red" ? "text-rose-600" : pr.tone === "amber" ? "text-amber-600" : ""}`}>· {pr.label} priority</span>
                        {r.employment_type && <span>· {humanize(r.employment_type)}</span>}
                      </p>
                      {/* small screens: the columns that are hidden there */}
                      <p className="mt-0.5 text-xs text-gray-500 md:hidden">{[r.department, r.location].filter(Boolean).join(" · ") || "—"}</p>
                      <p className="mt-0.5 text-xs text-gray-500 sm:hidden">
                        {r.openings ?? 0} opening{(r.openings ?? 0) === 1 ? "" : "s"} · {r.candidate_count ?? 0} candidate{(r.candidate_count ?? 0) === 1 ? "" : "s"}
                      </p>
                    </td>
                    <td className={`${td} hidden md:table-cell`}>
                      <p className="break-words">{r.department || "—"}</p>
                      {r.location && <p className="mt-0.5 break-words text-xs text-gray-500">{r.location}</p>}
                    </td>
                    <td className={`${td} ${compact ? "hidden" : "hidden xl:table-cell"}`}>
                      {manager ? <span className="flex items-center gap-2"><Avatar name={manager} size="xs" /><span className="break-words">{manager}</span></span> : "—"}
                    </td>
                    <td className={`${td} hidden sm:table-cell`} onClick={(e) => e.stopPropagation()}>
                      <p className="whitespace-nowrap">{r.openings ?? "—"} opening{r.openings === 1 ? "" : "s"}{r.filled ? <span className="text-xs text-gray-400"> · {r.filled} filled</span> : null}</p>
                      <NavLink to={`/zoiko-hr/recruitment/candidates?requisition_id=${r.id}`} className="mt-0.5 inline-block whitespace-nowrap text-xs font-medium text-blue-600 hover:text-blue-800">
                        {r.candidate_count ?? 0} candidate{(r.candidate_count ?? 0) === 1 ? "" : "s"}
                      </NavLink>
                    </td>
                    <td className={td}>
                      <RequisitionStatus status={r.status} />
                      <p className="mt-1 text-xs text-gray-400" title={`Created ${formatDate(r.created_at)}`}>
                        {age == null ? formatDate(r.created_at) : age === 0 ? "Created today" : `${age} day${age === 1 ? "" : "s"} old`}
                      </p>
                    </td>
                    <td className={td}>
                      <RowMenu requisition={r} busy={busyId === r.id} onView={() => setDetailId(r.id)} items={menuItems(r)}
                        spotlight={String(spotlightId) === String(r.id) && allowed(r).approve} />
                    </td>
                  </tr>
                );
              })}
            </Table>
            {filteredReqs.length > 0 && (
              <>
                <p className="px-4 pt-3 text-xs text-gray-500">
                  Showing {(safePage - 1) * pageSize + 1}–{Math.min(safePage * pageSize, filteredReqs.length)} of {filteredReqs.length} requisition{filteredReqs.length === 1 ? "" : "s"}
                </p>
                <Pagination page={safePage} pageSize={pageSize} total={filteredReqs.length} onPage={setPage} onPageSize={(n) => { setPageSize(n); setPage(1); }} />
              </>
            )}
          </Card>
        </WithDetail>
      </div>

      {careersFor && <CareersPostingDialog requisition={careersFor} onClose={() => setCareersFor(null)} />}

      {authorizationFor && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4">
          <section role="dialog" aria-modal="true" aria-labelledby="authorization-title" className="w-full max-w-xl rounded-2xl bg-white p-5 shadow-xl">
            <div className="flex items-start justify-between gap-3">
              <div>
                <h2 id="authorization-title" className="flex items-center gap-2 text-lg font-semibold text-gray-900"><ShieldCheck className="h-5 w-5 text-blue-600" /> Hiring authorization</h2>
                <p className="mt-1 text-sm text-gray-500">{authorizationFor.title} · {authorizationFor.department}</p>
              </div>
              {/* focus moves into the dialog when it opens, so the Quick Actions tile behind it keeps no focus outline */}
              <button type="button" autoFocus onClick={() => setAuthorizationFor(null)} aria-label="Close authorization record"
                className="-m-1.5 rounded-lg p-1.5 focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-500"><X className="h-5 w-5 text-gray-400" /></button>
            </div>
            {authorizationBusy && <p role="status" className="py-8 text-center text-sm text-gray-500">Loading authorization record…</p>}
            {authorizationError && <p role="alert" className="mt-4 rounded-lg border border-red-200 bg-red-50 p-3 text-sm text-red-700">{authorizationError}</p>}
            {authorizationData && (
              <>
                <p className="mt-4 flex flex-wrap items-center gap-2 text-sm text-gray-600">Requisition status: <RequisitionStatus status={authorizationFor.status} /></p>
                <h3 className="mt-4 text-sm font-semibold text-gray-900">Authorization documents</h3>
                {authorizationData.documents?.length ? (
                  <ul className="mt-2 space-y-2">
                    {authorizationData.documents.map((doc) => (
                      <li key={doc.id} className="rounded-lg border border-gray-200 p-3">
                        <div className="flex flex-wrap items-center justify-between gap-2">
                          <span className="font-medium text-gray-800">{doc.title || doc.document_number || doc.canonical_id}</span>
                          <StatusPill tone="blue">{doc.status?.replace(/_/g, " ")}</StatusPill>
                        </div>
                        <p className="mt-1 text-xs text-gray-500">{doc.canonical_id}{doc.document_number ? ` · ${doc.document_number}` : ""}{doc.issued_at ? ` · issued ${formatDate(doc.issued_at)}` : ""}</p>
                      </li>
                    ))}
                  </ul>
                ) : <p className="mt-2 rounded-lg bg-gray-50 p-3 text-sm text-gray-500">No authorization record has been issued for this requisition yet.</p>}
                {authorizationData.decision && (
                  <p className="mt-3 rounded-lg bg-green-50 p-3 text-sm text-green-800">
                    Decision recorded{authorizationData.decision.decided_by_name ? ` by ${authorizationData.decision.decided_by_name}` : ""}
                    {authorizationData.decision.decided_at ? ` on ${formatDate(authorizationData.decision.decided_at)}` : ""}.
                    {authorizationData.decision.comment ? <span className="block text-xs text-green-700">Comment: {authorizationData.decision.comment}</span> : null}
                  </p>
                )}
                {authorizationData.blocked?.length > 0 && (
                  <div className="mt-3 space-y-2" data-testid="authorization-blocked">
                    {authorizationData.blocked.map((item, index) => (
                      <div key={`${item.canonical_id}-${index}`} className="rounded-lg border border-amber-200 bg-amber-50 p-3 text-sm text-amber-900">
                        <p>{item.message || "The hiring authorization record could not be made yet. The approval itself is recorded on the requisition."}</p>
                        {item.fix?.href && (
                          <button type="button" onClick={() => { setAuthorizationFor(null); navigate(item.fix.href); }}
                            className="mt-1 text-sm font-medium text-amber-900 underline underline-offset-2 hover:text-amber-700 focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-500">
                            {item.fix.label}
                          </button>
                        )}
                      </div>
                    ))}
                  </div>
                )}
              </>
            )}
            <div className="mt-5 flex justify-end"><SecondaryButton onClick={() => setAuthorizationFor(null)}>Close</SecondaryButton></div>
          </section>
        </div>
      )}

      {showModal && (
        <RequisitionFormPanel key={editItem ? `edit-${editItem.id}` : "new"} editItem={editItem} people={formPeople} peopleLoading={peopleLoading}
          departments={orgDepartments} locations={locSuggestions} currencies={currencyChoices}
          onDepartmentCreated={(d) => setOrgDepartments((list) => [...(list || []).filter((x) => x.id !== d.id), d].sort((a, b) => a.name.localeCompare(b.name)))}
          defaultCurrency={regions?.organization?.currency || ""}
          onClose={() => setShowModal(false)} onSubmit={handleSave} />
      )}
    </RecruitmentLayout>
  );
}
