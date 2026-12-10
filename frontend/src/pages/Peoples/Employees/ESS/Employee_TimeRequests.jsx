// ESS "Time requests": ask for overtime (before the work, or record it afterwards) and correct a day: a missed punch,
// wrong times, a wrong status or wrong breaks (attendance plan M4).
// Your manager or HR decides; you receive the decision record. A correction changes your attendance only once approved,
// and the original times are kept.
import { useCallback, useEffect, useId, useRef, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { Clock, Loader2, Send } from "lucide-react";
import EmployeePageShell from "../../../../components/employee/EmployeePageShell";
import CorrectionForm, { KIND_LABEL } from "../../../../modules/zoiko-hr/attendance/components/CorrectionForm";
import { INPUT, INPUT_BAD, LABEL, fieldState, focusFirst, minutesOf } from "../../../../modules/zoiko-hr/attendance/components/formCheck";
import { listCorrections, listOvertime, requestOvertime } from "../../../../service/workDocumentsService";
import { formatDate, formatTime12h } from "../../../../utils/dateTime";

const STATUS = { PENDING: "Waiting for a decision", APPROVED: "Approved", REJECTED: "Refused" };

/** True when a YYYY-MM-DD date is no more than a year before or after today (a typed "0006" year is caught). */
export function withinAYear(value, now = new Date()) {
  const d = new Date(`${String(value).slice(0, 10)}T00:00:00`);
  if (Number.isNaN(d.getTime())) return false;
  const day = 86400000;
  const today = new Date(now.getFullYear(), now.getMonth(), now.getDate());
  return Math.abs(d - today) <= 366 * day;
}

/** What still stops an overtime request from being sent, each tied to its field (BUG-30). */
export function overtimeMissing(ot, partial = {}) {
  const out = [];
  if (partial.date) out.push({ field: "date", text: "Finish the date: day, month and year." });
  else if (!ot.date) out.push({ field: "date", text: "Choose the date of the overtime." });
  else if (!withinAYear(ot.date)) out.push({ field: "date", text: "Choose a date within a year of today (check the year)." });   // BUG-54
  if (partial.start_time) out.push({ field: "start_time", text: "Finish the start time: hours, minutes and AM/PM." });
  else if (!ot.start_time) out.push({ field: "start_time", text: "Enter when the overtime starts." });
  if (partial.end_time) out.push({ field: "end_time", text: "Finish the end time: hours, minutes and AM/PM." });
  else if (!ot.end_time) out.push({ field: "end_time", text: "Enter when the overtime ends." });
  else if (ot.start_time && minutesOf(ot.end_time) === minutesOf(ot.start_time)) out.push({ field: "end_time", text: "The end time must differ from the start time." });
  if (ot.reason.trim().length < 3) out.push({ field: "reason", text: ot.reason.trim() ? "Write a little more in the reason (at least 3 characters)." : "Give a reason for the overtime." });
  return out;
}

/**
 * Overtime request. BUG-30: the Send button is never silently greyed out: a click with something missing lists it,
 * outlines each field in red and moves the cursor there (Safari shows today's date / the time in grey inside an EMPTY box,
 * so a form could look complete while it was not). BUG-29: labels above their boxes with room to breathe.
 */
function OvertimeForm({ busy, onSend }) {
  const [ot, setOt] = useState({ date: "", start_time: "", end_time: "", reason: "", emergency: false });
  const [partial, setPartial] = useState({});
  const [tried, setTried] = useState(false);
  const root = useRef(null);
  const id = useId();
  const typed = (key) => (e) => {
    const { value, partial: unfinished } = fieldState(e);
    setOt((o) => ({ ...o, [key]: value }));
    setPartial((p) => ({ ...p, [key]: unfinished && !value }));
  };
  const missing = overtimeMissing(ot, partial);
  const problem = (field) => (tried ? missing.find((m) => m.field === field)?.text : undefined);
  const ctl = (field) => `${INPUT} ${problem(field) ? INPUT_BAD : ""}`;
  const fieldError = (field) => (problem(field)
    ? <span id={`${id}-${field}-err`} className="mt-1 block text-xs font-medium text-rose-700">{problem(field)}</span> : null);
  const aria = (field) => ({ "aria-invalid": Boolean(problem(field)), "aria-describedby": problem(field) ? `${id}-${field}-err` : undefined });

  const submit = (e) => {
    e.preventDefault();
    if (busy) return;
    if (missing.length) { setTried(true); focusFirst(root.current, missing); return; }
    onSend({ ...ot, reason: ot.reason.trim() });
  };

  return (
    <form ref={root} onSubmit={submit} noValidate aria-label="Overtime request" className="space-y-4 text-sm">
      <div className="grid items-start gap-x-3 gap-y-4 sm:grid-cols-3">
        <div>
          <label htmlFor={`${id}-date`} className={LABEL}>Date <span className="text-rose-600" aria-hidden="true">*</span><span className="sr-only">(required)</span></label>
          <input id={`${id}-date`} data-field="date" type="date" value={ot.date} required aria-required="true"
            min={(() => { const d = new Date(); d.setFullYear(d.getFullYear() - 1); return d.toISOString().slice(0, 10); })()}
            max={(() => { const d = new Date(); d.setFullYear(d.getFullYear() + 1); return d.toISOString().slice(0, 10); })()} onChange={typed("date")} className={ctl("date")} {...aria("date")} />
          {fieldError("date")}
        </div>
        <div>
          <label htmlFor={`${id}-from`} className={LABEL}>From <span className="text-rose-600" aria-hidden="true">*</span><span className="sr-only">(required)</span></label>
          <input id={`${id}-from`} data-field="start_time" type="time" value={ot.start_time} onChange={typed("start_time")} className={ctl("start_time")} {...aria("start_time")} />
          {fieldError("start_time")}
        </div>
        <div>
          <label htmlFor={`${id}-to`} className={LABEL}>To <span className="text-rose-600" aria-hidden="true">*</span><span className="sr-only">(required)</span></label>
          <input id={`${id}-to`} data-field="end_time" type="time" value={ot.end_time} onChange={typed("end_time")} className={ctl("end_time")} {...aria("end_time")} />
          {fieldError("end_time")}
        </div>
      </div>
      <div>
        <label htmlFor={`${id}-reason`} className={LABEL}>Reason <span className="text-rose-600" aria-hidden="true">*</span><span className="sr-only">(required)</span></label>
        <input id={`${id}-reason`} data-field="reason" value={ot.reason} maxLength={500} required aria-required="true"
          placeholder="Why the overtime is needed (at least 3 characters)" onChange={(e) => setOt((o) => ({ ...o, reason: e.target.value }))}
          className={ctl("reason")} {...aria("reason")} />
        {fieldError("reason")}
      </div>
      <label className="flex items-center gap-2 text-slate-700">
        <input type="checkbox" checked={ot.emergency} onChange={(e) => setOt((o) => ({ ...o, emergency: e.target.checked }))} className="accent-blue-600" />
        This was an emergency</label>
      {tried && missing.length > 0 && (
        <div role="alert" className="rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-amber-900">
          <p className="font-semibold">Before you send:</p>
          <ul className="mt-1 list-disc space-y-0.5 pl-5">{missing.map((m) => <li key={m.field}>{m.text}</li>)}</ul>
        </div>
      )}
      <button type="submit" disabled={busy}
        className="inline-flex items-center gap-1.5 rounded-xl bg-blue-600 px-4 py-2 text-sm font-semibold text-white shadow-sm transition hover:bg-blue-700 disabled:cursor-wait disabled:opacity-70">
        {busy ? <Loader2 size={16} className="animate-spin" aria-hidden="true" /> : <Send size={16} aria-hidden="true" />} {busy ? "Sending…" : "Send request"}</button>
    </form>
  );
}

export default function EmployeeTimeRequests() {
  const [overtime, setOvertime] = useState([]);
  const [corrections, setCorrections] = useState([]);
  const [otKey, setOtKey] = useState(0);
  // ?date=YYYY-MM-DD (from a day in My Attendance) prefills the correction form
  const [params] = useSearchParams();
  const [formKey, setFormKey] = useState(0);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState(null);

  const load = useCallback(() => {
    listOvertime().then((r) => setOvertime(r?.items || [])).catch(() => setOvertime([]));
    listCorrections().then((r) => setCorrections(r?.items || [])).catch(() => setCorrections([]));
  }, []);
  useEffect(() => { load(); }, [load]);

  const send = async (fn, body, ok) => {
    setBusy(true); setNotice(null);
    try { await fn(body); setNotice({ ok: true, text: ok }); load(); return true; }
    catch (e) { setNotice({ ok: false, text: e?.message || "The request could not be sent." }); return false; }
    finally { setBusy(false); }
  };

  return (
    <EmployeePageShell title="Time requests" subtitle="Overtime and attendance corrections, and the decisions on them.">
      {notice && <p role="status" className={`mb-4 rounded-xl border p-3 text-sm ${notice.ok ? "border-emerald-200 bg-emerald-50 text-emerald-900" : "border-red-200 bg-red-50 text-red-800"}`}>{notice.text}</p>}
      <div className="grid gap-4 lg:grid-cols-2">
        <section className="rounded-2xl border border-slate-200 bg-white p-4 sm:p-5" aria-label="Request overtime">
          <h2 className="mb-1 flex items-center gap-2 text-base font-semibold"><Clock size={18} aria-hidden="true" /> Overtime</h2>
          <p className="mb-4 text-xs text-slate-500">Ask before you work overtime unless it is an emergency. A request for a past date is recorded as retrospective.</p>
          <OvertimeForm key={otKey} busy={busy}
            onSend={(body) => send(requestOvertime, body, "Overtime request sent to your manager.").then((ok) => { if (ok) setOtKey((k) => k + 1); })} />
          <ul className="mt-4 divide-y divide-slate-100 text-sm" aria-label="My overtime requests">
            {overtime.map((o) => <li key={o.id} className="py-1.5">{formatDate(o.date)} · {formatTime12h(o.start_time)}–{formatTime12h(o.end_time)} · {STATUS[o.status] || o.status}{o.decision_reason ? ` · ${o.decision_reason}` : ""}</li>)}
          </ul>
        </section>
        <section className="rounded-2xl border border-slate-200 bg-white p-4 sm:p-5" aria-label="Correct attendance">
          <h2 className="mb-1 text-base font-semibold">Attendance correction</h2>
          <p className="mb-4 text-xs text-slate-500">Missed a punch, or the times, status or breaks are wrong? Your manager or HR decides; the
            day changes only once it is approved and the original times are kept.</p>
          <CorrectionForm key={formKey} initial={{ date: params.get("date") || "" }}
            onSubmitted={() => { setNotice({ ok: true, text: "Correction sent. Your record changes only if it is approved." }); setFormKey((k) => k + 1); load(); }} />
          <ul className="mt-4 divide-y divide-slate-100 text-sm" aria-label="My corrections">
            {corrections.map((c) => <li key={c.id} className="py-1.5">{formatDate(c.date)} · {KIND_LABEL[c.kind] || "Correction"} · {STATUS[c.status] || c.status}{c.decision_reason ? ` · ${c.decision_reason}` : ""}</li>)}
          </ul>
        </section>
      </div>
    </EmployeePageShell>
  );
}
