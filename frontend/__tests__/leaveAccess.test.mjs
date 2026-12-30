import test from "node:test";
import assert from "node:assert/strict";
import { canChangeLeave, canDecideLeave, visibleLeaveTabs } from "../src/utils/leaveTabs.js";

const manager = { id: 4, role: "manager" }, hr = { id: 2, role: "hr_admin" };

test("a manager decides the team's leave but never their own", () => {
  assert.equal(canDecideLeave({ employee_id: 8 }, manager), true);
  assert.equal(canDecideLeave({ employee_id: 4 }, manager), false);
  assert.equal(canDecideLeave({ employee_id: "4" }, manager), false);
  assert.equal(canDecideLeave({ employee_id: 8 }, hr), true);
});

test("only HR moves or deletes leave, and only HR gets the policy tab", () => {
  assert.equal(canChangeLeave(manager), false);
  assert.equal(canChangeLeave(hr), true);
  const tabs = [{ label: "Requests" }, { label: "Leave Policy", hrOnly: true }];
  assert.deepEqual(visibleLeaveTabs(tabs, manager).map((t) => t.label), ["Requests"]);
  assert.equal(visibleLeaveTabs(tabs, hr).length, 2);
});
