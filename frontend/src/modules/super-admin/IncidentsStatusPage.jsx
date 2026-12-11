/**
 * Super Admin → Incidents & Status: log platform incidents, move them through open → investigating → resolved,
 * and keep each service's health record (status, availability, latency, note) up to date. Both feed the status
 * banner and reliability figure on the Command Center.
 */
import { useCallback, useEffect, useState } from "react";
import { AlertTriangle, CheckCircle, Loader2, Plus, RefreshCw, Save, X } from "lucide-react";
import PageHeader from "../../components/PageHeader";
import OrgPicker from "../../components/OrgPicker";
import { superAdminService } from "../../service/superAdminService";
import { formatDateTime } from "../../utils/dateTime";
import { HEALTH_STATUS_META } from "./command-center/format";
import { meaningfulTextProblem } from "../../utils/meaningfulText";

const SEVERITY = {
  critical: ["Critical (P1)", "bg-red-100 text-red-700 border-red-200"],
  high: ["High", "bg-orange-50 text-orange-700 border-orange-200"],
  medium: ["Medium", "bg-amber-50 text-amber-700 border-amber-200"],
  low: ["Low", "bg-slate-50 text-slate-600 border-slate-200"],
};
const STATUS = {
  open: ["Open", "bg-red-50 text-red-600 border-red-100"],
  investigating: ["Investigating", "bg-amber-50 text-amber-700 border-amber-100"],
  resolved: ["Resolved", "bg-emerald-50 text-emerald-700 border-emerald-100"],
};
const INPUT = "w-full rounded-xl border border-slate-200 bg-white py-2.5 px-3 text-sm text-slate-800 outline-none focus:border-[#FF7A00] focus:ring-2 focus:ring-[#FF7A00]/20";
const BLANK = { title: "", description: "", severity: "medium", organization: null };

function Pill({ meta }) {
  return <span className={`inline-flex rounded-full border px-2 py-0.5 text-[11px] font-semibold ${meta[1]}`}>{meta[0]}</span>;
}

/** The problem with a service health form, or "". */
export function healthFormProblem(f) {
  if (f.availability_pct !== "" && f.availability_pct != null) {
    const n = Number(f.availability_pct);
    if (!/^\d+(\.\d{1,3})?$/.test(String(f.availability_pct)) || n > 100) return "Availability is a percent from 0 to 100, with up to 3 decimals.";
  }
  if (f.latency_p95_ms !== "" && f.latency_p95_ms != null) {
    if (!/^\d+$/.test(String(f.latency_p95_ms)) || Number(f.latency_p95_ms) > 600000) return "Latency is a whole number of milliseconds (0 to 600000).";
  }
  if ((f.notes || "").length > 500) return "Keep the note under 500 characters.";
  return "";
}

