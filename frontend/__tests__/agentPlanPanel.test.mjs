/**
 * __tests__/agentPlanPanel.test.mjs
 * -----------------------------------
 * M6 workflow agent plan panel in the Copilot chat: nothing has run when it appears; steps already done or not possible
 * yet cannot be chosen and say why; a step that e-mails or notifies someone needs its own "Yes, send it"; confirming
 * sends exactly the chosen steps and runs them; results and retries are shown; a stale plan says to ask again.
 */
import "./support/setup-jsdom.mjs";
import { test } from "node:test";
import assert from "node:assert/strict";
import React from "react";
import { MemoryRouter } from "react-router-dom";
import { render, screen, cleanup, act, fireEvent } from "@testing-library/react";

async function waitFor(predicate, { timeout = 3000, interval = 20 } = {}) {
  const start = Date.now();
  for (;;) {
    if (predicate()) return;
    if (Date.now() - start > timeout) throw new Error("condition not met");
    await act(async () => { await new Promise((r) => setTimeout(r, interval)); });
  }
}

const step = (step_id, title, over = {}) => ({ step_id, title, kind: "internal", state: "proposed", selected: false,
  detail: `Will ${title.toLowerCase()}`, requires: [], result: null, failure_code: null, failure_message: null, ...over });

const PLAN = {
  id: 9, goal_id: "prepare_onboarding", goal_title: "Prepare the onboarding", subject_label: "Nora Newstarter (Analyst)",
  state: "proposed", fingerprint: "f".repeat(64), stop_code: null,
  steps: [
    step("assign_checklists", "Assign onboarding checklists", { kind: "outward", detail: "Assign 'IT setup'; 1 task owner(s) are notified" }),
    step("request_documents", "Request documents from the new hire", { state: "not_needed", detail: "The required documents are already requested" }),
    step("prepare_welcome_letter", "Prepare the welcome letter", { state: "unavailable", failure_message: "The welcome letter is prepared for the new hire's employee account." }),
    step("send_portal_invite", "Send the pre-onboarding portal invite", { kind: "outward", detail: "E-mail the pre-onboarding portal link to Nora Newstarter" }),
  ],
};

async function renderPanel(t, { plan = PLAN, after, confirmError } = {}) {
  const calls = { confirm: [], run: [], cancel: [] };
  t.after(cleanup);                                               // also when an assertion fails
  t.mock.module("../src/service/copilotAgentService.js", {
    exports: {
      getPlan: async () => plan,
      confirmPlan: async (p, steps, outward) => {
        calls.confirm.push([steps, outward]);
        if (confirmError) throw confirmError;
        return { ...p, state: "confirmed", fingerprint: null };
      },
      runPlan: async (p) => { calls.run.push(p.id); return after; },
      cancelPlan: async (p) => { calls.cancel.push(p.id); return { ...p, state: "cancelled" }; },
      agentErrorText: (e) => (e?.code === "RECORD_CHANGED" ? "The new hire's record changed since this plan was made." : "error"),
      stopText: (c) => (c ? `Stopped: ${c}` : null),
    },
  });
  const mod = await import(`../src/modules/shared-layers/assistant/AgentPlanPanel.jsx?t=${Date.now()}-${Math.random()}`);
  render(React.createElement(MemoryRouter, null, React.createElement(mod.default, { planId: plan.id })));
  await waitFor(() => screen.queryByText(/Loading the plan/) === null);
  return calls;
}

const button = (re) => screen.getByRole("button", { name: re });

