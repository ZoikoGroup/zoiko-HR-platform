/**
 * Super Admin: create an organization and its first administrator (POST /super-admin/organizations).
 *
 * Opened from Organizations → Add Organization and from the Command Center's Create Organization. The same field
 * rules as self-registration run here and on the server (organization and person names, email, industry and country
 * from fixed lists, phone for the chosen country, a real time zone); a server refusal lands under its field. On
 * success the one-time temporary password is shown with Copy, because it is never shown again.
 */
import { useMemo, useState } from "react";
import { CheckCircle, Copy, Eye, EyeOff, Loader2, X } from "lucide-react";
import SearchableSelect from "../SearchableSelect";
import PhoneField from "../PhoneField";
import { superAdminService } from "../../service/superAdminService";
import { COUNTRY_CHOICES, INDUSTRIES, validateFields } from "../../utils/fieldRules";
import { BROWSER_TZ, matchTimeZone, timeZoneOptions } from "../../utils/timeZones";

const EMPTY = {
  organization: "", admin_name: "", admin_email: "", plan_code: "core", billing_cycle: "monthly",
  industry: "", country: "", timezone: BROWSER_TZ || "", phone: "",
};

const SPEC = {
  organization: ["org_name", { required: true, requiredMessage: "Enter the organization's name." }],
  admin_name: ["person_full_name", { required: true, requiredMessage: "Enter the administrator's full name." }],
  admin_email: ["email", { required: true, requiredMessage: "Enter the administrator's work email." }],
  industry: ["industry", {}],
  country: ["country", {}],
};

/** {field: message} from a 422 the server answered per field. */
export function serverFieldErrors(err) {
  const out = {};
  for (const v of err?.validation || []) {
    const field = Array.isArray(v?.loc) ? v.loc[v.loc.length - 1] : null;
    if (typeof field === "string" && v?.msg) out[field] = String(v.msg).replace(/^Value error, /, "");
  }
  return out;
}

