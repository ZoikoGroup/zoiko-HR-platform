/** Compensation and Workforce Planning are gone from the Org Admin sidebar; HR Admin keeps both, a Manager keeps
 * Workforce Planning only: Compensation shows everyone's pay, which managers may not see. */
import { test } from "node:test";
import assert from "node:assert/strict";
import { sections } from "../src/navigation.js";
import { filterSectionsForRole } from "../src/hooks/useFilteredNavigation.js";
import { ROLES } from "../src/config/roles.js";
import { collectNavMatches } from "../src/utils/navigationSearch.js";

const SECTION_PREFIXES = ["/zoiko-hr/compensation", "/zoiko-hr/workforce-planning"];
const ALL_HREFS = [
  "/zoiko-hr/compensation", "/zoiko-hr/compensation/salary-structures", "/zoiko-hr/compensation/pay-grades",
  "/zoiko-hr/compensation/salary-components", "/zoiko-hr/compensation/bands", "/zoiko-hr/compensation/revisions",
  "/zoiko-hr/compensation/approvals", "/zoiko-hr/compensation/allowances", "/zoiko-hr/compensation/benefits",
  "/zoiko-hr/workforce-planning", "/zoiko-hr/workforce-planning/plans", "/zoiko-hr/workforce-planning/headcount",
  "/zoiko-hr/workforce-planning/succession", "/zoiko-hr/workforce-planning/job-descriptions",
  "/zoiko-hr/workforce-planning/reports",
];
// Managers get no pay pages (2026-12-30: the server refuses them), nor job descriptions, nor workforce reports and their exports (server refuses them).
const MANAGER_HREFS = ALL_HREFS.filter((h) => !h.startsWith("/zoiko-hr/compensation") && !["/zoiko-hr/workforce-planning/job-descriptions",
  "/zoiko-hr/workforce-planning/reports"].includes(h));

const walk = (items) => items.flatMap((i) => [i, ...(i.children ? walk(i.children) : [])]);
const navFor = (role) => walk(filterSectionsForRole(sections, role, ["hr"]).flatMap((s) => s.items));
const labels = (role) => navFor(role).map((i) => i.label);
const hrefs = (role) => navFor(role).map((i) => i.href).filter(Boolean);

test("org admin: both sections and all their pages are gone from the sidebar and its search", () => {
  const role = ROLES.ADMIN;
  for (const label of ["Compensation", "Workforce Planning"]) {
    assert.equal(labels(role).includes(label), false, `${label} still in the org admin sidebar`);
  }
  const kept = hrefs(role);
  for (const href of ALL_HREFS) assert.equal(kept.includes(href), false, `${href} still in the org admin sidebar`);

  const searchable = filterSectionsForRole(sections, role, ["hr"]);
  for (const q of ["compensation", "workforce", "pay grades", "salary", "succession", "headcount", "job descriptions"]) {
    const hits = collectNavMatches(searchable, q).map((m) => m.href || "");
    assert.equal(hits.some((h) => SECTION_PREFIXES.some((p) => h.startsWith(p))), false, `search "${q}" still finds a removed section for org admin`);
  }
});

for (const role of [ROLES.HR_ADMIN, ROLES.MANAGER]) {
  const expected = role === ROLES.MANAGER ? MANAGER_HREFS : ALL_HREFS;
  test(`${role}: the pages this role may open stay in the sidebar`, () => {
    assert.ok(labels(role).includes("Workforce Planning"), `Workforce Planning missing for ${role}`);
    assert.equal(labels(role).includes("Compensation"), role !== ROLES.MANAGER, `Compensation for ${role}`);
    const kept = hrefs(role);
    for (const href of ALL_HREFS.filter((h) => !expected.includes(h))) assert.ok(!kept.includes(href), `${href} still shown to ${role}`);
    for (const href of expected) assert.ok(kept.includes(href), `${href} missing for ${role}`);
  });

  if (role !== ROLES.MANAGER) {
    test(`${role}: sidebar search still finds both sections`, () => {
      const searchable = filterSectionsForRole(sections, role, ["hr"]);
      for (const q of ["compensation", "workforce", "pay grades", "salary", "succession", "headcount", "job descriptions"]) {
        const hits = collectNavMatches(searchable, q).map((m) => m.href || "");
        assert.ok(hits.some((h) => SECTION_PREFIXES.some((p) => h.startsWith(p))), `search "${q}" for ${role}`);
      }
    });
  }
}

test("only Employee Management stays hidden from Org Admin and HR Admin", () => {
  const marked = walk(sections.flatMap((s) => s.items))
    .filter((i) => i.excludeRoles?.includes(ROLES.ADMIN) && i.excludeRoles?.includes(ROLES.HR_ADMIN));
  assert.deepEqual(marked.map((i) => i.label), ["Employee Management"]);
});

test("the employee My Compensation page is gone from every menu (removed 2026-12-01)", () => {
  for (const role of Object.values(ROLES)) assert.ok(!hrefs(role).includes("/employee/compensation"), role);
});
