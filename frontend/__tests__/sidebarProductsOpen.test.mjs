/** BUG-59: the Zoiko HR modules are in sight without clicking Products / Zoiko HR, and the person's choice is remembered. */
import "./support/setup-jsdom.mjs";
import { test, afterEach, beforeEach } from "node:test";
import assert from "node:assert/strict";
import React from "react";
import { render, screen, cleanup, act, fireEvent } from "@testing-library/react";

afterEach(() => cleanup());
beforeEach(() => window.localStorage.clear());
const h = React.createElement;
const settle = () => act(async () => { await new Promise((r) => setTimeout(r, 20)); });
const Icon = () => null;

const SECTIONS = [
  { title: "ORGANIZATION ADMIN", items: [{ label: "Dashboard", href: "/organization-admin/dashboard", icon: Icon }] },
  { title: "PRODUCTS", items: [{ label: "Zoiko HR", icon: Icon, children: [
    { label: "Dashboard", href: "/zoiko-hr", icon: Icon },
    { label: "Documents", icon: Icon, children: [{ label: "Employee Documents", href: "/zoiko-hr/documents/employees", icon: Icon }] },
    { label: "Departments", href: "/zoiko-hr/departments/list", icon: Icon },
  ] }] },
];

const mocked = new WeakSet();
async function show(t, { open = true } = {}) {
  if (!mocked.has(t)) {
    mocked.add(t);
    t.mock.module("../src/context/AuthContext.jsx", { exports: { useAuth: () => ({ role: "admin", product: null, products: [], user: { email: "a@x.com" } }) } });
    t.mock.module("../src/hooks/useEntitlements.js", { exports: { useEntitlements: () => ({ entitlements: {}, loading: false, error: null, refetch: () => {} }) } });
    t.mock.module("../src/hooks/useFilteredNavigation.js", { exports: { default: () => SECTIONS } });
    t.mock.module("../src/lib/prefetch.js", { exports: { prefetchRoute: () => {} } });
  }
  const { MemoryRouter } = await import("react-router-dom");
  const { default: Sidebar } = await import(`../src/components/Sidebar.jsx?t=${Math.random()}`);
  render(h(MemoryRouter, { initialEntries: ["/organization-admin/dashboard"] }, h(Sidebar, { open, onClose: () => {} })));
  await settle();
}
const group = () => screen.getByRole("button", { name: /Zoiko HR/ });

test("on first login, away from any Zoiko HR page, Products and Zoiko HR are open and the modules are visible", async (t) => {
  await show(t);
  assert.equal(screen.getByRole("button", { name: /PRODUCTS/ }).getAttribute("aria-expanded"), "true");
  assert.equal(group().getAttribute("aria-expanded"), "true");
  assert.ok(screen.getByRole("link", { name: /Departments/ }));
});

test("closing Zoiko HR is remembered for the next visit, and opening it again too", async (t) => {
  await show(t);
  fireEvent.click(group());
  assert.equal(group().getAttribute("aria-expanded"), "false");
  cleanup();
  await show(t);
  assert.equal(group().getAttribute("aria-expanded"), "false", "stays closed after a reload");
  fireEvent.click(group());
  cleanup();
  await show(t);
  assert.equal(group().getAttribute("aria-expanded"), "true");
});

test("a folded Products section says what it hides instead of looking empty", async (t) => {
  await show(t);
  fireEvent.click(screen.getByRole("button", { name: /PRODUCTS/ }));
  const products = screen.getByRole("button", { name: /PRODUCTS/ });
  assert.equal(products.getAttribute("aria-expanded"), "false");
  assert.match(products.textContent, /1 hidden/);
});
