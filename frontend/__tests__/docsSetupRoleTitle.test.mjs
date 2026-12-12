/** HR Admin BUG-18: a role read from the documents without a title is asked for on the Apply page (red, focused), and the
 * typed title is sent with Apply — no "title: Required" or "step 3" message. */
import "./support/setup-jsdom.mjs";
import { test, afterEach } from "node:test";
import assert from "node:assert/strict";
import React from "react";
import { render, screen, cleanup, act, fireEvent } from "@testing-library/react";

afterEach(() => cleanup());
const settle = () => act(async () => { await new Promise((r) => setTimeout(r, 40)); });

async function renderApply(t, { summary, applyImpl }) {
  const calls = [];
  t.mock.module("react-router-dom", { exports: { Link: ({ children, to }) => React.createElement("a", { href: to }, children) } });
  t.mock.module("../src/service/docsSetupService.js", { exports: {
    getDocsSetupSummary: async () => summary, setDocsSetupOptions: async () => summary, undoDocsSetup: async () => ({}),
    applyDocsSetup: async (...args) => { calls.push(args); return applyImpl(calls.length, ...args); },
    approveReleaseDocsSetup: async () => ({}),
  } });
  t.mock.module("../src/modules/zoiko-hr/onboarding/MissingDetailsCard.jsx", { exports: { default: () => null } });
  const { default: ApplyStep } = await import(`../src/modules/zoiko-hr/onboarding/docs-setup/ApplyStep.jsx?t=${Math.random()}`);
  const sessions = [];
  render(React.createElement(ApplyStep, { session: { id: 9, status: "review", files: [] }, onSession: (s) => sessions.push(s) }));
  await settle();
  return { calls, sessions };
}

const role = { slug: "role", name: "the role from Job Description.docx", fields: ["About the role"], files: ["Job Description.docx"] };

test("the role's Title field is on the Apply page; Apply asks for it first, then sends it", async (t) => {
  const { calls, sessions } = await renderApply(t, {
    summary: { settings: 2, changes: [], templates: [], unresolved_conflicts: [], roles_needing_title: [role] },
    applyImpl: () => ({ id: 9, status: "applied" }),
  });
  const input = screen.getByLabelText(/Title of the role from Job Description\.docx/);
  fireEvent.click(screen.getByRole("button", { name: /Apply these changes/ }));
  await settle();
  assert.equal(calls.length, 0, "nothing is sent without the title");
  assert.equal(input.getAttribute("aria-invalid"), "true");
  assert.ok(screen.getByText("Type the job title."));
  fireEvent.change(input, { target: { value: " Software Tester " } });
  fireEvent.click(screen.getByRole("button", { name: /Apply these changes/ }));
  await settle();
  assert.deepEqual(calls[0][2], { role: "Software Tester" });
  assert.equal(sessions[0].status, "applied");
  assert.doesNotMatch(document.body.textContent, /title: Required|step 3/);
});

test("a server answer that a role still needs a title shows the field instead of a dead end", async (t) => {
  const { calls } = await renderApply(t, {
    summary: { settings: 2, changes: [], templates: [], unresolved_conflicts: [], roles_needing_title: [] },
    applyImpl: (n) => {
      if (n === 1) {
        const e = new Error("Nothing was changed yet: the role from Job Description.docx needs a title. Type it below and apply again.");
        e.detail = { code: "ROLE_TITLE_REQUIRED", message: e.message, roles: [role] };
        throw e;
      }
      return { id: 9, status: "applied" };
    },
  });
  fireEvent.click(screen.getByRole("button", { name: /Apply these changes/ }));
  await settle();
  assert.ok(screen.getByTestId("role-titles"));
  assert.match(document.body.textContent, /needs a title\. Type it below and apply again\./);
  fireEvent.change(screen.getByLabelText(/Title of the role/), { target: { value: "QA Engineer" } });
  fireEvent.click(screen.getByRole("button", { name: /Apply these changes/ }));
  await settle();
  assert.deepEqual(calls[1][2], { role: "QA Engineer" });
});
