/** Organization Chart, the "pick or add" field and the Company Profile's people, all on the same records. */
import "./support/setup-jsdom.mjs";
import { test, afterEach, mock } from "node:test";
import assert from "node:assert/strict";
import React from "react";
import { MemoryRouter } from "react-router-dom";
import { render, cleanup, act, screen, fireEvent } from "@testing-library/react";
import { belowIds, departmentTones, isKnownName, lineOf, managerChoices, peopleOfDepartment, searchPeople, treeOf } from "../src/utils/orgStructure.js";
import { typeChoice } from "../src/utils/employmentTypes.js";

afterEach(() => cleanup());
const h = React.createElement;
const settle = (ms = 60) => act(async () => { await new Promise((r) => setTimeout(r, ms)); });
const calls = [];
const STRUCTURE = {
  can_edit: true,
  departments: [{ id: 1, name: "Finance", code: "FIN", parent_id: null, is_active: true, people: 2 }, { id: 2, name: "Payroll", code: "PAY", parent_id: 1, is_active: true, people: 0 }],
  teams: [{ id: 5, name: "Payables", department_id: 1, lead_employee_id: 10, is_active: true, people: 1 }],
  positions: [{ id: 7, title: "Accountant", department_id: 1, people: 1, is_active: true }],
  people: [
    { id: 10, name: "Asha Rao", job_title: "Head of Finance", department_id: 1, manager_id: null, reports: 1, can_approve: true, role: "manager" },
    { id: 11, name: "Ben Lee", job_title: "Accountant", department_id: 1, team_id: 5, manager_id: 10, reports: 1, can_approve: false, role: "employee" },
    { id: 12, name: "Cara Diaz", job_title: "Clerk", department_id: null, manager_id: 11, reports: 0, can_approve: false, role: "employee" },
    { id: 13, name: "Dev Shah", job_title: "Clerk", department_id: 2, manager_id: null, reports: 0, can_approve: false, role: "employee" },
  ],
  attention: { no_manager: 1, no_department: 1, needs_matching: 1, managers_without_access: [11] },
};
const state = { structure: STRUCTURE, positions: [{ id: 7, title: "Accountant", status: "active" }] };
const log = (name, answer = {}) => async (...a) => { calls.push([name, ...a]); return answer; };
mock.module("../src/service/hrService.js", { exports: {
  getOrgStructure: async () => state.structure,
  getStructurePerson: async (id) => ({ id, name: "Ben Lee", department_id: 1, team_id: 5, designation_id: 7, job_title: "Accountant", manager_id: 10, employment_type_key: null,
    effective_employment_type: { name: "Full-time" }, employment_types: [{ id: "et_ft", name: "Full-time", basis: "full_time", active: true }], open_work: [{ label: "review", count: 2 }] }),
  saveStructurePerson: log("savePerson"),
  getStructureMatches: async () => [{ kind: "designation", name: "Acountant", where: [{ label: "candidates", count: 2 }], suggestion: { id: 7, name: "Accountant" } }],
  resolveStructureMatch: log("match"),
  createDepartment: log("createDepartment"), updateDepartment: log("updateDepartment"),
  createTeam: log("createTeam"), updateTeam: log("updateTeam"), deleteTeam: log("deleteTeam"),
  createDesignation: async (p) => { calls.push(["createDesignation", p]); state.positions = [...state.positions, { id: 99, title: p.title, status: "active" }]; return {}; },
  updateDesignation: log("updateDesignation"),
  getDesignations: async () => state.positions, getDepartments: async () => ({ data: [] }), getTeams: async () => [],
} });
mock.module("../src/modules/zoiko-hr/departments/DepartmentLayout.jsx", { exports: { notifyDepartmentsUpdated: () => {} } });
const { default: Chart } = await import("../src/modules/zoiko-hr/organization/OrganizationChart.jsx");
const { default: StructureInput } = await import("../src/components/StructureInput.jsx");
const { PersonLink, CompanyStructureCard } = await import("../src/modules/zoiko-hr/onboarding/CompanyStructure.jsx");
const { AuthContext } = await import("../src/context/AuthContext.jsx");
const { ROLE_DISALLOWED_PREFIXES, ROLES } = await import("../src/config/roles.js");

