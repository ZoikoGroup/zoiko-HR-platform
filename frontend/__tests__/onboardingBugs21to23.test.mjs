import "./support/setup-jsdom.mjs";
import { test, afterEach } from "node:test";
import assert from "node:assert/strict";
import React from "react";
import { render, screen, cleanup, act, fireEvent, within } from "@testing-library/react";

afterEach(() => cleanup());
const settle = () => act(async () => { await new Promise((r) => setTimeout(r, 60)); });

// ── BUG-21: Country dropdown & phone dial code sync in OnboardingPortalPage ─────────────────────────────────────────
async function loadPortal(t, viewOverrides = {}) {
  const savedPayloads = [];
  const view = {
    candidate_name: "Asha Rao",
    organization_name: "Acme Corp",
    position: "Engineer",
    phone: "",
    details: {},
    documents: [],
    package: { needs: [] },
    orientation: [],
    submission: { submitted_at: null, can_submit: false, outstanding: [], steps: [] },
    ...viewOverrides,
  };
  t.mock.module("react-router-dom", {
    exports: {
      useParams: () => ({ token: "tok-123" }),
      Link: ({ children, to, ...rest }) => React.createElement("a", { href: to, ...rest }, children),
      NavLink: ({ children, to, end: _end, ...rest }) => React.createElement("a", { href: to, ...rest }, typeof children === "function" ? children({ isActive: false }) : children),
    },
  });
  t.mock.module("../src/service/hrService.js", {
    exports: {
      getPortal: async () => view,
      getPortalDocumentFile: async () => ({}),
      savePortalDetails: async (_tok, payload) => {
        savedPayloads.push(payload);
        return { ...view, phone: payload.phone, details: { ...view.details, ...payload, details_submitted_at: "2026-12-09T10:00:00Z" } };
      },
      uploadPortalDocument: async () => ({}),
      acknowledgePortalDocument: async () => view,
      savePortalOutsideActivities: async () => view,
      portalPackageFileUrl: () => "",
      submitSignedPackage: async () => ({ view }),
      getPortalPackageForm: async () => ({}),
      savePortalPackageForm: async () => ({}),
      submitPortalPackageForm: async () => ({}),
      getPortalMyDocuments: async () => [],
      getPortalMyDocumentFile: async () => ({}),
      getPortalMyDocumentsZip: async () => ({}),
    },
  });
  t.mock.module("../src/service/onboardingPrompt2Service.js", {
    exports: {
      getPortalForms: async () => ({ items: [] }),
      savePortalForm: async () => ({}),
      submitPortalForm: async () => ({}),
      errorMessage: (e, f) => e?.message || f,
      getPortalStructuredForms: async () => ({ items: [] }),
    },
  });
  const { default: PortalPage } = await import(`../src/pages/OnboardingPortalPage.jsx?t=${Math.random()}`);
  render(React.createElement(PortalPage));
  await settle();
  return { savedPayloads };
}

