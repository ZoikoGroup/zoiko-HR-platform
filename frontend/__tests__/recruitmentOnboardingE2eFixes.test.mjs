/** Manual recruitment → onboarding run (2026-12-12): HR sees the privacy settings read-only (only the organization admin
 * may change them), and a portal date of birth must be a real, past, working-age date. */
import "./support/setup-jsdom.mjs";
import { test, afterEach } from "node:test";
import assert from "node:assert/strict";
import React from "react";
import { render, screen, cleanup, act } from "@testing-library/react";

afterEach(() => cleanup());
const settle = () => act(async () => { await new Promise((r) => setTimeout(r, 60)); });

test("HR sees the recruitment privacy settings read-only, without a Save button", async (t) => {
  t.mock.module("../src/service/recruitmentDocumentsService.js", { exports: {
    getRecruitmentPrivacySettings: async () => ({ privacy_contact_email: "privacy@example.com",
      candidate_data_retention_months: 24, uses_cv_parsing: true, can_edit: false }),
    updateRecruitmentPrivacySettings: async () => { throw new Error("must not save"); },
  } });
  const { default: PrivacySettings } = await import(`../src/modules/zoiko-hr/recruitment/PrivacySettings.jsx?t=${Math.random()}`);
  render(React.createElement(PrivacySettings));
  await settle();
  assert.ok(screen.getByTestId("privacy-read-only").textContent.includes("organization admin"));
  assert.equal(screen.getByLabelText("Privacy contact email").matches(":disabled"), true);
  assert.equal(screen.queryByRole("button", { name: "Save settings" }), null);
});

test("the organization admin can still edit and save", async (t) => {
  t.mock.module("../src/service/recruitmentDocumentsService.js", { exports: {
    getRecruitmentPrivacySettings: async () => ({ privacy_contact_email: "privacy@example.com", can_edit: true }),
    updateRecruitmentPrivacySettings: async (b) => b,
  } });
  const { default: PrivacySettings } = await import(`../src/modules/zoiko-hr/recruitment/PrivacySettings.jsx?t=${Math.random()}`);
  render(React.createElement(PrivacySettings));
  await settle();
  assert.equal(screen.queryByTestId("privacy-read-only"), null);
  assert.equal(screen.getByLabelText("Privacy contact email").matches(":disabled"), false);
  assert.ok(screen.getByRole("button", { name: "Save settings" }));
});

test("a date of birth in the future, today, too young or too old is refused; a real one passes", async () => {
  const { birthDateProblem } = await import(`../src/modules/zoiko-hr/onboarding/PortalStructuredForms.jsx?t=${Math.random()}`);
  const iso = (d) => d.toISOString().slice(0, 10);
  const now = new Date();
  assert.match(birthDateProblem("2030-01-01"), /future/);
  assert.match(birthDateProblem(iso(new Date(now.getTime() + 86400000))), /future/);
  assert.match(birthDateProblem(`${now.getFullYear() - 5}-01-01`), /at least 14/);
  assert.match(birthDateProblem("1900-01-01"), /100 years/);
  assert.match(birthDateProblem("18/04/1996"), /valid date/);
  assert.equal(birthDateProblem("1996-04-18"), "");
  assert.equal(birthDateProblem(""), "");
});
