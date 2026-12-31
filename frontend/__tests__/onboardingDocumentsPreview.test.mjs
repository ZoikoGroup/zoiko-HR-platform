/** Onboarding Settings › Preview documents: all the generated documents in one window, one at a time. */
import "./support/setup-jsdom.mjs";
import { test, afterEach } from "node:test";
import assert from "node:assert/strict";
import React from "react";
import { render, screen, cleanup, act, fireEvent } from "@testing-library/react";

afterEach(() => cleanup());
const settle = () => act(async () => { await new Promise((r) => setTimeout(r, 40)); });
const DOCS = [
  { category: "offer_letter", title: "Offer Letter", mode_label: "Sign", ready: true, settings_gaps: [], missing_clauses: [], per_hire: [{ key: "x", meaning: "Special allowance" }] },
  { category: "nda", title: "NDA", mode_label: "Sign", ready: false, settings_gaps: [{ key: "s", meaning: "Signature", fill_path: "/zoiko-hr/onboarding/settings#cp-signatory_name" }], missing_clauses: [], per_hire: [] },
];

test("each document opens in turn, is made once, and a failed one can be tried again", async (t) => {
  const asked = [];
  let fail = true;
  t.mock.module("../src/service/onboardingSetupService.js", { exports: {
    getTestPackage: async () => ({ engagement: "ft", role: "dev", documents: DOCS }),
    getTestPackagePreview: async (c, choice) => { asked.push([c, choice.engagement]); if (c === "nda" && fail) throw new Error("Printer is busy"); return new Blob(["%PDF"]); },
  } });
  const revoked = [];
  let n = 0;
  URL.createObjectURL = () => `blob:doc-${(n += 1)}`;
  URL.revokeObjectURL = (u) => revoked.push(u);
  const { default: Preview } = await import("../src/modules/zoiko-hr/onboarding/DocumentsPreview.jsx");
  let closed = 0;
  const { unmount } = render(React.createElement(Preview, { onClose: () => { closed += 1; } }));
  await settle();
  const dialog = screen.getByRole("dialog", { name: "Preview documents" });
  assert.equal(dialog.querySelector("iframe").getAttribute("src"), "blob:doc-1#toolbar=0&navpanes=0&view=FitH", "the page fits the width (BUG-35)");
  assert.match(dialog.textContent, /Filled in for each new hire: Special allowance/);
  assert.equal(screen.getByRole("link", { name: "Download" }).getAttribute("download"), "Sample - Offer Letter.pdf");
  await act(async () => { fireEvent.click(screen.getByRole("button", { name: "Next document" })); });
  await settle();
  const gap = screen.getByRole("list", { name: "Missing in settings" });
  assert.match(gap.textContent, /Signature/);
  assert.equal(screen.getByRole("link", { name: "Fill in Signature" }).getAttribute("href"), "/zoiko-hr/onboarding/settings#cp-signatory_name");
  assert.match(screen.getByRole("alert").textContent, /Printer is busy/);
  assert.equal(dialog.querySelector("iframe"), null, "the previous document is not shown under the wrong name");
  fail = false;
  await act(async () => { fireEvent.click(screen.getByRole("button", { name: "Try again" })); });
  await settle();
  assert.equal(dialog.querySelector("iframe").getAttribute("title"), "NDA");
  await act(async () => { fireEvent.click(screen.getByRole("button", { name: "Previous document" })); });
  await settle();
  assert.deepEqual(asked, [["offer_letter", "ft"], ["nda", "ft"], ["nda", "ft"]], "a document already made is not made again");
  fireEvent.keyDown(dialog, { key: "Escape" });
  assert.equal(closed, 1);
  unmount();
  assert.deepEqual(revoked, ["blob:doc-1", "blob:doc-2"]);
});

test("Fill in closes the preview and opens the field (BUG-34); Edit changes the document for everyone (BUG-28)", async (t) => {
  const saves = [];
  let version = 0;
  const CONTENT = [{ type: "paragraph", text: "Old wording." }, { type: "signature_block", rows: [["For Acme", "", "", ""]] }];
  t.mock.module("../src/service/onboardingSetupService.js", { exports: {
    getTestPackage: async () => ({ engagement: "ft", role: "dev", documents: [DOCS[1]] }),
    getTestPackagePreview: async () => new Blob(["%PDF"]),
  } });
  t.mock.module("../src/service/hrService.js", { exports: Object.fromEntries(["getHirePackageDocumentEdit", "previewHirePackageDocumentEdit",
    "resetHirePackageDocumentEdit", "saveHirePackageDocumentEdit"].map((n) => [n, async () => { throw new Error("not a new hire's draft"); }])) });
  t.mock.module("../src/service/packageContentService.js", { exports: {
    getPackageDocumentContent: async () => ({ category: "nda", title: "NDA", template_id: "HR-NDA", content: CONTENT, editable: true, version,
      can_reset: version > 0, left_out: ["Remedies"], placeholders: { fields: [], clauses: [], list_sources: [] } }),
    previewPackageDocumentContent: async () => ({ blob: new Blob(["%PDF"]) }),
    savePackageDocumentContent: async (...a) => { saves.push(a); version = 1; return { saved: true, version: 1, design_kept: null }; },
    resetPackageDocumentContent: async () => ({}),
  } });
  URL.createObjectURL = () => "blob:x";
  URL.revokeObjectURL = () => {};
  window.history.replaceState(null, "", "/zoiko-hr/onboarding/settings");
  const { default: Preview } = await import(`../src/modules/zoiko-hr/onboarding/DocumentsPreview.jsx?t=${Math.random()}`);
  let closed = 0;
  render(React.createElement(Preview, { onClose: () => { closed += 1; } }));
  await settle();
  await act(async () => { fireEvent.click(screen.getByRole("button", { name: "Edit NDA" })); });
  await act(async () => { await new Promise((r) => setTimeout(r, 400)); });
  const editor = screen.getByRole("dialog", { name: "Edit NDA" });
  assert.match(editor.textContent, /Used for every new hire from now on/);
  assert.match(editor.textContent, /no wording for them yet: Remedies/);
  assert.equal(screen.queryByRole("tab", { name: /clause/i }), null);
  assert.match(editor.textContent, /New hires sign here, so this part stays as it is/);
  assert.equal(screen.getByLabelText("Signer 1 party, part 2").getAttribute("contenteditable"), "false", "the signature part stays");
  const paragraph = screen.getByLabelText("Normal text, part 1");
  paragraph.textContent = "Our wording.";
  fireEvent.input(paragraph);
  await act(async () => { fireEvent.click(screen.getByRole("button", { name: "Save for all new hires" })); });
  await settle();
  assert.equal(saves.length, 1);
  assert.equal(saves[0][0], "nda");
  assert.equal(saves[0][1][0].text, "Our wording.");
  assert.equal(saves[0][2], 0, "the version that was opened");
  assert.match(screen.getByRole("status").textContent, /NDA is saved/);
  assert.ok(screen.getByRole("button", { name: "Use standard" }));
  fireEvent.click(screen.getByRole("button", { name: "Close editor" }));
  fireEvent.click(screen.getByRole("link", { name: "Fill in Signature" }));
  assert.equal(closed, 1);
  assert.equal(window.location.hash, "#cp-signatory_name");
});
