/** Leave → Leave Policy: upload → the AI's draft (with quotes) → edit → apply with exactly what HR left in. */
import "./support/setup-jsdom.mjs";
import { test, afterEach } from "node:test";
import assert from "node:assert/strict";
import React from "react";
import { render, screen, cleanup, act, fireEvent } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";

afterEach(() => cleanup());
const settle = (ms = 40) => act(async () => { await new Promise((r) => setTimeout(r, ms)); });

const DRAFT = {
  summary: "Leave for everyone.",
  warnings: [],
  codes: [{ code: "annual", label: "Annual" }, { code: "sick", label: "Sick" }, { code: "casual", label: "Casual" }],
  leave_types: [
    { name: "Annual Leave", code: "annual", days_per_year: 18, min_notice_days: 7, include: true, current: null, quote: "18 days of paid annual leave" },
    { name: "Sick Leave", code: "sick", days_per_year: 10, include: true, current: { name: "Sick", days_per_year: 8 }, quote: "10 sick days" },
  ],
  holidays: [
    { name: "Christmas Day", date: "2026-12-25", type: "public", is_recurring: true, include: true, exists: false },
    { name: "New Year", date: "2027-01-01", type: "public", is_recurring: true, include: false, exists: true },
  ],
  settings: { working_days: ["mon", "tue", "wed", "thu", "fri"], exclude_non_working_days: true, approval_workflow: "manager" },
  other_rules: [{ text: "No leave in the last week of March.", include: true }],
};

async function mount(t, { ai = { on: true }, applyError } = {}) {
  const calls = { analyze: [], apply: [] };
  t.mock.module("../src/components/HRPage.jsx", { exports: { default: ({ children }) => React.createElement("div", null, children) } });
  t.mock.module("../src/service/hrService.js", { exports: {
    getLeavePolicy: async () => ({ ai, current: { leave_types: [], settings: null }, imports: [] }),
    analyzeLeavePolicy: async (f) => { calls.analyze.push(f.name); return { id: 7, filename: f.name, status: "draft", draft: DRAFT }; },
    getLeavePolicyImport: async () => ({ id: 7, filename: "p.pdf", draft: DRAFT }),
    applyLeavePolicy: async (id, body) => { calls.apply.push([id, body]); if (applyError) throw new Error(applyError);
      return { counts: { types_created: 1, types_updated: 1, types_deactivated: 0, holidays_added: 1, holidays_skipped: 0, balances_updated: 4 } }; },
    discardLeavePolicy: async () => ({}), downloadLeavePolicyFile: async () => ({ blob: new Blob(["x"]), filename: "p.pdf" }),
  } });
  const { default: Page } = await import(`../src/modules/zoiko-hr/leave/leave-policy.jsx?t=${Math.random()}`);
  render(React.createElement(MemoryRouter, null, React.createElement(Page)));
  await settle();
  return calls;
}

async function upload() {
  const file = new File(["policy"], "Leave Policy.pdf", { type: "application/pdf" });
  fireEvent.change(screen.getByLabelText("Leave policy file"), { target: { files: [file] } });
  fireEvent.click(screen.getByRole("button", { name: /Analyse with AI/ }));
  await settle();
}

test("the uploaded policy becomes a draft to review, each value with the sentence it came from", async (t) => {
  const calls = await mount(t);
  await upload();
  assert.deepEqual(calls.analyze, ["Leave Policy.pdf"]);
  const review = screen.getByLabelText("Review the AI's draft");
  assert.match(review.textContent, /From the policy: “18 days of paid annual leave”/);
  assert.match(review.textContent, /Updates “Sick” \(8 days\)/);
  assert.match(review.textContent, /Already in the calendar/);
});

test("Apply sends what HR edited and left in, and reports what changed", async (t) => {
  const calls = await mount(t);
  await upload();
  fireEvent.change(document.getElementById("lt-0-days"), { target: { value: "20" } });
  fireEvent.click(screen.getByLabelText("Include Sick Leave"));
  fireEvent.click(screen.getByRole("button", { name: /Apply to leave set-up/ }));
  await settle();
  const [id, body] = calls.apply[0];
  assert.equal(id, 7);
  assert.equal(body.leave_types[0].days_per_year, 20);
  assert.equal(body.leave_types[1].include, false);
  assert.deepEqual(body.holidays.map((h) => [h.name, h.include]), [["Christmas Day", true], ["New Year", false]]);
  assert.equal(body.settings.exclude_non_working_days, true);
  assert.equal(body.update_balances, true);
  assert.match(screen.getByRole("status").textContent, /Leave policy applied: 1 leave type\(s\) added, 1 updated/);
});

test("two included types on one platform type are flagged and not sent", async (t) => {
  const calls = await mount(t);
  await upload();
  fireEvent.change(screen.getByLabelText("Sick Leave maps to"), { target: { value: "annual" } });
  assert.ok(screen.getAllByText(/Another included type also counts as this/).length >= 1);
  fireEvent.click(screen.getByRole("button", { name: /Apply to leave set-up/ }));
  await settle();
  assert.equal(calls.apply.length, 0);
});

test("without AI the page says why and the upload is disabled", async (t) => {
  await mount(t, { ai: { on: false, reason: "Your plan does not include AI suggestions." } });
  assert.match(document.body.textContent, /AI is not available: Your plan does not include AI suggestions/);
  assert.equal(screen.getByRole("button", { name: /Analyse with AI/ }).disabled, true);
});
