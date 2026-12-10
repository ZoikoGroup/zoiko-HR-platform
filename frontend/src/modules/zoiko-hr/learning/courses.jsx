import { useState, useEffect, useRef } from "react";
import HRPage from "../../../components/HRPage";
import SearchableSelect from "../../../components/SearchableSelect";
import { urlParam } from "../../../utils/learningAccess";
import { AlertTriangle, BookOpen, CheckCircle2, FolderTree, Pencil, Trash2, UserPlus, X } from "lucide-react";
import { Notice, StatTile } from "../../../components/ui/moduleKit";
import AssignCourseDialog from "./AssignCourseDialog.jsx";
import {
  getCourses,
  createCourse,
  updateCourse,
  deleteCourse,
  getCourseById,
  getDepartments,
} from "../../../service/hrService";
import {
  COURSE_TYPES, COURSE_STATUSES, EMPTY_COURSE, courseToForm, validateCourseForm, coursePayload,
  serverCourseErrors, missingDetails, typeLabel, CATEGORY_SUGGESTIONS, PROVIDER_SUGGESTIONS, choiceOptions, departmentNames,
} from "../../../utils/courseForm";

const ITEMS_PER_PAGE = 8;

/** Up to seven page numbers around the current one, so a long catalog does not render hundreds of buttons. */
export function pageWindow(page, totalPages, size = 7) {
  const start = Math.max(1, Math.min(page - Math.floor(size / 2), totalPages - size + 1));
  return Array.from({ length: Math.min(size, totalPages) }, (_, i) => start + i);
}

const inputBase = "w-full border rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 dark:bg-[#0f172a] dark:text-[#f1f5f9]";

