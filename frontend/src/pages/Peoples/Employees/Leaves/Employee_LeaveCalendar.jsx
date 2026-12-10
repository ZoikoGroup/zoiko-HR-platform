import { useEffect, useMemo, useRef, useState } from "react";
import { ChevronLeft, ChevronRight } from "lucide-react";
import EmployeePageShell from "../../../../components/employee/EmployeePageShell";
import EmployeeStatusBadge from "../../../../components/employee/EmployeeStatusBadge";
import { getLeaveCalendar, getLeaveRequests, getHolidays } from "../../../../service/employee";
import { getStoredUser } from "../../../../service/api";

const iso = (d) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
const dayOnly = (v) => (v ? String(v).slice(0, 10) : "");
const WEEKDAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
const LEAVE_STYLE = {
  approved: "bg-emerald-100 text-emerald-800 ring-emerald-200",
  pending: "bg-amber-100 text-amber-800 ring-amber-200",
};
const leaveState = (status) => {
  const s = String(status || "").toLowerCase();
  if (s === "approved") return "approved";
  if (["pending", "submitted", "in_review", "awaiting_approval"].includes(s)) return "pending";
  return null;                       // rejected, cancelled and withdrawn leave is not on the calendar
};

/** Employee QA BUG-80: a month grid with the person's approved and pending leave and the public holidays. */
export function MonthCalendar({ leaves, holidays, month, onMonth, today = new Date() }) {
  const first = new Date(month.getFullYear(), month.getMonth(), 1);
  const lead = (first.getDay() + 6) % 7;                       // weeks start on Monday
  const days = new Date(month.getFullYear(), month.getMonth() + 1, 0).getDate();
  const cells = [...Array(lead).fill(null), ...Array.from({ length: days }, (_, i) => new Date(month.getFullYear(), month.getMonth(), i + 1))];
  while (cells.length % 7) cells.push(null);
  const todayIso = iso(today);
  const shown = leaves.map((l) => ({ ...l, _state: leaveState(l.status), _from: dayOnly(l.start_date), _to: dayOnly(l.end_date || l.start_date) }))
    .filter((l) => l._state && l._from);
  const holidayOn = (d) => holidays.filter((h) => dayOnly(h.date) === d);
  const leaveOn = (d) => shown.filter((l) => l._from <= d && d <= l._to);
  const monthStart = iso(first);
  const monthEnd = iso(new Date(month.getFullYear(), month.getMonth(), days));
  const anyLeave = shown.some((l) => l._from <= monthEnd && l._to >= monthStart);
  const title = month.toLocaleDateString("en-GB", { month: "long", year: "numeric" });

  return (
    <section aria-labelledby="leave-month-title" data-testid="leave-month-calendar"
      className="mb-5 p-5 rounded-xl bg-white dark:bg-[#1e293b] border border-gray-200 dark:border-[#334155]">
      <div className="flex flex-wrap items-center justify-between gap-3 mb-4">
        <h3 id="leave-month-title" className="text-base font-bold text-gray-900 dark:text-[#f1f5f9]">{title}</h3>
        <div className="flex items-center gap-1">
          <button type="button" aria-label="Previous month" onClick={() => onMonth(new Date(month.getFullYear(), month.getMonth() - 1, 1))}
            className="p-2 rounded-lg border border-gray-200 dark:border-[#334155] hover:bg-gray-50 dark:hover:bg-[#0f172a]"><ChevronLeft size={16} /></button>
          <button type="button" onClick={() => onMonth(new Date(today.getFullYear(), today.getMonth(), 1))}
            className="px-3 py-1.5 rounded-lg border border-gray-200 dark:border-[#334155] text-sm font-semibold text-gray-700 dark:text-[#e2e8f0] hover:bg-gray-50 dark:hover:bg-[#0f172a]">Today</button>
          <button type="button" aria-label="Next month" onClick={() => onMonth(new Date(month.getFullYear(), month.getMonth() + 1, 1))}
            className="p-2 rounded-lg border border-gray-200 dark:border-[#334155] hover:bg-gray-50 dark:hover:bg-[#0f172a]"><ChevronRight size={16} /></button>
        </div>
      </div>
      <div role="grid" aria-labelledby="leave-month-title" className="grid grid-cols-7 gap-1 text-xs">
        {WEEKDAYS.map((w) => <div key={w} role="columnheader" className="py-1 text-center font-semibold text-gray-500 dark:text-[#94a3b8]">{w}</div>)}
        {cells.map((d, i) => {
          if (!d) return <div key={`x${i}`} aria-hidden="true" />;
          const key = iso(d);
          const hol = holidayOn(key);
          const lv = leaveOn(key);
          const weekend = d.getDay() === 0 || d.getDay() === 6;
          const label = [d.toLocaleDateString("en-GB", { day: "numeric", month: "long" }),
            ...hol.map((h) => `holiday: ${h.name || h.title || h.holiday_name}`),
            ...lv.map((l) => `${l.leave_type || l.type || "leave"} (${l._state})`)].join(", ");
          return (
            <div key={key} role="gridcell" aria-label={label} data-date={key}
              className={`min-h-[68px] rounded-lg border p-1.5 ${key === todayIso ? "border-blue-500 ring-1 ring-blue-500" : "border-gray-100 dark:border-[#334155]"} ${
                hol.length ? "bg-blue-50/60 dark:bg-blue-900/20" : weekend ? "bg-gray-50 dark:bg-[#0f172a]" : "bg-white dark:bg-[#1e293b]"}`}>
              <div className={`text-right font-semibold ${key === todayIso ? "text-blue-600" : "text-gray-700 dark:text-[#cbd5e1]"}`}>{d.getDate()}</div>
              {hol.map((h, j) => <p key={`h${j}`} className="mt-0.5 truncate rounded px-1 text-[11px] font-medium text-blue-700 dark:text-blue-300" title={h.name || h.title || h.holiday_name}>{h.name || h.title || h.holiday_name}</p>)}
              {lv.map((l, j) => (
                <p key={`l${j}`} title={`${l.leave_type || l.type || "Leave"} · ${l._state}`}
                  className={`mt-0.5 truncate rounded px-1 py-0.5 text-[11px] font-semibold capitalize ring-1 ring-inset ${LEAVE_STYLE[l._state]}`}>
                  {l.leave_type || l.type || "Leave"}
                </p>
              ))}
            </div>
          );
        })}
      </div>
      <div className="mt-3 flex flex-wrap items-center gap-4 text-xs text-gray-600 dark:text-[#94a3b8]">
        <span className="inline-flex items-center gap-1.5"><span className="h-3 w-3 rounded bg-emerald-200" aria-hidden="true" />Approved leave</span>
        <span className="inline-flex items-center gap-1.5"><span className="h-3 w-3 rounded bg-amber-200" aria-hidden="true" />Pending leave</span>
        <span className="inline-flex items-center gap-1.5"><span className="h-3 w-3 rounded bg-blue-100" aria-hidden="true" />Public holiday</span>
        {!anyLeave && <span role="status" className="ml-auto font-medium text-gray-500">No leaves this month</span>}
      </div>
    </section>
  );
}

