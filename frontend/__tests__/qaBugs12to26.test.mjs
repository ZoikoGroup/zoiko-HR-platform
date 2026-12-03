/** QA bugs 12, 22–26 (2026-12-03): refresh feedback, whole-card links, clickable summary cards, approval cards that fit
 * beside the preview, and a success message that goes away by itself. */
import "./support/setup-jsdom.mjs";
import { test, afterEach } from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import React from "react";
import { render, screen, cleanup, act, fireEvent } from "@testing-library/react";

afterEach(() => cleanup());
const h = React.createElement;
const wait = (ms) => act(async () => { await new Promise((r) => setTimeout(r, ms)); });

test("BUG-12: Refresh shows it is refreshing for a moment, then confirms Updated", async () => {
  const { default: RefreshButton } = await import("../src/components/RefreshButton.jsx");
  let calls = 0;
  render(h(RefreshButton, { onRefresh: () => { calls += 1; return Promise.resolve(); } }));
  fireEvent.click(screen.getByRole("button", { name: /Refresh/ }));
  assert.equal(calls, 1);
  const busy = screen.getByRole("button", { name: /Refreshing/ });
  assert.equal(busy.disabled, true, "no double refresh while it runs");
  assert.ok(screen.getByRole("status").textContent.includes("Refreshing"));
  await wait(100);                                  // the reload settles
  await wait(900);                                   // the minimum spin passes
  assert.ok(screen.getByRole("button", { name: /Updated/ }), "a fast reload is still visible, then confirmed");
  await wait(2300);
  assert.ok(screen.getByRole("button", { name: /^Refresh$/ }));
  assert.equal(screen.queryByRole("status"), null, "nothing left announced");
});

test("BUG-12: the employee Documents tabs and Approval Workflow use the refresh with feedback", () => {
  for (const f of ["src/pages/Peoples/Employees/Documents/Employee_MyFiles.jsx", "src/pages/Peoples/Employees/Documents/Employee_DocumentsToAction.jsx",
    "src/pages/Peoples/Employees/Documents/Employee_CompanyDocuments.jsx", "src/modules/zoiko-hr/documents/approvals/ApprovalWorkflowPage.jsx"]) {
    assert.match(fs.readFileSync(f, "utf8"), /<RefreshButton /, f);
  }
});

test("BUG-22: a whole document card opens its container (a stretched link), the reminder button stays on top", () => {
  const src = fs.readFileSync("src/modules/zoiko-hr/documents/employee-documents/EmployeeDocumentCategoriesPage.jsx", "utf8");
  assert.match(src, /after:absolute after:inset-0/);
  assert.match(src, /group relative flex cursor-pointer/);
  assert.match(src, /relative z-10 inline-flex items-center gap-1\.5 self-start/);
});

test("BUG-23: the pending-requests card opens where the waiting requests are", async () => {
  const { pendingTarget } = await import("../src/utils/essDashboard.js");
  assert.equal(pendingTarget({ leaves: [{ status: "pending" }] }), "/employee/leaves/history");
  assert.equal(pendingTarget({ trips: [{ status: "submitted" }] }), "/employee/travel/requests");
  assert.equal(pendingTarget({ claims: [{ status: "pending" }] }), "/employee/travel/expenses");
  assert.equal(pendingTarget({}), "/employee/leaves/history");
  const src = fs.readFileSync("src/pages/Peoples/Employees/ESS/Employee_EssDashboard.jsx", "utf8");
  for (const to of ['navigate("/employee/leaves")', 'navigate("/employee/ess/attendance")', "navigate(pendingTarget(", 'navigate("/employee/leaves/calendar")']) {
    assert.ok(src.includes(to), to);
  }
});

test("BUG-24: an approval card lays itself out by its own width, buttons wrap and never squeeze", () => {
  const src = fs.readFileSync("src/modules/zoiko-hr/documents/components/ApprovalRow.jsx", "utf8");
  assert.match(src, /@container/);
  assert.match(src, /@\[640px\]:flex-row/);
  assert.doesNotMatch(src, /sm:flex-row/, "the screen width no longer decides");
  assert.match(src, /line-clamp-2 min-w-0 break-words/, "a long title wraps instead of being cut");
});

test("BUG-26: a summary card can be a button that opens what it counts", async () => {
  const { default: StatCard } = await import("../src/components/employee/StatCard.jsx");
  let opened = 0;
  render(h(StatCard, { label: "Completed", value: 2, sub: "Courses finished", onClick: () => { opened += 1; }, ariaLabel: "Open completed courses" }));
  fireEvent.click(screen.getByRole("button", { name: "Open completed courses" }));
  assert.equal(opened, 1);
  cleanup();
  render(h(StatCard, { label: "Courses", value: 3 }));
  assert.equal(screen.queryByRole("button"), null, "without onClick it stays a plain card");
});

test("BUG-26: Completed / In progress open the Courses tab filtered by the same rule as their counts", async (t) => {
  const { default: LearnerCourses } = await import("../src/pages/Peoples/Employees/Learning/LearnerCourses.jsx");
  const courses = [{ id: 1, course_name: "Safety" }, { id: 2, course_name: "Excel" }, { id: 3, course_name: "Ethics" }];
  const status = { 1: "completed", 2: "in_progress", 3: "not_started" };
  render(h(LearnerCourses, { courses, statusOf: (c) => status[c.id], initialStatus: "completed" }));
  assert.ok(screen.getByText("Safety"));
  assert.equal(screen.queryByText("Excel"), null);
  fireEvent.click(screen.getByRole("tab", { name: "In progress" }));
  assert.ok(screen.getByText("Excel"));
  assert.equal(screen.queryByText("Safety"), null);
  fireEvent.click(screen.getByRole("tab", { name: "All" }));
  assert.ok(screen.getByText("Ethics"));
  const dash = fs.readFileSync("src/pages/Peoples/Employees/Learning/LearnerDashboard.jsx", "utf8");
  assert.ok(dash.includes('onOpenTab("courses", "completed")') && dash.includes('onOpenTab("assessments")'));
});

test("BUG-25: My Performance success messages close by themselves and have a close button", () => {
  const src = fs.readFileSync("src/pages/Peoples/Employees/Performance/Employee_MyPerformance.jsx", "utf8");
  assert.match(src, /const NOTICE_MS = 4000/);
  assert.match(src, /if \(!notice\?\.ok\) return undefined/, "an error stays until it is closed");
  assert.match(src, /aria-label="Dismiss message"/);
});
