// Editor for one package document: a page that is typed on like in Word, with a preview of the finished document beside it. With
// `hireId` it edits that new hire's draft and fills its gaps; without it (Onboarding Settings) an organisation admin changes the
// document every new hire gets from now on.
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Eye, Loader2, Pencil, RotateCcw, Save, X } from "lucide-react";
import BlockFields from "../documents/templates/components/BlockFields";
import WordEditor from "./docs-setup/WordEditor";
import {
  getHirePackageDocumentEdit, previewHirePackageDocumentEdit, resetHirePackageDocumentEdit, saveHirePackageDocumentEdit,
} from "../../../service/hrService";
import {
  getPackageDocumentContent, previewPackageDocumentContent, resetPackageDocumentContent, savePackageDocumentContent,
} from "../../../service/packageContentService";
import { FIT_WIDTH } from "../../../utils/pdfFit";

const inputCls = "w-full rounded-lg border border-gray-200 bg-white px-2.5 py-1.5 text-sm text-gray-900 focus:border-blue-400 focus:outline-none focus:ring-2 focus:ring-blue-100";
const DATE_INPUTS = ["employment.start_date", "employment.assessment_end_date", "document.issue_date"];

function GapInput({ id, field, value, onChange }) {
  const t = field.custom ? field.input_type : null;
  if (t === "choice" || t === "yes_no") {
    const options = t === "yes_no" ? [{ v: "yes", l: "Yes" }, { v: "no", l: "No" }] : (field.options || []).map((o) => ({ v: o, l: o }));
    return (
      <select id={id} className={inputCls} value={value || ""} onChange={(e) => onChange(e.target.value)}>
        <option value="">Choose…</option>
        {options.map((o) => <option key={o.v} value={o.v}>{o.l}</option>)}
      </select>
    );
  }
  if (t === "long_text" || (!field.custom && field.key === "job.role_purpose")) {
    return <textarea id={id} rows={3} maxLength={4000} className={inputCls} value={value || ""} onChange={(e) => onChange(e.target.value)} />;
  }
  return (
    <input id={id} className={inputCls} value={value || ""} maxLength={field.org_wide ? 255 : 300}
      type={t === "date" || DATE_INPUTS.includes(field.key) ? "date" : "text"}
      inputMode={t === "number" || t === "money" ? "decimal" : undefined}
      onChange={(e) => onChange(e.target.value)} />
  );
}

