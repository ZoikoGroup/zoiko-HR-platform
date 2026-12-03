import { useId, useRef, useState } from "react";
import { Loader2, Plus, Send, X } from "lucide-react";
import { requestCorrection } from "../../../../service/workDocumentsService";
import { INPUT, INPUT_BAD, LABEL, fieldState, focusFirst, minutesOf } from "./formCheck";

export const CORRECTION_KINDS = [
  ["missed_punch", "Missed punch", "I forgot to punch in or out"],
  ["time_change", "Wrong times", "My check-in or check-out time is wrong"],
  ["wrong_status", "Wrong status", "The day shows the wrong status"],
  ["break", "Breaks", "My breaks are wrong or missing"],
];
export const KIND_LABEL = Object.fromEntries(CORRECTION_KINDS.map(([v, l]) => [v, l]));
const STATUSES = [["present", "Present"], ["remote", "Worked remotely"], ["half_day", "Half day"]];
const REASONS = [["forgot", "Forgot to check in/out"], ["system_issue", "System issue"], ["off_site", "Working off-site"], ["other", "Other"]];

/** What still stops the correction from being sent, in words, each tied to its field (BUG-30). */
export function correctionMissing(form, { hasRecord, partial = {}, dateEditable = true } = {}) {
  const out = [];
  const timesKind = form.kind === "missed_punch" || form.kind === "time_change";
  const checkInNeeded = !(form.kind === "missed_punch" && hasRecord !== false);
  if (partial.date) out.push({ field: "date", text: "Finish the date: day, month and year." });
  else if (!form.date) out.push({ field: "date", text: dateEditable ? "Choose the date to correct." : "The day to correct is missing." });
  if (timesKind) {
    if (partial.check_in) out.push({ field: "check_in", text: "Finish the check-in time: hours, minutes and AM/PM." });
    else if (checkInNeeded && !form.requested_check_in) out.push({ field: "check_in", text: "Enter the check-in time." });
    if (partial.check_out) out.push({ field: "check_out", text: "Finish the check-out time: hours, minutes and AM/PM." });
    else if (!form.requested_check_out) out.push({ field: "check_out", text: "Enter the check-out time." });
  }
  if (form.kind === "break") {
    form.breaks.forEach((b, i) => {
      if (!b.start || !b.end) out.push({ field: `break_${i}`, text: `Enter the start and end of break ${i + 1}.` });
      else if (minutesOf(b.end) <= minutesOf(b.start)) out.push({ field: `break_${i}`, text: `Break ${i + 1} must end after it starts.` });
    });
  }
  if (form.reason === "other" && !form.reason_detail.trim()) out.push({ field: "reason_detail", text: "Add details: the reason is “Other”." });
  if (!form.confirm_accurate) out.push({ field: "confirm", text: "Tick the box to confirm the corrected details are accurate." });
  return out;
}

/**
 * Ask for an attendance correction (attendance plan M4): a missed punch, wrong times, a wrong status or wrong breaks.
 * Times are your local times. The request goes to your manager or HR; the day changes only once it is approved, and
 * the original times are kept in the history.
 *
 * `initial` may carry {date, check_in, check_out, kind} to prefill from a calendar day. `hasRecord` false (a day
 * with no attendance record) makes the check-in required: there is no punch to keep.
 *
 * BUG-30: Send is never silently greyed out. A click with something missing lists what, outlines each field in red with
 * its own message and moves the cursor to the first one. BUG-29: short labels so side-by-side boxes sit level, help text
 * under the box, more room between label, box and the next field.
 */