export default function LeaveCalendar() {
  const [month, setMonth] = useState(() => { const n = new Date(); return new Date(n.getFullYear(), n.getMonth(), 1); });
  const [moreHolidays, setMoreHolidays] = useState({});        // holidays of other years, fetched when the calendar moves there
  const [holidays, setHolidays] = useState([]);
  const [myLeaves, setMyLeaves] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const mounted = useRef(true);

  useEffect(() => {
    mounted.current = true;
    setLoading(true);
    setError(null);

    const now = new Date();
    const employeeId = getStoredUser()?.id;

    Promise.all([
      getLeaveCalendar({ year: now.getFullYear(), month: now.getMonth() + 1 }),
      employeeId ? getLeaveRequests(employeeId) : Promise.resolve([]),
      getHolidays({ year: now.getFullYear() }),
    ])
      .then(([calendarRes, requestsRes, holidaysRes]) => {
        if (!mounted.current) return;

        const calendarData = Array.isArray(calendarRes) ? calendarRes : calendarRes?.items || calendarRes?.data || [];
        const publicHolidays = calendarData.filter(
          (c) => c.type === "holiday" || c.is_holiday || c.category === "public_holiday"
        );

        const hrHolidays = Array.isArray(holidaysRes) ? holidaysRes : holidaysRes?.data || holidaysRes?.items || [];
        const allHolidays = [...publicHolidays, ...hrHolidays];
        const seen = new Set();
        const deduped = allHolidays.filter(h => {
          const key = h.id || h.name || h.title || h.holiday_name || h.date;
          if (seen.has(key)) return false;
          seen.add(key);
          return true;
        });
        setHolidays(deduped);

        const requests = Array.isArray(requestsRes) ? requestsRes : [];
        setMyLeaves(requests);
      })
      .catch((err) => {
        if (mounted.current) setError(err.message || "Failed to load calendar data");
      })
      .finally(() => {
        if (mounted.current) setLoading(false);
      });

    return () => { mounted.current = false; };
  }, []);

  const shownYear = month.getFullYear();
  useEffect(() => {
    if (shownYear === new Date().getFullYear() || moreHolidays[shownYear]) return;
    getHolidays({ year: shownYear })
      .then((res) => { if (mounted.current) setMoreHolidays((m) => ({ ...m, [shownYear]: Array.isArray(res) ? res : res?.data || res?.items || [] })); })
      .catch(() => { if (mounted.current) setMoreHolidays((m) => ({ ...m, [shownYear]: [] })); });
  }, [shownYear, moreHolidays]);
  const calendarHolidays = useMemo(() => [...holidays, ...Object.values(moreHolidays).flat()], [holidays, moreHolidays]);

  if (loading) {
    return (
      <EmployeePageShell title="Leave Calendar" subtitle="View your personal leave schedule and public holidays.">
        <div className="flex justify-center items-center py-20">
          <div className="w-8 h-8 border-4 border-blue-600 border-t-transparent rounded-full animate-spin" />
        </div>
      </EmployeePageShell>
    );
  }

  if (error) {
    return (
      <EmployeePageShell title="Leave Calendar" subtitle="View your personal leave schedule and public holidays.">
        <div className="bg-red-50 dark:bg-red-900/30 border border-red-200 dark:border-red-800 text-red-700 dark:text-red-300 px-4 py-3 rounded-lg text-sm font-medium">
          {error}
        </div>
      </EmployeePageShell>
    );
  }

  return (
    <EmployeePageShell title="Leave Calendar" subtitle="View your personal leave schedule and public holidays.">
      <MonthCalendar leaves={myLeaves} holidays={calendarHolidays} month={month} onMonth={setMonth} />
      <div className="grid grid-cols-1 md:grid-cols-2 gap-5">
        <div className="p-6 rounded-xl bg-white dark:bg-[#1e293b] border border-gray-200 dark:border-[#334155]">
          <h3 className="text-base font-bold text-gray-900 dark:text-[#f1f5f9] mb-4">My Leave Schedule</h3>
          {myLeaves.length === 0 ? (
            <p className="text-center py-8 text-sm text-gray-400 dark:text-[#64748b]">No leave requests found</p>
          ) : (
            myLeaves.map((l, i) => (
              <div key={l.id || i} className="flex justify-between items-center py-3 border-t border-gray-100 dark:border-[#334155]">
                <div>
                  <p className="text-sm font-semibold text-gray-900 dark:text-[#f1f5f9]">{l.leave_type || l.type || "Leave"}</p>
                  <p className="text-xs text-gray-500 dark:text-[#94a3b8]">
                    {l.start_date
                      ? new Date(l.start_date).toLocaleDateString("en-US", { month: "short", day: "numeric" })
                      : "-"}
                    {l.end_date && l.end_date !== l.start_date
                      ? `–${new Date(l.end_date).toLocaleDateString("en-US", { month: "short", day: "numeric" })}`
                      : ""}
                  </p>
                </div>
                <EmployeeStatusBadge status={l.status} />
              </div>
            ))
          )}
        </div>

        <div className="p-6 rounded-xl bg-white dark:bg-[#1e293b] border border-gray-200 dark:border-[#334155]">
          <h3 className="text-base font-bold text-gray-900 dark:text-[#f1f5f9] mb-4">Public Holidays {new Date().getFullYear()}</h3>
          {holidays.length === 0 ? (
            <p className="text-center py-8 text-sm text-gray-400 dark:text-[#64748b]">No holidays found</p>
          ) : (
            holidays.map((h, i) => (
              <div key={h.id || i} className="flex justify-between items-center py-2.5 border-t border-gray-100 dark:border-[#334155]">
                <p className="text-sm text-gray-900 dark:text-[#f1f5f9]">{h.name || h.title || h.holiday_name}</p>
                <span className="text-xs font-semibold text-blue-600 dark:text-blue-400">
                  {h.date
                    ? new Date(h.date).toLocaleDateString("en-US", { month: "short", day: "numeric" })
                    : h.month_day || h.date_str || "-"}
                </span>
              </div>
            ))
          )}
        </div>
      </div>
    </EmployeePageShell>
  );
}
