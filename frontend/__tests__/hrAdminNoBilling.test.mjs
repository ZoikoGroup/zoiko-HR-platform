/** HR Admin BUG-4: Billing & Plan is for the Organization Admin and Super Admin only: not in an HR admin's menu, closed by URL. */
import { test } from "node:test";
import assert from "node:assert/strict";
import { sections } from "../src/navigation.js";
import { filterSectionsForRole } from "../src/hooks/useFilteredNavigation.js";
import { ROLES, ROLE_ALLOWED_PREFIXES, ROLE_DISALLOWED_PREFIXES } from "../src/config/roles.js";
import { canOpenBilling } from "../src/utils/entitlementCopy.js";

const walk = (items) => items.flatMap((i) => [i, ...(i.children ? walk(i.children) : [])]);
const hrefs = (role) => walk(filterSectionsForRole(sections, role, ["hr"]).flatMap((s) => s.items)).map((i) => i.href).filter(Boolean);
const BILLING = "/organization-admin/billing-and-plan";

test("an HR admin's menu has no Billing & Plan; the organization admin's still does", () => {
  assert.ok(!hrefs(ROLES.HR_ADMIN).includes(BILLING));
  assert.ok(hrefs(ROLES.ADMIN).includes(BILLING));
});

test("the billing pages are closed to an HR admin even by URL", () => {
  for (const path of [BILLING, "/organization-admin/pay-invoice"]) {
    assert.ok(!ROLE_ALLOWED_PREFIXES[ROLES.HR_ADMIN].includes(path), `${path} allowed`);
    assert.ok(ROLE_DISALLOWED_PREFIXES[ROLES.HR_ADMIN].some((p) => path.startsWith(p)), `${path} not blocked`);
  }
});

test("only the organization admin and Super Admin are offered the billing page", () => {
  assert.equal(canOpenBilling("admin"), true);
  assert.equal(canOpenBilling("super_admin"), true);
  for (const r of ["hr_admin", "manager", "employee", "billing_admin", undefined]) assert.equal(canOpenBilling(r), false);
});
