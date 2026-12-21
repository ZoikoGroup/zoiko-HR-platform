/** Onboarding Settings is a real form backed by the API, and the Joining Report says what its average is based on. */
import "./support/setup-jsdom.mjs";
import { test, afterEach } from "node:test";
import assert from "node:assert/strict";
import React from "react";
import { render, screen, cleanup, act, fireEvent } from "@testing-library/react";

afterEach(() => cleanup());
const settle = () => act(async () => { await new Promise((r) => setTimeout(r, 60)); });

const SETTINGS = {
  auto_template_ids: [2], required_document_categories: ["id_proof"], auto_send_portal_invite: true,
  portal_link_days: 30, reminder_days: 3, require_checklists_complete: true, require_documents_approved: false, welcome_message: "Hi",
  welcome_signature: "Your People & Culture Team",
};

function mockShell(t) {
  t.mock.module("react-router-dom", { exports: { NavLink: ({ children }) => React.createElement("a", null, typeof children === "function" ? children({ isActive: false }) : children),
    Link: ({ children }) => React.createElement("a", null, children), useNavigate: () => () => {} } });
  t.mock.module("../src/components/HRPage.jsx", { exports: { default: ({ children }) => React.createElement("div", null, children) } });
  t.mock.module("../src/service/docsSetupService.js", { exports: {
    getDocsSetupStatus: async () => ({ enabled: false }),
    getRequestCategories: async () => ({ categories: [
      { id: 1, key: "id_proof", label: "ID proof", active: true, accepted_types: ["pdf"], max_size_mb: 10, sort_order: 10 },
      { id: 2, key: "education_certificates", label: "Education certificates", active: true, accepted_types: ["pdf"], max_size_mb: 10, sort_order: 20 },
      { id: 3, key: "experience_letters", label: "Experience letters", active: true, accepted_types: ["pdf"], max_size_mb: 10, sort_order: 30 },
      { id: 4, key: "bank_details", label: "Bank details", active: true, accepted_types: ["pdf"], max_size_mb: 10, sort_order: 40 },
      { id: 5, key: "other", label: "Other", active: true, accepted_types: ["pdf"], max_size_mb: 10, sort_order: 50 }],
      file_types: ["pdf"], max_size_mb: 20 }),
    addRequestCategory: async () => ({ categories: [] }), updateRequestCategory: async () => ({ categories: [] }),
    deleteRequestCategory: async () => ({ categories: [] }),
    reorderRequestCategories: async () => ({ categories: [] }),
    getPackageDocuments: async () => ({ documents: [], modes: [], signer_parties: [], engagement_profiles: [], addable_templates: [] }),
    savePackageDocuments: async () => ({}), addPackageDocument: async () => ({}), removePackageDocument: async () => ({}),
    customisePackageDocument: async () => ({}), createOrgTemplate: async () => ({}), decidePendingClause: async () => ({}),
    getPortalFormSettings: async () => ({ canonical_id: "HR-ONB-001", version: 0, fields: [], added_fields: [], field_order: [],
      types: ["text"], rules: [], classifications: ["PERSONAL_BASIC"], max_custom_fields: 20 }),
    savePortalFormSettings: async () => ({}),
  } });
}

async function loadSettings(t, over = {}) {
  const calls = { save: [], reset: [] };
  let fails = over.failTimes || 0;
  mockShell(t);
  t.mock.module("../src/service/hrService.js", { exports: {
    previewWelcomeMessage: async () => ({ subject: "Offer accepted", email_html: "<p>preview</p>", blocks: [], signature: "" }),
    sendTestWelcomeMessage: async () => ({ sent: true, to: "hr@acme.test" }),
    getOnboardingSettings: async () => { if (fails > 0) { fails -= 1; throw new Error("Network down"); } return SETTINGS; },
    getOnboardingChecklistTemplates: async () => [{ id: 1, name: "IT Setup", category: "it" }, { id: 2, name: "HR Basics", category: "hr" }],
    saveOnboardingSettings: async (p) => { calls.save.push(p); if (over.saveError) throw over.saveError; return p; },
    resetOnboardingSettings: async () => { calls.reset.push(true); return { reset: true }; },
    getOfferPackageSettings: async () => ({ settings: { brand_primary: "#0B3D91", brand_accent: "#00A3E0", paper: "A4", spelling: "UK",
      date_format: "DMY", response_days: 7 }, clauses: [], documents: [], mode_labels: {} }),
    saveOfferPackageSettings: async (p) => ({ settings: p, clauses: [], documents: [], mode_labels: {} }),
    getOfferPackageTemplateSet: async () => ({ blob: new Blob(["%PDF"]), filename: "set.pdf" }),
    getOfferPackageLogo: async () => ({ blob: new Blob(["png"], { type: "image/png" }), filename: "logo.png" }),
    uploadOfferPackageLogo: async () => ({ settings: { has_logo: true }, clauses: [], documents: [], mode_labels: {} }),
    deleteOfferPackageLogo: async () => ({ settings: { has_logo: false }, clauses: [], documents: [], mode_labels: {} }),
    getOfferPackageSignature: async () => ({ blob: new Blob(["png"], { type: "image/png" }), filename: "signature.png" }),
    uploadOfferPackageSignature: async () => ({ settings: { has_signature: true }, clauses: [], documents: [], mode_labels: {} }),
    deleteOfferPackageSignature: async () => ({ settings: { has_signature: false }, clauses: [], documents: [], mode_labels: {} }),
    getCompanyProfile: async () => ({ profile: { legal_name: "" }, completeness: { percent: 0, missing: [], complete: false }, fields: [] }),
    saveCompanyProfile: async (p) => ({ profile: p, completeness: { percent: 100, missing: [], complete: true }, fields: [] }),
    prefillCompanyProfile: async () => ({ proposal: {}, saved: false }),
    saveCompanySectors: async () => ({}), addEngagementCategories: async () => ({}), addSuggestedRoles: async () => ({}),
    getOnboardingProfiles: async () => ({ engagement_profiles: [], role_profiles: [] }),
    saveEngagementProfile: async () => ({ engagement_profiles: [], role_profiles: [] }),
    deleteEngagementProfile: async () => ({ engagement_profiles: [], role_profiles: [] }),
    saveRoleProfile: async () => ({ engagement_profiles: [], role_profiles: [] }),
    deleteRoleProfile: async () => ({ engagement_profiles: [], role_profiles: [] }),
  } });
  const { default: Page } = await import(`../src/modules/zoiko-hr/onboarding/settings.jsx?t=${Math.random()}`);
  render(React.createElement(Page));
  await settle();
  return calls;
}

