/** Learning dashboard, Learning reports and Travel dashboard are organization-wide and admin-only on the API: managers don't get them in the menu. */
import { test } from "node:test";
import assert from "node:assert/strict";
import { sections } from "../src/navigation.js";
import { filterSectionsForRole, isAllowedPathForRole } from "../src/hooks/useFilteredNavigation.js";
import { ROLES, ROLE_DISALLOWED_PREFIXES } from "../src/config/roles.js";

const walk = (items) => items.flatMap((i) => [i, ...(i.children ? walk(i.children) : [])]);
const hrefs = (role) => walk(filterSectionsForRole(sections, role, ["hr"]).flatMap((s) => s.items)).map((i) => i.href).filter(Boolean);

const ADMIN_ONLY = ["/zoiko-hr/learning", "/zoiko-hr/learning/enrollments", "/zoiko-hr/learning/certifications",
  "/zoiko-hr/travel"];          // Learning Skills and Reports were removed
const MANAGER_KEEPS = ["/zoiko-hr/learning/courses", "/zoiko-hr/learning/training-programs", "/zoiko-hr/learning/assessments",
  "/zoiko-hr/travel/requests", "/zoiko-hr/travel/approvals", "/zoiko-hr/travel/expenses", "/zoiko-hr/travel/settings"];

test("a manager's menu leaves out the admin-only Learning and Travel pages and keeps the rest", () => {
  const mine = hrefs(ROLES.MANAGER);
  for (const h of ADMIN_ONLY) assert.ok(!mine.includes(h), `${h} shown to manager`);
  for (const h of MANAGER_KEEPS) assert.ok(mine.includes(h), `${h} missing for manager`);
});

test("HR admin still sees the admin-only Learning and Travel pages", () => {
  const theirs = hrefs(ROLES.HR_ADMIN);
  for (const h of ADMIN_ONLY) assert.ok(theirs.includes(h), `${h} missing for HR admin`);
});

test("org admin's Learning menu has no Assessments or Certifications", () => {
  const theirs = hrefs(ROLES.ADMIN);
  for (const h of ["/zoiko-hr/learning/assessments", "/zoiko-hr/learning/certifications"]) {
    assert.ok(!theirs.includes(h), `${h} still shown to org admin`);
  }
  for (const h of ADMIN_ONLY.filter((x) => x !== "/zoiko-hr/learning/certifications")) {
    assert.ok(theirs.includes(h), `${h} missing for org admin`);
  }
});

test("the router also turns a manager away from Learning reports", () => {
  for (const p of ["reports", "enrollments", "certifications", "skills"]) {
    assert.ok(ROLE_DISALLOWED_PREFIXES[ROLES.MANAGER].includes(`/zoiko-hr/learning/${p}`), p);
  }
});

test("pages the API refuses a manager are closed by URL too, and their working pages stay open", () => {
  for (const p of ["/zoiko-hr/assets", "/zoiko-hr/assets/reports", "/settings/user-management", "/zoiko-hr/documents/policies", "/zoiko-hr/travel"]) {
    assert.equal(isAllowedPathForRole(p, ROLES.MANAGER), false, p);
  }
  for (const p of ["/zoiko-hr/travel/requests", "/zoiko-hr/documents/generated", "/employee/profile/assets", "/settings/notifications"]) {
    assert.equal(isAllowedPathForRole(p, ROLES.MANAGER), true, p);
  }
  assert.equal(isAllowedPathForRole("/settings/user-management", ROLES.EMPLOYEE), false);
});
