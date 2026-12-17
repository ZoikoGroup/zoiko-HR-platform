import { useState, useEffect, useCallback } from "react";
import PageHeader from "../../components/PageHeader";
import OrgPicker from "../../components/OrgPicker";
import {
  AlertTriangle, CreditCard, Plus, Save, X, Loader2, RefreshCw,
  CheckCircle, Building2, Search, Clock, ChevronDown, Pencil, Lock, Trash2,
} from "lucide-react";
import CurrencyPicker from "../../components/billing/CurrencyPicker";
import { billingService } from "../../service/billingService";
import { superAdminService } from "../../service/superAdminService";
import { formatDate } from "../../utils/dateTime";

function FieldLabel({ children, required }) {
  return (
    <label className="block text-sm font-semibold text-slate-700 mb-1">
      {children}{required && <span className="text-red-500 ml-0.5">*</span>}
    </label>
  );
}

function InputField({ ...props }) {
  return (
    <input
      className="w-full rounded-xl border border-slate-200 bg-white py-2.5 px-4 text-sm text-slate-800 outline-none focus:border-[#FF7A00] focus:ring-2 focus:ring-[#FF7A00]/20 transition"
      {...props}
    />
  );
}


const BLANK_FORM = {
  organization_id: null,
  campaign_or_contract_id: "",
  approver: "",
  package_eligibility: "",
  currency: "USD",
  effective_start: "",
  effective_end: "",
  is_stackable: false,
  discount_type: "percent",
  value: "",
};

// What a discount takes off: same rules as the server (more than 0, two decimals; a percent at most 100).
export function discountValueProblem(type, raw) {
  const t = String(raw ?? "").trim();
  if (type !== "percent" && type !== "amount") return "Choose what the discount takes off: a percent or a fixed amount.";
  if (!t) return type === "percent" ? "Enter the percent to take off." : "Enter the amount to take off each invoice.";
  if (!/^\d+(\.\d{1,2})?$/.test(t)) return "Use a number with up to 2 decimals.";
  const n = Number(t);
  if (!(n > 0)) return "The value must be more than 0.";
  if (type === "percent" && n > 100) return "The percent can be at most 100.";
  if (type === "amount" && n > 1000000) return "The amount can be at most 1,000,000.";
  return "";
}

// The status the server works out from Stripe: Scheduled, Applied, Waiting, Expired, Failed, No value.
const STATUS_STYLE = {
  Applied: ["bg-emerald-50 text-emerald-700 border-emerald-100", "On the organization's subscription"],
  Waiting: ["bg-amber-50 text-amber-700 border-amber-100", "Applies once the organization has an active subscription that matches"],
  Scheduled: ["bg-blue-50 text-blue-700 border-blue-100", "Starts on its start date"],
  Expired: ["bg-red-50 text-red-500 border-red-100", "Past its end date"],
  Failed: ["bg-red-50 text-red-700 border-red-200", "Stripe refused it; it is retried every day"],
  "No value": ["bg-slate-50 text-slate-500 border-slate-200", "Made before discounts had a value: edit it to set one"],
};

// Super Admin BUG-06: same rule as the server: a real reference of letters/digits and simple separators.
export const CAMPAIGN_ID_RE = /^[A-Za-z0-9][A-Za-z0-9 _\-./()]{0,59}$/;
export function campaignIdProblem(v) {
  const t = (v || "").trim();
  if (!t) return "Campaign / Contract ID is required.";
  if (!CAMPAIGN_ID_RE.test(t)) return "Use letters, digits, spaces and - _ . / ( ) only (up to 60 characters), starting with a letter or digit.";
  if (!/[A-Za-z0-9]{2}/.test(t)) return "The campaign or contract id must contain a real reference, not just symbols.";
  return "";
}

