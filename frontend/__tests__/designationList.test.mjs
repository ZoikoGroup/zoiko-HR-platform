/** ZHR-53: Designation List - refresh really refreshes, failures are shown, and each row says where it came from. */
import "./support/setup-jsdom.mjs";
import { test, afterEach } from "node:test";
import assert from "node:assert/strict";
import React from "react";
import { render, screen, cleanup, act, fireEvent, within } from "@testing-library/react";

afterEach(() => cleanup());
const settle = () => act(async () => { await new Promise((r) => setTimeout(r, 40)); });
const svc = {};
const calls = { desig: [], dept: [], emp: [], deleted: [], holders: [], assigned: [] };
const mocked = new WeakSet();

const ROW = (o) => ({ department_name: "Eng", level: "L3", status: "active", employees_count: 0, created_at: "2026-09-01T10:00:00Z", ...o });
const ROWS = () => ([
  ROW({ id: 1, title: "Staff Engineer", designation_code: "DES001", source: "manual", created_by_name: "Priya Shah", employees_count: 2 }),
  ROW({ id: 2, title: "Analyst", designation_code: "DES002", source: "import", created_by_name: "Gina Lopez" }),
  ROW({ id: 3, title: "Legacy Role", designation_code: "DES003", source: null }),
]);

async function open(t, over = {}) {
  Object.keys(calls).forEach((k) => { calls[k].length = 0; });
  let rows = ROWS();
  Object.assign(svc, {
    getDesignations: async (p) => { calls.desig.push(p); return { data: rows }; },
    getDepartments: async (p) => { calls.dept.push(p); return { data: [{ id: 1, name: "Eng" }] }; },
    getHrEmployees: async (p) => { calls.emp.push(p); return { data: [] }; },
    getDesignationSettings: async () => ({}),
    createDesignation: async () => ({ data: { id: 9 } }),
    updateDesignation: async (id, p) => { (calls.updated ||= []).push([id, p]); return {}; },
    deleteDesignation: async (id, moveTo) => { calls.deleted.push(moveTo ? [id, moveTo] : id); rows = rows.filter((r) => r.id !== id); return {}; },
    getDesignationHolders: async (id) => { calls.holders.push(id); return [{ id: 5, name: "Asha Rao", employee_code: "E5", status: "active" }, { id: 6, name: "Old Hand", status: "resigned" }]; },
    assignDesignation: async (id, body) => { calls.assigned.push([id, body]); return { assigned: body.employee_ids.length, unchanged: 0 }; },
    searchLearningPeople: async () => ({ items: [{ id: 21, first_name: "Ravi", last_name: "Shah", email: "ravi@x.com" }, { id: 22, first_name: "Meena", last_name: "Iyer", email: "m@x.com" }] }),
    ...over,
  });
  if (!mocked.has(t)) {
    mocked.add(t);
    t.mock.module("react-router-dom", { exports: { NavLink: ({ children }) => React.createElement("a", null, typeof children === "function" ? children({ isActive: false }) : children) } });
    t.mock.module("../src/components/HRPage.jsx", { exports: { default: ({ children }) => React.createElement("div", null, children) } });
    t.mock.module("../src/components/documents/GenerateDocumentButton.jsx", { exports: { default: () => null } });
    t.mock.module("../src/service/hrService.js", { exports: {
      getDesignations: (...a) => svc.getDesignations(...a), getDepartments: (...a) => svc.getDepartments(...a), getHrEmployees: (...a) => svc.getHrEmployees(...a),
      getDesignationSettings: (...a) => svc.getDesignationSettings(...a), getDesignationHolders: (...a) => svc.getDesignationHolders(...a),
      assignDesignation: (...a) => svc.assignDesignation(...a), searchLearningPeople: (...a) => svc.searchLearningPeople(...a),
      createDesignation: (...a) => svc.createDesignation(...a), updateDesignation: (...a) => svc.updateDesignation(...a), deleteDesignation: (...a) => svc.deleteDesignation(...a) } });
    t.mock.module("../src/service/employee.js", { exports: { updateEmployee: (...a) => svc.updateEmployee(...a) } });
  }
  const { default: Page } = await import("../src/modules/zoiko-hr/designations/designation-list.jsx");
  render(React.createElement(Page));
  await settle();
}

test("the Refresh button reloads from the server with a cache-busting request and says so", async (t) => {
  await open(t);
  assert.equal(calls.desig.length, 1);
  assert.equal(calls.desig[0], undefined); // the first load can use the cache
  fireEvent.click(screen.getByTestId("desig-sync"));
  await settle();
  assert.equal(calls.desig.length, 2);
  assert.ok(calls.desig[1]?._, "a refresh must not be answered from the server's two-minute cache");
  assert.ok(calls.dept[1]?._);
  assert.equal(calls.emp.length, 0, "the page no longer loads a 20-person employee list");
  assert.ok(screen.getByText("Designation list refreshed."));
});

