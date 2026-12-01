/** Employee → My Performance: what is waiting, the self-assessment (sent for the APPRAISAL, not a document task),
 * goal progress, the outcome once final, and a response to an improvement plan. */
import "./support/setup-jsdom.mjs";
import { test, afterEach } from "node:test";
import assert from "node:assert/strict";
import React from "react";
import { render, screen, cleanup, act, fireEvent } from "@testing-library/react";

afterEach(() => cleanup());
const settle = (ms = 40) => act(async () => { await new Promise((r) => setTimeout(r, ms)); });

const DATA = {
  summary: { to_do: 2, goals: 1, goals_completed: 0, avg_progress: 20, latest_rating: "Meets expectations" },
  goals: [{ id: 5, title: "Cut backlog", progress: 20, status: "on_track", due_date: null }],
  appraisals: [
    { id: 41, cycle: "2026 Annual", stage: "self_review", stage_label: "Self-assessment", action: "self_review", reviewer_name: "Manoj" },
    { id: 12, cycle: "2025 Annual", stage: "completed", stage_label: "Completed", overall_rating_label: "Meets expectations",
      manager_summary: "Solid year.", goals_assessment: [], development_priorities: [], salary_hike: 5 },
  ],
  probation_reviews: [],
  pips: [{ id: 3, status: "ACTIVE", start_date: "2026-11-01", end_date: "2027-01-01", objectives: [{ objective: "Meet SLA" }], can_comment: true }],
  feedback: [], reviews: [{ id: 7, cycle: "2024 Annual", rating: null, comments: "No score recorded" }],
};

async function mount(t) {
  const calls = { self: [], progress: [], pip: [] };
  t.mock.module("../src/components/employee/EmployeePageShell.jsx", { exports: { default: ({ children }) => React.createElement("div", null, children) } });
  t.mock.module("../src/service/goLiveService.js", { exports: {
    getMyPerformance: async () => DATA,
    addMyGoal: async () => ({}), commentOnMyAppraisal: async () => ({}), commentOnMyProbationReview: async () => ({}),
    submitSelfAssessment: async (id, body) => { calls.self.push([id, body]); return {}; },
    updateMyGoalProgress: async (id, body) => { calls.progress.push([id, body]); return {}; },
    commentOnMyPip: async (id, text) => { calls.pip.push([id, text]); return {}; },
  } });
  const { default: Page } = await import(`../src/pages/Peoples/Employees/Performance/Employee_MyPerformance.jsx?t=${Math.random()}`);
  render(React.createElement(Page));
  await settle();
  return calls;
}

const openTab = (name) => fireEvent.click(screen.getAllByRole("tab").find((t) => t.textContent.startsWith(name)));

test("there is no internal move tab or transfer form", async (t) => {
  await mount(t);
  assert.equal(screen.getAllByRole("tab").some((tab) => /internal move/i.test(tab.textContent)), false);
  assert.doesNotMatch(document.body.textContent, /Request an internal transfer/);
});

test("the overview lists what is waiting, and the self-assessment goes to the appraisal itself", async (t) => {
  const calls = await mount(t);
  assert.match(screen.getByLabelText("Waiting for you").textContent, /Write your self-assessment for 2026 Annual/);
  openTab("Reviews");
  const form = screen.getByLabelText("Self-assessment for 2026 Annual");
  const [goalAch] = form.querySelectorAll("input");
  fireEvent.change(goalAch, { target: { value: "Backlog down 35%" } });
  fireEvent.change(form.querySelector("textarea"), { target: { value: "Shipped the portal" } });
  fireEvent.click(screen.getByRole("button", { name: /Submit self-assessment/ }));
  await settle();
  assert.equal(calls.self[0][0], 41, "the appraisal id, not a document task id");
  assert.equal(calls.self[0][1].went_well, "Shipped the portal");
  assert.deepEqual(calls.self[0][1].goals, [{ goal: "Cut backlog", achievement: "Backlog down 35%" }]);
  assert.match(document.body.textContent, /Meets expectations/);
  assert.match(document.body.textContent, /Salary increase 5%/);
});

test("goal progress is saved for my goal", async (t) => {
  const calls = await mount(t);
  openTab("Goals");
  fireEvent.change(screen.getByLabelText("Progress of Cut backlog"), { target: { value: "60" } });
  fireEvent.click(screen.getByRole("button", { name: "Save" }));
  await settle();
  assert.deepEqual(calls.progress, [[5, { progress: 60, status: "on_track" }]]);
});

test("I can respond to my running improvement plan", async (t) => {
  const calls = await mount(t);
  openTab("Probation & PIPs");
  fireEvent.change(screen.getByLabelText("Your response"), { target: { value: "I need queue access." } });
  fireEvent.click(screen.getByRole("button", { name: /Save response/ }));
  await settle();
  assert.deepEqual(calls.pip, [[3, "I need queue access."]]);
});

test("a one-letter response stays disabled and a missing rating is not shown as null", async (t) => {
  const calls = await mount(t);
  openTab("Probation & PIPs");
  const save = screen.getByRole("button", { name: /Save response/ });
  fireEvent.change(screen.getByLabelText("Your response"), { target: { value: "x" } });
  assert.equal(save.disabled, true, "the server needs at least two characters");
  fireEvent.change(screen.getByLabelText("Your response"), { target: { value: "ok" } });
  assert.equal(save.disabled, false);
  openTab("Feedback");
  assert.match(document.body.textContent, /2024 Annual · —/);
  assert.doesNotMatch(document.body.textContent, /null\/5/);
  assert.deepEqual(calls.pip, []);
});
