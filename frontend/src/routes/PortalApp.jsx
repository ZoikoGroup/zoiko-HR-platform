// The signed-in portal: the shell and every portal route table. This module is
// loaded only after the router reaches a non-public URL, so visitors to the
// marketing pages and /login never download the portal's route table, sidebar
// navigation, icon set, plan-gate, or billing code.
//
// Importing the product stylesheet here keeps Tailwind's portal-only utilities
// out of the public entry CSS; Vite loads this CSS chunk with this module.
import "../portal.css";
// Route elements keep the existing contract: each page has its own error
// boundary and its own role check; AppLayout refuses to render without a
// session (signed-out visitors go to /login); an unknown path shows "Page not found" to a signed-in person.
import { Suspense } from "react";
import { Navigate, useRoutes } from "react-router-dom";
import { lazyRoute } from "../lib/lazyRoute";
import { registerRoutes } from "../lib/prefetch";
import AppLayout, { RouteBoundary } from "../components/AppLayout";
import { flatRoutes } from "../navigation";
import { ROLE_ALLOWED_PREFIXES, ROLE_DISALLOWED_PREFIXES, ROLE_DISALLOWED_PATHS } from "../config/roles";
import PlanGate from "../components/PlanGate";
import ProtectedRoute from "../components/ProtectedRoute";
import NotFoundPage from "../components/NotFoundPage";

function ModuleSpinner() {
  return (
    <div className="flex items-center justify-center h-64">
      <div className="animate-spin rounded-full h-8 w-8 border-b-2 border-[#3B82F6]" />
    </div>
  );
}
// Target 'HrDashBoard.jsx' directly
const ZoikoHRModule = lazyRoute(() => import("../modules/zoiko-hr/HrDashBoard.jsx"));

// Sub-module imports — lazy-loaded for code splitting
const ZoikoHRLeaveDashboard = lazyRoute(() => import("../modules/zoiko-hr/leave/dashboard.jsx"));
const ZoikoHRLeaveRequests = lazyRoute(() => import("../modules/zoiko-hr/leave/leave-requests.jsx"));
const ZoikoHRLeaveCalendar = lazyRoute(() => import("../modules/zoiko-hr/leave/leave-calendar.jsx"));
const ZoikoHRLeaveReports = lazyRoute(() => import("../modules/zoiko-hr/leave/reports.jsx"));
const ZoikoHRLeavePolicy = lazyRoute(() => import("../modules/zoiko-hr/leave/leave-policy.jsx"));

const ZoikoHRDepartmentsDashboard = lazyRoute(() => import("../modules/zoiko-hr/departments/dashboard.jsx"));
const ZoikoHRDepartmentsDepartmentList = lazyRoute(() => import("../modules/zoiko-hr/departments/department-list.jsx"));
const ZoikoHRDepartmentsDepartmentStructure = lazyRoute(() => import("../modules/zoiko-hr/departments/department-structure.jsx"));
const ZoikoHRDepartmentsReports = lazyRoute(() => import("../modules/zoiko-hr/departments/reports.jsx"));

const ZoikoHRDesignationsDashboard = lazyRoute(() => import("../modules/zoiko-hr/designations/dashboard.jsx"));
const ZoikoHRDesignationList = lazyRoute(() => import("../modules/zoiko-hr/designations/designation-list.jsx"));
const ZoikoHRDesignationStructure = lazyRoute(() => import("../modules/zoiko-hr/designations/designation-structure.jsx"));
const ZoikoHRDesignationReports = lazyRoute(() => import("../modules/zoiko-hr/designations/reports.jsx"));

const PerformanceOverview = lazyRoute(() => import("../modules/zoiko-hr/performance/overview.jsx"));
const GoalsOKRs = lazyRoute(() => import("../modules/zoiko-hr/performance/goals.jsx"));
const ReviewsAndAppraisals = lazyRoute(() => import("../modules/zoiko-hr/performance/reviews-appraisals.jsx"));
const RecruitmentDashboard = lazyRoute(() => import("../modules/zoiko-hr/recruitment/dashboard.jsx"));
const JobRequisitions = lazyRoute(() => import("../modules/zoiko-hr/recruitment/job-requisitions.jsx"));
const Candidates = lazyRoute(() => import("../modules/zoiko-hr/recruitment/candidates.jsx"));
const Interviews = lazyRoute(() => import("../modules/zoiko-hr/recruitment/interviews.jsx"));
const OfferManagement = lazyRoute(() => import("../modules/zoiko-hr/recruitment/offers.jsx"));
const OffersIssued = lazyRoute(() => import("../modules/zoiko-hr/recruitment/offers-issued.jsx"));
const ZoikoHROnboardingDashboard = lazyRoute(() => import("../modules/zoiko-hr/onboarding/dashboard.jsx"));
const ZoikoHROnboardingNewHires = lazyRoute(() => import("../modules/zoiko-hr/onboarding/new-hires.jsx"));
const ZoikoHROnboardingPreOnboarding = lazyRoute(() => import("../modules/zoiko-hr/onboarding/pre-onboarding.jsx"));
const ZoikoHROnboardingDocuments = lazyRoute(() => import("../modules/zoiko-hr/onboarding/documents.jsx"));
const ZoikoHROnboardingChecklists = lazyRoute(() => import("../modules/zoiko-hr/onboarding/checklists.jsx"));
const ZoikoHROnboardingSettings = lazyRoute(() => import("../modules/zoiko-hr/onboarding/settings.jsx"));
const ZoikoHRDocsSetupWizard = lazyRoute(() => import("../modules/zoiko-hr/onboarding/docs-setup/DocsSetupWizard.jsx"));
const RecruitmentSettings = lazyRoute(() => import("../modules/zoiko-hr/recruitment/settings.jsx"));
const CareersPageSettings = lazyRoute(() => import("../modules/zoiko-hr/recruitment/careers-page.jsx"));
// Offboarding module (HR and organisation admins)
const OffboardingDashboard = lazyRoute(() => import("../modules/zoiko-hr/offboarding/dashboard.jsx"));
const OffboardingCases = lazyRoute(() => import("../modules/zoiko-hr/offboarding/cases.jsx"));
const OffboardingCaseDetail = lazyRoute(() => import("../modules/zoiko-hr/offboarding/CaseDetail.jsx"));
const OffboardingNewExit = lazyRoute(() => import("../modules/zoiko-hr/offboarding/new-exit.jsx"));
const OffboardingResignations = lazyRoute(() => import("../modules/zoiko-hr/offboarding/resignations.jsx"));
const OffboardingClearance = lazyRoute(() => import("../modules/zoiko-hr/offboarding/clearance.jsx"));
const OffboardingAssets = lazyRoute(() => import("../modules/zoiko-hr/offboarding/assets.jsx"));
const OffboardingSettlements = lazyRoute(() => import("../modules/zoiko-hr/offboarding/settlements.jsx"));
const OffboardingInterviews = lazyRoute(() => import("../modules/zoiko-hr/offboarding/interviews.jsx"));
const OffboardingSettings = lazyRoute(() => import("../modules/zoiko-hr/offboarding/settings.jsx"));
// My Exit (the person's own exit) and Offboarding Tasks (clearance work for other people's exits)
const MyExitResign = lazyRoute(() => import("../pages/Peoples/Employees/ESS/MyExit/Resign.jsx"));
const MyExitStatus = lazyRoute(() => import("../pages/Peoples/Employees/ESS/MyExit/ExitStatus.jsx"));
const MyExitTasks = lazyRoute(() => import("../pages/Peoples/Employees/ESS/MyExit/ExitTasks.jsx"));
const MyExitInterview = lazyRoute(() => import("../pages/Peoples/Employees/ESS/MyExit/ExitInterview.jsx"));
const MyExitDocuments = lazyRoute(() => import("../pages/Peoples/Employees/ESS/MyExit/ExitDocuments.jsx"));
const MyOffboardingTasks = lazyRoute(() => import("../pages/Peoples/Employees/ESS/OffboardingTasks.jsx"));
const ZoikoHRLearning = lazyRoute(() => import("../modules/zoiko-hr/learning/learning.jsx"));

