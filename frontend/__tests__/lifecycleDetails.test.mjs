import test from "node:test";
import assert from "node:assert/strict";
import { lifecycleDetails } from "../src/utils/lifecycleDetails.js";

test("a probation start reads as plain lines, without record numbers or empty values", () => {
  const lines = lifecycleDetails({ start_date: "2027-02-01", end_date: "2027-04-30", review_dates: [], objectives_summary: null, reviewer_id: 4 });
  assert.deepEqual(lines.map((l) => l.label), ["Starts", "Ends"]);
  assert.ok(lines.every((l) => /2027/.test(l.value) && !/T00|\{|null/.test(l.value)));
});

test("reviews, codes and unknown fields stay readable", () => {
  const by = Object.fromEntries(lifecycleDetails({ review_dates: [{ label: "Review 1", date: "2027-03-01", with_id: 4 }],
    decision: "not_confirmed", status: "None" }).map((l) => [l.label, l.value]));
  assert.match(by.Reviews, /^Review 1: .*2027/);
  assert.equal(by.Decision, "Not confirmed");
  assert.equal(by.Status, undefined);
  assert.deepEqual(lifecycleDetails(null), []);
});
