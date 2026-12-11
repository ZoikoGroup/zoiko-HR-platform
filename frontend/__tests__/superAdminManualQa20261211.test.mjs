/**
 * Manual Super Admin QA (2026-12-11):
 * - Add Organization / Create Organization open the Super Admin form (they went to the public sign-up page);
 *   the form checks each field like the server and shows the one-time password.
 * - A searchable dropdown with an "All …" choice shows it when nothing is chosen (it read "Select…").
 */
import "./support/setup-jsdom.mjs";
import { test, mock, afterEach } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import React from "react";
import { render, screen, cleanup, act, fireEvent } from "@testing-library/react";

const read = (p) => readFileSync(new URL(p, import.meta.url), "utf8");
const settle = () => act(async () => { await new Promise((r) => setTimeout(r, 30)); });
afterEach(() => cleanup());

const calls = [];
let answer = async () => ({ organization_name: "Northwind Traders", admin_email: "priya@northwind-traders.com", temporary_password: "Tmp-Pass-123" });
mock.module("../src/service/superAdminService.js", { exports: { superAdminService: {
  createOrganization: async (body) => { calls.push(body); return answer(body); },
} } });

test("Add Organization and the Command Center button open the Super Admin form, not /register", () => {
  const list = read("../src/modules/super-admin/OrganizationsPage.jsx");
  assert.doesNotMatch(list, /navigate\("\/register"\)/);
  assert.match(list, /<CreateOrganizationDialog/);
  assert.match(list, /get\("create"\) === "1"/);
  const dash = read("../src/modules/super-admin/DashboardPage.jsx");
  assert.match(dash, /navigate\("\/super-admin\/organizations\?create=1"\)/);
});

test("the create form refuses junk field by field and sends nothing", async () => {
  calls.length = 0;
  const { default: Dialog } = await import("../src/components/superAdmin/CreateOrganizationDialog.jsx");
  render(React.createElement(Dialog, { onClose: () => {}, onCreated: () => {} }));
  fireEvent.change(screen.getByPlaceholderText("Acme Ltd"), { target: { value: "12345" } });
  fireEvent.change(screen.getByPlaceholderText("Jane Smith"), { target: { value: "9999" } });
  fireEvent.change(screen.getByPlaceholderText("jane@acme.com"), { target: { value: "not-an-email" } });
  fireEvent.click(screen.getByRole("button", { name: /Create organization/ }));
  await settle();
  assert.equal(calls.length, 0);
  assert.ok(screen.getByText(/Include at least one letter/));
  assert.ok(screen.getByText(/Use letters only/));
  assert.ok(screen.getByText(/valid email/i));
});

test("a server refusal lands under its field; success shows the password once", async () => {
  calls.length = 0;
  const { default: Dialog } = await import("../src/components/superAdmin/CreateOrganizationDialog.jsx");
  answer = async () => {
    const err = new Error("Validation failed");
    err.validation = [{ loc: ["body", "timezone"], msg: "Choose a time zone from the list, for example Asia/Kolkata." }];
    throw err;
  };
  const created = [];
  render(React.createElement(Dialog, { onClose: () => {}, onCreated: (r) => created.push(r) }));
  fireEvent.change(screen.getByPlaceholderText("Acme Ltd"), { target: { value: "Northwind Traders" } });
  fireEvent.change(screen.getByPlaceholderText("Jane Smith"), { target: { value: "Priya Raman" } });
  fireEvent.change(screen.getByPlaceholderText("jane@acme.com"), { target: { value: "priya@northwind-traders.com" } });
  fireEvent.click(screen.getByRole("button", { name: /Create organization/ }));
  await settle();
  assert.equal(calls.length, 1);
  assert.equal(calls[0].organization, "Northwind Traders");
  assert.ok(screen.getByText(/Choose a time zone from the list/));

  answer = async () => ({ organization_name: "Northwind Traders", admin_email: "priya@northwind-traders.com", temporary_password: "Tmp-Pass-123" });
  fireEvent.click(screen.getByRole("button", { name: /Create organization/ }));
  await settle();
  assert.equal(created.length, 1);
  assert.ok(screen.getByText(/Northwind Traders is ready/));
  assert.ok(screen.getByText(/shown once/i));
  assert.equal(screen.queryByText("Tmp-Pass-123"), null);           // hidden until Show is pressed
  fireEvent.click(screen.getByRole("button", { name: "Show password" }));
  assert.ok(screen.getByText("Tmp-Pass-123"));
});

test("a dropdown with an 'All …' choice shows it when nothing is chosen", async () => {
  const { default: SearchableSelect } = await import("../src/components/SearchableSelect.jsx");
  render(React.createElement(SearchableSelect, { id: "cur", value: "", onChange: () => {}, allowEmpty: true, emptyLabel: "All Currencies",
    ariaLabel: "Currency", options: [{ value: "USD", label: "USD — US Dollar" }] }));
  assert.match(screen.getByLabelText("Currency").textContent, /All Currencies/);
});

test("Invoices: the cards use the server's totals for every matching invoice, never one page", () => {
  const src = read("../src/modules/super-admin/BillingInvoicesPage.jsx");
  assert.match(src, /invoicesQuery\.data\?\.summary/);
  assert.doesNotMatch(src, /invoices\.reduce\(/);                 // no sums over the page on screen
  assert.doesNotMatch(src, /SAMPLE_INVOICES/);
  assert.match(src, /search: search \|\| undefined/);              // search goes to the server
});
