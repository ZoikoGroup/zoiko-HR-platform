/** Courses → Assign: pick several employees, assign once, see what happened (enrolled, already enrolled, programs joined,
 * programs full). Skills and Reports are no longer Learning tabs. */
import "./support/setup-jsdom.mjs";
import { test, afterEach } from "node:test";
import assert from "node:assert/strict";
import React from "react";
import { render, screen, cleanup, act, fireEvent, within } from "@testing-library/react";

afterEach(() => cleanup());
const settle = (ms = 300) => act(async () => { await new Promise((r) => setTimeout(r, ms)); });

const PEOPLE = [{ id: 5, full_name: "Ann Lee", email: "ann@x.com" }, { id: 6, full_name: "Raj Kumar", email: "raj@x.com" }];

async function mount(t, { course = { id: 3, course_name: "Data Privacy", status: "active" }, fail } = {}) {
  const calls = [];
  t.mock.module("../src/service/hrService.js", { exports: {
    searchLearningPeople: async (term) => ({ items: PEOPLE.filter((p) => !term || p.full_name.toLowerCase().includes(term.toLowerCase())) }),
    assignCourse: async (id, ids) => {
      calls.push([id, ids]);
      if (fail) throw new Error(fail);
      return { course_id: id, enrolled: [{ employee_id: 5, employee_name: "Ann Lee" }], already_enrolled: [{ employee_id: 6, employee_name: "Raj Kumar" }],
        programs_joined: [{ employee_id: 5, employee_name: "Ann Lee", program_id: 1, program_name: "Bootcamp" }], programs_full: [] };
    },
  } });
  const assigned = [];
  const { default: Dialog } = await import(`../src/modules/zoiko-hr/learning/AssignCourseDialog.jsx?t=${Math.random()}`);
  render(React.createElement(Dialog, { course, onClose: () => {}, onAssigned: (r) => assigned.push(r) }));
  await settle();
  return { calls, assigned };
}

test("several people are picked and assigned in one go; the result says what happened", async (t) => {
  const { calls, assigned } = await mount(t);
  const dialog = screen.getByRole("dialog", { name: "Assign course" });
  assert.equal(within(dialog).getByRole("button", { name: "Assign" }).disabled, true, "nobody chosen yet");
  fireEvent.click(screen.getByLabelText("Assign to Ann Lee"));
  fireEvent.click(screen.getByLabelText("Assign to Raj Kumar"));
  assert.deepEqual(within(screen.getByRole("list", { name: "Chosen employees" })).getAllByRole("listitem").map((li) => li.textContent), ["Ann Lee", "Raj Kumar"]);
  fireEvent.click(within(dialog).getByRole("button", { name: "Assign to 2" }));
  await settle();
  assert.deepEqual(calls, [[3, [5, 6]]]);
  const status = screen.getByRole("status").textContent;
  assert.match(status, /Assigned to 1 employee/);
  assert.match(status, /Already enrolled: Raj Kumar/);
  assert.match(status, /Ann Lee → Bootcamp/);
  assert.equal(assigned.length, 1, "the course list is told to refresh");
});

test("the search narrows the list, and a chosen person can be removed again", async (t) => {
  await mount(t);
  fireEvent.change(screen.getByLabelText("Search employees"), { target: { value: "raj" } });
  await settle();
  assert.equal(screen.queryByLabelText("Assign to Ann Lee"), null);
  fireEvent.click(screen.getByLabelText("Assign to Raj Kumar"));
  fireEvent.click(screen.getByRole("button", { name: "Remove Raj Kumar" }));
  assert.equal(screen.queryByRole("list", { name: "Chosen employees" }), null);
});

test("an inactive course cannot be assigned", async (t) => {
  await mount(t, { course: { id: 3, course_name: "Old", status: "inactive" } });
  assert.match(document.body.textContent, /Set it to Active before assigning it/);
  fireEvent.click(screen.getByLabelText("Assign to Ann Lee"));
  assert.equal(screen.getByRole("button", { name: "Assign to 1" }).disabled, true);
});

test("a server refusal is shown in the dialog", async (t) => {
  const { calls } = await mount(t, { fail: "Only an active course can be assigned." });
  fireEvent.click(screen.getByLabelText("Assign to Ann Lee"));
  fireEvent.click(screen.getByRole("button", { name: "Assign to 1" }));
  await settle();
  assert.equal(calls.length, 1);
  assert.match(screen.getByRole("alert").textContent, /Only an active course/);
});

test("Skills and Reports are no longer Learning tabs", async () => {
  const { LEARNING_TABS } = await import("../src/utils/learningAccess.js");
  const keys = LEARNING_TABS.map((t) => t.key);
  assert.ok(!keys.includes("skills") && !keys.includes("reports"));
  assert.ok(["courses", "enrollments", "training-programs", "assessments"].every((k) => keys.includes(k)));
});