test("BUG-21: Country is a searchable dropdown, pre-selects India for +91 IN, syncs with dial code, and submits cleanly", async (t) => {
  const { savedPayloads } = await loadPortal(t);
  const countryBtn = document.getElementById("pd-country");
  assert.equal(countryBtn.tagName, "BUTTON", "Country renders as a SearchableSelect combobox button, not a free-text input");
  assert.equal(countryBtn.value, "India", "Pre-selects India when +91 IN is selected by default");
  assert.match(countryBtn.textContent, /India/);

  // Changing phone dial code to +44 GB auto-syncs Country to United Kingdom
  fireEvent.click(screen.getByRole("button", { name: "Phone country code" }));
  await settle();
  const phoneSearch = screen.getByRole("combobox", { name: "Search countries" });
  fireEvent.change(phoneSearch, { target: { value: "+44" } });
  await settle();
  const gbOption = within(screen.getByRole("listbox", { name: "Countries" }))
    .getAllByRole("option")
    .find((o) => /United Kingdom/.test(o.textContent));
  fireEvent.click(gbOption);
  await settle();
  assert.equal(countryBtn.value, "United Kingdom", "Country auto-syncs when phone dial code changes");

  // Manually selecting another country overrides auto-sync and submits standardized name
  fireEvent.click(countryBtn);
  await settle();
  const countrySearch = screen.getByRole("combobox", { name: "Search countries" });
  fireEvent.change(countrySearch, { target: { value: "US" } });
  await settle();
  const usOption = within(screen.getByRole("listbox", { name: "Countries" }))
    .getAllByRole("option")
    .find((o) => /United States \(US\)/.test(o.textContent));
  assert.ok(usOption, "Dropdown shows country name and ISO code");
  fireEvent.click(usOption);
  await settle();
  assert.equal(countryBtn.value, "United States");

  // Fill remaining valid US contact/address fields and submit
  fireEvent.change(document.getElementById("pd-phone"), { target: { value: "4155552671" } });
  // Re-pick +1 US for phone so US phone validates
  fireEvent.click(screen.getByRole("button", { name: "Phone country code" }));
  await settle();
  const phoneSearch2 = screen.getByRole("combobox", { name: "Search countries" });
  fireEvent.change(phoneSearch2, { target: { value: "United States" } });
  await settle();
  fireEvent.click(within(screen.getByRole("listbox")).getAllByRole("option")[0]);
  await settle();
  // Confirm manual country choice stayed United States
  assert.equal(countryBtn.value, "United States");

  fireEvent.change(document.getElementById("pd-address"), { target: { value: "123 Market St" } });
  fireEvent.change(document.getElementById("pd-city"), { target: { value: "San Francisco" } });
  fireEvent.change(document.getElementById("pd-state"), { target: { value: "California" } });
  fireEvent.change(document.getElementById("pd-postal_code"), { target: { value: "94105" } });
  fireEvent.click(screen.getByRole("button", { name: /Submit details/ }));
  await settle();

  assert.equal(savedPayloads.length, 1);
  assert.equal(savedPayloads[0].country, "United States");
});

test("BUG-21: Prefilled ISO country code (e.g. 'IN') normalizes to canonical country name in dropdown", async (t) => {
  await loadPortal(t, { phone: "+91 9876543210", details: { country: "IN", city: "Bengaluru" } });
  const countryBtn = document.getElementById("pd-country");
  assert.equal(countryBtn.value, "India");
  assert.match(countryBtn.textContent, /India/);
});

// ── BUG-22: Confirmation modal & settings warning on Onboarding Documents ───────────────────────────────────────────
async function loadDocsPage(t, setupStatusImpl) {
  const pkgCalls = [];
  t.mock.module("react-router-dom", {
    exports: {
      NavLink: ({ children, to, ...rest }) => React.createElement("a", { href: to, ...rest }, typeof children === "function" ? children({ isActive: false }) : children),
      Link: ({ children, to, ...rest }) => React.createElement("a", { href: to, ...rest }, children),
    },
  });
  t.mock.module("../src/components/HRPage.jsx", { exports: { default: ({ children }) => React.createElement("div", null, children) } });
  t.mock.module("../src/service/hrService.js", {
    exports: {
      getOnboardingDocuments: async () => [],
      getOnboardingRecords: async () => [{ id: 7, candidate_name: "Ann Lee", status: "pre_joining" }],
      createOnboardingDocument: async () => ({}),
      updateOnboardingDocument: async () => ({}),
      deleteOnboardingDocument: async () => ({}),
      getOnboardingDocumentFile: async () => ({}),
      requestOnboardingDocuments: async () => [],
      getHirePackage: async (id) => {
        pkgCalls.push(id);
        return { new_hire_id: id, candidate_name: "Ann Lee", documents: [], ready_to_send: [], inputs: {}, input_fields: [] };
      },
      saveHirePackageInputs: async () => ({}),
      sendOnboardingPackage: async () => ({}),
      sendOnboardingPortalInvite: async () => ({}),
      getOnboardingProfiles: async () => ({ engagement_profiles: [], role_profiles: [] }),
      getOnboardingSubmissions: async () => [],
      getHirePackagePreview: async () => ({ blob: new Blob(["%PDF"]), filename: "p.pdf" }),
      getHirePackageDocumentEdit: async () => ({}),
      previewHirePackageDocumentEdit: async () => ({}),
      saveHirePackageDocumentEdit: async () => ({}),
      resetHirePackageDocumentEdit: async () => ({}),
      getOfferPackageTemplateSet: async () => ({}),
      saveCompanySectors: async () => ({}),
      addProfilesForEmploymentTypes: async () => ({}),
      addSuggestedRoles: async () => ({}),
      downloadHirePackageDocument: async () => ({}),
      downloadHirePackageZip: async () => ({}),
      startBulkPackageGeneration: async () => ({}),
      getBulkPackageJob: async () => ({}),
      downloadBulkPackageZip: async () => ({}),
      getOnboardingDocumentDetail: async () => ({ document: {}, answers: null, evidence: null, history: [], can_reveal: false }),
      downloadOnboardingDocumentFile: async () => ({}),
      reviewOnboardingDocument: async () => ({}),
      downloadHireDocumentsZip: async () => ({}),
    },
  });
  t.mock.module("../src/service/docsSetupService.js", {
    exports: {
      getPackageDocuments: async () => ({ documents: Array.from({ length: 6 }, (_, i) => ({ category: `d${i}`, enabled: true, source: "platform" })) }),
      getRequestCategories: async () => ({ categories: [] }),
    },
  });
  t.mock.module("../src/service/onboardingSetupService.js", {
    exports: {
      getSetupStatus: setupStatusImpl,
      sendPreparedDocuments: async () => ({}),
    },
  });
  const { default: DocsPage } = await import(`../src/modules/zoiko-hr/onboarding/documents.jsx?t=${Math.random()}`);
  render(React.createElement(DocsPage));
  await settle();
  return { pkgCalls };
}

