// Offer documents window: this offer's letter typed on as a page, and the card with its signature. Both change this offer's
// letter only; the company's letter is set up in Recruitment Settings.
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Download, ImagePlus, Loader2, Pencil, PenLine, RotateCcw, Save, Upload } from "lucide-react";
import WordEditor from "../onboarding/docs-setup/WordEditor";
import * as recDocs from "../../../service/recruitmentDocumentsService";
import { formatDate } from "../../../utils/dateTime";
import { signatureFile } from "../../../utils/signatureImage";

const outline = "inline-flex items-center justify-center gap-2 rounded-lg border border-gray-200 bg-white px-3 py-2 text-sm font-medium text-gray-700 hover:bg-gray-50 disabled:cursor-not-allowed disabled:opacity-50";
const primary = "inline-flex items-center justify-center gap-2 rounded-lg bg-blue-600 px-3 py-2 text-sm font-medium text-white hover:bg-blue-700 disabled:cursor-not-allowed disabled:opacity-50";
const input = "mt-1 w-full rounded-lg border border-gray-300 px-3 py-2 text-sm focus:border-blue-500 focus:outline-none focus:ring-2 focus:ring-blue-100";
const icon = (busy, Icon) => (busy ? <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" /> : <Icon className="h-4 w-4" aria-hidden="true" />);

/** The letter as a page to type on. onDone(result) after it was saved; onClose() when nothing changed. */
export function OfferLetterPage({ offerId, approved, onDone, onClose, onDirty }) {
  const editor = useRef(null);
  const pick = useRef(null);
  const [doc, setDoc] = useState(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState("load");
  const [typed, setTyped] = useState(false);

  useEffect(() => {
    let live = true;
    recDocs.getOfferLetterEdit(offerId)
      .then((d) => live && setDoc(d))
      .catch((e) => live && setError(e?.message || "The letter could not be opened for editing."))
      .finally(() => live && setBusy(""));
    return () => { live = false; };
  }, [offerId]);
  const dirty = useCallback((v) => { setTyped(v); onDirty?.(v); }, [onDirty]);
  // each linked detail shows what it says on this offer; an empty one shows its name in brackets, as the letter does
  const fields = useMemo(() => (doc?.fields || []).map((f) => ({ key: f.key, label: f.label })), [doc]);
  const shown = useMemo(() => {
    const names = Object.fromEntries((doc?.fields || []).map((f) => [f.key, f.label]));
    return Object.fromEntries(Object.entries({ ...names, ...(doc?.values || {}) }).map(([k, v]) => [k, (doc?.values?.[k] || "").trim() || `[${names[k] || v || k}]`]));
  }, [doc]);

  const run = async (name, action) => {
    setBusy(name);
    setError("");
    try {
      const res = await action();
      onDirty?.(false);
      await onDone(res, name);
    } catch (e) {
      setError(e?.message || "The letter could not be saved. Try again.");
      setBusy("");
    }
  };
  const save = () => typed && !busy && run("save", () => recDocs.saveOfferLetterEdit(offerId, editor.current?.blocks() || [], doc.version));
  const upload = (file) => file && run("word", () => recDocs.uploadOfferLetterEditWord(offerId, file));
  const reset = () => window.confirm("Go back to your company's letter? The changes made to this offer's letter are dropped.")
    && run("reset", () => recDocs.resetOfferLetterEdit(offerId));
  const download = async () => {
    setBusy("download");
    setError("");
    try {
      const { blob } = await recDocs.downloadOfferLetterEditWord(offerId);
      const url = URL.createObjectURL(blob);
      const a = Object.assign(document.createElement("a"), { href: url, download: "Offer letter.docx" });
      document.body.appendChild(a);
      a.click();
      a.remove();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
    } catch (e) {
      setError(e?.message || "The Word file could not be made. Try again.");
    } finally {
      setBusy("");
    }
  };
  const close = () => { if (!typed || window.confirm("Leave without saving your changes?")) { onDirty?.(false); onClose(); } };

  return (
    <div className="space-y-3" data-testid="offer-letter-page">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="min-w-0">
          <h3 className="font-semibold text-gray-900">Edit this letter</h3>
          <p className="max-w-xl text-sm text-gray-600">Click on the page and type. Blue text comes from the offer and stays up to date; delete it to type your own words. Only this offer’s letter changes.</p>
        </div>
        <div className="flex gap-2">
          <button type="button" onClick={close} disabled={!!busy && busy !== "load"} className={outline}>Cancel</button>
          <button type="button" onClick={save} disabled={!!busy || !typed || !doc} className={primary}>{icon(busy === "save", Save)}Save letter</button>
        </div>
      </div>
      {approved && <p className="rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-xs font-medium text-amber-900">This offer is approved. If you change the letter’s wording it needs approval again before it is sent.</p>}
      {error && <p role="alert" className="rounded-lg border border-red-200 bg-red-50 p-3 text-sm text-red-700">{error}</p>}
      {busy === "load" && <p role="status" className="flex min-h-56 items-center justify-center gap-2 text-sm text-gray-500"><Loader2 className="h-4 w-4 animate-spin" />Opening the letter…</p>}
      {doc && (
        <>
          <WordEditor ref={editor} blocks={doc.blocks} fields={fields} shown={shown} fieldHint="Comes from this offer" disabled={!!busy} onDirty={dirty} onSave={save} />
          <div className="flex flex-wrap items-center gap-2">
            <span className="text-xs text-gray-600">Fonts, letterhead and the page’s header or footer:</span>
            <button type="button" onClick={download} disabled={!!busy} className={outline}>{icon(busy === "download", Download)}Download Word file</button>
            <button type="button" onClick={() => pick.current?.click()} disabled={!!busy} className={outline}>{icon(busy === "word", Upload)}Upload edited Word file</button>
            <input ref={pick} type="file" accept=".docx" aria-label="Upload edited Word file" className="sr-only" tabIndex={-1} onChange={(e) => { const f = e.target.files?.[0]; e.target.value = ""; upload(f); }} />
            {doc.edited && <button type="button" onClick={reset} disabled={!!busy} className={outline}>{icon(busy === "reset", RotateCcw)}Use the company letter</button>}
          </div>
        </>
      )}
    </div>
  );
}

/** "Edit letter", and what was changed on this offer's letter. */
export function OfferLetterEditBar({ edit, onEdit }) {
  if (!edit?.can_edit && !edit?.edited) return null;
  return (
    <div className="flex flex-wrap items-center justify-between gap-2" data-testid="offer-letter-edit-bar">
      <p className="text-xs text-gray-600">
        {edit.edited && <>Edited for this offer{edit.edited_by_name ? ` by ${edit.edited_by_name}` : ""}{edit.edited_at ? ` on ${formatDate(edit.edited_at)}` : ""}.
          {edit.company_letter_changed && " Your company’s letter has changed since; this offer keeps its own."}</>}
      </p>
      {edit.can_edit && <button type="button" onClick={onEdit} className={outline}><Pencil className="h-4 w-4" aria-hidden="true" />Edit letter</button>}
    </div>
  );
}

/** Who signs this letter for the company: any picture of a signature, their name and title. */
export function OfferLetterSignature({ offerId, focusKey, onSaved }) {
  const [card, setCard] = useState(null);
  const [form, setForm] = useState({ name: "", title: "", every: false });
  const [picture, setPicture] = useState(null);       // { file, url } chosen now
  const [current, setCurrent] = useState("");         // the signature the letter prints
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const box = useRef(null);
  const pick = useRef(null);

  const show = useCallback((d) => {
    setCard(d);
    setForm((f) => ({ ...f, name: d.signatory_name || "", title: d.signatory_title || "" }));
    setPicture(null);
  }, []);
  useEffect(() => {
    let live = true;
    recDocs.getOfferLetterSigner(offerId).then((d) => live && show(d)).catch((e) => live && setError(e?.message || "The signature could not be loaded."));
    return () => { live = false; };
  }, [offerId, show]);
  useEffect(() => {
    let live = true;
    let url = "";
    setCurrent("");
    if (card?.has_signature) {
      recDocs.getOfferLetterSignatureImage(offerId)
        .then(({ blob }) => { if (live) { url = URL.createObjectURL(blob); setCurrent(url); } }).catch(() => {});
    }
    return () => { live = false; if (url) URL.revokeObjectURL(url); };
  }, [card, offerId]);
  useEffect(() => () => { if (picture?.url) URL.revokeObjectURL(picture.url); }, [picture]);
  useEffect(() => {
    if (!focusKey || !card) return;
    box.current?.scrollIntoView?.({ behavior: "smooth", block: "center" });
    (box.current?.querySelector(`[data-focus="${focusKey.key}"]`) || pick.current)?.focus({ preventScroll: true });
  }, [focusKey, card]);

  const choose = async (file) => {
    if (!file) return;
    setError("");
    try {
      const ready = await signatureFile(file);
      setPicture({ file: ready, url: URL.createObjectURL(ready) });
    } catch (e) { setError(e.message); }
  };
  const run = async (name, action) => {
    setBusy(name);
    setError("");
    try {
      const d = await action();
      show(d);
      await onSaved(d, name);
    } catch (e) {
      setError(e?.message || "The signature could not be saved. Try again.");
    } finally { setBusy(""); }
  };
  const changed = !!picture || (card && (form.name.trim() !== (card.signatory_name || "") || form.title.trim() !== (card.signatory_title || "")))
    || (form.every && (card?.own_signature || card?.own_signatory));
  const save = (e) => {
    e.preventDefault();
    if (changed && !busy) run("save", () => recDocs.saveOfferLetterSigner(offerId, { file: picture?.file, name: form.name.trim(), title: form.title.trim(), everyLetter: form.every }));
  };
  const image = picture?.url || current;

  return (
    <section ref={box} className="rounded-xl border border-gray-200 p-4" data-testid="offer-letter-signature">
      <h3 className="flex items-center gap-2 font-semibold text-gray-900"><PenLine className="h-4 w-4 text-gray-500" aria-hidden="true" />Company signature</h3>
      {!card && !error && <p role="status" className="mt-3 flex items-center gap-2 text-sm text-gray-500"><Loader2 className="h-4 w-4 animate-spin" />Loading…</p>}
      {card && (
        <form onSubmit={save} className="mt-3 space-y-3">
          <button type="button" ref={pick} onClick={(e) => e.currentTarget.nextElementSibling.click()} disabled={!!busy} data-focus="signature"
            onDragOver={(e) => e.preventDefault()} onDrop={(e) => { e.preventDefault(); choose(e.dataTransfer.files?.[0]); }}
            className="grid h-24 w-full place-items-center rounded-lg border border-dashed border-gray-300 bg-white p-2 text-center hover:border-blue-400 hover:bg-blue-50/40 focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-300">
            {image ? <img src={image} alt="Signature on this letter" className="max-h-20 max-w-full object-contain" />
              : <span className="text-sm text-gray-600"><ImagePlus className="mx-auto mb-1 h-5 w-5 text-gray-400" aria-hidden="true" />Upload a signature<span className="block text-xs text-gray-500">A photo, scan or picture</span></span>}
          </button>
          <input type="file" accept="image/*" aria-label="Signature picture" className="sr-only" tabIndex={-1}
            onChange={(e) => { const f = e.target.files?.[0]; e.target.value = ""; choose(f); }} />
          {image && <p className="text-xs text-gray-500">{picture ? "New signature, not saved yet. Its paper is removed when you save." : "Click the picture to use another one."}</p>}
          {!card.has_place && (
            <p className="rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-900">
              This letter has no place for the company to sign, so a signature would not be printed. Edit the letter: add “Sincerely,” near the end and the “Authorised signatory name” detail below it.
            </p>
          )}
          <label className="block text-xs font-medium text-gray-700">Signatory name
            <input data-focus="signatory_name" value={form.name} maxLength={200} onChange={(e) => setForm({ ...form, name: e.target.value })} className={input} />
          </label>
          <label className="block text-xs font-medium text-gray-700">Signatory title
            <input data-focus="signatory_title" value={form.title} maxLength={200} onChange={(e) => setForm({ ...form, title: e.target.value })} className={input} />
          </label>
          <label className="flex items-start gap-2 text-xs text-gray-700">
            <input type="checkbox" checked={form.every} onChange={(e) => setForm({ ...form, every: e.target.checked })} className="mt-0.5 h-4 w-4 rounded border-gray-300" />
            <span>Also save to the Company Profile and use it on every new document</span>
          </label>
          <button type="submit" disabled={!changed || !!busy} className={`${primary} w-full`}>{icon(busy === "save", Save)}{busy === "save" ? "Updating the letter…" : "Save signature"}</button>
          {(card.own_signature || card.own_signatory) && (
            <button type="button" onClick={() => run("reset", () => recDocs.resetOfferLetterSigner(offerId))} disabled={!!busy} className={`${outline} w-full`}>
              {icon(busy === "reset", RotateCcw)}Use the Company Profile’s
            </button>
          )}
        </form>
      )}
      {error && <p role="alert" className="mt-3 text-xs font-medium text-red-700">{error}</p>}
    </section>
  );
}
