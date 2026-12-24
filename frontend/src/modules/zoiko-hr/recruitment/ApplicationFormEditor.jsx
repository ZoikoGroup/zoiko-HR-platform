import { useCallback, useEffect, useMemo, useState } from "react";
import { ArrowDown, ArrowUp, Loader2, Lock, Plus, Trash2 } from "lucide-react";
import { getCareersApplicationForm, saveCareersApplicationForm } from "../../../service/careersService";
import { Card } from "./ui";

export const SAVED_NOTICE_MS = 4000;

const input = "mt-1 w-full rounded-lg border px-3 py-2 text-sm focus:border-blue-500 focus:outline-none focus:ring-2 focus:ring-blue-100";
const okBorder = "border-gray-300";
const badBorder = "border-red-400";
const MODE_LABEL = { required: "Required", optional: "Optional", off: "Off" };
const CHOICE_TYPES = ["single_choice", "multi_choice"];
const MAX_QUESTIONS = 30;

let tempId = 0;
const newQuestion = () => ({ id: `new_${++tempId}`, label: "", type: "short_text", required: false, help: "", options: ["", ""],
  scope: "all", requisition_ids: [] });

/** The form as the editor keeps it: every question knows whether it is asked on every job or only on chosen ones. */
function fromServer(form) {
  return {
    standard: { ...form.standard },
    questions: (form.questions || []).map((q) => ({
      ...q, options: q.options?.length ? q.options : ["", ""],
      scope: q.requisition_ids?.length ? "selected" : "all", requisition_ids: q.requisition_ids || [],
    })),
  };
}

function toServer(form) {
  return {
    standard: form.standard,
    questions: form.questions.map((q) => ({
      id: q.id, label: q.label, type: q.type, required: q.required, help: q.help, scope: q.scope,
      options: CHOICE_TYPES.includes(q.type) ? q.options.map((o) => o.trim()).filter(Boolean) : [],
      requisition_ids: q.scope === "selected" ? q.requisition_ids : [],
    })),
  };
}

function Segmented({ value, modes, onChange, name }) {
  return (
    <div role="radiogroup" aria-label={name} className="inline-flex rounded-lg border border-gray-200 bg-gray-50 p-0.5">
      {modes.map((m) => (
        <button key={m} type="button" role="radio" aria-checked={value === m} onClick={() => onChange(m)}
          className={`rounded-md px-3 py-1 text-xs font-medium transition ${value === m ? "bg-white text-gray-900 shadow-sm ring-1 ring-gray-200" : "text-gray-500 hover:text-gray-800"}`}>
          {MODE_LABEL[m]}
        </button>
      ))}
    </div>
  );
}

