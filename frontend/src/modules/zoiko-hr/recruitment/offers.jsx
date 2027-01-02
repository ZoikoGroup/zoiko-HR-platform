import StructureInput from "../../../components/StructureInput";
import { canChangeRecruitment } from "../../../utils/recruitmentAccess";
import { experienceText } from "../../../utils/candidateDisplay";
import { useState, useEffect, useLayoutEffect, useCallback, useMemo, useRef } from "react";
import { fetchAllPages } from "../../../service/fetchAllPages";
import { useAuth } from "../../../context/AuthContext";
import { offerFromRequisition, overBudget } from "../../../utils/offerFromRequisition";
import { letterStatusText } from "../../../utils/letterStatus";
import OnboardingSetupNotice from "../onboarding/OnboardingSetupNotice";
import { createPortal } from "react-dom";
import { placeMenu } from "../../../utils/menuPlacement";
import { NavLink, useNavigate, useSearchParams } from "react-router-dom";
import {
  Plus, X, Edit2, Trash2, AlertCircle, CheckCircle2, Building2, ChevronDown, Loader2, Eye, FileText, ShieldCheck,
  Undo2, Send, Mail, Clock, XCircle, MoreVertical, RefreshCw, Briefcase, MapPin, Phone, Circle, ExternalLink, Inbox,
  GraduationCap, StickyNote, Activity as ActivityIcon,
} from "lucide-react";
import RemunerationFields, { CountrySelect, currencyForCountry, guessCountry, useRegions } from "../../../components/RemunerationFields";
import BusinessLookupFields, { checkBusinessId, checkPostal, useBusinessFormats } from "../../../components/BusinessLookupFields";
import {
  getOffers, getOfferById, createOffer, updateOffer, deleteOffer, getCandidates,
} from "../../../service/hrService";
// optional extras (requisition names for the position card) are read through the namespace so a page or test that
// provides only the core calls still works
import * as hrApi from "../../../service/hrService";
import {
  getOfferDocument, getOfferLetterPreflight, approveOfferDocument, generateOfferLetter,
  sendOfferLetter, resendOfferLetter,
  amendOffer, requestOfferWithdrawal, clearOfferCondition,
} from "../../../service/recruitmentDocumentsService";
import * as recDocs from "../../../service/recruitmentDocumentsService";
import { previewGeneratedDocument, downloadGeneratedDocument } from "../../../service/docTemplatesService";
import * as docApi from "../../../service/docTemplatesService";
import SandboxedHtmlPreview from "../../../components/documents/SandboxedHtmlPreview";
import OfferLetterLoading from "./OfferLetterLoading";
import { OfferLetterEditBar, OfferLetterPage, OfferLetterSignature } from "./OfferLetterEditor";
import { formatDate as formatDateUtil, formatDateTime } from "../../../utils/dateTime";
import { withEmployerDetails, employerDetailsReport } from "./employerDetails";
import { validateOfferForm as checkOfferForm, OFFER_TERM_FIELDS, localToday, blockKeys, pasteOnly, PERCENT_BLOCKED, PERCENT_PASTE, serverFieldErrors } from "./recruitmentRules";

// QA report #13 (BUG-17…23): the offer form's own checks, the same rules and words as the server.
const OFFER_FIELDS = ["candidate_name", "position", "engagement_profile_slug", "work_location", "work_pattern", "salary", "equity", "joining_date", "response_deadline", "hours_per_week", "probation_months", "notice_period_days"];
const OFFER_FIELD_IDS = { candidate_name: "offer-name", position: "offer-position", engagement_profile_slug: "offer-type", work_location: "offer-location",
  work_pattern: "offer-pattern", salary: "offer-pay", equity: "offer-equity", joining_date: "offer-start-date", response_deadline: "offer-deadline",
  hours_per_week: "offer-hours", probation_months: "offer-probation", notice_period_days: "offer-notice" };
// a value the offer letter prints -> the offer form field it comes from ("Fill in" on the letter's missing details)
const LETTER_FIELD_TO_FORM = {
  "employment.position_title": "offer-position", "employment.department": "offer-department",
  "employment.manager_name": "offer-manager", "employment.employment_type_label": "offer-employment-type",
  "employment.start_date": "offer-start-date", "employment.work_location": "offer-location",
  "employment.work_country_name": "offer-country", "employment.work_pattern": "offer-pattern",
  "offer.work_arrangement_label": "offer-arrangement", "offer.equity": "offer-equity",
  "offer.pay_amount": "offer-pay-fields", "offer.currency": "offer-pay-fields", "offer.pay_period_label": "offer-pay-fields",
  "offer.remuneration_type_label": "offer-pay-fields", "employment.pay_summary": "offer-pay-fields",
  "offer.hours_per_week": "offer-hours", "offer.probation_months": "offer-probation", "offer.notice_period_days": "offer-notice",
  "offer.response_deadline": "offer-deadline", "offer.benefits_summary": "offer-benefits",
  "offer.contract_end_date": "offer-contract-end", "offer.internship_end_date": "offer-internship-end",
};
// [form field, the letter's detail, label, input]
const LETTER_ONLY_FIELDS = [
  ["contract_end_date", "offer.contract_end_date", "Contract end date", "date"],
  ["internship_end_date", "offer.internship_end_date", "Internship end date", "date"],
  ["benefits_summary", "offer.benefits_summary", "Benefits", "textarea"],
];
// a candidate can receive an offer while they are still in the pipeline (not hired, not rejected)
const OFFER_STAGES = new Set(["applied", "screening", "interview", "offer"]);

function OfferFieldError({ id, children }) {
  if (!children) return null;
  return <p id={id} role="alert" className="mt-1 text-xs font-medium text-rose-600">{children}</p>;
}
import { findType, onlyTypeFor, typeChoices } from "../../../utils/employmentTypes";
import { EMPLOYMENT_TYPES, DEFAULT_PERIOD, PAY_PERIODS, remunerationFor, remunerationLabel } from "../../../utils/money";
import {
  RecruitmentLayout, PrimaryButton, SecondaryButton, QuickAction, KpiCard, KpiGrid, Card, StatusPill, Avatar,
  SearchInput, FilterSelect, UnderlineTabs, Table, td, EmptyState, Pagination, DetailPanel, WithDetail, DetailSection,
  relativeTime, shortDate, money, useInsights,
} from "./ui";

function formatDate(dateStr) {
  if (!dateStr) return "—";
  try { return formatDateUtil(dateStr); } catch { return dateStr; }
}

// ── statuses ───────────────────────────────────────────────────────────────────────────────────────────────────────
const STATUS_LABEL = { draft: "Draft", pending: "Sent", approved: "Ready to Send", rejected: "Declined", accepted: "Accepted", countered: "Countered", withdrawn: "Withdrawn", expired: "Expired" };
const CLOSED = ["accepted", "rejected", "withdrawn", "expired"];

export function offerSendReason({ issued, closed, closedLabel, letterStatus, waived, letter, offerStatus, candidateEmail }) {
  if (issued) return "The letter has already been sent.";
  if (closed) return `This offer is ${closedLabel || offerStatus}.`;
  if (candidateEmail === false) return "Link a candidate with an email address before sending.";
  const canPrepare = offerStatus === "approved" || waived;
  if (!canPrepare) return "Approve the offer first (Preview Offer).";
  if (!letter || letter.release_mode === "STARTER_PREVIEW") return "";
  if (letterStatus === "HUMAN_APPROVED" || (letterStatus === "RENDERED_DRAFT" && letter?.approval_policy === "L1")) return "";
  if (waived && ["PENDING_APPROVAL", "RENDERED_DRAFT"].includes(letterStatus)) return "";
  if (letterStatus === "CANCELLED") return "";
  if (letter) return `The letter is ${letterStatus.replace(/_/g, " ").toLowerCase()}; finish its approvals first.`;
  return "";
}
const WITHDRAW_BLOCKED = ["rejected", "withdrawn", "expired"];

/**
 * The pill an offer shows. A sent offer (status "pending") is "Awaiting Response" when it carries a response deadline the
 * candidate is answering against, otherwise "Sent".
 */
function offerStatus(o) {
  const s = o?.status;
  // an issued offer the candidate has not answered yet (the "Sent" card counts every issued offer, this one included)
  if (s === "pending") return o.issued_at ? { key: "awaiting", label: "Awaiting Response", tone: "amber", icon: Clock } : { key: "sent", label: "Sent", tone: "violet", icon: Mail };
  if (s === "approved") return { key: "ready", label: "Ready to Send", tone: "blue", icon: Send };
  if (s === "draft") return { key: "draft", label: "Draft", tone: "gray", icon: FileText };
  if (s === "accepted") return { key: "accepted", label: "Accepted", tone: "green", icon: CheckCircle2 };
  if (s === "rejected") return { key: "declined", label: "Declined", tone: "red", icon: XCircle };
  if (s === "countered") return { key: "countered", label: "Countered", tone: "amber", icon: RefreshCw };
  return { key: s, label: STATUS_LABEL[s] || s || "—", tone: "gray", icon: null };
}


const PERIOD_WORD = { annual: "year", monthly: "month", weekly: "week", hourly: "hour" };
function payBasis(o) {
  const kind = remunerationLabel(o.remuneration_type);
  const per = PERIOD_WORD[o.pay_period];
  if (per) return `${kind} / ${per}`;
  return o.pay_period === "one_time" ? `${kind} · one-time` : kind;
}
const freqText = (f) => PAY_PERIODS.find((p) => p.value === f)?.label || "";

const EVENT_LABEL = {
  emailed: "Email sent", delivered: "Email delivered", viewed: "Letter opened", signed: "Letter signed", reminded: "Reminder sent",
  previewed: "Previewed by HR", approved: "Letter approved", rendered: "Letter generated", approval_waived: "Generated without approval",
  issued: "Letter sent", requested: "Letter requested",
};

const field = "w-full border border-gray-200 rounded-lg px-3 py-2 text-sm bg-white";
const labelCls = "text-xs text-gray-500 font-medium";

const EMPTY_ENTITY = {
  entity_country: null, entity_id_type: null, entity_tax_id: "", entity_name: "", entity_address: "",
  entity_city: "", entity_region: "", entity_postal_code: "",
};
const ENTITY_TEXT = ["entity_tax_id", "entity_name", "entity_address", "entity_city", "entity_region", "entity_postal_code"];

/** Hours per week from an offer type's working days and start / end times ("" when it does not say). Mirrors the server. */
function offerTypeWeeklyHours(p) {
  const days = Array.isArray(p?.working_days) ? p.working_days.length : 0;
  const t = (v) => { const m = /^(\d{1,2}):(\d{2})/.exec(String(v || "")); return m ? Number(m[1]) * 60 + Number(m[2]) : null; };
  const start = t(p?.start_time), end = t(p?.end_time);
  if (!days || start == null || end == null || end <= start) return "";
  const hours = ((end - start) * days) / 60;
  return hours > 0 && hours <= 80 ? String(Math.round(hours * 100) / 100) : "";
}

const emptyForm = (orgCurrency = "USD") => ({
  candidate_id: "", candidate_name: "", position: "", employment_type: "full_time", employment_type_key: "", engagement_profile_slug: "", work_country: null,
  department_id: "", reporting_manager_id: "", work_location: "", work_arrangement: "", work_pattern: "",
  pay: { remuneration_type: "salary", amount: "", currency: orgCurrency, pay_period: "annual", currencyTouched: false },
  equity: "", joining_date: "", response_deadline: "", notes: "",
  hours_per_week: "", probation_months: "", notice_period_days: "", contract_end_date: "", internship_end_date: "", benefits_summary: "",
  entity: { ...EMPTY_ENTITY },
  entityCountryTouched: false,
});

const asList = (d) => (Array.isArray(d) ? d : d?.items || d?.data || []);

// ── offer type: an Onboarding engagement profile (Onboarding › Settings › Engagement & role profiles) ────────────────
// Choosing one fills the offer's terms from it, and the new hire's 10 onboarding documents use its notice, probation, pay
// wording and schedule. Mirrors onboarding_profiles.offer_employment_type on the server.
export function offerTypeEmployment(p) {
  const norm = (t) => String(t || "").toLowerCase().replace(/[\s_-]+/g, " ").trim();
  const pick = (t) => {
    const x = norm(t);
    if (!x) return null;
    if (["intern", "trainee", "apprentice"].some((w) => x.includes(w))) return "internship";
    if (x.includes("part time")) return "part_time";
    if (["full time", "permanent"].some((w) => x.includes(w))) return "full_time";
    if (["contract", "fixed term"].some((w) => x.includes(w))) return "contract";
    if (["freelance", "consultant"].some((w) => x.includes(w))) return "freelance";
    return null;
  };
  return p?.employment_type_ref?.basis || pick(p?.employment_type) || pick(p?.name) || (p?.remuneration_type === "stipend" ? "internship" : null);
}

const DAY_SHORT = { MON: "Mon", TUE: "Tue", WED: "Wed", THU: "Thu", FRI: "Fri", SAT: "Sat", SUN: "Sun" };
const DAY_ORDER = ["MON", "TUE", "WED", "THU", "FRI", "SAT", "SUN"];
/** "Mon–Fri, 09:00–18:00 IST" from a profile's working days and hours (or its own schedule wording). */
export function offerTypePattern(p) {
  if (!p) return "";
  // only the characters the working-pattern rule accepts (letters, digits, spaces and , . - – : / ( ) & +)
  if (p.work_schedule) return String(p.work_schedule).replace(/[^\p{L}\p{N}\s,.\-–:/()&+]/gu, "").replace(/\s+/g, " ").trim().slice(0, 200);
  const days = DAY_ORDER.filter((d) => (p.working_days || []).includes(d));
  if (!days.length) return "";
  const idx = days.map((d) => DAY_ORDER.indexOf(d));
  const run = idx.every((v, i) => i === 0 || v === idx[i - 1] + 1);
  const span = run && days.length > 1 ? `${DAY_SHORT[days[0]]}–${DAY_SHORT[days[days.length - 1]]}` : days.map((d) => DAY_SHORT[d]).join(", ");
  const tz = p.timezone_label ? ` ${p.timezone_label}` : "";
  return p.start_time && p.end_time ? `${span}, ${p.start_time}–${p.end_time}${tz}` : span;
}

/** Row "⋯" menu. BUG-16: drawn on <body> (fixed) so the table's scroll area cannot cut it off, measured once open and
 *  placed below the button, or above it when there is no room (utils/menuPlacement). Closes on an outside click,
 *  Escape, scrolling or resizing. */
function RowMenu({ label, items }) {
  const [pos, setPos] = useState(null);
  const btn = useRef(null);
  const menu = useRef(null);
  const open = Boolean(pos);
  const close = useCallback(() => setPos(null), []);
  useEffect(() => {
    if (!open) return undefined;
    const outside = (e) => { if (!menu.current?.contains(e.target) && !btn.current?.contains(e.target)) close(); };
    const esc = (e) => { if (e.key === "Escape") { close(); btn.current?.focus(); } };
    document.addEventListener("mousedown", outside);
    document.addEventListener("keydown", esc);
    window.addEventListener("scroll", close, true);
    window.addEventListener("resize", close);
    return () => {
      document.removeEventListener("mousedown", outside);
      document.removeEventListener("keydown", esc);
      window.removeEventListener("scroll", close, true);
      window.removeEventListener("resize", close);
    };
  }, [open, close]);
  useLayoutEffect(() => {
    if (!pos || pos.placed || !menu.current) return;
    const viewport = window.innerHeight || document.documentElement.clientHeight;
    setPos((p) => (p ? { ...p, ...placeMenu(p, menu.current.offsetHeight, viewport), placed: true } : p));
  }, [pos]);
  const toggle = () => {
    if (open) { close(); return; }
    const r = btn.current.getBoundingClientRect();
    setPos({ top: r.bottom + 4, right: Math.max(8, window.innerWidth - r.right), anchorTop: r.top, anchorBottom: r.bottom, placed: false });
  };
  return (
    <div className="relative inline-block text-left" onClick={(e) => e.stopPropagation()}>
      <button ref={btn} type="button" aria-label={label} aria-haspopup="menu" aria-expanded={open} onClick={toggle}
        className="rounded-lg p-1.5 text-gray-500 hover:bg-gray-100 hover:text-gray-800"><MoreVertical className="h-4 w-4" /></button>
      {open && createPortal(
        <div ref={menu} role="menu" aria-label={label} data-placement={pos.up ? "above" : "below"} onClick={(e) => e.stopPropagation()}
          style={{ position: "fixed", top: pos.top, right: pos.right, maxHeight: pos.maxHeight, visibility: pos.placed ? "visible" : "hidden" }}
          className="z-[130] w-52 overflow-y-auto rounded-xl border border-gray-200 bg-white py-1 shadow-xl">
          {items.filter(Boolean).map((it) => (
            <button key={it.label} type="button" role="menuitem" title={it.title} disabled={it.disabled}
              onClick={() => { close(); it.onClick(); }}
              className={`flex w-full items-center gap-2 px-3 py-2 text-left text-sm disabled:opacity-40 ${it.danger ? "text-rose-600 hover:bg-rose-50" : "text-gray-700 hover:bg-gray-50"}`}>
              {it.icon && <it.icon className="h-4 w-4" />}{it.label}
            </button>
          ))}
        </div>,
        document.body,
      )}
    </div>
  );
}

