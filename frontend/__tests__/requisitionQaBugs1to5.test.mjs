/** Recruitment QA BUG-1…5: create a department from the requisition form, no past start dates, the assistant launcher
 *  keeps table actions clear, success messages close themselves, and the dashboard Refresh says how it went. */
import "./support/setup-jsdom.mjs";
import { test, afterEach } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import React from "react";
import { MemoryRouter } from "react-router-dom";
import { render, screen, cleanup, act, fireEvent, within } from "@testing-library/react";

afterEach(() => cleanup());
const h = React.createElement;
const settle = async (n = 8) => { for (let i = 0; i < n; i++) await act(async () => { await new Promise((r) => setTimeout(r, 20)); }); };
const ok = async () => ({});

const ROWS = [{ id: 9, title: "UI developers", status: "pending", department: "Engineering", location: "Bengaluru", openings: 2,
  priority: "high", candidate_count: 0, created_at: "2026-12-07T10:00:00Z" }];

function mockServices(t, calls, over = {}) {
  t.mock.module("../src/service/hrService.js", { exports: {
    getRequisitions: async () => ({ items: structuredClone(ROWS), total: ROWS.length }),
    createRequisition: ok, updateRequisition: ok, deleteRequisition: ok, rejectRequisition: ok, submitRequisition: ok,
    approveRequisition: async (id) => { calls.approved.push(id); return {}; },
    holdRequisition: ok, resumeRequisition: ok, closeRequisition: ok, getCandidates: async () => ({ items: [] }),
    getDepartments: async () => ({ data: [{ id: 1, name: "Engineering", code: "ENG" }, { id: 2, name: "Marketing", code: "MKT" }] }),
    createDepartment: over.createDepartment || (async (p) => { calls.created.push(p); return { data: { id: 3, name: p.name, code: p.code } }; }),
    getRegions: async () => ({ currencies: [] }), getRecruitmentInsights: over.insights || (async () => ({ kpis: {} })),
  } });
  t.mock.module("../src/service/recruitmentDocumentsService.js", { exports: { getRequisitionAuthorization: ok } });
  t.mock.module("../src/service/employee.js", { exports: { getEmployees: async () => ({ items: [] }) } });
}

async function openNewForm(t, calls, over) {
  mockServices(t, calls, over);
  const { default: Page } = await import(`../src/modules/zoiko-hr/recruitment/job-requisitions.jsx?t=${Math.random()}`);
  render(h(MemoryRouter, null, h(Page)));
  await settle();
  fireEvent.click(screen.getAllByRole("button", { name: /New Requisition/ })[0]);
  await settle();
  return screen.getByRole("dialog", { name: /requisition/i });
}

test("BUG-1: the Department dropdown offers “+ Create new department”, and the new one is chosen", async (t) => {
  const calls = { created: [], approved: [] };
  await openNewForm(t, calls);
  const select = document.getElementById("req-department");
  assert.ok([...select.options].some((o) => o.textContent === "+ Create new department"));
  fireEvent.change(select, { target: { value: "__create_department__" } });
  await settle(2);
  const dialog = screen.getByRole("dialog", { name: "Create new department" });
  assert.equal(select.value, "", "choosing the create option does not put it in the form");

  // a name the organization already has is not created twice
  fireEvent.change(within(dialog).getByLabelText(/Department name/), { target: { value: "marketing" } });
  assert.match(within(dialog).getByRole("status").textContent, /“Marketing” already exists/);
  assert.equal(within(dialog).getByRole("button", { name: /Create department/ }).disabled, true);

  fireEvent.change(within(dialog).getByLabelText(/Department name/), { target: { value: "Product Design" } });
  assert.equal(within(dialog).getByLabelText(/Code/).value, "PD", "code filled in from the name");
  fireEvent.click(within(dialog).getByRole("button", { name: /Create department/ }));
  await settle();
  assert.deepEqual(calls.created, [{ name: "Product Design", code: "PD" }]);
  assert.equal(screen.queryByRole("dialog", { name: "Create new department" }), null);
  assert.equal(document.getElementById("req-department").value, "Product Design");
  assert.ok([...document.getElementById("req-department").options].some((o) => o.value === "Product Design"));
});

test("BUG-1: a refusal from the server stays in the dialog; Escape closes only the dialog", async (t) => {
  const calls = { created: [], approved: [] };
  await openNewForm(t, calls, { createDepartment: async () => { const e = new Error("Department with this code already exists"); throw e; } });
  fireEvent.change(document.getElementById("req-department"), { target: { value: "__create_department__" } });
  await settle(2);
  const dialog = screen.getByRole("dialog", { name: "Create new department" });
  fireEvent.change(within(dialog).getByLabelText(/Department name/), { target: { value: "Sales" } });
  fireEvent.click(within(dialog).getByRole("button", { name: /Create department/ }));
  await settle();
  assert.match(within(dialog).getByRole("alert").textContent, /code already exists/);
  fireEvent.keyDown(document.activeElement || document, { key: "Escape" });
  await settle(2);
  assert.equal(screen.queryByRole("dialog", { name: "Create new department" }), null);
  assert.ok(screen.getByRole("dialog", { name: /requisition/i }), "the requisition form stays open");
});

