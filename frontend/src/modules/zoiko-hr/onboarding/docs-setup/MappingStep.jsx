// Step 2, Documents: what each uploaded document becomes – "our version of" a Zoiko package document (the locked signature and
// declaration blocks are kept), a new document in the package, or only a source of settings. Every sample detail and blank
// in a template is turned into its placeholder automatically, so each document fills itself from the new hire's data and
// the organisation's settings. Each document is previewed here and its wording can be edited before Release.
import { useCallback, useEffect, useRef, useState } from "react";
import { Download, ExternalLink, FileCheck2, FileSearch, FileType2, Loader2, Lock, Pencil, Plus, RotateCcw, Save, Upload, X } from "lucide-react";
import {
  downloadDocsSetupWord, getDocsSetupMapping, getDocsSetupMappingOptions, getDocsSetupPreviewPdf, openDocsSetupSource, replaceDocsSetupWord,
  setDocsSetupMapping,
} from "../../../../service/docsSetupService";
import ZoikoLoader from "../../../../components/ZoikoLoader";
import { addCustomField } from "../../../../service/onboardingSetupService";
import WordEditor from "./WordEditor";
import { Banner, KIND_LABELS, errorText, inputCls } from "./shared";

function PdfPreview({ sessionId, fileId, version }) {
  const [url, setUrl] = useState(null);
  const [state, setState] = useState("loading");
  const current = useRef(null);
  useEffect(() => {
    let alive = true;
    setState("loading");
    getDocsSetupPreviewPdf(sessionId, fileId)
      .then((blob) => {
        if (!alive) return;
        const next = URL.createObjectURL(blob);
        if (current.current) URL.revokeObjectURL(current.current);
        current.current = next;
        setUrl(next);
        setState("ok");
      })
      .catch(() => alive && setState("error"));
    return () => { alive = false; };
  }, [sessionId, fileId, version]);
  useEffect(() => () => { if (current.current) URL.revokeObjectURL(current.current); }, []);
  if (state === "error") return <p className="text-sm text-rose-700">The preview could not be made.</p>;
  return (
    <div className="relative overflow-hidden rounded-xl border border-gray-200 bg-gray-50">
      {state === "loading" && (
        <div className={`grid place-items-center ${url ? "absolute inset-0 z-10 bg-white/80" : "h-[32rem]"}`}><ZoikoLoader label="Making the preview…" /></div>
      )}
      {url && <iframe title="Document preview" src={`${url}#navpanes=0&view=FitH`} className="h-[32rem] w-full sm:h-[40rem]" />}
    </div>
  );
}

/** What a file becomes, in a few words. `m` is its saved choice (or the one being made). */
function describe(m, options, file) {
  if (m?.action === "variant_of") {
    const d = (options?.documents || []).find((x) => x.category === m.category);
    return `Becomes your ${d ? d.title : KIND_LABELS[m.category] || "package document"}`;
  }
  if (m?.action === "new_document") return `Becomes a new document${m.title ? `: ${m.title}` : ""}`;
  return `Read for details only${file.detected_kind ? ` (${KIND_LABELS[file.detected_kind] || "document"})` : ""}`;
}

const WORD_STATE = {
  uploaded: ["Word document", "Your edits go into your own Word file, so its design stays."],
  converted: ["Converted to Word", "Your PDF is now an editable Word document. Check the preview after your first edit."],
  replaced: ["Your edited Word file", "This is the copy you edited in Word and uploaded."],
  text: ["Text only", "This file is a scan or plain text, so its wording is used on the standard design."],
};

const titleFromName = (name) => String(name || "").replace(/\.[^.]+$/, "").replace(/[_-]+/g, " ").trim();

const CHOICES = [
  ["variant_of", "Convert to a standard document", "Your offer letter, contract, NDA and so on"],
  ["new_document", "Convert to a new document", "A document of your own that new hires get"],
  ["source_only", "Read for details only", "It is not sent to new hires"],
];

const FIELD_TYPES = [["text", "Text"], ["money", "Amount of money"], ["number", "Number"], ["date", "Date"], ["long_text", "Paragraph"]];

