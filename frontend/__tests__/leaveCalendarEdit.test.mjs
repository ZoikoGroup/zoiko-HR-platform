/** Bug 27: the admin leave calendar had no way to move a leave to other dates. A leave on the calendar now opens
 * "Change leave dates"; saving sends the new dates and reloads the month. */
import "./support/setup-jsdom.mjs";
import { test, afterEach } from "node:test";
import assert from "node:assert/strict";
import React from "react";
import { render, screen, cleanup, act, fireEvent } from "@testing-library/react";

afterEach(() => cleanup());
const settle = () => act(async () => { await new Promise((r) => setTimeout(r, 60)); });

const now = new Date();
const ym = `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, "0")}`;
const LEAVE = { id: 41, employee_id: 3, employee_name: "Siddartha Arora", leave_type: "casual", start_date: `${ym}-10`, end_date: `${ym}-11`, days: 2, status: "approved" };

async function show(t, { update, calendar = [LEAVE], configs = [] } = {}) {
  const sent = [];
  let loads = 0;
  t.mock.module("react-router-dom", { exports: { NavLink: ({ children }) => React.createElement("span", null, children) } });
  t.mock.module("../src/components/HRPage.jsx", { exports: { default: ({ children }) => React.createElement("div", null, children) } });
  t.mock.module("../src/service/hrService.js", { exports: {
    getLeaveCalendar: async () => { loads += 1; return calendar; },
    getLeaveTypeConfigs: async () => configs,
    getLeaveRequests: async () => [],
    getHolidays: async () => [],
    createHoliday: async () => ({}),
    updateLeaveRequest: update || (async (id, body) => { sent.push([id, body]); return { ...LEAVE, ...body }; }),
  } });
  const { default: Page } = await import(`../src/modules/zoiko-hr/leave/leave-calendar.jsx?t=${Math.random()}`);
  render(React.createElement(Page));
  await settle();
  return { sent, loads: () => loads };
}
const set = (id, value) => fireEvent.change(document.getElementById(id), { target: { value } });

test("a leave on the calendar opens Change leave dates and the new dates are saved", async (t) => {
  const { sent, loads } = await show(t);
  fireEvent.click(screen.getAllByRole("button", { name: /Edit leave of Siddartha Arora/ })[0]);
  assert.ok(screen.getByRole("dialog", { name: "Change leave dates" }));
  assert.equal(document.getElementById("lc-start").value, `${ym}-10`);
  set("lc-start", `${ym}-20`);
  set("lc-end", `${ym}-22`);
  assert.match(document.body.textContent, /3 days\./);
  const before = loads();
  fireEvent.click(screen.getByRole("button", { name: "Save new dates" }));
  await settle();
  assert.deepEqual(sent, [[41, { start_date: `${ym}-20`, end_date: `${ym}-22` }]]);
  assert.equal(screen.queryByRole("dialog", { name: "Change leave dates" }), null);
  assert.match(document.body.textContent, /moved to .*They have been notified/);
  assert.ok(loads() > before, "the month is read again");
});

test("every leave type gets its own colour, configured colours win, and the legend matches the grid", async (t) => {
  const leaves = [
    { ...LEAVE, id: 51, employee_name: "Annual Person", leave_type: "annual" },
    { ...LEAVE, id: 52, employee_name: "Bereaved Person", leave_type: "bereavement" },
    { ...LEAVE, id: 53, employee_name: "Other Person", leave_type: "other" },
    { ...LEAVE, id: 54, employee_name: "Remote Person", leave_type: "work_from_home" },
  ];
  await show(t, {
    calendar: leaves,
    configs: [
      { code: "annual", name: "Annual Leave", color: "#112233", is_active: true },
      { code: "pet_leave", name: "Pet Leave", color: "#ABCDEF", is_active: true },
    ],
  });

  // a leave spanning several days renders one button per day; any of them carries the colour
  const event = (name) => screen.getAllByRole("button", { name: new RegExp(`Edit leave of ${name}`) })[0];
  const legend = (key) => document.querySelector(`[data-testid="leave-legend-${key}"]`);

  assert.equal(event("Annual Person").style.backgroundColor, "rgb(17, 34, 51)", "the configured colour is used");
  assert.equal(legend("annual").querySelector("span").style.backgroundColor, event("Annual Person").style.backgroundColor,
    "the legend uses the same colour as the grid");

  const seen = new Set(leaves.map((l) => event(l.employee_name).style.backgroundColor || event(l.employee_name).getAttribute("style")));
  assert.equal(seen.size, leaves.length, "each leave type renders a distinct colour");

  for (const [key, label] of [["bereavement", "Bereavement Leave"], ["other", "Other"], ["work_from_home", "Work From Home"], ["sabbatical", "Sabbatical Leave"]]) {
    assert.ok(legend(key), `${key} appears in the legend`);
    assert.match(legend(key).textContent, new RegExp(label));
  }
  assert.match(legend("pet_leave").textContent, /Pet Leave/, "configured types appear in the legend too");
  assert.equal(legend("pet_leave").querySelector("span").style.backgroundColor, "rgb(171, 205, 239)");
});

test("an end before the start is caught before anything is sent; a server refusal is shown", async (t) => {
  const { sent } = await show(t, { update: async () => { throw new Error("These dates overlap another leave of this employee."); } });
  fireEvent.click(screen.getAllByRole("button", { name: /Edit leave of/ })[0]);
  set("lc-start", `${ym}-20`);
  set("lc-end", `${ym}-18`);
  fireEvent.click(screen.getByRole("button", { name: "Save new dates" }));
  await settle();
  assert.equal(sent.length, 0);
  assert.match(screen.getByRole("alert").textContent, /end date cannot be before/);
  set("lc-end", `${ym}-21`);
  fireEvent.click(screen.getByRole("button", { name: "Save new dates" }));
  await settle();
  assert.match(screen.getByRole("alert").textContent, /overlap another leave/);
  assert.ok(screen.getByRole("dialog", { name: "Change leave dates" }), "the dialog stays open to fix the dates");
});
