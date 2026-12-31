/** Offer documents window: this offer's letter edited on the page, and the company signature card. */
import "./support/setup-jsdom.mjs";
import { test, afterEach, mock } from "node:test";
import assert from "node:assert/strict";
import React from "react";
import { render, screen, cleanup, act, fireEvent, waitFor } from "@testing-library/react";

const calls = [];
let doc;
let signer;
let fail = null;
mock.module("../src/service/recruitmentDocumentsService.js", { namedExports: {
  getOfferLetterEdit: async () => { if (fail) throw new Error(fail); return doc; },
  saveOfferLetterEdit: async (id, blocks, version) => { calls.push(["save", id, blocks, version]); if (fail) throw new Error(fail); return { edited: true }; },
  resetOfferLetterEdit: async (id) => { calls.push(["reset", id]); return { edited: false }; },
  uploadOfferLetterEditWord: async (id, file) => { calls.push(["word", id, file.name]); return { edited: true }; },
  downloadOfferLetterEditWord: async () => ({ blob: new Blob(["x"]) }),
  getOfferLetterSigner: async () => signer,
  saveOfferLetterSigner: async (id, body) => { calls.push(["sign", id, body]); return { ...signer, has_signature: true, own_signature: true, signatory_name: body.name, signatory_title: body.title }; },
  resetOfferLetterSigner: async (id) => { calls.push(["unsign", id]); return signer; },
  getOfferLetterSignatureImage: async () => ({ blob: new Blob(["x"]) }),
} });
mock.module("../src/utils/signatureImage.js", { namedExports: { signatureFile: async (f) => { if (f.name.endsWith(".txt")) throw new Error("This picture could not be opened."); return f; } } });
const { OfferLetterPage, OfferLetterEditBar, OfferLetterSignature } = await import("../src/modules/zoiko-hr/recruitment/OfferLetterEditor.jsx");

URL.createObjectURL ||= () => "blob:x";
URL.revokeObjectURL ||= () => {};
afterEach(() => { cleanup(); calls.length = 0; fail = null; });
const h = React.createElement;
const letter = () => ({ version: "v1", edited: true, fields: [{ key: "candidate.full_name", label: "Candidate full name", value: "Asha Rao" }, { key: "employment.start_date", label: "Start date", value: "" }],
  values: { "candidate.full_name": "Asha Rao", "employment.start_date": "", "ask:bonus": "12" },
  blocks: [{ id: "a", type: "paragraph", text: "Dear {{candidate.full_name}}, start {{employment.start_date}}, bonus {{ask:bonus}}%." }, { id: "b", type: "paragraph", text: "Laptop." }] });

test("the page shows the offer's own details, saves only what was typed, and keeps the details linked", async () => {
  doc = letter();
  const done = [];
  render(h(OfferLetterPage, { offerId: 7, onDone: async (r, how) => done.push(how), onClose: () => {} }));
  const first = await screen.findByLabelText("Normal text, part 1");
  assert.equal(first.textContent, "Dear Asha Rao, start [Start date], bonus 12%.");
  const save = screen.getByRole("button", { name: "Save letter" });
  assert.equal(save.disabled, true, "nothing typed yet");
  const el = screen.getByLabelText("Normal text, part 2");
  act(() => el.focus());
  el.textContent = "Phone.";
  fireEvent.input(el);
  await act(async () => fireEvent.click(save));
  assert.deepEqual(calls[0], ["save", 7, [doc.blocks[0], { ...doc.blocks[1], text: "Phone." }], "v1"]);
  assert.deepEqual(done, ["save"]);
});

test("a failed save says why and keeps what was typed; an approved offer is warned about", async () => {
  doc = letter();
  render(h(OfferLetterPage, { offerId: 7, approved: true, onDone: async () => {}, onClose: () => {} }));
  const el = await screen.findByLabelText("Normal text, part 2");
  assert.ok(screen.getByText(/needs approval again/));
  act(() => el.focus());
  el.textContent = "Phone.";
  fireEvent.input(el);
  fail = "This letter was changed somewhere else.";
  await act(async () => fireEvent.click(screen.getByRole("button", { name: "Save letter" })));
  assert.match(screen.getByRole("alert").textContent, /changed somewhere else/);
  assert.equal(screen.getByLabelText("Normal text, part 2").textContent, "Phone.");
});

test("a letter that cannot be opened says why", async () => {
  fail = "Your offer letter is a picture";
  render(h(OfferLetterPage, { offerId: 7, onDone: async () => {}, onClose: () => {} }));
  assert.match((await screen.findByRole("alert")).textContent, /is a picture/);
});

test("Edit letter shows only to someone who may edit; an edited letter says so", () => {
  const { container, rerender } = render(h(OfferLetterEditBar, { edit: { can_edit: false, edited: false } }));
  assert.equal(container.textContent, "");
  rerender(h(OfferLetterEditBar, { edit: { can_edit: false, edited: true, edited_by_name: "Asha", company_letter_changed: true } }));
  assert.match(container.textContent, /Edited for this offer by Asha.*has changed since/);
  assert.equal(screen.queryByRole("button"), null);
});

test("any picture can be the signature; it is saved with the signatory", async () => {
  signer = { has_place: true, has_signature: false, signatory_name: "Morgan Signer", signatory_title: "Head of People" };
  const saved = [];
  render(h(OfferLetterSignature, { offerId: 7, onSaved: async (d, how) => saved.push(how) }));
  const name = await screen.findByLabelText("Signatory name");
  assert.equal(name.value, "Morgan Signer", "taken from the Company Profile");
  const save = screen.getByRole("button", { name: "Save signature" });
  assert.equal(save.disabled, true);
  const pick = screen.getByLabelText("Signature picture");
  assert.equal(pick.accept, "image/*");
  await act(async () => fireEvent.change(pick, { target: { files: [new File(["x"], "note.txt")] } }));
  assert.match(screen.getByRole("alert").textContent, /could not be opened/);
  const file = new File(["x"], "sign.bmp", { type: "image/bmp" });
  await act(async () => fireEvent.change(pick, { target: { files: [file] } }));
  fireEvent.change(name, { target: { value: "Riley Director" } });
  await act(async () => fireEvent.click(screen.getByRole("button", { name: "Save signature" })));
  assert.deepEqual(calls[0], ["sign", 7, { file, name: "Riley Director", title: "Head of People", everyLetter: false }]);
  assert.deepEqual(saved, ["save"]);
  await waitFor(() => assert.ok(screen.getByRole("button", { name: /Use the Company Profile/ })));
});

test("a letter with no place to sign says so", async () => {
  signer = { has_place: false, has_signature: true, signatory_name: "", signatory_title: "" };
  render(h(OfferLetterSignature, { offerId: 7, onSaved: async () => {} }));
  assert.ok(await screen.findByText(/no place for the company to sign/));
});