function CheckItem({ state, title, sub }) {
  const look = state === "done" ? <CheckCircle2 className="h-5 w-5 text-emerald-500" />
    : state === "waived" ? <ShieldCheck className="h-5 w-5 text-blue-500" />
    : state === "blocked" ? <XCircle className="h-5 w-5 text-rose-500" />
    : <Circle className="h-5 w-5 text-gray-300" />;
  return (
    <li className="flex items-start gap-3">
      <span className="mt-0.5 shrink-0">{look}</span>
      <div className="min-w-0">
        <p className="text-sm font-medium text-gray-800">{title}</p>
        {sub && <p className="text-xs text-gray-500">{sub}</p>}
      </div>
    </li>
  );
}

/** mode "issued": the Offers Issued section (Recruitment → Offers Issued) — the same screen limited to offers whose letter
 * was sent, with views by the candidate's response. */
// "In progress" = what the dashboard counts as offers in progress: draft, approved (ready), pending (sent/awaiting), countered
const IN_PROGRESS = "in_progress";
const IN_PROGRESS_KEYS = ["draft", "ready", "sent", "awaiting", "countered"];

export const OFFER_LETTER_SETTINGS = "/zoiko-hr/recruitment/settings#own-offer-letter";

// what the letter still needs; a company's own letter takes its details from the Company Profile, not from a legal entity
const letterReasons = ({ preflight, readiness }) => (preflight?.preflight?.reasons || [])
  .filter((r) => !(String(r).startsWith("NO_EMPLOYER_ENTITY") && readiness?.steps?.some((s) => s.key === "entity" && s.ok)));

