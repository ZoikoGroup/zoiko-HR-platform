import { useEffect, useMemo, useRef, useState } from "react";
import { CardGridSkeleton, TableSkeleton } from "../../../../components/LoadingSkeletons";
import { useNavigate, useSearchParams } from "react-router-dom";
import RefreshButton from "../../../../components/RefreshButton";
import LeaveRequestDetail, { decisionReason } from "../../../../components/employee/LeaveRequestDetail";
import { Calendar, Clock, Plus, AlertCircle, ChevronRight, Briefcase, Filter, X } from "lucide-react";
import EmployeePageShell from "../../../../components/employee/EmployeePageShell";
import StatCard from "../../../../components/employee/StatCard";
import EmployeeStatusBadge from "../../../../components/employee/EmployeeStatusBadge";
import { formatDate } from "../../../../utils/dateTime";
import { useMyLeaveBalances, useMyLeaveRequests } from "../../../../hooks/useMyLeave";
import ContactHRDialog from "../../../../components/employee/ContactHRDialog";
import { formatLeaveType, leaveTypeAccent, leaveTypeColor } from "../../../../utils/leaveTypeUtils";
import {
  acknowledgeDecision, decisionKey, decisionNoticeText, findStatusChanges, isAcknowledged, statusMap,
} from "../../../../utils/leaveStatusNotice";

function formatLeaveDate(dateStr) {
  if (!dateStr) return "-";
  return formatDate(dateStr);
}