test("a refresh shows new rows from the database", async (t) => {
  let n = 0;
  await open(t, { getDesignations: async () => ({ data: n++ === 0 ? ROWS().slice(0, 1) : [...ROWS(), ROW({ id: 4, title: "Brand New", source: "import" })] }) });
  assert.equal(screen.queryByText("Brand New"), null);
  fireEvent.click(screen.getByTestId("desig-sync"));
  await settle();
  assert.ok(screen.getByText("Brand New"));
});

test("a failed refresh is reported instead of silently doing nothing", async (t) => {
  let n = 0;
  await open(t, { getDesignations: async () => { if (n++ > 0) throw new Error("Server unavailable"); return { data: ROWS() }; } });
  fireEvent.click(screen.getByTestId("desig-sync"));
  await settle();
  assert.ok(screen.getByRole("alert").textContent.includes("Server unavailable"));
  assert.ok(screen.getByText("Staff Engineer")); // the last good data stays on screen
});

test("each row says where the designation came from", async (t) => {
  await open(t);
  const row = (title) => screen.getByText(title).closest("tr");
  assert.ok(within(row("Staff Engineer")).getByText("Added manually"));
  assert.ok(within(row("Analyst")).getByText("Employee import"));
  assert.ok(within(row("Legacy Role")).getByText("Before tracking"));
  assert.ok(within(row("Analyst")).getByText(/Gina Lopez/));
});

test("the source filter and search narrow the list", async (t) => {
  await open(t);
  fireEvent.change(screen.getByLabelText("Filter by source"), { target: { value: "import" } });
  assert.ok(screen.getByText("Analyst"));
  assert.equal(screen.queryByText("Staff Engineer"), null);
  fireEvent.change(screen.getByLabelText("Filter by source"), { target: { value: "none" } });
  assert.ok(screen.getByText("Legacy Role"));
  assert.equal(screen.queryByText("Analyst"), null);
  fireEvent.change(screen.getByLabelText("Filter by source"), { target: { value: "all" } });
  fireEvent.change(screen.getByLabelText("Search designations"), { target: { value: "nothing-matches" } });
  assert.ok(screen.getByText("No designations match your search or filter."));
});

test("BUG-25: Delete is never a dead button: a designation people hold asks where they move, then deletes it", async (t) => {
  await open(t);
  const row = screen.getByText("Staff Engineer").closest("tr");
  const held = within(row).getByRole("button", { name: "Delete" });
  assert.equal(held.disabled, false);
  assert.match(held.title, /2 employee.*Delete asks where they move/);
  fireEvent.click(held);
  await settle();
  const dialog = screen.getByRole("dialog", { name: /Delete “Staff Engineer”\?/ });
  assert.match(dialog.textContent, /2 people hold this designation/);
  const move = within(dialog).getByRole("button", { name: "Move and delete" });
  assert.equal(move.disabled, true, "a target must be chosen first");
  const select = within(dialog).getByLabelText("Move them to");
  assert.ok(![...select.options].some((o) => o.textContent.startsWith("Staff Engineer")), "not itself");
  fireEvent.change(select, { target: { value: "2" } });
  fireEvent.click(move);
  await settle();
  assert.deepEqual(calls.deleted, [[1, 2]]);
  assert.equal(screen.queryByRole("dialog"), null);
  assert.match(document.body.textContent, /"Staff Engineer" deleted\. 2 people moved to "Analyst"/);
});

test("BUG-25: former holders count too; Mark inactive instead keeps them", async (t) => {
  await open(t, { getDesignations: async () => ({ data: [
    ROW({ id: 8, title: "Software Developer", employees_count: 0, holders_count: 2 }), ROW({ id: 9, title: "Engineer" }),
  ] }) });
  const button = within(screen.getByText("Software Developer").closest("tr")).getByRole("button", { name: "Delete" });
  assert.match(button.title, /2 employees hold this designation \(2 former or inactive\)/);
  assert.ok(within(screen.getByText("Software Developer").closest("tr")).getByText("In use"));
  fireEvent.click(button);
  await settle();
  fireEvent.click(screen.getByRole("button", { name: "Mark inactive instead" }));
  await settle();
  assert.deepEqual(calls.updated.at(-1), [8, { status: "inactive" }]);
});

test("deleting an unused designation confirms, removes it and refreshes", async (t) => {
  const original = window.confirm;
  window.confirm = () => true;
  try {
    await open(t);
    fireEvent.click(within(screen.getByText("Analyst").closest("tr")).getByRole("button", { name: "Delete" }));
    await settle();
    assert.deepEqual(calls.deleted, [2]);
    assert.equal(screen.queryByText("Analyst"), null);
    assert.ok(screen.getByText('"Analyst" deleted.'));
  } finally { window.confirm = original; }
});

test("a delete the server refuses shows the reason", async (t) => {
  const original = window.confirm;
  window.confirm = () => true;
  try {
    await open(t, { deleteDesignation: async () => { throw new Error("Cannot delete 'Analyst'. 1 employee(s) hold this designation."); } });
    fireEvent.click(within(screen.getByText("Analyst").closest("tr")).getByRole("button", { name: "Delete" }));
    await settle();
    assert.ok(screen.getByRole("alert").textContent.includes("hold this designation"));
  } finally { window.confirm = original; }
});

