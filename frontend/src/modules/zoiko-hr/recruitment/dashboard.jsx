import { canChangeRecruitment } from "../../../utils/recruitmentAccess";
import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import {
  AlertCircle, Briefcase, Calendar, CheckCircle2, ChevronRight, Clock, FileText, Filter, Globe, Plus, RefreshCw,
  UserPlus, Users, Video, ArrowUpRight, TrendingUp, Sparkles
} from "lucide-react";
import {
  Avatar, Card, EmptyState, KpiCard, KpiGrid, PersonCell, PrimaryButton, RecruitmentLayout, SecondaryButton, TONES,
  relativeTime, shortDate, useInsights
} from "./ui";

const STAGE_LOOK = {
  sourced: { icon: Users, tone: "blue", bar: "bg-blue-500", tile: "bg-blue-50 text-blue-600", accent: "#3B82F6" },
  applied: { icon: FileText, tone: "blue", bar: "bg-sky-500", tile: "bg-sky-50 text-sky-600", accent: "#0284C7" },
  screening: { icon: Filter, tone: "violet", bar: "bg-violet-500", tile: "bg-violet-50 text-violet-600", accent: "#8B5CF6" },
  interview: { icon: Calendar, tone: "pink", bar: "bg-pink-500", tile: "bg-pink-50 text-pink-600", accent: "#EC4899" },
  offer: { icon: FileText, tone: "amber", bar: "bg-amber-500", tile: "bg-amber-50 text-amber-600", accent: "#F59E0B" },
  hired: { icon: CheckCircle2, tone: "green", bar: "bg-emerald-500", tile: "bg-emerald-50 text-emerald-600", accent: "#10B981" },
};

const ACTIVITY_LOOK = {
  offer_accepted: { icon: CheckCircle2, tile: "bg-emerald-50 text-emerald-600 border border-emerald-200" },
  candidate_added: { icon: UserPlus, tile: "bg-blue-50 text-blue-600 border border-blue-200" },
  interview_scheduled: { icon: Calendar, tile: "bg-violet-50 text-violet-600 border border-violet-200" },
  requisition_created: { icon: Briefcase, tile: "bg-amber-50 text-amber-600 border border-amber-200" },
  moved_to_offer: { icon: CheckCircle2, tile: "bg-teal-50 text-teal-600 border border-teal-200" },
};

const SOURCE_TONES = ["bg-blue-500", "bg-indigo-500", "bg-emerald-500", "bg-sky-500", "bg-violet-500", "bg-slate-500"];

/** HR Admin BUG-17: each stage opens the Candidates list at that stage (Sourced = everyone). */
export const stageLink = (key) => (key === "sourced" ? "/zoiko-hr/recruitment/candidates" : `/zoiko-hr/recruitment/candidates?status=${key}`);

function Pipeline({ stages, onOpen }) {
  const total = stages[0]?.count || 0;
  if (!total) return <EmptyState icon={Users} title="No candidates yet">Candidates you add or who apply appear here by stage.</EmptyState>;
  return (
    <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 2xl:grid-cols-6">
      {stages.map((s, i) => {
        const look = STAGE_LOOK[s.key] || STAGE_LOOK.sourced;
        const Icon = look.icon;
        const stepNum = String(i + 1).padStart(2, "0");
        return (
          <div key={s.key} className="relative flex min-w-0 items-center gap-1.5">
            <button type="button" onClick={() => onOpen(s.key)} title={`Show ${s.key === "sourced" ? "all candidates" : `candidates at ${s.label}`}`}
              aria-label={`${s.label}: ${s.count} candidate${s.count === 1 ? "" : "s"}. Show them`}
              className="group relative flex-1 cursor-pointer overflow-hidden rounded-2xl border border-slate-100 bg-slate-50/80 p-3.5 text-left transition-all duration-200 hover:border-blue-200 hover:bg-white hover:shadow-sm focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-400">
              <div className="absolute inset-x-0 top-0 h-1 rounded-t-2xl transition-all group-hover:h-1.5" style={{ background: look.accent }} />
              <div className="flex items-center justify-between mb-2 mt-0.5">
                <span className={`grid h-8 w-8 place-items-center rounded-xl font-bold text-xs ${look.tile}`}>
                  <Icon className="h-4 w-4" />
                </span>
                <span className="text-[10px] font-bold text-slate-400 uppercase tracking-widest">{stepNum}</span>
              </div>
              <p className="text-xs font-semibold text-slate-600 truncate" title={s.label}>{s.label}</p>
              <div className="mt-1 flex items-baseline justify-between">
                <p className="font-['Sora',system-ui,sans-serif] text-2xl font-bold tracking-tight text-slate-900 leading-none">
                  {s.count}
                </p>
                <span className="text-[11px] font-bold text-slate-500 bg-white px-1.5 py-0.5 rounded-md border border-slate-100">
                  {s.pct}%
                </span>
              </div>
              <div className="mt-3 h-1.5 w-full rounded-full bg-white overflow-hidden border border-slate-100">
                <div className={`h-full rounded-full ${look.bar} transition-all duration-500`} style={{ width: `${Math.max(s.pct, 3)}%` }} />
              </div>
            </button>
            {i < stages.length - 1 && (
              <ChevronRight className="hidden h-4 w-4 shrink-0 text-slate-300 2xl:block" aria-hidden="true" />
            )}
          </div>
        );
      })}
    </div>
  );
}

