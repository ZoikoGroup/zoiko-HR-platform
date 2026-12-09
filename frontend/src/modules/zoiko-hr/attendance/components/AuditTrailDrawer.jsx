import { useEffect, useRef } from "react";
import { X } from "lucide-react";
import { useAttendanceRecord, useAttendanceRecordAudit } from "../hooks/useAttendanceAdmin";
import { formatDate, formatDateTime } from "../../../../utils/dateTime";
import { dayOffset, formatClockTime, formatMinutes, SOURCE_LABEL, STATUS, timeIn } from "../constants";
import AttendanceStatusChip from "./AttendanceStatusChip";
import NextDayHint from "./NextDayHint";

const ACTION = {
  punch_in: "Punched in", punch_out: "Punched out", break_start: "Break started", break_end: "Break ended", created: "Record added",
  updated: "Record changed", deleted: "Record removed", auto_marked: "Marked automatically", corrected: "Correction approved",
  recomputed: "Recalculated", merged: "Duplicate merged",
};
const FIELD = {
  status: "Status", check_in: "Check-in", check_out: "Check-out", check_in_at: "Check-in (UTC)", check_out_at: "Check-out (UTC)",
  worked_minutes: "Worked (net)", break_minutes: "Breaks", late_minutes: "Late", overtime_minutes: "Beyond standard",
  source: "Source", shift_id: "Shift", status_locked: "Status set by HR", notes: "Notes", is_deleted: "Removed",
};
const DURATION_FIELDS = new Set(["worked_minutes", "break_minutes", "late_minutes", "overtime_minutes"]);
const SKIP = new Set(["check_in_at", "check_out_at"]);       // the local times say the same thing in a readable way

// a stored local date-time ("2026-11-18T09:40:00") reads as "2026-11-18 09:40 AM", in the attendance time format
function show(key, v) {
  if (v === null || v === undefined || v === "") return "—";
  if (key === "status") return STATUS[v]?.label || String(v).replace(/_/g, " ");
  if (key === "source") return SOURCE_LABEL[v] || String(v);
  if (DURATION_FIELDS.has(key)) return formatMinutes(v);
  return typeof v === "string" && /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}/.test(v) ? `${v.slice(0, 10)} ${formatClockTime(v)}` : String(v);
}

/**
 * The record's own day summary (the same facts the employee sees on My Attendance: punches, net worked time, break
 * ranges, lateness and overtime) followed by who changed it, when, what (before → after) and why.
 */
