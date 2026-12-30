export const ROLES = {
  SUPER_ADMIN: "super_admin",
  ADMIN: "admin",
  HR_ADMIN: "hr_admin",
  MANAGER: "manager",
  EMPLOYEE: "employee",
};

export const ROLE_LABELS = {
  [ROLES.SUPER_ADMIN]: "Super Admin",
  [ROLES.ADMIN]: "Organization Admin",
  [ROLES.HR_ADMIN]: "HR Admin",
  billing_admin: "Billing Admin",
  [ROLES.MANAGER]: "Manager",
  [ROLES.EMPLOYEE]: "Employee",
};

// Default landing after role-based redirect
export const ROLE_DEFAULT_REDIRECT = {
  [ROLES.SUPER_ADMIN]: "/super-admin/dashboard",
  [ROLES.ADMIN]: "/organization-admin/dashboard",
  [ROLES.HR_ADMIN]: "/hr-admin/dashboard",
  [ROLES.MANAGER]: "/zoiko-hr",
  [ROLES.EMPLOYEE]: "/employee/ess",
};

// Which roles a user may create/assign comes from the server (GET /hr/admin/roles).

// Shared Layers (Zoiko ID, Workflow, Hub, Connect, Documents, Expenses) are
// Super Admin tools. Every other role keeps only the notifications inbox, which
// lives under /shared/ but is an org-user surface, not a shared layer.
const ORG_USER_SHARED_PREFIX = "/shared/notifications";

