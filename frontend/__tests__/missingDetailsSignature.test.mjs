/** Missing details: the authorised signatory's signature is uploaded right there, and the list checks again. */
import "./support/setup-jsdom.mjs";
import { test, afterEach } from "node:test";
import assert from "node:assert/strict";
import React from "react";
import { render, screen, cleanup, act, fireEvent } from "@testing-library/react";

afterEach(() => cleanup());
const settle = () => act(async () => { await new Promise((r) => setTimeout(r, 60)); });

test("a missing signature is uploaded in Missing details, which then re-checks", async (t) => {
  let done = false;
  const gap = { key: "employer.signature", meaning: "Signature", settings_path: "/zoiko-hr/onboarding/settings#signatory-signature", documents: ["Offer Letter"] };
  t.mock.module("react-router-dom", { exports: { Link: ({ children }) => React.createElement("a", null, children), NavLink: ({ children }) => React.createElement("a", null, typeof children === "function" ? children({ isActive: false }) : children),
    useNavigate: () => () => {} } });
  t.mock.module("../src/service/docsSetupService.js", { exports: { decidePendingClause: async () => ({}) } });
  t.mock.module("../src/service/hrService.js", { exports: {
    ...Object.fromEntries(["deleteOfferPackageLogo", "deleteOfferPackageSignature", "getOfferPackageLogo", "getOfferPackageSettings", "getOfferPackageSignature",
      "getOfferPackageTemplateSet", "saveOfferPackageSettings", "uploadOfferPackageLogo"].map((n) => [n, async () => ({})])),
    uploadOfferPackageSignature: async () => { done = true; return { settings: { has_signature: true } }; },
  } });
  t.mock.module("../src/service/onboardingSetupService.js", { exports: {
    saveSettingsGaps: async () => ({}),
    getSettingsGaps: async () => ({ fields: [], links: done ? [] : [gap], clauses: [], hire_defaults: [], documents_total: 1, documents_ready: done ? 1 : 0, complete: done }),
  } });
  const { default: Card } = await import("../src/modules/zoiko-hr/onboarding/MissingDetailsCard.jsx");
  render(React.createElement(Card));
  await settle();
  assert.match(document.body.textContent, /1 to fill/, "the signature counts");
  assert.equal(screen.queryByRole("button", { name: /Save missing details/ }), null, "nothing to type, nothing to save");
  await act(async () => { fireEvent.change(screen.getByLabelText("Signatory's signature file"), { target: { files: [new File(["x"], "s.png", { type: "image/png" })] } }); });
  await settle();
  assert.ok(screen.getByText("Nothing missing"));
});
