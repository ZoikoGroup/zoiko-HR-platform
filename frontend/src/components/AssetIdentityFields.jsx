/**
 * components/AssetIdentityFields.jsx
 * ----------------------------------
 * Name, category and asset tag of an asset, for the Add / Edit Asset forms on the Org Admin Assets page and the HR
 * Assets catalog. Name and category are searchable dropdowns: the organisation's own asset types (Assets › Asset types),
 * the names it already uses and the common ones in utils/assetChoices.js. Anything else can be typed ("Use …"), or saved
 * as a new asset type with "New type" so it is in the list next time. Choosing a name fills an empty category with the
 * type's usual one and an empty tag with the next free tag for the type (LAP-0003), which "Suggest" can also do.
 *
 * value: { name, category, assetTag }   onChange(patch)   errors: { name?, assetTag? }
 */
import { useEffect, useState } from "react";
import { Check, Loader2, Plus, Sparkles, Wand2, X } from "lucide-react";
import SearchableSelect from "./SearchableSelect";
import { assetNameOptions, assetType, categoryOptions, suggestPrefix, tagPrefix } from "../utils/assetChoices";
import { getNextAssetTag, getOrgAssetNames } from "../service/hrService";
import { createAssetType, getAssetTypes } from "../service/assetTypesService";

export default function AssetIdentityFields({
  value, onChange, errors = {}, categories = [], idPrefix = "asset", inputCls = "", labelCls = "", gridCls = "grid grid-cols-1 gap-4 sm:grid-cols-2",
  allowNewType = true,
}) {
  const [orgNames, setOrgNames] = useState([]);
  const [customTypes, setCustomTypes] = useState([]);
  const [suggesting, setSuggesting] = useState(false);
  const [tagError, setTagError] = useState("");
  const [creating, setCreating] = useState(false);

  useEffect(() => {
    let live = true;
    getOrgAssetNames()
      .then((res) => { if (live) setOrgNames((res?.items || []).map((t) => t.name)); })
      .catch(() => {});
    Promise.resolve()
      .then(() => getAssetTypes())
      .then((res) => { if (live) setCustomTypes(Array.isArray(res?.items) ? res.items : []); })
      .catch(() => {});
    return () => { live = false; };
  }, []);

  const suggestTag = async (name = value.name, types = customTypes) => {
    setSuggesting(true);
    setTagError("");
    try {
      const res = await getNextAssetTag(tagPrefix(name, types));
      if (res?.asset_tag) onChange({ assetTag: res.asset_tag });
    } catch (e) {
      setTagError(e?.message || "A tag could not be suggested; type one.");
    } finally {
      setSuggesting(false);
    }
  };

  const chooseName = (name, types = customTypes) => {
    const patch = { name };
    const known = assetType(name, types);
    if (known?.category && !value.category) patch.category = known.category;
    onChange(patch);
    if (name && !String(value.assetTag || "").trim()) suggestTag(name, types);
  };

  const typeSaved = (type) => {
    const types = [...customTypes.filter((t) => t.name.toLowerCase() !== type.name.toLowerCase()), type];
    setCustomTypes(types);
    setCreating(false);
    chooseName(type.name, types);
  };

  const err = (k) => errors[k] && <p id={`${idPrefix}-${k}-error`} className="mt-1 text-xs text-red-500">{errors[k]}</p>;
  return (
    <>
      <div className={gridCls}>
        <div>
          <div className="flex items-center justify-between gap-2">
            <label htmlFor={`${idPrefix}-name`} className={labelCls}>Name *</label>
            {allowNewType && !creating && (
              <button type="button" onClick={() => setCreating(true)}
                className="mb-1.5 inline-flex items-center gap-1 rounded-full bg-blue-50 px-2 py-0.5 text-[11px] font-semibold text-blue-700 ring-1 ring-inset ring-blue-200 hover:bg-blue-100 dark:bg-blue-900/30 dark:text-blue-300 dark:ring-blue-800">
                <Plus size={11} aria-hidden="true" />New type
              </button>
            )}
          </div>
          <SearchableSelect id={`${idPrefix}-name`} value={value.name} onChange={(n) => chooseName(n)} allowCustom
            options={assetNameOptions(orgNames, customTypes)} placeholder="Select or type an asset" searchLabel="Search asset types"
            searchPlaceholder="Search or type a new asset…" listLabel="Asset types"
            invalid={!!errors.name} describedBy={errors.name ? `${idPrefix}-name-error` : undefined}
            className={`${inputCls} ${errors.name ? "border-red-300" : ""}`} />
          {err("name")}
          {!creating && !errors.name && (
            <p className="mt-1 text-xs text-slate-600 dark:text-slate-400">Not in the list? Type it and choose “Use …”, or add it with New type.</p>
          )}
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
              className="inline-flex shrink-0 items-center gap-1 rounded-xl border border-slate-300 px-2.5 text-xs font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-50 dark:border-[#334155] dark:text-slate-300">
              {suggesting ? <Loader2 size={13} className="animate-spin" /> : <Wand2 size={13} />}Suggest
            </button>
          </div>
          {err("assetTag")}
          {tagError && <p className="mt-1 text-xs text-amber-600">{tagError}</p>}
        </div>
      </div>
      {creating && (
        <NewAssetTypePanel idPrefix={idPrefix} categories={categories} inputCls={inputCls} labelCls={labelCls}
          onCancel={() => setCreating(false)} onSaved={typeSaved} />
      )}
      <div>
        <label htmlFor={`${idPrefix}-category`} className={labelCls}>Category</label>
        <SearchableSelect id={`${idPrefix}-category`} value={value.category} onChange={(category) => onChange({ category })}
          allowCustom allowEmpty emptyLabel="No category" options={categoryOptions(categories, value.category)}
          placeholder="Select or type a category" searchLabel="Search categories" searchPlaceholder="Search or type a new category…"
          listLabel="Categories" className={inputCls} />
        <p className="mt-1 text-xs text-slate-600 dark:text-slate-400">A new category is added to your organisation's list when the asset is saved.</p>
      </div>
    </>
  );
}

