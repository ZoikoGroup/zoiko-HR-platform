import { useState, useMemo, useEffect, useCallback } from "react";
import { createPortal } from "react-dom";
import {
  Plus,
  RefreshCw,
  X,
  Search,
  Filter,
  Users,
  Briefcase,
  Layers,
  ChevronRight,
  ShieldCheck,
  Building2,
  Calendar,
  Sparkles,
  CheckCircle2,
  AlertTriangle,
  Info,
  Clock,
  Trash2,
  Edit2,
  UserPlus,
} from "lucide-react";
import DesignationLayout, { notifyDesignationsUpdated } from "./DesignationLayout";
import { 
  getDesignations, 
  getDepartments,
  createDesignation, 
  updateDesignation, 
  deleteDesignation,
  getDesignationSettings,
  getDesignationHolders,
  assignDesignation,
} from "../../../service/hrService";
import {
  decidePositionApproval, getJobDescriptions, getPositionAuthorization, requestPositionApproval,
} from "../../../service/workforcePlanningService";
import GenerateDocumentButton from "../../../components/documents/GenerateDocumentButton";
import { PeopleMultiPicker } from "./AssignPeopleDialog";
import { formatDate } from "../../../utils/dateTime";
import { DEFAULT_DESIGNATION_SETTINGS, normalizeDesignationSettings, sortDesignations } from "../../../utils/designationSettings";
import { formatOrgMoney } from "../../../utils/money";
import KpiBox from "../../../components/ui/KpiBox";
import { BadgeCheck, CircleCheck, UserCheck, UserX } from "lucide-react";

// Where a designation came from. Rows created before this was tracked have no source.
const SOURCE_LABELS = {
  manual: "Added manually",
  import: "Employee import",
  user_form: "Add User form",
};
const sourceLabel = (s) => SOURCE_LABELS[s] || "Before tracking";

const LEVEL_OPTIONS = ["L1", "L2", "L3", "L4", "L5", "L6", "L7", "L8", "L9", "L10"].map((l) => ({ value: l, label: l }));
const STATUS_OPTIONS = [
  { value: "active", label: "Active" },
  { value: "inactive", label: "Inactive" },
  { value: "archived", label: "Archived" },
];

const initialForm = {
  title: "",
  department_name: "",
  level: "L1",
  description: "",
  status: "active",
};

/** True on phone-width screens (below Tailwind's md), where the list shows cards instead of the wide table. */
function useNarrowScreen() {
  const query = "(max-width: 767px)";
  const get = () => typeof window !== "undefined" && typeof window.matchMedia === "function" && window.matchMedia(query).matches;
  const [narrow, setNarrow] = useState(get);
  useEffect(() => {
    if (typeof window === "undefined" || typeof window.matchMedia !== "function") return undefined;
    const mq = window.matchMedia(query);
    const on = () => setNarrow(mq.matches);
    mq.addEventListener?.("change", on);
    return () => mq.removeEventListener?.("change", on);
  }, []);
  return narrow;
}

/** "£400,000 – £700,000" in the organization's currency; "?" for a missing end. */
function salaryRange(item) {
  const one = (v) => (v != null && v !== "" ? formatOrgMoney(Number(v)) : "?");
  return `${one(item.min_salary)} – ${one(item.max_salary)}`;
}

/** Everyone linked to the designation, active or not. Deleting is refused while any remain. */
function holderCount(item) {
  if (item?.holders_count != null) return Number(item.holders_count) || 0;
  // Older cached payloads only had the active count; it still blocks the obvious case.
  return Number(item?.employees_count) || 0;
}

/** Why Delete is unavailable, in the same terms the server uses: reassign first or mark it inactive. */
function deleteBlockedReason(item) {
  const total = holderCount(item);
  if (!total) return "";
  const active = Number(item?.employees_count) || 0;
  const others = Math.max(0, total - active);
  const breakdown = active && others ? `${active} active and ${others} former or inactive`
    : active ? `${active} active`
      : `${others} former or inactive`;
  return `${total} employee${total === 1 ? "" : "s"} hold this designation (${breakdown}). Reassign them first, or mark it inactive.`;
}

