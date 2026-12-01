// Assets › Asset types: the organisation's own kinds of asset (beyond the common ones the Add Asset form lists), each with
// its usual category and tag prefix. Added here or straight from the Add Asset form ("New type"); removing one leaves the
// assets already made with that name as they are.
import { useCallback, useEffect, useState } from "react";
import { Loader2, Plus, Shapes, Trash2, X } from "lucide-react";
import { deleteAssetType, getAssetTypes } from "../../service/assetTypesService";
import { NewAssetTypePanel } from "../../components/AssetIdentityFields";
import { ASSET_TYPES } from "../../utils/assetChoices";
import { AssetGlyph, Pill } from "./assetsUi";

const inputCls = "w-full border border-slate-200 dark:border-[#334155] rounded-xl px-3 py-2 text-sm text-slate-800 dark:text-slate-100 bg-white dark:bg-[#0f172a] outline-none focus:ring-2 focus:ring-blue-300 focus:border-blue-400 transition";
const labelCls = "text-[11px] font-semibold text-slate-500 dark:text-slate-400 uppercase tracking-wide block mb-1";

export default function AssetTypesDialog({ categories = [], onClose, onChanged }) {
  const [types, setTypes] = useState(null);
  const [adding, setAdding] = useState(false);
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");

  const load = useCallback(async () => {
    try {
      const res = await getAssetTypes();
      setTypes(Array.isArray(res?.items) ? res.items : []);
    } catch (e) {
      setTypes([]);
      setError(e?.message || "Your asset types could not be loaded.");
    }
  }, []);
  useEffect(() => { load(); }, [load]);

  const remove = async (name) => {
    setBusy(name);
    setError("");
    try {
      await deleteAssetType(name);
      await load();
      onChanged?.();
    } catch (e) {
      setError(e?.message || "The asset type could not be removed.");
    } finally {
      setBusy("");
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4 backdrop-blur-sm" role="dialog" aria-label="Asset types">
      <div className="flex max-h-[90vh] w-full max-w-2xl flex-col overflow-hidden rounded-2xl bg-white shadow-2xl dark:bg-[#1e293b]">
        <div className="relative overflow-hidden bg-gradient-to-r from-[var(--zhr-band-from)] via-[var(--zhr-band-via)] to-[var(--zhr-band-to)] px-6 py-5 text-white">
          <div aria-hidden="true" className="pointer-events-none absolute -right-10 -top-16 h-40 w-40 rounded-full bg-blue-500/20 blur-2xl" />
          <div className="relative flex items-start justify-between gap-4">
            <div className="flex items-center gap-3">
              <span className="grid h-10 w-10 place-items-center rounded-xl bg-white/10 ring-1 ring-inset ring-white/15"><Shapes size={18} className="text-blue-200" /></span>
              <div>
                <h2 className="text-lg font-bold">Asset types</h2>
                <p className="text-xs text-slate-300">Add the kinds of asset your organisation keeps that are not in the standard list.</p>
              </div>
            </div>
            <button type="button" onClick={onClose} aria-label="Close" className="rounded-xl p-2 text-slate-300 hover:bg-white/10"><X size={18} /></button>
          </div>
        </div>

        <div className="space-y-5 overflow-y-auto p-6">
          {error && <p role="alert" className="rounded-xl border border-red-200 bg-red-50 px-4 py-2.5 text-sm text-red-700 dark:border-red-800 dark:bg-red-900/30 dark:text-red-300">{error}</p>}

          {adding ? (
            <NewAssetTypePanel idPrefix="types-dialog" categories={categories} inputCls={inputCls} labelCls={labelCls}
              onCancel={() => setAdding(false)} onSaved={async () => { setAdding(false); await load(); onChanged?.(); }} />
          ) : (
            <button type="button" onClick={() => setAdding(true)}
              className="flex w-full items-center justify-center gap-2 rounded-2xl border-2 border-dashed border-blue-200 bg-blue-50/40 px-4 py-4 text-sm font-semibold text-blue-700 transition hover:border-blue-300 hover:bg-blue-50 dark:border-blue-900 dark:bg-blue-900/10 dark:text-blue-300">
              <Plus size={16} aria-hidden="true" />Add an asset type
            </button>
          )}

          <section>
            <div className="mb-2 flex items-center justify-between">
              <h3 className="text-sm font-bold text-slate-800 dark:text-slate-100">Your organisation's types</h3>
              {types && <Pill tone="blue">{types.length}</Pill>}
            </div>
            {types === null ? (
              <div className="flex items-center gap-2 py-6 text-sm text-slate-400"><Loader2 size={16} className="animate-spin" />Loading…</div>
            ) : types.length === 0 ? (
              <p className="rounded-xl bg-slate-50 px-4 py-5 text-center text-sm text-slate-500 dark:bg-slate-800/50 dark:text-slate-400">
                None yet. Types you add here, or with “New type” in the Add Asset form, are listed for everyone adding assets.
              </p>
            ) : (
              <ul className="divide-y divide-slate-100 overflow-hidden rounded-xl border border-slate-200 dark:divide-[#334155] dark:border-[#334155]">
                {types.map((t) => (
                  <li key={t.name} className="flex items-center gap-3 px-4 py-3">
                    <AssetGlyph name={t.name} category={t.category} size="sm" />
                    <div className="min-w-0 flex-1">
                      <p className="truncate text-sm font-semibold text-slate-800 dark:text-slate-100">{t.name}</p>
                      <p className="truncate text-xs text-slate-400">{t.category || "No category"}</p>
                    </div>
                    <span className="rounded-lg bg-amber-50 px-2 py-0.5 font-mono text-xs font-semibold text-amber-700 dark:bg-amber-900/30 dark:text-amber-300">{t.prefix}-0001</span>
                    <button type="button" onClick={() => remove(t.name)} disabled={Boolean(busy)} aria-label={`Remove ${t.name}`}
                      title="Remove from the list (assets keep their name)"
                      className="rounded-lg p-1.5 text-red-500 transition hover:bg-red-50 disabled:opacity-40 dark:hover:bg-red-900/30">
                      {busy === t.name ? <Loader2 size={14} className="animate-spin" /> : <Trash2 size={14} />}
                    </button>
                  </li>
                ))}
              </ul>
            )}
          </section>

          <details className="group rounded-xl border border-slate-200 dark:border-[#334155]">
            <summary className="cursor-pointer select-none px-4 py-3 text-sm font-semibold text-slate-700 dark:text-slate-200">
              Standard types <span className="font-normal text-slate-400">({ASSET_TYPES.length}, always listed)</span>
            </summary>
            <div className="flex flex-wrap gap-1.5 border-t border-slate-100 px-4 py-3 dark:border-[#334155]">
              {ASSET_TYPES.map((t) => <Pill key={t.name} tone="gray" title={`${t.category} · ${t.prefix}`}>{t.name}</Pill>)}
            </div>
          </details>
        </div>
      </div>
    </div>
  );
}