function ServiceRow({ svc, onSaved }) {
  const [form, setForm] = useState(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const meta = HEALTH_STATUS_META[svc.status] || HEALTH_STATUS_META.healthy;
  const open = () => {
    setErr("");
    setForm({
      status: svc.status,
      availability_pct: svc.availability_pct ?? "",
      latency_p95_ms: svc.latency_p95_ms ?? "",
      notes: svc.notes || "",
    });
  };
  const save = async () => {
    const problem = healthFormProblem(form);
    if (problem) { setErr(problem); return; }
    setBusy(true);
    setErr("");
    try {
      await superAdminService.updateCommandCenterPlatformHealth(svc.service_name, {
        status: form.status,
        availability_pct: form.availability_pct === "" ? null : Number(form.availability_pct),
        latency_p95_ms: form.latency_p95_ms === "" ? null : Number(form.latency_p95_ms),
        notes: form.notes.trim() || null,
      });
      setForm(null);
      onSaved();
    } catch (e) {
      setErr(e.message || "Could not save.");
    } finally {
      setBusy(false);
    }
  };
  return (
    <li className="py-3">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="min-w-0">
          <p className="text-sm font-semibold text-slate-800">{svc.display_name}</p>
          <p className="text-[11px] text-slate-500">
            {svc.availability_pct != null ? `${svc.availability_pct}% available` : "Availability not recorded"}
            {" · "}
            {svc.latency_p95_ms != null ? `${svc.latency_p95_ms} ms p95` : "latency not recorded"}
            {svc.updated_at ? ` · updated ${formatDateTime(svc.updated_at)}` : ""}
          </p>
          {svc.notes && <p className="mt-0.5 text-xs text-slate-600">{svc.notes}</p>}
        </div>
        <div className="flex items-center gap-3">
          <span className="inline-flex items-center gap-1.5">
            <span className={`h-2 w-2 rounded-full ${meta.dot}`} />
            <span className={`text-xs font-semibold ${meta.text}`}>{meta.label}</span>
          </span>
          {!form && (
            <button type="button" onClick={open} aria-label={`Update ${svc.display_name}`}
              className="rounded-lg border border-slate-200 px-3 py-1.5 text-xs font-semibold text-slate-700 hover:border-[#FF7A00] hover:text-[#FF7A00]">
              Update
            </button>
          )}
        </div>
      </div>
      {form && (
        <div className="mt-3 grid gap-3 rounded-2xl border border-slate-200 bg-slate-50/60 p-4 sm:grid-cols-3">
          <label className="text-xs font-semibold text-slate-600">Status
            <select aria-label={`${svc.display_name} status`} className={`${INPUT} mt-1`} value={form.status}
              onChange={(e) => setForm({ ...form, status: e.target.value })}>
              {Object.entries(HEALTH_STATUS_META).map(([k, m]) => <option key={k} value={k}>{m.label}</option>)}
            </select>
          </label>
          <label className="text-xs font-semibold text-slate-600">Availability (%)
            <input aria-label={`${svc.display_name} availability`} className={`${INPUT} mt-1`} inputMode="decimal" placeholder="e.g. 99.95"
              value={form.availability_pct} onChange={(e) => setForm({ ...form, availability_pct: e.target.value })} />
          </label>
          <label className="text-xs font-semibold text-slate-600">Latency p95 (ms)
            <input aria-label={`${svc.display_name} latency`} className={`${INPUT} mt-1`} inputMode="numeric" placeholder="e.g. 220"
              value={form.latency_p95_ms} onChange={(e) => setForm({ ...form, latency_p95_ms: e.target.value })} />
          </label>
          <label className="text-xs font-semibold text-slate-600 sm:col-span-3">Note shown to Super Admins (optional)
            <input aria-label={`${svc.display_name} note`} className={`${INPUT} mt-1`} maxLength={500}
              value={form.notes} onChange={(e) => setForm({ ...form, notes: e.target.value })} />
          </label>
          {err && <p className="text-sm text-red-600 sm:col-span-3">{err}</p>}
          <div className="flex justify-end gap-2 sm:col-span-3">
            <button type="button" onClick={() => setForm(null)} disabled={busy}
              className="rounded-full border border-slate-200 px-4 py-2 text-sm text-slate-600 hover:bg-slate-100">Cancel</button>
            <button type="button" onClick={save} disabled={busy}
              className="inline-flex items-center gap-2 rounded-full bg-[#FF7A00] px-4 py-2 text-sm font-semibold text-white hover:bg-[#e56e00] disabled:opacity-60">
              {busy ? <Loader2 className="h-4 w-4 animate-spin" /> : <Save className="h-4 w-4" />} Save
            </button>
          </div>
        </div>
      )}
    </li>
  );
}

export default function IncidentsStatusPage() {
  const [incidents, setIncidents] = useState([]);
  const [services, setServices] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [showResolved, setShowResolved] = useState(false);
  const [creating, setCreating] = useState(false);
  const [form, setForm] = useState(BLANK);
  const [formErr, setFormErr] = useState("");
  const [saving, setSaving] = useState(false);
  const [rowBusy, setRowBusy] = useState(null);
  const [notice, setNotice] = useState("");

  const load = useCallback(async () => {
    setError("");
    try {
      const [inc, svc] = await Promise.all([
        superAdminService.getCommandCenterIncidents({ limit: 100 }),
        superAdminService.getCommandCenterPlatformHealth(),
      ]);
      setIncidents(Array.isArray(inc) ? inc : []);
      setServices(Array.isArray(svc) ? svc : []);
    } catch (e) {
      setError(e.message || "Could not load incidents and service status.");
    } finally {
      setLoading(false);
    }
  }, []);
  useEffect(() => { load(); }, [load]);
  useEffect(() => {
    if (!notice) return undefined;
    const t = setTimeout(() => setNotice(""), 4000);
    return () => clearTimeout(t);
  }, [notice]);

  const titleProblem = (t) => meaningfulTextProblem(t, "Title", 3, 200);

  const create = async () => {
    const problem = titleProblem(form.title);
    if (problem) { setFormErr(problem); return; }
    if (form.description.length > 5000) { setFormErr("Keep the description under 5000 characters."); return; }
    setSaving(true);
    setFormErr("");
    try {
      await superAdminService.createCommandCenterIncident({
        title: form.title.trim(),
        description: form.description.trim() || null,
        severity: form.severity,
        organization_id: form.organization?.id ?? null,
      });
      setCreating(false);
      setForm(BLANK);
      setNotice("Incident logged.");
      load();
    } catch (e) {
      setFormErr(e.message || "Could not log the incident.");
    } finally {
      setSaving(false);
    }
  };

  const move = async (inc, status) => {
    setRowBusy(inc.id);
    try {
      await superAdminService.setCommandCenterIncidentStatus(inc.id, status);
      setNotice(`"${inc.title}" is now ${STATUS[status][0].toLowerCase()}.`);
      load();
    } catch (e) {
      setError(e.message || "Could not update the incident.");
    } finally {
      setRowBusy(null);
    }
  };

  const active = incidents.filter((i) => i.status !== "resolved");
  const shown = showResolved ? incidents : active;

  return (
    <div className="space-y-6 font-sans">
      <PageHeader
        title="Incidents & Status"
        description="Log incidents and keep service health current. Both feed the Command Center's status banner."
        action={
          <div className="flex items-center gap-2">
            <button type="button" onClick={() => { setLoading(true); load(); }} title="Refresh" aria-label="Refresh"
              className="rounded-xl border border-slate-200 p-2 text-slate-500 hover:bg-slate-50">
              <RefreshCw className={`h-4 w-4 ${loading ? "animate-spin" : ""}`} />
            </button>
            <button type="button" onClick={() => { setForm(BLANK); setFormErr(""); setCreating(true); }}
              className="inline-flex items-center gap-2 rounded-full bg-[#FF7A00] px-4 py-2.5 text-sm font-semibold text-white hover:bg-[#e56e00]">
              <Plus className="h-4 w-4" /> Log incident
            </button>
          </div>
        }
      />

      {notice && (
        <div role="status" className="flex items-center gap-2 rounded-2xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-sm text-emerald-800">
          <CheckCircle className="h-4 w-4" /> {notice}
          <button type="button" aria-label="Dismiss" onClick={() => setNotice("")} className="ml-auto"><X className="h-4 w-4" /></button>
        </div>
      )}
      {error && (
        <div className="flex items-center gap-2 rounded-2xl border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-700">
          <AlertTriangle className="h-4 w-4" /> {error}
          <button type="button" onClick={load} className="ml-auto text-xs font-semibold underline">Retry</button>
        </div>
      )}

      <section className="rounded-3xl border border-slate-200 bg-white p-6 shadow-sm">
        <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
          <h2 className="text-base font-bold text-slate-800">
            Incidents <span className="text-sm font-medium text-slate-400">({active.length} active)</span>
          </h2>
          <label className="flex items-center gap-2 text-xs font-medium text-slate-600">
            <input type="checkbox" checked={showResolved} onChange={(e) => setShowResolved(e.target.checked)} className="accent-[#FF7A00]" />
            Show resolved
          </label>
        </div>
        {loading ? (
          <div className="h-24 animate-pulse rounded-2xl bg-slate-100" />
        ) : shown.length === 0 ? (
          <p className="py-8 text-center text-sm text-slate-500">
            {showResolved ? "No incidents logged yet." : "No active incidents. Everything logged has been resolved."}
          </p>
        ) : (
          <ul className="divide-y divide-slate-100">
            {shown.map((inc) => (
              <li key={inc.id} className="flex flex-wrap items-start justify-between gap-3 py-3">
                <div className="min-w-0 flex-1">
                  <div className="flex flex-wrap items-center gap-2">
                    <p className="text-sm font-semibold text-slate-800">{inc.title}</p>
                    <Pill meta={SEVERITY[inc.severity] || SEVERITY.medium} />
                    <Pill meta={STATUS[inc.status] || STATUS.open} />
                  </div>
                  {inc.description && <p className="mt-1 whitespace-pre-line text-xs text-slate-600">{inc.description}</p>}
                  <p className="mt-1 text-[11px] text-slate-400">
                    Logged {formatDateTime(inc.created_at)}
                    {inc.organization_id ? ` · organization #${inc.organization_id}` : " · platform-wide"}
                    {inc.resolved_at ? ` · resolved ${formatDateTime(inc.resolved_at)}` : ""}
                  </p>
                </div>
                <div className="flex shrink-0 gap-2">
                  {inc.status === "open" && (
                    <button type="button" disabled={rowBusy === inc.id} onClick={() => move(inc, "investigating")}
                      className="rounded-lg border border-amber-200 px-3 py-1.5 text-xs font-semibold text-amber-700 hover:bg-amber-50 disabled:opacity-60">
                      Mark investigating
                    </button>
                  )}
                  {inc.status !== "resolved" ? (
                    <button type="button" disabled={rowBusy === inc.id} onClick={() => move(inc, "resolved")}
                      className="rounded-lg border border-emerald-200 px-3 py-1.5 text-xs font-semibold text-emerald-700 hover:bg-emerald-50 disabled:opacity-60">
                      Resolve
                    </button>
                  ) : (
                    <button type="button" disabled={rowBusy === inc.id} onClick={() => move(inc, "open")}
                      className="rounded-lg border border-slate-200 px-3 py-1.5 text-xs font-semibold text-slate-600 hover:bg-slate-50 disabled:opacity-60">
                      Reopen
                    </button>
                  )}
                </div>
              </li>
            ))}
          </ul>
        )}
      </section>

      <section className="rounded-3xl border border-slate-200 bg-white p-6 shadow-sm">
        <h2 className="text-base font-bold text-slate-800">Service health</h2>
        <p className="mb-2 text-xs text-slate-500">Set each service's status and figures when they change. "Down" or "Degraded" shows on the Command Center banner.</p>
        {loading ? (
          <div className="h-40 animate-pulse rounded-2xl bg-slate-100" />
        ) : (
          <ul className="divide-y divide-slate-100">
            {services.map((svc) => <ServiceRow key={svc.service_name} svc={svc} onSaved={() => { setNotice(`${svc.display_name} updated.`); load(); }} />)}
          </ul>
        )}
      </section>

      {creating && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4" role="dialog" aria-modal="true" aria-label="Log incident">
          <div className="w-full max-w-lg space-y-4 rounded-3xl border border-slate-200 bg-white p-6 shadow-2xl">
            <div className="flex items-center justify-between">
              <h3 className="text-base font-bold text-slate-800">Log incident</h3>
              <button type="button" aria-label="Close" onClick={() => setCreating(false)} className="rounded-lg p-1 hover:bg-slate-100"><X className="h-5 w-5 text-slate-400" /></button>
            </div>
            {formErr && <p className="rounded-xl border border-red-100 bg-red-50 px-3 py-2 text-sm text-red-600">{formErr}</p>}
            <label className="block text-sm font-semibold text-slate-700">Title <span className="text-red-500">*</span>
              <input aria-label="Title" className={`${INPUT} mt-1`} maxLength={200} value={form.title}
                onChange={(e) => setForm({ ...form, title: e.target.value })} placeholder="e.g. Payroll exports delayed" />
            </label>
            <label className="block text-sm font-semibold text-slate-700">What's happening (optional)
              <textarea aria-label="Description" className={`${INPUT} mt-1 min-h-[90px]`} maxLength={5000} value={form.description}
                onChange={(e) => setForm({ ...form, description: e.target.value })} />
            </label>
            <label className="block text-sm font-semibold text-slate-700">Severity
              <select aria-label="Severity" className={`${INPUT} mt-1`} value={form.severity}
                onChange={(e) => setForm({ ...form, severity: e.target.value })}>
                {Object.entries(SEVERITY).map(([k, [label]]) => <option key={k} value={k}>{label}</option>)}
              </select>
            </label>
            <div className="text-sm font-semibold text-slate-700">Affected organization (optional)
              <div className="mt-1">
                <OrgPicker selectedOrg={form.organization} onSelect={(org) => setForm({ ...form, organization: org })}
                  placeholder="Leave empty for a platform-wide incident" />
              </div>
            </div>
            <div className="flex justify-end gap-2">
              <button type="button" onClick={() => setCreating(false)} disabled={saving}
                className="rounded-full border border-slate-200 px-4 py-2 text-sm text-slate-600 hover:bg-slate-100">Cancel</button>
              <button type="button" onClick={create} disabled={saving}
                className="inline-flex items-center gap-2 rounded-full bg-[#FF7A00] px-5 py-2 text-sm font-semibold text-white hover:bg-[#e56e00] disabled:opacity-60">
                {saving ? <Loader2 className="h-4 w-4 animate-spin" /> : <Plus className="h-4 w-4" />} Log incident
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
