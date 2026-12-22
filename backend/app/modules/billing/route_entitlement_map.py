"""
modules/billing/route_entitlement_map.py
----------------------------------------
Prompt 6 — declarative (method, path) -> FEATURE_KEY mapping used to apply
server-side entitlement enforcement across the HR/employee module routers.

WHY this exists instead of hand-editing ~450 decorators (Prompt 6 scope):
  - One curated table of 'this route guards THIS feature module'.
  - main.py sweeps `app.routes` at startup against this map to (a) surface any
    mapped path that no longer exists (drift guard) and (b) log a warning for
    every FEATURE_KEY that maps to zero routes, so silent coverage gaps are
    visible.
  - An ASGI/HTTP middleware enforces the mapped feature key for each matched
    request, scoped to the caller's own organization (super_admin bypasses:
    the Org Owner row owns all modules).

Assistant module (`app/modules/assistant/`) is intentionally EXCLUDED — it is
out of scope for every prompt, exactly as the project has consistently decided.
`hr.ai.autonomous_decision` is a policy-level, hard-blocked key (entitlement
engine always returns NOT_ENTITLED) and is intentionally NOT wired to a route;
leaving it unmapped is correct, so it intentionally shows in the startup
'unmapped' warning. The retired legacy `hr.ai.autonomous_action` spelling
canonicalizes onto `hr.ai.autonomous_decision` in the resolver (feature_key_alias),
so it too is covered without a route entry.

Keys with no corresponding module yet (identity.*, integration.*) are listed in
NOT_BUILT_FEATURE_KEYS and deliberately left unmapped — they are future modules,
not silent gaps.
"""

from app.modules.billing.feature_keys import FEATURE_KEYS


def _r(method: str, path: str, key: str) -> dict:
    return {(method.upper(), path): key}


