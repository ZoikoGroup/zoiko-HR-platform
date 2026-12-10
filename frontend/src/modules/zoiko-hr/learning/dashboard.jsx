import { useState, useEffect } from "react";
import { useInRouterContext, useNavigate } from "react-router-dom";
import { learningLink } from "../../../utils/learningAccess";
import { BarChart, Bar, XAxis, YAxis, Tooltip, ResponsiveContainer, CartesianGrid } from "recharts";
import {
  Award, BarChart3, BookOpen, BookOpenCheck, CalendarClock, CheckCircle2, ClipboardCheck, FolderTree, Hourglass, Loader2,
  PlayCircle, Target, Users,
} from "lucide-react";
import HRPage from "../../../components/HRPage";
import { getLearningDashboard } from "../../../service/hrService";
import { EmptyState, Notice, SectionCard, StatTile, initialsOf } from "../../../components/ui/moduleKit";

// Each tile counts exactly what its label says (audit L13): "Awaiting Review" is the quiz attempts whose essay answers
// wait for a mark; quizzes opened but not yet submitted are counted apart.
// BUG-58: `to` is the tab (and filter) each card opens
export const KPI_CONFIG = [
  { key: "total_courses", label: "Total Courses", color: "text-blue-600", tone: "blue", icon: BookOpen, to: ["courses"] },
  { key: "active_courses", label: "Active Courses", color: "text-blue-600", tone: "blue", icon: BookOpenCheck, to: ["courses", { status: "active" }] },
  { key: "total_enrollments", label: "Total Enrollments", color: "text-yellow-600", tone: "violet", icon: Users, to: ["enrollments"] },
  { key: "completed_enrollments", label: "Completed", color: "text-green-600", tone: "green", icon: CheckCircle2, to: ["enrollments", { status: "completed" }] },
  { key: "completion_rate", label: "Completion Rate", color: "text-teal-600", suffix: "%", tone: "green", icon: Target, to: ["enrollments"] },
  { key: "total_certifications", label: "Certifications", color: "text-blue-600", tone: "amber", icon: Award, to: ["certifications"] },
  { key: "awaiting_review", fallback: "pending_assessments", label: "Awaiting Review", color: "text-orange-600", tone: "red", icon: Hourglass, to: ["assessments", { view: "review" }] },
  { key: "in_progress_attempts", label: "Quizzes In Progress", color: "text-indigo-600", tone: "violet", icon: PlayCircle, to: ["assessments", { view: "attempts" }] },
  { key: "upcoming_events", label: "Upcoming Events", color: "text-pink-600", tone: "blue", icon: CalendarClock, to: ["training-programs", { status: "planned" }] },   // BUG-20: programs not started yet
];

/** "2026-03" as "Mar 2026". */
export function monthLabel(ym) {
  const m = /^(\d{4})-(\d{2})$/.exec(String(ym || ""));
  if (!m) return String(ym || "");
  return new Date(Number(m[1]), Number(m[2]) - 1, 1).toLocaleString("en-US", { month: "short", year: "numeric" });
}

const STATUS_TONE = {
  completed: "bg-emerald-50 text-emerald-700 ring-emerald-200 dark:bg-emerald-900/30 dark:text-emerald-300 dark:ring-emerald-800",
  in_progress: "bg-blue-50 text-blue-700 ring-blue-200 dark:bg-blue-900/30 dark:text-blue-300 dark:ring-blue-800",
  enrolled: "bg-violet-50 text-violet-700 ring-violet-200 dark:bg-violet-900/30 dark:text-violet-300 dark:ring-violet-800",
  dropped: "bg-slate-100 text-slate-600 ring-slate-200 dark:bg-slate-700/40 dark:text-slate-300 dark:ring-slate-600",
};
const BAR_COLOURS = ["from-blue-500 to-indigo-500", "from-violet-500 to-fuchsia-500", "from-emerald-500 to-teal-500",
  "from-amber-500 to-orange-500", "from-sky-500 to-cyan-500", "from-rose-500 to-pink-500"];

