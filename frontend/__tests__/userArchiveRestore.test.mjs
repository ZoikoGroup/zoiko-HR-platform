/** User Management QA BUG-63/64: one arrow per filter; an archived user is offered Unarchive (not Archive again). */
import "./support/setup-jsdom.mjs";
import { test, afterEach } from "node:test";
import assert from "node:assert/strict";
import React from "react";
import { render, screen, cleanup, act, fireEvent, within } from "@testing-library/react";
import { withQuery } from "./support/queryWrapper.mjs";

afterEach(() => cleanup());
const settle = () => act(async () => { await new Promise((r) => setTimeout(r, 120)); });
const auth = { user: { id: 1, role: "admin", email: "a@example.com" }, role: "admin", isAuthenticated: true };
const EMPLOYEES = [
  { id: 1, first_name: "Asha", last_name: "Active", email: "asha@x.test", role: "employee", job_title: "Eng", status: "active", is_active: true },
  { id: 2, first_name: "Van", last_name: "Ros", email: "van@x.test", role: "employee", job_title: "Dev", status: "archived", is_active: false },
];

async function openPage(t, calls) {
  t.mock.module("../src/service/employee.js", { exports: { importEmployees: async () => ({}), downloadImportTemplate: async () => ({}),
    getImportTemplateCountries: async () => [], getEmployees: async () => ({ items: EMPLOYEES, total: 2 }), hardDeleteEmployee: async () => ({}),
    bulkHardDeleteEmployees: async () => ({}) } });
  t.mock.module("../src/service/userService.js", { exports: {
    createUser: async () => ({}), resetPassword: async () => ({}), updateUser: async () => ({}), deactivateUser: async () => ({}),
    activateUser: async (id) => { calls.activated.push(id); return {}; }, archiveUser: async (id) => { calls.archived.push(id); return {}; },
    getAssignableRoles: async () => ({ roles: [] }), getUser: async () => ({}),
  } });
  t.mock.module("../src/context/AuthContext.jsx", { exports: { AuthContext: React.createContext(null), useAuth: () => auth } });
  t.mock.module("react-router-dom", { exports: { useNavigate: () => () => {}, Link: ({ children }) => children } });
  const { default: Page } = await import(`../src/modules/organization-admin/UserManagementPage.jsx?t=${Math.random()}`);
  render(withQuery(React.createElement(Page)));
  await settle();
}

test("BUG-64: an archived user offers Unarchive, which restores them; an active one still offers Archive", async (t) => {
  const calls = { activated: [], archived: [] };
  await openPage(t, calls);
  const van = screen.getByText("Van Ros").closest("tr");
  assert.equal(within(van).queryByRole("button", { name: "Archive Van Ros" }), null);
  assert.equal(within(van).queryByRole("button", { name: "Activate Van Ros" }), null, "one way back, not two");
  fireEvent.click(within(van).getByRole("button", { name: "Unarchive Van Ros" }));
  await settle();
  assert.ok(screen.getByText("Unarchive User"));
  fireEvent.click(screen.getByRole("button", { name: "Unarchive" }));
  await settle();
  assert.deepEqual(calls.activated, [2]);
  assert.deepEqual(calls.archived, []);
  assert.ok(within(screen.getByText("Asha Active").closest("tr")).getByRole("button", { name: "Archive Asha Active" }));
});

test("BUG-63: the role and status filters have one arrow each (the browser's own is hidden)", async (t) => {
  await openPage(t, { activated: [], archived: [] });
  for (const id of ["role-filter", "status-filter"]) {
    const select = screen.getByTestId(id);
    assert.equal(select.style.appearance, "none", id);
    assert.equal(select.parentElement.querySelectorAll("svg").length, 1, id);
  }
});

test("BUG-67: editing someone keeps a role that is no longer offered, labelled (current)", async (t) => {
  t.mock.module("react-router-dom", { exports: { useNavigate: () => () => {}, Link: ({ children }) => children } });
  const { withCurrentRole } = await import(`../src/modules/organization-admin/UserManagementPage.jsx?t=${Math.random()}`);
  const opts = [{ value: "admin", label: "Organization Admin" }, { value: "employee", label: "Employee" }];
  assert.deepEqual(withCurrentRole(opts, "employee"), opts);
  assert.deepEqual(withCurrentRole(opts, "billing_admin").at(-1), { value: "billing_admin", label: "Billing Admin (current)" });
});