# ── (METHOD, exact FastAPI route path) -> feature key ────────────────────────
# Paths use FastAPI's `{param}` syntax exactly as registered in app.routes.
# A representative but complete-enough set is listed per module: the startup
# sweep asserts every mapped path actually exists, and the coverage test asserts
# every FEATURE_KEY (except NOT_BUILT + hard-blocked) has >= 1 mapped route.
ROUTE_ENTITLEMENT_MAP: dict[tuple[str, str], str] = {
    # hr.core.employees (employee directory + lifecycle + admin/user mgmt)
    **_r("GET", "/hr/employees", "hr.core.employees"),
    **_r("POST", "/hr/employees", "hr.core.employees"),
    **_r("GET", "/hr/employees/{employee_id}", "hr.core.employees"),
    **_r("PUT", "/hr/employees/{employee_id}", "hr.core.employees"),
    **_r("DELETE", "/hr/employees/{employee_id}", "hr.core.employees"),
    **_r("GET", "/hr/employee-management/employees", "hr.core.employees"),
    **_r("POST", "/hr/employee-management/employees", "hr.core.employees"),
    **_r("PUT", "/hr/employee-management/employees/{employee_id}", "hr.core.employees"),
    **_r("GET", "/hr/employee-management/employees/{employee_id}", "hr.core.employees"),
    **_r("DELETE", "/hr/employee-management/employees/{employee_id}", "hr.core.employees"),
    **_r("POST", "/hr/employee-management/employees/import", "hr.core.employees"),
    **_r("GET", "/hr/employee-management/lifecycle", "hr.core.employees"),
    **_r("POST", "/hr/employee-management/promote", "hr.core.employees"),
    **_r("POST", "/hr/employee-management/transfer", "hr.core.employees"),
    **_r("GET", "/hr/admin/users", "hr.core.employees"),
    **_r("POST", "/hr/admin/users", "hr.core.employees"),
    **_r("PUT", "/hr/admin/users/{user_id}", "hr.core.employees"),

    # hr.core.departments
    **_r("GET", "/hr/departments", "hr.core.departments"),
    **_r("POST", "/hr/departments", "hr.core.departments"),
    **_r("GET", "/hr/departments/{dept_id}", "hr.core.departments"),
    **_r("PUT", "/hr/departments/{dept_id}", "hr.core.departments"),
    **_r("DELETE", "/hr/departments/{dept_id}", "hr.core.departments"),

    # hr.core.designations
    **_r("GET", "/hr/designations", "hr.core.designations"),
    **_r("POST", "/hr/designations", "hr.core.designations"),
    **_r("GET", "/hr/designations/{designation_id}", "hr.core.designations"),
    **_r("PUT", "/hr/designations/{designation_id}", "hr.core.designations"),
    **_r("DELETE", "/hr/designations/{designation_id}", "hr.core.designations"),
    **_r("POST", "/hr/designations/{designation_id}/assign", "hr.core.designations"),
    **_r("GET", "/hr/designations/{designation_id}/employees", "hr.core.designations"),

    # hr.core.org_config (router prefix is /hr/config)
    **_r("GET", "/hr/config", "hr.core.org_config"),
    **_r("GET", "/hr/config/defaults", "hr.core.org_config"),
    **_r("GET", "/hr/config/{key}", "hr.core.org_config"),
    **_r("PUT", "/hr/config/bulk", "hr.core.org_config"),
    **_r("PUT", "/hr/config/{key}", "hr.core.org_config"),
    **_r("DELETE", "/hr/config/{key}", "hr.core.org_config"),
    **_r("POST", "/hr/config/reset", "hr.core.org_config"),

    # hr.attendance.core
    **_r("GET", "/hr/attendance", "hr.attendance.core"),
    **_r("GET", "/hr/attendance/records", "hr.attendance.core"),
    **_r("POST", "/hr/attendance/records", "hr.attendance.core"),
    **_r("PUT", "/hr/attendance/records/{record_id}", "hr.attendance.core"),
    **_r("PATCH", "/hr/attendance/records/{record_id}", "hr.attendance.core"),
    **_r("GET", "/hr/attendance/records/{record_id}", "hr.attendance.core"),
    **_r("DELETE", "/hr/attendance/records/{record_id}", "hr.attendance.core"),
    **_r("GET", "/hr/attendance/records/{record_id}/audit", "hr.attendance.core"),
    **_r("GET", "/hr/attendance/dashboard", "hr.attendance.core"),
    **_r("GET", "/hr/attendance/dashboard/today", "hr.attendance.core"),
    **_r("GET", "/hr/attendance/approvals", "hr.attendance.core"),
    **_r("GET", "/hr/me/attendance/today", "hr.attendance.core"),
    **_r("GET", "/hr/me/attendance/shift", "hr.attendance.core"),
    **_r("POST", "/hr/me/attendance/punch-in", "hr.attendance.core"),
    **_r("POST", "/hr/me/attendance/punch-out", "hr.attendance.core"),
    **_r("POST", "/hr/me/attendance/break/start", "hr.attendance.core"),
    **_r("POST", "/hr/me/attendance/break/end", "hr.attendance.core"),
    **_r("GET", "/hr/me/attendance", "hr.attendance.core"),
    **_r("GET", "/hr/me/attendance/days/{day}", "hr.attendance.core"),
    **_r("POST", "/hr/attendance/holidays", "hr.attendance.core"),
    **_r("GET", "/hr/attendance/export/csv", "hr.attendance.core"),
    **_r("GET", "/hr/attendance/export/excel", "hr.attendance.core"),

    # hr.attendance.shift_rostering
    **_r("GET", "/hr/attendance/shifts", "hr.attendance.shift_rostering"),
    **_r("POST", "/hr/attendance/shifts", "hr.attendance.shift_rostering"),
    **_r("GET", "/hr/attendance/shift-assignments", "hr.attendance.shift_rostering"),
    **_r("POST", "/hr/attendance/shift-assignments", "hr.attendance.shift_rostering"),
    **_r("POST", "/hr/attendance/shift-assignments/{assignment_id}/end", "hr.attendance.shift_rostering"),
    **_r("POST", "/hr/attendance/shifts/rosters", "hr.attendance.shift_rostering"),
    **_r("DELETE", "/hr/attendance/shifts/rosters/{roster_id}", "hr.attendance.shift_rostering"),

    # hr.leave.core
    **_r("GET", "/hr/leaves", "hr.leave.core"),
    **_r("POST", "/hr/leaves", "hr.leave.core"),
    **_r("PUT", "/hr/leaves/{leave_id}", "hr.leave.core"),
    **_r("GET", "/hr/leaves/balance", "hr.leave.core"),
    **_r("GET", "/hr/leaves/policy", "hr.leave.core"),
    **_r("POST", "/hr/leaves/policy/analyze", "hr.leave.core"),
    **_r("GET", "/hr/leaves/policy/imports/{import_id}", "hr.leave.core"),
    **_r("GET", "/hr/leaves/policy/imports/{import_id}/file", "hr.leave.core"),
    **_r("POST", "/hr/leaves/policy/imports/{import_id}/apply", "hr.leave.core"),
    **_r("POST", "/hr/leaves/policy/imports/{import_id}/discard", "hr.leave.core"),
    **_r("GET", "/hr/attendance/leaves", "hr.leave.core"),
    **_r("POST", "/hr/attendance/leaves", "hr.leave.core"),
    **_r("GET", "/hr/attendance/leaves/balance", "hr.leave.core"),

    # hr.assets.core
    **_r("GET", "/hr/assets", "hr.assets.core"),
    **_r("POST", "/hr/assets", "hr.assets.core"),
    **_r("GET", "/hr/assets/{asset_id}", "hr.assets.core"),
    **_r("PUT", "/hr/assets/{asset_id}", "hr.assets.core"),
    **_r("DELETE", "/hr/assets/{asset_id}", "hr.assets.core"),
    **_r("GET", "/hr/assets/requests", "hr.assets.core"),
    **_r("POST", "/hr/assets/requests", "hr.assets.core"),
    **_r("GET", "/hr/assets/requestable-types", "hr.assets.core"),
    **_r("GET", "/hr/assets/next-tag", "hr.assets.core"),
    **_r("GET", "/hr/assets/types", "hr.assets.core"),
    **_r("POST", "/hr/assets/types", "hr.assets.core"),
    **_r("DELETE", "/hr/assets/types", "hr.assets.core"),

    # hr.compensation.core
    **_r("GET", "/hr/compensation", "hr.compensation.core"),
    **_r("POST", "/hr/compensation/pay-grades", "hr.compensation.core"),
    **_r("GET", "/hr/compensation/pay-grades", "hr.compensation.core"),
    **_r("GET", "/hr/compensation/salary-structures", "hr.compensation.core"),
    **_r("POST", "/hr/compensation/salary-structures", "hr.compensation.core"),
    **_r("GET", "/hr/compensation/employee-compensation", "hr.compensation.core"),
    **_r("POST", "/hr/compensation/employee-compensation", "hr.compensation.core"),

    # hr.compliance.core
    **_r("GET", "/hr/compliance", "hr.compliance.core"),
    **_r("POST", "/hr/compliance", "hr.compliance.core"),
    **_r("GET", "/hr/compliance/audits", "hr.compliance.core"),
    **_r("POST", "/hr/compliance/audits", "hr.compliance.core"),
    **_r("GET", "/hr/compliance/risks", "hr.compliance.core"),
    **_r("POST", "/hr/compliance/violations", "hr.compliance.core"),

    # hr.engagement.surveys
    **_r("GET", "/hr/engagement", "hr.engagement.surveys"),
    **_r("POST", "/hr/engagement", "hr.engagement.surveys"),

    # hr.ess.core
    **_r("GET", "/hr/ess", "hr.ess.core"),
    **_r("POST", "/hr/ess", "hr.ess.core"),
    **_r("GET", "/hr/employees/me", "hr.ess.core"),
    **_r("PUT", "/hr/employees/me", "hr.ess.core"),

    # hr.lifecycle.offboarding (Offboarding module, My Exit, Offboarding Tasks)
    **_r("GET", "/hr/offboarding/dashboard", "hr.lifecycle.offboarding"),
    **_r("GET", "/hr/offboarding/meta", "hr.lifecycle.offboarding"),
    **_r("GET", "/hr/offboarding/notice-preview", "hr.lifecycle.offboarding"),
    **_r("GET", "/hr/offboarding/cases", "hr.lifecycle.offboarding"),
    **_r("POST", "/hr/offboarding/cases", "hr.lifecycle.offboarding"),
    **_r("GET", "/hr/offboarding/cases/export", "hr.lifecycle.offboarding"),
    **_r("GET", "/hr/offboarding/resignations", "hr.lifecycle.offboarding"),
    **_r("GET", "/hr/offboarding/cases/{case_id}", "hr.lifecycle.offboarding"),
    **_r("PATCH", "/hr/offboarding/cases/{case_id}", "hr.lifecycle.offboarding"),
    **_r("POST", "/hr/offboarding/cases/{case_id}/approve", "hr.lifecycle.offboarding"),
    **_r("POST", "/hr/offboarding/cases/{case_id}/reject", "hr.lifecycle.offboarding"),
    **_r("POST", "/hr/offboarding/cases/{case_id}/withdrawal", "hr.lifecycle.offboarding"),
    **_r("POST", "/hr/offboarding/cases/{case_id}/cancel", "hr.lifecycle.offboarding"),
    **_r("POST", "/hr/offboarding/cases/{case_id}/stop-access", "hr.lifecycle.offboarding"),
    **_r("POST", "/hr/offboarding/cases/{case_id}/close", "hr.lifecycle.offboarding"),
    **_r("GET", "/hr/offboarding/cases/{case_id}/activity", "hr.lifecycle.offboarding"),
    **_r("GET", "/hr/offboarding/cases/{case_id}/tasks", "hr.lifecycle.offboarding"),
    **_r("POST", "/hr/offboarding/cases/{case_id}/tasks", "hr.lifecycle.offboarding"),
    **_r("GET", "/hr/offboarding/tasks", "hr.lifecycle.offboarding"),
    **_r("PUT", "/hr/offboarding/tasks/{task_id}", "hr.lifecycle.offboarding"),
    **_r("GET", "/hr/offboarding/assets", "hr.lifecycle.offboarding"),
    **_r("POST", "/hr/offboarding/cases/{case_id}/assets/sync", "hr.lifecycle.offboarding"),
    **_r("PUT", "/hr/offboarding/assets/{return_id}", "hr.lifecycle.offboarding"),
    **_r("GET", "/hr/offboarding/settlements", "hr.lifecycle.offboarding"),
    **_r("GET", "/hr/offboarding/settlements/export", "hr.lifecycle.offboarding"),
    **_r("GET", "/hr/offboarding/cases/{case_id}/settlement", "hr.lifecycle.offboarding"),
    **_r("PUT", "/hr/offboarding/cases/{case_id}/settlement", "hr.lifecycle.offboarding"),
    **_r("POST", "/hr/offboarding/cases/{case_id}/settlement/{status}", "hr.lifecycle.offboarding"),
    **_r("GET", "/hr/offboarding/interviews", "hr.lifecycle.offboarding"),
    **_r("GET", "/hr/offboarding/cases/{case_id}/interview", "hr.lifecycle.offboarding"),
    **_r("POST", "/hr/offboarding/cases/{case_id}/interview/send", "hr.lifecycle.offboarding"),
    **_r("PUT", "/hr/offboarding/cases/{case_id}/interview", "hr.lifecycle.offboarding"),
    **_r("GET", "/hr/offboarding/cases/{case_id}/documents", "hr.lifecycle.offboarding"),
    **_r("POST", "/hr/offboarding/cases/{case_id}/documents", "hr.lifecycle.offboarding"),
    **_r("DELETE", "/hr/offboarding/cases/{case_id}/documents/{doc_id}", "hr.lifecycle.offboarding"),
    **_r("GET", "/hr/offboarding/cases/{case_id}/documents/{doc_id}/pdf", "hr.lifecycle.offboarding"),
    **_r("GET", "/hr/offboarding/settings", "hr.lifecycle.offboarding"),
    **_r("PUT", "/hr/offboarding/settings", "hr.lifecycle.offboarding"),
    **_r("POST", "/hr/offboarding/checklists", "hr.lifecycle.offboarding"),
    **_r("PUT", "/hr/offboarding/checklists/{template_id}", "hr.lifecycle.offboarding"),
    **_r("DELETE", "/hr/offboarding/checklists/{template_id}", "hr.lifecycle.offboarding"),
    **_r("GET", "/hr/me/offboarding", "hr.lifecycle.offboarding"),
    **_r("POST", "/hr/me/offboarding/resignation", "hr.lifecycle.offboarding"),
    **_r("POST", "/hr/me/offboarding/withdraw", "hr.lifecycle.offboarding"),
    **_r("GET", "/hr/me/offboarding/tasks", "hr.lifecycle.offboarding"),
    **_r("PUT", "/hr/me/offboarding/tasks/{task_id}", "hr.lifecycle.offboarding"),
    **_r("GET", "/hr/me/offboarding/interview", "hr.lifecycle.offboarding"),
    **_r("PUT", "/hr/me/offboarding/interview", "hr.lifecycle.offboarding"),
    **_r("GET", "/hr/me/offboarding/documents", "hr.lifecycle.offboarding"),
    **_r("GET", "/hr/me/offboarding/documents/{doc_id}/pdf", "hr.lifecycle.offboarding"),
    **_r("GET", "/hr/me/offboarding/assigned-tasks", "hr.lifecycle.offboarding"),
    **_r("PUT", "/hr/me/offboarding/assigned-tasks/{task_id}", "hr.lifecycle.offboarding"),
    **_r("POST", "/hr/me/offboarding/decisions/{case_id}/{decision}", "hr.lifecycle.offboarding"),

    # hr.onboarding.core
    **_r("GET", "/hr/onboarding/new-hires", "hr.onboarding.core"),
    **_r("POST", "/hr/onboarding/new-hires", "hr.onboarding.core"),
    **_r("GET", "/hr/onboarding/records", "hr.onboarding.core"),
    **_r("POST", "/hr/onboarding/records", "hr.onboarding.core"),
    **_r("GET", "/hr/onboarding/dashboard", "hr.onboarding.core"),
    **_r("GET", "/hr/onboarding/document-setup", "hr.onboarding.core"),
    **_r("POST", "/hr/onboarding/document-setup", "hr.onboarding.core"),

    # hr.performance.core
    **_r("GET", "/hr/performance", "hr.performance.core"),
    **_r("POST", "/hr/performance", "hr.performance.core"),
    **_r("GET", "/hr/performance/appraisals", "hr.performance.core"),
    **_r("POST", "/hr/performance/appraisals", "hr.performance.core"),
    **_r("GET", "/hr/performance/goals", "hr.performance.core"),
    **_r("POST", "/hr/performance/goals", "hr.performance.core"),
    **_r("GET", "/hr/performance/dashboard", "hr.performance.core"),
    **_r("GET", "/hr/performance/analytics", "hr.performance.core"),

    # hr.recruitment.core
    **_r("GET", "/hr/recruitment/requisitions", "hr.recruitment.core"),
    **_r("POST", "/hr/recruitment/requisitions", "hr.recruitment.core"),
    **_r("GET", "/hr/recruitment/candidates", "hr.recruitment.core"),
    **_r("POST", "/hr/recruitment/candidates", "hr.recruitment.core"),
    **_r("GET", "/hr/recruitment/interviews", "hr.recruitment.core"),
    **_r("POST", "/hr/recruitment/offers", "hr.recruitment.core"),
    **_r("GET", "/hr/recruitment/careers", "hr.recruitment.core"),
    **_r("PUT", "/hr/recruitment/careers/site", "hr.recruitment.core"),
    **_r("GET", "/hr/recruitment/requisitions/{req_id}/careers-posting", "hr.recruitment.core"),
    **_r("PUT", "/hr/recruitment/requisitions/{req_id}/careers-posting", "hr.recruitment.core"),

    # hr.travel.core
    **_r("GET", "/hr/travel", "hr.travel.core"),
    **_r("PUT", "/hr/travel/{travel_id}", "hr.travel.core"),
    **_r("GET", "/hr/travel-expenses", "hr.travel.core"),
    **_r("POST", "/hr/travel", "hr.travel.core"),
    **_r("POST", "/hr/travel/expenses", "hr.travel.core"),

    # hr.learning.core
    **_r("GET", "/hr/learning/courses", "hr.learning.core"),
    **_r("POST", "/hr/learning/courses", "hr.learning.core"),
    **_r("GET", "/hr/learning/courses/{course_id}", "hr.learning.core"),
    **_r("POST", "/hr/learning/courses/{course_id}/assign", "hr.learning.core"),
    **_r("GET", "/hr/learning/enrollments", "hr.learning.core"),
    **_r("POST", "/hr/learning/enrollments", "hr.learning.core"),
    **_r("GET", "/hr/learning/skills", "hr.learning.core"),
    **_r("POST", "/hr/learning/assessments", "hr.learning.core"),
    # Every remaining Assets, Learning and Travel route (audit A15, L18, T18): each module's whole API follows its plan feature.
    **_r("GET", "/hr/assets/categories", "hr.assets.core"),
    **_r("POST", "/hr/assets/categories", "hr.assets.core"),
    **_r("DELETE", "/hr/assets/categories/{cat_id}", "hr.assets.core"),
    **_r("PUT", "/hr/assets/categories/{cat_id}", "hr.assets.core"),
    **_r("GET", "/hr/assets/dashboard", "hr.assets.core"),
    **_r("GET", "/hr/assets/employee-options", "hr.assets.core"),
    **_r("GET", "/hr/assets/export/csv", "hr.assets.core"),
    **_r("GET", "/hr/assets/export/excel", "hr.assets.core"),
    **_r("GET", "/hr/assets/reports", "hr.assets.core"),
    **_r("POST", "/hr/assets/reports", "hr.assets.core"),
    **_r("PUT", "/hr/assets/requests/{req_id}/approve", "hr.assets.core"),
    **_r("PUT", "/hr/assets/requests/{req_id}/cancel", "hr.assets.core"),
    **_r("PUT", "/hr/assets/requests/{req_id}/fulfill", "hr.assets.core"),
    **_r("PUT", "/hr/assets/requests/{req_id}/reject", "hr.assets.core"),
    **_r("GET", "/hr/assets/settings", "hr.assets.core"),
    **_r("PUT", "/hr/assets/settings/{setting_key}", "hr.assets.core"),
    **_r("PUT", "/hr/assets/{asset_id}/assign", "hr.assets.core"),
    **_r("GET", "/hr/assets/{asset_id}/maintenance", "hr.assets.core"),
    **_r("POST", "/hr/assets/{asset_id}/maintenance", "hr.assets.core"),
    **_r("GET", "/hr/assets/{asset_id}/maintenance/{maint_id}", "hr.assets.core"),
    **_r("PUT", "/hr/assets/{asset_id}/maintenance/{maint_id}", "hr.assets.core"),
    **_r("PUT", "/hr/assets/{asset_id}/maintenance/{maint_id}/resolve", "hr.assets.core"),
    **_r("PUT", "/hr/assets/{asset_id}/return", "hr.assets.core"),
    **_r("PUT", "/hr/assets/{asset_id}/transfer", "hr.assets.core"),
    **_r("GET", "/hr/learning", "hr.learning.core"),
    **_r("GET", "/hr/learning/assessments", "hr.learning.core"),
    **_r("GET", "/hr/learning/assessments/attempts/{attempt_id}", "hr.learning.core"),
    **_r("POST", "/hr/learning/assessments/attempts/{attempt_id}/grade", "hr.learning.core"),
    **_r("GET", "/hr/learning/assessments/review-queue", "hr.learning.core"),
    **_r("POST", "/hr/learning/assessments/start", "hr.learning.core"),
    **_r("DELETE", "/hr/learning/assessments/{id}", "hr.learning.core"),
    **_r("GET", "/hr/learning/assessments/{id}", "hr.learning.core"),
    **_r("PUT", "/hr/learning/assessments/{id}", "hr.learning.core"),
    **_r("GET", "/hr/learning/assessments/{id}/attempts", "hr.learning.core"),
    **_r("POST", "/hr/learning/assessments/{id}/attempts/{attempt_id}/submit", "hr.learning.core"),
    **_r("GET", "/hr/learning/assessments/{id}/questions", "hr.learning.core"),
    **_r("POST", "/hr/learning/assessments/{id}/questions", "hr.learning.core"),
    **_r("DELETE", "/hr/learning/assessments/{id}/questions/{q_id}", "hr.learning.core"),
    **_r("PUT", "/hr/learning/assessments/{id}/questions/{q_id}", "hr.learning.core"),
    **_r("GET", "/hr/learning/calendar", "hr.learning.core"),
    **_r("POST", "/hr/learning/calendar", "hr.learning.core"),
    **_r("DELETE", "/hr/learning/calendar/{id}", "hr.learning.core"),
    **_r("GET", "/hr/learning/calendar/{id}", "hr.learning.core"),
    **_r("PUT", "/hr/learning/calendar/{id}", "hr.learning.core"),
    **_r("GET", "/hr/learning/certifications", "hr.learning.core"),
    **_r("POST", "/hr/learning/certifications", "hr.learning.core"),
    **_r("DELETE", "/hr/learning/certifications/{id}", "hr.learning.core"),
    **_r("GET", "/hr/learning/certifications/{id}", "hr.learning.core"),
    **_r("PUT", "/hr/learning/certifications/{id}", "hr.learning.core"),
    **_r("DELETE", "/hr/learning/courses/{course_id}", "hr.learning.core"),
    **_r("PUT", "/hr/learning/courses/{course_id}", "hr.learning.core"),
    **_r("GET", "/hr/learning/dashboard", "hr.learning.core"),
    **_r("DELETE", "/hr/learning/enrollments/{id}", "hr.learning.core"),
    **_r("GET", "/hr/learning/enrollments/{id}", "hr.learning.core"),
    **_r("PUT", "/hr/learning/enrollments/{id}", "hr.learning.core"),
    **_r("GET", "/hr/learning/paths", "hr.learning.core"),
    **_r("POST", "/hr/learning/paths", "hr.learning.core"),
    **_r("DELETE", "/hr/learning/paths/{path_id}", "hr.learning.core"),
    **_r("GET", "/hr/learning/paths/{path_id}", "hr.learning.core"),
    **_r("PUT", "/hr/learning/paths/{path_id}", "hr.learning.core"),
    **_r("POST", "/hr/learning/paths/{path_id}/items", "hr.learning.core"),
    **_r("DELETE", "/hr/learning/paths/{path_id}/items/{item_id}", "hr.learning.core"),
    **_r("PUT", "/hr/learning/paths/{path_id}/items/{item_id}", "hr.learning.core"),
    **_r("GET", "/hr/learning/programs", "hr.learning.core"),
    **_r("POST", "/hr/learning/programs", "hr.learning.core"),
    **_r("DELETE", "/hr/learning/programs/{prog_id}", "hr.learning.core"),
    **_r("GET", "/hr/learning/programs/{prog_id}", "hr.learning.core"),
    **_r("PUT", "/hr/learning/programs/{prog_id}", "hr.learning.core"),
    **_r("GET", "/hr/learning/programs/{prog_id}/assignments", "hr.learning.core"),
    **_r("POST", "/hr/learning/programs/{prog_id}/assignments", "hr.learning.core"),
    **_r("DELETE", "/hr/learning/programs/{prog_id}/assignments/{assign_id}", "hr.learning.core"),
    **_r("PUT", "/hr/learning/programs/{prog_id}/assignments/{assign_id}", "hr.learning.core"),
    **_r("GET", "/hr/learning/reports/certifications", "hr.learning.core"),
    **_r("GET", "/hr/learning/reports/certifications/csv", "hr.learning.core"),
    **_r("GET", "/hr/learning/reports/certifications/excel", "hr.learning.core"),
    **_r("GET", "/hr/learning/reports/course-completion", "hr.learning.core"),
    **_r("GET", "/hr/learning/reports/course-completion/csv", "hr.learning.core"),
    **_r("GET", "/hr/learning/reports/course-completion/excel", "hr.learning.core"),
    **_r("GET", "/hr/learning/reports/skill-gap", "hr.learning.core"),
    **_r("GET", "/hr/learning/reports/skill-gap/csv", "hr.learning.core"),
    **_r("GET", "/hr/learning/reports/skill-gap/excel", "hr.learning.core"),
    **_r("POST", "/hr/learning/skills", "hr.learning.core"),
    **_r("DELETE", "/hr/learning/skills/{id}", "hr.learning.core"),
    **_r("GET", "/hr/learning/skills/{id}", "hr.learning.core"),
    **_r("PUT", "/hr/learning/skills/{id}", "hr.learning.core"),
    **_r("PUT", "/hr/travel-expenses/{expense_id}", "hr.travel.core"),
    **_r("GET", "/hr/travel/dashboard", "hr.travel.core"),
    **_r("GET", "/hr/travel/settings", "hr.travel.core"),
    **_r("PUT", "/hr/travel/settings", "hr.travel.core"),
    **_r("DELETE", "/hr/travel/{travel_id}", "hr.travel.core"),
    **_r("GET", "/hr/travel/{travel_id}", "hr.travel.core"),

    # hr.documents.core
    **_r("GET", "/hr/documents", "hr.documents.core"),
    **_r("GET", "/hr/documents/{document_id}", "hr.documents.core"),
    **_r("PUT", "/hr/documents/{document_id}", "hr.documents.core"),
    **_r("DELETE", "/hr/documents/{document_id}", "hr.documents.core"),
    **_r("GET", "/hr/document-folders", "hr.documents.core"),
    **_r("POST", "/hr/document-folders", "hr.documents.core"),
    **_r("DELETE", "/hr/document-folders/{folder_id}", "hr.documents.core"),

    # Uploading, versioning and approving documents is core document handling, included in every plan.
    **_r("POST", "/hr/documents/upload", "hr.documents.core"),
    **_r("POST", "/hr/documents/{document_id}/versions", "hr.documents.core"),
    **_r("POST", "/hr/documents/{document_id}/approve", "hr.documents.core"),
    # Admin-side document handling that was missing from the map (reject must be gated exactly like approve).
    # Self-service reads (file, download-link, assigned-to-me) stay ungated so shared documents remain openable.
    **_r("POST", "/hr/documents/{document_id}/reject", "hr.documents.core"),
    **_r("PATCH", "/hr/documents/{document_id}/status", "hr.documents.core"),
    **_r("GET", "/hr/documents/approvals/pending", "hr.documents.core"),
    **_r("GET", "/hr/documents/approvals/audit-log", "hr.documents.core"),
    **_r("GET", "/hr/documents/dashboard/stats", "hr.documents.core"),
    **_r("GET", "/hr/documents/{document_id}/versions", "hr.documents.core"),
    **_r("GET", "/hr/documents/{document_id}/assignments", "hr.documents.core"),
    **_r("DELETE", "/hr/documents/assignments/{assignment_id}", "hr.documents.core"),
    **_r("GET", "/hr/document-folders/{folder_id}/breadcrumb", "hr.documents.core"),
    **_r("PATCH", "/hr/document-folders/{folder_id}", "hr.documents.core"),
    # Documents module (ZHR-DOCS-ARCH-001): my documents and the versioned approval workflow.
    **_r("GET", "/hr/me/documents/counts", "hr.documents.core"),
    **_r("GET", "/hr/automation/catalog", "hr.documents.workflow"),
    **_r("GET", "/hr/automation/rules", "hr.documents.workflow"),
    **_r("POST", "/hr/automation/rules", "hr.documents.workflow"),
    **_r("POST", "/hr/automation/rules/dry-run", "hr.documents.workflow"),
    **_r("GET", "/hr/automation/rules/{rule_id}", "hr.documents.workflow"),
    **_r("PATCH", "/hr/automation/rules/{rule_id}", "hr.documents.workflow"),
    **_r("DELETE", "/hr/automation/rules/{rule_id}", "hr.documents.workflow"),
    **_r("POST", "/hr/automation/rules/{rule_id}/status", "hr.documents.workflow"),
    **_r("POST", "/hr/automation/rules/{rule_id}/dry-run", "hr.documents.workflow"),
    **_r("GET", "/hr/automation/runs", "hr.documents.workflow"),
    **_r("GET", "/hr/automation/runs/{run_id}", "hr.documents.workflow"),
    **_r("POST", "/hr/automation/runs/{run_id}/retry", "hr.documents.workflow"),
    **_r("GET", "/hr/automation/settings", "hr.documents.workflow"),
    **_r("PUT", "/hr/automation/settings", "hr.documents.workflow"),
    **_r("GET", "/hr/automation/templates", "hr.documents.workflow"),
    **_r("GET", "/hr/automation/retention-policies", "hr.documents.workflow"),
    **_r("PUT", "/hr/automation/retention-policies/{scope}/{key}", "hr.documents.workflow"),
    **_r("DELETE", "/hr/automation/retention-policies/{scope}/{key}", "hr.documents.workflow"),
    **_r("PUT", "/hr/automation/templates/{key}/{channel}", "hr.documents.workflow"),
    **_r("DELETE", "/hr/automation/templates/{key}/{channel}", "hr.documents.workflow"),
    **_r("POST", "/hr/automation/templates/{key}/{channel}/preview", "hr.documents.workflow"),
    **_r("GET", "/hr/me/documents/categories", "hr.documents.core"),
    **_r("GET", "/hr/me/documents", "hr.documents.core"),
    **_r("POST", "/hr/me/documents", "hr.documents.core"),
    **_r("DELETE", "/hr/me/documents/{document_id}", "hr.documents.core"),
    **_r("POST", "/hr/documents/{document_id}/decision/approve", "hr.documents.core"),
    **_r("POST", "/hr/documents/{document_id}/decision/reject", "hr.documents.core"),
    **_r("POST", "/hr/documents/{document_id}/request-reupload", "hr.documents.core"),
    **_r("POST", "/hr/documents/approvals/bulk-approve", "hr.documents.core"),
    **_r("POST", "/hr/documents/{document_id}/review-lock", "hr.documents.core"),
    **_r("DELETE", "/hr/documents/{document_id}/review-lock", "hr.documents.core"),
    **_r("GET", "/hr/documents/approvals", "hr.documents.core"),
    **_r("GET", "/hr/documents/approvals/summary", "hr.documents.core"),
    **_r("GET", "/hr/documents/audit", "hr.documents.core"),
    **_r("GET", "/hr/documents/audit.csv", "hr.documents.core"),
    **_r("GET", "/hr/documents/employees", "hr.documents.core"),
    **_r("GET", "/hr/documents/employees/summary", "hr.documents.core"),
    **_r("GET", "/hr/documents/employees/{employee_id}", "hr.documents.core"),
    **_r("GET", "/hr/documents/employees/{employee_id}/categories/{category_id}/files", "hr.documents.core"),
    **_r("POST", "/hr/documents/employees/{employee_id}/reminders", "hr.documents.core"),
    **_r("POST", "/hr/documents/reminders/bulk", "hr.documents.bulk_distribution"),
    **_r("DELETE", "/hr/documents/reminders/{reminder_id}", "hr.documents.core"),
    **_r("GET", "/hr/documents/employees/{employee_id}/export.zip", "hr.documents.core"),
    **_r("GET", "/hr/documents/employee-categories", "hr.documents.core"),
    **_r("POST", "/hr/documents/employee-categories", "hr.documents.core"),
    **_r("PATCH", "/hr/documents/employee-categories/{category_id}", "hr.documents.core"),
    **_r("DELETE", "/hr/documents/employee-categories/{category_id}", "hr.documents.core"),
    **_r("GET", "/hr/documents/company-categories", "hr.documents.core"),
    **_r("POST", "/hr/documents/company-categories", "hr.documents.core"),
    **_r("PATCH", "/hr/documents/company-categories/{category_id}", "hr.documents.core"),
    **_r("DELETE", "/hr/documents/company-categories/{category_id}", "hr.documents.core"),
    **_r("GET", "/hr/documents/company-categories/{category_id}/items", "hr.documents.core"),
    **_r("GET", "/hr/documents/company/files", "hr.documents.core"),
    **_r("POST", "/hr/documents/company-categories/{category_id}/files", "hr.documents.core"),
    **_r("POST", "/hr/documents/company/{document_id}/versions", "hr.documents.core"),
    **_r("GET", "/hr/documents/company/{document_id}/versions", "hr.documents.core"),
    **_r("POST", "/hr/documents/company/{document_id}/publish", "hr.documents.core"),
    **_r("POST", "/hr/documents/company/{document_id}/unpublish", "hr.documents.core"),
    **_r("DELETE", "/hr/documents/company/{document_id}", "hr.documents.core"),
    **_r("GET", "/hr/documents/access/{target_type}/{target_id}", "hr.documents.core"),
    **_r("PUT", "/hr/documents/access/{target_type}/{target_id}", "hr.documents.core"),
    **_r("POST", "/hr/documents/access/preview", "hr.documents.core"),
    **_r("PUT", "/hr/documents/access/bulk", "hr.documents.core"),
    **_r("GET", "/hr/documents/email-status", "hr.documents.core"),
    **_r("POST", "/hr/documents/shares/email", "hr.documents.core"),
    **_r("GET", "/hr/documents/shares", "hr.documents.core"),
    **_r("POST", "/hr/documents/shares/{share_id}/retry", "hr.documents.core"),
    **_r("GET", "/hr/documents/company/{document_id}/acknowledgements", "hr.documents.core"),
    **_r("POST", "/hr/documents/company/{document_id}/acknowledgements/remind", "hr.documents.core"),
    **_r("GET", "/hr/me/company-documents", "hr.documents.core"),
    **_r("POST", "/hr/me/company-documents/{document_id}/acknowledge", "hr.documents.core"),

    # hr.documents.bulk_distribution: pushing a document out to many employees is the Advanced feature.
    **_r("POST", "/hr/documents/{document_id}/assign", "hr.documents.bulk_distribution"),
    **_r("POST", "/hr/document-folders/{folder_id}/assign", "hr.documents.bulk_distribution"),

    # Document template engine (app/modules/doc_templates, ZHR-ELT-TPL-001). Self-service reads/sign/acknowledge, legal
    # entities and the public signing/verification routes are deliberately ungated: issued obligations must stay completable.
    # hr.documents.templates: catalogue, content lifecycle, generation, approval, issue and governance reports.
    **_r("GET", "/hr/templates", "hr.documents.templates"),
    **_r("GET", "/hr/templates/families", "hr.documents.templates"),
    **_r("GET", "/hr/templates/fields", "hr.documents.templates"),
    **_r("GET", "/hr/templates/settings", "hr.documents.templates"),
    **_r("PUT", "/hr/templates/settings", "hr.documents.templates"),
    **_r("GET", "/hr/templates/packs", "hr.documents.templates"),
    **_r("POST", "/hr/templates/packs", "hr.documents.templates"),
    **_r("GET", "/hr/templates/packs/{pack_id}", "hr.documents.templates"),
    **_r("PUT", "/hr/templates/packs/{pack_id}", "hr.documents.templates"),
    **_r("POST", "/hr/templates/packs/{pack_id}/submit", "hr.documents.templates"),
    **_r("POST", "/hr/templates/packs/{pack_id}/activate", "hr.documents.templates"),
    **_r("POST", "/hr/templates/packs/{pack_id}/{action}", "hr.documents.templates"),
    **_r("GET", "/hr/templates/clauses", "hr.documents.templates"),
    **_r("POST", "/hr/templates/clauses", "hr.documents.templates"),
    **_r("GET", "/hr/templates/clauses/{clause_id}", "hr.documents.templates"),
    **_r("PUT", "/hr/templates/clauses/{clause_id}", "hr.documents.templates"),
    **_r("POST", "/hr/templates/clauses/{clause_id}/{action}", "hr.documents.templates"),
    **_r("GET", "/hr/templates/variants/{variant_id}", "hr.documents.templates"),
    **_r("PUT", "/hr/templates/variants/{variant_id}", "hr.documents.templates"),
    **_r("POST", "/hr/templates/variants/{variant_id}/validate", "hr.documents.templates"),
    **_r("POST", "/hr/templates/variants/{variant_id}/preview", "hr.documents.templates"),
    **_r("POST", "/hr/templates/variants/{variant_id}/submit-review", "hr.documents.templates"),
    **_r("POST", "/hr/templates/variants/{variant_id}/approve-legal", "hr.documents.templates"),
    **_r("POST", "/hr/templates/variants/{variant_id}/release", "hr.documents.tenant_attestation"),
    **_r("POST", "/hr/templates/variants/{variant_id}/suspend", "hr.documents.templates"),
    **_r("POST", "/hr/templates/variants/{variant_id}/retire", "hr.documents.templates"),
    **_r("GET", "/hr/templates/variants/{variant_id}/diff/{other_id}", "hr.documents.templates"),
    **_r("GET", "/hr/templates/{canonical_id}", "hr.documents.templates"),
    **_r("POST", "/hr/templates/{canonical_id}/variants", "hr.documents.templates"),
    **_r("POST", "/hr/generated-documents/preflight", "hr.documents.templates"),
    **_r("POST", "/hr/generated-documents/generate", "hr.documents.templates"),
    **_r("POST", "/hr/generated-documents/bulk-generate", "hr.documents.templates"),
    **_r("GET", "/hr/generated-documents/bulk-runs/{run_id}", "hr.documents.templates"),
    **_r("GET", "/hr/generated-documents", "hr.documents.templates"),
    **_r("GET", "/hr/generated-documents/{document_id}", "hr.documents.templates"),
    **_r("GET", "/hr/generated-documents/{document_id}/preview", "hr.documents.templates"),
    **_r("POST", "/hr/generated-documents/{document_id}/download-link", "hr.documents.templates"),
    **_r("GET", "/hr/generated-documents/{document_id}/timeline", "hr.documents.templates"),
    **_r("POST", "/hr/generated-documents/{document_id}/approve", "hr.documents.templates"),
    **_r("POST", "/hr/generated-documents/{document_id}/reject", "hr.documents.templates"),
    **_r("POST", "/hr/generated-documents/{document_id}/issue", "hr.documents.templates"),
    **_r("POST", "/hr/generated-documents/{document_id}/cancel", "hr.documents.templates"),
    **_r("POST", "/hr/generated-documents/{document_id}/correct", "hr.documents.templates"),
    **_r("POST", "/hr/generated-documents/{document_id}/legal-hold", "hr.documents.templates"),
    **_r("POST", "/hr/generated-documents/{document_id}/release-hold", "hr.documents.templates"),
    **_r("POST", "/hr/generated-documents/{document_id}/name-override", "hr.documents.templates"),
    **_r("POST", "/hr/generated-documents/{document_id}/employer-sign/otp", "hr.documents.templates"),
    **_r("POST", "/hr/generated-documents/{document_id}/employer-sign", "hr.documents.templates"),
    **_r("GET", "/hr/generated-documents/governance/register", "hr.documents.templates"),
    **_r("GET", "/hr/generated-documents/governance/approvals", "hr.documents.templates"),
    **_r("GET", "/hr/generated-documents/governance/approvals/{record_id}", "hr.documents.templates"),
    **_r("GET", "/hr/generated-documents/governance/versions", "hr.documents.templates"),
    **_r("GET", "/hr/generated-documents/governance/generation-instructions", "hr.documents.templates"),
    **_r("GET", "/hr/generated-documents/governance/generation-instructions/{document_id}", "hr.documents.templates"),
    **_r("GET", "/hr/generated-documents/governance/workflow-approvals/{document_id}", "hr.documents.templates"),
    **_r("GET", "/hr/generated-documents/governance/signature-evidence/{document_id}", "hr.documents.templates"),
    **_r("GET", "/hr/generated-documents/governance/acknowledgements", "hr.documents.templates"),
    **_r("GET", "/hr/generated-documents/governance/acknowledgements/{ack_id}", "hr.documents.templates"),
    **_r("GET", "/hr/generated-documents/governance/distributions/{distribution_id}", "hr.documents.templates"),
    **_r("GET", "/hr/generated-documents/governance/expiries", "hr.documents.templates"),
    **_r("PUT", "/hr/generated-documents/governance/expiries/{item_id}", "hr.documents.templates"),
    **_r("GET", "/hr/generated-documents/governance/supersessions", "hr.documents.templates"),
    **_r("GET", "/hr/generated-documents/governance/supersessions/{supersession_id}", "hr.documents.templates"),
    # Prompt 2 document flows: offer letters, requisition/interview records, privacy notices and rejections (recruitment);
    # job descriptions and headcount/position/succession authorizations (workforce); new-starter forms, checklists, probation.
    **_r("GET", "/hr/recruitment/insights", "hr.recruitment.core"),
    **_r("GET", "/hr/recruitment/offer-letter-setup", "hr.recruitment.core"),
    **_r("POST", "/hr/recruitment/offer-letter-setup", "hr.recruitment.core"),
    **_r("GET", "/hr/recruitment/offer-letter-template", "hr.recruitment.core"),
    **_r("GET", "/hr/recruitment/offer-letter-template/offer-fields", "hr.recruitment.core"),
    **_r("POST", "/hr/recruitment/offer-letter-template/upload", "hr.recruitment.core"),
    **_r("PUT", "/hr/recruitment/offer-letter-template/draft/mappings", "hr.recruitment.core"),
    **_r("GET", "/hr/recruitment/offer-letter-template/preview", "hr.recruitment.core"),
    **_r("POST", "/hr/recruitment/offer-letter-template/activate", "hr.recruitment.core"),
    **_r("POST", "/hr/recruitment/offer-letter-template/edit", "hr.recruitment.core"),
    **_r("DELETE", "/hr/recruitment/offer-letter-template/active", "hr.recruitment.core"),
    **_r("DELETE", "/hr/recruitment/offer-letter-template/draft", "hr.recruitment.core"),
    **_r("PUT", "/hr/recruitment/offer-letter-template/spots", "hr.recruitment.core"),
    **_r("GET", "/hr/recruitment/privacy-settings", "hr.recruitment.core"),
    **_r("PUT", "/hr/recruitment/privacy-settings", "hr.recruitment.core"),
    **_r("GET", "/hr/recruitment/offers/{offer_id}/document", "hr.recruitment.core"),
    **_r("PUT", "/hr/recruitment/offers/{offer_id}/letter-values", "hr.recruitment.core"),
    **_r("GET", "/hr/recruitment/offers/{offer_id}/letter/preflight", "hr.recruitment.core"),
    **_r("GET", "/hr/recruitment/offers/{offer_id}/letter/readiness", "hr.recruitment.core"),
    **_r("POST", "/hr/recruitment/offers/{offer_id}/approve", "hr.recruitment.core"),
    **_r("POST", "/hr/recruitment/offers/{offer_id}/letter", "hr.recruitment.core"),
    **_r("POST", "/hr/recruitment/offers/{offer_id}/letter/issue", "hr.recruitment.core"),
    **_r("POST", "/hr/recruitment/offers/{offer_id}/amend", "hr.recruitment.core"),
    **_r("POST", "/hr/recruitment/offers/{offer_id}/withdrawal", "hr.recruitment.core"),
    **_r("POST", "/hr/recruitment/offers/{offer_id}/conditions/{index}/clear", "hr.recruitment.core"),
    **_r("GET", "/hr/recruitment/candidates/{candidate_id}/documents-status", "hr.recruitment.core"),
    **_r("POST", "/hr/recruitment/candidates/{candidate_id}/privacy-notice", "hr.recruitment.core"),
    **_r("POST", "/hr/recruitment/candidates/bulk-reject", "hr.recruitment.core"),
    **_r("POST", "/hr/recruitment/candidates/{candidate_id}/resume", "hr.recruitment.core"),
    **_r("GET", "/hr/recruitment/candidates/{candidate_id}/resume", "hr.recruitment.core"),
    **_r("POST", "/hr/recruitment/interviews/{interview_id}/scorecard", "hr.recruitment.core"),
    **_r("GET", "/hr/recruitment/requisitions/{req_id}/scorecards", "hr.recruitment.core"),
    **_r("GET", "/hr/recruitment/requisitions/{req_id}/authorization", "hr.recruitment.core"),
    **_r("GET", "/hr/workforce/job-descriptions", "hr.workforce_planning.core"),
    **_r("POST", "/hr/workforce/job-descriptions", "hr.workforce_planning.core"),
    **_r("GET", "/hr/workforce/job-descriptions/{jd_id}", "hr.workforce_planning.core"),
    **_r("PUT", "/hr/workforce/job-descriptions/{jd_id}", "hr.workforce_planning.core"),
    **_r("POST", "/hr/workforce/job-descriptions/{jd_id}/language-check", "hr.workforce_planning.core"),
    **_r("POST", "/hr/workforce/job-descriptions/{jd_id}/submit", "hr.workforce_planning.core"),
    **_r("POST", "/hr/workforce/job-descriptions/{jd_id}/decision", "hr.workforce_planning.core"),
    **_r("POST", "/hr/workforce/job-descriptions/{jd_id}/new-version", "hr.workforce_planning.core"),
    **_r("POST", "/hr/workforce/headcount/{hc_id}/submit", "hr.workforce_planning.core"),
    **_r("POST", "/hr/workforce/headcount/{hc_id}/decision", "hr.workforce_planning.core"),
    **_r("GET", "/hr/workforce/headcount/{hc_id}/authorization", "hr.workforce_planning.core"),
    **_r("POST", "/hr/workforce/positions/{designation_id}/request", "hr.workforce_planning.core"),
    **_r("POST", "/hr/workforce/positions/{designation_id}/decision", "hr.workforce_planning.core"),
    **_r("GET", "/hr/workforce/positions/{designation_id}/authorization", "hr.workforce_planning.core"),
    **_r("POST", "/hr/workforce/succession/{succ_id}/submit", "hr.workforce_planning.core"),
    **_r("POST", "/hr/workforce/succession/{succ_id}/decision", "hr.workforce_planning.core"),
    **_r("GET", "/hr/workforce/succession/{succ_id}/plan-document", "hr.workforce_planning.core"),
    **_r("GET", "/hr/onboarding/new-hires/{hire_id}/forms", "hr.onboarding.core"),
    **_r("GET", "/hr/onboarding/new-hires/{hire_id}/documents-status", "hr.onboarding.core"),
    **_r("POST", "/hr/onboarding/forms/{sub_id}/verify", "hr.onboarding.core"),
    **_r("POST", "/hr/onboarding/forms/{sub_id}/return", "hr.onboarding.core"),
    **_r("GET", "/hr/onboarding/forms/{sub_id}/reveal", "hr.onboarding.core"),
    **_r("GET", "/hr/onboarding/payroll-verifications", "hr.onboarding.core"),
    **_r("GET", "/hr/onboarding/finance-viewers", "hr.onboarding.core"),
    **_r("PUT", "/hr/onboarding/finance-viewers", "hr.onboarding.core"),
    **_r("PUT", "/hr/onboarding/checklist-items/{item_id}/exception", "hr.onboarding.core"),
    **_r("GET", "/hr/onboarding/my-tasks", "hr.onboarding.core"),
    **_r("PUT", "/hr/onboarding/my-tasks/{item_id}", "hr.onboarding.core"),
    **_r("POST", "/hr/onboarding/probation/{employee_id}", "hr.onboarding.core"),
    # hr.documents.policies: policy distribution and acknowledgement tracking (HR-DOC-014).
    **_r("GET", "/hr/policy-distributions", "hr.documents.policies"),
    **_r("POST", "/hr/policy-distributions", "hr.documents.policies"),
    **_r("GET", "/hr/policy-distributions/{distribution_id}", "hr.documents.policies"),
    **_r("PUT", "/hr/policy-distributions/{distribution_id}", "hr.documents.policies"),
    **_r("POST", "/hr/policy-distributions/{distribution_id}/publish", "hr.documents.policies"),
    **_r("POST", "/hr/policy-distributions/{distribution_id}/close", "hr.documents.policies"),

    # hr.workforce_planning.core
    **_r("GET", "/hr/workforce-planning", "hr.workforce_planning.core"),
    **_r("POST", "/hr/workforce-planning", "hr.workforce_planning.core"),
    **_r("GET", "/hr/workforce/plans", "hr.workforce_planning.core"),
    **_r("POST", "/hr/workforce/plans", "hr.workforce_planning.core"),
    **_r("GET", "/hr/workforce/headcount", "hr.workforce_planning.core"),
    **_r("POST", "/hr/workforce/headcount", "hr.workforce_planning.core"),
    **_r("GET", "/hr/workforce/succession", "hr.workforce_planning.core"),
    **_r("POST", "/hr/workforce/succession", "hr.workforce_planning.core"),
    # Prompt 3 document flows: policy library / hub / Mira sync, leave records, working-time requests and notices,
    # compensation approvals and letters.
    **_r("GET", "/hr/policies", "hr.documents.policies"),
    **_r("GET", "/hr/policies/settings", "hr.documents.policies"),
    **_r("PUT", "/hr/policies/settings", "hr.documents.policies"),
    **_r("POST", "/hr/policies/audience-preview", "hr.documents.policies"),
    **_r("POST", "/hr/policies/distributions/{distribution_id}/knowledge-sync", "hr.documents.policies"),
    **_r("GET", "/hr/me/policies", "hr.documents.policies"),
    **_r("GET", "/hr/leave-documents/{leave_id}", "hr.leave.core"),
    **_r("POST", "/hr/leave-documents/{leave_id}/confirm-family-leave", "hr.leave.core"),
    **_r("GET", "/hr/leave-documents/{leave_id}/sensitive-reason", "hr.leave.core"),
    **_r("GET", "/hr/leave-documents/settings/current", "hr.leave.core"),
    **_r("PUT", "/hr/leave-documents/settings/current", "hr.leave.core"),
    **_r("GET", "/hr/time/overtime", "hr.attendance.core"),
    **_r("POST", "/hr/time/overtime", "hr.attendance.core"),
    **_r("POST", "/hr/time/overtime/{request_id}/decision", "hr.attendance.core"),
    **_r("GET", "/hr/time/corrections", "hr.attendance.core"),
    **_r("POST", "/hr/time/corrections", "hr.attendance.core"),
    **_r("POST", "/hr/time/corrections/{request_id}/decision", "hr.attendance.core"),
    **_r("POST", "/hr/time/rosters/publish", "hr.attendance.shift_rostering"),
    **_r("POST", "/hr/time/rosters/change", "hr.attendance.shift_rostering"),
    **_r("GET", "/hr/time/documents/{kind}/{record_id}", "hr.attendance.core"),
    **_r("GET", "/hr/time/settings", "hr.attendance.core"),
    **_r("PUT", "/hr/time/settings", "hr.attendance.core"),
    **_r("GET", "/hr/compensation-documents/revisions", "hr.compensation.core"),
    **_r("POST", "/hr/compensation-documents/revisions", "hr.compensation.core"),
    **_r("POST", "/hr/compensation-documents/revisions/{revision_id}/submit", "hr.compensation.core"),
    **_r("POST", "/hr/compensation-documents/revisions/{revision_id}/decision", "hr.compensation.core"),
    **_r("GET", "/hr/compensation-documents/allowance-awards", "hr.compensation.core"),
    **_r("POST", "/hr/compensation-documents/allowance-awards", "hr.compensation.core"),
    **_r("POST", "/hr/compensation-documents/allowance-awards/{allowance_id}/decision", "hr.compensation.core"),
    **_r("POST", "/hr/compensation-documents/expenses/{expense_id}/decision", "hr.travel.core"),
    **_r("POST", "/hr/compensation-documents/statements/run", "hr.compensation.core"),
    **_r("GET", "/hr/compensation-documents/documents/{kind}/{record_id}", "hr.compensation.core"),
    **_r("GET", "/hr/compensation-documents/settings", "hr.compensation.core"),
    **_r("PUT", "/hr/compensation-documents/settings", "hr.compensation.core"),
    **_r("GET", "/hr/me/compensation", "hr.compensation.core"),
    **_r("POST", "/hr/me/compensation/statement", "hr.compensation.core"),
    # Prompt 4: probation, appraisals, PIPs, training records, employment changes, go-live tooling
    **_r("GET", "/hr/changes", "hr.core.employees"),
    **_r("POST", "/hr/changes", "hr.core.employees"),
    **_r("POST", "/hr/changes/bulk-manager-change", "hr.documents.bulk"),
    **_r("POST", "/hr/changes/{event_id}/decision", "hr.core.employees"),
    **_r("POST", "/hr/changes/{event_id}/complete", "hr.core.employees"),
    **_r("GET", "/hr/changes/{event_id}/documents", "hr.core.employees"),
    **_r("GET", "/hr/me/transfer-requests", "hr.core.employees"),
    **_r("POST", "/hr/me/transfer-requests", "hr.core.employees"),
    **_r("GET", "/hr/performance-documents/probation-reviews", "hr.performance.cycles"),
    # review cycles and My Performance
    **_r("GET", "/hr/performance-cycles", "hr.performance.cycles"),
    **_r("POST", "/hr/performance-cycles", "hr.performance.cycles"),
    **_r("GET", "/hr/performance-cycles/{cycle_id}", "hr.performance.cycles"),
    **_r("POST", "/hr/performance-cycles/{cycle_id}/close", "hr.performance.cycles"),
    **_r("POST", "/hr/performance-cycles/{cycle_id}/remind", "hr.performance.cycles"),
    **_r("GET", "/hr/me/performance/overview", "hr.performance.core"),
    **_r("POST", "/hr/me/performance/goals", "hr.performance.core"),
    **_r("PUT", "/hr/me/performance/goals/{goal_id}/progress", "hr.performance.core"),
    **_r("POST", "/hr/me/performance/pips/{pip_id}/comments", "hr.performance.cycles"),
    **_r("GET", "/hr/me/performance/appraisals", "hr.performance.cycles"),
    **_r("POST", "/hr/performance-documents/probation-reviews", "hr.performance.cycles"),
    **_r("POST", "/hr/performance-documents/probation-reviews/{review_id}/issue", "hr.performance.cycles"),
    **_r("POST", "/hr/performance-documents/probation/{employee_id}/outcome", "hr.performance.cycles"),
    **_r("POST", "/hr/performance-documents/appraisals/{appraisal_id}/manager-assessment", "hr.performance.cycles"),
    **_r("POST", "/hr/performance-documents/appraisals/{appraisal_id}/calibrate", "hr.performance.cycles"),
    **_r("POST", "/hr/performance-documents/appraisals/{appraisal_id}/finalise", "hr.performance.cycles"),
    **_r("GET", "/hr/performance-documents/appraisals/{appraisal_id}/documents", "hr.performance.cycles"),
    **_r("GET", "/hr/performance-documents/pips", "hr.performance.cycles"),
    **_r("POST", "/hr/performance-documents/pips", "hr.performance.cycles"),
    **_r("POST", "/hr/performance-documents/pips/{pip_id}/submit", "hr.performance.cycles"),
    **_r("POST", "/hr/performance-documents/pips/{pip_id}/decision", "hr.performance.cycles"),
    **_r("POST", "/hr/performance-documents/pips/{pip_id}/reviews", "hr.performance.cycles"),
    **_r("POST", "/hr/performance-documents/pips/{pip_id}/outcome", "hr.performance.cycles"),
    **_r("GET", "/hr/me/performance/probation-reviews", "hr.performance.cycles"),
    **_r("POST", "/hr/me/performance/probation-reviews/{review_id}/comments", "hr.performance.cycles"),
    **_r("POST", "/hr/me/performance/appraisals/{appraisal_id}/self-assessment", "hr.performance.cycles"),
    **_r("POST", "/hr/me/performance/appraisals/{appraisal_id}/comments", "hr.performance.cycles"),
    **_r("GET", "/hr/learning-documents/compliance", "hr.learning.core"),
    **_r("POST", "/hr/learning-documents/run-expiry-check", "hr.learning.core"),
    **_r("GET", "/hr/document-centre/team-actions", "hr.documents.templates"),
    **_r("GET", "/hr/me/document-actions", "hr.documents.templates"),
    **_r("GET", "/hr/document-centre/automation", "hr.documents.workflow"),
    **_r("PUT", "/hr/document-centre/automation", "hr.documents.workflow"),
    **_r("GET", "/hr/document-centre/activation", "hr.documents.templates"),
    **_r("GET", "/hr/document-centre/activation/{country}", "hr.documents.templates"),
    **_r("GET", "/hr/document-centre/activation/{country}/counsel-pack", "hr.documents.templates"),
    **_r("GET", "/hr/document-centre/retention", "hr.documents.templates"),
    **_r("PUT", "/hr/document-centre/retention", "hr.documents.templates"),
    **_r("GET", "/hr/document-centre/retention/queue", "hr.documents.templates"),
    **_r("POST", "/hr/document-centre/retention/{document_id}/review", "hr.documents.templates"),
    **_r("GET", "/hr/document-centre/legacy", "hr.documents.core"),
    **_r("GET", "/hr/document-centre/reports", "hr.documents.templates"),
    **_r("GET", "/hr/document-centre/languages", "hr.documents.templates"),
}