test("nothing has run; done and impossible steps say why and cannot be chosen", async (t) => {
  await renderPanel(t);
  assert.ok(screen.getByText(/Nothing has been done yet/));
  assert.ok(screen.getByText("The required documents are already requested"));
  assert.ok(screen.getByText(/prepared for the new hire's employee account/));
  const stepBoxes = screen.getAllByRole("checkbox").filter((b) => !b.closest("label")?.textContent.includes("Yes, send it"));
  assert.equal(stepBoxes.length, 2, "only the two runnable steps are choosable");
  cleanup();
});

test("a step that e-mails or notifies people needs its own Yes, send it before anything can be confirmed", async (t) => {
  const after = { ...PLAN, state: "completed", steps: PLAN.steps.map((s) => (s.state === "proposed" ? { ...s, state: "done", selected: true } : s)) };
  const calls = await renderPanel(t, { after });
  const go = button(/Confirm and run 2 steps/);
  assert.equal(go.disabled, true);
  assert.ok(screen.getByText(/Tick “Yes, send it” for: Assign onboarding checklists, Send the pre-onboarding portal invite/));
  for (const box of screen.getAllByLabelText(/Yes, send it/)) fireEvent.click(box);
  assert.equal(button(/Confirm and run 2 steps/).disabled, false);
  await act(async () => { fireEvent.click(button(/Confirm and run 2 steps/)); });
  await waitFor(() => calls.run.length === 1);
  assert.deepEqual(calls.confirm, [[["assign_checklists", "send_portal_invite"], ["assign_checklists", "send_portal_invite"]]]);
  await waitFor(() => screen.queryByText(/All chosen steps are done/) !== null);
  assert.ok(screen.getByRole("link", { name: /Open Checklists/ }));
  cleanup();
});

test("unticking an outward step removes it and its send confirmation", async (t) => {
  const calls = await renderPanel(t, { after: { ...PLAN, state: "completed" } });
  fireEvent.click(screen.getByLabelText(/Assign onboarding checklists/));   // do not assign checklists
  fireEvent.click(screen.getByLabelText(/Yes, send it/));          // only the invite's box is left
  await act(async () => { fireEvent.click(button(/Confirm and run 1 step$/)); });
  await waitFor(() => calls.confirm.length === 1);
  assert.deepEqual(calls.confirm[0], [["send_portal_invite"], ["send_portal_invite"]]);
  cleanup();
});

test("a partial run shows what did not complete and offers a retry", async (t) => {
  const plan = { ...PLAN, state: "partial", fingerprint: null, steps: [
    { ...PLAN.steps[0], state: "done", selected: true },
    { ...PLAN.steps[3], state: "refused", selected: true, failure_message: "A pre-onboarding link can only be sent while onboarding is active." },
  ] };
  const calls = await renderPanel(t, { plan, after: { ...plan, state: "completed" } });
  assert.ok(screen.getByText(/only be sent while onboarding is active/));
  assert.equal(screen.queryAllByRole("checkbox").length, 0);
  await act(async () => { fireEvent.click(button(/Retry the steps that did not complete/)); });
  assert.deepEqual(calls.run, [9]);
  cleanup();
});

test("a plan whose record changed says to ask again", async (t) => {
  const err = Object.assign(new Error("x"), { code: "RECORD_CHANGED" });
  await renderPanel(t, { confirmError: err });
  for (const box of screen.getAllByLabelText(/Yes, send it/)) fireEvent.click(box);
  await act(async () => { fireEvent.click(button(/Confirm and run 2 steps/)); });
  await waitFor(() => screen.queryByRole("alert") !== null);
  assert.match(screen.getByRole("alert").textContent, /record changed/);
  cleanup();
});

test("an offboarding plan says the Copilot does not decide or close exits, and lists what HR still handles", async (t) => {
  const plan = { ...PLAN, id: 11, goal_id: "coordinate_offboarding", goal_title: "Coordinate the offboarding",
    subject_label: "Sam Leaving (EX-0001)",
    notes: ["2 clearance tasks have no owner: Laptop return, Badge", "Final settlement is not paid yet"],
    steps: [step("refresh_assets", "Update the asset return list")] };
  await renderPanel(t, { plan });
  assert.ok(screen.getByText(/does not decide exits, and it never closes the case/));
  assert.ok(screen.getByText(/Still for you to handle/));
  assert.ok(screen.getByText("Final settlement is not paid yet"));
  assert.ok(screen.getByText(/2 clearance tasks have no owner/));
  cleanup();
});

test("an onboarding plan without notes shows neither", async (t) => {
  await renderPanel(t);
  assert.equal(screen.queryByText(/Still for you to handle/), null);
  assert.equal(screen.queryByText(/does not decide exits/), null);
  cleanup();
});