export default function AuditTrailDrawer({ record, onClose }) {
  const query = useAttendanceRecordAudit(record?.id);
  const detailQuery = useAttendanceRecord(record?.id);
  const closeRef = useRef(onClose);
  closeRef.current = onClose;
  useEffect(() => {
    const onKey = (e) => { if (e.key === "Escape") closeRef.current(); };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, []);
  const items = query.data?.items || [];
  const d = detailQuery.data || record || {};
  const tz = d.timezone;
  const clock = (instant, wall) => (instant ? timeIn(instant, tz) : formatClockTime(wall));
  const breaks = Array.isArray(d.breaks) ? d.breaks : [];
  const breakRange = (b) => `${clock(b.start_at, b.start)} – ${b.end_at || b.end ? clock(b.end_at, b.end) : "running"}`;
  const outOffset = dayOffset(d.check_out_at, d.date, tz);

  return (
    <div className="fixed inset-0 z-50 flex justify-end bg-black/40" onClick={onClose}>
      <section role="dialog" aria-modal="true" aria-label={`History of ${record?.employee_name || "record"} on ${record?.date}`}
        onClick={(e) => e.stopPropagation()} className="h-full w-full max-w-lg overflow-auto bg-white p-5 shadow-2xl">
        <div className="mb-4 flex items-start justify-between gap-3">
          <div>
            <h2 className="text-base font-semibold">{record?.employee_name} · {formatDate(record?.date)}</h2>
            <p className="text-xs text-slate-500">Day summary and history</p>
          </div>
          <button type="button" aria-label="Close" onClick={onClose} className="rounded p-1 text-slate-500 hover:bg-slate-100"><X size={18} aria-hidden="true" /></button>
        </div>

        {record && (
          <div data-testid="attendance-day-summary" className="mb-5 space-y-3 rounded-xl border border-slate-200 p-3 text-sm">
            <div className="flex flex-wrap items-center gap-2">
              <AttendanceStatusChip status={d.status} />
              {d.source && <span className="text-xs text-slate-500">via {SOURCE_LABEL[d.source] || d.source}</span>}
              {d.status_locked && <span className="text-[10px] text-slate-500" title="Set by HR">HR</span>}
            </div>
            <dl className="grid grid-cols-2 gap-y-1.5">
              <dt className="text-slate-500">Punched in</dt><dd className="font-mono">{clock(d.check_in_at, d.check_in_time || d.check_in)}</dd>
              <dt className="text-slate-500">Punched out</dt>
              <dd className="font-mono">{clock(d.check_out_at, d.check_out_time || d.check_out)}{outOffset > 0 && <NextDayHint />}</dd>
              <dt className="text-slate-500">Worked (net)</dt><dd className="font-mono">{formatMinutes(d.worked_minutes)}</dd>
              <dt className="text-slate-500">Breaks</dt><dd className="font-mono">{formatMinutes(d.break_minutes)}</dd>
              {d.late_minutes > 0 && (<><dt className="text-slate-500">Late by</dt><dd className="font-mono">{formatMinutes(d.late_minutes)}</dd></>)}
              {d.overtime_minutes > 0 && (<><dt className="text-slate-500">Beyond the standard day</dt><dd className="font-mono">{formatMinutes(d.overtime_minutes)}</dd></>)}
            </dl>
            {breaks.length > 0 && (
              <div>
                <h3 className="mb-1 text-xs font-bold uppercase tracking-wider text-slate-500">Break times</h3>
                <ul className="space-y-1">{breaks.map((b, i) => <li key={i} className="font-mono">{breakRange(b)}</li>)}</ul>
              </div>
            )}
            {detailQuery.isLoading && !detailQuery.data && <p className="text-xs text-slate-400">Loading break times…</p>}
            {d.notes && <p className="whitespace-pre-line rounded-lg bg-slate-50 p-2 text-slate-700">{d.notes}</p>}
          </div>
        )}

        <h3 className="mb-2 text-xs font-bold uppercase tracking-wider text-slate-500">History</h3>
        {query.isLoading && <p className="text-sm text-slate-500">Loading…</p>}
        {query.isError && <p role="alert" className="text-sm text-rose-700">{query.error?.message || "The history could not be loaded."}</p>}
        {!query.isLoading && !items.length && !query.isError && <p className="text-sm text-slate-500">No changes recorded yet.</p>}
        <ol className="space-y-3 text-sm" aria-label="Changes">
          {items.map((it) => (
            <li key={it.id} className="rounded-xl border border-slate-200 p-3">
              <p className="font-semibold">{ACTION[it.action] || it.action}</p>
              <p className="text-xs text-slate-500">{formatDateTime(it.at)} · {it.actor_type === "system" ? "Automatic" : it.actor_name || "Unknown"}</p>
              {it.reason && <p className="mt-1 text-slate-700">“{it.reason}”</p>}
              {it.after && (
                <ul className="mt-2 space-y-0.5 text-xs">
                  {Object.keys(it.after).filter((k) => !SKIP.has(k) && FIELD[k] && (it.before ? it.before[k] !== it.after[k] : it.after[k] !== null)).map((k) => (
                    <li key={k}>{FIELD[k]}: {it.before ? <><span className="text-slate-500 line-through">{show(k, it.before[k])}</span> → </> : null}<strong>{show(k, it.after[k])}</strong></li>
                  ))}
                </ul>
              )}
            </li>
          ))}
        </ol>
      </section>
    </div>
  );
}
