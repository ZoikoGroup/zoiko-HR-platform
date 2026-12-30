import { useState, useEffect, useMemo } from "react";
import { NavLink } from "react-router-dom";
import { ChevronLeft, ChevronRight, Plus, Calendar, Flag, Filter, AlertCircle, Pencil, X } from "lucide-react";
import HRPage from "../../../components/HRPage";
import { canChangeLeave, visibleLeaveTabs } from "../../../utils/leaveTabs";
import { getLeaveCalendar, getLeaveRequests, getHolidays, createHoliday, updateLeaveRequest, getLeaveTypeConfigs } from "../../../service/hrService";
import {
  LEAVE_TYPE_COLORS, LEAVE_TYPE_FALLBACK_COLORS, LEAVE_TYPE_LABELS,
  formatLeaveType, leaveTypeColor, leaveTypeKey,
} from "../../../utils/leaveTypeUtils";

const NAV_ITEMS = [
  { label: "Dashboard", href: "/zoiko-hr/leave" },
  { label: "Requests", href: "/zoiko-hr/leave/requests" },
  { label: "Calendar", href: "/zoiko-hr/leave/calendar" },
  { label: "Reports", href: "/zoiko-hr/leave/reports" },
  { label: "Leave Policy", href: "/zoiko-hr/leave/policy", hrOnly: true },
];

const monthNames = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];
const DAYS = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];