export default function OfferManagement({ mode = "all" }) {
  const issuedOnly = mode === "issued";
  const regions = useRegions();
  const businessFormats = useBusinessFormats();
  const insights = useInsights("offers");
  const orgCurrency = regions?.organization?.currency || "USD";
  const [offerTypes, setOfferTypes] = useState([]);
  const [ownTypes, setOwnTypes] = useState([]);              // the organisation's employment types (Company Profile)
  useEffect(() => {
    if (!canChangeRecruitment()) return undefined;           // the offer form is HR's
    let live = true;
    const fetchTypes = hrApi.getOnboardingProfiles;
    if (typeof fetchTypes !== "function") return undefined;
    Promise.resolve().then(fetchTypes).then((res) => { if (live) { setOfferTypes(res?.engagement_profiles || []); setOwnTypes(res?.employment_types || []); } }).catch(() => {});
    return () => { live = false; };
  }, []);
  // BUG-17: the details the organisation's own letter prints; the form asks for (and requires) each of them
  const [letterFields, setLetterFields] = useState([]);
  useEffect(() => {
    let live = true;
    import("../../../service/offerLetterTemplateService")
      .then((m) => (typeof m.getOfferLetterFormFields === "function" ? m.getOfferLetterFormFields() : null))
      .then((res) => { if (live) setLetterFields(Array.isArray(res?.printed) ? res.printed : []); })
      .catch(() => {});
    return () => { live = false; };
  }, []);
  const [offers, setOffers] = useState([]);
  const [candidates, setCandidates] = useState([]);
  const [requisitions, setRequisitions] = useState([]);
  const [departments, setDepartments] = useState([]);
  const [employees, setEmployees] = useState([]);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState(null);
  const [actionError, setActionError] = useState(null);
  const [notice, setNotice] = useState(null);
  // the offer whose letter was just sent: a "Sent" confirmation stays in its dialog and its detail panel opens on "Sent"
  const [sentNow, setSentNow] = useState(null);
  const markSent = (o) => {
    const cand = candidates.find((c) => String(c.id) === String(o.candidate_id));
    setSentNow({ offerId: o.id, name: o.candidate_name, email: cand?.email || "", at: new Date().toISOString() });
    setDetailId(o.id);
    setDetailTab("sent");
    loadDetail(o.id);
  };
  const [busyId, setBusyId] = useState(null);

  const [tab, setTab] = useState(issuedOnly ? "issued" : "all");
  const [search, setSearch] = useState("");
  // BUG-61: the dashboard's "Offers In Progress" card opens this page with ?status=in_progress
  const [searchParams] = useSearchParams();
  const [statusFilter, setStatusFilter] = useState(() => (searchParams.get("status") === IN_PROGRESS ? IN_PROGRESS : ""));
  const [entityFilter, setEntityFilter] = useState("");
  const [managerFilter, setManagerFilter] = useState("");
  const [startFrom, setStartFrom] = useState("");
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(10);
  const [selected, setSelected] = useState(() => new Set());

  const [showModal, setShowModal] = useState(false);
  const [editItem, setEditItem] = useState(null);
  const [form, setForm] = useState(emptyForm());
  const [formError, setFormError] = useState(null);
  const [offerErrors, setOfferErrors] = useState({});        // { field: message } for the New / Edit offer form
  const [saving, setSaving] = useState(false);
  const [showEntity, setShowEntity] = useState(false);
  const [orgFill, setOrgFill] = useState(null);        // "Use my organization's details": null | { busy } | { ok, filled, missing } | { error }
  const fillFromOrganization = async () => {
    setOrgFill({ busy: true });
    try {
      const details = (await hrApi.getEmployerDetails()) || {};
      const entity = withEmployerDetails(form.entity, details, businessFormats);
      const { filled, missing } = employerDetailsReport(entity, details, businessFormats);
      setForm((prev) => ({ ...prev, entity: withEmployerDetails(prev.entity, details, businessFormats),
        entityCountryTouched: prev.entityCountryTouched || !!details.entity_country }));
      setOrgFill(filled.length ? { ok: true, filled, missing } : { error: "Your organization's profile has no company details yet. Enter them here, or add them in Company Profile." });
    } catch (e) {
      setOrgFill({ error: e?.message || "Your organization's details could not be loaded. Enter them here." });
    }
  };

  const [showPreview, setShowPreview] = useState(false);
  const [previewOffer, setPreviewOffer] = useState(null);
  const [documentDownloadBusy, setDocumentDownloadBusy] = useState(false);
  const [letterState, setLetterState] = useState({ loading: false, error: "", data: null, preflight: null, html: "" });
  const [workflowForm, setWorkflowForm] = useState({ mode: "", comment: "", category: "other", statement: "", condition: "", legal_review_completed: false, position: "", salary: "", currency: "", joining_date: "" });

  const [detailId, setDetailId] = useState(null);
  // Offer letters are set up in Recruitment › Settings ("Your offer letter"); every "set up" link goes there
  const navigate = useNavigate();
  const isManager = useAuth()?.user?.role === "manager";         // Recruitment Settings is HR's
  const setSetupCountry = useCallback(() => navigate(OFFER_LETTER_SETTINGS), [navigate]);
  const [detailTab, setDetailTab] = useState("overview");
  const [detail, setDetail] = useState({ id: null, loading: false, error: "", doc: null, timeline: [] });

  const load = useCallback(() => {
    setLoading(true);
    setLoadError(null);
    Promise.all([
      fetchAllPages(getOffers),
      fetchAllPages(getCandidates).catch(() => ({ items: [] })),
      typeof hrApi.getRequisitions === "function" ? fetchAllPages(hrApi.getRequisitions).catch(() => ({ items: [] })) : Promise.resolve({ items: [] }),
      typeof hrApi.getDepartments === "function" ? hrApi.getDepartments().catch(() => []) : Promise.resolve([]),
      typeof hrApi.getHrEmployees === "function"
        ? hrApi.getHrEmployees({ per_page: 200, status: "active", include_all_roles: true }).catch(() => ({ items: [] }))
        : Promise.resolve({ items: [] }),
    ]).then(([d, cands, reqs, depts, people]) => {
      setOffers(asList(d));
      setCandidates(asList(cands));
      setRequisitions(asList(reqs));
      setDepartments(asList(depts).filter((dept) => dept?.is_active !== false));
      setEmployees(asList(people).filter((person) => person?.is_active !== false));
    }).catch((err) => {
      setLoadError(err.message || "Failed to load offers.");
    }).finally(() => setLoading(false));
  }, []);

  useEffect(() => { load(); }, [load]);

  const reloadInsights = insights.reload;
  const refreshAll = useCallback(() => { load(); reloadInsights(); }, [load, reloadInsights]);

  // ── lookups ──────────────────────────────────────────────────────────────────────────────────────────────────────
  const candById = useMemo(() => Object.fromEntries(candidates.map((c) => [String(c.id), c])), [candidates]);
  const offerCandidates = useMemo(() => candidates
    .filter((c) => OFFER_STAGES.has(String(c.status || "").toLowerCase()) || String(c.id) === String(form.candidate_id))
    .sort((a, b) => String(a.name || "").localeCompare(String(b.name || ""))), [candidates, form.candidate_id]);
  const reqById = useMemo(() => Object.fromEntries(requisitions.map((r) => [String(r.id), r])), [requisitions]);
  const managerNames = useMemo(() => Object.fromEntries([
    ...(insights.data?.hiring_managers || []).map((m) => [String(m.id), m.name]),
    ...employees.map((person) => [String(person.id), person.fullName || person.full_name
      || [person.firstName || person.first_name, person.lastName || person.last_name].filter(Boolean).join(" ") || person.email]),
  ]), [employees, insights.data]);
  const departmentNames = useMemo(() => Object.fromEntries(departments.map((dept) => [String(dept.id), dept.name])), [departments]);
  const managerOptions = useMemo(() => Object.entries(managerNames)
    .filter(([, label]) => Boolean(label))
    .map(([value, label]) => ({ value, label }))
    .sort((a, b) => a.label.localeCompare(b.label)), [managerNames]);
  const activity = insights.data?.activity || {};
  const reqOf = (o) => {
    const c = o.candidate_id ? candById[String(o.candidate_id)] : null;
    const r = c?.requisition_id ? reqById[String(c.requisition_id)] : null;
    return { cand: c, req: r, reqTitle: r?.title || c?.requisition_title || "", reqId: c?.requisition_id || null };
  };

  const entityOptions = useMemo(() => {
    const names = insights.data?.entities?.length ? insights.data.entities : [...new Set(offers.map((o) => o.entity_name).filter(Boolean))].sort();
    return names.map((n) => ({ value: n, label: n }));
  }, [insights.data, offers]);
  const statusOptions = useMemo(() => {
    const seen = new Map();
    offers.forEach((o) => { const s = offerStatus(o); if (!seen.has(s.key)) seen.set(s.key, s.label); });
    const list = [...seen.entries()].map(([value, label]) => ({ value, label }));
    return issuedOnly ? list : [{ value: IN_PROGRESS, label: "In progress (not yet decided)" }, ...list];
  }, [offers, issuedOnly]);

  const tabRows = useMemo(() => ({
    all: offers,
    issued: offers.filter((o) => o.issued_at),
    archive: offers.filter((o) => CLOSED.includes(o.status)),
    awaiting: offers.filter((o) => o.issued_at && ["pending", "countered"].includes(o.status)),
    accepted: offers.filter((o) => o.issued_at && o.status === "accepted"),
    closed: offers.filter((o) => o.issued_at && ["rejected", "withdrawn", "expired"].includes(o.status)),
  }), [offers]);

  const filtered = useMemo(() => (tabRows[tab] || offers).filter((o) => {
    const q = search.trim().toLowerCase();
    if (q) {
      const { reqTitle, reqId } = reqOf(o);
      const hay = [o.candidate_name, o.position, o.entity_name, reqTitle, reqId ? `#${reqId}` : ""].filter(Boolean).join(" ").toLowerCase();
      if (!hay.includes(q)) return false;
    }
    if (statusFilter === IN_PROGRESS ? !IN_PROGRESS_KEYS.includes(offerStatus(o).key) : statusFilter && offerStatus(o).key !== statusFilter) return false;
    if (entityFilter && o.entity_name !== entityFilter) return false;
    if (managerFilter && String(o.reporting_manager_id || "") !== managerFilter) return false;
    if (startFrom && (!o.joining_date || String(o.joining_date).slice(0, 10) < startFrom)) return false;
    return true;
  }), [tabRows, tab, offers, search, statusFilter, entityFilter, managerFilter, startFrom, candById, reqById]);

  const totalPages = Math.max(1, Math.ceil(filtered.length / pageSize));
  const safePage = Math.min(page, totalPages);
  const paged = filtered.slice((safePage - 1) * pageSize, safePage * pageSize);

  // ── form helpers ───────────────────────────────────────────────────────────────────────────────────────────────────
  const setWorkCountry = (code, prev) => {
    const cur = currencyForCountry(regions, code);
    // until someone picks the entity's country, it follows the work country (with that country's ID type and fields)
    const entity = prev.entityCountryTouched || !code || prev.entity.entity_country === code
      ? prev.entity
      : { ...prev.entity, entity_country: code, entity_id_type: businessFormats?.countries?.[code]?.ids?.[0]?.key || null, entity_region: "" };
    return {
      ...prev,
      work_country: code,
      entity,
      pay: prev.pay.currencyTouched || !cur ? prev.pay : { ...prev.pay, currency: cur },
    };
  };

  const setEmploymentType = (type) => setForm((prev) => {
    const remuneration_type = remunerationFor(type, prev.pay.remuneration_type);
    const periodChanged = remuneration_type !== prev.pay.remuneration_type;
    return {
      ...prev,
      employment_type: type,
      employment_type_key: "",
      equity: type === "internship" ? "" : prev.equity,
      pay: { ...prev.pay, remuneration_type, pay_period: periodChanged ? DEFAULT_PERIOD[remuneration_type] : prev.pay.pay_period },
    };
  });

  // one of the organisation's own types: the fixed type it counts as decides the pay rules, as above
  const setOwnType = (id) => {
    const t = findType(ownTypes, id);
    if (t) setEmploymentType(t.basis);
    setForm((prev) => ({ ...prev, employment_type_key: id }));
  };

  // choosing the offer type fills the terms it decides; anything typed afterwards is kept
  const setOfferType = (slug) => setForm((prev) => {
    const p = offerTypes.find((t) => t.slug === slug);
    if (!p) return { ...prev, engagement_profile_slug: "" };
    const type = offerTypeEmployment(p) || prev.employment_type;
    const remuneration_type = type === "internship" ? "stipend" : (p.remuneration_type || remunerationFor(type, prev.pay.remuneration_type));
    const period = remuneration_type === prev.pay.remuneration_type ? prev.pay.pay_period
      : (remuneration_type === "stipend" ? "monthly" : DEFAULT_PERIOD[remuneration_type]);
    return {
      ...prev,
      engagement_profile_slug: slug,
      employment_type: type,
      employment_type_key: (p.employment_type_ref?.active ? p.employment_type_ref.id : "") || onlyTypeFor(ownTypes, type),
      equity: type === "internship" ? "" : prev.equity,
      work_pattern: offerTypePattern(p) || prev.work_pattern,
      // BUG-17: the type's probation and weekly hours, unless already typed
      probation_months: prev.probation_months !== "" ? prev.probation_months : (p.assessment_months ?? "") === "" ? "" : String(p.assessment_months),
      hours_per_week: prev.hours_per_week !== "" ? prev.hours_per_week : offerTypeWeeklyHours(p),
      pay: { ...prev.pay, remuneration_type, pay_period: period },
    };
  });

  const openCreate = () => {
    setEditItem(null);
    const f = emptyForm(orgCurrency);
    f.employment_type_key = onlyTypeFor(ownTypes, f.employment_type);
    if (regions?.organization?.country_code) {
      f.work_country = regions.organization.country_code;
      f.entity.entity_country = regions.organization.country_code;
      f.entity.entity_id_type = businessFormats?.countries?.[regions.organization.country_code]?.ids?.[0]?.key || null;
    }
    setForm(f);
    setFormError(null);
    setShowEntity(false);
    setOrgFill(null);
    setOfferErrors({});
    setShowModal(true);
  };

  const openEdit = (o) => {
    setEditItem(o);
    setForm({
      candidate_id: o.candidate_id ? String(o.candidate_id) : "",
      candidate_name: o.candidate_name || "",
      position: o.position || "",
      employment_type: o.employment_type || (o.remuneration_type === "stipend" ? "internship" : "full_time"),
      employment_type_key: o.employment_type_key || "",
      engagement_profile_slug: o.engagement_profile_slug || "",
      work_country: o.work_country || null,
      department_id: o.department_id ? String(o.department_id) : "",
      reporting_manager_id: o.reporting_manager_id ? String(o.reporting_manager_id) : "",
      work_location: o.work_location || "",
      work_arrangement: o.work_arrangement || "",
      work_pattern: o.work_pattern || "",
      pay: {
        remuneration_type: o.remuneration_type || "salary",
        amount: o.salary ?? "",
        currency: o.currency || orgCurrency,
        pay_period: o.pay_period || DEFAULT_PERIOD[o.remuneration_type || "salary"],
        currencyTouched: true,
      },
      equity: o.equity ?? "",
      joining_date: o.joining_date ? String(o.joining_date).split("T")[0] : "",
      response_deadline: o.response_deadline ? String(o.response_deadline).slice(0, 10) : "",
      notes: o.notes || "",
      hours_per_week: o.hours_per_week != null ? String(Number(o.hours_per_week)) : "",
      probation_months: o.probation_months != null ? String(o.probation_months) : "",
      notice_period_days: o.notice_period_days != null ? String(o.notice_period_days) : "",
      contract_end_date: o.contract_end_date ? String(o.contract_end_date).slice(0, 10) : "",
      internship_end_date: o.internship_end_date ? String(o.internship_end_date).slice(0, 10) : "",
      benefits_summary: o.benefits_summary || "",
      entity: {
        ...EMPTY_ENTITY,
        entity_country: o.entity_country || null, entity_id_type: o.entity_id_type || null, entity_tax_id: o.entity_tax_id || "",
        entity_name: o.entity_name || "", entity_address: o.entity_address || "", entity_city: o.entity_city || "",
        entity_region: o.entity_region || "", entity_postal_code: o.entity_postal_code || "",
      },
      entityCountryTouched: !!o.entity_country,
    });
    setFormError(null);
    setShowEntity(!!(o.entity_name || o.entity_tax_id));
    setOrgFill(null);
    setOfferErrors({});
    setShowModal(true);
  };

  const handleCandidateSelect = (candId) => {
    const cand = candidates.find((c) => String(c.id) === String(candId));
    setForm((prev) => {
      let next = {
        ...prev,
        candidate_id: candId,
        candidate_name: cand ? cand.name : prev.candidate_name,
        position: cand ? cand.position || prev.position : prev.position,
      };
      const country = cand ? (cand.country || guessCountry(regions, cand.location)) : null;
      if (country) next = setWorkCountry(country, { ...next, pay: { ...next.pay, currencyTouched: false } });
      const req = cand?.requisition_id ? reqById[String(cand.requisition_id)] : null;
      return offerFromRequisition(next, req, { today: localToday(), isNew: !editItem });
    });
  };

  // dates already saved on the offer being edited may stay as they are (BUG-15)
  const keptDates = { joining_date: editItem?.joining_date ? String(editItem.joining_date).slice(0, 10) : "",
    response_deadline: editItem?.response_deadline ? String(editItem.response_deadline).slice(0, 10) : "" };
  const budgetNote = (() => {
    const cand = form.candidate_id ? candById[String(form.candidate_id)] : null;
    return overBudget(form.pay, cand?.requisition_id ? reqById[String(cand.requisition_id)] : null);
  })();
  const validateOfferForm = (f) => checkOfferForm(f, { kept: keptDates, letterFields });
  const minDate = (key) => (keptDates[key] && keptDates[key] < localToday() ? keptDates[key] : localToday());

  const handleSave = async () => {
    setFormError(null);
    const found = validateOfferForm(form);
    if (offerTypes.length > 0 && !form.engagement_profile_slug) found.engagement_profile_slug = "Choose the offer type.";
    setOfferErrors(found);
    if (Object.keys(found).length) {
      const first = OFFER_FIELDS.find((k) => found[k]);
      setFormError(`${Object.keys(found).length === 1 ? "One field needs" : "Some fields need"} attention before this offer can be saved.`);
      setTimeout(() => document.getElementById(OFFER_FIELD_IDS[first])?.focus(), 0);
      return;
    }
    const amount = form.pay.amount === "" ? null : Number(form.pay.amount);
    const ent = form.entity;
    const hasEntity = ENTITY_TEXT.some((k) => String(ent[k] || "").trim());
    if (hasEntity) {
      const country = ent.entity_country || form.work_country;
      if (!country) {
        setShowEntity(true);
        setFormError("Choose the country the contracting entity is registered in.");
        return;
      }
      const fmt = businessFormats?.countries?.[country] || businessFormats?.default;
      const idType = fmt?.ids?.find((t) => t.key === ent.entity_id_type) || fmt?.ids?.[0];
      const problem = checkBusinessId(fmt, idType, ent.entity_tax_id, country) || checkPostal(fmt, ent.entity_postal_code);
      if (problem) {
        setShowEntity(true);
        setFormError(problem);
        return;
      }
    }
    const payload = {
      candidate_id: form.candidate_id ? Number(form.candidate_id) : null,
      candidate_name: form.candidate_name.trim().replace(/\s+/g, " "),
      position: form.position.trim().replace(/\s+/g, " "),
      employment_type: form.employment_type,
      ...(ownTypes.length || form.employment_type_key ? { employment_type_key: form.employment_type_key || null } : {}),
      ...(offerTypes.length || form.engagement_profile_slug ? { engagement_profile_slug: form.engagement_profile_slug || null } : {}),
      work_country: form.work_country || null,
      department_id: form.department_id ? Number(form.department_id) : null,
      reporting_manager_id: form.reporting_manager_id ? Number(form.reporting_manager_id) : null,
      work_location: form.work_location.trim().replace(/\s+/g, " ") || null,
      work_arrangement: form.work_arrangement || null,
      work_pattern: form.work_pattern.trim().replace(/\s+/g, " ") || null,
      remuneration_type: form.pay.remuneration_type,
      salary: amount,
      currency: form.pay.currency,
      pay_period: form.pay.pay_period,
      equity: form.employment_type === "internship" ? null : (form.equity === "" ? null : String(form.equity)),
      joining_date: form.joining_date || null,
      response_deadline: form.response_deadline || null,
      notes: form.notes || null,
      hours_per_week: form.hours_per_week === "" ? null : String(form.hours_per_week).trim(),
      probation_months: form.probation_months === "" ? null : Number(form.probation_months),
      notice_period_days: form.notice_period_days === "" ? null : Number(form.notice_period_days),
      // only sent when asked for or changed, so a letter that does not print them never clears them
      ...Object.fromEntries(LETTER_ONLY_FIELDS.filter(([key, printed]) => form[key] || letterFields.includes(printed) || editItem?.[key])
        .map(([key]) => [key, String(form[key] || "").trim() || null])),
      ...(hasEntity ? {
        entity_country: ent.entity_country || form.work_country || null,
        entity_id_type: ent.entity_id_type || null,
        entity_tax_id: ent.entity_tax_id?.trim() || null,
        entity_name: ent.entity_name?.trim() || null,
        entity_address: ent.entity_address?.trim() || null,
        entity_city: ent.entity_city?.trim() || null,
        entity_region: ent.entity_region || null,
        entity_postal_code: ent.entity_postal_code?.trim() || null,
      } : {
        entity_country: null, entity_id_type: null, entity_tax_id: null, entity_name: null, entity_address: null,
        entity_city: null, entity_region: null, entity_postal_code: null,
      }),
    };
    if (!editItem) payload.status = "draft";
    setSaving(true);
    try {
      const saved = editItem ? await updateOffer(editItem.id, payload) : await createOffer(payload);
      setShowModal(false);
      const verb = editItem ? "Offer updated" : "Offer created";
      setNotice(`${verb}.`);
      refreshAll();
      if (detailId && editItem && detailId === editItem.id) loadDetail(detailId);
      // The server saves the offer at once and prepares its letter right after responding ("offer letters without
      // approval" approves it and generates the letter; supported countries get a starter draft). Follow that briefly.
      if (saved?.id) watchLetter(saved.id, verb, editItem?.status);
    } catch (err) {
      const fieldErrs = serverFieldErrors(err, OFFER_FIELDS);
      if (Object.keys(fieldErrs).length) {
        setOfferErrors(fieldErrs);
        setFormError("The server did not accept some values. Check the highlighted fields.");
      } else {
        setFormError(err.message || "Failed to save offer.");
      }
    } finally {
      setSaving(false);
    }
  };

  // one field checked when the person leaves it
  const checkOfferField = (key) => () => {
    const message = validateOfferForm(form)[key];
    setOfferErrors((prev) => {
      if (message) return { ...prev, [key]: message };
      const { [key]: _drop, ...rest } = prev;
      return rest;
    });
  };
  const offerInput = (key) => ({
    id: OFFER_FIELD_IDS[key],
    "aria-invalid": offerErrors[key] ? true : undefined,
    "aria-describedby": offerErrors[key] ? `${OFFER_FIELD_IDS[key]}-error` : undefined,
    onBlur: checkOfferField(key),
    className: offerErrors[key] ? `${field} border-rose-300 focus:border-rose-400` : field,
  });
  const setOfferField = (key, value) => {
    setForm((prev) => ({ ...prev, [key]: value }));
    setOfferErrors((prev) => (prev[key] ? (({ [key]: _drop, ...rest }) => rest)(prev) : prev));
  };

  const letterWatch = useRef(0);
  useEffect(() => () => { letterWatch.current += 1; }, []);
  const watchLetter = async (offerId, verb, previousStatus) => {
    const run = ++letterWatch.current;
    for (let i = 0; i < 10; i++) {
      await new Promise((r) => setTimeout(r, 2000));
      if (run !== letterWatch.current) return;            // a newer save, or the page closed
      let o;
      try { o = await getOfferById(offerId); } catch { return; }
      if (run !== letterWatch.current) return;
      const autoApproved = o?.status === "approved" && previousStatus !== "approved";
      // BUG-17: approval lands a moment before the letter; only the letter (or running out of time) ends the wait, so the
      // message never says the letter is missing while it is being made
      if (o?.document_id) {
        setNotice(autoApproved
          ? `${verb} and approved automatically. Its offer letter was generated: open Preview Offer to check it, then send it.`
          : `${verb}. A draft offer letter is ready: open Preview Offer to check it.`);
        refreshAll();
        if (detailId === offerId) loadDetail(offerId);
        return;
      }
      if (autoApproved && i === 9) {
        setNotice(`${verb} and approved automatically. Its offer letter is not ready yet: open Preview Offer to see what it still needs.`);
        refreshAll();
        if (detailId === offerId) loadDetail(offerId);
        return;
      }
    }
  };

  const runAction = async (o, fn, { confirm, ok, sends = false }) => {
    if (confirm && !window.confirm(confirm)) return;
    setBusyId(o.id);
    setActionError(null);
    try {
      const res = await fn(o.id);
      setNotice(typeof ok === "function" ? ok(res) : ok);
      if (sends) markSent(o);
      refreshAll();
      if (detailId === o.id) loadDetail(o.id);
    } catch (err) {
      setActionError(err.message || "The action failed.");
      refreshAll();
      if (detailId === o.id) loadDetail(o.id);
    } finally {
      setBusyId(null);
    }
  };

  const lockedType = form.employment_type === "internship" ? "stipend" : null;
  const workCountryName = regions?.countries?.find((c) => c.code === form.work_country)?.name;
  const autoCurrency = currencyForCountry(regions, form.work_country);
  const currencyHint = !form.pay.currencyTouched && workCountryName && autoCurrency === form.pay.currency
    ? `Set from ${workCountryName}` : !form.work_country ? "Organization default" : null;

  // ── offer letter workflow (preview dialog) ─────────────────────────────────────────────────────────────────────────
  const openPreview = async (offer, mode = "") => {
    setPreviewOffer(offer);
    setWorkflowForm({ mode, comment: "", category: "other", statement: "", condition: "", legal_review_completed: false,
      position: offer.position || "", salary: offer.salary ?? "", currency: offer.currency || "", joining_date: offer.joining_date ? String(offer.joining_date).slice(0, 10) : "" });
    setShowPreview(true);
    setLetterState({ loading: true, error: "", data: null, preflight: null, html: "", draftPreview: null });
    try {
      const [data, preflight, readiness] = await Promise.all([getOfferDocument(offer.id), getOfferLetterPreflight(offer.id), typeof recDocs.getOfferLetterReadiness === "function" ? recDocs.getOfferLetterReadiness(offer.id).catch(() => null) : null]);
      const html = data?.letter?.id ? (await previewGeneratedDocument(data.letter.id))?.html || "" : "";
      const draftPreview = !data?.letter && typeof recDocs.getOfferLetterDraftPreview === "function"
        ? await recDocs.getOfferLetterDraftPreview(offer.id).catch(() => null) : null;
      setLetterState({ loading: false, error: "", data, preflight, readiness, html, draftPreview });
    } catch (e) {
      setLetterState({ loading: false, error: e?.message || "Offer documents could not be loaded.", data: null, preflight: null, html: "" });
    }
  };

  const refreshLetter = async (offerId = previewOffer?.id) => {
    if (!offerId) return;
    setLetterState((prev) => ({ ...prev, loading: true, error: "" }));
    try {
      const [data, preflight, readiness] = await Promise.all([getOfferDocument(offerId), getOfferLetterPreflight(offerId), typeof recDocs.getOfferLetterReadiness === "function" ? recDocs.getOfferLetterReadiness(offerId).catch(() => null) : null]);
      const html = data?.letter?.id ? (await previewGeneratedDocument(data.letter.id))?.html || "" : "";
      const draftPreview = !data?.letter && typeof recDocs.getOfferLetterDraftPreview === "function"
        ? await recDocs.getOfferLetterDraftPreview(offerId).catch(() => null) : null;
      setLetterState({ loading: false, error: "", data, preflight, readiness, html, draftPreview });
      refreshAll();
      if (detailId === offerId) loadDetail(offerId);
    } catch (e) {
      setLetterState((prev) => ({ ...prev, loading: false, error: e?.message || "Offer documents could not be refreshed." }));
    }
  };

  // this offer's letter edited in the window, and its signature
  const [letterEditing, setLetterEditing] = useState(false);
  const letterTyped = useRef(false);
  const noteTyped = useCallback((v) => { letterTyped.current = v; }, []);
  const [signerFocus, setSignerFocus] = useState(null);
  const letterEdited = async (res, how) => {
    setLetterEditing(false);
    setNotice(res?.needs_approval ? "Saved. The letter’s wording changed, so the offer needs approval again before it is sent."
      : how === "reset" ? "Your company’s letter is used for this offer again." : "Saved. The letter below shows your changes.");
    await refreshLetter(previewOffer?.id);
  };
  const letterSigned = async (_card, how) => {
    setNotice(how === "reset" ? "The Company Profile’s signature and signatory are used again." : "Saved. The letter now shows this signature and signatory.");
    await refreshLetter(previewOffer?.id);
  };

  const closePreview = () => {
    if (letterTyped.current && !window.confirm("Leave without saving your changes to the letter?")) return;
    letterTyped.current = false;
    setLetterEditing(false);
    setSignerFocus(null);
    setShowPreview(false);
    setPreviewOffer(null);
    setWorkflowForm((prev) => ({ ...prev, mode: "" }));
  };

  // "Fill in" on the letter's missing details: the offer form opens on the field that prints the missing value
  const fillLetterDetail = (item) => {
    const offer = previewOffer;
    if (!offer) return;
    if (item.action === "letter_signer") { setSignerFocus({ key: item.key.split(".")[1] }); return; }
    if (item.action === "setup_offer_letters") { closePreview(); setSetupCountry(); return; }
    if (item.action !== "edit_offer") return;
    closePreview();
    openEdit(offer);
    const id = LETTER_FIELD_TO_FORM[item.key];
    let tries = 0;
    const timer = setInterval(() => {
      const el = id && document.getElementById(id);
      tries += 1;
      if (el || tries > 20) {
        clearInterval(timer);
        if (!el) return;
        el.scrollIntoView({ behavior: "smooth", block: "center" });
        const target = /^(INPUT|SELECT|TEXTAREA)$/.test(el.tagName) ? el : el.querySelector("input, select, textarea");
        target?.focus({ preventScroll: true });
        el.classList.add("ring-2", "ring-amber-300", "rounded-xl");
        setTimeout(() => el.classList.remove("ring-2", "ring-amber-300"), 2000);
      }
    }, 100);
  };

  // the letter's own spots typed in the panel: kept on the offer (or for every letter), then the unsent letter is made again
  const saveLetterValues = async (values, everyOffer) => {
    if (!previewOffer) return;
    await recDocs.saveOfferLetterValues(previewOffer.id, values, everyOffer);
    setNotice(everyOffer.length ? "Saved. Ticked ones are now used in every offer letter. The letter was updated." : "Saved. The letter was updated.");
    await refreshLetter(previewOffer.id);
  };

  const manageLetter = async (action, successText, { sends = false } = {}) => {
    if (!previewOffer) return;
    setBusyId(previewOffer.id);
    setActionError(null);
    try {
      const response = await action();
      setNotice(typeof successText === "function" ? successText(response) : successText);
      if (sends) markSent(previewOffer);
      setWorkflowForm((prev) => ({ ...prev, mode: "" }));
      await refreshLetter(previewOffer.id);
    } catch (e) {
      setActionError(e?.message || "The offer document action failed.");
      await refreshLetter(previewOffer.id);
    } finally {
      setBusyId(null);
    }
  };

  const submitWorkflow = (event) => {
    event.preventDefault();
    if (!previewOffer) return;
    if (workflowForm.mode === "approve") return manageLetter(() => approveOfferDocument(previewOffer.id, workflowForm.comment.trim() || null), "Offer approved.");
    if (workflowForm.mode === "generate") return manageLetter(() => generateOfferLetter(previewOffer.id), "Offer letter generated.");
    if (workflowForm.mode === "issue") return manageLetter(() => sendOfferLetter(previewOffer.id), "Offer letter sent to the candidate by email.", { sends: true });
    if (workflowForm.mode === "amend") {
      const changes = {};
      if (workflowForm.position.trim() !== (previewOffer.position || "")) changes.position = workflowForm.position.trim();
      if (workflowForm.salary !== "" && Number(workflowForm.salary) !== Number(previewOffer.salary)) changes.salary = Number(workflowForm.salary);
      if (workflowForm.currency.trim() && workflowForm.currency.trim() !== (previewOffer.currency || "")) changes.currency = workflowForm.currency.trim();
      if (workflowForm.joining_date && workflowForm.joining_date !== String(previewOffer.joining_date || "").slice(0, 10)) changes.joining_date = workflowForm.joining_date;
      if (!Object.keys(changes).length) { setActionError("Enter at least one change to the offer."); return; }
      return manageLetter(() => amendOffer(previewOffer.id, changes), (r) => r?.warning || "Amendment draft created. Review and approve it as a new offer.");
    }
    if (workflowForm.mode === "withdraw") {
      return manageLetter(() => requestOfferWithdrawal(previewOffer.id, {
        category: workflowForm.category,
        statement: workflowForm.statement.trim(),
        condition: workflowForm.condition.trim() || null,
        legal_review_completed: workflowForm.legal_review_completed,
      }), "Withdrawal notice requested. It must be reviewed and issued before the offer is withdrawn.");
    }
  };

  const downloadLetter = async () => {
    const documentId = letterState.data?.letter?.id;
    if (!documentId) return;
    setDocumentDownloadBusy(true);
    try { await downloadGeneratedDocument(documentId); }
    catch (e) { setActionError(e?.message || "The issued document could not be downloaded."); }
    finally { setDocumentDownloadBusy(false); }
  };

  const clearCondition = (index) => manageLetter(async () => {
    const result = await clearOfferCondition(previewOffer.id, index);
    setPreviewOffer((current) => current ? ({
      ...current,
      conditions: (current.conditions || []).map((condition, i) => i === index
        ? { ...condition, status: "cleared", cleared: true }
        : condition),
    }) : current);
    return result;
  }, "Offer condition cleared.");

  // ── detail panel ───────────────────────────────────────────────────────────────────────────────────────────────────
  const loadDetail = useCallback(async (id) => {
    if (!canChangeRecruitment()) { setDetail({ id, loading: false, error: "", doc: null, timeline: [] }); return; }   // the letter itself is HR's
    setDetail((prev) => ({ id, loading: true, error: "", doc: prev.id === id ? prev.doc : null, timeline: prev.id === id ? prev.timeline : [] }));
    try {
      const [doc, readiness] = await Promise.all([
        getOfferDocument(id),
        typeof recDocs.getOfferLetterReadiness === "function" ? recDocs.getOfferLetterReadiness(id).catch(() => null) : null,
      ]);
      let timeline = [];
      if (doc?.letter?.id && typeof docApi.getDocumentTimeline === "function") {
        timeline = asList(await docApi.getDocumentTimeline(doc.letter.id).catch(() => ({ items: [] })));
      }
      setDetail((prev) => (prev.id === id ? { id, loading: false, error: "", doc, timeline, readiness } : prev));
    } catch (e) {
      setDetail((prev) => (prev.id === id ? { ...prev, loading: false, error: e?.message || "Offer details could not be loaded." } : prev));
    }
  }, []);

  const openDetail = (o) => { setDetailId(o.id); setDetailTab("overview"); loadDetail(o.id); };
  const detailOffer = detailId ? offers.find((o) => o.id === detailId) : null;

  const sendLetter = (o) => runAction(o, sendOfferLetter, {
    confirm: `Send the offer letter to ${o.candidate_name}?`,
    ok: `Offer letter sent to ${o.candidate_name}. A secure signing link was emailed to the candidate.`,
    sends: true,
  });
  const resendLetter = (o) => runAction(o, resendOfferLetter, {
    confirm: `Send a fresh signing link to ${o.candidate_name}?`,
    ok: `A fresh signing link was emailed to ${o.candidate_name}.`,
  });



  // ── render ─────────────────────────────────────────────────────────────────────────────────────────────────────────
  const headerActions = issuedOnly ? (
    <NavLink to="/zoiko-hr/recruitment/offers"
      className="inline-flex items-center gap-2 rounded-xl border border-gray-200 bg-white px-4 py-2.5 text-sm font-medium text-gray-700 shadow-sm hover:bg-gray-50">
      <FileText className="h-4 w-4" /> Offer Management
    </NavLink>
  ) : (
    <>
      {!isManager && <SecondaryButton icon={ShieldCheck} onClick={setSetupCountry} title="Opens the offer letter in Recruitment Settings">Offer letter setup</SecondaryButton>}
      {!isManager && <PrimaryButton icon={Plus} onClick={openCreate}>New Offer</PrimaryButton>}
    </>
  );
  const TITLE = issuedOnly ? "Offers Issued" : "Offer Management";
  const SUBTITLE = issuedOnly ? "Every offer letter sent to candidates, with their response and delivery status."
    : "Create, review, send, and track employment offers end-to-end.";

  if (loading && offers.length === 0) {
    return <RecruitmentLayout title={TITLE} subtitle={SUBTITLE}><div className="p-6 text-gray-400">Loading...</div></RecruitmentLayout>;
  }

  if (loadError && offers.length === 0) {
    return (
      <RecruitmentLayout title={TITLE} subtitle={SUBTITLE}>
        <div className="p-6 text-center">
          <div className="inline-flex items-center gap-2 px-4 py-3 bg-red-50 text-red-600 rounded-lg"><AlertCircle className="w-5 h-5" />{loadError}</div>
          <div className="mt-4"><button onClick={load} className="px-4 py-2 bg-blue-600 text-white rounded-lg hover:bg-blue-700 text-sm">Try Again</button></div>
        </div>
      </RecruitmentLayout>
    );
  }

  const kpis = insights.data?.kpis || {};
  const KPI_CARDS = [
    ["Drafts", "drafts", FileText, "blue", "draft"],
    ["Ready to Send", "ready_to_send", Send, "teal", "ready"],
    ["Sent", "sent", Mail, "violet", "sent"],
    ["Awaiting Response", "awaiting_response", Clock, "amber", "awaiting"],
    ["Accepted", "accepted", CheckCircle2, "green", "accepted"],
    ["Declined", "declined", XCircle, "red", "declined"],
  ].filter(([, key]) => !issuedOnly || ["sent", "awaiting_response", "accepted", "declined"].includes(key));

  const pageIds = paged.map((o) => o.id);
  const allOnPage = pageIds.length > 0 && pageIds.every((id) => selected.has(id));
  const toggleAll = () => setSelected((prev) => {
    const next = new Set(prev);
    if (allOnPage) pageIds.forEach((id) => next.delete(id)); else pageIds.forEach((id) => next.add(id));
    return next;
  });
  const toggleOne = (id) => setSelected((prev) => { const next = new Set(prev); if (next.has(id)) next.delete(id); else next.add(id); return next; });

  const resetPage = (fn) => (v) => { fn(v); setPage(1); };

  return (
    <RecruitmentLayout title={TITLE} subtitle={SUBTITLE} actions={headerActions}>
      <WithDetail detail={detailOffer && (
        <OfferDetail
          offer={detailOffer} detail={detail} tab={detailTab} onTab={setDetailTab} onClose={() => setDetailId(null)}
          info={reqOf(detailOffer)} departmentName={departmentNames[String(detailOffer.department_id)]}
          managerName={managerNames[String(detailOffer.reporting_manager_id)]}
          delivery={activity[detailOffer.id]?.delivery} approvedByName={activity[detailOffer.id]?.approved_by_name} busy={busyId === detailOffer.id}
          onPreview={() => openPreview(detailOffer)} onEdit={() => openEdit(detailOffer)} onSend={() => sendLetter(detailOffer)}
          onResend={() => resendLetter(detailOffer)}
          onWithdraw={() => openPreview(detailOffer, "withdraw")} onAmend={() => openPreview(detailOffer, "amend")}
          onSetup={setSetupCountry}
        />
      )}>
        <div className="space-y-6">
          <OnboardingSetupNotice />
          {actionError && (
            <div className="flex items-center gap-2 break-words rounded-lg border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-700">
              <AlertCircle className="h-4 w-4 shrink-0" /> {actionError}
              <button onClick={() => setActionError(null)} aria-label="Dismiss" className="ml-auto shrink-0 -m-1 p-1.5"><X className="h-4 w-4" /></button>
            </div>
          )}
          {notice && (
            <div className="flex items-center gap-2 break-words rounded-lg border border-green-200 bg-green-50 px-4 py-3 text-sm text-green-700">
              <CheckCircle2 className="h-4 w-4 shrink-0" /> {notice}
              <button onClick={() => setNotice(null)} aria-label="Dismiss" className="ml-auto shrink-0 -m-1 p-1.5"><X className="h-4 w-4" /></button>
            </div>
          )}

          <KpiGrid cols={issuedOnly ? 4 : 6}>
            {KPI_CARDS.map(([label, key, icon, tone, filterKey]) => (
              <button key={key} type="button" aria-pressed={statusFilter === filterKey} title={`Show ${label.toLowerCase()} offers`}
                onClick={() => { setTab(issuedOnly ? "issued" : "all"); setStatusFilter(statusFilter === filterKey ? "" : filterKey); setPage(1); }}
                className={`rounded-2xl text-left ${statusFilter === filterKey ? "ring-2 ring-blue-400" : ""}`}>
                <KpiCard label={label} icon={icon} tone={tone} kpi={kpis[key]} loading={insights.loading && !insights.data} />
              </button>
            ))}
          </KpiGrid>
          {insights.error && <p className="text-xs text-amber-700">Offer figures could not be loaded: {insights.error}</p>}

          <Card bodyClass="">
            <div className="px-5 pt-3">
              <UnderlineTabs label="Offer views" value={tab} onChange={(v) => { setTab(v); setPage(1); }} tabs={issuedOnly ? [
                { value: "issued", label: "All Issued", count: tabRows.issued.length },
                { value: "awaiting", label: "Awaiting Response", count: tabRows.awaiting.length },
                { value: "accepted", label: "Accepted", count: tabRows.accepted.length },
                { value: "closed", label: "Declined / Withdrawn / Expired", count: tabRows.closed.length },
              ] : [
                { value: "all", label: "All Offers", count: offers.length },
                { value: "issued", label: "Offers Issued", count: tabRows.issued.length },
                { value: "archive", label: "Archive", count: tabRows.archive.length },
              ]} />
            </div>

            {/* BUG-08: the Templates tab (and the template library it linked to) was removed. */}
            {(
              <>
                <div className="flex flex-wrap items-end gap-3 px-5 py-4">
                  <SearchInput value={search} onChange={resetPage(setSearch)} label="Search offers" placeholder="Search by candidate name, position, or requisition…" />
                  <FilterSelect label="Status" allLabel="All Statuses" value={statusFilter} onChange={resetPage(setStatusFilter)} options={statusOptions} />
                  <FilterSelect label="Entity" allLabel="All Entities" value={entityFilter} onChange={resetPage(setEntityFilter)} options={entityOptions} />
                  <FilterSelect label="Hiring Manager" allLabel="All Managers" value={managerFilter} onChange={resetPage(setManagerFilter)} options={managerOptions} />
                  <label className="min-w-[150px] text-xs font-medium text-gray-600">Start Date (from)
                    <input type="date" value={startFrom} onChange={(e) => { setStartFrom(e.target.value); setPage(1); }}
                      className="mt-1 block w-full rounded-xl border border-gray-200 bg-white px-3 py-2 text-sm text-gray-800" />
                  </label>
                </div>

                <Table
                  columns={[
                    { label: <input type="checkbox" aria-label="Select all offers on this page" checked={allOnPage} onChange={toggleAll} /> , className: "w-10" },
                    { label: "Candidate" }, { label: "Position" }, { label: "Entity", className: "hidden md:table-cell" },
                    { label: "Compensation" }, { label: "Status" }, { label: "Start Date", className: "hidden lg:table-cell" },
                    { label: "Created", className: "hidden lg:table-cell" }, { label: "Last Activity", className: "hidden xl:table-cell" },
                    { label: "Actions", className: "text-right" },
                  ]}
                  empty={paged.length === 0 && (
                    <EmptyState icon={Inbox} title={offers.length ? "No offers match these filters" : "No offers yet"}>
                      {offers.length ? "Change the search or filters to see more offers." : "Create an offer with New Offer."}
                    </EmptyState>
                  )}
                >
                  {paged.map((o) => {
                    const busy = busyId === o.id;
                    const st = offerStatus(o);
                    const { reqTitle, reqId } = reqOf(o);
                    const typeLabel = findType(ownTypes, o.employment_type_key)?.name || EMPLOYMENT_TYPES.find((t) => t.value === o.employment_type)?.label;
                    const last = activity[o.id]?.last_activity;
                    const place = o.entity_city || o.work_location;
                    return (
                      <tr key={o.id} onClick={() => openDetail(o)} aria-selected={detailId === o.id}
                        className={`cursor-pointer hover:bg-gray-50 ${detailId === o.id ? "bg-blue-50/50" : ""}`}>
                        <td className={td} onClick={(e) => e.stopPropagation()}>
                          <input type="checkbox" aria-label={`Select offer for ${o.candidate_name}`} checked={selected.has(o.id)} onChange={() => toggleOne(o.id)} />
                        </td>
                        <td className={`${td} min-w-[12rem]`}>
                          <div className="flex min-w-0 items-center gap-3"
                            title={o.candidate_id ? "Linked to candidate record" : "Not linked to a candidate — accepting won't start onboarding and the offer can't be emailed"}>
                            <Avatar name={o.candidate_name} />
                            <div className="min-w-0">
                              <p className="truncate text-sm font-medium text-gray-900">{o.candidate_name || "—"}</p>
                              {o.candidate_id
                                ? <p className="truncate text-xs text-gray-500">Candidate #{o.candidate_id}</p>
                                : <p className="truncate text-xs text-amber-600">⚠ No candidate linked</p>}
                            </div>
                          </div>
                        </td>
                        <td className={`${td} min-w-[9rem]`}>
                          <p className="font-medium text-gray-800">{o.position || "—"}</p>
                          <p className="text-xs text-gray-500">{[reqId ? `REQ #${reqId}` : null, reqTitle && reqTitle !== o.position ? reqTitle : null, typeLabel].filter(Boolean).join(" · ") || "—"}</p>
                        </td>
                        <td className={`${td} hidden md:table-cell`}>
                          {o.entity_name ? (
                            <>
                              <p className="text-gray-800" title={[o.entity_address, o.entity_city, o.entity_region, o.entity_postal_code].filter(Boolean).join(", ")}>{o.entity_name}</p>
                              <p className="text-xs text-gray-500">
                                {place || ""}
                                {o.entity_tax_id && <span className="font-mono">{place ? " · " : ""}{(businessFormats?.countries?.[o.entity_country]?.ids?.find((t) => t.key === o.entity_id_type)?.label) || "ID"} {o.entity_tax_id}</span>}
                              </p>
                            </>
                          ) : <span className="text-gray-400">{place || "—"}</span>}
                        </td>
                        <td className={`${td} whitespace-nowrap`}>
                          <p className="font-medium text-gray-900">{o.salary != null ? money(o.salary, o.currency || orgCurrency) : "—"}</p>
                          <p className="text-xs text-gray-500">{payBasis(o)}{o.equity ? ` · ${o.equity}% equity` : ""}</p>
                        </td>
                        <td className={td}><StatusPill tone={st.tone} icon={st.icon}>{st.label}</StatusPill></td>
                        <td className={`${td} hidden whitespace-nowrap lg:table-cell`}>{formatDate(o.joining_date)}</td>
                        <td className={`${td} hidden whitespace-nowrap lg:table-cell`}>
                          <p>{o.created_at ? shortDate(o.created_at) : "—"}</p>
                          <p className="text-xs text-gray-500">{relativeTime(o.created_at)}</p>
                        </td>
                        <td className={`${td} hidden xl:table-cell`}>
                          {last?.label ? <><p>{last.label}</p><p className="text-xs text-gray-500">{relativeTime(last.at)}</p></> : <span className="text-gray-400">—</span>}
                        </td>
                        <td className={`${td} whitespace-nowrap text-right`}>
                          <div className="inline-flex items-center gap-1">
                            {busy && <Loader2 className="h-4 w-4 animate-spin text-gray-400" />}
                            {!isManager && <button type="button" title="Manage offer letter" onClick={(e) => { e.stopPropagation(); openPreview(o); }}
                              className="rounded-lg p-1.5 text-gray-500 hover:bg-gray-100 hover:text-blue-600"><Eye className="h-4 w-4" /></button>}
                            <RowMenu label={`Actions for ${o.candidate_name}`} items={[
                              { label: "View details", icon: FileText, onClick: () => openDetail(o) },
                              !isManager && { label: "Preview offer", icon: Eye, onClick: () => openPreview(o) },
                              !isManager && !CLOSED.includes(o.status) && { label: "Edit", title: "Edit", icon: Edit2, onClick: () => openEdit(o) },
                              !isManager && !WITHDRAW_BLOCKED.includes(o.status) && { label: "Request withdrawal", title: "Request offer withdrawal", icon: Undo2, onClick: () => openPreview(o, "withdraw") },
                              !isManager && !o.issued_at && o.status !== "accepted" && { label: "Delete", title: "Delete", icon: Trash2, danger: true, disabled: busy, onClick: () => runAction(o, deleteOffer, { confirm: "Delete this offer permanently?", ok: "Offer deleted." }) },
                            ]} />
                          </div>
                        </td>
                      </tr>
                    );
                  })}
                </Table>
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <span className="px-4 pt-3 text-sm text-gray-500">{selected.size} of {offers.length} selected</span>
                </div>
                <Pagination page={safePage} pageSize={pageSize} total={filtered.length} onPage={setPage} onPageSize={(n) => { setPageSize(n); setPage(1); }} />
              </>
            )}
          </Card>
        </div>
      </WithDetail>

      {showModal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-3 sm:p-4">
          <div role="dialog" aria-modal="true" aria-label={editItem ? "Edit offer" : "New offer"} className="flex max-h-[92vh] w-full max-w-2xl flex-col rounded-2xl bg-white shadow-xl">
            <div className="flex items-center justify-between gap-2 border-b border-gray-100 px-4 py-3 sm:px-6 sm:py-4">
              <h2 className="text-lg font-semibold">{editItem ? "Edit offer" : "New offer"}</h2>
              <button onClick={() => setShowModal(false)} aria-label="Close" className="-m-1.5 p-1.5"><X className="w-5 h-5 text-gray-400" /></button>
            </div>
            <div className="min-h-0 space-y-4 overflow-y-auto px-4 py-4 sm:px-6">
              <div>
                <label className={labelCls}>Link to candidate</label>
                <select value={form.candidate_id} onChange={(e) => handleCandidateSelect(e.target.value)} className={field}>
                  <option value="">No candidate linked (name only)</option>
                  {offerCandidates.map((c) => <option key={c.id} value={c.id}>{c.name} ({c.email}){c.location ? ` · ${c.location}` : ""}</option>)}
                </select>
                {!form.candidate_id && (
                  <p className="text-xs text-amber-600 mt-1">Without a linked candidate the offer can't be emailed, and accepting it won't mark them hired or start onboarding.</p>
                )}
              </div>
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                <div>
                  <label htmlFor="offer-name" className={labelCls}>Candidate name *</label>
                  <input value={form.candidate_name} onChange={(e) => setOfferField("candidate_name", e.target.value)} maxLength={150} {...offerInput("candidate_name")} />
                  <OfferFieldError id="offer-name-error">{offerErrors.candidate_name}</OfferFieldError>
                </div>
                <div>
                  <label htmlFor="offer-position" className={labelCls}>Position title *</label>
                  <StructureInput kind="position" value={form.position} onChange={(v) => setOfferField("position", v)} maxLength={150} invalid={!!offerErrors.position} {...offerInput("position")} />
                  <OfferFieldError id="offer-position-error">{offerErrors.position}</OfferFieldError>
                </div>
              </div>
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                <div>
                  <label htmlFor="offer-department" className={labelCls}>Department</label>
                  <select id="offer-department" value={form.department_id} onChange={(e) => setForm((prev) => ({ ...prev, department_id: e.target.value }))} className={field}>
                    <option value="">Select department</option>
                    {form.department_id && !departmentNames[form.department_id] && (
                      <option value={form.department_id}>Current department (#{form.department_id})</option>
                    )}
                    {departments.map((dept) => <option key={dept.id} value={dept.id}>{dept.name}</option>)}
                  </select>
                </div>
                <div>
                  <label htmlFor="offer-manager" className={labelCls}>Reporting to</label>
                  <select id="offer-manager" value={form.reporting_manager_id} onChange={(e) => setForm((prev) => ({ ...prev, reporting_manager_id: e.target.value }))} className={field}>
                    <option value="">Select reporting manager</option>
                    {form.reporting_manager_id && !managerNames[form.reporting_manager_id] && (
                      <option value={form.reporting_manager_id}>Current manager (#{form.reporting_manager_id})</option>
                    )}
                    {managerOptions.map((manager) => <option key={manager.value} value={manager.value}>{manager.label}</option>)}
                  </select>
                </div>
              </div>
              {offerTypes.length > 0 && (
                <div>
                  <label htmlFor="offer-type" className={labelCls}>Offer type</label>
                  <select id="offer-type" value={form.engagement_profile_slug} aria-invalid={!!offerErrors.engagement_profile_slug}
                    aria-describedby={offerErrors.engagement_profile_slug ? "offer-type-error" : undefined}
                    onChange={(e) => { setOfferType(e.target.value); setOfferErrors(({ engagement_profile_slug: _drop, ...rest }) => rest); }}
                    className={`${field}${offerErrors.engagement_profile_slug ? " border-rose-400" : ""}`}>
                    <option value="">Choose the offer type</option>
                    {offerTypes.map((t) => <option key={t.slug} value={t.slug}>{t.name}{t.default ? " (default)" : ""}</option>)}
                  </select>
                  <p className="mt-1 text-xs text-gray-500">
                    Fills the employment type, pay type, working pattern and probation. The new hire&apos;s onboarding documents use this
                    type&apos;s probation and pay wording (Onboarding › Settings › Engagement profiles).
                  </p>
                  <OfferFieldError id="offer-type-error">{offerErrors.engagement_profile_slug}</OfferFieldError>
                </div>
              )}
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                <div>
                  <label htmlFor="offer-employment-type" className={labelCls}>Employment type</label>
                  {ownTypes.length > 0 ? (
                    <select id="offer-employment-type" value={form.employment_type_key} onChange={(e) => setOwnType(e.target.value)} className={field}>
                      <option value="">{form.employment_type_key ? "Not chosen"
                        : `${EMPLOYMENT_TYPES.find((t) => t.value === form.employment_type)?.label || "Not set"} (choose your employment type)`}</option>
                      {typeChoices(ownTypes, form.employment_type_key).map((t) => <option key={t.value} value={t.value}>{t.label}</option>)}
                    </select>
                  ) : (
                    <select id="offer-employment-type" value={form.employment_type} onChange={(e) => setEmploymentType(e.target.value)} className={field}>
                      {EMPLOYMENT_TYPES.map((t) => <option key={t.value} value={t.value}>{t.label}</option>)}
                    </select>
                  )}
                </div>
                <div id="offer-country">
                  <label className={labelCls}>Work country (sets the currency)</label>
                  <CountrySelect regions={regions} value={form.work_country} onChange={(c) => setForm((prev) => setWorkCountry(c, { ...prev, pay: { ...prev.pay, currencyTouched: false } }))} />
                </div>
              </div>
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                <div>
                  <label htmlFor="offer-location" className={labelCls}>Work location</label>
                  <input value={form.work_location} onChange={(e) => setOfferField("work_location", e.target.value)}
                    maxLength={150} placeholder="e.g. Pune, India" {...offerInput("work_location")} />
                  <OfferFieldError id="offer-location-error">{offerErrors.work_location}</OfferFieldError>
                </div>
                <div>
                  <label htmlFor="offer-arrangement" className={labelCls}>Working arrangement</label>
                  <select id="offer-arrangement" value={form.work_arrangement} onChange={(e) => setForm((prev) => ({ ...prev, work_arrangement: e.target.value }))} className={field}>
                    <option value="">Select arrangement</option>
                    <option value="onsite">On-site</option>
                    <option value="hybrid">Hybrid</option>
                    <option value="remote">Remote</option>
                  </select>
                </div>
                <div className="sm:col-span-2">
                  <label htmlFor="offer-pattern" className={labelCls}>Working pattern</label>
                  <input value={form.work_pattern} onChange={(e) => setOfferField("work_pattern", e.target.value)}
                    maxLength={200} placeholder="e.g. Mon–Fri, 9:30–18:30" {...offerInput("work_pattern")} />
                  <OfferFieldError id="offer-pattern-error">{offerErrors.work_pattern}</OfferFieldError>
                  {!offerErrors.work_pattern && letterFields.includes("employment.work_pattern")
                    && <p className="mt-1 text-xs text-gray-500">Printed on your offer letter after the hours. Enter the days and times.</p>}
                </div>
                {/* BUG-17: the working terms the offer letter prints are asked for here, not discovered after the offer is made */}
                <div className="sm:col-span-2 grid grid-cols-1 gap-3 sm:grid-cols-3" data-testid="offer-terms">
                  {[
                    ["hours_per_week", "Hours per week", "e.g. 40", "decimal", "Total working hours in a normal week."],
                    ["probation_months", "Probation (months)", "e.g. 6", "numeric", "0 if there is no probation."],
                    ["notice_period_days", "Notice period (days)", "e.g. 30", "numeric", "Notice either side gives to end the job."],
                  ].map(([key, label, ph, mode, hint]) => {
                    const needed = letterFields.includes(OFFER_TERM_FIELDS[key].key);
                    return (
                      <div key={key}>
                        <label htmlFor={OFFER_FIELD_IDS[key]} className={labelCls}>
                          {label}{needed ? <span className="text-rose-500"> *</span> : <span className="font-normal text-gray-400"> (optional)</span>}
                        </label>
                        <input type="number" inputMode={mode} min="0" step={key === "hours_per_week" ? "0.25" : "1"} value={form[key]} placeholder={ph}
                          onChange={(e) => setOfferField(key, e.target.value)} aria-required={needed || undefined} {...offerInput(key)} />
                        <OfferFieldError id={`${OFFER_FIELD_IDS[key]}-error`}>{offerErrors[key]}</OfferFieldError>
                        {!offerErrors[key] && <p className="mt-1 text-xs text-gray-500">{needed ? "Printed on your offer letter. " : ""}{hint}</p>}
                      </div>
                    );
                  })}
                </div>
              </div>

              {/* details only some letters print: asked for when the organisation's letter prints them (HR Admin BUG-2) */}
              {LETTER_ONLY_FIELDS.some(([key, printed]) => letterFields.includes(printed) || form[key]) && (
                <div className="grid grid-cols-1 gap-3 sm:grid-cols-2" data-testid="offer-letter-only-fields">
                  {LETTER_ONLY_FIELDS.filter(([key, printed]) => letterFields.includes(printed) || form[key]).map(([key, , label, type]) => (
                    <div key={key} className={type === "textarea" ? "sm:col-span-2" : ""}>
                      <label htmlFor={LETTER_FIELD_TO_FORM[`offer.${key}`]} className={labelCls}>{label} <span className="font-normal text-gray-400">(printed on your offer letter)</span></label>
                      {type === "textarea"
                        ? <textarea id={LETTER_FIELD_TO_FORM[`offer.${key}`]} rows={2} maxLength={2000} value={form[key]} onChange={(e) => setOfferField(key, e.target.value)} className={field} />
                        : <input id={LETTER_FIELD_TO_FORM[`offer.${key}`]} type="date" value={form[key]} onChange={(e) => setOfferField(key, e.target.value)} className={field} />}
                    </div>
                  ))}
                </div>
              )}

              <div id="offer-pay-fields" className="rounded-xl border border-gray-100 bg-gray-50/50 p-3 sm:p-4">
                <RemunerationFields regions={regions} value={form.pay} lockedType={lockedType} currencyHint={currencyHint}
                  onChange={(pay) => { setForm((prev) => ({ ...prev, pay })); setOfferErrors(({ salary: _drop, ...rest }) => rest); }} />
                <OfferFieldError id="offer-pay-error">{offerErrors.salary}</OfferFieldError>
                {budgetNote && <p role="status" className="mt-1 text-xs font-medium text-amber-700">{budgetNote}</p>}
              </div>

              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                {form.employment_type !== "internship" && (
                  <div>
                    <label htmlFor="offer-equity" className={labelCls}>Equity (%)</label>
                    <input type="number" inputMode="decimal" step="0.01" min="0" max="100" value={form.equity} placeholder="e.g. 0.25"
                      onChange={(e) => setOfferField("equity", e.target.value)} onKeyDown={blockKeys(PERCENT_BLOCKED)} onPaste={pasteOnly(PERCENT_PASTE)}
                      {...offerInput("equity")} />
                    <OfferFieldError id="offer-equity-error">{offerErrors.equity}</OfferFieldError>
                  </div>
                )}
                <div>
                  <label htmlFor="offer-start-date" className={labelCls}>Proposed start date</label>
                  <input type="date" value={form.joining_date} min={minDate("joining_date")}
                    onChange={(e) => setOfferField("joining_date", e.target.value)} {...offerInput("joining_date")} />
                  <OfferFieldError id="offer-start-date-error">{offerErrors.joining_date}</OfferFieldError>
                </div>
                <div>
                  <label htmlFor="offer-deadline" className={labelCls}>Response deadline</label>
                  {/* BUG-15: every date from today on can be picked (capping the calendar at the start date froze it whenever the
                      start date was today); a deadline after the start date is explained here, with a one-click way out */}
                  <input type="date" value={form.response_deadline} min={minDate("response_deadline")}
                    onChange={(e) => setOfferField("response_deadline", e.target.value)} {...offerInput("response_deadline")} />
                  <OfferFieldError id="offer-deadline-error">{offerErrors.response_deadline}</OfferFieldError>
                  {!offerErrors.response_deadline && (form.response_deadline && form.joining_date && form.response_deadline > form.joining_date ? (
                    <p className="mt-1 text-xs text-amber-700" data-testid="offer-deadline-after-start">
                      This is after the proposed start date ({formatDate(form.joining_date)}): the candidate must answer before they start.{" "}
                      <button type="button" className="font-medium text-blue-600 hover:underline" onClick={() => setOfferField("joining_date", form.response_deadline)}>
                        Move the start date to {formatDate(form.response_deadline)}
                      </button>
                    </p>
                  ) : (
                    <p className="mt-1 text-xs text-gray-500">The last day the candidate can accept. Any day from today, on or before the start date.</p>
                  ))}
                </div>
                <div className="flex items-end">
                  <p className="text-xs text-gray-500">{editItem ? `Current status: ${STATUS_LABEL[editItem.status] || editItem.status}. Approval and delivery status are managed in the offer letter workflow.` : "New offers are saved as drafts and approved or issued in the offer letter workflow. If your organization sends offer letters without approval, the letter is generated on save."}</p>
                </div>
              </div>

              <div className="rounded-xl border border-gray-200">
                <button type="button" onClick={() => setShowEntity((v) => !v)} aria-expanded={showEntity} aria-controls="offer-employer-details"
                  className="flex w-full items-start justify-between gap-2 px-4 py-3 text-left">
                  <span className="min-w-0">
                    <span className="flex flex-wrap items-center gap-2 text-sm font-semibold text-gray-800"><Building2 className="h-4 w-4 shrink-0 text-gray-400" /> Employer legal details
                      <span className="text-xs font-normal text-gray-400">{form.pay.remuneration_type === "fee" ? "recommended for fee-based work" : "optional"}</span></span>
                    <span className="mt-0.5 block text-xs font-normal text-gray-500">Your company (the employer), not the candidate. Printed on the offer letter as the party making the offer.</span>
                  </span>
                  <ChevronDown className={`mt-0.5 h-4 w-4 shrink-0 text-gray-400 transition-transform ${showEntity ? "rotate-180" : ""}`} />
                </button>
                {showEntity && (
                  <div id="offer-employer-details" className="border-t border-gray-100 p-3 sm:p-4">
                    <div className="mb-3 flex flex-wrap items-center justify-between gap-2 rounded-lg bg-blue-50/60 px-3 py-2">
                      <p className="text-xs text-gray-600">Fill in the company that will employ or contract this candidate, or copy it from your organization profile.</p>
                      <button type="button" onClick={fillFromOrganization} disabled={!!orgFill?.busy}
                        className="inline-flex shrink-0 items-center gap-1.5 rounded-lg border border-blue-200 bg-white px-2.5 py-1 text-xs font-medium text-blue-700 hover:bg-blue-50 disabled:opacity-50">
                        {orgFill?.busy && <Loader2 className="h-3.5 w-3.5 animate-spin" aria-hidden="true" />}
                        {orgFill?.busy ? "Filling…" : "Use my organization's details"}
                      </button>
                    </div>
                    <EmployerFillMessage result={orgFill} onClose={() => setOrgFill(null)} />
                    <BusinessLookupFields regions={regions} value={form.entity}
                      onChange={(entity) => setForm((prev) => ({ ...prev, entity, entityCountryTouched: prev.entityCountryTouched || entity.entity_country !== prev.entity.entity_country }))} />
                  </div>
                )}
              </div>

              <div>
                <label className={labelCls}>Notes</label>
                <textarea value={form.notes} onChange={(e) => setForm({ ...form, notes: e.target.value })} className={field} rows={3} />
              </div>
              {formError && <div className="rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-700">{formError}</div>}
            </div>
            <div className="flex flex-wrap justify-end gap-2 border-t border-gray-100 px-4 py-3 sm:px-6 sm:py-4">
              <SecondaryButton onClick={() => setShowModal(false)}>Cancel</SecondaryButton>
              <PrimaryButton onClick={handleSave} disabled={saving}>
                {saving && <Loader2 className="h-4 w-4 animate-spin" />}{editItem ? "Update" : "Create"}
              </PrimaryButton>
            </div>
          </div>
        </div>
      )}

      {/* The document engine owns rendering, approval, issue, and PDF download. */}
      {showPreview && previewOffer && (
        <div className="fixed inset-0 z-60 flex items-center justify-center bg-black/60 p-4 sm:p-6">
          <div role="dialog" aria-modal="true" aria-label={`Offer documents for ${previewOffer.candidate_name}`} className="flex max-h-[95vh] w-full max-w-6xl flex-col rounded-2xl border border-slate-200 bg-white shadow-2xl">
            <div className="flex items-center justify-between gap-4 border-b border-slate-200 px-5 py-4">
              <div>
                <h2 className="text-lg font-semibold text-slate-900">Offer documents · {previewOffer.candidate_name}</h2>
                <p className="text-xs text-slate-500">{previewOffer.position}</p>
              </div>
              <button onClick={closePreview} aria-label="Close" className="-m-1.5 p-1.5 text-slate-400 hover:text-slate-600"><X className="h-5 w-5" /></button>
            </div>
            <div className="grid min-h-0 flex-1 gap-5 overflow-y-auto p-5 lg:grid-cols-[minmax(0,1fr)_20rem]">
              <div className="space-y-4">
                {letterState.error && <div role="alert" className="rounded-lg border border-red-200 bg-red-50 p-3 text-sm text-red-700">{letterState.error}</div>}
                {sentNow?.offerId === previewOffer.id && <OfferSentCard sent={sentNow} />}
                {letterState.loading || busyId === previewOffer.id ? (
                  <OfferLetterLoading candidateName={previewOffer.candidate_name}
                    title={busyId === previewOffer.id ? "Updating the offer letter" : "Preparing the offer letter"} />
                ) : letterEditing ? (
                  <OfferLetterPage key={previewOffer.id} offerId={previewOffer.id} onDone={letterEdited} onClose={() => setLetterEditing(false)} onDirty={noteTyped}
                    approved={letterState.data?.status === "approved" && Boolean(letterState.readiness?.steps?.some((s) => s.key === "approval" && s.detail === "Approved."))} />
                ) : letterState.data?.letter ? (
                  <div className="space-y-2">
                    <OfferLetterEditBar edit={letterState.data.letter_edit} onEdit={() => setLetterEditing(true)} />
                    {letterState.data.letter.release_mode === "STARTER_PREVIEW" && (
                      <p className="rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-xs font-medium text-amber-900">
                        This is a preview. Choose Send to candidate to make the final letter and email it.
                      </p>
                    )}
                    {letterState.data.letter.release_mode === "OFFER_STARTER" && (
                      <p className="rounded-lg border border-blue-200 bg-blue-50 px-3 py-2 text-xs font-medium text-blue-900">
                        This letter is ready to send.
                      </p>
                    )}
                    <SandboxedHtmlPreview html={letterState.html} title={`Offer letter for ${previewOffer.candidate_name}`} height="min(65vh, 720px)" />
                  </div>
                ) : letterState.draftPreview?.html ? (
                  <div className="space-y-2">
                    <OfferLetterEditBar edit={letterState.data?.letter_edit} onEdit={() => setLetterEditing(true)} />
                    <p className="rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-xs font-medium text-amber-900">
                      This is a preview. Choose Send to candidate to make the final letter and email it.
                    </p>
                    <SandboxedHtmlPreview html={letterState.draftPreview.html} title={`Draft offer letter for ${previewOffer.candidate_name}`} height="min(65vh, 720px)" />
                  </div>
                ) : (
                  <div className="flex min-h-56 items-center justify-center rounded-xl border border-dashed border-gray-200 bg-gray-50 p-6 text-center text-sm text-gray-500">
                    No offer letter has been generated yet.
                  </div>
                )}
                {letterState.data?.documents?.length > 0 && (
                  <OfferDocumentHistory documents={letterState.data.documents} />
                )}
              </div>
              <aside className="space-y-4">
                <section className="rounded-xl border border-gray-200 p-4">
                  <h3 className="font-semibold text-gray-900">Offer status</h3>
                  <div className="mt-3 space-y-2 text-sm text-gray-600">
                    <p>Offer: <strong className="capitalize text-gray-900">{letterState.data?.status || previewOffer.status}</strong></p>
                    <p>Letter: <strong className="text-gray-900">{letterStatusText(letterState.data?.letter?.status) || "Not made yet"}</strong></p>
                    {letterState.data?.approved_at && <p>Approved: {formatDate(letterState.data.approved_at)}</p>}
                    {letterState.data?.issued_at && <p>Issued: {formatDate(letterState.data.issued_at)}</p>}
                    {letterState.data?.decline_reason && <p>Decline reason: {letterState.data.decline_reason}</p>}
                  </div>
                  {letterState.data?.letter?.id && ["ISSUED", "EXECUTED"].includes(letterState.data.letter.status) && (
                    <button type="button" onClick={downloadLetter} disabled={documentDownloadBusy} className="mt-3 inline-flex items-center gap-2 rounded-lg border border-gray-200 px-3 py-2 text-sm font-medium text-gray-700 hover:bg-gray-50 disabled:opacity-50">
                      {documentDownloadBusy ? <Loader2 className="h-4 w-4 animate-spin" /> : <FileText className="h-4 w-4" />} Download issued PDF
                    </button>
                  )}
                </section>
                {!letterEditing && letterState.readiness?.missing_details?.length > 0 && !["ISSUED", "EXECUTED"].includes(letterState.data?.letter?.status) && (
                  <LetterMissingDetails items={signerHere(letterState.readiness.missing_details, letterState.data?.letter_edit?.can_sign)} onFill={fillLetterDetail} onSaveValues={saveLetterValues} />
                )}
                {letterState.data?.letter_edit?.can_sign && !letterEditing && (
                  <OfferLetterSignature key={previewOffer.id} offerId={previewOffer.id} focusKey={signerFocus} onSaved={letterSigned} />
                )}
                {letterState.readiness && !letterState.data?.letter && (
                  <section className="rounded-xl border border-gray-200 p-4">
                    <h3 className="mb-2 font-semibold text-gray-900">What the letter needs</h3>
                    <LetterReadiness readiness={letterState.readiness} onSetup={setSetupCountry} />
                  </section>
                )}
                {letterState.readiness?.conflicts?.length > 0 && !["ISSUED", "EXECUTED"].includes(letterState.data?.letter?.status) && (
                  <section role="alert" className="rounded-xl border border-amber-300 bg-amber-50 p-4">
                    <h3 className="font-semibold text-amber-900">The letter and the offer do not agree</h3>
                    <ul className="mt-2 space-y-1.5 text-sm text-amber-900">{letterState.readiness.conflicts.map((c) => <li key={c}>{c}</li>)}</ul>
                  </section>
                )}
                {letterState.preflight && !letterState.readiness?.ready && !letterState.data?.issued_at && (letterState.preflight.selection_blocked || letterReasons(letterState).length > 0) && (
                  <section className="rounded-xl border border-gray-200 p-4">
                    <h3 className="font-semibold text-gray-900">Still needed for the letter</h3>
                    {letterState.preflight.selection_blocked && <p className="mt-2 text-sm text-amber-700">{letterState.preflight.selection_blocked}</p>}
                    {letterState.preflight.preflight && (
                      <>
                        {letterReasons(letterState).length > 0 && (
                          <ul className="mt-2 list-disc space-y-1 pl-5 text-xs text-gray-600">{letterReasons(letterState).map((reason) => <li key={reason}>{typeof docApi.reasonText === "function" ? docApi.reasonText(reason) : reason}</li>)}</ul>
                        )}
                      </>
                    )}
                  </section>
                )}
                {Array.isArray(previewOffer.conditions) && previewOffer.conditions.length > 0 && (
                  <section className="rounded-xl border border-gray-200 p-4">
                    <h3 className="font-semibold text-gray-900">Offer conditions</h3>
                    <ul className="mt-2 space-y-2 text-sm">
                      {previewOffer.conditions.map((condition, index) => (
                        <li key={`${condition.type || condition.name || index}-${index}`} className="flex items-center justify-between gap-2">
                          <span className="text-gray-600">{condition.label || condition.description || condition.type || condition.name || `Condition ${index + 1}`} · {condition.status || (condition.cleared ? "cleared" : "pending")}</span>
                          {!condition.cleared && condition.status !== "cleared" && <button type="button" onClick={() => clearCondition(index)} className="text-xs font-medium text-blue-700 hover:underline">Clear</button>}
                        </li>
                      ))}
                    </ul>
                  </section>
                )}
                {!letterState.loading && letterState.data && !letterEditing && (
                  <section className="space-y-2 rounded-xl border border-gray-200 p-4">
                    <h3 className="font-semibold text-gray-900">Actions</h3>
                    {!letterState.data?.approved_at && !letterState.data?.issued_at && letterState.data?.status !== "approved"
                      && !CLOSED.includes(letterState.data?.status || previewOffer.status) && (letterState.data?.needs_other_approver ? (
                      <p data-testid="offer-needs-other-approver" className="rounded-lg border border-amber-200 bg-amber-50 p-3 text-sm text-amber-900">
                        You prepared this offer, so another admin or HR admin must approve it. They sign in, open this offer and choose Approve offer. After that you can send it.
                      </p>
                    ) : (
                      <button type="button" onClick={() => setWorkflowForm((prev) => ({ ...prev, mode: "approve" }))} className="flex w-full items-center justify-center gap-2 rounded-lg bg-blue-600 px-3 py-2 text-sm font-medium text-white hover:bg-blue-700">
                        <ShieldCheck className="h-4 w-4" /> Approve offer
                      </button>
                    ))}
                    {(letterState.data?.status === "approved" || letterState.data?.status === "APPROVED"
                      || letterState.readiness?.steps?.some((step) => step.key === "approval" && step.automatic)) && !letterState.data?.letter && (
                      <button type="button" onClick={() => manageLetter(() => generateOfferLetter(previewOffer.id), "Offer letter generated.")} disabled={Boolean(busyId)} className="w-full rounded-lg border border-blue-200 px-3 py-2 text-sm font-medium text-blue-700 hover:bg-blue-50 disabled:opacity-50">Make the letter</button>
                    )}
                    {(letterState.data?.status === "approved"
                      || letterState.readiness?.steps?.some((step) => step.key === "approval" && step.automatic))
                      && !letterState.data?.issued_at
                      && !["ISSUED", "EXECUTED"].includes(letterState.data?.letter?.status)
                      && !CLOSED.includes(letterState.data?.status || previewOffer.status) && (
                      <button type="button" onClick={() => manageLetter(() => sendOfferLetter(previewOffer.id), "Offer letter sent. A secure signing link was emailed to the candidate.", { sends: true })} disabled={Boolean(busyId) || Boolean(missingToSend(letterState.readiness))}
                        aria-describedby={missingToSend(letterState.readiness) ? "offer-send-blocked" : undefined}
                        className="w-full rounded-lg bg-emerald-600 px-3 py-2 text-sm font-medium text-white hover:bg-emerald-700 disabled:cursor-not-allowed disabled:bg-gray-200 disabled:text-gray-500">{busyId === previewOffer.id ? "Working on it…" : "Send to candidate"}</button>
                    )}
                    {missingToSend(letterState.readiness) && !letterState.data?.issued_at && !["ISSUED", "EXECUTED"].includes(letterState.data?.letter?.status)
                      && !CLOSED.includes(letterState.data?.status || previewOffer.status) && (
                      <p id="offer-send-blocked" className="text-xs font-medium text-amber-800">{missingToSend(letterState.readiness)}</p>
                    )}
                    {["ISSUED"].includes(letterState.data?.letter?.status)
                      && !CLOSED.includes(letterState.data?.status || previewOffer.status) && (
                      <button type="button" onClick={() => manageLetter(() => resendOfferLetter(previewOffer.id), "A fresh signing link was emailed to the candidate.")} disabled={Boolean(busyId)} className="w-full rounded-lg border border-blue-200 px-3 py-2 text-sm font-medium text-blue-700 hover:bg-blue-50 disabled:opacity-50">Resend signing link</button>
                    )}
                    {letterState.data?.letter && !["HUMAN_APPROVED", "ISSUED", "EXECUTED"].includes(letterState.data.letter.status)
                      && !busyId && !["RENDERED_DRAFT", "CANCELLED", "SUPERSEDED"].includes(letterState.data.letter.status) && (
                      <p className="text-xs text-amber-700">Letter: {letterStatusText(letterState.data.letter.status) || "in progress"}. Complete any remaining document approvals in Generated Documents.</p>
                    )}
                    {letterState.data?.letter && ["ISSUED", "EXECUTED"].includes(letterState.data.letter.status) && !WITHDRAW_BLOCKED.includes(letterState.data.status) && (
                      <button type="button" onClick={() => setWorkflowForm((prev) => ({ ...prev, mode: "amend" }))} className="w-full rounded-lg border border-gray-200 px-3 py-2 text-sm font-medium text-gray-700 hover:bg-gray-50">Amend issued offer</button>
                    )}
                    {!WITHDRAW_BLOCKED.includes(letterState.data.status || previewOffer.status) && (
                      <button type="button" onClick={() => setWorkflowForm((prev) => ({ ...prev, mode: "withdraw" }))} className="w-full rounded-lg border border-red-200 px-3 py-2 text-sm font-medium text-red-700 hover:bg-red-50">Request withdrawal</button>
                    )}
                    {workflowForm.mode && (
                      <form onSubmit={submitWorkflow} className="mt-3 space-y-3 border-t border-gray-100 pt-3">
                        {workflowForm.mode === "approve" && (
                          <>
                            <label className="block text-xs font-medium text-gray-600">Approval comment (optional)
                              <textarea value={workflowForm.comment} onChange={(e) => setWorkflowForm({ ...workflowForm, comment: e.target.value })} maxLength={2000} rows={2} className="mt-1 w-full rounded-lg border border-gray-200 px-3 py-2 text-sm" />
                            </label>
                            <p className="text-xs text-gray-500">Someone other than the person who prepared the offer must approve it.</p>
                            <button type="submit" disabled={Boolean(busyId)} className="w-full rounded-lg bg-blue-600 px-3 py-2 text-sm font-medium text-white disabled:opacity-50">Confirm approval</button>
                          </>
                        )}
                        {workflowForm.mode === "amend" && (
                          <>
                            <div>
                              <label htmlFor="amend-position" className="mb-1 block text-xs font-medium text-gray-600">Position</label>
                              <StructureInput kind="position" id="amend-position" value={workflowForm.position} maxLength={150} onChange={(v) => setWorkflowForm((f) => ({ ...f, position: v }))} className="w-full rounded-lg border border-gray-200 px-3 py-2 text-sm" />
                            </div>
                            <label className="block text-xs font-medium text-gray-600">Salary<input type="number" min="0" value={workflowForm.salary} onChange={(e) => setWorkflowForm({ ...workflowForm, salary: e.target.value })} className="mt-1 w-full rounded-lg border border-gray-200 px-3 py-2 text-sm" /></label>
                            <label className="block text-xs font-medium text-gray-600">Currency<input value={workflowForm.currency} onChange={(e) => setWorkflowForm({ ...workflowForm, currency: e.target.value })} maxLength={3} className="mt-1 w-full rounded-lg border border-gray-200 px-3 py-2 text-sm" /></label>
                            <label className="block text-xs font-medium text-gray-600">Start date<input type="date" value={workflowForm.joining_date} onChange={(e) => setWorkflowForm({ ...workflowForm, joining_date: e.target.value })} className="mt-1 w-full rounded-lg border border-gray-200 px-3 py-2 text-sm" /></label>
                            <p className="text-xs text-amber-700">An amendment creates a new draft offer that needs approval and a new letter.</p>
                            <button type="submit" disabled={Boolean(busyId)} className="w-full rounded-lg bg-blue-600 px-3 py-2 text-sm font-medium text-white disabled:opacity-50">Create amendment draft</button>
                          </>
                        )}
                        {workflowForm.mode === "withdraw" && (
                          <>
                            <label className="block text-xs font-medium text-gray-600">Reason
                              <select value={workflowForm.category} onChange={(e) => setWorkflowForm({ ...workflowForm, category: e.target.value })} className="mt-1 w-full rounded-lg border border-gray-200 px-3 py-2 text-sm">
                                <option value="condition_not_met">Condition not met</option><option value="role_cancelled">Role cancelled</option><option value="candidate_request">Candidate request</option><option value="other">Other</option>
                              </select>
                            </label>
                            <label className="block text-xs font-medium text-gray-600">Reviewed statement for the candidate
                              <textarea required maxLength={4000} value={workflowForm.statement} onChange={(e) => setWorkflowForm({ ...workflowForm, statement: e.target.value })} rows={3} className="mt-1 w-full rounded-lg border border-gray-200 px-3 py-2 text-sm" />
                            </label>
                            <label className="block text-xs font-medium text-gray-600">Condition {workflowForm.category === "condition_not_met" ? "*" : "(if applicable)"}<input required={workflowForm.category === "condition_not_met"} maxLength={300} value={workflowForm.condition} onChange={(e) => setWorkflowForm({ ...workflowForm, condition: e.target.value })} className="mt-1 w-full rounded-lg border border-gray-200 px-3 py-2 text-sm" /></label>
                            {letterState.data.status === "accepted" && <p className="text-xs text-amber-700">This offer was accepted. Record the legal-review outcome for the withdrawal request.</p>}
                            <label className="flex items-center gap-2 text-xs text-gray-600"><input type="checkbox" checked={workflowForm.legal_review_completed} onChange={(e) => setWorkflowForm({ ...workflowForm, legal_review_completed: e.target.checked })} /> Legal review completed</label>
                            <p className="text-xs text-amber-700">The withdrawal is not final until its notice has been approved and issued.</p>
                            <button type="submit" disabled={Boolean(busyId)} className="w-full rounded-lg bg-red-600 px-3 py-2 text-sm font-medium text-white disabled:opacity-50">Request withdrawal notice</button>
                          </>
                        )}
                        <button type="button" onClick={() => setWorkflowForm((prev) => ({ ...prev, mode: "" }))} className="w-full rounded-lg border border-gray-200 px-3 py-2 text-sm text-gray-600">Cancel</button>
                      </form>
                    )}
                  </section>
                )}
              </aside>
            </div>
          </div>
        </div>
      )}
    </RecruitmentLayout>
  );
}


// ── right-hand detail panel ──────────────────────────────────────────────────────────────────────────────────────────
/** Every value the offer letter would print empty, named, with where it is filled. Required ones stop the letter being sent. */
/** What "Use my organization's details" did (HR Admin BUG-1/6): a clear success message naming what was filled and what is
 *  still to enter, in the words of the chosen country (ZIP code, PIN code, Postcode…). */
export function EmployerFillMessage({ result, onClose }) {
  if (!result || result.busy) return null;
  const ok = !!result.ok;
  return (
    <div role={ok ? "status" : "alert"} data-testid="employer-fill-message"
      className={`mb-3 flex items-start gap-2.5 rounded-lg border px-3 py-2.5 text-sm ${ok ? "border-emerald-300 bg-emerald-50 text-emerald-900" : "border-rose-200 bg-rose-50 text-rose-800"}`}>
      {ok ? <CheckCircle2 className="mt-0.5 h-5 w-5 shrink-0 text-emerald-600" aria-hidden="true" /> : <AlertCircle className="mt-0.5 h-5 w-5 shrink-0 text-rose-600" aria-hidden="true" />}
      <div className="min-w-0 flex-1">
        <p className="font-semibold">{ok ? "Your organization's details were added." : result.error}</p>
        {ok && <p className="mt-0.5 text-xs">Filled in: {result.filled.join(", ")}.</p>}
        {ok && result.missing.length > 0 && <p className="mt-0.5 text-xs font-medium text-amber-800">Not in your organization's profile, please enter: {result.missing.join(", ")}.</p>}
      </div>
      <button type="button" onClick={onClose} aria-label="Dismiss message" className="-m-1 shrink-0 rounded p-1 opacity-70 hover:opacity-100"><X className="h-4 w-4" /></button>
    </div>
  );
}

/** Why the letter cannot be sent yet ("" when nothing it needs is missing): the details listed under "Required before sending". */
/** The signatory and signature are filled in on the card in this window, by the people who may sign. */
const SIGNER_DETAILS = ["employer.signature", "employer.signatory_name", "employer.signatory_title"];
export function signerHere(items, canSign) {
  return canSign ? items.map((i) => (SIGNER_DETAILS.includes(i.key) ? { ...i, action: "letter_signer", where: "Company signature, below" } : i)) : items;
}

export function missingToSend(readiness) {
  const required = (readiness?.missing_details || []).filter((d) => d.level === "required");
  if (!required.length) return "";
  return required.length === 1
    ? `Fill in before sending: ${required[0].label}.`
    : `Fill in the ${required.length} required details listed above before sending.`;
}

/** Every letter made for the offer, newest first, told apart by its version, when it was made and its document number. */
export function OfferDocumentHistory({ documents }) {
  const versions = {};
  const rows = [...documents].reverse().map((doc) => {
    const name = doc.title || doc.canonical_id || "Document";
    versions[name] = (versions[name] || 0) + 1;
    return { doc, name, version: versions[name] };
  }).reverse();
  const madeAt = (value) => {                       // the server's times are UTC; one without a zone says so here
    if (!value) return "";
    const text = String(value);
    return formatDateTime(/(Z|[+-]\d{2}:?\d{2})$/i.test(text) ? text : `${text}Z`);
  };
  return (
    <section className="rounded-xl border border-gray-200 p-4">
      <h3 className="font-semibold text-gray-900">Document history</h3>
      <ul className="mt-2 divide-y divide-gray-100 text-sm">
        {rows.map(({ doc, name, version }, index) => (
          <li key={doc.id} className="flex flex-wrap items-start justify-between gap-x-3 gap-y-1 py-2">
            <span className="flex min-w-0 items-start gap-1.5">
              <FileText className="mt-0.5 h-4 w-4 shrink-0 text-gray-400" aria-hidden="true" />
              <span className="min-w-0">
                <span className="block text-gray-900">{name} · <strong className="font-semibold">Version {version}</strong>{index === 0 && rows.length > 1 ? " (latest)" : ""}</span>
                <span className="block text-xs text-gray-500">{[doc.created_at && `Created ${madeAt(doc.created_at)}`, doc.document_number].filter(Boolean).join(" · ")}</span>
              </span>
            </span>
            <span className="text-xs font-medium text-gray-500">{letterStatusText(doc.status)}</span>
          </li>
        ))}
      </ul>
    </section>
  );
}

/** "Working Days and Timings" / "WORKING_DAYS" -> "Working days and timings": the name of the box a spot is typed in. */
function spotName(own) {
  const text = String(own || "").replace(/_/g, " ").replace(/\s+/g, " ").trim();
  return text.split(" ").map((w, i) => {
    if (i > 0 && /^[A-Z][a-z]+$/.test(w)) return w.toLowerCase();
    if (/_/.test(own) && /^[A-Z]{4,}$/.test(w)) return i ? w.toLowerCase() : w[0] + w.slice(1).toLowerCase();
    return i ? w : w.charAt(0).toUpperCase() + w.slice(1);
  }).join(" ");
}

/** "…bonus of up to [Percentage]% of your…": the spot's sentence with the spot itself marked. */
function SpotSnippet({ snippet, own }) {
  const mark = `[${own}]`;
  const at = (snippet || "").indexOf(mark);
  if (at < 0) return <span>{snippet}</span>;
  return (
    <span>
      {snippet.slice(0, at)}
      <mark className="rounded bg-amber-200/70 px-0.5 font-semibold text-amber-950">{mark}</mark>
      {snippet.slice(at + mark.length)}
    </span>
  );
}

const OTHER = "__other__";

/**
 * The spots of the organisation's own letter that no detail of the offer fills ("[Percentage]% of your base salary",
 * "[monthly / bi-weekly]"): typed in right here, for this offer, or once for every offer letter. Saving makes the letter
 * again with them.
 */
export function LetterSpotFields({ spots, onSave }) {
  const [values, setValues] = useState({});
  const [other, setOther] = useState({});            // spots with choices where "Something else" was picked
  const [every, setEvery] = useState({});
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const typed = spots.filter((sp) => (values[sp.key] || "").trim());
  const save = async (event) => {
    event.preventDefault();
    if (!typed.length || !onSave) return;
    setBusy(true); setError("");
    try {
      const payload = Object.fromEntries(typed.map((sp) => [sp.key, values[sp.key].trim()]));
      await onSave(payload, typed.filter((sp) => every[sp.key]).map((sp) => sp.key));
      setValues({}); setOther({}); setEvery({});
    } catch (e) {
      setError(e?.message || "These could not be saved. Try again.");
    } finally {
      setBusy(false);
    }
  };
  return (
    <form onSubmit={save} data-testid="offer-letter-spot-fields" className="mt-3 rounded-lg border border-amber-200 bg-white p-3">
      <p className="text-xs font-semibold uppercase tracking-wide text-amber-900">Type these into your letter</p>
      <p className="text-xs text-gray-600">Nothing on the offer fills these spots of your letter. What you type is used for this offer only, unless you tick “Every offer letter”.</p>
      <ul className="mt-2 space-y-3">
        {spots.map((sp) => {
          const id = `spot-${sp.key.replace(/[^a-z0-9]+/gi, "-")}`;
          const choices = sp.choices || [];
          const useSelect = choices.length > 0 && !other[sp.key];
          return (
            <li key={sp.key} className="space-y-1.5">
              <label htmlFor={id} className="block">
                <span className="block text-sm font-medium text-gray-900">{spotName(sp.own)}</span>
                <span className="block text-xs leading-relaxed text-gray-600">In the letter: <SpotSnippet snippet={sp.snippet} own={sp.own} /></span>
              </label>
              {useSelect ? (
                <select id={id} value={values[sp.key] || ""} disabled={busy}
                  onChange={(e) => {
                    if (e.target.value === OTHER) { setOther((o) => ({ ...o, [sp.key]: true })); setValues((v) => ({ ...v, [sp.key]: "" })); return; }
                    setValues((v) => ({ ...v, [sp.key]: e.target.value }));
                  }}
                  className="w-full rounded-lg border border-gray-300 bg-white px-2.5 py-1.5 text-sm focus:border-blue-400 focus:outline-none focus:ring-2 focus:ring-blue-100">
                  <option value="">Choose…</option>
                  {choices.map((c) => <option key={c} value={c}>{c}</option>)}
                  <option value={OTHER}>Something else…</option>
                </select>
              ) : (
                <input id={id} type="text" value={values[sp.key] || ""} maxLength={300} disabled={busy}
                  placeholder={sp.example ? `Example: ${sp.example}` : `Type the ${spotName(sp.own).toLowerCase()}`} autoFocus={Boolean(other[sp.key])}
                  onChange={(e) => setValues((v) => ({ ...v, [sp.key]: e.target.value }))}
                  className="w-full rounded-lg border border-gray-300 bg-white px-2.5 py-1.5 text-sm focus:border-blue-400 focus:outline-none focus:ring-2 focus:ring-blue-100" />
              )}
              <label className="flex items-center gap-1.5 text-[11px] text-gray-600">
                <input type="checkbox" checked={Boolean(every[sp.key])} disabled={busy} onChange={(e) => setEvery((x) => ({ ...x, [sp.key]: e.target.checked }))}
                  className="h-3.5 w-3.5 rounded border-gray-300 text-blue-600" />
                Every offer letter (the same words for everyone)
              </label>
            </li>
          );
        })}
      </ul>
      {error && <p role="alert" className="mt-2 text-xs font-medium text-rose-700">{error}</p>}
      <button type="submit" disabled={busy || !typed.length}
        className="mt-3 inline-flex w-full items-center justify-center gap-1.5 rounded-lg bg-blue-600 px-3 py-2 text-sm font-semibold text-white hover:bg-blue-700 disabled:opacity-50">
        {busy ? <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" /> : <CheckCircle2 className="h-4 w-4" aria-hidden="true" />}
        {busy ? "Saving and updating the letter…" : typed.length && typed.length < spots.length ? `Save ${typed.length} of ${spots.length} and update the letter` : "Save and update the letter"}
      </button>
    </form>
  );
}

export function LetterMissingDetails({ items, onFill, onSaveValues }) {
  const spots = items.filter((i) => i.action === "letter_value" && i.spot).map((i) => i.spot);
  const required = items.filter((i) => i.level === "required" && !(i.action === "letter_value" && i.spot));
  const recommended = items.filter((i) => i.level !== "required");
  const blocking = required.length + spots.length;
  const group = (list, title, note) => list.length > 0 && (
    <div className="mt-3">
      <p className="text-xs font-semibold uppercase tracking-wide text-amber-900">{title}</p>
      {note && <p className="text-xs text-amber-800">{note}</p>}
      <ul className="mt-1.5 space-y-2.5">
        {list.map((i) => (
          <li key={i.key} className="flex items-start justify-between gap-3 text-sm">
            <span className="min-w-0">
              <span className="block font-medium text-gray-900">{i.label}</span>
              <span className="block text-xs text-gray-600">In: {i.where}</span>
            </span>
            {i.action && onFill ? (
              <button type="button" onClick={() => onFill(i)} aria-label={`Fill in ${i.label}`}
                className="inline-flex shrink-0 items-center gap-1 whitespace-nowrap rounded-lg border border-amber-300 bg-white px-2.5 py-1 text-xs font-semibold text-blue-700 hover:bg-blue-50">
                Fill in →
              </button>
            ) : i.href ? (
              <NavLink to={i.href} aria-label={`Fill in ${i.label}`}
                className="inline-flex shrink-0 items-center gap-1 whitespace-nowrap rounded-lg border border-amber-300 bg-white px-2.5 py-1 text-xs font-semibold text-blue-700 hover:bg-blue-50">
                Fill in →
              </NavLink>
            ) : null}
          </li>
        ))}
      </ul>
    </div>
  );
  return (
    <section role="alert" data-testid="offer-letter-missing-details" className="overflow-hidden rounded-xl border border-amber-300 bg-amber-50/70">
      <div aria-hidden="true" className="h-1 bg-gradient-to-r from-amber-500 via-amber-300 to-transparent" />
      <div className="p-4">
        <div className="flex items-start gap-3">
          <AlertCircle className="mt-0.5 h-5 w-5 shrink-0 text-amber-600" aria-hidden="true" />
          <div className="min-w-0">
            <h3 className="font-semibold text-gray-900">
              {blocking ? "Information missing from this offer letter" : "Some details would print blank in this offer letter"}
            </h3>
            <p className="text-sm text-gray-700">
              {blocking
                ? `The letter cannot be sent until ${blocking === 1 ? "this detail is" : `these ${blocking} details are`} filled in.${required.length ? " Details of the offer are filled in on the offer; the letter is then made again." : ""}`
                : "The letter can be sent, but these details would be left blank. Fill them in for a complete letter."}
            </p>
          </div>
        </div>
        {spots.length > 0 && <LetterSpotFields key={spots.map((sp) => sp.key).join("|")} spots={spots} onSave={onSaveValues} />}
        {group(required, "Required before sending")}
        {group(recommended, "Recommended", required.length ? "Otherwise printed as a blank." : "")}
      </div>
    </section>
  );
}

/** What the offer letter still needs, every prerequisite at once, each with a link to where it is fixed. */
const SETUP_STEPS = ["entity", "signatory", "pack", "template", "clauses"];

function LetterReadiness({ readiness, onSetup }) {
  const steps = readiness?.steps || [];
  const open = steps.filter((st) => !st.ok && !st.automatic && !st.preview_only).length;
  const automatic = steps.filter((st) => !st.ok && st.automatic && !st.preview_only).length;
  const automaticSetup = steps.some((st) => !st.ok && st.automatic && SETUP_STEPS.includes(st.key));
  const setupHelps = onSetup && steps.some((st) => !st.ok && !st.automatic && !st.preview_only && SETUP_STEPS.includes(st.key));
  return (
    <div className="rounded-xl border border-amber-200 bg-amber-50/60 p-3">
      {readiness.draft_preview_available && (
        <p className="mb-3 rounded-lg border border-blue-200 bg-blue-50 px-3 py-2 text-xs text-blue-900">
          Automatic draft previews are enabled for {readiness.draft_preview_countries.join(", ")}. They use the offer and organization details, but are not legally released and cannot be issued or sent.
        </p>
      )}
      <p className="text-xs font-medium text-amber-800">
        {readiness.draft_preview_available && open === 0 && automatic === 0 ? "Draft preview available · not issuable"
          : open ? `${open} thing${open === 1 ? "" : "s"} to set up before ${readiness.canonical_id || "the letter"} can be generated`
          : automatic ? `${automatic} setup step${automatic === 1 ? "" : "s"} will run when you generate ${readiness.canonical_id || "the letter"}`
            : "Ready to generate"}
      </p>
      <ul className="mt-2 space-y-2">
        {steps.map((st) => (
          <li key={st.key} className="flex gap-2 text-xs">
            {st.preview_only ? <Eye className="mt-0.5 h-4 w-4 shrink-0 text-blue-600" aria-label="Preview only" />
              : st.ok ? <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-emerald-600" aria-label="Done" />
              : st.automatic ? <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-blue-600" aria-label="Automatic" />
              : <XCircle className="mt-0.5 h-4 w-4 shrink-0 text-rose-500" aria-label="Missing" />}
            <span className="min-w-0">
              <span className="font-medium text-gray-900">{st.label}{st.automatic ? " · Automatic" : st.preview_only ? " · Draft preview only" : ""}</span>
              <span className="block text-gray-600">{st.detail}</span>
              {st.fix && <NavLink to={st.fix.href} className="font-medium text-blue-600 hover:underline">{st.fix.label} →</NavLink>}
            </span>
          </li>
        ))}
      </ul>
      {automaticSetup && readiness.auto_setup_available && (
        <p className="mt-3 text-xs text-blue-900">Generating will activate the unchanged starter wording for this work country. Your generation request is recorded as the organization’s attestation.</p>
      )}
      {setupHelps && (
        <button type="button" onClick={() => onSetup(readiness.work_country || "")}
          className="mt-3 inline-flex items-center gap-2 rounded-xl bg-blue-600 px-3 py-2 text-xs font-semibold text-white hover:bg-blue-700">
          <ShieldCheck className="h-4 w-4" /> Set up your offer letter in Recruitment Settings
        </button>
      )}
    </div>
  );
}

/** The confirmation that an offer letter reached the candidate (kept as the offer's "Sent" tab). */
export function OfferSentCard({ sent, openedAt }) {
  return (
    <div role="status" data-testid="offer-sent-card"
      className="flex items-start gap-3 rounded-2xl border border-emerald-200 bg-gradient-to-br from-emerald-50 to-white p-4">
      <span className="grid h-10 w-10 shrink-0 place-items-center rounded-full bg-emerald-600 text-white shadow-sm shadow-emerald-200">
        <CheckCircle2 className="h-5 w-5" aria-hidden="true" />
      </span>
      <div className="min-w-0 text-sm">
        <p className="font-semibold text-emerald-900">Offer letter sent successfully</p>
        <p className="mt-0.5 break-words text-emerald-800">
          {sent?.name || "The candidate"} was emailed a secure link to review and sign the offer letter
          {sent?.email ? <> at <span className="font-medium">{sent.email}</span></> : null}.
        </p>
        <p className="mt-1 text-xs text-emerald-700">
          {sent?.at && sent.at !== true ? `Sent ${formatDate(sent.at)} · ${relativeTime(sent.at)}` : "Sent"}
          {openedAt ? ` · Opened ${relativeTime(openedAt)}` : " · Not opened yet"}
        </p>
      </div>
    </div>
  );
}

function OfferDetail({ offer: o, detail, tab, onTab, onClose, info, departmentName, managerName, delivery, approvedByName, onSetup, busy, onPreview, onEdit, onSend, onResend, onWithdraw, onAmend }) {
  const cand = info.cand;
  const mine = detail.id === o.id;
  const doc = mine ? detail.doc : null;
  const timeline = mine ? detail.timeline : [];
  const letter = doc?.letter || null;
  const letterStatus = letter?.status || "";
  const issuedAt = doc?.issued_at || o.issued_at || letter?.issued_at;
  const issued = Boolean(issuedAt || ["ISSUED", "EXECUTED"].includes(letterStatus));
  const statusOffer = issued && !CLOSED.includes(o.status)
    ? { ...o, status: o.status === "approved" ? "pending" : o.status, issued_at: issuedAt || o.issued_at || true }
    : o;
  const st = offerStatus(statusOffer);
  // Approval is waived by the organization setting "offer letters without approval": the letter records an
  // approval_waived event, or the offer was approved by the person who prepared it (separation of duties forbids that
  // for a normal approval, so only the automatic waiver path produces it).
  const waived = timeline.some((e) => e.event_type === "approval_waived")
    || Boolean(o.approved_by && o.created_by && o.approved_by === o.created_by);
  const approvedAt = doc?.approved_at || o.approved_at;
  const typeLabel = EMPLOYMENT_TYPES.find((t) => t.value === o.employment_type)?.label;
  const department = departmentName || info.req?.department || "";
  const location = o.work_location || o.entity_city || info.req?.location || "";
  const components = Array.isArray(o.components) ? o.components.filter((c) => c && c.label) : [];
  const sentAt = delivery?.sent_at || issuedAt || (letterStatus === "ISSUED" ? letter?.status_changed_at : null);
  const openedAt = delivery?.opened_at || letter?.viewed_at;

  const closed = CLOSED.includes(o.status);
  const canChange = canChangeRecruitment();
  const autoApproval = Boolean(detail?.readiness?.steps?.some((step) => step.key === "approval" && step.automatic));
  const sendReason = offerSendReason({ issued, closed, closedLabel: STATUS_LABEL[o.status]?.toLowerCase(),
    letterStatus, waived: waived || autoApproval, letter, offerStatus: o.status,
    candidateEmail: info.cand ? Boolean(info.cand.email) : undefined })
    || (missingToSend(detail?.readiness) ? "The offer letter still needs information. Open Preview to fill it in." : "");

  const events = [
    o.created_at && { at: o.created_at, label: "Offer created" },
    approvedAt && { at: approvedAt, label: waived ? "Offer approved automatically (approval not required)" : "Offer approved" },
    (doc?.accepted_at || o.accepted_at) && { at: doc?.accepted_at || o.accepted_at, label: "Offer accepted" },
    o.status === "rejected" && o.updated_at && { at: o.updated_at, label: `Offer declined${o.decline_reason ? ` — ${o.decline_reason}` : ""}` },
    ...timeline.filter((e) => EVENT_LABEL[e.event_type] || e.event_type).map((e) => ({ at: e.created_at, label: EVENT_LABEL[e.event_type] || e.event_type.replace(/_/g, " ") })),
  ].filter(Boolean).sort((a, b) => String(b.at).localeCompare(String(a.at)));

  const header = (
    <div>
      <h2 className="text-base font-semibold text-gray-900">Offer Details</h2>
      <div className="mt-3 flex items-center gap-3">
        <Avatar name={o.candidate_name} size="lg" />
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-2">
            <p className="truncate text-base font-semibold text-gray-900">{o.candidate_name}</p>
            {o.candidate_id && <StatusPill tone="green">Candidate</StatusPill>}
            <StatusPill tone={st.tone}>{st.label}</StatusPill>
          </div>
          <div className="mt-1 flex flex-wrap gap-x-4 gap-y-1 text-xs text-gray-500">
            {cand?.email && <span className="inline-flex items-center gap-1"><Mail className="h-3.5 w-3.5" />{cand.email}</span>}
            {cand?.phone && <span className="inline-flex items-center gap-1"><Phone className="h-3.5 w-3.5" />{cand.phone}</span>}
            {!o.candidate_id && <span className="text-amber-600">Not linked to a candidate record</span>}
          </div>
        </div>
      </div>
    </div>
  );

  return (
    <DetailPanel title="Offer Details" onClose={onClose} header={header}>
      <UnderlineTabs label="Offer detail sections" value={issued || tab !== "sent" ? tab : "overview"} onChange={onTab} tabs={[
        ...(issued ? [{ value: "sent", label: "✓ Sent" }] : []),
        { value: "overview", label: "Overview" }, { value: "acad", label: "Acad & Exp" }, { value: "notes", label: "Notes" }, { value: "activity", label: "Activity" },
      ]} />
      {issued && tab === "sent" && (
        <div className="mt-4 space-y-3">
          <OfferSentCard sent={{ name: o.candidate_name, email: cand?.email || "", at: sentAt }} openedAt={openedAt} />
          {!closed && (
            <button type="button" onClick={onResend} disabled={busy}
              className="inline-flex items-center gap-1.5 rounded-lg border border-blue-200 px-3 py-1.5 text-xs font-semibold text-blue-700 hover:bg-blue-50 disabled:opacity-50">
              <RefreshCw className="h-3.5 w-3.5" />Resend signing link
            </button>
          )}
        </div>
      )}
      {mine && detail.error && <p role="alert" className="mt-3 rounded-lg bg-rose-50 px-3 py-2 text-xs text-rose-700">{detail.error}</p>}

      {tab === "overview" && (
        <div className="mt-4">
          <DetailSection>
            <div className="flex items-start gap-3 rounded-xl border border-gray-200 bg-gray-50/60 p-3">
              <div className="grid h-10 w-10 shrink-0 place-items-center rounded-xl bg-blue-50 text-blue-600"><Briefcase className="h-5 w-5" /></div>
              <div className="min-w-0 text-sm">
                <p className="font-semibold text-gray-900">{o.position}</p>
                <p className="mt-0.5 text-xs text-gray-500">{[info.reqId ? `REQ #${info.reqId}` : null, info.reqTitle && info.reqTitle !== o.position ? info.reqTitle : null, department, typeLabel].filter(Boolean).join(" · ") || "No requisition linked"}</p>
                {(o.entity_name || location) && (
                  <p className="mt-0.5 flex items-center gap-1 text-xs text-gray-500"><MapPin className="h-3 w-3" />{[o.entity_name, location].filter(Boolean).join(" · ")}</p>
                )}
                {managerName && <p className="mt-0.5 text-xs text-gray-500">Reports to {managerName}</p>}
                {(o.work_arrangement || o.work_pattern) && (
                  <p className="mt-0.5 text-xs text-gray-500">
                    {[o.work_arrangement && ({ onsite: "On-site", hybrid: "Hybrid", remote: "Remote" }[o.work_arrangement] || o.work_arrangement), o.work_pattern].filter(Boolean).join(" / ")}
                  </p>
                )}
              </div>
            </div>
          </DetailSection>

          <DetailSection title="Compensation Summary" action={canChange && !closed && (
            <button type="button" onClick={issued ? onAmend : onEdit} className="inline-flex items-center gap-1 text-xs font-medium text-blue-600 hover:underline">
              <Edit2 className="h-3.5 w-3.5" />{issued ? "Amend" : "Edit"}
            </button>
          )}>
            <div className="grid grid-cols-2 gap-2">
              <div className="rounded-xl border border-gray-200 p-3">
                <p className="text-base font-bold text-gray-900">{o.salary != null ? money(o.salary, o.currency) : "—"}</p>
                <p className="text-xs text-gray-500">{payBasis(o)}</p>
              </div>
              {o.equity && (
                <div className="rounded-xl border border-gray-200 p-3">
                  <p className="text-base font-bold text-gray-900">{o.equity}%</p>
                  <p className="text-xs text-gray-500">Equity</p>
                </div>
              )}
              {components.map((c, i) => (
                <div key={`${c.label}-${i}`} className="rounded-xl border border-gray-200 p-3">
                  <p className="text-base font-bold text-gray-900">{money(c.amount, o.currency)}</p>
                  <p className="text-xs text-gray-500">{c.label}{c.frequency ? ` · ${freqText(c.frequency)}` : ""}</p>
                </div>
              ))}
            </div>
            {o.benefits_summary && <p className="mt-2 text-xs text-gray-500">{o.benefits_summary}</p>}
          </DetailSection>

          {detail?.readiness && !detail.readiness.ready && !(detail?.doc?.letter) && (
            <DetailSection title="Offer letter readiness">
              <LetterReadiness readiness={detail.readiness} onSetup={onSetup} />
            </DetailSection>
          )}
          {canChange && <DetailSection title="Approval Checklist" action={<button type="button" onClick={onPreview} className="text-xs font-medium text-blue-600 hover:underline">View workflow</button>}>
            {mine && detail.loading && !doc ? <p role="status" className="text-xs text-gray-500">Loading approval status…</p> : (
              <ul className="space-y-3">
                <CheckItem
                  state={waived ? "waived" : approvedAt ? "done" : "pending"}
                  title="Offer approval"
                  sub={waived ? `Approval not required (organization setting)${approvedAt ? ` · ${formatDate(approvedAt)}` : ""}` : approvedAt ? `Approved${approvedByName ? ` by ${approvedByName}` : ""} · ${formatDate(approvedAt)}` : "Pending · someone other than the preparer must approve"} />
                <CheckItem
                  state={letter ? "done" : doc?.selection_blocked ? "blocked" : "pending"}
                  title={`Offer letter${letter?.canonical_id || doc?.template ? ` (${letter?.canonical_id || doc?.template})` : ""}`}
                  sub={letter ? `Generated${letter.created_at ? ` · ${formatDate(letter.created_at)}` : ""}` : doc?.selection_blocked || "Not generated"} />
                {letter && (
                  <CheckItem
                    state={waived ? "waived" : ["HUMAN_APPROVED", "ISSUED", "EXECUTED"].includes(letterStatus) ? "done" : "pending"}
                    title="Letter approval"
                    sub={waived ? "Approval not required (organization setting)" : ["HUMAN_APPROVED", "ISSUED", "EXECUTED"].includes(letterStatus) ? "Approved" : letterStatus.replace(/_/g, " ").toLowerCase()} />
                )}
                <CheckItem state={issued ? "done" : "pending"} title="Sent to candidate" sub={issued ? formatDate(issuedAt) : "Not sent"} />
              </ul>
            )}
          </DetailSection>}

          <DetailSection title="Email Delivery Status">
            <div className="grid grid-cols-2 gap-3 rounded-xl bg-violet-50/70 p-3 text-xs">
              <div>
                <p className="flex items-center gap-1 font-medium text-gray-800"><Mail className="h-3.5 w-3.5 text-violet-600" />Offer sent to candidate</p>
                <p className="mt-0.5 text-gray-500">{sentAt ? `${formatDate(sentAt)} · ${relativeTime(sentAt)}` : "Not sent yet"}</p>
              </div>
              <div>
                <p className="flex items-center gap-1 font-medium text-gray-800"><span className={`h-2 w-2 rounded-full ${openedAt ? "bg-emerald-500" : "bg-gray-300"}`} />Opened</p>
                <p className="mt-0.5 text-gray-500">{openedAt ? `${formatDate(openedAt)} · ${relativeTime(openedAt)}` : "Not opened yet"}</p>
              </div>
            </div>
          </DetailSection>

          {canChange && <DetailSection title="Quick Actions">
            <div className="flex flex-wrap gap-2">
              <QuickAction icon={Eye} label="Preview Offer" onClick={onPreview} />
              <QuickAction icon={Edit2} label="Edit" onClick={issued ? onAmend : onEdit} disabled={closed}
                title={closed ? "A closed offer cannot be edited." : issued ? "An issued offer is changed by an amendment." : undefined} />
              <QuickAction icon={busy ? Loader2 : Send} label="Send" tone="primary" onClick={onSend} disabled={Boolean(sendReason) || busy} title={sendReason || "Prepare the approved letter and email a secure signing link to the candidate"} />
              <QuickAction icon={busy ? Loader2 : RefreshCw} label="Resend" onClick={onResend}
                disabled={!issued || closed || busy}
                title={!issued ? "Send the offer first." : closed ? `A ${STATUS_LABEL[o.status]?.toLowerCase()} offer cannot be resent.` : "Send a fresh secure signing link to the candidate."} />
              <QuickAction icon={X} label="Withdraw" tone="danger" onClick={onWithdraw} disabled={WITHDRAW_BLOCKED.includes(o.status)}
                title={WITHDRAW_BLOCKED.includes(o.status) ? `A ${STATUS_LABEL[o.status]?.toLowerCase()} offer cannot be withdrawn.` : "Request a reviewed withdrawal notice"} />
            </div>
            {sendReason && !closed && <p className="mt-2 text-xs text-gray-500">Send: {sendReason}</p>}
          </DetailSection>}
        </div>
      )}

      {tab === "acad" && (
        <div className="mt-4 space-y-3 text-sm">
          {(cand?.experience != null || cand?.location || cand?.resume_link || o.academic_institution || (o.learning_objectives || []).length) ? (
            <dl className="space-y-3">
              {o.academic_institution && <div><dt className="text-xs text-gray-500">Academic institution</dt><dd className="font-medium text-gray-900">{o.academic_institution}</dd></div>}
              {cand?.experience != null && <div><dt className="text-xs text-gray-500">Experience</dt><dd className="font-medium text-gray-900">{experienceText(cand.experience, "-", cand.experience_months)}</dd></div>}
              {cand?.location && <div><dt className="text-xs text-gray-500">Location</dt><dd className="font-medium text-gray-900">{cand.location}</dd></div>}
              {cand?.resume_link && <div><dt className="text-xs text-gray-500">Resume</dt><dd><a href={cand.resume_link} target="_blank" rel="noreferrer noopener" className="inline-flex items-center gap-1 font-medium text-blue-600 hover:underline">Open resume <ExternalLink className="h-3.5 w-3.5" /></a></dd></div>}
              {(o.learning_objectives || []).length > 0 && (
                <div><dt className="text-xs text-gray-500">Learning objectives</dt><dd><ul className="list-disc pl-5 text-gray-800">{o.learning_objectives.map((l, i) => <li key={i}>{l}</li>)}</ul></dd></div>
              )}
            </dl>
          ) : (
            <EmptyState icon={GraduationCap} title="No academic or experience details">
              {o.candidate_id ? "The candidate record has no experience, location or resume yet." : "Link the offer to a candidate to see their details."}
            </EmptyState>
          )}
        </div>
      )}

      {tab === "notes" && (
        <div className="mt-4">
          {o.notes ? <p className="whitespace-pre-wrap text-sm text-gray-700">{o.notes}</p> : (
            <EmptyState icon={StickyNote} title="No notes">{closed ? null : "Add notes with Edit."}</EmptyState>
          )}
          {cand?.notes && (
            <DetailSection title="Candidate notes"><p className="whitespace-pre-wrap text-sm text-gray-700">{cand.notes}</p></DetailSection>
          )}
        </div>
      )}

      {tab === "activity" && (
        <div className="mt-4">
          {mine && detail.loading && <p role="status" className="mb-2 text-xs text-gray-500">Loading activity…</p>}
          {events.length ? (
            <ol className="space-y-3 border-l border-gray-200 pl-4">
              {events.map((e, i) => (
                <li key={`${e.label}-${i}`} className="relative">
                  <span className="absolute -left-[21px] top-1.5 h-2.5 w-2.5 rounded-full bg-blue-500 ring-2 ring-white" />
                  <p className="text-sm text-gray-800">{e.label}</p>
                  <p className="text-xs text-gray-500">{formatDate(e.at)} · {relativeTime(e.at)}</p>
                </li>
              ))}
            </ol>
          ) : <EmptyState icon={ActivityIcon} title="No activity yet" />}
        </div>
      )}
    </DetailPanel>
  );
}
