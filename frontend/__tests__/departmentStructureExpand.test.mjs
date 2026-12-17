/** Departments QA BUG-39: Expand All / Collapse All work and stay put (a refresh used to re-open everything), and with
 *  no sub-units they are disabled and say why. */
import "./support/setup-jsdom.mjs";
import { test, afterEach } from "node:test";
import assert from "node:assert/strict";
import React from "react";
import { render, screen, cleanup, act, fireEvent } from "@testing-library/react";

afterEach(() => cleanup());
const settle = () => act(async () => { await new Promise((r) => setTimeout(r, 30)); });
const h = React.createElement;
const state = { departments: [] };

async function page(t, departments) {
  state.departments = departments;
  t.mock.module("react-router-dom", { exports: { NavLink: ({ children }) => h("a", null, children), useNavigate: () => () => {} } });
  t.mock.module("../src/modules/zoiko-hr/departments/DepartmentLayout.jsx", { exports: {
    default: ({ children }) => h("div", null, children),
    useDepartmentData: () => ({ departments: state.departments, loading: false, refresh: () => {}, lastUpdated: null, isRefreshing: false }),
    notifyDepartmentsUpdated: () => {},
  } });
  const { default: Page } = await import(`../src/modules/zoiko-hr/departments/department-structure.jsx?t=${Math.random()}`);
  const view = render(h(Page));
  await settle();
  return { Page, view };
}
const dept = (id, name, parent_id = null) => ({ id, name, code: name.slice(0, 3).toUpperCase(), parent_id, is_active: true, budget: 0, spent_budget: 0 });
const shown = () => [...document.querySelectorAll('[data-testid="dept-node"]')].map((n) => n.dataset.name);
const btn = (name) => screen.getByRole("button", { name: new RegExp(`^${name}$`) });

test("with no sub-units the buttons are not offered and the bar says why", async (t) => {
  await page(t, [dept(1, "Marketing"), dept(2, "Management")]);
  assert.equal(screen.queryByRole("button", { name: /^Expand All$/ }), null);
  assert.equal(screen.queryByRole("button", { name: /^Collapse All$/ }), null);
  assert.match(screen.getByTestId("branch-count").textContent, /No sub-units yet/);
});

test("Collapse All closes every branch and a refresh does not re-open it; Expand All opens them all", async (t) => {
  const tree = [dept(1, "Engineering"), dept(2, "Frontend", 1), dept(3, "Widgets", 2), dept(4, "Sales")];
  const { Page, view } = await page(t, tree);
  assert.deepEqual(shown(), ["Engineering", "Frontend", "Sales"], "top branches start open");
  assert.equal(screen.getByTestId("branch-count").textContent, "1 of 2 branches open");
  fireEvent.click(btn("Collapse All"));
  await settle();
  assert.deepEqual(shown(), ["Engineering", "Sales"]);
  assert.equal(btn("Collapse All").disabled, true);
  state.departments = tree.map((d) => ({ ...d }));                     // the page's poll brings a fresh copy
  view.rerender(h(Page));
  await settle();
  assert.deepEqual(shown(), ["Engineering", "Sales"], "still collapsed after a refresh");
  fireEvent.click(btn("Expand All"));
  await settle();
  assert.deepEqual(shown(), ["Engineering", "Frontend", "Widgets", "Sales"], "every level opens");
  assert.equal(screen.getByTestId("branch-count").textContent, "2 of 2 branches open");
  assert.equal(btn("Expand All").disabled, true);
});
