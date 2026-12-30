// What a lifecycle event changed, as readable lines instead of raw data.
import { formatDate } from "./dateTime";

const LABELS = {
  start_date: "Starts", end_date: "Ends", new_end_date: "New end date", confirmation_date: "Confirmed from", salary: "New salary",
  last_working_date: "Last working day", final_settlement_date: "Final settlement", location: "New location", status: "Status",
  review_dates: "Reviews", next_review_dates: "Next reviews", objectives_summary: "Objectives", extension_reason: "Reason for extension",
  extension_objectives: "Objectives", final_meeting_date: "Final meeting", decision_reasons: "Reasons", exit_type: "Type of exit", case: "Exit case",
};
const words = (key) => { const t = String(key).replace(/_/g, " "); return t.charAt(0).toUpperCase() + t.slice(1); };
const isDate = (v) => typeof v === "string" && /^\d{4}-\d{2}-\d{2}(T|$)/.test(v);
const isBlank = (v) => v == null || v === "" || v === "None" || (Array.isArray(v) && v.length === 0);

function show(value) {
  if (isBlank(value)) return "";
  if (typeof value === "boolean") return value ? "Yes" : "No";
  if (isDate(value)) return formatDate(value);
  if (Array.isArray(value)) return value.map(show).filter(Boolean).join(", ");
  if (typeof value === "object") {
    if (value.date) return [value.label, show(value.date)].filter(Boolean).join(": ");
    return Object.entries(value).filter(([k, v]) => !/(^|_)ids?$|_by$/.test(k) && !isBlank(v)).map(([k, v]) => `${words(k)}: ${show(v)}`).join("; ");
  }
  return /^[a-z]+(_[a-z]+)+$/.test(String(value)) ? words(value) : String(value);
}

/** [{ label, value }] for the event's new values. Internal record numbers and empty values are left out. */
export function lifecycleDetails(newValue) {
  if (!newValue || typeof newValue !== "object") return [];
  return Object.entries(newValue)
    .filter(([key]) => !/(^|_)ids?$|_by$/.test(key))
    .map(([key, value]) => ({ label: LABELS[key] || words(key), value: show(value) }))
    .filter((line) => line.value);
}