const EssDashboard = lazyRoute(() => import("../modules/zoiko-hr/ess/dashboard.jsx"));
const EssProfile = lazyRoute(() => import("../modules/zoiko-hr/ess/profile.jsx"));
const EssLeaveManagement = lazyRoute(() => import("../modules/zoiko-hr/ess/leave-management.jsx"));
const EssRequests = lazyRoute(() => import("../modules/zoiko-hr/ess/requests.jsx"));
const EssSettings = lazyRoute(() => import("../modules/zoiko-hr/ess/settings.jsx"));

const TravelDashboard = lazyRoute(() => import("../modules/zoiko-hr/travel/dashboard.jsx"));
const TravelRequests = lazyRoute(() => import("../modules/zoiko-hr/travel/travel-requests.jsx"));
const TravelApprovals = lazyRoute(() => import("../modules/zoiko-hr/travel/approvals.jsx"));
const TravelExpenses = lazyRoute(() => import("../modules/zoiko-hr/travel/expenses.jsx"));
const TravelSettings = lazyRoute(() => import("../modules/zoiko-hr/travel/settings.jsx"));

// Assets — lazy-load individual components (named exports, can't use barrel lazy)
const AssetsDashboard = lazyRoute(() => import("../modules/zoiko-hr/assets/assetsdashboard"));
const MyAssets = lazyRoute(() => import("../modules/zoiko-hr/assets/my-assets"));
const AssetCatalog = lazyRoute(() => import("../modules/zoiko-hr/assets/inventory"));
const AssetRequests = lazyRoute(() => import("../modules/zoiko-hr/assets/returns"));
const AssetMaintenance = lazyRoute(() => import("../modules/zoiko-hr/assets/maintenance"));
const AssetReports = lazyRoute(() => import("../modules/zoiko-hr/assets/reports"));
const AssetSettings = lazyRoute(() => import("../modules/zoiko-hr/assets/settings"));

const DocumentsDashboard = lazyRoute(() => import("../modules/zoiko-hr/documents/dashboard.jsx"));
const CompanyDocuments = lazyRoute(() => import("../modules/zoiko-hr/documents/company-documents/CompanyCategoriesPage.jsx"));
const CompanyCategory = lazyRoute(() => import("../modules/zoiko-hr/documents/company-documents/CompanyCategoryPage.jsx"));
const EmployeeDocumentsList = lazyRoute(() => import("../modules/zoiko-hr/documents/employee-documents/EmployeeDocumentsListPage.jsx"));
const EmployeeDocumentCategories = lazyRoute(() => import("../modules/zoiko-hr/documents/employee-documents/EmployeeDocumentCategoriesPage.jsx"));
const EmployeeCategoryFiles = lazyRoute(() => import("../modules/zoiko-hr/documents/employee-documents/EmployeeCategoryFilesPage.jsx"));
const DocumentsAutomation = lazyRoute(() => import("../modules/zoiko-hr/documents/automation/AutomationSettingsPage.jsx"));
const DocumentCategorySettings = lazyRoute(() => import("../modules/zoiko-hr/documents/settings/DocumentCategorySettingsPage.jsx"));
const AttendanceApprovals = lazyRoute(() => import("../modules/zoiko-hr/attendance/ApprovalsPage.jsx"));
const ApprovalWorkflow = lazyRoute(() => import("../modules/zoiko-hr/documents/approvals/ApprovalWorkflowPage.jsx"));
// Document template engine (docs/templates)
const ClauseLibraryPage = lazyRoute(() => import("../modules/zoiko-hr/documents/templates/ClauseLibraryPage.jsx"));
const JurisdictionPacksPage = lazyRoute(() => import("../modules/zoiko-hr/documents/templates/JurisdictionPacksPage.jsx"));
const GeneratedDocumentsPage = lazyRoute(() => import("../modules/zoiko-hr/documents/generated/GeneratedDocumentsPage.jsx"));
const PolicyDistributionsPage = lazyRoute(() => import("../modules/zoiko-hr/documents/generated/PolicyDistributionsPage.jsx"));
const AiDraftsPage = lazyRoute(() => import("../modules/zoiko-hr/documents/generated/AiDraftsPage.jsx"));
const SignatoryQueuePage = lazyRoute(() => import("../modules/zoiko-hr/ess/SignatoryQueuePage.jsx"));
const CandidateSignPage = lazyRoute(() => import("../pages/public/CandidateSignPage.jsx"));
const VerifyDocumentPage = lazyRoute(() => import("../pages/public/VerifyDocumentPage.jsx"));

