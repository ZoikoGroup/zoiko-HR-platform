/**
 * __tests__/assistantRouteActions.test.mjs
 * -----------------------------------------
 * After the Copilot prepares a draft, the answer carries an "Open in AI Drafts" button. Only in-app paths the server set
 * are followed; anything else (an external URL, a script) is never turned into a link.
 */
import "./support/setup-jsdom.mjs";
import { test } from "node:test";
import assert from "node:assert/strict";
import React from "react";
import { MemoryRouter } from "react-router-dom";
import { render, screen, cleanup } from "@testing-library/react";

const { RouteActions } = await import("../src/modules/shared-layers/assistant/MessageBubble.jsx");
const show = (actions) => render(React.createElement(MemoryRouter, null, React.createElement(RouteActions, { actions })));

test("an Open in AI Drafts action links to the draft inside the app", () => {
  show([{ type: "open_draft", label: "Open in AI Drafts", route: "/zoiko-hr/documents/ai-drafts?draft=12" }]);
  assert.equal(screen.getByText("Open in AI Drafts").closest("a").getAttribute("href"), "/zoiko-hr/documents/ai-drafts?draft=12");
  cleanup();
});

test("actions without a safe in-app route are not shown", () => {
  show([{ type: "x", label: "Evil", route: "https://evil.example.com" }, { type: "y", label: "Js", route: "javascript:alert(1)" },
        { type: "review_workflow", label: "Review leave request", workflow_id: 3 }]);
  assert.equal(screen.queryByRole("link"), null);
  cleanup();
});

test("an answer read from HR records offers its page: Open Leave Requests goes to that screen", () => {
  show([{ type: "open_screen", label: "Open Leave Requests", route: "/zoiko-hr/leave/requests" }]);
  const link = screen.getByText("Open Leave Requests").closest("a");
  assert.equal(link.getAttribute("href"), "/zoiko-hr/leave/requests");
  assert.ok(link.querySelector("svg"), "has its icon");
  cleanup();
});

const { AskActions } = await import("../src/modules/shared-layers/assistant/MessageBubble.jsx");
const { fireEvent } = await import("@testing-library/react");

test("an ask button under What needs to be done next? asks its fixed question in the chat", () => {
  const asked = [];
  render(React.createElement(AskActions, { onAsk: (q) => asked.push(q), actions: [
    { type: "ask", label: "Send reminders", question: "Send reminders for overdue tasks" },
    { type: "open_screen", label: "Open Leave Requests", route: "/zoiko-hr/leave/requests" },
    { type: "ask", label: "No question" },
  ] }));
  assert.equal(screen.getAllByRole("button").length, 1);
  fireEvent.click(screen.getByRole("button", { name: /Send reminders/ }));
  assert.deepEqual(asked, ["Send reminders for overdue tasks"]);
  cleanup();
});

test("no ask buttons without somewhere to send the question", () => {
  render(React.createElement(AskActions, { actions: [{ type: "ask", label: "Send reminders", question: "Send reminders" }] }));
  assert.equal(screen.queryByRole("button"), null);
  cleanup();
});
