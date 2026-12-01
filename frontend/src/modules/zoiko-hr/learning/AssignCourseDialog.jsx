/**
 * Assign a course to chosen employees (Courses → Assign). Each person is enrolled once (Enrollments), joins the course's
 * open training programs that have room (Training Programs), gets its assessments (Assessments) and is notified.
 * People are searched on the server as you type; several can be picked; the result says what happened for each.
 */
import { useEffect, useRef, useState } from "react";
import { CheckCircle, Loader2, Search, X } from "lucide-react";
import { assignCourse, searchLearningPeople } from "../../../service/hrService";
import { personLabel } from "./EmployeePicker.jsx";

const asList = (r) => (Array.isArray(r) ? r : r?.items || r?.data || []);

export default function AssignCourseDialog({ course, onClose, onAssigned }) {
  const [term, setTerm] = useState("");
  const [results, setResults] = useState([]);
  const [searching, setSearching] = useState(false);
  const [picked, setPicked] = useState([]);              // [{ id, label, email }]
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [result, setResult] = useState(null);
  const latest = useRef(0);

  useEffect(() => {
    const ticket = ++latest.current;
    const t = setTimeout(async () => {
      setSearching(true);
      try {
        const res = asList(await searchLearningPeople(term.trim(), 20));
        if (ticket === latest.current) setResults(res);
      } catch (e) {
        if (ticket === latest.current) { setResults([]); setError(e?.message || "People could not be loaded."); }
      } finally {
        if (ticket === latest.current) setSearching(false);
      }
    }, 250);
    return () => clearTimeout(t);
  }, [term]);

  const isPicked = (id) => picked.some((p) => p.id === id);
  const toggle = (e) => setPicked((prev) => (isPicked(e.id) ? prev.filter((p) => p.id !== e.id)
    : [...prev, { id: e.id, label: personLabel(e), email: e.email }]));

  const submit = async () => {
    if (!picked.length) { setError("Choose at least one employee."); return; }
    setBusy(true);
    setError("");
    try {
      const res = await assignCourse(course.id, picked.map((p) => p.id));
      setResult(res);
      onAssigned?.(res);
    } catch (e) {
      setError(e?.message || "The course could not be assigned.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/50 backdrop-blur-sm p-4">
      <div role="dialog" aria-label="Assign course" className="flex max-h-[90vh] w-full max-w-lg flex-col overflow-hidden rounded-2xl bg-white shadow-2xl ring-1 ring-black/5 dark:bg-[#1e293b]">
        <div className="flex items-start justify-between gap-3 bg-gradient-to-r from-[var(--zhr-band-from)] via-[var(--zhr-band-via)] to-[var(--zhr-band-to)] px-6 py-4 text-white">
          <div className="min-w-0">
            <h2 className="text-lg font-bold text-white">Assign course</h2>
            <p className="truncate text-xs text-slate-300">{course.course_name}</p>
          </div>
          <button type="button" aria-label="Close" onClick={onClose} className="grid h-8 w-8 place-items-center rounded-lg text-slate-300 hover:bg-white/10 hover:text-white"><X size={18} /></button>
        </div>

        {result ? (
          <div className="space-y-3 overflow-y-auto p-6 text-sm" role="status">
            <p className="flex items-center gap-2 font-semibold text-emerald-700"><CheckCircle size={16} />
              {result.enrolled.length ? `Assigned to ${result.enrolled.length} employee${result.enrolled.length === 1 ? "" : "s"}.` : "Nobody new was assigned."}
            </p>
            {result.enrolled.length > 0 && (
              <p className="text-gray-600 dark:text-[#cbd5e1]">{result.enrolled.map((p) => p.employee_name).join(", ")} can now see the course
                {" "}and its assessments under Learning, and have been notified. It is listed under Enrollments.</p>
            )}
            {result.already_enrolled.length > 0 && (
              <p className="text-gray-500 dark:text-[#94a3b8]">Already enrolled: {result.already_enrolled.map((p) => p.employee_name).join(", ")}.</p>
            )}
            {result.programs_joined.length > 0 && (
              <p className="text-gray-600 dark:text-[#cbd5e1]">Added to training programs: {result.programs_joined.map((j) => `${j.employee_name} → ${j.program_name}`).join("; ")}.</p>
            )}
            {result.programs_full.length > 0 && (
              <p className="text-amber-700">Program full, not added: {result.programs_full.map((j) => `${j.employee_name} → ${j.program_name}`).join("; ")}.</p>
            )}
            <div className="flex justify-end pt-2">
              <button type="button" onClick={onClose} className="rounded-lg bg-blue-600 px-4 py-2 text-sm font-medium text-white hover:bg-blue-700">Done</button>
            </div>
          </div>
        ) : (
          <>
            <div className="space-y-3 overflow-y-auto p-6">
              {error && <p role="alert" className="rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-700">{error}</p>}
              {course.status !== "active" && (
                <p className="rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-sm text-amber-800">This course is not active. Set it to Active before assigning it.</p>
              )}
              {picked.length > 0 && (
                <ul aria-label="Chosen employees" className="flex flex-wrap gap-1.5">
                  {picked.map((p) => (
                    <li key={p.id} className="inline-flex items-center gap-1 rounded-full bg-blue-50 px-2.5 py-1 text-xs font-medium text-blue-700">
                      {p.label}
                      <button type="button" aria-label={`Remove ${p.label}`} onClick={() => setPicked((prev) => prev.filter((x) => x.id !== p.id))}><X size={12} /></button>
                    </li>
                  ))}
                </ul>
              )}
              <div className="relative">
                <Search size={14} className="absolute left-3 top-1/2 -translate-y-1/2 text-gray-400" />
                <input type="text" value={term} onChange={(e) => setTerm(e.target.value)} placeholder="Search employees by name, email or code…"
                  aria-label="Search employees" autoFocus
                  className="w-full rounded-lg border border-gray-200 py-2 pl-9 pr-3 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 dark:border-[#334155] dark:bg-[#0f172a] dark:text-[#f1f5f9]" />
              </div>
              <ul aria-label="Employees" className="max-h-64 divide-y divide-gray-50 overflow-y-auto rounded-lg border border-gray-100 dark:divide-[#334155] dark:border-[#334155]">
                {searching && results.length === 0 ? (
                  <li className="flex items-center justify-center gap-2 py-4 text-xs text-gray-400"><Loader2 size={14} className="animate-spin" />Searching…</li>
                ) : results.length === 0 ? (
                  <li className="py-4 text-center text-xs text-gray-400">No employees match.</li>
                ) : results.map((e) => (
                  <li key={e.id}>
                    <label className="flex cursor-pointer items-center gap-3 px-3 py-2 text-sm hover:bg-gray-50 dark:hover:bg-[#0f172a]">
                      <input type="checkbox" checked={isPicked(e.id)} onChange={() => toggle(e)} aria-label={`Assign to ${personLabel(e)}`} />
                      <span className="min-w-0">
                        <span className="block truncate font-medium text-gray-800 dark:text-[#f1f5f9]">{personLabel(e)}</span>
                        {e.email && <span className="block truncate text-xs text-gray-400">{e.email}</span>}
                      </span>
                    </label>
                  </li>
                ))}
              </ul>
            </div>
            <div className="flex justify-end gap-3 border-t border-gray-100 px-6 py-4 dark:border-[#334155]">
              <button type="button" onClick={onClose} className="rounded-lg border border-gray-200 px-4 py-2 text-sm hover:bg-gray-50 dark:border-[#334155]">Cancel</button>
              <button type="button" onClick={submit} disabled={busy || !picked.length || course.status !== "active"}
                className="inline-flex items-center gap-2 rounded-lg bg-blue-600 px-4 py-2 text-sm font-medium text-white hover:bg-blue-700 disabled:bg-blue-300">
                {busy && <Loader2 size={14} className="animate-spin" />}
                {busy ? "Assigning…" : `Assign${picked.length ? ` to ${picked.length}` : ""}`}
              </button>
            </div>
          </>
        )}
      </div>
    </div>
  );
}
