/** Departments QA BUG-40: Sync spins while it works and then says Synced (or Sync failed); the pages' isRefreshing works. */
import "./support/setup-jsdom.mjs";
import { test, afterEach } from "node:test";
import assert from "node:assert/strict";
import React from "react";
import { MemoryRouter } from "react-router-dom";
import { render, cleanup, act, fireEvent, screen } from "@testing-library/react";

afterEach(() => cleanup());
const settle = (ms = 20) => act(async () => { await new Promise((r) => setTimeout(r, ms)); });

async function layout(t, props) {
  t.mock.module("../src/service/hrService.js", { exports: { getDepartments: async () => ({ data: [] }) } });
  const { default: DepartmentLayout } = await import(`../src/modules/zoiko-hr/departments/DepartmentLayout.jsx?t=${Math.random()}`);
  render(React.createElement(MemoryRouter, null, React.createElement(DepartmentLayout, { title: "Reports", lastUpdated: new Date(), ...props }, "body")));
}

test("Sync shows Syncing… then Synced", async (t) => {
  let release;
  await layout(t, { onRefresh: () => new Promise((r) => { release = r; }) });
  const btn = screen.getByTestId("dept-sync");
  fireEvent.click(btn);
  await settle();
  assert.equal(btn.textContent, "Syncing…");
  assert.equal(btn.disabled, true);
  release(true);
  await settle();
  assert.equal(btn.textContent, "Synced");
  assert.equal(btn.disabled, false);
});

test("a failed sync says so", async (t) => {
  await layout(t, { onRefresh: async () => false });
  fireEvent.click(screen.getByTestId("dept-sync"));
  await settle();
  assert.match(screen.getByTestId("dept-sync").textContent, /Sync failed/);
});

test("a page that passes isRefreshing shows the spinner too", async (t) => {
  await layout(t, { onRefresh: async () => true, isRefreshing: true });
  assert.equal(screen.getByTestId("dept-sync").textContent, "Syncing…");
});
