/** BUG-1: the requisition's Location is a plain text box (no dropdown arrow) that suggests locations while typing.
 * BUG-2: Quick Actions labels ("Authorization") stay inside their tile. */
import "./support/setup-jsdom.mjs";
import { test, afterEach } from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import React from "react";
import { render, screen, cleanup, fireEvent } from "@testing-library/react";

afterEach(() => cleanup());

test("suggestions match what is typed, starting matches first, never the exact value", async () => {
  const { matchSuggestions } = await import("../src/components/SuggestInput.jsx");
  const all = ["Bengaluru", "Hyderabad", "New Delhi", "bengaluru", "Delhi NCR"];
  assert.deepEqual(matchSuggestions(all, ""), ["Bengaluru", "Hyderabad", "New Delhi", "Delhi NCR"], "duplicates once");
  assert.deepEqual(matchSuggestions(all, "del"), ["Delhi NCR", "New Delhi"]);
  assert.deepEqual(matchSuggestions(all, "Hyderabad"), [], "the value already typed is not suggested again");
});

test("the location box has no list arrow and suggests existing locations while typing", async () => {
  const { default: SuggestInput } = await import(`../src/components/SuggestInput.jsx?t=${Math.random()}`);
  const seen = [];
  function Box() {
    const [v, setV] = React.useState("");
    return React.createElement(SuggestInput, { id: "req-location", value: v, onChange: (x) => { seen.push(x); setV(x); },
      suggestions: ["Bengaluru", "Hyderabad"], placeholder: "e.g. Bengaluru, India" });
  }
  render(React.createElement(Box));
  const box = screen.getByRole("combobox");
  assert.equal(box.getAttribute("list"), null, "no <datalist>: browsers draw an arrow inside such a box");
  assert.equal(document.querySelector("datalist"), null);
  fireEvent.focus(box);
  fireEvent.change(box, { target: { value: "hyd" } });
  assert.deepEqual(screen.getAllByRole("option").map((o) => o.textContent), ["Hyderabad"]);
  fireEvent.keyDown(box, { key: "ArrowDown" });
  fireEvent.keyDown(box, { key: "Enter" });
  assert.equal(box.value, "Hyderabad");
  assert.equal(screen.queryByRole("listbox"), null, "the list closes after a pick");
  fireEvent.change(box, { target: { value: "Pune" } });
  assert.equal(box.value, "Pune", "a new location can still be typed");
});

test("the requisition form uses the suggestion box, and no datalist shows an arrow anywhere", () => {
  const src = fs.readFileSync(new URL("../src/modules/zoiko-hr/recruitment/job-requisitions.jsx", import.meta.url), "utf8");
  assert.match(src, /<SuggestInput id="req-location"/);
  assert.doesNotMatch(src, /req-location-options/);
  const css = fs.readFileSync(new URL("../src/index.css", import.meta.url), "utf8");
  assert.match(css, /input\[list\]::-webkit-calendar-picker-indicator\s*\{\s*display:\s*none/);
});

test("a Quick Actions tile is wide enough for its label and wraps it inside", async () => {
  const { QuickAction } = await import("../src/modules/zoiko-hr/recruitment/ui.jsx");
  render(React.createElement(QuickAction, { label: "Authorization", onClick: () => {} }));
  const btn = screen.getByRole("button", { name: "Authorization" });
  assert.match(btn.className, /min-w-\[92px\]/);
  assert.match(btn.className, /overflow-hidden/);
  assert.match(btn.querySelector("span").className, /overflow-wrap:anywhere/);
});
