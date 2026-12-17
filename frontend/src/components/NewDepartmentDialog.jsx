/**
 * "Create new department" without leaving the form you are in: used by the requisition form (Recruitment BUG-1) and the
 * dashboard's Add Employee popup (HR Admin BUG-8). Kept in its own small file so a page can offer it without loading the
 * whole requisitions page.
 */
import { useState, useEffect, useRef } from "react";
import { Loader2, Plus, X, AlertCircle } from "lucide-react";
import { fieldProblem } from "../utils/fieldRules";
import { findDepartment } from "../modules/zoiko-hr/recruitment/recruitmentRules";
import { notifyDepartmentsUpdated } from "../modules/zoiko-hr/departments/DepartmentLayout";

const inputCls = (bad) => `w-full rounded-xl border bg-white px-3 py-2.5 text-sm text-gray-900 placeholder:text-gray-400 focus:outline-none focus:ring-2 disabled:bg-gray-50 ${
  bad ? "border-rose-300 focus:border-rose-400 focus:ring-rose-100" : "border-gray-200 focus:border-blue-400 focus:ring-blue-100"}`;

function Field({ id, label, required, error, hint, children }) {
  return (
    <div>
      <label htmlFor={id} className="mb-1.5 block text-sm font-medium text-gray-700">
        {label}{required && <span className="ml-0.5 text-rose-500" aria-hidden="true">*</span>}
        {required && <span className="sr-only"> (required)</span>}
      </label>
      {children}
      {error ? (
        <p id={`${id}-error`} className="mt-1.5 flex items-start gap-1 text-xs text-rose-600"><AlertCircle className="mt-px h-3.5 w-3.5 shrink-0" aria-hidden="true" />{error}</p>
      ) : hint ? <p id={`${id}-hint`} className="mt-1.5 text-xs text-gray-500">{hint}</p> : null}
    </div>
  );
}
const SecondaryButton = ({ children, ...p }) => (
  <button {...p} className="inline-flex items-center gap-2 rounded-xl border border-gray-200 bg-white px-4 py-2 text-sm font-semibold text-gray-700 hover:bg-gray-50 disabled:opacity-50">{children}</button>
);
const PrimaryButton = ({ children, icon: Icon, ...p }) => (
  <button {...p} className="inline-flex items-center gap-2 rounded-xl bg-blue-600 px-4 py-2 text-sm font-semibold text-white shadow-sm hover:bg-blue-700 disabled:opacity-50">
    {Icon && <Icon className={`h-4 w-4 ${Icon === Loader2 ? "animate-spin" : ""}`} aria-hidden="true" />}{children}
  </button>
);

/** A short department code from its name: initials of up to 4 words, or the first 4 letters of one word; made unique. */
export function departmentCodeFor(name, taken = []) {
  const words = String(name || "").toUpperCase().replace(/[^A-Z0-9 ]+/g, " ").trim().split(/\s+/).filter(Boolean);
  let base = words.length > 1 ? words.slice(0, 4).map((w) => w[0]).join("") : (words[0] || "").slice(0, 4);
  if (base.length < 2) base = (base + "DEPT").slice(0, 4);
  const used = new Set(taken.map((c) => String(c || "").toUpperCase()));
  if (!used.has(base)) return base;
  for (let n = 2; n < 1000; n += 1) if (!used.has(`${base}${n}`)) return `${base}${n}`;
  return base;
}

/**
 * BUG-1: add a department without leaving the requisition. Name (same rule as the Departments page) and a code, filled
 * in from the name and editable. A name the organization already has is not created twice: "Use it" picks the existing one.
 * Escape and Tab stay inside this dialog (the requisition panel behind keeps its own handlers for when it is closed).
 */
