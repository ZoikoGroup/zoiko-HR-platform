/** QA bugs 34–44 (2026-12-03): password message under the button; a chosen file's full name; Leave History refresh,
 * rejection reason and the notification deep link; the bell keeps up with new notifications; the read-confirmation
 * message goes away; company categories can be deleted, open on click and the "new category" box looks active; the
 * documents dashboard "Recently added" has View more. */
import "./support/setup-jsdom.mjs";
import { test, afterEach } from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import React from "react";
import { render, screen, cleanup, fireEvent, act } from "@testing-library/react";

afterEach(() => cleanup());
const h = React.createElement;
const read = (p) => fs.readFileSync(p, "utf8");

test("BUG-34: the password message sits under Update Password, can be dismissed and does not stay", () => {
  const src = read("src/pages/Peoples/Employees/Profile/Employee_settings.jsx");
  const button = src.indexOf('"Update Password"');
  const notice = src.indexOf("Password updated successfully");
  assert.ok(button > 0 && notice > button, "the success message comes after the button");
  assert.match(src, /<div ref=\{passwordNotice\} aria-live="polite">/);
  assert.match(src, /aria-label="Dismiss message"/);
});

test("BUG-35: a chosen file shows its whole name (two lines, no Browse pill) and can still be removed", async () => {
  const { default: FileInput } = await import("../src/components/FileInput.jsx");
  const file = new File(["x"], "Very_long_employee_document_name_for_a_bank_statement_december_2026.pdf", { type: "application/pdf" });
  render(h(FileInput, { file, onChange: () => {} }));
  const name = screen.getByTestId("file-input-name");
  assert.equal(name.textContent, file.name);
  assert.match(name.className, /line-clamp-2/);
  assert.doesNotMatch(name.className, /\btruncate\b/);
  assert.match(name.getAttribute("title"), /click to choose a different file/);
  assert.equal(screen.queryByText("Browse"), null);
  assert.ok(screen.getByRole("button", { name: `Remove ${file.name}` }));
});

test("BUG-37: a refused leave request shows the approver's reason; one without a reason says so", async () => {
  const { default: Detail, decisionReason } = await import("../src/components/employee/LeaveRequestDetail.jsx");
  assert.equal(decisionReason({ decision_reason: " Team at minimum cover " }), "Team at minimum cover");
  assert.equal(decisionReason({ approval_comments: "Busy week" }), "Busy week", "older requests keep it in approval_comments");
  let closed = 0;
  const req = { id: 41, leave_type: "casual", status: "rejected", start_date: "2026-12-05", end_date: "2026-12-08", days: 4,
    decision_reason: "Team at minimum cover that week.", reviewer_name: "Asha Rao", decided_at: "2026-12-03T10:00:00Z" };
  const { rerender } = render(h(Detail, { request: req, onClose: () => { closed += 1; } }));
  assert.ok(screen.getByRole("dialog"));
  assert.match(screen.getByTestId("leave-rejection-reason").textContent, /Why it was not approved.*Team at minimum cover/s);
  assert.match(document.body.textContent, /Asha Rao/);
  fireEvent.keyDown(document, { key: "Escape" });
  assert.equal(closed, 1);
  rerender(h(Detail, { request: { ...req, decision_reason: "" }, onClose: () => {} }));
  assert.match(screen.getByTestId("leave-rejection-reason").textContent, /No reason was recorded/);
  rerender(h(Detail, { request: null, onClose: () => {} }));
  assert.equal(screen.queryByRole("dialog"), null);
});

