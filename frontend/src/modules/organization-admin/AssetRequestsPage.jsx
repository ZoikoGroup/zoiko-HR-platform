import { useState, useEffect, useCallback, useRef } from "react";
import {
  getAssetRequests,
  approveAssetRequest,
  rejectAssetRequest,
  fulfillAssetRequest,
} from "../../service/hrService";
import {
  Search, CheckCircle, XCircle, Clock, AlertCircle, Loader2, ClipboardList, PackageCheck, ArrowRight, Inbox, Flag, X,
} from "lucide-react";
import { PAGE_SIZE, Pager, useDebounced } from "./assetPickers";
import FulfillAssetDialog from "./FulfillAssetDialog";
import { formatDate } from "../../utils/dateTime";
import {
  AssetGlyph, AssetsShell, EmptyState, Notice, PersonChip, Pill, REQUEST_STATUS, SectionCard, StatTile, StatusBadge,
  thCls, toolbarInput, toolbarSelect,
} from "./assetsUi";

const PRIORITY_TONES = { low: "gray", medium: "amber", high: "red" };
// the request's path: each step is a tile that also filters the list
const PIPELINE = [
  { status: "pending", label: "Pending", icon: Clock, tone: "amber", hint: "waiting for a decision" },
  { status: "approved", label: "Approved", icon: CheckCircle, tone: "blue", hint: "ready to hand over" },
  { status: "fulfilled", label: "Fulfilled", icon: PackageCheck, tone: "green", hint: "asset handed over" },
  { status: "rejected", label: "Rejected", icon: XCircle, tone: "red", hint: "turned down" },
];

