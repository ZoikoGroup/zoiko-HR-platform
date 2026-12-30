/*
 * Recruitment › Settings › "Offer letter". The organisation uploads its own offer letter (PDF, Word or a picture): its design
 * and wording are kept, the details of the person and the company in it are found, and each is filled in from the offer, the
 * candidate and the Company Profile. HR sees the filled-in letter straight away, edits it on the page like the onboarding
 * documents (details are blue labels), and uses it. There is no default letter: until one is in use, no offer letter can be
 * made. Letters already sent never change.
 */
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  AlertTriangle, CheckCircle2, ChevronRight, Download, Eye, EyeOff, FileText, FileUp, Loader2, Pencil, Plus, RotateCcw, Save, Upload, X,
} from "lucide-react";
import SandboxedHtmlPreview from "../../../components/documents/SandboxedHtmlPreview";
import useFlash from "../../../hooks/useFlash";
import WordEditor from "../onboarding/docs-setup/WordEditor";
import {
  activateOfferLetterTemplate, discardOfferLetterDraft, downloadOfferLetterWord, editOfferLetterTemplate, getOfferLetterDocument,
  getOfferLetterTemplate, previewOfferLetterTemplate, replaceOfferLetterWord, restoreOfferLetterUpload, saveOfferLetterDocument, saveOfferLetterMappings, saveOfferLetterSpots, stopOfferLetterTemplate, uploadOfferLetterSample,
} from "../../../service/offerLetterTemplateService";

const ACCEPT = ".docx,.pdf,.png,.jpg,.jpeg,.webp";
const select = "w-full rounded-lg border border-gray-300 bg-white px-3 py-2 text-sm text-gray-900 focus:border-blue-500 focus:outline-none focus:ring-2 focus:ring-blue-100 disabled:bg-gray-50";
const input = select;
const outline = "inline-flex items-center gap-1.5 rounded-lg border border-gray-300 bg-white px-3 py-2 text-sm font-medium text-gray-800 hover:bg-gray-50 focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-300 disabled:opacity-50";
const primary = "inline-flex items-center gap-1.5 rounded-lg bg-blue-600 px-4 py-2 text-sm font-semibold text-white hover:bg-blue-700 focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-300 disabled:opacity-50";
const quiet = "inline-flex items-center gap-1.5 rounded-lg px-2.5 py-2 text-sm font-medium text-gray-600 hover:bg-gray-100 focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-300 disabled:opacity-50";
const day = (iso) => {
  if (!iso) return "";
  const d = new Date(iso.endsWith("Z") ? iso : `${iso}Z`);
  return Number.isNaN(d.getTime()) ? iso : d.toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" });
};

function FieldSelect({ value, onChange, options, label, disabled, none = "Keep as written" }) {
  const groups = useMemo(() => {
    const out = {};
    for (const o of options) (out[o.group] ||= []).push(o);
    return out;
  }, [options]);
  return (
    <select aria-label={label} value={value} disabled={disabled} onChange={(e) => onChange(e.target.value)} className={select}>
      <option value="">{none}</option>
      {Object.entries(groups).map(([g, opts]) => (
        <optgroup key={g} label={g}>
          {opts.map((o) => <option key={o.key} value={o.key}>{o.label}</option>)}
        </optgroup>
      ))}
    </select>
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
    <details className="group rounded-xl border border-gray-200" data-testid="offer-letter-spots">
      <summary className="flex cursor-pointer list-none items-center gap-2 px-4 py-3 text-sm focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-300">
        <ChevronRight className="h-4 w-4 shrink-0 text-gray-400 transition group-open:rotate-90" aria-hidden="true" />
        <span className="font-semibold text-gray-900">Typed on each offer</span>
        <span className="rounded-full bg-gray-100 px-2 py-0.5 text-xs text-gray-700">{spots.length}</span>
        <span className="hidden text-gray-500 sm:inline">Or use the same words in every letter</span>
      </summary>
      <ul className="divide-y divide-gray-100 border-t border-gray-100">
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
        <div className="flex items-center justify-end gap-2 border-t border-gray-100 px-4 py-2.5">
          {incomplete && <span className="mr-auto text-xs text-amber-700">Type the words for every spot set to “the same words”.</span>}
          <button type="button" disabled={busy || !changed.length || incomplete}
            onClick={() => onSave(Object.fromEntries(changed.map((sp) => [sp.key, rows[sp.key].mode === "text" ? `text:${rows[sp.key].text.trim()}` : ""])))}
            className={primary}>
            {busy ? <Loader2 className="h-4 w-4 animate-spin" /> : <CheckCircle2 className="h-4 w-4" />}Save spots
          </button>
        </div>
      )}
    </details>
  );
}

