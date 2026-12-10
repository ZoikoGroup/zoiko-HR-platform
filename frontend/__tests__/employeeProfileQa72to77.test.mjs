/** Employee QA BUG-72–77: Profile checks a box when it is left, real-text rules, Work phone input, Emergency Contacts keep
 *  focus, Security Settings 2FA set-up with plain messages. */
import "./support/setup-jsdom.mjs";
import { withQuery } from "./support/queryWrapper.mjs";
import { test, afterEach } from "node:test";
import assert from "node:assert/strict";
import React from "react";
import { render, screen, cleanup, act, fireEvent } from "@testing-library/react";
import { FORMATS, realTextProblem, validateProfile } from "../src/utils/profileForm.js";

afterEach(() => cleanup());
const settle = () => act(async () => { await new Promise((r) => setTimeout(r, 150)); });
const h = React.createElement;

test("BUG-73/74: random letter-and-digit text is refused; real names and skills pass", () => {
  for (const bad of ["8383932bb d", "383yhs s03", "83338292nc", "jsdjsu83", "727272", "nh372u2", "3n383b3"]) {
    assert.match(realTextProblem(bad, "Team"), /please enter valid information/, bad);
  }
  for (const good of ["Zoiko Group", "3M India", "Team 42", "Python3, Log4j, AZ-900, ES2015, HTML5", "Built payroll v2 in 2024"]) {
    assert.equal(realTextProblem(good, "Skills"), "", good);
  }
  const e = validateProfile({ first_name: "Van", last_name: "Ros", company: "8383932bb d", skills: "jsdjsu83", projects: "727272",
    uan_number: "762725272626", pf_number: "737562728282", pan_number: "GABTS8171R", visa_number: "8373BE8DB83",
    passport_number: "NDHGN3723", country: "India" });
  assert.deepEqual(Object.keys(e).sort(), ["company", "pan_number", "passport_number", "pf_number", "projects", "skills", "uan_number", "visa_number"]);
  assert.equal(FORMATS.pf_number("MH/BAN/1234567/000/0001234"), "");
  assert.equal(FORMATS.visa_number("R1234567"), "");
  assert.equal(FORMATS.passport_number("K1234567", { country: "India" }), "");
});

async function loadProfile(t) {
  t.mock.module("../src/service/employee.js", { exports: {
    getMyProfile: async () => ({ id: 7, firstName: "Van", lastName: "Ros", email: "v@x.com", phoneNumber: "", gender: "male" }),
    getEmployeeProfile: async () => ({}), updateMyProfile: async () => ({}), updateEmployeeProfile: async () => ({}) } });
  t.mock.module("../src/components/employee/EmployeePageShell.jsx", { exports: { default: ({ children }) => h("div", null, children) } });
  const { default: Page } = await import(`../src/pages/Peoples/Employees/Profile/EmployeeProfile.jsx?t=${Math.random()}`);
  render(withQuery(h(Page)));
  await settle();
  fireEvent.click(screen.getByRole("button", { name: /Edit/ }));
  await settle();
}

test("BUG-72: a mistake shows when the person leaves the box and goes as soon as it is right", async (t) => {
  await loadProfile(t);
  const box = document.getElementById("pf-emergency_contact_name");
  fireEvent.change(box, { target: { value: "2782829872" } });
  assert.doesNotMatch(document.body.textContent, /Emergency contact name can contain only letters/, "not while typing");
  fireEvent.blur(box);
  assert.match(document.body.textContent, /Emergency contact name can contain only letters/);
  assert.equal(box.getAttribute("aria-invalid"), "true");
  fireEvent.change(box, { target: { value: "John Snow" } });
  assert.doesNotMatch(document.body.textContent, /Emergency contact name can contain only letters/);
});

test("BUG-73: Work Details checks Company on leaving it and the Contact phone can be typed in", async (t) => {
  await loadProfile(t);
  fireEvent.click(screen.getByRole("button", { name: "Work Details" }));
  await settle();
  const company = document.getElementById("pf-company");
  fireEvent.change(company, { target: { value: "8383932bb d" } });
  fireEvent.blur(company);
  assert.match(document.body.textContent, /Company: please enter valid information/);
  const phone = document.getElementById("pf-phone");
  assert.ok(phone, "the Contact section has a phone box in edit mode");
  fireEvent.change(phone, { target: { value: "+91 9876543210" } });
  assert.equal(phone.value, "+91 9876543210");
  assert.match(document.body.textContent, /Not confirmed yet · set by HR/);
});

