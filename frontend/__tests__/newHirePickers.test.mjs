/** New hire form: Department and Manager are type-to-search pickers. A department can be created from the picker
 * (typed name or "+ Create new department"); a manager is found by name, e-mail, role or job title. */
import "./support/setup-jsdom.mjs";
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { defaultMatch } from "../src/components/SearchableSelect.jsx";

const src = readFileSync(new URL("../src/modules/zoiko-hr/onboarding/new-hires.jsx", import.meta.url), "utf8");

test("department and manager use the searchable picker, and a new department can be created from it", () => {
  assert.match(src, /<SearchableSelect id="nh-department"[\s\S]*?allowCustom/);
  assert.match(src, /\+ Create new department/);
  assert.match(src, /<NewDepartmentDialog departments=\{departments\} initialName=\{creatingDept\}/);
  assert.match(src, /onDepartmentCreated=\{\(d\) => setDepartmentList/);
  assert.match(src, /<SearchableSelect id="nh-manager"/);
  assert.doesNotMatch(src, /<select id="nh-department"|<select id="nh-manager"/);
});

test("a manager is found by name, e-mail, role or job title and shows who they are", async () => {
  const { managerOption } = await import(`../src/modules/zoiko-hr/onboarding/new-hires.jsx?t=${Math.random()}`);
  const anita = managerOption({ id: 7, first_name: "Anita", last_name: "Rao", email: "anita.rao@brightpath-analytics.com",
    role: "hr_admin", job_title: "People Partner" });
  assert.equal(anita.label, "Anita Rao");
  assert.match(anita.sub, /People Partner · HR Admin/);
  assert.match(anita.sub, /anita\.rao@brightpath-analytics\.com/);
  for (const q of ["anita", "brightpath", "hr admin", "people partner"]) assert.ok(defaultMatch(anita, q), q);
  const noName = managerOption({ id: 8, email: "ops@brightpath-analytics.com", role: "admin" });
  assert.equal(noName.label, "ops@brightpath-analytics.com");
  assert.ok(defaultMatch(noName, "organization admin"));
});

test("the manager list shows names and job titles as the API sends them (camelCase)", async () => {
  const { managerOption } = await import("../src/modules/zoiko-hr/onboarding/new-hires.jsx");
  const o = managerOption({ id: 4, fullName: "Arjun Nair", jobTitle: "Finance Lead", role: "manager", email: "arjun.nair@northwind-traders.com" });
  assert.equal(o.label, "Arjun Nair");
  assert.match(o.sub, /Finance Lead · Manager — arjun\.nair@northwind-traders\.com/);
});
