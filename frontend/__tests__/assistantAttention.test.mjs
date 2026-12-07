/**
 * __tests__/assistantAttention.test.mjs
 * --------------------------------------
 * The attention card on the chat: shows what is waiting before the person asks, offers the one-click "what next" question,
 * and shows nothing at all when nothing is waiting or the check fails (the chat must never look broken because of it).
 */
import "./support/setup-jsdom.mjs";
import { test, mock } from "node:test";
import assert from "node:assert/strict";
import React from "react";
import { render, screen, cleanup, act, fireEvent } from "@testing-library/react";

const server = { answer: null, calls: [] };
mock.module("../src/service/assistantService.js", { exports: {
  getAttention: async (route) => { server.calls.push(route); if (server.answer instanceof Error) throw server.answer; return server.answer; },
} });
const { default: AttentionCard } = await import("../src/modules/shared-layers/assistant/AttentionCard.jsx");

const settle = () => act(async () => { await new Promise((r) => setTimeout(r, 30)); });

test("lists what is waiting and asks the what-next question on one click", async () => {
  server.answer = { total: 5, sections: [
    { key: "records", title: "Employee records: 4 incomplete", count: 4, overdue: false },
    { key: "acks", title: "Acknowledgements: 1 overdue", count: 1, overdue: true }] };
  const asked = [];
  render(React.createElement(AttentionCard, { delayMs: 0, onAsk: (q) => asked.push(q), pageRoute: "/zoiko-hr/onboarding" }));
  await settle();
  assert.ok(screen.getByText("5 things need your attention"));
  assert.ok(screen.getByText("Employee records: 4 incomplete"));
  assert.ok(screen.getByText("overdue"));
  assert.deepEqual(server.calls.at(-1), "/zoiko-hr/onboarding", "the open page is sent so the order follows it");
  fireEvent.click(screen.getByText("Show me what to do next"));
  assert.deepEqual(asked, ["What needs to be done next?"]);
  cleanup();
});

test("shows nothing when nothing is waiting", async () => {
  server.answer = { total: 0, sections: [] };
  const { container } = render(React.createElement(AttentionCard, { delayMs: 0, onAsk: () => {} }));
  await settle();
  assert.equal(container.textContent, "");
  cleanup();
});

test("shows nothing, and no error, when the check fails", async () => {
  server.answer = new Error("boom");
  const { container } = render(React.createElement(AttentionCard, { delayMs: 0, onAsk: () => {} }));
  await settle();
  assert.equal(container.textContent, "");
  cleanup();
});
