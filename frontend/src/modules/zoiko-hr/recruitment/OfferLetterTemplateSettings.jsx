/*
 * Recruitment › Settings › "Your offer letter". An organisation uploads its own offer letter (PDF, Word or a picture); only
 * its design and structure are kept. The details of the person it was written for (name, address, dates, role, pay) are
 * found and a fill-in field is suggested for each, and its company's own name, logo, address, contacts and signer are
 * replaced by the organisation's (Company Profile and the logo in Onboarding settings: CompanySwap below). HR confirms or changes them, previews the letter and uses it: every offer letter is then made
 * on exactly that design, filled from the offer and the candidate. There is no default letter (2026-12-02): until a letter
 * is in use, no offer letter can be made. Letters already sent never change.
 */
import { useEffect, useMemo, useRef, useState } from "react";
import {
  AlertTriangle, ArrowRight, Building2, CheckCircle2, Download, Eye, FileSignature, FileType2, FileUp, Loader2, Pencil, Plus, RotateCcw, Save, Sparkles, Trash2, Upload, X,
} from "lucide-react";
import SandboxedHtmlPreview from "../../../components/documents/SandboxedHtmlPreview";
import useFlash from "../../../hooks/useFlash";
import OnboardingSetupNotice from "../onboarding/OnboardingSetupNotice";
import WordEditor from "../onboarding/docs-setup/WordEditor";
import {
  activateOfferLetterTemplate, discardOfferLetterDraft, downloadOfferLetterWord, editOfferLetterTemplate, getOfferLetterDocument,
  getOfferLetterTemplate, previewOfferLetterTemplate, replaceOfferLetterWord, restoreOfferLetterUpload, saveOfferLetterDocument, saveOfferLetterMappings, saveOfferLetterSpots, stopOfferLetterTemplate, uploadOfferLetterSample,
} from "../../../service/offerLetterTemplateService";

