import { useState, useEffect, useCallback, useMemo } from "react";
import PageHeader from "../../components/PageHeader";
import {
  AlertTriangle, Package, Plus, Save, X, Edit3, CheckCircle, XCircle,
  Loader2, RefreshCw, Info, Send, Lock, GitBranch, DollarSign,
} from "lucide-react";
import { billingService } from "../../service/billingService";
import CurrencyPicker, { ManageCurrencies } from "../../components/billing/CurrencyPicker";
import { realTextProblem } from "../../utils/profileForm";
import { catalogService } from "../../service/catalogService";
import { PRICING_PENDING_TEXT } from "../../utils/catalogPriceUtil";

// Section 17: no HR plan has an approved numeric price today. A null-price
// state must render a clear "pricing pending" notice — NEVER a raw null/blank
// cell or NaN. Only truly-priced (self-serve) plans show a real dollar amount.
function PriceCell({ price }) {
  const hasPrice = price != null && !Number.isNaN(Number(price));
  if (!hasPrice) {
    return (
      <span title={PRICING_PENDING_TEXT} className="inline-block whitespace-nowrap rounded-full border border-amber-100 bg-amber-50 px-2 py-0.5 text-[11px] font-medium text-amber-700">
        Contact sales
        <span className="sr-only"> ({PRICING_PENDING_TEXT})</span>
      </span>
    );
  }
  return <span className="font-semibold text-slate-700">${Number(price).toLocaleString()}</span>;
}

function FieldLabel({ children, required }) {
  return (
    <label className="block text-sm font-semibold text-slate-700 mb-1">
      {children}
      {required && (
        <span className="text-red-500 ml-0.5 font-bold" title="Required" aria-hidden="true">*</span>
      )}
    </label>
  );
}

function FieldError({ children }) {
  return <p className="mt-1.5 text-xs font-medium text-red-600">{children}</p>;
}

function Input({ invalid, ...props }) {
  return (
    <input
      className={`w-full rounded-lg bg-white py-2.5 px-4 text-sm text-slate-800 outline-none transition ${
        invalid
          ? "border-red-400 bg-red-50/40 focus:border-red-500 focus:ring-2 focus:ring-red-500/25"
          : "border-slate-200 hover:border-blue-400 focus:border-blue-500 focus:ring-2 focus:ring-[#3B82F6]/30"
      }`}
      aria-invalid={invalid || undefined}
      {...props}
    />
  );
}

function Select({ children, ...props }) {
  return (
    <select
      className="appearance-none w-full rounded-lg border border-slate-200 bg-white hover:border-blue-400 py-2.5 pl-4 pr-9 text-sm text-slate-800 outline-none focus:border-blue-500 focus:ring-2 focus:ring-[#3B82F6]/30 transition cursor-pointer"
      {...props}
    >
      {children}
    </select>
  );
}

const PLAN_CODES = ["core", "advanced", "enterprise"];

const BLANK_FORM = {
  code: "core",
  name: "",
  catalog_version: "ZHR-COM-BILL-001-v1",
  billing_metric: "active_workforce",
  is_active: true,
  is_contract_priced: false,
  monthly_price: "",
  annual_price: "",
  currency: "USD",
  description: "",
};

