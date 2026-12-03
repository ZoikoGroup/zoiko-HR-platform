/**
 * Display metadata for the documents module (docs/new_docs/ZHR-DOCS-ARCH-001 §9). Labels are jurisdiction-neutral.
 */
import { AccessVisibility, DocumentStatus, RejectReason } from "./types";
import { formatDateTime } from "../../../utils/dateTime";

export const EXPIRY_SOON_DAYS = 30;
export const WAITING_DAYS_RED = 3;              // "waiting X days" turns red after this many days
export const MAX_UPLOAD_BYTES = 10 * 1024 * 1024;
export const EMPLOYEE_UPLOAD_EXTENSIONS = Object.freeze([".pdf", ".jpg", ".jpeg", ".png", ".doc", ".docx", ".xls", ".xlsx"]);

// tone: semantic colour family used by StatusChip (never the primary blue, which is reserved for actions)
export const STATUS_META = Object.freeze({
  [DocumentStatus.NOT_UPLOADED]: { label: "Not uploaded", tone: "slate" },
  [DocumentStatus.PENDING]: { label: "Pending approval", tone: "amber" },
  [DocumentStatus.APPROVED]: { label: "Approved", tone: "emerald" },
  [DocumentStatus.REJECTED]: { label: "Rejected", tone: "rose" },
  [DocumentStatus.REUPLOAD_REQUESTED]: { label: "Re-upload requested", tone: "orange" },
  [DocumentStatus.EXPIRED]: { label: "Expired", tone: "slate" },
  [DocumentStatus.SUPERSEDED]: { label: "Superseded", tone: "slate" },
  // employee-level summary statuses
  complete: { label: "Complete", tone: "emerald" },
  // BUG-20: "pending" here means the employee still has required files to upload (nothing waits on the admin), so it
  // reads the same as the "Missing documents" card instead of a bare "Pending".
  pending: { label: "Missing documents", tone: "amber" },
  needs_review: { label: "Needs review", tone: "violet" },
});

export const ACCESS_META = Object.freeze({
  [AccessVisibility.ADMIN_ONLY]: { label: "Admin only" },
  [AccessVisibility.ALL]: { label: "All employees" },
  [AccessVisibility.DEPARTMENTS]: { label: "Restricted" },
  [AccessVisibility.ROLES]: { label: "Restricted" },
  [AccessVisibility.EMPLOYEES]: { label: "Restricted" },
});

export const REJECT_REASONS = Object.freeze([
  { value: RejectReason.ILLEGIBLE, label: "Illegible or blurry" },
  { value: RejectReason.WRONG_DOCUMENT, label: "Wrong document" },
  { value: RejectReason.EXPIRED, label: "Document has expired" },
  { value: RejectReason.INCOMPLETE, label: "Incomplete (pages missing)" },
  { value: RejectReason.NAME_MISMATCH, label: "Name does not match" },
  { value: RejectReason.OTHER, label: "Other" },
]);

/** @param {string} status */
/** What an employee-level status means, for the chip's hover text in the Employee Documents list. */
export function employeeStatusHint(e) {
  const c = e?.completion || {};
  const left = Math.max((c.required || 0) - (c.approved || 0), 0);
  switch (e?.status) {
    case "complete": return "Every required document is uploaded and approved.";
    case "pending": return `Waiting for the employee to upload ${left || "some"} required document${left === 1 ? "" : "s"}. Nothing to approve yet.`;
    case "needs_review": return "Files are waiting for a decision in Approval Workflow.";
    case "expired": return "At least one approved document has expired and needs a new copy.";
    default: return undefined;
  }
}

export function statusMeta(status) {
  return STATUS_META[status] || { label: status ? String(status).replace(/_/g, " ") : "Unknown", tone: "slate" };
}

/** What to tell HR after a reminder request (QA R1-15 / R1-16): scheduled, sent (and what was left out), or nothing to send. */
export function reminderNotice(r) {
  if (!r) return "Reminder sent.";
  if (r.scheduled) return `Reminder scheduled for ${formatDateTime(r.scheduled_for)}.`;
  if (!r.sent) return r.reason || "Nothing is missing, so no reminder was sent.";
  const cooling = r.cooling_down?.length || 0;
  return cooling
    ? `Reminder sent. ${cooling} document${cooling === 1 ? " was" : "s were"} left out: already reminded about in the last 24 hours.`
    : "Reminder sent.";
}

/** The bulk Remind result as one sentence. */
export function bulkReminderNotice(r) {
  if (r?.scheduled) return `Reminders scheduled for ${r.scheduled} employee${r.scheduled === 1 ? "" : "s"}.`;
  const sent = `Reminders sent to ${r?.sent || 0} employee${r?.sent === 1 ? "" : "s"}`;
  if (!r?.skipped) return `${sent}.`;
  const why = r.skipped_why;                       // BUG-31: newer servers say why each person was skipped
  if (!why) return `${sent}; ${r.skipped} had nothing missing or were already reminded about those documents in the last 24 hours.`;
  const parts = [];
  if (why.nothing_to_fix) parts.push(`${why.nothing_to_fix} had nothing to upload or fix`);
  if (why.recently_reminded) parts.push(`${why.recently_reminded} ${why.recently_reminded === 1 ? "was" : "were"} already reminded in the last 24 hours`);
  if (why.self) parts.push("you can't remind yourself");
  if (why.other) parts.push(`${why.other} could not be reminded`);
  return `${sent}; skipped: ${parts.join(", ")}.`;
}
