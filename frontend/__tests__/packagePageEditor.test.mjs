/** Onboarding documents on the Word-like page: every standard document comes back unchanged, and what is typed, added, moved or
 *  removed on the page is what is saved (sections, notices, signature rows, questions and the new hire's own details included). */
import "./support/setup-jsdom.mjs";
import { test, afterEach } from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import React from "react";
import { render, screen, cleanup, act, fireEvent } from "@testing-library/react";
import WordEditor from "../src/modules/zoiko-hr/onboarding/docs-setup/WordEditor.jsx";
import { outline, toPackageBlocks, toPackageRows } from "../src/modules/zoiko-hr/onboarding/docs-setup/packageRows.js";

afterEach(cleanup);
const SEEDS = new URL("../../backend/app/modules/doc_templates/seeds/content/HR-PKG/", import.meta.url);
const BLOCKS = [
  { type: "toc", entries: [[1, "Start"], [2, "Pay"], ["", "Signatures"]] },
  { type: "paragraph", text: "Dear {{worker.full_name}}, your pay is {{employment.base_pay}}." },
  { type: "section", num: "1", title: "Start", anchor: "cl1", items: ["You start soon.", { type: "list", style: "bullet", items: ["One", "Two"] }, "You work **hard**."] },
  { type: "section", num: "2", title: "Pay", anchor: "cl2", items: ["We pay monthly.", { type: "paragraph", text: "Bonus {{bonus}}.", include_when: { field: "bonus", op: "present" } }] },
  { type: "notice", items: ["Send this back in 48 hours."] },
  { type: "list", style: "bullet", items_from: "role.duties" },
  { type: "table", columns: ["A", "B"], rows: [["1", ""]], widths: [0.3, 0.7], compact: true },
  { type: "kv", rows: [["Role", "{{role.title}}"]], optional: ["{{role.title}}"] },
  { type: "checks", label: "Do you agree?", options: ["Yes", "No"] },
  { type: "anchor", name: "signatures" },
  { type: "signature_block", rows: [["For Acme", "Riley", "Director", ""]], statement: "Agreed." },
];
const FIELDS = [["worker.full_name", "Full name"], ["employment.base_pay", "Pay"], ["role.title", "Job title"], ["bonus", "Bonus"]].map(([key, label]) => ({ key, label }));
const VALUES = { "worker.full_name": "Ann Lee", "role.title": "Engineer", "role.duties": ["Build things", "Test things"] };
function mount({ values = VALUES, blocks = BLOCKS, ...props } = {}) {
  const ref = React.createRef();
  const shown = values && Object.fromEntries(Object.entries(values).filter(([, v]) => typeof v === "string"));
  const draw = (more) => React.createElement(WordEditor, { ref, blocks, fields: FIELDS, shown, pkg: { values, form: () => "OPTIONS", ...props.pkg }, readOnly: props.readOnly, ...more });
  const view = render(draw());
  return { blocks: () => ref.current.blocks(), again: (more) => view.rerender(draw(more)) };
}
const focus = (label) => { const el = screen.getByLabelText(label); act(() => el.focus()); return el; };
const type = (el, text) => { el.textContent = text; fireEvent.input(el); };
const caret = (node, at) => { const r = document.createRange(); r.setStart(node, at); r.collapse(true); const s = window.getSelection(); s.removeAllRanges(); s.addRange(r); };
const press = (name) => fireEvent.click(screen.getByRole("button", { name }));
const label = (text) => [...document.querySelectorAll("[contenteditable]")].find((n) => n.textContent.trim() === text || (text.length > 8 && n.textContent.includes(text))).getAttribute("aria-label");

test("every standard document comes back exactly as it was when nothing is changed", () => {
  let seen = 0;
  const walk = (dir) => {
    for (const e of fs.readdirSync(dir, { withFileTypes: true })) {
      const at = new URL(e.name + (e.isDirectory() ? "/" : ""), dir);
      if (e.isDirectory()) { walk(at); continue; }
      const json = JSON.parse(fs.readFileSync(at, "utf8"));
      for (const blocks of [json.content, json.blocks].filter(Array.isArray)) { assert.deepEqual(toPackageBlocks(toPackageRows(blocks)), blocks, e.name); seen += 1; }
    }
  };
  walk(SEEDS);
  assert.ok(seen >= 10, `${seen} documents checked`);
  assert.deepEqual(mount().blocks(), BLOCKS);
});

test("the page reads as this new hire's document and shows what is missing", () => {
  const { again } = mount();
  const [name, pay] = document.querySelectorAll("[data-field]");
  assert.equal(name.textContent, "Ann Lee");
  assert.equal(pay.textContent, "[Pay]");
  assert.ok(pay.hasAttribute("data-missing"));
  assert.match(document.body.textContent, /1\.1You start soon\..*1\.2You work hard\..*2\.1We pay monthly\./s);
  assert.match(document.body.textContent, /Build things.*Test things/s);
  assert.match(document.body.textContent, /Not printed for this new hire: Bonus is empty/);
  again({ shown: { "worker.full_name": "Ann Lee", "employment.base_pay": "GBP 45,000" } });       // typed under Missing details
  assert.equal(document.querySelectorAll("[data-field]")[1].textContent, "GBP 45,000");
  assert.ok(!document.querySelectorAll("[data-field]")[1].hasAttribute("data-missing"));
});