// Structured per-field validation. Returns a map of field -> message; empty
// object means valid. Prices are required unless the plan is contract-priced
// (mirror of the backend rule in modules/billing/router.py create_plan).
// Super Admin BUG-03 (mirrors billing/schemas.py): a version looks like ZHR-COM-BILL-001-v9, a name reads as words.
export const VERSION_RE = /^(?:[A-Z0-9]{1,12}-){0,6}v\d{1,4}$/i;
export function planNameProblem(name) {
  const t = String(name || "").trim().replace(/\s+/g, " ");
  if (!t) return "";
  if (t.length > 60) return "Plan name can be at most 60 characters.";
  if (!/^[A-Za-z][A-Za-z0-9 &()'.+-]*$/.test(t)) return "Plan name can contain letters, numbers, spaces and & ( ) ' . + - and must start with a letter.";
  return realTextProblem(t, "Plan name");
}

export function validateForm(form) {
  const errors = {};

  if (!form.catalog_version.trim()) {
    errors.catalog_version = "Catalog version is required.";
  } else if (!VERSION_RE.test(form.catalog_version.trim()) || form.catalog_version.trim().length > 60) {
    errors.catalog_version = "Catalog version must look like ZHR-COM-BILL-001-v9: letters, digits and hyphens, ending in -v and a number.";
  }
  const nameMsg = planNameProblem(form.name);
  if (nameMsg) errors.name = nameMsg;

  if (!form.is_contract_priced) {
    const monthly = form.monthly_price.trim();
    const annual = form.annual_price.trim();

    if (monthly === "" || annual === "") {
      if (monthly === "" && annual === "") {
        errors.monthly_price = "Monthly Price is required for self-serve plans.";
        errors.annual_price = "Annual Price is required for self-serve plans.";
      } else if (monthly === "") {
        errors.monthly_price = "Monthly Price is required for self-serve plans.";
      } else {
        errors.annual_price = "Annual Price is required for self-serve plans.";
      }
    } else {
      for (const key of ["monthly_price", "annual_price"]) {
        const label = key === "monthly_price" ? "Monthly" : "Annual";
        const raw = form[key].trim();
        const n = Number(raw);
        // the same rules as the server: a positive amount, at most two decimals, up to 1,000,000
        if (!/^\d+(\.\d+)?$/.test(raw) || !Number.isFinite(n)) {
          errors[key] = `${label} Price must be a number, for example 12 or 12.50.`;
        } else if (n <= 0) {
          errors[key] = `${label} Price must be greater than zero. Tick Contract Priced for a plan without a list price.`;
        } else if (n > 1_000_000) {
          errors[key] = `${label} Price can be at most 1,000,000.`;
        } else if (Math.round(n * 100) / 100 !== n) {
          errors[key] = `${label} Price can have at most two decimal places.`;
        }
      }
    }
  }

  return errors;
}

// A catalog version holds at most one plan per code, and the backend only has
// three codes (core / advanced / enterprise) — so a version is full once all
// three exist. Bump the trailing -vN to get the next free version, matching the
// server's suggest_next_catalog_version().
function suggestNextVersion(baseVersion, takenVersions) {
  const clean = (baseVersion || "").trim();
  const taken = new Set(takenVersions);
  const match = clean.match(/^(.*?)(\d+)$/);
  if (match) {
    const [, prefix, digits] = match;
    let n = parseInt(digits, 10);
    let candidate;
    do {
      n += 1;
      candidate = `${prefix}${n}`;
    } while (taken.has(candidate));
    return candidate;
  }
  let n = 2;
  while (taken.has(`${clean}-v${n}`)) n += 1;
  return `${clean}-v${n}`;
}

export default function BillingPlansPage() {
  const [plans, setPlans] = useState([]);
  const [total, setTotal] = useState(0);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState(null);
  const [formError, setFormError] = useState(null);
  const [editing, setEditing] = useState(null);
  const [creating, setCreating] = useState(false);
  const [form, setForm] = useState(BLANK_FORM);
  const [fieldErrors, setFieldErrors] = useState({});

  // Publish flow (Section 17, append-only + typed confirmation)
  const [publishOpen, setPublishOpen] = useState(false);
  const [publishVersion, setPublishVersion] = useState("");
  const [publishConfirm, setPublishConfirm] = useState("");
  const [publishing, setPublishing] = useState(false);
  const [publishError, setPublishError] = useState(null);
  const [cloning, setCloning] = useState(false);
  const [repricing, setRepricing] = useState(null);
  const [repriceForm, setRepriceForm] = useState({ monthly_price: "", annual_price: "" });
  const [repricing2, setRepricing2] = useState(false);
  const [repriceError, setRepriceError] = useState(null);
  const [repriceResult, setRepriceResult] = useState(null);

  // Distinct catalog versions present in the current data, and which are
  // fully published vs draft.
  // Super Admin BUG-02: the table shows one catalog version at a time (every version repeats every plan), and at most one draft
  // is open; "Create Draft Version" is offered only when there is none.
  // Super Admin BUG-05: the Billing Overview cards open this page filtered (?pricing=self_serve | contract). Those cards count
  // every version, so a pricing filter shows all versions and the numbers match.
  const [pricingFilter, setPricingFilter] = useState(() => {
    const v = new URLSearchParams(typeof window !== "undefined" ? window.location.search : "").get("pricing");
    return v === "self_serve" || v === "contract" ? v : "";
  });
  const [versionFilter, setVersionFilter] = useState(() => (pricingFilter ? "__all" : ""));
  const [showCurrencies, setShowCurrencies] = useState(false);
  const versions = useMemo(() => {
    const map = new Map();
    for (const p of plans) {
      if (!map.has(p.catalog_version)) {
        map.set(p.catalog_version, { total: 0, published: 0 });
      }
      const e = map.get(p.catalog_version);
      e.total += 1;
      if (p.is_published) e.published += 1;
    }
    return Array.from(map.entries()).map(([v, e]) => ({ version: v, ...e }));
  }, [plans]);
  const openDraft = useMemo(() => versions.filter((v) => v.published === 0).map((v) => v.version)
    .sort((a, b) => a.localeCompare(b, undefined, { numeric: true })).pop() || null, [versions]);
  const latestPublished = useMemo(() => versions.filter((v) => v.published > 0).map((v) => v.version)
    .sort((a, b) => a.localeCompare(b, undefined, { numeric: true })).pop() || null, [versions]);
  const shownVersion = versionFilter === "__all" ? null : (versionFilter || latestPublished || openDraft);
  const shownPlans = useMemo(() => (shownVersion ? plans.filter((p) => p.catalog_version === shownVersion) : plans)
    .filter((p) => (pricingFilter === "self_serve" ? p.is_self_serve_enabled : pricingFilter === "contract" ? p.is_contract_priced : true)),
  [plans, shownVersion, pricingFilter]);

  // A catalog version holds one plan per code. Detect the collision while the
  // user is still in the form so "Add Plan" is never a dead end that only fails
  // on submit with a server 409.
  const codesInVersion = useMemo(() => {
    const map = new Map();
    for (const p of plans) {
      if (!map.has(p.catalog_version)) map.set(p.catalog_version, new Set());
      map.get(p.catalog_version).add(String(p.code).toLowerCase());
    }
    return map;
  }, [plans]);

  const versionTaken = creating &&
    codesInVersion.get(form.catalog_version.trim())?.has(String(form.code).toLowerCase());
  const versionFull = creating &&
    (codesInVersion.get(form.catalog_version.trim())?.size ?? 0) >= PLAN_CODES.length;
  const nextVersion = useMemo(
    () => suggestNextVersion(form.catalog_version, plans.map(p => p.catalog_version)),
    [form.catalog_version, plans]
  );

  const loadPlans = useCallback(async () => {
    setLoading(true);
    try {
      setError(null);
      const data = await billingService.getPlans();
      setPlans(data.list || []);
      setTotal(data.total || 0);
    } catch (e) {
      console.error("Failed to load plans", e);
      setError(e.message || "Failed to load plans.");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => { loadPlans(); }, [loadPlans]);

  const set = (key, val) => setForm(f => ({ ...f, [key]: val }));

  // Super Admin BUG-03: a new plan goes into an open draft that has room for its code, or into the next version number —
  // chosen from a list, never typed.
  const versionChoices = useMemo(() => {
    const taken = plans.map(p => p.catalog_version);
    const sorted = [...new Set(taken)].filter(v => VERSION_RE.test(v)).sort((a, b) => a.localeCompare(b, undefined, { numeric: true }));
    const highest = sorted[sorted.length - 1] || BLANK_FORM.catalog_version;
    const code = String(form.code || "").toLowerCase();
    const drafts = versions.filter(v => v.published === 0 && VERSION_RE.test(v.version) && !codesInVersion.get(v.version)?.has(code))
      .map(v => ({ value: v.version, label: `${v.version} (open draft)` }));
    const next = sorted.length ? suggestNextVersion(highest, taken) : BLANK_FORM.catalog_version;
    return [...drafts, { value: next, label: `${next} (new version)` }];
  }, [plans, versions, codesInVersion, form.code]);

  const openCreate = () => {
    setCreating(true);
    setEditing(null);
    setFormError(null);
    setFieldErrors({});
    // The seeded v1 is already full, so defaulting to it would open the form in
    // a guaranteed-409 state. Start on the next free version instead.
    const taken = plans.map(p => p.catalog_version);
    const base = BLANK_FORM.catalog_version;
    const used = codesInVersion.get(base) ?? new Set();
    const openDraftWithRoom = versions.find(v => v.published === 0 && VERSION_RE.test(v.version)
      && !codesInVersion.get(v.version)?.has(String(BLANK_FORM.code)))?.version;
    const sorted = [...new Set(taken)].filter(v => VERSION_RE.test(v)).sort((a, b) => a.localeCompare(b, undefined, { numeric: true }));
    setForm({
      ...BLANK_FORM,
      catalog_version: openDraftWithRoom
        || (sorted.length ? suggestNextVersion(sorted[sorted.length - 1], taken)
          : (used.has(String(BLANK_FORM.code)) || used.size >= PLAN_CODES.length ? suggestNextVersion(base, taken) : base)),
    });
  };

  const openEdit = (plan) => {
    setEditing(plan);
    setCreating(false);
    setFormError(null);
    setFieldErrors({});
    setForm({
      code: plan.code,
      name: plan.name || "",
      catalog_version: plan.catalog_version,
      billing_metric: plan.billing_metric,
      is_active: plan.is_active,
      is_contract_priced: plan.is_contract_priced,
      monthly_price: plan.monthly_price != null ? String(plan.monthly_price) : "",
      annual_price: plan.annual_price != null ? String(plan.annual_price) : "",
      currency: plan.currency || "USD",
      description: plan.description || "",
    });
  };

  const closeModal = () => {
    setEditing(null);
    setCreating(false);
    setFormError(null);
    setFieldErrors({});
  };

  // Typing or toggling Contract Priced re-validates so the field-level state
  // stays truthful instead of showing a stale error next to a filled input.
  const applyChange = (patch) => {
    setForm(prev => {
      const next = { ...prev, ...patch };
      setFieldErrors(validateForm(next));
      return next;
    });
  };

  const handleBlur = () => {
    setFieldErrors(validateForm(form));
  };

  const handleSave = async () => {
    setFormError(null);
    const errors = validateForm(form);
    setFieldErrors(errors);
    if (Object.keys(errors).length > 0) {
      setFormError("Please fix the highlighted fields before saving.");
      return;
    }
    // Catch the duplicate locally so the user gets a fixable answer instead of
    // a server 409. The backend still guards this; this is just the fast path.
    if (!editing && versionTaken) {
      setFormError(
        `A ${String(form.code).toLowerCase()} plan already exists in ` +
        `'${form.catalog_version.trim()}'. Use version '${nextVersion}' to add ` +
        `another one, or edit the existing draft.`
      );
      return;
    }
    setSaving(true);
    try {
      const payload = {
        ...form,
        monthly_price: form.monthly_price.trim() !== "" ? Number(form.monthly_price) : null,
        annual_price: form.annual_price.trim() !== "" ? Number(form.annual_price) : null,
      };
      if (editing) {
        // PlanUpdateRequest does not include code
        const { code, ...updatePayload } = payload;
        await billingService.updatePlan(editing.id, updatePayload);
      } else {
        await billingService.createPlan(payload);
      }
      closeModal();
      loadPlans();
    } catch (e) {
      setFormError(e.message || "Failed to save plan.");
    } finally {
      setSaving(false);
    }
  };

  const openPublish = (version) => {
    setPublishError(null);
    setPublishVersion(version);
    setPublishConfirm("");
    setPublishOpen(true);
  };

  const closePublish = () => {
    setPublishOpen(false);
    setPublishVersion("");
    setPublishConfirm("");
    setPublishError(null);
  };

  const handlePublish = async () => {
    setPublishError(null);
    // Lightweight confirmation: the typed string MUST match the version.
    if (publishConfirm.trim() !== publishVersion) {
      setPublishError("Confirmation does not match the catalog version. Publication is irreversible.");
      return;
    }
    setPublishing(true);
    try {
      await catalogService.publishCatalogVersion(publishVersion);
      closePublish();
      loadPlans();
    } catch (e) {
      setPublishError(e.message || "Failed to publish catalog version.");
    } finally {
      setPublishing(false);
    }
  };

  // Published plans are immutable, so changing pricing means cutting a new
  // version. Copying the current set keeps every version COMPLETE — the
  // customer catalog serves only the latest published version, so a partial
  // version would hide the plans it omits.
  const handleNewVersion = async () => {
    setError(null);
    setCloning(true);
    try {
      const res = await catalogService.createCatalogVersion();
      await loadPlans();
      // show the new draft (a full copy of the live plans) instead of opening an empty Add Plan form
      setVersionFilter(res.catalog_version);
    } catch (e) {
      setError(e.message || "Failed to create a new catalog version.");
    } finally {
      setCloning(false);
    }
  };

  // Repricing a PUBLISHED plan. A published plan is append-only, so this does
  // not edit it in place: the backend applies the new rate to the next catalog
  // version, reconciles Stripe, and publishes that version. That is what makes
  // the change visible on the registration page. Subscribers already converted
  // onto the old version keep their rate.
  const openReprice = (plan) => {
    setRepricing(plan);
    setRepriceForm({
      monthly_price: plan.monthly_price != null ? String(plan.monthly_price) : "",
      annual_price: plan.annual_price != null ? String(plan.annual_price) : "",
    });
    setRepriceError(null);
    setRepriceResult(null);
  };

  const submitReprice = async () => {
    const monthly = repriceForm.monthly_price.trim();
    const annual = repriceForm.annual_price.trim();
    if (!repricing) return;

    if (!repricing.is_contract_priced) {
      if (monthly === "" || annual === "") {
        setRepriceError(
          "A self-serve plan needs both rates. Enter a monthly and an annual price."
        );
        return;
      }
    }
    for (const [label, val] of [["Monthly", monthly], ["Annual", annual]]) {
      if (val !== "" && !Number.isFinite(Number(val))) {
        setRepriceError(`${label} Price must be a number.`);
        return;
      }
      if (val !== "" && Number(val) < 0) {
        setRepriceError(`${label} Price cannot be negative.`);
        return;
      }
    }

    setRepricing2(true);
    setRepriceError(null);
    try {
      const res = await catalogService.repricePlan(
        String(repricing.code).toLowerCase(),
        monthly === "" ? null : Number(monthly),
        annual === "" ? null : Number(annual),
        true
      );
      setRepriceResult(res);
      loadPlans();
    } catch (e) {
      setRepriceError(e.message || "Failed to change the rate.");
    } finally {
      setRepricing2(false);
    }
  };

  const isOpen = editing || creating;

  if (loading) {
    return (
      <div className="space-y-6 font-sans">
        <PageHeader title="Plans & Catalog" description="Manage the billing plan catalog" />
        <div className="flex items-center justify-center py-24">
          <Loader2 className="h-8 w-8 animate-spin text-blue-600" />
        </div>
      </div>
    );
  }

  return (
    <div className="space-y-6 font-sans">
      <PageHeader
        title="Plans & Catalog"
        description={`${total} plan${total !== 1 ? "s" : ""} in catalog`}
        action={
          <div className="flex max-w-full flex-wrap items-center gap-2">
            <button
              onClick={loadPlans}
              className="p-2 rounded-xl border border-slate-200 hover:bg-blue-50 hover:text-blue-600 hover:border-blue-200 text-slate-500 transition"
              title="Refresh"
            >
              <RefreshCw className="h-4 w-4" />
            </button>
            <button
              onClick={() => setShowCurrencies(true)}
              className="flex items-center gap-2 rounded-lg border border-slate-300 text-slate-700 px-4 py-2.5 text-sm font-semibold hover:bg-slate-50 transition"
              title="Choose the currencies plans and discounts can be priced in"
            >
              Currencies
            </button>
            {openDraft ? (
              <button
                onClick={() => setVersionFilter(openDraft)}
                className="flex items-center gap-2 rounded-lg border border-amber-300 bg-amber-50 text-amber-800 px-4 py-2.5 text-sm font-semibold hover:bg-amber-100 transition"
                title={`Draft ${openDraft} is open. Re-price or add plans there, then publish it. Only one draft can be open at a time.`}
              >
                <GitBranch className="h-4 w-4" /> Open draft {openDraft.split("-").pop()}
              </button>
            ) : (
              <button
                onClick={handleNewVersion}
                disabled={cloning || versions.length === 0}
                className="flex items-center gap-2 rounded-lg border border-slate-300 text-slate-700 px-4 py-2.5 text-sm font-semibold hover:bg-slate-50 transition disabled:opacity-40 disabled:cursor-not-allowed"
                title="Copy every plan of the live catalog into a new draft version, to change prices for everyone and publish later"
              >
                <GitBranch className="h-4 w-4" />
                {cloning ? "Creating…" : "Create Draft Version"}
              </button>
            )}
            <button
              onClick={() => openPublish(versions.find(v => v.published < v.total)?.version || plans[0]?.catalog_version || "")}
              disabled={versions.length === 0}
              className="flex items-center gap-2 rounded-lg border border-blue-600 text-blue-600 px-4 py-2.5 text-sm font-semibold hover:bg-blue-50 transition disabled:opacity-40 disabled:cursor-not-allowed"
              title="Publish a catalog version (irreversible, confirms by typed version)"
            >
              <Send className="h-4 w-4" /> Publish Version
            </button>
            <button
              onClick={openCreate}
              title="Add one new plan (for example a new tier) to a catalog version"
              className="flex items-center gap-2 rounded-lg bg-blue-600 hover:bg-blue-700 text-white px-4 py-2.5 text-sm font-semibold transition shadow-[0_4px_14px_rgba(59,130,246,0.3)]"
            >
              <Plus className="h-4 w-4" /> Add Plan
            </button>
          </div>
        }
      />

      {error && (
        <div className="rounded-2xl border border-red-200 bg-red-50 p-4 text-red-700 text-sm flex items-center gap-3">
          <AlertTriangle className="h-5 w-5 flex-shrink-0" />
          <span>{error}</span>
          <button onClick={loadPlans} className="ml-auto text-red-600 underline text-xs font-semibold">Retry</button>
        </div>
      )}

      {(versions.length > 1 || pricingFilter) && (
        <div className="flex flex-wrap items-center gap-3 text-sm">
          <label htmlFor="plan-version-filter" className="font-semibold text-slate-600">Catalog version</label>
          <select id="plan-version-filter" value={versionFilter || shownVersion || "__all"} onChange={(e) => setVersionFilter(e.target.value)}
            className="rounded-xl border border-slate-200 bg-white py-2 px-3 text-sm text-slate-800">
            {[...versions].sort((a, b) => b.version.localeCompare(a.version, undefined, { numeric: true })).map((v) => (
              <option key={v.version} value={v.version}>
                {v.version}{v.version === latestPublished ? " — live" : v.published === 0 ? " — draft" : " — published earlier"}
              </option>
            ))}
            <option value="__all">All versions ({plans.length} rows)</option>
          </select>
          <span className="text-xs text-slate-500">Each version is a full copy of the catalog, so a plan appears once per version.</span>
          {pricingFilter && (
            <span data-testid="pricing-filter" className="inline-flex items-center gap-1 rounded-full bg-blue-50 px-3 py-1 text-xs font-semibold text-blue-700">
              {pricingFilter === "self_serve" ? "Self-serve plans" : "Contract priced (Enterprise)"}
              <button type="button" aria-label="Clear the pricing filter" onClick={() => { setPricingFilter(""); setVersionFilter(""); }}
                className="ml-1 rounded-full px-1 hover:bg-blue-100">×</button>
            </span>
          )}
        </div>
      )}

      {showCurrencies && <ManageCurrencies onClose={() => setShowCurrencies(false)} />}

      <div className="rounded-2xl border border-slate-200 bg-white shadow-sm overflow-hidden">
        {plans.length === 0 ? (
          <div className="text-center py-16 text-slate-400">
            <Package className="h-12 w-12 mx-auto mb-3 opacity-30" />
            <p className="font-medium">No plans configured yet.</p>
            <p className="text-xs mt-1">Plans are seeded automatically on first server startup.</p>
            <button onClick={openCreate} className="mt-4 text-sm font-semibold text-blue-600 hover:underline">+ Add a plan manually</button>
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left border-collapse">
              <thead>
                <tr className="border-b border-slate-100 text-xs font-semibold uppercase tracking-wider text-slate-400 bg-slate-50/50">
                  <th className="py-3.5 px-5">Plan</th>
                  <th className="py-3.5 px-5">Billing Metric</th>
                  <th className="py-3.5 px-5">Monthly</th>
                  <th className="py-3.5 px-5">Annual</th>
                  <th className="py-3.5 px-5">Version</th>
                  <th className="py-3.5 px-5">Published</th>
                  <th className="py-3.5 px-5">Self-Serve</th>
                  <th className="py-3.5 px-5">Active</th>
                  <th className="py-3.5 px-5 text-right">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {shownPlans.map((plan) => (
                  <tr key={plan.id} className="text-sm hover:bg-blue-50/40 transition group">
                    <td className="py-4 px-5">
                      <div className="flex items-center gap-2.5">
                        <div className={`w-8 h-8 rounded-xl flex items-center justify-center text-xs font-bold shrink-0 ${
                          plan.is_contract_priced
                            ? "bg-amber-50 text-amber-600"
                            : "bg-blue-50 text-blue-600"
                        }`}>
                          {plan.code?.charAt(0)?.toUpperCase() || "?"}
                        </div>
                        <div>
                          <p className="font-semibold text-slate-900">{plan.name || "—"}</p>
                          <span className={`text-[10px] font-bold uppercase tracking-wide px-1.5 py-0.5 rounded-md ${
                            plan.is_contract_priced
                              ? "bg-amber-50 text-amber-600"
                              : "bg-blue-50 text-blue-600"
                          }`}>
                            {plan.code}
                          </span>
                        </div>
                      </div>
                    </td>
                    <td className="py-4 px-5 text-slate-500 capitalize text-[13px]">
                      {plan.billing_metric?.replace(/_/g, " ")}
                    </td>
                    <td className="py-4 px-5">
                      <PriceCell price={plan.monthly_price} />
                    </td>
                    <td className="py-4 px-5">
                      <PriceCell price={plan.annual_price} />
                    </td>
                    <td className="py-4 px-5">
                      <span className="text-[11px] font-mono text-slate-400 bg-slate-100 px-2 py-0.5 rounded-md">{plan.catalog_version}</span>
                    </td>
                    <td className="py-4 px-5">
                      {plan.is_published ? (
                        <span className="inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[11px] font-semibold bg-green-50 text-green-600 border border-green-100">
                          <CheckCircle className="h-3 w-3" /> Published
                        </span>
                      ) : (
                        <span className="inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[11px] font-semibold bg-slate-100 text-slate-500 border border-slate-200">
                          <Lock className="h-3 w-3" /> Draft
                        </span>
                      )}
                    </td>
                    <td className="py-4 px-5">
                      {plan.is_self_serve_enabled ? (
                        <span className="inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[11px] font-semibold bg-green-50 text-green-600 border border-green-100">
                          <CheckCircle className="h-3 w-3" /> Yes
                        </span>
                      ) : (
                        <span className="inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[11px] font-semibold bg-slate-50 text-slate-400 border border-slate-100">
                          <XCircle className="h-3 w-3" /> No
                        </span>
                      )}
                    </td>
                    <td className="py-4 px-5">
                      {plan.is_active
                        ? <CheckCircle className="h-4 w-4 text-green-500" />
                        : <XCircle className="h-4 w-4 text-red-400" />
                      }
                    </td>
                    <td className="py-4 px-5 text-right whitespace-nowrap">
                      {plan.is_published ? (
                        <button
                          onClick={() => openReprice(plan)}
                          aria-label={`Change price of ${plan.name || plan.code} ${plan.catalog_version}`}
                          className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 px-2.5 py-1.5 text-xs font-semibold text-slate-600 hover:text-blue-700 hover:border-blue-200 hover:bg-blue-50 transition"
                          title={`Change the rate for ${plan.name || plan.code}. This cuts a new catalog version, syncs Stripe, and publishes it — the registration page picks it up immediately. Existing subscribers keep their current rate.`}
                        >
                          <DollarSign className="h-3.5 w-3.5" /> Change price
                        </button>
                      ) : (
                        <button
                          onClick={() => openEdit(plan)}
                          aria-label={`Edit ${plan.name || plan.code} ${plan.catalog_version}`}
                          className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 px-2.5 py-1.5 text-xs font-semibold text-slate-600 hover:text-blue-700 hover:border-blue-200 hover:bg-blue-50 transition"
                          title="Edit this draft plan"
                        >
                          <Edit3 className="h-3.5 w-3.5" /> Edit
                        </button>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {/* Create / Edit Modal */}
      {isOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 backdrop-blur-sm p-4">
          <div className="bg-white rounded-2xl w-full max-w-lg shadow-2xl border border-slate-200 max-h-[90vh] overflow-y-auto">
            {/* Modal header */}
            <div className="flex items-center justify-between px-6 py-5 border-b border-slate-100">
              <div className="flex items-center gap-2.5">
                <div className="w-9 h-9 rounded-xl bg-blue-50 flex items-center justify-center">
                  <Package className="h-5 w-5 text-blue-600" />
                </div>
                <h3 className="text-base font-bold text-slate-900">
                  {creating ? "Add Plan" : `Edit: ${editing?.name || editing?.code}`}
                </h3>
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

              {/* Self-serve info note */}
              <div className="flex items-start gap-2 bg-amber-50 text-amber-700 rounded-xl px-4 py-3 text-xs border border-amber-100">
                <Info className="h-4 w-4 flex-shrink-0 mt-0.5" />
                <span><strong>Self-serve</strong> is computed automatically: it enables when both monthly & annual prices are set and <strong>Contract Priced</strong> is off.</span>
              </div>

              {creating && (
                <div>
                  <FieldLabel required>Code</FieldLabel>
                  <Select value={form.code} onChange={e => set("code", e.target.value)}>
                    <option value="core">Core</option>
                    <option value="advanced">Advanced</option>
                    <option value="enterprise">Enterprise</option>
                  </Select>
                </div>
              )}

              <div>
                <FieldLabel>Name</FieldLabel>
                <Input
                  type="text"
                  value={form.name}
                  onChange={e => applyChange({ name: e.target.value })}
                  onBlur={handleBlur}
                  invalid={!!fieldErrors.name}
                  maxLength={60}
                  placeholder="e.g. Core Plan"
                />
                {fieldErrors.name && <FieldError>{fieldErrors.name}</FieldError>}
              </div>

              <div>
                <FieldLabel required>Catalog Version</FieldLabel>
                {creating ? (
                  <Select value={form.catalog_version} onChange={e => applyChange({ catalog_version: e.target.value })} aria-label="Catalog version">
                    {!versionChoices.some(c => c.value === form.catalog_version) && form.catalog_version && (
                      <option value={form.catalog_version}>{form.catalog_version}</option>
                    )}
                    {versionChoices.map(c => <option key={c.value} value={c.value}>{c.label}</option>)}
                  </Select>
                ) : (
                  <p className="rounded-xl border border-slate-200 bg-slate-50 px-4 py-2.5 font-mono text-sm text-slate-700" aria-label="Catalog version">{form.catalog_version}</p>
                )}
                {fieldErrors.catalog_version && <FieldError>{fieldErrors.catalog_version}</FieldError>}
                {versionTaken && (
                  <div className="mt-2 rounded-md border border-amber-300 bg-amber-50 px-3 py-2">
                    <p className="text-[12px] text-amber-900">
                      <span className="font-semibold">Collision:</span>{" "}
                      {versionFull
                        ? `'${form.catalog_version.trim()}' already has all ${PLAN_CODES.length} plans.`
                        : `'${form.catalog_version.trim()}' already has a ${String(form.code).toLowerCase()} plan.`}{" "}
                      One plan per code per version.
                    </p>
                    <button
                      type="button"
                      onClick={() => set("catalog_version", nextVersion)}
                      className="mt-1.5 text-[12px] font-semibold text-amber-900 underline hover:text-amber-700"
                    >
                      Use next version: {nextVersion}
                    </button>
                  </div>
                )}
              </div>

              <div>
                <FieldLabel>Billing Metric</FieldLabel>
                <Select value={form.billing_metric} onChange={e => set("billing_metric", e.target.value)}>
                  <option value="active_workforce">Active Workforce</option>
                  <option value="committed_workforce">Committed Workforce</option>
                  <option value="contract_defined">Contract Defined</option>
                </Select>
              </div>

              <div className="grid grid-cols-2 gap-4">
                <div>
                  <FieldLabel required={!form.is_contract_priced}>Monthly Price</FieldLabel>
                  <div className="relative">
                    <span className="absolute left-3.5 top-1/2 -translate-y-1/2 text-slate-400 text-sm">$</span>
                    <Input
                      type="number"
                      step="0.01"
                      min="0"
                      value={form.monthly_price}
                      onChange={e => applyChange({ monthly_price: e.target.value })}
                      onBlur={handleBlur}
                      invalid={!!fieldErrors.monthly_price}
                      placeholder="0.00"
                      style={{ paddingLeft: "1.75rem" }}
                    />
                  </div>
                  {fieldErrors.monthly_price && <FieldError>{fieldErrors.monthly_price}</FieldError>}
                </div>
                <div>
                  <FieldLabel required={!form.is_contract_priced}>Annual Price</FieldLabel>
                  <div className="relative">
                    <span className="absolute left-3.5 top-1/2 -translate-y-1/2 text-slate-400 text-sm">$</span>
                    <Input
                      type="number"
                      step="0.01"
                      min="0"
                      value={form.annual_price}
                      onChange={e => applyChange({ annual_price: e.target.value })}
                      onBlur={handleBlur}
                      invalid={!!fieldErrors.annual_price}
                      placeholder="0.00"
                      style={{ paddingLeft: "1.75rem" }}
                    />
                  </div>
                  {fieldErrors.annual_price && <FieldError>{fieldErrors.annual_price}</FieldError>}
                </div>
              </div>
              {!form.is_contract_priced && (
                <p className="text-xs text-slate-400 -mt-2">
                  Required for self-serve plans. Leave blank only when <span className="font-semibold text-slate-500">Contract Priced</span> is on.
                </p>
              )}

              <div>
                <FieldLabel>Currency</FieldLabel>
<CurrencyPicker id="plan-currency" value={form.currency} onChange={(v) => set("currency", v)} />
              </div>

              <div>
                <FieldLabel>Description</FieldLabel>
                <textarea
                  rows={2}
                  value={form.description}
                  onChange={e => set("description", e.target.value)}
                  placeholder="Brief description of this plan…"
                  className="w-full rounded-lg border border-slate-200 bg-white hover:border-blue-400 py-2.5 px-4 text-sm text-slate-800 outline-none focus:border-blue-500 focus:ring-2 focus:ring-[#3B82F6]/30 transition resize-none"
                />
              </div>

              <div className="flex items-center gap-6 pt-1">
                <label className="flex items-center gap-2 cursor-pointer select-none">
                  <input
                    type="checkbox"
                    checked={form.is_active}
                    onChange={e => set("is_active", e.target.checked)}
                    className="w-4 h-4 rounded border-slate-300 accent-blue-600"
                  />
                  <span className="text-sm font-medium text-slate-700">Active</span>
                </label>
                <label className="flex items-center gap-2 cursor-pointer select-none">
                  <input
                    type="checkbox"
                    checked={form.is_contract_priced}
                    onChange={e => applyChange({ is_contract_priced: e.target.checked })}
                    className="w-4 h-4 rounded border-slate-300 accent-blue-600"
                  />
                  <span className="text-sm font-medium text-slate-700">Contract Priced</span>
                </label>
              </div>
            </div>

            {/* Modal footer */}
            <div className="flex items-center justify-end gap-3 px-6 py-4 border-t border-slate-100 bg-slate-50/50">
              <button
                onClick={closeModal}
                className="px-4 py-2 rounded-lg border border-slate-200 text-sm text-slate-600 hover:bg-blue-50 hover:text-blue-700 hover:border-blue-200 font-medium transition"
              >
                Cancel
              </button>
              <button
                onClick={handleSave}
                disabled={saving}
                className="flex items-center gap-2 px-5 py-2 rounded-lg bg-blue-600 text-white text-sm font-semibold hover:bg-blue-700 disabled:opacity-60 transition shadow-sm"
              >
                {saving ? <Loader2 className="h-4 w-4 animate-spin" /> : <Save className="h-4 w-4" />}
                {creating ? "Create Plan" : "Save Changes"}
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Publish Version Modal (Section 17: append-only, typed confirmation) */}
      {repricing && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 backdrop-blur-sm p-4">
          <div className="bg-white rounded-2xl w-full max-w-md shadow-2xl border border-slate-200">
            <div className="flex items-center justify-between px-6 py-5 border-b border-slate-100">
              <div className="flex items-center gap-2.5">
                <div className="w-9 h-9 rounded-xl bg-blue-50 flex items-center justify-center">
                  <DollarSign className="h-5 w-5 text-blue-600" />
                </div>
                <h3 className="text-base font-bold text-slate-900">
                  Change Rate: {repricing.name || String(repricing.code).toUpperCase()}
                </h3>
              </div>
              <button
                onClick={() => { setRepricing(null); setRepriceError(null); setRepriceResult(null); }}
                className="p-1.5 hover:bg-slate-100 rounded-lg transition"
              >
                <X className="h-5 w-5 text-slate-400" />
              </button>
            </div>

            <div className="px-6 py-5 space-y-4">
              {repriceResult ? (
                <div className="space-y-3">
                  <div className="flex items-start gap-2 bg-emerald-50 text-emerald-700 rounded-xl px-4 py-3 text-xs border border-emerald-100">
                    <CheckCircle className="h-4 w-4 flex-shrink-0 mt-0.5" />
                    <span>
                      <strong>Rate updated and published.</strong> Catalog version{" "}
                      <strong>{repriceResult.catalog_version}</strong> is now the live
                      version, so the registration page shows the new price.
                    </span>
                  </div>
                  <div className="rounded-xl border border-slate-200 text-xs divide-y divide-slate-100">
                    <div className="flex justify-between px-4 py-2.5">
                      <span className="text-slate-500">Previous monthly</span>
                      <span className="font-semibold text-slate-800">
                        {repriceResult.before?.monthly_price != null ? `$${repriceResult.before.monthly_price}` : "—"}
                      </span>
                    </div>
                    <div className="flex justify-between px-4 py-2.5">
                      <span className="text-slate-500">New monthly</span>
                      <span className="font-semibold text-slate-900">
                        {repriceResult.after?.monthly_price != null ? `$${repriceResult.after.monthly_price}` : "—"}
                      </span>
                    </div>
                    <div className="flex justify-between px-4 py-2.5">
                      <span className="text-slate-500">New annual</span>
                      <span className="font-semibold text-slate-900">
                        {repriceResult.after?.annual_price != null ? `$${repriceResult.after.annual_price}` : "—"}
                      </span>
                    </div>
                    <div className="flex justify-between px-4 py-2.5">
                      <span className="text-slate-500">Stripe</span>
                      <span className="font-semibold text-slate-800">
                        {repriceResult.drift === false
                          ? "Synced"
                          : repriceResult.drift === "stripe_disabled"
                            ? "Not configured"
                            : "Needs attention"}
                      </span>
                    </div>
                  </div>
                  <p className="text-[11px] text-slate-500 leading-relaxed">
                    Existing subscribers stay on{" "}
                    <span className="font-mono">{repricing.catalog_version}</span> and keep
                    the rate they signed up at. Only new sign-ups use the new price.
                  </p>
                  <button
                    onClick={() => { setRepricing(null); setRepriceResult(null); }}
                    className="w-full rounded-xl bg-blue-600 hover:bg-blue-700 text-white py-2.5 text-sm font-semibold transition"
                  >
                    Done
                  </button>
                </div>
              ) : (
                <>
                  <div className="flex items-start gap-2 bg-amber-50 text-amber-800 rounded-xl px-4 py-3 text-xs border border-amber-100">
                    <Info className="h-4 w-4 flex-shrink-0 mt-0.5" />
                    <span>
                      This creates the <strong>next catalog version</strong>, syncs Stripe,
                      and publishes it. The registration page shows the new rate
                      immediately. Subscribers already on{" "}
                      <span className="font-mono">{repricing.catalog_version}</span> keep
                      their current rate.
                    </span>
                  </div>

                  <div className="grid grid-cols-2 gap-3">
                    <div>
                      <FieldLabel required={!repricing.is_contract_priced}>Monthly Price</FieldLabel>
                      <Input
                        type="text"
                        inputMode="decimal"
                        value={repriceForm.monthly_price}
                        onChange={e => setRepriceForm(f => ({ ...f, monthly_price: e.target.value }))}
                        placeholder="e.g. 12"
                        disabled={repricing.is_contract_priced}
                      />
                    </div>
                    <div>
                      <FieldLabel required={!repricing.is_contract_priced}>Annual Price</FieldLabel>
                      <Input
                        type="text"
                        inputMode="decimal"
                        value={repriceForm.annual_price}
                        onChange={e => setRepriceForm(f => ({ ...f, annual_price: e.target.value }))}
                        placeholder="e.g. 120"
                        disabled={repricing.is_contract_priced}
                      />
                    </div>
                  </div>

                  {repricing.is_contract_priced && (
                    <p className="text-[11px] text-slate-500">
                      This plan is contract-priced, so it has no self-serve rate to change.
                    </p>
                  )}

                  {repriceError && (
                    <div className="rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-xs text-red-700 flex items-start gap-2">
                      <AlertTriangle className="h-4 w-4 flex-shrink-0 mt-0.5" />
                      <span>{repriceError}</span>
                    </div>
                  )}

                  <button
                    onClick={submitReprice}
                    disabled={repricing2 || repricing.is_contract_priced}
                    className="w-full flex items-center justify-center gap-2 rounded-xl bg-blue-600 hover:bg-blue-700 disabled:opacity-50 text-white py-2.5 text-sm font-semibold transition"
                  >
                    {repricing2 ? (
                      <>
                        <Loader2 className="h-4 w-4 animate-spin" /> Updating…
                      </>
                    ) : (
                      <>
                        <DollarSign className="h-4 w-4" /> Update Rate &amp; Publish
                      </>
                    )}
                  </button>
                </>
              )}
            </div>
          </div>
        </div>
      )}

      {publishOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 backdrop-blur-sm p-4">
          <div className="bg-white rounded-2xl w-full max-w-md shadow-2xl border border-slate-200">
            <div className="flex items-center justify-between px-6 py-5 border-b border-slate-100">
              <div className="flex items-center gap-2.5">
                <div className="w-9 h-9 rounded-xl bg-blue-50 flex items-center justify-center">
                  <Send className="h-5 w-5 text-blue-600" />
                </div>
                <h3 className="text-base font-bold text-slate-900">Publish Catalog Version</h3>
              </div>
              <button onClick={closePublish} className="p-1.5 hover:bg-slate-100 rounded-lg transition">
                <X className="h-5 w-5 text-slate-400" />
              </button>
            </div>

            <div className="px-6 py-5 space-y-4">
              <div className="flex items-start gap-2 bg-red-50 text-red-600 rounded-xl px-4 py-3 text-xs border border-red-100">
                <AlertTriangle className="h-4 w-4 flex-shrink-0 mt-0.5" />
                <span><strong>Publishing is irreversible & append-only.</strong> Once published, prices can never be edited — create a new catalog version instead. Type the version below to confirm.</span>
              </div>

              <div>
                <FieldLabel required>Catalog Version to Publish</FieldLabel>
                <Select value={publishVersion} onChange={e => setPublishVersion(e.target.value)}>
                  {versions.map(v => (
                    <option key={v.version} value={v.version}>
                      {v.version} ({v.published}/{v.total} published)
                    </option>
                  ))}
                </Select>
              </div>

              <div>
                <FieldLabel required>Type the exact version to confirm</FieldLabel>
                <Input
                  type="text"
                  value={publishConfirm}
                  onChange={e => setPublishConfirm(e.target.value)}
                  placeholder={publishVersion}
                />
              </div>

              {publishError && (
                <div className="flex items-center gap-2 bg-red-50 text-red-600 rounded-xl px-4 py-3 text-sm border border-red-100">
                  <AlertTriangle className="h-4 w-4 flex-shrink-0" />
                  {publishError}
                </div>
              )}
            </div>

            <div className="flex items-center justify-end gap-3 px-6 py-4 border-t border-slate-100 bg-slate-50/50">
              <button
                onClick={closePublish}
                className="px-4 py-2 rounded-lg border border-slate-200 text-sm text-slate-600 hover:bg-blue-50 hover:text-blue-700 hover:border-blue-200 font-medium transition"
              >
                Cancel
              </button>
              <button
                onClick={handlePublish}
                disabled={publishing}
                className="flex items-center gap-2 px-5 py-2 rounded-lg bg-blue-600 text-white text-sm font-semibold hover:bg-blue-700 disabled:opacity-60 transition shadow-sm"
              >
                {publishing ? <Loader2 className="h-4 w-4 animate-spin" /> : <Send className="h-4 w-4" />}
                Publish Version
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
