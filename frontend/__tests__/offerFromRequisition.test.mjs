import { test } from "node:test";
import assert from "node:assert/strict";
import { offerFromRequisition, overBudget } from "../src/utils/offerFromRequisition.js";
import { letterStatusText } from "../src/utils/letterStatus.js";

const req = { department_id: 3, hiring_manager_id: 4, employment_type: "contract", location: "Bengaluru, India", target_start_date: "2027-02-01T00:00:00", budget_max: "700000.00", currency: "INR" };
const empty = { department_id: "", reporting_manager_id: "", employment_type: "full_time", work_location: "", joining_date: "" };

test("a new offer takes the job's details from its requisition", () => {
  assert.deepEqual(offerFromRequisition(empty, req, { today: "2026-12-30" }),
    { department_id: "3", reporting_manager_id: "4", employment_type: "contract", work_location: "Bengaluru, India", joining_date: "2027-02-01" });
});

test("typed values, edited offers and a past start date are left alone", () => {
  assert.equal(offerFromRequisition({ ...empty, work_location: "Pune" }, req).work_location, "Pune");
  assert.equal(offerFromRequisition(empty, req, { isNew: false }), empty);
  assert.equal(offerFromRequisition(empty, req, { today: "2027-03-01" }).joining_date, "");
  assert.equal(offerFromRequisition(empty, null), empty);
});

test("pay above the approved yearly budget is pointed out", () => {
  const pay = { remuneration_type: "salary", amount: "900000", pay_period: "annual", currency: "INR" };
  assert.match(overBudget(pay, req), /above the requisition's approved budget of INR/);
  assert.match(overBudget({ ...pay, amount: "60000", pay_period: "monthly" }, req), /above/);
  assert.equal(overBudget({ ...pay, amount: "650000" }, req), "");
  assert.equal(overBudget({ ...pay, currency: "USD" }, req), "");
});

test("letter states are written for HR", () => {
  assert.equal(letterStatusText("RENDERED_DRAFT"), "Draft");
  assert.equal(letterStatusText("ISSUED"), "Sent");
  assert.equal(letterStatusText("SOME_NEW_STATE"), "Some new state");
});
