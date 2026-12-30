// A manager reads recruitment; the server refuses their changes, so the pages do not offer them.
import test from "node:test";
import assert from "node:assert/strict";
import { canChangeRecruitment, canScoreInterview } from "../src/utils/recruitmentAccess.js";

test("HR and organization admins change recruitment, managers read it", () => {
  assert.equal(canChangeRecruitment({ role: "manager" }), false);
  assert.equal(canChangeRecruitment({ role: { value: "manager" } }), false);
  for (const role of ["hr_admin", "admin", "super_admin"]) assert.equal(canChangeRecruitment({ role }), true, role);
});

test("a manager scores only the interviews they take", () => {
  const manager = { id: 7, role: "manager" };
  assert.equal(canScoreInterview({ interviewer_id: 7 }, manager), true);
  assert.equal(canScoreInterview({ interviewer_id: 8 }, manager), false);
  assert.equal(canScoreInterview({}, { role: "manager" }), false);
  assert.equal(canScoreInterview({ interviewer_id: 8 }, { id: 1, role: "hr_admin" }), true);
});
