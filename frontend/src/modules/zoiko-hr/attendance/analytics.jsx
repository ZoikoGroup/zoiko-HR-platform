import { useState, useEffect, useMemo, useCallback } from "react";
import { TrendingUp, TrendingDown, Minus, BarChart3, Users, Clock, Sun, Download, Calendar, Loader2, Percent, Building2, Zap, LayoutDashboard } from "lucide-react";
import HRPage from "../../../components/HRPage";
import { getAttendanceKpis, getAttendanceTrends, getDepartmentAnalysis, getOvertimeAnalytics, getShiftEfficiency } from "../../../service/hrService";
import SubNav from "./components/AttendanceSubNav";
import KpiBox, { KpiTrend } from "../../../components/ui/KpiBox";



const ANALYTICS_TONES = { "Attendance Rate": "blue", "Avg Work Hours": "teal", "Total Overtime": "amber", "Shift Efficiency": "violet" };

function KpiCard({ title, value, icon: Icon, change, trend, suffix, tone }) {
  return (
    <KpiBox tone={tone || ANALYTICS_TONES[title] || "blue"} icon={Icon} label={title}
      value={<span className="inline-flex items-baseline gap-1">{value}{suffix ? <span className="text-base font-bold text-slate-400">{suffix}</span> : null}</span>}>
      {change != null ? <KpiTrend change={change} trend={trend} label="vs previous period" /> : null}
    </KpiBox>
  );
}

function SkeletonKpi() {
  return (
    <div className="bg-white rounded-2xl border border-slate-200 p-6 shadow-sm animate-pulse">
      <div className="flex items-start justify-between">
        <div className="space-y-3 w-1/2">
          <div className="h-3 bg-gray-200 rounded-full w-24"></div>
          <div className="h-10 bg-gray-200 rounded-lg w-16"></div>
        </div>
        <div className="w-12 h-12 bg-gray-100 rounded-xl"></div>
      </div>
      <div className="mt-5 pt-4 border-t border-gray-50 flex gap-2">
        <div className="h-5 w-12 bg-gray-200 rounded-md"></div>
        <div className="h-4 w-24 bg-gray-100 rounded-full mt-0.5"></div>
      </div>
    </div>
  );
}

/** The periods the analytics can show (BUG-37): the last 30 days (the server's default, value "") and the last 24 months. */
export function periodOptions(now = new Date()) {
  const out = [{ value: "", label: "Last 30 days" }];
  for (let k = 0; k < 24; k += 1) {
    const d = new Date(now.getFullYear(), now.getMonth() - k, 1);
    out.push({ value: `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}`,
      label: d.toLocaleDateString("en-GB", { month: "long", year: "numeric" }) + (k === 0 ? " (this month)" : "") });
  }
  return out;
}
/** "9 Nov – 9 Dec 2026": the dates the figures cover. */
export function periodRangeText(from, to) {
  const f = new Date(`${String(from).slice(0, 10)}T00:00:00`);
  const t = new Date(`${String(to).slice(0, 10)}T00:00:00`);
  if (Number.isNaN(f.getTime()) || Number.isNaN(t.getTime())) return "";
  const day = (d, year) => d.toLocaleDateString("en-GB", { day: "numeric", month: "short", ...(year ? { year: "numeric" } : {}) });
  return `${day(f, f.getFullYear() !== t.getFullYear())} – ${day(t, true)}`;
}

