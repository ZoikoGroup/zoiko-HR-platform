// Shared bits for the ESS time-request forms (BUG-29 / BUG-30).
//
// A send button is never silently greyed out: it stays clickable, and a click with something missing says exactly what
// (a list above the button, the field outlined in red with its own message, the cursor moved there).
//
// Safari shows today's date / the current time in grey inside an EMPTY date or time box, and keeps the value empty
// while a date is only partly typed, so a field can look filled while it is not. `fieldState` reads the box itself:
// `partial` = something typed but not a complete date/time yet.

export const INPUT =
  "mt-1.5 w-full rounded-xl border px-3 py-2 text-sm focus:outline-none focus:ring-1 " +
  "border-slate-300 focus:border-blue-500 focus:ring-blue-500";
export const INPUT_BAD = "border-rose-400 bg-rose-50/40 focus:border-rose-500 focus:ring-rose-500";
export const LABEL = "block text-sm font-medium text-slate-700";

/** value + whether the browser holds an unfinished entry (Safari / Chrome segmented date & time boxes) */
export function fieldState(e) {
  const el = e?.target;
  return { value: el?.value ?? "", partial: Boolean(el?.validity?.badInput) };
}

/** focus and scroll to the first field named in `missing` ([{ field, text }]) inside `root` */
export function focusFirst(root, missing) {
  const first = missing?.[0];
  if (!root || !first) return;
  const el = root.querySelector(`[data-field="${first.field}"]`);
  if (el) {
    el.focus?.();
    el.scrollIntoView?.({ block: "center", behavior: "smooth" });
  }
}

/** "HH:MM" → minutes, or null */
export const minutesOf = (t) => {
  const m = /^(\d{1,2}):(\d{2})/.exec(t || "");
  return m ? Number(m[1]) * 60 + Number(m[2]) : null;
};