/**
 * Add one of the organisation's own asset types (name, usual category, tag prefix) without leaving the asset form. It is
 * saved for everyone in the organisation and chosen for this asset straight away.
 */
export function NewAssetTypePanel({ idPrefix = "asset", categories = [], inputCls = "", labelCls = "", onCancel, onSaved, initialName = "" }) {
  const [name, setName] = useState(initialName);
  const [category, setCategory] = useState("");
  const [prefix, setPrefix] = useState("");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const id = `${idPrefix}-newtype`;
  const shownPrefix = prefix || suggestPrefix(name);

  const save = async () => {
    if (name.trim().length < 2) { setError("Give the asset type a name of at least 2 characters."); return; }
    setSaving(true);
    setError("");
    try {
      const saved = await createAssetType({ name: name.trim(), category: category || null, prefix: shownPrefix });
      onSaved?.(saved && saved.name ? saved : { name: name.trim(), category: category || null, prefix: shownPrefix });
    } catch (e) {
      setError(e?.message || "The asset type could not be saved.");
    } finally {
      setSaving(false);
    }
  };
  const enter = (e) => { if (e.key === "Enter") { e.preventDefault(); save(); } };   // never submits the asset form

  return (
    <div role="group" aria-labelledby={`${id}-title`}
      className="relative overflow-hidden rounded-2xl border border-blue-200 bg-gradient-to-br from-blue-50 via-white to-indigo-50 p-4 dark:border-blue-900 dark:from-[#0f1d3a] dark:via-[#0f172a] dark:to-[#141a3a]">
      <div aria-hidden="true" className="pointer-events-none absolute -right-8 -top-8 h-24 w-24 rounded-full bg-blue-200/40 blur-2xl" />
      <div className="relative mb-3 flex items-start justify-between gap-3">
        <div className="flex items-center gap-2.5">
          <span className="grid h-8 w-8 place-items-center rounded-xl bg-blue-600 text-white shadow-sm"><Sparkles size={15} aria-hidden="true" /></span>
          <div>
            <p id={`${id}-title`} className="text-sm font-bold text-slate-800 dark:text-slate-100">New asset type</p>
            <p className="text-[11px] text-slate-500 dark:text-slate-400">Saved for your organisation and listed next time.</p>
          </div>
        </div>
        <button type="button" onClick={onCancel} aria-label="Close new asset type"
          className="rounded-lg p-1 text-slate-400 hover:bg-white/70 hover:text-slate-600 dark:hover:bg-slate-700"><X size={15} /></button>
      </div>
      <div className="relative grid grid-cols-1 gap-3 sm:grid-cols-[1.4fr_1.2fr_0.7fr]">
        <div>
          <label htmlFor={`${id}-name`} className={labelCls}>Type name</label>
          <input id={`${id}-name`} type="text" value={name} autoFocus maxLength={100} placeholder="e.g. Projector"
            onChange={(e) => setName(e.target.value)} onKeyDown={enter} className={`${inputCls} w-full`} />
        </div>
        <div>
          <label htmlFor={`${id}-category`} className={labelCls}>Usual category</label>
          <SearchableSelect id={`${id}-category`} value={category} onChange={setCategory} allowCustom allowEmpty emptyLabel="No category"
            options={categoryOptions(categories, category)} placeholder="Choose or type" searchLabel="Search categories"
            searchPlaceholder="Search or type a category…" listLabel="Categories" className={inputCls} />
        </div>
        <div>
          <label htmlFor={`${id}-prefix`} className={labelCls}>Tag prefix</label>
          <input id={`${id}-prefix`} type="text" value={shownPrefix} maxLength={6}
            onChange={(e) => setPrefix(e.target.value.replace(/[^A-Za-z0-9]/g, "").toUpperCase())} onKeyDown={enter}
            className={`${inputCls} w-full font-mono uppercase`} />
        </div>
      </div>
      <div className="relative mt-3 flex flex-wrap items-center justify-between gap-2">
        <p className="text-[11px] text-slate-500 dark:text-slate-400">Tags will look like <span className="font-mono font-semibold text-amber-600">{shownPrefix}-0001</span></p>
        <div className="flex gap-2">
          <button type="button" onClick={onCancel} disabled={saving}
            className="rounded-xl border border-slate-200 bg-white px-3 py-1.5 text-xs font-semibold text-slate-600 hover:bg-slate-50 dark:border-[#334155] dark:bg-transparent dark:text-slate-300">Cancel</button>
          <button type="button" onClick={save} disabled={saving}
            className="inline-flex items-center gap-1.5 rounded-xl bg-blue-600 px-3 py-1.5 text-xs font-semibold text-white shadow-sm hover:bg-blue-700 disabled:bg-blue-400">
            {saving ? <Loader2 size={13} className="animate-spin" /> : <Check size={13} />}Save type
          </button>
        </div>
      </div>
      {error && <p role="alert" className="relative mt-2 text-xs text-red-600">{error}</p>}
    </div>
  );
}
