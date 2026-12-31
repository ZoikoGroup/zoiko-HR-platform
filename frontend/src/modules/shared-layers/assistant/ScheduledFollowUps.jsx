import { useCallback, useEffect, useState } from "react";
import { CalendarClock } from "lucide-react";
import { listAgentSchedules, setAgentSchedule } from "../../../service/assistantService";

// Scheduled follow-ups (Copilot workflow agent): reminders, escalations and approval chasing that run by themselves once
// a day at the organization's chosen hour. Turning one on is the confirmation for every run; each run is an ordinary
// plan, run as the person who turned it on, and only while they may still use the agent.
const HOURS = Array.from({ length: 24 }, (_, h) => h);
const hourLabel = (h) => `${String(h).padStart(2, "0")}:00`;

export default function ScheduledFollowUps() {
  const [data, setData] = useState(null);
  const [busy, setBusy] = useState(null);
  const [error, setError] = useState(null);

  const load = useCallback(async () => {
    try {
      setData(await listAgentSchedules());
    } catch (e) {
      setError(e.message || "Could not load the schedules.");
    }
  }, []);

  useEffect(() => { load(); }, [load]);

  const save = async (s, change) => {
    const next = { isEnabled: s.is_enabled, runHour: s.run_hour, weekdaysOnly: s.weekdays_only, ...change };
    setBusy(s.goal_id);
    setError(null);
    try {
      await setAgentSchedule(s.goal_id, next);
      await load();
    } catch (e) {
      setError(e?.response?.data?.detail?.message || e.message || "Could not change the schedule. Please try again.");
    } finally {
      setBusy(null);
    }
  };

  if (!data) {
    return error ? <p role="alert" className="text-xs font-semibold text-rose-600">{error}</p> : null;
  }

  return (
    <div className="rounded-3xl border border-slate-200 bg-white p-6 shadow-sm">
      <h3 className="mb-1 flex items-center gap-2 text-lg font-bold text-slate-800">
        <CalendarClock className="h-5 w-5 text-[var(--zhr-action-primary)]" /> Scheduled follow-ups
      </h3>
      <p className="mb-4 text-xs text-slate-500">
        The Copilot runs these by itself once a day, at the hour you choose ({data.timezone}). Each run is a workflow plan
        run as the person who turned it on, and is skipped while “Allow the Copilot to run confirmed workflow steps” is off
        or actions are disabled. The same item is reminded at most once a day and escalated at most once a week. “Tell each
        person about their open work” only sends people a notification about their own work, so it needs neither.
      </p>
      <ul className="space-y-3">
        {data.schedules.map((s) => (
          <li key={s.goal_id} className="flex flex-wrap items-center gap-3 rounded-2xl border border-slate-100 bg-slate-50 px-4 py-3">
            <label className="flex min-w-[16rem] flex-1 items-center gap-2">
              <input type="checkbox" checked={s.is_enabled} disabled={busy !== null}
                onChange={(e) => save(s, { isEnabled: e.target.checked })} />
              <span className="text-xs font-semibold text-slate-700">{s.label}</span>
            </label>
            <label className="flex items-center gap-1 text-xs text-slate-600">
              at
              <select aria-label={`Time for ${s.label}`} value={s.run_hour} disabled={busy !== null}
                onChange={(e) => save(s, { runHour: Number(e.target.value) })}
                className="rounded-lg border border-slate-200 px-2 py-1 text-xs">
                {HOURS.map((h) => <option key={h} value={h}>{hourLabel(h)}</option>)}
              </select>
            </label>
            <select aria-label={`Days for ${s.label}`} value={s.weekdays_only ? "weekdays" : "every"} disabled={busy !== null}
              onChange={(e) => save(s, { weekdaysOnly: e.target.value === "weekdays" })}
              className="rounded-lg border border-slate-200 px-2 py-1 text-xs">
              <option value="weekdays">Monday to Friday</option>
              <option value="every">Every day</option>
            </select>
            {(s.run_as || s.last_outcome) && (
              <p className="w-full text-[11px] text-slate-500">
                {s.is_enabled && s.run_as ? `Runs as ${s.run_as}. ` : ""}
                {s.last_run_on ? `Last run ${s.last_run_on}: ` : ""}{s.last_outcome || ""}
              </p>
            )}
          </li>
        ))}
      </ul>
      {error && <p role="alert" className="mt-3 text-xs font-semibold text-rose-600">{error}</p>}
    </div>
  );
}