/** What the letter still needs from the Company Profile (a missing detail would leave a gap in every letter). */
export function CompanyNotice({ company }) {
  const missing = (company?.details || []).filter((d) => d.missing);
  const noLogo = company?.logos_found > 0 && !company.has_logo;
  if (!missing.length && !noLogo) return null;
  const names = [...new Set([...(noLogo ? ["logo"] : []), ...missing.map((d) => d.label.toLowerCase())])];
  return (
    <p className="flex flex-wrap items-center gap-x-1.5 gap-y-1 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-sm text-amber-900">
      <AlertTriangle className="h-4 w-4 shrink-0" aria-hidden="true" />
      Missing from your Company Profile: {names.join(", ")}.
      <a href={company.profile_href} className="font-semibold text-blue-700 underline">Add {names.length > 1 ? "them" : "it"}</a>
    </p>
  );
}

const PICTURE = "A picture cannot be edited. To change its wording, upload the letter as a PDF or Word file.";
const SPOT = /^(\[.*\]|\{\{.*\}\}|«.*»|<<.*>>)$/;           // a fill-in spot of the letter itself
const spinner = (on, Icon) => (on ? <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" /> : <Icon className="h-4 w-4" aria-hidden="true" />);

/** The details found in the letter and what fills each one, the candidate's and offer's first, then the company's own. */
function Details({ mappings, options, company, canEdit, onSet, onAdd }) {
  const [extra, setExtra] = useState({ text: "", field: "" });
  const own = (m) => (m.field || "").startsWith("employer.");
  const shows = (m) => (company?.details || []).find((d) => d.field === m.field && d.sample === m.text);
  const groups = [["Candidate and offer", mappings.filter((m) => !own(m))], ["Your company", mappings.filter(own)]].filter(([, list]) => list.length);
  const add = () => { onAdd({ text: extra.text.trim(), field: extra.field, why: "Added by you." }); setExtra({ text: "", field: "" }); };
  return (
    <div className="space-y-5">
      {!groups.length && <p className="py-4 text-center text-sm text-gray-500">No details were found. Add the text to replace below.</p>}
      {groups.map(([title, list]) => (
        <section key={title} aria-label={title}>
          <div className="hidden gap-4 border-b border-gray-200 pb-2 text-xs font-semibold text-gray-500 sm:grid sm:grid-cols-[1fr_260px]"><h3>{title}: in your letter</h3><span>Filled in with</span></div>
          <h3 className="text-sm font-semibold text-gray-900 sm:hidden">{title}</h3>
          <ul className="divide-y divide-gray-100">
            {list.map((m) => {
              const i = mappings.indexOf(m);
              const row = shows(m);
              return (
                <li key={m.id || `${m.text}-${i}`} className="grid gap-2 py-2.5 sm:grid-cols-[1fr_260px] sm:items-center sm:gap-4">
                  <div className="min-w-0 text-sm" title={m.why || undefined}>
                    <p className="break-words text-gray-900">“{m.text}”</p>
                    {row && <p className={`break-words text-xs ${row.missing ? "text-amber-700" : "text-gray-500"}`}>{row.missing ? "Not in your Company Profile" : `Shows ${row.value}`}</p>}
                  </div>
                  <FieldSelect label={`Fill “${m.text}” with`} value={m.field || ""} options={options} disabled={!canEdit} onChange={(field) => onSet(i, { field })}
                    none={SPOT.test(m.text) ? "Read from its place, or typed on each offer" : undefined} />
                </li>
              );
            })}
          </ul>
        </section>
      ))}
      {canEdit && (
        <div className="grid gap-2 border-t border-gray-200 pt-4 sm:grid-cols-[1fr_260px_auto] sm:items-center">
          <input aria-label="Text in your letter to replace" placeholder="Other text to replace, for example 6 months" value={extra.text}
            onChange={(e) => setExtra((x) => ({ ...x, text: e.target.value }))} className={input} />
          <FieldSelect none="Choose a detail" label="Fill it with" value={extra.field} options={options} onChange={(field) => setExtra((x) => ({ ...x, field }))} />
          <button type="button" onClick={add} disabled={!extra.text.trim() || !extra.field} className={outline}><Plus className="h-4 w-4" aria-hidden="true" />Add</button>
        </div>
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
  const [notice, setNotice, clearNotice] = useFlash(5000);
  const [tab, setTab] = useState("preview");
  const [preview, setPreview] = useState(null);           // { which, html } or { which, error }
  const [doc, setDoc] = useState(null);                   // { blocks, version } while the letter is open in the editor
  const [typed, setTyped] = useState(false);
  const [untouched, setUntouched] = useState(false);      // this draft is only the letter in use, opened and not changed yet
  const editor = useRef(null);
  const picker = useRef(null);
  const turn = useRef(0);                                 // only the newest preview is shown

  const showPreview = useCallback(async (which) => {
    const mine = (turn.current += 1);
    setPreview({ which, loading: true });
    try {
      const res = await previewOfferLetterTemplate(which);
      if (mine === turn.current) setPreview({ which, html: res?.html });
    } catch (e) {
      if (mine === turn.current) setPreview({ which, error: e?.message || "The preview could not be made. Try again." });
    }
  }, []);
  const hidePreview = () => { turn.current += 1; setPreview(null); };
  const apply = useCallback((data) => {
    setState({ loading: false, data, error: "" });
    setMappings((data?.draft?.mappings || []).map((m) => ({ ...m })));
    setDirty(false);
  }, []);
  useEffect(() => {
    getOfferLetterTemplate().then((data) => { apply(data); if (data?.draft) showPreview("draft"); })
      .catch((e) => setState({ loading: false, data: null, error: e?.message || "Could not load the offer letter settings." }));
  }, [apply, showPreview]);
  useEffect(() => {
    if (!typed) return undefined;
    const warn = (e) => { e.preventDefault(); e.returnValue = ""; };
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [typed]);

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
  /** An action that changes the draft, then its new preview. */
  const change = async (key, fn, done) => {
    const res = await run(key, fn, done);
    if (res) { setUntouched(false); setTab("preview"); showPreview("draft"); }
    return res;
  };
  const saveDetails = () => run("save", () => saveOfferLetterMappings(mappings));
  const settled = async () => !dirty || Boolean(await saveDetails());

  const upload = (file) => file && change("upload", () => uploadOfferLetterSample(file), "Your letter is ready to check. The preview shows it with an example candidate.");
  const openTab = async (id) => {
    if (id === tab) return;
    if (id === "preview" && dirty) { if (!(await saveDetails())) return; showPreview("draft"); }
    setTab(id);
  };
  const openEditor = async (fromActive) => {
    if (fromActive) {
      hidePreview();
      if (!(await run("document", editOfferLetterTemplate))) return;
      setUntouched(true);
    } else if (!(await settled())) return;
    const res = await run("document", getOfferLetterDocument);
    if (res) { setDoc(res); setTyped(false); } else if (fromActive) showPreview("draft");
  };
  const closeEditor = async () => {
    if (typed && !window.confirm("Leave without saving your edits?")) return;
    setDoc(null); setTyped(false);
    if (untouched) { setUntouched(false); hidePreview(); await run("discard", discardOfferLetterDraft); } else if (!preview) showPreview("draft");
  };
  const saveEditor = async () => {
    const res = await change("document-save", () => saveOfferLetterDocument(editor.current?.blocks() || [], doc.version), "Saved. The preview shows your changes.");
    if (res) { setDoc(null); setTyped(false); }
  };
  const replace = async (file) => { if (file && (await settled())) change("document-replace", () => replaceOfferLetterWord(file), "Your edited Word file is used now."); };
  const restore = () => {
    if (window.confirm("Go back to the letter you first uploaded? Your edits and the details you chose are dropped.")) change("document-restore", restoreOfferLetterUpload, "Your uploaded letter is back.");
  };
  const discard = async () => {
    if (!window.confirm(state.data?.active ? "Discard this draft? The letter in use stays as it is." : "Discard this letter?")) return;
    if (await run("discard", discardOfferLetterDraft)) hidePreview();
  };
  const useLetter = async () => {
    if (!(await settled())) return;
    if (await run("activate", activateOfferLetterTemplate, "Your letter is now used for every new offer letter.")) hidePreview();
  };
  const stop = async () => {
    if (!window.confirm("Stop using this letter? No offer letter can be made until you upload one again. Letters already sent are not changed.")) return;
    if (await run("stop", stopOfferLetterTemplate, "The letter is no longer used.")) hidePreview();
  };
  // a detail someone picked is theirs: later improvements to the suggestions never change it ("chosen")
  const setMapping = (i, patch) => { setMappings((ms) => ms.map((m, j) => (j === i ? { ...m, ...patch, chosen: true } : m))); setDirty(true); setUntouched(false); };
  const addMapping = (m) => { setMappings((ms) => [...ms, m]); setDirty(true); setUntouched(false); };

  if (state.loading) {
    return <div role="status" className="flex items-center gap-2 rounded-xl border border-gray-200 bg-white p-6 text-sm text-gray-500"><Loader2 className="h-4 w-4 animate-spin" />Loading your offer letter…</div>;
  }
  if (state.error) return <p role="alert" className="rounded-xl border border-red-200 bg-red-50 p-4 text-sm text-red-700">{state.error}</p>;
  const { active, draft, can_edit: canEdit, field_options: options = [] } = state.data || {};
  const current = draft || active;
  const editable = draft && draft.word !== "none";
  const working = Boolean(busy);
  const fields = options.filter((o) => !o.key.startsWith("__"));

  const page = (which) => preview?.which === which && (
    preview.loading ? <div role="status" className="grid h-96 place-items-center rounded-lg border border-gray-200 bg-gray-50 text-sm text-gray-500"><span className="flex items-center gap-2"><Loader2 className="h-4 w-4 animate-spin" />Making the preview…</span></div>
      : preview.error ? <p role="alert" className="rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-700">{preview.error} <button type="button" onClick={() => showPreview(which)} className="font-semibold underline">Try again</button></p>
        : <SandboxedHtmlPreview html={preview.html} title="Offer letter preview" height={760} className="rounded-lg" />
  );

  return (
    <section aria-labelledby="own-offer-letter" className="rounded-xl border border-gray-200 bg-white">
      <header className="flex flex-wrap items-start justify-between gap-3 border-b border-gray-200 px-5 py-4">
        <div>
          <h2 id="own-offer-letter" className="scroll-mt-24 text-base font-semibold text-gray-900">Offer letter</h2>
          <p className="mt-0.5 text-sm text-gray-600">Every offer is made from this letter, with the candidate, offer and company details filled in.</p>
        </div>
        <span className={`inline-flex items-center rounded-full px-2.5 py-1 text-xs font-semibold ${active ? "bg-emerald-50 text-emerald-800" : "bg-amber-50 text-amber-900"}`}>
          {active && draft ? "In use, draft open" : active ? "In use" : draft ? "Not in use yet" : "Not set up"}
        </span>
      </header>

      <div className="space-y-4 p-5">
        {error && <p role="alert" className="flex items-center gap-2 rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-700"><AlertTriangle className="h-4 w-4 shrink-0" aria-hidden="true" />{error}</p>}
        {notice && (
          <div role="status" className="flex items-center gap-2 rounded-lg border border-emerald-200 bg-emerald-50 px-3 py-2 text-sm text-emerald-800">
            <CheckCircle2 className="h-4 w-4 shrink-0" aria-hidden="true" /><span className="flex-1">{notice}</span>
            <button type="button" onClick={clearNotice} aria-label="Dismiss message" className="-m-1 rounded p-1 hover:bg-emerald-100"><X className="h-4 w-4" /></button>
          </div>
        )}
        {!canEdit && <p className="text-sm text-gray-600">Only an organization admin or HR admin can change the offer letter.</p>}

        {!current && canEdit && (
          <label className="flex cursor-pointer flex-col items-center gap-2 rounded-lg border-2 border-dashed border-gray-300 px-6 py-10 text-center hover:border-blue-400 hover:bg-blue-50/40 focus-within:border-blue-500">
            {busy === "upload" ? <Loader2 className="h-7 w-7 animate-spin text-blue-600" aria-hidden="true" /> : <FileUp className="h-7 w-7 text-blue-600" aria-hidden="true" />}
            <span className="text-sm font-semibold text-gray-900">{busy === "upload" ? "Reading your letter…" : "Upload your offer letter"}</span>
            <span className="text-sm text-gray-600">Word or PDF. A clear picture (PNG, JPG) works too. Up to 10 MB.</span>
            <input type="file" accept={ACCEPT} className="sr-only" aria-label="Offer letter file" disabled={working}
              onChange={(e) => { const chosen = e.target.files?.[0]; e.target.value = ""; upload(chosen); }} />
          </label>
        )}

        {current && (
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="flex min-w-0 items-center gap-3">
              <FileText className="h-8 w-8 shrink-0 text-blue-600" aria-hidden="true" />
              <div className="min-w-0">
                <p className="truncate text-sm font-semibold text-gray-900" title={current.filename}>{current.name}</p>
                <p className="text-xs text-gray-600">
                  {draft ? `${active ? "Draft, not used until you choose “Use this letter”" : "Uploaded"}${active ? "" : ` ${day(draft.uploaded_at)}${draft.uploaded_by_name ? ` by ${draft.uploaded_by_name}` : ""}`}`
                    : `Used since ${day(active.activated_at)}${active.activated_by_name ? `, set by ${active.activated_by_name}` : ""}`}
                </p>
              </div>
            </div>
            {!draft && (
              <div className="flex flex-wrap gap-2">
                <button type="button" onClick={() => (preview ? hidePreview() : showPreview("active"))} disabled={working} className={outline}>{preview ? <EyeOff className="h-4 w-4" aria-hidden="true" /> : <Eye className="h-4 w-4" aria-hidden="true" />}{preview ? "Hide preview" : "Preview"}</button>
                {canEdit && (
                  <>
                    <button type="button" onClick={() => openEditor(true)} disabled={working} className={outline}>{spinner(busy === "document", Pencil)}Edit letter</button>
                    <label className={`${outline} cursor-pointer focus-within:ring-2 focus-within:ring-blue-300 ${working ? "pointer-events-none opacity-50" : ""}`}>
                      {spinner(busy === "upload", Upload)}{busy === "upload" ? "Reading your letter…" : "Replace letter"}
                      <input type="file" accept={ACCEPT} className="sr-only" aria-label="Offer letter file" disabled={working}
                        onChange={(e) => { const chosen = e.target.files?.[0]; e.target.value = ""; upload(chosen); }} />
                    </label>
                    <button type="button" onClick={stop} disabled={working} className={`${quiet} hover:text-red-700`}>Stop using</button>
                  </>
                )}
              </div>
            )}
            {draft && canEdit && !doc && (
              <div className="flex flex-wrap gap-2">
                <button type="button" onClick={discard} disabled={working} className={`${quiet} hover:text-red-700`}>Discard</button>
                <button type="button" onClick={useLetter} disabled={working} className={primary}>{spinner(busy === "activate", CheckCircle2)}Use this letter</button>
              </div>
            )}
          </div>
        )}

        {current && !doc && <CompanyNotice company={current.company} />}
        {draft && !doc && (draft.warnings || []).filter((w) => !/^(Only your sample|Your PDF was converted)/.test(w)).map((w) => (
          <p key={w} className="flex gap-2 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-sm text-amber-900"><AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />{w}</p>
        ))}

        {active && !draft && page("active")}
        {active && !draft && (
          <LetterSpots spots={active.spots} canEdit={canEdit} busy={busy === "spots"}
            onSave={(spots) => run("spots", () => saveOfferLetterSpots(spots), "Saved. Letters not sent yet are made again with these words.")} />
        )}

        {draft && doc && (
          <div className="space-y-3" data-testid="offer-letter-document">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <p className="max-w-xl text-sm text-gray-600">Click on the page and type. Blue labels are filled in for each offer. Your fonts and letterhead show in the preview after you save.</p>
              <div className="flex gap-2">
                <button type="button" onClick={closeEditor} disabled={working} className={outline}>Cancel</button>
                <button type="button" onClick={saveEditor} disabled={working || !typed} className={primary}>{spinner(busy === "document-save", Save)}Save letter</button>
              </div>
            </div>
            <WordEditor ref={editor} blocks={doc.blocks} fields={fields} fieldHint="Filled in for each offer" disabled={working} onDirty={setTyped} onSave={() => typed && saveEditor()} />
          </div>
        )}

        {draft && !doc && (
          <>
            {canEdit && (
              <div className="flex flex-wrap items-center gap-2">
                {editable ? (
                  <>
                    <button type="button" onClick={() => openEditor(false)} disabled={working} className={outline}>{spinner(busy === "document", Pencil)}Edit letter</button>
                    <button type="button" onClick={() => run("document-download", () => downloadOfferLetterWord(draft.filename))} disabled={working} className={outline}>{spinner(busy === "document-download", Download)}Download Word</button>
                    <button type="button" onClick={() => picker.current?.click()} disabled={working} className={outline}>{spinner(busy === "document-replace", Upload)}Upload edited Word file</button>
                    <input ref={picker} type="file" accept=".docx" className="hidden" aria-label="Edited Word file"
                      onChange={(e) => { const chosen = e.target.files?.[0]; e.target.value = ""; replace(chosen); }} />
                    {["edited", "replaced"].includes(draft.word) && (
                      <button type="button" onClick={restore} disabled={working} className={quiet}>{spinner(busy === "document-restore", RotateCcw)}Undo all edits</button>
                    )}
                  </>
                ) : <p className="text-sm text-gray-600">{PICTURE}</p>}
              </div>
            )}
            <div role="tablist" aria-label="Your letter" className="flex gap-1 border-b border-gray-200">
              {[["preview", "Preview"], ["details", "Details filled in"]].map(([id, label]) => (
                <button key={id} id={`ol-tab-${id}`} type="button" role="tab" aria-selected={tab === id} aria-controls="ol-panel" onClick={() => openTab(id)} disabled={working}
                  className={`-mb-px inline-flex items-center gap-2 border-b-2 px-3 py-2 text-sm font-medium focus:outline-none focus-visible:bg-blue-50 ${tab === id ? "border-blue-600 text-blue-700" : "border-transparent text-gray-600 hover:text-gray-900"}`}>
                  {label}{id === "details" && <span className="rounded-full bg-gray-100 px-2 py-0.5 text-xs text-gray-700">{mappings.length}</span>}
                </button>
              ))}
            </div>
            <div role="tabpanel" id="ol-panel" aria-labelledby={`ol-tab-${tab}`}>
              {tab === "preview" ? (
                <div className="space-y-2">
                  <p className="text-xs text-gray-600">Shown with an example candidate.</p>
                  {page("draft")}
                </div>
              ) : (
                <div className="space-y-4">
                  <Details mappings={mappings} options={options} company={draft.company} canEdit={canEdit} onSet={setMapping} onAdd={addMapping} />
                  {canEdit && dirty && (
                    <div className="flex items-center justify-end gap-3">
                      <span className="text-sm text-amber-800">Changes not saved yet</span>
                      <button type="button" onClick={() => change("save", () => saveOfferLetterMappings(mappings), "Saved. The preview shows your changes.")} disabled={working} className={primary}>{spinner(busy === "save", Save)}Save and preview</button>
                    </div>
                  )}
                </div>
              )}
            </div>
          </>
        )}
      </div>
    </section>
  );
}
