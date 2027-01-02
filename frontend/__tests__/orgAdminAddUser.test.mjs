/**
 * Organization Admin > User Management > Add User: takes the same information
 * the employee import takes, and reports real server errors.
 */
import "./support/setup-jsdom.mjs";
import { chooseOption } from "./support/searchableSelect.mjs";
import { withQuery } from "./support/queryWrapper.mjs";
import { test } from "node:test";
import assert from "node:assert/strict";
import React from "react";
import { render, screen, cleanup, act, fireEvent, within } from "@testing-library/react";

const userSvc = {};
const empSvc = {};
const auth = { user: { id: 1, role: "admin", email: "a@gmail.com" }, role: "admin", isAuthenticated: true };
const settle = () => act(async () => { await new Promise((r) => setTimeout(r, 120)); });
const mocked = new WeakSet();

function register(t) {
  Object.assign(empSvc, {
    importEmployees: async () => ({}), downloadImportTemplate: async () => ({}), getImportTemplateCountries: async () => [{ name: "United States", currency: "USD", identifiers: ["SSN", "State payroll ID (optional)", "Routing number"] }, { name: "Germany", currency: "EUR", identifiers: ["Tax ID (Steuer-ID)", "Social insurance number (SV-Nummer)", "BIC (optional)"] }], getEmployees: async () => ({ items: [], total: 0 }),
    hardDeleteEmployee: async () => ({}), bulkHardDeleteEmployees: async () => ({}),
  });
  Object.assign(userSvc, {
    createUser: async () => ({ message: "ok", temporary_password: null }), resetPassword: async () => ({}),
    updateUser: async () => ({}), deactivateUser: async () => ({}), activateUser: async () => ({}), archiveUser: async () => ({}),
    getUser: async () => ({}),
    getAssignableRoles: async () => ({ roles: [{ value: "employee", label: "Employee", description: "Self-service access." }, { value: "hr_admin", label: "HR Admin", description: "Manages HR data." }] }),
  });
  if (mocked.has(t)) return;
  mocked.add(t);
  const wrap = (o) => Object.fromEntries(Object.keys(o).map((k) => [k, (...a) => o[k](...a)]));
  t.mock.module("../src/service/employee.js", { exports: wrap(empSvc) });
  t.mock.module("../src/service/userService.js", { exports: wrap(userSvc) });
  t.mock.module("../src/context/AuthContext.jsx", { exports: { AuthContext: React.createContext(null), useAuth: () => auth } });
  t.mock.module("react-router-dom", { exports: { useNavigate: () => () => {}, Link: ({ children }) => children } });
}

async function open(t, over = {}) {
  register(t);
  Object.assign(userSvc, over);
  const { default: Page } = await import("../src/modules/organization-admin/UserManagementPage.jsx");
  render(withQuery(React.createElement(Page)));
  await settle();
  fireEvent.click(screen.getAllByRole("button", { name: /Add User/ })[0]);
  await settle();
}

const type = (label, value) => fireEvent.change(screen.getByLabelText(label), { target: { value } });

test("Add User offers every field the import takes, with roles from the server", async (t) => {
  await open(t);
  for (const label of ["Date of joining", "Employment type", "Department", "Position \\(designation\\)", "Company", "Business unit", "Division", "Team",
    "Date of birth", "Gender", "Work email", "Personal email", "Current address", "Permanent address", "City", "State", "Country", "Pincode",
    "Basic salary", "CTC", "Tax identification number", "Social security", "Bank account number", "Bank branch"]) {
    assert.ok(screen.getByLabelText(new RegExp(`^${label}`)), label);
  }
  const roles = within(screen.getByLabelText(/^Role/)).getAllByRole("option").map((o) => o.textContent);
  assert.deepEqual(roles, ["Employee", "HR Admin"]);
  cleanup();
});

test("required fields are enforced and everything filled in is sent", async (t) => {
  const sent = [];
  await open(t, { createUser: async (p) => { sent.push(p); return { message: "User created successfully.", temporary_password: "Tmp-1234" }; } });
  fireEvent.click(screen.getByRole("button", { name: "Create User" }));
  await settle();
  assert.equal(sent.length, 0);
  assert.ok(screen.getByText("First name is required.") && screen.getByText("Job title is required."));

  type(/^First name/, "Rahul"); type(/^Last name/, "Mehta"); type(/^Email/, "rahul@gmail.com"); type(/^Job title/, "Engineer");
  type(/^Department/, "Platform"); type(/^Position \(designation\)/, "Senior Engineer"); type(/^Gender/, "male"); type(/^Employment type/, "contract");
  type(/^City/, "Pune");
  await chooseOption(screen.getByLabelText(/^Country/), "India");      // the country is a searchable dropdown
  // India's statutory fields appear once the country is entered
  type(/^Basic salary/, "50000"); type(/^PAN/, "ABCDE1234F"); type(/^IFSC/, "HDFC0001234");
  fireEvent.click(screen.getByRole("button", { name: "Create User" }));
  await settle();
  assert.equal(sent.length, 1);
  const p = sent[0];
  assert.deepEqual(
    [p.first_name, p.job_title, p.role, p.department_name, p.designation_name, p.gender, p.employment_type, p.city, p.basic_salary, p.pan_number, p.bank_ifsc],
    ["Rahul", "Engineer", "employee", "Platform", "Senior Engineer", "male", "contract", "Pune", "50000", "ABCDE1234F", "HDFC0001234"],
  );
  assert.match(p.date_of_joining, /^\d{4}-\d{2}-\d{2}$/);
  assert.equal(p.company, undefined); // blank optional fields are not sent
  assert.ok(screen.getByText("Temporary Password"));
  cleanup();
});