test("typing in a section, Enter for a new sub-clause, and settings stay", () => {
  const { blocks } = mount();
  const el = focus(label("You start soon."));
  type(el, "You start on Monday.");
  caret(el.firstChild, el.textContent.length);
  fireEvent.keyDown(el, { key: "Enter" });
  type(document.activeElement, "Bring your passport.");
  assert.deepEqual(blocks()[2], { ...BLOCKS[2], items: ["You start on Monday.", "Bring your passport.", ...BLOCKS[2].items.slice(1)] });
  assert.deepEqual(blocks().filter((_, i) => i !== 2), BLOCKS.filter((_, i) => i !== 2));
  press("Undo (Ctrl+Z)"); press("Undo (Ctrl+Z)"); press("Undo (Ctrl+Z)");
  assert.deepEqual(blocks(), BLOCKS);
});

test("a renamed section is renamed in the contents; a new one is added; removing one takes its text along", () => {
  const { blocks } = mount();
  type(focus(label("Pay")), "Your pay");
  assert.deepEqual(blocks()[0].entries, [[1, "Start"], ["2", "Your pay"], ["", "Signatures"]]);
  assert.equal(blocks()[3].title, "Your pay");
  focus(label("We pay monthly."));
  press("Add a paragraph below");
  type(document.activeElement, "Leave");
  fireEvent.change(screen.getByLabelText("Text style"), { target: { value: "sec" } });
  assert.equal(blocks()[4].title, "Leave");
  assert.equal(blocks()[4].num, "3");
  assert.deepEqual(blocks()[0].entries.map((e) => String(e[0])), ["1", "2", "3", ""]);
  focus(label("Start"));
  press("Remove this section");
  assert.deepEqual(blocks().filter((b) => b.type === "section").map((b) => b.title), ["Your pay", "Leave"]);
});

test("a section moves with everything in it", () => {
  const { blocks } = mount();
  focus(label("Pay"));
  press("Move up");
  assert.deepEqual(blocks().filter((b) => b.type === "section"), [BLOCKS[3], BLOCKS[2]]);
  press("Move down");
  assert.deepEqual(blocks().slice(1), BLOCKS.slice(1));
});

test("signature rows, questions and tables are typed on in place", () => {
  const { blocks } = mount();
  type(screen.getByLabelText(/^Signer 1 name/), "Sam Patel");
  type(screen.getByLabelText(/^Choice 2/), "Not now");
  type(screen.getByLabelText("Table row 2 column 2"), "Filled");
  assert.deepEqual(blocks()[10].rows, [["For Acme", "Sam Patel", "Director", ""]]);
  assert.deepEqual(blocks()[8].options, ["Yes", "Not now"]);
  assert.deepEqual(blocks()[6], { ...BLOCKS[6], rows: [["1", "Filled"]] });
  fireEvent.click(screen.getAllByRole("button", { name: "More options" })[0]);
  assert.match(document.body.textContent, /OPTIONS/);
});

test("wording that comes from the role can be typed over", () => {
  const { blocks } = mount();
  press("Type over this wording");
  assert.deepEqual(blocks()[5], { type: "list", style: "bullet", items: ["Build things", "Test things"] });
});

test("a notice stays one notice, and a table added in it goes below it", () => {
  const { blocks } = mount();
  const el = focus(label("Send this back"));
  caret(el.firstChild, el.textContent.length);
  fireEvent.keyDown(el, { key: "Enter" });
  type(document.activeElement, "Keep a copy.");
  press("Add a table below");
  assert.deepEqual(blocks()[4], { type: "notice", items: ["Send this back in 48 hours.", "Keep a copy."] });
  assert.equal(blocks()[5].type, "table");
});

test("the document of every new hire keeps its signature part; a sent one is only read", () => {
  mount({ values: null, pkg: { lockSignature: true } });
  assert.equal(screen.getByLabelText(/^Signer 1 name/).getAttribute("contenteditable"), "false");
  assert.equal(document.querySelector("[data-field]").textContent, "Full name", "details show their name");
  assert.match(document.body.textContent, /Printed only when Bonus is filled in/);
  cleanup();
  mount({ readOnly: true });
  assert.equal(screen.queryByRole("toolbar"), null);
  assert.equal(document.querySelectorAll('[contenteditable="true"]').length, 0);
});

test("sub-clause numbers follow the section number", () => {
  const rows = toPackageRows(BLOCKS);
  assert.deepEqual(outline(rows).map((o) => o.label).filter(Boolean), ["1.1", "1.2", "2.1"]);
});

test("empty boxes of a form are marked, and choosing one puts the caret on the line under its label", () => {
  const ref = React.createRef();
  const blocks = [{ type: "table", columns: ["Full name<br/>Ann Lee", "Preferred name"], rows: [["City", "____"]] }];
  render(React.createElement(WordEditor, { ref, blocks, fields: FIELDS, shown: {}, pkg: { values: {}, emptyBoxes: ["Preferred name", "City"], form: () => null } }));
  assert.deepEqual(ref.current.openBoxes(), ["Preferred name", "City"]);
  assert.equal(document.querySelectorAll("[data-open-box]").length, 2);
  act(() => ref.current.goToBox("Preferred name"));
  const box = screen.getByLabelText("Table row 1 column 2");
  assert.equal(document.activeElement, box);
  assert.equal(box.innerHTML.replace(/<br\/?>/g, "|"), "Preferred name||");
  box.innerHTML = "Preferred name<br>Annie<br>";
  fireEvent.input(box);
  assert.deepEqual(ref.current.openBoxes(), ["City"]);
  assert.equal(document.querySelectorAll("[data-open-box]").length, 1);
  assert.deepEqual(ref.current.blocks(), [{ type: "table", columns: ["Full name<br/>Ann Lee", "Preferred name<br/>Annie"], rows: [["City", "____"]] }]);
});