export default function NewDepartmentDialog({ departments, onCreated, onUseExisting, onClose, subtitle, initialName = "" }) {
  const [name, setName] = useState(initialName);
  const [code, setCode] = useState("");
  const [codeTouched, setCodeTouched] = useState(false);
  const [errors, setErrors] = useState({});
  const [banner, setBanner] = useState("");
  const [saving, setSaving] = useState(false);
  const box = useRef(null);
  const taken = (departments || []).map((d) => d.code).filter(Boolean);
  const existing = name.trim() ? findDepartment(departments || [], name) : null;
  const shownCode = codeTouched ? code : departmentCodeFor(name, taken);

  useEffect(() => {
    const t = setTimeout(() => document.getElementById("new-dept-name")?.focus(), 30);
    const onKey = (e) => {
      if (e.key === "Escape") { e.preventDefault(); e.stopImmediatePropagation(); if (!saving) onClose(); return; }
      if (e.key !== "Tab" || !box.current) return;
      e.stopImmediatePropagation();
      const nodes = [...box.current.querySelectorAll("button:not([disabled]), input:not([disabled])")];
      if (!nodes.length) return;
      const first = nodes[0];
      const last = nodes[nodes.length - 1];
      if (!box.current.contains(document.activeElement)) { e.preventDefault(); first.focus(); }
      else if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus(); }
      else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
    };
    document.addEventListener("keydown", onKey, true);
    return () => { clearTimeout(t); document.removeEventListener("keydown", onKey, true); };
  }, [onClose, saving]);

  const check = () => {
    const e = {};
    const nameProblem = name.trim() ? fieldProblem("org_unit", name) : "Enter the department's name.";
    if (nameProblem) e.name = nameProblem;
    else if (name.trim().length < 2) e.name = "Enter at least 2 characters.";
    const c = shownCode.trim();
    if (!c) e.code = "Enter a short code, e.g. ENG.";
    else if (!/^[A-Z0-9][A-Z0-9_-]{1,19}$/.test(c)) e.code = "Use 2–20 letters or digits (- and _ allowed).";
    else if (taken.some((t) => String(t).toUpperCase() === c)) e.code = "Another department already uses this code.";
    return e;
  };

  const save = async (ev) => {
    ev?.preventDefault?.();
    if (existing) return;
    const e = check();
    setErrors(e);
    setBanner("");
    if (Object.keys(e).length) { document.getElementById(e.name ? "new-dept-name" : "new-dept-code")?.focus(); return; }
    setSaving(true);
    try {
      const { createDepartment } = await import("../service/hrService");   // lazily, like getDepartments
      const res = await createDepartment({ name: name.trim().replace(/\s+/g, " "), code: shownCode.trim() });
      const d = res?.data?.data ?? res?.data ?? res ?? {};
      notifyDepartmentsUpdated(d);
      onCreated({ id: d.id, name: d.name || name.trim(), code: d.code || shownCode.trim() });
    } catch (err) {
      const fieldErrs = {};
      for (const v of Array.isArray(err?.validation) ? err.validation : []) {
        const f = [...(v?.loc || [])].reverse().find((p) => p === "name" || p === "code");
        if (f && !fieldErrs[f]) fieldErrs[f] = String(v.msg || "").replace(/^Value error,\s*/i, "");
      }
      if (Object.keys(fieldErrs).length) setErrors(fieldErrs);
      else if (/already exists/i.test(err?.message || "")) setBanner(`A department with this ${/code/i.test(err.message) ? "code" : "name"} already exists.`);
      else if (err?.status === 403) setBanner("Only an organization admin can add departments. Ask one to add it, then pick it here.");
      else setBanner(err?.message || "The department could not be created. Try again.");
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="fixed inset-0 z-[140] flex items-center justify-center bg-slate-900/40 p-4" onMouseDown={(e) => { if (e.target === e.currentTarget && !saving) onClose(); }}>
      <form ref={box} role="dialog" aria-modal="true" aria-labelledby="new-dept-title" onSubmit={save} noValidate
        className="w-full max-w-md rounded-2xl bg-white p-5 shadow-2xl">
        <div className="flex items-start justify-between gap-3">
          <div>
            <h2 id="new-dept-title" className="text-base font-semibold text-gray-900">Create new department</h2>
            <p className="mt-0.5 text-xs text-gray-600">{subtitle || "It is added to your organization's departments and chosen for this requisition."}</p>
          </div>
          <button type="button" onClick={onClose} disabled={saving} aria-label="Close" className="rounded-lg p-1 text-gray-500 hover:bg-gray-100"><X className="h-4 w-4" /></button>
        </div>
        {banner && <p role="alert" className="mt-3 rounded-xl border border-rose-200 bg-rose-50 px-3 py-2 text-sm text-rose-700">{banner}</p>}
        <div className="mt-4 space-y-3">
          <Field id="new-dept-name" label="Department name" required error={errors.name}>
            <input id="new-dept-name" value={name} maxLength={100} autoComplete="off" placeholder="e.g. Design"
              onChange={(e) => { setName(e.target.value); setErrors(({ name: _n, ...rest }) => rest); }}
              aria-invalid={!!errors.name} aria-describedby={errors.name ? "new-dept-name-error" : undefined} className={inputCls(errors.name)} />
          </Field>
          {existing && (
            <div role="status" className="flex items-center justify-between gap-3 rounded-xl border border-amber-200 bg-amber-50 px-3 py-2 text-sm text-amber-800">
              <span>“{existing.name}” already exists.</span>
              <button type="button" onClick={() => onUseExisting(existing)} className="font-semibold text-amber-900 underline">Use it</button>
            </div>
          )}
          <Field id="new-dept-code" label="Code" required error={errors.code} hint="A short code, filled in from the name. You can change it.">
            <input id="new-dept-code" value={shownCode} maxLength={20} autoComplete="off"
              onChange={(e) => { setCodeTouched(true); setCode(e.target.value.toUpperCase().replace(/\s+/g, "")); setErrors(({ code: _c, ...rest }) => rest); }}
              aria-invalid={!!errors.code} className={inputCls(errors.code)} />
          </Field>
        </div>
        <div className="mt-5 flex justify-end gap-2">
          <SecondaryButton type="button" onClick={onClose} disabled={saving}>Cancel</SecondaryButton>
          <PrimaryButton type="submit" disabled={saving || !!existing} icon={saving ? Loader2 : Plus}>{saving ? "Creating…" : "Create department"}</PrimaryButton>
        </div>
      </form>
    </div>
  );
}

