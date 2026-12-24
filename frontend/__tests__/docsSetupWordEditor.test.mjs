/** The Word-like editor of Set up with AI › Preview & edit: what is shown and typed becomes the same blocks again, and every
 *  tool (style, alignment, lists, tables, page breaks, details, undo) changes the document as it says. */
import "./support/setup-jsdom.mjs";
import { test, afterEach } from "node:test";
import assert from "node:assert/strict";
import React from "react";
import { render, screen, cleanup, act, fireEvent } from "@testing-library/react";
import WordEditor, { fromDom, toBlocks, toRows } from "../src/modules/zoiko-hr/onboarding/docs-setup/WordEditor.jsx";

afterEach(cleanup);
const BLOCKS = [
  { id: "u1", type: "heading", level: 1, style: "center", text: "Offer letter" },
  { id: "u2", type: "paragraph", text: "Dear **{{worker.full_name}}**,<br/>welcome & <hello>." },
  { id: "u3", type: "list", style: "bullet", items: ["One", "Two"] },
  { id: "u4", type: "table", columns: ["Part", "Amount"], rows: [["Basic", "100"]] },
  { id: "u5", type: "page_break" },
  { id: "u6", type: "paragraph", text: "The end." },
];
function mount(blocks = BLOCKS) {
  const ref = React.createRef();
  const seen = { dirty: false, saved: 0 };
  render(React.createElement(WordEditor, { ref, blocks, onDirty: (v) => { seen.dirty = v; }, onSave: () => { seen.saved += 1; },
    fields: [{ key: "worker.full_name", label: "New hire's name" }, { key: "employment.start_date", label: "Start date" }] }));
  return { blocks: () => ref.current.blocks(), seen };
}
const focus = (label) => { const el = screen.getByLabelText(label); act(() => el.focus()); return el; };
const type = (el, text) => { el.textContent = text; fireEvent.input(el); };
const caret = (node, at) => { const r = document.createRange(); r.setStart(node, at); r.collapse(true); const s = window.getSelection(); s.removeAllRanges(); s.addRange(r); };
const press = (name) => fireEvent.click(screen.getByRole("button", { name }));

test("a document that is only opened comes back unchanged", () => {
  assert.deepEqual(toBlocks(toRows(BLOCKS)), BLOCKS);
  const { blocks, seen } = mount();
  assert.deepEqual(blocks(), BLOCKS);
  assert.equal(seen.dirty, false);
  assert.ok(document.querySelector("[data-field]")?.textContent === "New hire's name", "a detail shows its name, not its code");
  assert.ok(screen.getByText(/welcome & <hello>/), "text is never read as HTML");
});

test("bold, new lines and details are read back from the page", () => {
  const el = document.createElement("div");
  el.innerHTML = 'Dear <b>all <span data-field="worker.full_name">Name</span></b><br>next <span style="font-weight: bold">x</span><br>';
  assert.equal(fromDom(el), "Dear **all {{worker.full_name}}**<br/>next **x**");
  assert.equal(fromDom(el, false), "Dear all {{worker.full_name}}<br/>next x");
});

test("typing changes that part only and can be undone", () => {
  const { blocks, seen } = mount();
  type(focus("Normal text, part 7"), "The very end.");
  assert.equal(seen.dirty, true);
  assert.deepEqual(blocks(), [...BLOCKS.slice(0, 5), { ...BLOCKS[5], text: "The very end." }]);
  press("Undo (Ctrl+Z)");
  assert.deepEqual(blocks(), BLOCKS);
  assert.equal(screen.getByLabelText("Normal text, part 7").textContent, "The end.");
  press("Redo (Ctrl+Y)");
  assert.equal(blocks()[5].text, "The very end.");
});

test("Enter splits a paragraph, Backspace joins it again, Ctrl+S saves", () => {
  const { blocks, seen } = mount();
  const el = focus("Normal text, part 7");
  caret(el.firstChild, 4);
  fireEvent.keyDown(el, { key: "Enter" });
  assert.deepEqual(blocks().slice(5).map((b) => b.text), ["The ", "end."]);
  const next = screen.getByLabelText("Normal text, part 8");
  assert.equal(document.activeElement, next);
  caret(next.firstChild, 0);
  fireEvent.keyDown(next, { key: "Backspace" });
  assert.deepEqual(blocks(), BLOCKS);
  fireEvent.keyDown(screen.getByLabelText("Normal text, part 7"), { key: "s", ctrlKey: true });
  assert.equal(seen.saved, 1);
});

test("style and alignment, and a paragraph joins the list beside it", () => {
  const { blocks } = mount([BLOCKS[2], BLOCKS[5]]);
  focus("Normal text, part 3");
  press("Align right");
  assert.equal(blocks()[1].style, "right");
  fireEvent.change(screen.getByLabelText("Text style"), { target: { value: "h2" } });
  assert.deepEqual(blocks()[1], { type: "heading", id: "u6", level: 2, text: "The end.", style: "right" });
  fireEvent.change(screen.getByLabelText("Text style"), { target: { value: "bullet" } });
  assert.deepEqual(blocks(), [{ ...BLOCKS[2], items: ["One", "Two", "The end."] }]);
});

test("table rows and columns are added, typed in and removed", () => {
  const { blocks } = mount();
  focus("Table row 2 column 1");
  press("Add row");
  type(screen.getByLabelText("Table row 3 column 1"), "Bonus");
  press("Add column");
  assert.deepEqual([blocks()[3].columns, blocks()[3].rows], [["Part", "", "Amount"], [["Basic", "", "100"], ["Bonus", "", ""]]]);
  press("Remove column");
  press("Remove row");
  assert.equal(blocks()[3].rows.length, 1);
  press("Remove the table");
  assert.equal(blocks().some((b) => b.type === "table"), false);
});

test("a detail is inserted, parts are moved and removed, a table and a new page are added", () => {
  const { blocks } = mount([BLOCKS[0], BLOCKS[5]]);
  const el = focus("Normal text, part 2");
  caret(el.firstChild, 8);
  fireEvent.change(screen.getByLabelText("Insert a detail"), { target: { value: "employment.start_date" } });
  assert.equal(blocks()[1].text.trim(), "The end.{{employment.start_date}}");
  press("Move up");
  assert.deepEqual(blocks().map((b) => b.id), ["u6", "u1"]);
  press("Start a new page below");
  press("Add a table below");
  assert.deepEqual(blocks().map((b) => b.type), ["paragraph", "table", "page_break", "heading"]);
  press("Remove the table");
  assert.deepEqual(blocks().map((b) => b.type), ["paragraph", "page_break", "heading"]);
});