/** BUG-6: one thin stacked bar per department (every active department), with its total and a hover breakdown. */
export const HEALTH_PARTS = [
  { key: "open", label: "Open", hint: "nobody past screening yet", color: "bg-blue-500", dot: "bg-blue-500" },
  { key: "in_progress", label: "In progress", hint: "someone at interview or offer", color: "bg-sky-300", dot: "bg-sky-300" },
  { key: "pending", label: "Pending approval", hint: "waiting for an admin", color: "bg-amber-400", dot: "bg-amber-400" },
  { key: "on_hold", label: "On hold", hint: "paused", color: "bg-slate-400", dot: "bg-slate-400" },
  { key: "filled", label: "Filled", hint: "every opening filled", color: "bg-emerald-500", dot: "bg-emerald-500" },
];
const HEALTH_VISIBLE = 8;

function RequisitionHealth({ rows, onOpen }) {
  const [all, setAll] = useState(false);
  const [hover, setHover] = useState(null);                       // department name
  const list = rows.map((r) => ({ ...r, total: r.total ?? HEALTH_PARTS.reduce((n, p) => n + (r[p.key] || 0), 0) }));
  const counted = list.reduce((n, r) => n + r.total, 0);
  if (!list.length || !counted) {
    return (
      <EmptyState icon={Briefcase} title={list.length ? "No active requisitions yet" : "No departments yet"}>
        {list.length ? `${list.length} department${list.length === 1 ? "" : "s"} with nothing to hire for. Open, pending, on-hold and filled requisitions show here by department.`
          : "Add departments, then raise requisitions to see their health here."}
      </EmptyState>
    );
  }
  const max = Math.max(...list.map((r) => r.total), 1);
  const shown = all ? list : list.slice(0, HEALTH_VISIBLE);
  const sums = Object.fromEntries(HEALTH_PARTS.map((p) => [p.key, list.reduce((n, r) => n + (r[p.key] || 0), 0)]));
  return (
    <div data-testid="requisition-health">
      <ul className="mb-4 flex flex-wrap gap-x-4 gap-y-1.5 text-xs text-slate-600" aria-label="Legend">
        {HEALTH_PARTS.map((p) => (
          <li key={p.key} className="inline-flex items-center gap-1.5" title={p.hint}>
            <span aria-hidden="true" className={`h-2 w-2 rounded-full ${p.dot}`} />{p.label}
            <span className="font-semibold text-slate-800">{sums[p.key]}</span>
          </li>
        ))}
      </ul>
      <ul className="space-y-2.5">
        {shown.map((r) => {
          const summary = HEALTH_PARTS.filter((p) => r[p.key]).map((p) => `${r[p.key]} ${p.label.toLowerCase()}`).join(", ") || "no requisitions";
          return (
            <li key={r.department} className="relative">
              <button type="button" onClick={() => onOpen?.(r.department)} onMouseEnter={() => setHover(r.department)} onMouseLeave={() => setHover(null)}
                onFocus={() => setHover(r.department)} onBlur={() => setHover(null)}
                aria-label={`${r.department}: ${r.total} requisition${r.total === 1 ? "" : "s"} — ${summary}. Show them`}
                className="grid w-full grid-cols-[minmax(0,9rem)_1fr_2.5rem] items-center gap-3 rounded-lg px-1 py-1 text-left hover:bg-slate-50 focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-300">
                <span className="truncate text-sm text-slate-700" title={r.department}>{r.department}</span>
                <span className="flex h-2.5 overflow-hidden rounded-full bg-slate-100" aria-hidden="true">
                  {HEALTH_PARTS.map((p) => (r[p.key] ? (
                    <span key={p.key} data-part={p.key} className={`${p.color} h-full first:rounded-l-full last:rounded-r-full`}
                      style={{ width: `${(r[p.key] / max) * 100}%` }} />
                  ) : null))}
                </span>
                <span className={`text-right text-sm font-semibold tabular-nums ${r.total ? "text-slate-900" : "text-slate-400"}`}>{r.total}</span>
              </button>
              {hover === r.department && (
                <div role="tooltip" className="pointer-events-none absolute left-[10rem] top-full z-20 mt-1 min-w-[12rem] rounded-xl border border-slate-200 bg-white px-3 py-2 text-xs shadow-lg">
                  <p className="mb-1 font-semibold text-slate-900">{r.department}</p>
                  {r.total ? HEALTH_PARTS.filter((p) => r[p.key]).map((p) => (
                    <p key={p.key} className="flex items-center gap-1.5 text-slate-600">
                      <span className={`h-2 w-2 rounded-full ${p.dot}`} />{p.label}<span className="ml-auto pl-3 font-semibold text-slate-800">{r[p.key]}</span>
                    </p>
                  )) : <p className="text-slate-500">No requisitions yet</p>}
                </div>
              )}
            </li>
          );
        })}
      </ul>
      {list.length > HEALTH_VISIBLE && (
        <button type="button" onClick={() => setAll((v) => !v)} className="mt-3 text-xs font-semibold text-blue-600 hover:text-blue-700">
          {all ? "Show fewer" : `Show all ${list.length} departments`}
        </button>
      )}
    </div>
  );
}

