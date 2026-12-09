/**
 * utils/leaveStatusNotice.js
 * --------------------------
 * BUG-29: the employee's leave list already refreshes on its own, so a decision appears without logging out. This turns
 * the status change itself into a clear, dismissible notice: one per decision (a second decision with a new review
 * timestamp is a new notice), remembered once acknowledged so polling or a remount cannot bring it back.
 */

import { formatDate } from "./dateTime";

const ACK_PREFIX = "zoiko-leave-status-ack:";

export const STATUS_NOTICE_STATUSES = ["approved", "rejected"];

export function decisionStatus(request) {
  return String(request?.status ?? "").toLowerCase();
}

/** Stable per decision: same request id + outcome + review timestamp. Editing the dates or polling keeps the same key. */
export function decisionKey(request) {
  const stamp = request?.reviewed_at || request?.decided_at || request?.updated_at || "";
  return `${request?.id ?? ""}:${decisionStatus(request)}:${stamp}`;
}

/** The statuses keyed by request id, for comparing the previous poll with the current one. */
export function statusMap(requests = []) {
  const map = new Map();
  for (const r of Array.isArray(requests) ? requests : []) {
    if (r?.id != null) map.set(String(r.id), decisionStatus(r));
  }
  return map;
}

/**
 * Requests whose status changed to approved/rejected since `previous`. A request that is new to the list is not a
 * change: on the first load the page should not shout about decisions that were made before it opened.
 */
export function findStatusChanges(previous, requests = []) {
  const before = previous instanceof Map ? previous : new Map(Object.entries(previous || {}));
  return (Array.isArray(requests) ? requests : []).filter((r) => {
    const status = decisionStatus(r);
    if (!STATUS_NOTICE_STATUSES.includes(status)) return false;
    const old = before.get(String(r?.id));
    return old !== undefined && String(old).toLowerCase() !== status;
  });
}

export function decisionNoticeText(request) {
  const period = request?.start_date
    ? `${formatDate(request.start_date)}${request.end_date && request.end_date !== request.start_date ? ` → ${formatDate(request.end_date)}` : ""}`
    : "your requested dates";
  return decisionStatus(request) === "approved"
    ? `Your leave request for ${period} was approved.`
    : `Your leave request for ${period} was not approved.`;
}

function store() {
  try {
    return typeof localStorage === "undefined" ? null : localStorage;
  } catch {
    return null;
  }
}

export function isAcknowledged(request) {
  const s = store();
  if (!s) return false;
  try { return s.getItem(ACK_PREFIX + decisionKey(request)) === "1"; } catch { return false; }
}

export function acknowledgeDecision(request) {
  const s = store();
  if (!s) return;
  try { s.setItem(ACK_PREFIX + decisionKey(request), "1"); } catch { /* storage full or blocked: the notice still clears */ }
}