const ZoikoHRAttendanceDashboard = lazyRoute(() => import("../modules/zoiko-hr/attendance/dashboard.jsx"));
const ZoikoHRAttendanceDailyRecords = lazyRoute(() => import("../modules/zoiko-hr/attendance/daily-records.jsx"));
const ZoikoHRAttendanceLeaves = lazyRoute(() => import("../modules/zoiko-hr/attendance/leave-management.jsx"));
const ZoikoHRAttendanceShifts = lazyRoute(() => import("../modules/zoiko-hr/attendance/shifts.jsx"));
const ZoikoHRAttendanceHolidays = lazyRoute(() => import("../modules/zoiko-hr/attendance/holidays.jsx"));
const ZoikoHRAttendanceAnalytics = lazyRoute(() => import("../modules/zoiko-hr/attendance/analytics.jsx"));

const WorkforceDashboard = lazyRoute(() => import("../modules/zoiko-hr/workforce-planning/dashboard.jsx"));
const WorkforcePlans = lazyRoute(() => import("../modules/zoiko-hr/workforce-planning/plans.jsx"));
const HeadcountPlanning = lazyRoute(() => import("../modules/zoiko-hr/workforce-planning/headcount.jsx"));
const Succession = lazyRoute(() => import("../modules/zoiko-hr/workforce-planning/succession.jsx"));
const WorkforceReports = lazyRoute(() => import("../modules/zoiko-hr/workforce-planning/reports.jsx"));
const WorkforceJobDescriptions = lazyRoute(() => import("../modules/zoiko-hr/workforce-planning/job-descriptions.jsx"));

const ZoikoHRCompDashboard = lazyRoute(() => import("../modules/zoiko-hr/compensation/dashboard.jsx"));
const ZoikoHRCompSalaryStructures = lazyRoute(() => import("../modules/zoiko-hr/compensation/salary-structures.jsx"));
const ZoikoHRCompPayGrades = lazyRoute(() => import("../modules/zoiko-hr/compensation/pay-grades.jsx"));
const ZoikoHRCompSalaryComponents = lazyRoute(() => import("../modules/zoiko-hr/compensation/salary-components.jsx"));
const ZoikoHRCompBands = lazyRoute(() => import("../modules/zoiko-hr/compensation/compensation-bands.jsx"));
const ZoikoHRCompRevisions = lazyRoute(() => import("../modules/zoiko-hr/compensation/salary-revisions.jsx"));
// Prompt 3: policies, working time and compensation documents
const PolicyLibraryPage = lazyRoute(() => import("../modules/zoiko-hr/documents/policies/PolicyLibraryPage.jsx"));
const ZoikoHRTimeRequests = lazyRoute(() => import("../modules/zoiko-hr/attendance/time-requests.jsx"));
const ZoikoHRCompApprovals = lazyRoute(() => import("../modules/zoiko-hr/compensation/approvals.jsx"));
const EmployeeCompanyPolicies = lazyRoute(() => import("../pages/Peoples/Employees/Documents/Employee_CompanyPolicies.jsx"));
const EmployeeTimeRequests = lazyRoute(() => import("../pages/Peoples/Employees/ESS/Employee_TimeRequests.jsx"));
// Prompt 4: probation, appraisals, PIPs, employment changes, documents centre, documents to action, emergency controls
const ZoikoHRPerformanceDocuments = lazyRoute(() => import("../modules/zoiko-hr/performance/performance-documents.jsx"));
const DocumentCentrePage = lazyRoute(() => import("../modules/zoiko-hr/documents/golive/DocumentCentrePage.jsx"));
const EmployeeDocumentsToAction = lazyRoute(() => import("../pages/Peoples/Employees/Documents/Employee_DocumentsToAction.jsx"));
const EmployeeMyPerformance = lazyRoute(() => import("../pages/Peoples/Employees/Performance/Employee_MyPerformance.jsx"));
const ZoikoHRCompAllowances = lazyRoute(() => import("../modules/zoiko-hr/compensation/allowances.jsx"));
const ZoikoHRCompBenefits = lazyRoute(() => import("../modules/zoiko-hr/compensation/benefits.jsx"));

const ZoikoHRDashboard = lazyRoute(() => import("../pages/Peoples/Employees/EmployeeManagement/dashboard.jsx"));
const ZoikoHREmployees = lazyRoute(() => import("../pages/Peoples/Employees/EmployeeManagement/employees.jsx"));
const ZoikoHRProfile = lazyRoute(() => import("../pages/Peoples/Employees/EmployeeManagement/profile.jsx"));
const ZoikoHROrgChart = lazyRoute(() => import("../pages/Peoples/Employees/EmployeeManagement/organization.jsx"));
const ZoikoHRLifecycle = lazyRoute(() => import("../pages/Peoples/Employees/EmployeeManagement/lifecycle.jsx"));
const ZoikoHRReports = lazyRoute(() => import("../pages/Peoples/Employees/EmployeeManagement/reports.jsx"));

const OrgAdminDashboardPage = lazyRoute(() => import("../modules/organization-admin/DashboardPage"));
const OrgAdminOrganizationPage = lazyRoute(() => import("../modules/organization-admin/OrganizationPage"));
const OrgAdminAuditLogPage = lazyRoute(() => import("../modules/organization-admin/AuditLogPage"));
const OrgAdminAssetRequestsPage = lazyRoute(() => import("../modules/organization-admin/AssetRequestsPage"));
const OrgAdminAssetsPage = lazyRoute(() => import("../modules/organization-admin/AssetsPage"));
const OrgAdminUserManagementPage = lazyRoute(() => import("../modules/organization-admin/UserManagementPage"));
const OrgAdminMetricsPage = lazyRoute(() => import("../modules/organization-admin/MetricsPage"));
const OrgAdminPayrollGuidancePage = lazyRoute(() => import("../modules/organization-admin/PayrollGuidancePage"));
const OrgAdminBillingPlanPage = lazyRoute(() => import("../modules/organization-admin/BillingPlanPage"));
const OrgAdminPayInvoicePage = lazyRoute(() => import("../modules/organization-admin/PayInvoicePage"));
// Support access is the temporary read-only sign-in flow; the older field-scoped grant pages are no longer routed.
const OrgAdminSupportAccessPage = lazyRoute(() => import("../modules/organization-admin/TempSupportAccessApprovalsPage"));
const OrgAdminLegalEntitiesPage = lazyRoute(() => import("../modules/organization-admin/LegalEntitiesPage"));
const OrgAdminTimeRequestsPage = lazyRoute(() => import("../modules/organization-admin/TimeRequestsPage"));