test("a server error is shown in the form and the form stays open", async (t) => {
  await open(t, { createUser: async () => { throw new Error("User with this email already exists."); } });
  type(/^First name/, "A"); type(/^Last name/, "B"); type(/^Email/, "a@gmail.com"); type(/^Job title/, "Dev");
  fireEvent.click(screen.getByRole("button", { name: "Create User" }));
  await settle();
  // the duplicate e-mail goes under the Email field (a generic message: it never says which organization uses it)
  assert.match(document.getElementById("add-user-email-error").textContent, /already exists/);
  assert.equal(screen.getByRole("button", { name: "Create User" }).disabled, false);
  cleanup();
});

test("View shows the employee's complete details", async (t) => {
  register(t);
  empSvc.getEmployees = async () => ({ items: [{ id: 7, firstName: "Rahul", lastName: "Mehta", email: "rahul@gmail.com", phone: "9876543210", role: "employee", jobTitle: "Engineer", status: "active", employeeCode: "EMP7" }], total: 1 });
  userSvc.getUser = async () => ({
    id: 7, first_name: "Rahul", last_name: "Mehta", full_name: "Rahul Mehta", email: "rahul@gmail.com", role: "employee",
    phone: "9876543210", job_title: "Engineer", status: "active", department: "Platform", designation: "Senior Engineer",
    pan_number: "ABCDE1234F", uan_number: "123456789012", bank_account: "000111222", bank_ifsc: "HDFC0001234", city: "Pune", ctc: "1200000",
  });
  const { default: Page } = await import("../src/modules/organization-admin/UserManagementPage.jsx");
  render(withQuery(React.createElement(Page)));
  await settle();
  fireEvent.click(screen.getByTitle("View"));
  await settle();
  assert.ok(screen.getByText("Platform"));
  assert.ok(screen.getByText("Senior Engineer"));
  assert.ok(screen.getByText("ABCDE1234F"));
  assert.ok(screen.getByText("HDFC0001234"));
  cleanup();
});

test("Edit prefills and sends the complete employee details", async (t) => {
  register(t);
  const sent = [];
  empSvc.getEmployees = async () => ({ items: [{ id: 7, firstName: "Rahul", lastName: "Mehta", email: "rahul@gmail.com", phone: "9876543210", role: "employee", jobTitle: "Engineer", status: "active", employeeCode: "EMP7" }], total: 1 });
  userSvc.getUser = async () => ({
    id: 7, first_name: "Rahul", last_name: "Mehta", full_name: "Rahul Mehta", email: "rahul@gmail.com", role: "employee",
    phone: "9876543210", job_title: "Engineer", status: "active", department: "Platform", designation: "Senior Engineer",
    pan_number: "ABCDE1234F", city: "Pune", country: "India", work_email: "rahul@corp.com",
  });
  userSvc.updateUser = async (id, p) => { sent.push([id, p]); return {}; };
  const { default: Page } = await import("../src/modules/organization-admin/UserManagementPage.jsx");
  render(withQuery(React.createElement(Page)));
  await settle();
  fireEvent.click(screen.getByTitle("Edit"));
  await settle();
  assert.equal(screen.getByLabelText(/^Department/).value, "Platform");
  assert.equal(screen.getByLabelText(/^Position \(designation\)/).value, "Senior Engineer");
  assert.equal(screen.getByLabelText(/^PAN/).value, "ABCDE1234F");
  assert.equal(screen.getByLabelText(/^Email/).disabled, true);
  type(/^City/, "Mumbai");
  fireEvent.click(screen.getByRole("button", { name: "Save Changes" }));
  await settle();
  assert.equal(sent.length, 1);
  const [id, p] = sent[0];
  assert.equal(id, 7);
  assert.equal(p.city, "Mumbai");
  assert.equal(p.department_name, "Platform");
  assert.equal(p.designation_name, "Senior Engineer");
  assert.equal(p.pan_number, "ABCDE1234F");
  assert.equal(p.work_email, "rahul@corp.com");
  assert.equal(p.role, "employee");
  cleanup();
});

test("import: an update-only file refreshes the list and says so", async (t) => {
  register(t);
  let loads = 0;
  empSvc.getEmployees = async () => { loads += 1; return { items: [], total: 0 }; };
  empSvc.importEmployees = async () => ({ total_rows: 2, created: 0, updated: 2, skipped: 0, failed: 0, errors: [] });
  const { default: Page } = await import("../src/modules/organization-admin/UserManagementPage.jsx");
  render(withQuery(React.createElement(Page)));
  await settle();
  const before = loads;
  fireEvent.click(screen.getAllByRole("button", { name: /Import/ })[0]);
  await settle();
  const input = document.querySelector('input[type="file"]');
  fireEvent.change(input, { target: { files: [new File(["x"], "people.xlsx")] } });
  await settle();
  fireEvent.click(screen.getByRole("button", { name: "Import" }));
  await settle();
  assert.ok(screen.getByText(/2 updated successfully/));
  assert.ok(loads > before, "the user list was reloaded after an update-only import");
  cleanup();
});
