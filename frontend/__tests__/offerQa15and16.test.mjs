/** HR Admin BUG-15/16 (offers form), BUG-14 (interview time zone default), checked on the source and the zone helper. */
import "./support/setup-jsdom.mjs";
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { timeZoneOptions, DEFAULT_ZONE_PREFIX } from "../src/utils/timeZones.js";

const offers = readFileSync(new URL("../src/modules/zoiko-hr/recruitment/offers.jsx", import.meta.url), "utf8");
const lookup = readFileSync(new URL("../src/components/BusinessLookupFields.jsx", import.meta.url), "utf8");
const interviews = readFileSync(new URL("../src/modules/zoiko-hr/recruitment/interviews.jsx", import.meta.url), "utf8");

test("BUG-15: the response deadline calendar is not capped at the start date", () => {
  const field = offers.slice(offers.indexOf('htmlFor="offer-deadline"'), offers.indexOf('OfferFieldError id="offer-deadline-error"'));
  assert.doesNotMatch(field, /\bmax=/);
  assert.match(offers, /Move the start date to/);
});

test("BUG-16: the legal block says whose details these are, and sample values read as examples", () => {
  assert.match(offers, /Employer legal details/);
  assert.match(offers, /Your company \(the employer\), not the candidate/);
  assert.match(offers, /Use my organization's details/);
  assert.match(lookup, /`e\.g\. \$\{idType\.placeholder\}`/);
  assert.match(lookup, /Registered company name, e\.g\./);
});

test("BUG-14: the organization's zone comes first, labelled as the default; no 'Not specified'; Reset to default", () => {
  const opts = timeZoneOptions({ standard: "Asia/Kolkata", mine: "Europe/London" });
  assert.equal(opts[0].value, "Asia/Kolkata");
  assert.ok(opts[0].label.startsWith(DEFAULT_ZONE_PREFIX));
  assert.equal(opts[1].value, "Europe/London");
  assert.ok(!opts.some((o) => o.value === ""));
  assert.equal(timeZoneOptions({ standard: "Not/AZone" })[0].isDefault, undefined);
  assert.doesNotMatch(interviews, /emptyLabel="Not specified"/);
  assert.match(interviews, /Reset to default/);
});

test("BUG-17: the terms the letter prints are required on the form; others are optional but checked", async () => {
  const { validateOfferForm } = await import("../src/modules/zoiko-hr/recruitment/recruitmentRules.js");
  const base = { candidate_name: "Asha Rao", position: "Software Tester", pay: { amount: "18000", remuneration_type: "salary" }, employment_type: "full_time",
    hours_per_week: "", probation_months: "", notice_period_days: "" };
  const letterFields = ["offer.hours_per_week", "offer.probation_months"];
  const e = validateOfferForm(base, { letterFields });
  assert.match(e.hours_per_week, /prints the hours per week/);
  assert.match(e.probation_months, /prints the probation/);
  assert.equal(e.notice_period_days, undefined);
  const ok = validateOfferForm({ ...base, hours_per_week: "40", probation_months: "6", notice_period_days: "30" }, { letterFields });
  assert.deepEqual([ok.hours_per_week, ok.probation_months, ok.notice_period_days], [undefined, undefined, undefined]);
  const bad = validateOfferForm({ ...base, hours_per_week: "90", probation_months: "1.5", notice_period_days: "-2" });
  assert.ok(bad.hours_per_week && bad.probation_months && bad.notice_period_days);
});

test("BUG-17: the form shows the terms, and the saved message waits for the letter", () => {
  assert.match(offers, /data-testid="offer-terms"/);
  assert.match(offers, /Notice period \(days\)/);
  assert.match(offers, /getOfferLetterFormFields/);
  assert.doesNotMatch(offers, /see why the letter was not generated/);
});
