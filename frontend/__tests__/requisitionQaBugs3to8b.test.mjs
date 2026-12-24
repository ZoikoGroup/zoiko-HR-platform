/** Job Requisitions QA: BUG-3 one status wording, BUG-5 Approve disabled on your own requisition with the reason, BUG-7
 *  clickable summary cards, selection mode (Select / Cancel, export only), BUG-8 plain words for a record that could not be
 *  made, and the next step after submitting. */
import "./support/setup-jsdom.mjs";
import { test, afterEach } from "node:test";
import assert from "node:assert/strict";
import React from "react";
import { MemoryRouter } from "react-router-dom";
import { render, screen, cleanup, act, fireEvent, within } from "@testing-library/react";

afterEach(() => cleanup());
const h = React.createElement;
const settle = async (n = 8) => { for (let i = 0; i < n; i++) await act(async () => { await new Promise((r) => setTimeout(r, 20)); }); };
const ok = async () => ({});

const ROWS = [
  { id: 1, title: "UI developers", status: "open", department: "Engineering", openings: 2, filled: 0, priority: "high", created_at: "2026-12-07T10:00:00Z" },
  { id: 2, title: "Product Manager", status: "pending", department: "Management", openings: 1, priority: "high", created_at: "2026-12-04T10:00:00Z",
    can_approve: false, approve_blocked_reason: "You raised this requisition, so another admin or HR admin must approve it." },
  { id: 3, title: "Designer", status: "on_hold", department: "Design", openings: 1, priority: "low", created_at: "2026-12-01T10:00:00Z" },
  { id: 4, title: "Data Analyst", status: "open", department: "Data", openings: 1, filled: 1, priority: "low", created_at: "2026-11-01T10:00:00Z" },
];

function mockServices(t, extra = {}) {
  t.mock.module("../src/service/hrService.js", { exports: {
    getRequisitions: async () => ({ items: structuredClone(ROWS), total: ROWS.length }),
    createRequisition: ok, updateRequisition: ok, deleteRequisition: ok, approveRequisition: ok, rejectRequisition: ok,
    submitRequisition: extra.submitRequisition || ok, holdRequisition: ok, resumeRequisition: ok, closeRequisition: ok,
    getCandidates: async () => ({ items: [] }), getDepartments: async () => ({ data: [] }), getRegions: async () => ({ currencies: [] }),
    getRecruitmentInsights: async () => ({ kpis: {}, filled_this_month_ids: [4] }),
  } });
  t.mock.module("../src/service/recruitmentDocumentsService.js", { exports: {
    getRequisitionAuthorization: extra.authorization || ok } });
  t.mock.module("../src/service/employee.js", { exports: { getEmployees: async () => ({ items: [] }) } });
}

async function page(t, extra) {
  mockServices(t, extra);
  const { default: Page } = await import(`../src/modules/zoiko-hr/recruitment/job-requisitions.jsx?t=${Math.random()}`);
  render(h(MemoryRouter, { initialEntries: ["/zoiko-hr/recruitment/job-requisitions"] }, h(Page)));
  await settle();
}
const rowTitles = () => screen.getAllByRole("row").slice(1).map((r) => r.textContent);

test("BUG-5: Approve is disabled on your own requisition and says why, before anyone clicks it", async (t) => {
  await page(t);
  fireEvent.click(screen.getByRole("button", { name: "Actions for Product Manager" }));
  const menu = screen.getByRole("menu", { name: "Actions for Product Manager" });
  const approve = within(menu).getByRole("menuitem", { name: /Approve/ });
  assert.equal(approve.disabled, true);
  assert.match(approve.getAttribute("title"), /another admin or HR admin must approve it/);
  assert.match(menu.textContent, /You raised it: another admin approves/);
});

test("BUG-7: each summary card shows its list; a second click shows everything again", async (t) => {
  await page(t);
  const card = (label) => screen.getByRole("button", { name: new RegExp(label) });
  fireEvent.click(card("On Hold"));
  await settle(2);
  assert.equal(card("On Hold").getAttribute("aria-pressed"), "true");
  assert.ok(rowTitles().every((r) => r.includes("Designer")) && rowTitles().length === 1);
  fireEvent.click(card("Positions to Fill"));
  await settle(2);
  assert.deepEqual(rowTitles().map((r) => r.includes("UI developers")), [true], "open with seats still to fill only");
  fireEvent.click(card("Filled This Month"));
  await settle(2);
  assert.ok(rowTitles().length === 1 && rowTitles()[0].includes("Data Analyst"));
  fireEvent.click(card("Filled This Month"));
  await settle(2);
  assert.equal(rowTitles().length, 4);
  assert.match(card("Pending Approval").className, /cursor-pointer/);
});

test("Selection mode: no checkboxes until Select; the bar says it is for export only; Cancel clears and hides", async (t) => {
  await page(t);
  assert.equal(screen.queryByRole("checkbox", { name: "Select UI developers" }), null);
  fireEvent.click(screen.getByRole("button", { name: /^Select$/ }));
  await settle(1);
  fireEvent.click(screen.getByRole("checkbox", { name: "Select UI developers" }));
  const bar = screen.getByRole("toolbar", { name: "Selected requisitions" });
  assert.match(bar.textContent, /1 selected/);
  assert.match(bar.textContent, /Bulk selection is for export only\. Use ⋯ on a row for other actions\./);
  fireEvent.click(within(bar).getByRole("button", { name: "Cancel" }));
  await settle(1);
  assert.equal(screen.queryByRole("checkbox", { name: "Select UI developers" }), null);
  assert.equal(screen.queryByRole("toolbar", { name: "Selected requisitions" }), null);
});

test("BUG-3 + BUG-8: the record popup uses the list's status wording and explains a missing record in plain words", async (t) => {
  await page(t, { authorization: async () => ({ documents: [], decision: null, blocked: [{ canonical_id: "HR-HIR-001", outcome: "BLOCK",
    reasons: ["HR-HIR-001: NO_ACTIVE_VARIANT"], message: "The hiring authorization record template is not released for your organisation yet. The approval itself is recorded on the requisition.",
    fix: { label: "Release templates", href: "/zoiko-hr/documents/jurisdiction-packs" } }] }) });
  fireEvent.click(screen.getByRole("button", { name: "Actions for Product Manager" }));
  fireEvent.click(within(screen.getByRole("menu")).getByRole("menuitem", { name: /Authorization/ }));
  await settle(3);
  const dialog = screen.getByRole("dialog");
  assert.match(dialog.textContent, /Pending Approval/);
  assert.doesNotMatch(dialog.textContent, /NO_ACTIVE_VARIANT|HR-HIR-001:/);
  assert.match(within(dialog).getByTestId("authorization-blocked").textContent, /not released for your organisation yet/);
  assert.ok(within(dialog).getByRole("button", { name: "Release templates" }));
});
