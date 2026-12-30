import { useMemo } from "react";
import { sections as allSections } from "../navigation.js";
import { ROLE_ALLOWED_PREFIXES, VALID_ROLES, PRODUCT_ALLOWED_PREFIXES, PRODUCTS, ROLES, ROLE_DISALLOWED_PREFIXES, ROLE_DISALLOWED_PATHS } from "../config/roles.js";

const SECTION_EXCLUSIONS = {
  // "ADMINISTRATION" duplicates the "USER MANAGEMENT" section for super admin
  // (both were literally labeled "User Management" in the sidebar) and points
  // at the single-org employee page, which isn't organization-scoped for a
  // platform-wide super admin. Hidden here only for super_admin — the
  // Administration section still shows for admin/hr_admin roles.
  super_admin: ["HR ADMIN", "ORGANIZATION ADMIN", "PRODUCTS", "MY WORKSPACE", "ADMINISTRATION", "PLATFORM", "NOTIFICATIONS"],
  // Shared Layers are Super Admin-only. Every org-facing role loses the
  // sidebar section here; ROLE_ALLOWED_PREFIXES (roles.js) additionally denies
  // the /shared/* routes themselves, so direct URL entry bounces too. The
  // NOTIFICATIONS section is separate and stays.
  // MY WORKSPACE is self-service: employees and managers keep it; organization and HR admins work from PRODUCTS
  admin: ["SHARED LAYERS", "MY WORKSPACE"],
  hr_admin: ["SHARED LAYERS", "MY WORKSPACE"],
  manager: ["SHARED LAYERS"],
  // PRODUCTS is the admin product menu. Employees work from MY WORKSPACE; without this, the one link in it they may
  // open (Zoiko HR → ESS → Attendance → /employee/ess/attendance, a duplicate of their own) kept the section visible.
  employee: ["SHARED LAYERS", "PRODUCTS"],
};

export function isAllowedPathForRole(pathname, role) {
  if (!role || !VALID_ROLES.includes(role)) return false;
  const disallowed = ROLE_DISALLOWED_PREFIXES[role] || [];
  if (disallowed.some((prefix) => pathname === prefix || pathname.startsWith(prefix))) return false;
  if ((ROLE_DISALLOWED_PATHS[role] || []).includes(pathname)) return false;
  const prefixes = ROLE_ALLOWED_PREFIXES[role] ?? [];
  return prefixes.some((prefix) => {
    if (prefix === "/") return pathname === "/";
    return pathname === prefix || pathname.startsWith(prefix);
  });
}

const BADGE_TO_PRODUCT = {
  HR: PRODUCTS.HR,
  Time: PRODUCTS.TIME,
  Payroll: PRODUCTS.PAYROLL,
  Billing: PRODUCTS.BILLING,
  Projects: PRODUCTS.PROJECTS,
  Comply: PRODUCTS.COMPLY,
  Insights: PRODUCTS.INSIGHTS,
  Spend: PRODUCTS.SPEND,
  Inventory: PRODUCTS.INVENTORY,
  Docs: PRODUCTS.DOCS,
};

function isAllowedPathForProducts(pathname, products) {
  if (!products || products.length === 0) return true;
  return products.some((code) => {
    const prefixes = PRODUCT_ALLOWED_PREFIXES[code] ?? [];
    return prefixes.some((prefix) => {
      if (prefix === "/") return pathname === "/";
      return pathname === prefix || pathname.startsWith(prefix);
    });
  });
}

// ProtectedRoute hard-blocks super_admin from any "/hr-admin/" or
// "/organization-admin/" route (those are hr_admin/admin work areas), so
// super admin needs its own href for shared pages reachable under those
// prefixes. /settings/user-management renders the same UserManagementPage
// component and already branches on isSuperAdmin internally.
const SUPER_ADMIN_HREF_OVERRIDES = {
  "/hr-admin/settings": "/settings/user-management",
  // Assistant Knowledge and Support Tickets hold a tenant's own content and people's questions, so the platform has no
  // page for them (ZHR-PRIV-001 A01): there is deliberately no override here, the items simply are not offered.
};

// Entitlement-aware item filtering. When an item carries `featureKey` and an
// entitlements map is supplied ({featureKey: granted|undefined}), the item is
// dropped unless the key resolves to a granted state. Items without a
// featureKey are always kept. When no map is supplied nothing changes — this
// keeps the layout identical until a sidebar container hydrates the snapshot.
const GRANTED_STATES = new Set(["ENTITLED_AVAILABLE", "READ_ONLY"]);