function QuestionEditor({ q, index, count, types, jobs, error, onChange, onMove, onRemove }) {
  const set = (patch) => onChange({ ...q, ...patch });
  const errFor = (part) => (error && (error.part === part || (part === "label" && !error.part)) ? error.message : "");
  const isChoice = CHOICE_TYPES.includes(q.type);
  const prefix = `q-${q.id}`;
  return (
    <li className={`rounded-xl border p-4 ${error ? "border-red-300 bg-red-50/30" : "border-gray-200 bg-white"}`}>
      <div className="flex items-start justify-between gap-3">
        <span className="mt-1 text-xs font-semibold uppercase tracking-wide text-gray-400">Question {index + 1}</span>
        <div className="flex items-center gap-1">
          <button type="button" onClick={() => onMove(-1)} disabled={index === 0} aria-label={`Move question ${index + 1} up`}
            className="rounded-md p-1.5 text-gray-400 hover:bg-gray-100 hover:text-gray-700 disabled:opacity-30"><ArrowUp className="h-4 w-4" /></button>
          <button type="button" onClick={() => onMove(1)} disabled={index === count - 1} aria-label={`Move question ${index + 1} down`}
            className="rounded-md p-1.5 text-gray-400 hover:bg-gray-100 hover:text-gray-700 disabled:opacity-30"><ArrowDown className="h-4 w-4" /></button>
          <button type="button" onClick={onRemove} aria-label={`Remove question ${index + 1}`}
            className="rounded-md p-1.5 text-red-500 hover:bg-red-50"><Trash2 className="h-4 w-4" /></button>
        </div>
      </div>
      <div className="mt-2 grid gap-3 sm:grid-cols-[minmax(0,1fr)_200px]">
        <div>
          <label htmlFor={`${prefix}-label`} className="block text-sm font-medium text-gray-700">Question</label>
          <input id={`${prefix}-label`} value={q.label} maxLength={200} onChange={(e) => set({ label: e.target.value })}
            placeholder="e.g. How many years of React experience do you have?"
            aria-invalid={!!errFor("label")} className={`${input} ${errFor("label") ? badBorder : okBorder}`} />
          {errFor("label") && <p role="alert" className="mt-1 text-xs text-red-600">{errFor("label")}</p>}
        </div>
        <div>
          <label htmlFor={`${prefix}-type`} className="block text-sm font-medium text-gray-700">Answer type</label>
          <select id={`${prefix}-type`} value={q.type} onChange={(e) => set({ type: e.target.value })} className={`${input} ${okBorder} bg-white`}>
            {Object.entries(types).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
          </select>
        </div>
      </div>
      <div className="mt-3">
        <label htmlFor={`${prefix}-help`} className="block text-sm font-medium text-gray-700">Help text <span className="font-normal text-gray-500">(optional)</span></label>
        <input id={`${prefix}-help`} value={q.help} maxLength={300} onChange={(e) => set({ help: e.target.value })}
          placeholder="Shown under the question" className={`${input} ${errFor("help") ? badBorder : okBorder}`} />
        {errFor("help") && <p role="alert" className="mt-1 text-xs text-red-600">{errFor("help")}</p>}
      </div>
      {isChoice && (
        <div className="mt-3">
          <label htmlFor={`${prefix}-options`} className="block text-sm font-medium text-gray-700">Choices <span className="font-normal text-gray-500">(one per line)</span></label>
          <textarea id={`${prefix}-options`} rows={Math.min(8, Math.max(3, q.options.length))} value={q.options.join("\n")}
            onChange={(e) => set({ options: e.target.value.split("\n") })} placeholder={"Option one\nOption two"}
            aria-invalid={!!errFor("options")} className={`${input} ${errFor("options") ? badBorder : okBorder}`} />
          {errFor("options") && <p role="alert" className="mt-1 text-xs text-red-600">{errFor("options")}</p>}
        </div>
      )}
      <div className="mt-3 flex flex-wrap items-center gap-x-6 gap-y-2">
        <label className="inline-flex items-center gap-2 text-sm text-gray-700">
          <input type="checkbox" checked={q.required} onChange={(e) => set({ required: e.target.checked })} className="h-4 w-4 rounded border-gray-300" />
          Applicants must answer
        </label>
        <fieldset className="flex flex-wrap items-center gap-4 text-sm text-gray-700">
          <legend className="sr-only">Which jobs ask this question</legend>
          <label className="inline-flex items-center gap-2">
            <input type="radio" name={`${prefix}-scope`} checked={q.scope === "all"} onChange={() => set({ scope: "all" })} className="h-4 w-4" />
            Every job
          </label>
          <label className="inline-flex items-center gap-2">
            <input type="radio" name={`${prefix}-scope`} checked={q.scope === "selected"} onChange={() => set({ scope: "selected" })} className="h-4 w-4" />
            Only some jobs
          </label>
        </fieldset>
      </div>
      {q.scope === "selected" && (
        <div className="mt-2">
          {jobs.length === 0 ? <p className="text-xs text-gray-500">There are no jobs yet. Create a requisition first.</p> : (
            <div className={`max-h-40 overflow-y-auto rounded-lg border p-2 ${errFor("requisition_ids") ? badBorder : "border-gray-200"}`}>
              {jobs.map((j) => (
                <label key={j.requisition_id} className="flex items-center gap-2 rounded px-1.5 py-1 text-sm text-gray-700 hover:bg-gray-50">
                  <input type="checkbox" className="h-4 w-4 rounded border-gray-300" checked={q.requisition_ids.includes(j.requisition_id)}
                    onChange={(e) => set({ requisition_ids: e.target.checked
                      ? [...q.requisition_ids, j.requisition_id] : q.requisition_ids.filter((x) => x !== j.requisition_id) })} />
                  <span className="min-w-0 flex-1 truncate">{j.title}</span>
                  {j.status !== "open" && <span className="text-xs capitalize text-gray-400">{j.status.replace("_", " ")}</span>}
                </label>
              ))}
            </div>
          )}
          {errFor("requisition_ids") && <p role="alert" className="mt-1 text-xs text-red-600">{errFor("requisition_ids")}</p>}
        </div>
      )}
    </li>
  );
}

/** Recruitment › Careers Page › Application form: what applicants are asked when they apply. Name, email and consent are
 *  always asked; the rest (phone, CV, cover letter, LinkedIn and the organization's own questions) is set here. */
export default function ApplicationFormEditor() {
  const [meta, setMeta] = useState(null);
  const [form, setForm] = useState(null);
  const [saved, setSaved] = useState("");
  const [loadError, setLoadError] = useState("");
  const [state, setState] = useState({ busy: false, error: "", field: "", done: "" });
  // HR Admin BUG-22: "Saved…" closes itself after a few seconds (errors stay until the next change)
  useEffect(() => {
    if (!state.done) return undefined;
    const t = setTimeout(() => setState((s) => (s.done ? { ...s, done: "" } : s)), SAVED_NOTICE_MS);
    return () => clearTimeout(t);
  }, [state.done]);

  const load = useCallback(async () => {
    try {
      const out = await getCareersApplicationForm();
      setMeta(out);
      const f = fromServer(out.form);
      setForm(f);
      setSaved(JSON.stringify(toServer(f)));
      setLoadError("");
    } catch (e) {
      setLoadError(e.message || "The application form could not be loaded.");
    }
  }, []);
  useEffect(() => { load(); }, [load]);

  const dirty = useMemo(() => form && JSON.stringify(toServer(form)) !== saved, [form, saved]);
  useEffect(() => {
    if (!dirty) return undefined;
    const warn = (e) => { e.preventDefault(); e.returnValue = ""; };
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [dirty]);

  // "questions.2.options" -> { index: 2, part: "options" }; "standard.phone" -> { std: "phone" }
  const fieldError = useMemo(() => {
    const m = /^questions\.(\d+)(?:\.(\w+))?$/.exec(state.field || "");
    if (m) return { index: Number(m[1]), part: m[2] || "", message: state.error };
    const s = /^standard\.(\w+)$/.exec(state.field || "");
    return s ? { std: s[1], message: state.error } : null;
  }, [state.field, state.error]);

  const update = (fn) => { setForm((f) => fn(f)); setState((s) => (s.done || s.error ? { busy: false, error: "", field: "", done: "" } : s)); };
  const setQuestion = (i, q) => update((f) => ({ ...f, questions: f.questions.map((x, j) => (j === i ? q : x)) }));
  const move = (i, d) => update((f) => {
    const qs = [...f.questions];
    [qs[i], qs[i + d]] = [qs[i + d], qs[i]];
    return { ...f, questions: qs };
  });
  const remove = (i) => {
    if (form.questions[i].label && !window.confirm(`Remove the question “${form.questions[i].label}”? Answers already sent are kept.`)) return;
    update((f) => ({ ...f, questions: f.questions.filter((_, j) => j !== i) }));
  };

  const save = async () => {
    setState({ busy: true, error: "", field: "", done: "" });
    try {
      const out = await saveCareersApplicationForm(toServer(form));
      setMeta(out);
      const f = fromServer(out.form);
      setForm(f);
      setSaved(JSON.stringify(toServer(f)));
      setState({ busy: false, error: "", field: "", done: "Saved. Applicants see the new form now." });
    } catch (err) {
      setState({ busy: false, error: err?.detail?.message || err.message || "The form could not be saved.", field: err?.detail?.field || "", done: "" });
    }
  };

  if (loadError) {
    return (
      <Card title="Application form">
        <p role="alert" className="text-sm text-red-700">{loadError} <button type="button" onClick={load} className="ml-1 font-semibold underline">Try again</button></p>
      </Card>
    );
  }
  if (!form || !meta) return <Card title="Application form"><p role="status" className="text-sm text-gray-500">Loading the form…</p></Card>;

  return (
    <Card title="Application form" action={dirty ? <span className="rounded-full bg-amber-50 px-2 py-0.5 text-xs font-medium text-amber-700 ring-1 ring-amber-200">Unsaved changes</span> : null}>
      <p className="text-sm text-gray-600">Choose what applicants are asked when they apply. Their answers appear on the candidate's profile.</p>

      <h3 className="mt-5 text-sm font-semibold text-gray-900">Standard fields</h3>
      <ul className="mt-2 divide-y divide-gray-100 rounded-xl border border-gray-200">
        {["Full name", "Email", "Agreement to the privacy notice"].map((l) => (
          <li key={l} className="flex items-center justify-between gap-3 px-4 py-2.5 text-sm">
            <span className="text-gray-800">{l}</span>
            <span className="inline-flex items-center gap-1 text-xs text-gray-500"><Lock className="h-3.5 w-3.5" aria-hidden="true" /> Always required</span>
          </li>
        ))}
        {Object.entries(meta.standard_fields).map(([key, def]) => (
          <li key={key} className="px-4 py-2.5">
            <div className="flex flex-wrap items-center justify-between gap-3 text-sm">
              <span className="text-gray-800">{def.label}</span>
              <Segmented name={def.label} value={form.standard[key]} modes={def.modes}
                onChange={(m) => update((f) => ({ ...f, standard: { ...f.standard, [key]: m } }))} />
            </div>
            {fieldError?.std === key && <p role="alert" className="mt-1 text-xs text-red-600">{fieldError.message}</p>}
          </li>
        ))}
      </ul>
      <p className="mt-1 text-xs text-gray-500">The CV can't be turned off: the candidate's details are read from it.</p>

      <div className="mt-6 flex items-center justify-between gap-3">
        <h3 className="text-sm font-semibold text-gray-900">Your questions <span className="font-normal text-gray-500">({form.questions.length}/{MAX_QUESTIONS})</span></h3>
      </div>
      {form.questions.length === 0 ? (
        <p className="mt-2 rounded-xl border border-dashed border-gray-300 p-4 text-center text-sm text-gray-500">
          No questions yet. Add one to ask about notice period, expected salary, work authorisation or anything else.
        </p>
      ) : (
        <ol className="mt-2 space-y-3">
          {form.questions.map((q, i) => (
            <QuestionEditor key={q.id} q={q} index={i} count={form.questions.length} types={meta.types} jobs={meta.jobs}
              error={fieldError && fieldError.index === i ? fieldError : null}
              onChange={(nq) => setQuestion(i, nq)} onMove={(d) => move(i, d)} onRemove={() => remove(i)} />
          ))}
        </ol>
      )}
      <button type="button" onClick={() => update((f) => ({ ...f, questions: [...f.questions, newQuestion()] }))}
        disabled={form.questions.length >= MAX_QUESTIONS}
        className="mt-3 inline-flex items-center gap-1.5 rounded-lg border border-dashed border-blue-300 px-3 py-2 text-sm font-medium text-blue-700 hover:bg-blue-50 disabled:opacity-50">
        <Plus className="h-4 w-4" aria-hidden="true" /> Add a question
      </button>

      {state.error && !fieldError && <p role="alert" className="mt-4 rounded-lg border border-red-200 bg-red-50 p-3 text-sm text-red-700">{state.error}</p>}
      {state.error && fieldError && <p role="alert" className="mt-4 text-sm text-red-700">Fix the highlighted field, then save again.</p>}
      {state.done && <p role="status" className="mt-4 rounded-lg border border-emerald-200 bg-emerald-50 p-3 text-sm text-emerald-800">{state.done}</p>}
      <div className="mt-4 flex flex-wrap justify-end gap-2">
        {dirty && (
          <button type="button" onClick={load} disabled={state.busy}
            className="rounded-lg border border-gray-300 bg-white px-4 py-2 text-sm font-medium text-gray-700 hover:bg-gray-50 disabled:opacity-50">Discard changes</button>
        )}
        <button type="button" onClick={save} disabled={state.busy || !dirty}
          className="inline-flex items-center gap-2 rounded-lg bg-blue-600 px-4 py-2 text-sm font-semibold text-white hover:bg-blue-700 disabled:opacity-50">
          {state.busy && <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" />} Save form
        </button>
      </div>
    </Card>
  );
}
