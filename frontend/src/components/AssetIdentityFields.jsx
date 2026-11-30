/**
 * components/AssetIdentityFields.jsx
 * ----------------------------------
 * Name, category and asset tag of an asset, for the Add / Edit Asset forms on the Org Admin Assets page and the HR
 * Assets catalog. Name and category are searchable dropdowns (the organisation's own names and categories plus the
 * common ones in utils/assetChoices.js; anything else can be typed). Choosing a name fills an empty category with the
 * type's usual one and an empty tag with the next free tag for the type (LAP-0003), which "Suggest" can also do.
 *
 * value: { name, category, assetTag }   onChange(patch)   errors: { name?, assetTag? }
 */
import { useEffect, useState } from "react";
import { Loader2, Wand2 } from "lucide-react";
import SearchableSelect from "./SearchableSelect";
import { assetNameOptions, assetType, categoryOptions, tagPrefix } from "../utils/assetChoices";
import { getNextAssetTag, getOrgAssetNames } from "../service/hrService";

export default function AssetIdentityFields({
  value, onChange, errors = {}, categories = [], idPrefix = "asset", inputCls = "", labelCls = "", gridCls = "grid grid-cols-1 gap-4 sm:grid-cols-2",
}) {
  const [orgNames, setOrgNames] = useState([]);
  const [suggesting, setSuggesting] = useState(false);
  const [tagError, setTagError] = useState("");

  useEffect(() => {
    let live = true;
    getOrgAssetNames()
      .then((res) => { if (live) setOrgNames((res?.items || []).map((t) => t.name)); })
      .catch(() => {});
    return () => { live = false; };
  }, []);

  const suggestTag = async (name = value.name) => {
    setSuggesting(true);
    setTagError("");
    try {
      const res = await getNextAssetTag(tagPrefix(name));
      if (res?.asset_tag) onChange({ assetTag: res.asset_tag });
    } catch (e) {
      setTagError(e?.message || "A tag could not be suggested; type one.");
    } finally {
      setSuggesting(false);
    }
  };

  const chooseName = (name) => {
    const patch = { name };
    const known = assetType(name);
    if (known && !value.category) patch.category = known.category;
    onChange(patch);
    if (name && !String(value.assetTag || "").trim()) suggestTag(name);
  };

  const err = (k) => errors[k] && <p id={`${idPrefix}-${k}-error`} className="mt-1 text-xs text-red-500">{errors[k]}</p>;
  return (
    <>
      <div className={gridCls}>
        <div>
          <label htmlFor={`${idPrefix}-name`} className={labelCls}>Name *</label>
          <SearchableSelect id={`${idPrefix}-name`} value={value.name} onChange={chooseName} allowCustom
            options={assetNameOptions(orgNames)} placeholder="Select or type an asset" searchLabel="Search asset types"
            searchPlaceholder="Search or type a new asset…" listLabel="Asset types"
            invalid={!!errors.name} describedBy={errors.name ? `${idPrefix}-name-error` : undefined}
            className={`${inputCls} ${errors.name ? "border-red-300" : ""}`} />
          {err("name")}
        </div>
        <div>
          <label htmlFor={`${idPrefix}-tag`} className={labelCls}>Asset Tag *</label>
          <div className="flex gap-2">
            <input id={`${idPrefix}-tag`} type="text" value={value.assetTag} placeholder="e.g. LAP-0001"
              onChange={(e) => onChange({ assetTag: e.target.value })} aria-invalid={errors.assetTag ? "true" : undefined}
              aria-describedby={errors.assetTag ? `${idPrefix}-assetTag-error` : undefined}
              className={`${inputCls} min-w-0 flex-1 ${errors.assetTag ? "border-red-300" : ""}`} />
            <button type="button" onClick={() => suggestTag()} disabled={suggesting || !value.name}
              title={value.name ? "Suggest the next free tag" : "Choose the asset first"}
              className="inline-flex shrink-0 items-center gap-1 rounded-xl border border-slate-200 px-2.5 text-xs font-semibold text-slate-600 hover:bg-slate-50 disabled:opacity-50 dark:border-[#334155] dark:text-slate-300">
              {suggesting ? <Loader2 size={13} className="animate-spin" /> : <Wand2 size={13} />}Suggest
            </button>
          </div>
          {err("assetTag")}
          {tagError && <p className="mt-1 text-xs text-amber-600">{tagError}</p>}
        </div>
      </div>
      <div>
        <label htmlFor={`${idPrefix}-category`} className={labelCls}>Category</label>
        <SearchableSelect id={`${idPrefix}-category`} value={value.category} onChange={(category) => onChange({ category })}
          allowCustom allowEmpty emptyLabel="No category" options={categoryOptions(categories, value.category)}
          placeholder="Select or type a category" searchLabel="Search categories" searchPlaceholder="Search or type a new category…"
          listLabel="Categories" className={inputCls} />
        <p className="mt-1 text-[11px] text-slate-400">A new category is added to your organisation's list when the asset is saved.</p>
      </div>
    </>
  );
}