const open = async (hash = "") => {
  window.location.hash = hash;
  calls.length = 0;
  render(h(MemoryRouter, null, h(Chart)));
  await settle();
};
const text = () => document.body.textContent;
const button = (name) => screen.getByRole("button", { name });

test("nobody disappears from the chart, even in a loop, and a person's own people cannot be their manager", () => {
  const loop = [{ id: 1, name: "A", m: 2 }, { id: 2, name: "B", m: 1 }, { id: 3, name: "C", m: 9 }];
  assert.deepEqual(treeOf(loop, "m").map((n) => n.name), ["A", "B", "C"]);
  assert.deepEqual([...belowIds(STRUCTURE.people, "manager_id", 10)].sort(), [11, 12]);
  assert.deepEqual(managerChoices(STRUCTURE.people, 11, 10).map((p) => p.id), [10, 13]);
});

test("search finds people by department or team and keeps their managers in view", () => {
  const { people, hits } = searchPeople(STRUCTURE, "payables");
  assert.deepEqual([...hits], [11]);
  assert.deepEqual(people.map((p) => p.id), [10, 11]);
  assert.ok(isKnownName(["Payroll  Lead"], " payroll lead"));
});

test("HR sees reporting lines, what is left to finish, and can edit", async () => {
  await open();
  assert.match(text(), /1 person with no manager/);
  assert.match(text(), /No manager set \(1\)/);
  fireEvent.click(button("1 person with no manager"));
  assert.match(text(), /Dev Shah/);
  assert.doesNotMatch(text(), /Asha Rao/, "the top of a line is not a problem to fix");
});

test("a department shows its people under their managers, and a line is everyone above plus direct reports", () => {
  const { people, hits } = peopleOfDepartment(searchPeople(STRUCTURE, ""), 2);
  assert.deepEqual([people.map((p) => p.id), [...hits]], [[13], [13]]);
  assert.deepEqual([...lineOf(STRUCTURE.people, 11)].sort(), [10, 11, 12]);
  assert.equal(departmentTones(STRUCTURE.departments).size, 2);
});

test("a card opens that person's place; both views show everybody, administrators without reports too", async () => {
  state.structure = { ...STRUCTURE, people: [...STRUCTURE.people, { id: 14, name: "Eve Admin", job_title: "Owner", department_id: null, manager_id: null, reports: 0, role: "admin" }] };
  await open();
  state.structure = STRUCTURE;
  for (const view of ["Chart", "By manager"]) {
    fireEvent.click(button(view));
    for (const p of [...STRUCTURE.people, { name: "Eve Admin" }]) assert.ok(text().includes(p.name), `${view}: ${p.name}`);
    assert.ok(screen.getAllByRole("button", { name: "Edit Asha Rao" }).length, view);
  }
  fireEvent.click(screen.getAllByRole("button", { name: "See Ben Lee's details" })[0]);
  const panel = screen.getByRole("complementary", { name: /Ben Lee/ }).textContent;
  assert.match(panel, /Payables.*Reports to.*Asha Rao.*report to them \(1\).*Cara Diaz/);
  assert.match(panel, /cannot approve requests/);
  fireEvent.keyDown(document, { key: "Escape" });
  assert.equal(screen.queryByRole("complementary"), null);
});

test("someone without edit rights sees the chart and no edit controls", async () => {
  state.structure = { ...STRUCTURE, can_edit: false, attention: undefined };
  await open();
  state.structure = STRUCTURE;
  assert.match(text(), /Ben Lee/);
  assert.equal(screen.queryAllByRole("button", { name: /^Edit/ }).length, 0);
  assert.equal(screen.queryByRole("tab", { name: /Names to match/ }), null);
});

