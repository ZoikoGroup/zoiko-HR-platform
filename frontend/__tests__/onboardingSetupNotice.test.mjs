/** "Set up the onboarding documents for your candidates": the notice in Recruitment and the dashboard card's button to
 * Onboarding Settings. */
import "./support/setup-jsdom.mjs";
import { test, afterEach } from "node:test";
import assert from "node:assert/strict";
import React from "react";
import { render, screen, cleanup, act, fireEvent } from "@testing-library/react";

afterEach(() => { cleanup(); try { sessionStorage.clear(); } catch { /* none */ } });
const settle = () => act(async () => { await new Promise((r) => setTimeout(r, 60)); });

const routerMock = (t) => t.mock.module("react-router-dom", { exports: {
  Link: ({ children, to, ...p }) => React.createElement("a", { href: to, ...p }, children),
  NavLink: ({ children }) => React.createElement("a", null, children),
  useNavigate: () => () => {},
  useLocation: () => ({ pathname: "/", hash: "" }),
} });

const NOT_READY = {
  enabled: true, ready: false, percent: 33, done: 1, required: 3,
  steps: [
    { key: "profile", title: "Company profile", detail: "13 details missing", required: true, done: false, path: "/zoiko-hr/onboarding/settings#company-profile" },
    { key: "values", title: "Values & clause wording", detail: "5 of 6", required: true, done: false, path: "/zoiko-hr/onboarding/settings#company-profile-clauses" },
    { key: "docs", title: "Documents in the package", detail: "6 on", required: true, done: true, path: "/zoiko-hr/onboarding/settings#package" },
  ],
};
const READY = { ...NOT_READY, ready: true, percent: 100, done: 3, steps: NOT_READY.steps.map((s) => ({ ...s, done: true })) };

const serviceMock = (t, result) => t.mock.module("../src/service/onboardingSetupService.js", { exports: {
  getSetupStatus: async () => { if (result instanceof Error) throw result; return result; },
} });

test("the missing steps are summed up in a few words", async () => {
  const { missingSummary } = await import("../src/modules/zoiko-hr/onboarding/OnboardingSetupNotice.jsx");
  assert.equal(missingSummary(NOT_READY), "Company profile and Values & clause wording");
  assert.equal(missingSummary(READY), "");
  const many = { steps: ["A", "B", "C", "D"].map((t) => ({ title: t, required: true, done: false })) };
  assert.equal(missingSummary(many), "A, B and 2 more");
});

test("Recruitment tells HR to set up the onboarding documents and links to Onboarding Settings", async (t) => {
  routerMock(t); serviceMock(t, NOT_READY);
  const { default: Notice } = await import(`../src/modules/zoiko-hr/onboarding/OnboardingSetupNotice.jsx?t=${Math.random()}`);
  render(React.createElement(Notice));
  await settle();
  assert.ok(screen.getByText("Set up the onboarding documents for your candidates"));
  assert.ok(screen.getByText(/33% done: still to do, Company profile and Values & clause wording/));
  assert.equal(screen.getByRole("link", { name: /Go to Onboarding Settings/ }).getAttribute("href"), "/zoiko-hr/onboarding/settings");
  fireEvent.click(screen.getByRole("button", { name: /Hide this notice/ }));
  assert.equal(screen.queryByText("Set up the onboarding documents for your candidates"), null, "it can be hidden for the session");
});

test("the notice stays away when the setup is done or the user cannot open the settings", async (t) => {
  routerMock(t); serviceMock(t, READY);
  const { default: Notice } = await import(`../src/modules/zoiko-hr/onboarding/OnboardingSetupNotice.jsx?t=${Math.random()}`);
  render(React.createElement(Notice));
  await settle();
  assert.equal(screen.queryByText(/Set up the onboarding documents/), null);
});

test("a user the setup check refuses sees no notice", async (t) => {
  routerMock(t); serviceMock(t, new Error("403"));
  const { default: Notice } = await import(`../src/modules/zoiko-hr/onboarding/OnboardingSetupNotice.jsx?t=${Math.random()}`);
  render(React.createElement(Notice));
  await settle();
  assert.equal(screen.queryByText(/Set up the onboarding documents/), null);
});

test("the dashboard card explains the setup and has a button to Onboarding Settings", async (t) => {
  routerMock(t); serviceMock(t, NOT_READY);
  const { default: Card } = await import(`../src/modules/zoiko-hr/onboarding/SetupStatusCard.jsx?t=${Math.random()}`);
  render(React.createElement(Card, { compact: true }));
  await settle();
  assert.ok(screen.getByText(/Set up the onboarding documents for your candidates: the documents each new hire receives/));
  assert.equal(screen.getByRole("link", { name: /Go to Onboarding Settings/ }).getAttribute("href"), "/zoiko-hr/onboarding/settings");
});