const HrAdminDashboardPage = lazyRoute(() => import("../modules/hr-admin/DashboardPage"));
const HrAdminOrganizationPage = lazyRoute(() => import("../modules/hr-admin/OrganizationPage"));

const SuperAdminDashboardPage = lazyRoute(() => import("../modules/super-admin/DashboardPage"));
const SuperAdminOrganizationsPage = lazyRoute(() => import("../modules/super-admin/OrganizationsPage"));
const SuperAdminAuditLogsPage = lazyRoute(() => import("../modules/super-admin/AuditLogsPage"));
const SuperAdminSalesRequestsPage = lazyRoute(() => import("../modules/super-admin/SalesRequestsPage"));
const NotificationCenter = lazyRoute(() => import("../modules/super-admin/NotificationCenter"));
const IncidentsStatusPage = lazyRoute(() => import("../modules/super-admin/IncidentsStatusPage"));
const NotificationsPage = lazyRoute(() => import("../pages/NotificationsPage"));
const OrganizationDetailPage = lazyRoute(() => import("../modules/super-admin/OrganizationDetailPage"));
const SuperAdminAccessPage = lazyRoute(() => import("../modules/super-admin/AccessPage"));
const SuperAdminBillingOverviewPage = lazyRoute(() => import("../modules/super-admin/BillingOverviewPage"));
const SuperAdminBillingPlansPage = lazyRoute(() => import("../modules/super-admin/BillingPlansPage"));
const SuperAdminBillingDiscountsPage = lazyRoute(() => import("../modules/super-admin/BillingDiscountsPage"));
const SuperAdminBillingPlanChangesPage = lazyRoute(() => import("../modules/super-admin/BillingPlanChangesPage"));
const SuperAdminBillingRefundsPage = lazyRoute(() => import("../modules/super-admin/BillingRefundsPage"));
const SuperAdminBillingEvaluationsPage = lazyRoute(() => import("../modules/super-admin/BillingEvaluationsPage"));
const SuperAdminBillingInvoicesPage = lazyRoute(() => import("../modules/super-admin/BillingInvoicesPage"));
const SuperAdminBillingDelinquencyPage = lazyRoute(() => import("../modules/super-admin/BillingDelinquencyPage"));
const SuperAdminBillingWebhookEventsPage = lazyRoute(() => import("../modules/super-admin/BillingWebhookEventsPage"));
const SuperAdminBillingReconciliationPage = lazyRoute(() => import("../modules/super-admin/BillingReconciliationPage"));
const SuperAdminJitSupportAccessPage = lazyRoute(() => import("../modules/super-admin/TempSupportAccessPage"));

const DashboardPage = lazyRoute(() => import("../modules/platform/DashboardPage"));
const OrganizationsPage = lazyRoute(() => import("../modules/platform/OrganizationsPage"));
const SubscriptionsPage = lazyRoute(() => import("../modules/platform/SubscriptionsPage"));

const ZoikoIdPage = lazyRoute(() => import("../modules/shared-layers/ZoikoIdPage"));
const ZoikoHubPage = lazyRoute(() => import("../modules/shared-layers/ZoikoHubPage"));
const ZoikoConnectPageModule = lazyRoute(() => import("../modules/shared-layers/ZoikoConnectPage"));
const AdminKnowledgePage = lazyRoute(() => import("../modules/shared-layers/assistant/AdminKnowledgePage"));
const AdminHandoffsPage = lazyRoute(() => import("../modules/shared-layers/assistant/AdminHandoffsPage"));
const AssistantLauncher = lazyRoute(() => import("../modules/shared-layers/assistant/AssistantLauncher"));
const UserManagementPage = lazyRoute(() => import("../modules/settings/UserManagementPage"));

// ─────────────────────────────────────────────────────────────────────────────
// EMPLOYEE WORKSPACE — src/pages/Peoples/Employees/
// Filenames use capital E prefix: Employee_ (except EmployeeProfile.jsx)
// ─────────────────────────────────────────────────────────────────────────────

// Profile folder
const EmployeeProfilePage = lazyRoute(() => import("../pages/Peoples/Employees/Profile/EmployeeProfile.jsx"));
const EmployeeBankDetails = lazyRoute(() => import("../pages/Peoples/Employees/Profile/Employee_BankDetails.jsx"));
const EmployeeAssetDetails = lazyRoute(() => import("../pages/Peoples/Employees/Profile/Employee_AssetDetails.jsx"));
const EmployeeEmergencyContacts = lazyRoute(() => import("../pages/Peoples/Employees/Profile/Employee_EmergencyContacts.jsx"));
const EmployeeSecuritySettings = lazyRoute(() => import("../pages/Peoples/Employees/Profile/Employee_settings.jsx"));

// ESS folder
const EmployeeEssDashboard = lazyRoute(() => import("../pages/Peoples/Employees/ESS/Employee_EssDashboard.jsx"));
const EmployeeEssAttendance = lazyRoute(() => import("../pages/Peoples/Employees/ESS/Employee_EssAttendance.jsx"));
const EmployeeEssSettings = lazyRoute(() => import("../pages/Peoples/Employees/ESS/Employee_EssSettings.jsx"));

// Learning folder
const EmployeeLearningModule = lazyRoute(() => import("../pages/Peoples/Employees/Learning/EmployeeLearningModule.jsx"));

// Leaves folder
const EmployeeMyLeave = lazyRoute(() => import("../pages/Peoples/Employees/Leaves/Employee_MyLeaveDashboard.jsx"));
const EmployeeApplyLeave = lazyRoute(() => import("../pages/Peoples/Employees/Leaves/Employee_ApplyLeaveForm.jsx"));
const EmployeeLeaveCalendar = lazyRoute(() => import("../pages/Peoples/Employees/Leaves/Employee_LeaveCalendar.jsx"));
const EmployeeLeaveHistory = lazyRoute(() => import("../pages/Peoples/Employees/Leaves/Employee_LeaveHistory.jsx"));
// Documents folder
const EmployeeMyFiles = lazyRoute(() => import("../pages/Peoples/Employees/Documents/Employee_MyFiles.jsx"));
const EmployeePayslips = lazyRoute(() => import("../pages/Peoples/Employees/Documents/Employee_Payslips.jsx"));
const EmployeeOfferContracts = lazyRoute(() => import("../pages/Peoples/Employees/Documents/Employee_OfferContracts.jsx"));
const EmployeeTaxCompliance = lazyRoute(() => import("../pages/Peoples/Employees/Documents/Employee_TaxCompliance.jsx"));
const EmployeeCompanyDocuments = lazyRoute(() => import("../pages/Peoples/Employees/Documents/Employee_CompanyDocuments.jsx"));

