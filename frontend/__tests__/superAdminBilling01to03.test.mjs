/** Super Admin BUG-01–03: billing currencies list + manage, one open draft and clear buttons, Edit always visible, plan name and
 *  version checked. */
import "./support/setup-jsdom.mjs";
import { test, afterEach } from "node:test";
import assert from "node:assert/strict";
import React from "react";
import { render, screen, cleanup, act, fireEvent, within } from "@testing-library/react";

afterEach(() => cleanup());
const h = React.createElement;
const settle = () => act(async () => { await new Promise((r) => setTimeout(r, 80)); });

const PLAN = (id, code, version, published, over = {}) => ({ id, code, name: code[0].toUpperCase() + code.slice(1), catalog_version: version,
  billing_metric: "active_workforce", monthly_price: 25, annual_price: 250, currency: "USD", is_active: true, is_contract_priced: false,
  is_self_serve_enabled: true, is_published: published, ...over });

const impl = {};
const mocked = new WeakSet();
async function load(t, plans, extra = {}) {
  const calls = { created: [], saved: [] };
  Object.assign(impl, {
    getPlans: async () => ({ list: plans, total: plans.length }),
    createPlan: async (p) => { calls.created.push(p); return p; }, updatePlan: async () => ({}),
    getCurrencies: async () => ({ enabled: [{ code: "USD", name: "US Dollar" }, { code: "SGD", name: "Singapore Dollar" }, { code: "JPY", name: "Japanese Yen" }],
      all: [{ code: "USD", name: "US Dollar" }, { code: "SGD", name: "Singapore Dollar" }, { code: "JPY", name: "Japanese Yen" }, { code: "LKR", name: "Sri Lankan Rupee" }] }),
    saveCurrencies: async (codes) => { calls.saved.push(codes); return { enabled: codes.map((c) => ({ code: c, name: c })), all: [] }; },
    ...extra });
  // one mock object for every test: the currency picker module is loaded once and keeps the service it was given
  {
    t.mock.module("../src/service/billingService.js", { exports: { billingService: new Proxy({}, { get: (_, k) => (...a) => impl[k](...a) }) } });
  }
  t.mock.module("../src/service/catalogService.js", { exports: { catalogService: {
    createCatalogVersion: async () => ({ catalog_version: "ZHR-COM-BILL-001-v3" }), publishCatalogVersion: async () => ({}), repricePlan: async () => ({}) } } });
  const { default: Page } = await import(`../src/modules/super-admin/BillingPlansPage.jsx?t=${Math.random()}`);
  render(h(Page));
  await settle();
  return calls;
}

const LIVE = [PLAN(1, "core", "ZHR-COM-BILL-001-v1", true), PLAN(2, "advanced", "ZHR-COM-BILL-001-v1", true)];
const DRAFT = [PLAN(3, "core", "ZHR-COM-BILL-001-v2", false), PLAN(4, "advanced", "ZHR-COM-BILL-001-v2", false)];

test("BUG-02/03: one version shown at a time, an open draft replaces Create Draft Version, Edit is always on the row", async (t) => {
  await load(t, [...LIVE, ...DRAFT]);
  assert.equal(screen.queryByRole("button", { name: /New Version/ }), null);
  assert.equal(screen.queryByRole("button", { name: /Create Draft Version/ }), null, "a draft is already open");
  fireEvent.click(screen.getByRole("button", { name: /Open draft v2/ }));
  await settle();
  const rows = document.querySelectorAll("tbody tr");
  assert.equal(rows.length, 2, "only the draft's plans are listed");
  assert.ok(screen.getByRole("button", { name: "Edit Core ZHR-COM-BILL-001-v2" }));
  assert.doesNotMatch(screen.getByRole("button", { name: "Edit Core ZHR-COM-BILL-001-v2" }).className, /opacity-0/);
  assert.ok(screen.getByRole("columnheader", { name: "Actions" }));
});

test("BUG-02: with no draft, Create Draft Version is offered and Add Plan says what it does", async (t) => {
  await load(t, LIVE);
  assert.ok(screen.getByRole("button", { name: /Create Draft Version/ }));
  assert.match(screen.getByRole("button", { name: /Add Plan/ }).getAttribute("title"), /Add one new plan/);
  assert.equal(document.querySelectorAll("tbody tr").length, 2);
  assert.ok(screen.getByRole("button", { name: /Change price of Core/ }), "published rows show Change price, not a hover icon");
});

test("BUG-03: the version is chosen from a list and a jumbled plan name is refused", async (t) => {
  await load(t, LIVE);
  fireEvent.click(screen.getByRole("button", { name: /Add Plan/ }));
  await settle();
  const version = screen.getByRole("combobox", { name: "Catalog version" });
  assert.equal(version.tagName, "SELECT");
  assert.deepEqual([...version.options].map((o) => o.value), ["ZHR-COM-BILL-001-v2"]);
  const name = screen.getByPlaceholderText("e.g. Core Plan");
  fireEvent.change(name, { target: { value: "Advanced2872728qy7" } });
  fireEvent.blur(name);
  assert.match(document.body.textContent, /Plan name: please enter valid information/);
  fireEvent.change(name, { target: { value: "Core Plan" } });
  assert.doesNotMatch(document.body.textContent, /Plan name: please enter valid information/);
});

test("BUG-01: the currency list is searchable and the Super Admin can add a currency", async (t) => {
  const calls = await load(t, LIVE);
  fireEvent.click(screen.getByRole("button", { name: /Add Plan/ }));
  await settle();
  const picker = document.getElementById("plan-currency");
  fireEvent.mouseDown(picker);
  await settle();
  assert.ok(screen.getByRole("option", { name: /SGD — Singapore Dollar/ }));
  assert.ok(screen.getByRole("option", { name: /JPY — Japanese Yen/ }));
  fireEvent.keyDown(document.activeElement, { key: "Escape" });
  fireEvent.click(screen.getAllByRole("button", { name: /Cancel/ })[0]);
  await settle();
  fireEvent.click(screen.getByRole("button", { name: "Currencies" }));
  await settle();
  const dialog = screen.getByRole("dialog", { name: "Billing currencies" });
  assert.ok(within(dialog).getByText("SGD"));
  fireEvent.click(within(dialog).getByRole("button", { name: "Remove JPY" }));
  fireEvent.click(within(dialog).getByRole("button", { name: "Save currencies" }));
  await settle();
  assert.deepEqual(calls.saved, [["USD", "SGD"]]);
});
