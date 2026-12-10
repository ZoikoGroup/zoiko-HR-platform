import { useState, useRef, useMemo } from "react";
import { useNavigate } from "react-router-dom";
import { TableSkeleton } from "../../components/LoadingSkeletons";
import { keepPreviousData, useQuery, useQueryClient } from "@tanstack/react-query";
import { keys } from "../../service/queryKeys";
import { Hourglass, AlertTriangle, PlayCircle, Square, ArrowUpRight, Clock, X, CalendarPlus, TrendingUp } from "lucide-react";
import PageHeader from "../../components/PageHeader";
import OrgPicker from "../../components/OrgPicker";
import { billingService } from "../../service/billingService";
import { formatDateTime } from "../../utils/dateTime";

// Super Admin BUG-07: the actions each status allows (the server enforces the same rules).
export function evaluationActions(status) {
  const s = String(status || "").toLowerCase();
  if (s === "active") return ["convert", "extend", "end"];
  if (s === "evaluation_ended" || s === "expired") return ["convert", "extend"];
  if (s === "converted") return ["upgrade"];
  return [];
}

const STATUS_FILTERS = [
  { value: "", label: "All" },
  { value: "active", label: "Active" },
  { value: "evaluation_ended", label: "Ended" },
  { value: "converted", label: "Converted" },
];

