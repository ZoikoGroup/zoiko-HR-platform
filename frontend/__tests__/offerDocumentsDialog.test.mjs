/** Offer documents dialog, HR Admin BUG-4 (send waits for missing details), BUG-8 (history told apart) and BUG-9 (spot boxes). */
import "./support/setup-jsdom.mjs";
import { test, afterEach } from "node:test";
import assert from "node:assert/strict";
import React from "react";
import { MemoryRouter } from "react-router-dom";
import { render, screen, cleanup } from "@testing-library/react";

afterEach(() => cleanup());
const load = () => import("../src/modules/zoiko-hr/recruitment/offers.jsx");

test("BUG-4: a required detail that is missing stops sending and is named; a recommended one does not", async () => {
  const { missingToSend } = await load();
  const deadline = { key: "offer.response_deadline", level: "required", label: "Response deadline (the date on this offer has passed)" };
  assert.match(missingToSend({ missing_details: [deadline] }), /Response deadline/);
  assert.match(missingToSend({ missing_details: [deadline, { level: "required", label: "Department" }] }), /2 required details/);
  assert.equal(missingToSend({ missing_details: [{ level: "recommended", label: "Website" }] }), "");
  assert.equal(missingToSend(null), "");
});

test("BUG-8: each letter in the history has its version, date and time, and number", async () => {
  const { OfferDocumentHistory } = await load();
  const doc = (id, at, status) => ({ id, title: "Unconditional employment offer letter", created_at: at, status, document_number: `TA-2026-00000${id}` });
  render(React.createElement(OfferDocumentHistory, { documents: [
    doc(3, "2026-12-28T09:15:00", "RENDERED_DRAFT"), doc(2, "2026-12-28T08:00:00Z", "CANCELLED"), doc(1, "2026-12-27T08:00:00", "CANCELLED")] }));
  const rows = screen.getAllByRole("listitem").map((li) => li.textContent);
  assert.match(rows[0], /Version 3 \(latest\).*Created 28 Dec 2026, \d{2}:\d{2} [AP]M.*TA-2026-000003.*Draft/);
  assert.match(rows[1], /Version 2Created/);
  assert.match(rows[2], /Version 1Created .*TA-2026-000001/);
  assert.equal(new Set(rows).size, 3);
});

test("BUG-3 and BUG-9: the box is named, shows what is already filled and gives an example", async () => {
  const { LetterMissingDetails } = await load();
  render(React.createElement(MemoryRouter, null, React.createElement(LetterMissingDetails, { onSaveValues: async () => {}, items: [
    { key: "letter:w", label: "w", level: "required", action: "letter_value", spot: { key: "w", own: "Working Days and Timings", choices: [],
      snippet: "Working hours: 40 hours, [Working Days and Timings]", example: "Monday to Friday, 9 AM to 6 PM" } }] })));
  const box = screen.getByLabelText(/^Working days and timings/);
  assert.equal(box.placeholder, "Example: Monday to Friday, 9 AM to 6 PM");
  assert.match(screen.getByTestId("offer-letter-spot-fields").textContent, /Working hours: 40 hours, \[Working Days and Timings\]/);
});

test("missing signatory details are filled in on the card, only by people who may sign", async () => {
  const { signerHere } = await load();
  const items = [{ key: "employer.signatory_name", href: "/x", action: null }, { key: "offer.salary", action: "edit_offer" }];
  assert.equal(signerHere(items, true)[0].action, "letter_signer");
  assert.equal(signerHere(items, true)[1].action, "edit_offer");
  assert.deepEqual(signerHere(items, false), items);
});
