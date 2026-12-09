/** Attendance QA BUG-46: cards have a solid border and spacing; the 7-day trend's bars have a height to grow into. */
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync, readdirSync } from "node:fs";

const dir = new URL("../src/modules/zoiko-hr/attendance/", import.meta.url);

test("attendance cards use a visible border, not the near-white one", () => {
  const files = readdirSync(dir).filter((f) => f.endsWith(".jsx")).map((f) => readFileSync(new URL(f, dir), "utf8"));
  for (const src of files) assert.doesNotMatch(src, /rounded-2xl border border-gray-100(?![\/\w])/);
  assert.ok(files.some((s) => s.includes("rounded-2xl border border-slate-200")));
});

test("the dashboard trend bars sit in a column that has the chart's height", () => {
  const src = readFileSync(new URL("dashboard.jsx", dir), "utf8");
  assert.match(src, /className="flex-1 h-full min-w-0 flex flex-col items-center justify-end gap-2 group"/);
  assert.match(src, /className="flex gap-0\.5 w-full flex-1 min-h-0 items-end relative" data-testid="attendance-trend-bars"/);
  assert.match(src, /gap-6 lg:gap-7/);
});

test("BUG-47: the Today tiles give every label the same height, so headings and numbers line up", () => {
  const src = readFileSync(new URL("components/TodayPanel.jsx", dir), "utf8");
  assert.match(src, /<dt className="min-h-\[2rem\] text-\[11px\] font-bold uppercase leading-4/);
  assert.match(src, /<dd className=\{`mt-auto pt-1 text-2xl font-black leading-8/);
});