export default function DesignationList() {
  const narrow = useNarrowScreen();
  const [records, setRecords] = useState([]);
  const [departments, setDepartments] = useState([]);
  const [holders, setHolders] = useState(null);        // people holding the designation open in the detail panel
  const [loading, setLoading] = useState(true);
  const [showModal, setShowModal] = useState(false);
  const [showDetail, setShowDetail] = useState(false);
  const [formData, setFormData] = useState(initialForm);
  const [detailItem, setDetailItem] = useState(null);
  const [editingId, setEditingId] = useState(null);
  const [deletingId, setDeletingId] = useState(null);   // row whose delete request is in flight
  // BUG-25: deleting a designation people hold asks where they go (or offers Mark inactive) instead of a greyed-out button
  const [moveFor, setMoveFor] = useState(null);          // the designation being deleted
  const [moveTo, setMoveTo] = useState("");
  const [moveError, setMoveError] = useState("");
  const [newPeople, setNewPeople] = useState([]);      // people to give a new designation to, right after it is created
  const [refreshing, setRefreshing] = useState(false);
  const [notice, setNotice] = useState(null); // { type: "success" | "error", text }
  // BUG-43: the message is a pop-up that closes itself (success 4 s, error 8 s); × still closes it at once
  useEffect(() => {
    if (!notice) return undefined;
    const t = setTimeout(() => setNotice(null), notice.type === "error" ? 8000 : 4000);
    return () => clearTimeout(t);
  }, [notice]);
  const [modalError, setModalError] = useState("");
  const [sourceFilter, setSourceFilter] = useState("all");
  const [departmentFilter, setDepartmentFilter] = useState("all");
  // BUG-41: the dashboard cards open this list filtered (?status=active|inactive, ?filled=1 = held by someone)
  const [statusFilter, setStatusFilter] = useState(() => {
    const v = new URLSearchParams(window.location.search).get("status");
    return ["active", "inactive"].includes(v) ? v : "all";
  });
  const [filledOnly, setFilledOnly] = useState(() => new URLSearchParams(window.location.search).get("filled") === "1");
  const [search, setSearch] = useState("");
  const [lastUpdated, setLastUpdated] = useState(new Date());

  // The organization's Designation Settings (sort, page size, columns, compact layout, level limit, codes).
  const [settings, setSettings] = useState(DEFAULT_DESIGNATION_SETTINGS);
  const [page, setPage] = useState(1);
  const [positionAuthorization, setPositionAuthorization] = useState(null);
  const [positionError, setPositionError] = useState("");
  const [positionBusy, setPositionBusy] = useState(false);
  const [jobDescriptions, setJobDescriptions] = useState([]);
  const [positionReason, setPositionReason] = useState("");
  const [reportsToId, setReportsToId] = useState("");
  const [payGradeId, setPayGradeId] = useState("");
  const [employmentType, setEmploymentType] = useState("");
  const [positionLocation, setPositionLocation] = useState("");
  const [jobDescriptionId, setJobDescriptionId] = useState("");
  const [positionComment, setPositionComment] = useState("");

  const filtered = useMemo(() => {
    const q = search.trim().toLowerCase();
    const rows = records.filter((r) => {
      if (sourceFilter === "none" ? r.source : sourceFilter !== "all" && r.source !== sourceFilter) return false;
      if (departmentFilter !== "all" && (r.department_name || "") !== departmentFilter) return false;
      if (statusFilter !== "all" && (r.status || "active") !== statusFilter) return false;
      if (filledOnly && !(Number(r.employees_count) > 0)) return false;
      if (!q) return true;
      return [r.title, r.department_name, r.level].some((v) => String(v || "").toLowerCase().includes(q));
    });
    return sortDesignations(rows, settings.default_sort_field, settings.default_sort_direction);
  }, [records, search, sourceFilter, departmentFilter, statusFilter, filledOnly, settings.default_sort_field, settings.default_sort_direction]);

  const pageSize = settings.items_per_page || 15;
  const totalPages = Math.max(1, Math.ceil(filtered.length / pageSize));
  const safePage = Math.min(page, totalPages);
  const visible = useMemo(() => filtered.slice((safePage - 1) * pageSize, safePage * pageSize), [filtered, safePage, pageSize]);
  useEffect(() => { setPage(1); }, [search, sourceFilter, departmentFilter, statusFilter, pageSize]);

  const cell = settings.compact_mode ? "px-4 py-1.5" : "px-4 py-3.5";
  const levelOptions = useMemo(() => {
    const allowed = LEVEL_OPTIONS.filter((_, i) => i + 1 <= settings.max_hierarchy_depth);
    return allowed.some((o) => o.value === formData.level) || !formData.level ? allowed : [...allowed, { value: formData.level, label: `${formData.level} (above the limit)` }];
  }, [settings.max_hierarchy_depth, formData.level]);

  const peopleCount = (n) => (n ? `${n} ${n === 1 ? "person" : "people"}` : "—");

  const openDetail = (item) => {
    setDetailItem(item);
    setShowDetail(true);
    setHolders(null);
    // a different role must not inherit the previous panel's authorization form
    setPositionAuthorization(null);
    setPositionError("");
    setPositionComment("");
    getDesignationHolders(item.id)
      .then((rows) => setHolders(Array.isArray(rows) ? rows : rows?.data || []))
      .catch(() => setHolders([]));
  };

  const closeDetail = useCallback(() => {
    setShowDetail(false);
    setDetailItem(null);
    setHolders(null);
    setPositionAuthorization(null);
    setPositionError("");
    setPositionComment("");
  }, []);

  // The slide-over owns Escape while open, and the page behind it cannot scroll.
  useEffect(() => {
    if (!showDetail) return undefined;
    const onKeyDown = (event) => { if (event.key === "Escape") closeDetail(); };
    document.addEventListener("keydown", onKeyDown);
    const previousOverflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    return () => {
      document.removeEventListener("keydown", onKeyDown);
      document.body.style.overflow = previousOverflow;
    };
  }, [showDetail, closeDetail]);

  const fetchRecords = useCallback((opts = {}) => {
    setLoading(true);
    const fresh = opts.fresh ? { _: Date.now() } : undefined;
    return Promise.all([
      getDesignations(fresh),
      getDepartments(fresh),
      getDesignationSettings(fresh).then(normalizeDesignationSettings).catch(() => null),
    ])
      .then(([desigRes, deptRes, settingsRes]) => {
        if (settingsRes) setSettings(settingsRes);
        const desigItems = desigRes?.items || desigRes?.data || (Array.isArray(desigRes) ? desigRes : []);
        setRecords(Array.isArray(desigItems) ? desigItems : []);
        const deptItems = deptRes?.data || deptRes?.items || (Array.isArray(deptRes) ? deptRes : []);
        setDepartments(Array.isArray(deptItems) ? deptItems : []);
        setLastUpdated(new Date());
        return true;
      })
      .catch((err) => {
        console.error(err);
        setNotice({ type: "error", text: err?.message || "Could not load designations." });
        return false;
      })
      .finally(() => setLoading(false));
  }, []);

  useEffect(() => {
    fetchRecords();
  }, [fetchRecords]);

  const handleRefresh = async () => {
    if (refreshing) return;
    setRefreshing(true);
    setNotice(null);
    const ok = await fetchRecords({ fresh: true });
    if (ok) setNotice({ type: "success", text: "Designation list refreshed." });
    setRefreshing(false);
  };

  // BUG-51: add a designation (from this page, or from a level in the Level Matrix: ?new=1&level=L3)
  const openCreate = useCallback((level = "") => {
    setEditingId(null);
    setFormData({ title: "", department_name: "", level: level || "", description: "", status: "active" });
    setNewPeople([]);
    setModalError("");
    setShowModal(true);
  }, []);
  useEffect(() => {
    const q = new URLSearchParams(window.location.search);
    if (q.get("new") !== "1") return;
    const level = (q.get("level") || "").toUpperCase();
    openCreate(/^L\d{1,2}$/.test(level) ? level : "");
    q.delete("new"); q.delete("level");                   // a refresh does not open it again
    const rest = q.toString();
    window.history.replaceState(window.history.state, "", window.location.pathname + (rest ? `?${rest}` : ""));
  }, [openCreate]);

  const handleOpenEdit = (item, e) => {
    e.stopPropagation();
    setEditingId(item.id);
    setFormData({
      title: item.title || "",
      department_name: item.department_name || "",
      level: item.level || "",
      description: item.description || "",
      status: item.status || "active",
    });
    setNewPeople([]);
    setModalError("");
    setShowModal(true);
  };

  const handleSubmit = (e) => {
    e.preventDefault();
    const payload = { ...formData, department_name: formData.department_name || null, level: formData.level || null };
    const action = editingId
      ? updateDesignation(editingId, payload)
      : createDesignation(payload);
    let given = 0;

    action
      .then((res) => {
        const saved = res?.data || res;
        if (!editingId && newPeople.length && saved?.id && (saved.status || "active") === "active" && saved.approval_status !== "pending") {
          return assignDesignation(saved.id, { employee_ids: newPeople.map((p) => p.id), sync_job_title: true })
            .then((r) => { given = r?.assigned ?? 0; });
        }
      })
      .then(() => {
        setShowModal(false);
        setNotice({
          type: "success",
          text: editingId
            ? "Designation updated."
            : `Designation created.${given ? ` Given to ${given} ${given === 1 ? "person" : "people"}.` : newPeople.length ? " It needs approval or is inactive, so nobody was assigned yet." : ""}`,
        });
        notifyDesignationsUpdated();
        return fetchRecords({ fresh: true });
      })
      .catch((err) => {
        console.error("Error saving record:", err);
        setModalError(err?.message || "Could not save the designation.");
      });
  };

  const moveAndDelete = async () => {
    const item = moveFor;
    if (!item || !moveTo) { setMoveError("Choose the designation its people move to."); return; }
    setDeletingId(item.id);
    setMoveError("");
    try {
      await deleteDesignation(item.id, Number(moveTo));
      const target = records.find((r) => String(r.id) === String(moveTo));
      setRecords((prev) => prev.filter((r) => r.id !== item.id));
      if (detailItem?.id === item.id) closeDetail();
      setMoveFor(null);
      const n = holderCount(item);
      setNotice({ type: "success", text: `"${item.title}" deleted. ${n} ${n === 1 ? "person moved" : "people moved"} to "${target?.title || "the chosen designation"}".` });
      notifyDesignationsUpdated();
      await fetchRecords({ fresh: true });
    } catch (err) {
      setMoveError(err?.message || "Could not delete the designation.");
    } finally {
      setDeletingId(null);
    }
  };
  const markInactiveInstead = async () => {
    const item = moveFor;
    if (!item) return;
    setDeletingId(item.id);
    setMoveError("");
    try {
      await updateDesignation(item.id, { status: "inactive" });
      setMoveFor(null);
      setNotice({ type: "success", text: `"${item.title}" is now inactive. Its people keep it; nobody new can be given it.` });
      notifyDesignationsUpdated();
      await fetchRecords({ fresh: true });
    } catch (err) {
      setMoveError(err?.message || "Could not mark the designation inactive.");
    } finally {
      setDeletingId(null);
    }
  };

  const handleDelete = async (item, e) => {
    e?.stopPropagation();
    if (deleteBlockedReason(item)) {
      setMoveFor(item);
      setMoveTo("");
      setMoveError("");
      return;
    }
    if (deletingId) return;
    if (!window.confirm(`Delete "${item.title}"? This cannot be undone.`)) return;

    setDeletingId(item.id);
    setNotice(null);
    try {
      await deleteDesignation(item.id);
      // Remove it at once, then reload for the live counts; a failed reload keeps the removal visible.
      setRecords((prev) => prev.filter((r) => r.id !== item.id));
      if (detailItem?.id === item.id) closeDetail();
      setNotice({ type: "success", text: `"${item.title}" deleted.` });
      notifyDesignationsUpdated();
      await fetchRecords({ fresh: true });
    } catch (err) {
      setNotice({ type: "error", text: err?.message || "Could not delete the designation." });
    } finally {
      setDeletingId(null);
    }
  };

  const openPositionAuthorization = async (item) => {
    setPositionBusy(true); setPositionError("");
    try {
      const [record, jdResponse] = await Promise.all([
        getPositionAuthorization(item.id),
        getJobDescriptions({ designation_id: item.id }),
      ]);
      setPositionAuthorization({ ...record, title: item.title });
      setJobDescriptions((jdResponse?.items || []).filter((jd) => jd.status === "APPROVED"));
      setPositionReason(record.position_reason || "");
      setReportsToId((record.reports_to_designation_id ?? item.reports_to_designation_id) ? String(record.reports_to_designation_id ?? item.reports_to_designation_id) : "");
      setPayGradeId((record.pay_grade_id ?? item.pay_grade_id) ? String(record.pay_grade_id ?? item.pay_grade_id) : "");
      setEmploymentType(record.employment_type || item.employment_type || "");
      setPositionLocation(record.location || item.location || "");
      setJobDescriptionId((record.job_description_id ?? item.job_description_id) ? String(record.job_description_id ?? item.job_description_id) : "");
      setPositionComment("");
    } catch (err) { setPositionError(err.message || "Could not load the position authorization record."); }
    finally { setPositionBusy(false); }
  };

  const requestPosition = async () => {
    if (!positionAuthorization || !positionReason.trim()) { setPositionError("Enter a reason for this position request."); return; }
    setPositionBusy(true); setPositionError("");
    try {
      await requestPositionApproval(positionAuthorization.id, {
        reason: positionReason.trim(),
        reports_to_designation_id: reportsToId ? Number(reportsToId) : null,
        pay_grade_id: payGradeId ? Number(payGradeId) : null,
        employment_type: employmentType.trim() || null,
        location: positionLocation.trim() || null,
        job_description_id: jobDescriptionId ? Number(jobDescriptionId) : null,
      });
      await openPositionAuthorization(positionAuthorization);
      await fetchRecords({ fresh: true });
    } catch (err) { setPositionError(err.message || "Could not submit the position request."); }
    finally { setPositionBusy(false); }
  };

  const decidePosition = async (approve) => {
    if (!positionAuthorization) return;
    if (!approve && !positionComment.trim()) { setPositionError("A comment is required when rejecting."); return; }
    setPositionBusy(true); setPositionError("");
    try {
      await decidePositionApproval(positionAuthorization.id, { approve, comment: positionComment.trim() || null });
      await openPositionAuthorization(positionAuthorization);
      await fetchRecords({ fresh: true });
    } catch (err) { setPositionError(err.message || "Could not save the position decision."); }
    finally { setPositionBusy(false); }
  };

  // Metrics for quick summary ribbon
  const totalRoles = records.length;
  const activeRoles = records.filter((r) => (r.status || "active") === "active").length;
  const filledRoles = records.filter((r) => (r.employees_count || 0) > 0).length;

  return (
    <DesignationLayout
      title="Designation Directory"
      subtitle="Comprehensive catalogue of organizational roles, hierarchy mapping, and workforce assignments"
      lastUpdated={lastUpdated}
      isRefreshing={refreshing}
      onRefresh={handleRefresh}
      actions={
        <button type="button" onClick={() => openCreate()} data-testid="add-designation"
          className="inline-flex items-center gap-2 rounded-xl bg-blue-600 px-4 py-2 text-xs font-semibold text-white shadow-sm hover:bg-blue-700">
          <Plus className="h-4 w-4" aria-hidden="true" /> Add designation
        </button>
      }
    >
      {/* Feedback Toast / Banner */}
      {/* HR Admin BUG-7: at the top right of the screen, above all content, on a solid background. (It used to sit in a
          zero-height rail, which squashed its background so the banner's text showed through.) */}
      {notice && createPortal(
        <div className="pointer-events-none fixed right-4 top-20 z-[200] flex w-[min(26rem,calc(100vw-2rem))] items-start justify-end sm:right-6" data-testid="designation-toast-rail">
        <div
          role={notice.type === "error" ? "alert" : "status"}
          data-testid="designation-toast"
          className={`pointer-events-auto flex w-full items-start justify-between gap-3 rounded-2xl border border-l-4 bg-white px-4 py-3 text-sm shadow-xl dark:bg-slate-900 ${
            notice.type === "error"
              ? "border-rose-300 text-rose-800 dark:text-rose-200"
              : "border-emerald-300 text-emerald-800 dark:text-emerald-200"
          }`}
        >
          <div className="flex items-center gap-2.5">
            {notice.type === "error" ? (
              <AlertTriangle className="w-4 h-4 shrink-0 text-rose-600" />
            ) : (
              <CheckCircle2 className="w-4 h-4 shrink-0 text-emerald-600" />
            )}
            <span className="font-medium">{notice.text}</span>
          </div>
          <button
            type="button"
            onClick={() => setNotice(null)}
            aria-label="Dismiss"
            className="shrink-0 opacity-60 hover:opacity-100 transition-opacity"
          >
            <X size={16} />
          </button>
        </div>
        </div>,
        document.body,
      )}

      {/* where designations come from */}
      <div role="note" className="mb-4 flex items-start gap-3 rounded-2xl border border-blue-200/80 bg-blue-50/70 px-4 py-3 text-sm text-blue-900 dark:border-blue-900/60 dark:bg-blue-950/30 dark:text-blue-100">
        <Info className="mt-0.5 h-4 w-4 shrink-0 text-blue-600 dark:text-blue-300" aria-hidden="true" />
        <p>
          <strong className="font-semibold">Designations fill in automatically from your employees&apos; job titles.</strong>{" "}
          Every job title becomes a designation and each person is linked to theirs. Add or import employees, or change someone&apos;s
          job title, and this list updates by itself. Use <strong>Edit</strong> to set a designation&apos;s level, salary range and description.
        </p>
      </div>

      {/* Metric Quick-Pills */}
      <div className="grid grid-cols-2 sm:grid-cols-4 gap-3 mb-6">
        <KpiBox tone="blue" icon={BadgeCheck} label="Total Roles" value={totalRoles} hint={`${activeRoles} active in org`} />
        <KpiBox tone="green" icon={CircleCheck} label="Active Status" value={activeRoles} hint={`${totalRoles - activeRoles} inactive or archived`} />
        <KpiBox tone="violet" icon={UserCheck} label="Filled Roles" value={filledRoles} hint="Holding active staff" />
        <KpiBox tone="amber" icon={UserX} label="Unfilled Roles" value={totalRoles - filledRoles} hint="Zero current assignees" />
      </div>

      {/* Control Filter Bar */}
      <div className="bg-white rounded-2xl border border-gray-200/80 p-4 shadow-xs mb-6">
        <div className="flex flex-col md:flex-row md:items-center justify-between gap-3">
          <div className="relative flex-1 max-w-md">
            <Search className="absolute left-3.5 top-1/2 -translate-y-1/2 w-4 h-4 text-gray-400" />
            <input
              type="search"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="Search title, department, level..."
              aria-label="Search designations"
              className="w-full pl-10 pr-4 py-2 bg-gray-50/70 border border-gray-200 rounded-xl text-sm focus:outline-none focus:bg-white focus:ring-2 focus:ring-blue-500/20 focus:border-blue-500 transition-all placeholder:text-gray-400"
            />
          </div>

          <div className="flex flex-wrap items-center gap-2.5">
            <div className="flex items-center gap-2">
              <label htmlFor="filter-source" className="text-xs font-semibold text-gray-500 sr-only">Source</label>
              <select
                id="filter-source"
                value={sourceFilter}
                onChange={(e) => setSourceFilter(e.target.value)}
                aria-label="Filter by source"
                className="px-3 py-2 bg-white border border-gray-200 rounded-xl text-xs font-medium text-gray-700 hover:border-gray-300 focus:outline-none focus:ring-2 focus:ring-blue-500/20 transition-all"
              >
                <option value="all">All sources</option>
                <option value="manual">Added manually</option>
                <option value="import">Employee import</option>
                <option value="user_form">Add User form</option>
                <option value="none">Before tracking</option>
              </select>
            </div>

            <div className="flex items-center gap-2">
              <label htmlFor="filter-dept" className="text-xs font-semibold text-gray-500 sr-only">Department</label>
              <select
                id="filter-dept"
                value={departmentFilter}
                onChange={(e) => setDepartmentFilter(e.target.value)}
                aria-label="Filter by department"
                className="px-3 py-2 bg-white border border-gray-200 rounded-xl text-xs font-medium text-gray-700 hover:border-gray-300 focus:outline-none focus:ring-2 focus:ring-blue-500/20 transition-all"
              >
                <option value="all">All Departments</option>
                {departments.map((d) => (
                  <option key={d.id} value={d.name}>{d.name}</option>
                ))}
              </select>
            </div>

            <div className="flex items-center gap-2">
              <label htmlFor="filter-status" className="text-xs font-semibold text-gray-500 sr-only">Status</label>
              <select
                id="filter-status"
                value={statusFilter}
                onChange={(e) => setStatusFilter(e.target.value)}
                aria-label="Filter by status"
                className="px-3 py-2 bg-white border border-gray-200 rounded-xl text-xs font-medium text-gray-700 hover:border-gray-300 focus:outline-none focus:ring-2 focus:ring-blue-500/20 transition-all"
              >
                <option value="all">All Status</option>
                <option value="active">Active</option>
                <option value="inactive">Inactive</option>
                <option value="archived">Archived</option>
              </select>
            </div>

            {filledOnly && (
              <button type="button" onClick={() => setFilledOnly(false)} data-testid="filled-chip"
                className="inline-flex items-center gap-1 rounded-full border border-teal-200 bg-teal-50 px-2.5 py-1 text-xs font-semibold text-teal-800 hover:bg-teal-100"
                title="Showing designations someone holds. Click to show all.">
                Held by someone ×
              </button>
            )}
            {(search || sourceFilter !== "all" || departmentFilter !== "all" || statusFilter !== "all" || filledOnly) && (
              <button
                type="button"
                onClick={() => {
                  setSearch("");
                  setSourceFilter("all");
                  setDepartmentFilter("all");
                  setStatusFilter("all");
                  setFilledOnly(false);
                }}
                className="px-2.5 py-1.5 text-xs font-medium text-blue-600 hover:text-blue-800 hover:bg-blue-50 rounded-lg transition-colors"
              >
                Clear filters
              </button>
            )}
          </div>
        </div>
      </div>

      {/* Designation Ledger Table */}
      <div className="bg-white rounded-2xl border border-gray-200/80 shadow-xs overflow-hidden">
        {narrow ? (
        <ul className="divide-y divide-gray-100" aria-label="Designations">
          {loading && records.length === 0 && <li className="px-4 py-10 text-center text-sm text-gray-400" role="status">Loading designations...</li>}
          {!loading && visible.length === 0 && (
            <li className="px-4 py-10 text-center text-sm text-gray-500">
              {records.length === 0 ? "No designations yet. They appear as soon as employees with a job title are added." : "No designations match your search or filter."}
            </li>
          )}
          {visible.map((item) => {
            const blocked = deleteBlockedReason(item);
            return (
            <li key={item.id} className="px-4 py-3.5">
              <button type="button" onClick={() => openDetail(item)} className="block w-full text-left">
                <span className="flex items-start justify-between gap-2">
                  <span className="min-w-0">
                    <span className="block text-sm font-semibold text-gray-900">{item.title}</span>
                    <span className="block text-xs text-gray-500">{item.department_name || "No department"}</span>
                  </span>
                  <span className="flex shrink-0 items-center gap-1.5">
                    {item.level && <span className="rounded-md border border-indigo-100 bg-indigo-50 px-2 py-0.5 text-xs font-semibold text-indigo-700">{item.level}</span>}
                    <span className={`rounded-full px-2 py-0.5 text-xs font-semibold capitalize ${item.status === "active" ? "border border-emerald-200/60 bg-emerald-50 text-emerald-700" : "border border-gray-200 bg-gray-100 text-gray-600"}`}>{item.status || "active"}</span>
                  </span>
                </span>
                {(settings.show_salary_range && (item.min_salary != null || item.max_salary != null)) && (
                  <span className="mt-1 block text-xs tabular-nums text-gray-700">{salaryRange(item)}</span>
                )}
                {settings.show_employee_count && !!item.employees_count && (
                  <span className="mt-0.5 block text-xs text-gray-600">{peopleCount(item.employees_count)}</span>
                )}
              </button>
              <div className="mt-2 flex flex-wrap items-center gap-1">
                <button type="button" onClick={(e) => handleOpenEdit(item, e)} className="rounded-lg px-2.5 py-1.5 text-xs font-semibold text-blue-600 hover:bg-blue-50">Edit</button>
                <button type="button" onClick={(e) => handleDelete(item, e)} disabled={deletingId === item.id}
                  title={blocked ? `${blocked} Delete asks where they move.` : `Delete ${item.title}`}
                  className="rounded-lg px-2.5 py-1.5 text-xs font-semibold text-rose-600 hover:bg-rose-50 disabled:cursor-not-allowed disabled:text-gray-300 disabled:hover:bg-transparent">
                  {deletingId === item.id ? "Deleting…" : "Delete"}
                </button>
                {blocked && <span className="text-[11px] font-medium text-gray-400" title={blocked}>In use</span>}
              </div>
            </li>
            );
          })}
        </ul>
        ) : (
        <div className="overflow-x-auto">
          <table className="min-w-full divide-y divide-gray-100">
            <thead className="bg-gray-50/80">
              <tr>
                <th className="px-5 py-3.5 text-left text-[11px] font-semibold text-gray-500 uppercase tracking-wider">Designation Title</th>
                <th className="px-4 py-3.5 text-left text-[11px] font-semibold text-gray-500 uppercase tracking-wider">Department</th>
                <th className="px-4 py-3.5 text-left text-[11px] font-semibold text-gray-500 uppercase tracking-wider">Level</th>
                {settings.show_salary_range && (
                  <th className="px-4 py-3.5 text-left text-[11px] font-semibold text-gray-500 uppercase tracking-wider">Salary Range</th>
                )}
                {settings.show_employee_count && (
                  <th className="px-4 py-3.5 text-left text-[11px] font-semibold text-gray-500 uppercase tracking-wider">Employees</th>
                )}
                <th className="px-4 py-3.5 text-left text-[11px] font-semibold text-gray-500 uppercase tracking-wider">Status</th>
                <th className="sticky right-0 z-[1] shadow-[-8px_0_12px_-10px_rgba(15,23,42,0.25)] bg-gray-50 px-5 py-3.5 text-right text-[11px] font-semibold text-gray-500 uppercase tracking-wider">Actions</th>
              </tr>
            </thead>
            <tbody className="bg-white divide-y divide-gray-100">
              {loading && records.length === 0 ? (
                <tr>
                  <td colSpan={5 + (settings.show_salary_range ? 1 : 0) + (settings.show_employee_count ? 1 : 0)} className="px-5 py-12 text-center text-sm text-gray-400" role="status">
                    <div className="flex flex-col items-center justify-center gap-2">
                      <RefreshCw className="w-5 h-5 animate-spin text-blue-500" />
                      <span>Loading designations...</span>
                    </div>
                  </td>
                </tr>
              ) : visible.length === 0 ? (
                <tr>
                  <td colSpan={5 + (settings.show_salary_range ? 1 : 0) + (settings.show_employee_count ? 1 : 0)} className="px-5 py-12 text-center text-sm text-gray-500">
                    {records.length === 0
                      ? "No designations yet. They appear as soon as employees with a job title are added or imported."
                      : "No designations match your search or filter."}
                  </td>
                </tr>
              ) : null}

              {visible.map((item) => {
                const blocked = deleteBlockedReason(item);
                return (
                <tr
                  key={item.id}
                  onClick={() => openDetail(item)}
                  className="hover:bg-slate-50/80 cursor-pointer transition-colors group"
                >
                  <td className={`${cell} min-w-[13rem] text-sm`} title={item.created_by_name ? `Created by ${item.created_by_name}` : undefined}>
                    <span className="block font-semibold text-gray-900">{item.title}</span>
                    {/* where it came from sits under the title (it had a column of its own, which pushed Actions off the card) */}
                    <span className="mt-0.5 block text-[11px] font-medium text-gray-500">{sourceLabel(item.source)}</span>
                    {item.created_at ? (
                      <span className="block max-w-[15rem] truncate text-[11px] text-gray-400">
                        {formatDate(item.created_at)}
                        {item.created_by_name ? ` · ${item.created_by_name}` : ""}
                      </span>
                    ) : null}
                  </td>
                  <td className={`${cell} text-sm text-gray-600`}>
                    {item.department_name ? (
                      <span className="inline-flex items-center gap-1.5 text-gray-700">
                        <Building2 className="w-3.5 h-3.5 text-gray-400" />
                        <span>{item.department_name}</span>
                      </span>
                    ) : (
                      <span className="text-gray-400">—</span>
                    )}
                  </td>
                  <td className={`${cell} text-sm text-gray-600`}>
                    {item.level ? (
                      <span className="inline-flex items-center px-2 py-0.5 rounded-md text-xs font-semibold bg-indigo-50 text-indigo-700 border border-indigo-100">
                        {item.level}
                      </span>
                    ) : (
                      <span className="text-gray-400 text-xs">No level</span>
                    )}
                  </td>
                  {settings.show_salary_range && (
                    <td className={`${cell} whitespace-nowrap text-sm tabular-nums text-gray-700`}>
                      {item.min_salary != null || item.max_salary != null
                        ? salaryRange(item)
                        : "—"}
                    </td>
                  )}
                  {settings.show_employee_count && (
                    <td className={`${cell} text-sm text-gray-600`}>
                      {item.employees_count ? (
                        <span className="inline-flex items-center gap-1.5 font-medium text-slate-800">
                          <Users className="w-3.5 h-3.5 text-blue-500" />
                          <span>{peopleCount(item.employees_count)}</span>
                        </span>
                      ) : (
                        <span className="text-gray-400">—</span>
                      )}
                    </td>
                  )}
                  <td className={`${cell} text-sm`}>
                    <span
                      className={`inline-flex items-center px-2.5 py-0.5 rounded-full text-xs font-semibold capitalize ${
                        item.status === "active"
                          ? "bg-emerald-50 text-emerald-700 border border-emerald-200/60"
                          : "bg-gray-100 text-gray-600 border border-gray-200"
                      }`}
                    >
                      {item.status || "active"}
                    </span>
                  </td>
                  <td className={`${cell} sticky right-0 z-[1] shadow-[-8px_0_12px_-10px_rgba(15,23,42,0.25)] whitespace-nowrap bg-white text-right text-sm group-hover:bg-slate-50`}>
                    <div className="inline-flex items-center gap-2" onClick={(e) => e.stopPropagation()}>
                      <button
                        type="button"
                        onClick={(e) => handleOpenEdit(item, e)}
                        className="px-2.5 py-1 text-xs font-semibold text-blue-600 hover:text-blue-800 hover:bg-blue-50 rounded-lg transition-colors"
                      >
                        Edit
                      </button>
                      <button
                        type="button"
                        onClick={(e) => handleDelete(item, e)}
                        disabled={deletingId === item.id}
                        title={blocked ? `${blocked} Delete asks where they move.` : "Delete designation"}
                        className="px-2.5 py-1 text-xs font-semibold text-rose-600 hover:text-rose-800 hover:bg-rose-50 rounded-lg transition-colors disabled:text-gray-300 disabled:hover:bg-transparent disabled:cursor-not-allowed"
                      >
                        {deletingId === item.id ? "Deleting…" : "Delete"}
                      </button>
                      {blocked && <span className="text-[11px] font-medium text-gray-400" title={blocked}>In use</span>}
                    </div>
                  </td>
                </tr>
                );
              })}
            </tbody>
          </table>
        </div>
        )}

        {/* Pagination Toolbar */}
        {filtered.length > pageSize && (
          <div className="flex items-center justify-between border-t border-gray-100 bg-gray-50/50 px-5 py-3 text-xs text-gray-600">
            <span>{(safePage - 1) * pageSize + 1}–{Math.min(safePage * pageSize, filtered.length)} of {filtered.length}</span>
            <div className="flex items-center gap-2">
              <button
                type="button"
                onClick={() => setPage(safePage - 1)}
                disabled={safePage <= 1}
                className="rounded-lg border border-gray-200 bg-white px-3 py-1.5 font-medium hover:bg-gray-50 disabled:opacity-40 transition-colors"
              >
                Previous
              </button>
              <span className="px-2">Page {safePage} of {totalPages}</span>
              <button
                type="button"
                onClick={() => setPage(safePage + 1)}
                disabled={safePage >= totalPages}
                className="rounded-lg border border-gray-200 bg-white px-3 py-1.5 font-medium hover:bg-gray-50 disabled:opacity-40 transition-colors"
              >
                Next
              </button>
            </div>
          </div>
        )}
      </div>

      {/* Slide-over Detail Panel */}
      {showDetail && detailItem && (
        <div className="fixed inset-0 bg-slate-900/40 backdrop-blur-xs z-50 flex justify-end transition-opacity"
          data-testid="role-detail-backdrop" onClick={closeDetail}>
          <div role="dialog" aria-modal="true" aria-label={`Role details for ${detailItem.title}`}
            data-testid="role-details" onClick={(event) => event.stopPropagation()}
            className="w-full max-w-full sm:max-w-md bg-white h-full p-4 sm:p-6 shadow-2xl overflow-y-auto flex flex-col justify-between animate-in slide-in-from-right duration-200">
            <div>
              <div className="flex items-start justify-between gap-3 pb-4 border-b border-gray-100 mb-5">
                <div>
                  <span className="text-[11px] font-semibold text-blue-600 uppercase tracking-wider">Role Details</span>
                  <h2 className="text-xl font-bold text-gray-900 mt-0.5">{detailItem.title}</h2>
                </div>
                <button
                  type="button"
                  onClick={closeDetail}
                  aria-label="Close role details"
                  className="rounded-lg p-1.5 text-gray-400 hover:text-gray-600 hover:bg-gray-100 transition-colors"
                >
                  <X className="w-5 h-5" />
                </button>
              </div>

              <div className="space-y-4 mb-6">
                <div className="bg-gray-50 rounded-xl p-3.5 border border-gray-100">
                  <div className="grid grid-cols-2 gap-3 text-sm">
                    <div>
                      <p className="text-xs font-semibold text-gray-500">Department</p>
                      <p className="font-semibold text-gray-900 mt-0.5">{detailItem.department_name || "—"}</p>
                    </div>
                    <div>
                      <p className="text-xs font-semibold text-gray-500">Hierarchy Level</p>
                      <p className="font-semibold text-gray-900 mt-0.5">{detailItem.level || "No level yet"}</p>
                    </div>
                  </div>
                </div>

                <section aria-label="People with this designation">
                  <div className="flex items-center justify-between gap-2 mb-2">
                    <h3 className="text-xs font-semibold text-gray-600 uppercase tracking-wider">
                      People with this designation
                    </h3>
                  </div>
                  {holders === null ? (
                    <p className="text-sm text-gray-400 py-3" role="status">Loading...</p>
                  ) : holders.length === 0 ? (
                    <p className="text-sm text-gray-500 bg-gray-50 p-3 rounded-xl border border-gray-100">Nobody yet.</p>
                  ) : (
                    <ul className="max-h-56 divide-y divide-gray-100 overflow-y-auto rounded-xl border border-gray-200">
                      {holders.map((h) => (
                        <li key={h.id} className="flex items-center justify-between gap-2 px-3 py-2 text-sm bg-white hover:bg-gray-50">
                          <span className="font-medium text-gray-900">
                            {h.name}
                            {h.employee_code ? <span className="text-gray-400 font-normal"> · {h.employee_code}</span> : null}
                          </span>
                          {h.status !== "active" && (
                            <span className="rounded-full bg-gray-100 px-2 py-0.5 text-xs capitalize text-gray-600">
                              {String(h.status || "").replace(/_/g, " ")}
                            </span>
                          )}
                        </li>
                      ))}
                    </ul>
                  )}
                </section>

                <div>
                  <h3 className="text-xs font-semibold text-gray-600 uppercase tracking-wider mb-1.5">Description</h3>
                  <p className="text-sm text-gray-700 bg-gray-50 p-3.5 rounded-xl border border-gray-100 leading-relaxed">
                    {detailItem.description || "N/A"}
                  </p>
                </div>
              </div>

              {/* Position Authorization Card */}
              <div className="mb-6 rounded-2xl border border-blue-100 bg-blue-50/50 p-4">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div>
                    <h3 className="font-semibold text-gray-900 text-sm">Position authorization</h3>
                    <p className="text-xs text-gray-600">Approval is required before this designation can become active.</p>
                  </div>
                  <button
                    type="button"
                    disabled={positionBusy}
                    onClick={() => openPositionAuthorization(detailItem)}
                    className="rounded-xl border border-blue-200 bg-white px-3 py-1.5 text-xs font-semibold text-blue-700 hover:bg-blue-50 disabled:opacity-50 transition-colors shadow-2xs"
                  >
                    View authorization
                  </button>
                </div>
                {positionError && <p role="alert" className="mt-3 rounded-lg bg-rose-50 px-3 py-2 text-xs text-rose-700">{positionError}</p>}
                {positionAuthorization?.id === detailItem.id && (
                  <div className="mt-4 space-y-3 border-t border-blue-100/80 pt-3">
                    <p className="text-xs text-gray-700 font-medium">Status: <strong className="capitalize text-slate-900">{positionAuthorization.approval_status || "not requested"}</strong></p>
                    <dl className="grid gap-2 text-xs sm:grid-cols-2 bg-white/70 p-3 rounded-xl border border-blue-100/60">
                      <div><dt className="text-gray-400 font-medium">Reason</dt><dd className="font-semibold text-gray-800">{positionAuthorization.position_reason || "—"}</dd></div>
                      <div><dt className="text-gray-400 font-medium">Requested by</dt><dd className="font-semibold text-gray-800">{positionAuthorization.requested_by || "—"}</dd></div>
                      <div><dt className="text-gray-400 font-medium">Decided by</dt><dd className="font-semibold text-gray-800">{positionAuthorization.decided_by || "—"}</dd></div>
                      <div><dt className="text-gray-400 font-medium">Decision comment</dt><dd className="font-semibold text-gray-800">{positionAuthorization.decision_comment || "—"}</dd></div>
                    </dl>
                    {positionAuthorization.approval_status !== "pending" && (
                      <div className="grid gap-2 sm:grid-cols-2">
                        <label className="text-xs font-medium text-gray-600">Reason for position request<input className="mt-1 w-full rounded-lg border border-gray-200 px-3 py-1.5 text-xs" value={positionReason} onChange={(e) => setPositionReason(e.target.value)} maxLength={4000} /></label>
                        <label className="text-xs font-medium text-gray-600">Reports to designation ID<input className="mt-1 w-full rounded-lg border border-gray-200 px-3 py-1.5 text-xs" type="number" value={reportsToId} onChange={(e) => setReportsToId(e.target.value)} /></label>
                        <label className="text-xs font-medium text-gray-600">Pay grade ID<input className="mt-1 w-full rounded-lg border border-gray-200 px-3 py-1.5 text-xs" type="number" value={payGradeId} onChange={(e) => setPayGradeId(e.target.value)} /></label>
                        <label className="text-xs font-medium text-gray-600">Employment type<input className="mt-1 w-full rounded-lg border border-gray-200 px-3 py-1.5 text-xs" value={employmentType} onChange={(e) => setEmploymentType(e.target.value)} maxLength={30} /></label>
                        <label className="text-xs font-medium text-gray-600">Location<input className="mt-1 w-full rounded-lg border border-gray-200 px-3 py-1.5 text-xs" value={positionLocation} onChange={(e) => setPositionLocation(e.target.value)} maxLength={200} /></label>
                        <label className="text-xs font-medium text-gray-600">Approved job description<select className="mt-1 w-full rounded-lg border border-gray-200 px-3 py-1.5 text-xs" value={jobDescriptionId} onChange={(e) => setJobDescriptionId(e.target.value)}><option value="">No job description linked</option>{jobDescriptions.map((jd) => <option key={jd.id} value={jd.id}>{jd.reference} · {jd.title} · v{jd.version}</option>)}</select></label>
                        <div className="flex items-end col-span-2 pt-1"><button type="button" disabled={positionBusy || !positionReason.trim()} onClick={requestPosition} className="rounded-xl bg-blue-600 px-3 py-2 text-xs font-semibold text-white disabled:opacity-50 hover:bg-blue-700 transition-colors">Submit position request</button></div>
                      </div>
                    )}
                    {positionAuthorization.approval_status === "pending" && (
                      <div className="flex flex-wrap items-end gap-2 pt-2">
                        <label className="min-w-[14rem] flex-1 text-xs font-medium text-gray-600">Decision comment<textarea className="mt-1 w-full rounded-lg border border-gray-200 px-3 py-1.5 text-xs" rows={2} value={positionComment} onChange={(e) => setPositionComment(e.target.value)} maxLength={2000} /></label>
                        <button type="button" disabled={positionBusy} onClick={() => decidePosition(true)} className="rounded-xl bg-emerald-600 px-3 py-2 text-xs font-semibold text-white hover:bg-emerald-700">Approve</button>
                        <button type="button" disabled={positionBusy || !positionComment.trim()} onClick={() => decidePosition(false)} className="rounded-xl border border-rose-200 bg-white px-3 py-2 text-xs font-semibold text-rose-700 disabled:opacity-50 hover:bg-rose-50">Reject</button>
                      </div>
                    )}
                    {positionAuthorization.approval_status === "approved" && (
                      <div className="flex flex-wrap items-center gap-2 pt-2">
                        <span className="text-xs text-gray-600">Document readiness and missing fields can be checked here; issue documents from Generated documents.</span>
                        <GenerateDocumentButton canonicalId="HR-ORG-004" subjectType="org" subjectId={positionAuthorization.id} sourceRef={`designation:${positionAuthorization.id}`} label="Check / generate position document" />
                      </div>
                    )}
                  </div>
                )}
              </div>
            </div>

            <button
              type="button"
              onClick={closeDetail}
              className="w-full py-2.5 bg-gray-100 hover:bg-gray-200 text-gray-800 rounded-xl text-xs font-semibold transition-colors"
            >
              Close Panel
            </button>
          </div>
        </div>
      )}

      {/* Add / Edit Designation Modal */}
      {showModal && (
        <div className="fixed inset-0 bg-slate-900/40 backdrop-blur-xs z-50 flex items-center justify-center p-3 sm:p-4">
          <form
            onSubmit={handleSubmit}
            className="bg-white rounded-2xl shadow-2xl w-full max-w-lg max-h-[92vh] flex flex-col overflow-hidden animate-in fade-in zoom-in-95 duration-150 border border-gray-100"
          >
            <div className="px-5 sm:px-6 py-4 border-b border-gray-100 bg-slate-50 flex items-center justify-between shrink-0">
              <div>
                <h3 className="text-base font-bold text-gray-900">{editingId ? "Edit Designation" : "Add New Designation"}</h3>
                <p className="text-xs text-gray-500 mt-0.5">Define role parameters, department alignment, and hierarchy level</p>
              </div>
              <button
                type="button"
                onClick={() => setShowModal(false)}
                className="text-gray-400 hover:text-gray-600 p-1 rounded-lg"
              >
                <X className="w-5 h-5" />
              </button>
            </div>
            <div className="p-5 sm:p-6 space-y-4 overflow-y-auto flex-1">
              {modalError && (
                <div role="alert" className="rounded-xl border border-rose-200 bg-rose-50 px-3.5 py-2.5 text-xs font-medium text-rose-700">
                  {modalError}
                </div>
              )}
              <div>
                <label className="block text-xs font-semibold text-gray-500 uppercase tracking-wider mb-1.5">Designation Title</label>
                <input
                  type="text"
                  value={formData.title}
                  onChange={(e) => setFormData({ ...formData, title: e.target.value })}
                  className="w-full px-3.5 py-2 border border-gray-200 rounded-xl text-sm focus:outline-none focus:ring-2 focus:ring-blue-500/20 focus:border-blue-500 transition-all placeholder:text-gray-400"
                  required
                  placeholder="e.g. Senior Software Engineer"
                />
              </div>
              <div>
                <label htmlFor="designation-department" className="block text-xs font-semibold text-gray-500 uppercase tracking-wider mb-1.5">Department (optional)</label>
                <select
                  id="designation-department"
                  value={formData.department_name}
                  onChange={(e) => setFormData({ ...formData, department_name: e.target.value })}
                  className="w-full px-3.5 py-2 border border-gray-200 rounded-xl text-sm focus:outline-none focus:ring-2 focus:ring-blue-500/20 focus:border-blue-500 bg-white transition-all"
                >
                  <option value="">Any department</option>
                  {formData.department_name && !departments.some((d) => d.name === formData.department_name) && (
                    <option value={formData.department_name}>{formData.department_name}</option>
                  )}
                  {departments.length === 0 ? (
                    <option value="" disabled>No departments available. Please create a department first.</option>
                  ) : (
                    departments.map((dept) => (
                      <option key={dept.id} value={dept.name}>{dept.name}</option>
                    ))
                  )}
                </select>
              </div>
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
                <div>
                  <label htmlFor="designation-level" className="block text-xs font-semibold text-gray-500 uppercase tracking-wider mb-1.5">Hierarchy Level</label>
                  <select
                    id="designation-level"
                    aria-label="Hierarchy Level"
                    value={formData.level}
                    onChange={(e) => setFormData({ ...formData, level: e.target.value })}
                    className="w-full px-3.5 py-2 border border-gray-200 rounded-xl text-sm focus:outline-none focus:ring-2 focus:ring-blue-500/20 focus:border-blue-500 bg-white transition-all"
                  >
                    <option value="">No level yet</option>
                    {levelOptions.map((opt) => <option key={opt.value} value={opt.value}>{opt.label}</option>)}
                  </select>
                </div>
                <div>
                  <label className="block text-xs font-semibold text-gray-500 uppercase tracking-wider mb-1.5">Status</label>
                  <select
                    value={formData.status}
                    onChange={(e) => setFormData({ ...formData, status: e.target.value })}
                    className="w-full px-3.5 py-2 border border-gray-200 rounded-xl text-sm focus:outline-none focus:ring-2 focus:ring-blue-500/20 focus:border-blue-500 bg-white transition-all"
                  >
                    {STATUS_OPTIONS.map((opt) => <option key={opt.value} value={opt.value}>{opt.label}</option>)}
                  </select>
                </div>
              </div>
              {!editingId ? (
                <PeopleMultiPicker id="designation-new-people" label="Give it to employees (optional)" value={newPeople} onChange={setNewPeople} />
              ) : (
                <p className="rounded-xl bg-gray-50 px-3.5 py-2.5 text-xs text-gray-600 border border-gray-100">
                  {peopleCount(records.find((r) => r.id === editingId)?.employees_count)} hold this designation. People get it from their job title: change an employee's job title to move them.
                </p>
              )}
              <div>
                <label className="block text-xs font-semibold text-gray-500 uppercase tracking-wider mb-1.5">Description</label>
                <textarea
                  rows="3"
                  value={formData.description}
                  onChange={(e) => setFormData({ ...formData, description: e.target.value })}
                  className="w-full px-3.5 py-2 border border-gray-200 rounded-xl text-sm focus:outline-none focus:ring-2 focus:ring-blue-500/20 focus:border-blue-500 transition-all placeholder:text-gray-400"
                  placeholder="Brief details about responsibilities..."
                />
              </div>
            </div>
            <div className="px-5 sm:px-6 py-4 bg-slate-50 border-t border-gray-100 flex justify-end gap-2.5 shrink-0">
              <button
                type="button"
                onClick={() => setShowModal(false)}
                className="px-4 py-2 border border-gray-200 rounded-xl text-xs font-semibold text-gray-700 bg-white hover:bg-gray-50 transition-colors shadow-2xs"
              >
                Cancel
              </button>
              <button
                type="submit"
                className="px-4 py-2 bg-gradient-to-r from-blue-600 to-indigo-600 hover:from-blue-700 hover:to-indigo-700 text-white rounded-xl text-xs font-semibold transition-all shadow-sm active:scale-[0.98]"
              >
                Save Designation
              </button>
            </div>
          </form>
        </div>
      )}

      {moveFor && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/50 p-4" role="dialog" aria-modal="true"
          aria-labelledby="move-delete-title" onKeyDown={(e) => { if (e.key === "Escape" && !deletingId) setMoveFor(null); }}>
          <div className="w-full max-w-md rounded-2xl border border-gray-100 bg-white p-6 shadow-2xl">
            <h3 id="move-delete-title" className="text-base font-bold text-gray-900">Delete “{moveFor.title}”?</h3>
            <p className="mt-2 text-sm text-gray-600">
              {holderCount(moveFor)} {holderCount(moveFor) === 1 ? "person holds" : "people hold"} this designation. Choose where they move;
              their job title changes to it too. Then “{moveFor.title}” is deleted.
            </p>
            <label htmlFor="move-delete-target" className="mt-4 block text-xs font-semibold text-gray-700">Move them to</label>
            <select id="move-delete-target" value={moveTo} onChange={(e) => { setMoveTo(e.target.value); setMoveError(""); }}
              className="mt-1 w-full rounded-xl border border-gray-200 bg-white px-3 py-2 text-sm text-gray-800">
              <option value="">Choose a designation</option>
              {records.filter((r) => r.id !== moveFor.id && String(r.status || "active").toLowerCase() === "active")
                .sort((a, b) => String(a.title).localeCompare(String(b.title)))
                .map((r) => <option key={r.id} value={r.id}>{r.title}{r.department_name ? ` · ${r.department_name}` : ""}</option>)}
            </select>
            {moveError && <p role="alert" className="mt-2 text-xs font-medium text-rose-700">{moveError}</p>}
            <div className="mt-5 flex flex-wrap items-center justify-between gap-2">
              <button type="button" onClick={markInactiveInstead} disabled={Boolean(deletingId)}
                className="rounded-xl px-3 py-2 text-xs font-semibold text-gray-600 hover:bg-gray-100 disabled:opacity-50">Mark inactive instead</button>
              <div className="flex gap-2">
                <button type="button" onClick={() => setMoveFor(null)} disabled={Boolean(deletingId)}
                  className="rounded-xl border border-gray-200 px-4 py-2 text-xs font-semibold text-gray-700 hover:bg-gray-50">Cancel</button>
                <button type="button" onClick={moveAndDelete} disabled={Boolean(deletingId) || !moveTo}
                  className="rounded-xl bg-rose-600 px-4 py-2 text-xs font-semibold text-white hover:bg-rose-700 disabled:opacity-50">
                  {deletingId ? "Deleting…" : "Move and delete"}
                </button>
              </div>
            </div>
          </div>
        </div>
      )}
    </DesignationLayout>
  );
}
