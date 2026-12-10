/** Leave QA BUG-52: the Department filter lists the organisation's departments, not only names on employee records. */
import "./support/setup-jsdom.mjs";
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

test("every department, active first; inactive ones marked; names from employees merged; one per name", async (t) => {
  t.mock.module("react-router-dom", { exports: { NavLink: () => null, Link: () => null, useNavigate: () => () => {}, useLocation: () => ({ pathname: "/" }), useSearchParams: () => [new URLSearchParams()] } });
  const { departmentChoices } = await import(`../src/modules/zoiko-hr/leave/leave-requests.jsx?t=${Math.random()}`);
  const res = { data: [{ id: 1, name: "Management", is_active: true }, { id: 2, name: "engineering", is_active: false },
    { id: 3, name: "Marketing", is_active: true }] };
  const got = departmentChoices(res, ["management", "Sales"]);
  assert.deepEqual(got.map((d) => [d.name, d.inactive]), [["Management", false], ["Marketing", false], ["Sales", false], ["engineering", true]]);
  assert.deepEqual(departmentChoices(null, []), []);
});

test("the page loads departments and marks inactive ones", () => {
  const src = readFileSync(new URL("../src/modules/zoiko-hr/leave/leave-requests.jsx", import.meta.url), "utf8");
  assert.match(src, /getDepartments\(\{ include_inactive: true \}\)/);
  assert.match(src, /\{dept\.inactive \? " \(inactive\)" : ""\}/);
});