// Travel folder
const EmployeeTravelDashboard = lazyRoute(() => import("../pages/Peoples/Employees/Travel/Employee_TravelDashboard.jsx"));
const EmployeeTravelRequests = lazyRoute(() => import("../pages/Peoples/Employees/Travel/Employee_TravelRequests.jsx"));
const EmployeeTravelApprovals = lazyRoute(() => import("../pages/Peoples/Employees/Travel/Employee_TravelApprovals.jsx"));
const EmployeeTravelExpenses = lazyRoute(() => import("../pages/Peoples/Employees/Travel/Employee_TravelExpenses.jsx"));
const EmployeeTravelSettings = lazyRoute(() => import("../pages/Peoples/Employees/Travel/Employee_TravelSettings.jsx"));

const routeOverrides = {
  "/dashboard": <DashboardPage />,
  "/organizations": <OrganizationsPage />,
  "/subscriptions": <SubscriptionsPage />,
  "/shared/id": <ZoikoIdPage />,
  "/shared/workflow": <Navigate to="/super-admin/dashboard" replace />,   // Super Admin BUG-24: Zoiko Workflow removed
  "/shared/hub": <ZoikoHubPage />,
  "/shared/connect": <ZoikoConnectPageModule />,
  "/zoiko-hr": <ZoikoHRModule />,
  // Departments
  "/zoiko-hr/departments": <ZoikoHRDepartmentsDashboard />,
  "/zoiko-hr/departments/list": <ZoikoHRDepartmentsDepartmentList />,
  "/zoiko-hr/departments/structure": <ZoikoHRDepartmentsDepartmentStructure />,
  "/zoiko-hr/departments/reports": <ZoikoHRDepartmentsReports />,
  "/zoiko-hr/departments/settings": <Navigate to="/zoiko-hr/departments" replace />,
  // Designations
  "/zoiko-hr/designations": <ZoikoHRDesignationsDashboard />,
  "/zoiko-hr/designations/list": <ZoikoHRDesignationList />,
  "/zoiko-hr/designations/levels": <ZoikoHRDesignationStructure />,
  "/zoiko-hr/designations/structure": <ZoikoHRDesignationStructure />,
  "/zoiko-hr/designations/reports": <ZoikoHRDesignationReports />,
  "/zoiko-hr/designations/settings": <Navigate to="/zoiko-hr/designations" replace />,
  // Leave
  "/zoiko-hr/leave": <ZoikoHRLeaveDashboard />,
  "/zoiko-hr/leave/requests": <ZoikoHRLeaveRequests />,
  "/zoiko-hr/leave/calendar": <ZoikoHRLeaveCalendar />,
  "/zoiko-hr/leave/reports": <ZoikoHRLeaveReports />,
  "/zoiko-hr/leave/policy": <ZoikoHRLeavePolicy />,
  // Attendance
  "/zoiko-hr/attendance": <ZoikoHRAttendanceDashboard />,
  "/zoiko-hr/attendance/approvals": <AttendanceApprovals />,
  "/zoiko-hr/attendance/daily": <ZoikoHRAttendanceDailyRecords />,
  "/zoiko-hr/attendance/leaves": <ZoikoHRAttendanceLeaves />,
  "/zoiko-hr/attendance/shifts": <ZoikoHRAttendanceShifts />,
  "/zoiko-hr/attendance/time-requests": <ZoikoHRTimeRequests />,
  "/zoiko-hr/attendance/holidays": <ZoikoHRAttendanceHolidays />,
  "/zoiko-hr/attendance/analytics": <ZoikoHRAttendanceAnalytics />,
  "/zoiko-hr/performance": <PlanGate featureKey="hr.performance.cycles" title="Performance management"><PerformanceOverview /></PlanGate>,
  "/zoiko-hr/recruitment": <RecruitmentDashboard />,
  // Recruitment → Settings (privacy, retention, offer approval): HR and organisation admins
  "/zoiko-hr/recruitment/settings": <RecruitmentSettings />,
  "/zoiko-hr/recruitment/careers": <CareersPageSettings />,
  "/zoiko-hr/onboarding": <ZoikoHROnboardingDashboard />,
  "/zoiko-hr/onboarding/new-hires": <ZoikoHROnboardingNewHires />,
  "/zoiko-hr/onboarding/pre-onboarding": <ZoikoHROnboardingPreOnboarding />,
  "/zoiko-hr/onboarding/documents": <ZoikoHROnboardingDocuments />,
  "/zoiko-hr/onboarding/checklists": <ZoikoHROnboardingChecklists />,
  "/zoiko-hr/onboarding/settings": <ZoikoHROnboardingSettings />,
  // "Set up docs for your organisation" (same roles as Settings: the /zoiko-hr/onboarding prefix)
  "/zoiko-hr/onboarding/settings/docs-setup": <ZoikoHRDocsSetupWizard />,
  // Offboarding: one module, its sections are the tabs of OffboardingLayout
  "/zoiko-hr/offboarding": <PlanGate featureKey="hr.lifecycle.offboarding" title="Offboarding"><OffboardingDashboard /></PlanGate>,
  "/zoiko-hr/offboarding/cases": <PlanGate featureKey="hr.lifecycle.offboarding" title="Offboarding"><OffboardingCases /></PlanGate>,
  "/zoiko-hr/offboarding/cases/:id": <PlanGate featureKey="hr.lifecycle.offboarding" title="Offboarding"><OffboardingCaseDetail /></PlanGate>,
  "/zoiko-hr/offboarding/new": <PlanGate featureKey="hr.lifecycle.offboarding" title="Offboarding"><OffboardingNewExit /></PlanGate>,
  "/zoiko-hr/offboarding/resignations": <PlanGate featureKey="hr.lifecycle.offboarding" title="Offboarding"><OffboardingResignations /></PlanGate>,
  "/zoiko-hr/offboarding/clearance": <PlanGate featureKey="hr.lifecycle.offboarding" title="Offboarding"><OffboardingClearance /></PlanGate>,
  "/zoiko-hr/offboarding/assets": <PlanGate featureKey="hr.lifecycle.offboarding" title="Offboarding"><OffboardingAssets /></PlanGate>,
  "/zoiko-hr/offboarding/settlements": <PlanGate featureKey="hr.lifecycle.offboarding" title="Offboarding"><OffboardingSettlements /></PlanGate>,
  "/zoiko-hr/offboarding/interviews": <PlanGate featureKey="hr.lifecycle.offboarding" title="Offboarding"><OffboardingInterviews /></PlanGate>,
  "/zoiko-hr/offboarding/settings": <PlanGate featureKey="hr.lifecycle.offboarding" title="Offboarding"><OffboardingSettings /></PlanGate>,
  // Assets
  "/zoiko-hr/assets": <AssetsDashboard />,
  "/zoiko-hr/assets/my-assets": <MyAssets />,
  "/zoiko-hr/assets/catalog": <AssetCatalog />,
  "/zoiko-hr/assets/requests": <AssetRequests />,
  "/zoiko-hr/assets/maintenance": <AssetMaintenance />,
  "/zoiko-hr/assets/reports": <AssetReports />,
  "/zoiko-hr/assets/settings": <AssetSettings />,
  // Learning
  "/zoiko-hr/learning": <ZoikoHRLearning />,
  "/zoiko-hr/learning/courses": <ZoikoHRLearning />,
  "/zoiko-hr/learning/training-programs": <ZoikoHRLearning />,
  "/zoiko-hr/learning/assessments": <ZoikoHRLearning />,
  "/zoiko-hr/learning/reports": <Navigate to="/zoiko-hr/learning" replace />,     // Skills and Reports were removed
  "/zoiko-hr/learning/enrollments": <ZoikoHRLearning />,
  "/zoiko-hr/learning/certifications": <ZoikoHRLearning />,
  "/zoiko-hr/learning/skills": <Navigate to="/zoiko-hr/learning" replace />,
  // Compensation
  "/zoiko-hr/compensation": <ZoikoHRCompDashboard />,
  "/zoiko-hr/compensation/salary-structures": <ZoikoHRCompSalaryStructures />,
  "/zoiko-hr/compensation/pay-grades": <ZoikoHRCompPayGrades />,
  "/zoiko-hr/compensation/salary-components": <ZoikoHRCompSalaryComponents />,
  "/zoiko-hr/compensation/bands": <ZoikoHRCompBands />,
  "/zoiko-hr/compensation/revisions": <ZoikoHRCompRevisions />,
  "/zoiko-hr/compensation/approvals": <ZoikoHRCompApprovals />,
  "/zoiko-hr/compensation/allowances": <ZoikoHRCompAllowances />,
  "/zoiko-hr/compensation/benefits": <ZoikoHRCompBenefits />,
  // ESS (HR admin view)
  "/zoiko-hr/ess": <EssDashboard />,
  "/zoiko-hr/ess/profile": <EssProfile />,
  "/zoiko-hr/ess/leave": <EssLeaveManagement />,
  // the old ESS attendance page had a pretend clock-in (attendance plan M3): everyone uses My Attendance now
  "/zoiko-hr/ess/attendance": <Navigate to="/employee/ess/attendance" replace />,
  // retired ESS document pages (ZHR-DOCS-ARCH-001 Phase 9): old links land on the employee Documents tabs
  "/zoiko-hr/ess/my-documents": <Navigate to="/employee/documents/my-files" replace />,
  "/zoiko-hr/ess/assigned-documents": <Navigate to="/employee/documents/company" replace />,
  "/zoiko-hr/ess/requests": <EssRequests />,
  "/zoiko-hr/ess/settings": <EssSettings />,
  // Travel (HR admin view)
  "/zoiko-hr/travel": <TravelDashboard />,
  "/zoiko-hr/travel/requests": <TravelRequests />,
  "/zoiko-hr/travel/approvals": <TravelApprovals />,
  "/zoiko-hr/travel/expenses": <TravelExpenses />,
  "/zoiko-hr/travel/settings": <TravelSettings />,
  // Employee Management
  "/zoiko-hr/employee-management": <ZoikoHRDashboard />,
  "/zoiko-hr/employee-management/employees": <ZoikoHREmployees />,
  "/zoiko-hr/employee-management/employees/:id": <ZoikoHRProfile />,
  "/zoiko-hr/employee-management/organization": <ZoikoHROrgChart />,
  "/zoiko-hr/employee-management/lifecycle": <ZoikoHRLifecycle />,
  "/zoiko-hr/employee-management/reports": <ZoikoHRReports />,
  // Recruitment
  "/zoiko-hr/recruitment/job-requisitions": <JobRequisitions />,
  "/zoiko-hr/recruitment/candidates": <Candidates />,
  "/zoiko-hr/recruitment/candidates/:id": <Candidates />,     // a candidate's profile (rows link here)
  "/zoiko-hr/recruitment/interviews": <Interviews />,
  "/zoiko-hr/recruitment/offers": <OfferManagement />,
  "/zoiko-hr/recruitment/offers-issued": <OffersIssued />,
  // Performance
  "/zoiko-hr/performance/goals": <PlanGate featureKey="hr.performance.cycles" title="Performance management"><GoalsOKRs /></PlanGate>,
  "/zoiko-hr/performance/reviews": <PlanGate featureKey="hr.performance.cycles" title="Performance management"><ReviewsAndAppraisals /></PlanGate>,
  // Appraisals and Analytics became part of Reviews & Appraisals and the Overview
  "/zoiko-hr/performance/appraisals": <Navigate to="/zoiko-hr/performance/reviews" replace />,
  "/zoiko-hr/performance/analytics": <Navigate to="/zoiko-hr/performance" replace />,
  // Documents
  "/zoiko-hr/documents": <DocumentsDashboard />,
  "/zoiko-hr/documents/company-documents": <CompanyDocuments />,
  "/zoiko-hr/documents/company-documents/:categoryId": <CompanyCategory />,
  "/zoiko-hr/documents/approvals": <ApprovalWorkflow />,
  // Employee Documents is a read-only drill-down (ZHR-DOCS-ARCH-001 Module A); the old upload page's address redirects.
  "/zoiko-hr/documents/employee-upload": <Navigate to="/zoiko-hr/documents/employees" replace />,
  "/zoiko-hr/documents/employees": <EmployeeDocumentsList />,
  "/zoiko-hr/documents/employees/:employeeId": <EmployeeDocumentCategories />,
  "/zoiko-hr/documents/employees/:employeeId/:categoryId": <EmployeeCategoryFiles />,
  "/zoiko-hr/documents/settings/categories": <DocumentCategorySettings />,
  "/zoiko-hr/documents/settings/automation": <DocumentsAutomation />,
  // ("variants" is matched before ":canonicalId": react-router ranks the static segment higher)
  // Super Admin BUG-08: the Document Templates module was removed; old links land on the Documents dashboard.
  "/zoiko-hr/documents/templates": <Navigate to="/zoiko-hr/documents" replace />,
  "/zoiko-hr/documents/templates/variants/:variantId": <Navigate to="/zoiko-hr/documents" replace />,
  "/zoiko-hr/documents/templates/:canonicalId": <Navigate to="/zoiko-hr/documents" replace />,
  "/zoiko-hr/documents/clauses": <ClauseLibraryPage />,
  "/zoiko-hr/documents/jurisdiction-packs": <JurisdictionPacksPage />,
  "/zoiko-hr/documents/generated": <GeneratedDocumentsPage />,
  "/zoiko-hr/documents/policy-distributions": <PolicyDistributionsPage />,
  "/zoiko-hr/documents/ai-drafts": <AiDraftsPage />,
  "/zoiko-hr/documents/policies": <PolicyLibraryPage />,
  "/zoiko-hr/documents/centre": <DocumentCentrePage />,
  "/zoiko-hr/performance/probation": <PlanGate featureKey="hr.performance.cycles" title="Probation & PIPs"><ZoikoHRPerformanceDocuments /></PlanGate>,
  "/zoiko-hr/performance/pips": <PlanGate featureKey="hr.performance.cycles" title="Probation & PIPs"><ZoikoHRPerformanceDocuments /></PlanGate>,
  "/zoiko-hr/employee-changes": <Navigate to="/zoiko-hr" replace />,   // the Employment Changes page was removed (2026-12-01)
  "/employee/documents/to-action": <EmployeeDocumentsToAction />,
  "/employee/performance": <EmployeeMyPerformance />,
  "/employee/documents/policies": <EmployeeCompanyPolicies />,
  "/employee/compensation": <Navigate to="/employee/ess" replace />,   // the employee compensation page was removed (2026-12-01)
  "/employee/documents/signatory-queue": <SignatoryQueuePage />,
  // Workforce Planning
  "/zoiko-hr/workforce-planning": <WorkforceDashboard />,
  "/zoiko-hr/workforce-planning/plans": <WorkforcePlans />,
  "/zoiko-hr/workforce-planning/headcount": <HeadcountPlanning />,
  "/zoiko-hr/workforce-planning/succession": <Succession />,
  "/zoiko-hr/workforce-planning/reports": <WorkforceReports />,
  "/zoiko-hr/workforce-planning/job-descriptions": <WorkforceJobDescriptions />,
  // Settings
  "/settings/user-management": <UserManagementPage />,
  // Organization Admin
  "/organization-admin/dashboard": <OrgAdminDashboardPage />,
  "/organization-admin/organization": <OrgAdminOrganizationPage />,
  "/organization-admin/audit-log": <OrgAdminAuditLogPage />,
  "/organization-admin/assets": <OrgAdminAssetsPage />,
  "/organization-admin/assets/requests": <OrgAdminAssetRequestsPage />,
  "/organization-admin/users": <OrgAdminUserManagementPage />,
  "/organization-admin/metrics": <OrgAdminMetricsPage />,
  "/organization-admin/payroll-guidance": <OrgAdminPayrollGuidancePage />,
  "/organization-admin/billing-and-plan": <OrgAdminBillingPlanPage />,
  "/organization-admin/pay-invoice": <OrgAdminPayInvoicePage />,
  "/organization-admin/support-access": <OrgAdminSupportAccessPage />,
  "/organization-admin/legal-entities": <OrgAdminLegalEntitiesPage />,
  "/organization-admin/time-requests": <OrgAdminTimeRequestsPage />,
  // HR Admin
  "/hr-admin/dashboard": <HrAdminDashboardPage />,
  "/hr-admin/my-organization": <HrAdminOrganizationPage />,
  "/hr-admin/employees": <ZoikoHREmployees />,
  "/hr-admin/departments": <ZoikoHRDepartmentsDepartmentList />,
  "/hr-admin/designations": <ZoikoHRDesignationList />,
  "/hr-admin/attendance": <ZoikoHRAttendanceDashboard />,
  "/hr-admin/leave": <ZoikoHRLeaveDashboard />,
  "/hr-admin/onboarding": <ZoikoHROnboardingDashboard />,
  "/hr-admin/recruitment": <RecruitmentDashboard />,
  "/hr-admin/performance": <PlanGate featureKey="hr.performance.cycles" title="Performance management"><PerformanceOverview /></PlanGate>,
  "/hr-admin/assets": <AssetsDashboard />,
  "/hr-admin/learning": <ZoikoHRLearning />,
  "/hr-admin/documents": <DocumentsDashboard />,
  "/hr-admin/reports": <ZoikoHRReports />,
  "/hr-admin/settings": <UserManagementPage />,
  "/hr-admin/assistant-knowledge": <AdminKnowledgePage />,
  "/hr-admin/assistant-handoffs": <AdminHandoffsPage />,
  // Super Admin
  "/super-admin/dashboard": <SuperAdminDashboardPage />,
  "/super-admin/organizations": <SuperAdminOrganizationsPage />,
  "/super-admin/organizations/:orgId": <OrganizationDetailPage />,
  "/super-admin/access": <SuperAdminAccessPage />,
  "/super-admin/audit-logs": <SuperAdminAuditLogsPage />,
  "/super-admin/demo-requests": <SuperAdminSalesRequestsPage />,
  "/super-admin/template-controls": <Navigate to="/super-admin/dashboard" replace />,   // Super Admin BUG-20: removed
  "/super-admin/pricing-requests": <SuperAdminSalesRequestsPage />,
  "/super-admin/notifications": <NotificationCenter />,
  "/super-admin/incidents": <IncidentsStatusPage />,
  "/shared/notifications": <NotificationsPage />,

  // Super Admin — Billing & Subscription
  "/super-admin/billing": <SuperAdminBillingOverviewPage />,
  "/super-admin/billing/plans": <SuperAdminBillingPlansPage />,
  "/super-admin/billing/discounts": <SuperAdminBillingDiscountsPage />,
  "/super-admin/billing/plan-changes": <SuperAdminBillingPlanChangesPage />,
  "/super-admin/billing/refunds": <SuperAdminBillingRefundsPage />,
  "/super-admin/billing/evaluations": <SuperAdminBillingEvaluationsPage />,
  "/super-admin/billing/invoices": <SuperAdminBillingInvoicesPage />,
  "/super-admin/billing/delinquency": <SuperAdminBillingDelinquencyPage />,

  // Super Admin — Payments & Reconciliation
  "/super-admin/billing/webhook-events": <SuperAdminBillingWebhookEventsPage />,
  "/super-admin/billing/reconciliation": <SuperAdminBillingReconciliationPage />,

  // Super Admin — Access & Security
  // Billing Ops support-access tokens were retired: platform access to a tenant goes through just-in-time grants.
  "/super-admin/support-access": <Navigate to="/super-admin/jit-support-access" replace />,
  "/super-admin/jit-support-access": <SuperAdminJitSupportAccessPage />,

  // ─────────────────────────────────────────────────────────────────────────
  // EMPLOYEE WORKSPACE — /employee/* routes (role: employee only)
  // ─────────────────────────────────────────────────────────────────────────

  // Profile
  "/employee/profile":                    <EmployeeProfilePage />,
  "/employee/profile/bank-details":       <EmployeeBankDetails />,
  "/employee/profile/assets":             <EmployeeAssetDetails />,
  "/employee/profile/emergency-contacts": <EmployeeEmergencyContacts />,
  "/employee/profile/settings":           <EmployeeSecuritySettings />,

  // ESS
  "/employee/ess":            <EmployeeEssDashboard />,
  "/employee/ess-dashboard":  <Navigate to="/employee/ess" replace />,
  "/employee/ess/attendance": <EmployeeEssAttendance />,
  "/employee/ess/requests":   <Navigate to="/employee/learning" replace />,
  "/employee/ess/settings":   <EmployeeEssSettings />,
  "/employee/ess/time-requests": <EmployeeTimeRequests />,
  // My Exit folder and Offboarding Tasks
  "/employee/ess/exit": <PlanGate featureKey="hr.lifecycle.offboarding" title="Offboarding"><MyExitStatus /></PlanGate>,
  "/employee/ess/exit/resign": <PlanGate featureKey="hr.lifecycle.offboarding" title="Offboarding"><MyExitResign /></PlanGate>,
  "/employee/ess/exit/status": <PlanGate featureKey="hr.lifecycle.offboarding" title="Offboarding"><MyExitStatus /></PlanGate>,
  "/employee/ess/exit/tasks": <PlanGate featureKey="hr.lifecycle.offboarding" title="Offboarding"><MyExitTasks /></PlanGate>,
  "/employee/ess/exit/interview": <PlanGate featureKey="hr.lifecycle.offboarding" title="Offboarding"><MyExitInterview /></PlanGate>,
  "/employee/ess/exit/documents": <PlanGate featureKey="hr.lifecycle.offboarding" title="Offboarding"><MyExitDocuments /></PlanGate>,
  "/employee/ess/offboarding-tasks": <PlanGate featureKey="hr.lifecycle.offboarding" title="Offboarding"><MyOffboardingTasks /></PlanGate>,

  // Learning
  "/employee/learning":                   <EmployeeLearningModule />,
  "/employee/learning/courses":           <EmployeeLearningModule />,
  "/employee/learning/training-programs": <EmployeeLearningModule />,
  "/employee/learning/assessments":       <EmployeeLearningModule />,

  // Leaves
  "/employee/leaves":          <EmployeeMyLeave />,
  "/employee/leaves/apply":    <EmployeeApplyLeave />,
  "/employee/leaves/calendar": <EmployeeLeaveCalendar />,
  "/employee/leaves/history":  <EmployeeLeaveHistory />,
  // Documents
  "/employee/documents/company":        <EmployeeCompanyDocuments />,
  "/employee/documents/my-files":       <EmployeeMyFiles />,
  "/employee/documents/payslips":       <EmployeePayslips />,
  "/employee/documents/contracts":      <EmployeeOfferContracts />,
  "/employee/documents/tax":            <EmployeeTaxCompliance />,

  // Travel
  "/employee/travel":           <EmployeeTravelDashboard />,
  "/employee/travel/requests":  <EmployeeTravelRequests />,
  "/employee/travel/approvals": <EmployeeTravelApprovals />,
  "/employee/travel/expenses":  <EmployeeTravelExpenses />,
  "/employee/travel/settings":  <EmployeeTravelSettings />,
};

