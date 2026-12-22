/**
 * __tests__/aiDrafts.test.mjs
 * ----------------------------
 * D9 AI-assisted drafts page: shows why drafting is off; every draft view carries the label; the requester cannot approve
 * their own draft (no Approve button, a clear message); another HR reviewer approves the exact revision; handoff is shown
 * only when the document workflow can take it, otherwise the reason is given.
 */
import "./support/setup-jsdom.mjs";
import { test } from "node:test";
import assert from "node:assert/strict";
import React from "react";
import { MemoryRouter } from "react-router-dom";
import { render, screen, cleanup, act, fireEvent } from "@testing-library/react";

async function waitForCondition(predicate, { timeout = 3000, interval = 20 } = {}) {
  const start = Date.now();
  for (;;) {
    if (predicate()) return;
    if (Date.now() - start > timeout) throw new Error("condition not met");
    await act(async () => { await new Promise((r) => setTimeout(r, interval)); });
  }
}

const LABEL = "AI-ASSISTED DRAFT — NOT APPROVED FOR ISSUE";
const draft = (over = {}) => ({
  id: 5, type_id: "hr_communication", title: "General HR communication", category: "A", state: "in_review",
  etag: '"d5-v4"', label: LABEL, label_detail: "Review all facts.", requester_id: 1, subject_employee_id: null,
  failure_code: null, created_at: "2026-12-02T10:00:00", revision: { id: 9, seq: 1, author_kind: "model", content_hash: "a".repeat(64) },
  can_review: false, handoff: null, handoff_disabled_reason: null, editable_slots: ["subject_line", "body"],
  content: { facts: {}, slots: { subject_line: "Hi", body: "Hello all" }, citations: {}, sources: [] },
  preview_html: `<article>${LABEL}</article>`, ...over,
});

async function renderPage(t, { caps, drafts = [], one, me = { id: 1 }, url = "/", setup = null }) {
  const calls = { decide: [], handoff: [], get: [], setup: [], settings: [] };
  t.mock.module("../src/service/copilotDraftsService.js", {
    exports: {
      getDraftingCapabilities: async () => caps,
      listDrafts: async () => drafts,
      getDraft: async (id) => { calls.get.push(id); return one; },
      getDraftRevisions: async () => [],
      createDraft: async () => one,
      editDraft: async () => one,
      submitDraft: async () => one,
      decideDraft: async (d, decision, extra) => { calls.decide.push([d.revision.id, decision, extra]); return { ...one, state: "approved_for_handoff" }; },
      cancelDraft: async () => one,
      handoffDraft: async (d) => { calls.handoff.push(d.id); return one; },
      draftErrorText: (e) => (e?.code === "NO_TEMPLATE_FOR_TYPE" ? "There is no document template for this type" : "error"),
      handoffReasonText: (code) => (code === "NO_TEMPLATE_FOR_TYPE" ? "There is no document template for this type" : "error"),
      failureText: () => "failed",
      ONBOARDING_SETUP_TYPES: ["welcome_letter", "onboarding_checklist"],
      ONBOARDING_SETUP_REASONS: ["NO_ACTIVE_VARIANT", "NO_ACTIVE_PACK"],
      getOnboardingSetup: async (country) => { calls.setup.push(["get", country]); return setup; },
      runOnboardingSetup: async (body) => { calls.setup.push(["run", body]); return setup; },
      getReviewSettings: async () => REVIEW_SETTINGS,
      saveReviewSettings: async (types, ids) => { calls.settings.push([types, ids]); return { ...REVIEW_SETTINGS, types }; },
    },
  });
  t.mock.module("../src/context/AuthContext.jsx", { exports: { useAuth: () => ({ user: me }) } });
  const mod = await import(`../src/modules/zoiko-hr/documents/generated/AiDraftsPage.jsx?t=${Date.now()}-${Math.random()}`);
  render(React.createElement(MemoryRouter, { initialEntries: [url] }, React.createElement(mod.default)));
  await waitForCondition(() => screen.queryByText("Loading…") === null);
  return calls;
}

const REVIEW_SETTINGS = {
  candidates: [{ id: 7, name: "Lena Legal" }, { id: 8, name: "Hari HR" }], types: [], reviewers: [],
  available_types: [{ type_id: "experience_letter", title: "Experience / service letter" }, { type_id: "hr_faq", title: "HR FAQ" }],
};