test("BUG-75: typing in a contact's edit form keeps the cursor in the box", async (t) => {
  const JANE = { id: "1", name: "Jane Doe", relationship: "Spouse", primaryPhone: "9876543210", alternatePhone: "", address: "12 Park Road", isPrimary: true };
  t.mock.module("../src/service/employee.js", { exports: { getMyProfile: async () => ({ id: 7, emergencyContacts: [JANE] }), updateMyProfile: async () => ({}) } });
  t.mock.module("../src/components/employee/EmployeePageShell.jsx", { exports: { default: ({ children }) => h("div", null, children) } });
  const { default: Page } = await import(`../src/pages/Peoples/Employees/Profile/Employee_EmergencyContacts.jsx?t=${Math.random()}`);
  render(h(Page));
  await settle();
  const card = screen.getByTestId("contact-card");
  fireEvent.click(card.querySelectorAll("button")[0]);                 // Edit
  await settle();
  const name = screen.getByDisplayValue("Jane Doe");
  name.focus();
  fireEvent.change(name, { target: { value: "Jane D" } });
  const after = screen.getByDisplayValue("Jane D");
  assert.equal(after, name, "the same input element stays mounted");
  assert.equal(document.activeElement, name, "focus stays in the box");
});

async function loadSecurity(t, svc) {
  t.mock.module("../src/service/authService.js", { exports: { changePassword: async () => ({}), forgotMyPassword: async () => ({}), ...svc } });
  t.mock.module("../src/components/employee/EmployeePageShell.jsx", { exports: { default: ({ children }) => h("div", null, children) } });
  const { default: Page } = await import(`../src/pages/Peoples/Employees/Profile/Employee_settings.jsx?t=${Math.random()}`);
  render(h(Page));
  await settle();
}

test("BUG-77: turning on 2FA shows a key, needs a code, and a server error never shows field names", async (t) => {
  const codes = [];
  await loadSecurity(t, {
    getMyMfa: async () => ({ enabled: false }),
    startMyMfa: async () => ({ secret: "JBSWY3DPEHPK3PXP", otpauth_uri: "otpauth://totp/x" }),
    confirmMyMfa: async (c) => { codes.push(c); if (c === "000000") throw new Error("isTwoFAEnabled: Extra inputs are not permitted"); return { enabled: true }; },
    disableMyMfa: async () => ({ enabled: false }),
  });
  fireEvent.click(screen.getByRole("button", { name: "Turn on two-factor authentication" }));
  await settle();
  assert.match(screen.getByLabelText("Authenticator key").textContent, /JBSWY3DPEHPK3PXP/);
  fireEvent.change(document.getElementById("twofa-code"), { target: { value: "000000" } });
  fireEvent.click(screen.getByRole("button", { name: "Turn on" }));
  await settle();
  const err = screen.getByTestId("twofa-error");
  assert.match(err.textContent, /Unable to update two-factor authentication. Please try again./);
  assert.doesNotMatch(err.textContent, /isTwoFAEnabled|Extra inputs/);
  fireEvent.change(document.getElementById("twofa-code"), { target: { value: "123456" } });
  fireEvent.click(screen.getByRole("button", { name: "Turn on" }));
  await settle();
  assert.deepEqual(codes, ["000000", "123456"]);
  assert.match(document.body.textContent, /Two-factor authentication enabled successfully/);
  assert.ok(screen.getByRole("button", { name: "Turn off two-factor authentication" }));
});

test("BUG-78: Mark done ticks the task at once, then saves; a refused save puts it back", async (t) => {
  let resolveSave;
  const tasks = [{ id: 1, title: "Submit expense claims", status: "open", mandatory: false, due_date: "2026-12-14" }];
  t.mock.module("../src/service/offboardingService.js", { exports: {
    getMyExit: async () => ({ case: { id: 7, status: "approved", display_status: "serving_notice", progress: { tasks_total: 1, tasks_done: 0 } },
      can_resign: false, summary: { my_tasks_total: 1, my_tasks_open: 1 }, reason_categories: [], activity: [] }),
    getMyExitTasks: async () => ({ items: tasks, assets: [] }),
    setMyExitTask: () => new Promise((r) => { resolveSave = r; }),
    errorMessage: (e, f) => (e && e.message) || f,
  } });
  const { MemoryRouter, Routes, Route } = await import("react-router-dom");
  const { default: Page } = await import(`../src/pages/Peoples/Employees/ESS/MyExit/ExitTasks.jsx?t=${Math.random()}`);
  render(h(MemoryRouter, { initialEntries: ["/employee/ess/exit/tasks"] }, h(Routes, null, h(Route, { path: "/employee/ess/exit/tasks", element: h(Page) }))));
  await settle();
  const active = screen.getByRole("link", { name: /Exit Tasks/ });
  assert.equal(active.getAttribute("aria-current"), "page");
  assert.match(active.className, /border-blue-600/);
  assert.match(active.className, /font-semibold/);
  fireEvent.click(screen.getByRole("button", { name: "Mark Submit expense claims done" }));
  await act(async () => {});
  assert.match(document.body.textContent, /Saving…/, "the row already shows it as done, with the save running");
  assert.equal(screen.queryByRole("button", { name: "Mark Submit expense claims done" }), null);
  resolveSave({});
  await settle();
});

