/**
 * Billing currencies (Super Admin BUG-01): one list for plans, discounts and the invoice filter, loaded from
 * GET /billing/currencies (a platform setting), searchable by code or name. ManageCurrencies lets a Super Admin add or remove
 * currencies without a code change.
 */
import { useCallback, useEffect, useMemo, useState } from "react";
import { Loader2, Plus, X } from "lucide-react";
import SearchableSelect from "../SearchableSelect";
import { billingService } from "../../service/billingService";

const FALLBACK = [{ code: "USD", name: "US Dollar" }, { code: "EUR", name: "Euro" }, { code: "GBP", name: "British Pound" },
  { code: "AED", name: "UAE Dirham" }, { code: "INR", name: "Indian Rupee" }];

let cache = null;
export function useBillingCurrencies() {
  const [data, setData] = useState(cache || { enabled: FALLBACK, all: FALLBACK });
  const [loading, setLoading] = useState(!cache);
  const reload = useCallback(() => {
    setLoading(true);
    // A failure of any kind (even a service without getCurrencies) keeps the built-in list.
    return Promise.resolve()
      .then(() => billingService.getCurrencies())
      .then((res) => { if (res?.enabled?.length) { cache = res; setData(res); } return res; })
      .catch(() => null)
      .finally(() => setLoading(false));
  }, []);
  useEffect(() => { if (!cache) reload(); }, [reload]);
  const update = useCallback((res) => { cache = res; setData(res); }, []);
  return { enabled: data.enabled, all: data.all, loading, reload, update };
}

export const currencyOptions = (list) => list.map((c) => ({ value: c.code, label: `${c.code} — ${c.name}`, display: c.code, keywords: [c.name] }));

/** A searchable currency dropdown. `value` that is no longer on the list (an older record) is still shown. */
export default function CurrencyPicker({ id, value, onChange, allowEmpty = false, emptyLabel = "All currencies", className = "", ariaLabel = "Currency" }) {
  const { enabled } = useBillingCurrencies();
  const options = useMemo(() => {
    const opts = currencyOptions(enabled);
    if (value && !opts.some((o) => o.value === value)) opts.unshift({ value, label: `${value} (no longer offered)`, display: value });
    return opts;
  }, [enabled, value]);
  return (
    <SearchableSelect id={id} value={value || ""} onChange={(v) => onChange(v)} options={options} allowEmpty={allowEmpty} emptyLabel={emptyLabel}
      ariaLabel={ariaLabel} searchPlaceholder="Search by code or name" noMatchText="No billing currency matches. Add it under Currencies."
      className={className || "w-full rounded-xl border border-slate-200 bg-white py-2.5 px-4 text-sm text-slate-800 text-left"} />
  );
}

/** Super Admin: the currencies plans can be priced in. */
export function ManageCurrencies({ onClose }) {
  const { enabled, all, update } = useBillingCurrencies();
  const [codes, setCodes] = useState(() => enabled.map((c) => c.code));
  const [adding, setAdding] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const name = (code) => all.find((c) => c.code === code)?.name || code;
  const addable = useMemo(() => currencyOptions(all.filter((c) => !codes.includes(c.code))), [all, codes]);
  const save = async () => {
    setBusy(true); setError("");
    try { update(await billingService.saveCurrencies(codes)); onClose?.(); }
    catch (e) { setError(e?.message || "The currencies could not be saved."); }
    finally { setBusy(false); }
  };
  return (
    <div role="dialog" aria-modal="true" aria-labelledby="billing-currencies-title" className="fixed inset-0 z-[60] flex items-center justify-center bg-slate-900/40 p-4">
      <div className="w-full max-w-lg rounded-2xl bg-white shadow-xl">
        <div className="flex items-center justify-between border-b border-slate-100 px-5 py-4">
          <h2 id="billing-currencies-title" className="text-base font-bold text-slate-900">Billing currencies</h2>
          <button type="button" onClick={onClose} aria-label="Close" className="rounded-lg p-1.5 text-slate-400 hover:bg-slate-100"><X size={16} /></button>
        </div>
        <div className="space-y-4 px-5 py-4">
          <p className="text-sm text-slate-600">Plans and discounts can be priced in these currencies. Add any ISO currency; one a plan still uses cannot be removed.</p>
          <ul className="flex flex-wrap gap-2" aria-label="Billing currencies">
            {codes.map((c) => (
              <li key={c} className="inline-flex items-center gap-1 rounded-full bg-slate-100 px-3 py-1 text-xs font-semibold text-slate-700" title={name(c)}>
                {c}
                <button type="button" aria-label={`Remove ${c}`} disabled={codes.length === 1} onClick={() => setCodes((x) => x.filter((y) => y !== c))}
                  className="rounded-full p-0.5 text-slate-400 hover:bg-slate-200 hover:text-slate-700 disabled:opacity-40"><X size={12} /></button>
              </li>
            ))}
          </ul>
          <div className="flex gap-2">
            <div className="flex-1">
              <SearchableSelect id="add-billing-currency" value={adding} onChange={setAdding} options={addable} placeholder="Find a currency to add…"
                ariaLabel="Currency to add" searchPlaceholder="Search by code or name"
                className="w-full rounded-xl border border-slate-200 bg-white py-2 px-3 text-sm text-left" />
            </div>
            <button type="button" disabled={!adding} onClick={() => { setCodes((x) => [...x, adding]); setAdding(""); }}
              className="inline-flex items-center gap-1 rounded-xl border border-slate-200 px-3 py-2 text-sm font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-50"><Plus size={14} /> Add</button>
          </div>
          {error && <p role="alert" className="rounded-xl bg-red-50 px-3 py-2 text-sm text-red-700">{error}</p>}
        </div>
        <div className="flex justify-end gap-2 border-t border-slate-100 px-5 py-3">
          <button type="button" onClick={onClose} className="rounded-xl border border-slate-200 px-4 py-2 text-sm font-semibold text-slate-600">Cancel</button>
          <button type="button" onClick={save} disabled={busy} className="inline-flex items-center gap-2 rounded-xl bg-blue-600 px-4 py-2 text-sm font-semibold text-white hover:bg-blue-700 disabled:opacity-60">
            {busy && <Loader2 size={14} className="animate-spin" />} Save currencies
          </button>
        </div>
      </div>
    </div>
  );
}
