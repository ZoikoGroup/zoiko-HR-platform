/** HR Admin BUG-6: the Employees tabs open their own sections for an HR admin, and only the section on screen is underlined. */
import "./support/setup-jsdom.mjs";
import { test, afterEach } from "node:test";
import assert from "node:assert/strict";
import React from "react";
import { MemoryRouter } from "react-router-dom";
import { render, screen, cleanup } from "@testing-library/react";
import SubNav, { activeEmployeeTab } from "../src/pages/Peoples/Employees/EmployeeManagement/EmployeeManagementTabs.jsx";
import { ROLES, ROLE_ALLOWED_PREFIXES, ROLE_DISALLOWED_PREFIXES } from "../src/config/roles.js";

afterEach(() => cleanup());

const allowed = (role, path) => !(ROLE_DISALLOWED_PREFIXES[role] || []).some((p) => path === p || path.startsWith(`${p}/`))
  && ROLE_ALLOWED_PREFIXES[role].some((p) => path === p || path.startsWith(p.endsWith("/") ? p : `${p}/`));

test("every Employees tab, and an employee's profile, is open to an HR admin", () => {
  for (const path of ["/zoiko-hr/employee-management", "/zoiko-hr/employee-management/employees", "/zoiko-hr/employee-management/employees/7",
    "/zoiko-hr/employee-management/organization", "/zoiko-hr/employee-management/lifecycle", "/zoiko-hr/employee-management/reports"]) {
    assert.ok(allowed(ROLES.HR_ADMIN, path), `${path} blocked for HR admin`);
  }
});

test("the tab for the page on screen is the only one marked", () => {
  assert.equal(activeEmployeeTab("/zoiko-hr/employee-management"), "/zoiko-hr/employee-management");
  assert.equal(activeEmployeeTab("/zoiko-hr/employee-management/employees/7"), "/zoiko-hr/employee-management/employees");
  assert.equal(activeEmployeeTab("/hr-admin/employees"), "/zoiko-hr/employee-management/employees");
  assert.equal(activeEmployeeTab("/zoiko-hr/employee-management/reports"), "/zoiko-hr/employee-management/reports");
  render(React.createElement(MemoryRouter, { initialEntries: ["/hr-admin/employees"] }, React.createElement(SubNav)));
  const current = screen.getAllByRole("link").filter((a) => a.getAttribute("aria-current") === "page");
  assert.deepEqual(current.map((a) => a.textContent), ["Employees"]);
  assert.equal(screen.getByRole("link", { name: "Reports" }).getAttribute("href"), "/zoiko-hr/employee-management/reports");
});