test("a save the server refuses (duplicate title) is shown in the form", async (t) => {
  await open(t, { updateDesignation: async () => { throw new Error("Designation with this title already exists."); } });
  fireEvent.click(within(screen.getByText("Analyst").closest("tr")).getByRole("button", { name: "Edit" }));
  const form = document.querySelector("form");
  fireEvent.change(form.querySelector('input[type="text"]'), { target: { value: "Staff Engineer" } });
  fireEvent.submit(form);
  await settle();
  assert.ok(within(form).getByRole("alert").textContent.includes("already exists"));
});

// ── Designation code removed; Assign to employees (any role, searched on the server); optional department and level ──
const pick = async (name) => {
  fireEvent.focus(screen.getAllByRole("combobox").at(-1));
  fireEvent.change(screen.getAllByRole("combobox").at(-1), { target: { value: name.slice(0, 3) } });
  await act(async () => { await new Promise((r) => setTimeout(r, 320)); });
  fireEvent.click(screen.getByText(new RegExp(name)));
  await settle();
};

test("the designation code is not shown anywhere on the list", async (t) => {
  await open(t);
  assert.equal(screen.queryByText("Designation Code"), null);
  assert.equal(screen.queryByText("DES001"), null);
  assert.ok(screen.getByText("Employees"));
  assert.ok(within(screen.getByText("Staff Engineer").closest("tr")).getByText("2 people"));
});

test("designations come from job titles: no Add or Assign, and the page says so (2026-12-01)", async (t) => {
  await open(t);
  assert.equal(screen.queryByRole("button", { name: /Add Designation/ }), null);
  assert.equal(screen.queryByRole("button", { name: /^Assign/ }), null);
  assert.match(screen.getByRole("note").textContent, /fill in automatically from your employees.? job titles/);
});

test("the detail panel lists who holds the designation, current people first", async (t) => {
  await open(t);
  fireEvent.click(screen.getByText("Staff Engineer"));
  await settle();
  assert.deepEqual(calls.holders, [1]);
  const list = screen.getByRole("region", { name: "People with this designation" });
  assert.ok(within(list).getByText("Asha Rao"));
  assert.ok(within(list).getByText("resigned"));
});

test("BUG-26: Role Details closes on the backdrop or Escape, and clicks inside it do not", async (t) => {
  await open(t);
  const openPanel = () => {
    fireEvent.click(screen.getByText("Staff Engineer"));
    return screen.getByRole("dialog", { name: "Role details for Staff Engineer" });
  };

  let panel = openPanel();
  fireEvent.click(within(panel).getByText("Department"));
  assert.ok(screen.getByRole("dialog", { name: "Role details for Staff Engineer" }), "content clicks keep it open");
  fireEvent.click(screen.getByTestId("role-detail-backdrop"));
  assert.equal(screen.queryByRole("dialog", { name: "Role details for Staff Engineer" }), null);

  panel = openPanel();
  fireEvent.keyDown(document, { key: "Escape" });
  await settle();
  assert.equal(screen.queryByRole("dialog", { name: "Role details for Staff Engineer" }), null);

  panel = openPanel();
  fireEvent.click(within(panel).getByRole("button", { name: "Close role details" }));
  assert.equal(screen.queryByRole("dialog", { name: "Role details for Staff Engineer" }), null);
});


test("BUG-42: the page has one refresh — the header's Sync — and no second refresh icon", async (t) => {
  await open(t);
  assert.equal(screen.queryByRole("button", { name: "Refresh designations" }), null);
  const sync = screen.getAllByRole("button").filter((b) => /sync|refresh/i.test(`${b.textContent} ${b.getAttribute("aria-label") || ""}`));
  assert.equal(sync.length, 1);
  assert.equal(sync[0].getAttribute("data-testid"), "desig-sync");
});

test("BUG-43: the message is a pop-up that closes by itself", async (t) => {
  await open(t);
  fireEvent.click(screen.getByTestId("desig-sync"));
  await settle();
  const toast = screen.getByTestId("designation-toast");
  // HR Admin BUG-1: inside the page content (a sticky rail below the header), not fixed over the banner
  assert.doesNotMatch(toast.className, /\bfixed\b/);
  assert.match(screen.getByTestId("designation-toast-rail").className, /sticky/);
  assert.ok(toast.closest("[data-testid='designation-toast-rail']"));
  await act(async () => { await new Promise((r) => setTimeout(r, 4100)); });
  assert.equal(screen.queryByTestId("designation-toast"), null);
});

test("BUG-51: Add designation opens the form; a level's link opens it with that level chosen", async (t) => {
  window.history.pushState({}, "", "/zoiko-hr/designations/list?new=1&level=L3");
  await open(t);
  assert.ok(screen.getByText("Add New Designation"));
  const level = [...document.querySelectorAll("select")].find((s) => [...s.options].some((o) => o.value === "L3"));
  assert.equal(level.value, "L3");
  assert.equal(window.location.search, "", "a refresh will not open it again");
  window.history.pushState({}, "", "/zoiko-hr/designations/list");
});