# ── Updating the OLD map format: defensive lookup by (method, path) ──────────


def lookup_feature_key(method: str, path: str) -> str | None:
    """Return the feature key guarding a (method, path), or None if unmapped."""
    return ROUTE_ENTITLEMENT_MAP.get((method.upper(), path))


# Keys that are engineering-mapped (i.e. should be enforced).
def mapped_feature_keys() -> set[str]:
    return set(ROUTE_ENTITLEMENT_MAP.values())


# Keys intentionally WITHOUT any routes (future modules / hard-blocked policy).
# These are not silent gaps — they are explicit NOT_BUILT. Each entry is a
# deliberate, reviewed decision:
#
#   - Appendix A expansion keys (registry v2) that Product has not yet built or
#     wired to routes. They exist so entitlement checks + seed mappings can be
#     written in advance; enforcement arrives when the module lands.
#   - hr.ai.autonomous_decision is additionally hard-blocked at the
#     entitlement engine regardless of mapping (Section 8 E4). Its retired
#     legacy spelling (hr.ai.autonomous_action) canonicalizes onto this key
#     via feature_key_alias and is no longer a member of FEATURE_KEYS itself,
#     so it must NOT appear in this set (this set is asserted to be a subset
#     of FEATURE_KEYS — see test_not_built_keys_are_allowlisted_not_silent_gaps).
#
# Keep this list explicit and reviewed — do NOT derive it from FEATURE_KEYS, or
# a future registry addition would silently convert a real gap into an
# "allowlisted" key.
NOT_BUILT_FEATURE_KEYS: frozenset[str] = frozenset({
    # legacy identity/integration + AI (v1 allowlist)
    "hr.identity.sso",
    "hr.identity.scim",
    "hr.integration.api_read",
    "hr.integration.api_write",
    "hr.integration.file_exchange",
    "hr.integration.custom_connector",
    # Appendix A — AI suite (Section 8; governed, not yet routed)
    "hr.ai.autonomous_decision",
    "hr.ai.custom_sources",
    "hr.ai.draft_summary",
    "hr.ai.governance_admin",
    "hr.ai.navigation",
    "hr.ai.policy_qa",
    "hr.ai.workflow_assist",
    "hr.ai.workforce_query",
    # Appendix A — API / webhooks
    "hr.api.read",
    "hr.api.write",
    "hr.api.webhooks",
    # Appendix A — organizations & records
    "hr.admin.delegation",
    "hr.org.directory",
    "hr.org.jobs",
    "hr.org.legal_entities",
    "hr.org.positions",
    "hr.org.structure",
    "hr.records",
    "hr.records.custom_fields",
    "hr.records.effective_changes",
    "hr.records.history",
    # Appendix A — lifecycle / self-service / workflow
    "hr.lifecycle.automation",
    "hr.lifecycle.onboarding",
    "hr.lifecycle.tasks",
    "hr.self_service.employee",
    "hr.self_service.manager",
    "hr.workflow.builder",
    "hr.workflow.bulk_actions",
    "hr.workflow.conditional",
    "hr.workflow.dual_control",
    "hr.workflow.standard",
    # Appendix A — documents / identity / integration premium
    "hr.documents.bulk",
    "hr.documents.policies",
    "hr.documents.workflow",
    "hr.enterprise.data_options",
    "hr.enterprise.sandbox",
    "hr.identity.conditional_access",
    "hr.identity.multi_idp",
    "hr.integration.custom",
    "hr.integration.standard",
    "hr.integration.zoiko_connector",
    # Appendix A — leave / performance / mobile
    "hr.leave.advanced",
    "hr.leave.global",
    "hr.leave.policies",
    "hr.mobile.companion",
    "hr.performance.cycles",
    "hr.performance.goals",
    "hr.performance.one_to_one",
    "hr.performance.reporting",
    # Appendix A — reporting
    "hr.reporting.builder",
    "hr.reporting.cross_entity",
    "hr.reporting.dashboards_custom",
    "hr.reporting.export",
    "hr.reporting.governed_sharing",
    "hr.reporting.metric_governance",
    "hr.reporting.scheduled",
    "hr.reporting.standard",
    "hr.reporting.templates",
    # Appendix A — services & support
    "hr.service.implementation",
    "hr.service.integration",
    "hr.service.migration",
    "hr.support.named_success",
    "hr.support.priority",
    "hr.support.sla",
    "hr.support.standard",
})


