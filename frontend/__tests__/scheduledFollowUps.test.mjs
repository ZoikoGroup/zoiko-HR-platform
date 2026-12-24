/**
 * __tests__/scheduledFollowUps.test.mjs
 * ---------------------------------------
 * Copilot settings: reminders, escalations and approval chasing can run by themselves once a day. The card lists each
 * task with its time and days, turns one on as the person clicking, and shows the server's reason when it can't.
 */
import "./support/setup-jsdom.mjs";
import { test } from "node:test";
import assert from "node:assert/strict";
import React from "react";
import { render, screen, cleanup, act, fireEvent } from "@testing-library/react";

async function waitFor(predicate, { timeout = 3000, interval = 20 } = {}) {
  const start = Date.now();
  for (;;) {
    if (predicate()) return;
    if (Date.now() - start > timeout) throw new Error("condition not met");
    await act(async () => { await new Promise((r) => setTimeout(r, interval)); });
  }
}

const row = (goal_id, label, extra = {}) => ({ goal_id, label, is_enabled: false, run_hour: 9, weekdays_only: true,
  run_as: null, last_run_on: null, last_plan_id: null, last_outcome: null, ...extra });

test("turning on reminders saves it, and a refusal shows the reason", async (t) => {
  t.after(cleanup);
  const saved = [];
  let state = { timezone: "IST", schedules: [row("send_reminders", "Send reminders for overdue work"),
                                             row("escalate_delays", "Escalate work 3 or more days overdue")] };
  t.mock.module("../src/service/assistantService.js", {
    namedExports: {
      listAgentSchedules: async () => state,
      setAgentSchedule: async (goal, body) => {
        saved.push([goal, body]);
        if (goal === "escalate_delays") throw new Error("“Allow the Copilot to run confirmed workflow steps” is off.");
        state = { ...state, schedules: state.schedules.map((s) => (s.goal_id === goal
          ? { ...s, is_enabled: true, run_as: "Harper People", last_outcome: "Turned on; the first run is at the next scheduled time." } : s)) };
      },
    },
  });
  const { default: Card } = await import(`../src/modules/shared-layers/assistant/ScheduledFollowUps.jsx?t=${Date.now()}`);
  render(React.createElement(Card));
  await waitFor(() => screen.queryByText("Send reminders for overdue work") !== null);
  assert.match(document.body.textContent, /\(IST\)/);

  const [remind, escalate] = screen.getAllByRole("checkbox");
  await act(async () => { fireEvent.click(remind); });
  await waitFor(() => /Runs as Harper People/.test(document.body.textContent));
  assert.deepEqual(saved[0], ["send_reminders", { isEnabled: true, runHour: 9, weekdaysOnly: true }]);

  await act(async () => { fireEvent.click(escalate); });
  await waitFor(() => screen.queryByRole("alert") !== null);
  assert.match(screen.getByRole("alert").textContent, /is off/);

  await act(async () => { fireEvent.change(screen.getByLabelText("Time for Send reminders for overdue work"), { target: { value: "10" } }); });
  await waitFor(() => saved.length === 3);
  assert.deepEqual(saved[2], ["send_reminders", { isEnabled: true, runHour: 10, weekdaysOnly: true }]);
  cleanup();
});