/** The completion rate as a ring, with the completed and total enrollments beside it. */
function CompletionRing({ rate, completed, total }) {
  const pct = Math.max(0, Math.min(100, Number(rate) || 0));
  const r = 46;
  const c = 2 * Math.PI * r;
  return (
    <div className="flex items-center gap-5">
      <svg viewBox="0 0 120 120" className="h-28 w-28 shrink-0 -rotate-90" role="img" aria-label={`Completion rate ${pct}%`}>
        <circle cx="60" cy="60" r={r} fill="none" strokeWidth="12" className="stroke-white/15" />
        <circle cx="60" cy="60" r={r} fill="none" strokeWidth="12" strokeLinecap="round" stroke="url(#learning-ring)"
          strokeDasharray={`${(pct / 100) * c} ${c}`} />
        <defs>
          <linearGradient id="learning-ring" x1="0" y1="0" x2="1" y2="1">
            <stop offset="0%" stopColor="#34d399" /><stop offset="100%" stopColor="#60a5fa" />
          </linearGradient>
        </defs>
      </svg>
      <div>
        <p className="font-['Sora',system-ui,sans-serif] text-4xl font-bold">{pct}%</p>
        <p className="text-sm text-slate-300">of enrollments completed</p>
        <p className="mt-2 text-xs text-slate-400">{completed ?? 0} completed out of {total ?? 0}</p>
      </div>
    </div>
  );
}

/** Where a dashboard card goes (BUG-58), for this portal (/zoiko-hr/learning/… or /hr-admin/learning?tab=…). */
export function kpiHref(kpi, pathname = typeof window !== "undefined" ? window.location.pathname : "") {
  if (!kpi?.to) return null;
  const [tab, params] = kpi.to;
  return learningLink(pathname, tab, params);
}

function RoutedGo({ children }) {
  const navigate = useNavigate();
  return children((href) => navigate(href));
}
function PlainGo({ children }) {
  return children((href) => { window.location.assign(href); });
}
/** go(href): the router's navigate inside the app, a plain page change elsewhere (tests, embeds). */
function WithGo({ children }) {
  return useInRouterContext() ? <RoutedGo>{children}</RoutedGo> : <PlainGo>{children}</PlainGo>;
}

export default function LearningDashboard(props) {
  return <WithGo>{(go) => <LearningDashboardView {...props} go={go} />}</WithGo>;
}

