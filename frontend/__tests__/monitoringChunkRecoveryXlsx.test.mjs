/** Sentry scrubbing, chunk-load recovery after a deploy, the maintained SheetJS build, and the security headers. */
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

const read = (p) => readFileSync(new URL(`../${p}`, import.meta.url), "utf8");

test("scrubEvent drops auth headers, cookies, bodies, tokens and e-mails", async () => {
  const { scrubEvent, scrubBreadcrumb } = await import("../src/lib/monitoring.js");
  const out = scrubEvent({
    message: "failed for jane.doe@example.com",
    user: { id: 7, email: "jane.doe@example.com", ip_address: "1.2.3.4" },
    request: {
      url: "https://app.example.com/onboarding-portal/AbCdEfGhIjKlMnOpQrStUvWxYz012345?token=secret&tab=1",
      headers: { Authorization: "Bearer eyJabc.def.ghi", Cookie: "a=b", "User-Agent": "UA" },
      cookies: { a: "b" },
      data: { password: "x" },
    },
    exception: { values: [{ type: "Error", value: "Bearer abc.def for bob@corp.io" }] },
    breadcrumbs: [{ category: "fetch", data: { url: "/auth/refresh?refresh_token=zzz", Authorization: "Bearer q" } }],
  });
  const text = JSON.stringify(out);
  assert.ok(!/example\.com"|jane\.doe|bob@corp|secret|eyJabc|zzz|a=b|1\.2\.3\.4/.test(text.replace("https://app.example.com", "")), text);
  assert.deepEqual(out.user, { id: 7 });
  assert.equal(out.request.headers.Authorization, undefined);
  assert.equal(out.request.headers["User-Agent"], "UA");
  assert.equal(out.request.cookies, undefined);
  assert.equal(out.request.data, undefined);
  assert.match(out.request.url, /\/onboarding-portal\/\[id\]\?token=\[Filtered\]&tab=1$/);
  assert.equal(out.breadcrumbs[0].data.Authorization, "[Filtered]");
  assert.equal(scrubBreadcrumb({ message: "hi a@b.co" }).message, "hi [email]");
});

test("reportError is a no-op when no DSN was configured", async () => {
  const { reportError, initMonitoring } = await import("../src/lib/monitoring.js");
  assert.doesNotThrow(() => reportError(new Error("x")));
  assert.equal(await initMonitoring({}), false);
});

test("chunk-load errors are recognised and reload at most once a minute", async () => {
  const { isChunkLoadError, reloadOnceForNewDeploy } = await import("../src/lib/chunkRecovery.js");
  assert.ok(isChunkLoadError(new TypeError("Failed to fetch dynamically imported module: https://x/assets/a-1.js")));
  assert.ok(isChunkLoadError(new TypeError("Importing a module script failed.")));
  assert.ok(isChunkLoadError(new Error("error loading dynamically imported module")));
  assert.ok(!isChunkLoadError(new Error("Cannot read properties of undefined")));

  const store = new Map();
  let reloads = 0;
  globalThis.window = {
    sessionStorage: { getItem: (k) => store.get(k) ?? null, setItem: (k, v) => store.set(k, v) },
    location: { reload: () => { reloads += 1; } },
  };
  try {
    assert.equal(reloadOnceForNewDeploy(), true);
    assert.equal(reloadOnceForNewDeploy(), false);   // a second failure right after the reload shows the error instead
    assert.equal(reloads, 1);
  } finally {
    delete globalThis.window;
  }
});

test("main.jsx installs chunk recovery and only starts Sentry when a DSN is set", () => {
  const main = read("src/main.jsx");
  assert.match(main, /installChunkRecovery\(\)/);
  assert.match(main, /if \(import\.meta\.env\.VITE_SENTRY_DSN\) initMonitoring\(\)/);
  const boundary = read("src/components/ErrorBoundary.jsx");
  assert.match(boundary, /reportError\(error/);
  assert.match(boundary, /isChunkLoadError\(error\)/);
});

test("xlsx is the maintained SheetJS build and still round-trips a workbook", async () => {
  const pkg = JSON.parse(read("package.json"));
  assert.match(pkg.dependencies.xlsx, /cdn\.sheetjs\.com\/xlsx-0\.20\.\d+/);
  const XLSX = await import("xlsx");
  assert.match(XLSX.version, /^0\.20\./);
  const ws = XLSX.utils.aoa_to_sheet([["Name", "Date"], ["New Year", "2027-01-01"]]);
  const wb = XLSX.utils.book_new();
  XLSX.utils.book_append_sheet(wb, ws, "Holidays");
  const buf = XLSX.write(wb, { type: "array", bookType: "xlsx" });
  const { parseHolidayFile } = await import("../src/utils/holidayImport.js");
  const rows = await parseHolidayFile({ name: "h.xlsx", arrayBuffer: async () => buf });
  assert.equal(rows.length, 1);
});

test("security headers are defined once for nginx and mirrored in vercel.json", () => {
  const snippet = read("nginx-security-headers.conf");
  for (const h of ["Content-Security-Policy", "Strict-Transport-Security", "X-Content-Type-Options", "X-Frame-Options", "Referrer-Policy", "Permissions-Policy"]) {
    assert.match(snippet, new RegExp(`add_header ${h} .* always;`));
  }
  assert.match(snippet, /connect-src 'self' \$\{API_ORIGIN\}/);
  assert.match(snippet, /frame-ancestors 'none'/);
  assert.ok(!/unsafe-eval/.test(snippet));
  // Every location with its own add_header must include the snippet again (nginx does not merge add_header lists).
  const tpl = read("nginx.conf.template");
  const locations = tpl.split(/\n\s*location /).slice(1);
  for (const loc of locations) {
    if (/add_header/.test(loc)) assert.match(loc, /include \/etc\/nginx\/conf\.d\/snippets\/security-headers\.conf;/);
  }
  const vercel = JSON.parse(read("vercel.json"));
  const all = vercel.headers.find((h) => h.source === "/(.*)").headers.map((h) => h.key);
  for (const h of ["Content-Security-Policy", "Strict-Transport-Security", "X-Content-Type-Options", "X-Frame-Options", "Referrer-Policy", "Permissions-Policy"]) {
    assert.ok(all.includes(h), h);
  }
});
