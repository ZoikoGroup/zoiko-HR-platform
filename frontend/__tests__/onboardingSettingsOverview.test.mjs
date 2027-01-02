/** Onboarding Settings is an overview (Set up with AI, four cards, the signature upload); a Fill in link opens one form. */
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

const sentDoc = (id, hire, board_state, status = "requested") => ({ id, onboarding_new_hire_id: hire, kind: "package", category: "nda", board_state, status });
const DOCUMENTS = [sentDoc(1, 7, "awaiting_signature"), sentDoc(2, 7, "awaiting_signature"), sentDoc(3, 7, "awaiting_acknowledgement"),
  sentDoc(4, 7, "completed", "approved"), sentDoc(5, 8, "completed", "approved"), sentDoc(6, 8, "needs_review", "pending"), sentDoc(7, 8, "not_sent"),
  { id: 8, onboarding_new_hire_id: 8, kind: "upload", category: "id_proof", status: "pending" }];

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
    getPackageStatusBoard: async () => ({ totals: { not_sent: 4 }, hires: [] }),
    getOnboardingDocuments: async () => DOCUMENTS,
    getCompanyProfile: async () => ({ profile: { legal_name: "" }, completeness: { percent: 0, missing: [], complete: false }, fields: [] }),
    saveCompanyProfile: async (p) => ({ profile: p, completeness: { percent: 100, missing: [], complete: true }, fields: [] }),
    prefillCompanyProfile: async () => ({ proposal: {}, saved: false }),
    saveCompanySectors: async () => ({}), addProfilesForEmploymentTypes: async () => ({}), addSuggestedRoles: async () => ({}),
    getOnboardingProfiles: async () => ({ engagement_profiles: [], role_profiles: [] }),
    saveEngagementProfile: async () => ({ engagement_profiles: [], role_profiles: [] }),
    deleteEngagementProfile: async () => ({ engagement_profiles: [], role_profiles: [] }),
    saveRoleProfile: async () => ({ engagement_profiles: [], role_profiles: [] }),
    deleteRoleProfile: async () => ({ engagement_profiles: [], role_profiles: [] }),
  } });
  window.location.hash = over.hash ?? "#automation";
  const { default: Page } = await import(`../src/modules/zoiko-hr/onboarding/settings.jsx?t=${Math.random()}`);
  render(React.createElement(Page));
  await settle();
  return calls;
}

test("the page is Set up with AI and four cards, with none of the old settings", async (t) => {
  t.mock.module("../src/service/onboardingSetupService.js", { exports: {
    getSetupStatus: async () => ({ percent: 50, done: 2, required: 4, ready: false, steps: [{ key: "a", title: "Company profile", required: true, done: false }] }),
    getSettingsGaps: async () => ({ fields: [{ key: "a", meaning: "Legal name", inputs: [], documents: ["Offer Letter"] }], links: [], clauses: [], hire_defaults: [], documents_total: 5, documents_ready: 3, complete: false }),
    ...Object.fromEntries(["saveSettingsGaps", "getCustomFields", "saveCustomFields", "addCustomField",
      "getPackageAutomation", "savePackageAutomation", "getTestPackage", "getStarterSets", "applyStarterSet", "getCountersigners", "addCountersigner", "removeCountersigner", "getTestPackagePreview"]
      .map((n) => [n, async () => { throw new Error("not in this test"); }])),
  } });
  await loadSettings(t, { hash: "" });
  const card = (n) => document.querySelector(`[data-kpi="${n}"]`).textContent;
  assert.deepEqual([...document.querySelectorAll("[data-kpi]")].map((e) => e.dataset.kpi), ["Ready to send", "Sent to new hires", "Waiting for new hires", "Completed"]);
  assert.match(card("Ready to send"), /Fill in.*3 of 5Missing: Legal name/);
  assert.match(card("Sent to new hires"), /6 of 10 documentsTo 2 new hires/);
  assert.match(card("Waiting for new hires"), /3 of 6 sent2 to sign, 1 to read/);
  assert.match(card("Completed"), /2 of 6 sent2 for you to review/);
  const page = screen.getByTestId("settings-overview");
  assert.deepEqual([...page.querySelectorAll("input, select, textarea")].map((e) => e.getAttribute("aria-label")), ["Signatory's signature file"], "only the signature is set on the page itself");
  await act(async () => { fireEvent.change(screen.getByLabelText("Signatory's signature file"), { target: { files: [new File(["x"], "s.png", { type: "image/png" })] } }); });
  await settle();
  assert.match(page.textContent, /Signature saved/);
  assert.deepEqual([...page.querySelectorAll("a[href^='#']")].map((a) => a.getAttribute("href")), ["#missing-details"]);
  const jump = async (h) => { await act(async () => { window.location.hash = h; }); await settle(); };
  await jump("#automation");
  assert.ok(screen.getByTestId("settings-overview"), "an old address shows the page");
  await jump("#company-profile");
  assert.equal(screen.queryByTestId("settings-overview"), null);
  assert.equal(document.getElementById("offer-package"), null, "only the form the link is for");
  assert.equal(screen.getByRole("link", { name: /Back to Settings/ }).getAttribute("href"), "#overview");
  await jump("#overview");
  assert.ok(screen.getByTestId("settings-overview"));
});

test("a Fill in link opens its one form; the removed settings have none", async (t) => {
  mockShell(t);
  const { settingsForm } = await import("../src/modules/zoiko-hr/onboarding/settings.jsx");
  const want = { "": null, "#documents": null, "#docs-setup": null, "#automation": null, "#os-step-2": null, "#setup-status": null, "#test-package": null,
    "#package-documents": null, "#portal-forms": null, "#finance-viewers": null, "#signatory-signature": null, "#missing-details": "missing", "#company-profile-legal": "company", "#cp-city": "company",
    "#onboarding-profiles": "profiles", "#countersign": "countersign", "#custom-fields": "fields", "#offer-package": "wording", "#clause-ip_assignment": "wording" };
  for (const [hash, form] of Object.entries(want)) assert.equal(settingsForm(hash), form, hash);
});