test("a new manager: only what changed is sent, and open reviews move only when ticked", async () => {
  await open();
  fireEvent.click(button("Edit Ben Lee"));
  await settle();
  fireEvent.mouseDown(document.getElementById("org-person-manager"));
  await settle(20);
  const names = screen.getAllByRole("option").map((o) => o.textContent);
  assert.ok(names.some((n) => /Dev Shah/.test(n)) && !names.some((n) => /Cara Diaz|Ben Lee/.test(n)), names.join());
  fireEvent.mouseDown(screen.getAllByRole("option").find((o) => /Dev Shah/.test(o.textContent)));
  fireEvent.click(screen.getAllByRole("option").find((o) => /Dev Shah/.test(o.textContent)) || document.body);
  await settle(20);
  assert.match(text(), /cannot approve requests yet/);
  fireEvent.click(screen.getByRole("checkbox", { name: /hand over 2 open reviews/ }));
  fireEvent.click(button("Save"));
  await settle();
  assert.deepEqual(calls, [["savePerson", 11, { manager_id: 13, move_open_work: false }]]);
});

test("a department is added with a code made from its name", async () => {
  await open("departments");
  fireEvent.click(button("Add department"));
  fireEvent.change(document.getElementById("org-dept-name"), { target: { value: "Human Resources" } });
  fireEvent.click(screen.getAllByRole("button", { name: "Add department" }).pop());
  await settle();
  assert.deepEqual(calls, [["createDepartment", { name: "Human Resources", code: "HR", parent_id: null, head_employee_id: null }]]);
});

test("an unclear name is linked to the position HR chooses", async () => {
  await open("matches");
  assert.match(text(), /“Acountant” is not one of your positions/);
  fireEvent.click(button("Use this position"));
  await settle();
  assert.deepEqual(calls, [["match", { kind: "designation", name: "Acountant", target_id: 7 }]]);
});

function Field({ role }) {
  const [v, setV] = React.useState("");
  return h(AuthContext.Provider, { value: { role } }, h(StructureInput, { kind: "position", id: "x", value: v, onChange: setV }));
}

test("the position field says when a name is new, and HR adds it once from there", async () => {
  calls.length = 0;
  render(h(Field, { role: "hr_admin" }));
  await settle();
  const input = document.getElementById("x");
  fireEvent.change(input, { target: { value: "accountant" } });
  assert.doesNotMatch(text(), /Not one of/);
  fireEvent.change(input, { target: { value: "Payroll Lead" } });
  fireEvent.click(button("Add “Payroll Lead”"));
  await settle();
  assert.deepEqual(calls, [["createDesignation", { title: "Payroll Lead" }]]);
  assert.match(text(), /was added to your positions/);
});

test("a manager can still use a new name but not add it", async () => {
  render(h(Field, { role: "manager" }));
  await settle();
  fireEvent.change(document.getElementById("x"), { target: { value: "Night Auditor" } });
  assert.match(text(), /You can still use it\. HR will match it/);
  assert.equal(screen.queryByRole("button", { name: /Add/ }), null);
});

test("the Company Profile shows the live structure, and says when a named person has left", () => {
  render(h(MemoryRouter, null, h(CompanyStructureCard, { structure: { departments: [{ id: 1, name: "Finance", people: 2 }], teams: 1, positions: 3, people: 4, managers: [{ id: 10, name: "Asha Rao", reports: 1 }] } }),
    h(PersonLink, { field: "signatory_employee_id", value: 44, savedName: "Old Boss", left: true, choices: [{ id: 10, name: "Asha Rao" }], onChange: () => {} })));
  assert.match(text(), /Finance \(2\)/);
  assert.match(text(), /Asha Rao \(1 person\)/);
  assert.match(text(), /Old Boss no longer works here\. Choose someone else/);
});

test("employee forms keep the organization's type and the fixed one together; probation stays a stage", () => {
  const types = [{ id: "et_i", name: "Interns", basis: "internship", active: true }];
  assert.deepEqual(typeChoice(types, "et_i"), { employment_type_key: "et_i", employment_type: "intern" });
  assert.deepEqual(typeChoice(types, "probation"), { employment_type_key: "", employment_type: "probation" });
  assert.deepEqual(typeChoice(types, "", "probation"), { employment_type_key: "", employment_type: "full_time" });
});

test("organization admins can open the chart", () => {
  assert.ok(!ROLE_DISALLOWED_PREFIXES[ROLES.ADMIN].some((p) => "/zoiko-hr/organization".startsWith(p)));
});