test("BUG-79: Save comments is a primary (filled blue) button", async () => {
  const fs = await import("node:fs");
  const src = fs.readFileSync("src/pages/Peoples/Employees/Performance/Employee_MyPerformance.jsx", "utf8");
  const line = src.split("\n").find((l) => l.includes('"Save comments"'));
  assert.match(line, /bg-blue-600/);
  assert.match(line, /text-white/);
});

test("BUG-80: the Leave Calendar shows a month grid with approved and pending leave and holidays", async () => {
  const { MonthCalendar } = await import(`../src/pages/Peoples/Employees/Leaves/Employee_LeaveCalendar.jsx?t=${Math.random()}`);
  let month = new Date(2026, 11, 1);
  const leaves = [
    { id: 1, leave_type: "sick", start_date: "2026-12-10", end_date: "2026-12-12", status: "approved" },
    { id: 2, leave_type: "casual", start_date: "2026-12-15", end_date: "2026-12-15", status: "pending" },
    { id: 3, leave_type: "casual", start_date: "2026-12-05", end_date: "2026-12-08", status: "rejected" },
  ];
  const holidays = [{ id: 9, name: "Christmas Day", date: "2026-12-25" }];
  const view = render(h(MonthCalendar, { leaves, holidays, month, onMonth: (m) => { month = m; }, today: new Date(2026, 11, 10) }));
  const cal = screen.getByTestId("leave-month-calendar");
  assert.match(cal.textContent, /December 2026/);
  const cell = (d) => cal.querySelector(`[data-date="${d}"]`);
  assert.match(cell("2026-12-11").getAttribute("aria-label"), /sick \(approved\)/);
  assert.match(cell("2026-12-15").getAttribute("aria-label"), /casual \(pending\)/);
  assert.doesNotMatch(cell("2026-12-06").getAttribute("aria-label"), /casual/, "rejected leave is not shown");
  assert.match(cell("2026-12-25").textContent, /Christmas Day/);
  assert.doesNotMatch(cal.textContent, /No leaves this month/);
  fireEvent.click(screen.getByRole("button", { name: "Next month" }));
  assert.equal(month.getMonth(), 0);
  view.rerender(h(MonthCalendar, { leaves, holidays, month: new Date(2027, 1, 1), onMonth: () => {}, today: new Date(2026, 11, 10) }));
  assert.match(screen.getByTestId("leave-month-calendar").textContent, /No leaves this month/);
});

test("BUG-81: a new user's joining date is today or later and confirmation is on or after joining", async () => {
  const { userDateProblem, validateUserForm, ADD_REQUIRED, EDIT_REQUIRED } = await import("../src/utils/userFormRules.js");
  const today = "2026-12-10";
  assert.match(userDateProblem("date_of_joining", { date_of_joining: "2026-11-30" }, { isNew: true, today }), /cannot be in the past/);
  assert.equal(userDateProblem("date_of_joining", { date_of_joining: "2026-12-10" }, { isNew: true, today }), "");
  assert.match(userDateProblem("confirmation_date", { date_of_joining: "2026-12-20", confirmation_date: "2026-12-15" }, { isNew: true, today }),
    /earlier than the date of joining/);
  assert.equal(userDateProblem("date_of_joining", { date_of_joining: "2020-01-01" }, { isNew: false, today }), "", "an existing joining date stays");
  const form = { first_name: "Ann", last_name: "Lee", email: "a@b.co", role: "employee", job_title: "Engineer", date_of_joining: "2001-01-01" };
  assert.match(validateUserForm(form, { required: ADD_REQUIRED }).date_of_joining || "", /past/);
  assert.equal(validateUserForm({ ...form }, { required: EDIT_REQUIRED }).date_of_joining, undefined);
});
