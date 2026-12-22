/*
 * Onboarding › Settings › Offer package: what the 10 package documents print.
 * - Employer particulars, signatory and HR contact; branding, paper size, spelling and date format. These settings are the ONLY
 *   source of company information in the documents: nothing is taken from the organisation profile, so a document waits
 *   (not ready) until the particulars it prints are filled in here.
 * - The counsel clause library: one entry per {{clause:…}} hook. Paste the wording your employment counsel approved for your
 *   jurisdiction, or mark an optional clause "not used". Until a required clause has wording, every document that uses it stays
 *   a watermarked draft and is never sent to a new hire. Zoiko HR does not write legal clauses for you.
 */
import { useEffect, useMemo, useRef, useState } from "react";
import { useSectionHash, useSettingsSection, announceSettingsSaved } from "./settingsUi";
import { CheckCircle2, ChevronDown, Download, FileText, ImagePlus, Loader2, Save, Scale, ShieldAlert, Trash2 } from "lucide-react";
import { PrimaryButton, SecondaryButton, StatusPill } from "../recruitment/ui";
import { deleteOfferPackageLogo, deleteOfferPackageSignature, getOfferPackageLogo, getOfferPackageSettings, getOfferPackageSignature,
  getOfferPackageTemplateSet, saveOfferPackageSettings, uploadOfferPackageLogo, uploadOfferPackageSignature } from "../../../service/hrService";
import { decidePendingClause } from "../../../service/docsSetupService";

const LOGO_TYPES = ["image/png", "image/jpeg", "image/webp"];
const LOGO_MAX_MB = 2;

/** The images the documents print: the company logo, and the authorised signatory's signature. */
export const IMAGE_CARDS = {
  logo: {
    title: "Company logo", noun: "logo", empty: "No logo yet", alt: "Company logo", file: "Company logo file",
    help: `Printed in the header of every page, and on the offer letter's letterhead (top left, beside your company name, and faintly in the page background; the letterhead footer shows the phone, e-mail, website and address from your Company Profile). PNG, JPG or WebP, up to ${LOGO_MAX_MB} MB; a wide logo on a transparent background works best. Applies to documents generated from now on; documents already sent are not changed.`,
    saved: "Logo saved. New documents print it in the header and the offer letterhead.",
    removed: "Logo removed.",
    confirmRemove: "Remove the company logo? Documents generated from now on will have no logo.",
    get: getOfferPackageLogo, upload: uploadOfferPackageLogo, remove: deleteOfferPackageLogo,
  },
  signature: {
    title: "Authorised signatory's signature", noun: "signature", empty: "No signature yet", alt: "Signatory's signature",
    file: "Signatory's signature file",
    help: `Printed above the signatory's name in the employer's signature cell, and on the line under the sign-off of your own templates. Sign on plain white paper and upload a PNG, JPG or WebP of up to ${LOGO_MAX_MB} MB. Applies to documents generated from now on; documents already sent are not changed.`,
    saved: "Signature saved. New documents print it in the employer's signature cell.",
    removed: "Signature removed.",
    confirmRemove: "Remove the signatory's signature? Documents generated from now on leave the employer's signature cell blank.",
    get: getOfferPackageSignature, upload: uploadOfferPackageSignature, remove: deleteOfferPackageSignature,
  },
};

