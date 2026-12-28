/*
 * Onboarding › Settings › "Preview documents": every document new hires receive, as it is generated today for a sample
 * new hire (nothing is sent). The list is on the left, the chosen document on the right. An organisation admin can edit the
 * document itself (Edit); a detail missing in settings has a "Fill in" link to its field.
 */
import { Suspense, lazy, useCallback, useEffect, useRef, useState } from "react";
import { AlertTriangle, CheckCircle2, ChevronLeft, ChevronRight, Download, ExternalLink, Pencil, RefreshCw, X } from "lucide-react";
import ZoikoLoader from "../../../components/ZoikoLoader";
import { getTestPackage, getTestPackagePreview } from "../../../service/onboardingSetupService";
import { SecondaryButton } from "../recruitment/ui";
import { FIT_WIDTH } from "../../../utils/pdfFit";
import { goToSection, useIsOrgAdmin } from "./settingsUi";

const PackageDocumentEditor = lazy(() => import("./PackageDocumentEditor"));     // loaded when someone edits

const count = (d) => d.settings_gaps?.length || 0;
const iconBtn = "grid h-9 w-9 shrink-0 place-items-center rounded-lg border border-gray-200 text-gray-600 hover:bg-gray-50 disabled:opacity-40";

export default function DocumentsPreview({ onClose }) {
  const [pack, setPack] = useState(null);
  const [listError, setListError] = useState("");
  const [index, setIndex] = useState(0);
  const [view, setView] = useState({ category: "", url: "", error: "" });
  const [attempt, setAttempt] = useState(0);
  const [editing, setEditing] = useState(false);
  const canEdit = useIsOrgAdmin() !== false;
  const files = useRef(new Map());                      // category → object URL, so going back is instant
  const box = useRef(null);

  const load = useCallback(async () => {
    setListError("");
    try { setPack(await getTestPackage({})); }
    catch (e) { setListError(e?.message || "The documents could not be loaded."); }
  }, []);
  useEffect(() => { load(); }, [load]);
  // the document was changed: its preview is made again, and what it still misses is counted again
  const edited = (changed) => {
    const url = files.current.get(changed);
    if (url) URL.revokeObjectURL(url);
    files.current.delete(changed);
    setAttempt((n) => n + 1);
    load();
  };
  /** Closes the preview and opens the one field that fills the gap. */
  const fillIn = (e, path) => {
    const [page, id] = path.split("#");
    if (!id || (page && page !== window.location.pathname)) return;         // another page: an ordinary link
    e.preventDefault();
    onClose();
    goToSection(id);
  };

  const documents = pack?.documents || [];
  const doc = documents[index];
  const category = doc?.category;
  useEffect(() => {
    if (!category) return undefined;
    const cached = files.current.get(category);
    if (cached) { setView({ category, url: cached, error: "" }); return undefined; }
    let live = true;
    setView({ category, url: "", error: "" });
    getTestPackagePreview(category, { engagement: pack.engagement, role: pack.role })
      .then((blob) => {
        if (!live) return;
        const url = URL.createObjectURL(blob);
        files.current.set(category, url);
        setView({ category, url, error: "" });
      })
      .catch((e) => live && setView({ category, url: "", error: e?.message || "The preview could not be made." }));
    return () => { live = false; };
  }, [category, pack, attempt]);

  useEffect(() => {
    const made = files.current;
    const before = document.activeElement;
    const overflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    box.current?.focus();
    return () => {
      document.body.style.overflow = overflow;
      made.forEach((url) => URL.revokeObjectURL(url));
      made.clear();
      before?.focus?.();
    };
  }, []);

  const onKeyDown = (e) => {
    if (editing) return;                                  // the editor on top has the keyboard
    if (e.key === "Escape") { e.stopPropagation(); onClose(); return; }
    if (e.key !== "Tab") return;
    const items = [...box.current.querySelectorAll("button:not([disabled]), a[href], select, iframe")];
    const first = items[0];
    const last = items[items.length - 1];
    if (e.shiftKey && (document.activeElement === first || document.activeElement === box.current)) { e.preventDefault(); last?.focus(); }
    else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first?.focus(); }
  };

  const ready = view.category === category && view.url;
  const missing = doc ? count(doc) : 0;
  return (
    <>
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/60 sm:p-4" onClick={onClose}>
      <div ref={box} role="dialog" aria-modal="true" aria-label="Preview documents" tabIndex={-1} onKeyDown={onKeyDown} onClick={(e) => e.stopPropagation()}
        className="flex h-full w-full max-w-6xl flex-col overflow-hidden bg-white shadow-xl outline-none sm:h-[92vh] sm:rounded-2xl">
        <header className="flex items-start justify-between gap-3 border-b border-gray-200 px-4 py-3 sm:px-5">
          <div className="min-w-0">
            <h2 className="text-base font-semibold text-gray-900">Preview documents</h2>
            <p className="text-sm text-gray-500">Shown for a sample new hire. Nothing is saved or sent.</p>
          </div>
          <button type="button" onClick={onClose} aria-label="Close" className={iconBtn}><X className="h-4 w-4" /></button>
        </header>

        {!pack ? (
          <div className="grid flex-1 place-items-center p-6">
            {listError ? (
              <div role="alert" className="space-y-3 text-center text-sm text-red-700"><p>{listError}</p><SecondaryButton icon={RefreshCw} onClick={load}>Try again</SecondaryButton></div>
            ) : <ZoikoLoader size="md" label="Loading your documents…" />}
          </div>
        ) : documents.length === 0 ? (
          <p className="grid flex-1 place-items-center p-6 text-center text-sm text-gray-600">No documents yet. Use Set up with AI to add yours.</p>
        ) : (
          <div className="flex min-h-0 flex-1 flex-col md:flex-row">
            <select aria-label="Document" value={index} onChange={(e) => setIndex(Number(e.target.value))}
              className="m-3 rounded-xl border border-gray-200 bg-white px-3 py-2 text-sm text-gray-900 md:hidden">
              {documents.map((d, i) => <option key={d.category} value={i}>{d.title}</option>)}
            </select>
            <ul aria-label="Documents" className="hidden w-72 shrink-0 space-y-1 overflow-y-auto border-r border-gray-200 bg-gray-50 p-3 md:block">
              {documents.map((d, i) => (
                <li key={d.category}>
                  <button type="button" onClick={() => setIndex(i)} aria-current={i === index ? "true" : undefined}
                    className={`flex w-full items-start gap-2.5 rounded-xl px-3 py-2.5 text-left ${i === index ? "bg-blue-600 text-white" : "text-gray-800 hover:bg-white"}`}>
                    {d.ready ? <CheckCircle2 aria-hidden="true" className={`mt-0.5 h-4 w-4 shrink-0 ${i === index ? "text-white" : "text-emerald-600"}`} />
                      : <AlertTriangle aria-hidden="true" className={`mt-0.5 h-4 w-4 shrink-0 ${i === index ? "text-white" : "text-amber-600"}`} />}
                    <span className="min-w-0">
                      <span className="block text-sm font-medium">{d.title}</span>
                      <span className={`block text-xs ${i === index ? "text-blue-100" : "text-gray-500"}`}>{d.ready ? d.mode_label : `${count(d)} missing`}</span>
                    </span>
                  </button>
                </li>
              ))}
            </ul>
            <div className="flex min-h-0 min-w-0 flex-1 flex-col">
              <div className="flex items-center gap-2 border-b border-gray-200 px-3 pb-3 md:py-3">
                <button type="button" aria-label="Previous document" className={iconBtn} disabled={index === 0} onClick={() => setIndex(index - 1)}><ChevronLeft className="h-4 w-4" /></button>
                <button type="button" aria-label="Next document" className={iconBtn} disabled={index === documents.length - 1} onClick={() => setIndex(index + 1)}><ChevronRight className="h-4 w-4" /></button>
                <p className="min-w-0 flex-1 truncate text-sm font-semibold text-gray-900">{doc.title} <span className="font-normal text-gray-500">{index + 1} of {documents.length}</span></p>
                {canEdit && (
                  <button type="button" onClick={() => setEditing(true)} aria-label={`Edit ${doc.title}`}
                    className="inline-flex items-center gap-1.5 rounded-lg bg-blue-600 px-3 py-2 text-sm font-semibold text-white hover:bg-blue-700">
                    <Pencil className="h-4 w-4" aria-hidden="true" />Edit
                  </button>
                )}
                {ready && (
                  <a href={view.url} target="_blank" rel="noreferrer" aria-label="Open in a new tab" title="Open in a new tab (zoom, page numbers, print)" className={iconBtn}>
                    <ExternalLink className="h-4 w-4" aria-hidden="true" />
                  </a>
                )}
                {ready && (
                  <a href={view.url} download={`Sample - ${doc.title}.pdf`} className="inline-flex items-center gap-1.5 rounded-lg border border-gray-200 px-3 py-2 text-sm font-semibold text-gray-700 hover:bg-gray-50">
                    <Download className="h-4 w-4" aria-hidden="true" />Download
                  </a>
                )}
              </div>
              {(missing > 0 || doc.per_hire?.length > 0) && (
                <div className="space-y-1 border-b border-gray-200 px-4 py-2 text-xs">
                  {missing > 0 && (
                    <div className="text-amber-800">
                      <p className="font-semibold">Missing in settings</p>
                      <ul aria-label="Missing in settings" className="mt-1 flex max-h-28 flex-wrap gap-x-5 gap-y-1.5 overflow-y-auto">
                        {doc.settings_gaps.map((g) => {
                          const path = g.fill_path || g.settings_path;
                          return (
                            <li key={g.key || g.meaning} className="inline-flex items-center gap-1.5">
                              {g.meaning}
                              {path && <a href={path} onClick={(e) => fillIn(e, path)} aria-label={`Fill in ${g.meaning}`}
                                className="rounded-md border border-amber-300 bg-white px-2 py-0.5 font-semibold text-amber-900 hover:bg-amber-50">Fill in</a>}
                            </li>
                          );
                        })}
                      </ul>
                    </div>
                  )}
                  {doc.per_hire?.length > 0 && <p className="text-gray-600">Filled in for each new hire: {doc.per_hire.map((g) => g.meaning).join(", ")}.</p>}
                </div>
              )}
              <div className="min-h-0 min-w-0 flex-1 overflow-hidden bg-gray-100">
                {ready ? <iframe key={view.url} src={`${view.url}${FIT_WIDTH}`} title={doc.title} className="block h-full w-full max-w-full border-0" />
                  : (
                    <div className="grid h-full place-items-center p-6">
                      {view.error ? (
                        <div role="alert" className="space-y-3 text-center text-sm text-red-700"><p>{view.error}</p><SecondaryButton icon={RefreshCw} onClick={() => setAttempt((n) => n + 1)}>Try again</SecondaryButton></div>
                      ) : <ZoikoLoader size="md" label="Making the preview…" />}
                    </div>
                  )}
              </div>
            </div>
          </div>
        )}
      </div>
    </div>
    {editing && doc && (
      <Suspense fallback={<div role="status" className="fixed inset-0 z-[60] grid place-items-center bg-slate-900/60"><span className="sr-only">Opening the editor</span></div>}>
        <PackageDocumentEditor category={doc.category} title={doc.title} onClose={() => setEditing(false)} onSaved={() => edited(doc.category)} />
      </Suspense>
    )}
    </>
  );
}
