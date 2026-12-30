// Leave section tabs: "Leave Policy" (hrOnly) is HR's (the API refuses managers), so a manager does not get a link to it.
import { getStoredUser } from "../service/api";

function roleOf(user) {
  try { return String((user ?? getStoredUser())?.role?.value ?? (user ?? getStoredUser())?.role ?? "").toLowerCase(); } catch { return ""; }
}

export function visibleLeaveTabs(items, user) {
  const role = roleOf(user);
  return items.filter((i) => !i.hrOnly || role !== "manager");
}

// Moving or deleting someone's leave is HR's; a manager approves or rejects their own team's requests.
export const canChangeLeave = (user) => roleOf(user) !== "manager";

// Nobody decides their own request: a manager's own leave goes to HR.
export function canDecideLeave(row, user) {
  const me = user ?? getStoredUser();
  return canChangeLeave(me) || String(row?.employee_id) !== String(me?.id);
}
