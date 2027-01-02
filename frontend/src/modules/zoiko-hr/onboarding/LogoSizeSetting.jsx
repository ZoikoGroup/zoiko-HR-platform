import { useEffect, useState } from "react";
import { getOfferPackageLogo, saveOfferPackageSettings } from "../../../service/hrService";

/** How large the company logo prints on documents. The scales match backend doc_templates/logo_size.py. */
export const LOGO_SIZES = [
  { value: "small", label: "Small", scale: 0.7 },
  { value: "medium", label: "Medium", scale: 1 },
  { value: "large", label: "Large", scale: 1.35 },
];

// The offer letterhead, in points: the logo and the company name share ZONE; a medium logo fits 48% of it by 62.
const ZONE = 410;
const PX = 0.72;              // preview pixels per point

/** The logo's printed size on the letterhead, in points, for an image of w x h. */
export function letterheadLogoSize(w, h, size) {
  if (!w || !h) return { width: 0, height: 0 };
  let scale = (LOGO_SIZES.find((s) => s.value === size) || LOGO_SIZES[1]).scale;
  const fit = Math.min((ZONE * 0.48) / w, 62 / h);
  if (scale > 1) scale = Math.max(1, Math.min(scale, (ZONE * 0.58) / (w * fit)));
  return { width: w * fit * scale, height: h * fit * scale };
}

/** Company logo › Size on documents: choose, see it beside the company name, saved at once. */
export default function LogoSizeSetting({ value, companyName, onSaved, onMessage }) {
  const [size, setSize] = useState(value || "medium");
  const [saving, setSaving] = useState(false);
  const [url, setUrl] = useState("");
  const [natural, setNatural] = useState({ w: 0, h: 0 });

  useEffect(() => { setSize(value || "medium"); }, [value]);
  useEffect(() => {
    let live = true;
    let objectUrl = "";
    getOfferPackageLogo()
      .then((res) => { if (live && res?.blob) { objectUrl = URL.createObjectURL(res.blob); setUrl(objectUrl); } })
      .catch(() => {});
    return () => { live = false; if (objectUrl) URL.revokeObjectURL(objectUrl); };
  }, []);

  const choose = async (next) => {
    if (next === size || saving) return;
    const before = size;
    setSize(next);
    setSaving(true);
    try {
      const res = await saveOfferPackageSettings({ logo_size: next });
      onSaved(res?.settings?.logo_size || next);
      onMessage({ tone: "ok", text: "Logo size saved. Documents generated from now on use it." });
    } catch (e) {
      setSize(before);
      onMessage({ tone: "error", text: e?.message || "The logo size could not be saved." });
    } finally {
      setSaving(false);
    }
  };

  const shown = letterheadLogoSize(natural.w, natural.h, size);
  return (
    <div className="rounded-2xl border border-gray-200 bg-gray-50/60 p-4">
      <fieldset disabled={saving}>
        <legend className="text-sm font-semibold text-gray-900">Logo size on documents</legend>
        <div className="mt-2 flex flex-wrap gap-2">
          {LOGO_SIZES.map((s) => (
            <label key={s.value} className={`cursor-pointer rounded-xl border px-4 py-2 text-sm font-medium focus-within:ring-2 focus-within:ring-blue-200 ${size === s.value
              ? "border-blue-600 bg-blue-50 text-blue-700" : "border-slate-200 bg-white text-slate-700 hover:bg-slate-50"}`}>
              <input type="radio" name="logo-size" value={s.value} checked={size === s.value} onChange={() => choose(s.value)} className="sr-only" />
              {s.label}
            </label>
          ))}
        </div>
      </fieldset>
      <p className="mt-2 text-xs text-gray-500">
        Used on offer letters and onboarding documents generated from now on; documents already sent are not changed. On a letter
        design you uploaded yourself, the logo never grows past the space it has there.
      </p>
      {url && (
        <div className="mt-3 overflow-x-auto rounded-xl border border-gray-200 bg-white p-3">
          <p className="mb-2 text-[11px] text-gray-400">Preview: top of an offer letter</p>
          <div className="flex items-center gap-3" style={{ width: ZONE * PX, height: 88 * PX }}>
            <img src={url} alt={`Company logo, ${size} size`} className="shrink-0"
              onLoad={(e) => setNatural({ w: e.currentTarget.naturalWidth, h: e.currentTarget.naturalHeight })}
              style={{ width: shown.width * PX, height: shown.height * PX }} />
            <span className="min-w-0 text-[11px] font-bold leading-tight text-gray-800">{companyName}</span>
          </div>
        </div>
      )}
    </div>
  );
}
