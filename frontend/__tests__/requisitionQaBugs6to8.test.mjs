/** Recruitment QA BUG-6…8: Requisition Health lists every department as thin bars with totals and a hover breakdown;
 *  the Job Requisitions Department filter offers every department; the row menu opens upward when there is no room. */
import "./support/setup-jsdom.mjs";
import { test, afterEach } from "node:test";
import assert from "node:assert/strict";
import React from "react";
import { MemoryRouter, Routes, Route, useLocation } from "react-router-dom";
import { render, screen, cleanup, act, fireEvent, within } from "@testing-library/react";

afterEach(() => cleanup());
const h = React.createElement;
const settle = async (n = 8) => { for (let i = 0; i < n; i++) await act(async () => { await new Promise((r) => setTimeout(r, 20)); }); };
const ok = async () => ({});

const ROWS = [
  { id: 1, title: "UI developers", status: "open", department: "UI developers", openings: 2, priority: "high", candidate_count: 1, created_at: "2026-12-07T10:00:00Z" },
  { id: 2, title: "Product Manager", status: "open", department: "Management", openings: 2, priority: "high", candidate_count: 0, created_at: "2026-12-04T10:00:00Z" },
];

function mockServices(t, insights) {
  t.mock.module("../src/service/hrService.js", { exports: {
    getRequisitions: async () => ({ items: structuredClone(ROWS), total: ROWS.length }),
    createRequisition: ok, updateRequisition: ok, deleteRequisition: ok, approveRequisition: ok, rejectRequisition: ok,
    submitRequisition: ok, holdRequisition: ok, resumeRequisition: ok, closeRequisition: ok, getCandidates: async () => ({ items: [] }),
    getDepartments: async () => ({ data: [{ id: 1, name: "engineering" }, { id: 2, name: "Management" }, { id: 3, name: "Marketing" },
      { id: 4, name: "UI developers" }, { id: 5, name: "Gone", is_active: false }] }),
    getRegions: async () => ({ currencies: [] }), getRecruitmentInsights: insights || (async () => ({ departments: ["Management", "UI developers"] })),
  } });
  t.mock.module("../src/service/recruitmentDocumentsService.js", { exports: { getRequisitionAuthorization: ok } });
  t.mock.module("../src/service/employee.js", { exports: { getEmployees: async () => ({ items: [] }) } });
}

function Where() { const l = useLocation(); return h("output", { "data-testid": "where" }, l.pathname + l.search); }
const health = (department, parts = {}) => ({ department, open: 0, in_progress: 0, filled: 0, pending: 0, on_hold: 0, ...parts });

test("BUG-6: every department is a thin bar with its total; hover explains it; a click opens its requisitions", async (t) => {
  mockServices(t, async () => ({ kpis: {}, requisition_health: [
    health("Management", { open: 1, pending: 1 }), health("Engineering", { filled: 1 }), health("Marketing"),
  ] }));
  const { default: Dashboard } = await import(`../src/modules/zoiko-hr/recruitment/dashboard.jsx?t=${Math.random()}`);
  render(h(MemoryRouter, { initialEntries: ["/zoiko-hr/recruitment"] },
    h(Routes, null, h(Route, { path: "/zoiko-hr/recruitment", element: h(Dashboard) }), h(Route, { path: "*", element: h(Where) }))));
  await settle();
  const chart = screen.getByTestId("requisition-health");
  const bars = within(chart).getAllByRole("button", { name: /requisitions? —/ });
  assert.deepEqual(bars.map((b) => b.getAttribute("aria-label").split(":")[0]), ["Management", "Engineering", "Marketing"]);
  assert.match(bars[0].getAttribute("aria-label"), /2 requisitions — 1 open, 1 pending approval/);
  assert.match(bars[2].getAttribute("aria-label"), /0 requisitions — no requisitions/);
  assert.ok(bars[0].querySelector(".h-2\\.5"), "a thin bar");
  assert.equal(bars[0].querySelector("[data-part='open']").style.width, "50%");
  assert.match(within(chart).getByLabelText("Legend").textContent, /Open1In progress0Pending approval1On hold0Filled1/);

  fireEvent.mouseEnter(bars[0]);
  const tip = screen.getByRole("tooltip");
  assert.match(tip.textContent, /Management/);
  assert.match(tip.textContent, /Open1/);
  fireEvent.mouseLeave(bars[0]);
  assert.equal(screen.queryByRole("tooltip"), null);

  fireEvent.click(bars[0]);
  await settle(2);
  assert.equal(screen.getByTestId("where").textContent, "/zoiko-hr/recruitment/job-requisitions?department=Management");
});

