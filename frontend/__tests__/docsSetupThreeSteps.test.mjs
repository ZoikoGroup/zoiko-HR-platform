/** "Set up docs" in three steps: which steps are open, one-click Release (save, then approve), what an HR admin gets, a
 *  release that fails half-way, adding a missing detail, and the loading symbol. */
import "./support/setup-jsdom.mjs";
import { test, afterEach } from "node:test";
import assert from "node:assert/strict";
import React from "react";
import { render, screen, cleanup, act, fireEvent } from "@testing-library/react";

afterEach(() => { cleanup(); localStorage.clear(); });
const h = React.createElement;
const DIR = "../src/modules/zoiko-hr/onboarding/docs-setup";
const settle = () => act(async () => { await new Promise((r) => setTimeout(r, 40)); });

test("the three steps: older saved steps resume in the right place and new files must be read first", async () => {
  const { STEPS, fromServerStep, toServerStep, stepRange, unreadFiles } = await import(`${DIR}/shared.jsx`);
  assert.equal(STEPS.length, 3);
  assert.deepEqual([1, 2, 3, 4, 5, 6].map(fromServerStep), [1, 2, 2, 2, 2, 3]);
  assert.deepEqual([1, 2, 3].map((n) => fromServerStep(toServerStep(n))), [1, 2, 3]);
  const files = [{ id: 1 }, { id: 2 }];
  assert.deepEqual(stepRange({ status: "uploading", files }), [1, 1]);
  assert.deepEqual(stepRange({ status: "analysing", files }), [1, 2]);
  assert.deepEqual(stepRange({ status: "review", files, progress: { files: { 1: 100, 2: 100 } } }), [1, 3]);
  const added = { status: "review", files, progress: { files: { 1: 100 } } };
  assert.deepEqual(unreadFiles(added), [{ id: 2 }]);
  assert.deepEqual(stepRange(added), [1, 1]);
  assert.deepEqual(stepRange({ status: "applied", files }), [3, 3]);
});

async function mountRelease(t, { role = "admin", approve, busy = [] } = {}) {
  const calls = [];
  const summary = { settings: 2, draft_templates: 1, clauses: 0, changes: [], templates: [], unresolved_conflicts: [], roles_needing_title: [] };
  t.mock.module("react-router-dom", { exports: { Link: ({ children, to }) => h("a", { href: to }, children) } });
  t.mock.module("../src/service/api.js", { exports: { getStoredUser: () => ({ role }) } });
  t.mock.module("../src/modules/zoiko-hr/onboarding/MissingDetailsCard.jsx", { exports: { default: () => null } });
  t.mock.module("../src/service/docsSetupService.js", { exports: {
    getDocsSetupSummary: async () => summary, setDocsSetupOptions: async () => summary, undoDocsSetup: async () => ({}),
    applyDocsSetup: async (id) => { calls.push("apply"); return { id, status: "applied", applied_summary: { ...summary, created: { variants: [11] } } }; },
    approveReleaseDocsSetup: async (id, body) => { calls.push(["approve", body]); return approve(calls); },
  } });
  const { default: ReleaseStep } = await import(`${DIR}/ReleaseStep.jsx?t=${Math.random()}`);
  function Host() {
    const [s, set] = React.useState({ id: 9, status: "review", files: [] });
    return h(ReleaseStep, { session: s, onSession: (n) => set((p) => ({ ...p, ...n })), onBusy: (b) => busy.push(b) });
  }
  render(h(Host));
  await settle();
  return calls;
}
const live = { released: 1, total: 1, results: [{ variant_id: 11, title: "Offer Letter", ok: true, status: "ACTIVE" }] };

test("one button saves and releases, after the admin accepts responsibility", async (t) => {
  const busy = [];
  const calls = await mountRelease(t, { approve: () => live, busy });
  const button = screen.getByRole("button", { name: "Approve and release" });
  assert.equal(button.disabled, true);
  fireEvent.click(screen.getByRole("checkbox"));
  fireEvent.click(button);
  await settle();
  assert.deepEqual(calls, ["apply", ["approve", { attestation_accepted: true }]]);
  assert.deepEqual(busy, [true, false], "the wizard closes Back and Cancel while it runs");
  assert.ok(screen.getByText(/Released\. Your documents are live/));
  assert.ok(screen.getByText("Offer Letter"));
  assert.equal(screen.queryByRole("button", { name: /release/i }), null);
});

test("when only the approval fails, the settings stay saved and the release can be repeated", async (t) => {
  const calls = await mountRelease(t, { approve: (c) => { if (c.length === 2) throw new Error("Server busy."); return live; } });
  fireEvent.click(screen.getByRole("checkbox"));
  fireEvent.click(screen.getByRole("button", { name: "Approve and release" }));
  await settle();
  assert.ok(screen.getByText(/Your settings are saved/));
  assert.ok(screen.getByText("Server busy."));
  fireEvent.click(screen.getByRole("checkbox"));
  fireEvent.click(screen.getByRole("button", { name: "Approve and release" }));
  await settle();
  assert.equal(calls.filter((c) => c === "apply").length, 1, "nothing is applied twice");
  assert.ok(screen.getByText(/All templates are live/));
});

test("an HR admin saves for approval and is never offered the release", async (t) => {
  const calls = await mountRelease(t, { role: "hr_admin", approve: () => live });
  fireEvent.click(screen.getByRole("button", { name: "Save for approval" }));
  await settle();
  assert.deepEqual(calls, ["apply"]);
  assert.ok(screen.getByText(/An organisation admin has to approve and release them/));
  assert.equal(screen.queryByRole("button", { name: /Approve and release/ }), null);
});