// Route-prefix access matrix (authoritative for both guards and sidebar filtering)
// Every product's primary path MUST appear in every role that should see it.
// Product paths: hr=/zoiko-hr, time=/zoikotime, payroll=/payroll, billing=/billing,
//   projects=/projects, comply=/comply, insights=/insights, spend=/spend, inventory=/inventory
export const ROLE_ALLOWED_PREFIXES = {
  [ROLES.SUPER_ADMIN]: [
    // ── Billing & Subscription (ZHR-COM-BILL-001 Section 19 — Organization Owner) ──
    "/super-admin/billing",
    "/super-admin/billing/plans",
    "/super-admin/billing/evaluations",
    "/super-admin/billing/plan-changes",
    "/super-admin/billing/invoices",
    "/super-admin/billing/refunds",
    "/super-admin/billing/discounts",
    "/super-admin/billing/delinquency",
    // ── Payments & Reconciliation ──
    "/super-admin/billing/webhook-events",
    "/super-admin/billing/reconciliation",
    // ── Platform administration ──
    "/super-admin/dashboard",
    "/super-admin/organizations",
    "/super-admin/access",
    "/super-admin/support-access",
    "/super-admin/jit-support-access",
    "/super-admin/audit-logs",
    "/super-admin/demo-requests",
    "/super-admin/pricing-requests",
    "/super-admin/notifications",
    "/super-admin/incidents",
    // ── Shared & platform ──
    "/dashboard",
    "/organizations",
    "/subscriptions",
    "/shared/",
    "/admin-profile",
    "/settings/",
    // The tenant products (/zoiko-hr, /payroll, ...) are NOT here: a platform account has no standing access to what a tenant
    // keeps in them (ZHR-PRIV-001 A01). Only Zoiko's own subscription billing path stays.
    "/billing",
  ],

  // Organization Admin – sees ALL product navigation the org has subscribed to
  [ROLES.ADMIN]: [
    "/organization-admin/dashboard",
    "/organization-admin/organization",
    "/organization-admin/audit-log",
    "/organization-admin/assets",
    "/organization-admin/assets/requests",
    "/organization-admin/users",
    "/organization-admin/metrics",
    "/organization-admin/payroll-guidance",
    "/organization-admin/billing-and-plan",
    "/organization-admin/pay-invoice",
    "/organization-admin/support-access",
    "/organization-admin/legal-entities",
    // documents issued to them and documents waiting for them as an authorised signatory (doc_templates)
    "/employee/documents/company",
    "/employee/documents/policies",
    "/employee/documents/to-action",
    "/employee/documents/signatory-queue",
    // their own attendance: an organization admin punches in and requests corrections too (attendance plan Q9)
    "/employee/ess/attendance",
    "/employee/ess/time-requests",
    // their own exit (My Exit) and clearance tasks assigned to them for other people's exits
    "/employee/ess/exit",
    "/employee/ess/offboarding-tasks",
    // their own files: an organization admin is also an employee (every Documents tab is shown to them)
    "/employee/documents/my-files",
    "/employee/documents/payslips",
    "/employee/documents/contracts",
    "/employee/documents/tax",
    // ── HR Assistant admin tools (knowledge base + support tickets) ──
    "/hr-admin/assistant-knowledge",
    "/hr-admin/assistant-handoffs",
    // ── All product paths ──
    "/zoiko-hr",
    "/zoikotime",
    "/payroll",
    "/billing",
    "/projects",
    "/comply",
    "/insights",
    "/spend",
    "/inventory",
    "/settings/",
    ORG_USER_SHARED_PREFIX,
  ],

  // HR Admin – Zoiko HR product + dedicated /hr-admin routes + shared product access
  [ROLES.HR_ADMIN]: [
    "/hr-admin/dashboard",
    "/hr-admin/my-organization",
    "/hr-admin/employees",
    "/hr-admin/departments",
    "/hr-admin/designations",
    "/hr-admin/attendance",
    "/hr-admin/leave",
    "/hr-admin/onboarding",
    "/hr-admin/recruitment",
    "/hr-admin/performance",
    "/hr-admin/assets",
    // the Assets admin pages (the API gives HR admins the same asset rights as org admins; audit A14)
    "/organization-admin/assets",
    "/hr-admin/learning",
    "/hr-admin/documents",
    "/hr-admin/reports",
    "/hr-admin/settings",
    "/hr-admin/assistant-knowledge",
    "/hr-admin/assistant-handoffs",
    // HR Admin BUG-4: billing and the subscription are the organization admin's (and Super Admin's), not HR's
    // documents issued to them and documents waiting for them as an authorised signatory (doc_templates)
    "/employee/documents/company",
    "/employee/documents/policies",
    "/employee/documents/to-action",
    "/employee/documents/signatory-queue",
    // their own attendance: an HR admin punches in and requests corrections too (attendance plan Q9)
    "/employee/ess",
    // their own profile, leave and courses: an HR admin is an employee too (the menu's ESS group)
    "/employee/profile",
    "/employee/leaves",
    "/employee/learning",
    // their own files: an HR admin is also an employee (every Documents tab is shown to them)
    "/employee/documents/my-files",
    "/employee/documents/payslips",
    "/employee/documents/contracts",
    "/employee/documents/tax",
    "/employee/performance",
    // ── All product paths ──
    "/zoiko-hr",
    "/zoikotime",
    "/payroll",
    "/billing",
    "/projects",
    "/comply",
    "/insights",
    "/spend",
    "/inventory",
    "/settings/",
    ORG_USER_SHARED_PREFIX,
  ],

  // Manager – HR + employee self-service + all product paths
  [ROLES.MANAGER]: [
    "/zoiko-hr",
    "/employee/profile",
    "/employee/ess",
    "/employee/learning",
    "/employee/leaves",
    "/employee/documents",
    "/employee/travel",
    "/employee/performance",            // a manager has their own goals, appraisals and reviews too
    // ── All product paths ──
    "/zoikotime",
    "/payroll",
    "/billing",
    "/projects",
    "/comply",
    "/insights",
    "/spend",
    "/inventory",
    "/settings/",
    ORG_USER_SHARED_PREFIX,
  ],

  // Employee – self-service modules only + settings/shared
  [ROLES.EMPLOYEE]: [
    // ── Profile ──────────────────────────────────────────────
    "/employee/profile",
    "/employee/profile/bank-details",
    "/employee/profile/assets",
    "/employee/profile/emergency-contacts",
    "/employee/profile/settings",

    // ── ESS ──────────────────────────────────────────────────
    "/employee/ess",
    "/employee/ess/attendance",
    "/employee/ess/requests",
    "/employee/ess/settings",
    "/employee/ess/time-requests",
    "/employee/performance",

    // ── Learning ─────────────────────────────────────────────
    "/employee/learning",
    "/employee/learning/courses",
    "/employee/learning/training-programs",
    "/employee/learning/assessments",

    // ── Leaves ───────────────────────────────────────────────
    "/employee/leaves",
    "/employee/leaves/apply",
    "/employee/leaves/calendar",
    "/employee/leaves/history",

    // ── Documents ────────────────────────────────────────────
    "/employee/documents",
    "/employee/documents/my-files",
    "/employee/documents/payslips",
    "/employee/documents/contracts",
    "/employee/documents/tax",

    // ── Travel ───────────────────────────────────────────────
    "/employee/travel",
    "/employee/travel/requests",
    "/employee/travel/approvals",
    "/employee/travel/expenses",
    "/employee/travel/settings",

    // ── Shared & settings ──
    "/settings/",
    ORG_USER_SHARED_PREFIX,
  ],
};

