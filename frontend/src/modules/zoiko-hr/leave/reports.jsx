import { useState, useEffect, useMemo } from "react";
import { NavLink } from "react-router-dom";
import { TrendingUp, Calendar, CheckCircle, XCircle, Download } from "lucide-react";
import HRPage from "../../../components/HRPage";
import { visibleLeaveTabs } from "../../../utils/leaveTabs";
import { getLeaveStatistics } from "../../../service/hrService";
import { buildMonthlySeries, trendScale, trendTotals } from "./reportTrend";
import { KPI_CARD, KPI_GLOW, KPI_ICON, KPI_LABEL, KPI_VALUE, kpiTheme } from "../../../components/ui/kpiTheme";

const NAV_ITEMS = [
  { label: "Dashboard", href: "/zoiko-hr/leave" },
  { label: "Requests", href: "/zoiko-hr/leave/requests" },
  { label: "Calendar", href: "/zoiko-hr/leave/calendar" },
  { label: "Reports", href: "/zoiko-hr/leave/reports" },
  { label: "Leave Policy", href: "/zoiko-hr/leave/policy", hrOnly: true },
];

const typeColors = {
  annual: "bg-blue-500", sick: "bg-pink-500", casual: "bg-orange-500", earned: "bg-teal-500",
  maternity: "bg-blue-500", paternity: "bg-blue-500", unpaid: "bg-gray-500", study: "bg-cyan-500", emergency: "bg-red-500",
};

// BUG-28: one colour per outcome. Approved keeps green, pending amber, rejected red (the same words the cards use).
const TREND_SERIES = [
  { key: "approved", label: "Approved", dot: "bg-emerald-500", bar: "bg-emerald-500" },
  { key: "pending", label: "Pending", dot: "bg-amber-400", bar: "bg-amber-400" },
  { key: "rejected", label: "Rejected", dot: "bg-rose-500", bar: "bg-rose-500" },
];

function SubNav() {
  return (
    <div className="flex gap-1 overflow-x-auto pb-1 mb-6 border-b border-gray-100">
      {visibleLeaveTabs(NAV_ITEMS).map((item) => (
        <NavLink key={item.href} to={item.href} end={item.href === "/zoiko-hr/leave"}
          className={({ isActive }) =>
            `whitespace-nowrap px-3 py-2 text-sm font-medium rounded-t-lg transition-colors ${
              isActive ? "text-teal-600 border-b-2 border-teal-600 bg-teal-50/50" : "text-gray-500 hover:text-gray-700 hover:bg-gray-50"
            }`
          }>
          {item.label}
        </NavLink>
      ))}
    </div>
  );
}

/** BUG-45: each card opens the requests behind its number. */
export const LEAVE_REPORT_LINKS = {
  "Total Requests": "/zoiko-hr/leave/requests",
  "Approval Rate": "/zoiko-hr/leave/requests?status=approved",
  "Avg Days/Request": "/zoiko-hr/leave/requests",
  "Rejected": "/zoiko-hr/leave/requests?status=rejected",
};

function StatCard({ title, value, icon: Icon, change, trend, tone = "teal" }) {
  const t = kpiTheme(tone);
  const to = LEAVE_REPORT_LINKS[title];
  const Box = to ? NavLink : "div";
  return (
    <Box {...(to ? { to, title: `Open ${title.toLowerCase()}` } : {})} data-kpi=""
      className={`${KPI_CARD} ${t.card}${to ? " cursor-pointer outline-none focus-visible:ring-2 focus-visible:ring-teal-400" : ""}`}>
      <span aria-hidden="true" className={KPI_GLOW} />
      <div className="relative flex items-start justify-between gap-3">
        <div className="min-w-0">
          <p className={`${KPI_LABEL} ${t.label}`}>{title}</p>
          <p className={`mt-1.5 ${KPI_VALUE}`}>{value}</p>
        </div>
        {Icon && <div className={`${KPI_ICON} ${t.icon}`}><Icon className="h-5 w-5" /></div>}
      </div>
    </Box>
  );
}

