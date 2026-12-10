/** Recruitment QA BUG-11: the Status column shows one clean status — a recorded result is a single pill, not
 *  "Completed" with a cramped second line; what is still missing is a readable note, spaced under the pill. */
import "./support/setup-jsdom.mjs";
import { test, afterEach } from "node:test";
import assert from "node:assert/strict";
import React from "react";
import { render, screen, cleanup, fireEvent } from "@testing-library/react";

afterEach(() => cleanup());
const h = React.createElement;

const mocked = new WeakSet();
async function cell(t, iv, extra = {}) {
  if (!mocked.has(t)) { mocked.add(t); mock(t); }
  const { StatusCell } = await import(`../src/modules/zoiko-hr/recruitment/interviews.jsx?t=${Math.random()}`);
  return render(h(StatusCell, { iv, ...extra })).container;
}
function mock(t) {
  t.mock.module("react-router-dom", { exports: { NavLink: ({ children }) => h("a", null, typeof children === "function" ? children({ isActive: false }) : children) } });
  t.mock.module("../src/components/HRPage.jsx", { exports: { default: ({ children }) => h("div", null, children) } });
}

test("a cleared interview is one pill: Cleared (no Completed + small text underneath)", async (t) => {
  const box = await cell(t, { status: "completed", result: "cleared" });
  assert.equal(box.textContent, "Cleared");
  assert.equal(box.querySelectorAll(".rounded-full").length, 1);
  assert.match(box.firstChild.getAttribute("title"), /Completed: interview cleared/);
  assert.ok(box.querySelector("svg"), "with an icon");
});

test("a rejected candidate reads Rejected", async (t) => {
  const box = await cell(t, { status: "completed", result: "rejected" });
  assert.equal(box.textContent, "Rejected");
});

test("completed without a result offers Record result, spaced under the pill in readable text", async (t) => {
  let opened = 0;
  const box = await cell(t, { status: "completed" }, { onRecord: () => { opened += 1; } });
  assert.match(box.firstChild.className, /gap-1\.5/);
  const btn = screen.getByRole("button", { name: "Record result" });
  assert.match(btn.className, /text-xs/);
  assert.match(btn.className, /whitespace-nowrap/);
  fireEvent.click(btn);
  assert.equal(opened, 1);
});

test("feedback still to come is a note; a plain scheduled interview is just its pill", async (t) => {
  let box = await cell(t, { status: "scheduled" }, { pendingFeedback: true });
  assert.match(box.textContent, /Feedback pending/);
  cleanup();
  box = await cell(t, { status: "scheduled" }, { pendingFeedback: false });
  assert.equal(box.textContent, "Scheduled");
});
