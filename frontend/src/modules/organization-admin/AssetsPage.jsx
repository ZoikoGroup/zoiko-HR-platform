import { useState, useEffect, useRef, useCallback } from "react";
import AssetIdentityFields from "../../components/AssetIdentityFields";
import AssetTypesDialog from "./AssetTypesDialog";
import {
  AssetGlyph, AssetsShell, EmptyState, HeaderButton, Notice, PersonChip, Pill, SectionCard, StatTile, StatusBadge,
  StatusDistribution, thCls, toolbarInput, toolbarSelect,
} from "./assetsUi";
import { employeeName, employeeInitials, employeeEmail } from "../../utils/fieldAccess";
import {
  getAssets, createAsset, getAssetCategories, getAssetDashboard, assignAsset,
} from "../../service/hrService";
import { PAGE_SIZE, Pager, useDebounced, useEmployeeOptions } from "./assetPickers";
import {
  EditAssetDialog, DeleteAssetDialog, ReturnAssetDialog, CategoryManagerDialog,
} from "./AssetActionDialogs";
import {
  Package, Search, Plus, X, Loader2, CheckCircle, AlertCircle, User, ChevronDown,
  Pencil, Trash2, Undo2, Tags, Boxes, Shapes, UserCheck, PackageCheck, PackagePlus, Wrench, Layers,
} from "lucide-react";

const STATUS_OPTIONS = ["available", "assigned", "maintenance", "retired", "lost"];
// A new asset starts without a holder in one of these states; choosing an employee makes it "assigned" on the server.
const CREATE_STATUS_OPTIONS = ["available", "maintenance", "retired", "lost"];
const CONDITION_OPTIONS = ["new", "good", "fair", "poor", "damaged"];

const initialForm = {
  name: "", assetTag: "", category: "",
  status: "available", condition: "new",
  notes: "", employee_id: "",
};