test("a company detail the documents do not state can be added", async (t) => {
  const added = [];
  t.mock.module("../src/service/docsSetupService.js", { exports: {
    getDocsSetupProposals: async () => ({ items: [{ id: 1, target: "company_profile", target_key: "city", label: "City", area: "Company details", proposed_value: "Pune", decision: "accepted" }] }),
    getDocsSetupMappingOptions: async () => ({ company_fields: [{ key: "city", label: "City", kind: "text" }, { key: "phone", label: "Phone", kind: "text" }] }),
    addDocsSetupChange: async (id, change) => { added.push(change); }, bulkDocsSetupProposals: async () => ({}),
    decideDocsSetupProposal: async () => ({}), openDocsSetupSource: async () => {},
  } });
  const { default: ReviewStep } = await import(`${DIR}/ReviewStep.jsx?t=${Math.random()}`);
  render(h(ReviewStep, { session: { id: 7 }, onSession: () => {} }));
  await settle();
  const select = screen.getByLabelText("Detail");
  assert.deepEqual([...select.options].map((o) => o.textContent), ["Choose…", "Phone"], "a detail already found is edited, not added twice");
  fireEvent.change(select, { target: { value: "phone" } });
  fireEvent.change(screen.getByLabelText("Value"), { target: { value: " 040 123 " } });
  fireEvent.click(screen.getByRole("button", { name: "Add" }));
  await settle();
  assert.deepEqual(added, [{ target: "company_profile", target_key: "phone", value: "040 123" }]);
});

test("edits that are not saved are not lost when another file is chosen", async (t) => {
  const mapping = { action: "variant_of", category: "offer_letter" };
  const files = [{ id: 1, filename: "offer.docx", mapping }, { id: 2, filename: "handbook.docx", mapping: { action: "source_only" } }];
  t.mock.module("../src/service/onboardingSetupService.js", { exports: { addCustomField: async () => ({}) } });
  t.mock.module("../src/service/docsSetupService.js", { exports: {
    getDocsSetupMapping: async (_s, id) => { const f = files.find((x) => x.id === id);
      return { file: f, preview: { mapping: f.mapping, blocks: [{ id: "a", type: "paragraph", text: "Dear hire" }], fields: [] } }; },
    getDocsSetupMappingOptions: async () => ({ documents: [{ category: "offer_letter", title: "Offer Letter" }] }),
    getDocsSetupPreviewPdf: async () => { throw new Error("none"); }, openDocsSetupSource: async () => {}, setDocsSetupMapping: async () => ({}),
    downloadDocsSetupWord: async () => {}, replaceDocsSetupWord: async () => ({}),
  } });
  const { default: MappingStep } = await import(`${DIR}/MappingStep.jsx?t=${Math.random()}`);
  const dirty = { current: false };
  render(h(MappingStep, { session: { id: 7, files }, onSession: () => {}, dirty, mayLeave: () => !dirty.current }));
  await settle();
  fireEvent.click(screen.getByRole("button", { name: /Edit document/ }));
  assert.equal(dirty.current, false, "opening the editor is not an edit");
  const part = screen.getByLabelText("Normal text, part 1");
  part.textContent = "Dear colleague";
  fireEvent.input(part);
  fireEvent.click(screen.getByRole("button", { name: /handbook\.docx/ }));
  await settle();
  assert.equal(screen.getByLabelText("Normal text, part 1").textContent, "Dear colleague");
  t.mock.method(window, "confirm", () => true);
  fireEvent.click(screen.getByRole("button", { name: /Cancel/ }));
  fireEvent.click(screen.getByRole("button", { name: /handbook\.docx/ }));
  await settle();
  fireEvent.click(screen.getByRole("radio", { name: "Convert to a new document" }));
  assert.equal(screen.getByLabelText("Document title").value, "handbook");
  assert.ok(screen.getByRole("button", { name: "Convert to a document" }));
});

test("the loading symbol says what is loading", async () => {
  const { default: ZoikoLoader } = await import("../src/components/ZoikoLoader.jsx");
  render(h(ZoikoLoader, { size: "lg", label: "Opening your setup…" }));
  assert.match(screen.getByRole("status").textContent, /Opening your setup…/);
});

test("the wizard knows while files are uploading, so the analysis never starts without the late ones", async (t) => {
  const finish = [];
  t.mock.module("../src/service/docsSetupService.js", { exports: {
    deleteDocsSetupFile: async () => ({}), setDocsSetupFileLabel: async () => ({}),
    uploadDocsSetupFile: () => new Promise((r) => finish.push(() => r({ id: 9, files: [] }))),
  } });
  const { default: UploadStep } = await import(`${DIR}/UploadStep.jsx?t=${Math.random()}`);
  const seen = [];
  const onUploading = (v) => seen.push(v);
  render(h(UploadStep, { session: { id: 9, files: [], file_types: ["pdf"] }, onSession: () => {}, onUploading }));
  const pick = (label, name) => act(async () => { fireEvent.change(screen.getByLabelText(label, { selector: "input" }), { target: { files: [new File(["x"], name)] } }); });
  await pick("Template files", "a.pdf");
  await pick("Other documents", "b.pdf");
  assert.equal(seen.at(-1), true);
  await act(async () => { finish[0](); });
  await settle();
  assert.equal(seen.at(-1), true, "one file is still on its way");
  await act(async () => { finish[1](); });
  await settle();
  assert.equal(seen.at(-1), false);
});
