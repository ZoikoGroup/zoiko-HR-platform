/**
 * Performance → Overview: where the review cycles stand (who still has a step to do) and the performance figures and
 * charts (goals, reviews, appraisals). HR sees the organisation; a manager sees their team.
 */
import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { CalendarClock, ChevronRight, Loader2 } from "lucide-react";
import HRPage from "../../../components/HRPage";
import PerformanceTabs from "./PerformanceTabs.jsx";
import PerformanceAnalytics from "./analytics.jsx";
import { listReviewCycles } from "../../../service/goLiveService";

export const STAGE_META = [
  ["self_review", "Self-assessment", "bg-amber-400"],
  ["manager_review", "Manager assessment", "bg-sky-500"],
  ["calibration", "Calibration", "bg-violet-500"],
  ["finalise", "Ready to finalise", "bg-indigo-500"],
  ["completed", "Completed", "bg-emerald-500"],
];

export function StageBar({ stages, total }) {
  if (!total) return null;
  return (
    <div className="flex h-2 w-full overflow-hidden rounded-full bg-gray-100" aria-hidden="true">
      {STAGE_META.map(([k, , color]) => (stages?.[k] ? <span key={k} className={color} style={{ width: `${(stages[k] * 100) / total}%` }} /> : null))}
    </div>
  );
}

export default function PerformanceOverview() {
  const [cycles, setCycles] = useState(null);
  const [error, setError] = useState("");
  useEffect(() => {
    listReviewCycles().then((r) => setCycles(r?.items || [])).catch((e) => { setCycles([]); setError(e?.message || "Review cycles could not be loaded."); });
  }, []);
  const active = (cycles || []).filter((c) => c.status === "active");
  return (
    <HRPage title="Performance" subtitle="Goals, review cycles, appraisals, probation and improvement plans in one place.">
      <PerformanceTabs />
      <section className="mb-6 rounded-xl border border-gray-100 bg-white p-5 shadow-sm" aria-label="Active review cycles">
        <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
          <h2 className="text-base font-semibold text-gray-900">Active review cycles</h2>
          <Link to="/zoiko-hr/performance/reviews" className="text-sm font-medium text-indigo-600 hover:underline">All cycles</Link>
        </div>
        {error && <p role="alert" className="text-sm text-red-600">{error}</p>}
        {cycles === null ? <p className="flex items-center gap-2 text-sm text-gray-500"><Loader2 size={14} className="animate-spin" />Loading…</p>
          : active.length === 0 ? (
            <p className="text-sm text-gray-500">No review cycle is running. Launch one from <Link to="/zoiko-hr/performance/reviews" className="font-medium text-indigo-600 hover:underline">Reviews &amp; Appraisals</Link>.</p>
          ) : (
            <ul className="space-y-4">
              {active.map((c) => (
                <li key={c.id}>
                  <Link to={`/zoiko-hr/performance/reviews?cycle=${c.id}`} className="group block rounded-lg p-2 hover:bg-gray-50">
                    <div className="mb-1.5 flex flex-wrap items-center gap-x-3 gap-y-1 text-sm">
                      <span className="font-semibold text-gray-900">{c.name}</span>
                      <span className="text-gray-500">{c.completed_pct}% complete · {c.total} people</span>
                      {c.self_review_due && <span className="flex items-center gap-1 text-xs text-gray-500"><CalendarClock size={12} />self-assessments due {c.self_review_due}</span>}
                      <ChevronRight size={14} className="ml-auto text-gray-300 group-hover:text-gray-500" />
                    </div>
                    <StageBar stages={c.stages} total={c.total} />
                    <div className="mt-1.5 flex flex-wrap gap-x-4 gap-y-1 text-xs text-gray-600">
                      {STAGE_META.map(([k, label, color]) => (
                        <span key={k} className="flex items-center gap-1.5"><span className={`h-2 w-2 rounded-full ${color}`} />{label}: {c.stages?.[k] ?? 0}</span>
                      ))}
                    </div>
                  </Link>
                </li>
              ))}
            </ul>
          )}
      </section>
      <PerformanceAnalytics embedded />
    </HRPage>
  );
}
