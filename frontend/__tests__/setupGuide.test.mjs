/** New organisations see a setup guide: which settings to change for offer letters and onboarding documents (2026-12-01). */
import "./support/setup-jsdom.mjs";
import { test, afterEach } from "node:test";
import assert from "node:assert/strict";
import React from "react";
import { MemoryRouter } from "react-router-dom";
import { render, screen, cleanup, act, fireEvent } from "@testing-library/react";

afterEach(() => { cleanup(); localStorage.clear(); });
const settle = () => act(async () => { for (let i = 0; i < 5; i++) await new Promise((r) => setTimeout(r, 15)); });
const state = { profile: false, offer: false, docs: false };
const mocked = new WeakSet();

async function show(t, { role = "admin", ...over } = {}) {
  Object.assign(state, { profile: false, offer: false, docs: false }, over);
  localStorage.setItem("zoiko_user", JSON.stringify({ role, organizationId: 7 }));
  if (!mocked.has(t)) {
    mocked.add(t);
    t.mock.module("../src/service/hrService.js", { exports: { getCompanyProfile: async () => ({ completeness: { complete: state.profile } }) } });
    t.mock.module("../src/service/offerLetterTemplateService.js", { exports: { getOfferLetterTemplate: async () => ({ active: state.offer ? { name: "Ours" } : null }) } });
    t.mock.module("../src/service/docsSetupService.js", { exports: { getDocsSetupStatus: async () => ({ enabled: true, last_session: state.docs ? { status: "applied", applied_at: "2026-12-01" } : null }) } });
  }
  const { default: SetupGuide } = await import(`../src/components/SetupGuide.jsx?t=${Math.random()}`);
  render(React.createElement(MemoryRouter, null, React.createElement(SetupGuide)));
  await settle();
}

test("a new organisation sees every step with where to go and what to do", async (t) => {
  await show(t);
  assert.ok(screen.getByRole("heading", { name: "Set up your offer letters and onboarding documents" }));
  assert.ok(screen.getByText("0 of 3 done"));
  assert.ok(screen.getByText("Zoiko HR › Recruitment › Settings › Set up your offer letter"));
  assert.equal(screen.getByRole("link", { name: /Set up offer letter/ }).getAttribute("href"), "/zoiko-hr/recruitment/settings");
  assert.equal(screen.getByRole("link", { name: /Start documents setup/ }).getAttribute("href"), "/zoiko-hr/onboarding/settings/docs-setup");
  assert.equal(screen.getAllByText("To do").length, 3);
});

test("finished steps are ticked off, and the guide goes away when all are done", async (t) => {
  await show(t, { profile: true, offer: true });
  assert.ok(screen.getByText("2 of 3 done"));
  assert.equal(screen.getAllByText("Done").length, 2);
  cleanup();
  await show(t, { profile: true, offer: true, docs: true });
  assert.equal(screen.queryByRole("heading", { name: /Set up your offer letters/ }), null);
});

test("Hide folds it into a one-line reminder that is remembered", async (t) => {
  await show(t);
  fireEvent.click(screen.getByRole("button", { name: /Hide/ }));
  assert.match(screen.getByRole("note").textContent, /0 of 3 steps done/);
  assert.equal(localStorage.getItem("zhr.setupGuide.hidden.7"), "1");
  fireEvent.click(screen.getByRole("button", { name: /Show setup guide/ }));
  assert.ok(screen.getByRole("heading", { name: /Set up your offer letters/ }));
});

test("only organisation admins and HR admins see it", async (t) => {
  await show(t, { role: "employee" });
  assert.equal(screen.queryByRole("heading", { name: /Set up your offer letters/ }), null);
  cleanup();
  await show(t, { role: "hr_admin" });
  assert.ok(screen.getByRole("heading", { name: /Set up your offer letters/ }));
});
