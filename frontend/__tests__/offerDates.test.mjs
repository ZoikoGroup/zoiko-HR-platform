/** Recruitment QA BUG-15: offer form start date / response deadline rules. */
import { test } from "node:test";
import assert from "node:assert/strict";
import { validateOfferForm, PAST_JOINING_MESSAGE, PAST_DEADLINE_MESSAGE, DEADLINE_AFTER_START_MESSAGE }
  from "../src/modules/zoiko-hr/recruitment/recruitmentRules.js";

const base = { candidate_name: "Kiran Kumar", position: "UI developer" };
const today = "2026-12-08";

test("past dates and a deadline after the start are refused", () => {
  const e = validateOfferForm({ ...base, joining_date: "2026-12-03", response_deadline: "2026-12-01" }, { today });
  assert.equal(e.joining_date, PAST_JOINING_MESSAGE);
  assert.equal(e.response_deadline, PAST_DEADLINE_MESSAGE);
  assert.equal(validateOfferForm({ ...base, joining_date: "2026-12-20", response_deadline: "2026-12-28" }, { today }).response_deadline,
    DEADLINE_AFTER_START_MESSAGE);
});

test("today, the future and unchanged saved dates are fine", () => {
  const ok = validateOfferForm({ ...base, joining_date: "2026-12-20", response_deadline: "2026-12-08" }, { today });
  assert.equal(ok.joining_date, undefined);
  assert.equal(ok.response_deadline, undefined);
  const kept = validateOfferForm({ ...base, joining_date: "2026-11-01" }, { today, kept: { joining_date: "2026-11-01" } });
  assert.equal(kept.joining_date, undefined);
});