/** Placeholders written in the file that are not known yet: each can become one of the organisation's own fields. */
export function UnknownPlaceholders({ items, onCreated }) {
  const [types, setTypes] = useState({});
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  if (!items?.length) return null;
  const create = async (p) => {
    setBusy(p.key);
    setError("");
    try {
      await addCustomField({ key: p.custom_key, label: p.custom_label || p.custom_key, type: types[p.key] || "text", source: "hr", required: true });
      await onCreated();
    } catch (e) {
      setError(errorText(e, "The field could not be created."));
    } finally {
      setBusy("");
    }
  };
  return (
    <div className="rounded-xl border border-amber-200 bg-amber-50 p-3 text-sm text-amber-900" role="region" aria-label="Unknown placeholders">
      <p className="font-semibold">Placeholders we do not know yet</p>
      <p className="mt-0.5 text-xs">Until they are fields, they print as plain text. Create each as one of your own fields: HR types its value for every new hire.</p>
      <ul className="mt-2 space-y-2">
        {items.map((p) => (
          <li key={p.key} className="flex flex-col gap-2 rounded-lg bg-white/70 p-2 sm:flex-row sm:items-center sm:justify-between">
            <span className="min-w-0"><span className="font-mono text-xs">{`{{${p.key}}}`}</span> → <span className="font-medium">{p.custom_label}</span>
              <span className="font-mono text-xs text-amber-800"> ({`{{custom.${p.custom_key}}}`})</span></span>
            <span className="flex items-center gap-2">
              <label htmlFor={`uph-${p.custom_key}`} className="sr-only">Type of {p.custom_label}</label>
              <select id={`uph-${p.custom_key}`} className="rounded-lg border border-amber-200 bg-white px-2 py-1 text-xs" value={types[p.key] || "text"}
                onChange={(e) => setTypes((t) => ({ ...t, [p.key]: e.target.value }))}>
                {FIELD_TYPES.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
              </select>
              <button type="button" onClick={() => create(p)} disabled={!!busy}
                className="inline-flex items-center gap-1 rounded-lg bg-amber-600 px-2.5 py-1 text-xs font-semibold text-white hover:bg-amber-700 disabled:opacity-50">
                {busy === p.key ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Plus className="h-3.5 w-3.5" />}Create field
              </button>
            </span>
          </li>
        ))}
      </ul>
      {error && <p role="alert" className="mt-2 text-xs text-red-700">{error}</p>}
    </div>
  );
}

function FileMapping({ session, file, options, dirty, onSaved }) {
  const [preview, setPreview] = useState(null);
  const [form, setForm] = useState(null);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState(null);
  const [editing, setEditing] = useState(false);
  const [typed, setTyped] = useState(false);
  const editor = useRef(null);
  const picker = useRef(null);
  const [version, setVersion] = useState(0);

  const hydrate = useCallback((res) => {
    const m = res.file.mapping || {};
    setPreview(res.preview);
    setTyped(false);
    setForm({
      action: m.action || "source_only", category: m.category || "", mode: m.mode || "ACKNOWLEDGE",
      signers: m.signers || ["candidate"], slugs: m.engagement_slugs || [], title: m.title || "",
    });
    setVersion((v) => v + 1);
  }, []);
  useEffect(() => {
    getDocsSetupMapping(session.id, file.id).then(hydrate).catch((e) => setMsg({ tone: "error", text: errorText(e, "Could not load.") }));
  }, [session.id, file.id, hydrate]);

  const body = (extra = {}) => {
    const b = { action: form.action, ...extra };
    if (form.action === "variant_of") b.category = form.category;
    if (form.action === "new_document") Object.assign(b, { mode: form.mode, signers: form.mode === "SIGN" ? form.signers : [],
      engagement_slugs: form.slugs, title: form.title });
    return b;
  };
  const send = async (extra, ok) => {
    setBusy(true);
    setMsg(null);
    try {
      const res = await setDocsSetupMapping(session.id, file.id, body(extra));
      hydrate(res);
      onSaved?.(res.file);
      setMsg({ tone: "ok", text: ok });
      return true;
    } catch (e) {
      setMsg({ tone: "error", text: errorText(e, "The change could not be saved.") });
      return false;
    } finally {
      setBusy(false);
    }
  };
  const saveChoice = () => send({}, "Saved. The document is created when you release.");
  const saveDocument = async () => {
    const blocks = editor.current?.blocks() || [];
    if (!blocks.length) { setMsg({ tone: "error", text: "The document is empty. Add some text before you save." }); return; }
    if (await send({ blocks }, "Your edits are saved. The preview below shows the document as it will be used.")) setEditing(false);
  };
  const resetDocument = async () => {
    if (!window.confirm("Discard your edits and use the uploaded file's wording again?")) return;
    if (await send({ blocks: null }, "The uploaded file's wording is used again.")) setEditing(false);
  };

  const cancelEditing = () => {
    if (typed && !window.confirm("Discard the changes you have not saved?")) return;
    setTyped(false);
    setEditing(false);
  };
  const download = async () => {
    setBusy(true);
    setMsg(null);
    try {
      await downloadDocsSetupWord(session.id, file.id, file.filename);
    } catch (e) {
      setMsg({ tone: "error", text: errorText(e, "The Word file could not be made.") });
    } finally {
      setBusy(false);
    }
  };
  const replaceWord = async (chosen) => {
    if (!chosen) return;
    if (!/\.docx$/i.test(chosen.name)) { setMsg({ tone: "error", text: "Choose a Word file (.docx)." }); return; }
    if (preview?.edited && !window.confirm("Use this Word file instead of the edits you made here?")) return;
    setBusy(true);
    setMsg(null);
    try {
      const res = await replaceDocsSetupWord(session.id, file.id, chosen);
      hydrate(res);
      onSaved?.(res.file);
      setMsg({ tone: "ok", text: "Your edited Word file is used from now on. The preview below shows it." });
    } catch (e) {
      setMsg({ tone: "error", text: errorText(e, "The Word file could not be used.") });
    } finally {
      setBusy(false);
    }
  };

  const openSource = () => openDocsSetupSource(session.id, file.id, { filename: file.filename })
    .catch(() => setMsg({ tone: "error", text: "The uploaded file could not be opened." }));
  const docs = options?.documents || [];
  const savedAction = preview?.mapping?.action;
  const isTemplate = savedAction === "variant_of" || savedAction === "new_document";
  const changed = !!form && (form.action !== (savedAction || "source_only") || (form.action === "variant_of" && form.category !== (preview?.mapping?.category || ""))
    || (form.action === "new_document" && (form.title !== (preview?.mapping?.title || "") || form.mode !== (preview?.mapping?.mode || "ACKNOWLEDGE")
      || JSON.stringify(form.slugs) !== JSON.stringify(preview?.mapping?.engagement_slugs || [])
      || JSON.stringify(form.signers) !== JSON.stringify(preview?.mapping?.signers || form.signers))));
  const unsaved = !!form && (changed || (editing && typed));
  useEffect(() => {
    if (!dirty) return undefined;
    dirty.current = unsaved;
    return () => { dirty.current = false; };
  }, [dirty, unsaved]);
  if (!form) {
    return <div className="rounded-2xl border border-gray-200 p-4">{msg ? <Banner tone="error">{msg.text}</Banner>
      : <ZoikoLoader label={`Opening ${file.filename}…`} className="py-16" />}</div>;
  }
  const blockedChoice = form.action === "variant_of" && (!form.category || !!docs.find((d) => d.category === form.category)?.customise_blocked);
  const fields = (preview?.fields || []).length;
  const word = WORD_STATE[preview?.word];
  const outline = "inline-flex items-center gap-1.5 rounded-xl border border-gray-300 bg-white px-3 py-2 text-sm font-medium text-gray-800 hover:bg-gray-50 disabled:opacity-50";
  return (
    <div className="space-y-4 rounded-2xl border border-gray-200 bg-white p-4">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="min-w-0">
          <h3 className="break-words text-sm font-semibold text-gray-900">{file.filename}</h3>
          <p className="text-xs text-gray-600">{describe(form, options, file)}{preview?.edited ? " · edited by you" : ""}</p>
          {preview?.mapping?.note && <p className="mt-1 text-xs text-amber-800">{preview.mapping.note}</p>}
        </div>
        <button type="button" onClick={openSource}
          className="inline-flex shrink-0 items-center gap-1 rounded-lg px-2 py-1 text-xs font-semibold text-blue-700 hover:bg-blue-50">
          <ExternalLink className="h-3.5 w-3.5" />Open the uploaded file
        </button>
      </div>
      <fieldset>
        <legend className="sr-only">Use {file.filename} as</legend>
        <div className="grid gap-2 md:grid-cols-3">
          {CHOICES.map(([v, l, help]) => (
            <label key={v} className={`flex cursor-pointer items-start gap-2 rounded-xl border p-3 text-sm ${
              form.action === v ? "border-blue-500 bg-blue-50/60" : "border-gray-200 hover:bg-gray-50"}`}>
              <input type="radio" name={`act-${file.id}`} className="mt-0.5 accent-blue-600" checked={form.action === v} disabled={busy || editing} aria-label={l}
                onChange={() => setForm((f) => ({ ...f, action: v, title: v === "new_document" && !f.title ? titleFromName(file.filename) : f.title }))} />
              <span><span className="block font-medium text-gray-900">{l}</span><span className="block text-xs text-gray-600">{help}</span></span>
            </label>
          ))}
        </div>
      </fieldset>
      {form.action === "variant_of" && (
        <div>
          <label htmlFor={`cat-${file.id}`} className="mb-1 block text-xs font-semibold text-gray-600">Our version of</label>
          <select id={`cat-${file.id}`} className={inputCls} value={form.category} disabled={busy || !options}
            onChange={(e) => setForm((f) => ({ ...f, category: e.target.value }))}>
            <option value="">{options ? "Choose…" : "Loading…"}</option>
            {docs.map((d) => (
              <option key={d.category} value={d.category} disabled={!!d.customise_blocked}>
                {d.title}{d.customise_blocked ? " – not available" : ""}
              </option>
            ))}
          </select>
          {form.category && docs.find((d) => d.category === form.category)?.customise_blocked && (
            <p className="mt-1 text-xs font-medium text-rose-700">{docs.find((d) => d.category === form.category).customise_blocked}</p>
          )}
          <p className="mt-1 inline-flex items-center gap-1 text-xs text-gray-500"><Lock className="h-3 w-3" />The Zoiko signature, declaration and statutory blocks stay, locked.</p>
        </div>
      )}
      {form.action === "new_document" && (
        <div className="grid gap-3 sm:grid-cols-2">
          <div>
            <label htmlFor={`title-${file.id}`} className="mb-1 block text-xs font-semibold text-gray-600">Document title</label>
            <input id={`title-${file.id}`} className={inputCls} value={form.title} placeholder="e.g. Hybrid Working Agreement" disabled={busy}
              onChange={(e) => setForm((f) => ({ ...f, title: e.target.value }))} />
          </div>
          <div>
            <label htmlFor={`mode-${file.id}`} className="mb-1 block text-xs font-semibold text-gray-600">The new hire must</label>
            <select id={`mode-${file.id}`} className={inputCls} value={form.mode} disabled={busy || !options}
              onChange={(e) => setForm((f) => ({ ...f, mode: e.target.value }))}>
              {!options && <option value={form.mode}>Loading…</option>}
              {(options?.modes || []).map((m) => <option key={m.value} value={m.value}>{m.label}</option>)}
            </select>
          </div>
          {form.mode === "SIGN" && (
            <fieldset className="sm:col-span-2">
              <legend className="mb-1 text-xs font-semibold text-gray-600">Who signs</legend>
              <div className="flex flex-wrap gap-3">
                {(options?.signer_parties || []).map((p) => (
                  <label key={p} className="inline-flex items-center gap-1.5 text-sm">
                    <input type="checkbox" className="accent-blue-600" checked={form.signers.includes(p)} disabled={busy}
                      onChange={(e) => setForm((f) => ({ ...f, signers: e.target.checked ? [...f.signers, p] : f.signers.filter((x) => x !== p) }))} />
                    {p === "candidate" ? "New hire" : p.charAt(0).toUpperCase() + p.slice(1)}
                  </label>
                ))}
              </div>
            </fieldset>
          )}
          {(options?.engagement_profiles || []).length > 0 && (
            <fieldset className="sm:col-span-2">
              <legend className="mb-1 text-xs font-semibold text-gray-600">Send only to these engagement profiles (none ticked = everyone)</legend>
              <div className="flex flex-wrap gap-3">
                {options.engagement_profiles.map((p) => (
                  <label key={p.slug} className="inline-flex items-center gap-1.5 text-sm">
                    <input type="checkbox" className="accent-blue-600" checked={form.slugs.includes(p.slug)} disabled={busy}
                      onChange={(e) => setForm((f) => ({ ...f, slugs: e.target.checked ? [...f.slugs, p.slug] : f.slugs.filter((x) => x !== p.slug) }))} />
                    {p.name}
                  </label>
                ))}
              </div>
            </fieldset>
          )}
        </div>
      )}
      {changed && (
        <button type="button" onClick={saveChoice} disabled={busy || blockedChoice}
          className="inline-flex items-center gap-1.5 rounded-xl bg-blue-600 px-3 py-2 text-sm font-semibold text-white hover:bg-blue-700 disabled:opacity-50">
          {busy ? <Loader2 className="h-4 w-4 animate-spin" /> : <Save className="h-4 w-4" />}{form.action !== "source_only" && !isTemplate ? "Convert to a document" : "Save choice"}
        </button>
      )}
      {msg && <Banner tone={msg.tone === "error" ? "error" : "ok"}>{msg.text}</Banner>}
      {isTemplate && !changed && (
        <div className="space-y-3">
          {word && (
            <p className="flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-gray-600" data-testid="word-state">
              <span className="inline-flex items-center gap-1 rounded-full bg-blue-50 px-2 py-0.5 font-semibold text-blue-800">
                <FileType2 className="h-3.5 w-3.5" aria-hidden="true" />{word[0]}
              </span>{word[1]}
            </p>
          )}
          {fields > 0 && (
            <p className="text-xs text-emerald-800">
              {fields} {fields === 1 ? "detail fills" : "details fill"} in automatically from the new hire's data and your settings.
            </p>
          )}
          {preview?.hire_fields?.length > 0 && (
            <p className="text-xs text-gray-600">HR fills these in for each new hire: {preview.hire_fields.join(", ")}.</p>
          )}
          <UnknownPlaceholders items={preview?.unknown_placeholders}
            onCreated={() => getDocsSetupMapping(session.id, file.id).then(hydrate)} />
          <div className="flex flex-wrap gap-2">
            {!editing ? (
              <>
                <button type="button" onClick={() => { setMsg(null); setEditing(true); }} disabled={busy}
                  className="inline-flex items-center gap-1.5 rounded-xl bg-blue-600 px-3 py-2 text-sm font-semibold text-white hover:bg-blue-700 disabled:opacity-50">
                  <Pencil className="h-4 w-4" />Edit document
                </button>
                <button type="button" onClick={download} disabled={busy} className={outline}><Download className="h-4 w-4" />Download Word</button>
                <button type="button" onClick={() => picker.current?.click()} disabled={busy} className={outline}><Upload className="h-4 w-4" />Upload edited Word file</button>
                <input ref={picker} type="file" accept=".docx" className="hidden" aria-label="Edited Word file"
                  onChange={(e) => { const chosen = e.target.files?.[0]; e.target.value = ""; replaceWord(chosen); }} />
              </>
            ) : (
              <>
                <button type="button" onClick={saveDocument} disabled={busy}
                  className="inline-flex items-center gap-1.5 rounded-xl bg-blue-600 px-3 py-2 text-sm font-semibold text-white hover:bg-blue-700 disabled:opacity-50">
                  {busy ? <Loader2 className="h-4 w-4 animate-spin" /> : <Save className="h-4 w-4" />}Save document
                </button>
                <button type="button" onClick={cancelEditing} disabled={busy}
                  className="inline-flex items-center gap-1.5 rounded-xl border border-gray-300 bg-white px-3 py-2 text-sm font-medium text-gray-800 hover:bg-gray-50 disabled:opacity-50">
                  <X className="h-4 w-4" />Cancel
                </button>
              </>
            )}
            {preview?.edited && (
              <button type="button" onClick={resetDocument} disabled={busy}
                className="inline-flex items-center gap-1.5 rounded-xl border border-gray-300 bg-white px-3 py-2 text-sm font-medium text-gray-800 hover:bg-gray-50 disabled:opacity-50">
                <RotateCcw className="h-4 w-4" />Use the uploaded wording again
              </button>
            )}
          </div>
          {/* BUG-33: say whether the edits kept the uploaded file's design */}
          {preview?.edited && !editing && (preview?.warnings || []).length > 0 && (
            <p role="status" data-testid="edit-design-note"
              className={`rounded-xl px-3 py-2 text-xs ${preview.design_kept === false ? "bg-amber-50 text-amber-800" : "bg-emerald-50 text-emerald-800"}`}>
              {preview.warnings[0]}
            </p>
          )}
          {editing && (
            <div className="space-y-2">
              <p className="text-xs text-gray-600">
                Click anywhere on the page and type. The blue labels are details filled in for each new hire: keep them where the detail
                should appear. Your letterhead and fonts show in the preview after you save.
                {form.action === "variant_of" && " The locked Zoiko blocks are added at the end."}
              </p>
              <WordEditor ref={editor} blocks={preview?.blocks || []} disabled={busy} onDirty={setTyped} onSave={saveDocument}
                fields={[...(options?.fields || []), ...(preview?.custom_fields || []).map((k) => ({ key: k, label: k.replace(/^custom\./, "").replace(/_/g, " ") }))]} />
            </div>
          )}
          {!editing && <PdfPreview sessionId={session.id} fileId={file.id} version={version} />}
        </div>
      )}
    </div>
  );
}

export default function MappingStep({ session, onSession, dirty, mayLeave }) {
  const files = session.files || [];
  const converted = (f) => ["variant_of", "new_document"].includes(f.mapping?.action);
  const ordered = [...files.filter(converted), ...files.filter((f) => !converted(f))];
  const [picked, setPicked] = useState(ordered[0]?.id);
  const [order] = useState(() => ordered.map((f) => f.id));         // the list keeps its order while choices change
  const [options, setOptions] = useState(null);
  const [error, setError] = useState("");
  const load = useCallback(() => {
    setError("");
    getDocsSetupMappingOptions(session.id).then(setOptions).catch((e) => setError(errorText(e, "The document choices could not be loaded.")));
  }, [session.id]);
  useEffect(() => { load(); }, [load]);
  const file = files.find((f) => f.id === picked) || ordered[0];
  const pick = (id) => { if (id !== file?.id && (!mayLeave || mayLeave())) setPicked(id); };
  const saved = (next) => onSession?.({ files: files.map((f) => (f.id === next.id ? { ...f, ...next } : f)) });
  return (
    <div className="space-y-4">
      {error && (
        <Banner tone="error">
          {error} <button type="button" onClick={load} className="font-semibold underline">Try again</button>
        </Banner>
      )}
      <div className="grid gap-4 lg:grid-cols-[17rem_minmax(0,1fr)] lg:items-start">
        <nav aria-label="Uploaded files" className="lg:sticky lg:top-4">
          <ul className="max-h-64 space-y-1.5 overflow-y-auto p-0.5 lg:max-h-[44rem]">
            {[...files].sort((a, b) => order.indexOf(a.id) - order.indexOf(b.id)).map((f) => {
              const Icon = converted(f) ? FileCheck2 : FileSearch;
              return (
                <li key={f.id}>
                  <button type="button" onClick={() => pick(f.id)} aria-current={f.id === file?.id ? "true" : undefined}
                    className={`flex w-full items-start gap-2.5 rounded-xl border p-3 text-left focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-300 ${
                      f.id === file?.id ? "border-blue-500 bg-blue-50/60" : "border-gray-200 bg-white hover:bg-gray-50"}`}>
                    <Icon className={`mt-0.5 h-4 w-4 shrink-0 ${converted(f) ? "text-emerald-600" : "text-gray-400"}`} aria-hidden="true" />
                    <span className="min-w-0">
                      <span className="block truncate text-sm font-medium text-gray-900" title={f.filename}>{f.filename}</span>
                      <span className="block text-xs text-gray-600">{describe(f.mapping, options, f)}</span>
                    </span>
                  </button>
                </li>
              );
            })}
          </ul>
        </nav>
        {file && <FileMapping key={file.id} session={session} file={file} options={options} dirty={dirty} onSaved={saved} />}
      </div>
    </div>
  );
}