/** The Leave Type settings store a #RRGGBB colour; anything else falls back to the platform colour. */
const validHexColor = (value) => (typeof value === "string" && /^#[0-9a-f]{6}$/i.test(value.trim()) ? value.trim() : null);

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

export default function LeaveCalendar() {
  const today = new Date();
  const [records, setRecords] = useState([]);
  const [holidays, setHolidays] = useState([]);
  const [typeConfigs, setTypeConfigs] = useState([]);    // Leave Type settings: names + colours
  const [loading, setLoading] = useState(true);
  const [currentYear, setCurrentYear] = useState(today.getFullYear());
  const [currentMonth, setCurrentMonth] = useState(today.getMonth());
  const [typeFilter, setTypeFilter] = useState("all");
  const [showHolidayModal, setShowHolidayModal] = useState(false);
  const [holidayForm, setHolidayForm] = useState({ name: "", date: "", description: "" });
  const [holidaySubmitting, setHolidaySubmitting] = useState(false);
  const [holidayError, setHolidayError] = useState(null);
  const [successMsg, setSuccessMsg] = useState(null);
  // bug 27: move a leave to other dates from the calendar
  const [editing, setEditing] = useState(null);          // the leave being moved
  const [editForm, setEditForm] = useState({ start_date: "", end_date: "" });
  const [editError, setEditError] = useState(null);
  const [editSaving, setEditSaving] = useState(false);
  const [dayList, setDayList] = useState(null);          // { dateStr, leaves } for "+N more"

  useEffect(() => {
    let mounted = true;
    const fetch = async () => {
      try {
        const [data, hols] = await Promise.all([
          getLeaveCalendar({ year: currentYear, month: currentMonth + 1 }),
          getHolidays({ year: currentYear }),
        ]);
        if (mounted) {
          setRecords(Array.isArray(data) ? data : []);
          const holData = Array.isArray(hols) ? hols : (hols?.data || hols?.items || []);
          setHolidays(Array.isArray(holData) ? holData : []);
        }
      } catch {
        // ignore
      } finally {
        if (mounted) setLoading(false);
      }
    };
    fetch();
    return () => { mounted = false; };
  }, [currentYear, currentMonth]);

  // Configured types provide their own names/colours; a failure must never hide the calendar.
  useEffect(() => {
    let mounted = true;
    getLeaveTypeConfigs()
      .then((rows) => {
        if (!mounted) return;
        const list = Array.isArray(rows) ? rows : (rows?.data || rows?.items || []);
        setTypeConfigs(Array.isArray(list) ? list : []);
      })
      .catch(() => { if (mounted) setTypeConfigs([]); });
    return () => { mounted = false; };
  }, []);

  const handleAddHoliday = async (e) => {
    e.preventDefault();
    if (!holidayForm.name.trim() || !holidayForm.date) {
      setHolidayError("Name and date are required");
      return;
    }
    setHolidaySubmitting(true);
    setHolidayError(null);
    try {
      await createHoliday({
        name: holidayForm.name.trim(),
        date: holidayForm.date,
        description: holidayForm.description.trim() || null,
      });
      setShowHolidayModal(false);
      setHolidayForm({ name: "", date: "", description: "" });
      setSuccessMsg("Holiday added successfully");
      setTimeout(() => setSuccessMsg(null), 3000);
      await reloadMonth();
    } catch (err) {
      setHolidayError(err?.message || "Failed to add holiday");
    } finally {
      setHolidaySubmitting(false);
    }
  };

  const reloadMonth = async () => {
    const [data, hols] = await Promise.all([
      getLeaveCalendar({ year: currentYear, month: currentMonth + 1 }),
      getHolidays({ year: currentYear }),
    ]);
    setRecords(Array.isArray(data) ? data : []);
    const holData = Array.isArray(hols) ? hols : (hols?.data || hols?.items || []);
    setHolidays(Array.isArray(holData) ? holData : []);
  };

  const day10 = (v) => String(v || "").slice(0, 10);

  const mayMove = canChangeLeave();
  const openEdit = (leave) => {
    if (!mayMove) return;
    setDayList(null);
    setEditing(leave);
    setEditForm({ start_date: day10(leave.start_date), end_date: day10(leave.end_date) });
    setEditError(null);
  };
  const closeEdit = () => { setEditing(null); setEditError(null); };

  const editDays = editForm.start_date && editForm.end_date && editForm.end_date >= editForm.start_date
    ? Math.round((new Date(editForm.end_date) - new Date(editForm.start_date)) / 86400000) + 1 : 0;

  const handleSaveEdit = async (e) => {
    e.preventDefault();
    if (!editForm.start_date || !editForm.end_date) { setEditError("Choose both the start and the end date."); return; }
    if (editForm.end_date < editForm.start_date) { setEditError("The end date cannot be before the start date."); return; }
    if (editForm.start_date === day10(editing.start_date) && editForm.end_date === day10(editing.end_date)) {
      setEditError("Choose new dates to move this leave."); return;
    }
    setEditSaving(true);
    setEditError(null);
    try {
      await updateLeaveRequest(editing.id, { start_date: editForm.start_date, end_date: editForm.end_date });
      const who = editing.employee_name || "the employee";
      const range = `${editForm.start_date} – ${editForm.end_date}`;
      closeEdit();
      setSuccessMsg(`Leave for ${who} moved to ${range}. They have been notified.`);
      setTimeout(() => setSuccessMsg(null), 4000);
      await reloadMonth();
    } catch (err) {
      setEditError(err?.message || "The leave could not be moved.");
    } finally {
      setEditSaving(false);
    }
  };

  const prevMonth = () => {
    if (currentMonth === 0) { setCurrentMonth(11); setCurrentYear(currentYear - 1); }
    else setCurrentMonth(currentMonth - 1);
  };
  const nextMonth = () => {
    if (currentMonth === 11) { setCurrentMonth(0); setCurrentYear(currentYear + 1); }
    else setCurrentMonth(currentMonth + 1);
  };

  const daysInMonth = new Date(currentYear, currentMonth + 1, 0).getDate();
  const firstDayOfWeek = new Date(currentYear, currentMonth, 1).getDay();

  // One resolved list drives the chips, the events and the legend, so a type can never have
  // one colour in the grid and another in the legend. Configured names/colours win; built-in
  // colours cover the platform enum; unknown configured types get a distinct fallback colour.
  const resolvedTypes = useMemo(() => {
    const keys = [];
    const seen = new Set();
    const add = (raw) => {
      const key = leaveTypeKey(raw);
      if (!seen.has(key)) { seen.add(key); keys.push(key); }
    };
    Object.keys(LEAVE_TYPE_LABELS).forEach(add);
    typeConfigs.forEach((config) => add(config.code || config.name));
    records.forEach((record) => add(record.leave_type));

    const configByKey = new Map(typeConfigs.map((config) => [leaveTypeKey(config.code || config.name), config]));
    const used = new Set();
    return keys
      .map((key, index) => {
        const config = configByKey.get(key);
        const configured = validHexColor(config?.color);
        const automatic = LEAVE_TYPE_COLORS[key] || LEAVE_TYPE_FALLBACK_COLORS[index % LEAVE_TYPE_FALLBACK_COLORS.length];
        let color = configured || automatic;
        if (!configured && used.has(color.toLowerCase())) {
          color = LEAVE_TYPE_FALLBACK_COLORS.find((c) => !used.has(c.toLowerCase())) || color;
        }
        used.add(color.toLowerCase());
        const label = (config?.name || "").trim() || LEAVE_TYPE_LABELS[key] || formatLeaveType(key);
        return { key, label, color };
      })
      .filter(({ key }) => {
        const config = configByKey.get(key);
        // An inactive configured type still appears while it has leave on this month's calendar.
        if (config && config.is_active === false) return records.some((r) => leaveTypeKey(r.leave_type) === key);
        return true;
      });
  }, [typeConfigs, records]);

  const typeByKey = useMemo(() => new Map(resolvedTypes.map((type) => [type.key, type])), [resolvedTypes]);
  const typeMeta = (raw) => typeByKey.get(leaveTypeKey(raw))
    || { key: leaveTypeKey(raw), label: formatLeaveType(raw), color: leaveTypeColor(raw) };

  const filtered = useMemo(() => {
    let result = records;
    if (typeFilter !== "all") result = result.filter((r) => leaveTypeKey(r.leave_type) === typeFilter);
    return result;
  }, [records, typeFilter]);

  const monthHolidays = useMemo(() => {
    return holidays.filter(h => {
      const d = new Date(h.date);
      return d.getMonth() === currentMonth && d.getFullYear() === currentYear;
    });
  }, [holidays, currentMonth, currentYear]);

  const calendarDays = useMemo(() => {
    const days = [];
    for (let i = 0; i < firstDayOfWeek; i++) days.push(null);
    for (let d = 1; d <= daysInMonth; d++) {
      const dateStr = `${currentYear}-${String(currentMonth + 1).padStart(2, "0")}-${String(d).padStart(2, "0")}`;
      const dayLeaves = filtered.filter((l) => dateStr >= l.start_date && dateStr <= l.end_date);
      const dayHolidays = monthHolidays.filter(h => h.date === dateStr);
      days.push({ date: d, dateStr, leaves: dayLeaves, holidays: dayHolidays });
    }
    return days;
  }, [filtered, monthHolidays, currentYear, currentMonth, daysInMonth, firstDayOfWeek]);

  if (loading) {
    return (
      <HRPage title="Leave Calendar" subtitle="Team leave calendar view">
        <SubNav />
        <div className="flex flex-col justify-center items-center py-20 gap-4">
          <div className="animate-spin rounded-full h-8 w-8 border-b-2 border-teal-600" />
          <span className="text-gray-500 font-medium text-sm">Loading calendar...</span>
        </div>
      </HRPage>
    );
  }

  return (
    <HRPage title="Leave Calendar" subtitle="Team leave calendar view">
      <SubNav />
      <div className="space-y-6">
        
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-3">
            <div className="p-2.5 bg-teal-50 rounded-xl border border-teal-100">
              <Calendar className="w-6 h-6 text-teal-600" />
            </div>
            <div>
              <h1 className="text-2xl font-bold text-gray-900 leading-none">Leave Calendar</h1>
              <p className="text-sm text-gray-500 mt-1">View team leaves and company holidays</p>
            </div>
          </div>
          {mayMove && <button
            onClick={() => { setShowHolidayModal(true); setHolidayError(null); }}
            className="flex items-center gap-2 bg-gradient-to-r from-teal-500 to-emerald-500 hover:from-teal-600 hover:to-emerald-600 text-white text-sm font-semibold px-4 py-2.5 rounded-xl transition-all shadow-sm hover:shadow"
          >
            <Plus className="w-4 h-4" /> Add Holiday
          </button>}
        </div>

        {successMsg && (
          <div className="px-4 py-3 bg-emerald-50 border border-emerald-200 text-emerald-700 rounded-xl text-sm font-medium">
            {successMsg}
          </div>
        )}

        <div className="bg-white rounded-2xl border border-gray-100 shadow-sm p-4">
          
          {/* Header Row: Nav + Filter */}
          <div className="flex flex-col lg:flex-row lg:items-center justify-between gap-4 mb-6">
            <div className="flex items-center gap-4">
              <div className="flex items-center bg-gray-50 rounded-xl border border-gray-200 p-1">
                <button onClick={prevMonth} className="p-1.5 hover:bg-white rounded-lg transition-colors text-gray-600 hover:shadow-sm">
                  <ChevronLeft className="w-5 h-5" />
                </button>
                <div className="w-40 text-center font-bold text-gray-800">
                  {monthNames[currentMonth]} {currentYear}
                </div>
                <button onClick={nextMonth} className="p-1.5 hover:bg-white rounded-lg transition-colors text-gray-600 hover:shadow-sm">
                  <ChevronRight className="w-5 h-5" />
                </button>
              </div>
              {monthHolidays.length > 0 && (
                <div className="flex items-center gap-1.5 px-3 py-1.5 bg-rose-50 border border-rose-100 text-rose-600 rounded-lg text-xs font-semibold">
                  <Flag className="w-3.5 h-3.5" />
                  {monthHolidays.length} holiday(s)
                </div>
              )}
            </div>

            <div className="flex items-center gap-2 min-w-0">
              <Filter className="w-4 h-4 text-gray-400" />
              <div className="flex gap-1 overflow-x-auto pb-1 lg:pb-0 hide-scrollbar">
                <button
                  onClick={() => setTypeFilter("all")}
                  className={`px-3 py-1.5 rounded-lg text-xs font-semibold whitespace-nowrap transition-colors ${typeFilter === "all" ? "bg-teal-50 text-teal-700" : "text-gray-500 hover:bg-gray-50"}`}
                >All</button>
                {resolvedTypes.map((type) => (
                  <button
                    key={type.key} onClick={() => setTypeFilter(type.key)}
                    aria-pressed={typeFilter === type.key}
                    className={`px-3 py-1.5 rounded-lg text-xs font-semibold whitespace-nowrap transition-colors ${typeFilter === type.key ? "bg-teal-50 text-teal-700" : "text-gray-500 hover:bg-gray-50"}`}
                  >{type.label}</button>
                ))}
              </div>
            </div>
          </div>

          {/* Calendar Grid */}
          <div className="border border-gray-100 rounded-xl overflow-hidden">
            <div className="grid grid-cols-7 bg-gray-50 border-b border-gray-100">
              {DAYS.map((day) => (
                <div key={day} className="px-2 py-3 text-center text-xs font-bold text-gray-500 uppercase tracking-wider border-r border-gray-100 last:border-r-0">
                  {day}
                </div>
              ))}
            </div>
            <div className="grid grid-cols-7 bg-gray-100 gap-px">
              {calendarDays.map((day, i) => {
                if (!day) return <div key={`empty-${i}`} className="bg-gray-50 min-h-[120px]" />;
                const isToday = day.date === today.getDate() && currentMonth === today.getMonth() && currentYear === today.getFullYear();
                
                return (
                  <div key={day.date} className={`bg-white min-h-[120px] p-2 flex flex-col group transition-colors hover:bg-gray-50/50 ${isToday ? "ring-2 ring-teal-500 ring-inset" : ""}`}>
                    <div className="flex items-center justify-between mb-1.5">
                      <span className={`text-xs font-bold w-6 h-6 flex items-center justify-center rounded-full ${isToday ? "bg-teal-500 text-white" : "text-gray-600 group-hover:bg-gray-100"}`}>
                        {day.date}
                      </span>
                    </div>
                    <div className="flex-1 space-y-1 overflow-y-auto hide-scrollbar max-h-[85px]">
                      {day.holidays.map((h) => (
                        <div key={h.id || h.name} title={`Holiday: ${h.name}`}
                          className="flex items-center gap-1 text-[10px] font-semibold leading-tight px-1.5 py-1 rounded bg-rose-50 text-rose-700 border border-rose-100 truncate">
                          <Flag className="w-2.5 h-2.5 flex-shrink-0" /> {h.name}
                        </div>
                      ))}
                      {day.leaves.slice(0, 4).map((l) => {
                        const meta = typeMeta(l.leave_type);
                        return (
                        <button type="button" key={l.id} onClick={() => openEdit(l)}
                          title={`${l.employee_name || l.employee} - ${meta.label}${mayMove ? " (click to change the dates)" : ""}`}
                          aria-label={`${mayMove ? "Edit leave" : "Leave"} of ${l.employee_name || l.employee || "employee"}`}
                          data-leave-type={meta.key}
                          style={{ backgroundColor: meta.color }}
                          className="block w-full text-left text-[10px] font-medium leading-tight px-1.5 py-1 rounded text-white truncate shadow-sm hover:opacity-90 focus:outline-none focus:ring-2 focus:ring-offset-1 focus:ring-blue-400">
                          {(l.employee_name || l.employee || "").split(" ")[0]}
                        </button>
                        );
                      })}
                      {day.leaves.length > 4 && (
                        <button type="button" onClick={() => setDayList({ dateStr: day.dateStr, leaves: day.leaves })}
                          className="block w-full text-[10px] text-gray-600 font-semibold px-1.5 bg-gray-100 hover:bg-gray-200 rounded py-0.5 text-center">
                          +{day.leaves.length - 4} more
                        </button>
                      )}
                    </div>
                  </div>
                );
              })}
            </div>
          </div>

          {/* Legend */}
          <div className="mt-6 border-t border-gray-100 pt-4 flex flex-wrap items-center gap-4" aria-label="Leave type colour legend">
            <span className="text-xs font-bold text-gray-400 uppercase">Legend</span>
            {resolvedTypes.map((type) => (
              <div key={type.key} data-testid={`leave-legend-${type.key}`}
                className="flex items-center gap-1.5 text-xs font-medium text-gray-600">
                <span className="w-3 h-3 rounded-full shadow-sm ring-1 ring-black/5" style={{ backgroundColor: type.color }} /> {type.label}
              </div>
            ))}
          </div>

        </div>
      </div>

      {/* Day list ("+N more") */}
      {dayList && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/40 backdrop-blur-sm p-4" role="dialog" aria-modal="true" aria-label={`Leaves on ${dayList.dateStr}`}>
          <div className="bg-white rounded-3xl shadow-2xl w-full max-w-md overflow-hidden">
            <div className="bg-gradient-to-r from-[#0A1128] to-[#1A2744] px-6 py-4 flex justify-between items-center text-white">
              <h2 className="text-lg font-bold">Leaves on {dayList.dateStr}</h2>
              <button type="button" aria-label="Close" onClick={() => setDayList(null)} className="text-blue-100 hover:text-white"><X className="w-5 h-5" /></button>
            </div>
            <ul className="p-4 space-y-2 max-h-[60vh] overflow-y-auto">
              {dayList.leaves.map((l) => (
                <li key={l.id} className="flex items-center justify-between gap-3 px-3 py-2 rounded-xl border border-gray-100">
                  <div className="min-w-0">
                    <p className="text-sm font-semibold text-gray-900 truncate">{l.employee_name || l.employee}</p>
                    <p className="text-xs text-gray-500">{typeMeta(l.leave_type).label} · {day10(l.start_date)} – {day10(l.end_date)}</p>
                  </div>
                  {mayMove && <button type="button" onClick={() => openEdit(l)} className="shrink-0 inline-flex items-center gap-1 text-xs font-semibold text-blue-700 hover:text-blue-900">
                    <Pencil className="w-3.5 h-3.5" /> Edit
                  </button>}
                </li>
              ))}
            </ul>
          </div>
        </div>
      )}

      {/* Edit (move) a leave */}
      {editing && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/40 backdrop-blur-sm p-4" role="dialog" aria-modal="true" aria-label="Change leave dates">
          <div className="bg-white rounded-3xl shadow-2xl w-full max-w-md overflow-hidden">
            <div className="bg-gradient-to-r from-[#0A1128] to-[#1A2744] px-6 py-4 flex justify-between items-center text-white">
              <h2 className="text-lg font-bold">Change leave dates</h2>
              <button type="button" aria-label="Close" onClick={closeEdit} className="text-blue-100 hover:text-white"><X className="w-5 h-5" /></button>
            </div>
            <form onSubmit={handleSaveEdit} className="p-6 space-y-5" noValidate>
              {editError && <div role="alert" className="px-4 py-3 bg-red-50 border border-red-200 text-red-700 text-sm font-medium rounded-xl flex items-center gap-2"><AlertCircle className="w-4 h-4 shrink-0" />{editError}</div>}
              <div className="rounded-xl bg-gray-50 border border-gray-100 px-4 py-3 text-sm">
                <p className="font-semibold text-gray-900">{editing.employee_name || editing.employee}</p>
                <p className="text-gray-500 text-xs mt-0.5">
                  {typeMeta(editing.leave_type).label} · {String(editing.status || "").toLowerCase()} · now {day10(editing.start_date)} – {day10(editing.end_date)}
                </p>
              </div>
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
                <div>
                  <label htmlFor="lc-start" className="block text-sm font-bold text-gray-700 mb-1.5">New start date <span className="text-red-500">*</span></label>
                  <input id="lc-start" type="date" value={editForm.start_date}
                    onChange={(e) => { setEditForm({ ...editForm, start_date: e.target.value }); setEditError(null); }}
                    className="w-full px-4 py-2.5 bg-gray-50 border border-gray-200 rounded-xl text-sm focus:outline-none focus:bg-white focus:border-teal-500 focus:ring-1 focus:ring-teal-500" />
                </div>
                <div>
                  <label htmlFor="lc-end" className="block text-sm font-bold text-gray-700 mb-1.5">New end date <span className="text-red-500">*</span></label>
                  <input id="lc-end" type="date" value={editForm.end_date} min={editForm.start_date || undefined}
                    onChange={(e) => { setEditForm({ ...editForm, end_date: e.target.value }); setEditError(null); }}
                    className="w-full px-4 py-2.5 bg-gray-50 border border-gray-200 rounded-xl text-sm focus:outline-none focus:bg-white focus:border-teal-500 focus:ring-1 focus:ring-teal-500" />
                </div>
              </div>
              <p className="text-xs text-gray-500">{editDays ? `${editDays} day${editDays > 1 ? "s" : ""}. ` : ""}The status stays as it is, and the employee is notified of the new dates.</p>
              <div className="flex justify-end gap-3 pt-4 border-t border-gray-100">
                <button type="button" onClick={closeEdit} className="px-5 py-2.5 text-sm font-semibold text-gray-600 bg-gray-100 hover:bg-gray-200 rounded-xl">Cancel</button>
                <button type="submit" disabled={editSaving} className="px-5 py-2.5 text-sm font-semibold bg-teal-600 hover:bg-teal-700 disabled:opacity-50 text-white rounded-xl shadow-sm">
                  {editSaving ? "Saving..." : "Save new dates"}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* Holiday Modal */}
      {showHolidayModal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/40 backdrop-blur-sm p-4">
          <div className="bg-white rounded-3xl shadow-2xl w-full max-w-md overflow-hidden">
            <div className="bg-gradient-to-r from-[#0A1128] to-[#1A2744] px-6 py-4 flex justify-between items-center text-white">
              <h2 className="text-lg font-bold">Add Company Holiday</h2>
              <button onClick={() => { setShowHolidayModal(false); setHolidayError(null); }} className="text-blue-100 hover:text-white transition-colors text-2xl leading-none">&times;</button>
            </div>
            <form onSubmit={handleAddHoliday} className="p-6 space-y-5">
              {holidayError && <div className="px-4 py-3 bg-red-50 border border-red-200 text-red-700 text-sm font-medium rounded-xl flex items-center gap-2"><AlertCircle className="w-4 h-4" />{holidayError}</div>}
              
              <div>
                <label className="block text-sm font-bold text-gray-700 mb-1.5">Holiday Name <span className="text-red-500">*</span></label>
                <input type="text" value={holidayForm.name} onChange={(e) => setHolidayForm({ ...holidayForm, name: e.target.value })} 
                  className="w-full px-4 py-2.5 bg-gray-50 border border-gray-200 rounded-xl text-sm focus:outline-none focus:bg-white focus:border-teal-500 focus:ring-1 focus:ring-teal-500 transition-colors" placeholder="e.g. Independence Day" />
              </div>
              
              <div>
                <label className="block text-sm font-bold text-gray-700 mb-1.5">Date <span className="text-red-500">*</span></label>
                <input type="date" value={holidayForm.date} onChange={(e) => setHolidayForm({ ...holidayForm, date: e.target.value })} 
                  className="w-full px-4 py-2.5 bg-gray-50 border border-gray-200 rounded-xl text-sm focus:outline-none focus:bg-white focus:border-teal-500 focus:ring-1 focus:ring-teal-500 transition-colors" />
              </div>
              
              <div>
                <label className="block text-sm font-bold text-gray-700 mb-1.5">Description <span className="text-gray-400 font-normal">(optional)</span></label>
                <textarea rows={3} value={holidayForm.description} onChange={(e) => setHolidayForm({ ...holidayForm, description: e.target.value })} 
                  className="w-full px-4 py-2.5 bg-gray-50 border border-gray-200 rounded-xl text-sm focus:outline-none focus:bg-white focus:border-teal-500 focus:ring-1 focus:ring-teal-500 transition-colors" placeholder="Optional details..." />
              </div>
              
              <div className="flex justify-end gap-3 pt-4 border-t border-gray-100">
                <button type="button" onClick={() => { setShowHolidayModal(false); setHolidayError(null); }} 
                  className="px-5 py-2.5 text-sm font-semibold text-gray-600 bg-gray-100 hover:bg-gray-200 rounded-xl transition-colors">
                  Cancel
                </button>
                <button type="submit" disabled={holidaySubmitting} 
                  className="px-5 py-2.5 text-sm font-semibold bg-teal-600 hover:bg-teal-700 disabled:opacity-50 text-white rounded-xl transition-all shadow-sm hover:shadow">
                  {holidaySubmitting ? "Adding..." : "Add Holiday"}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </HRPage>
  );
}