// Route prefixes blocked for specific roles (checked before ROLE_ALLOWED_PREFIXES)
export const ROLE_DISALLOWED_PREFIXES = {
  [ROLES.ADMIN]: ["/zoiko-hr/ess", "/zoiko-hr/employee-management"],
  // HR Admin BUG-4: Billing & Plan is the Organization Admin's (and Super Admin's), so it is closed even by URL.
  // HR Admin BUG-6: the Employees module's tabs and employee profiles live under /zoiko-hr/employee-management, so it is
  // open to HR admins (their sidebar still hides the duplicate Employee Management group via excludeRoles).
  [ROLES.HR_ADMIN]: ["/organization-admin/billing-and-plan", "/organization-admin/pay-invoice"],
  // HR-only areas the API refuses a manager: hidden from the menu and the router instead of opening onto errors.
  // (A manager's own onboarding tasks are on their dashboard, not under /zoiko-hr/onboarding.)
  [ROLES.MANAGER]: [
    "/zoiko-hr/company-profile",
    "/zoiko-hr/onboarding",
    // the asset register, organization users, and the document library's setup screens: the API answers a manager 403
    "/zoiko-hr/assets",
    "/settings/user-management",
    "/zoiko-hr/documents/clauses",
    "/zoiko-hr/documents/jurisdiction-packs",
    "/zoiko-hr/documents/policies",
    "/zoiko-hr/documents/policy-distributions",
    // Recruitment settings are HR's (the privacy-settings API refuses managers)
    "/zoiko-hr/recruitment/settings",
    // Publishing jobs on the public careers page is HR's (the careers API refuses managers)
    "/zoiko-hr/recruitment/careers",
    // the Offboarding module is HR's; a manager decides a direct report's resignation in Offboarding Tasks
    "/zoiko-hr/offboarding",
    "/zoiko-hr/workforce-planning/job-descriptions",
    // workforce reports and their exports (one is the succession pipeline) are HR-only on the server
    "/zoiko-hr/workforce-planning/reports",
    // pay is for HR and organization admins only (the server refuses managers)
    "/zoiko-hr/compensation",
    "/zoiko-hr/employee-management/reports",
    "/zoiko-hr/learning/reports",
    "/zoiko-hr/leave/policy",
    "/zoiko-hr/designations/reports",
    "/zoiko-hr/learning/enrollments",
    "/zoiko-hr/learning/certifications",
    "/zoiko-hr/learning/skills",
    // Admin document management (organization-wide files, uploads, approvals). A manager still opens the
    // generated documents of their reports under /zoiko-hr/documents/generated.
    "/zoiko-hr/documents/employee-upload",
    "/zoiko-hr/documents/employees",
    "/zoiko-hr/documents/settings",
    "/zoiko-hr/documents/company-documents",
    "/zoiko-hr/documents/approvals",
    "/zoiko-hr/documents/ai-drafts",        // D9: HR and organization admins only
  ],
};

// Exact paths blocked for specific roles, for pages whose path is also the prefix of pages the role may open.
export const ROLE_DISALLOWED_PATHS = {
  // The admin Documents dashboard; /zoiko-hr/documents/generated stays open to managers.
  // The organization-wide people figures (/zoiko-hr/employee-management); the directory itself stays open to managers.
  // The organization-wide travel figures; a manager works from Travel › Requests and Approvals.
  [ROLES.MANAGER]: ["/zoiko-hr/documents", "/zoiko-hr/travel", "/zoiko-hr/employee-management"],
  [ROLES.EMPLOYEE]: ["/settings/user-management"],
};

