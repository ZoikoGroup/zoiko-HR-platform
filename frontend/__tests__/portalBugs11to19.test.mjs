import "./support/setup-jsdom.mjs";
import { test, afterEach } from "node:test";
import assert from "node:assert/strict";
import React from "react";
import { render, screen, cleanup, act, fireEvent, within } from "@testing-library/react";

// HR Admin BUG-11 … BUG-19 on the new hire's portal page.
afterEach(() => cleanup());
const settle = () => act(async () => { await new Promise((r) => setTimeout(r, 60)); });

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

const offer = (status) => ({ id: 1, title: "Offer Letter", category: "offer_letter", status, package_mode: "SIGN", requires_signature: true, sign_url: "/sign/abc" });
const signatures = () => within(screen.getByRole("region", { name: "Required signatures" }));

test("BUG-14: the signatures section says Completed once everything is signed", async (t) => {
  await loadPortal(t, { documents: [offer("approved")] });
  assert.ok(signatures().getByText(/1 of 1 signed/));
  assert.ok(signatures().getByText("Completed"));
  assert.equal(signatures().queryByText("Action Required"), null);
});

test("BUG-13: agreements HR has not sent yet are listed and counted", async (t) => {
  await loadPortal(t, {
    documents: [offer("approved")],
    pending_documents: [
      { category: "nda", title: "Non-Disclosure Agreement", mode: "SIGN", waiting_for: "hr" },
      { category: "employment_contract", title: "Employment Contract", mode: "SIGN", waiting_for: "address" },
      { category: "handbook", title: "Employee Handbook", mode: "ACKNOWLEDGE", waiting_for: "hr" },
    ],
  });
  assert.ok(signatures().getByText(/1 of 3 signed/));
  assert.ok(signatures().getByText("Waiting for HR"));
  assert.ok(signatures().getByText("Non-Disclosure Agreement") && signatures().getByText("Being prepared by HR"));
  assert.ok(signatures().getByText("Employment Contract") && signatures().getByText("Waiting for your address"));
  assert.ok(within(screen.getByRole("region", { name: "Documents on their way" })).getByText("Employee Handbook"));
});

test("BUG-11: documents asked for \"if applicable\" are marked optional", async (t) => {
  await loadPortal(t, { documents: [
    { id: 2, title: "Address proof", category: "other", status: "requested", kind: "upload", optional: false },
    { id: 3, title: "Recent salary slips", category: "other", status: "requested", kind: "upload", optional: true },
  ] });
  assert.ok(screen.getByText("Address proof") && screen.getByText("Recent salary slips"));
  assert.equal(screen.getAllByText("Optional").length, 1);
});

test("BUG-15: the contact section waits while the starter form asks for the same details", async (t) => {
  await loadPortal(t, { details_in_form: true });
  assert.equal(document.getElementById("portal-details"), null);
});

test("BUG-15: once given, the details are shown and can be updated", async (t) => {
  await loadPortal(t, { phone: "+91 9876543210", details_in_form: false,
    details: { address: "12 MG Road", city: "Hyderabad", country: "India", details_submitted_at: "2026-12-28T10:00:00Z" } });
  assert.equal(document.getElementById("pd-address"), null);
  assert.ok(screen.getByText(/12 MG Road, Hyderabad/));
  fireEvent.click(screen.getByRole("button", { name: "Update details" }));
  await settle();
  assert.equal(document.getElementById("pd-address").value, "12 MG Road");
});

test("BUG-19: the emergency contact cannot be the new hire", async () => {
  const { samePhone, emergencyProblem } = await import("../src/modules/zoiko-hr/onboarding/PortalStructuredForms.jsx");
  assert.ok(samePhone("+91 81868 20135", "8186820135"));
  assert.ok(!samePhone("8186820135", "8186820136"));
  const own = { legal_first_name: "Anil", legal_last_name: "Kumar", mobile_phone: "+919876543210" };
  assert.match(emergencyProblem("emergency_contact_phone", { ...own, emergency_contact_phone: "9876543210" }), /your own number/);
  assert.match(emergencyProblem("emergency_contact_name", { ...own, emergency_contact_name: "anil kumar" }), /your own name/);
  const started = { ...own, emergency_contact_name: "Sita Kumar" };
  assert.equal(emergencyProblem("emergency_contact_phone", started), "");
  assert.match(emergencyProblem("emergency_contact_phone", started, true), /name, relationship and phone/);
});
