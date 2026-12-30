/** Recruitment › Settings › "Your offer letter": upload a sample, confirm the details found in it, use it for every offer. */
import "./support/setup-jsdom.mjs";
import { test, afterEach } from "node:test";
import assert from "node:assert/strict";
import React from "react";
import { render, screen, cleanup, act, fireEvent } from "@testing-library/react";

afterEach(() => cleanup());
const settle = (ms = 40) => act(async () => { await new Promise((r) => setTimeout(r, ms)); });

const OPTIONS = [
  { key: "candidate.full_name", label: "Candidate full name", group: "Candidate" },
  { key: "employment.position_title", label: "Position title", group: "Offer" },
  { key: "employment.start_date", label: "Start date", group: "Offer" },
  { key: "__remove__", label: "Remove this text (the letterhead prints it)", group: "Other" },
];
const DRAFT = {
  name: "Internship offer", filename: "Internship offer.docx", uploaded_at: "2026-12-01T10:00:00", warnings: [],
  mappings: [{ id: "a", text: "Satti Harish Reddy", field: "candidate.full_name", why: "The name after “Dear”." },
    { id: "b", text: "AI/ML Intern", field: "employment.position_title", why: "" }],
};

async function mount(t, initial) {
  const calls = [];
  let current = initial;
  const respond = (next) => { current = next; return next; };
  t.mock.module("../src/service/offerLetterTemplateService.js", { exports: {
    getOfferLetterTemplate: async () => current,
    uploadOfferLetterSample: async (file) => { calls.push(["upload", file.name]); return respond({ ...current, draft: DRAFT }); },
    saveOfferLetterMappings: async (m) => { calls.push(["save", m]); return respond({ ...current, draft: { ...current.draft, mappings: m } }); },
    previewOfferLetterTemplate: async (which) => { calls.push(["preview", which]); return { html: "<p>[Candidate full name]</p>" }; },
    activateOfferLetterTemplate: async () => { calls.push(["activate"]);
      return respond({ ...current, draft: null, active: { name: "Internship offer", filename: "Internship offer.docx", activated_at: "2026-12-01T10:05:00", fields: [{ key: "candidate.full_name", label: "Candidate full name" }] } }); },
    editOfferLetterTemplate: async () => { calls.push(["edit"]); return respond({ ...current, draft: { ...DRAFT, word: "edited" } }); },
    stopOfferLetterTemplate: async () => { calls.push(["stop"]); return respond({ ...current, active: null }); },
    discardOfferLetterDraft: async () => { calls.push(["discard"]); return respond({ ...current, draft: null }); },
    getOfferLetterDocument: async () => { calls.push(["document"]); return { version: "v1", blocks: [{ type: "paragraph", id: "p1", text: "Dear [NAME]," }] }; },
    saveOfferLetterDocument: async (blocks, version) => { calls.push(["document-save", blocks, version]); return respond({ ...current, draft: { ...current.draft, word: "edited" } }); },
    replaceOfferLetterWord: async (file) => { calls.push(["document-replace", file.name]); return respond({ ...current, draft: { ...current.draft, word: "replaced" } }); },
    restoreOfferLetterUpload: async () => { calls.push(["restore"]); return respond({ ...current, draft: { ...current.draft, word: "converted" } }); },
    downloadOfferLetterWord: async (name) => { calls.push(["download", name]); },
    saveOfferLetterSpots: async (spots) => { calls.push(["spots", spots]);
      return respond({ ...current, active: { ...current.active, spots: current.active.spots.map((sp) => (sp.key in spots ? { ...sp, fixed: spots[sp.key].replace(/^text:/, "") } : sp)) } }); },
  } });
  t.mock.module("../src/components/documents/SandboxedHtmlPreview.jsx", { exports: {
    default: ({ html }) => React.createElement("div", { "data-testid": "preview" }, html) } });
  const { default: Section } = await import(`../src/modules/zoiko-hr/recruitment/OfferLetterTemplateSettings.jsx?t=${Math.random()}`);
  render(React.createElement(Section));
  await settle();
  return calls;
}

const EMPTY = { can_edit: true, active: null, draft: null, field_options: OPTIONS };

test("upload a sample: the details found are listed with the suggested fields", async (t) => {
  const calls = await mount(t, EMPTY);
  assert.ok(screen.getByText("Not set up"));
  const file = new File(["x"], "Internship offer.docx");
  fireEvent.change(screen.getByLabelText("Offer letter file"), { target: { files: [file] } });
  await settle();
  assert.deepEqual(calls, [["upload", "Internship offer.docx"], ["preview", "draft"]], "the letter is shown straight away");
  assert.ok(screen.getByTestId("preview"));
  fireEvent.click(screen.getByRole("tab", { name: /Details filled in/ }));
  await settle();
  assert.ok(screen.getByText("“Satti Harish Reddy”"));
  assert.equal(screen.getByLabelText("Fill “Satti Harish Reddy” with").value, "candidate.full_name");
  assert.match(screen.getByRole("status").textContent, /ready to check/);
});