test("BUG-6: no active requisitions says so instead of an empty chart", async (t) => {
  mockServices(t, async () => ({ kpis: {}, requisition_health: [health("Marketing"), health("Sales")] }));
  const { default: Dashboard } = await import(`../src/modules/zoiko-hr/recruitment/dashboard.jsx?t=${Math.random()}`);
  render(h(MemoryRouter, null, h(Dashboard)));
  await settle();
  assert.equal(screen.queryByTestId("requisition-health"), null);
  assert.ok(screen.getByText("No active requisitions yet"));
  assert.ok(screen.getByText(/2 departments with nothing to hire for/));
});

test("BUG-7: the Department filter lists every active department, “All Departments” first; ?department= preselects", async (t) => {
  mockServices(t);
  const { default: Page } = await import(`../src/modules/zoiko-hr/recruitment/job-requisitions.jsx?t=${Math.random()}`);
  render(h(MemoryRouter, { initialEntries: ["/zoiko-hr/recruitment/job-requisitions?department=management"] }, h(Page)));
  await settle();
  const select = screen.getByLabelText("Department");
  assert.deepEqual([...select.options].map((o) => o.textContent), ["All Departments", "engineering", "Management", "Marketing", "UI developers"]);
  assert.equal(select.value, "Management", "the link's spelling is matched to the department's own");
  assert.ok(screen.getAllByText("Product Manager").length);
  assert.equal(screen.queryByText("UI developers", { selector: "a, button" }), null);
});

test("BUG-8: the row menu opens below when it fits, above when it does not, and is never cut off", async (t) => {
  mockServices(t);
  const mod = await import(`../src/modules/zoiko-hr/recruitment/job-requisitions.jsx?t=${Math.random()}`);
  assert.deepEqual(mod.placeMenu({ anchorTop: 100, anchorBottom: 130 }, 200, 800), { top: 134, up: false, maxHeight: undefined });
  assert.deepEqual(mod.placeMenu({ anchorTop: 700, anchorBottom: 730 }, 200, 800), { top: 496, up: true, maxHeight: undefined });
  assert.deepEqual(mod.placeMenu({ anchorTop: 150, anchorBottom: 180 }, 400, 300), { top: 8, up: true, maxHeight: 284 });
});

test("BUG-8: near the bottom of the window the menu is drawn above the button, on <body>, over the assistant", async (t) => {
  mockServices(t);
  const { default: Page } = await import(`../src/modules/zoiko-hr/recruitment/job-requisitions.jsx?t=${Math.random()}`);
  render(h(MemoryRouter, null, h(Page)));
  await settle();
  const button = screen.getByRole("button", { name: "Actions for UI developers" });
  button.getBoundingClientRect = () => ({ top: window.innerHeight - 40, bottom: window.innerHeight - 10, left: 900, right: 930, width: 30, height: 30 });
  const proto = Object.getOwnPropertyDescriptor(HTMLElement.prototype, "offsetHeight");
  Object.defineProperty(HTMLElement.prototype, "offsetHeight", { configurable: true, get() { return this.getAttribute("role") === "menu" ? 240 : 0; } });
  t.after(() => (proto ? Object.defineProperty(HTMLElement.prototype, "offsetHeight", proto) : delete HTMLElement.prototype.offsetHeight));
  fireEvent.click(button);
  await settle(2);
  const menu = screen.getByRole("menu");
  assert.equal(menu.parentElement, document.body);
  assert.equal(menu.dataset.placement, "above");
  assert.equal(menu.style.top, `${window.innerHeight - 40 - 4 - 240}px`);
  assert.equal(menu.style.visibility, "visible");
  assert.match(menu.className, /z-\[130\]/);
  fireEvent.click(within(menu).getByRole("menuitem", { name: /View details/ }));
  await settle(2);
  assert.equal(screen.queryByRole("menu"), null);
});