export const VALID_ROLES = Object.values(ROLES);

// ── Product selection for multi-tenant SaaS registration ──
export const PRODUCTS = {
  HR: "hr",
  TIME: "time",
  PAYROLL: "payroll",
  BILLING: "billing",
  PROJECTS: "projects",
  COMPLY: "comply",
  INSIGHTS: "insights",
  SPEND: "spend",
  INVENTORY: "inventory",
  DOCS: "docs",
  ALL: "all",
};

export const PRODUCT_LABELS = {
  [PRODUCTS.HR]: "Zoiko HR",
  [PRODUCTS.TIME]: "ZoikoTime",
  [PRODUCTS.PAYROLL]: "Zoiko Payroll",
  [PRODUCTS.BILLING]: "Zoiko Billing",
  [PRODUCTS.PROJECTS]: "Zoiko Projects",
  [PRODUCTS.COMPLY]: "Zoiko Comply",
  [PRODUCTS.INSIGHTS]: "Zoiko Insights",
  [PRODUCTS.SPEND]: "Zoiko Spend",
  [PRODUCTS.INVENTORY]: "Zoiko Inventory",
  [PRODUCTS.DOCS]: "Zoiko Docs Pro",
  [PRODUCTS.ALL]: "All",
};

export const PRODUCT_LANDING_ROUTES = {
  [PRODUCTS.HR]: "/organization-admin/dashboard",
  [PRODUCTS.TIME]: "/zoikotime",
  [PRODUCTS.PAYROLL]: "/payroll",
  [PRODUCTS.BILLING]: "/billing",
  [PRODUCTS.PROJECTS]: "/projects",
  [PRODUCTS.COMPLY]: "/comply",
  [PRODUCTS.INSIGHTS]: "/insights",
  [PRODUCTS.SPEND]: "/spend/purchase-requests",
  [PRODUCTS.INVENTORY]: "/inventory/items",
  [PRODUCTS.DOCS]: "/settings/user-management",
};

// Allowed navigation prefixes per product.
// null means allow everything (no restriction).
export const PRODUCT_ALLOWED_PREFIXES = {
  [PRODUCTS.HR]: [
    "/dashboard",
    "/zoiko-hr",
    "/zoikotime",
    "/hr-admin",
    "/employee",
    "/settings/",
    "/shared/",
    "/organization-admin",
  ],
  [PRODUCTS.TIME]: [
    "/dashboard",
    "/zoikotime",
    "/settings/",
    "/shared/",
    "/organization-admin",
  ],
  [PRODUCTS.PAYROLL]: [
    "/dashboard",
    "/payroll",
    "/settings/",
    "/shared/",
    "/organization-admin",
  ],
  [PRODUCTS.BILLING]: [
    "/dashboard",
    "/billing",
    "/settings/",
    "/shared/",
    "/organization-admin",
  ],
  [PRODUCTS.PROJECTS]: [
    "/dashboard",
    "/projects",
    "/settings/",
    "/shared/",
    "/organization-admin",
  ],
  [PRODUCTS.COMPLY]: [
    "/dashboard",
    "/comply",
    "/settings/",
    "/shared/",
    "/organization-admin",
  ],
  [PRODUCTS.INSIGHTS]: [
    "/dashboard",
    "/insights",
    "/settings/",
    "/shared/",
    "/organization-admin",
  ],
  [PRODUCTS.SPEND]: [
    "/dashboard",
    "/spend",
    "/settings/",
    "/shared/",
    "/organization-admin",
  ],
  [PRODUCTS.INVENTORY]: [
    "/dashboard",
    "/inventory",
    "/settings/",
    "/shared/",
    "/organization-admin",
  ],
  [PRODUCTS.DOCS]: [
    "/dashboard",
    "/settings/",
    "/shared/",
    "/organization-admin",
  ],
  [PRODUCTS.ALL]: null,
};
