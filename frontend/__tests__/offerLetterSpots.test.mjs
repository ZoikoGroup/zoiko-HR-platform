/** The spots of an organisation's own offer letter that no detail of the offer fills ("[Percentage]% of your base salary",
 *  "[monthly / bi-weekly]"): typed in right where the letter lists what it is missing, or set once in Recruitment Settings. */
import "./support/setup-jsdom.mjs";
import { test, afterEach } from "node:test";
import assert from "node:assert/strict";
import React from "react";
import { MemoryRouter } from "react-router-dom";
import { render, screen, cleanup, act, fireEvent } from "@testing-library/react";

afterEach(() => cleanup());
const settle = (ms = 40) => act(async () => { await new Promise((r) => setTimeout(r, ms)); });

const ITEMS = [
  { key: "employment.department", label: "Department", level: "required", where: "This offer", action: "edit_offer" },
  { key: "letter:monthly", label: "“monthly / bi-weekly” in your offer letter", level: "required", action: "letter_value",
    where: "Type it in here for this offer",
    spot: { key: "monthly-bi-weekly|paid-on-a|schedule", own: "monthly / bi-weekly", choices: ["monthly", "bi-weekly"],
      snippet: "…per year, paid on a [monthly / bi-weekly] schedule and…" } },
  { key: "letter:pct", label: "“Percentage” in your offer letter", level: "required", action: "letter_value",
    where: "Type it in here for this offer",
    spot: { key: "percentage|of-up-to|of-your", own: "Percentage", choices: [], snippet: "…bonus of up to [Percentage]% of your…" } },
];

test("the letter's spots are typed in where they are listed, choices offered, and saved together", async () => {
  const { LetterMissingDetails } = await import(`../src/modules/zoiko-hr/recruitment/offers.jsx?t=${Math.random()}`);
  const saved = [];
  const fills = [];
  render(React.createElement(MemoryRouter, null, React.createElement(LetterMissingDetails, {
    items: ITEMS, onFill: (i) => fills.push(i.key), onSaveValues: async (values, every) => { saved.push([values, every]); },
  })));
  assert.match(screen.getByTestId("offer-letter-missing-details").textContent, /these 3 details are filled in/);
  assert.ok(screen.getByRole("button", { name: "Fill in Department" }), "a detail of the offer still opens the offer form");
  assert.equal(screen.queryByRole("button", { name: /Fill in “Percentage”/ }), null, "a spot is typed in, not linked away");

  const save = screen.getByRole("button", { name: "Save and update the letter" });
  assert.equal(save.disabled, true, "nothing typed yet");
  const frequency = screen.getByLabelText(/paid on a \[monthly \/ bi-weekly\] schedule/);
  assert.deepEqual([...frequency.querySelectorAll("option")].map((o) => o.textContent), ["Choose…", "monthly", "bi-weekly", "Something else…"]);
  fireEvent.change(frequency, { target: { value: "monthly" } });
  assert.match(screen.getByRole("button", { name: /Save 1 of 2/ }).textContent, /Save 1 of 2/);
  fireEvent.change(screen.getByLabelText(/bonus of up to \[Percentage\]% of your/), { target: { value: " 10 " } });
  fireEvent.click(screen.getAllByLabelText(/Every offer letter/)[0]);
  fireEvent.click(screen.getByRole("button", { name: "Save and update the letter" }));
  await settle();
  assert.deepEqual(saved, [[{ "monthly-bi-weekly|paid-on-a|schedule": "monthly", "percentage|of-up-to|of-your": "10" },
    ["monthly-bi-weekly|paid-on-a|schedule"]]]);
});

test("“Something else” turns a choice into words of one's own", async () => {
  const { LetterMissingDetails } = await import(`../src/modules/zoiko-hr/recruitment/offers.jsx?t=${Math.random()}`);
  const saved = [];
  render(React.createElement(MemoryRouter, null, React.createElement(LetterMissingDetails, {
    items: [ITEMS[1]], onSaveValues: async (values) => { saved.push(values); },
  })));
  fireEvent.change(screen.getByLabelText(/paid on a/), { target: { value: "__other__" } });
  await settle(5);
  fireEvent.change(screen.getByLabelText(/paid on a/), { target: { value: "fortnightly" } });
  fireEvent.click(screen.getByRole("button", { name: "Save and update the letter" }));
  await settle();
  assert.deepEqual(saved, [{ "monthly-bi-weekly|paid-on-a|schedule": "fortnightly" }]);
});

test("a failed save says so and keeps what was typed", async () => {
  const { LetterMissingDetails } = await import(`../src/modules/zoiko-hr/recruitment/offers.jsx?t=${Math.random()}`);
  render(React.createElement(MemoryRouter, null, React.createElement(LetterMissingDetails, {
    items: [ITEMS[2]], onSaveValues: async () => { throw new Error("Only an organization admin or HR admin can set the words used in every offer letter."); },
  })));
  const box = screen.getByLabelText(/bonus of up to/);
  fireEvent.change(box, { target: { value: "12" } });
  fireEvent.click(screen.getByRole("button", { name: "Save and update the letter" }));
  await settle();
  assert.ok(screen.getByText(/Only an organization admin or HR admin can set the words/), "the reason is shown");
  assert.equal(screen.getByLabelText(/bonus of up to/).value, "12");
});

test("Recruitment Settings: a spot gets the same words in every letter, or goes back to each offer", async () => {
  const { LetterSpots } = await import(`../src/modules/zoiko-hr/recruitment/OfferLetterTemplateSettings.jsx?t=${Math.random()}`);
  const saved = [];
  const spots = [{ key: "a", own: "monthly / bi-weekly", choices: ["monthly", "bi-weekly"], snippet: "paid on a [monthly / bi-weekly] schedule", fixed: "" },
    { key: "b", own: "4 years", choices: ["4 years"], snippet: "vesting over [4 years] with", fixed: "4 years" }];
  render(React.createElement(LetterSpots, { spots, canEdit: true, busy: false, onSave: (s) => saved.push(s) }));
  const save = screen.getByRole("button", { name: "Save spots" });
  assert.equal(save.disabled, true, "nothing changed");
  fireEvent.change(screen.getByLabelText("How “monthly / bi-weekly” is filled"), { target: { value: "text" } });
  assert.equal(screen.getByRole("button", { name: "Save spots" }).disabled, true, "the words are still to be chosen");
  fireEvent.change(screen.getByLabelText("Words for “monthly / bi-weekly”"), { target: { value: "bi-weekly" } });
  fireEvent.change(screen.getByLabelText("How “4 years” is filled"), { target: { value: "offer" } });
  fireEvent.click(screen.getByRole("button", { name: "Save spots" }));
  assert.deepEqual(saved, [{ a: "text:bi-weekly", b: "" }]);
});
