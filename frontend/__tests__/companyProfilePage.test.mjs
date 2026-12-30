/** Zoiko HR › Company Profile: its own page and menu entry, notice rules per place, and the employee's own notice period. */
import "./support/setup-jsdom.mjs";
import { test, afterEach } from "node:test";
import assert from "node:assert/strict";
import React from "react";
import { MemoryRouter } from "react-router-dom";
import { render, screen, cleanup, act, fireEvent } from "@testing-library/react";

afterEach(() => cleanup());
const settle = () => act(async () => { await new Promise((r) => setTimeout(r, 80)); });
const FIELDS = [{ key: "notice_rules", group: "legal", label: "Employee notice period rules", kind: "notice_rules", required: false, options: null }];
const DONE = { percent: 100, missing: [], complete: true };

test("the page saves a rule limited to a country, region and legal entity", async (t) => {
  const saved = [];
  const hr = await import("../src/service/hrService.js");
  t.mock.module("../src/service/hrService.js", { exports: { ...hr,
    getCompanyProfile: async () => ({ profile: { notice_rules: [{ employee_type: "all", applies_when: "any", value: 30, unit: "calendar_days", active: true }] }, completeness: DONE, fields: FIELDS }),
    saveCompanyProfile: async (p) => { saved.push(p); return { profile: p, completeness: DONE, fields: FIELDS }; },
    getOnboardingProfiles: async () => ({ engagement_profiles: [] }) } });
  const docs = await import("../src/service/docTemplatesService.js");
  t.mock.module("../src/service/docTemplatesService.js", { exports: { ...docs,
    listLegalEntities: async () => ({ items: [{ id: 7, legal_name: "Acme India Ltd", status: "active" }] }) } });
  const { default: Page, relatedLinks } = await import(`../src/modules/zoiko-hr/company-profile.jsx?t=${Math.random()}`);
  render(React.createElement(MemoryRouter, null, React.createElement(Page)));
  await settle();
  assert.ok(screen.getByRole("heading", { name: "Company Profile", level: 1 }));
  assert.equal(screen.getByLabelText("Rule 1: state or region").disabled, true);
  fireEvent.change(screen.getByLabelText("Rule 1: country"), { target: { value: "IN" } });
  fireEvent.change(screen.getByLabelText("Rule 1: state or region"), { target: { value: "Karnataka" } });
  fireEvent.change(screen.getByLabelText("Rule 1: legal entity"), { target: { value: "7" } });
  assert.match(document.body.textContent, /Every active rule is limited to one place/);
  fireEvent.click(screen.getByRole("button", { name: "Save changes" }));
  await settle();
  assert.deepEqual(saved[0].notice_rules, [{ employee_type: "all", applies_when: "any", value: 30, unit: "calendar_days", active: true,
    country: "IN", region: "Karnataka", entity_id: 7 }]);
  fireEvent.change(screen.getByLabelText("Rule 1: country"), { target: { value: "" } });
  fireEvent.change(screen.getByLabelText("Rule 1: legal entity"), { target: { value: "" } });
  fireEvent.click(screen.getByRole("button", { name: "Save changes" }));
  await settle();
  assert.deepEqual(Object.keys(saved[1].notice_rules[0]).sort(), ["active", "applies_when", "employee_type", "unit", "value"]);
  assert.ok(relatedLinks("admin").some((l) => l.title === "Legal Entities"));
  assert.ok(!relatedLinks("hr_admin").some((l) => l.title === "Legal Entities"));
});

test("Company Profile is in the Zoiko HR menu for HR, not managers", async () => {
  const { sections } = await import("../src/navigation.js");
  const all = sections.flatMap((s) => s.items).flatMap((i) => i.children || []);
  const item = all.find((i) => i.href === "/zoiko-hr/company-profile");
  assert.equal(item.label, "Company Profile");
  assert.deepEqual(item.excludeRoles, ["manager"]);
  const { ROLE_DISALLOWED_PREFIXES } = await import("../src/config/roles.js");
  assert.ok(ROLE_DISALLOWED_PREFIXES.manager.includes("/zoiko-hr/company-profile"));
});