export default function LeaveReports() {
  const [stats, setStats] = useState(null);
  const [loading, setLoading] = useState(true);
  const [hiddenSeries, setHiddenSeries] = useState(() => new Set());

  useEffect(() => {
    let mounted = true;
    getLeaveStatistics()
      .then((data) => { if (mounted) setStats(data); })
      .catch(() => {})
      .finally(() => { if (mounted) setLoading(false); });
    return () => { mounted = false; };
  }, []);

  const reportData = useMemo(() => {
    if (!stats) return null;
    const monthlyTrend = buildMonthlySeries(stats.monthly_trend);
    const totals = trendTotals(monthlyTrend);
    return {
      totalRequests: stats.total_requests || 0,
      approvalRate: stats.approval_rate || 0,
      avgDays: stats.average_days_per_request || "0",
      // BUG-28: rejected is what was really refused. It used to be total − approved, so every pending request was
      // silently counted as rejected as well.
      rejected: Number.isFinite(Number(stats.rejected_requests)) ? Number(stats.rejected_requests) : totals.rejected,
      pending: Number.isFinite(Number(stats.pending_requests)) ? Number(stats.pending_requests) : totals.pending,
      monthlyTrend,
      typeDistribution: Array.isArray(stats.leave_type_breakdown) ? stats.leave_type_breakdown.map((t) => ({ type: t.type, count: t.count })) : [],
    };
  }, [stats]);

  const statCards = reportData ? [
    { title: "Total Requests", value: reportData.totalRequests, icon: Calendar, tone: "blue" },
    { title: "Approval Rate", value: `${reportData.approvalRate}%`, icon: CheckCircle, tone: "green" },
    { title: "Avg Days/Request", value: reportData.avgDays, icon: TrendingUp, tone: "violet" },
    { title: "Rejected", value: reportData.rejected, icon: XCircle, tone: "red" },
  ] : [];

  const maxMonthly = reportData ? trendScale(reportData.monthlyTrend) : 1;
  const maxTypeCount = reportData ? Math.max(...reportData.typeDistribution.map((t) => t.count), 1) : 1;

  const toggleSeries = (key) => setHiddenSeries((previous) => {
    const next = new Set(previous);
    if (next.has(key)) next.delete(key); else next.add(key);
    return next;
  });

  const handleExport = () => {
    if (!reportData) return;
    let csv = "Leave Type,Requests\n";
    reportData.typeDistribution.forEach((d) => { csv += `${d.type},${d.count}\n`; });
    csv += "\nMonth,Approved,Pending,Rejected,Requests\n";
    reportData.monthlyTrend.forEach((m) => {
      csv += `${m.label} ${m.year},${m.approved},${m.pending},${m.rejected},${m.count}\n`;
    });
    const blob = new Blob([csv], { type: "text/csv" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url; a.download = "leave_report.csv";
    document.body.appendChild(a); a.click();
    document.body.removeChild(a); URL.revokeObjectURL(url);
  };

  if (loading) {
    return (
      <HRPage title="Leave Reports" subtitle="Analytics and insights on leave utilization">
        <SubNav />
        <div className="flex justify-center items-center py-20">
          <div className="animate-spin rounded-full h-8 w-8 border-b-2 border-teal-600"></div>
          <span className="ml-3 text-gray-500">Loading reports...</span>
        </div>
      </HRPage>
    );
  }

  return (
    <HRPage title="Leave Reports" subtitle="Analytics and insights on leave utilization">
      <SubNav />
      <div className="space-y-6">
        <div className="flex items-center justify-between">
          <div>
            <h1 className="text-2xl font-bold text-gray-900">Leave Reports</h1>
            <p className="text-sm text-gray-500 mt-1">Analytics and insights on leave utilization</p>
          </div>
          <button onClick={handleExport} className="flex items-center gap-2 px-4 py-2 bg-teal-600 text-white rounded-lg hover:bg-teal-700 transition-colors text-sm font-medium">
            <Download className="w-4 h-4" /> Export Report
          </button>
        </div>

        <div className="grid grid-cols-2 sm:grid-cols-4 gap-4">
          {statCards.map((s) => <StatCard key={s.title} {...s} />)}
        </div>

        <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
          {reportData && reportData.typeDistribution.length > 0 && (
          <div className="bg-white rounded-xl border border-gray-200 p-5">
            <h2 className="text-lg font-semibold text-gray-900 mb-4">Leave Type Distribution</h2>
            <div className="overflow-x-auto rounded-lg border border-gray-200">
              <table className="min-w-full divide-y divide-gray-200">
                <thead className="bg-gray-50">
                  <tr>
                    <th className="px-4 py-3 text-left text-xs font-semibold text-gray-500 uppercase tracking-wider">Leave Type</th>
                    <th className="px-4 py-3 text-left text-xs font-semibold text-gray-500 uppercase tracking-wider">Requests</th>
                  </tr>
                </thead>
                <tbody className="bg-white divide-y divide-gray-100">
                  {reportData.typeDistribution.map((d, i) => (
                    <tr key={d.type + i} className="hover:bg-teal-50/50 transition-colors">
                      <td className="px-4 py-3 text-sm font-medium text-gray-900 capitalize">{d.type}</td>
                      <td className="px-4 py-3 text-sm text-gray-700">{d.count}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
          )}

          <div className="bg-white rounded-xl border border-gray-200 p-5">
            <h2 className="text-lg font-semibold text-gray-900 mb-4">Monthly Trend</h2>
            <div className="flex items-end gap-2 h-40" data-testid="monthly-trend">
              {reportData && reportData.monthlyTrend.map((m) => (
                <div key={`${m.year}-${m.month}`} className="flex-1 h-full min-w-0 flex flex-col items-center justify-end gap-1"
                  title={`${m.label} ${m.year}: ${m.approved} approved, ${m.pending} pending, ${m.rejected} rejected${m.count !== m.plotted ? ` · ${m.count} requests in total` : ""}`}>
                  {/* BUG-28: the bar area takes the column's height (the bars were 4px slivers: a % of no height) */}
                  <div className="w-full flex flex-1 min-h-0 flex-col items-center justify-end" data-testid="trend-stack">
                    {TREND_SERIES.map((s) => {
                      const visible = !hiddenSeries.has(s.key);
                      const value = m[s.key] || 0;
                      return (
                        <div key={s.key} aria-hidden="true" data-series={s.key}
                          className={`w-full ${s.bar} rounded-t-sm`}
                          style={{ height: `${visible ? (value / maxMonthly) * 100 : 0}%`, minHeight: visible && value > 0 ? "4px" : "0" }} />
                      );
                    })}
                  </div>
                  <span className="text-xs text-gray-500">{m.label}</span>
                </div>
              ))}
            </div>
            <div className="flex flex-wrap items-center gap-1 mt-3 text-xs text-gray-500">
              {TREND_SERIES.map((s) => {
                const visible = !hiddenSeries.has(s.key);
                return (
                  <button key={s.key} type="button" onClick={() => toggleSeries(s.key)} aria-pressed={visible}
                    data-series-toggle={s.key}
                    title={`${visible ? "Hide" : "Show"} ${s.label.toLowerCase()} bars`}
                    className={`flex items-center gap-1 rounded-full px-1.5 py-0.5 transition-colors hover:bg-gray-100 ${visible ? "" : "opacity-50 line-through"}`}>
                    <span className={`w-2 h-2 rounded-full ${s.dot}`} /> {s.label}
                  </button>
                );
              })}
            </div>
          </div>
        </div>

      </div>
    </HRPage>
  );
}