test("BUG-22: Send Onboarding Docs & Request documents intercept with settings check modal and warning when incomplete", async (t) => {
  const { pkgCalls } = await loadDocsPage(t, async () => ({
    ready: false,
    done: 1,
    required: 3,
    percent: 33,
    steps: [
      { key: "company", title: "Company profile", done: false, required: true, detail: "2 required detail(s) missing: Legal name, Address" },
      { key: "wording", title: "Details the documents print", done: false, required: true, detail: "1 document needs details" },
    ],
  }));

  fireEvent.click(screen.getByRole("button", { name: "Send 6 Onboarding Docs" }));
  await settle();

  const modal = screen.getByRole("alertdialog");
  assert.match(modal.textContent, /Please check Onboarding Settings before sending documents/);
  assert.match(modal.textContent, /Some required onboarding settings are incomplete/);
  assert.match(modal.textContent, /Company profile/);
  const settingsLink = within(modal).getByRole("link", { name: /Go to Settings/ });
  assert.equal(settingsLink.getAttribute("href"), "/zoiko-hr/onboarding/settings");
  assert.equal(pkgCalls.length, 0, "Does not load/send package until admin clicks Continue");

  fireEvent.click(within(modal).getByRole("button", { name: "Continue" }));
  await settle();
  assert.equal(screen.queryByRole("alertdialog"), null);
  assert.equal(pkgCalls.length, 1, "Opens Offer Package slide-over after Continue");

  // Close package slide-over and test Request documents interception
  fireEvent.click(screen.getByRole("button", { name: "Close" }));
  await settle();

  fireEvent.click(screen.getByRole("button", { name: "Request documents from a new hire" }));
  await settle();
  const reqConfirm = screen.getByRole("alertdialog");
  assert.match(reqConfirm.textContent, /Please check Onboarding Settings before requesting documents/);
  fireEvent.click(within(reqConfirm).getByRole("button", { name: "Continue" }));
  await settle();
  assert.ok(document.getElementById("req-hire"), "Opens Request documents form after Continue");
});

test("BUG-22: Settings modal does not break when settings check is still loading or fails", async (t) => {
  let resolveStatus;
  await loadDocsPage(t, () => new Promise((resolve) => { resolveStatus = resolve; }));

  fireEvent.click(screen.getByRole("button", { name: "Send 6 Onboarding Docs" }));
  await settle();
  const modal = screen.getByRole("alertdialog");
  assert.match(modal.textContent, /Checking onboarding settings/);
  assert.equal(within(modal).getByRole("button", { name: "Continue" }).disabled, false);

  await act(async () => {
    resolveStatus({ ready: true, done: 3, required: 3, percent: 100, steps: [{ key: "company", title: "Company profile", done: true, required: true, detail: "Complete" }] });
  });
  await settle();
  assert.match(screen.getByRole("alertdialog").textContent, /Required onboarding settings are configured/);
});