export default function AttendanceAnalytics() {
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [dateRange, setDateRange] = useState("");

  const [kpis, setKpis] = useState(null);
  const [trends, setTrends] = useState(null);
  const [deptAnalysis, setDeptAnalysis] = useState(null);
  const [overtimeData, setOvertimeData] = useState(null);
  const [shiftEff, setShiftEff] = useState(null);

  // The month picker gives "YYYY-MM"; every analytics endpoint takes a date range. Empty = the server's default window.
  const rangeParams = useCallback(() => {
    if (!/^\d{4}-\d{2}$/.test(dateRange || "")) return {};
    const [y, m] = dateRange.split("-").map(Number);
    const last = new Date(y, m, 0).getDate();
    return { date_from: `${dateRange}-01`, date_to: `${dateRange}-${String(last).padStart(2, "0")}` };
  }, [dateRange]);

  const load = useCallback(() => {
    setLoading(true);
    setError(null);
    const params = rangeParams();
    Promise.all([
      getAttendanceKpis(params),
      getAttendanceTrends(params),
      getDepartmentAnalysis(params),
      getOvertimeAnalytics(params),
      getShiftEfficiency(params),
    ])
      .then(([kpiData, trendsData, deptData, otData, shiftData]) => {
        setKpis(kpiData);
        setTrends(trendsData);
        setDeptAnalysis(deptData);
        setOvertimeData(otData);
        setShiftEff(shiftData);
      })
      .catch((err) => setError(err?.message || "Failed to load analytics"))
      .finally(() => setLoading(false));
  }, [rangeParams]);

  useEffect(() => { load(); }, [load]);

  // Everything below comes straight from the server. A figure with nothing behind it shows a dash or an empty
  // state; nothing is estimated or invented in the browser.
  const kpiCards = useMemo(() => {
    const k = kpis || {};
    const ch = k.changes || {};
    const move = (key) => (ch[key] == null ? { change: null, trend: null } : { change: ch[key], trend: ch[key] > 0 ? "up" : ch[key] < 0 ? "down" : "flat" });
    const show = (v) => (v == null ? "—" : v);
    return [
      { title: "Attendance Rate", value: show(k.attendance_rate), icon: Percent, suffix: k.attendance_rate == null ? "" : "%", ...move("attendance_rate") },
      { title: "Avg Work Hours", value: show(k.avg_work_hours), icon: Clock, suffix: k.avg_work_hours == null ? "" : " h", ...move("avg_work_hours") },
      { title: "Total Overtime", value: show(k.total_overtime), icon: Sun, suffix: " h", ...move("total_overtime") },
      { title: "Shift Efficiency", value: show(k.shift_efficiency), icon: Zap, suffix: k.shift_efficiency == null ? "" : "%", ...move("shift_efficiency") },
    ];
  }, [kpis]);

  const trendChart = useMemo(() => (Array.isArray(trends?.trends) ? trends.trends : []), [trends]);

  const departmentStats = useMemo(
    () => (deptAnalysis?.department_breakdown || []).map((d) => ({
      department: d.department, present: d.present, absent: d.absent, late: d.late || 0, total: d.total_records, attendanceRate: d.attendance_rate,
    })),
    [deptAnalysis],
  );

  // BUG-36: a single month is shown day by day (the server sends daily_breakdown for short periods)
  const overtimeAnalytics = useMemo(() => {
    const months = overtimeData?.monthly_breakdown || [];
    const days = overtimeData?.daily_breakdown || [];
    if (months.length <= 1 && days.length) return days.map((d) => ({ month: d.label || d.date, hours: d.hours, daily: true }));
    return months.map((d) => ({ month: d.label || d.month, hours: d.hours, employees: d.employees }));
  }, [overtimeData]);

  const shiftEfficiency = useMemo(
    () => (shiftEff?.shift_efficiency || []).map((s) => ({ shift: s.shift, totalEmployees: s.total_assigned, present: s.total_present, efficiency: s.efficiency })),
    [shiftEff],
  );

  const maxTrend = useMemo(() => (trendChart.length ? Math.max(...trendChart.map((d) => d.present + d.absent)) : 0), [trendChart]);

  // exports take the same range
  const exportRange = rangeParams;

  const handleExport = useCallback(async (kind) => {
    const { exportAttendanceCsv, exportAttendanceExcel } = await import("../../../service/hrService");
    try {
      await (kind === "excel" ? exportAttendanceExcel : exportAttendanceCsv)(exportRange());
    } catch (err) {
      setError(err.message || "Export failed");
    }
  }, [exportRange]);

  const maxOvertime = useMemo(() => (overtimeAnalytics.length ? Math.max(...overtimeAnalytics.map((d) => d.hours)) : 0), [overtimeAnalytics]);
  const noOvertime = overtimeAnalytics.length === 0 || maxOvertime === 0;

  return (
    <HRPage title="Attendance Analytics" subtitle="Data-driven insights, efficiency metrics, and comprehensive attendance reporting">
      <SubNav />
      
      <div className="space-y-6">
        <div className="flex flex-col md:flex-row md:items-center justify-between gap-4 bg-white p-5 rounded-2xl border border-slate-200 shadow-sm">
          <div className="flex items-center gap-3">
            <div className="w-12 h-12 bg-gray-50 rounded-xl flex items-center justify-center border border-gray-100">
              <LayoutDashboard className="w-6 h-6 text-gray-700" />
            </div>
            <div>
              <h1 className="text-xl font-extrabold text-gray-900">Analytics Center</h1>
              <p className="text-sm text-gray-500 font-medium mt-0.5">Filter and export attendance reports</p>
            </div>
          </div>
          <div className="flex flex-wrap items-center gap-3">
            <div className="relative">
              <Calendar className="absolute left-3 top-1/2 -translate-y-1/2 w-4 h-4 text-gray-400" />
              {/* BUG-37: a named period instead of a blank month box ("--------, ----") */}
              <label htmlFor="analytics-period" className="sr-only">Period</label>
              <select id="analytics-period" value={dateRange} onChange={(e) => setDateRange(e.target.value)} data-testid="analytics-period"
                className="appearance-none pl-9 pr-8 py-2.5 bg-gray-50 border border-gray-200 rounded-xl text-sm font-bold text-gray-800 focus:outline-none focus:ring-2 focus:ring-blue-500/20 focus:border-blue-500 transition-colors cursor-pointer">
                {periodOptions().map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
              </select>
              {kpis?.date_from && kpis?.date_to && (
                <span className="mt-1 block text-[11px] font-medium text-gray-500" data-testid="analytics-period-range">{periodRangeText(kpis.date_from, kpis.date_to)}</span>
              )}
            </div>
            <button type="button" onClick={() => handleExport("csv")}
              className="flex justify-center items-center gap-2 px-4 py-2.5 bg-white border border-gray-200 hover:bg-gray-50 text-gray-800 rounded-xl text-sm font-bold shadow-sm transition-colors">
              <Download className="w-4 h-4" /> Export CSV
            </button>
            <button type="button" onClick={() => handleExport("excel")}
              className="flex justify-center items-center gap-2 px-4 py-2.5 bg-gray-900 hover:bg-black text-white rounded-xl text-sm font-bold shadow-sm transition-colors">
              <Download className="w-4 h-4" /> Export Excel
            </button>
          </div>
        </div>

        {error && (
          <div className="px-4 py-3 bg-red-50 border border-red-200 text-red-700 font-medium rounded-xl flex items-center justify-between shadow-sm">
            <span>{error}</span>
            <button onClick={() => setError(null)} className="text-red-500 hover:text-red-800 text-lg">&times;</button>
          </div>
        )}

        {/* Top KPIs */}
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-5">
          {loading ? Array.from({length: 4}).map((_, i) => <SkeletonKpi key={i} />) : kpiCards.map((kpi) => <KpiCard key={kpi.title} {...kpi} />)}
        </div>

        {/* Charts Row 1 */}
        <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
          <div className="bg-white rounded-2xl border border-slate-200 p-6 shadow-sm flex flex-col">
            <div className="flex items-center justify-between mb-6">
              <h2 className="text-lg font-bold text-gray-900">Attendance Volume Trend</h2>
              <BarChart3 className="w-5 h-5 text-gray-400" />
            </div>
            {loading ? (
              <div className="flex-1 flex justify-center items-center min-h-[220px]"><Loader2 className="w-8 h-8 animate-spin text-blue-400" /></div>
            ) : trendChart.length === 0 ? (
              <div className="flex-1 flex flex-col items-center justify-center min-h-[220px] text-gray-400">
                <BarChart3 className="w-10 h-10 mb-2 opacity-50" />
                <span className="text-sm font-bold">No trend data available</span>
              </div>
            ) : (
              <>
                <div className="flex items-end gap-4 h-48 mt-auto">
                  {trendChart.map((d) => {
                    const total = d.present + d.absent;
                    const pct = maxTrend > 0 ? (total / maxTrend) * 100 : 0;
                    return (
                      <div key={d.label} className="flex-1 h-full min-w-0 flex flex-col items-center justify-end gap-2 group">
                        <div className="flex gap-0.5 w-full flex-1 min-h-0 items-end relative" data-testid="trend-bars">
                          <div className="absolute -top-10 left-1/2 -translate-x-1/2 bg-gray-900 text-white text-xs font-bold px-2 py-1 rounded opacity-0 group-hover:opacity-100 transition-opacity pointer-events-none z-10 whitespace-nowrap">
                            P: {d.present} | A: {d.absent}
                          </div>
                          <div className="flex-1 bg-emerald-400 hover:bg-emerald-500 rounded-t-sm transition-all" style={{ height: `${maxTrend > 0 ? (d.present / maxTrend) * 100 : 0}%`, minHeight: d.present > 0 ? "4%" : "0%" }} />
                          <div className="flex-1 bg-red-400 hover:bg-red-500 rounded-t-sm transition-all" style={{ height: `${maxTrend > 0 ? (d.absent / maxTrend) * 100 : 0}%`, minHeight: d.absent > 0 ? "4%" : "0%" }} />
                        </div>
                        <span className="text-[10px] font-bold text-gray-500 uppercase tracking-wider">{d.label}</span>
                      </div>
                    );
                  })}
                </div>
                <div className="flex items-center justify-center gap-6 mt-6 pt-4 border-t border-gray-100">
                  <span className="flex items-center gap-2 text-xs font-bold text-gray-600"><span className="w-3 h-3 rounded-md bg-emerald-400" /> Present</span>
                  <span className="flex items-center gap-2 text-xs font-bold text-gray-600"><span className="w-3 h-3 rounded-md bg-red-400" /> Absent</span>
                </div>
              </>
            )}
          </div>

          <div className="bg-white rounded-2xl border border-slate-200 p-6 shadow-sm">
            <div className="flex items-center justify-between mb-8">
              <h2 className="text-lg font-bold text-gray-900">Shift Efficiency Comparison</h2>
              <Clock className="w-5 h-5 text-gray-400" />
            </div>
            {loading ? (
              <div className="flex justify-center items-center min-h-[220px]"><Loader2 className="w-8 h-8 animate-spin text-blue-400" /></div>
            ) : shiftEfficiency.length === 0 ? (
              <div className="flex flex-col items-center justify-center min-h-[220px] text-gray-400">
                <Clock className="w-10 h-10 mb-2 opacity-50" />
                <span className="text-sm font-bold">No shift data available</span>
              </div>
            ) : (
              <div className="space-y-6">
                {shiftEfficiency.map((s) => {
                  const effColor = s.efficiency >= 80 ? "text-emerald-600" : s.efficiency >= 60 ? "text-amber-600" : "text-red-600";
                  const barColor = s.efficiency >= 80 ? "bg-emerald-500" : s.efficiency >= 60 ? "bg-amber-500" : "bg-red-500";
                  return (
                    <div key={s.shift}>
                      <div className="flex justify-between items-center mb-2">
                        <span className="text-sm font-bold text-gray-700 uppercase tracking-wide">{s.shift}</span>
                        <span className={`text-sm font-extrabold ${effColor}`}>{s.efficiency}%</span>
                      </div>
                      <div className="h-3 bg-gray-100 rounded-full overflow-hidden">
                        <div className={`${barColor} h-full rounded-full transition-all duration-1000 ease-out`} style={{ width: `${s.efficiency}%` }} />
                      </div>
                      <div className="mt-1.5 text-xs font-bold text-gray-400 text-right">{s.present} / {s.totalEmployees} Present</div>
                    </div>
                  );
                })}
              </div>
            )}
          </div>
        </div>

        {/* Charts Row 2 */}
        <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
          <div className="bg-white rounded-2xl border border-slate-200 p-6 shadow-sm">
            <div className="flex items-center justify-between mb-6">
              <h2 className="text-lg font-bold text-gray-900">Department Overview</h2>
              <Building2 className="w-5 h-5 text-gray-400" />
            </div>
            {loading ? (
              <div className="flex justify-center items-center min-h-[220px]"><Loader2 className="w-8 h-8 animate-spin text-blue-400" /></div>
            ) : departmentStats.length === 0 ? (
              <div className="flex flex-col items-center justify-center min-h-[220px] text-gray-400">
                <Users className="w-10 h-10 mb-2 opacity-50" />
                <span className="text-sm font-bold">No department data</span>
              </div>
            ) : (
              <div className="grid grid-cols-1 gap-4">
                {departmentStats.map((d, i) => {
                  const rateColor = d.attendanceRate >= 80 ? "text-emerald-600" : d.attendanceRate >= 60 ? "text-amber-600" : "text-red-600";
                  const barColor = d.attendanceRate >= 80 ? "bg-emerald-500" : d.attendanceRate >= 60 ? "bg-amber-500" : "bg-red-500";
                  return (
                    <div key={d.department + i} className="p-4 bg-gray-50 border border-gray-100 rounded-xl hover:shadow-md transition-shadow">
                      <div className="flex items-center justify-between mb-3">
                        <span className="text-sm font-bold text-gray-900">{d.department}</span>
                        <span className={`text-lg font-extrabold ${rateColor}`}>{d.attendanceRate}%</span>
                      </div>
                      <div className="bg-gray-200 rounded-full h-2.5 overflow-hidden">
                        <div className={`${barColor} h-full rounded-full transition-all duration-700`} style={{ width: `${d.attendanceRate}%` }} />
                      </div>
                      <div className="flex items-center justify-between mt-3 text-xs font-bold">
                        <span className="text-emerald-600 bg-emerald-50 px-2 py-1 rounded">Present: {d.present}</span>
                        <span className="text-red-600 bg-red-50 px-2 py-1 rounded">Absent: {d.absent}</span>
                        <span className="text-amber-600 bg-amber-50 px-2 py-1 rounded">Late: {d.late}</span>
                      </div>
                    </div>
                  );
                })}
              </div>
            )}
          </div>

          <div className="bg-white rounded-2xl border border-slate-200 p-6 shadow-sm flex flex-col">
            <div className="flex items-center justify-between mb-6">
              <h2 className="text-lg font-bold text-gray-900">Overtime Trajectory</h2>
              <Sun className="w-5 h-5 text-gray-400" />
            </div>
            {loading ? (
              <div className="flex-1 flex justify-center items-center min-h-[220px]"><Loader2 className="w-8 h-8 animate-spin text-blue-400" /></div>
            ) : noOvertime ? (
              <div className="flex-1 flex flex-col items-center justify-center min-h-[220px] text-gray-400">
                <Sun className="w-10 h-10 mb-2 opacity-50" />
                <span className="text-sm font-bold">No overtime recorded in this period</span>
              </div>
            ) : (
              <div className={`flex items-end h-56 mt-auto ${overtimeAnalytics.length > 12 ? "gap-0.5" : "gap-2"}`}>
                {overtimeAnalytics.map((d, i) => {
                  const pct = maxOvertime > 0 ? (d.hours / maxOvertime) * 100 : 0;
                  // daily bars: a label every 5th day (and the last) so 30 labels do not collide
                  const showLabel = !d.daily || i % 5 === 0 || i === overtimeAnalytics.length - 1;
                  return (
                    <div key={d.month} className="flex-1 h-full min-w-0 flex flex-col items-center justify-end gap-2 group" title={`${d.month}: ${d.hours} h overtime`}>
                      <span className="text-[10px] font-extrabold text-amber-600 opacity-0 group-hover:opacity-100 transition-opacity">{d.hours}h</span>
                      <div className="w-full flex-1 min-h-0 flex items-end" data-testid="overtime-bar">
                        <div className={`w-full rounded-t-md bg-gradient-to-t from-amber-500 to-amber-400 transition-all duration-500 ${d.hours > 0 ? "" : "opacity-30"}`}
                          style={{ height: d.hours > 0 ? `${Math.max(pct, 4)}%` : "2px" }} />
                      </div>
                      <span className={`text-[10px] font-bold text-gray-400 uppercase tracking-wide whitespace-nowrap ${showLabel ? "" : "invisible"}`}>{d.month}</span>
                    </div>
                  );
                })}
              </div>
            )}
          </div>
        </div>

        {/* Detailed Table */}
        <div className="bg-white rounded-2xl border border-slate-200 shadow-sm overflow-hidden">
          <div className="p-5 border-b border-gray-100 bg-gray-50/50">
            <h2 className="text-lg font-bold text-gray-900">Detailed Department Summary</h2>
          </div>
          {loading ? (
            <div className="flex justify-center items-center py-16"><Loader2 className="w-8 h-8 animate-spin text-blue-400" /></div>
          ) : departmentStats.length === 0 ? (
            <div className="flex flex-col items-center justify-center py-16 text-gray-400">
              <Building2 className="w-10 h-10 mb-2 opacity-30" />
              <span className="text-sm font-bold">No data available</span>
            </div>
          ) : (
            <div className="overflow-x-auto">
              <table className="min-w-full divide-y divide-gray-200">
                <thead className="bg-gray-50/80">
                  <tr>
                    <th className="px-5 py-4 text-left text-xs font-bold text-gray-500 uppercase tracking-wider">Department</th>
                    <th className="px-5 py-4 text-left text-xs font-bold text-gray-500 uppercase tracking-wider">Headcount</th>
                    <th className="px-5 py-4 text-left text-xs font-bold text-gray-500 uppercase tracking-wider">Present</th>
                    <th className="px-5 py-4 text-left text-xs font-bold text-gray-500 uppercase tracking-wider">Absent</th>
                    <th className="px-5 py-4 text-left text-xs font-bold text-gray-500 uppercase tracking-wider">Late</th>
                    <th className="px-5 py-4 text-right text-xs font-bold text-gray-500 uppercase tracking-wider">Attendance Rate</th>
                  </tr>
                </thead>
                <tbody className="bg-white divide-y divide-gray-100">
                  {departmentStats.map((d, i) => {
                    const rateColor = d.attendanceRate >= 80 ? "text-emerald-600 bg-emerald-50" : d.attendanceRate >= 60 ? "text-amber-600 bg-amber-50" : "text-red-600 bg-red-50";
                    return (
                      <tr key={d.department + i} className="hover:bg-gray-50 transition-colors">
                        <td className="px-5 py-3.5 text-sm font-bold text-gray-900">{d.department}</td>
                        <td className="px-5 py-3.5 text-sm font-bold text-gray-600">{d.total || 0}</td>
                        <td className="px-5 py-3.5 text-sm font-bold text-emerald-600">{d.present}</td>
                        <td className="px-5 py-3.5 text-sm font-bold text-red-600">{d.absent}</td>
                        <td className="px-5 py-3.5 text-sm font-bold text-amber-600">{d.late}</td>
                        <td className="px-5 py-3.5 text-right">
                          <span className={`inline-flex items-center px-2.5 py-1 rounded-md text-sm font-extrabold ${rateColor}`}>
                            {d.attendanceRate}%
                          </span>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
        </div>
      </div>
    </HRPage>
  );
}