export default function CorrectionForm({ initial = {}, dateEditable = true, hasRecord, onSubmitted }) {
  const [form, setForm] = useState({
    date: initial.date || "", kind: initial.kind || "missed_punch",
    requested_check_in: initial.check_in || "", requested_check_out: initial.check_out || "",
    requested_status: "present", breaks: [{ start: "", end: "" }],
    reason: "forgot", reason_detail: "", confirm_accurate: false,
  });
  const [partial, setPartial] = useState({});           // a date/time box holding an unfinished entry
  const [tried, setTried] = useState(false);            // after a click on Send, every missing field says so
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const root = useRef(null);
  const id = useId();
  const set = (patch) => setForm((f) => ({ ...f, ...patch }));
  const setTyped = (key, field) => (e) => {
    const { value, partial: unfinished } = fieldState(e);
    set({ [key]: value });
    setPartial((p) => ({ ...p, [field]: unfinished && !value }));
  };
  const timesKind = form.kind === "missed_punch" || form.kind === "time_change";
  const keepPunch = form.kind === "missed_punch" && hasRecord !== false;
  const missing = correctionMissing(form, { hasRecord, partial, dateEditable });
  const problem = (field) => (tried ? missing.find((m) => m.field === field)?.text : undefined);
  const ctl = (field) => `${INPUT} ${problem(field) ? INPUT_BAD : ""}`;
  const errId = (field) => `${id}-${field}-err`;
  const fieldError = (field) => (problem(field)
    ? <span id={errId(field)} className="mt-1 block text-xs font-medium text-rose-700">{problem(field)}</span> : null);
  const described = (field, extra) => [extra, problem(field) ? errId(field) : null].filter(Boolean).join(" ") || undefined;

  const submit = async (e) => {
    e.preventDefault();
    if (busy) return;
    if (missing.length) {
      setTried(true);
      focusFirst(root.current, missing);
      return;
    }
    setBusy(true);
    setError(null);
    const body = { date: form.date, kind: form.kind, reason: form.reason, reason_detail: form.reason_detail || null,
      confirm_accurate: form.confirm_accurate };
    if (timesKind) {
      if (form.requested_check_in) body.requested_check_in = form.requested_check_in;
      body.requested_check_out = form.requested_check_out;
    }
    if (form.kind === "wrong_status") body.requested_status = form.requested_status;
    if (form.kind === "break") body.requested_breaks = form.breaks;
    try {
      const saved = await requestCorrection(body);
      onSubmitted?.(saved);
    } catch (err) {
      setError(err?.message || "The correction could not be sent.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <form ref={root} onSubmit={submit} noValidate aria-label="Attendance correction" className="space-y-4 text-sm">
      <fieldset>
        <legend className={`mb-2 ${LABEL}`}>What is wrong?</legend>
        <div className="grid gap-2 sm:grid-cols-2">
          {CORRECTION_KINDS.map(([v, l, hint]) => (
            <label key={v} className={`flex cursor-pointer items-start gap-2 rounded-xl border p-2.5 transition ${form.kind === v ? "border-blue-500 bg-blue-50" : "border-slate-200 hover:border-slate-300 hover:bg-slate-50"}`}>
              <input type="radio" name="kind" value={v} checked={form.kind === v} onChange={() => set({ kind: v })} className="mt-1 accent-blue-600" />
              <span><span className="font-semibold">{l}</span><span className="block text-xs text-slate-500">{hint}</span></span>
            </label>
          ))}
        </div>
      </fieldset>
      {dateEditable && (
        <div>
          <label htmlFor={`${id}-date`} className={LABEL}>Date</label>
          <input id={`${id}-date`} data-field="date" type="date" value={form.date} onChange={setTyped("date", "date")}
            aria-invalid={Boolean(problem("date"))} aria-describedby={described("date")} className={ctl("date")} />
          {fieldError("date")}
        </div>
      )}
      {timesKind && (
        <div className="grid items-start gap-x-3 gap-y-4 sm:grid-cols-2">
          <div>
            <label htmlFor={`${id}-in`} className={LABEL}>Check-in</label>
            <input id={`${id}-in`} data-field="check_in" type="time" value={form.requested_check_in}
              onChange={setTyped("requested_check_in", "check_in")} aria-invalid={Boolean(problem("check_in"))}
              aria-describedby={described("check_in", keepPunch ? `${id}-in-help` : null)} className={ctl("check_in")} />
            {keepPunch && <span id={`${id}-in-help`} className="mt-1 block text-xs text-slate-500">Leave empty to keep your punch.</span>}
            {fieldError("check_in")}
          </div>
          <div>
            <label htmlFor={`${id}-out`} className={LABEL}>Check-out</label>
            <input id={`${id}-out`} data-field="check_out" type="time" value={form.requested_check_out}
              onChange={setTyped("requested_check_out", "check_out")} aria-invalid={Boolean(problem("check_out"))}
              aria-describedby={described("check_out")} className={ctl("check_out")} />
            {fieldError("check_out")}
          </div>
        </div>
      )}
      {form.kind === "wrong_status" && (
        <div>
          <label htmlFor={`${id}-status`} className={LABEL}>The day should be</label>
          <select id={`${id}-status`} value={form.requested_status} onChange={(e) => set({ requested_status: e.target.value })}
            aria-describedby={`${id}-status-help`} className={INPUT}>
            {STATUSES.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
          </select>
          <span id={`${id}-status-help`} className="mt-1 block text-xs text-slate-500">For time off, apply for leave instead.</span>
        </div>
      )}
      {form.kind === "break" && (
        <fieldset>
          <legend className={`mb-2 ${LABEL}`}>Your breaks that day</legend>
          <ul className="space-y-3">
            {form.breaks.map((b, i) => (
              <li key={i}>
                <div className="flex items-end gap-3">
                  <label className="flex-1 text-slate-700">From<input type="time" data-field={`break_${i}`} aria-label={`Break ${i + 1} start`} value={b.start}
                    onChange={(e) => set({ breaks: form.breaks.map((x, j) => (j === i ? { ...x, start: e.target.value } : x)) })} className={ctl(`break_${i}`)} /></label>
                  <label className="flex-1 text-slate-700">To<input type="time" aria-label={`Break ${i + 1} end`} value={b.end}
                    onChange={(e) => set({ breaks: form.breaks.map((x, j) => (j === i ? { ...x, end: e.target.value } : x)) })} className={ctl(`break_${i}`)} /></label>
                  {form.breaks.length > 1 && (
                    <button type="button" aria-label={`Remove break ${i + 1}`} onClick={() => set({ breaks: form.breaks.filter((_, j) => j !== i) })}
                      className="mb-0.5 rounded-lg p-2 text-slate-500 hover:bg-slate-100"><X size={14} aria-hidden="true" /></button>
                  )}
                </div>
                {fieldError(`break_${i}`)}
              </li>
            ))}
          </ul>
          {form.breaks.length < 6 && (
            <button type="button" onClick={() => set({ breaks: [...form.breaks, { start: "", end: "" }] })}
              className="mt-2 inline-flex items-center gap-1 text-xs font-semibold text-blue-700"><Plus size={12} aria-hidden="true" /> Add a break</button>
          )}
        </fieldset>
      )}
      <div>
        <label htmlFor={`${id}-reason`} className={LABEL}>Reason</label>
        <select id={`${id}-reason`} value={form.reason} onChange={(e) => set({ reason: e.target.value })} className={INPUT}>
          {REASONS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
        </select>
      </div>
      <div>
        <label htmlFor={`${id}-detail`} className={LABEL}>Details{form.reason === "other" ? " (required)" : " (optional)"}</label>
        <input id={`${id}-detail`} data-field="reason_detail" value={form.reason_detail} onChange={(e) => set({ reason_detail: e.target.value })}
          maxLength={1000} aria-invalid={Boolean(problem("reason_detail"))} aria-describedby={described("reason_detail")} className={ctl("reason_detail")} />
        {fieldError("reason_detail")}
      </div>
      <div>
        <label className="flex items-start gap-2 text-slate-700">
          <input type="checkbox" data-field="confirm" checked={form.confirm_accurate} onChange={(e) => set({ confirm_accurate: e.target.checked })}
            aria-invalid={Boolean(problem("confirm"))} className="mt-1 accent-blue-600" />
          I confirm the corrected details are accurate.</label>
        {fieldError("confirm")}
      </div>
      {tried && missing.length > 0 && (
        <div role="alert" className="rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-amber-900">
          <p className="font-semibold">Before you send:</p>
          <ul className="mt-1 list-disc space-y-0.5 pl-5">{missing.map((m) => <li key={m.field}>{m.text}</li>)}</ul>
        </div>
      )}
      {error && <p role="alert" className="rounded-lg bg-rose-50 px-3 py-2 text-rose-800">{error}</p>}
      <button type="submit" disabled={busy}
        className="inline-flex items-center gap-1.5 rounded-xl bg-blue-600 px-4 py-2 font-semibold text-white shadow-sm transition hover:bg-blue-700 disabled:cursor-wait disabled:opacity-70">
        {busy ? <Loader2 size={16} className="animate-spin" aria-hidden="true" /> : <Send size={16} aria-hidden="true" />} {busy ? "Sending…" : "Send correction"}
      </button>
    </form>
  );
}
