/**
 * __tests__/assistantSecondApproval.test.mjs
 * ------------------------------------------
 * The card that asks a second person to approve a department / reporting-manager change someone else asked Mira to make:
 * approve and decline call the server and remove the row; nothing is shown when nothing waits or the check fails.
 */
import "./support/setup-jsdom.mjs";
import { test, mock } from "node:test";
import assert from "node:assert/strict";
import React from "react";
import { render, screen, cleanup, act, fireEvent } from "@testing-library/react";

const server = { pending: [], decided: [], fail: false };
mock.module("../src/service/assistantService.js", { exports: {
  getPendingApprovals: async () => { if (server.fail) throw new Error("x"); return server.pending; },
  decideSecondApproval: async (id, approve) => { server.decided.push([id, approve]); return {}; },
} });
const { default: SecondApprovalCard } = await import("../src/modules/shared-layers/assistant/SecondApprovalCard.jsx");
const settle = () => act(async () => { await new Promise((r) => setTimeout(r, 30)); });

test("shows who asked and what, and approve removes the row", async () => {
  server.pending = [{ id: 7, requested_by: "Hana User", plan: ["Change Jane Doe's department from Sales to Engineering"], title: "t" }];
  render(React.createElement(SecondApprovalCard, { delayMs: 0 }));
  await settle();
  assert.ok(screen.getByText("1 change waiting for your approval"));
  assert.ok(screen.getByText("Hana User"));
  await act(async () => { fireEvent.click(screen.getByText("Approve")); });
  await settle();
  assert.deepEqual(server.decided, [[7, true]]);
  assert.equal(screen.queryByText("Approve"), null);
  cleanup();
});

test("decline is sent as a decline", async () => {
  server.decided = [];
  server.pending = [{ id: 8, requested_by: "", plan: [], title: "Change employee record" }];
  render(React.createElement(SecondApprovalCard, { delayMs: 0 }));
  await settle();
  await act(async () => { fireEvent.click(screen.getByText("Decline")); });
  assert.deepEqual(server.decided, [[8, false]]);
  cleanup();
});

test("shows nothing when nothing waits or the check fails", async () => {
  server.pending = [];
  let r = render(React.createElement(SecondApprovalCard, { delayMs: 0 }));
  await settle();
  assert.equal(r.container.innerHTML, "");
  cleanup();
  server.fail = true;
  r = render(React.createElement(SecondApprovalCard, { delayMs: 0 }));
  await settle();
  assert.equal(r.container.innerHTML, "");
  cleanup();
});

test("asks the server only after the delay, so the conversation loads first", async () => {
  let asked = 0;
  server.fail = false;
  server.pending = [];
  const orig = server.pending;
  Object.defineProperty(server, "pending", { configurable: true, get() { asked += 1; return orig; }, set() {} });
  render(React.createElement(SecondApprovalCard, { delayMs: 200 }));
  await act(async () => { await new Promise((r) => setTimeout(r, 60)); });
  assert.equal(asked, 0, "nothing requested yet");
  await act(async () => { await new Promise((r) => setTimeout(r, 250)); });
  assert.equal(asked, 1, "requested once after the delay");
  cleanup();
});