test("BUG-2: the start date cannot be before today; a date already saved may stay", async (t) => {
  const { validateRequisition, localToday, PAST_START_MESSAGE } = await import(`../src/modules/zoiko-hr/recruitment/recruitmentRules.js?t=${Math.random()}`);
  const form = { title: "UI developer", department: "Engineering", openings: 1, target_start_date: "2026-12-04" };
  assert.equal(validateRequisition(form, 0, { today: "2026-12-07" }).target_start_date, PAST_START_MESSAGE);
  assert.equal(validateRequisition({ ...form, target_start_date: "2026-12-07" }, 0, { today: "2026-12-07" }).target_start_date, undefined);
  assert.equal(validateRequisition(form, 0, { today: "2026-12-07", keptStartDate: "2026-12-04" }).target_start_date, undefined);
  assert.equal(localToday(new Date(2026, 0, 5)), "2026-01-05");

  const calls = { created: [], approved: [] };
  await openNewForm(t, calls);
  const input = document.getElementById("req-start");
  assert.equal(input.min, localToday(), "the calendar starts at today");
  fireEvent.change(input, { target: { value: "2020-01-01" } });
  fireEvent.blur(input);
  await settle(2);
  assert.match(screen.getByText(PAST_START_MESSAGE).textContent, /cannot be in the past/);
});

test("BUG-3: while the assistant launcher is shown, content keeps a clear column for it (tables' last column on phones)", () => {
  const css = readFileSync(new URL("../src/modules/shared-layers/assistant/assistant-tokens.css", import.meta.url), "utf8");
  assert.match(css, /@media \(min-width: 640px\) \{\s*html\[data-assistant-dock="launcher"\] \.portal-main \{\s*padding-right: 6rem;/);
  assert.match(css, /@media \(max-width: 639\.98px\) \{\s*html\[data-assistant-dock="launcher"\] \.portal-main table tr > :is\(td, th\):last-child \{\s*padding-right: 4\.5rem;/);
});

test("BUG-4: “Requisition approved…” closes itself after a few seconds", async (t) => {
  const calls = { created: [], approved: [] };
  mockServices(t, calls);
  const { default: Page, NOTICE_MS } = await import(`../src/modules/zoiko-hr/recruitment/job-requisitions.jsx?t=${Math.random()}`);
  assert.ok(NOTICE_MS >= 3000 && NOTICE_MS <= 5000);
  render(h(MemoryRouter, null, h(Page)));
  await settle();
  fireEvent.click(screen.getByRole("button", { name: "Actions for UI developers" }));
  await settle(2);
  fireEvent.click(within(screen.getByRole("menu")).getByRole("menuitem", { name: /^Approve/ }));
  await settle();
  assert.deepEqual(calls.approved, [9]);
  assert.ok(screen.getByText("Requisition approved and open for candidates."));
  await act(async () => { await new Promise((r) => setTimeout(r, NOTICE_MS + 200)); });
  assert.equal(screen.queryByText("Requisition approved and open for candidates."), null);
});

test("BUG-5: dashboard Refresh asks the server again, spins meanwhile and says how it went", async (t) => {
  let n = 0;
  let fail = false;
  let release;
  mockServices(t, { created: [], approved: [] }, { insights: async () => {
    n += 1;
    if (n > 1) await new Promise((r) => { release = r; });
    if (fail) throw new Error("offline");
    return { kpis: { open_requisitions: { value: n, series: [] } } };
  } });
  const { default: Dashboard } = await import(`../src/modules/zoiko-hr/recruitment/dashboard.jsx?t=${Math.random()}`);
  render(h(MemoryRouter, null, h(Dashboard)));
  await settle();
  fireEvent.click(screen.getByRole("button", { name: "Refresh" }));
  await settle(2);
  const busy = screen.getByRole("button", { name: "Refreshing" });
  assert.equal(busy.disabled, true);
  assert.equal(n, 2);
  release();
  await settle();
  assert.match(screen.getByTestId("dashboard-refresh-result").textContent, /Dashboard refreshed at/);
  assert.match(screen.getByRole("button", { name: /^Open Requisitions:/ }).textContent, /2/);

  fail = true;
  fireEvent.click(screen.getByRole("button", { name: "Refresh" }));
  await settle(2);
  release();
  await settle();
  assert.match(screen.getByTestId("dashboard-refresh-result").textContent, /could not be refreshed/);
});
