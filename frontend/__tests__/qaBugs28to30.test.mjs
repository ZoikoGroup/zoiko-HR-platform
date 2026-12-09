/**
 * QA bugs 28–30 (2026-12-09): the Monthly Trend keeps rejected leave in its own series; an employee sees a clear
 * decision notice without logging out (and it goes away once acknowledged); the admin attendance drawer carries the
 * same net hours / break times / readable history as My Attendance.
 */
import "./support/setup-jsdom.mjs";
import { test } from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";

const read = (p) => fs.readFileSync(p, "utf8");

test("BUG-28: the monthly series fills quiet months and keeps approved / pending / rejected apart", async () => {
  const { buildMonthlySeries, trendScale, trendTotals } = await import("../src/modules/zoiko-hr/leave/reportTrend.js");
  const series = buildMonthlySeries([
    { year: 2026, month: 1, count: 2, approved: 1, pending: 1, rejected: 0 },
    { year: 2026, month: 3, count: 2, approved: 0, pending: 0, rejected: 2 },
  ]);
  assert.deepEqual(series.map((m) => m.label), ["Jan", "Feb", "Mar"], "February is present with zeros, not skipped");
  assert.deepEqual(series[1], { year: 2026, month: 2, count: 0, approved: 0, pending: 0, rejected: 0, label: "Feb", plotted: 0 });
  assert.equal(series[2].rejected, 2);
  assert.equal(series[2].plotted, 2);
  assert.equal(trendScale(series), 2);
  assert.deepEqual(trendTotals(series), { approved: 1, pending: 1, rejected: 2, requests: 4 });

  const across = buildMonthlySeries([{ year: 2025, month: 12, count: 1, approved: 1 },
    { year: 2026, month: 1, count: 1, rejected: 1 }]);
  assert.deepEqual(across.map((m) => m.label), ["Dec 25", "Jan 26"], "a range across years names the year");

  const empty = buildMonthlySeries([], new Date(2026, 11, 9));
  assert.equal(empty.length, 6);
  assert.equal(empty.at(-1).label, "Dec");
  assert.ok(empty.every((m) => m.approved === 0 && m.pending === 0 && m.rejected === 0));
});

test("BUG-28: the report draws all three outcomes and its Rejected card is the real rejected count", () => {
  const src = read("src/modules/zoiko-hr/leave/reports.jsx");
  assert.match(src, /buildMonthlySeries\(stats\.monthly_trend\)/);
  assert.match(src, /stats\.rejected_requests/);
  assert.doesNotMatch(src, /m\.requests - m\.approved/, "rejected is no longer total minus approved");
  assert.match(src, /key: "pending", label: "Pending"/);
  assert.match(src, /key: "rejected", label: "Rejected", dot: "bg-rose-500"/);
  assert.match(src, /data-series-toggle=\{s\.key\}/);
  assert.match(src, /aria-pressed=\{visible\}/);
  assert.match(src, /trendScale\(reportData\.monthlyTrend\)/, "hiding a series must not change the scale");
  assert.match(src, /approved, \$\{m\.pending\} pending, \$\{m\.rejected\} rejected/);
});

