import StructureInput from "../../../components/StructureInput";
import { useState, useEffect, useRef } from "react";
import { urlParam } from "../../../utils/learningAccess";
import HRPage from "../../../components/HRPage";
import { AlertTriangle, CalendarClock, CheckCircle2, GraduationCap, PlayCircle } from "lucide-react";
import { Notice, StatTile } from "../../../components/ui/moduleKit";
import {
  getTrainingPrograms,
  createTrainingProgram,
  updateTrainingProgram,
  deleteTrainingProgram,
  getTrainingProgramById,
  getHrEmployees,
  getCourses,
} from "../../../service/hrService";
import { formatDateTime } from "../../../utils/dateTime";
import { isLearningAdmin } from "../../../utils/learningAccess";
import ProgramParticipants from "./ProgramParticipants.jsx";
import {
  PROGRAM_STATUSES, EMPTY_PROGRAM, statusOptions, programToForm, validateProgramForm, programPayload,
  serverProgramErrors, missingProgramDetails, dateText,
} from "../../../utils/programForm";

const STATUS_COLORS = {
  planned: "bg-yellow-100 text-yellow-700",
  active: "bg-green-100 text-green-700",
  completed: "bg-blue-100 text-blue-700 dark:text-blue-300",
  cancelled: "bg-red-100 text-red-700 dark:text-red-300",
};

const ITEMS_PER_PAGE = 10;
const INSTRUCTOR_PAGE = 200;

/** Up to seven page numbers around the current one. */
function pageWindow(page, totalPages, size = 7) {
  const start = Math.max(1, Math.min(page - Math.floor(size / 2), totalPages - size + 1));
  return Array.from({ length: Math.min(size, totalPages) }, (_, i) => start + i);
}
const inputBase = "w-full border rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 dark:bg-[#0f172a] dark:text-[#f1f5f9]";

function personName(e) {
  const first = e.firstName || e.first_name;
  const last = e.lastName || e.last_name;
  return e.fullName || e.full_name || (first || last ? `${first || ""} ${last || ""}`.trim() : null) || e.email || `#${e.id}`;
}

