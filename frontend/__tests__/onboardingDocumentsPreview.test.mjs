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
  { category: "nda", title: "NDA", mode_label: "Sign", ready: false, settings_gaps: [{ key: "s", meaning: "Signature" }], missing_clauses: [], per_hire: [] },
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
  assert.equal(dialog.querySelector("iframe").getAttribute("src"), "blob:doc-1");
  assert.match(dialog.textContent, /Filled in for each new hire: Special allowance/);
  assert.equal(screen.getByRole("link", { name: "Download" }).getAttribute("download"), "Sample - Offer Letter.pdf");
  await act(async () => { fireEvent.click(screen.getByRole("button", { name: "Next document" })); });
  await settle();
  assert.match(dialog.textContent, /Missing in settings: Signature/);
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
