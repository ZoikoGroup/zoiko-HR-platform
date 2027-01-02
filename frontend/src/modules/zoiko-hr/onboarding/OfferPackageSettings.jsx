/*
 * Onboarding › Settings › Document terms: the short terms the package documents print, and the logo / signature upload card.
 * The wording itself is edited in the document (Onboarding Settings › Preview documents › Edit); the clause list that used to be
 * here is gone (HR Admin BUG-28). Company details, branding and formatting are in the Company profile.
 */
import { useEffect, useRef, useState } from "react";
import { useSettingsSection, announceSettingsSaved } from "./settingsUi";
import { Download, FileText, ImagePlus, Loader2, Save, Trash2 } from "lucide-react";
import { PrimaryButton, SecondaryButton } from "../recruitment/ui";
import { deleteOfferPackageLogo, deleteOfferPackageSignature, getOfferPackageLogo, getOfferPackageSettings, getOfferPackageSignature,
  getOfferPackageTemplateSet, saveOfferPackageSettings, uploadOfferPackageLogo, uploadOfferPackageSignature } from "../../../service/hrService";

const LOGO_TYPES = ["image/png", "image/jpeg", "image/webp"];
const LOGO_MAX_MB = 2;

/** The images the documents print: the company logo, and the authorised signatory's signature. */
export const IMAGE_CARDS = {
  logo: {
    title: "Company logo", noun: "logo", empty: "No logo yet", alt: "Company logo", file: "Company logo file",
    help: `Printed in the header of every page, and on the offer letter's letterhead (top left, beside your company name, and faintly in the page background; the letterhead footer shows the phone, e-mail, website and address from your Company Profile). PNG, JPG or WebP, up to ${LOGO_MAX_MB} MB; a wide logo on a transparent background works best, and empty space around it is cut off. Applies to documents generated from now on; documents already sent are not changed.`,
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

/** The settings that differ from what was loaded. */
export function changedOfferPackageValues(form, loaded, skipKeys = []) {
  const payload = {};
  for (const [k, v] of Object.entries(form || {})) {
    if (!skipKeys.includes(k) && !sameValue(v, loaded?.[k])) payload[k] = v;
  }
  return payload;
}

export default function OfferPackageSettings() {
  const [data, setData] = useState(null);
  const [form, setForm] = useState({});
  const loaded = useRef({});                          // what the server last returned: Save sends only what changed since
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [downloading, setDownloading] = useState(false);
  const [msg, setMsg] = useState(null);
  const hydrate = (res) => {
    loaded.current = { ...res.settings };
    setData(res);
    setForm({ ...res.settings });
  };

  useEffect(() => {
    let live = true;
    getOfferPackageSettings()
      .then((res) => live && hydrate(res))
      .catch((e) => live && setMsg({ tone: "error", text: e?.message || "Offer package settings could not be loaded." }))
      .finally(() => live && setLoading(false));
    return () => { live = false; };
  }, []);

  const save = async () => {
    setSaving(true);
    setMsg(null);
    try {
      // only what was changed here is sent: a value saved elsewhere since is never overwritten
      hydrate(await saveOfferPackageSettings(changedOfferPackageValues(form, loaded.current, COMPANY_PROFILE_KEYS)));
      setMsg({ tone: "ok", text: "Document terms saved. Documents generated from now on use them; documents already sent are not changed." });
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

  const dirty = !loading && Object.keys(changedOfferPackageValues(form, loaded.current, COMPANY_PROFILE_KEYS)).length > 0;
  useSettingsSection("offer-package", { dirty, label: "Document terms", save, discard: () => setForm({ ...loaded.current }) });

  return (
    <section id="offer-package" aria-labelledby="offer-package-title" className="scroll-mt-24 rounded-2xl border border-gray-200/80 bg-white shadow-sm">
      <div className="flex flex-wrap items-start justify-between gap-3 border-b border-gray-100 px-5 py-4">
        <div className="flex min-w-0 items-start gap-3">
          <span className="grid h-9 w-9 shrink-0 place-items-center rounded-xl bg-blue-50 text-blue-600" aria-hidden="true"><FileText className="h-5 w-5" /></span>
          <div className="min-w-0">
            <h2 id="offer-package-title" className="text-base font-semibold text-gray-900">Document terms</h2>
            <p className="text-sm text-gray-500">Short terms your onboarding documents print.</p>
            <p className="mt-1 text-xs text-gray-500">
              Changes apply to documents generated from now on; documents already sent are never changed. Company details, logo,
              signature and formatting are in the Company profile. To change a document's wording, open Preview documents and choose Edit.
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

          <div className="flex justify-end">
            <PrimaryButton icon={Save} onClick={save} disabled={saving}>{saving ? "Saving…" : "Save document terms"}</PrimaryButton>
          </div>
        </div>
      )}
    </section>
  );
}