// ── BUG-23: Documents column structured status pills & spacing in Pre-Onboarding New hires table ────────────────────
test("BUG-23: Documents column in Pre-Onboarding New hires table renders structured status pills with clean spacing", async (t) => {
  t.mock.module("react-router-dom", {
    exports: {
      NavLink: ({ children, to, ...rest }) => React.createElement("a", { href: to, ...rest }, typeof children === "function" ? children({ isActive: false }) : children),
    },
  });
  t.mock.module("../src/components/HRPage.jsx", { exports: { default: ({ children }) => React.createElement("div", null, children) } });
  t.mock.module("../src/service/hrService.js", {
    exports: {
      getOnboardingRecords: async () => [
        { id: 1, candidate_name: "Priya Nair", email: "priya@acme.com", position: "QA Engineer", status: "pre_joining", portal_invited_at: "2026-12-01T10:00:00Z" },
        { id: 2, candidate_name: "Rohan Das", email: "rohan@acme.com", position: "Designer", status: "offer_accepted" },
      ],
      updateOnboardingRecord: async () => ({}),
      getOnboardingTasks: async () => [
        { id: 10, onboarding_new_hire_id: 1, title: "Setup laptop", completed: true },
        { id: 11, onboarding_new_hire_id: 1, title: "Create email", completed: false },
      ],
      createOnboardingTask: async () => ({}),
      updateOnboardingTask: async () => ({}),
      deleteOnboardingTask: async () => ({}),
      getOnboardingDocuments: async () => [
        { id: 101, onboarding_new_hire_id: 1, status: "pending", title: "ID Proof" },
        { id: 102, onboarding_new_hire_id: 1, status: "approved", title: "Offer Letter" },
        { id: 103, onboarding_new_hire_id: 1, status: "approved", title: "NDA" },
        { id: 104, onboarding_new_hire_id: 1, status: "approved", title: "Contract" },
      ],
      sendOnboardingPortalInvite: async () => ({}),
      requestOnboardingDocuments: async () => [],
      getRecruitmentInsights: async () => null,
    },
  });
  t.mock.module("../src/service/docsSetupService.js", {
    exports: { getRequestCategories: async () => ({ categories: [] }) },
  });

  const { default: PreOnboarding } = await import(`../src/modules/zoiko-hr/onboarding/pre-onboarding.jsx?t=${Math.random()}`);
  render(React.createElement(PreOnboarding));
  await settle();

  const rows = [...document.querySelectorAll("tbody tr")];
  assert.equal(rows.length, 2);

  // First hire: 4 docs (0 awaiting upload, 1 to review, 3 approved)
  const priyaDocsCell = rows[0].querySelectorAll("td")[5];
  assert.match(priyaDocsCell.className, /\bpx-5\b/);
  assert.match(priyaDocsCell.className, /\bmin-w-\[15\.5rem\]/);
  assert.match(priyaDocsCell.textContent, /Requested\s*4/);
  assert.match(priyaDocsCell.textContent, /Awaiting upload\s*0/);
  assert.match(priyaDocsCell.textContent, /To review\s*1/);
  assert.match(priyaDocsCell.textContent, /Approved\s*3/);
  assert.doesNotMatch(priyaDocsCell.textContent, /·/, "No cramped middot-joined paragraph");

  // Adjacent cells keep horizontal breathing room
  const priyaLinkCell = rows[0].querySelectorAll("td")[4];
  const priyaTasksCell = rows[0].querySelectorAll("td")[6];
  assert.match(priyaLinkCell.className, /\bpr-5\b/);
  assert.match(priyaTasksCell.className, /\bpl-5\b/);

  // Second hire: 0 documents
  const rohanDocsCell = rows[1].querySelectorAll("td")[5];
  assert.match(rohanDocsCell.textContent, /None requested/);
});