function toLocalInput(d) {
  const pad = (n) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

// Must match app.modules.billing.models.DataClassification exactly (lowercase
// enum values) — this previously listed SYNTHETIC/PRODUCTION_LIKE/PRODUCTION,
// none of which the backend accepts, so every "Start Evaluation" submission
// failed with a 422 regardless of which option was picked.
const DATA_CLASSIFICATIONS = [
  { value: "synthetic", label: "Synthetic" },
  { value: "customer_controlled", label: "Customer Controlled" },
];

const STATUS_PILLS = {
  active: "bg-[#E0F2FE] text-cyan-800 border-[#BAE6FD]",
  evaluation_ended: "bg-slate-100 text-slate-600 border-slate-200",
  converted: "bg-[#EFF6FF] text-blue-700 border-[#BFDBFE]",
  expired: "bg-slate-100 text-slate-500 border-slate-200",
};

export default function BillingEvaluationsPage() {
  const [selectedOrg, setSelectedOrg] = useState(null);
  const [error, setError] = useState(null);
  const [busy, setBusy] = useState(null);
  const navigate = useNavigate();
  const [statusFilter, setStatusFilter] = useState("");
  // End needs a confirmation; Extend asks for the new end date.
  const [endConfirm, setEndConfirm] = useState(null);
  const [extendModal, setExtendModal] = useState(null);
  const [extendDate, setExtendDate] = useState("");
  const [extendError, setExtendError] = useState(null);

  const [startModal, setStartModal] = useState(false);
  const [startForm, setStartForm] = useState({ evaluation_ends_at: "", approved_package_scope: "", data_classification: "synthetic", conversion_owner: "" });

  const qc = useQueryClient();
  // Plans are needed by the convert dialog; they change rarely and are shared with the other billing pages' cache.
  const plansQuery = useQuery({ queryKey: keys.billing.plans(), queryFn: ({ signal }) => billingService.getPlans(undefined, { signal }), retry: false });
  // Only plans customers can be put on: published and active.
  const plans = (plansQuery.data?.list || []).filter((p) => p.is_active !== false && (p.is_published ?? !!p.published_at));

  const [convertModal, setConvertModal] = useState(null);
  const [convertError, setConvertError] = useState(null);
  const [success, setSuccess] = useState(null);
  const convertInFlight = useRef(false);
  const [convertForm, setConvertForm] = useState({ plan_id: "", billing_cycle: "monthly", quantity_basis: "", commercial_effective_at: "", approver: "", order_form_reference: "", signed_agreement_reference: "" });


  // The list is a query keyed by the selected organization (all evaluations, or one organization's evaluations and
  // conversions). Switching organization keeps the previous rows on screen until the new ones arrive.
  const evalQuery = useQuery({
    queryKey: keys.billing.evaluations.list({ organization_id: selectedOrg?.id ?? null }),
    queryFn: async ({ signal }) => {
      if (selectedOrg) {
        const evalData = await billingService.getEvaluations(selectedOrg.id, { signal });
        return { evaluations: (evalData.list || []).map((e) => ({ organization_name: selectedOrg.name, ...e })) };
      }
      const evalData = await billingService.getPlatformEvaluations({ limit: 500 }, { signal });
      return { evaluations: evalData.list || [] };
    },
    placeholderData: keepPreviousData,
  });
  const allEvaluations = evalQuery.data?.evaluations || [];
  const counts = useMemo(() => allEvaluations.reduce((acc, e) => {
    const k = String(e.status).toLowerCase(); acc[k] = (acc[k] || 0) + 1; return acc;
  }, {}), [allEvaluations]);
  const evaluations = statusFilter
    ? allEvaluations.filter((e) => String(e.status).toLowerCase() === statusFilter)
    : allEvaluations;
  const loading = evalQuery.isPending;                                   // first load only; refreshes keep the rows
  const loadError = evalQuery.isError ? (evalQuery.error?.message || "Failed to load evaluations") : null;

  // After starting, ending or converting an evaluation: evaluations, subscriptions/plans, the organization lists and
  // statuses, and the dashboard figures (lifecycle, attention) all change.
  const loadData = () => Promise.all([
    qc.invalidateQueries({ queryKey: keys.billing.all }),
    qc.invalidateQueries({ queryKey: keys.superAdmin.organizations.all }),
    qc.invalidateQueries({ queryKey: keys.superAdmin.commandCenter.all }),
  ]);

  const handleStart = async () => {
    if (!selectedOrg || !startForm.evaluation_ends_at) return;
    setBusy("start");
    try {
      await billingService.startEvaluation({
        organization_id: selectedOrg.id,
        evaluation_ends_at: new Date(startForm.evaluation_ends_at).toISOString(),
        approved_package_scope: startForm.approved_package_scope || null,
        data_classification: startForm.data_classification,
        conversion_owner: startForm.conversion_owner || null,
      });
      setStartModal(false);
      setStartForm({ evaluation_ends_at: "", approved_package_scope: "", data_classification: "synthetic", conversion_owner: "" });
      loadData();
    } catch (e) {
      setError(e.message || "Failed to start evaluation");
    } finally {
      setBusy(null);
    }
  };

  const nameOf = (ev) => ev.organization_name || `Organization #${ev.organization_id}`;

  const handleEnd = async (ev) => {
    setBusy(ev.id);
    try {
      await billingService.endEvaluation(ev.id);
      setEndConfirm(null);
      setSuccess(`The evaluation for ${nameOf(ev)} has ended. Its users can no longer sign in until it is converted or extended.`);
      loadData();
    } catch (e) {
      setEndConfirm(null);
      setError(e.message || "Failed to end evaluation");
    } finally {
      setBusy(null);
    }
  };

  const openExtend = (ev) => {
    const base = new Date(ev.evaluation_ends_at || Date.now());
    const from = base > new Date() ? base : new Date();
    setExtendDate(toLocalInput(new Date(from.getTime() + 14 * 86400000)));
    setExtendError(null);
    setExtendModal(ev);
  };

  const handleExtend = async () => {
    if (!extendModal || !extendDate) return;
    const when = new Date(extendDate);
    if (when <= new Date()) { setExtendError("Choose a new end date in the future."); return; }
    setBusy("extend");
    setExtendError(null);
    try {
      const reopened = String(extendModal.status).toLowerCase() !== "active";
      await billingService.extendEvaluation(extendModal.id, { evaluation_ends_at: when.toISOString() });
      setSuccess(`${nameOf(extendModal)}'s evaluation ${reopened ? "was reopened" : "now runs"} until ${formatDateTime(when.toISOString())}.`);
      setExtendModal(null);
      loadData();
    } catch (e) {
      setExtendError(e.message || "Failed to extend the evaluation");
    } finally {
      setBusy(null);
    }
  };

  const openUpgrade = (ev) => {
    navigate(`/super-admin/billing/plan-changes?org=${ev.organization_id}&name=${encodeURIComponent(nameOf(ev))}`);
  };

  const openConvert = (ev) => {
    setConvertError(null);
    setConvertModal(ev);
  };

  const closeConvert = () => {
    if (convertInFlight.current) return;
    setConvertModal(null);
    setConvertError(null);
  };

  const handleConvert = async () => {
    // A ref (not `busy` state) so a fast double-click can't slip a second
    // request through before React re-renders the disabled button.
    if (!convertModal || convertInFlight.current) return;
    convertInFlight.current = true;
    setBusy("convert");
    setConvertError(null);
    try {
      await billingService.convertEvaluation(convertModal.id, {
        plan_id: Number(convertForm.plan_id),
        billing_cycle: convertForm.billing_cycle,
        quantity_basis: convertForm.quantity_basis.trim(),
        commercial_effective_at: new Date(convertForm.commercial_effective_at).toISOString(),
        approver: convertForm.approver.trim(),
        order_form_reference: convertForm.order_form_reference.trim() || null,
        signed_agreement_reference: convertForm.signed_agreement_reference.trim() || null,
      });
      const orgName = nameOf(convertModal);
      setConvertModal(null);
      setConvertForm({ plan_id: "", billing_cycle: "monthly", quantity_basis: "", commercial_effective_at: "", approver: "", order_form_reference: "", signed_agreement_reference: "" });
      setSuccess(`${orgName} was converted to a commercial account.`);
      await loadData();
    } catch (e) {
      // Keep the dialog open and show the server's message where the user is looking.
      setConvertError(e.message || "Failed to convert evaluation");
    } finally {
      convertInFlight.current = false;
      setBusy(null);
    }
  };

  const inputClass =
    "w-full rounded-lg border border-[#CBD5E1] bg-white py-2.5 px-3.5 text-sm text-[#475569] placeholder:text-slate-400 outline-none transition-all duration-200 ease-in-out hover:border-blue-400 focus:border-[#2563EB] focus:ring-2 focus:ring-blue-500/20";

  const labelClass =
    "mb-1.5 block text-xs font-semibold uppercase tracking-wider text-slate-500";

  return (
    <div className="min-h-full space-y-6 bg-[#F8FAFC] p-6 font-sans">
      <PageHeader
        title="Evaluations & Trials"
        description="Search for an organization to manage its evaluation lifecycle."
      />

      <div className="rounded-2xl border border-[#E2E8F0] bg-white p-6 shadow-[0_1px_3px_rgba(15,23,42,0.04),0_4px_16px_rgba(15,23,42,0.06)] transition-all duration-200 ease-in-out">
        <OrgPicker selectedOrg={selectedOrg} onSelect={setSelectedOrg} placeholder="Search organizations by name or code..." />
      </div>

      {success && (
        <div role="status" className="flex items-center gap-3 rounded-2xl border border-emerald-200 bg-emerald-50 p-4 text-sm text-emerald-800 shadow-sm">
          <span>{success}</span>
          <button onClick={() => setSuccess(null)} className="ml-auto flex items-center gap-1 rounded-lg px-2 py-1 text-xs font-semibold underline underline-offset-2">
            <X className="h-3.5 w-3.5" /> Dismiss
          </button>
        </div>
      )}

      {(error || loadError) && (
        <div role="alert" className="flex items-center gap-3 rounded-2xl border border-red-200 bg-red-50 p-4 text-sm text-red-700 shadow-sm">
          <AlertTriangle className="h-5 w-5 shrink-0" />
          <span className="text-[#475569]">{error || loadError}</span>
          <button onClick={() => (error ? setError(null) : evalQuery.refetch())} className="ml-auto flex items-center gap-1 rounded-lg px-2 py-1 text-xs font-semibold text-red-600 underline underline-offset-2 transition-colors duration-200 hover:text-red-700">
            {error ? <><X className="h-3.5 w-3.5" /> Dismiss</> : "Retry"}
          </button>
        </div>
      )}

      {loading ? (
        <TableSkeleton rows={6} label="Loading evaluations" />
      ) : (
        <>
          <div className="rounded-2xl border border-[#E2E8F0] bg-white shadow-[0_1px_3px_rgba(15,23,42,0.04),0_4px_16px_rgba(15,23,42,0.06)] transition-all duration-200 ease-in-out">
            <div className="flex items-center justify-between gap-4 border-b border-[#EDF2F7] px-6 py-4">
              <h3 className="flex items-center gap-2.5 text-lg font-bold text-[#0F172A]">
                <span className="flex h-9 w-9 items-center justify-center rounded-lg bg-[#EFF6FF] text-[#2563EB]">
                  <Hourglass className="h-5 w-5" />
                </span>
                <span className="text-[#334155]">
                  {selectedOrg ? `Evaluations for ${selectedOrg.name}` : `All Platform Evaluations (${allEvaluations.length})`}
                </span>
              </h3>
              {/* BUG-12: converted evaluations are found through this filter (the Conversion History panel is gone). */}
              <div role="group" aria-label="Filter by status" className="flex flex-wrap items-center gap-1.5">
                {STATUS_FILTERS.map((f) => {
                  const n = f.value ? (counts[f.value] || 0) : allEvaluations.length;
                  const on = statusFilter === f.value;
                  return (
                    <button key={f.value || "all"} type="button" aria-pressed={on} onClick={() => setStatusFilter(f.value)}
                      className={`rounded-full border px-3 py-1 text-xs font-semibold transition ${on ? "border-[#2563EB] bg-[#2563EB] text-white" : "border-[#E2E8F0] bg-white text-slate-600 hover:border-blue-300 hover:text-blue-700"}`}>
                      {f.label} ({n})
                    </button>
                  );
                })}
              </div>
              {selectedOrg && (
                <button
                  onClick={() => setStartModal(true)}
                  className="flex items-center gap-2 rounded-lg bg-[#2563EB] px-4 py-2 text-sm font-semibold text-white shadow-sm transition-all duration-200 ease-in-out hover:bg-blue-700 hover:shadow-md active:translate-y-0.5"
                >
                  <PlayCircle className="h-4 w-4" /> Start Evaluation
                </button>
              )}
            </div>

            {evaluations.length === 0 ? (
              <div className="px-6 py-10 text-center text-sm text-[#475569]/70">
                {statusFilter ? "No evaluations with this status" : selectedOrg ? "No evaluations for this organization yet" : "No active or historical evaluations found"}
              </div>
            ) : (
              <div className="space-y-3 p-6">
                {evaluations.map((ev) => {
                  // EvaluationStatus.ACTIVE.value on the backend is the
                  // lowercase string "active" (enum.value, not enum.name) —
                  // comparing against "ACTIVE" here never matched, so the
                  // badge always rendered gray and Convert/End never showed
                  // up for a real active evaluation.
                  const isActive = String(ev.status).toLowerCase() === "active";
                  const actions = evaluationActions(ev.status);
                  const pill = STATUS_PILLS[String(ev.status).toLowerCase()] || STATUS_PILLS.evaluation_ended;
                  return (
                  <div
                    key={ev.id}
                    className={`flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between rounded-xl border border-[#E2E8F0] bg-white p-5 shadow-[0_1px_2px_rgba(15,23,42,0.04)] transition-all duration-200 ease-in-out hover:-translate-y-0.5 hover:border-blue-200 hover:bg-blue-50/50 hover:shadow-lg ${isActive ? "border-l-[3px] border-l-[#2563EB]" : ""}`}
                  >
                    <div className="min-w-0">
                      <div className="flex flex-wrap items-center gap-2">
                        <span className={`inline-flex items-center rounded-full border px-3 py-1 text-xs font-bold capitalize transition-all duration-200 ${pill}`}>
                          {ev.status.replace(/_/g, " ")}
                        </span>
                        <span className="text-xs font-medium uppercase tracking-wider text-slate-500">{String(ev.data_classification || "").replace(/_/g, " ")}</span>
                        {ev.organization_name ? (
                          <span className="rounded-md bg-[#EFF6FF] px-2 py-0.5 text-xs font-bold text-[#1E293B]">
                            {ev.organization_name}
                          </span>
                        ) : ev.organization_id ? (
                          <span className="rounded-md bg-[#EFF6FF] px-2 py-0.5 text-xs font-bold text-[#1E293B]">
                            Org #{ev.organization_id}
                          </span>
                        ) : null}
                      </div>
                      <div className="mt-2 flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-[#475569] transition-colors duration-200">
                        <span className="flex items-center gap-1.5"><Clock size={12} className="text-slate-400" /> Ends <span className="font-medium text-[#334155]">{ev.evaluation_ends_at ? formatDateTime(ev.evaluation_ends_at) : "—"}</span></span>
                        {ev.approved_package_scope && <span>Scope: {ev.approved_package_scope}</span>}
                        {ev.conversion_owner && <span>Owner: {ev.conversion_owner}</span>}
                      </div>
                    </div>
                    {actions.length > 0 && (
                      <div className="flex shrink-0 flex-wrap items-center gap-2" aria-label={`Actions for ${nameOf(ev)}`}>
                        {actions.includes("convert") && (
                          <button type="button" onClick={() => openConvert(ev)} className="flex items-center gap-1.5 rounded-lg bg-[#2563EB] px-3 py-2 text-xs font-semibold text-white shadow-sm transition hover:bg-blue-700 focus:outline-none focus:ring-2 focus:ring-blue-500/30">
                            <ArrowUpRight size={14} /> Convert to plan
                          </button>
                        )}
                        {actions.includes("upgrade") && (
                          <button type="button" onClick={() => openUpgrade(ev)} className="flex items-center gap-1.5 rounded-lg border border-[#E2E8F0] bg-white px-3 py-2 text-xs font-semibold text-[#334155] shadow-sm transition-all duration-200 ease-in-out hover:border-blue-300 hover:bg-[#EFF6FF] hover:text-blue-700 focus:outline-none focus:ring-2 focus:ring-blue-500/20 disabled:opacity-50">
                            <TrendingUp size={14} /> Upgrade plan
                          </button>
                        )}
                        {actions.includes("extend") && (
                          <button type="button" onClick={() => openExtend(ev)} className="flex items-center gap-1.5 rounded-lg border border-[#E2E8F0] bg-white px-3 py-2 text-xs font-semibold text-[#334155] shadow-sm transition-all duration-200 ease-in-out hover:border-blue-300 hover:bg-[#EFF6FF] hover:text-blue-700 focus:outline-none focus:ring-2 focus:ring-blue-500/20 disabled:opacity-50">
                            <CalendarPlus size={14} /> {isActive ? "Extend" : "Extend / reopen"}
                          </button>
                        )}
                        {actions.includes("end") && (
                          <button type="button" onClick={() => setEndConfirm(ev)} disabled={busy === ev.id} className="flex items-center gap-1.5 rounded-lg border border-red-200 bg-white px-3 py-2 text-xs font-semibold text-red-600 shadow-sm transition hover:bg-red-50 focus:outline-none focus:ring-2 focus:ring-red-500/20 disabled:opacity-50">
                            <Square size={14} /> {busy === ev.id ? "Ending..." : "End evaluation"}
                          </button>
                        )}
                      </div>
                    )}
                  </div>
                  );
                })}
              </div>
            )}
          </div>

        </>
      )}

      {/* Start Evaluation Modal */}
      {startModal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/40 p-4 backdrop-blur-sm">
          <div className="w-full max-w-md rounded-2xl border border-[#E2E8F0] bg-white p-6 shadow-[0_1px_3px_rgba(15,23,42,0.08),0_16px_40px_rgba(15,23,42,0.18)]">
            <h3 className="mb-5 text-lg font-bold text-[#0F172A]">Start Evaluation for {selectedOrg?.name}</h3>
            <div className="space-y-4">
              <div>
                <label className={labelClass}>Evaluation Ends At *</label>
                <input
                  type="datetime-local"
                  value={startForm.evaluation_ends_at}
                  onChange={(e) => setStartForm((f) => ({ ...f, evaluation_ends_at: e.target.value }))}
                  className={inputClass}
                />
              </div>
              <div>
                <label className={labelClass}>Data Classification</label>
                <select
                  value={startForm.data_classification}
                  onChange={(e) => setStartForm((f) => ({ ...f, data_classification: e.target.value }))}
                  className={inputClass}
                >
                  {DATA_CLASSIFICATIONS.map((c) => <option key={c.value} value={c.value}>{c.label}</option>)}
                </select>
              </div>
              <div>
                <label className={labelClass}>Approved Package Scope</label>
                <input
                  type="text"
                  value={startForm.approved_package_scope}
                  onChange={(e) => setStartForm((f) => ({ ...f, approved_package_scope: e.target.value }))}
                  className={inputClass}
                />
              </div>
              <div>
                <label className={labelClass}>Conversion Owner</label>
                <input
                  type="text"
                  value={startForm.conversion_owner}
                  onChange={(e) => setStartForm((f) => ({ ...f, conversion_owner: e.target.value }))}
                  className={inputClass}
                />
              </div>
            </div>
            <div className="mt-6 flex justify-end gap-3">
              <button onClick={() => setStartModal(false)} className="rounded-lg border border-[#E2E8F0] bg-white px-4 py-2 text-sm font-medium text-[#334155] transition-all duration-200 ease-in-out hover:border-blue-300 hover:bg-[#EFF6FF] hover:text-blue-700 focus:outline-none focus:ring-2 focus:ring-blue-500/20 active:translate-y-0.5">
                Cancel
              </button>
              <button
                onClick={handleStart}
                disabled={!startForm.evaluation_ends_at || busy === "start"}
                className="rounded-lg bg-[#2563EB] px-4 py-2 text-sm font-semibold text-white shadow-sm transition-all duration-200 ease-in-out hover:bg-blue-700 hover:shadow-md focus:outline-none focus:ring-2 focus:ring-blue-500/30 active:translate-y-0.5 disabled:cursor-not-allowed disabled:opacity-50"
              >
                {busy === "start" ? "Starting..." : "Start Evaluation"}
              </button>
            </div>
          </div>
        </div>
      )}

      {/* End evaluation: confirmation */}
      {endConfirm && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/40 p-4 backdrop-blur-sm">
          <div role="dialog" aria-modal="true" aria-labelledby="end-eval-title" className="w-full max-w-md rounded-2xl border border-[#E2E8F0] bg-white p-6 shadow-xl">
            <h3 id="end-eval-title" className="text-lg font-bold text-[#0F172A]">End the evaluation for {nameOf(endConfirm)}?</h3>
            <p className="mt-2 text-sm text-slate-600">
              Its users lose access straight away. You can still convert it to a paid plan or extend it later.
            </p>
            <div className="mt-6 flex justify-end gap-3">
              <button type="button" onClick={() => setEndConfirm(null)} disabled={busy === endConfirm.id} className="rounded-lg border border-[#E2E8F0] bg-white px-4 py-2 text-sm font-medium text-[#334155] hover:bg-slate-50">Cancel</button>
              <button type="button" onClick={() => handleEnd(endConfirm)} disabled={busy === endConfirm.id} className="rounded-lg bg-red-600 px-4 py-2 text-sm font-semibold text-white shadow-sm hover:bg-red-700 disabled:opacity-50">
                {busy === endConfirm.id ? "Ending..." : "End evaluation"}
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Extend / reopen evaluation */}
      {extendModal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/40 p-4 backdrop-blur-sm">
          <div role="dialog" aria-modal="true" aria-labelledby="extend-eval-title" className="w-full max-w-md rounded-2xl border border-[#E2E8F0] bg-white p-6 shadow-xl">
            <h3 id="extend-eval-title" className="text-lg font-bold text-[#0F172A]">
              {String(extendModal.status).toLowerCase() === "active" ? "Extend" : "Reopen"} the evaluation for {nameOf(extendModal)}
            </h3>
            <p className="mt-1 text-xs text-slate-500">
              Currently ends {extendModal.evaluation_ends_at ? formatDateTime(extendModal.evaluation_ends_at) : "—"}.
              {String(extendModal.status).toLowerCase() !== "active" && " Reopening restores sign-in until the new date."}
            </p>
            <label htmlFor="extend-date" className={`${labelClass} mt-4`}>New end date *</label>
            <input id="extend-date" type="datetime-local" value={extendDate} min={toLocalInput(new Date())}
              onChange={(e) => setExtendDate(e.target.value)} className={inputClass} />
            {extendError && (
              <div role="alert" className="mt-3 flex items-start gap-2 rounded-lg border border-red-200 bg-red-50 p-3 text-sm text-red-700">
                <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" /><span>{extendError}</span>
              </div>
            )}
            <div className="mt-6 flex justify-end gap-3">
              <button type="button" onClick={() => setExtendModal(null)} disabled={busy === "extend"} className="rounded-lg border border-[#E2E8F0] bg-white px-4 py-2 text-sm font-medium text-[#334155] hover:bg-slate-50">Cancel</button>
              <button type="button" onClick={handleExtend} disabled={!extendDate || busy === "extend"} className="rounded-lg bg-[#2563EB] px-4 py-2 text-sm font-semibold text-white shadow-sm hover:bg-blue-700 disabled:opacity-50">
                {busy === "extend" ? "Saving..." : String(extendModal.status).toLowerCase() === "active" ? "Extend" : "Reopen"}
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Convert Evaluation Modal */}
      {convertModal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/40 p-4 backdrop-blur-sm">
          <div className="w-full max-w-md rounded-2xl border border-[#E2E8F0] bg-white p-6 shadow-[0_1px_3px_rgba(15,23,42,0.08),0_16px_40px_rgba(15,23,42,0.18)]">
            <h3 className="mb-1 text-lg font-bold text-[#0F172A]">Convert {nameOf(convertModal)} to a paid plan</h3>
            <p className="mb-5 text-xs text-slate-500">
              {String(convertModal.status).toLowerCase() === "active" ? "The evaluation ends and the organization becomes a paying account." : "The evaluation has ended; converting restores access on the chosen plan."}
            </p>
            <div className="space-y-4">
              <div>
                <label className={labelClass}>Plan *</label>
                <select
                  value={convertForm.plan_id}
                  onChange={(e) => setConvertForm((f) => ({ ...f, plan_id: e.target.value }))}
                  className={inputClass}
                >
                  <option value="">Select a Plan...</option>
                  {plans.map((p) => (
                    <option key={p.id} value={p.id}>
                      {p.name || p.code} ({p.code?.toUpperCase()} - v{p.catalog_version})
                    </option>
                  ))}
                </select>
              </div>
              <div>
                <label className={labelClass}>Billing Cycle</label>
                <select value={convertForm.billing_cycle} onChange={(e) => setConvertForm((f) => ({ ...f, billing_cycle: e.target.value }))}
                  className={inputClass}>
                  <option value="monthly">Monthly</option>
                  <option value="annual">Annual</option>
                </select>
              </div>
              <div>
                <label className={labelClass}>Quantity Basis *</label>
                <input type="text" value={convertForm.quantity_basis} onChange={(e) => setConvertForm((f) => ({ ...f, quantity_basis: e.target.value }))}
                  className={inputClass} />
              </div>
              <div>
                <label className={labelClass}>Commercial Effective At *</label>
                <input type="datetime-local" value={convertForm.commercial_effective_at} onChange={(e) => setConvertForm((f) => ({ ...f, commercial_effective_at: e.target.value }))}
                  className={inputClass} />
              </div>
              <div>
                <label className={labelClass}>Approver *</label>
                <input type="text" value={convertForm.approver} onChange={(e) => setConvertForm((f) => ({ ...f, approver: e.target.value }))}
                  className={inputClass} />
              </div>
              <div>
                <label className={labelClass}>Order Form Reference</label>
                <input type="text" value={convertForm.order_form_reference} onChange={(e) => setConvertForm((f) => ({ ...f, order_form_reference: e.target.value }))}
                  placeholder="Required for contract-priced plans" className={inputClass} />
              </div>
              <div>
                <label className={labelClass}>Signed Agreement Reference</label>
                <input type="text" value={convertForm.signed_agreement_reference} onChange={(e) => setConvertForm((f) => ({ ...f, signed_agreement_reference: e.target.value }))}
                  placeholder="Required only to back-date the start" className={inputClass} />
              </div>
            </div>
            {convertError && (
              <div role="alert" className="mt-4 flex items-start gap-2 rounded-lg border border-red-200 bg-red-50 p-3 text-sm text-red-700">
                <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
                <span>{convertError}</span>
              </div>
            )}
            <div className="mt-6 flex justify-end gap-3">
              <button onClick={closeConvert} disabled={busy === "convert"} className="rounded-lg border border-[#E2E8F0] bg-white px-4 py-2 text-sm font-medium text-[#334155] transition-all duration-200 ease-in-out hover:border-blue-300 hover:bg-[#EFF6FF] hover:text-blue-700 focus:outline-none focus:ring-2 focus:ring-blue-500/20 active:translate-y-0.5">
                Cancel
              </button>
              <button
                onClick={handleConvert}
                disabled={!convertForm.plan_id || !convertForm.quantity_basis.trim() || !convertForm.commercial_effective_at || !convertForm.approver.trim() || busy === "convert"}
                className="rounded-lg bg-[#2563EB] px-4 py-2 text-sm font-semibold text-white shadow-sm transition-all duration-200 ease-in-out hover:bg-blue-700 hover:shadow-md focus:outline-none focus:ring-2 focus:ring-blue-500/30 active:translate-y-0.5 disabled:cursor-not-allowed disabled:opacity-50"
              >
                {busy === "convert" ? "Converting..." : "Convert"}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}