test("BUG-36/37/38: My Leave cards open the request, ?request= opens and highlights it, Refresh shows it is working", () => {
  const src = read("src/pages/Peoples/Employees/Leaves/Employee_MyLeaveDashboard.jsx");
  assert.match(src, /<RefreshButton onRefresh=\{load\} busy=\{historyQuery\.isFetching\}/);
  assert.match(src, /second: "2-digit"/, "the updated time shows seconds, so a refresh visibly changes it");
  assert.match(src, /params\.get\("request"\)/);
  assert.match(src, /setFlash\(found\.id\)/);
  assert.match(src, /scrollIntoView/);
  assert.match(src, /role="button"/);
  assert.match(src, /Reason: \$\{decisionReason\(request\)\}/);
  assert.match(src, /<LeaveRequestDetail request=\{opened\} onClose=\{closeDetail\} \/>/);
  const history = read("src/pages/Peoples/Employees/Leaves/Employee_LeaveHistory.jsx");
  assert.match(history, /View leave request \$\{row\.id\}/);
  assert.match(history, /<LeaveRequestDetail request=\{opened\}/);
  const button = read("src/components/RefreshButton.jsx");
  assert.match(button, /compact \? "gap-1\.5 px-2\.5 py-1 text-xs"/);
});

test("BUG-39: the badge polls every 15 s and the bell reloads its list when the count goes up", async () => {
  const { POLL_MS } = await import("../src/hooks/useUnreadNotifications.js");
  assert.equal(POLL_MS, 15_000);
  const bell = read("src/components/NotificationBell.jsx");
  assert.match(bell, /if \(before !== null && count > before\) \{\s*qc\.invalidateQueries\(\{ queryKey: LATEST_KEY, refetchType: "all" \}\)/);
  assert.match(bell, /qc\.invalidateQueries\(\{ queryKey: \["attendance", "me"\] \}\)/, "BUG-34: a new notice reloads the person's attendance too");
  assert.match(bell, /cached\.unread_count !== count\) latest\.refetch\(\)/);
  const page = read("src/pages/NotificationsPage.jsx");
  assert.match(page, /if \(seen !== null && next > seen\) loadRef\.current\(\{ quiet: true \}\)/);
  assert.doesNotMatch(page, /useUnreadNotifications\(/, "the page does not poll on its own");
});

test("BUG-40: the read confirmation fades after a few seconds and has a close button; problems stay", async () => {
  const { NOTICE_MS } = await import("../src/pages/Peoples/Employees/Documents/Employee_CompanyDocuments.jsx");
  assert.ok(NOTICE_MS >= 3000 && NOTICE_MS <= 5000);
  const src = read("src/pages/Peoples/Employees/Documents/Employee_CompanyDocuments.jsx");
  assert.match(src, /if \(!notice \|\| notice\.tone === "error"\) return undefined;/);
  assert.match(src, /setTimeout\(\(\) => setNotice\(null\), NOTICE_MS\)/);
  assert.match(src, /aria-label="Dismiss message"/);
});

test("BUG-41/42/43: Delete on every category, cards open on click and highlight, the add-category button is never pale", () => {
  const src = read("src/modules/zoiko-hr/documents/company-documents/CompanyCategoriesPage.jsx");
  assert.match(src, /\{ label: "Delete", icon: Trash2, danger: true, onSelect: \(\) => askDelete\(c\) \}/);
  assert.doesNotMatch(src, /hidden: c\.is_system/);
  assert.match(src, /confirmLabel: "Open category"/, "a category with files says so and offers to open it");
  assert.match(src, /onClick=\{openFromCard\(c\)\}/);
  assert.match(src, /cursor-pointer/);
  assert.match(src, /hover:border-blue-300 hover:shadow-md/);
  assert.match(src, /<button type="submit" disabled=\{create\.isPending\}/);
  assert.match(src, /Type a name for the new category\./);
  assert.match(src, /border-slate-300/);
  assert.match(src, /focus:ring-2 focus:ring-blue-500\/30/);
});

test("BUG-44: Recently added shows 6, View more reveals the rest in place, View all opens the full list", () => {
  const src = read("src/modules/zoiko-hr/documents/dashboard.jsx");
  assert.match(src, /const RECENT_STEP = 6;/);
  assert.match(src, /setRecentShown\(\(n\) => n \+ RECENT_STEP\)/);
  assert.match(src, /View all documents/);
  assert.match(src, /data-testid="recent-more"/);
});
