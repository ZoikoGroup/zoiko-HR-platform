/** Learning QA BUG-17: a completed assessment with tries left offers "Retake quiz"; with none left it says so. */
import "./support/setup-jsdom.mjs";
import { test, afterEach } from "node:test";
import assert from "node:assert/strict";
import React from "react";
import { render, screen, cleanup, fireEvent } from "@testing-library/react";

afterEach(() => cleanup());

const course = { id: 1, course_name: "pyhthon" };
const quiz = (id, title, max) => ({ id, course_id: 1, title, max_attempts: max, questions_count: 5, duration_minutes: 10 });
const passed = (n) => ({ id: n, status: "completed", passed: true, score: 100 });

async function show(rows, attempts) {
  const { default: LearnerAssessments } = await import("../src/pages/Peoples/Employees/Learning/LearnerAssessments.jsx");
  const started = [];
  render(React.createElement(LearnerAssessments, {
    courses: [course], assessmentsByCourse: { 1: rows }, attemptsByAssessment: attempts,
    onStartQuiz: (c, a) => started.push(a.title),
  }));
  return started;
}

test("a passed quiz with tries left can be retaken; one with none left cannot", async () => {
  const started = await show([quiz(10, "Python Fundamentals", 3), quiz(11, "Html", 1)], { 10: [passed(1)], 11: [passed(2)] });
  assert.ok(screen.getByText(/2 tries left/));
  const retakes = screen.getAllByRole("button", { name: /Retake quiz/ });
  assert.equal(retakes.length, 1, "only the quiz with tries left");
  assert.equal(retakes[0].title, "Retake Python Fundamentals");
  fireEvent.click(retakes[0]);
  assert.deepEqual(started, ["Python Fundamentals"]);
  assert.ok(screen.getByText("Your best score counts."));
  assert.ok(screen.getByText(/No tries left/));
});