export default function CreateOrganizationDialog({ onClose, onCreated }) {
  const [form, setForm] = useState(EMPTY);
  const [errors, setErrors] = useState({});
  const [error, setError] = useState("");
  const [pending, setPending] = useState(false);
  const [created, setCreated] = useState(null);
  const [showPassword, setShowPassword] = useState(false);
  const [copied, setCopied] = useState(false);

  const industryOptions = useMemo(() => INDUSTRIES.map((i) => ({ value: i, label: i })), []);
  const countryOptions = useMemo(() => COUNTRY_CHOICES.map((c) => ({ value: c.name, label: c.name, keywords: [c.code] })), []);
  const zoneOptions = useMemo(() => timeZoneOptions(), []);

  const set = (k, v) => {
    setForm((f) => ({ ...f, [k]: v }));
    setErrors((e) => (e[k] ? { ...e, [k]: undefined } : e));
  };
  const check = (k) => {
    if (!SPEC[k]) return;
    const found = validateFields(form, { [k]: SPEC[k] });
    setErrors((e) => ({ ...e, [k]: found[k] }));
  };

  async function submit(e) {
    e.preventDefault();
    if (pending) return;
    const found = validateFields(form, SPEC);
    if (form.phone && !form.country) found.country = "Select the country so the phone number can be checked.";
    if (Object.values(found).some(Boolean)) {
      setErrors(found);
      setError("Fix the highlighted fields.");
      return;
    }
    setPending(true);
    setError("");
    try {
      const body = Object.fromEntries(Object.entries(form).map(([k, v]) => [k, typeof v === "string" ? v.trim() : v])
        .filter(([, v]) => v !== ""));
      const res = await superAdminService.createOrganization(body);
      setCreated(res);
      onCreated?.(res);
    } catch (err) {
      const fields = serverFieldErrors(err);
      if (Object.keys(fields).length) {
        setErrors(fields);
        setError("Fix the highlighted fields.");
      } else {
        setError(err?.message || "Could not create the organization.");
      }
    } finally {
      setPending(false);
    }
  }

  const copy = async () => {
    try { await navigator.clipboard.writeText(created.temporary_password); setCopied(true); } catch { setCopied(false); }
  };

  const input = (k) => `mt-1 w-full rounded-xl border px-3 py-2 text-sm font-normal focus:outline-none focus:ring-2 ${
    errors[k] ? "border-red-300 focus:ring-red-200" : "border-slate-200 focus:border-blue-500 focus:ring-blue-200"}`;
  const Err = ({ k }) => (errors[k] ? <p id={`co-${k}-err`} className="mt-1 text-xs font-medium text-red-600">{errors[k]}</p> : null);
  const label = "block text-sm font-semibold text-slate-700";

  if (created) {
    return (
      <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-4 backdrop-blur-sm" role="dialog" aria-modal="true" aria-label="Organization created">
        <div className="w-full max-w-md rounded-2xl bg-white p-6 shadow-2xl">
          <div className="mb-4 flex items-center gap-3">
            <div className="flex h-11 w-11 items-center justify-center rounded-xl bg-emerald-50"><CheckCircle className="h-6 w-6 text-emerald-600" /></div>
            <div>
              <h2 className="text-lg font-bold text-slate-900">{created.organization_name || "Organization"} is ready</h2>
              <p className="text-sm text-slate-500">An evaluation has started. Share the sign-in details with the administrator.</p>
            </div>
          </div>
          <dl className="space-y-3 rounded-xl border border-slate-200 bg-slate-50 p-4 text-sm">
            <div><dt className="text-xs font-semibold uppercase tracking-wide text-slate-400">Administrator</dt><dd className="font-semibold text-slate-800">{created.admin_email}</dd></div>
            {created.temporary_password && (
              <div>
                <dt className="text-xs font-semibold uppercase tracking-wide text-slate-400">Temporary password (shown once)</dt>
                <dd className="mt-1 flex items-center justify-between gap-2">
                  <code className="select-all font-mono font-bold text-slate-800">{showPassword ? created.temporary_password : "••••••••••••"}</code>
                  <span className="flex items-center gap-1">
                    <button type="button" onClick={copy} className="inline-flex items-center gap-1 rounded-lg px-2 py-1 text-xs font-semibold text-slate-600 hover:bg-white">
                      <Copy className="h-3.5 w-3.5" /> {copied ? "Copied" : "Copy"}
                    </button>
                    <button type="button" onClick={() => setShowPassword((v) => !v)} aria-label={showPassword ? "Hide password" : "Show password"}
                      className="rounded-lg p-1.5 text-slate-500 hover:bg-white">
                      {showPassword ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}
                    </button>
                  </span>
                </dd>
              </div>
            )}
          </dl>
          <p className="mt-3 text-xs text-slate-500">They must choose a new password the first time they sign in.</p>
          <div className="mt-5 flex justify-end">
            <button type="button" onClick={onClose} className="rounded-xl bg-blue-600 px-5 py-2.5 text-sm font-semibold text-white hover:bg-blue-700">Done</button>
          </div>
        </div>
      </div>
    );
  }

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-4 backdrop-blur-sm" role="dialog" aria-modal="true" aria-label="Create organization"
      onClick={() => { if (!pending) onClose(); }}>
      <form noValidate onSubmit={submit} onClick={(e) => e.stopPropagation()}
        className="max-h-[92vh] w-full max-w-xl overflow-y-auto rounded-2xl bg-white p-6 shadow-2xl">
        <div className="flex items-start justify-between gap-4">
          <div>
            <h2 className="text-lg font-bold text-slate-900">Create organization</h2>
            <p className="mt-0.5 text-xs text-slate-500">Creates the organization and its first administrator, and starts an evaluation.</p>
          </div>
          <button type="button" onClick={onClose} disabled={pending} aria-label="Close" className="rounded-lg p-1.5 text-slate-400 hover:bg-slate-100"><X className="h-4 w-4" /></button>
        </div>
        {error && <div className="mt-3 rounded-xl border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-700" role="alert">{error}</div>}
        <fieldset disabled={pending} className="mt-4 space-y-3">
          <label className={label}>Organization name <span className="text-red-500">*</span>
            <input className={input("organization")} maxLength={150} value={form.organization} placeholder="Acme Ltd"
              aria-invalid={Boolean(errors.organization)} aria-describedby={errors.organization ? "co-organization-err" : undefined}
              onChange={(e) => set("organization", e.target.value)} onBlur={() => check("organization")} />
            <Err k="organization" />
          </label>
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <label className={label}>Administrator name <span className="text-red-500">*</span>
              <input className={input("admin_name")} maxLength={100} value={form.admin_name} placeholder="Jane Smith"
                aria-invalid={Boolean(errors.admin_name)} onChange={(e) => set("admin_name", e.target.value)} onBlur={() => check("admin_name")} />
              <Err k="admin_name" />
            </label>
            <label className={label}>Administrator email <span className="text-red-500">*</span>
              <input className={input("admin_email")} type="email" maxLength={254} value={form.admin_email} placeholder="jane@acme.com"
                aria-invalid={Boolean(errors.admin_email)} onChange={(e) => set("admin_email", e.target.value)} onBlur={() => check("admin_email")} />
              <Err k="admin_email" />
            </label>
          </div>
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <label className={label}>Plan
              <select className={input("plan_code")} value={form.plan_code} onChange={(e) => set("plan_code", e.target.value)}>
                <option value="core">Core</option>
                <option value="advanced">Advanced</option>
              </select>
            </label>
            <label className={label}>Billing cycle
              <select className={input("billing_cycle")} value={form.billing_cycle} onChange={(e) => set("billing_cycle", e.target.value)}>
                <option value="monthly">Monthly</option>
                <option value="annual">Annual</option>
              </select>
            </label>
          </div>
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <div>
              <span className={label}>Industry</span>
              <SearchableSelect id="co-industry" value={form.industry} onChange={(v) => set("industry", v)} options={industryOptions}
                allowEmpty emptyLabel="Not specified" ariaLabel="Industry" searchPlaceholder="Search industries"
                className={`${input("industry")} text-left`} />
              <Err k="industry" />
            </div>
            <div>
              <span className={label}>Country</span>
              <SearchableSelect id="co-country" value={form.country} onChange={(v) => set("country", v)} options={countryOptions}
                allowEmpty emptyLabel="Not specified" ariaLabel="Country" searchPlaceholder="Search countries"
                className={`${input("country")} text-left`} />
              <Err k="country" />
            </div>
          </div>
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <div>
              <span className={label}>Time zone</span>
              <SearchableSelect id="co-timezone" value={form.timezone} onChange={(v) => set("timezone", v)} options={zoneOptions}
                allowEmpty emptyLabel="Not specified" ariaLabel="Time zone" searchPlaceholder="Search by city or UTC offset"
                match={matchTimeZone} className={`${input("timezone")} text-left`} />
              <Err k="timezone" />
            </div>
            <div>
              <span className={label}>Phone</span>
              <PhoneField id="co-phone" value={form.phone} country={form.country} invalid={Boolean(errors.phone)}
                onChange={(v) => set("phone", v)} className="mt-1" />
              <Err k="phone" />
            </div>
          </div>
        </fieldset>
        <div className="mt-5 flex justify-end gap-3">
          <button type="button" onClick={onClose} disabled={pending}
            className="rounded-xl border border-slate-200 bg-white px-4 py-2 text-sm font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-50">Cancel</button>
          <button type="submit" disabled={pending}
            className="inline-flex items-center gap-2 rounded-xl bg-blue-600 px-5 py-2 text-sm font-semibold text-white hover:bg-blue-700 disabled:opacity-50">
            {pending && <Loader2 className="h-4 w-4 animate-spin" />} {pending ? "Creating…" : "Create organization"}
          </button>
        </div>
      </form>
    </div>
  );
}
