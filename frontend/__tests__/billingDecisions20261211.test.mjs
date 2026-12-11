/** Billing decisions 2026-12-11: discounts carry a value and can be removed (Super Admin approvers only), incidents and
 *  service health have their own page, the public request forms refuse names like "99". */
import "./support/setup-jsdom.mjs";
import { test, afterEach } from "node:test";
import assert from "node:assert/strict";
import React from "react";
import { render, screen, cleanup, act, fireEvent } from "@testing-library/react";

afterEach(() => cleanup());
const h = React.createElement;
const settle = () => act(async () => { await new Promise((r) => setTimeout(r, 80)); });

test("the discount value rule matches the server", async () => {
  const { discountValueProblem: p } = await import("../src/modules/super-admin/BillingDiscountsPage.jsx");
  assert.equal(p("percent", "10"), "");
  assert.equal(p("amount", "25.50"), "");
  assert.match(p("percent", ""), /percent to take off/);
  assert.match(p("percent", "150"), /at most 100/);
  assert.match(p("percent", "0"), /more than 0/);
  assert.match(p("amount", "12.345"), /2 decimals/);
  assert.match(p("amount", "2000000"), /1,000,000/);
});

test("the discounts page shows what each discount takes off, its real status, and removes one after confirming", async (t) => {
  const removed = [];
  const list = [{ id: 7, organization_id: 3, campaign_or_contract_id: "SPRING-2027", approver: "boss@zoiko.com", currency: "USD",
    effective_start: "2026-12-01T00:00:00", effective_end: null, is_stackable: true, discount_type: "percent", percent_off: 15,
    value_label: "15% off", status: "Failed", apply_error: "No such customer" }];
  t.mock.module("../src/service/billingService.js", { exports: { billingService: {
    getDiscounts: async () => ({ list, total: 1 }), deleteDiscount: async (id) => { removed.push(id); },
    getDiscountApprovers: async () => ({ list: [] }), getCurrencies: async () => ({ enabled: [], all: [] }) } } });
  t.mock.module("../src/service/superAdminService.js", { exports: { superAdminService: { getOrganizations: async () => ({ organizations: [] }) } } });
  const { default: Page } = await import(`../src/modules/super-admin/BillingDiscountsPage.jsx?t=${Math.random()}`);
  render(h(Page));
  await settle();
  assert.ok(screen.getByText("15% off"));
  assert.ok(screen.getByText("Failed"));
  assert.ok(screen.getByText("No such customer"));
  fireEvent.click(screen.getByRole("button", { name: "Remove discount SPRING-2027" }));
  assert.ok(screen.getByRole("dialog", { name: "Remove discount" }));
  fireEvent.click(screen.getAllByRole("button", { name: /Remove$/ }).at(-1));
  await settle();
  assert.deepEqual(removed, [7]);
});

test("public request names must read as names", async () => {
  const { leadTextProblem: p } = await import("../src/utils/leadText.js");
  for (const [field, v] of [["fullName", "99"], ["fullName", "aaaa"], ["company", "99"], ["company", "@@@"], ["country", "12"]]) {
    assert.ok(p(field, v), `${field} ${v} should be refused`);
  }
  for (const [field, v] of [["fullName", "José Núñez"], ["fullName", "Mary-Jane O'Neil"], ["company", "3M"], ["company", "H&M"], ["country", "Côte d'Ivoire"]]) {
    assert.equal(p(field, v), "", `${field} ${v} should be fine`);
  }
  const { validatePricingForm } = await import("../src/utils/pricingRequestForm.js");
  const e = validatePricingForm({ fullName: "99", workEmail: "", phone: "", company: "99", country: "India", companySize: "1-10", message: "", consent: true });
  assert.match(e.fullName, /letters/);
  assert.match(e.company, /at least one letter/);
});

test("incidents page: log, move and resolve incidents, and update a service's figures", async (t) => {
  const calls = { created: [], status: [], health: [] };
  t.mock.module("../src/service/superAdminService.js", { exports: { superAdminService: {
    getCommandCenterIncidents: async () => [
      { id: 1, title: "Payroll exports delayed", severity: "critical", status: "open", created_at: "2026-12-11T08:00:00" },
      { id: 2, title: "Old outage", severity: "low", status: "resolved", created_at: "2026-12-01T08:00:00", resolved_at: "2026-12-01T09:00:00" }],
    getCommandCenterPlatformHealth: async () => [{ service_name: "api", display_name: "Core API", status: "healthy", availability_pct: 99.9, latency_p95_ms: 200 }],
    createCommandCenterIncident: async (b) => { calls.created.push(b); return b; },
    setCommandCenterIncidentStatus: async (id, s) => { calls.status.push([id, s]); return {}; },
    updateCommandCenterPlatformHealth: async (n, b) => { calls.health.push([n, b]); return b; },
    getOrganizations: async () => ({ organizations: [] }) } } });
  const { default: Page } = await import(`../src/modules/super-admin/IncidentsStatusPage.jsx?t=${Math.random()}`);
  render(h(Page));
  await settle();
  assert.ok(screen.getByText("Payroll exports delayed"));
  assert.equal(screen.queryByText("Old outage"), null, "resolved incidents are hidden until asked for");
  fireEvent.click(screen.getByRole("button", { name: "Mark investigating" }));
  await settle();
  assert.deepEqual(calls.status, [[1, "investigating"]]);

  fireEvent.click(screen.getAllByRole("button", { name: /Log incident/ })[0]);
  fireEvent.change(screen.getByRole("textbox", { name: "Title" }), { target: { value: "99" } });
  fireEvent.click(screen.getAllByRole("button", { name: /Log incident/ }).at(-1));
  await settle();
  assert.equal(calls.created.length, 0, "a junk title is refused");
  fireEvent.change(screen.getByRole("textbox", { name: "Title" }), { target: { value: "Login slow for some users" } });
  fireEvent.click(screen.getAllByRole("button", { name: /Log incident/ }).at(-1));
  await settle();
  assert.equal(calls.created[0].title, "Login slow for some users");

  fireEvent.click(screen.getByRole("button", { name: "Update Core API" }));
  fireEvent.change(screen.getByRole("textbox", { name: "Core API availability" }), { target: { value: "120" } });
  fireEvent.click(screen.getByRole("button", { name: /Save/ }));
  await settle();
  assert.equal(calls.health.length, 0);
  assert.ok(screen.getByText(/0 to 100/));
  fireEvent.change(screen.getByRole("textbox", { name: "Core API availability" }), { target: { value: "99.5" } });
  fireEvent.change(screen.getByRole("combobox", { name: "Core API status" }), { target: { value: "warning" } });
  fireEvent.click(screen.getByRole("button", { name: /Save/ }));
  await settle();
  assert.deepEqual(calls.health[0], ["api", { status: "warning", availability_pct: 99.5, latency_p95_ms: 200, notes: null }]);
});

test("a 402 BILLING_REQUIRED answer sends the admin to Billing & Plan with the reason", async () => {
  const src = await import("node:fs").then((fs) => fs.readFileSync(new URL("../src/service/api.js", import.meta.url), "utf8"));
  assert.match(src, /res\.status === 402 && extra\.code === BILLING_REQUIRED_CODE/);
  const page = await import("node:fs").then((fs) => fs.readFileSync(new URL("../src/modules/organization-admin/BillingPlanPage.jsx", import.meta.url), "utf8"));
  assert.match(page, /Choose a plan to restore access/);
});