registerRoutes(routeOverrides);

const routePath = (href) => (href ? href.split(/[?#]/)[0] : href);

function getAllowedRolesForPath(path) {
  return Object.keys(ROLE_ALLOWED_PREFIXES).filter((role) => {
    const disallowed = ROLE_DISALLOWED_PREFIXES[role] || [];
    if (disallowed.some((prefix) => path === prefix || path.startsWith(prefix.endsWith('/') ? prefix : prefix + '/'))) {
      return false;
    }
    if ((ROLE_DISALLOWED_PATHS[role] || []).includes(path)) return false;
    const prefixes = ROLE_ALLOWED_PREFIXES[role] || [];
    return prefixes.some((prefix) => {
      if (prefix === "/") return path === "/";
      return path === prefix || path.startsWith(prefix.endsWith('/') ? prefix : prefix + '/');
    });
  });
}

export default function PortalApp() {
  const allPaths = Array.from(new Set([
    ...Object.keys(routeOverrides),
    ...flatRoutes.map((r) => routePath(r.href)).filter(Boolean),
  ]));

  const routeObjects = allPaths.map((path) => {
    let element = routeOverrides[path];
    if (!element) element = <Navigate to="/super-admin/dashboard" replace />;
    return {
      path,
      element: (
        <RouteBoundary>
          <ProtectedRoute allowedRoles={getAllowedRolesForPath(path)}>
            {element}
          </ProtectedRoute>
        </RouteBoundary>
      ),
    };
  });

  const element = useRoutes(routeObjects);
  return (
    <AppLayout>
      <Suspense fallback={<ModuleSpinner />}>
        {element || <RouteBoundary><NotFoundPage /></RouteBoundary>}
      </Suspense>
    </AppLayout>
  );
}

