/** HR Admin QA of 2026-12-15: employer details on an offer (BUG-1/6), the new hires menu (BUG-3), the interview note (BUG-5). */
import "./support/setup-jsdom.mjs";
import { test, afterEach } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import React from "react";
import { render, screen, cleanup, fireEvent } from "@testing-library/react";
import { withEmployerDetails, employerDetailsReport } from "../src/modules/zoiko-hr/recruitment/employerDetails.js";

const FORMATS = JSON.parse(readFileSync(new URL("./fixtures/businessFormats.json", import.meta.url), "utf-8"));
const US = { entity_country: "US", entity_id_type: "ein", entity_tax_id: "12-3456789", entity_name: "Northwind Inc", entity_address: "1 Main St",
  entity_city: "Austin", entity_region: "Texas", entity_postal_code: "78701" };
afterEach(() => cleanup());

test("the US has more than one identifier to choose from", () => {
  assert.ok(FORMATS.countries.US.ids.length > 1);
});

test("the organization's details are copied in and the message names them the country's way", () => {
  const next = withEmployerDetails({ entity_country: "IN", entity_region: "Goa", entity_postal_code: "403001" }, US, FORMATS);
  assert.deepEqual(next, US);
  const report = employerDetailsReport(next, US, FORMATS);
  assert.ok(report.filled.includes("EIN") && report.filled.includes("ZIP code"));
  assert.ok(!report.filled.includes("PIN code"));
  assert.deepEqual(report.missing, []);
});

test("what the organization has no value for is named, and another country's values never carry over", () => {
  const details = { ...US, entity_tax_id: "", entity_id_type: null, entity_postal_code: "" };
  const next = withEmployerDetails({ entity_country: "IN", entity_tax_id: "27AAPFU0939F1ZV", entity_postal_code: "403001" }, details, FORMATS);
  assert.equal(next.entity_tax_id, "");
  assert.equal(next.entity_postal_code, "");
  assert.equal(next.entity_id_type, "ein");
  assert.deepEqual(employerDetailsReport(next, details, FORMATS).missing, ["EIN", "ZIP code"]);
});

test("the ⋯ menu of a new hire opens upward at the bottom of the screen, below the button elsewhere", async () => {
  const { RowMenu } = await import("../src/modules/zoiko-hr/onboarding/new-hires.jsx");
  const height = Object.getOwnPropertyDescriptor(HTMLElement.prototype, "offsetHeight");
  Object.defineProperty(HTMLElement.prototype, "offsetHeight", { configurable: true, get: () => 300 });
  try {
    for (const [bottom, placement] of [[window.innerHeight - 20, "above"], [120, "below"]]) {
      render(React.createElement(RowMenu, { name: "Casey", items: [], onView: () => {} }));
      const button = screen.getByRole("button");
      button.getBoundingClientRect = () => ({ top: bottom - 30, bottom, left: 900, right: 930, width: 30, height: 30 });
      fireEvent.click(button);
      const menu = screen.getByRole("menu");
      assert.equal(menu.dataset.placement, placement);
      assert.equal(menu.style.visibility, "visible");
      assert.ok(parseFloat(menu.style.top) >= 0 && parseFloat(menu.style.top) + 300 <= window.innerHeight);
      cleanup();
    }
  } finally {
    if (height) Object.defineProperty(HTMLElement.prototype, "offsetHeight", height);
  }
});

test("the interview note asks for a note, not an example about another round", () => {
  const src = readFileSync(new URL("../src/modules/zoiko-hr/recruitment/InterviewResultDialog.jsx", import.meta.url), "utf8");
  assert.match(src, /Add a note for the candidate \(optional\)/);
  assert.doesNotMatch(src, /final round/i);
});