const ON = { enabled: true, reason: null, label: LABEL, types: [{ type_id: "hr_communication", title: "General HR communication", needs_subject: false, editable_slots: ["subject_line", "body"] }] };

test("drafting off for the organization says so and shows no form", async (t) => {
  await renderPage(t, { caps: { enabled: false, reason: "DRAFTING_NOT_ENABLED", label: LABEL, types: [] } });
  assert.ok(screen.getByText(/has not turned on AI-assisted drafting/));
  assert.equal(screen.queryByText("Prepare draft"), null);
  cleanup();
});

test("drafting not released on the server says so, not a generic message", async (t) => {
  await renderPage(t, { caps: { enabled: false, reason: "DRAFTING_NOT_RELEASED", label: LABEL, types: [] } });
  assert.ok(screen.getByText(/not been released on this server/));
  cleanup();
});

test("drafting switched off says so, with where it is switched back on", async (t) => {
  await renderPage(t, { caps: { enabled: false, reason: "DRAFTING_SWITCHED_OFF", label: LABEL, types: [] } });
  assert.ok(screen.getByText(/has been switched off/));
  assert.equal(screen.queryByText("Prepare draft"), null);
  cleanup();
});

test("the requester sees the label and cannot approve their own draft", async (t) => {
  const d = draft();
  await renderPage(t, { caps: ON, drafts: [d], one: d, me: { id: 1 } });
  fireEvent.click(screen.getByText("General HR communication", { selector: "span" }).closest("button"));
  await waitForCondition(() => screen.queryByRole("note") !== null);
  assert.match(screen.getByRole("note").textContent, /AI-ASSISTED DRAFT — NOT APPROVED FOR ISSUE/);
  assert.equal(screen.queryByText("Approve for handoff"), null);
  assert.ok(screen.getByText(/You asked for this draft, so someone else approves it/));
  cleanup();
});

test("another HR reviewer approves the exact revision", async (t) => {
  const d = draft({ can_review: true, requester_id: 1 });
  const calls = await renderPage(t, { caps: ON, drafts: [d], one: d, me: { id: 2 } });
  fireEvent.click(screen.getByText("General HR communication", { selector: "span" }).closest("button"));
  await waitForCondition(() => screen.queryByText("Approve for handoff") !== null);
  await act(async () => { fireEvent.click(screen.getByText("Approve for handoff")); });
  assert.deepEqual(calls.decide, [[9, "approved", undefined]]);
  cleanup();
});

test("handoff is offered only when the document workflow can take it", async (t) => {
  const d = draft({ state: "approved_for_handoff", handoff_disabled_reason: "NO_TEMPLATE_FOR_TYPE" });
  const calls = await renderPage(t, { caps: ON, drafts: [d], one: d, me: { id: 2 } });
  fireEvent.click(screen.getByText("General HR communication", { selector: "span" }).closest("button"));
  await waitForCondition(() => screen.queryByRole("note") !== null);
  assert.equal(screen.queryByText("Hand off to Generated documents"), null);
  assert.ok(screen.getByText(/There is no document template for this type/));
  assert.deepEqual(calls.handoff, []);
  cleanup();
});

test("a missing-facts refusal names the missing record fields", async () => {
  const { draftErrorText } = await import("../src/service/copilotDraftsService.js");
  const text = draftErrorText({ code: "MISSING_FACTS", fields: ["date_of_leaving", "job_title"] });
  assert.match(text, /Missing: last working day .*, job title\./);
  assert.equal(draftErrorText({ code: "MISSING_FACTS" }), "Some required details are missing from the employee record.");
});

test("a jurisdiction refusal says exactly what to fix and where", async () => {
  const { draftErrorText } = await import("../src/service/copilotDraftsService.js");
  const both = draftErrorText({ code: "JURISDICTION_UNRESOLVED", fields: ["entity_country", "work_country"] });
  assert.match(both, /legal entity has no country\. Add it in Organization Admin → Legal Entities \(an organization admin does this\)\./);
  assert.match(both, /work country is not set\. Set it in User Management → open the employee \(View for organization admins, Edit for HR\) → Work location & employer → Edit\. .*Then try again\.$/);
  assert.match(draftErrorText({ code: "JURISDICTION_UNRESOLVED", fields: ["cross_border"] }), /different country from their work country/);
  assert.match(draftErrorText({ code: "JURISDICTION_UNRESOLVED" }), /missing or does not match/);
});