// Items marked `hideOnlyWhenBlocked` follow the server's own gate instead (backend assistant/plan_gate.py, and
// PlanGate.jsx on the client): they are hidden only when the plan leaves the feature out or access is paused for an
// overdue payment. Evaluations (TRIAL_RESTRICTED), Enterprise without contract rows and organizations without a plan
// (ENTITLED_NOT_CONFIGURED) can use those pages, so the sidebar must offer them too. An unknown state (the map failed
// to load or lacks the key) still hides the item, as everywhere else.
const BLOCKING_STATES = new Set(["NOT_ENTITLED", "DELINQUENCY_RESTRICTED"]);

function isEntitledFeature(item, entitlements) {
  if (!item.featureKey || !entitlements) return true;
  const granted = entitlements[item.featureKey];
  if (item.hideOnlyWhenBlocked) {
    const state = granted && typeof granted === "object" ? granted.state : granted;
    if (typeof state === "boolean") return state;
    return typeof state === "string" && !BLOCKING_STATES.has(state);
  }
  if (typeof granted === "boolean") return granted;
  if (granted && typeof granted === "object") {
    if (typeof granted.granted === "boolean") return granted.granted;
    return GRANTED_STATES.has(granted.state);
  }
  return GRANTED_STATES.has(granted);
}

function filterNavItem(item, role, products, calcMode, entitlements) {
  if (!item) return null;

  if (!isEntitledFeature(item, entitlements)) return null;

  if (item.excludeRoles && item.excludeRoles.includes(role)) return null;

  if (item.href === "/payroll/compliances" && calcMode === "simple") return null;

  if (role === ROLES.SUPER_ADMIN) {
    // The platform sidebar offers only what a platform account may open: no tenant people, finance or customer pages
    // (ZHR-PRIV-001 A01). Items outside the allow-list are not offered, whatever section they sit in.
    const override = item.href && SUPER_ADMIN_HREF_OVERRIDES[item.href];
    const href = override || item.href;
    if (href && !isAllowedPathForRole(href, role)) return null;
    if (item.children) {
      const kept = item.children.map((child) => filterNavItem(child, role, products, calcMode, entitlements)).filter(Boolean);
      return kept.length ? { ...item, children: kept } : null;
    }
    return override ? { ...item, href: override } : item;
  }

  const hasProducts = Array.isArray(products) && products.length > 0;

  if (item.badge && hasProducts) {
    const badgeProduct = BADGE_TO_PRODUCT[item.badge];
    if (badgeProduct && !products.includes(badgeProduct)) return null;
  }

  if (item.href) {
    const roleOk = isAllowedPathForRole(item.href, role);
    const productOk = isAllowedPathForProducts(item.href, products);
    if (!roleOk || !productOk) return null;
    return item;
  }

  if (item.children) {
    const filteredChildren = item.children
      .map((child) => filterNavItem(child, role, products, calcMode, entitlements))
      .filter(Boolean);

    if (filteredChildren.length === 0) return null;
    return { ...item, children: filteredChildren };
  }

  return item;
}

// Pure filtering core, extracted from the hook so it can be exercised by a
// plain node:test unit test without a React render context or a
// `localStorage` global (neither is available under plain `node --test`).
export function filterSectionsForRole(sections, role, products = [], calcMode = "standard", entitlements = null) {
  if (!role || !VALID_ROLES.includes(role)) return sections;

  const excludedTitles = SECTION_EXCLUSIONS[role] || [];

  if (role === ROLES.SUPER_ADMIN) {
    return sections
      .map((section) => {
        if (excludedTitles.includes(section.title)) return null;
        if (section.items) {
          const filteredItems = section.items
            .map((item) => filterNavItem(item, role, products, calcMode, entitlements))
            .filter(Boolean);
          if (filteredItems.length === 0) return null;
          return { ...section, items: filteredItems };
        }
        return section;
      })
      .filter(Boolean);
  }

  return sections
    .map((section) => {
      if (excludedTitles.includes(section.title)) return null;

      const filteredItems = section.items
        .map((item) => filterNavItem(item, role, products, calcMode, entitlements))
        .filter(Boolean);

      if (filteredItems.length === 0) return null;
      return { ...section, items: filteredItems };
    })
    .filter(Boolean);
}

export default function useFilteredNavigation(role, product, products = [], entitlements = null) {
  return useMemo(() => {
    const calcMode = localStorage.getItem("zoiko_payroll_calc_mode") || "standard";
    return filterSectionsForRole(allSections, role, products, calcMode, entitlements);
  }, [role, products, entitlements]);
}