// One form for adding and editing, so both ask for (and check) exactly the same things.
function CourseForm({ title, form, setForm, errors, setErrors, submitting, submitLabel, busyLabel, onSubmit, onCancel, showStatus,
  choices = {} }) {
  const setValue = (key, value) => {
    setForm((prev) => ({ ...prev, [key]: value }));
    setErrors((prev) => (prev[key] || prev.submit ? { ...prev, [key]: undefined, submit: undefined } : prev));
  };
  const set = (key) => (e) => setValue(key, e.target.value);
  // BUG-54: Category, Provider and Department are dropdowns (searchable, same look as Course Type)
  const categoryOptions = choiceOptions(choices.categories, CATEGORY_SUGGESTIONS, form.category);
  const providerOptions = choiceOptions(choices.providers, PROVIDER_SUGGESTIONS, form.provider);
  const departmentOptions = choiceOptions(choices.departments, [], form.department);
  const box = (name) => `${inputBase} ${errors[name] ? "border-red-300" : "border-gray-200 dark:border-[#334155]"}`;
  const err = (name) => (errors[name] ? <p role="alert" className="text-red-500 text-xs mt-1">{errors[name]}</p> : null);
  const star = <span className="text-red-500"> *</span>;

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/50 backdrop-blur-sm">
      <div className="bg-white dark:bg-[#1e293b] rounded-2xl shadow-2xl ring-1 ring-black/5 overflow-hidden w-full max-w-lg mx-4 max-h-[90vh] overflow-y-auto">
        <div className="flex justify-between items-center gap-3 px-6 py-4 bg-gradient-to-r from-[var(--zhr-band-from)] via-[var(--zhr-band-via)] to-[var(--zhr-band-to)] text-white">
          <h2 className="text-lg font-bold text-white">{title}</h2>
          <button type="button" aria-label="Close" onClick={onCancel} className="grid h-8 w-8 place-items-center rounded-lg text-slate-300 hover:bg-white/10 hover:text-white text-xl leading-none">&times;</button>
        </div>
        <form noValidate onSubmit={onSubmit} className="p-6 space-y-4">
          {errors.submit && <div role="alert" className="px-3 py-2 bg-red-50 dark:bg-red-900/20 border border-red-200 dark:border-red-800 text-red-700 dark:text-red-300 text-sm rounded-lg">{errors.submit}</div>}
          <p className="text-xs text-gray-400 dark:text-[#94a3b8]">Fields marked <span className="text-red-500">*</span> are required. Learners see all of them.</p>

          <div>
            <label htmlFor="c-title" className="block text-sm font-medium text-gray-700 dark:text-[#e2e8f0] mb-1">Course Name{star}</label>
            <input id="c-title" type="text" value={form.title} maxLength={200} aria-invalid={!!errors.title} onChange={set("title")} className={box("title")} />
            {err("title")}
          </div>

          <div>
            <label htmlFor="c-desc" className="block text-sm font-medium text-gray-700 dark:text-[#e2e8f0] mb-1">Description{star}</label>
            <textarea id="c-desc" rows={3} value={form.description} maxLength={5000} aria-invalid={!!errors.description} onChange={set("description")} className={box("description")} />
            {err("description")}
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
            <div>
              <label htmlFor="c-category" className="block text-sm font-medium text-gray-700 dark:text-[#e2e8f0] mb-1">Category{star}</label>
              <SearchableSelect id="c-category" value={form.category} onChange={(v) => setValue("category", String(v).slice(0, 100))}
                options={categoryOptions} placeholder="Select category" allowCustom invalid={!!errors.category}
                searchPlaceholder="Search or type a new category…" listLabel="Categories" className={box("category")} />
              {err("category")}
            </div>
            <div>
              <label htmlFor="c-provider" className="block text-sm font-medium text-gray-700 dark:text-[#e2e8f0] mb-1">Provider{star}</label>
              <SearchableSelect id="c-provider" value={form.provider} onChange={(v) => setValue("provider", String(v).slice(0, 150))}
                options={providerOptions} placeholder="Select provider" allowCustom invalid={!!errors.provider}
                searchPlaceholder="Search or type a new provider…" listLabel="Providers" className={box("provider")} />
              {err("provider")}
            </div>
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
            <div>
              <label htmlFor="c-type" className="block text-sm font-medium text-gray-700 dark:text-[#e2e8f0] mb-1">Course Type{star}</label>
              <select id="c-type" value={form.course_type} aria-invalid={!!errors.course_type} onChange={set("course_type")} className={box("course_type")}>
                <option value="">Select type</option>
                {COURSE_TYPES.map((t) => <option key={t.value} value={t.value}>{t.label}</option>)}
              </select>
              {err("course_type")}
            </div>
            <div>
              <label htmlFor="c-duration" className="block text-sm font-medium text-gray-700 dark:text-[#e2e8f0] mb-1">Duration (hours){star}</label>
              <input id="c-duration" type="number" min={1} max={1000} step={1} value={form.duration} aria-invalid={!!errors.duration} onChange={set("duration")} placeholder="e.g. 10" className={box("duration")} />
              {err("duration")}
            </div>
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
            <div>
              <label htmlFor="c-dept" className="block text-sm font-medium text-gray-700 dark:text-[#e2e8f0] mb-1">Department</label>
              <SearchableSelect id="c-dept" value={form.department} onChange={(v) => setValue("department", v)}
                options={departmentOptions} placeholder="All departments" allowEmpty emptyLabel="All departments"
                invalid={!!errors.department} searchPlaceholder="Search departments…" listLabel="Departments"
                noMatchText="No department by that name. Add it in Departments first." className={box("department")} />
              {err("department")}
            </div>
            <div>
              <label htmlFor="c-link" className="block text-sm font-medium text-gray-700 dark:text-[#e2e8f0] mb-1">Resource Link</label>
              <input id="c-link" type="text" value={form.resource_link} maxLength={500} aria-invalid={!!errors.resource_link} onChange={set("resource_link")} placeholder="https://example.com/course" className={box("resource_link")} />
              {err("resource_link")}
            </div>
          </div>

          {showStatus && (
            <div>
              <label htmlFor="c-status" className="block text-sm font-medium text-gray-700 dark:text-[#e2e8f0] mb-1">Status</label>
              <select id="c-status" value={form.status} onChange={set("status")} className={box("status")}>
                {COURSE_STATUSES.map((st) => <option key={st.value} value={st.value}>{st.label}</option>)}
              </select>
              <p className="text-[11px] text-gray-400 dark:text-[#94a3b8] mt-1">Learners only see active courses.</p>
              {err("status")}
            </div>
          )}

          <div className="flex justify-end gap-3 pt-4 border-t border-gray-100 dark:border-[#334155]">
            <button type="button" onClick={onCancel} className="px-4 py-2 text-sm border border-gray-200 dark:border-[#334155] rounded-lg hover:bg-gray-50 dark:hover:bg-[#0f172a]">Cancel</button>
            <button type="submit" disabled={submitting} className="px-4 py-2 text-sm bg-gradient-to-r from-blue-600 to-indigo-600 hover:from-blue-700 hover:to-indigo-700 text-white rounded-xl font-semibold shadow-sm disabled:bg-blue-400">
              {submitting ? busyLabel : submitLabel}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}