export default function OrgAdminAssetRequestsPage() {
  const [requests, setRequests] = useState([]);
  const [total, setTotal] = useState(0);
  const [page, setPage] = useState(1);
  const [pendingCount, setPendingCount] = useState(0);
  const [stepCounts, setStepCounts] = useState({});
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [search, setSearch] = useState("");
  const [statusFilter, setStatusFilter] = useState("");
  const [actionLoading, setActionLoading] = useState(null);
  const [fulfilling, setFulfilling] = useState(null);
  const settledSearch = useDebounced(search);
  const latest = useRef(0);

  // Paged, filtered and searched on the server; the pending banner counts every pending request, not one page.
  const fetchData = useCallback(async () => {
    const mine = ++latest.current;             // a slower, older answer never overwrites a newer one
    setLoading(true);
    setError(null);
    try {
      const [data, pending] = await Promise.all([
        getAssetRequests({
          page,
          per_page: PAGE_SIZE,
          status: statusFilter || undefined,
          search: settledSearch.trim() || undefined,
        }),
        getAssetRequests({ status: "pending", per_page: 1 }).catch(() => null),
      ]);
      if (mine !== latest.current) return;
      setRequests(data?.items || []);
      setTotal(data?.total ?? 0);
      setPendingCount(pending?.total ?? 0);
    } catch (err) {
      if (mine !== latest.current) return;
      setError(err.message || "Failed to load asset requests");
      setRequests([]);
      setTotal(0);
    } finally {
      if (mine === latest.current) setLoading(false);
    }
  }, [page, statusFilter, settledSearch]);

  // How many requests are at each other step (whole organization; one tiny page each).
  const fetchSteps = useCallback(async () => {
    const steps = ["approved", "fulfilled", "rejected"];
    const res = await Promise.all(steps.map((s) => getAssetRequests({ status: s, per_page: 1 }).catch(() => null)));
    setStepCounts(Object.fromEntries(steps.map((s, i) => [s, res[i]?.total])));
  }, []);

  useEffect(() => { fetchData(); }, [fetchData]);
  useEffect(() => { fetchSteps(); }, [fetchSteps]);
  useEffect(() => { setPage(1); }, [statusFilter, settledSearch]);

  const handleAction = useCallback(async (id, action, payload) => {
    setActionLoading(`${action}-${id}`);
    try {
      if (action === "approve") await approveAssetRequest(id);
      if (action === "reject") await rejectAssetRequest(id);
      if (action === "fulfill") await fulfillAssetRequest(id, payload);
      await Promise.all([fetchData(), fetchSteps()]);
      return true;
    } catch (err) {
      setError(err.message || `Failed to ${action} request`);
      return false;
    } finally {
      setActionLoading(null);
    }
  }, [fetchData, fetchSteps]);

  const filtering = Boolean(statusFilter || settledSearch.trim());
  const countOf = (s) => (s === "pending" ? (loading && !pendingCount ? undefined : pendingCount) : stepCounts[s]);

  return (
    <AssetsShell page="Requests" title="Asset Requests" icon={ClipboardList}
      subtitle="Review and manage employee asset requests"
      counts={{ Requests: pendingCount }}
      highlights={[
        { label: "Waiting for you", value: pendingCount },
        { label: "Ready to hand over", value: stepCounts.approved ?? "—" },
      ]}>

      {error && <Notice tone="red" icon={AlertCircle} onClose={() => setError(null)}>{error}</Notice>}

      {!loading && pendingCount > 0 && (
        <Notice tone="amber" icon={AlertCircle}>
          <span className="font-medium">{pendingCount} pending request{pendingCount > 1 ? "s" : ""} awaiting your review.</span>
          {statusFilter !== "pending" && (
            <button type="button" onClick={() => setStatusFilter("pending")}
              className="ml-2 inline-flex items-center gap-1 font-semibold underline-offset-2 hover:underline">
              Review them<ArrowRight size={13} aria-hidden="true" />
            </button>
          )}
        </Notice>
      )}

      <div className="grid grid-cols-2 gap-3 sm:gap-4 xl:grid-cols-4">
        {PIPELINE.map((step) => (
          <StatTile key={step.status} label={step.label} value={countOf(step.status)} icon={step.icon} tone={step.tone}
            hint={step.hint} active={statusFilter === step.status}
            onClick={() => setStatusFilter((cur) => (cur === step.status ? "" : step.status))} />
        ))}
      </div>

      <SectionCard title="Requests" icon={Inbox}
        subtitle={loading && requests.length === 0 ? "Loading…" : `${total} request${total === 1 ? "" : "s"}${filtering ? " match your filters" : ""}`}
        actions={(
          <>
            <div className="relative w-full min-w-[200px] sm:w-72">
              <Search size={14} className="absolute left-3 top-1/2 -translate-y-1/2 text-slate-400" aria-hidden="true" />
              <input type="text" placeholder="Search by employee, asset type..." aria-label="Search requests"
                value={search} onChange={(e) => setSearch(e.target.value)} className={toolbarInput} />
            </div>
            <select value={statusFilter} onChange={(e) => setStatusFilter(e.target.value)} aria-label="Filter by status" className={toolbarSelect}>
              <option value="">All Statuses</option>
              <option value="pending">Pending</option>
              <option value="approved">Approved</option>
              <option value="rejected">Rejected</option>
              <option value="fulfilled">Fulfilled</option>
              <option value="cancelled">Cancelled</option>
            </select>
            {filtering && (
              <button type="button" onClick={() => { setSearch(""); setStatusFilter(""); }}
                className="inline-flex items-center gap-1 rounded-xl px-2.5 py-2 text-xs font-semibold text-slate-500 transition hover:bg-slate-100 hover:text-red-500 dark:hover:bg-slate-700">
                <X size={13} aria-hidden="true" />Clear filters
              </button>
            )}
          </>
        )}
        footer={requests.length > 0 ? <Pager page={page} total={total} onPage={setPage} label="requests" /> : null}>
        {loading && requests.length === 0 ? (
          <div className="flex items-center justify-center py-20">
            <Loader2 className="h-6 w-6 animate-spin text-blue-500" />
            <span className="ml-3 text-sm font-medium text-slate-500 dark:text-slate-400">Loading requests...</span>
          </div>
        ) : requests.length === 0 ? (
          <EmptyState icon={filtering ? Search : Inbox} title={filtering ? "No requests match your filters." : "No asset requests yet."}>
            {filtering ? "Try another search or status." : "When employees ask for equipment, their requests arrive here for you to approve and fulfil."}
          </EmptyState>
        ) : (
          <div className="overflow-x-auto">
            <table className="min-w-full divide-y divide-slate-100 dark:divide-[#334155]">
              <thead className="bg-slate-50/60 dark:bg-slate-800/40">
                <tr>
                  <th className={thCls}>Employee</th>
                  <th className={thCls}>Asset Type</th>
                  <th className={thCls}>Priority</th>
                  <th className={thCls}>Reason</th>
                  <th className={thCls}>Status</th>
                  <th className={thCls}>Requested</th>
                  <th className={`${thCls} text-right`}>Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 dark:divide-[#334155]">
                {requests.map((r) => {
                  const status = r.status || "pending";
                  const priority = r.priority || "medium";
                  const qty = r.quantity || 1;
                  return (
                    <tr key={r.id} className={`transition hover:bg-blue-50/40 dark:hover:bg-slate-700/30 ${status === "pending" ? "bg-amber-50/30 dark:bg-amber-900/10" : ""}`}>
                      <td className="px-5 py-3"><PersonChip name={r.employee_name || "-"} sub={r.approved_by_name ? `Approved by ${r.approved_by_name}` : undefined} /></td>
                      <td className="px-5 py-3">
                        <div className="flex items-center gap-2.5">
                          <AssetGlyph name={r.asset_type} size="sm" />
                          <span className="text-sm font-medium text-slate-700 dark:text-slate-200">{r.asset_type || "-"}</span>
                          {qty > 1 && <Pill tone="violet" title="Quantity">×{qty}</Pill>}
                        </div>
                      </td>
                      <td className="px-5 py-3">
                        <Pill tone={PRIORITY_TONES[priority] || "gray"}><Flag size={11} aria-hidden="true" />{priority.charAt(0).toUpperCase() + priority.slice(1)}</Pill>
                      </td>
                      <td className="max-w-[220px] truncate px-5 py-3 text-sm text-slate-500 dark:text-slate-400" title={r.reason}>{r.reason || "-"}</td>
                      <td className="px-5 py-3"><StatusBadge status={status} map={REQUEST_STATUS} /></td>
                      <td className="whitespace-nowrap px-5 py-3 text-sm text-slate-400">
                        {r.requested_on || r.created_at ? formatDate(r.requested_on || r.created_at) : "-"}
                      </td>
                      <td className="px-5 py-3 text-right">
                        {status === "pending" && (
                          <div className="flex items-center justify-end gap-1.5">
                            <button
                              onClick={() => handleAction(r.id, "approve")}
                              disabled={Boolean(actionLoading)}
                              className="inline-flex items-center gap-1 rounded-lg bg-emerald-600 px-3 py-1.5 text-xs font-semibold text-white shadow-sm transition hover:bg-emerald-700 disabled:opacity-40"
                            >
                              {actionLoading === `approve-${r.id}` ? "..." : "Approve"}
                            </button>
                            <button
                              onClick={() => handleAction(r.id, "reject")}
                              disabled={Boolean(actionLoading)}
                              className="rounded-lg px-3 py-1.5 text-xs font-semibold text-red-600 ring-1 ring-inset ring-red-200 transition hover:bg-red-50 disabled:opacity-40 dark:ring-red-800 dark:hover:bg-red-900/30"
                            >
                              {actionLoading === `reject-${r.id}` ? "..." : "Reject"}
                            </button>
                          </div>
                        )}
                        {status === "approved" && (
                          <button
                            onClick={() => setFulfilling(r)}
                            disabled={Boolean(actionLoading)}
                            className="rounded-lg bg-blue-600 px-3 py-1.5 text-xs font-semibold text-white shadow-sm transition hover:bg-blue-700 disabled:opacity-40"
                          >
                            {actionLoading === `fulfill-${r.id}` ? "..." : "Fulfill"}
                          </button>
                        )}
                        {status !== "pending" && status !== "approved" && (
                          <span className="text-xs text-slate-300">-</span>
                        )}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </SectionCard>

      {fulfilling && (
        <FulfillAssetDialog
          request={fulfilling}
          saving={actionLoading === `fulfill-${fulfilling.id}`}
          onClose={() => setFulfilling(null)}
          onFulfill={async (assetId) => {
            if (await handleAction(fulfilling.id, "fulfill", { asset_id: assetId })) setFulfilling(null);
          }}
        />
      )}
    </AssetsShell>
  );
}
