/** Performance QA BUG-38: picking a person empties the search box (they show as a chip), in every form using the picker. */
import "./support/setup-jsdom.mjs";
import { test, afterEach } from "node:test";
import assert from "node:assert/strict";
import React from "react";
import { render, screen, cleanup, act, fireEvent } from "@testing-library/react";

afterEach(() => cleanup());
const settle = () => act(async () => { await new Promise((r) => setTimeout(r, 300)); });

test("selecting someone clears the typed search; unticking keeps it", async (t) => {
  const people = [{ id: 7, first_name: "Van", last_name: "Ros", email: "vanross232@gmail.com" }];
  t.mock.module("../src/service/hrService.js", { exports: { getHrEmployees: async () => ({ items: people }) } });
  const { EmployeePicker } = await import(`../src/modules/zoiko-hr/documents/generated/docUi.jsx?t=${Math.random()}`);
  function Host() {
    const [who, setWho] = React.useState({});
    return React.createElement(EmployeePicker, { value: who, onChange: setWho, idPrefix: "pr-emp", max: 1 });
  }
  render(React.createElement(Host));
  await settle();
  const box = document.getElementById("pr-emp-search");
  fireEvent.change(box, { target: { value: "van ros" } });
  await settle();
  fireEvent.click(document.getElementById("pr-emp-7"));
  await settle();
  assert.equal(box.value, "", "the search is cleared once the person is picked");
  assert.equal(document.activeElement, box, "ready for the next search");
  assert.ok(screen.getByRole("list", { name: "Selected employees" }).textContent.includes("Van Ros"));
  fireEvent.change(box, { target: { value: "van" } });
  await settle();
  fireEvent.click(document.getElementById("pr-emp-7"));                 // untick
  await settle();
  assert.equal(box.value, "van", "removing someone does not wipe what was typed");
});