export default function MyLeaveDashboard() {
  const navigate = useNavigate();
  const [activeTab, setActiveTab] = useState("all");
  const [showContactHR, setShowContactHR] = useState(false);
  const { query: historyQuery, records: history, missingUser } = useMyLeaveRequests();
  const { query: balancesQuery, balances } = useMyLeaveBalances();
  const loading = !missingUser && (historyQuery.isPending || balancesQuery.isPending);
  const firstError = (historyQuery.isError && !historyQuery.data ? historyQuery.error : null) || (balancesQuery.isError && !balancesQuery.data ? balancesQuery.error : null);
  const error = missingUser ? "User not found. Please log in again." : firstError ? (firstError.message || "Failed to load leave data") : null;
  const updatedAt = historyQuery.dataUpdatedAt ? new Date(historyQuery.dataUpdatedAt) : null;
  // BUG-36: Refresh reloads both and shows it (spinner, "Refreshing…", then "Updated"); the time shows seconds so a
  // reload within the same minute visibly changes it
  const load = () => Promise.all([historyQuery.refetch({ throwOnError: false }), balancesQuery.refetch({ throwOnError: false })]);
  const updatedLabel = updatedAt ? updatedAt.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" }) : "";

  // BUG-37 / BUG-38: a card opens the request in full (with the approver's reason); the "Leave not approved"
  // notification links here with ?request=<id>, which opens and highlights that request
  const [params, setParams] = useSearchParams();
  const wanted = params.get("request");
  const [openId, setOpenId] = useState(null);
  const [flash, setFlash] = useState(null);
  const cardRefs = useRef({});
  useEffect(() => {
    if (!wanted || !history.length) return;
    const found = history.find((r) => String(r.id) === String(wanted));
    if (!found) return;
    setActiveTab("all");
    setOpenId(found.id);
    setFlash(found.id);
    requestAnimationFrame(() => cardRefs.current[found.id]?.scrollIntoView?.({ block: "center", behavior: "smooth" }));
  }, [wanted, history]);
  useEffect(() => {
    if (flash == null) return undefined;
    const t = setTimeout(() => setFlash(null), 4000);
    return () => clearTimeout(t);
  }, [flash]);
  const opened = openId != null ? history.find((r) => r.id === openId) : null;
  const closeDetail = () => {
    setOpenId(null);
    if (wanted) { const next = new URLSearchParams(params); next.delete("request"); setParams(next, { replace: true }); }
  };

  // BUG-29: a decision made by HR/manager arrives on the next refresh. Compare the statuses we last saw with the
  // current list and show one clear notice per decision, even while this page stays open (no logout/login needed).
  const seenStatuses = useRef(null);
  const [statusNotices, setStatusNotices] = useState([]);
  useEffect(() => {
    const previous = seenStatuses.current;
    const next = statusMap(history);
    if (previous) {
      const changes = findStatusChanges(previous, history).filter((r) => !isAcknowledged(r));
      if (changes.length) {
        setStatusNotices((current) => {
          const keys = new Set(current.map(decisionKey));
          return [...current, ...changes.filter((r) => !keys.has(decisionKey(r)))];
        });
      }
    }
    seenStatuses.current = next;
  }, [history]);

  const dropNotice = (request) => setStatusNotices((current) => current.filter((r) => decisionKey(r) !== decisionKey(request)));
  const dismissNotice = (request) => { acknowledgeDecision(request); dropNotice(request); };
  const openNotice = (request) => {
    acknowledgeDecision(request);
    dropNotice(request);
    setActiveTab("all");
    setOpenId(request.id);
    setFlash(request.id);
    requestAnimationFrame(() => cardRefs.current[request.id]?.scrollIntoView?.({ block: "center", behavior: "smooth" }));
  };

  const leaveTypes = useMemo(() => {
    // Balances are stored per year: show the current year's allocation when it exists,
    // so last year's rows never sit next to this year's cards.
    const thisYear = new Date().getFullYear();
    const currentYearRows = balances.filter((b) => !b.year || b.year === thisYear);
    const rows = currentYearRows.length ? currentYearRows : balances;
    return rows.map((b) => {
      const raw = b.leave_type || b.type || "";
      return {
        type: formatLeaveType(raw),
        total: b.total_days || b.total || 0,
        used: b.used_days || b.used || 0,
        remaining: b.remaining_days ?? b.remaining ?? ((b.total_days || b.total || 0) - (b.used_days || b.used || 0)),
        color: leaveTypeColor(raw),
        accent: leaveTypeAccent(raw),
      };
    });
  }, [balances]);

  const filteredHistory = useMemo(
    () =>
      history.filter((r) => activeTab === "all" || (r.status || "").toLowerCase() === activeTab),
    [history, activeTab]
  );

  const pendingCount = history.filter((r) => (r.status || "").toLowerCase() === "pending").length;

  if (loading) {
    return (
      <EmployeePageShell title="My Leave" subtitle="View your leave balances, active requests, and complete history.">
        <CardGridSkeleton cards={3} label="Loading leave" />
        <div className="mt-6 rounded-2xl border border-slate-200 dark:border-slate-700"><TableSkeleton rows={5} label="Loading leave history" /></div>
      </EmployeePageShell>
    );
  }

  if (error) {
    return (
      <EmployeePageShell title="My Leave" subtitle="View your leave balances, active requests, and complete history.">
        <div className="bg-red-50 dark:bg-red-900/30 border border-red-200 dark:border-red-800 text-red-700 dark:text-red-300 px-4 py-3 rounded-lg text-sm font-medium">
          {error}
        </div>
      </EmployeePageShell>
    );
  }

  const hasBalances = leaveTypes.length > 0;
  const defaultContactHRTopic = hasBalances ? "Leave request question" : "Leave balance not set up";

  return (
    <EmployeePageShell
      title="My Leave"
      subtitle="View your leave balances, active requests, and complete history."
      actions={
        <button
          onClick={() => navigate("/employee/leaves/apply")}
          className="flex items-center gap-2 bg-gradient-to-r from-orange-500 to-orange-600 hover:from-orange-600 hover:to-orange-700 text-white font-semibold text-sm px-5 py-2.5 rounded-xl shadow-lg shadow-orange-500/20 transition-all duration-200 active:scale-95"
        >
          <Plus className="w-4 h-4" />
          Apply for Leave
        </button>
      }
    >
      {/* BUG-29: a decision that arrived while the page was open, shown clearly and dismissible; it never comes back
          for the same decision once viewed or dismissed. */}
      {statusNotices.length > 0 && (
        <div role="status" aria-live="polite" data-testid="leave-status-notice"
          className="mb-6 space-y-2 rounded-2xl border border-blue-200 bg-blue-50 p-4 text-sm text-blue-950 dark:border-blue-900 dark:bg-blue-950/40 dark:text-blue-100">
          {statusNotices.map((request) => (
            <div key={decisionKey(request)} className="flex flex-col gap-2 sm:flex-row sm:items-center sm:justify-between">
              <p className="font-medium">{decisionNoticeText(request)}</p>
              <div className="flex shrink-0 items-center gap-2">
                <button type="button" onClick={() => openNotice(request)}
                  className="rounded-lg bg-blue-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-blue-700">
                  View request
                </button>
                <button type="button" onClick={() => dismissNotice(request)}
                  aria-label={`Dismiss leave status update for request ${request.id}`}
                  className="rounded-lg p-1.5 text-blue-700 hover:bg-blue-100 dark:text-blue-200 dark:hover:bg-blue-900/60">
                  <X className="h-4 w-4" aria-hidden="true" />
                </button>
              </div>
            </div>
          ))}
        </div>
      )}

      {/* Leave Balance Metrics / Empty State Banner */}
      <div className="grid grid-cols-1 md:grid-cols-3 gap-5 mb-8">
        {hasBalances ? (
          <>
            {leaveTypes.map((l) => (
              <StatCard
                key={l.type}
                label={l.type}
                value={l.remaining}
                sub={`of ${l.total} days remaining`}
                accentColor={l.accent}
              />
            ))}
          </>
        ) : (
          <div className="md:col-span-3 relative overflow-hidden bg-white dark:bg-slate-900/60 border border-slate-200 dark:border-slate-800 rounded-2xl p-6 flex flex-col sm:flex-row items-center gap-6 shadow-sm">
            <div className="absolute -right-10 -bottom-10 w-40 h-40 bg-orange-500/10 rounded-full blur-3xl pointer-events-none"></div>
            <div className="p-4 rounded-2xl bg-orange-50 dark:bg-slate-800/80 border border-orange-100 dark:border-slate-700/50 text-orange-500 shrink-0">
              <AlertCircle className="w-8 h-8" />
            </div>
            <div className="space-y-1 text-center sm:text-left flex-1">
              <div className="flex items-center justify-center sm:justify-start gap-2">
                <h3 className="text-lg font-bold text-slate-900 dark:text-white">No Leave Balances Configured</h3>
                <span className="text-[10px] bg-orange-500/10 text-orange-400 font-semibold px-2 py-0.5 rounded-full border border-orange-500/20">
                  Setup Needed
                </span>
              </div>
              <p className="text-sm text-slate-500 dark:text-slate-400 leading-relaxed">
                Your leave allocation has not been initialized yet. Please reach out to your HR administrator to set up your annual leave quota.
              </p>
              <button
                onClick={() => setShowContactHR(true)}
                className="text-xs font-semibold text-orange-400 hover:text-orange-300 transition-colors pt-2 inline-flex items-center gap-1"
              >
                Contact HR Department <ChevronRight className="w-3 h-3" />
              </button>
            </div>
          </div>
        )}

        {/* Pending Applications Stat - shown only when there are balances or history */}
        {(hasBalances || history.length > 0) && (
          <div className="bg-white dark:bg-slate-900/60 border border-slate-200 dark:border-slate-800 rounded-2xl p-6 flex flex-col justify-between shadow-sm relative overflow-hidden">
            <div className="flex items-center justify-between">
              <span className="text-xs font-bold uppercase tracking-wider text-slate-500 dark:text-slate-400">Pending Requests</span>
              <div className="p-2 rounded-lg bg-orange-500/10 border border-orange-500/20 text-orange-500">
                <Clock className="w-4 h-4" />
              </div>
            </div>
            <div className="my-3">
              <div className="text-3xl font-extrabold text-slate-900 dark:text-white">{pendingCount}</div>
              <div className="text-xs text-slate-500 dark:text-slate-400 mt-1">Awaiting manager approval, of {history.length} request{history.length === 1 ? "" : "s"}</div>
            </div>
            <div className="w-full bg-slate-100 dark:bg-slate-800 h-1.5 rounded-full overflow-hidden">
              <div className="bg-gradient-to-r from-orange-500 to-amber-500 h-full rounded-full" style={{ width: `${history.length ? Math.round((pendingCount / history.length) * 100) : 0}%` }}></div>
            </div>
          </div>
        )}
      </div>

      {/* Leave History Section */}
      <div className="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-700 rounded-2xl shadow-xl space-y-6 overflow-hidden">
        {/* Controls Bar */}
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4 border-b border-slate-200 dark:border-slate-700 p-6">
          <div>
            <h2 className="text-xl font-bold text-slate-900 dark:text-slate-100">Leave History</h2>
            <p className="text-xs text-slate-500 dark:text-slate-400 mt-0.5">
              Track previous requests and live status
              {updatedLabel ? ` \u00b7 updated ${updatedLabel}` : ""}
            </p>
            <RefreshButton onRefresh={load} busy={historyQuery.isFetching} tone="plain" compact size={13} className="mt-2" />
          </div>

          {/* Filter Tabs */}
          <div className="flex items-center gap-2">
            <Filter className="w-4 h-4 text-slate-400" />
            <div className="flex items-center bg-slate-100 dark:bg-slate-800 p-1 rounded-xl border border-slate-200 dark:border-slate-700">
              {["all", "pending", "approved", "rejected"].map((tab) => (
                <button
                  key={tab}
                  onClick={() => setActiveTab(tab)}
                  className={`px-3 py-1.5 rounded-lg text-xs font-semibold capitalize transition-all ${
                    activeTab === tab
                      ? "bg-blue-600 text-white shadow-md shadow-blue-500/20"
                      : "text-slate-600 dark:text-slate-300 hover:text-slate-900 dark:hover:text-slate-100"
                  }`}
                >
                  {tab}
                </button>
              ))}
            </div>
          </div>
        </div>

        {/* History List */}
        <div className="p-6 space-y-3">
          {filteredHistory.length === 0 ? (
            <div className="text-center py-16 text-slate-500 dark:text-slate-400">
              <p className="text-lg font-medium dark:text-slate-300">
                {activeTab === "all" ? "No leave history" : `No ${activeTab} requests`}
              </p>
            </div>
          ) : (
            filteredHistory.map((request, index) => (
              <div
                key={request.id || index}
                ref={(el) => { if (request.id != null) cardRefs.current[request.id] = el; }}
                role="button"
                tabIndex={0}
                aria-label={`Open ${formatLeaveType(request.leave_type || request.type)} request ${request.id}`}
                onClick={() => setOpenId(request.id)}
                onKeyDown={(e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); setOpenId(request.id); } }}
                data-highlighted={flash === request.id ? "true" : undefined}
                className={`group relative cursor-pointer bg-slate-50 dark:bg-slate-800/50 hover:bg-slate-100 dark:hover:bg-slate-800 hover:shadow-md border rounded-xl p-4 transition-all duration-200 flex flex-col md:flex-row md:items-center justify-between gap-4 focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-400 ${flash === request.id ? "border-blue-400 ring-2 ring-blue-200 dark:ring-blue-500/40" : "border-slate-200 dark:border-slate-700"}`}
              >
                <div className="absolute left-0 top-3 bottom-3 w-1 bg-blue-600 rounded-r-full opacity-0 group-hover:opacity-100 transition-opacity"></div>

                <div className="flex items-start md:items-center gap-4 pl-2">
                  <div className="p-3 rounded-xl bg-slate-100 dark:bg-slate-700 border border-slate-200 dark:border-slate-600 text-slate-500">
                    <Briefcase className="w-5 h-5" style={{ color: leaveTypeColor(request.leave_type || request.type) }} />
                  </div>

                  <div>
                    <div className="flex items-center gap-3">
                      <h4 className="font-bold text-slate-900 dark:text-slate-100 text-base">{formatLeaveType(request.leave_type || request.type)}</h4>
                      <span className="text-[11px] font-mono text-slate-500 dark:text-slate-400 bg-slate-100 dark:bg-slate-800 px-2 py-0.5 rounded border border-slate-200 dark:border-slate-700">
                        {request.id || `LR-${index + 1}`}
                      </span>
                    </div>

                    <div className="flex items-center gap-4 text-xs text-slate-500 dark:text-slate-400 mt-1.5">
                      <span className="flex items-center gap-1">
                        <Calendar className="w-3.5 h-3.5 text-blue-600 dark:text-blue-400" />
                        {formatLeaveDate(request.start_date)} &rarr; {formatLeaveDate(request.end_date)}
                      </span>
                      <span>•</span>
                      <span className="bg-slate-100 dark:bg-slate-800 px-2 py-0.5 rounded text-slate-700 dark:text-slate-300">
                        {request.days || 1} day(s)
                      </span>
                    </div>
                  </div>
                </div>

                {/* Right side status and action */}
                <div className="flex items-center justify-between md:justify-end gap-4 border-t md:border-t-0 border-slate-200 dark:border-slate-700 pt-3 md:pt-0">
                  <div className="text-right">
                    <EmployeeStatusBadge status={request.status} />
                    {request.reviewed_at && (request.status === "approved" || request.status === "rejected") ? (
                      <p className="text-[11px] text-slate-500 dark:text-slate-400 mt-1">
                        {request.status === "approved" ? "Approved" : "Rejected"}{request.reviewer_name || (request.approved_by && request.approved_by !== "-" ? request.approved_by : "") ? ` by ${request.reviewer_name || request.approved_by}` : ""} on {formatLeaveDate(request.reviewed_at)}
                      </p>
                    ) : null}
                    {String(request.status || "").toLowerCase() === "rejected" && (
                      <p className="mt-1 ml-auto max-w-[16rem] truncate text-[11px] font-medium text-rose-700 dark:text-rose-300" title={decisionReason(request) || undefined}>
                        {decisionReason(request) ? `Reason: ${decisionReason(request)}` : "Open to see the details"}
                      </p>
                    )}
                  </div>
                  <ChevronRight className="w-4 h-4 shrink-0 text-slate-400 group-hover:text-blue-600" aria-hidden="true" />
                </div>
              </div>
            ))
          )}
        </div>
      </div>

      <LeaveRequestDetail request={opened} onClose={closeDetail} />
      <ContactHRDialog
        isOpen={showContactHR}
        onClose={() => setShowContactHR(false)}
        defaultTopic={defaultContactHRTopic}
        onSuccess={() => {}}
      />
    </EmployeePageShell>
  );
}