test("changes are saved before the letter is used, and the letter in use can be stopped", async (t) => {
  const calls = await mount(t, { ...EMPTY, draft: DRAFT });
  fireEvent.click(screen.getByRole("tab", { name: /Details filled in/ }));
  await settle();
  fireEvent.change(screen.getByLabelText("Fill “AI/ML Intern” with"), { target: { value: "" } });   // keep as written
  fireEvent.change(screen.getByLabelText("Text in your letter to replace"), { target: { value: "March 2, 2026" } });
  fireEvent.change(screen.getByLabelText("Fill it with"), { target: { value: "employment.start_date" } });
  fireEvent.click(screen.getByText("Add"));
  assert.ok(screen.getByText("Changes not saved yet"));
  fireEvent.click(screen.getByText("Use this letter"));
  await settle();
  const saved = calls.find((c) => c[0] === "save")[1];
  assert.deepEqual(saved.map((m) => [m.text, m.field]),
    [["Satti Harish Reddy", "candidate.full_name"], ["AI/ML Intern", ""], ["March 2, 2026", "employment.start_date"]]);
  assert.deepEqual(calls.map((c) => c[0]).slice(-2), ["save", "activate"]);
  assert.ok(screen.getByText("In use"));

  t.mock.method(window, "confirm", () => true);
  fireEvent.click(screen.getByText("Stop using"));
  await settle();
  assert.equal(calls.at(-1)[0], "stop");
  assert.ok(screen.getByText("Not set up"));
});

test("the preview shows where the details go", async (t) => {
  const calls = await mount(t, { ...EMPTY, draft: DRAFT });
  assert.deepEqual(calls.at(-1), ["preview", "draft"], "without a click");
  assert.match(screen.getByTestId("preview").textContent, /\[Candidate full name\]/);
});

test("people who cannot edit see the letter but no upload or changes", async (t) => {
  await mount(t, { ...EMPTY, can_edit: false });
  assert.equal(screen.queryByLabelText("Offer letter file"), null);
  assert.ok(screen.getByText(/Only an organization admin or HR admin/));
});

test("the letter is a Word document: edited on the page, or in Word and uploaded again", async (t) => {
  const calls = await mount(t, { ...EMPTY, draft: { ...DRAFT, word: "converted" } });
  fireEvent.click(screen.getByRole("button", { name: "Edit letter" }));
  await settle();
  const save = screen.getByRole("button", { name: "Save letter" });
  assert.equal(save.disabled, true, "nothing to save yet");
  assert.equal(screen.queryByRole("button", { name: "Use this letter" }), null, "not while edits are open");
  const line = screen.getByLabelText("Normal text, part 1");
  line.textContent = "Hello [NAME],";
  fireEvent.input(line);
  await settle();
  fireEvent.click(save);
  await settle();
  const [, blocks, version] = calls.find((c) => c[0] === "document-save");
  assert.equal(blocks[0].text, "Hello [NAME],");
  assert.equal(version, "v1");
  assert.deepEqual(calls.at(-1), ["preview", "draft"], "the saved letter is shown again");
  fireEvent.click(screen.getByRole("button", { name: "Download Word" }));
  await settle();
  assert.deepEqual(calls.at(-1), ["download", "Internship offer.docx"]);
  fireEvent.change(screen.getByLabelText("Edited Word file"), { target: { files: [new File(["x"], "edited.docx")] } });
  await settle();
  assert.deepEqual(calls.at(-2), ["document-replace", "edited.docx"]);
  window.confirm = () => true;
  fireEvent.click(screen.getByRole("button", { name: "Undo all edits" }));
  await settle();
  assert.deepEqual(calls.at(-2), ["restore"]);
});

test("a picture of a letter cannot be edited, and says what to do", async (t) => {
  await mount(t, { ...EMPTY, draft: { ...DRAFT, word: "none" } });
  assert.ok(screen.getByText(/upload the letter as a PDF or Word file/));
  assert.equal(screen.queryByRole("button", { name: "Edit letter" }), null);
});

test("the letter in use opens in the editor with one click, and Cancel leaves it as it was", async (t) => {
  const active = { name: "Internship offer", filename: "Internship offer.docx", activated_at: "2026-12-01T10:05:00", fields: [] };
  const calls = await mount(t, { ...EMPTY, active });
  fireEvent.click(screen.getByRole("button", { name: "Edit letter" }));
  await settle();
  assert.deepEqual(calls, [["edit"], ["document"]]);
  assert.ok(screen.getByRole("button", { name: "Save letter" }));
  fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
  await settle();
  assert.deepEqual(calls.at(-1), ["discard"]);
  assert.ok(screen.getByLabelText("Offer letter file"));
  assert.ok(screen.getByText("In use"));
});

test("what is missing from the Company Profile is said once, with a link", async (t) => {
  const company = { logos_found: 1, has_logo: false, profile_href: "/profile", details: [
    { field: "employer.phone", label: "Company phone", sample: "+1 555", value: "", missing: true },
    { field: "employer.legal_name", label: "Legal name", sample: "Acme Ltd", value: "Zoiko", missing: false }] };
  await mount(t, { ...EMPTY, draft: { ...DRAFT, company } });
  assert.ok(screen.getByText(/Missing from your Company Profile: logo, company phone\./));
  assert.equal(screen.getByRole("link", { name: "Add them" }).getAttribute("href"), "/profile");
});
