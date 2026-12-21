/**
 * __tests__/answerTextTables.test.mjs
 * ------------------------------------
 * M7.4: a report answer with more than three rows comes as a simple "| a | b |" table and is drawn as a table, still as
 * React elements (no HTML from the answer text). Read aloud, a row is its cells, not pipes.
 */
import "./support/setup-jsdom.mjs";
import { test } from "node:test";
import assert from "node:assert/strict";
import React from "react";
import { render, screen, cleanup } from "@testing-library/react";

const { default: AnswerText } = await import("../src/modules/shared-layers/assistant/AnswerText.jsx");
const { speakableText } = await import("../src/modules/shared-layers/assistant/useVoice.js");

const REPORT = [
  "Joining this month (4):",
  "| Name | Position | Joins |",
  "|---|---|---|",
  "| Nina New | Designer | 18 Dec |",
  "| Ravi Rao | **QA** | 19 Dec |",
  "| Ana Lee | Analyst | 20 Dec |",
  "| Tom Cruz | <img src=x onerror=alert(1)> | 21 Dec |",
  "…and 2 more on the screen.",
].join("\n");

test("a pipe table is drawn as a table with a header and rows", (t) => {
  t.after(cleanup);
  const { container } = render(React.createElement(AnswerText, { text: REPORT }));
  const table = container.querySelector("table");
  assert.ok(table);
  assert.deepEqual([...table.querySelectorAll("th")].map((th) => th.textContent), ["Name", "Position", "Joins"]);
  assert.equal(table.querySelectorAll("tbody tr").length, 4);
  assert.ok(screen.getByText("Joining this month (4):"));
  assert.ok(screen.getByText("…and 2 more on the screen."));
  assert.equal(table.querySelector("strong").textContent, "QA");                       // bold still works in a cell
  assert.equal(container.querySelector("img"), null);                                 // text, never markup
  assert.ok(screen.getByText("<img src=x onerror=alert(1)>"));
});

test("a line with pipes but no rule under it stays text", (t) => {
  t.after(cleanup);
  const { container } = render(React.createElement(AnswerText, { text: "Use | to separate\n| not a table |\nthanks" }));
  assert.equal(container.querySelector("table"), null);
  assert.match(container.textContent, /\| not a table \|/);
});

test("lists and paragraphs are unchanged", (t) => {
  t.after(cleanup);
  const { container } = render(React.createElement(AnswerText, { text: "Leaving this month (2):\n- Sam, 21 Dec\n- Tara, 26 Dec" }));
  assert.equal(container.querySelector("table"), null);
  assert.equal(container.querySelectorAll("li").length, 2);
});

test("read aloud, a table row is its cells and the rule line is dropped", () => {
  const spoken = speakableText(REPORT);
  assert.doesNotMatch(spoken, /\||---/);
  assert.match(spoken, /Name, Position, Joins/);
  assert.match(spoken, /Nina New, Designer, 18 Dec/);
});
