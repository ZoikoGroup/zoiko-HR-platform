/**
 * __tests__/assistantWorkflowPlan.test.mjs
 * -----------------------------------------
 * The Workflow Agent's card: for "Prepare onboarding" the person sees the plan they are approving (not a leave form),
 * nothing runs before the approve step, and the result lists what was done. Leave keeps its own editable form.
 */
import "./support/setup-jsdom.mjs";
import { test, mock } from "node:test";
import assert from "node:assert/strict";
import React from "react";
import { render, screen, cleanup, act, fireEvent } from "@testing-library/react";

async function waitForCondition(predicate, { timeout = 3000, interval = 20 } = {}) {
  const start = Date.now();
  for (;;) {
    if (predicate()) return;
    if (Date.now() - start > timeout) throw new Error("condition not met");
    await act(async () => { await new Promise((r) => setTimeout(r, interval)); });
  }
}

const onboarding = (over = {}) => ({
  id: 7, workflow_type: "prepare_onboarding", status: "draft", version: 1, fields: [{ field_name: "new_hire_id", field_value: 4 }],
  validation_messages: [], confirmation_token: null, title: "Prepare onboarding", submit_label: "Prepare onboarding",
  confirm_label: "Approve this plan", success_text: "Onboarding prepared.", editable: false,
  summary: "Jane HR — HR Executive, joining 21 Dec 2026", plan: ["Assign the onboarding checklist: Standard onboarding", "Ask Jane for: Identity proof"],
  notes: ["Still missing on the record: department."], result_lines: [], ...over,
});

// One mock for the whole file (a module mocked per test stays cached); each test sets what the "server" answers.
const server = { states: [], calls: [], i: 0 };
const answer = (name) => async () => { server.calls.push(name); return server.states[Math.min(server.i++, server.states.length - 1)]; };
mock.module("../src/service/assistantService.js", { exports: {
  getWorkflow: async () => server.states[0], updateWorkflowFields: async () => { server.calls.push("update"); return server.states[0]; },
  validateWorkflow: answer("validate"), confirmWorkflow: answer("confirm"), executeWorkflow: answer("execute"), cancelWorkflow: answer("cancel"),
} });
const { default: WorkflowPanel } = await import("../src/modules/shared-layers/assistant/WorkflowPanel.jsx");

async function show(_t, states) {
  Object.assign(server, { states, calls: [], i: 1 });       // i = 1: the first state is what getWorkflow returned
  render(React.createElement(WorkflowPanel, { workflowId: 7 }));
  await waitForCondition(() => screen.queryByText("Prepare onboarding", { selector: "h4" }) || screen.queryByText("Leave request draft"));
  return server.calls;
}

test("the plan is shown as what the person approves, with no leave form and no edit fields", async (t) => {
  await show(t, [onboarding()]);
  assert.ok(screen.getByText("Jane HR — HR Executive, joining 21 Dec 2026"));
  assert.ok(screen.getByText("If you approve, I will"));
  assert.ok(screen.getByText("Assign the onboarding checklist: Standard onboarding"));
  assert.ok(screen.getByText("Still missing on the record: department."));
  assert.equal(screen.queryByText("Leave type"), null);
  assert.equal(screen.queryAllByRole("textbox").length, 0);
  cleanup();
});

test("nothing runs until the person walks check, approve, then the final button", async (t) => {
  const calls = await show(t, [
    onboarding(), onboarding({ status: "validated", confirmation_token: "tok" }),
    onboarding({ status: "awaiting_confirmation" }),
    onboarding({ status: "completed", result_lines: ["Checklist: 1 items assigned", "Documents: 1 on file or requested, 1 waiting for the new hire"] }),
  ]);
  assert.deepEqual(calls, []);
  fireEvent.click(screen.getByText("Check the plan"));
  await waitForCondition(() => screen.queryByText("Approve this plan"));
  assert.deepEqual(calls, ["validate"], "the plan is checked, nothing executed");
  fireEvent.click(screen.getByText("Approve this plan"));
  await waitForCondition(() => screen.queryByText("Prepare onboarding", { selector: "button" }));
  assert.deepEqual(calls, ["validate", "confirm"], "approved, still not executed");
  fireEvent.click(screen.getByText("Prepare onboarding", { selector: "button" }));
  await waitForCondition(() => screen.queryByText("Onboarding prepared."));
  assert.deepEqual(calls, ["validate", "confirm", "execute"]);
  assert.ok(screen.getByText("Checklist: 1 items assigned"));
  cleanup();
});

test("a leave request keeps its own editable form", async (t) => {
  await show(t, [{ id: 3, workflow_type: "book_leave", status: "draft", version: 1, fields: [], validation_messages: [], editable: true, title: "Leave request draft" }]);
  assert.ok(screen.getByText("Leave type"));
  assert.ok(screen.getByText("Save & validate"));
  cleanup();
});

test("a change that needs a second person can't be run until they approve it", async (t) => {
  await show(t, [onboarding({ status: "awaiting_confirmation", needs_second_approval: true, second_approved: false,
    second_reason: "Changing someone's department needs a second person to approve it." })]);
  assert.ok(screen.getByText(/Waiting for a second person to approve this/));
  assert.equal(screen.queryByText("Prepare onboarding", { selector: "button" }), null, "no run button before the second approval");
  cleanup();
  await show(t, [onboarding({ status: "awaiting_confirmation", needs_second_approval: true, second_approved: true })]);
  assert.ok(screen.getByText("Prepare onboarding", { selector: "button" }), "the run button appears once approved");
  assert.equal(screen.queryByText(/Waiting for a second person/), null);
  cleanup();
});