/** An image the documents print: preview, upload or replace, remove. */
export function ImageCard({ kind, hasImage, onChanged, onMessage }) {
  const cfg = IMAGE_CARDS[kind];
  const hasLogo = hasImage;
  const [url, setUrl] = useState("");
  const [busy, setBusy] = useState(false);
  const [inputKey, setInputKey] = useState(0);
  const [rev, setRev] = useState(0);            // bumps after each upload, so a replaced logo is re-read

  useEffect(() => {
    let live = true;
    let objectUrl = "";
    if (!hasLogo) { setUrl(""); return undefined; }
    cfg.get()
      .then((res) => { if (live && res?.blob) { objectUrl = URL.createObjectURL(res.blob); setUrl(objectUrl); } })
      .catch(() => live && setUrl(""));
    return () => { live = false; if (objectUrl) URL.revokeObjectURL(objectUrl); };
  }, [hasLogo, rev, cfg]);

  const upload = async (file) => {
    if (!file) return;
    if (!LOGO_TYPES.includes(file.type)) { onMessage({ tone: "error", text: `Upload the ${cfg.noun} as a PNG, JPG or WebP image.` }); return; }
    if (file.size > LOGO_MAX_MB * 1024 * 1024) { onMessage({ tone: "error", text: `The ${cfg.noun} must be ${LOGO_MAX_MB} MB or smaller.` }); return; }
    setBusy(true);
    try {
      onChanged(await cfg.upload(file));
      setRev((r) => r + 1);
      onMessage({ tone: "ok", text: cfg.saved });
    } catch (e) {
      onMessage({ tone: "error", text: e?.message || `The ${cfg.noun} could not be uploaded.` });
    } finally {
      setBusy(false);
      setInputKey((k) => k + 1);
    }
  };

  const remove = async () => {
    if (!window.confirm(cfg.confirmRemove)) return;
    setBusy(true);
    try {
      onChanged(await cfg.remove());
      onMessage({ tone: "ok", text: cfg.removed });
    } catch (e) {
      onMessage({ tone: "error", text: e?.message || `The ${cfg.noun} could not be removed.` });
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="flex flex-col gap-4 rounded-2xl border border-gray-200 bg-gray-50/60 p-4 sm:flex-row sm:items-center">
      <div className="grid h-20 w-44 shrink-0 place-items-center overflow-hidden rounded-xl border border-dashed border-gray-300 bg-white">
        {hasLogo && url ? <img src={url} alt={cfg.alt} className="max-h-16 max-w-[160px] object-contain" />
          : hasLogo ? <Loader2 className="h-5 w-5 animate-spin text-gray-400" aria-label={`Loading ${cfg.noun}`} />
            : <span className="px-2 text-center text-xs text-gray-400">{cfg.empty}</span>}
      </div>
      <div className="min-w-0 flex-1">
        <p className="text-sm font-semibold text-gray-900">{cfg.title}</p>
        <p className="text-xs text-gray-500">{cfg.help}</p>
        <div className="mt-2 flex flex-wrap items-center gap-2">
          <label className={`inline-flex cursor-pointer items-center gap-2 rounded-xl border border-slate-200 bg-white px-3 py-2 text-sm font-medium text-slate-700 shadow-sm hover:bg-slate-50 ${busy ? "pointer-events-none opacity-50" : ""}`}>
            {busy ? <Loader2 className="h-4 w-4 animate-spin" /> : <ImagePlus className="h-4 w-4" />}
            {hasLogo ? `Replace ${cfg.noun}` : `Upload ${cfg.noun}`}
            <input key={inputKey} type="file" accept={LOGO_TYPES.join(",")} className="sr-only" aria-label={cfg.file}
              onChange={(e) => upload(e.target.files?.[0])} disabled={busy} />
          </label>
          {hasLogo && (
            <button type="button" onClick={remove} disabled={busy}
              className="inline-flex items-center gap-1.5 rounded-xl px-3 py-2 text-sm font-medium text-rose-600 hover:bg-rose-50 disabled:opacity-50">
              <Trash2 className="h-4 w-4" />Remove
            </button>
          )}
        </div>
      </div>
    </div>
  );
}

/** Wording proposed by "Set up docs for your organisation": never printed until counsel approves it here. */
function PendingClause({ clause, onDone, onMessage, canDecide = true }) {
  const [ref, setRef] = useState("");
  const [busy, setBusy] = useState(false);
  const decide = async (approve) => {
    if (approve && !ref.trim()) { onMessage({ tone: "error", text: "Give counsel's reference before approving the wording." }); return; }
    setBusy(true);
    try {
      onDone(await decidePendingClause(clause.key, approve, ref.trim()));
      onMessage({ tone: "ok", text: approve ? `${clause.title}: the proposed wording is now used.` : `${clause.title}: the proposed wording was discarded.` });
    } catch (e) {
      onMessage({ tone: "error", text: e?.message || "The decision could not be saved." });
    } finally {
      setBusy(false);
    }
  };
  return (
    <div className="space-y-2 rounded-xl border border-amber-200 bg-amber-50/60 p-3">
      <p className="text-xs font-semibold text-amber-900">Proposed wording from your own documents – needs counsel sign-off. It is not printed until it is approved.</p>
      <p className="whitespace-pre-line text-sm text-gray-800">{clause.pending.text}</p>
      {!canDecide ? (
        <p className="text-xs text-amber-900">An organisation admin approves or discards proposed wording.</p>
      ) : (
      <div className="flex flex-col gap-2 sm:flex-row sm:items-center">
        <input aria-label="Counsel reference for the proposed wording" className={`${inputCls} sm:max-w-xs`} value={ref}
          placeholder="Counsel reference (required to approve)" onChange={(e) => setRef(e.target.value)} />
        <PrimaryButton onClick={() => decide(true)} disabled={busy}>Approve wording</PrimaryButton>
        <SecondaryButton onClick={() => decide(false)} disabled={busy}>Discard</SecondaryButton>
      </div>
      )}
    </div>
  );
}

const inputCls = "w-full rounded-xl border border-gray-200 bg-white px-3 py-2 text-sm text-gray-900 focus:border-blue-400 focus:outline-none focus:ring-2 focus:ring-blue-100";
const labelCls = "mb-1 block text-sm font-medium text-gray-700";

// Employer particulars, branding, paper, spelling and date format live in the Company Profile (above); they are never sent
// from here, so saving this form can't overwrite a newer Company Profile.
const COMPANY_PROFILE_KEYS = ["legal_name", "registered_address", "header_label", "signatory_name", "signatory_title",
  "hr_contact_name", "hr_contact_email", "pay_frequency", "brand_primary", "brand_accent", "paper", "spelling", "date_format"];

const TEXT_FIELDS = [
  ["leave_entitlement", "Annual leave entitlement (Schedule 1)", "e.g. 25 days plus public holidays"],
  ["post_employment_period", "Confidentiality period after employment (NDA §9)", "As advised by counsel, e.g. two years"],
  ["benefits_reference", "Where benefits are described", "e.g. the Benefits Guide provided with this offer"],
  ["kpi_review_cycle", "KPI review cycle", "e.g. Weekly, in the 1:1 meeting"],
  ["jurisdiction", "Primary jurisdiction (for counsel)", "e.g. United Kingdom"],
];

const sameValue = (a, b) => JSON.stringify(a ?? null) === JSON.stringify(b ?? null);

/** The settings and clauses that differ from what was loaded (clauses sent whole, so a cleared one still clears). */
export function changedOfferPackageValues(form, clauses, loaded, skipKeys = []) {
  const payload = {};
  for (const [k, v] of Object.entries(form || {})) {
    if (!skipKeys.includes(k) && !sameValue(v, loaded?.form?.[k])) payload[k] = v;
  }
  const changedClauses = {};
  for (const [k, v] of Object.entries(clauses || {})) {
    if (!sameValue(v, loaded?.clauses?.[k])) changedClauses[k] = v;
  }
  if (Object.keys(changedClauses).length) payload.clauses = changedClauses;
  return payload;
}

export default function OfferPackageSettings() {
  const [data, setData] = useState(null);
  const [form, setForm] = useState({});
  const [clauses, setClauses] = useState({});
  const loaded = useRef({ form: {}, clauses: {} });   // what the server last returned: Save sends only what changed since
  const [open, setOpen] = useState("");
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [downloading, setDownloading] = useState(false);
  const [msg, setMsg] = useState(null);
  // a link to "#clause-<key>" (from Missing details or Test your package) opens that clause; the page scrolls to it
  const { hash } = useSectionHash();
  useEffect(() => {
    const m = /^#clause-(.+)$/.exec(decodeURIComponent(hash || ""));
    if (!m) return undefined;
    setOpen(m[1]);
    const t = setTimeout(() => document.getElementById(`cl-${m[1]}`)?.focus({ preventScroll: true }), 700);
    return () => clearTimeout(t);
  }, [hash]);

  const hydrate = (res) => {
    const nextClauses = Object.fromEntries(res.clauses.map((c) => [c.key, {
      text: c.text || "", not_applicable: !!c.not_applicable, counsel_reference: c.counsel_reference || "" }]));
    loaded.current = { form: { ...res.settings }, clauses: nextClauses };
    setData(res);
    setForm({ ...res.settings });
    setClauses(nextClauses);
  };

  useEffect(() => {
    let live = true;
    getOfferPackageSettings()
      .then((res) => live && hydrate(res))
      .catch((e) => live && setMsg({ tone: "error", text: e?.message || "Offer package settings could not be loaded." }))
      .finally(() => live && setLoading(false));
    return () => { live = false; };
  }, []);

  const missingRequired = useMemo(() => (data?.clauses || []).filter((c) => c.required
    && !(clauses[c.key]?.text || "").trim() && !clauses[c.key]?.not_applicable), [data, clauses]);

  const save = async () => {
    setSaving(true);
    setMsg(null);
    try {
      // Only what was changed here is sent. Sending every value as loaded wiped wording and terms saved elsewhere on this page
      // since (Missing details): an empty clause is how the server is told to remove one.
      const payload = changedOfferPackageValues(form, clauses, loaded.current, COMPANY_PROFILE_KEYS);
      hydrate(await saveOfferPackageSettings(payload));
      setMsg({ tone: "ok", text: "Offer package settings saved. Documents generated from now on use them; documents already sent are not changed." });
      announceSettingsSaved();
      return true;
    } catch (e) {
      setMsg({ tone: "error", text: e?.message || "The settings could not be saved." });
      return false;
    } finally {
      setSaving(false);
    }
  };

  const download = async () => {
    setDownloading(true);
    try {
      const res = await getOfferPackageTemplateSet();
      const url = URL.createObjectURL(res.blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = res.filename || "offer-package-template-set.pdf";
      a.click();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
    } catch (e) {
      setMsg({ tone: "error", text: e?.message || "The template set could not be downloaded." });
    } finally {
      setDownloading(false);
    }
  };

  const dirty = !loading && Object.keys(changedOfferPackageValues(form, clauses, loaded.current, COMPANY_PROFILE_KEYS)).length > 0;
  useSettingsSection("offer-package", { dirty, label: "Document terms & clause wording", save,
    discard: () => { setForm({ ...loaded.current.form }); setClauses(loaded.current.clauses); } });

  const canDecideClauses = data?.can_decide_clauses !== false;   // approving proposed wording is an organisation admin's
  // counsel's decision on one proposed clause reloads the card; edits not yet saved elsewhere in it are kept
  const afterDecision = (key) => (res) => {
    const edits = changedOfferPackageValues(form, clauses, loaded.current, []);
    hydrate(res);
    const { clauses: clauseEdits = {}, ...formEdits } = edits;
    delete clauseEdits[key];
    if (Object.keys(formEdits).length) setForm((f) => ({ ...f, ...formEdits }));
    if (Object.keys(clauseEdits).length) setClauses((c) => ({ ...c, ...clauseEdits }));
  };

  const setClause = (key, patch) => setClauses((p) => ({ ...p, [key]: { ...p[key], ...patch } }));

  return (
    <section id="offer-package" aria-labelledby="offer-package-title" className="scroll-mt-24 rounded-2xl border border-gray-200/80 bg-white shadow-sm">
      <div className="flex flex-wrap items-start justify-between gap-3 border-b border-gray-100 px-5 py-4">
        <div className="flex min-w-0 items-start gap-3">
          <span className="grid h-9 w-9 shrink-0 place-items-center rounded-xl bg-blue-50 text-blue-600" aria-hidden="true"><FileText className="h-5 w-5" /></span>
          <div className="min-w-0">
            <h2 id="offer-package-title" className="text-base font-semibold text-gray-900">Document terms & clause wording</h2>
            <p className="text-sm text-gray-500">The terms and the counsel-approved clause wording your onboarding documents print.</p>
            <p className="mt-1 text-xs text-gray-500">
              Changes apply to documents generated from now on; documents already sent are never changed. Company details, logo,
              signature and formatting are in the Company profile.
            </p>
          </div>
        </div>
        <SecondaryButton icon={Download} onClick={download} disabled={downloading}>
          {downloading ? "Preparing…" : "Download template set"}
        </SecondaryButton>
      </div>

      {loading ? (
        <div className="flex items-center justify-center py-10 text-sm text-gray-500"><Loader2 className="mr-2 h-5 w-5 animate-spin" />Loading…</div>
      ) : data && (
        <div className="space-y-6 px-5 py-5">
          {msg && (
            <div role={msg.tone === "error" ? "alert" : "status"}
              className={`rounded-xl border px-3 py-2 text-sm ${msg.tone === "error" ? "border-red-200 bg-red-50 text-red-700" : "border-emerald-200 bg-emerald-50 text-emerald-800"}`}>
              {msg.text}
            </div>
          )}

          <div>
          <h3 className="mb-2 text-sm font-semibold text-gray-900">Document terms</h3>
          <div className="grid gap-4 sm:grid-cols-2">
            {TEXT_FIELDS.map(([key, label, hint]) => (
              <div key={key}>
                <label htmlFor={`op-${key}`} className={labelCls}>{label}</label>
                <input id={`op-${key}`} className={inputCls} value={form[key] || ""} placeholder={hint}
                  onChange={(e) => setForm((p) => ({ ...p, [key]: e.target.value }))} />
              </div>
            ))}
            <div>
              <label htmlFor="op-response_days" className={labelCls}>Days the new hire has to respond</label>
              <input id="op-response_days" type="number" min={1} max={60} className={inputCls} value={form.response_days ?? 7}
                onChange={(e) => setForm((p) => ({ ...p, response_days: e.target.value }))} />
            </div>
          </div>
          </div>

          <div>
            <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
              <h3 id="clause-library" className="flex scroll-mt-24 items-center gap-2 text-sm font-semibold text-gray-900"><Scale className="h-4 w-4 text-gray-500" />Clause wording</h3>
              {missingRequired.length
                ? <StatusPill tone="amber" icon={ShieldAlert}>{missingRequired.length} required clause(s) without wording</StatusPill>
                : <StatusPill tone="green" icon={CheckCircle2}>All required clauses supplied</StatusPill>}
            </div>
            <p className="mb-3 text-xs leading-5 text-gray-500">
              Paste the wording your employment counsel approved for your jurisdiction. Documents that use a clause without wording stay
              watermarked drafts and are not sent. Zoiko HR never writes these clauses for you.
            </p>
            <ul className="divide-y divide-gray-100 rounded-2xl border border-gray-200">
              {data.clauses.map((c) => {
                const v = clauses[c.key] || {};
                const done = (v.text || "").trim() || v.not_applicable;
                const isOpen = open === c.key;
                return (
                  <li key={c.key} id={`clause-${c.key}`} className="scroll-mt-24">
                    <button type="button" onClick={() => setOpen(isOpen ? "" : c.key)} aria-expanded={isOpen}
                      className="flex w-full items-center justify-between gap-3 px-4 py-3 text-left hover:bg-gray-50">
                      <span className="min-w-0">
                        <span className="block text-sm font-medium text-gray-900">{c.title}</span>
                        <span className="block truncate text-xs text-gray-500"><code>{c.token}</code> · {c.used_in.join(", ")}</span>
                      </span>
                      <span className="flex shrink-0 items-center gap-2">
                        {c.pending && <StatusPill tone="amber">Proposed wording waiting for counsel</StatusPill>}
                        {done
                          ? <StatusPill tone="green">{v.not_applicable ? "Not used" : "Supplied"}</StatusPill>
                          : c.standard_text ? <StatusPill tone="blue">Standard wording</StatusPill>
                          : <StatusPill tone={c.required ? "amber" : "gray"}>{c.required ? "Required" : "Optional"}</StatusPill>}
                        <ChevronDown className={`h-4 w-4 text-gray-400 transition ${isOpen ? "rotate-180" : ""}`} />
                      </span>
                    </button>
                    {isOpen && (
                      <div className="space-y-2 px-4 pb-4">
                        <p className="text-xs italic text-gray-500">Drafting note: {c.note}</p>
                        {c.pending && <PendingClause clause={c} onDone={afterDecision(c.key)} onMessage={setMsg} canDecide={canDecideClauses} />}
                        {c.standard_text && !(v.text || "").trim() && !v.not_applicable && (
                          <p className="rounded-xl border border-blue-100 bg-blue-50/60 px-3 py-2 text-xs text-blue-900">
                            Until you add your own wording, the documents print this standard wording (with your engagement's terms, e.g. "Employee"):
                            <span className="mt-1 block text-gray-700">{c.standard_text.replace(/\{party\}/g, "Employee").replace(/\{engagement\}/g, "employment")}</span>
                          </p>
                        )}
                        <label htmlFor={`cl-${c.key}`} className="sr-only">Wording for {c.title}</label>
                        <textarea id={`cl-${c.key}`} rows={6} className={inputCls} value={v.text || ""} disabled={v.not_applicable}
                          placeholder="Paste the counsel-approved wording. Leave a blank line between paragraphs."
                          onChange={(e) => setClause(c.key, { text: e.target.value })} />
                        <div className="flex flex-wrap items-center gap-4">
                          {!c.required && (
                            <label className="flex items-center gap-2 text-sm text-gray-700">
                              <input type="checkbox" checked={!!v.not_applicable} onChange={(e) => setClause(c.key, { not_applicable: e.target.checked })}
                                className="rounded border-gray-300" />
                              Not used in our jurisdiction
                            </label>
                          )}
                          <input aria-label="Counsel reference" className={`${inputCls} max-w-xs`} value={v.counsel_reference || ""}
                            placeholder="Counsel reference (optional)" onChange={(e) => setClause(c.key, { counsel_reference: e.target.value })} />
                          {c.updated_at && <span className="text-xs text-gray-400">Last changed {new Date(c.updated_at).toLocaleDateString()}</span>}
                        </div>
                      </div>
                    )}
                  </li>
                );
              })}
            </ul>
          </div>

          <div className="flex justify-end">
            <PrimaryButton icon={Save} onClick={save} disabled={saving}>{saving ? "Saving…" : "Save terms & clause wording"}</PrimaryButton>
          </div>
        </div>
      )}
    </section>
  );
}
