/** HR Admin BUG-5: the My Organization cards open the list behind each number. */
import "./support/setup-jsdom.mjs";
import { test, afterEach } from "node:test";
import assert from "node:assert/strict";
import React from "react";
import { MemoryRouter, Routes, Route, useLocation } from "react-router-dom";
import { render, screen, cleanup, act, fireEvent } from "@testing-library/react";

afterEach(() => cleanup());
const settle = () => act(async () => { await new Promise((r) => setTimeout(r, 60)); });
const ORG = { name: "Northwind", status: "active", subscription_status: "active", total_employees: 12, active_employees: 10,
  hr_admins: 2, max_users: 50 };

function Where() { const l = useLocation(); return React.createElement("p", { "data-testid": "where" }, l.pathname + l.search); }

async function renderPage(t) {
  t.mock.module("../src/service/orgAdminService.js", { exports: { getOrganizationDetails: async () => ({ ...ORG }) } });
  t.mock.module("../src/components/OrganizationLogoCard.jsx", { exports: { default: () => null } });
  t.mock.module("../src/components/DelinquencyBanner.jsx", { exports: { default: () => null } });
  t.mock.module("../src/context/AuthContext.jsx", { exports: { useAuth: () => ({ user: { organization_id: 1, role: "hr_admin" } }) } });
  const { default: Page } = await import(`../src/modules/hr-admin/OrganizationPage.jsx?t=${Math.random()}`);
  render(React.createElement(MemoryRouter, { initialEntries: ["/hr-admin/my-organization"] },
    React.createElement(Routes, null,
      React.createElement(Route, { path: "/hr-admin/my-organization", element: React.createElement(Page) }),
      React.createElement(Route, { path: "*", element: React.createElement(Where) }))));
  await settle();
}

for (const [label, target] of [
  ["Total employees", "/hr-admin/employees"],
  ["Active employees", "/hr-admin/employees?status=active"],
  ["HR administrators", "/settings/user-management?role=hr_admin"],
  ["User capacity", "/settings/user-management"],
]) {
  test(`"${label}" opens ${target}`, async (t) => {
    await renderPage(t);
    const card = screen.getByText(label).closest("a");
    assert.ok(card, `${label} is a link`);
    fireEvent.click(card);
    assert.equal(screen.getByTestId("where").textContent, target);
  });
}
