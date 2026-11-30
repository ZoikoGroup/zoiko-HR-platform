// Leave section tabs: "Leave Policy" (hrOnly) is HR's (the API refuses managers), so a manager does not get a link to it.
import { getStoredUser } from "../service/api";

export function visibleLeaveTabs(items, user) {
  let role = "";
  try { role = String((user ?? getStoredUser())?.role?.value ?? (user ?? getStoredUser())?.role ?? "").toLowerCase(); } catch { role = ""; }
  return items.filter((i) => !i.hrOnly || role !== "manager");
}
