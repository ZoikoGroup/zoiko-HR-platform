// Onboarding Settings audit (2026-12-21): the frontend halves of the fixes.
import "./support/setup-jsdom.mjs";
import { test, afterEach } from "node:test";
import assert from "node:assert/strict";
import { cleanup } from "@testing-library/react";

afterEach(() => cleanup());

test("the terms card sends only what changed, so wording saved elsewhere since is never overwritten (H3)", async () => {
  const { changedOfferPackageValues } = await import("../src/modules/zoiko-hr/onboarding/OfferPackageSettings.jsx");
  const loaded = { form: { response_days: 7, leave_entitlement: "", legal_name: "Acme" },
    clauses: { nda: { text: "", not_applicable: false, counsel_reference: "" }, ipr: { text: "Old", not_applicable: false, counsel_reference: "" } } };
  // nothing touched: nothing sent (an empty clause sent back would delete one filled in Missing details)
  assert.deepEqual(changedOfferPackageValues(loaded.form, loaded.clauses, loaded, ["legal_name"]), {});
  const form = { ...loaded.form, response_days: 10, legal_name: "Changed" };
  const clauses = { ...loaded.clauses, ipr: { text: "", not_applicable: false, counsel_reference: "" } };
  assert.deepEqual(changedOfferPackageValues(form, clauses, loaded, ["legal_name"]),
    { response_days: 10, clauses: { ipr: { text: "", not_applicable: false, counsel_reference: "" } } },
    "a changed term and a clause cleared on purpose are sent; company-profile keys never are");
});

test("Missing details puts a failed save's error under the input it names (L4)", async () => {
  const { gapErrorsFrom } = await import("../src/modules/zoiko-hr/onboarding/MissingDetailsCard.jsx");
  const inputs = [{ target: "package", key: "response_days" }, { target: "profile", key: "legal_name" }];
  assert.deepEqual(gapErrorsFrom({ message: "response_days must be between 1 and 60." }, inputs),
    { "package:response_days": "response_days must be between 1 and 60." });
  assert.deepEqual(gapErrorsFrom({ detail: { errors: { legal_name: "Too long." } } }, inputs), { "profile:legal_name": "Too long." });
  assert.deepEqual(gapErrorsFrom({ message: "Something else went wrong." }, inputs), {});
});

test("finance viewers show names, people who left included, from either server shape (M2, L2)", async () => {
  const { viewersFrom } = await import("../src/modules/zoiko-hr/onboarding/FinanceViewersSetting.jsx");
  assert.deepEqual(viewersFrom({ employee_ids: [3], viewers: [{ id: "3", name: "Dana Director", active: false }] }),
    [{ id: 3, name: "Dana Director", active: false }]);
  assert.deepEqual(viewersFrom({ employee_ids: [4] }), [{ id: 4, name: "Employee #4", active: true }]);
});
