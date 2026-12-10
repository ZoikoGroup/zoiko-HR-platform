/** Offboarding QA BUG-55/56: Refresh on Clearance, Asset Recovery, Settlements and the dashboard shows it is working
 *  and how it went. */
import "./support/setup-jsdom.mjs";
import { test, afterEach } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import React from "react";
import { render, cleanup, act, fireEvent, screen } from "@testing-library/react";

afterEach(() => cleanup());
const settle = () => act(async () => { await new Promise((r) => setTimeout(r, 20)); });

async function button(t, onRefresh) {
  t.mock.module("../src/service/hrService.js", { exports: { getHrEmployees: async () => ({ items: [] }) } });
  t.mock.module("../src/service/offboardingService.js", { exports: { errorMessage: (e) => e?.message || "x" } });
  const { RefreshButton } = await import(`../src/modules/zoiko-hr/offboarding/part2Helpers.jsx?t=${Math.random()}`);
  render(React.createElement(RefreshButton, { onRefresh }));
  return screen.getByTestId("offboarding-refresh");
}

test("Refreshing… while it reloads, then Updated", async (t) => {
  let release;
  const btn = await button(t, () => new Promise((r) => { release = r; }));
  fireEvent.click(btn);
  await settle();
  assert.equal(btn.textContent, "Refreshing…");
  assert.equal(btn.disabled, true);
  release(true);
  await settle();
  assert.equal(btn.textContent, "Updated");
});

test("a failed reload says so", async (t) => {
  const btn = await button(t, async () => false);
  fireEvent.click(btn);
  await settle();
  assert.equal(btn.textContent, "Couldn't refresh");
});

test("Clearance, Asset Recovery, Settlements and the dashboard use it", () => {
  for (const f of ["clearance", "assets", "settlements", "dashboard"]) {
    const src = readFileSync(new URL(`../src/modules/zoiko-hr/offboarding/${f}.jsx`, import.meta.url), "utf8");
    assert.match(src, /<RefreshButton[^>]*onRefresh=/, f);
  }
});

test("BUG-60: the Exit Interviews date range must run forwards and not past today; a wrong range is not applied", async (t) => {
  t.mock.module("react-router-dom", { exports: { NavLink: () => null, Link: () => null, useNavigate: () => () => {}, useLocation: () => ({ pathname: "/" }) } });
  const { sentRangeProblem } = await import(`../src/modules/zoiko-hr/offboarding/interviews.jsx?t=${Math.random()}`);
  const today = "2026-12-10";
  assert.equal(sentRangeProblem("2026-11-29", "2026-11-02", today), "“Sent to” must be on or after “Sent from”.");
  assert.equal(sentRangeProblem("2026-12-20", "", today), "“Sent from” cannot be after today.");
  assert.equal(sentRangeProblem("2026-11-02", "2026-11-29", today), "");
  assert.equal(sentRangeProblem("", "", today), "");
  const src = readFileSync(new URL("../src/modules/zoiko-hr/offboarding/interviews.jsx", import.meta.url), "utf8");
  assert.match(src, /min=\{from \|\| undefined\} max=\{todayIso\(\)\}/);
  assert.match(src, /\[useFrom, useTo, dept\]/);
});

test("BUG-62: the dashboard section's Refresh is the compact one with a light focus ring", async (t) => {
  const src = readFileSync(new URL("../src/modules/zoiko-hr/offboarding/dashboard.jsx", import.meta.url), "utf8");
  assert.match(src, /<RefreshButton size="sm"/);
  const btn = await button(t, async () => true);
  assert.match(btn.className, /focus-visible:ring-2 focus-visible:ring-blue-300/);
  assert.match(btn.className, /outline-none/);
});

test("BUG-65: an unanswered interview reads Awaiting response / Not yet, and the panels say how many are waiting", () => {
  const src = readFileSync(new URL("../src/modules/zoiko-hr/offboarding/interviews.jsx", import.meta.url), "utf8");
  assert.match(src, /"Awaiting response"/);
  assert.match(src, />Not yet</);
  assert.match(src, /waiting for a response/);
});