// datetime-local wants "YYYY-MM-DDTHH:mm" in local time.
function toLocalInput(iso) {
  if (!iso) return "";
  const d = new Date(/[zZ]|[+-]\d\d:\d\d$/.test(iso) ? iso : `${iso}Z`);
  if (Number.isNaN(d.getTime())) return "";
  const pad = (n) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

function isExpired(dateStr) {
  if (!dateStr) return false;
  return new Date(dateStr) < new Date();
}

function formatLocalDate(dateStr) {
  if (!dateStr) return "—";
  return formatDate(dateStr);
}

export default function BillingDiscountsPage() {
  const [discounts, setDiscounts] = useState([]);
  const [total, setTotal] = useState(0);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState(null);
  const [formError, setFormError] = useState(null);
  const [creating, setCreating] = useState(false);
  const [form, setForm] = useState(BLANK_FORM);
  // Super Admin BUG-06: the same dialog edits an existing discount (editing = that discount).
  const [editing, setEditing] = useState(null);
  const [approvers, setApprovers] = useState([]);
  const [approversLoading, setApproversLoading] = useState(false);

  // Org list for picker
  const [orgs, setOrgs] = useState([]);
  const [orgsLoading, setOrgsLoading] = useState(false);
  const [orgsError, setOrgsError] = useState(null);

  const loadDiscounts = useCallback(async () => {
    setLoading(true);
    try {
      setError(null);
      const data = await billingService.getDiscounts();
      setDiscounts(data.list || []);
      setTotal(data.total || 0);
    } catch (e) {
      console.error("Failed to load discounts", e);
      setError(e.message || "Failed to load discounts.");
    } finally {
      setLoading(false);
    }
  }, []);

  const loadOrgs = useCallback(async () => {
    setOrgsLoading(true);
    setOrgsError(null);
    try {
      const data = await superAdminService.getOrganizations({ page: 1, page_size: 200 });
      setOrgs(data.organizations || []);
    } catch (e) {
      setOrgsError("Could not load organizations. Please type the org ID manually.");
    } finally {
      setOrgsLoading(false);
    }
  }, []);

  useEffect(() => { loadDiscounts(); }, [loadDiscounts]);

  const set = (key, val) => setForm(f => ({ ...f, [key]: val }));

  // Who may approve: active Super Admins.
  useEffect(() => {
    if (!creating) return undefined;
    let alive = true;
    setApproversLoading(true);
    billingService.getDiscountApprovers(form.organization_id || undefined)
      .then((d) => { if (alive) setApprovers(d?.list || []); })
      .catch(() => { if (alive) setApprovers([]); })
      .finally(() => { if (alive) setApproversLoading(false); });
    return () => { alive = false; };
  }, [creating, form.organization_id]);

  const openCreate = () => {
    setEditing(null);
    setCreating(true);
    setFormError(null);
    setForm(BLANK_FORM);
    if (orgs.length === 0) loadOrgs();
  };

  const openEdit = (d) => {
    setEditing(d);
    setCreating(true);
    setFormError(null);
    setForm({
      organization_id: d.organization_id,
      campaign_or_contract_id: d.campaign_or_contract_id || "",
      approver: (d.approver || "").toLowerCase(),
      package_eligibility: d.package_eligibility || "",
      currency: d.currency || "USD",
      effective_start: toLocalInput(d.effective_start),
      effective_end: toLocalInput(d.effective_end),
      is_stackable: !!d.is_stackable,
      discount_type: d.discount_type || "percent",
      value: d.discount_type === "amount" ? (d.amount_off ?? "") : (d.percent_off ?? ""),
    });
    if (orgs.length === 0) loadOrgs();
  };

  const closeModal = () => {
    setCreating(false);
    setEditing(null);
    setFormError(null);
  };

  const approverValid = approvers.some((a) => a.email === form.approver);

  const handleSave = async () => {
    setFormError(null);
    if (!form.organization_id) {
      setFormError("Please select an organization.");
      return;
    }
    const idProblem = campaignIdProblem(form.campaign_or_contract_id);
    if (idProblem) {
      setFormError(idProblem);
      return;
    }
    if (!approverValid) {
      setFormError("Choose the approver from the list of active Super Admins.");
      return;
    }
    const valueProblem = discountValueProblem(form.discount_type, form.value);
    if (valueProblem) {
      setFormError(valueProblem);
      return;
    }
    if (!form.effective_start) {
      setFormError("Effective start date is required.");
      return;
    }
    if (form.effective_end && new Date(form.effective_end) < new Date(form.effective_start)) {
      setFormError("The end date cannot be before the start date.");
      return;
    }
    const body = {
      campaign_or_contract_id: form.campaign_or_contract_id.trim(),
      approver: form.approver,
      package_eligibility: form.package_eligibility.trim() || null,
      currency: form.currency,
      effective_start: new Date(form.effective_start).toISOString(),
      effective_end: form.effective_end ? new Date(form.effective_end).toISOString() : null,
      is_stackable: form.is_stackable,
      discount_type: form.discount_type,
      percent_off: form.discount_type === "percent" ? Number(form.value) : null,
      amount_off: form.discount_type === "amount" ? Number(form.value) : null,
    };
    setSaving(true);
    try {
      if (editing) await billingService.updateDiscount(editing.id, body);
      else await billingService.createDiscount({ ...body, organization_id: Number(form.organization_id) });
      closeModal();
      loadDiscounts();
    } catch (e) {
      setFormError(e.message || (editing ? "Failed to save the discount." : "Failed to create discount."));
    } finally {
      setSaving(false);
    }
  };

  const [removing, setRemoving] = useState(null);
  const [removeBusy, setRemoveBusy] = useState(false);
  const [removeError, setRemoveError] = useState(null);
  const confirmRemove = async () => {
    setRemoveBusy(true);
    setRemoveError(null);
    try {
      await billingService.deleteDiscount(removing.id);
      setRemoving(null);
      loadDiscounts();
    } catch (e) {
      setRemoveError(e.message || "Could not remove the discount.");
    } finally {
      setRemoveBusy(false);
    }
  };

  // Build org name lookup map from the loaded orgs list
  const orgMap = Object.fromEntries(orgs.map(o => [o.id, o.name]));

  if (loading) {
    return (
      <div className="space-y-6 font-sans">
        <PageHeader title="Discounts" description="Manage billing discounts" />
        <div className="flex items-center justify-center py-24">
          <Loader2 className="h-8 w-8 animate-spin text-[#FF7A00]" />
        </div>
      </div>
    );
  }

  return (
    <div className="space-y-6 font-sans">
      <PageHeader
        title="Discounts"
        description={`${total} discount record${total !== 1 ? "s" : ""}`}
        action={
          <div className="flex items-center gap-2">
            <button
              onClick={loadDiscounts}
              className="p-2 rounded-xl border border-slate-200 hover:bg-slate-50 text-slate-500 transition"
              title="Refresh"
            >
              <RefreshCw className="h-4 w-4" />
            </button>
            <button
              onClick={openCreate}
              className="flex items-center gap-2 rounded-full bg-[#FF7A00] hover:bg-[#e56e00] text-white px-4 py-2.5 text-sm font-semibold transition shadow-[0_4px_14px_rgba(255,122,0,0.3)]"
            >
              <Plus className="h-4 w-4" /> Add Discount
            </button>
          </div>
        }
      />

      {error && (
        <div className="rounded-3xl border border-red-200 bg-red-50 p-4 text-red-700 text-sm flex items-center gap-3">
          <AlertTriangle className="h-5 w-5 flex-shrink-0" />
          <span>{error}</span>
          <button onClick={loadDiscounts} className="ml-auto text-red-600 underline text-xs font-semibold">Retry</button>
        </div>
      )}

      <div className="rounded-3xl border border-slate-200 bg-white shadow-sm overflow-hidden">
        {discounts.length === 0 ? (
          <div className="text-center py-16 text-slate-400">
            <CreditCard className="h-12 w-12 mx-auto mb-3 opacity-30" />
            <p className="font-medium">No discount records yet.</p>
            <p className="text-xs mt-1">Discounts are linked to specific campaign or contract IDs.</p>
            <button onClick={openCreate} className="mt-4 text-sm font-semibold text-[#FF7A00] hover:underline">+ Add a discount</button>
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left border-collapse">
              <thead>
                <tr className="border-b border-slate-100 text-xs font-semibold uppercase tracking-wider text-slate-400 bg-slate-50/50">
                  <th className="py-3.5 px-5">Campaign / Contract</th>
                  <th className="py-3.5 px-5">Organization</th>
                  <th className="py-3.5 px-5">Takes off</th>
                  <th className="py-3.5 px-5">Approver</th>
                  <th className="py-3.5 px-5">Package</th>
                  <th className="py-3.5 px-5">Currency</th>
                  <th className="py-3.5 px-5">Effective Period</th>
                  <th className="py-3.5 px-5">Stackable</th>
                  <th className="py-3.5 px-5">Status</th>
                  <th className="py-3.5 px-5 text-right">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {discounts.map((d) => {
                  const expired = isExpired(d.effective_end);
                  return (
                    <tr key={d.id} className="text-sm hover:bg-slate-50/50 transition">
                      <td className="py-4 px-5">
                        <span className="font-semibold text-slate-800 block truncate max-w-[200px]" title={d.campaign_or_contract_id}>
                          {d.campaign_or_contract_id}
                        </span>
                        <span className="text-[11px] text-slate-400 font-mono">#{d.id}</span>
                      </td>
                      <td className="py-4 px-5">
                        <div className="flex items-center gap-1.5">
                          <Building2 className="h-3.5 w-3.5 text-slate-400 shrink-0" />
                          <div>
                            <span className="font-medium text-slate-700 block">
                              {orgMap[d.organization_id] || `Org #${d.organization_id}`}
                            </span>
                            <span className="text-[11px] text-slate-400">ID: {d.organization_id}</span>
                          </div>
                        </div>
                      </td>
                      <td className="py-4 px-5 font-semibold text-slate-800 whitespace-nowrap">{d.value_label || "No value set"}</td>
                      <td className="py-4 px-5 text-slate-600">{d.approver}</td>
                      <td className="py-4 px-5">
                        {d.package_eligibility
                          ? <span className="text-slate-600">{d.package_eligibility}</span>
                          : <span className="text-slate-300 italic text-xs">—</span>
                        }
                      </td>
                      <td className="py-4 px-5 text-slate-500">{d.currency || "USD"}</td>
                      <td className="py-4 px-5">
                        <span className="text-slate-600 text-[13px]">{formatLocalDate(d.effective_start)}</span>
                        <span className="text-slate-400 mx-1">→</span>
                        <span className={`text-[13px] ${expired ? "text-red-400" : "text-slate-600"}`}>
                          {d.effective_end ? formatLocalDate(d.effective_end) : "Ongoing"}
                        </span>
                      </td>
                      <td className="py-4 px-5">
                        <span className={`inline-flex items-center rounded-full px-2 py-0.5 text-[11px] font-semibold border ${
                          d.is_stackable
                            ? "bg-green-50 text-green-600 border-green-100"
                            : "bg-slate-50 text-slate-400 border-slate-100"
                        }`}>
                          {d.is_stackable ? "Stackable" : "Non-stackable"}
                        </span>
                      </td>
                      <td className="py-4 px-5">
                        {(() => {
                          const st = d.status || (expired ? "Expired" : "Waiting");
                          const [cls, hint] = STATUS_STYLE[st] || STATUS_STYLE.Waiting;
                          return (
                            <>
                              <span title={hint} className={`inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[11px] font-semibold border ${cls}`}>
                                {st === "Expired" ? <Clock className="h-2.5 w-2.5" /> : st === "Applied" ? <CheckCircle className="h-2.5 w-2.5" /> : null} {st}
                              </span>
                              <span className="mt-1 block text-[11px] text-slate-400 max-w-[180px]">{hint}</span>
                              {d.apply_error && (
                                <span className="mt-1 block text-[11px] text-red-600 max-w-[220px] break-words" title={d.apply_error}>{d.apply_error}</span>
                              )}
                            </>
                          );
                        })()}
                      </td>
                      <td className="py-4 px-5 text-right whitespace-nowrap">
                        {expired ? (
                          <span className="inline-flex items-center gap-1 text-xs text-slate-400" title="Expired discounts are kept as they were">
                            <Lock className="h-3.5 w-3.5" /> Read-only
                          </span>
                        ) : (
                          <button type="button" onClick={() => openEdit(d)} aria-label={`Edit discount ${d.campaign_or_contract_id}`}
                            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs font-semibold text-slate-700 hover:border-[#FF7A00] hover:text-[#FF7A00] transition">
                            <Pencil className="h-3.5 w-3.5" /> Edit
                          </button>
                        )}
                        <button type="button" onClick={() => { setRemoveError(null); setRemoving(d); }} aria-label={`Remove discount ${d.campaign_or_contract_id}`}
                          className="ml-2 inline-flex items-center gap-1.5 rounded-lg border border-red-100 bg-white px-3 py-1.5 text-xs font-semibold text-red-600 hover:bg-red-50 transition">
                          <Trash2 className="h-3.5 w-3.5" /> Remove
                        </button>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {/* Create Modal */}
      {creating && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 backdrop-blur-sm p-4">
          <div className="bg-white rounded-3xl w-full max-w-lg shadow-2xl border border-slate-200 max-h-[90vh] overflow-y-auto">
            {/* Modal header */}
            <div className="flex items-center justify-between px-6 py-5 border-b border-slate-100">
              <div className="flex items-center gap-2.5">
                <div className="w-9 h-9 rounded-xl bg-blue-50 flex items-center justify-center">
                  <CreditCard className="h-5 w-5 text-blue-500" />
                </div>
                <h3 className="text-base font-bold text-slate-800">{editing ? `Edit Discount #${editing.id}` : "Add Discount"}</h3>
              </div>
              <button onClick={closeModal} className="p-1.5 hover:bg-slate-100 rounded-lg transition">
                <X className="h-5 w-5 text-slate-400" />
              </button>
            </div>

            <div className="px-6 py-5 space-y-4">
              {formError && (
                <div className="flex items-center gap-2 bg-red-50 text-red-600 rounded-xl px-4 py-3 text-sm border border-red-100">
                  <AlertTriangle className="h-4 w-4 flex-shrink-0" />
                  {formError}
                </div>
              )}

              <div>
                <FieldLabel required>Organization</FieldLabel>
                {editing ? (
                  <p className="rounded-xl border border-slate-200 bg-slate-50 py-2.5 px-4 text-sm text-slate-600">
                    {orgMap[form.organization_id] || `Org #${form.organization_id}`}
                    <span className="ml-2 text-[11px] text-slate-400">(a discount stays with its organization)</span>
                  </p>
                ) : (
                  <OrgPicker
                    selectedOrg={orgs.find(o => o.id === form.organization_id) || (form.organization_id ? { id: form.organization_id, name: `Org #${form.organization_id}` } : null)}
                    onSelect={(org) => { set("organization_id", org ? org.id : null); set("approver", ""); }}
                    placeholder="Select or search organization..."
                  />
                )}
              </div>

              <div>
                <FieldLabel required>Campaign / Contract ID</FieldLabel>
                <InputField
                  type="text"
                  value={form.campaign_or_contract_id}
                  onChange={e => set("campaign_or_contract_id", e.target.value)}
                  maxLength={60}
                  placeholder="e.g. CAMPAIGN-2024-Q4"
                />
                {form.campaign_or_contract_id && campaignIdProblem(form.campaign_or_contract_id) && (
                  <p className="mt-1 text-xs text-red-600">{campaignIdProblem(form.campaign_or_contract_id)}</p>
                )}
              </div>

              <div>
                <FieldLabel required>Approver</FieldLabel>
                <select
                  id="discount-approver"
                  aria-label="Approver"
                  value={approverValid ? form.approver : ""}
                  onChange={e => set("approver", e.target.value)}
                  disabled={approversLoading}
                  className="w-full rounded-xl border border-slate-200 bg-white py-2.5 px-4 text-sm text-slate-800 outline-none focus:border-[#FF7A00] focus:ring-2 focus:ring-[#FF7A00]/20 transition"
                >
                  <option value="">{approversLoading ? "Loading approvers…" : "Choose an approver"}</option>
                  {approvers.map(a => (
                    <option key={a.email} value={a.email}>{a.name} · {a.role} ({a.email})</option>
                  ))}
                </select>
                {editing && form.approver && !approverValid && !approversLoading && (
                  <p className="mt-1 text-xs text-amber-700">
                    Saved approver "{editing.approver}" isn't an admin on the platform. Choose a valid approver to save.
                  </p>
                )}
                {!approversLoading && approvers.length === 0 && (
                  <p className="mt-1 text-xs text-red-600">No active Super Admin can approve this discount.</p>
                )}
              </div>

              <div>
                <FieldLabel required>Takes off</FieldLabel>
                <div className="grid grid-cols-[minmax(0,1fr)_minmax(0,1fr)] gap-3">
                  <select
                    aria-label="Discount type"
                    value={form.discount_type}
                    onChange={e => set("discount_type", e.target.value)}
                    className="w-full rounded-xl border border-slate-200 bg-white py-2.5 px-4 text-sm text-slate-800 outline-none focus:border-[#FF7A00] focus:ring-2 focus:ring-[#FF7A00]/20 transition"
                  >
                    <option value="percent">A percent of each invoice</option>
                    <option value="amount">A fixed amount per invoice</option>
                  </select>
                  <div className="relative">
                    <InputField
                      aria-label={form.discount_type === "percent" ? "Percent off" : "Amount off"}
                      inputMode="decimal"
                      value={form.value}
                      onChange={e => set("value", e.target.value)}
                      placeholder={form.discount_type === "percent" ? "e.g. 10" : "e.g. 50.00"}
                    />
                    <span className="pointer-events-none absolute right-4 top-1/2 -translate-y-1/2 text-xs font-semibold text-slate-400">
                      {form.discount_type === "percent" ? "%" : form.currency}
                    </span>
                  </div>
                </div>
                {form.value !== "" && discountValueProblem(form.discount_type, form.value) && (
                  <p className="mt-1 text-xs text-red-600">{discountValueProblem(form.discount_type, form.value)}</p>
                )}
                <p className="mt-1 text-[11px] text-slate-400">
                  Applied to the organization's Stripe subscription from the start date until the end date.
                  {form.discount_type === "amount" ? " A fixed amount only applies when the subscription is billed in this currency." : ""}
                </p>
              </div>

              <div>
                <FieldLabel>Package Eligibility</FieldLabel>
                <select
                  aria-label="Package Eligibility"
                  value={form.package_eligibility}
                  onChange={e => set("package_eligibility", e.target.value)}
                  className="w-full rounded-xl border border-slate-200 bg-white py-2.5 px-4 text-sm text-slate-800 outline-none focus:border-[#FF7A00] focus:ring-2 focus:ring-[#FF7A00]/20 transition"
                >
                  <option value="">Any package</option>
                  <option value="core">Core</option>
                  <option value="advanced">Advanced</option>
                  <option value="enterprise">Enterprise</option>
                </select>
              </div>

              <div>
                <FieldLabel>Currency</FieldLabel>
                <CurrencyPicker id="discount-currency" value={form.currency} onChange={(v) => set("currency", v)} />
              </div>

              <div className="grid grid-cols-2 gap-4">
                <div>
                  <FieldLabel required>Effective Start</FieldLabel>
                  <InputField
                    type="datetime-local"
                    value={form.effective_start}
                    onChange={e => set("effective_start", e.target.value)}
                  />
                </div>
                <div>
                  <FieldLabel>Effective End</FieldLabel>
                  <InputField
                    type="datetime-local"
                    value={form.effective_end}
                    onChange={e => set("effective_end", e.target.value)}
                  />
                  <p className="text-[11px] text-slate-400 mt-1">Leave blank for ongoing discounts</p>
                </div>
              </div>

              <label className="flex items-center gap-2 cursor-pointer select-none pt-1">
                <input
                  type="checkbox"
                  checked={form.is_stackable}
                  onChange={e => set("is_stackable", e.target.checked)}
                  className="w-4 h-4 rounded border-slate-300 accent-[#FF7A00]"
                />
                <span className="text-sm font-medium text-slate-700">Stackable</span>
                <span className="text-[11px] text-slate-400 ml-1">(can combine with other discounts)</span>
              </label>
            </div>

            {/* Modal footer */}
            <div className="flex items-center justify-end gap-3 px-6 py-4 border-t border-slate-100 bg-slate-50/50">
              <button
                onClick={closeModal}
                className="px-4 py-2 rounded-full border border-slate-200 text-sm text-slate-600 hover:bg-slate-100 font-medium transition"
              >
                Cancel
              </button>
              <button
                onClick={handleSave}
                disabled={saving}
                className="flex items-center gap-2 px-5 py-2 rounded-full bg-[#FF7A00] text-white text-sm font-semibold hover:bg-[#e56e00] disabled:opacity-60 transition shadow-sm"
              >
                {saving ? <Loader2 className="h-4 w-4 animate-spin" /> : <Save className="h-4 w-4" />}
                {editing ? "Save Changes" : "Create Discount"}
              </button>
            </div>
          </div>
        </div>
      )}

      {removing && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 backdrop-blur-sm p-4" role="dialog" aria-modal="true" aria-label="Remove discount">
          <div className="bg-white rounded-3xl w-full max-w-md shadow-2xl border border-slate-200 p-6 space-y-4">
            <h3 className="text-base font-bold text-slate-800">Remove discount "{removing.campaign_or_contract_id}"?</h3>
            <p className="text-sm text-slate-600">
              It comes off {orgMap[removing.organization_id] || `organization #${removing.organization_id}`}'s subscription,
              so the next invoice is charged in full. Invoices already paid are not changed.
            </p>
            {removeError && <p className="text-sm text-red-600">{removeError}</p>}
            <div className="flex justify-end gap-3">
              <button onClick={() => setRemoving(null)} disabled={removeBusy}
                className="px-4 py-2 rounded-full border border-slate-200 text-sm text-slate-600 hover:bg-slate-100 font-medium transition">Cancel</button>
              <button onClick={confirmRemove} disabled={removeBusy}
                className="flex items-center gap-2 px-5 py-2 rounded-full bg-red-600 text-white text-sm font-semibold hover:bg-red-700 disabled:opacity-60 transition">
                {removeBusy ? <Loader2 className="h-4 w-4 animate-spin" /> : <Trash2 className="h-4 w-4" />} Remove
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