export default function LearningCourses({ isTab }) {
  const [courses, setCourses] = useState([]);
  // the list is paged, searched and filtered on the server (audit L9: a client-side list stopped at 100 courses)
  const [meta, setMeta] = useState({ total: 0, catalogTotal: 0, categories: [], incomplete: 0 });
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [search, setSearch] = useState("");
  const [query, setQuery] = useState("");
  const [categoryFilter, setCategoryFilter] = useState("");
  const [detailsFilter, setDetailsFilter] = useState("");
  const [statusFilter, setStatusFilter] = useState(() => urlParam("status", ["active", "inactive"]));   // BUG-58: Active Courses     // BUG-55: "complete" | "incomplete" from the summary cards
  const [departments, setDepartments] = useState([]);
  const tableRef = useRef(null);
  const categoryRef = useRef(null);
  const [currentPage, setCurrentPage] = useState(1);
  const [showCreateModal, setShowCreateModal] = useState(false);
  const [editItem, setEditItem] = useState(null);
  const [detailItem, setDetailItem] = useState(null);
  const [assignItem, setAssignItem] = useState(null);         // the course being assigned to employees
  const [submitting, setSubmitting] = useState(false);
  const [formData, setFormData] = useState({ ...EMPTY_COURSE });
  const [formErrors, setFormErrors] = useState({});

  const latest = useRef(0);
  const fetchCourses = async () => {
    const ticket = ++latest.current;                 // a slower, older answer never overwrites a newer one
    setLoading(true);
    setError(null);
    try {
      const data = await getCourses({ page: currentPage, per_page: ITEMS_PER_PAGE, search: query || undefined,
        category: categoryFilter || undefined, details: detailsFilter || undefined, ...(statusFilter ? { status: statusFilter } : {}) });
      if (ticket !== latest.current) return;
      const raw = data?.items || (Array.isArray(data) ? data : []);
      const items = Array.isArray(raw) ? raw : [];
      setCourses(items);
      setMeta({
        total: Number.isFinite(data?.total) ? data.total : items.length,
        catalogTotal: Number.isFinite(data?.catalog_total) ? data.catalog_total : Number.isFinite(data?.total) ? data.total : items.length,
        categories: Array.isArray(data?.categories) ? data.categories : [...new Set(items.map((c) => c.category).filter(Boolean))],
        providers: Array.isArray(data?.providers) ? data.providers : [...new Set(items.map((c) => c.provider).filter(Boolean))],
        incomplete: Number.isFinite(data?.incomplete) ? data.incomplete : items.filter((c) => missingDetails(c).length > 0).length,
      });
    } catch (err) {
      if (ticket !== latest.current) return;
      setError(err.message || "Failed to load courses");
      setCourses([]);
    } finally {
      if (ticket === latest.current) setLoading(false);
    }
  };

  // typing waits a moment before asking the server, so each keystroke is not a request
  useEffect(() => {
    const t = setTimeout(() => setQuery(search.trim()), 300);
    return () => clearTimeout(t);
  }, [search]);

  useEffect(() => {
    fetchCourses();
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [currentPage, query, categoryFilter, detailsFilter, statusFilter]);

  useEffect(() => {
    let live = true;
    getDepartments().then((r) => { if (live) setDepartments(departmentNames(r)); }).catch(() => {});
    return () => { live = false; };
  }, []);

  const stats = { total: meta.catalogTotal, categories: meta.categories.length, incomplete: meta.incomplete };
  const categories = meta.categories;
  const filtering = Boolean(query || search.trim() || categoryFilter || detailsFilter || statusFilter);
  const choices = { categories, providers: meta.providers || [], departments };

  // BUG-55: each summary card filters the catalog (or shows it all) and brings the list into view
  const showList = () => tableRef.current?.scrollIntoView?.({ behavior: "smooth", block: "start" });
  const pickDetails = (value) => { setDetailsFilter((cur) => (cur === value ? "" : value)); setCurrentPage(1); showList(); };
  const showAll = () => { setSearch(""); setQuery(""); setCategoryFilter(""); setDetailsFilter(""); setStatusFilter(""); setCurrentPage(1); showList(); };
  const pickCategory = () => { showList(); setTimeout(() => categoryRef.current?.focus(), 0); };

  const totalPages = Math.max(1, Math.ceil(meta.total / ITEMS_PER_PAGE));
  const safePage = Math.min(currentPage, totalPages);
  const paginated = courses;

  useEffect(() => {
    if (!loading && currentPage > totalPages) setCurrentPage(totalPages);
  }, [totalPages, currentPage, loading]);

  const openCreate = () => { setFormData({ ...EMPTY_COURSE }); setFormErrors({}); setShowCreateModal(true); };
  const closeForm = () => { setShowCreateModal(false); setEditItem(null); setFormErrors({}); };

  const openEdit = (course) => {
    setEditItem(course);
    setFormData(courseToForm(course));
    setFormErrors({});
  };

  const save = async (e, existing) => {
    e.preventDefault();
    const errors = validateCourseForm(formData);
    setFormErrors(errors);
    if (Object.keys(errors).length > 0) return;
    setSubmitting(true);
    try {
      const payload = coursePayload(formData);
      if (existing) await updateCourse(existing.id, payload);
      else await createCourse({ ...payload, status: undefined });
      closeForm();
      await fetchCourses();
    } catch (err) {
      // the server's refusal appears under its own field; the dialog stays open so nothing typed is lost
      const fields = serverCourseErrors(err?.validation);
      setFormErrors(Object.keys(fields).length ? fields : { submit: err.message || (existing ? "The course could not be updated." : "The course could not be created.") });
    } finally {
      setSubmitting(false);
    }
  };

  const handleDelete = async (course) => {
    if (!window.confirm(`Delete "${course.course_name}"?`)) return;
    try {
      await deleteCourse(course.id);
      await fetchCourses();
    } catch (err) {
      setError(err.message || "Failed to delete course");
    }
  };

  const openDetail = async (id) => {
    try {
      const data = await getCourseById(id);
      setDetailItem(data);
    } catch (err) {
      setError(err.message || "Failed to load course details");
    }
  };

  if (loading && courses.length === 0 && !filtering && meta.catalogTotal === 0) {
    const loadingEl = (
      <div className="flex justify-center items-center py-20">
        <div className="animate-spin rounded-full h-8 w-8 border-b-2 border-blue-600"></div>
        <span className="ml-3 text-gray-500 dark:text-[#94a3b8]">Loading courses...</span>
      </div>
    );
    if (isTab) return loadingEl;
    return (
      <HRPage title="Courses" subtitle="Manage course catalog, categories, and providers.">
        {loadingEl}
      </HRPage>
    );
  }

  const content = (
    <>
      {error && (
        <div role="alert" className="mb-4 px-4 py-3 bg-red-50 dark:bg-red-900/20 border border-red-200 dark:border-red-800 text-red-700 dark:text-red-300 rounded-lg flex justify-between items-center">
          <span>{error}</span>
          <button onClick={() => setError(null)} aria-label="Dismiss" className="text-red-500 hover:text-red-700 font-bold">&times;</button>
        </div>
      )}

      <div className="space-y-6">
        <div className="grid grid-cols-2 gap-3 sm:gap-4 lg:grid-cols-4">
          <StatTile label="Courses in catalog" value={stats.total} icon={BookOpen} tone="blue" hint="every course you offer"
            onClick={showAll} active={!filtering} title="Show every course" />
          <StatTile label="Categories" value={stats.categories} icon={FolderTree} tone="violet" hint="topics the catalog covers"
            onClick={pickCategory} active={Boolean(categoryFilter)} title="Pick a category to filter the catalog" />
          <StatTile label="Complete details" value={Math.max(0, stats.total - stats.incomplete)} of={stats.total || undefined} icon={CheckCircle2} tone="green"
            onClick={() => pickDetails("complete")} active={detailsFilter === "complete"} />
          <StatTile label="Need details" value={stats.incomplete} icon={AlertTriangle} tone={stats.incomplete > 0 ? "amber" : "gray"} hint="missing a description, provider, type or duration"
            onClick={() => pickDetails("incomplete")} active={detailsFilter === "incomplete"} />
        </div>
        {stats.incomplete > 0 && (
          <Notice tone="amber" icon={AlertTriangle}>
            <span className="font-bold">{stats.incomplete}</span> incomplete course{stats.incomplete === 1 ? "" : "s"}, edit to fill in the missing details
          </Notice>
        )}
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 className="text-base font-bold text-slate-900 dark:text-slate-100">Course catalog</h2>
            <p className="text-xs text-slate-500 dark:text-slate-400">Open a course for its details, assign it to people, or edit it.</p>
          </div>
          <button onClick={openCreate} className="bg-gradient-to-r from-blue-600 to-indigo-600 hover:from-blue-700 hover:to-indigo-700 text-white text-sm font-semibold px-4 py-2 rounded-xl shadow-sm transition-colors">
            + Add Course
          </button>
        </div>

        {(meta.catalogTotal > 0 || filtering) && (
          <div ref={tableRef} className="flex scroll-mt-4 flex-wrap items-center gap-3">
            <input
              type="text"
              placeholder="Search by title, category, or provider..."
              value={search}
              onChange={(e) => { setSearch(e.target.value); setCurrentPage(1); }}
              className="border border-slate-200 dark:border-[#334155] rounded-xl px-3 py-2 text-sm bg-white dark:bg-[#0f172a] w-64 focus:outline-none focus:ring-2 focus:ring-blue-500 dark:bg-[#0f172a] dark:text-[#f1f5f9]"
            />
            <select
              ref={categoryRef}
              aria-label="Filter by category"
              value={categoryFilter}
              onChange={(e) => { setCategoryFilter(e.target.value); setCurrentPage(1); }}
              className="border border-slate-200 dark:border-[#334155] rounded-xl px-3 py-2 text-sm bg-white dark:bg-[#0f172a] focus:outline-none focus:ring-2 focus:ring-blue-500 dark:bg-[#0f172a] dark:text-[#f1f5f9]"
            >
              <option value="">All Categories</option>
              {categories.map((cat) => <option key={cat} value={cat}>{cat}</option>)}
            </select>
            {statusFilter && (
              <span className="inline-flex items-center gap-1.5 rounded-full border border-blue-200 bg-blue-50 px-3 py-1 text-xs font-semibold text-blue-700">
                {statusFilter === "active" ? "Active courses" : "Inactive courses"}
                <button type="button" onClick={() => { setStatusFilter(""); setCurrentPage(1); }} aria-label="Clear the status filter"
                  className="rounded-full p-0.5 hover:bg-blue-100"><X size={12} aria-hidden="true" /></button>
              </span>
            )}
            {detailsFilter && (
              <span className="inline-flex items-center gap-1.5 rounded-full border border-blue-200 bg-blue-50 px-3 py-1 text-xs font-semibold text-blue-700">
                {detailsFilter === "incomplete" ? "Need details" : "Complete details"}
                <button type="button" onClick={() => { setDetailsFilter(""); setCurrentPage(1); }} aria-label="Clear the details filter"
                  className="rounded-full p-0.5 hover:bg-blue-100"><X size={12} aria-hidden="true" /></button>
              </span>
            )}
          </div>
        )}

        {courses.length === 0 && !loading ? (
          <div className="text-center py-16 bg-white dark:bg-[#1e293b] rounded-2xl border border-slate-200/80 dark:border-[#334155] shadow-[0_2px_12px_rgba(10,17,40,0.04)]">
            <span className="mx-auto mb-3 grid h-14 w-14 place-items-center rounded-2xl bg-gradient-to-br from-blue-50 to-indigo-100 text-blue-500 dark:from-slate-700 dark:to-slate-800"><BookOpen className="h-7 w-7" aria-hidden="true" /></span>
            <p className="text-gray-500 dark:text-[#94a3b8] font-medium">
              {!filtering && meta.catalogTotal === 0 ? "No courses yet. Add your first course to get started." : "No courses match your search criteria."}
            </p>
          </div>
        ) : (
          <div className="bg-white dark:bg-[#1e293b] rounded-2xl border border-slate-200/80 dark:border-[#334155] shadow-[0_2px_12px_rgba(10,17,40,0.04)] overflow-hidden">
            <div className="overflow-x-auto">
              <table className="w-full text-sm">
                <thead className="bg-slate-50/80 dark:bg-[#0f172a] border-b border-slate-100 dark:border-[#334155]">
                  <tr>
                    {["Title", "Type", "Department", "Category", "Provider", "Duration (hrs)", "Learners", "Status"].map((h) => (
                      <th key={h} className="text-left px-4 py-3 text-[11px] font-bold uppercase tracking-wider text-slate-400">{h}</th>
                    ))}
                    <th className="text-right px-4 py-3 text-[11px] font-bold uppercase tracking-wider text-slate-400">Actions</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-gray-50 dark:divide-[#334155]">
                  {paginated.map((c) => {
                    const gaps = missingDetails(c);
                    return (
                      <tr key={c.id} className="hover:bg-blue-50/40 dark:hover:bg-[#0f172a] transition-colors">
                        <td className="px-4 py-3 font-medium text-gray-800 dark:text-[#f1f5f9]">
                          <button onClick={() => openDetail(c.id)} className="text-blue-600 hover:text-blue-800 hover:underline font-medium text-left">
                            {c.course_name}
                          </button>
                          {gaps.length > 0 && (
                            <span title={`Missing: ${gaps.join(", ")}`} className="ml-2 inline-block px-1.5 py-0.5 rounded text-[10px] font-medium bg-amber-100 text-amber-800 dark:text-amber-300 align-middle">Incomplete</span>
                          )}
                        </td>
                        <td className="px-4 py-3 text-gray-500 dark:text-[#94a3b8]">{c.course_type ? typeLabel(c.course_type) : <span className="text-gray-300 dark:text-[#475569]">-</span>}</td>
                        <td className="px-4 py-3">
                          {c.department ? <span className="inline-block px-2 py-0.5 rounded-full text-xs font-medium bg-amber-50 dark:bg-amber-900/20 text-amber-700">{c.department}</span> : <span className="text-gray-300 dark:text-[#475569]">-</span>}
                        </td>
                        <td className="px-4 py-3">
                          {c.category ? <span className="inline-block px-2 py-0.5 rounded-full text-xs font-medium bg-blue-50 dark:bg-blue-900/30 text-blue-700 dark:text-blue-300">{c.category}</span> : <span className="text-gray-300 dark:text-[#475569]">-</span>}
                        </td>
                        <td className="px-4 py-3 text-gray-500 dark:text-[#94a3b8]">{c.provider || <span className="text-gray-300 dark:text-[#475569]">-</span>}</td>
                        <td className="px-4 py-3 text-gray-500 dark:text-[#94a3b8]">{c.duration_hours != null ? c.duration_hours : <span className="text-gray-300 dark:text-[#475569]">-</span>}</td>
                        <td className="px-4 py-3 text-gray-700 dark:text-[#e2e8f0]" title="Employees assigned or enrolled (not dropped)">{c.learners_count ?? 0}</td>
                        <td className="px-4 py-3">
                          <span className={`inline-block px-2 py-0.5 rounded-full text-xs font-medium capitalize ${c.status === "active" ? "bg-green-50 dark:bg-green-900/20 text-green-700" : "bg-gray-100 dark:bg-[#0f172a] text-gray-500 dark:text-[#94a3b8]"}`}>
                            {c.status || "inactive"}
                          </span>
                        </td>
                        <td className="px-4 py-3 text-right">
                          {/* BUG-57: separate, spaced buttons with icons; Delete set apart from the others */}
                          <div className="flex items-center justify-end gap-3 whitespace-nowrap" data-testid="course-actions">
                            <button type="button" onClick={() => setAssignItem(c)} disabled={c.status !== "active"} aria-label={`Assign ${c.course_name}`}
                              title={c.status === "active" ? "Assign to employees" : "Set the course to Active to assign it"}
                              className="inline-flex items-center gap-1 rounded-lg border border-emerald-200 bg-emerald-50 px-2.5 py-1.5 text-xs font-semibold text-emerald-700 transition hover:bg-emerald-100 disabled:cursor-not-allowed disabled:border-gray-200 disabled:bg-gray-50 disabled:text-gray-400">
                              <UserPlus size={13} aria-hidden="true" />Assign</button>
                            <button type="button" onClick={() => openEdit(c)} aria-label={`Edit ${c.course_name}`} title="Edit this course"
                              className="inline-flex items-center gap-1 rounded-lg border border-blue-200 bg-blue-50 px-2.5 py-1.5 text-xs font-semibold text-blue-700 transition hover:bg-blue-100">
                              <Pencil size={13} aria-hidden="true" />Edit</button>
                            <span aria-hidden="true" className="h-5 w-px bg-slate-200 dark:bg-slate-600" />
                            <button type="button" onClick={() => handleDelete(c)} aria-label={`Delete ${c.course_name}`} title="Delete this course"
                              className="inline-flex items-center gap-1 rounded-lg border border-red-200 bg-white px-2.5 py-1.5 text-xs font-semibold text-red-600 transition hover:bg-red-50 dark:bg-transparent">
                              <Trash2 size={13} aria-hidden="true" />Delete</button>
                          </div>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>

            {totalPages > 1 && (
              <div className="flex justify-between items-center px-6 py-3 border-t border-gray-100 dark:border-[#334155]">
                <span className="text-xs text-gray-400 dark:text-[#94a3b8]">Page {safePage} of {totalPages} · {meta.total} course{meta.total === 1 ? "" : "s"}</span>
                <div className="flex gap-1">
                  <button onClick={() => setCurrentPage((p) => Math.max(1, p - 1))} disabled={safePage <= 1} className="px-3 py-1 text-xs border border-gray-200 dark:border-[#334155] rounded disabled:opacity-40 hover:bg-gray-50 dark:hover:bg-[#0f172a]">Prev</button>
                  {pageWindow(safePage, totalPages).map((p) => (
                    <button key={p} onClick={() => setCurrentPage(p)} className={`px-3 py-1 text-xs border rounded ${p === safePage ? "bg-blue-600 text-white border-blue-600" : "border-gray-200 dark:border-[#334155] hover:bg-gray-50 dark:hover:bg-[#0f172a]"}`}>{p}</button>
                  ))}
                  <button onClick={() => setCurrentPage((p) => Math.min(totalPages, p + 1))} disabled={safePage >= totalPages} className="px-3 py-1 text-xs border border-gray-200 dark:border-[#334155] rounded disabled:opacity-40 hover:bg-gray-50 dark:hover:bg-[#0f172a]">Next</button>
                </div>
              </div>
            )}
          </div>
        )}
      </div>

      {showCreateModal && (
        <CourseForm title="Add New Course" form={formData} setForm={setFormData} errors={formErrors} setErrors={setFormErrors}
          submitting={submitting} submitLabel="Add Course" busyLabel="Adding..." onSubmit={(e) => save(e, null)} onCancel={closeForm} showStatus={false} choices={choices} />
      )}

      {editItem && (
        <CourseForm title="Edit Course" form={formData} setForm={setFormData} errors={formErrors} setErrors={setFormErrors}
          submitting={submitting} submitLabel="Update Course" busyLabel="Updating..." onSubmit={(e) => save(e, editItem)} onCancel={closeForm} showStatus choices={choices} />
      )}

      {assignItem && (
        <AssignCourseDialog course={assignItem} onClose={() => setAssignItem(null)} onAssigned={() => fetchCourses()} />
      )}

      {detailItem && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/50 backdrop-blur-sm" onClick={() => setDetailItem(null)}>
          <div role="dialog" aria-label="Course details" className="bg-white dark:bg-[#1e293b] rounded-2xl shadow-2xl ring-1 ring-black/5 overflow-hidden w-full max-w-lg mx-4 max-h-[90vh] overflow-y-auto" onClick={(e) => e.stopPropagation()}>
            <div className="flex justify-between items-start gap-3 px-6 py-4 bg-gradient-to-r from-[var(--zhr-band-from)] via-[var(--zhr-band-via)] to-[var(--zhr-band-to)] text-white">
              <div>
                <h2 className="text-lg font-bold text-white">{detailItem.course_name}</h2>
                <span className={`inline-block mt-1 px-2 py-0.5 rounded-full text-xs font-medium capitalize ${detailItem.status === "active" ? "bg-green-50 dark:bg-green-900/20 text-green-700" : "bg-gray-100 dark:bg-[#0f172a] text-gray-500 dark:text-[#94a3b8]"}`}>{detailItem.status}</span>
              </div>
              <button aria-label="Close" onClick={() => setDetailItem(null)} className="grid h-8 w-8 place-items-center rounded-lg text-slate-300 hover:bg-white/10 hover:text-white text-xl leading-none">&times;</button>
            </div>
            <div className="p-6 space-y-4 text-sm">
              {missingDetails(detailItem).length > 0 && (
                <p role="alert" className="px-3 py-2 bg-amber-50 dark:bg-amber-900/20 border border-amber-200 dark:border-amber-800 text-amber-800 dark:text-amber-300 rounded-lg">
                  This course is missing: {missingDetails(detailItem).join(", ")}. Edit it to complete the information.
                </p>
              )}
              <div>
                <p className="text-xs text-gray-400 dark:text-[#94a3b8] mb-1">Description</p>
                <p className="text-gray-700 dark:text-[#e2e8f0] whitespace-pre-wrap">{detailItem.description || "Not provided"}</p>
              </div>
              <dl className="grid grid-cols-1 sm:grid-cols-2 gap-4">
                {[
                  ["Course type", detailItem.course_type ? typeLabel(detailItem.course_type) : "Not provided"],
                  ["Category", detailItem.category || "Not provided"],
                  ["Provider", detailItem.provider || "Not provided"],
                  ["Duration", detailItem.duration_hours != null ? `${detailItem.duration_hours} hour${detailItem.duration_hours === 1 ? "" : "s"}` : "Not provided"],
                  ["Department", detailItem.department || "Not specified"],
                ].map(([label, value]) => (
                  <div key={label}><dt className="text-xs text-gray-400 dark:text-[#94a3b8]">{label}</dt><dd className="font-medium text-gray-800 dark:text-[#f1f5f9]">{value}</dd></div>
                ))}
                <div>
                  <dt className="text-xs text-gray-400 dark:text-[#94a3b8]">Resource</dt>
                  <dd className="font-medium">
                    {detailItem.resource_link ? <a href={detailItem.resource_link} target="_blank" rel="noopener noreferrer" className="text-blue-600 hover:underline break-all">Open course link</a> : <span className="text-gray-800 dark:text-[#f1f5f9]">Not provided</span>}
                  </dd>
                </div>
              </dl>
            </div>
          </div>
        </div>
      )}
    </>
  );

  if (isTab) return content;

  return (
    <HRPage title="Courses" subtitle="Manage course catalog, categories, and providers.">
      {content}
    </HRPage>
  );
}
