/** QA bugs 27–30 (2026-12-03): the documents status chart matches the list; revoke / delete an approved employee
 * document; the attendance correction form lines up; the time-request buttons say what is missing instead of staying grey. */
import "./support/setup-jsdom.mjs";
import { test, afterEach } from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import React from "react";
import { render, screen, cleanup, fireEvent, act } from "@testing-library/react";

afterEach(() => cleanup());
const h = React.createElement;
const settle = () => act(async () => { await new Promise((r) => setTimeout(r, 0)); });

test("BUG-27: the status breakdown has a slice for every status, and Recently Added uses the server's matching rows", () => {
  const src = fs.readFileSync("src/modules/zoiko-hr/documents/dashboard.jsx", "utf8");
  assert.match(src, /name: "Re-upload requested", value: reupload/);
  assert.match(src, /Array\.isArray\(stats\?\.recent\) \? stats\.recent/);
  assert.doesNotMatch(src, /STATUS_META\[status\] \|\| STATUS_META\.pending/, "an unknown status is never shown as Pending");
});

test("BUG-28: revoke and delete ask for a reason and a confirmation before they run", async () => {
  const { default: DecisionDialog } = await import("../src/modules/zoiko-hr/documents/components/DecisionDialog.jsx");
  const sent = [];
  render(h(DecisionDialog, { open: true, mode: "delete", item: { title: "Identity Proof", employee: { name: "Van Ros" } },
    onSubmit: async (v) => { sent.push(v); }, onClose: () => {} }));
  assert.ok(screen.getByText(/cannot be undone/));
  fireEvent.change(screen.getByLabelText("Reason"), { target: { value: "duplicate" } });
  fireEvent.change(screen.getByLabelText("Why it is deleted"), { target: { value: "Uploaded twice by mistake" } });
  fireEvent.click(screen.getByRole("button", { name: /Delete document/ }));
  await settle();
  assert.equal(sent.length, 0, "not without the confirmation");
  assert.match(screen.getByText(/Tick the box to confirm/).textContent, /confirm/);
  fireEvent.click(screen.getByRole("checkbox"));
  fireEvent.click(screen.getByRole("button", { name: /Delete document/ }));
  await settle();
  assert.deepEqual(sent, [{ reasonCode: "duplicate", note: "Uploaded twice by mistake" }]);
});

test("BUG-28: the employee files page offers Revoke approval on approved files and Delete on every file", () => {
  const src = fs.readFileSync("src/modules/zoiko-hr/documents/employee-documents/EmployeeCategoryFilesPage.jsx", "utf8");
  assert.match(src, /CAN_REVOKE = new Set\(\["approved", "expired", "reupload_requested"\]\)/);
  assert.match(src, /Revoke approval/);
  assert.match(src, /mode: "delete", file: f/);
  const svc = fs.readFileSync("src/service/documentsService.js", "utf8");
  assert.match(svc, /decision\/revoke/);
  assert.match(svc, /\/remove`/);
});

test("BUG-30: a correction lists what is missing instead of a grey button; BUG-29: short labels, help text below", async () => {
  const { correctionMissing } = await import("../src/modules/zoiko-hr/attendance/components/CorrectionForm.jsx");
  const base = { date: "2026-12-02", kind: "missed_punch", requested_check_in: "", requested_check_out: "12:30",
    breaks: [{ start: "", end: "" }], reason: "system_issue", reason_detail: "", confirm_accurate: true };
  assert.deepEqual(correctionMissing(base), [], "the screenshot's form is complete");
  assert.deepEqual(correctionMissing({ ...base, requested_check_out: "" }).map((m) => m.field), ["check_out"]);
  assert.match(correctionMissing({ ...base }, { partial: { date: true } })[0].text, /Finish the date/, "Safari's half-typed date is named");
  const src = fs.readFileSync("src/modules/zoiko-hr/attendance/components/CorrectionForm.jsx", "utf8");
  assert.match(src, />Check-in<\/label>/);
  assert.match(src, /Leave empty to keep your punch\./);
  assert.match(src, /<button type="submit" disabled=\{busy\}/, "only a send in progress disables it");
});

test("BUG-30: overtime with every field filled can be sent; an empty form says what is missing", async () => {
  const { overtimeMissing } = await import("../src/pages/Peoples/Employees/ESS/Employee_TimeRequests.jsx");
  assert.deepEqual(overtimeMissing({ date: "2026-12-02", start_time: "12:22", end_time: "16:22", reason: "Powercut" }), []);
  const empty = overtimeMissing({ date: "", start_time: "", end_time: "", reason: "" }).map((m) => m.field);
  assert.deepEqual(empty, ["date", "start_time", "end_time", "reason"]);
  assert.equal(overtimeMissing({ date: "2026-12-02", start_time: "", end_time: "16:22", reason: "Powercut" }, { start_time: true })[0].text,
    "Finish the start time: hours, minutes and AM/PM.");
});

test("BUG-54: Reason (and the other fields) are marked required; a date years away is refused", async () => {
  const { overtimeMissing, withinAYear } = await import("../src/pages/Peoples/Employees/ESS/Employee_TimeRequests.jsx");
  const now = new Date(2026, 11, 8);
  assert.equal(withinAYear("2026-12-08", now), true);
  assert.equal(withinAYear("0006-12-08", now), false);
  assert.equal(withinAYear("1906-12-08", now), false);
  const ot = { date: "0006-12-08", start_time: "17:52", end_time: "18:52", reason: "", emergency: true };
  const fields = overtimeMissing(ot).map((m) => m.field);
  assert.ok(fields.includes("date") && fields.includes("reason"));
  const src = fs.readFileSync("src/pages/Peoples/Employees/ESS/Employee_TimeRequests.jsx", "utf8");
  assert.match(src, />Reason <span className="text-rose-600" aria-hidden="true">\*<\/span>/);
});
