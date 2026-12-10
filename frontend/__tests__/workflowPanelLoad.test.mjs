/**
 * __tests__/workflowPanelLoad.test.mjs
 * --------------------------------------
 * The chat's request panel (leave booking) never spins forever: when the request cannot be loaded it says so and offers
 * "Try again", which loads it (live test 2026-12-10: "Loading request..." stayed on screen after a failed load).
 */
import "./support/setup-jsdom.mjs";
import { test } from "node:test";
import assert from "node:assert/strict";
import React from "react";
import { render, screen, cleanup, act, fireEvent } from "@testing-library/react";

async function waitFor(predicate, { timeout = 3000, interval = 20 } = {}) {
  const start = Date.now();
  for (;;) {
    if (predicate()) return;
    if (Date.now() - start > timeout) throw new Error("condition not met");
    await act(async () => { await new Promise((r) => setTimeout(r, interval)); });
  }
}

const WF = { id: 5, workflow_type: "book_leave", status: "draft", version: 1, confirmation_token: null, validation_messages: [],
  fields: [{ field_name: "leave_type", field_value: "annual", is_valid: true, validation_message: null }] };

test("a request that cannot be loaded says so and can be loaded again", async (t) => {
  t.after(cleanup);
  let calls = 0;
  t.mock.module("../src/service/assistantService.js", {
    namedExports: {
      getWorkflow: async () => {
        calls += 1;
        if (calls === 1) throw new Error("The server took too long to respond. Please try again.");
        return WF;
      },
      updateWorkflowFields: async () => WF, validateWorkflow: async () => WF, confirmWorkflow: async () => WF,
      executeWorkflow: async () => WF, cancelWorkflow: async () => WF,
    },
  });
  const { default: WorkflowPanel } = await import(`../src/modules/shared-layers/assistant/WorkflowPanel.jsx?t=${Date.now()}`);
  render(React.createElement(WorkflowPanel, { workflowId: 5 }));
  await waitFor(() => screen.queryByRole("alert") !== null);
  assert.match(screen.getByRole("alert").textContent, /Couldn't load this request: The server took too long/);
  assert.equal(screen.queryByText(/Loading request/), null, "no endless spinner");
  await act(async () => { fireEvent.click(screen.getByRole("button", { name: "Try again" })); });
  await waitFor(() => screen.queryByRole("alert") === null && screen.queryByText(/Loading request/) === null);
  assert.equal(calls, 2);
  cleanup();
});