test("settings load from the server and save exactly what the form shows", async (t) => {
  const calls = await loadSettings(t);
  assert.doesNotMatch(document.body.textContent, /Security Awareness|Company Overview|Facilities & Security/);
  assert.equal(screen.getByLabelText(/HR Basics/).checked, true);
  fireEvent.click(screen.getByLabelText(/IT Setup/));
  fireEvent.click(screen.getByLabelText("Bank details"));
  fireEvent.change(document.getElementById("os-reminder-days"), { target: { value: "0" } });
  assert.match(document.body.textContent, /0 means no reminders/);
  fireEvent.click(screen.getAllByRole("button", { name: "Save changes" })[0]);
  await settle();
  assert.deepEqual(calls.save[0], { ...SETTINGS, auto_template_ids: [2, 1], required_document_categories: ["id_proof", "bank_details"], reminder_days: 0 });
  assert.match(screen.getByRole("status").textContent, /saved/);
});

test("out-of-range values are refused before saving, and server refusals show under the field", async (t) => {
  const err = Object.assign(new Error("Link valid for must be 180 or less"), { validation: [{ loc: ["body", "portal_link_days"], msg: "Input should be less than or equal to 180" }] });
  const calls = await loadSettings(t, { saveError: err });
  fireEvent.change(document.getElementById("os-link-days"), { target: { value: "0" } });
  fireEvent.click(screen.getAllByRole("button", { name: "Save changes" })[0]);
  await settle();
  assert.equal(calls.save.length, 0);
  assert.match(document.body.textContent, /1 to 180/);
  fireEvent.change(document.getElementById("os-link-days"), { target: { value: "90" } });
  fireEvent.click(screen.getAllByRole("button", { name: "Save changes" })[0]);
  await settle();
  assert.equal(calls.save.length, 1);
  assert.ok(screen.getAllByRole("alert").some((a) => /180 or less/.test(a.textContent)));
});

test("a failed settings load shows Retry, and Retry loads the form", async (t) => {
  await loadSettings(t, { failTimes: 1 });
  assert.match(screen.getByRole("alert").textContent, /Network down/);
  fireEvent.click(screen.getByRole("button", { name: "Retry" }));
  await settle();
  assert.ok(screen.getAllByRole("button", { name: "Save changes" })[0]);
});

test("Clear all details warns first, then resets the page through the API", async (t) => {
  const calls = await loadSettings(t);
  fireEvent.click(screen.getByRole("button", { name: "Clear all details" }));
  const warning = screen.getByRole("alertdialog");
  assert.match(warning.textContent, /cannot be undone/i);
  assert.match(warning.textContent, /New hires, issued documents/i);
  fireEvent.click(screen.getByRole("button", { name: /Yes, clear everything/i }));
  await settle();
  assert.equal(calls.reset.length, 1);
  assert.ok(screen.getAllByRole("status").some((s) => /All onboarding details were cleared/i.test(s.textContent)));
});

test("the authorised signatory's signature can be uploaded next to the company logo (QA R1-9, R2-6)", async (t) => {
  await loadSettings(t);
  // the signature card shows in Company Profile and in Offer package; both upload the same signature
  const input = screen.getAllByLabelText("Signatory's signature file")[0];
  assert.match(document.body.textContent, /Authorised signatory's signature/);
  assert.match(document.body.textContent, /No signature yet/);
  const file = new File(["png"], "signature.png", { type: "image/png" });
  fireEvent.change(input, { target: { files: [file] } });
  await settle();
  assert.ok(screen.getAllByRole("status").some((s) => /Signature saved/.test(s.textContent)));
  const bad = new File(["gif"], "signature.gif", { type: "image/gif" });
  fireEvent.change(screen.getAllByLabelText("Signatory's signature file")[0], { target: { files: [bad] } });
  await settle();
  assert.ok(screen.getAllByRole("alert").some((a) => /signature as a PNG, JPG or WebP/.test(a.textContent)));
});
