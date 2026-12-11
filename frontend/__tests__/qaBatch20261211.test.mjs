/** QA batch 2026-12-11: the withdrawal reason keeps focus while typing (Employee BUG-3); every leave type can be
 *  requested, with a colour legend (BUG-27/31). */
import "./support/setup-jsdom.mjs";
import { test, afterEach } from "node:test";
import assert from "node:assert/strict";
import React, { useState } from "react";
import { render, screen, cleanup, act, fireEvent } from "@testing-library/react";

const h = React.createElement;
afterEach(() => cleanup());
const settle = () => act(async () => { await new Promise((r) => setTimeout(r, 30)); });

test("Employee BUG-3: typing in a field inside the confirm dialog keeps focus (parent re-renders each keystroke)", async () => {
  const { default: ConfirmDialog } = await import("../src/modules/zoiko-hr/documents/components/ConfirmDialog.jsx");
  function Host() {
    const [reason, setReason] = useState("");
    return h(ConfirmDialog, {
      open: true, title: "Ask HR?", onClose: () => {}, onConfirm: async () => {},
      message: h("textarea", { "aria-label": "Reason", value: reason, onChange: (e) => setReason(e.target.value) }),
    });
  }
  render(h(Host));
  await settle();
  const box = screen.getByLabelText("Reason");
  box.focus();
  for (const text of ["n", "ne", "nee", "need"]) {
    fireEvent.change(box, { target: { value: text } });
    await settle();
    assert.equal(document.activeElement, box, `focus kept after "${text}"`);
  }
  assert.equal(box.value, "need");
});

test("BUG-27/31: the leave form offers the organisation's types, Emergency included, each with a colour", async (t) => {
  t.mock.module("react-router-dom", { exports: { useNavigate: () => () => {} } });
  t.mock.module("../src/service/employee.js", { exports: { createLeaveRequest: async () => ({}) } });
  t.mock.module("../src/service/hrService.js", { exports: {
    getLeaveTypeConfigs: async () => [
      { code: "annual", name: "Annual Leave", is_active: true },
      { code: "emergency", name: "Emergency Leave", is_active: true },
      { code: "study", name: "Study Leave", is_active: true },
      { code: "sabbatical", name: "Sabbatical", is_active: false },
    ],
  } });
  const { default: Form } = await import(`../src/pages/Peoples/Employees/Leaves/Employee_ApplyLeaveForm.jsx?t=${Math.random()}`);
  render(h(Form));
  await settle();
  const options = [...document.querySelectorAll("#al-type option")].map((o) => o.textContent);
  assert.ok(options.includes("Emergency Leave"));
  assert.ok(options.includes("Study Leave"));
  assert.ok(!options.includes("Sabbatical Leave"), "inactive types are not offered");
  const legend = screen.getByTestId("leave-type-legend");
  assert.match(legend.textContent, /Emergency/);
  assert.ok(legend.querySelector("span[style]"));
});

test("Employee BUG-2: with 8 types configured the form still offers all 14 the admin calendar shows; switched-off ones are left out", async (t) => {
  t.mock.module("react-router-dom", { exports: { useNavigate: () => () => {} } });
  t.mock.module("../src/service/employee.js", { exports: { createLeaveRequest: async () => ({}) } });
  t.mock.module("../src/service/hrService.js", { exports: {
    getLeaveTypeConfigs: async () => ["annual", "sick", "casual", "unpaid", "maternity", "paternity", "bereavement", "work_from_home"]
      .map((code) => ({ code, name: code, is_active: true })).concat([{ code: "study", name: "Study Leave", is_active: false }]),
  } });
  const { default: Form } = await import(`../src/pages/Peoples/Employees/Leaves/Employee_ApplyLeaveForm.jsx?t=${Math.random()}`);
  render(h(Form));
  await settle();
  const options = [...document.querySelectorAll("#al-type option")].map((o) => o.textContent);
  for (const label of ["Earned Leave", "Emergency Leave", "Comp Off", "Sabbatical Leave", "Other", "Work From Home"]) {
    assert.ok(options.includes(label), `${label} is offered`);
  }
  assert.ok(!options.includes("Study Leave"), "a type HR switched off is not offered");
});
