/** Company Profile › Employment types, and the notice rule dropdown that lists only them. */
import "./support/setup-jsdom.mjs";
import { test, afterEach, mock } from "node:test";
import assert from "node:assert/strict";
import React from "react";
import { MemoryRouter } from "react-router-dom";
import { render, screen, cleanup, act, fireEvent } from "@testing-library/react";

afterEach(() => cleanup());
const settle = () => act(async () => { await new Promise((r) => setTimeout(r, 80)); });
const FIELDS = [
  { key: "employment_types", group: "employment", label: "Employment types", kind: "employment_types", required: false, options: null },
  { key: "notice_rules", group: "legal", label: "Employee notice period rules", kind: "notice_rules", required: false, options: null },
];
const OPTIONS = { bases: [{ value: "full_time", label: "Full-time" }, { value: "contract", label: "Contract or fixed-term" }],
  suggestions: [{ id: "et_full_time", name: "Full-time employees", basis: "full_time", active: true },
    { id: "et_temporary", name: "Temporary employees", basis: "contract", active: true }] };
const rule = (employee_type, value = 30) => ({ employee_type, applies_when: "any", value, unit: "calendar_days", active: true });
const FULL = { id: "et_full_time", name: "Full-time employees", basis: "full_time", active: true };

// the page's modules are loaded once per file, so the mocked service reads the current test's `server`
const server = { profile: {}, usage: {}, fail: null, saved: [] };
const view = (p) => ({ profile: { ...server.profile, ...p }, completeness: { percent: 100, missing: [], complete: true }, fields: FIELDS,
  employment_type_options: { ...OPTIONS, usage: server.usage }, engagement_profile_names: { "jane-hr": "Jane HR", "standard-employee": "Standard Employee" } });
const hr = await import("../src/service/hrService.js");
mock.module("../src/service/hrService.js", { exports: { ...hr, getCompanyProfile: async () => view({}),
  saveCompanyProfile: async (p) => {
    if (server.fail) throw Object.assign(new Error("No"), { detail: { errors: server.fail } });
    server.saved.push(p);
    return view(p);
  } } });
const docs = await import("../src/service/docTemplatesService.js");
mock.module("../src/service/docTemplatesService.js", { exports: { ...docs, listLegalEntities: async () => ({ items: [] }) } });
const { default: Page } = await import("../src/modules/zoiko-hr/company-profile.jsx");

async function open(t, profile, usage = {}, fail = null) {
  Object.assign(server, { profile, usage, fail, saved: [] });
  render(React.createElement(MemoryRouter, null, React.createElement(Page)));
  await settle();
  return server.saved;
}
const choices = (n) => [...screen.getByLabelText(`Rule ${n}: employment type`).options].map((o) => o.textContent);
const save = async () => { fireEvent.click(screen.getByRole("button", { name: "Save changes" })); await settle(); };

test("a type added here is in the notice rule dropdown at once and both are saved together", async (t) => {
  const saved = await open(t, { employment_types: [], notice_rules: [rule("all")] });
  assert.deepEqual(choices(1), ["All employees"]);
  fireEvent.click(screen.getByRole("button", { name: "Full-time employees" }));
  fireEvent.click(screen.getByRole("button", { name: "Add your own type" }));
  assert.deepEqual(choices(1), ["All employees", "Full-time employees"], "a type without a name is not offered");
  assert.equal(document.activeElement, screen.getByLabelText("Employment type 2: name"));
  fireEvent.change(screen.getByLabelText("Employment type 2: name"), { target: { value: "Seasonal staff" } });
  assert.deepEqual(choices(1), ["All employees", "Full-time employees", "Seasonal staff"]);
  const id = [...screen.getByLabelText("Rule 1: employment type").options][2].value;
  assert.match(id, /^et_c_[a-z0-9]{8}$/);
  fireEvent.change(screen.getByLabelText("Rule 1: employment type"), { target: { value: id } });
  assert.equal(screen.getByRole("button", { name: "Remove Seasonal staff" }).disabled, true, "a rule uses it");
  await save();
  assert.deepEqual(saved[0].employment_types.map((x) => x.name), ["Full-time employees", "Seasonal staff"]);
  assert.equal(saved[0].notice_rules[0].employee_type, id);
});

test("an engagement profile or a person is never an option; an old rule asks for a type", async (t) => {
  const saved = await open(t, { employment_types: [FULL], notice_rules: [rule("all"), rule("jane-hr", 45), rule("gone", 5)] });
  for (const n of [1, 2, 3]) assert.ok(!choices(n).some((c) => /Jane|Standard|gone/.test(c)), choices(n).join());
  assert.deepEqual(choices(2), ["Choose a type", "All employees", "Full-time employees"]);
  assert.match(document.body.textContent, /made for the engagement profile “Jane HR” and still applies only to people on it/);
  assert.match(document.body.textContent, /no longer in your settings/);
  fireEvent.change(screen.getByLabelText("Rule 2: employment type"), { target: { value: "et_full_time" } });
  assert.deepEqual(choices(2), ["All employees", "Full-time employees"]);
  await save();
  assert.deepEqual(saved[0].notice_rules.map((r) => r.employee_type), ["all", "et_full_time", "gone"]);
});

test("a used type can be renamed and deactivated, not removed; an inactive one stays only on its own rule", async (t) => {
  await open(t, { employment_types: [FULL, { ...OPTIONS.suggestions[1] }], notice_rules: [rule("all"), rule("et_temporary", 5)] },
    { et_full_time: { employees: 2, hires: 0, offers: 1, profiles: 0, rules: 0 } });
  assert.match(document.body.textContent, /Used by 2 employees, 1 offer\./);
  assert.equal(screen.getByRole("button", { name: "Remove Full-time employees" }).disabled, true);
  assert.equal(screen.getByLabelText("Employment type 1: counts as").disabled, true);
  assert.equal(screen.getByLabelText("Employment type 2: counts as").disabled, false);
  fireEvent.click(screen.getByRole("button", { name: "Deactivate Temporary employees" }));
  assert.deepEqual(choices(1), ["All employees", "Full-time employees"]);
  assert.deepEqual(choices(2), ["All employees", "Full-time employees", "Temporary employees (inactive)"]);
  fireEvent.click(screen.getByRole("button", { name: "Move Temporary employees up" }));
  assert.equal(screen.getByLabelText("Employment type 1: name").value, "Temporary employees");
});

test("the server's message is shown next to the list", async (t) => {
  await open(t, { employment_types: [], notice_rules: [rule("all")] }, {}, { employment_types: "“Jane HR” is a person's name." });
  fireEvent.click(screen.getByRole("button", { name: "Full-time employees" }));
  await save();
  assert.ok(screen.getAllByRole("alert").some((a) => /is a person's name/.test(a.textContent)));
});

test("helpers: the only type for a basis, and choices", async () => {
  const { onlyTypeFor, typeChoices } = await import("../src/utils/employmentTypes.js");
  const types = [FULL, { id: "a", name: "Contract", basis: "contract", active: true }, { id: "b", name: "Temp", basis: "contract", active: true }];
  assert.equal(onlyTypeFor(types, "full_time"), "et_full_time");
  assert.equal(onlyTypeFor(types, "contract"), "");
  assert.deepEqual(typeChoices([{ ...FULL, active: false }], ""), []);
});