const REMOVE = "__remove__";
const select = "w-full rounded-xl border border-gray-200 bg-white px-3 py-2 text-sm text-gray-900 focus:border-blue-400 focus:outline-none focus:ring-2 focus:ring-blue-100";
const input = select;
const fmt = (iso) => {
  if (!iso) return "";
  const d = new Date(iso.endsWith("Z") ? iso : `${iso}Z`);
  return Number.isNaN(d.getTime()) ? iso : d.toLocaleString(undefined, { day: "numeric", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit" });
};

function Steps({ current, dark = false }) {
  const steps = ["Upload your letter", "Confirm the details", "Preview and use it"];
  return (
    <ol className="flex flex-wrap items-center gap-2 text-xs font-semibold">
      {steps.map((s, i) => (
        <li key={s} className="flex items-center gap-2">
          <span className={`grid h-6 w-6 place-items-center rounded-full ${i < current ? "bg-emerald-500 text-white" : i === current ? "bg-blue-600 text-white" : dark ? "bg-white/10 text-slate-400" : "bg-gray-100 text-gray-400"}`}>
            {i < current ? <CheckCircle2 className="h-3.5 w-3.5" /> : i + 1}
          </span>
          <span className={i <= current ? (dark ? "text-white" : "text-gray-800") : (dark ? "text-slate-400" : "text-gray-400")}>{s}</span>
          {i < steps.length - 1 && <ArrowRight className={`h-3.5 w-3.5 ${dark ? "text-slate-500" : "text-gray-300"}`} aria-hidden="true" />}
        </li>
      ))}
    </ol>
  );
}

/** How the uploaded letter is used: always its own design (letters set up before 2026-12-02 may still say "wording"). */
function ModeTag({ mode }) {
  if (mode === "keep_design") {
    return <span className="rounded-full bg-emerald-50 px-2 py-0.5 text-[11px] font-semibold text-emerald-700 ring-1 ring-inset ring-emerald-200">Your design is kept exactly</span>;
  }
  return <span className="rounded-full bg-emerald-50 px-2 py-0.5 text-[11px] font-semibold text-emerald-700 ring-1 ring-inset ring-emerald-200">Your design is used</span>;
}

function FieldSelect({ value, onChange, options, label }) {
  const groups = useMemo(() => {
    const out = {};
    for (const o of options) (out[o.group] ||= []).push(o);
    return out;
  }, [options]);
  return (
    <select aria-label={label} value={value} onChange={(e) => onChange(e.target.value)} className={select}>
      <option value="">Keep as written</option>
      {Object.entries(groups).map(([g, opts]) => (
        <optgroup key={g} label={g}>
          {opts.map((o) => <option key={o.key} value={o.key}>{o.label}</option>)}
        </optgroup>
      ))}
    </select>
  );
}

/** The sample's own company, and what every letter shows instead: the organisation's logo and company details. */
export function CompanySwap({ company }) {
  if (!company) return null;
  const details = company.details || [];
  const missing = details.filter((d) => d.missing);
  const logoNote = company.logos_found
    ? (company.has_logo ? "Replaced by your logo." : "Your logo is not uploaded yet: your company name is shown in its place.")
    : (company.has_logo ? "No logo picture was found in your sample, so none is replaced." : "No logo picture was found in your sample.");
  return (
    <div className="overflow-hidden rounded-2xl border border-gray-200">
      <div className="flex items-center gap-2 border-b border-gray-100 bg-gradient-to-r from-slate-50 to-white px-4 py-3">
        <Building2 className="h-4 w-4 text-blue-600" aria-hidden="true" />
        <div>
          <h3 className="text-sm font-bold text-gray-900">Your company, not the sample's</h3>
          <p className="text-xs text-gray-500">Only your sample's design and wording are kept. Its company's logo and details are replaced in every letter by your own, from your Company Profile.</p>
        </div>
      </div>
      <ul className="divide-y divide-gray-100 text-sm">
        <li className="grid gap-1 px-4 py-2.5 sm:grid-cols-[180px_1fr] sm:items-center">
          <span className="text-xs font-semibold uppercase tracking-wide text-gray-500">Logo</span>
          <span className={company.logos_found && !company.has_logo ? "text-amber-700" : "text-gray-800"}>
            {company.logos_found ? `${company.logos_found} logo${company.logos_found > 1 ? "s" : ""} in your sample. ` : ""}{logoNote}
            {company.logos_found > 0 && !company.has_logo && <> <a href={company.logo_href} className="font-semibold text-blue-700 underline">Upload your logo</a></>}
          </span>
        </li>
        {details.map((d) => (
          <li key={`${d.field}-${d.sample}`} className="grid gap-1 px-4 py-2.5 sm:grid-cols-[180px_1fr] sm:items-center">
            <span className="text-xs font-semibold uppercase tracking-wide text-gray-500">{d.label}</span>
            <span className="min-w-0 break-words">
              <span className="text-gray-400 line-through">{d.sample}</span>
              <ArrowRight className="mx-1.5 inline h-3.5 w-3.5 text-gray-400" aria-hidden="true" />
              {d.missing
                ? <span className="font-semibold text-amber-700">Not in your Company Profile: it would be left blank</span>
                : <span className="font-semibold text-gray-900">{d.value}</span>}
            </span>
          </li>
        ))}
      </ul>
      {missing.length > 0 && (
        <p className="flex flex-wrap items-center gap-1.5 border-t border-amber-100 bg-amber-50 px-4 py-2.5 text-xs text-amber-800">
          <AlertTriangle className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
          Add {missing.map((d) => d.label.toLowerCase()).join(", ")} to your Company Profile so your letter shows them.
          <a href={company.profile_href} className="font-semibold text-blue-700 underline">Open Company Profile</a>
        </p>
      )}
    </div>
  );
}

/** "…bonus of up to [Percentage]% of your…" with the spot marked. */
function Snippet({ snippet, own }) {
  const mark = `[${own}]`;
  const at = (snippet || "").indexOf(mark);
  if (at < 0) return <>{snippet}</>;
  return <>{snippet.slice(0, at)}<mark className="rounded bg-amber-100 px-0.5 font-semibold text-amber-900">{mark}</mark>{snippet.slice(at + mark.length)}</>;
}

/**
 * The spots of the letter in use that no detail of an offer fills ("[Percentage]", "[monthly / bi-weekly]"): each is typed on
 * every offer (in the offer's letter panel), or has the same words in every letter, set here.
 */
export function LetterSpots({ spots, canEdit, busy, onSave }) {
  const initial = useMemo(() => Object.fromEntries((spots || []).map((sp) => [sp.key, sp.fixed ? { mode: "text", text: sp.fixed } : { mode: "offer", text: "" }])), [spots]);
  const [rows, setRows] = useState(initial);
  useEffect(() => setRows(initial), [initial]);
  if (!spots?.length) return null;
  const changed = spots.filter((sp) => {
    const r = rows[sp.key] || {};
    return r.mode === "text" ? r.text.trim() !== (sp.fixed || "") : Boolean(sp.fixed);
  });
  const incomplete = changed.some((sp) => rows[sp.key]?.mode === "text" && !rows[sp.key].text.trim());
  const set = (key, patch) => setRows((r) => ({ ...r, [key]: { ...r[key], ...patch } }));
  return (
    <div className="overflow-hidden rounded-2xl border border-gray-200" data-testid="offer-letter-spots">
      <div className="flex items-center gap-2 border-b border-gray-100 bg-gradient-to-r from-slate-50 to-white px-4 py-3">
        <Pencil className="h-4 w-4 text-blue-600" aria-hidden="true" />
        <div>
          <h3 className="text-sm font-bold text-gray-900">Spots typed on each offer</h3>
          <p className="text-xs text-gray-500">No detail of an offer fills these spots of your letter. HR types them in the offer's letter panel, or give a spot the same words for every letter here.</p>
        </div>
      </div>
      <ul className="divide-y divide-gray-100">
        {spots.map((sp) => {
          const r = rows[sp.key] || { mode: "offer", text: "" };
          return (
            <li key={sp.key} className="grid gap-2 px-4 py-3 sm:grid-cols-[1fr_minmax(220px,300px)] sm:items-start">
              <p className="text-sm text-gray-700"><Snippet snippet={sp.snippet} own={sp.own} /></p>
              <div className="space-y-1.5">
                <select aria-label={`How “${sp.own}” is filled`} value={r.mode} disabled={!canEdit || busy}
                  onChange={(e) => set(sp.key, { mode: e.target.value, text: e.target.value === "text" && !r.text && sp.choices?.length === 1 ? sp.choices[0] : r.text })}
                  className={select}>
                  <option value="offer">Typed on each offer</option>
                  <option value="text">The same words in every letter</option>
                </select>
                {r.mode === "text" && (
                  sp.choices?.length > 1 && (!r.text || sp.choices.includes(r.text)) ? (
                    <select aria-label={`Words for “${sp.own}”`} value={r.text} disabled={!canEdit || busy} onChange={(e) => set(sp.key, { text: e.target.value })} className={select}>
                      <option value="">Choose…</option>
                      {sp.choices.map((c) => <option key={c} value={c}>{c}</option>)}
                    </select>
                  ) : (
                    <input aria-label={`Words for “${sp.own}”`} value={r.text} maxLength={300} disabled={!canEdit || busy} placeholder={`In place of [${sp.own}]`}
                      onChange={(e) => set(sp.key, { text: e.target.value })} className={input} />
                  )
                )}
              </div>
            </li>
          );
        })}
      </ul>
      {canEdit && (
        <div className="flex items-center justify-end gap-2 border-t border-gray-100 bg-gray-50/60 px-4 py-2.5">
          {incomplete && <span className="mr-auto text-xs text-amber-700">Type the words for every spot set to “the same words”.</span>}
          <button type="button" disabled={busy || !changed.length || incomplete}
            onClick={() => onSave(Object.fromEntries(changed.map((sp) => [sp.key, rows[sp.key].mode === "text" ? `text:${rows[sp.key].text.trim()}` : ""])))}
            className="inline-flex items-center gap-1.5 rounded-xl bg-blue-600 px-3 py-1.5 text-sm font-semibold text-white hover:bg-blue-700 disabled:opacity-40">
            {busy ? <Loader2 className="h-4 w-4 animate-spin" /> : <CheckCircle2 className="h-4 w-4" />}Save spots
          </button>
        </div>
      )}
    </div>
  );
}

const WORD_STATE = {
  uploaded: ["Word document", "Edit the wording here, or in Word on your computer."],
  pdf: ["PDF", "Your PDF is used as it is. Edit it and it becomes a Word document."],
  converted: ["Converted to Word", "Your PDF is now a Word document you can edit."],
  edited: ["Edited", "Your edits are in the letter. The rest of its design is unchanged."],
  replaced: ["Edited in Word", "The Word file you uploaded is used."],
};
const outline = "inline-flex items-center gap-1.5 rounded-xl border border-gray-200 bg-white px-3 py-2 text-sm font-semibold text-gray-700 hover:bg-gray-50 disabled:opacity-50";

/** The draft letter as a Word document: edited on the page, or downloaded, edited in Word and uploaded again. */
function LetterDocument({ draft, options, busy, run, beforeChange, onChanged, onEditing }) {
  const [doc, setDoc] = useState(null);                  // { blocks, version } while editing
  const [typed, setTyped] = useState(false);
  const editor = useRef(null);
  const picker = useRef(null);
  const state = WORD_STATE[draft.word];
  const fields = useMemo(() => options.filter((o) => !o.key.startsWith("__")), [options]);
  useEffect(() => {
    if (!typed) return undefined;
    const warn = (e) => { e.preventDefault(); e.returnValue = ""; };
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [typed]);
  if (!state) return <p className="rounded-xl bg-gray-50 px-4 py-2.5 text-xs text-gray-600">A picture cannot be edited as a Word document. To change its wording, upload the letter as a PDF or Word file.</p>;

  const close = () => { setDoc(null); setTyped(false); onEditing(false); };
  const open = async () => {
    if (!(await beforeChange())) return;
    const res = await run("document", getOfferLetterDocument);
    if (res) { setDoc(res); onEditing(true); }
  };
  const save = async () => {
    const res = await run("document-save", () => saveOfferLetterDocument(editor.current?.blocks() || [], doc.version), "Saved. Preview your letter to check it.");
    if (res) { close(); onChanged(); }
  };
  const replace = async (file) => {
    if (!file || !(await beforeChange())) return;
    if (await run("document-replace", () => replaceOfferLetterWord(file), "Your edited Word file is used now. Preview your letter to check it.")) onChanged();
  };
  const restore = async () => {
    if (!window.confirm("Go back to the letter you first uploaded? Your edits and the details you chose are dropped.")) return;
    if (await run("document-restore", restoreOfferLetterUpload, "Your uploaded letter is back.")) onChanged();
  };
  const spin = (key, Icon) => (busy === key ? <Loader2 className="h-4 w-4 animate-spin" /> : <Icon className="h-4 w-4" />);
  return (
    <div className="space-y-3 rounded-2xl border border-gray-200 p-4" data-testid="offer-letter-document">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h3 className="flex flex-wrap items-center gap-2 text-sm font-bold text-gray-900">Edit your letter
            <span className="inline-flex items-center gap-1 rounded-full bg-blue-50 px-2 py-0.5 text-[11px] font-semibold text-blue-800"><FileType2 className="h-3.5 w-3.5" aria-hidden="true" />{state[0]}</span>
          </h3>
          <p className="text-xs text-gray-500">{state[1]}</p>
        </div>
        <div className="flex flex-wrap gap-2">
          {doc ? (
            <>
              <button type="button" disabled={Boolean(busy)} className={outline}
                onClick={() => { if (!typed || window.confirm("Leave without saving your edits?")) close(); }}><X className="h-4 w-4" />Cancel</button>
              <button type="button" onClick={save} disabled={Boolean(busy) || !typed}
                className="inline-flex items-center gap-1.5 rounded-xl bg-blue-600 px-3 py-2 text-sm font-semibold text-white hover:bg-blue-700 disabled:opacity-50">{spin("document-save", Save)}Save letter</button>
            </>
          ) : (
            <>
              <button type="button" onClick={open} disabled={Boolean(busy)}
                className="inline-flex items-center gap-1.5 rounded-xl bg-blue-600 px-3 py-2 text-sm font-semibold text-white hover:bg-blue-700 disabled:opacity-50">{spin("document", Pencil)}Edit letter</button>
              <button type="button" onClick={() => run("document-download", () => downloadOfferLetterWord(draft.filename))} disabled={Boolean(busy)} className={outline}>{spin("document-download", Download)}Download Word</button>
              <button type="button" onClick={() => picker.current?.click()} disabled={Boolean(busy)} className={outline}>{spin("document-replace", Upload)}Upload edited Word file</button>
              <input ref={picker} type="file" accept=".docx" className="hidden" aria-label="Edited Word file"
                onChange={(e) => { const chosen = e.target.files?.[0]; e.target.value = ""; replace(chosen); }} />
              {["edited", "replaced"].includes(draft.word) && (
                <button type="button" onClick={restore} disabled={Boolean(busy)} className={outline}>{spin("document-restore", RotateCcw)}Use the uploaded letter again</button>
              )}
            </>
          )}
        </div>
      </div>
      {doc && (
        <>
          <p className="text-xs text-gray-600">Click anywhere on the page and type. Words in [square brackets] and blue labels are filled in for each offer. Your fonts and letterhead show in the preview after you save.</p>
          <WordEditor ref={editor} blocks={doc.blocks} fields={fields} disabled={Boolean(busy)} onDirty={setTyped} onSave={() => typed && save()} />
        </>
      )}
    </div>
  );
}

export default function OfferLetterTemplateSettings() {
  const [state, setState] = useState({ loading: true, data: null, error: "" });
  const [mappings, setMappings] = useState([]);
  const [dirty, setDirty] = useState(false);
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const [notice, setNotice, clearNotice] = useFlash(5000);   // BUG-14: closes itself after 5 s, or with ×
  const [preview, setPreview] = useState(null);           // { which, html }
  const [extra, setExtra] = useState({ text: "", field: "" });
  const [editing, setEditing] = useState(false);          // the letter itself is open in the page editor
  const fileRef = useRef(null);

  const apply = (data) => {
    setState({ loading: false, data, error: "" });
    setMappings((data?.draft?.mappings || []).map((m) => ({ ...m })));
    setDirty(false);
  };
  useEffect(() => {
    getOfferLetterTemplate().then(apply).catch((e) => setState({ loading: false, data: null, error: e?.message || "Could not load the offer letter settings." }));
  }, []);

  const run = async (key, fn, done) => {
    setBusy(key); setError(""); setNotice("");
    try {
      const res = await fn();
      if (res && typeof res === "object" && "field_options" in res) apply(res);
      if (done) setNotice(done);
      return res;
    } catch (e) {
      setError(e?.message || "Something went wrong. Try again.");
      return null;
    } finally {
      setBusy("");
    }
  };

  const onFile = async (file) => {
    if (!file) return;
    setPreview(null);
    await run("upload", () => uploadOfferLetterSample(file), "Your letter was read. Check the details found in it below.");
    if (fileRef.current) fileRef.current.value = "";
  };
  const saveMappings = () => run("save", () => saveOfferLetterMappings(mappings));
  const showPreview = async (which) => {
    if (which === "draft" && dirty && !(await saveMappings())) return;
    const res = await run(`preview-${which}`, () => previewOfferLetterTemplate(which));
    if (res?.html) setPreview({ which, html: res.html });
  };
  const useLetter = async () => {
    if (dirty && !(await saveMappings())) return;
    const res = await run("activate", activateOfferLetterTemplate, "Your letter is now used for every new offer letter.");
    if (res) setPreview(null);
  };
  // a detail someone picked is theirs: later improvements to the suggestions never change it ("chosen")
  const setMapping = (i, patch) => { setMappings((ms) => ms.map((m, j) => (j === i ? { ...m, ...patch, chosen: true } : m))); setDirty(true); };
  const removeMapping = (i) => { setMappings((ms) => ms.filter((_m, j) => j !== i)); setDirty(true); };
  const addMapping = () => {
    if (!extra.text.trim() || !extra.field) return;
    setMappings((ms) => [...ms, { text: extra.text.trim(), field: extra.field, why: "Added by you." }]);
    setExtra({ text: "", field: "" });
    setDirty(true);
  };

  if (state.loading) {
    return <div className="flex items-center gap-2 rounded-2xl border border-gray-200 bg-white p-6 text-sm text-gray-500"><Loader2 className="h-4 w-4 animate-spin" />Loading your offer letter settings…</div>;
  }
  if (state.error) return <p role="alert" className="rounded-2xl border border-red-200 bg-red-50 p-4 text-sm text-red-700">{state.error}</p>;
  const { active, draft, can_edit: canEdit, field_options: options = [] } = state.data || {};
  const step = draft ? 1 : active ? 3 : 0;

  return (
    <>
    <OnboardingSetupNotice context="offer-letter" className="mb-4" />
    <section aria-labelledby="own-offer-letter" className="overflow-hidden rounded-2xl border border-gray-200/80 bg-white shadow-[0_2px_12px_rgba(10,17,40,0.04)]">
      <div className="relative overflow-hidden bg-gradient-to-r from-[var(--zhr-band-from)] via-[var(--zhr-band-via)] to-[var(--zhr-band-to)] px-5 py-5 text-white">
        <div aria-hidden="true" className="pointer-events-none absolute -right-10 -top-16 h-44 w-44 rounded-full bg-blue-500/20 blur-2xl" />
        <div className="relative flex flex-wrap items-start justify-between gap-4">
          <div className="flex items-start gap-3">
            <span className="grid h-11 w-11 shrink-0 place-items-center rounded-2xl bg-white/10 ring-1 ring-inset ring-white/15"><FileSignature className="h-5 w-5 text-blue-200" /></span>
            <div>
              <h2 id="own-offer-letter" className="text-lg font-bold">Your offer letter</h2>
              <p className="mt-0.5 max-w-2xl text-sm text-slate-300">Upload a sample offer letter. Its design and structure are used for every offer letter, with your company's name, logo, address and contacts and the candidate's and the offer's details filled in automatically.</p>
            </div>
          </div>
          <span className={`inline-flex items-center gap-1.5 rounded-full px-3 py-1 text-xs font-semibold ring-1 ring-inset ${active ? "bg-emerald-400/15 text-emerald-200 ring-emerald-300/30" : "bg-white/10 text-slate-200 ring-white/20"}`}>
            <span className={`h-1.5 w-1.5 rounded-full ${active ? "bg-emerald-400" : "bg-slate-400"}`} aria-hidden="true" />
            {active ? "Your letter is in use" : "No offer letter yet: upload yours"}
          </span>
        </div>
        <div className="relative mt-4 rounded-xl bg-white/5 px-3 py-2 ring-1 ring-inset ring-white/10"><Steps current={step} dark /></div>
      </div>

      <div className="space-y-5 p-5">
        {error && <p role="alert" className="flex items-center gap-2 rounded-xl border border-red-200 bg-red-50 px-4 py-2.5 text-sm text-red-700"><AlertTriangle className="h-4 w-4 shrink-0" />{error}</p>}
        {notice && (
          <div role="status" className="flex items-center gap-2 rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-2.5 text-sm text-emerald-800">
            <CheckCircle2 className="h-4 w-4 shrink-0" /><span className="flex-1">{notice}</span>
            <button type="button" onClick={clearNotice} aria-label="Dismiss message" className="-m-1 rounded p-1 text-emerald-600 hover:bg-emerald-100"><X className="h-4 w-4" /></button>
          </div>
        )}
        {!canEdit && <p className="text-sm text-gray-500">Only an organization admin or HR admin can change the offer letter.</p>}

        {active && (
          <div className="flex flex-col gap-4 rounded-2xl border border-emerald-200 bg-gradient-to-r from-emerald-50 to-white p-4 sm:flex-row sm:items-start sm:justify-between">
            <div className="min-w-0">
              <p className="text-xs font-semibold uppercase tracking-wide text-emerald-700">In use for every offer letter</p>
              <p className="mt-1 flex flex-wrap items-center gap-2 text-base font-bold text-gray-900"><span className="truncate">{active.name}</span><ModeTag mode={active.mode} /></p>
              <p className="text-xs text-gray-500">{active.filename} · used since {fmt(active.activated_at)}{active.activated_by_name ? ` by ${active.activated_by_name}` : ""}</p>
              <div className="mt-3 flex flex-wrap gap-1.5">
                {(active.fields || []).map((f) => <span key={f.key} className="rounded-full bg-white px-2.5 py-0.5 text-[11px] font-semibold text-emerald-800 ring-1 ring-inset ring-emerald-200">{f.label}</span>)}
              </div>
              {(active.company?.details || []).some((d) => d.missing) && (
                <p className="mt-2 flex items-center gap-1.5 text-xs text-amber-700">
                  <AlertTriangle className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
                  Your letter prints company details missing from your Company Profile.
                  <a href={active.company.profile_href} className="font-semibold text-blue-700 underline">Add them</a>
                </p>
              )}
            </div>
            <div className="flex shrink-0 flex-wrap gap-2">
              <button type="button" onClick={() => showPreview("active")} disabled={Boolean(busy)} className="inline-flex items-center gap-1.5 rounded-xl border border-gray-200 bg-white px-3 py-2 text-sm font-semibold text-gray-700 hover:bg-gray-50 disabled:opacity-50">
                {busy === "preview-active" ? <Loader2 className="h-4 w-4 animate-spin" /> : <Eye className="h-4 w-4" />}Preview
              </button>
              {canEdit && !draft && (
                <button type="button" onClick={() => run("edit", editOfferLetterTemplate)} disabled={Boolean(busy)} className="inline-flex items-center gap-1.5 rounded-xl border border-gray-200 bg-white px-3 py-2 text-sm font-semibold text-gray-700 hover:bg-gray-50 disabled:opacity-50">
                  <Pencil className="h-4 w-4" />Edit letter
                </button>
              )}
              {canEdit && (
                <button type="button" disabled={Boolean(busy)}
                  onClick={() => { if (window.confirm("Stop using your letter? No new offer letter can be made until you upload a letter again. Letters already sent are not changed.")) run("stop", stopOfferLetterTemplate, "Your letter is no longer used. Upload a letter to make offer letters again."); }}
                  className="inline-flex items-center gap-1.5 rounded-xl border border-red-200 bg-white px-3 py-2 text-sm font-semibold text-red-600 hover:bg-red-50 disabled:opacity-50">
                  <RotateCcw className="h-4 w-4" />Stop using
                </button>
              )}
            </div>
          </div>
        )}

        {active && !draft && (
          <LetterSpots spots={active.spots} canEdit={canEdit} busy={busy === "spots"}
            onSave={(spots) => run("spots", () => saveOfferLetterSpots(spots), "Saved. Letters not sent yet are made again with these words.")} />
        )}

        {canEdit && !draft && (
          <label className="group flex cursor-pointer flex-col items-center justify-center gap-2 rounded-2xl border-2 border-dashed border-blue-200 bg-blue-50/40 px-6 py-8 text-center transition hover:border-blue-300 hover:bg-blue-50">
            {busy === "upload" ? <Loader2 className="h-8 w-8 animate-spin text-blue-500" /> : <span className="grid h-12 w-12 place-items-center rounded-2xl bg-white text-blue-600 shadow-sm ring-1 ring-blue-100"><FileUp className="h-6 w-6" /></span>}
            <span className="text-sm font-bold text-gray-900">{busy === "upload" ? "Reading your letter…" : active ? "Upload a different letter" : "Upload your offer letter"}</span>
            <span className="max-w-md text-xs text-gray-500">Only the letter's design and structure are used (layout, colours, fonts, wording). Its company's name, logo, address and contacts are replaced by yours from your Company Profile, and the person's details by each candidate's. A PDF keeps the design best; a Word (.docx) file or a clear photo or screenshot (PNG, JPG) works too. Any company's letter is fine, even one already sent to someone.</span>
            <input ref={fileRef} type="file" accept=".docx,.pdf,.png,.jpg,.jpeg,.webp" className="sr-only" aria-label="Offer letter file" disabled={Boolean(busy)}
              onChange={(e) => onFile(e.target.files?.[0])} />
          </label>
        )}

        {draft && (
          <div className="space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div>
                <p className="flex flex-wrap items-center gap-2 text-sm font-bold text-gray-900">{draft.name}<ModeTag mode={draft.mode} /></p>
                <p className="text-xs text-gray-500">{draft.filename} · uploaded {fmt(draft.uploaded_at)}{draft.uploaded_by_name ? ` by ${draft.uploaded_by_name}` : ""}</p>
              </div>
              {canEdit && (
                <button type="button" onClick={() => run("discard", discardOfferLetterDraft)} disabled={Boolean(busy) || editing} className="inline-flex items-center gap-1.5 rounded-xl px-3 py-1.5 text-xs font-semibold text-gray-500 hover:bg-gray-100 hover:text-red-600 disabled:opacity-50">
                  <X className="h-3.5 w-3.5" />Discard
                </button>
              )}
            </div>
            {(draft.warnings || []).length > 0 && (
              <ul className="space-y-1 rounded-xl border border-amber-200 bg-amber-50 px-4 py-2.5 text-xs text-amber-800">
                {draft.warnings.map((w) => <li key={w} className="flex gap-2"><AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" />{w}</li>)}
              </ul>
            )}

            {canEdit && (
              <LetterDocument draft={draft} options={options} busy={busy} run={run} onEditing={setEditing}
                beforeChange={async () => !dirty || Boolean(await saveMappings())} onChanged={() => setPreview(null)} />
            )}

            <CompanySwap company={draft.company} />

            <div className="overflow-hidden rounded-2xl border border-gray-200">
              <div className="flex items-center gap-2 border-b border-gray-100 bg-gradient-to-r from-slate-50 to-white px-4 py-3">
                <Sparkles className="h-4 w-4 text-blue-600" aria-hidden="true" />
                <div>
                  <h3 className="text-sm font-bold text-gray-900">Details found in your letter</h3>
                  <p className="text-xs text-gray-500">Each one is replaced by the chosen detail of the offer. Choose “Keep as written” for text every letter should keep.</p>
                </div>
              </div>
              {mappings.length === 0 ? (
                <p className="px-4 py-6 text-center text-sm text-gray-500">No details were found. Add the text to replace below.</p>
              ) : (
                <ul className="divide-y divide-gray-100">
                  {mappings.map((m, i) => (
                    <li key={m.id || `${m.text}-${i}`} className="grid gap-2 px-4 py-3 sm:grid-cols-[1fr_minmax(200px,260px)_auto] sm:items-center">
                      <div className="min-w-0">
                        <p className={`break-words text-sm ${m.field === REMOVE ? "text-gray-400 line-through" : "font-medium text-gray-900"}`}>“{m.text}”</p>
                        {m.why && <p className="text-[11px] text-gray-400">{m.why}</p>}
                      </div>
                      <FieldSelect label={`Fill “${m.text}” with`} value={m.field || ""} options={options} onChange={(field) => setMapping(i, { field })} />
                      <button type="button" onClick={() => removeMapping(i)} aria-label={`Keep “${m.text}” as written`} title="Keep as written"
                        className="justify-self-end rounded-lg p-1.5 text-gray-400 hover:bg-gray-100 hover:text-red-500"><Trash2 className="h-4 w-4" /></button>
                    </li>
                  ))}
                </ul>
              )}
              {canEdit && (
                <div className="grid gap-2 border-t border-dashed border-gray-200 bg-gray-50/60 px-4 py-3 sm:grid-cols-[1fr_minmax(200px,260px)_auto] sm:items-center">
                  <input aria-label="Text in your letter to replace" placeholder="Other text to replace, e.g. 6 months" value={extra.text}
                    onChange={(e) => setExtra((x) => ({ ...x, text: e.target.value }))} className={input} />
                  <FieldSelect label="Fill it with" value={extra.field} options={options} onChange={(field) => setExtra((x) => ({ ...x, field }))} />
                  <button type="button" onClick={addMapping} disabled={!extra.text.trim() || !extra.field}
                    className="inline-flex items-center justify-center gap-1 rounded-xl bg-white px-3 py-2 text-sm font-semibold text-blue-700 ring-1 ring-inset ring-blue-200 hover:bg-blue-50 disabled:opacity-40">
                    <Plus className="h-4 w-4" />Add
                  </button>
                </div>
              )}
            </div>

            {canEdit && (
              <div className="flex flex-wrap items-center justify-end gap-2">
                {dirty && <span className="mr-auto text-xs text-amber-700">Changes not saved yet</span>}
                {editing && <span className="mr-auto text-xs text-amber-700">Save or cancel your edits of the letter first.</span>}
                <button type="button" onClick={() => showPreview("draft")} disabled={Boolean(busy) || editing}
                  className="inline-flex items-center gap-1.5 rounded-xl border border-gray-200 bg-white px-4 py-2 text-sm font-semibold text-gray-700 hover:bg-gray-50 disabled:opacity-50">
                  {busy === "preview-draft" || busy === "save" ? <Loader2 className="h-4 w-4 animate-spin" /> : <Eye className="h-4 w-4" />}Preview
                </button>
                <button type="button" onClick={useLetter} disabled={Boolean(busy) || editing}
                  className="inline-flex items-center gap-1.5 rounded-xl bg-gradient-to-r from-blue-600 to-indigo-600 px-4 py-2 text-sm font-semibold text-white shadow-sm hover:from-blue-700 hover:to-indigo-700 disabled:opacity-50">
                  {busy === "activate" ? <Loader2 className="h-4 w-4 animate-spin" /> : <Upload className="h-4 w-4" />}Use this letter
                </button>
              </div>
            )}
          </div>
        )}

        {preview && (
          <div className="overflow-hidden rounded-2xl border border-gray-200">
            <div className="flex items-center justify-between border-b border-gray-100 bg-gray-50 px-4 py-2.5">
              <p className="text-sm font-semibold text-gray-800">{preview.which === "draft" ? "Preview of your letter" : "The letter in use"} <span className="font-normal text-gray-500">· shown with an example candidate; each offer fills in its own details</span></p>
              <button type="button" onClick={() => setPreview(null)} aria-label="Close preview" className="rounded-lg p-1 text-gray-400 hover:bg-gray-200"><X className="h-4 w-4" /></button>
            </div>
            <SandboxedHtmlPreview html={preview.html} title="Offer letter preview" height={720} className="rounded-none border-0" />
          </div>
        )}
      </div>
    </section>
    </>
  );
}