export default function PackageDocumentEditor({ hireId, category, title, view = "edit", onClose, onSaved, onError }) {
  const org = !hireId;                                  // the document of the whole organisation
  const [data, setData] = useState(null);
  const [version, setVersion] = useState(0);            // the page is drawn anew when the document is loaded again
  const [edits, setEdits] = useState(0);                // counts the changes typed, for the preview
  const [values, setValues] = useState({});
  const [dirty, setDirty] = useState(false);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const [problems, setProblems] = useState([]);
  const [notice, setNotice] = useState("");
  const [tab, setTab] = useState(view);
  const [preview, setPreview] = useState({ url: null, loading: false, error: "" });
  const [boxes, setBoxes] = useState([]);               // boxes of the organisation's own form still empty on the page
  const page = useRef(null);
  const previewSeq = useRef(0);
  const previewUrl = useRef(null);
  const previewOf = useRef("");                         // what the preview on screen was made from

  // `saved`: the wording just saved. When the server holds the same, the page is left as it is (place, caret and undo stay).
  const load = useCallback(async (saved) => {
    setLoading(true);
    setError("");
    try {
      const res = org ? await getPackageDocumentContent(category) : await getHirePackageDocumentEdit(hireId, category);
      setData(res);
      setBoxes(res.empty_boxes || []);
      if (!saved || JSON.stringify(res.content || []) !== JSON.stringify(saved)) setVersion((n) => n + 1);
      setValues(Object.fromEntries((res.missing_fields || []).map((f) => [f.key, res.values?.[f.key] || ""])));
      setDirty(false);
      setProblems([]);
    } catch (e) {
      setError(e?.message || "The document could not be opened for editing.");
    } finally {
      setLoading(false);
    }
  }, [org, hireId, category]);

  useEffect(() => { load(); }, [load]);

  useEffect(() => {
    const onKey = (e) => { if (e.key === "Escape" && !dirty) onClose?.(); };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [dirty, onClose]);

  useEffect(() => {
    const warn = (e) => { if (dirty) { e.preventDefault(); e.returnValue = ""; } };
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [dirty]);

  const content = () => page.current?.blocks() || data?.content || [];
  const valuesKey = useMemo(() => JSON.stringify(values), [values]);

  useEffect(() => {
    if (tab !== "preview" || !data?.editable) return undefined;
    const wording = content();
    const asked = JSON.stringify([wording, values]);
    if (asked === previewOf.current) return undefined;     // already shown
    let alive = true;
    const seq = ++previewSeq.current;
    setPreview((p) => ({ ...p, loading: true, error: "" }));
    const t = setTimeout(() => {
      (org ? previewPackageDocumentContent(category, wording) : previewHirePackageDocumentEdit(hireId, category, wording, values))
        .then(({ blob }) => {
          if (!alive || seq !== previewSeq.current) return;
          if (previewUrl.current) URL.revokeObjectURL(previewUrl.current);
          const url = URL.createObjectURL(blob);
          previewUrl.current = url;
          previewOf.current = asked;
          setPreview({ url, loading: false, error: "" });
        })
        .catch((e) => { if (alive && seq === previewSeq.current) setPreview((p) => ({ ...p, loading: false, error: e?.message || "The preview could not be made." })); });
    }, previewUrl.current ? 600 : 0);
    return () => { alive = false; clearTimeout(t); setPreview((p) => ({ ...p, loading: false })); };
    // `edits` and valuesKey stand for what is typed
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [tab, version, edits, valuesKey, data?.editable, hireId, category]);

  useEffect(() => () => {
    if (previewUrl.current) URL.revokeObjectURL(previewUrl.current);
  }, []);

  const save = async () => {
    setSaving(true);
    setError("");
    setProblems([]);
    setNotice("");
    const wording = content();
    try {
      if (org) {
        const res = await savePackageDocumentContent(category, wording, data.version);
        const text = `${data.title} is saved. New hires get this version from now on; documents already sent are not changed.`
          + (res?.design_kept === false ? " Your file's own layout could not hold this change, so the standard layout is used." : "");
        onSaved?.(res, text);
        await load(wording);
        setNotice(text);
        return;
      }
      const gapValues = Object.fromEntries(Object.entries(values).filter(([, v]) => String(v || "").trim()));
      const pkg = await saveHirePackageDocumentEdit(hireId, category, wording, gapValues);
      onSaved?.(pkg, "Your edits are saved. Preview and download now use this wording.");
      await load(wording);
    } catch (e) {
      const list = e?.problems || e?.detail?.problems || [];
      setProblems(Array.isArray(list) ? list : []);
      setError(e?.message || "The edits could not be saved.");
      onError?.(e?.message || "The edits could not be saved.");
    } finally {
      setSaving(false);
    }
  };

  const reset = async () => {
    if (!window.confirm(org ? "Use the standard document again for every new hire? Your version stays in the history."
      : "Discard your edits and use the standard wording for this document?")) return;
    setSaving(true);
    setError("");
    setNotice("");
    try {
      if (org) {
        const res = await resetPackageDocumentContent(category, data.version);
        onSaved?.(res, "The standard document is used again.");
        await load();
        setNotice("The standard document is used again.");
        return;
      }
      const pkg = await resetHirePackageDocumentEdit(hireId, category);
      onSaved?.(pkg, "The standard wording is used again.");
      await load();
    } catch (e) {
      setError(e?.message || "The edits could not be reset.");
    } finally {
      setSaving(false);
    }
  };

  if (loading && !data) {
    return (
      <div className="fixed inset-0 z-[60] flex items-center justify-center bg-slate-900/60" role="status">
        <Loader2 className="h-6 w-6 animate-spin text-white" />
      </div>
    );
  }

  const editable = !!data?.editable;
  const gaps = data?.missing_fields || [];
  const placeholders = data?.placeholders;
  const fields = placeholders?.fields || [];
  const listSources = placeholders?.list_sources || [];
  const titleText = data?.title || title || "Document";
  // what each detail says on this new hire's document, what is being typed under Missing details included
  const own = org ? null : { ...data?.values, ...Object.fromEntries(Object.entries(values).filter(([, v]) => String(v || "").trim())) };
  const shown = own ? Object.fromEntries(Object.entries(own).filter(([, v]) => ["string", "number"].includes(typeof v) && String(v).trim()).map(([k, v]) => [k, String(v)])) : undefined;
  const typedChange = () => { setDirty(true); setNotice(""); setEdits((n) => n + 1); setBoxes(page.current?.openBoxes?.() || []); };
  const side = editable && (gaps.length > 0 || boxes.length > 0);
  const goToBox = (label) => { setTab("edit"); setTimeout(() => page.current?.goToBox(label), 0); };        // after the page is shown
  const canSave = !saving && (dirty || gaps.some((f) => String(values[f.key] || "").trim()));

  return (
      <div className="fixed inset-0 z-[60] flex justify-center bg-slate-900/60 p-2 sm:p-5" role="dialog" aria-modal="true"
        aria-label={`Edit ${titleText}`}>
        <div className="flex h-full w-full max-w-7xl flex-col overflow-hidden rounded-2xl bg-slate-50 shadow-2xl">
          <header className="flex shrink-0 flex-wrap items-start gap-x-3 gap-y-2 border-b border-gray-200 bg-white px-4 py-3">
            <div className="min-w-[12rem] flex-1">
              <h2 className="truncate text-base font-semibold text-gray-900">{editable ? `Edit ${titleText}` : titleText}</h2>
              <p className="text-xs text-gray-500">
                {data?.template_id} · {org ? "Used for every new hire from now on" : editable ? "Draft for this new hire only" : "Sent documents are read-only"}
                {data?.edited ? " · edited wording" : ""}
              </p>
            </div>
            <div className="ml-auto flex shrink-0 items-center gap-2">
              {dirty && <span className="hidden text-xs font-semibold text-amber-700 sm:inline">Unsaved changes</span>}
              {editable && (
                <>
                  {(org ? data?.can_reset : data?.edited) && (
                    <button type="button" onClick={reset} disabled={saving}
                      className="inline-flex items-center gap-1 rounded-lg border border-gray-300 px-2.5 py-1.5 text-xs font-semibold text-gray-700 hover:bg-gray-50 disabled:opacity-50">
                      <RotateCcw className="h-3.5 w-3.5" />Use standard
                    </button>
                  )}
                  <button type="button" onClick={save} disabled={!canSave}
                    className="inline-flex items-center gap-1 rounded-lg bg-blue-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-blue-700 disabled:opacity-50">
                    {saving ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Save className="h-3.5 w-3.5" />}{org ? "Save for all new hires" : "Save changes"}
                  </button>
                </>
              )}
              <button type="button" onClick={() => {
                if (dirty && !window.confirm("Discard unsaved changes?")) return;
                if (previewUrl.current) { URL.revokeObjectURL(previewUrl.current); previewUrl.current = null; }
                onClose?.();
              }} aria-label="Close editor" className="rounded-lg p-1.5 text-gray-500 hover:bg-gray-100"><X className="h-5 w-5" /></button>
            </div>
          </header>

          {notice && <p role="status" className="shrink-0 border-b border-emerald-200 bg-emerald-50 px-4 py-2 text-sm text-emerald-800">{notice}</p>}
          {(error || problems.length > 0) && (
            <div className="shrink-0 space-y-1 border-b border-gray-200 px-4 py-2 text-xs">
              {error && <p role="alert" className="font-medium text-rose-700">{error}</p>}
              {problems.map((p, i) => <p key={i} role="alert" className="text-rose-700">• {p}</p>)}
            </div>
          )}

          <div className="flex min-h-0 flex-1 flex-col overflow-y-auto p-3 sm:p-4 xl:overflow-hidden">
            {org && data && (editable ? (
              <p className="mb-3 rounded-xl border border-gray-200 bg-white p-3 text-sm text-gray-700">
                Click any text on the page and type. The blue parts are filled in for each new hire. By saving, you confirm the wording is approved for your organisation.
                {data.left_out?.length > 0 && ` Not printed, because there is no wording for them yet: ${data.left_out.join(", ")}. Add them here if you need them.`}
              </p>
            ) : (
              <p className="mb-3 rounded-xl border border-gray-200 bg-white p-3 text-sm text-gray-700">{data.blocked_reason}</p>
            ))}
            {!org && !editable && (
              <p className="mb-3 rounded-xl border border-gray-200 bg-white p-3 text-sm text-slate-700">
                This document has already been sent. The copy that went out is never rewritten; the panel's Preview shows exactly what was sent.
              </p>
            )}
            {editable && (
              <div className="mb-3 flex shrink-0 flex-wrap items-center gap-x-4 gap-y-2">
                <div role="tablist" aria-label="View" className="flex gap-1 rounded-xl bg-gray-200/70 p-1">
                  {[["edit", "Edit", Pencil], ["preview", "Preview", Eye]].map(([id, label, Icon]) => (
                    <button key={id} type="button" role="tab" id={`pkg-edit-tab-${id}`} aria-selected={tab === id} aria-controls={`pkg-edit-panel-${id}`}
                      onClick={() => setTab(id)}
                      className={`inline-flex items-center gap-1.5 rounded-lg px-4 py-1.5 text-sm font-semibold focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-400 ${tab === id ? "bg-white text-gray-900 shadow-sm" : "text-gray-600 hover:text-gray-900"}`}>
                      <Icon className="h-4 w-4" aria-hidden="true" />{label}
                    </button>
                  ))}
                </div>
                <p className="min-w-0 flex-1 text-xs text-gray-600">
                  {tab === "preview" ? (org ? "The finished document for a sample new hire, with your changes. Nothing is sent." : "The finished document with your changes, saved or not. Nothing is sent.")
                    : org ? "" : "Click any text and type. Blue parts are this new hire's details; yellow parts are still missing."}
                </p>
              </div>
            )}
            <div className={`grid gap-4 xl:min-h-0 xl:flex-1 ${side ? "xl:grid-cols-[minmax(0,1fr)_20rem]" : ""}`}>
              {side && (
                <div className="space-y-3 xl:order-2 xl:min-h-0 xl:overflow-y-auto">
                  {gaps.length > 0 && <section className="rounded-2xl border border-amber-200 bg-amber-50/70 p-3" aria-label="Missing details">
                    <h3 className="text-sm font-semibold text-amber-900">Missing details</h3>
                    <p className="mt-0.5 text-xs text-amber-900">
                      These are the yellow parts of the page. Type them here and they fill in on the page; Save changes keeps them for this new hire.
                    </p>
                    <div className="mt-2 grid gap-2 sm:grid-cols-2 xl:grid-cols-1">
                      {gaps.filter((f) => f.editable).map((f) => (
                        <div key={f.key}>
                          <label htmlFor={`pkg-edit-gap-${f.key}`} className="mb-0.5 block text-xs font-semibold text-amber-900">
                            {f.meaning}{f.org_wide ? " (all new hires)" : ""}
                          </label>
                          <GapInput id={`pkg-edit-gap-${f.key}`} field={f} value={values[f.key] || ""}
                            onChange={(v) => { setValues((p) => ({ ...p, [f.key]: v })); setDirty(true); }} />
                        </div>
                      ))}
                    </div>
                    {gaps.filter((f) => !f.editable).map((f) => (
                      <p key={f.key} className="mt-2 text-xs text-amber-900">
                        {f.meaning} – {f.settings_path
                          ? <a href={f.settings_path} className="font-semibold underline">set it in Settings</a>
                          : "entered by the new hire in their portal"}
                      </p>
                    ))}
                  </section>}
                  {boxes.length > 0 && (
                    <section className="rounded-2xl border border-amber-200 bg-white p-3" aria-label="Empty boxes">
                      <h3 className="text-sm font-semibold text-gray-900">Empty boxes ({boxes.length})</h3>
                      <p className="mt-0.5 text-xs text-gray-600">We don&apos;t have these details yet. Choose one to type it into the document, or leave it empty.</p>
                      <div className="mt-2 flex flex-wrap gap-1.5">
                        {boxes.map((b) => (
                          <button key={b} type="button" onClick={() => goToBox(b)}
                            className="rounded-lg border border-amber-300 bg-amber-50 px-2.5 py-1.5 text-left text-xs font-semibold text-amber-900 hover:bg-amber-100 focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-400">{b}</button>
                        ))}
                      </div>
                    </section>
                  )}
                </div>
              )}
              <div role={editable ? "tabpanel" : undefined} id="pkg-edit-panel-edit" aria-labelledby={editable ? "pkg-edit-tab-edit" : undefined} hidden={tab !== "edit"} className="min-w-0 xl:min-h-0">
                {data && (
                  <WordEditor key={version} ref={page} fill blocks={data.content || []} fields={fields} shown={shown} readOnly={!editable} disabled={saving}
                    fieldHint={org ? "Filled in for each new hire" : "This new hire's detail: change it in their record"}
                    onDirty={typedChange} onSave={() => { if (canSave) save(); }}
                    pkg={{ values: own, emptyBoxes: data.empty_boxes, lockSignature: org, form: (block, onChange) => <BlockFields block={block} onChange={onChange} pkg fields={fields} listSources={listSources} /> }} />
                )}
              </div>
              <div role="tabpanel" id="pkg-edit-panel-preview" aria-labelledby="pkg-edit-tab-preview" hidden={tab !== "preview"} className="relative min-w-0 xl:min-h-0">
                {preview.error && <p role="alert" className="mb-2 text-sm text-rose-700">{preview.error}</p>}
                {preview.loading && (
                  <p role="status" className="absolute right-4 top-3 z-10 inline-flex items-center gap-1.5 rounded-full bg-white px-3 py-1 text-xs font-semibold text-gray-700 shadow">
                    <Loader2 className="h-3.5 w-3.5 animate-spin" aria-hidden="true" />Making the preview…
                  </p>
                )}
                {preview.url
                  ? <iframe title="Document preview" src={`${preview.url}${FIT_WIDTH}`} className="block h-[75vh] w-full rounded-2xl border border-gray-200 bg-white xl:h-full" />
                  : <div className="h-[75vh] rounded-2xl border border-gray-200 bg-white xl:h-full" />}
              </div>
            </div>
          </div>
        </div>
      </div>
  );
}