test("BUG-29: a status change becomes one notice; acknowledging it keeps it gone", async () => {
  const {
    acknowledgeDecision, decisionKey, decisionNoticeText, findStatusChanges, isAcknowledged, statusMap,
  } = await import("../src/utils/leaveStatusNotice.js");
  const pending = { id: 7, status: "pending", start_date: "2026-12-01", end_date: "2026-12-02", reviewed_at: null };
  const approved = { ...pending, status: "approved", reviewed_at: "2026-12-09T10:00:00Z" };

  assert.deepEqual(findStatusChanges(statusMap([pending]), [approved]).map((r) => r.id), [7]);
  assert.deepEqual(findStatusChanges(statusMap([approved]), [approved]), [], "polling the same status is not a new notice");
  assert.deepEqual(findStatusChanges(statusMap([]), [approved]), [], "the first load does not shout about older decisions");
  assert.deepEqual(findStatusChanges(statusMap([{ id: 7, status: "rejected" }]), [pending]), [], "pending is not a decision");

  const laterDecision = { ...approved, reviewed_at: "2026-12-10T10:00:00Z" };
  assert.notEqual(decisionKey(approved), decisionKey(laterDecision), "a second decision is a new notice");
  assert.equal(decisionKey(approved), decisionKey({ ...approved }), "polling keeps the same key");

  assert.match(decisionNoticeText(approved), /01 Dec 2026 → 02 Dec 2026 was approved/);
  assert.match(decisionNoticeText({ ...approved, status: "rejected" }), /was not approved/);

  localStorage.removeItem("zoiko-leave-status-ack:" + decisionKey(approved));
  assert.equal(isAcknowledged(approved), false);
  acknowledgeDecision(approved);
  assert.equal(isAcknowledged(approved), true);

  const page = read("src/pages/Peoples/Employees/Leaves/Employee_MyLeaveDashboard.jsx");
  assert.match(page, /data-testid="leave-status-notice"/);
  assert.match(page, /role="status" aria-live="polite"/);
  assert.match(page, /findStatusChanges\(previous, history\)/);
  assert.match(page, /acknowledgeDecision\(request\)/);
  assert.match(page, /Dismiss leave status update for request/);
  assert.doesNotMatch(page, /reload the page|log in again to see/i);

  const service = read("../backend/app/modules/hr/service.py");
  assert.match(service, /previous_status != getattr\(decision, "value", decision\)/,
    "saving an already-decided leave must not notify twice");
});

test("BUG-30: the admin drawer shows net worked time, break ranges and readable values like My Attendance", () => {
  const drawer = read("src/modules/zoiko-hr/attendance/components/AuditTrailDrawer.jsx");
  assert.match(drawer, /useAttendanceRecord\(record\?\.id\)/);
  assert.match(drawer, /data-testid="attendance-day-summary"/);
  assert.match(drawer, /Worked \(net\)/);
  assert.match(drawer, /formatMinutes\(d\.worked_minutes\)/);
  assert.match(drawer, /Break times/);
  assert.match(drawer, /timeIn\(instant, tz\)/);
  assert.match(drawer, /STATUS\[v\]/);
  assert.match(drawer, /SOURCE_LABEL\[v\]/);
  assert.match(drawer, /if \(DURATION_FIELDS\.has\(key\)\) return formatMinutes\(v\)/);
  assert.match(drawer, /dayOffset\(d\.check_out_at, d\.date, tz\)/);

  const table = read("src/modules/zoiko-hr/attendance/daily-records.jsx");
  assert.match(table, />Worked \(net\)</);
  assert.match(table, />Breaks</);
});

test("BUG-28 (review): the trend's bars take the chart's height, so they are bars, not 4px slivers", () => {
  const src = fs.readFileSync("src/modules/zoiko-hr/leave/reports.jsx", "utf8");
  assert.match(src, /className="flex-1 h-full min-w-0 flex flex-col items-center justify-end gap-1"/);
  assert.match(src, /className="w-full flex flex-1 min-h-0 flex-col items-center justify-end" data-testid="trend-stack"/);
});

test("BUG-45: the leave report cards open the requests behind them; the list reads ?status=", () => {
  const src = fs.readFileSync("src/modules/zoiko-hr/leave/reports.jsx", "utf8");
  assert.match(src, /"Rejected": "\/zoiko-hr\/leave\/requests\?status=rejected"/);
  assert.match(src, /"Approval Rate": "\/zoiko-hr\/leave\/requests\?status=approved"/);
  assert.match(src, /const Box = to \? NavLink : "div";/);
  const list = fs.readFileSync("src/modules/zoiko-hr/leave/leave-requests.jsx", "utf8");
  assert.match(list, /new URLSearchParams\(window\.location\.search\)\.get\("status"\)/);
});
