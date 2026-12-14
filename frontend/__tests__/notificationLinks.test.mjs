/** A notification never opens "Page not found": a link to a moved or missing page goes to its new place, the nearest
 * page above it, or the reader's home page. Also: every page link the server writes into a notification is a real page. */
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync, readdirSync, statSync } from "node:fs";
import { join } from "node:path";
import { registerRoutes } from "../src/lib/prefetch.js";
import { resolveNotificationLink } from "../src/utils/notificationType.js";

const portal = readFileSync(new URL("../src/routes/PortalApp.jsx", import.meta.url), "utf8");
const routeKeys = [...portal.matchAll(/^\s*"(\/[^"]*)"\s*:/gm)].map((m) => m[1]);

test("links resolve to real pages", () => {
  registerRoutes(Object.fromEntries(routeKeys.map((k) => [k, null])));
  assert.equal(resolveNotificationLink("/zoiko-hr/leave/requests?request=4", "hr_admin"), "/zoiko-hr/leave/requests?request=4");
  assert.equal(resolveNotificationLink("/zoiko-hr/documents/employees/12", "admin"), "/zoiko-hr/documents/employees/12");
  assert.equal(resolveNotificationLink("/zoiko-hr/dashboard", "admin"), "/organization-admin/dashboard");
  assert.equal(resolveNotificationLink("/zoiko-hr/dashboard", "hr_admin"), "/hr-admin/dashboard");
  assert.equal(resolveNotificationLink("/employee/attendance", "employee"), "/employee/ess/attendance");
  assert.equal(resolveNotificationLink("/zoiko-hr/leave/no-such-page", "hr_admin"), "/zoiko-hr/leave");
  assert.equal(resolveNotificationLink("/totally/unknown", "employee"), "/employee/ess");
  assert.equal(resolveNotificationLink("https://evil.example", "employee"), null);
  assert.equal(resolveNotificationLink("//evil.example", "employee"), null);
});

test("every page link the server puts in a notification or email is a real page", () => {
  const pats = routeKeys.map((r) => new RegExp(`^${r.replace(/:[A-Za-z_]+/g, "[^/]+")}/?$`));
  const backend = new URL("../../backend/app/", import.meta.url).pathname.replace(/^\/([A-Za-z]:)/, "$1");
  const files = [];
  const walk = (d) => readdirSync(d).forEach((n) => { const p = join(d, n); statSync(p).isDirectory() ? walk(p) : p.endsWith(".py") && files.push(p); });
  walk(backend);
  const bad = [];
  const linkish = /(?:link|href|_LINK|app_url|button_url_path|url_path)\s*[=(:]\s*f?["'](\/(?:zoiko-hr|employee|organization-admin|hr-admin|super-admin)\/?[^"'\s]*)["']/g;
  for (const f of files) {
    const src = readFileSync(f, "utf8");
    for (const m of src.matchAll(linkish)) {
      if (m[1].includes("...")) continue;                       // a docstring example
      const path = m[1].split(/[?#]/)[0].replace(/\{[^}]*\}/g, "X");
      if (!pats.some((re) => re.test(path))) bad.push(`${m[1]}  (${f.split(/[\\/]backend[\\/]/)[1]})`);
    }
  }
  assert.deepEqual(bad, []);
});