export default function OrgAdminAssetsPage() {
  const [assets, setAssets] = useState([]);
  const [total, setTotal] = useState(0);
  const [page, setPage] = useState(1);
  const [counts, setCounts] = useState(null);
  const [categories, setCategories] = useState([]);          // names, for the selects
  const [categoryRows, setCategoryRows] = useState([]);      // {id, name, ...}, for the category manager
  const [action, setAction] = useState(null);                // { kind: "edit" | "delete" | "return", asset } | { kind: "categories" }
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [search, setSearch] = useState("");
  const [statusFilter, setStatusFilter] = useState("");
  const [selectedEmployee, setSelectedEmployee] = useState(null);
  const [showModal, setShowModal] = useState(false);
  const [form, setForm] = useState({ ...initialForm });
  const [formErrors, setFormErrors] = useState({});
  const [submitting, setSubmitting] = useState(false);
  const settledSearch = useDebounced(search);
  const employeeId = selectedEmployee?.id;
  const latest = useRef(0);

  // One page at a time from the server; search, status and holder are filtered there, not in the browser.
  const fetchAssets = useCallback(async () => {
    const mine = ++latest.current;             // a slower, older answer never overwrites a newer one
    setLoading(true);
    try {
      const data = await getAssets({
        page,
        per_page: PAGE_SIZE,
        search: settledSearch.trim() || undefined,
        status: statusFilter || undefined,
        employee_id: employeeId || undefined,
      });
      if (mine !== latest.current) return;
      setAssets(data?.items || []);
      setTotal(data?.total ?? 0);
    } catch (err) {
      if (mine !== latest.current) return;
      setError(`Assets: ${err.message || "failed to load"}`);
      setAssets([]);
      setTotal(0);
    } finally {
      if (mine === latest.current) setLoading(false);
    }
  }, [page, settledSearch, statusFilter, employeeId]);

  // The cards count every asset in the organization (the asset dashboard), not the rows on this page.
  const fetchCounts = useCallback(async () => {
    try {
      setCounts(await getAssetDashboard());
    } catch {
      setCounts(null);
    }
  }, []);

  useEffect(() => { fetchAssets(); }, [fetchAssets]);
  useEffect(() => { fetchCounts(); }, [fetchCounts]);
  const loadCategories = useCallback(async () => {
    try {
      const catData = await getAssetCategories();
      const cats = Array.isArray(catData) ? catData : catData?.items || catData?.data || [];
      setCategoryRows(cats);
      setCategories(cats.map((c) => c.name));
    } catch (e) {
      setError(`Categories: ${e.message}`);
    }
  }, []);
  useEffect(() => { loadCategories(); }, [loadCategories]);
  useEffect(() => { setPage(1); }, [settledSearch, statusFilter, employeeId]);

  const refresh = async () => { await Promise.all([fetchAssets(), fetchCounts()]); };

  const openCreate = () => {
    setForm({ ...initialForm });
    setFormErrors({});
    setShowModal(true);
  };

  const validate = (d) => {
    const e = {};
    if (!d.name?.trim()) e.name = "Name is required";
    if (!d.assetTag?.trim()) e.assetTag = "Asset tag is required";
    return e;
  };

  const handleSubmit = async (e) => {
    e.preventDefault();
    const errors = validate(form);
    setFormErrors(errors);
    if (Object.keys(errors).length > 0) return;
    setSubmitting(true);
    try {
      // One call: with an employee the server creates the asset already assigned to them, or creates nothing at all.
      const payload = {
        name: form.name.trim(),
        asset_tag: form.assetTag.trim(),
        category: form.category || null,
        // Serial number, purchase date and price are not collected here: the server assigns the serial from the tag.
        status: form.employee_id ? "assigned" : form.status,
        condition: form.condition,
        notes: form.notes || null,
        employee_id: form.employee_id ? parseInt(form.employee_id, 10) : null,
      };
      await createAsset(payload);
      setShowModal(false);
      await Promise.all([refresh(), loadCategories()]);     // a new category typed in the form is now on the list
    } catch (err) {
      setFormErrors({ submit: err?.status === 429
        ? "Too many assets were added in a short time. Wait a few minutes and save again."
        : err.message || "Failed to save asset" });
    } finally {
      setSubmitting(false);
    }
  };

  // Resolves to null on success, or the server's message (shown inside the Assign dropdown).
  const handleAssign = async (assetId, employeeId) => {
    try {
      await assignAsset(assetId, { employee_id: parseInt(employeeId, 10) });
    } catch (err) {
      return err.message || "Failed to assign asset";
    }
    await refresh();
    return null;
  };

  const closeAction = () => setAction(null);
  const afterAction = async () => { setAction(null); await refresh(); };

  const filtering = Boolean(settledSearch.trim() || statusFilter || employeeId);
  const cardValue = (v) => (v === undefined || v === null ? undefined : v);
  const totalAssets = counts?.total_assets;
  const utilisation = typeof totalAssets === "number" && totalAssets > 0
    ? `${Math.round(((counts?.assigned_count || 0) / totalAssets) * 100)}%` : "—";
  const toggleStatus = (s) => setStatusFilter((cur) => (cur === s ? "" : s));

  return (
    <AssetsShell page="Inventory" title="Assets" icon={Boxes}
      subtitle="Manage your organization's assets and assign them to employees"
      highlights={[
        { label: "In use", value: utilisation },
        { label: "Categories set up", value: categories.length || "—" },
        { label: "Added in 30 days", value: counts?.recently_added ?? "—" },
      ]}
      actions={(
        <>
          <HeaderButton icon={Shapes} onClick={() => setAction({ kind: "types" })}>Asset types</HeaderButton>
          <HeaderButton icon={Tags} onClick={() => setAction({ kind: "categories" })}>Categories</HeaderButton>
          <HeaderButton icon={Plus} primary onClick={openCreate}>Add Asset</HeaderButton>
        </>
      )}>

      {error && <Notice tone="red" icon={AlertCircle} onClose={() => setError(null)}>{error}</Notice>}

      <div className="grid grid-cols-2 gap-3 sm:gap-4 xl:grid-cols-4">
        <StatTile label="Total Assets" value={cardValue(totalAssets)} icon={Package} tone="slate" testId="count-total"
          hint="every asset the organization holds" active={!statusFilter && !filtering}
          onClick={() => { setStatusFilter(""); setSearch(""); setSelectedEmployee(null); }}
          title="Show every asset (clears the status, search and employee filters)" />
        <StatTile label="Assigned" value={cardValue(counts?.assigned_count)} of={totalAssets} icon={UserCheck} tone="blue"
          testId="count-assigned" onClick={() => toggleStatus("assigned")} active={statusFilter === "assigned"} />
        <StatTile label="Available" value={cardValue(counts?.available_count)} of={totalAssets} icon={PackageCheck} tone="green"
          testId="count-available" onClick={() => toggleStatus("available")} active={statusFilter === "available"} />
        <StatTile label="In maintenance" value={cardValue(counts?.maintenance_count)} of={totalAssets} icon={Wrench} tone="amber"
          testId="count-maintenance" onClick={() => toggleStatus("maintenance")} active={statusFilter === "maintenance"} />
      </div>

      {Array.isArray(counts?.status_breakdown) && counts.status_breakdown.some((r) => r?.count > 0) && (
        <SectionCard title="Where your assets are" subtitle="Every asset by status. Pick one to filter the inventory."
          icon={Layers} bodyClass="p-5">
          <StatusDistribution breakdown={counts.status_breakdown} total={totalAssets} onPick={setStatusFilter} active={statusFilter} />
        </SectionCard>
      )}

      <SectionCard title="Inventory" icon={Package}
        subtitle={loading && assets.length === 0 ? "Loading…" : `${total} asset${total === 1 ? "" : "s"}${filtering ? " match your filters" : ""}`}
        actions={(
          <>
            <div className="relative w-full min-w-[200px] sm:w-64">
              <Search size={14} className="absolute left-3 top-1/2 -translate-y-1/2 text-slate-400" aria-hidden="true" />
              <input type="text" placeholder="Search by name, tag, serial..." aria-label="Search assets"
                value={search} onChange={(e) => setSearch(e.target.value)} className={toolbarInput} />
            </div>
            <select value={statusFilter} onChange={(e) => setStatusFilter(e.target.value)} aria-label="Filter by status" className={toolbarSelect}>
              <option value="">All statuses</option>
              {STATUS_OPTIONS.map((v) => (<option key={v} value={v}>{v.charAt(0).toUpperCase() + v.slice(1)}</option>))}
            </select>
            <EmployeeFilter value={selectedEmployee} onChange={setSelectedEmployee} />
            {filtering && (
              <button type="button" onClick={() => { setSearch(""); setStatusFilter(""); setSelectedEmployee(null); }}
                className="inline-flex items-center gap-1 rounded-xl px-2.5 py-2 text-xs font-semibold text-slate-500 transition hover:bg-slate-100 hover:text-red-500 dark:hover:bg-slate-700">
                <X size={13} aria-hidden="true" />Clear filters
              </button>
            )}
          </>
        )}
        footer={assets.length > 0 ? <Pager page={page} total={total} onPage={setPage} label="assets" /> : null}>
        {loading && assets.length === 0 ? (
          <div className="flex items-center justify-center py-20">
            <Loader2 className="h-6 w-6 animate-spin text-blue-500" />
            <span className="ml-3 text-sm font-medium text-slate-500 dark:text-slate-400">Loading assets...</span>
          </div>
        ) : assets.length === 0 ? (
          filtering ? (
            <EmptyState icon={Search} title="No assets match your search.">Try another name or tag, or clear the filters.</EmptyState>
          ) : (
            <EmptyState icon={PackagePlus} title="No assets yet. Add your first asset."
              action={<button type="button" onClick={openCreate} className="inline-flex items-center gap-2 rounded-xl bg-blue-600 px-4 py-2 text-sm font-semibold text-white shadow-sm hover:bg-blue-700"><Plus size={15} />New asset</button>}>
              Laptops, phones, ID cards, furniture: anything your people use. Types not in the list can be added too.
            </EmptyState>
          )
        ) : (
          <div className="overflow-x-auto">
            <table className="min-w-full divide-y divide-slate-100 dark:divide-[#334155]">
              <thead className="bg-slate-50/60 dark:bg-slate-800/40">
                <tr>
                  <th className={thCls}>Asset</th>
                  <th className={thCls}>Tag</th>
                  <th className={thCls}>Category</th>
                  <th className={thCls}>Assigned To</th>
                  <th className={thCls}>Status</th>
                  <th className={`${thCls} text-right`}>Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 dark:divide-[#334155]">
                {assets.map((a) => {
                  const status = a.status || "available";
                  const empName = a.employeeName || a.employee_name || "";
                  const name = a.name || a.itemName || "-";
                  const condition = a.condition || "";
                  return (
                    <tr key={a.id} className="group transition hover:bg-blue-50/40 dark:hover:bg-slate-700/30">
                      <td className="px-5 py-3">
                        <div className="flex items-center gap-3">
                          <AssetGlyph name={name} category={a.category} />
                          <div className="min-w-0">
                            <p className="truncate text-sm font-semibold text-slate-800 dark:text-slate-100">{name}</p>
                            <p className="mt-0.5 flex flex-wrap items-center gap-x-2 text-xs text-slate-400">
                              {a.serialNumber || a.serial_number ? <span className="font-mono">{a.serialNumber || a.serial_number}</span> : null}
                              {condition && <span className="capitalize">· {condition}</span>}
                            </p>
                          </div>
                        </div>
                      </td>
                      <td className="px-5 py-3">
                        <span className="whitespace-nowrap rounded-lg bg-amber-50 px-2 py-1 font-mono text-xs font-semibold text-amber-700 ring-1 ring-inset ring-amber-200 dark:bg-amber-900/30 dark:text-amber-300 dark:ring-amber-800">
                          {a.assetTag || a.asset_tag || "-"}
                        </span>
                      </td>
                      <td className="px-5 py-3 text-sm text-slate-500 dark:text-slate-400">{a.category ? <Pill tone="violet">{a.category}</Pill> : <span className="text-slate-300">—</span>}</td>
                      <td className="px-5 py-3 text-sm">
                        {empName ? <PersonChip name={empName} /> : <span className="text-slate-300">—</span>}
                      </td>
                      <td className="px-5 py-3"><StatusBadge status={status} /></td>
                      <td className="px-5 py-3 text-right">
                        <div className="flex items-center justify-end gap-1">
                          {status === "available" && (
                            <AssignDropdown asset={a} onAssign={handleAssign} />
                          )}
                          {/* QA bug 20: no Transfer. An assigned asset is returned to the organization first, then assigned again. */}
                          {status === "assigned" && (
                            <IconButton label={`Return ${a.asset_tag}`} title="Return to the organization" onClick={() => setAction({ kind: "return", asset: a })}
                              className="text-amber-600 hover:bg-amber-50 dark:hover:bg-amber-900/30"><Undo2 size={14} /></IconButton>
                          )}
                          <IconButton label={`Edit ${a.asset_tag}`} title="Edit" onClick={() => setAction({ kind: "edit", asset: a })}
                            className="text-slate-500 hover:bg-slate-100 dark:text-slate-400 dark:hover:bg-slate-700"><Pencil size={14} /></IconButton>
                          <IconButton label={`Delete ${a.asset_tag}`} title="Delete" onClick={() => setAction({ kind: "delete", asset: a })}
                            className="text-red-500 hover:bg-red-50 dark:hover:bg-red-900/30"><Trash2 size={14} /></IconButton>
                        </div>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </SectionCard>

      {action?.kind === "edit" && (
        <EditAssetDialog asset={action.asset} categories={categories} onClose={closeAction} onSaved={afterAction} />
      )}
      {action?.kind === "delete" && (
        <DeleteAssetDialog asset={action.asset} onClose={closeAction} onDeleted={afterAction} />
      )}
      {action?.kind === "return" && (
        <ReturnAssetDialog asset={action.asset} onClose={closeAction} onReturned={afterAction} />
      )}
      {action?.kind === "categories" && (
        <CategoryManagerDialog categories={categoryRows} onClose={closeAction}
          onChanged={async () => { await loadCategories(); await fetchAssets(); }} />
      )}
      {action?.kind === "types" && (
        <AssetTypesDialog categories={categories} onClose={closeAction} onChanged={loadCategories} />
      )}

      {showModal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4 backdrop-blur-sm" role="dialog" aria-label="Add asset">
          <div className="max-h-[90vh] w-full max-w-2xl overflow-y-auto rounded-2xl bg-white shadow-2xl dark:bg-[#1e293b]">
            <div className="relative overflow-hidden bg-gradient-to-r from-[var(--zhr-band-from)] via-[var(--zhr-band-via)] to-[var(--zhr-band-to)] px-6 py-5 text-white">
              <div aria-hidden="true" className="pointer-events-none absolute -right-10 -top-16 h-40 w-40 rounded-full bg-blue-500/20 blur-2xl" />
              <div className="relative flex items-start justify-between gap-4">
                <div className="flex items-center gap-3">
                  <span className="grid h-10 w-10 place-items-center rounded-xl bg-white/10 ring-1 ring-inset ring-white/15"><PackagePlus size={18} className="text-blue-200" /></span>
                  <div>
                    <h2 className="text-lg font-bold">New asset</h2>
                    <p className="text-xs text-slate-300">Create and optionally assign to an employee</p>
                  </div>
                </div>
                <button type="button" onClick={() => setShowModal(false)} aria-label="Close" className="rounded-xl p-2 text-slate-300 transition hover:bg-white/10">
                  <X size={18} />
                </button>
              </div>
            </div>
            <form onSubmit={handleSubmit} noValidate className="space-y-6 p-6">
              {formErrors.submit && (
                <div className="flex items-center gap-2 rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-sm font-semibold text-red-700 dark:border-red-800 dark:bg-red-900/30 dark:text-red-300">
                  <AlertCircle size={14} /> {formErrors.submit}
                </div>
              )}
              <FormSection step="1" title="What is it?" hint="Pick a type from the list, type your own, or add a new type.">
                <AssetIdentityFields idPrefix="add-asset" categories={categories} errors={formErrors}
                  value={{ name: form.name, category: form.category, assetTag: form.assetTag }}
                  onChange={(patch) => { setForm((f) => ({ ...f, ...patch })); setFormErrors((e) => ({ ...e, ...Object.fromEntries(Object.keys(patch).map((k) => [k, undefined])) })); }}
                  labelCls={labelCls} inputCls={inputCls} />
                <p className="text-xs text-slate-600 dark:text-slate-400">A serial number is generated automatically from the asset tag.</p>
              </FormSection>
              <FormSection step="2" title="Who has it?" hint="Leave it available, or hand it to someone now.">
                <div>
                  <label className={labelCls}>Assign to Employee</label>
                  <EmployeeSelectModal value={form.employee_id} onChange={(v) => setForm({ ...form, employee_id: v })} />
                </div>
              </FormSection>
              <FormSection step="3" title="Condition and notes">
                <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
                  <div>
                    <label className={labelCls}>Status</label>
                    {form.employee_id ? (
                      <p className="w-full rounded-xl border border-slate-200 bg-blue-50 px-3 py-2.5 text-sm text-blue-700 dark:border-[#334155] dark:bg-blue-900/30 dark:text-blue-300">
                        Assigned (to the chosen employee)
                      </p>
                    ) : (
                      <select value={form.status} onChange={(e) => setForm({ ...form, status: e.target.value })} className={inputCls}>
                        {CREATE_STATUS_OPTIONS.map((v) => { const t = v.replace(/_/g, " "); return <option key={v} value={v}>{t.charAt(0).toUpperCase() + t.slice(1)}</option>; })}
                      </select>
                    )}
                  </div>
                  <div>
                    <label className={labelCls}>Condition</label>
                    <div className="flex flex-wrap gap-1.5" role="radiogroup" aria-label="Condition">
                      {CONDITION_OPTIONS.map((v) => (
                        <button key={v} type="button" role="radio" aria-checked={form.condition === v}
                          onClick={() => setForm({ ...form, condition: v })}
                          className={`rounded-full px-3 py-1.5 text-xs font-semibold capitalize ring-1 ring-inset transition ${
                            form.condition === v ? "bg-[#0E1B38] text-white ring-[#0E1B38] dark:bg-blue-600 dark:ring-blue-600"
                              : "bg-white text-slate-700 ring-slate-300 hover:bg-slate-50 dark:bg-transparent dark:text-slate-200 dark:ring-slate-500"}`}>
                          {v}
                        </button>
                      ))}
                    </div>
                  </div>
                </div>
                <div>
                  <label className={labelCls}>Notes</label>
                  <textarea rows={2} value={form.notes} onChange={(e) => setForm({ ...form, notes: e.target.value })} className={`${inputCls} resize-none`} />
                </div>
              </FormSection>
              <div className="flex justify-end gap-3 border-t border-slate-100 pt-4 dark:border-[#334155]">
                <button type="button" onClick={() => setShowModal(false)}
                  className="rounded-xl border border-slate-200 px-4 py-2.5 text-sm font-semibold text-slate-600 transition hover:bg-slate-50 dark:border-[#334155] dark:text-slate-300 dark:hover:bg-slate-700/40">
                  Cancel
                </button>
                <button type="submit" disabled={submitting}
                  className="flex items-center gap-2 rounded-xl bg-blue-600 px-4 py-2.5 text-sm font-semibold text-white shadow-sm transition hover:bg-blue-700 disabled:bg-blue-400">
                  {submitting ? <><Loader2 size={14} className="animate-spin" /> Saving...</> : "Create Asset"}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </AssetsShell>
  );
}

// BUG-52: white fields with a visible border, dark value text and readable (slate-500) placeholders
const inputCls = "w-full border border-slate-300 dark:border-[#475569] rounded-xl px-3 py-2.5 text-sm font-medium text-slate-900 dark:text-slate-100 placeholder:font-normal placeholder:text-slate-500 dark:placeholder:text-slate-400 bg-white dark:bg-[#0f172a] outline-none hover:border-slate-400 focus:ring-2 focus:ring-blue-300 focus:border-blue-500 transition";
const labelCls = "text-xs font-bold text-slate-700 dark:text-slate-200 uppercase tracking-wide block mb-1.5";

function FormSection({ step, title, hint, children }) {
  return (
    <section className="space-y-4">
      <div className="flex items-center gap-3">
        <span className="grid h-7 w-7 shrink-0 place-items-center rounded-full bg-blue-600 text-xs font-bold text-white">{step}</span>
        <div>
          <h3 className="text-sm font-bold text-slate-800 dark:text-slate-100">{title}</h3>
          {hint && <p className="text-xs text-slate-600 dark:text-slate-400">{hint}</p>}
        </div>
        <span aria-hidden="true" className="ml-2 h-px flex-1 bg-gradient-to-r from-slate-200 to-transparent dark:from-slate-700" />
      </div>
      <div className="space-y-4 pl-0 sm:pl-10">{children}</div>
    </section>
  );
}

function IconButton({ label, title, onClick, className = "", children }) {
  return (
    <button type="button" aria-label={label} title={title} onClick={onClick}
      className={`p-1.5 rounded-lg transition ${className}`}>
      {children}
    </button>
  );
}

function EmployeeOption({ emp, selected = false }) {
  return (
    <>
      <div className={`w-6 h-6 rounded-full flex items-center justify-center text-xs font-bold flex-shrink-0 ${
        selected ? "bg-blue-200 text-blue-700 dark:text-blue-300" : "bg-slate-100 dark:bg-slate-700 text-slate-500 dark:text-slate-400"
      }`}>
        {employeeInitials(emp)}
      </div>
      <div className="min-w-0 flex-1">
        <p className="font-medium truncate">{employeeName(emp)}</p>
        {employeeEmail(emp) && <p className="text-xs text-slate-400 truncate">{employeeEmail(emp)}</p>}
      </div>
      {selected && <CheckCircle size={14} className="text-blue-500 flex-shrink-0" />}
    </>
  );
}

function useOutsideClose(ref, close) {
  useEffect(() => {
    const handler = (e) => {
      if (ref.current && !ref.current.contains(e.target)) close();
    };
    document.addEventListener("mousedown", handler);
    return () => document.removeEventListener("mousedown", handler);
  }, [ref, close]);
}

// Filter the list by holder: anyone in the organization (someone who has left may still hold assets), searched on the server.
function EmployeeFilter({ value, onChange }) {
  const [input, setInput] = useState("");
  const [open, setOpen] = useState(false);
  const ref = useRef(null);
  const close = useCallback(() => setOpen(false), []);
  useOutsideClose(ref, close);
  const { items: suggestions } = useEmployeeOptions(input, {
    enabled: open && !value && Boolean(input.trim()), includeInactive: true,
  });

  return (
    <div ref={ref} className="relative w-full sm:w-64">
      {value ? (
        <div className="flex items-center gap-2 border border-blue-200 dark:border-blue-800 bg-blue-50 dark:bg-blue-900/30 rounded-xl px-3 py-2 text-sm text-blue-700 dark:text-blue-300 font-medium">
          <User size={14} />
          <span className="flex-1 truncate">{employeeName(value)}</span>
          <button onClick={() => { onChange(null); setInput(""); }} aria-label="Clear employee filter"
            className="text-blue-400 hover:text-blue-600 transition">
            <X size={14} />
          </button>
        </div>
      ) : (
        <>
          <input
            type="text" placeholder="Filter by employee..."
            value={input}
            onChange={(e) => { setInput(e.target.value); setOpen(true); }}
            onFocus={() => setOpen(true)}
            className="w-full pl-3 pr-8 py-2 border border-slate-200 dark:border-[#334155] rounded-xl text-sm focus:outline-none focus:ring-2 focus:ring-blue-300 focus:border-blue-400"
          />
          <ChevronDown size={14} className="absolute right-3 top-1/2 -translate-y-1/2 text-slate-400 pointer-events-none" />
        </>
      )}
      {open && !value && input.trim() && suggestions.length > 0 && (
        <div className="absolute top-full mt-1 left-0 right-0 z-50 bg-white dark:bg-[#1e293b] rounded-xl border border-slate-200 dark:border-[#334155] shadow-lg max-h-60 overflow-y-auto p-1">
          {suggestions.map((emp) => (
            <button key={emp.id} type="button"
              onClick={() => { onChange(emp); setInput(""); setOpen(false); }}
              className="w-full text-left px-2 py-2 rounded-lg text-sm flex items-center gap-2.5 hover:bg-blue-50 dark:hover:bg-blue-900/30 text-slate-700 dark:text-slate-200">
              <EmployeeOption emp={emp} />
            </button>
          ))}
        </div>
      )}
    </div>
  );
}

// Who a new asset goes to: active staff only, searched on the server and ordered by name.
function EmployeeSelectModal({ value, onChange }) {
  const [input, setInput] = useState("");
  const [open, setOpen] = useState(false);
  const [picked, setPicked] = useState(null);
  const ref = useRef(null);
  const close = useCallback(() => setOpen(false), []);
  useOutsideClose(ref, close);
  const { items: suggestions, loading } = useEmployeeOptions(input, { enabled: open, limit: 8 });
  const selectedEmp = value && picked && String(picked.id) === String(value) ? picked : null;

  return (
    <div ref={ref} className="relative">
      <button type="button" onClick={() => setOpen(!open)}
        className="w-full flex items-center gap-2 border border-slate-300 dark:border-[#475569] rounded-xl px-3 py-2.5 text-sm bg-white dark:bg-[#0f172a] hover:border-slate-400 dark:hover:bg-[#1e293b] transition text-left">
        {selectedEmp ? (
          <span className="flex-1 text-slate-800 dark:text-slate-100 font-medium">{employeeName(selectedEmp)}</span>
        ) : (
          <span className="flex-1 text-slate-600 dark:text-slate-300">— Keep available —</span>
        )}
        <ChevronDown size={14} className="text-slate-500 flex-shrink-0" />
      </button>
      {open && (
        <div className="absolute top-full mt-1 left-0 right-0 z-50 bg-white dark:bg-[#1e293b] rounded-xl border border-slate-200 dark:border-[#334155] shadow-lg p-2">
          <div className="relative mb-1">
            <Search size={12} className="absolute left-2.5 top-1/2 -translate-y-1/2 text-slate-400" />
            <input
              type="text" placeholder="Search employee..."
              value={input} onChange={(e) => setInput(e.target.value)}
              autoFocus
              className="w-full pl-8 pr-3 py-1.5 border border-slate-200 dark:border-[#334155] rounded-lg text-sm focus:outline-none focus:ring-2 focus:ring-blue-300"
            />
          </div>
          <div className="max-h-48 overflow-y-auto">
            <button type="button" onClick={() => { onChange(""); setPicked(null); setOpen(false); setInput(""); }}
              className={`w-full text-left px-2 py-2 rounded-lg text-sm transition ${!value ? "bg-blue-50 dark:bg-blue-900/30 text-blue-700 dark:text-blue-300 font-medium" : "hover:bg-slate-50 dark:hover:bg-slate-700/40 text-slate-500 dark:text-slate-400"}`}>
              — Keep available —
            </button>
            {!loading && suggestions.length === 0 && (
              <p className="text-xs text-slate-400 text-center py-3">No active employees match</p>
            )}
            {suggestions.map((emp) => {
              const isSelected = String(emp.id) === String(value);
              return (
                <button key={emp.id} type="button"
                  onClick={() => { onChange(String(emp.id)); setPicked(emp); setOpen(false); setInput(""); }}
                  className={`w-full text-left px-2 py-2 rounded-lg text-sm flex items-center gap-2.5 transition ${
                    isSelected ? "bg-blue-50 dark:bg-blue-900/30 text-blue-700 dark:text-blue-300" : "hover:bg-slate-50 dark:hover:bg-slate-700/40 text-slate-700 dark:text-slate-200"
                  }`}>
                  <EmployeeOption emp={emp} selected={isSelected} />
                </button>
              );
            })}
          </div>
        </div>
      )}
    </div>
  );
}

function AssignDropdown({ asset, onAssign }) {
  const [open, setOpen] = useState(false);
  const [selected, setSelected] = useState("");
  const [assignInput, setAssignInput] = useState("");
  const [saving, setSaving] = useState(false);
  const [assignError, setAssignError] = useState(null);
  const ref = useRef(null);
  const close = useCallback(() => setOpen(false), []);
  useOutsideClose(ref, close);
  const { items: filteredEmp, loading } = useEmployeeOptions(assignInput, { enabled: open });

  return (
    <div ref={ref} className="relative inline-block text-left">
      <button onClick={() => { setOpen(!open); setAssignInput(""); setSelected(""); setAssignError(null); }}
        className="px-3 py-1.5 text-xs font-semibold text-blue-600 hover:bg-blue-50 dark:hover:bg-blue-900/30 rounded-lg transition">
        Assign
      </button>
      {open && (
        <div className="absolute right-0 top-full mt-1 z-50 w-72 max-w-[calc(100vw-2rem)] bg-white dark:bg-[#1e293b] rounded-xl border border-slate-200 dark:border-[#334155] shadow-lg p-3">
          <p className="text-xs font-semibold text-slate-500 dark:text-slate-400 mb-2">Search Employee</p>
          <div className="relative mb-2">
            <input
              type="text" placeholder="Type name or email..."
              value={assignInput}
              onChange={(e) => setAssignInput(e.target.value)}
              autoFocus
              className="w-full pl-3 pr-8 py-1.5 border border-slate-200 dark:border-[#334155] rounded-lg text-sm focus:outline-none focus:ring-2 focus:ring-blue-300 focus:border-blue-400"
            />
            <Search size={12} className="absolute right-2.5 top-1/2 -translate-y-1/2 text-slate-400" />
          </div>
          <div className="max-h-48 overflow-y-auto -mx-1">
            {loading && filteredEmp.length === 0 ? (
              <p className="text-xs text-slate-400 text-center py-3">Searching...</p>
            ) : filteredEmp.length === 0 ? (
              <p className="text-xs text-slate-400 text-center py-3">No active employees match</p>
            ) : (
              filteredEmp.map((emp) => {
                const isSelected = String(emp.id) === selected;
                return (
                  <button key={emp.id} type="button" onClick={() => setSelected(String(emp.id))}
                    className={`w-full text-left px-2 py-2 rounded-lg text-sm flex items-center gap-2.5 transition ${
                      isSelected ? "bg-blue-50 dark:bg-blue-900/30 text-blue-700 dark:text-blue-300" : "hover:bg-slate-50 dark:hover:bg-slate-700/40 text-slate-700 dark:text-slate-200"
                    }`}>
                    <EmployeeOption emp={emp} selected={isSelected} />
                  </button>
                );
              })
            )}
          </div>
          {assignError && <p role="alert" className="text-xs text-red-600 mt-2">{assignError}</p>}
          <div className="flex gap-2 mt-2 pt-2 border-t border-slate-100 dark:border-[#334155]">
            <button onClick={() => setOpen(false)} disabled={saving}
              className="flex-1 px-2 py-1.5 text-xs border border-slate-200 dark:border-[#334155] rounded-lg hover:bg-slate-50 dark:hover:bg-slate-700/40 font-medium">Cancel</button>
            <button disabled={!selected || saving} onClick={async () => {
              setSaving(true);
              setAssignError(null);
              const problem = await onAssign(asset.id, selected);
              setSaving(false);
              if (problem) setAssignError(problem);
              else setOpen(false);
            }}
              className="flex-1 px-2 py-1.5 text-xs bg-blue-600 hover:bg-blue-700 disabled:bg-blue-400 text-white rounded-lg font-medium">
              {saving ? "Assigning..." : "Assign"}
            </button>
          </div>
        </div>
      )}
    </div>
  );
}