// One form for adding and editing, so both ask for (and check) exactly the same things.
function ProgramForm({ title, form, setForm, errors, setErrors, instructors, instructorsTotal, onSearchInstructors, courses = [], editing, submitting, submitLabel, busyLabel, onSubmit, onCancel }) {
  const [instructorSearch, setInstructorSearch] = useState("");
  const firstSearch = useRef(true);
  useEffect(() => {
    if (firstSearch.current) { firstSearch.current = false; return undefined; }
    const t = setTimeout(() => onSearchInstructors?.(instructorSearch.trim()), 300);
    return () => clearTimeout(t);
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [instructorSearch]);
  const set = (key) => (e) => {
    setForm((prev) => ({ ...prev, [key]: e.target.value }));
    setErrors((prev) => (prev[key] || prev.submit ? { ...prev, [key]: undefined, submit: undefined } : prev));
  };
  const box = (name) => `${inputBase} ${errors[name] ? "border-red-300" : "border-gray-200 dark:border-[#334155]"}`;
  const err = (name) => (errors[name] ? <p role="alert" className="text-red-500 text-xs mt-1">{errors[name]}</p> : null);
  const star = <span className="text-red-500"> *</span>;
  // someone already named as instructor stays selectable even when they are not in the loaded list
  const options = instructors.some((i) => String(i.id) === String(form.instructor_id)) || !form.instructor_id
    ? instructors
    : [{ id: form.instructor_id, name: (editing && String(editing.instructor_id) === String(form.instructor_id) && editing.instructor_name) || `Employee #${form.instructor_id}` }, ...instructors];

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
            <label htmlFor="p-name" className="block text-sm font-medium text-gray-700 dark:text-[#e2e8f0] mb-1">Program Name{star}</label>
            <input id="p-name" type="text" value={form.name} maxLength={200} aria-invalid={!!errors.name} onChange={set("name")} className={box("name")} />
            {err("name")}
          </div>

          <div>
            <label htmlFor="p-desc" className="block text-sm font-medium text-gray-700 dark:text-[#e2e8f0] mb-1">Description{star}</label>
            <textarea id="p-desc" rows={3} value={form.description} maxLength={5000} aria-invalid={!!errors.description} onChange={set("description")} className={box("description")} />
            {err("description")}
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
            <div>
              <label htmlFor="p-instructor" className="block text-sm font-medium text-gray-700 dark:text-[#e2e8f0] mb-1">Instructor{star}</label>
              <input id="p-instructor-search" type="search" value={instructorSearch} onChange={(e) => setInstructorSearch(e.target.value)}
                placeholder="Search people..." aria-label="Search instructors" className={`${inputBase} border-gray-200 dark:border-[#334155] mb-1 text-xs py-1.5`} />
              <select id="p-instructor" value={form.instructor_id} aria-invalid={!!errors.instructor_id} onChange={set("instructor_id")} className={box("instructor_id")}>
                <option value="">Select instructor</option>
                {options.map((i) => <option key={i.id} value={i.id}>{i.name}</option>)}
              </select>
              {instructorsTotal > instructors.length && (
                <p className="text-[11px] text-gray-400 dark:text-[#94a3b8] mt-1">Showing {instructors.length} of {instructorsTotal} people. Search to find someone else.</p>
              )}
              {err("instructor_id")}
            </div>
            <div>
              <label htmlFor="p-max" className="block text-sm font-medium text-gray-700 dark:text-[#e2e8f0] mb-1">Max Participants{star}</label>
              <input id="p-max" type="number" min={1} max={10000} step={1} value={form.max_participants} aria-invalid={!!errors.max_participants} onChange={set("max_participants")} placeholder="e.g. 20" className={box("max_participants")} />
              {err("max_participants")}
            </div>
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
            <div>
              <label htmlFor="p-start" className="block text-sm font-medium text-gray-700 dark:text-[#e2e8f0] mb-1">Start Date{star}</label>
              <input id="p-start" type="date" min="2000-01-01" max="2100-12-31" value={form.start_date} aria-invalid={!!errors.start_date} onChange={set("start_date")} className={box("start_date")} />
              {err("start_date")}
            </div>
            <div>
              <label htmlFor="p-end" className="block text-sm font-medium text-gray-700 dark:text-[#e2e8f0] mb-1">End Date{star}</label>
              <input id="p-end" type="date" min={form.start_date || "2000-01-01"} max="2100-12-31" value={form.end_date} aria-invalid={!!errors.end_date} onChange={set("end_date")} className={box("end_date")} />
              {err("end_date")}
            </div>
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
            <div>
              <label htmlFor="p-dept" className="block text-sm font-medium text-gray-700 dark:text-[#e2e8f0] mb-1">Department</label>
              <StructureInput kind="department" id="p-dept" value={form.department} maxLength={100} invalid={!!errors.department} aria-invalid={!!errors.department} onChange={(v) => set("department")({ target: { value: v } })} placeholder="e.g. Engineering" className={box("department")} />
              {err("department")}
            </div>
            <div>
              <label htmlFor="p-link" className="block text-sm font-medium text-gray-700 dark:text-[#e2e8f0] mb-1">Resource Link</label>
              <input id="p-link" type="text" value={form.resource_link} maxLength={500} aria-invalid={!!errors.resource_link} onChange={set("resource_link")} placeholder="https://..." className={box("resource_link")} />
              {err("resource_link")}
            </div>
          </div>

          <div>
            <label htmlFor="p-course" className="block text-sm font-medium text-gray-700 dark:text-[#e2e8f0] mb-1">Linked course</label>
            <select id="p-course" value={form.course_id || ""} onChange={set("course_id")} className={box("course_id")}>
              <option value="">No linked course</option>
              {form.course_id && !courses.some((c) => String(c.id) === String(form.course_id)) && <option value={form.course_id}>Current course</option>}
              {courses.map((c) => <option key={c.id} value={String(c.id)}>{c.course_name}</option>)}
            </select>
            <p className="text-[11px] text-gray-400 dark:text-[#94a3b8] mt-1">Participants are enrolled in this course, and people assigned the course join this program while it is planned or active.</p>
          </div>

          <div>
            <label htmlFor="p-status" className="block text-sm font-medium text-gray-700 dark:text-[#e2e8f0] mb-1">Status</label>
            {editing ? (
              <select id="p-status" value={form.status} disabled={statusOptions(editing.status).length === 1} onChange={set("status")} className={box("status")}>
                {statusOptions(editing.status).map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
              </select>
            ) : (
              <p id="p-status" className="px-3 py-2 text-sm text-gray-600 dark:text-[#cbd5e1] bg-gray-50 dark:bg-[#0f172a] rounded-lg border border-gray-100 dark:border-[#334155]">Planned</p>
            )}
            {editing && statusOptions(editing.status).length === 1 ? <p className="text-[11px] text-gray-400 dark:text-[#94a3b8] mt-1">A completed program is final.</p> : null}
            {editing && statusOptions(editing.status).length > 1 ? <p className="text-[11px] text-gray-400 dark:text-[#94a3b8] mt-1">Completed is allowed only after the end date.</p> : null}
            {err("status")}
          </div>

          <div className="flex justify-end gap-3 pt-2">
            <button type="button" onClick={onCancel} className="px-4 py-2 text-sm border border-gray-200 dark:border-[#334155] rounded-lg hover:bg-gray-50 dark:hover:bg-[#0f172a]">Cancel</button>
            <button type="submit" disabled={submitting} className="px-4 py-2 text-sm bg-blue-600 hover:bg-blue-700 disabled:bg-blue-400 text-white rounded-lg font-medium transition-colors">
              {submitting ? busyLabel : submitLabel}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}

export default function TrainingPrograms({ isTab }) {
  const [programs, setPrograms] = useState([]);
  const [meta, setMeta] = useState({ total: 0, summary: null });
  const [query, setQuery] = useState("");
  const [instructors, setInstructors] = useState([]);
  const [courseChoices, setCourseChoices] = useState([]);     // active courses a program can be built around
  useEffect(() => {
    getCourses({ status: "active", per_page: 200 })
      .then((res) => setCourseChoices(Array.isArray(res) ? res : res?.items || []))
      .catch(() => setCourseChoices([]));
  }, []);
  const [instructorsTotal, setInstructorsTotal] = useState(0);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [search, setSearch] = useState("");
  const [statusFilter, setStatusFilter] = useState(() => urlParam("status", PROGRAM_STATUSES.map((o) => o.value)));   // BUG-58
  const [currentPage, setCurrentPage] = useState(1);
  const [showCreateModal, setShowCreateModal] = useState(false);
  const [editItem, setEditItem] = useState(null);
  const [detailItem, setDetailItem] = useState(null);
  const [admin] = useState(() => isLearningAdmin());        // participants are managed by an admin only (the API agrees)
  const [submitting, setSubmitting] = useState(false);
  const [formData, setFormData] = useState({ ...EMPTY_PROGRAM });
  const [formErrors, setFormErrors] = useState({});

  const latest = useRef(0);
  const fetchPrograms = async () => {
    const ticket = ++latest.current;                 // a slower, older answer never overwrites a newer one
    setLoading(true);
    setError(null);
    try {
      const data = await getTrainingPrograms({ page: currentPage, per_page: ITEMS_PER_PAGE, search: query || undefined, status: statusFilter || undefined });
      if (ticket !== latest.current) return;
      const raw = data?.items || (Array.isArray(data) ? data : []);
      const items = Array.isArray(raw) ? raw : [];
      setPrograms(items);
      setMeta({ total: Number.isFinite(data?.total) ? data.total : items.length, summary: data?.summary || null });
    } catch (err) {
      if (ticket !== latest.current) return;
      setError(err.message || "Failed to load training programs");
      setPrograms([]);
    } finally {
      if (ticket === latest.current) setLoading(false);
    }
  };

  const loadInstructors = (term = "") => {
    getHrEmployees({ per_page: INSTRUCTOR_PAGE, include_all_roles: true, search: term || undefined })
      .then((res) => {
        const list = Array.isArray(res) ? res : res?.items || res?.data || [];
        setInstructors(list.map((e) => ({ id: e.id, name: personName(e) })));
        setInstructorsTotal(Number.isFinite(res?.total) ? res.total : list.length);
      })
      .catch(() => { setInstructors([]); setInstructorsTotal(0); });
  };

  useEffect(() => {
    const t = setTimeout(() => setQuery(search.trim()), 300);
    return () => clearTimeout(t);
  }, [search]);

  useEffect(() => {
    fetchPrograms();
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [currentPage, query, statusFilter]);

  useEffect(() => { loadInstructors(); }, []);

  const nameOf = (p) => p.instructor_name || instructors.find((i) => i.id === p.instructor_id)?.name || (p.instructor_id ? `Employee #${p.instructor_id}` : "");

  // figures over every program, not just the page on screen (the server's summary; counted locally if it has none)
  const summary = meta.summary;
  const stats = summary ? summary : {
    total: programs.length,
    planned: programs.filter((p) => p.status === "planned").length,
    active: programs.filter((p) => p.status === "active").length,
    completed: programs.filter((p) => p.status === "completed").length,
    incomplete: programs.filter((p) => missingProgramDetails(p).length > 0).length,
  };
  const filtering = Boolean(query || search.trim() || statusFilter);
  const anyPrograms = (summary ? summary.total : programs.length) > 0;

  const totalPages = Math.max(1, Math.ceil(meta.total / ITEMS_PER_PAGE));
  const safePage = Math.min(currentPage, totalPages);
  const paginated = programs;

  useEffect(() => {
    if (!loading && currentPage > totalPages) setCurrentPage(totalPages);
  }, [totalPages, currentPage, loading]);

  const openCreate = () => { setFormData({ ...EMPTY_PROGRAM }); setFormErrors({}); setShowCreateModal(true); };
  const closeForm = () => { setShowCreateModal(false); setEditItem(null); setFormErrors({}); };
  const openEdit = (program) => { setEditItem(program); setFormData(programToForm(program)); setFormErrors({}); };

  const save = async (e, existing) => {
    e.preventDefault();
    const errors = validateProgramForm(formData);
    setFormErrors(errors);
    if (Object.keys(errors).length > 0) return;
    setSubmitting(true);
    try {
      const payload = programPayload(formData);
      if (existing) {
        // the status is sent only when it was changed
        if (payload.status === (existing.status || "planned")) delete payload.status;
        await updateTrainingProgram(existing.id, payload);
      } else {
        delete payload.status;
        await createTrainingProgram(payload);
      }
      closeForm();
      await fetchPrograms();
    } catch (err) {
      // the server's refusal appears under its own field; the dialog stays open so nothing typed is lost
      const fields = serverProgramErrors(err?.validation);
      setFormErrors(Object.keys(fields).length ? fields : { submit: err.message || (existing ? "The program could not be updated." : "The program could not be created.") });
    } finally {
      setSubmitting(false);
    }
  };

  const handleDelete = async (program) => {
    if (!window.confirm(`Delete "${program.name}"?`)) return;
    try {
      await deleteTrainingProgram(program.id);
      await fetchPrograms();
    } catch (err) {
      setError(err.message || "Failed to delete training program");
    }
  };

  const openDetail = async (id) => {
    try {
      setDetailItem(await getTrainingProgramById(id));
    } catch (err) {
      setError(err.message || "Failed to load training program details");
    }
  };

  if (loading && programs.length === 0 && !filtering && !anyPrograms) {
    const loadingContent = (
      <div className="flex justify-center items-center py-20">
        <div className="animate-spin rounded-full h-8 w-8 border-b-2 border-blue-600"></div>
        <span className="ml-3 text-gray-500 dark:text-[#94a3b8]">Loading training programs...</span>
      </div>
    );
    if (isTab) return loadingContent;
    return (
      <HRPage title="Training Programs" subtitle="Manage instructor-led training sessions and workshops.">
        {loadingContent}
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
          <StatTile label="Programs" value={stats.total} icon={GraduationCap} tone="slate" hint="every training program" />
          <StatTile label="Planned" value={stats.planned} of={stats.total || undefined} icon={CalendarClock} tone="amber" />
          <StatTile label="Active" value={stats.active} of={stats.total || undefined} icon={PlayCircle} tone="green" />
          <StatTile label="Completed" value={stats.completed} of={stats.total || undefined} icon={CheckCircle2} tone="blue" />
        </div>
        {stats.incomplete > 0 && (
          <Notice tone="amber" icon={AlertTriangle}>
            <span className="font-bold">{stats.incomplete}</span> incomplete program{stats.incomplete === 1 ? "" : "s"}, edit to fill in the missing details
          </Notice>
        )}
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 className="text-base font-bold text-slate-900 dark:text-slate-100">Training sessions</h2>
            <p className="text-xs text-slate-500 dark:text-slate-400">Open a program for its schedule, trainer and participants.</p>
          </div>
          <button onClick={openCreate} className="bg-gradient-to-r from-blue-600 to-indigo-600 hover:from-blue-700 hover:to-indigo-700 text-white text-sm font-semibold px-4 py-2 rounded-xl shadow-sm transition-colors">
            + Add Program
          </button>
        </div>

        {(anyPrograms || filtering) && (
          <div className="flex flex-wrap gap-3">
            <input
              type="text"
              placeholder="Search by name, instructor or department..."
              value={search}
              onChange={(e) => { setSearch(e.target.value); setCurrentPage(1); }}
              className="border border-slate-200 dark:border-[#334155] rounded-xl px-3 py-2 text-sm bg-white dark:bg-[#0f172a] w-64 focus:outline-none focus:ring-2 focus:ring-blue-500 dark:bg-[#0f172a] dark:text-[#f1f5f9]"
            />
            <select
              value={statusFilter}
              onChange={(e) => { setStatusFilter(e.target.value); setCurrentPage(1); }}
              className="border border-slate-200 dark:border-[#334155] rounded-xl px-3 py-2 text-sm bg-white dark:bg-[#0f172a] focus:outline-none focus:ring-2 focus:ring-blue-500 dark:bg-[#0f172a] dark:text-[#f1f5f9]"
            >
              <option value="">All Statuses</option>
              {PROGRAM_STATUSES.map((opt) => <option key={opt.value} value={opt.value}>{opt.label}</option>)}
            </select>
          </div>
        )}

        {programs.length === 0 && !loading ? (
          <div className="text-center py-16 bg-white dark:bg-[#1e293b] rounded-2xl border border-slate-200/80 dark:border-[#334155] shadow-[0_2px_12px_rgba(10,17,40,0.04)]">
            <span className="mx-auto mb-3 grid h-14 w-14 place-items-center rounded-2xl bg-gradient-to-br from-blue-50 to-indigo-100 text-blue-500 dark:from-slate-700 dark:to-slate-800"><GraduationCap className="h-7 w-7" aria-hidden="true" /></span>
            <p className="text-gray-500 dark:text-[#94a3b8] font-medium">
              {!filtering && !anyPrograms ? "No training programs yet. Add your first program to get started." : "No programs match your search criteria."}
            </p>
          </div>
        ) : (
          <>
            <div className="bg-white dark:bg-[#1e293b] rounded-2xl border border-slate-200/80 dark:border-[#334155] shadow-[0_2px_12px_rgba(10,17,40,0.04)] overflow-hidden">
              <div className="overflow-x-auto">
                <table className="w-full text-sm">
                  <thead className="bg-slate-50/80 dark:bg-[#0f172a] border-b border-slate-100 dark:border-[#334155]">
                    <tr>
                      {["Name", "Course", "Department", "Instructor", "Start Date", "End Date", "Status"].map((h) => (
                        <th key={h} className="text-left px-4 py-3 text-[11px] font-bold uppercase tracking-wider text-slate-400">{h}</th>
                      ))}
                      <th className="text-center px-4 py-3 text-[11px] font-bold uppercase tracking-wider text-slate-400">Participants</th>
                      <th className="text-right px-4 py-3 text-[11px] font-bold uppercase tracking-wider text-slate-400">Actions</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-gray-50 dark:divide-[#334155]">
                    {paginated.map((p) => {
                      const gaps = missingProgramDetails(p);
                      return (
                        <tr key={p.id} className="hover:bg-blue-50/40 dark:hover:bg-[#0f172a] transition-colors">
                          <td className="px-4 py-3 font-medium text-gray-800 dark:text-[#f1f5f9]">
                            <button onClick={() => openDetail(p.id)} className="text-blue-600 hover:text-blue-800 hover:underline font-medium text-left">{p.name}</button>
                            {gaps.length > 0 && (
                              <span title={`Missing: ${gaps.join(", ")}`} className="ml-2 inline-block px-1.5 py-0.5 rounded text-[10px] font-medium bg-amber-100 text-amber-800 dark:text-amber-300 align-middle">Incomplete</span>
                            )}
                          </td>
                          <td className="px-4 py-3 text-gray-700 dark:text-[#e2e8f0]">{p.course_name || <span className="text-gray-300 dark:text-[#475569]">-</span>}</td>
                          <td className="px-4 py-3">
                            {p.department ? <span className="inline-block px-2 py-0.5 rounded-full text-xs font-medium bg-amber-50 dark:bg-amber-900/20 text-amber-700">{p.department}</span> : <span className="text-gray-300 dark:text-[#475569]">-</span>}
                          </td>
                          <td className="px-4 py-3 text-gray-700 dark:text-[#e2e8f0]">{nameOf(p) || <span className="text-gray-300 dark:text-[#475569]">-</span>}</td>
                          <td className="px-4 py-3 text-gray-700 dark:text-[#e2e8f0] whitespace-nowrap">{p.start_date ? dateText(p.start_date) : <span className="text-gray-300 dark:text-[#475569]">-</span>}</td>
                          <td className="px-4 py-3 text-gray-700 dark:text-[#e2e8f0] whitespace-nowrap">{p.end_date ? dateText(p.end_date) : <span className="text-gray-300 dark:text-[#475569]">-</span>}</td>
                          <td className="px-4 py-3">
                            <span className={`inline-block px-2 py-0.5 rounded-full text-xs font-medium capitalize ${STATUS_COLORS[p.status] || STATUS_COLORS.planned}`}>{p.status}</span>
                          </td>
                          <td className="px-4 py-3 text-center text-gray-700 dark:text-[#e2e8f0]">
                            {p.max_participants ? `${p.participants_count || 0}/${p.max_participants}` : <span className="text-gray-300 dark:text-[#475569]">-</span>}
                          </td>
                          <td className="px-4 py-3 text-right">
                            <div className="flex items-center justify-end gap-1">
                              <button onClick={() => openEdit(p)} className="text-blue-600 hover:text-blue-800 text-xs font-medium px-1">Edit</button>
                              <button onClick={() => handleDelete(p)} className="text-red-500 hover:text-red-700 text-xs font-medium px-1">Delete</button>
                            </div>
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            </div>

            {totalPages > 1 && (
              <div className="flex justify-between items-center">
                <span className="text-xs text-gray-400 dark:text-[#94a3b8]">
                  Showing {(safePage - 1) * ITEMS_PER_PAGE + 1}-{Math.min(safePage * ITEMS_PER_PAGE, meta.total)} of {meta.total}
                </span>
                <div className="flex gap-1">
                  <button onClick={() => setCurrentPage((p) => Math.max(1, p - 1))} disabled={safePage <= 1} className="px-3 py-1 text-sm border border-gray-200 dark:border-[#334155] rounded-lg disabled:opacity-40 hover:bg-gray-50 dark:hover:bg-[#0f172a]">Prev</button>
                  {pageWindow(safePage, totalPages).map((p) => (
                    <button key={p} onClick={() => setCurrentPage(p)} className={`px-3 py-1 text-sm border rounded-lg ${p === safePage ? "bg-blue-600 text-white border-blue-600" : "border-gray-200 dark:border-[#334155] hover:bg-gray-50 dark:hover:bg-[#0f172a]"}`}>{p}</button>
                  ))}
                  <button onClick={() => setCurrentPage((p) => Math.min(totalPages, p + 1))} disabled={safePage >= totalPages} className="px-3 py-1 text-sm border border-gray-200 dark:border-[#334155] rounded-lg disabled:opacity-40 hover:bg-gray-50 dark:hover:bg-[#0f172a]">Next</button>
                </div>
              </div>
            )}
          </>
        )}
      </div>

      {showCreateModal && (
        <ProgramForm title="Add Training Program" form={formData} setForm={setFormData} errors={formErrors} setErrors={setFormErrors} instructors={instructors} instructorsTotal={instructorsTotal} onSearchInstructors={loadInstructors} courses={courseChoices}
          editing={null} submitting={submitting} submitLabel="Create Program" busyLabel="Creating..." onSubmit={(e) => save(e, null)} onCancel={closeForm} />
      )}

      {editItem && (
        <ProgramForm title="Update Training Program" form={formData} setForm={setFormData} errors={formErrors} setErrors={setFormErrors} instructors={instructors} instructorsTotal={instructorsTotal} onSearchInstructors={loadInstructors} courses={courseChoices}
          editing={editItem} submitting={submitting} submitLabel="Update Program" busyLabel="Updating..." onSubmit={(e) => save(e, editItem)} onCancel={closeForm} />
      )}

      {detailItem && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/50 backdrop-blur-sm" onClick={() => setDetailItem(null)}>
          <div role="dialog" aria-label="Program details" className="bg-white dark:bg-[#1e293b] rounded-2xl shadow-2xl ring-1 ring-black/5 overflow-hidden w-full max-w-2xl mx-4 max-h-[90vh] overflow-y-auto" onClick={(e) => e.stopPropagation()}>
            <div className="flex justify-between items-start gap-3 px-6 py-4 bg-gradient-to-r from-[var(--zhr-band-from)] via-[var(--zhr-band-via)] to-[var(--zhr-band-to)] text-white">
              <div>
                <h2 className="text-lg font-bold text-white">{detailItem.name}</h2>
                <span className={`inline-block mt-1 px-2 py-0.5 rounded-full text-xs font-medium capitalize ${STATUS_COLORS[detailItem.status] || STATUS_COLORS.planned}`}>{detailItem.status}</span>
              </div>
              <button aria-label="Close" onClick={() => setDetailItem(null)} className="grid h-8 w-8 place-items-center rounded-lg text-slate-300 hover:bg-white/10 hover:text-white text-xl leading-none">&times;</button>
            </div>
            <div className="p-6 space-y-4 text-sm">
              {missingProgramDetails(detailItem).length > 0 && (
                <p role="alert" className="px-3 py-2 bg-amber-50 dark:bg-amber-900/20 border border-amber-200 dark:border-amber-800 text-amber-800 dark:text-amber-300 rounded-lg">
                  This program is missing: {missingProgramDetails(detailItem).join(", ")}. Edit it to complete the information.
                </p>
              )}
              <div>
                <p className="text-xs text-gray-400 dark:text-[#94a3b8] mb-1">Description</p>
                <p className="text-gray-700 dark:text-[#e2e8f0] whitespace-pre-wrap">{detailItem.description || "Not provided"}</p>
              </div>
              <dl className="grid grid-cols-1 sm:grid-cols-2 gap-4">
                {[
                  ["Instructor", nameOf(detailItem) || "Not provided"],
                  ["Department", detailItem.department || "Not specified"],
                  ["Linked course", detailItem.course_name || "None"],
                  ["Start date", detailItem.start_date ? dateText(detailItem.start_date) : "Not provided"],
                  ["End date", detailItem.end_date ? dateText(detailItem.end_date) : "Not provided"],
                  ["Participants", `${detailItem.participants_count ?? 0}${detailItem.max_participants ? ` of ${detailItem.max_participants}` : ""}`],
                ].map(([label, value]) => (
                  <div key={label}><dt className="text-xs text-gray-400 dark:text-[#94a3b8]">{label}</dt><dd className="font-medium text-gray-800 dark:text-[#f1f5f9]">{value}</dd></div>
                ))}
                <div>
                  <dt className="text-xs text-gray-400 dark:text-[#94a3b8]">Resource</dt>
                  <dd className="font-medium">
                    {detailItem.resource_link ? <a href={detailItem.resource_link} target="_blank" rel="noopener noreferrer" className="text-blue-600 hover:underline break-all">Open program link</a> : <span className="text-gray-800 dark:text-[#f1f5f9]">Not provided</span>}
                  </dd>
                </div>
              </dl>
              {admin && <ProgramParticipants program={detailItem} onChanged={fetchPrograms} />}
              <div className="pt-4 border-t border-gray-100 dark:border-[#334155] text-xs text-gray-600 dark:text-[#cbd5e1] space-y-1">
                <div>Created: {detailItem.created_at ? formatDateTime(detailItem.created_at) : "-"}</div>
                <div>Updated: {detailItem.updated_at ? formatDateTime(detailItem.updated_at) : "-"}</div>
              </div>
              <div className="flex justify-end gap-3 pt-2">
                <button onClick={() => setDetailItem(null)} className="px-4 py-2 text-sm border border-gray-200 dark:border-[#334155] rounded-lg hover:bg-gray-50 dark:hover:bg-[#0f172a]">Close</button>
                <button onClick={() => { const item = detailItem; setDetailItem(null); openEdit(item); }} className="px-4 py-2 text-sm bg-gradient-to-r from-blue-600 to-indigo-600 hover:from-blue-700 hover:to-indigo-700 text-white rounded-xl font-semibold shadow-sm transition-colors">Edit Program</button>
              </div>
            </div>
          </div>
        </div>
      )}
    </>
  );

  if (isTab) return content;

  return (
    <HRPage title="Training Programs" subtitle="Manage instructor-led training sessions and workshops.">
      {content}
    </HRPage>
  );
}