function timeLabel(iv) {
  const today = new Date().toISOString().slice(0, 10);
  const tomorrow = new Date(Date.now() + 86400000).toISOString().slice(0, 10);
  const day = String(iv.date || "").slice(0, 10);
  const name = day === today ? "Today" : day === tomorrow ? "Tomorrow" : shortDate(iv.date);
  return { day: name, time: iv.start_time || "" };
}

function UpcomingInterviews({ rows, onViewAll }) {
  return (
    <Card
      title="Upcoming Interviews"
      action={<button type="button" onClick={onViewAll} className="inline-flex items-center gap-1 text-xs font-semibold text-blue-600 hover:text-blue-700 cursor-pointer">View All <ChevronRight className="w-3.5 h-3.5" /></button>}
      bodyClass="p-0"
    >
      {!rows.length ? <div className="p-6"><EmptyState icon={Calendar} title="No interviews scheduled" /></div> : (
        <div className="overflow-x-auto">
          <table className="min-w-full text-sm">
            <thead className="bg-slate-50/70 border-b border-slate-100 text-left text-[11px] font-bold uppercase tracking-wider text-slate-500">
              <tr>
                <th className="px-5 py-3">Candidate</th>
                <th className="px-3 py-3">Role</th>
                <th className="px-3 py-3">Interviewer</th>
                <th className="px-3 py-3">Date &amp; Time</th>
                <th className="px-5 py-3">Action</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {rows.map((iv) => {
                const t = timeLabel(iv);
                const isToday = t.day === "Today";
                return (
                  <tr key={iv.id} className="hover:bg-blue-50/30 transition-colors">
                    <td className="px-5 py-3"><PersonCell name={iv.candidate_name} /></td>
                    <td className="px-3 py-3 font-medium text-slate-700">{iv.position || "—"}</td>
                    <td className="px-3 py-3">
                      {iv.interviewer ? (
                        <span className="flex items-center gap-2 text-slate-700 text-xs font-medium">
                          <Avatar name={iv.interviewer} size="xs" />{iv.interviewer}
                        </span>
                      ) : "—"}
                    </td>
                    <td className="px-3 py-3 whitespace-nowrap">
                      <span className={`inline-block px-2 py-0.5 rounded-md text-xs font-semibold ${isToday ? "bg-amber-50 text-amber-700 border border-amber-200" : "text-slate-800"}`}>
                        {t.day}
                      </span>
                      <p className="text-xs text-slate-500 mt-0.5">{t.time}</p>
                    </td>
                    <td className="px-5 py-3 whitespace-nowrap">
                      {iv.meeting_link ? (
                        <a
                          href={iv.meeting_link}
                          target="_blank"
                          rel="noreferrer noopener"
                          className="inline-flex items-center gap-1.5 rounded-lg bg-blue-600 px-3 py-1.5 text-xs font-semibold text-white shadow-xs hover:bg-blue-700 transition-colors"
                        >
                          <Video className="h-3.5 w-3.5" />Join Call
                        </a>
                      ) : (
                        <span className="text-xs text-slate-400">In person</span>
                      )}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
    </Card>
  );
}

function RecentActivity({ rows }) {
  return (
    <Card title="Recent Activity" bodyClass="p-5">
      {!rows.length ? <EmptyState icon={Clock} title="No recent activity" /> : (
        <ul className="space-y-4">
          {rows.map((a, i) => {
            const look = ACTIVITY_LOOK[a.type] || ACTIVITY_LOOK.candidate_added;
            const Icon = look.icon;
            return (
              <li key={`${a.type}-${i}`} className="flex items-start gap-3">
                <span className={`grid h-8 w-8 shrink-0 place-items-center rounded-xl shadow-xs mt-0.5 ${look.tile}`}>
                  <Icon className="h-4 w-4" />
                </span>
                <div className="min-w-0 flex-1">
                  <p className="text-sm font-semibold text-slate-900 leading-snug">{a.title}</p>
                  <p className="truncate text-xs text-slate-500 mt-0.5">{a.detail}</p>
                </div>
                <span className="shrink-0 text-[11px] font-medium text-slate-400 whitespace-nowrap">{relativeTime(a.at)}</span>
              </li>
            );
          })}
        </ul>
      )}
    </Card>
  );
}

function TopSources({ rows }) {
  return (
    <Card title="Top Candidate Sources" bodyClass="p-5">
      {!rows.length ? <EmptyState icon={Globe} title="No candidates yet" /> : (
        <ul className="space-y-3.5">
          {rows.map((s, i) => (
            <li key={s.source} className="flex items-center gap-3">
              <span className={`grid h-7 w-7 shrink-0 place-items-center rounded-lg text-[11px] font-bold text-white shadow-xs ${SOURCE_TONES[i % SOURCE_TONES.length]}`} aria-hidden="true">
                {s.source.slice(0, 2).toUpperCase()}
              </span>
              <span className="min-w-0 flex-1 truncate text-xs font-semibold text-slate-800">{s.source}</span>
              <span className="text-xs font-bold text-slate-900">{s.count}</span>
              <span className="w-10 text-right text-xs font-medium text-slate-500">{s.pct}%</span>
              <span className="hidden h-2 w-20 rounded-full bg-slate-100 sm:block overflow-hidden">
                <span className={`block h-full rounded-full ${SOURCE_TONES[i % SOURCE_TONES.length]}`} style={{ width: `${s.pct}%` }} />
              </span>
            </li>
          ))}
        </ul>
      )}
    </Card>
  );
}

const SpinningRefresh = ({ className = "", ...props }) => <RefreshCw {...props} className={`${className} animate-spin`} aria-hidden="true" />;

/** Where each dashboard card leads (BUG-61); the target pages read ?status= to start filtered. */
export const KPI_LINKS = {
  open_requisitions: "/zoiko-hr/recruitment/job-requisitions?status=open",
  active_candidates: "/zoiko-hr/recruitment/candidates?status=active",
  interviews_this_week: "/zoiko-hr/recruitment/interviews",
  offers_in_progress: "/zoiko-hr/recruitment/offers?status=in_progress",
  time_to_hire: "/zoiko-hr/recruitment/candidates?status=hired",
  offer_acceptance_rate: "/zoiko-hr/recruitment/offers-issued",
};

export default function RecruitmentDashboard() {
  const navigate = useNavigate();
  const { data, loading, error, reload } = useInsights("dashboard");
  const k = data?.kpis || {};
  // BUG-5: Refresh asks the server again for the cards and the pipeline, spins while it runs, then says how it went
  const [refreshing, setRefreshing] = useState(false);
  const [result, setResult] = useState(null);                 // { ok, text, id }
  const refresh = async () => {
    if (refreshing) return;
    setRefreshing(true);
    setResult(null);
    const fresh = await reload();
    setRefreshing(false);
    const at = new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
    setResult(fresh ? { ok: true, text: `Dashboard refreshed at ${at}.`, id: Date.now() }
      : { ok: false, text: "The dashboard could not be refreshed. Check your connection and try again.", id: Date.now() });
  };
  useEffect(() => {
    if (!result) return undefined;
    const t = setTimeout(() => setResult(null), result.ok ? 4000 : 8000);
    return () => clearTimeout(t);
  }, [result]);

  return (
    <RecruitmentLayout
      title="Recruitment Dashboard"
      subtitle="Hiring pipeline, open requisitions, and recruitment telemetry"
      actions={<>
        <SecondaryButton icon={refreshing ? SpinningRefresh : RefreshCw} onClick={refresh} disabled={refreshing} aria-busy={refreshing}
          aria-label={refreshing ? "Refreshing" : "Refresh"}>{refreshing ? "Refreshing…" : "Refresh"}</SecondaryButton>
        {canChangeRecruitment() && <PrimaryButton icon={Plus} onClick={() => navigate("/zoiko-hr/recruitment/job-requisitions")}>New Requisition</PrimaryButton>}
      </>}
    >
      {result && (
        // HR Admin BUG-16: shown in the page above the cards (never over the header), and it closes itself
        <div role={result.ok ? "status" : "alert"} data-testid="dashboard-refresh-result"
          className={`mb-4 flex items-start gap-2 rounded-xl border px-4 py-3 text-sm ${result.ok
            ? "border-emerald-200 bg-emerald-50 text-emerald-800" : "border-rose-200 bg-rose-50 text-rose-700"}`}>
          {result.ok ? <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0" /> : <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />}
          <span className="flex-1">{result.text}</span>
          <button type="button" onClick={() => setResult(null)} aria-label="Dismiss message" className="-m-1 p-1 opacity-70 hover:opacity-100">×</button>
        </div>
      )}
      {error ? (
        <div className="rounded-2xl border border-rose-200 bg-rose-50 p-6 text-center">
          <p className="inline-flex items-center gap-2 text-sm text-rose-700"><AlertCircle className="h-5 w-5" />{error}</p>
          <div className="mt-3"><PrimaryButton onClick={refresh} disabled={refreshing}>{refreshing ? "Trying…" : "Try Again"}</PrimaryButton></div>
        </div>
      ) : (
        <div className="space-y-6">
          <KpiGrid cols={6}>
            {/* BUG-61: each card opens the tab behind its number */}
            <KpiCard label="Open Requisitions" icon={Briefcase} tone="blue" kpi={k.open_requisitions} loading={loading}
              onClick={() => navigate(KPI_LINKS.open_requisitions)} title="Show open requisitions" />
            <KpiCard label="Active Candidates" icon={Users} tone="green" kpi={k.active_candidates} loading={loading}
              onClick={() => navigate(KPI_LINKS.active_candidates)} title="Show candidates not yet hired or rejected" />
            <KpiCard label="Interviews This Week" icon={Calendar} tone="violet" kpi={k.interviews_this_week} loading={loading}
              onClick={() => navigate(KPI_LINKS.interviews_this_week)} title="Show upcoming interviews" />
            <KpiCard label="Offers In Progress" icon={FileText} tone="amber" kpi={k.offers_in_progress} loading={loading}
              onClick={() => navigate(KPI_LINKS.offers_in_progress)} title="Show offers not yet accepted or declined" />
            <KpiCard label="Time to Hire" icon={Clock} tone="pink" kpi={k.time_to_hire} loading={loading} format={(v) => `${v} days`}
              onClick={() => navigate(KPI_LINKS.time_to_hire)} title="Show hired candidates" />
            <KpiCard label="Offer Acceptance Rate" icon={CheckCircle2} tone="teal" kpi={k.offer_acceptance_rate} loading={loading} format={(v) => `${Math.round(v)}%`}
              onClick={() => navigate(KPI_LINKS.offer_acceptance_rate)} title="Show issued offers and their responses" />
          </KpiGrid>

          <Card
            title="Hiring Pipeline"
            action={<span className="text-xs font-medium text-slate-500">Live candidate stages · click a stage to see its candidates</span>}
          >
            {loading ? <div className="h-40 animate-pulse rounded-xl bg-slate-100" /> : <Pipeline stages={data?.pipeline || []} onOpen={(key) => navigate(stageLink(key))} />}
          </Card>

          <Card
            title="Requisition Health"
            action={<button type="button" onClick={() => navigate("/zoiko-hr/recruitment/job-requisitions")} className="inline-flex items-center gap-1 text-xs font-semibold text-blue-600 hover:text-blue-700 cursor-pointer">View All <ChevronRight className="w-3.5 h-3.5" /></button>}
          >
            {loading && !data ? <div className="h-40 animate-pulse rounded-xl bg-slate-100" /> : <RequisitionHealth rows={data?.requisition_health || []}
              onOpen={(dept) => navigate(`/zoiko-hr/recruitment/job-requisitions?department=${encodeURIComponent(dept)}`)} />}
          </Card>

          <div className="grid grid-cols-1 gap-6 xl:grid-cols-3">
            <UpcomingInterviews rows={data?.upcoming_interviews || []} onViewAll={() => navigate("/zoiko-hr/recruitment/interviews")} />
            <RecentActivity rows={data?.recent_activity || []} />
            <TopSources rows={data?.top_sources || []} />
          </div>
        </div>
      )}
    </RecruitmentLayout>
  );
}