test("an engine reason for a disabled handoff is explained, never 'Something went wrong'", async () => {
  const { handoffReasonText } = await import("../src/service/copilotDraftsService.js");
  assert.match(handoffReasonText("NO_ACTIVE_VARIANT"), /not released for this employee's country/);
  assert.match(handoffReasonText("NO_TEMPLATE_FOR_TYPE"), /no document template for this type/);
  assert.match(handoffReasonText("SOMETHING_NEW"), /\(SOMETHING_NEW\)/);
});

test("a link from the Copilot chat (?draft=5) opens that draft", async (t) => {
  const d = draft();
  const calls = await renderPage(t, { caps: ON, drafts: [d], one: d, me: { id: 1 }, url: "/zoiko-hr/documents/ai-drafts?draft=5" });
  await waitForCondition(() => screen.queryByRole("note") !== null);
  assert.deepEqual(calls.get, [5]);
  cleanup();
});

test("an approved welcome letter blocked by an unreleased template offers the one-step setup to an org admin", async (t) => {
  const d = draft({ type_id: "welcome_letter", title: "Welcome letter", state: "approved_for_handoff", requester_id: 2,
                    subject_employee_id: 7, country: "IN", handoff_disabled_reason: "NO_ACTIVE_VARIANT" });
  const setup = { country: "IN", can_attest: true, attester_name: "Avery Admin", entity: { id: 1, legal_name: "Org Ltd" },
                  attestation_text: "We have reviewed this template for use in IN and accept responsibility for its content.",
                  templates: [{ canonical_id: "HR-ONB-007", title: "Employment commencement confirmation", state: "ready_from_starter" }] };
  const calls = await renderPage(t, { caps: ON, drafts: [d], one: d, me: { id: 1 }, setup });
  fireEvent.click(screen.getByText("Welcome letter", { selector: "span" }).closest("button"));
  await waitForCondition(() => screen.queryByText("Set up onboarding documents for IN") !== null);
  fireEvent.click(screen.getByText("Set up onboarding documents for IN"));
  await waitForCondition(() => screen.queryByText("Release onboarding documents") !== null);
  assert.ok(screen.getByText(/Ready to release/));
  const button = screen.getByText("Release onboarding documents").closest("button");
  assert.equal(button.disabled, true, "needs the attestation and the typed name");
  fireEvent.click(screen.getByRole("checkbox"));
  fireEvent.change(screen.getByRole("textbox", { name: /Type your full name/ }), { target: { value: "Avery Admin" } });
  fireEvent.click(button);
  await waitForCondition(() => calls.setup.some(([k]) => k === "run"));
  assert.deepEqual(calls.setup, [["get", "IN"], ["run", { country: "IN", attestation_accepted: true, signed_name: "Avery Admin" }]]);
  await waitForCondition(() => calls.get.length >= 2);
  cleanup();
});

test("an HR admin is told an organization admin releases the onboarding documents", async (t) => {
  const d = draft({ type_id: "onboarding_checklist", title: "Onboarding checklist", state: "approved_for_handoff", requester_id: 2,
                    country: "GB", handoff_disabled_reason: "NO_ACTIVE_PACK" });
  const setup = { country: "GB", can_attest: false, attester_name: "Harper People", entity: { id: 1, legal_name: "Org Ltd" },
                  attestation_text: "x", templates: [] };
  await renderPage(t, { caps: ON, drafts: [d], one: d, setup });
  fireEvent.click(screen.getByText("Onboarding checklist", { selector: "span" }).closest("button"));
  await waitForCondition(() => screen.queryByText("Set up onboarding documents for GB") !== null);
  fireEvent.click(screen.getByText("Set up onboarding documents for GB"));
  await waitForCondition(() => screen.queryByText(/An organization admin can release these/) !== null);
  assert.equal(screen.queryByText("Release onboarding documents"), null);
  cleanup();
});

test("the list is filtered by tab and found by person or document; the person's name is shown", async () => {
  const { filterDrafts, FILTERS } = await import("../src/modules/zoiko-hr/documents/generated/AiDraftsPage.jsx");
  const list = [
    draft({ id: 1, state: "in_review", can_review: true, subject_name: "Swamy Ayyappa", title: "Joining / welcome letter" }),
    draft({ id: 2, state: "draft", subject_name: "Kiran Rao", title: "Onboarding checklist" }),
    draft({ id: 3, state: "approved_for_handoff", subject_name: "Laxman", title: "Joining / welcome letter" }),
    draft({ id: 4, state: "rejected", subject_name: "Van Ros", title: "Experience letter" }),
    draft({ id: 5, state: "approved_for_handoff", handoff: { document_id: 8 }, subject_name: "Old", title: "Welcome" }),
  ];
  const ids = (key, q) => filterDrafts(list, key, q).map((d) => d.id);
  assert.deepEqual(FILTERS.map((f) => f.key), ["open", "review", "approved", "closed", "all"]);
  assert.deepEqual(ids("open"), [1, 2, 3]);                     // handed off and rejected are not open
  assert.deepEqual(ids("review"), [1]);
  assert.deepEqual(ids("closed"), [4, 5]);
  assert.deepEqual(ids("all", "swamy"), [1]);
  assert.deepEqual(ids("all", "welcome"), [1, 3, 5]);
});

test("each draft in the list shows who it is for, and the next step is spelled out", async (t) => {
  const { nextStep } = await import("../src/modules/zoiko-hr/documents/generated/AiDraftsPage.jsx");
  const d = draft({ subject_name: "Swamy Ayyappa", can_review: true });
  await renderPage(t, { caps: ON, drafts: [d], one: d, me: { id: 2 } });
  await waitForCondition(() => screen.queryByText("Swamy Ayyappa") !== null);
  assert.match(nextStep(d, false), /Waiting for your review/);
  assert.match(nextStep({ ...d, state: "draft" }, true), /submit it for review/);
  cleanup();
});


test("the next step says when a draft waits for a Legal reviewer or a second approver", async () => {
  const { nextStep } = await import("../src/modules/zoiko-hr/documents/generated/AiDraftsPage.jsx");
  const waiting = (needs, can_review) => nextStep({ state: "in_review", can_review, review: { required: true, needs } }, false);
  assert.match(waiting("legal", false), /Waiting for a Legal reviewer/);
  assert.match(waiting("legal", true), /Waiting for your Legal review/);
  assert.match(waiting("second", false), /Legal has approved\. Waiting for a second reviewer/);
  assert.match(waiting("second", true), /your review as the second approver/);
  assert.match(nextStep({ state: "in_review", can_review: true, review: { required: false, needs: null } }, false), /Waiting for your review/);
});

test("an organization admin sets which types need Legal review and who the Legal reviewers are", async (t) => {
  const calls = await renderPage(t, { caps: ON, drafts: [], me: { id: 3, role: "admin" } });
  fireEvent.click(screen.getByText("Review settings"));
  await waitForCondition(() => screen.queryByText("Save review settings") !== null);
  fireEvent.click(screen.getByLabelText("Experience / service letter"));
  assert.ok(screen.getByText(/Name at least one Legal reviewer/));         // a type without a reviewer is flagged
  fireEvent.click(screen.getByLabelText("Lena Legal"));
  assert.equal(screen.queryByText(/Name at least one Legal reviewer/), null);
  await act(async () => { fireEvent.click(screen.getByText("Save review settings")); });
  assert.deepEqual(calls.settings, [[["experience_letter"], [7]]]);
  cleanup();
});

test("HR admins and others do not see the review settings", async (t) => {
  await renderPage(t, { caps: ON, drafts: [], me: { id: 4, role: "hr_admin" } });
  assert.equal(screen.queryByText("Review settings"), null);
  cleanup();
});

test("the Legal review refusals are explained in plain words", async () => {
  const { draftErrorText } = await import("../src/service/copilotDraftsService.js");
  assert.match(draftErrorText({ code: "LEGAL_REVIEW_REQUIRED" }), /Legal reviewer's approval/);
  assert.match(draftErrorText({ code: "ALREADY_APPROVED" }), /second, different person/);
});
