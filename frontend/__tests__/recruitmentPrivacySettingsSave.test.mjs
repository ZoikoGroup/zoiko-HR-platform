/** Recruitment settings are saved although the privacy e-mail and the talent pool link were never filled in (the server sends null). */
import "./support/setup-jsdom.mjs";
import { test, afterEach } from "node:test";
import assert from "node:assert/strict";
import React from "react";
import { render, screen, fireEvent, act, cleanup } from "@testing-library/react";
afterEach(cleanup);

const settle = () => act(() => new Promise((r) => setTimeout(r, 30)));

test("a switch can be saved while the optional details are empty", async (t) => {
  const sent = [];
  const stored = { privacy_contact_email: null, talent_pool_opt_in_url: null, candidate_data_retention_months: null,
    uses_cv_parsing: true, issue_confirmation_on_clearance: false, offer_letters_without_approval: false, can_edit: true };
  t.mock.module("../src/components/HRPage.jsx", { exports: { default: ({ children }) => React.createElement("div", null, children) } });
  t.mock.module("../src/service/recruitmentDocumentsService.js", { exports: {
    getRecruitmentPrivacySettings: async () => stored,
    updateRecruitmentPrivacySettings: async (body) => { sent.push(body); return { ...stored, ...body }; },
  } });
  const { default: Settings } = await import(`../src/modules/zoiko-hr/recruitment/PrivacySettings.jsx?t=${Math.random()}`);
  render(React.createElement(Settings, { embedded: true }));
  await settle();
  fireEvent.click(screen.getByRole("switch", { name: "Offer letters without approval" }));
  fireEvent.click(screen.getByRole("button", { name: "Save settings" }));
  await settle();
  assert.equal(sent.length, 1);
  assert.equal(sent[0].offer_letters_without_approval, true);
  assert.equal(sent[0].privacy_contact_email, null);
  assert.ok(screen.getByText("Settings saved."));
});