def coverage_gap_keys() -> set[str]:
    """FEATURE_KEYS that have zero enforced routes and are NOT in the explicit
    not-built allowlist — i.e. silent gaps that must be fixed or documented."""
    mapped = mapped_feature_keys()
    return {k for k in FEATURE_KEYS if k not in mapped and k not in NOT_BUILT_FEATURE_KEYS}


def sweep_route_entitlement_map(app) -> None:
    """Iterate app.routes at startup:
      1. Warn (don't crash) for every FEATURE_KEY with zero mapped routes.
      2. Warn if any mapped (method,path) no longer exists in app.routes
         (drift guard — a mapped route that was deleted should be noticed).
    """
    import logging
    logger = logging.getLogger("zoiko.billing.entitlement")

    def _flatten(routes, prefix=""):
        # Newer FastAPI wraps include_router() results in an _IncludedRouter
        # (no .path/.methods); older versions inline the routes. Handle both.
        for route in routes:
            inner = getattr(route, "original_router", None)
            if inner is not None:
                ctx_prefix = getattr(getattr(route, "include_context", None), "prefix", "") or ""
                yield from _flatten(inner.routes, prefix + ctx_prefix)
            else:
                yield prefix + getattr(route, "path", ""), getattr(route, "methods", None) or []

    registered = set()
    for path, methods in _flatten(app.routes):
        for method in methods:
            if method in ("HEAD", "OPTIONS"):
                continue
            registered.add((method.upper(), path))

    # Keys with no mapped route.
    mapped = mapped_feature_keys()
    for key in sorted(FEATURE_KEYS):
        if key not in mapped:
            if key in NOT_BUILT_FEATURE_KEYS:
                logger.info(
                    "[startup] entitlement key '%s': no routes (explicit NOT_BUILT / hard-blocked).", key
                )
            else:
                logger.warning(
                    "[startup] entitlement key '%s': ZERO routes mapped — coverage gap.", key
                )

    # Mapped routes that no longer exist (drift).
    for (method, path), key in sorted(ROUTE_ENTITLEMENT_MAP.items()):
        if (method, path) not in registered:
            logger.warning(
                "[startup] entitlement map references missing route %s %s (key=%s) — update route_entitlement_map.py",
                method, path, key,
            )