function LearningDashboardView({ isTab, go }) {
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);

  const fetchDashboard = async () => {
    setLoading(true);
    setError(null);
    try {
      setData(await getLearningDashboard());
    } catch (err) {
      setError(err.message || "Failed to load dashboard");
      setData(null);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => { fetchDashboard(); }, []);

  if (loading && !data) {
    const loadingEl = (
      <div className="flex items-center justify-center py-20">
        <Loader2 className="h-7 w-7 animate-spin text-blue-500" />
        <span className="ml-3 text-gray-500 dark:text-[#94a3b8]">Loading dashboard...</span>
      </div>
    );
    if (isTab) return loadingEl;
    return <HRPage title="Learning Dashboard" subtitle="Overview of learning and development KPIs.">{loadingEl}</HRPage>;
  }

  const trend = (data?.enrollment_trend || []).slice(-12).map((t) => ({ month: monthLabel(t.month), count: t.count || 0 }));
  const categories = [...(data?.category_distribution || [])].sort((a, b) => (b.count || 0) - (a.count || 0));
  const maxCategory = Math.max(1, ...categories.map((c) => c.count || 0));
  const totalInCategories = categories.reduce((n, c) => n + (c.count || 0), 0);
  const recent = data?.recent_enrollments || [];
  const valueOf = (kpi) => data?.[kpi.key] ?? (kpi.fallback ? data?.[kpi.fallback] : undefined);

  const content = (
    <div className="space-y-6">
      {error && (
        <div role="alert"><Notice tone="red" onClose={() => setError(null)}>{error}</Notice></div>
      )}

      {!data ? (
        <SectionCard>
          <EmptyState icon={BarChart3} title="No dashboard data available.">Add courses and enroll people to see how learning is going.</EmptyState>
        </SectionCard>
      ) : (
        <>
          <div className="grid grid-cols-1 gap-4 xl:grid-cols-3">
            <div className="relative overflow-hidden rounded-2xl bg-gradient-to-br from-[#0E1B38] via-[#142850] to-[#1e3a8a] p-6 text-white shadow-[0_10px_30px_rgba(14,27,56,0.25)]">
              <div aria-hidden="true" className="pointer-events-none absolute -right-10 -top-10 h-40 w-40 rounded-full bg-emerald-400/20 blur-2xl" />
              <p className="relative text-xs font-semibold uppercase tracking-wider text-blue-200">Learning health</p>
              <div className="relative mt-4">
                <CompletionRing rate={data.completion_rate} completed={data.completed_enrollments} total={data.total_enrollments} />
              </div>
              <div className="relative mt-5 grid grid-cols-2 gap-3 text-sm">
                <button type="button" onClick={() => go(kpiHref(KPI_CONFIG[6]))} title="Open the answers waiting for a mark"
                  className="cursor-pointer rounded-xl bg-white/10 px-3 py-2 text-left ring-1 ring-inset ring-white/10 transition hover:bg-white/20 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-300">
                  <p className="text-[11px] uppercase tracking-wide text-slate-300">Needs your mark</p>
                  <p className="font-['Sora',system-ui,sans-serif] text-xl font-bold">{valueOf(KPI_CONFIG[6]) ?? 0}</p>
                </button>
                <button type="button" onClick={() => go(kpiHref(KPI_CONFIG[8]))} title="Open the training programs"
                  className="cursor-pointer rounded-xl bg-white/10 px-3 py-2 text-left ring-1 ring-inset ring-white/10 transition hover:bg-white/20 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-300">
                  <p className="text-[11px] uppercase tracking-wide text-slate-300">Coming up</p>
                  <p className="font-['Sora',system-ui,sans-serif] text-xl font-bold">{data.upcoming_events ?? 0}</p>
                </button>
              </div>
            </div>
            <div className="grid grid-cols-2 gap-3 sm:gap-4 md:grid-cols-3 xl:col-span-2">
              {KPI_CONFIG.map((kpi) => {
                const val = valueOf(kpi);
                const display = kpi.suffix ? `${val ?? 0}${kpi.suffix}` : (val ?? 0);
                return (
                  <div key={kpi.key} data-testid={`kpi-${kpi.key}`}>
                    <StatTile label={kpi.label} value={display} icon={kpi.icon} tone={kpi.tone}
                      onClick={kpi.to ? () => go(kpiHref(kpi)) : undefined} title={kpi.to ? `Open ${kpi.label}` : undefined} />
                  </div>
                );
              })}
            </div>
          </div>

          <div className="grid grid-cols-1 gap-6 lg:grid-cols-5">
            <SectionCard ariaLabel="Enrollment trend" title="Enrollments per Month" subtitle="New enrollments over the last 12 months"
              icon={BarChart3} bodyClass="p-5" className="lg:col-span-3">
              {trend.length === 0 ? (
                <p className="py-8 text-center text-sm text-gray-500 dark:text-[#94a3b8]">No enrollments yet.</p>
              ) : (
                <ResponsiveContainer width="100%" height={240}>
                  <BarChart data={trend} margin={{ top: 5, right: 10, left: -20, bottom: 5 }}>
                    <CartesianGrid strokeDasharray="3 3" stroke="#94a3b833" vertical={false} />
                    <XAxis dataKey="month" tick={{ fontSize: 11 }} tickLine={false} axisLine={false} />
                    <YAxis allowDecimals={false} tick={{ fontSize: 11 }} tickLine={false} axisLine={false} />
                    <Tooltip cursor={{ fill: "#3b82f611" }} />
                    <Bar dataKey="count" name="Enrollments" fill="#6366f1" radius={[6, 6, 0, 0]} maxBarSize={36} />
                  </BarChart>
                </ResponsiveContainer>
              )}
            </SectionCard>

            <SectionCard ariaLabel="Courses by category" title="Courses by Category" subtitle="Where your catalog's courses sit"
              icon={FolderTree} bodyClass="p-5" className="lg:col-span-2">
              {categories.length === 0 ? (
                <p className="py-8 text-center text-sm text-gray-500 dark:text-[#94a3b8]">No categories yet.</p>
              ) : (
                <ul className="space-y-3">
                  {categories.map((c, i) => (
                    <li key={c.category}>
                      <div className="mb-1 flex items-center justify-between gap-2 text-xs">
                        <span className="flex min-w-0 items-center gap-2 font-semibold text-slate-700 dark:text-slate-200">
                          <span className="grid h-5 w-5 shrink-0 place-items-center rounded-md bg-slate-100 text-[10px] font-bold text-slate-500 dark:bg-slate-700 dark:text-slate-300">{i + 1}</span>
                          <span className="truncate">{c.category}</span>
                        </span>
                        <span className="shrink-0 text-slate-500 dark:text-slate-400">
                          <span className="font-bold text-slate-800 dark:text-slate-100">{c.count}</span>
                          {totalInCategories > 0 && <span className="ml-1 text-slate-400">· {Math.round(((c.count || 0) / totalInCategories) * 100)}%</span>}
                        </span>
                      </div>
                      <div className="h-2 overflow-hidden rounded-full bg-slate-100 dark:bg-[#0f172a]">
                        <div className={`h-full rounded-full bg-gradient-to-r ${BAR_COLOURS[i % BAR_COLOURS.length]}`}
                          style={{ width: `${((c.count || 0) / maxCategory) * 100}%` }} />
                      </div>
                    </li>
                  ))}
                </ul>
              )}
            </SectionCard>
          </div>

          <SectionCard ariaLabel="Recent enrollments" title="Recent Enrollments" subtitle="The latest people to join a course"
            icon={ClipboardCheck} bodyClass="px-5 py-2">
            {recent.length === 0 ? (
              <p className="py-6 text-sm text-gray-500 dark:text-[#94a3b8]">No enrollments yet.</p>
            ) : (
              <ul className="divide-y divide-slate-100 text-sm dark:divide-[#334155]">
                {recent.map((e) => {
                  const status = String(e.status || "");
                  return (
                    <li key={e.id} className="flex flex-wrap items-center justify-between gap-3 py-3">
                      <span className="flex min-w-0 items-center gap-3">
                        <span aria-hidden="true" className="grid h-9 w-9 shrink-0 place-items-center rounded-full bg-gradient-to-br from-[#142850] to-[#2b4a8a] text-[11px] font-bold text-white">
                          {initialsOf(e.employee_name || "Someone")}
                        </span>
                        <span className="min-w-0 truncate text-slate-800 dark:text-[#f1f5f9]"><span className="font-semibold">{e.employee_name || "Someone"}</span> · {e.course_name || "a course"}</span>
                      </span>
                      <span className={`rounded-full px-2.5 py-1 text-xs font-semibold capitalize ring-1 ring-inset ${STATUS_TONE[status] || STATUS_TONE.dropped}`}>
                        {status.replace(/_/g, " ")}{e.enrolled_at ? ` · ${String(e.enrolled_at).slice(0, 10)}` : ""}
                      </span>
                    </li>
                  );
                })}
              </ul>
            )}
          </SectionCard>
        </>
      )}
    </div>
  );

  if (isTab) return content;
  return <HRPage title="Learning Dashboard" subtitle="Overview of learning and development KPIs.">{content}</HRPage>;
}
