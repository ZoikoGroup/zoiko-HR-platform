/**
 * utils/notificationType.js
 * -------------------------
 * The icon and label shown next to a notification, by its notification_type (A5). Unknown types fall back to a bell.
 */
import { knownRoutePaths } from "../lib/prefetch";
import { ROLE_DEFAULT_REDIRECT } from "../config/roles";
import { Bell, CalendarCheck, Clock, Receipt, Plane, FileText, ClipboardList, TrendingUp, ShieldCheck, Info, Package } from "lucide-react";

const TYPES = {
  leave: { icon: CalendarCheck, label: "Leave" },
  attendance: { icon: Clock, label: "Attendance" },
  expense: { icon: Receipt, label: "Expenses" },
  travel: { icon: Plane, label: "Travel" },
  document: { icon: FileText, label: "Documents" },
  onboarding: { icon: ClipboardList, label: "Onboarding" },
  performance: { icon: TrendingUp, label: "Performance" },
  approval: { icon: ShieldCheck, label: "Approvals" },
  asset: { icon: Package, label: "Assets" },
  reminder: { icon: ClipboardList, label: "Your work" },
  info: { icon: Info, label: "Information" },
};

export function notificationTypeMeta(type) {
  return TYPES[String(type || "").toLowerCase()] || { icon: Bell, label: "Notification" };
}

/** Only in-app paths are followed; anything else (an external URL, "javascript:") is ignored. */
export function safeNotificationLink(link) {
  return typeof link === "string" && link.startsWith("/") && !link.startsWith("//") ? link : null;
}

// Links older notifications still carry for pages that moved or never existed.
const LEGACY_LINKS = {
  "/zoiko-hr/dashboard": null,                    // null = the reader's own home page
  "/dashboard": null,
  "/employee/attendance": "/employee/ess/attendance",
  "/employee/dashboard": "/employee/ess",
};

const toPattern = (route) => new RegExp(`^${route.replace(/[.*+?^${}()|[\]\\]/g, "\\$&").replace(/:[A-Za-z_]+/g, "[^/]+")}/?$`);
let patternsFor = null, patterns = [];

function isKnownPage(path, routes) {
  if (patternsFor !== routes.length) { patterns = routes.map(toPattern); patternsFor = routes.length; }
  return patterns.some((re) => re.test(path));
}

/**
 * Where a notification's "Open" goes. A link to a page that exists is kept (with its ?query). A link to a moved or
 * missing page goes to its new place, else to the nearest page above it ("/zoiko-hr/leave/old" → "/zoiko-hr/leave"),
 * else to the reader's home page — never to "Page not found". Unsafe links (external, "javascript:") give null.
 */
export function resolveNotificationLink(link, role) {
  const safe = safeNotificationLink(link);
  if (!safe) return null;
  const routes = knownRoutePaths();
  if (!routes.length) return safe;                  // routes not registered yet (tests, very first paint): keep as sent
  const [path, rest = ""] = safe.split(/(?=[?#])/);
  const clean = path.length > 1 ? path.replace(/\/+$/, "") : path;
  if (isKnownPage(clean, routes)) return safe;
  const home = ROLE_DEFAULT_REDIRECT[role] || "/";
  if (clean in LEGACY_LINKS) return (LEGACY_LINKS[clean] || home) + (LEGACY_LINKS[clean] ? rest : "");
  const parts = clean.split("/").filter(Boolean);
  while (parts.length > 1) {
    parts.pop();
    const up = `/${parts.join("/")}`;
    if (isKnownPage(up, routes)) return up;
  }
  return home;
}
