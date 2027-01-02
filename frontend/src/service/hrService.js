import { api, API_BASE_URL, getAccessToken } from "./api";
import { everyPage } from "../utils/everyPage.js";
import { peopleBothWays } from "../utils/bothSpellings.js";

// ── CORE GENERIC FETCHERS ──────────────────────────────────────────────────
export async function fetchList(resource) {
  const url = `/hr/${resource}`;
  // Directly returns the api call promise; no local mock fallbacks
  return api.get(url);
}


export const createRecord = (resource, payload) => api.post(`/hr/${resource}`, payload);
export const updateRecord = (resource, id, payload) => api.put(`/hr/${resource}/${id}`, payload);
export const deleteRecord = (resource, id) => api.delete(`/hr/${resource}/${id}`)

export const getCurrentUser = () => api.get("/auth/me");
export const getOverview = () => fetchList("overview");
export const getAttendance = () => fetchList("attendance");
export const getLeave = () => api.get("/hr/leaves");
export const getWorkforce = () => fetchList("workforce");
export const getCompensation = () => fetchList("compensation");
export const getCompensationDashboard = () => api.get("/hr/compensation/dashboard");
export const getPayGrades = () => fetchList("compensation/pay-grades");
export const getCompensationBands = () => fetchList("compensation/bands");
export const getSalaryComponents = () => fetchList("compensation/salary-components");
export const getSalaryStructures = () => fetchList("compensation/salary-structures");
export const getStructureComponents = (id) => api.get(`/hr/compensation/salary-structures/${id}/components`);
export const getEmployeeCompensation = (employeeId) => api.get(`/hr/compensation/employee-compensation${employeeId ? `?employee_id=${employeeId}` : ''}`);
export const getSalaryRevisions = () => fetchList("compensation/revisions");
export const getAllowances = () => fetchList("compensation/allowances");
export const getBenefits = () => fetchList("compensation/benefits");
export const getEmployeeBenefits = () => fetchList("compensation/employee-benefits");

export const updateSalaryRevision = (id, payload) => api.put(`/hr/compensation/revisions/${id}`, payload);
export const deleteSalaryRevision = (id) => api.delete(`/hr/compensation/revisions/${id}`);

export const createPayGrade = (payload) => api.post("/hr/compensation/pay-grades", payload);
export const updatePayGrade = (id, payload) => api.put(`/hr/compensation/pay-grades/${id}`, payload);
export const deletePayGrade = (id) => api.delete(`/hr/compensation/pay-grades/${id}`);

export const createCompensationBand = (payload) => api.post("/hr/compensation/bands", payload);
export const updateCompensationBand = (id, payload) => api.put(`/hr/compensation/bands/${id}`, payload);
export const deleteCompensationBand = (id) => api.delete(`/hr/compensation/bands/${id}`);

export const createSalaryComponent = (payload) => api.post("/hr/compensation/salary-components", payload);
export const updateSalaryComponent = (id, payload) => api.put(`/hr/compensation/salary-components/${id}`, payload);
export const deleteSalaryComponent = (id) => api.delete(`/hr/compensation/salary-components/${id}`);

export const createSalaryStructure = (payload) => api.post("/hr/compensation/salary-structures", payload);
export const updateSalaryStructure = (id, payload) => api.put(`/hr/compensation/salary-structures/${id}`, payload);
export const deleteSalaryStructure = (id) => api.delete(`/hr/compensation/salary-structures/${id}`);

export const addStructureComponent = (id, payload) => api.post(`/hr/compensation/salary-structures/${id}/components`, payload);
export const updateStructureComponent = (id, compId, payload) => api.put(`/hr/compensation/salary-structures/${id}/components/${compId}`, payload);
export const deleteStructureComponent = (id, compId) => api.delete(`/hr/compensation/salary-structures/${id}/components/${compId}`);

export const createEmployeeCompensation = (payload) => api.post("/hr/compensation/employee-compensation", payload);
export const updateEmployeeCompensation = (id, payload) => api.put(`/hr/compensation/employee-compensation/${id}`, payload);
export const deleteEmployeeCompensation = (id) => api.delete(`/hr/compensation/employee-compensation/${id}`);

export const createSalaryRevision = (payload) => api.post("/hr/compensation/revisions", payload);

export const createAllowance = (payload) => api.post("/hr/compensation/allowances", payload);
export const updateAllowance = (id, payload) => api.put(`/hr/compensation/allowances/${id}`, payload);
export const deleteAllowance = (id) => api.delete(`/hr/compensation/allowances/${id}`);

export const createBenefit = (payload) => api.post("/hr/compensation/benefits", payload);
export const updateBenefit = (id, payload) => api.put(`/hr/compensation/benefits/${id}`, payload);
export const deleteBenefit = (id) => api.delete(`/hr/compensation/benefits/${id}`);

export const createEmployeeBenefit = (payload) => api.post("/hr/compensation/employee-benefits", payload);
export const deleteEmployeeBenefit = (id) => api.delete(`/hr/compensation/employee-benefits/${id}`);
export const getPayrollSummary = () => fetchList("payrollSummary");
export const getLearning = () => fetchList("learning");


// ════════════════════════════════════════════════════════════════════════════
// RECRUITMENT MODULE
// ════════════════════════════════════════════════════════════════════════════
export const getRecruitmentDashboard = () => api.get("/hr/recruitment/dashboard");
// KPIs (with trend and sparkline series), panels and lists of the Recruitment screens: dashboard | requisitions | interviews | offers
export const getRecruitmentInsights = (section) => api.get("/hr/recruitment/insights", { params: { section } });

export const getRequisitions = (params = {}) => api.get("/hr/recruitment/requisitions", { params });
export const getRequisitionById = (id) => api.get(`/hr/recruitment/requisitions/${id}`);
export const createRequisition = (payload) => api.post("/hr/recruitment/requisitions", payload);
export const updateRequisition = (id, payload) => api.put(`/hr/recruitment/requisitions/${id}`, payload);
export const deleteRequisition = (id) => api.delete(`/hr/recruitment/requisitions/${id}`);
export const approveRequisition = (id, comment) => api.put(`/hr/recruitment/requisitions/${id}/approve`, comment ? { comment } : {});
// the reason is required: it is sent to the person who raised the requisition
export const rejectRequisition = (id, reason) => api.put(`/hr/recruitment/requisitions/${id}/reject`, { comment: reason });
export const submitRequisition = (id) => api.put(`/hr/recruitment/requisitions/${id}/submit`);
export const holdRequisition = (id) => api.put(`/hr/recruitment/requisitions/${id}/hold`);
export const resumeRequisition = (id) => api.put(`/hr/recruitment/requisitions/${id}/resume`);
export const closeRequisition = (id) => api.put(`/hr/recruitment/requisitions/${id}/close`);

export const getCandidates = (params = {}) => api.get("/hr/recruitment/candidates", { params });
export async function parseCV(file) {
  const formData = new FormData();
  formData.append("file", file);
  // apiRequest lets the browser set the multipart boundary, attaches the bearer token, refreshes an expired
  // session once, applies a timeout and turns the server's detail into a readable message.
  return api.post("/hr/recruitment/candidates/parse-cv", formData, { timeoutMs: 120000 });
}
export const getCandidateById = (id) => api.get(`/hr/recruitment/candidates/${id}`);
export const createCandidate = (payload) => api.post("/hr/recruitment/candidates", payload);
export const updateCandidate = (id, payload) => api.put(`/hr/recruitment/candidates/${id}`, payload);
// The candidate's stored CV file (BUG-12): upload replaces it; the file itself is fetched with the bearer token.
export function uploadCandidateResume(id, file) {
  const fd = new FormData();
  fd.append("file", file);
  return api.post(`/hr/recruitment/candidates/${id}/resume`, fd, { timeoutMs: 120000 });
}
export async function getCandidateResumeFile(id, { download = false } = {}) {
  const res = await fetch(`${API_BASE_URL}/hr/recruitment/candidates/${id}/resume${download ? "?download=1" : ""}`, {
    headers: { Authorization: `Bearer ${getAccessToken()}` },
  });
  if (!res.ok) {
    let detail = null;
    try { detail = (await res.json())?.detail; } catch { /* not JSON */ }
    throw new Error((typeof detail === "string" && detail) || "The CV could not be opened. Please try again.");
  }
  return res.blob();
}
export const deleteCandidate = (id) => api.delete(`/hr/recruitment/candidates/${id}`);
export const updateCandidateStatus = (id, payload) => api.put(`/hr/recruitment/candidates/${id}/status`, payload);

export const getInterviews = (params = {}) => api.get("/hr/recruitment/interviews", { params });
export const getInterviewById = (id) => api.get(`/hr/recruitment/interviews/${id}`);
export const createInterview = (payload) => api.post("/hr/recruitment/interviews", payload);
export const updateInterview = (id, payload) => api.put(`/hr/recruitment/interviews/${id}`, payload);
export const deleteInterview = (id) => api.delete(`/hr/recruitment/interviews/${id}`);
export const updateInterviewFeedback = (id, payload) => api.put(`/hr/recruitment/interviews/${id}/feedback`, payload);

export const getOffers = (params = {}) => api.get("/hr/recruitment/offers", { params });
export const getOfferById = (id) => api.get(`/hr/recruitment/offers/${id}`);
export const createOffer = (payload) => api.post("/hr/recruitment/offers", payload);
export const updateOffer = (id, payload) => api.put(`/hr/recruitment/offers/${id}`, payload);
export const deleteOffer = (id) => api.delete(`/hr/recruitment/offers/${id}`);
export const acceptOffer = (id) => api.put(`/hr/recruitment/offers/${id}/accept`);
export const rejectOffer = (id) => api.put(`/hr/recruitment/offers/${id}/reject`);
export const withdrawOffer = (id) => api.put(`/hr/recruitment/offers/${id}/withdraw`);
export const sendOffer = (id) => api.post(`/hr/recruitment/offers/${id}/letter/send`, {}, { timeoutMs: 180000 });
export const resendOffer = (id) => api.post(`/hr/recruitment/offers/${id}/letter/resend`, {}, { timeoutMs: 180000 });
export const sendOfferWithPDF = (id, { pdfData, pdfFilename }) =>
  api.put(`/hr/recruitment/offers/${id}/send-with-pdf`, { pdf_data: pdfData, pdf_filename: pdfFilename });

// Reference data for pay and addresses: countries with their currency, and register lookups by tax / VAT number.
let regionsPromise = null;
export const getRegions = () => {
  if (!regionsPromise) regionsPromise = api.get("/hr/reference/regions").catch((e) => { regionsPromise = null; throw e; });
  return regionsPromise;
};
export const lookupBusiness = (country, number, idType) => api.get("/hr/reference/business-lookup", { params: { country, number, id_type: idType } });
/** The organization itself as the employer on an offer: { entity_country, entity_id_type, entity_tax_id, entity_name, entity_address, … }. */
export const getEmployerDetails = () => api.get("/hr/reference/employer-details");
let businessFormatsPromise = null;
/** Per country: which business IDs exist (GSTIN, EIN, ABN, VAT...), their format, and how an address is written there. */
export const getBusinessFormats = () => {
  if (!businessFormatsPromise) businessFormatsPromise = api.get("/hr/reference/business-formats").catch((e) => { businessFormatsPromise = null; throw e; });
  return businessFormatsPromise;
};

// ════════════════════════════════════════════════════════════════════════════
// TRAVEL MODULE
// ════════════════════════════════════════════════════════════════════════════

export const getHrEmployees = async (params = {}) => {
  try {
    return peopleBothWays(await everyPage(params, (q) => api.get("/hr/employees", { params: q })));
  } catch (e) {
    console.warn("/hr/employees failed, trying fallback:", e.message);
    try {
      const fallback = await everyPage(params, (q) => api.get("/hr/employee-management/employees", { params: q }));
      return peopleBothWays(fallback);
    } catch (e2) {
      throw new Error(`${e.message}; fallback also failed: ${e2.message}`);
    }
  }
};


export const getMyLeave = (employeeId) => api.get(`/hr/leaves${employeeId ? `?employee_id=${employeeId}` : ''}`);
export const getMyAttendanceLegacy = (employeeId) => api.get(`/hr/attendance${employeeId ? `?employee_id=${employeeId}` : ''}`);


// Tasks belong to a new hire (onboarding record), not to an employee account.
export const getOnboardingTasks = (newHireId) => api.get(`/hr/onboarding/preboarding-tasks${newHireId ? `?new_hire_id=${newHireId}` : ''}`);
export const createOnboardingTask = (payload) => api.post("/hr/onboarding/preboarding-tasks", payload);
export const updateOnboardingTask = (id, payload) => api.put(`/hr/onboarding/preboarding-tasks/${id}`, payload);
export const deleteOnboardingTask = (id) => api.delete(`/hr/onboarding/preboarding-tasks/${id}`);

export const getOnboardingRecords = (params = {}) => api.get("/hr/onboarding/records", { params });
export const getOnboardingRecordById = (id) => api.get(`/hr/onboarding/records/${id}`);
export const createOnboardingRecord = (payload) => api.post("/hr/onboarding/records", payload);
export const updateOnboardingRecord = (id, payload) => api.put(`/hr/onboarding/records/${id}`, payload);
export const deleteOnboardingRecord = (id) => api.delete(`/hr/onboarding/records/${id}`);

// ── ONBOARDING DOCUMENTS ──────────────────────────────────────────────────
export const getOnboardingDocuments = (recordId) => api.get(`/hr/onboarding/documents${recordId ? `?onboarding_record_id=${recordId}` : ''}`);
export const getOnboardingDocumentById = (id) => api.get(`/hr/onboarding/documents/${id}`);
export const createOnboardingDocument = (formData) => api.post("/hr/onboarding/documents", formData);
/** The file of an onboarding document as { blob, filename } (the route needs the login token, so a plain link cannot open it). */
export const getOnboardingDocumentFile = (id) => fetchDocumentFile(`/hr/onboarding/documents/${id}/file`, `onboarding-document-${id}`);
// Onboarding › Documents: every submission across hires, its detail (answers, evidence, history), review and ZIP per hire
export const getOnboardingSubmissions = (filters = {}) => {
  const params = Object.fromEntries(Object.entries({ hire_id: filters.hireId, status: filters.status, type: filters.type }).filter(([, v]) => v));
  return api.get("/hr/onboarding/documents", { params });
};
export const getOnboardingDocumentDetail = (id, reveal = false) =>
  api.get(`/hr/onboarding/documents/${id}/detail`, { params: reveal ? { reveal: 1 } : {} });
export const downloadOnboardingDocumentFile = (id) =>
  fetchDocumentFile(`/hr/onboarding/documents/${id}/file?download=1`, `onboarding-document-${id}.pdf`);
export const reviewOnboardingDocument = (id, decision, reason) =>
  api.post(`/hr/onboarding/documents/${id}/review`, reason ? { decision, reason } : { decision });
export const downloadHireDocumentsZip = (hireId) =>
  fetchDocumentFile(`/hr/onboarding/new-hires/${hireId}/documents.zip`, `onboarding-documents-${hireId}.zip`);
export const updateOnboardingDocument = (id, payload) => api.put(`/hr/onboarding/documents/${id}`, payload);
export const deleteOnboardingDocument = (id) => api.delete(`/hr/onboarding/documents/${id}`);

// ── ONBOARDING CHECKLIST TEMPLATES ───────────────────────────────────────
export const getOnboardingChecklistTemplates = (category) => api.get(`/hr/onboarding/checklist-templates${category ? `?category=${category}` : ''}`);
export const getOnboardingChecklistTemplateById = (id) => api.get(`/hr/onboarding/checklist-templates/${id}`);
export const createOnboardingChecklistTemplate = (payload) => api.post("/hr/onboarding/checklist-templates", payload);
export const updateOnboardingChecklistTemplate = (id, payload) => api.put(`/hr/onboarding/checklist-templates/${id}`, payload);
export const deleteOnboardingChecklistTemplate = (id) => api.delete(`/hr/onboarding/checklist-templates/${id}`);

// ── ONBOARDING CHECKLIST ASSIGNMENTS ─────────────────────────────────────
export const getOnboardingChecklistAssignments = (recordId) => api.get(`/hr/onboarding/checklist-assignments${recordId ? `?onboarding_record_id=${recordId}` : ''}`);
export const createOnboardingChecklistAssignment = (payload) => api.post("/hr/onboarding/checklist-assignments", payload);
export const updateOnboardingChecklistAssignment = (id, payload) => api.put(`/hr/onboarding/checklist-assignments/${id}`, payload);
export const deleteOnboardingChecklistAssignment = (id) => api.delete(`/hr/onboarding/checklist-assignments/${id}`);

// ── ONBOARDING ORIENTATIONS ──────────────────────────────────────────────

// ── ONBOARDING ACTIVITIES ────────────────────────────────────────────────
export const getOnboardingActivities = (limit = 50) => api.get(`/hr/onboarding/activities?limit=${limit}`);

// ── ONBOARDING DASHBOARD & REPORTS ───────────────────────────────────────
export const getOnboardingDashboard = () => api.get("/hr/onboarding/dashboard");

// ── ONBOARDING FLOW: settings, pre-onboarding link, document requests, progress ──
export const getOnboardingSettings = () => api.get("/hr/onboarding/settings");
export const saveOnboardingSettings = (payload) => api.put("/hr/onboarding/settings", payload);
// Destructive: clears this organisation's onboarding setup only; hires and issued documents stay.
export const resetOnboardingSettings = () => api.post("/hr/onboarding/settings/reset", {});
// the offer-accepted welcome e-mail and portal message as typed (not saved yet): rendered by the server, or sent to yourself
export const previewWelcomeMessage = (payload) => api.post("/hr/onboarding/settings/welcome-preview", payload);
export const sendTestWelcomeMessage = (payload) => api.post("/hr/onboarding/settings/welcome-test", payload);
export const sendOnboardingPortalInvite = (newHireId, { confirmPastStart = false } = {}) =>
  api.post(`/hr/onboarding/new-hires/${newHireId}/portal-invite${confirmPastStart ? "?confirm_past_start=true" : ""}`);
export const sendOnboardingPackage = (newHireId, categories) =>
  api.post(`/hr/onboarding/new-hires/${newHireId}/send-package`, categories && categories.length ? { categories } : {});

// ── OFFER PACKAGE (10 onboarding documents): settings, counsel clauses, readiness, previews ──
// Company Profile (Settings): the employer particulars every generated document prints
export const getCompanyProfile = () => api.get("/hr/onboarding/company-profile");
export const saveCompanyProfile = (payload) => api.put("/hr/onboarding/company-profile", payload);
export const prefillCompanyProfile = () => api.post("/hr/onboarding/company-profile/prefill", {});
// Engagement Profiles and Role Profiles
export const getOnboardingProfiles = () => api.get("/hr/onboarding/profiles");
export const saveEngagementProfile = (slug, payload) => api.put(`/hr/onboarding/profiles/engagement/${encodeURIComponent(slug)}`, payload);
export const deleteEngagementProfile = (slug) => api.delete(`/hr/onboarding/profiles/engagement/${encodeURIComponent(slug)}`);
export const saveRoleProfile = (slug, payload) => api.put(`/hr/onboarding/profiles/role/${encodeURIComponent(slug)}`, payload);
export const deleteRoleProfile = (slug) => api.delete(`/hr/onboarding/profiles/role/${encodeURIComponent(slug)}`);
export const saveCompanySectors = (sectors) => api.put("/hr/onboarding/profiles/sectors", { sectors });
export const addProfilesForEmploymentTypes = (ids) => api.post("/hr/onboarding/profiles/for-employment-types", { employment_types: ids });
export const addSuggestedRoles = (titles) => api.post("/hr/onboarding/profiles/suggested-roles", { titles });
export const getOfferPackageSettings = () => api.get("/hr/onboarding/package/settings");
export const saveOfferPackageSettings = (payload) => api.put("/hr/onboarding/package/settings", payload);
export const uploadOfferPackageLogo = (file) => {
  const fd = new FormData();
  fd.append("file", file);
  return api.post("/hr/onboarding/package/logo", fd);
};
export const deleteOfferPackageLogo = () => api.delete("/hr/onboarding/package/logo");
export const getOfferPackageLogo = () => fetchDocumentFile("/hr/onboarding/package/logo", "logo.png");
export const uploadOfferPackageSignature = (file) => {
  const fd = new FormData();
  fd.append("file", file);
  return api.post("/hr/onboarding/package/signature", fd);
};
export const deleteOfferPackageSignature = () => api.delete("/hr/onboarding/package/signature");
export const getOfferPackageSignature = () => fetchDocumentFile("/hr/onboarding/package/signature", "signature.png");
export const getOfferPackageTemplateSet = () => fetchDocumentFile("/hr/onboarding/package/template.pdf", "offer-package-template-set.pdf");
export const getHirePackage = (newHireId) => api.get(`/hr/onboarding/new-hires/${newHireId}/package`);
// Onboarding › Checklists: the state of the 10 package documents for every new hire, in one request
export const getPackageStatusBoard = (includeFinished = false) =>
  api.get("/hr/onboarding/package/status", { params: includeFinished ? { include_finished: true } : {} });
export const saveHirePackageInputs = (newHireId, values) => api.put(`/hr/onboarding/new-hires/${newHireId}/package/inputs`, { values });
// Package downloads (file names come from the server: RR_RAVURI_RUGVEDH_OFFER_LETTER.pdf, …_SIGNED, …_DRAFT)
export const downloadHirePackageDocument = (newHireId, category, format = "pdf") =>
  fetchDocumentFile(`/hr/onboarding/new-hires/${newHireId}/package/${category}/download?format=${format}`, `${category}.${format}`);
export const downloadHirePackageZip = (newHireId, format = "pdf") =>
  fetchDocumentFile(`/hr/onboarding/new-hires/${newHireId}/package/download.zip?format=${format}`, "onboarding-package.zip");
export const startBulkPackageGeneration = (newHireIds) => api.post("/hr/onboarding/package/bulk-generate", { new_hire_ids: newHireIds });
export const getBulkPackageJob = (jobId) => api.get(`/hr/onboarding/package/jobs/${jobId}`);
export const downloadBulkPackageZip = (jobId) => fetchDocumentFile(`/hr/onboarding/package/jobs/${jobId}/download.zip`, "onboarding-packages.zip");
export const getHirePackagePreview = (newHireId, category) =>
  fetchDocumentFile(`/hr/onboarding/new-hires/${newHireId}/package/${category}/preview.pdf`, `${category}-preview.pdf`);
// Per-hire document editing (the "Edit" button in the package panel).
const editPath = (newHireId, category) =>
  `/hr/onboarding/new-hires/${newHireId}/package/${encodeURIComponent(category)}/edit`;
export const getHirePackageDocumentEdit = (newHireId, category) => api.get(editPath(newHireId, category));
export const saveHirePackageDocumentEdit = (newHireId, category, content, values) =>
  api.put(editPath(newHireId, category), { content, values });
export const resetHirePackageDocumentEdit = (newHireId, category) => api.delete(editPath(newHireId, category));
export const previewHirePackageDocumentEdit = (newHireId, category, content, values) =>
  fetchDocumentFile(`${editPath(newHireId, category)}/preview.pdf`, `${category}-edit-preview.pdf`,
    { method: "POST", body: { content, values } });
export const requestOnboardingDocuments = (newHireId, categories) => api.post(`/hr/onboarding/new-hires/${newHireId}/document-requests`, { categories });
export const getOnboardingProgress = (newHireId) => api.get(`/hr/onboarding/new-hires/${newHireId}/progress`);

// ── The new hire's own pre-onboarding page (public: the link token is the credential) ──
export const getPortal = (token) => api.get(`/public/onboarding/${encodeURIComponent(token)}`, { auth: false });
export const acknowledgePortalDocument = (token, docId, textVersion) =>
  api.post(`/public/onboarding/${encodeURIComponent(token)}/documents/${docId}/acknowledge`, { text_version: textVersion }, { auth: false });
export const savePortalOutsideActivities = (token, payload) =>
  api.post(`/public/onboarding/${encodeURIComponent(token)}/outside-activities`, payload, { auth: false });
export const portalPackageFileUrl = (token, category) =>
  `${API_BASE_URL}/public/onboarding/${encodeURIComponent(token)}/package/${category}/file`;
// "Complete and return" package forms filled in online (self-disclosure, job application)
export const getPortalPackageForm = (token, category) =>
  api.get(`/public/onboarding/${encodeURIComponent(token)}/package-forms/${category}`, { auth: false });
export const savePortalPackageForm = (token, category, answers) =>
  api.put(`/public/onboarding/${encodeURIComponent(token)}/package-forms/${category}`, { answers }, { auth: false });
export const submitPortalPackageForm = (token, category, answers) =>
  api.post(`/public/onboarding/${encodeURIComponent(token)}/package-forms/${category}/submit`, { answers }, { auth: false });
export const submitSignedPackage = (token) => api.post(`/public/onboarding/${encodeURIComponent(token)}/submit-signed-package`, {}, { auth: false });
export const savePortalDetails = (token, payload) => api.put(`/public/onboarding/${encodeURIComponent(token)}/details`, payload, { auth: false });
export const uploadPortalDocument = (token, docId, file) => {
  const fd = new FormData();
  fd.append("file", file);
  return api.post(`/public/onboarding/${encodeURIComponent(token)}/documents/${docId}`, fd, { auth: false });
};
// "My documents" on the new hire's portal: every item with its status, a preview/download of their own copy, and a ZIP of all
const fetchPublicFile = async (path, fallbackName) => {
  const res = await fetch(`${API_BASE_URL}${path}`);
  if (!res.ok) {
    let detail = null;
    try { detail = (await res.json())?.detail; } catch { /* not JSON */ }
    throw new Error((typeof detail === "string" && detail) || `Failed to load the file (${res.status})`);
  }
  const blob = await res.blob();
  const cd = res.headers.get("content-disposition") || "";
  const match = /filename\*?=['"]?(?:UTF-8'')?([^'";\n]+)['"]?/i.exec(cd);
  return { blob, filename: match ? decodeURIComponent(match[1]) : fallbackName };
};
export const getPortalMyDocuments = (token) => api.get(`/public/onboarding/${encodeURIComponent(token)}/my-documents`, { auth: false });
export const getPortalMyDocumentFile = (token, docId, download = false) =>
  fetchPublicFile(`/public/onboarding/${encodeURIComponent(token)}/my-documents/${docId}/file${download ? "?download=1" : ""}`, `document-${docId}.pdf`);
export const getPortalMyDocumentsZip = (token) =>
  fetchPublicFile(`/public/onboarding/${encodeURIComponent(token)}/my-documents.zip`, "my-onboarding-documents.zip");
export const getPortalDocumentFile = async (token, docId) => {
  const res = await fetch(`${API_BASE_URL}/public/onboarding/${encodeURIComponent(token)}/documents/${docId}/file`);
  if (!res.ok) {
    let detail = null;
    try {
      const body = await res.json();
      detail = body?.detail;
    } catch {}
    throw new Error(detail || `Failed to download file (${res.status})`);
  }
  const blob = await res.blob();
  const cd = res.headers.get("content-disposition") || "";
  const match = /filename\*?=['"]?(?:UTF-8'')?([^'";\n]+)['"]?/i.exec(cd);
  const filename = match ? decodeURIComponent(match[1]) : `document-${docId}.pdf`;
  return { blob, filename };
};


// ════════════════════════════════════════════════════════════════════════════
// ASSETS
// ════════════════════════════════════════════════════════════════════════════
export const getAssetDashboard = () => api.get("/hr/assets/dashboard");

export const getAssets = (params = {}) => api.get("/hr/assets", { params });
export const getAssetById = (id) => api.get(`/hr/assets/${id}`);
export const createAsset = (payload) => api.post("/hr/assets", payload);
// The next free tag for a prefix (LAP -> LAP-0003) and the organisation's own asset names (for the Add Asset dropdowns)
export const getNextAssetTag = (prefix) => api.get("/hr/assets/next-tag", { params: { prefix } });
export const getOrgAssetNames = () => api.get("/hr/assets/requestable-types");
export const updateAsset = (id, payload) => api.put(`/hr/assets/${id}`, payload);
export const deleteAsset = (id) => api.delete(`/hr/assets/${id}`);

export const getMaintenanceByAsset = (assetId) => api.get(`/hr/assets/${assetId}/maintenance`);
export const getMaintenanceById = (assetId, maintId) => api.get(`/hr/assets/${assetId}/maintenance/${maintId}`);
export const createMaintenance = (assetId, payload) => api.post(`/hr/assets/${assetId}/maintenance`, payload);
export const updateMaintenance = (assetId, maintId, payload) => api.put(`/hr/assets/${assetId}/maintenance/${maintId}`, payload);
export const resolveMaintenance = (assetId, maintId, payload) => api.put(`/hr/assets/${assetId}/maintenance/${maintId}/resolve`, payload);

export const getAssetRequests = (params = {}) => api.get("/hr/assets/requests", { params });
export const approveAssetRequest = (reqId, payload) => api.put(`/hr/assets/requests/${reqId}/approve`, payload);
export const rejectAssetRequest = (reqId) => api.put(`/hr/assets/requests/${reqId}/reject`);
// payload: { asset_id } — the available asset handed to the requester (the server assigns it in the same step)
export const fulfillAssetRequest = (reqId, payload) => api.put(`/hr/assets/requests/${reqId}/fulfill`, payload);
// Admin picker: active staff ordered by name, searched on the server ({ search, limit, include_inactive })
export const getAssetEmployeeOptions = (params = {}) => api.get("/hr/assets/employee-options", { params });
export const cancelAssetRequest = (reqId) => api.put(`/hr/assets/requests/${reqId}/cancel`);

export const getAssetCategories = () => api.get("/hr/assets/categories");
export const createAssetCategory = (payload) => api.post("/hr/assets/categories", payload);
export const updateAssetCategory = (catId, payload) => api.put(`/hr/assets/categories/${catId}`, payload);
export const deleteAssetCategory = (catId) => api.delete(`/hr/assets/categories/${catId}`);
export const assignAsset = (assetId, payload) => api.put(`/hr/assets/${assetId}/assign`, payload);
export const returnAsset = (assetId, payload) => api.put(`/hr/assets/${assetId}/return`, payload);

export const getAssetReports = () => api.get("/hr/assets/reports");
export const createAssetReport = (payload) => api.post("/hr/assets/reports", payload);

export const getAssetSettings = () => api.get("/hr/assets/settings");
export const updateAssetSetting = (key, payload) => api.put(`/hr/assets/settings/${key}`, payload);

export async function exportAssetsCsv() {
  const token = getAccessToken();
  const res = await fetch(`${API_BASE_URL}/hr/assets/export/csv`, {
    headers: { Authorization: `Bearer ${token}` },
  });
  if (!res.ok) throw new Error("Failed to export CSV");
  const blob = await res.blob();
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = `assets_${new Date().toISOString().split("T")[0]}.csv`;
  a.click();
  URL.revokeObjectURL(url);
}

export async function exportAssetsExcel() {
  const token = getAccessToken();
  const res = await fetch(`${API_BASE_URL}/hr/assets/export/excel`, {
    headers: { Authorization: `Bearer ${token}` },
  });
  if (!res.ok) throw new Error("Failed to export Excel");
  const blob = await res.blob();
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = `assets_${new Date().toISOString().split("T")[0]}.xlsx`;
  a.click();
  URL.revokeObjectURL(url);
}

// ── TIMELINE/LEARNING ──────────────────────────────────────────────────────
export const getLearningDashboard = () => api.get("/hr/learning/dashboard");

export const getCourses = (params = {}) => api.get("/hr/learning/courses", { params });
export const getCourseById = (id) => api.get(`/hr/learning/courses/${id}`);
export const createCourse = (payload) => api.post("/hr/learning/courses", payload);
export const updateCourse = (id, payload) => api.put(`/hr/learning/courses/${id}`, payload);
export const deleteCourse = (id) => api.delete(`/hr/learning/courses/${id}`);

// ── LEARNING RECORDS (audit L4): enrollments, certifications, skills, program participants ──
// Lists take { page, per_page, employee_id, ... }; an admin sees the organization, anyone else only what is theirs.
export const getEnrollments = (params = {}) => api.get("/hr/learning/enrollments", { params });
/** An admin may name anyone in the organization; anyone else is always enrolled themselves. */
export const createEnrollment = (courseId, employeeId) => api.post("/hr/learning/enrollments", { course_id: courseId, employee_id: employeeId });
// Assign a course to chosen employees: enrolls each once and adds them to the course's open training programs
export const assignCourse = (courseId, employeeIds, notes) =>
  api.post(`/hr/learning/courses/${courseId}/assign`, { employee_ids: employeeIds, notes: notes || undefined });
export const updateEnrollment = (id, payload) => api.put(`/hr/learning/enrollments/${id}`, payload);
export const deleteEnrollment = (id) => api.delete(`/hr/learning/enrollments/${id}`);

export const getCertifications = (params = {}) => api.get("/hr/learning/certifications", { params });
export const createCertification = (payload) => api.post("/hr/learning/certifications", payload);
export const updateCertification = (id, payload) => api.put(`/hr/learning/certifications/${id}`, payload);
export const deleteCertification = (id) => api.delete(`/hr/learning/certifications/${id}`);

export const getSkills = (params = {}) => api.get("/hr/learning/skills", { params });
export const createSkill = (payload) => api.post("/hr/learning/skills", payload);
export const updateSkill = (id, payload) => api.put(`/hr/learning/skills/${id}`, payload);
export const deleteSkill = (id) => api.delete(`/hr/learning/skills/${id}`);

export const getProgramParticipants = (programId) => api.get(`/hr/learning/programs/${programId}/assignments`);
export const addProgramParticipant = (programId, employeeId) =>
  api.post(`/hr/learning/programs/${programId}/assignments`, { employee_id: employeeId });
export const removeProgramParticipant = (programId, assignmentId) =>
  api.delete(`/hr/learning/programs/${programId}/assignments/${assignmentId}`);

/** People of the organization matching a name, email or code, for the Learning pickers (any role). */
export const searchLearningPeople = (search, perPage = 20) =>
  api.get("/hr/employees", { params: { search: search || undefined, per_page: perPage, learners_only: true } });  // HR Admin BUG-4: no admin logins



// ── TRAINING PROGRAMS ──────────────────────────────────────────────────────
export const getTrainingPrograms = (params = {}) => api.get("/hr/learning/programs", { params });
export const getTrainingProgramById = (id) => api.get(`/hr/learning/programs/${id}`);
export const createTrainingProgram = (payload) => api.post("/hr/learning/programs", payload);
export const updateTrainingProgram = (id, payload) => api.put(`/hr/learning/programs/${id}`, payload);
export const deleteTrainingProgram = (id) => api.delete(`/hr/learning/programs/${id}`);

// ── ASSESSMENTS & QUIZZES ──────────────────────────────────────────────────
export const getAssessments = (courseId) => api.get(`/hr/learning/assessments${courseId ? `?course_id=${courseId}` : ''}`);
export const getAssessmentById = (id) => api.get(`/hr/learning/assessments/${id}`);
export const createAssessment = (payload) => api.post("/hr/learning/assessments", payload);
export const updateAssessment = (id, payload) => api.put(`/hr/learning/assessments/${id}`, payload);
export const deleteAssessment = (id) => api.delete(`/hr/learning/assessments/${id}`);

export const getQuestions = (assessmentId) => api.get(`/hr/learning/assessments/${assessmentId}/questions`);
export const createQuestion = (assessmentId, payload) => api.post(`/hr/learning/assessments/${assessmentId}/questions`, payload);
export const updateQuestion = (assessmentId, questionId, payload) => api.put(`/hr/learning/assessments/${assessmentId}/questions/${questionId}`, payload);
export const deleteQuestion = (assessmentId, questionId) => api.delete(`/hr/learning/assessments/${assessmentId}/questions/${questionId}`);

export const getQuizAttempts = (assessmentId, employeeId) => {
  let url = `/hr/learning/assessments/${assessmentId}/attempts`;
  const params = [];
  if (employeeId) params.push(`employee_id=${employeeId}`);
  if (params.length) url += `?${params.join("&")}`;
  return api.get(url);
};

export const startQuiz = (assessmentId, employeeId) => api.post("/hr/learning/assessments/start", { assessment_id: assessmentId, employee_id: employeeId });
export const submitQuiz = (assessmentId, attemptId, answers) =>
  api.post(`/hr/learning/assessments/${assessmentId}/attempts/${attemptId}/submit`, { answers: JSON.stringify(answers) });

/** Attempts waiting for their essays to be marked (admin only), and marking one: { [questionId]: points }. */
export const getQuizReviewQueue = (assessmentId) =>
  api.get("/hr/learning/assessments/review-queue", { params: { assessment_id: assessmentId || undefined } });
export const gradeQuizAttempt = (attemptId, essayPoints) =>
  api.post(`/hr/learning/assessments/attempts/${attemptId}/grade`, { essay_points: essayPoints });

// ── LEARNING REPORTS ───────────────────────────────────────────────────────
/** params: { start_date, end_date } (YYYY-MM-DD) count only enrollments made in that period (audit L12). */
export const getCourseCompletionReport = (params = {}) => api.get("/hr/learning/reports/course-completion", { params });

/** "?start_date=..&end_date=.." for a report download, leaving out empty values. */
export function learningReportQuery(params = {}) {
  const q = Object.entries(params).filter(([, v]) => v !== undefined && v !== null && v !== "")
    .map(([k, v]) => `${encodeURIComponent(k)}=${encodeURIComponent(v)}`).join("&");
  return q ? `?${q}` : "";
}
export const getCertificationReport = () => api.get("/hr/learning/reports/certifications");
export const getSkillGapAnalysis = () => api.get("/hr/learning/reports/skill-gap");

import { refreshSession } from "./api";     // kept beside its only user so this section stays self-contained

/**
 * Downloads a Learning report file (audit L11). The shared JSON client reads non-JSON bodies as text, which would corrupt
 * an .xlsx, so the file is fetched here as a blob but with the shared client's session rules: the current token, one
 * silent refresh and retry on a 401, and a readable error (the server's own message when it sent one) that the page shows.
 */
export async function downloadLearningReport(endpoint, filename) {
  const request = () => fetch(`${API_BASE_URL}${endpoint}`, {
    headers: getAccessToken() ? { Authorization: `Bearer ${getAccessToken()}` } : {},
  });
  let res;
  try {
    res = await request();
    if (res.status === 401 && (await refreshSession())) res = await request();
  } catch {
    throw new Error("The report could not be downloaded. Check your connection and try again.");
  }
  if (!res.ok) {
    let message = "";
    try {
      const body = await res.json();
      const detail = body?.detail ?? body?.message;
      message = typeof detail === "string" ? detail : detail?.message || "";
    } catch { /* not JSON */ }
    if (res.status === 401) message = "Your session has expired. Please sign in again.";
    if (res.status === 403) message = message || "You do not have permission to export this report.";
    throw Object.assign(new Error(message || `The report could not be downloaded (error ${res.status}).`), { status: res.status });
  }
  const blob = await res.blob();
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 0);
  return true;
}



export const exportCourseCompletionReportCsv = (params = {}) =>
  downloadLearningReport(`/hr/learning/reports/course-completion/csv${learningReportQuery(params)}`, `course_completion_${new Date().toISOString().split("T")[0]}.csv`);

export const exportCourseCompletionReportExcel = (params = {}) =>
  downloadLearningReport(`/hr/learning/reports/course-completion/excel${learningReportQuery(params)}`, `course_completion_${new Date().toISOString().split("T")[0]}.xlsx`);

export const exportCertificationReportCsv = () =>
  downloadLearningReport("/hr/learning/reports/certifications/csv", `certifications_${new Date().toISOString().split("T")[0]}.csv`);

export const exportCertificationReportExcel = () =>
  downloadLearningReport("/hr/learning/reports/certifications/excel", `certifications_${new Date().toISOString().split("T")[0]}.xlsx`);

export const exportSkillGapReportCsv = () =>
  downloadLearningReport("/hr/learning/reports/skill-gap/csv", `skill_gap_${new Date().toISOString().split("T")[0]}.csv`);

export const exportSkillGapReportExcel = () =>
  downloadLearningReport("/hr/learning/reports/skill-gap/excel", `skill_gap_${new Date().toISOString().split("T")[0]}.xlsx`);

export const getPerformanceDashboard = (employeeId) => api.get(`/hr/performance/dashboard${employeeId ? `?employee_id=${employeeId}` : ""}`);

export const getReviewCycles = () => api.get("/hr/performance/cycles");
export const getReviewCycleById = (id) => api.get(`/hr/performance/cycles/${id}`);
export const createReviewCycle = (payload) => api.post("/hr/performance/cycles", payload);
export const updateReviewCycle = (id, payload) => api.put(`/hr/performance/cycles/${id}`, payload);
export const deleteReviewCycle = (id) => api.delete(`/hr/performance/cycles/${id}`);

export const getPerformanceGoals = (employeeId) => api.get(`/hr/performance/goals${employeeId ? `?employee_id=${employeeId}` : ''}`);
export const getPerformanceGoalById = (id) => api.get(`/hr/performance/goals/${id}`);
export const createPerformanceGoal = (payload) => api.post("/hr/performance/goals", payload);
export const updatePerformanceGoal = (id, payload) => api.put(`/hr/performance/goals/${id}`, payload);
export const deletePerformanceGoal = (id) => api.delete(`/hr/performance/goals/${id}`);

export const getPerformanceKpis = (employeeId) => api.get(`/hr/performance/kpis${employeeId ? `?employee_id=${employeeId}` : ''}`);
export const getPerformanceKpiById = (id) => api.get(`/hr/performance/kpis/${id}`);
export const createPerformanceKpi = (payload) => api.post("/hr/performance/kpis", payload);
export const updatePerformanceKpi = (id, payload) => api.put(`/hr/performance/kpis/${id}`, payload);
export const deletePerformanceKpi = (id) => api.delete(`/hr/performance/kpis/${id}`);

export const getPerformanceReviews = (employeeId) => api.get(`/hr/performance${employeeId ? `?employee_id=${employeeId}` : ''}`);
export const getPerformanceReviewById = (id) => api.get(`/hr/performance/${id}`);
export const createPerformanceReview = (payload) => api.post("/hr/performance", payload);
export const updatePerformanceReview = (id, payload) => api.put(`/hr/performance/${id}`, payload);
export const deletePerformanceReview = (id) => api.delete(`/hr/performance/${id}`);

export const getPeerFeedback = (employeeId, reviewerId) => {
  let url = "/hr/performance/feedback";
  const params = [];
  if (employeeId) params.push(`employee_id=${employeeId}`);
  if (reviewerId) params.push(`reviewer_id=${reviewerId}`);
  if (params.length) url += `?${params.join("&")}`;
  return api.get(url);
};
export const createPeerFeedback = (payload) => api.post("/hr/performance/feedback", payload);
export const deletePeerFeedback = (id) => api.delete(`/hr/performance/feedback/${id}`);

export const getImprovementPlans = (employeeId) => api.get(`/hr/performance/pips${employeeId ? `?employee_id=${employeeId}` : ''}`);
export const getImprovementPlanById = (id) => api.get(`/hr/performance/pips/${id}`);
export const createImprovementPlan = (payload) => api.post("/hr/performance/pips", payload);
export const updateImprovementPlan = (id, payload) => api.put(`/hr/performance/pips/${id}`, payload);
export const deleteImprovementPlan = (id) => api.delete(`/hr/performance/pips/${id}`);

export const getPerformanceAppraisals = (employeeId) => api.get(`/hr/performance/appraisals${employeeId ? `?employee_id=${employeeId}` : ''}`);
export const getPerformanceAppraisalById = (id) => api.get(`/hr/performance/appraisals/${id}`);
export const createPerformanceAppraisal = (payload) => api.post("/hr/performance/appraisals", payload);
export const updatePerformanceAppraisal = (id, payload) => api.put(`/hr/performance/appraisals/${id}`, payload);
export const deletePerformanceAppraisal = (id) => api.delete(`/hr/performance/appraisals/${id}`);

export const getPerformanceAnalytics = (employeeId) => api.get(`/hr/performance/analytics${employeeId ? `?employee_id=${employeeId}` : ""}`);

export const getDefaultReviewers = (employeeId) => api.get(`/hr/performance/default-reviewers?employee_id=${employeeId}`);

// ── COMPENSATION & BENEFITS HELPERS ─────────────────────────────────────────
// Compensation Dashboard, PayGrades, Bands, Components, Structures, EmployeeCompensation,
// Revisions, Allowances, Benefits, EmployeeBenefits are exported at top of file (lines 17-63)

// ── HR DASHBOARD STATS ──────────────────────────────────────────────────────
export const getHrDashboardStats = () => api.get("/hr/dashboard/stats");

// ════════════════════════════════════════════════════════════════════════════
// ATTENDANCE MODULE
// ════════════════════════════════════════════════════════════════════════════

// ── Dashboard ──────────────────────────────────────────────────────────────
export const getAttendanceDashboard = (params = {}) => api.get("/hr/attendance/dashboard", { params });

// ── Attendance Records ────────────────────────────────────────────────────
export const getAttendanceRecords = (params = {}) => api.get("/hr/attendance/records", { params });
export const getAttendanceRecordById = (id) => api.get(`/hr/attendance/records/${id}`);

// ── Shifts ────────────────────────────────────────────────────────────────
export const getShifts = (params = {}) => api.get("/hr/attendance/shifts", { params });
export const getShiftById = (id) => api.get(`/hr/attendance/shifts/${id}`);
export const createShift = (payload) => api.post("/hr/attendance/shifts", payload);
export const updateShift = (id, payload) => api.put(`/hr/attendance/shifts/${id}`, payload);
export const deleteShift = (id) => api.delete(`/hr/attendance/shifts/${id}`);

// ── Shift Rosters ─────────────────────────────────────────────────────────
export const getShiftRosters = (params = {}) => api.get("/hr/attendance/shifts/rosters", { params });
export const createShiftRoster = (payload) => api.post("/hr/attendance/shifts/rosters", payload);
export const deleteShiftRoster = (id) => api.delete(`/hr/attendance/shifts/rosters/${id}`);

// ── Holidays ──────────────────────────────────────────────────────────────
export const getHolidays = (params = {}) => api.get("/hr/attendance/holidays", { params });
export const getHolidayById = (id) => api.get(`/hr/attendance/holidays/${id}`);
export const createHoliday = (payload) => api.post("/hr/attendance/holidays", payload);
export const updateHoliday = (id, payload) => api.put(`/hr/attendance/holidays/${id}`, payload);
export const deleteHoliday = (id) => api.delete(`/hr/attendance/holidays/${id}`);
export const importHolidays = (payload) => api.post("/hr/attendance/holidays/import", payload);

// ── Exports ────────────────────────────────────────────────────────────────
// Attendance exports. The CSV and the Excel file come from different endpoints and are different
// formats; the file name is taken from the server's Content-Disposition so the extension always
// matches what was actually downloaded (ZHR-56).
async function downloadAttendanceExport(kind, params = {}) {
  const token = getAccessToken();
  const queryString = Object.entries(params)
    .filter(([_, v]) => v !== undefined && v !== null && v !== "")
    .map(([k, v]) => `${encodeURIComponent(k)}=${encodeURIComponent(v)}`)
    .join("&");
  const response = await fetch(`${API_BASE_URL}/hr/attendance/export/${kind}${queryString ? `?${queryString}` : ""}`, {
    headers: { Authorization: `Bearer ${token}` },
  });
  if (!response.ok) {
    let detail = "";
    try { const body = await response.json(); detail = body?.message || body?.detail || ""; } catch { /* not JSON */ }
    throw new Error(detail || `Failed to export attendance ${kind === "csv" ? "CSV" : "Excel"} (${response.status})`);
  }
  const blob = await response.blob();
  const header = response.headers.get("Content-Disposition") || "";
  const match = /filename\*?=(?:UTF-8'')?"?([^";]+)"?/i.exec(header);
  const filename = match ? decodeURIComponent(match[1]) : `attendance_export.${kind === "csv" ? "csv" : "xlsx"}`;
  const url = window.URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  window.URL.revokeObjectURL(url);
  return filename;
}

export const exportAttendanceCsv = (params = {}) => downloadAttendanceExport("csv", params);
export const exportAttendanceExcel = (params = {}) => downloadAttendanceExport("excel", params);

// ── Analytics ─────────────────────────────────────────────────────────────
export const getAttendanceAnalytics = (params = {}) => api.get("/hr/attendance/analytics", { params });
export const getAttendanceKpis = (params = {}) => api.get("/hr/attendance/analytics/summary", { params });
export const getAttendanceTrends = (params = {}) => api.get("/hr/attendance/analytics/trends", { params });
export const getDepartmentAnalysis = (params = {}) => api.get("/hr/attendance/analytics/department", { params });
export const getOvertimeAnalytics = (params = {}) => api.get("/hr/attendance/analytics/overtime", { params });
export const getShiftEfficiency = (params = {}) => api.get("/hr/attendance/analytics/shift-efficiency", { params });

// ── LEAVE CRUD SPECIFIC ─────────────────────────────────────────────────────
export const createLeaveRequest = (payload) => api.post("/hr/leaves", payload);
export const getLeaveRequests = (employeeId, params = {}, opts) => {
  const query = new URLSearchParams();
  if (employeeId) query.set("employee_id", employeeId);
  if (params.status) query.set("status", params.status);
  if (params.leave_type) query.set("leave_type", params.leave_type);
  if (params.start_date) query.set("start_date", params.start_date);
  if (params.end_date) query.set("end_date", params.end_date);
  // server-side paging and filters (the response is then { items, total, page, per_page })
  if (params.page) query.set("page", params.page);
  if (params.per_page) query.set("per_page", params.per_page);
  if (params.search) query.set("search", params.search);
  if (params.department_name) query.set("department_name", params.department_name);
  if (params.decided) query.set("decided", "true");
  const qs = query.toString();
  return api.get(`/hr/leaves${qs ? `?${qs}` : ""}`, opts);
};
export const getLeaveRequest = (id) => api.get(`/hr/leaves/${id}`);
export const updateLeaveRequest = (id, payload) => api.put(`/hr/leaves/${id}`, payload);
export const deleteLeaveRequest = (id) => api.delete(`/hr/leaves/${id}`);
export const reviewLeaveRequest = (id, payload) => api.put(`/hr/leaves/${id}/review`, payload);
export const getLeaveDashboard = () => api.get("/hr/leaves/dashboard");
export const getLeaveCalendar = (params = {}) => {
  const query = new URLSearchParams();
  if (params.year) query.set("year", params.year);
  if (params.month) query.set("month", params.month);
  const qs = query.toString();
  return api.get(`/hr/leaves/calendar${qs ? `?${qs}` : ""}`);
};
export const getLeaveStatistics = () => api.get("/hr/leaves/statistics");
// Leave → Leave Policy: upload the leave policy / handbook, the AI drafts the set-up, HR reviews and applies it
export const getLeavePolicy = () => api.get("/hr/leaves/policy");
export const analyzeLeavePolicy = (file) => {
  const fd = new FormData();
  fd.append("file", file);
  return api.post("/hr/leaves/policy/analyze", fd, { timeoutMs: 180000 });   // the AI reads the whole policy
};
export const getLeavePolicyImport = (id) => api.get(`/hr/leaves/policy/imports/${id}`);
export const applyLeavePolicy = (id, body) => api.post(`/hr/leaves/policy/imports/${id}/apply`, body);
export const discardLeavePolicy = (id) => api.post(`/hr/leaves/policy/imports/${id}/discard`);
export const downloadLeavePolicyFile = (id, name) => fetchDocumentFile(`/hr/leaves/policy/imports/${id}/file`, name || "leave-policy");
export const getLeaveTypeConfigs = () => api.get("/hr/leaves/type-configs");
export const createLeaveTypeConfig = (payload) => api.post("/hr/leaves/type-configs", payload);
export const updateLeaveTypeConfig = (id, payload) => api.put(`/hr/leaves/type-configs/${id}`, payload);
export const deleteLeaveTypeConfig = (id) => api.delete(`/hr/leaves/type-configs/${id}`);
export const getLeaveBalances = (employeeId, opts) =>
  api.get(`/hr/leaves/balance${employeeId ? `?employee_id=${employeeId}` : ""}`, opts);
export const updateLeaveBalance = (id, payload) => api.put(`/hr/leaves/balance/${id}`, payload);
export const initLeaveBalances = (employeeId, year) =>
  api.post(`/hr/leaves/balance/init?employee_id=${employeeId}&year=${year}`);
export const getLeaveSettings = () => api.get("/hr/leaves/settings");
export const updateLeaveSettings = (payload) => api.put("/hr/leaves/settings", payload);
export const resetLeaveSettings = () => api.delete("/hr/leaves/settings");

// ── WORKFORCE PLANNING SPECIFIC ─────────────────────────────────────────────
export const getWorkforcePlans = () => api.get("/hr/workforce-planning");
export const createWorkforcePlan = (payload) => api.post("/hr/workforce-planning", payload);
export const getWorkforceSummary = () => api.get("/hr/workforce/summary");

// ── WORKFORCE PLANNING V2 (Production API) ─────────────────────────────────
export const getWorkforceDashboard = () => api.get("/hr/workforce/dashboard");

export const getWfPlans = (params = {}) => api.get("/hr/workforce/plans", { params });
export const getWfPlanById = (id) => api.get(`/hr/workforce/plans/${id}`);
export const createWfPlan = (payload) => api.post("/hr/workforce/plans", payload);
export const updateWfPlan = (id, payload) => api.put(`/hr/workforce/plans/${id}`, payload);
export const deleteWfPlan = (id) => api.delete(`/hr/workforce/plans/${id}`);

export const getWfHeadcounts = (params = {}) => api.get("/hr/workforce/headcount", { params });
export const getWfHeadcountById = (id) => api.get(`/hr/workforce/headcount/${id}`);
export const createWfHeadcount = (payload) => api.post("/hr/workforce/headcount", payload);
export const updateWfHeadcount = (id, payload) => api.put(`/hr/workforce/headcount/${id}`, payload);
export const deleteWfHeadcount = (id) => api.delete(`/hr/workforce/headcount/${id}`);

export const getWfSuccessions = (params = {}) => api.get("/hr/workforce/succession", { params });
export const getWfSuccessionById = (id) => api.get(`/hr/workforce/succession/${id}`);
export const createWfSuccession = (payload) => api.post("/hr/workforce/succession", payload);
export const updateWfSuccession = (id, payload) => api.put(`/hr/workforce/succession/${id}`, payload);
export const deleteWfSuccession = (id) => api.delete(`/hr/workforce/succession/${id}`);

export const getWfReports = (params = {}) => api.get("/hr/workforce/reports", { params });
export const generateWfReport = (payload) => api.post("/hr/workforce/reports/generate", payload);

async function downloadWfExport(endpoint, filename) {
  const token = getAccessToken();
  const res = await fetch(`${API_BASE_URL}${endpoint}`, {
    headers: { Authorization: `Bearer ${token}` },
  });
  if (!res.ok) throw new Error("Failed to export workforce report");
  const blob = await res.blob();
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  a.click();
  URL.revokeObjectURL(url);
}

export const exportWfCsv = (reportType = "workforce_summary") =>
  downloadWfExport(`/hr/workforce/reports/export/csv?report_type=${reportType}`, `workforce_${reportType}_${new Date().toISOString().split("T")[0]}.csv`);

export const exportWfExcel = (reportType = "workforce_summary") =>
  downloadWfExport(`/hr/workforce/reports/export/excel?report_type=${reportType}`, `workforce_${reportType}_${new Date().toISOString().split("T")[0]}.xlsx`);

export const exportWfPdf = (reportType = "workforce_summary") =>
  downloadWfExport(`/hr/workforce/reports/export/pdf?report_type=${reportType}`, `workforce_${reportType}_${new Date().toISOString().split("T")[0]}.pdf`);

// ── DOCUMENTS ──────────────────────────────────────────────────────────────
// NOTE: api.js uses raw fetch and resolves to the parsed JSON body directly
// (not an axios-style { data, status, headers } envelope). Every document
// component (EmployeeDocumentsPage.jsx, company-documents.jsx, dashboard.jsx,
// approvals.jsx, settings.jsx) was written expecting `res.data`, so we wrap
// the result here to match that shape without having to touch 5 files.

/**
 * Get all HR documents.
 * @param {Object} params  - Optional filters:
 *   category    {string}  – "company" | "employee" | "policy" | "contract" | "other"
 *   status      {string}  – "pending" | "approved" | "rejected" | "expired"
 *   employee_id {number}  – filter to a specific employee
 *   employee_id_str {string} – filter by employee ID, employee code, legacy code
 *                               or numeric employee id; case-insensitive partial
 *   search      {string}  – search by title, document type, or employee ID/code/name
 */
export const getDocuments = (params = {}) => {
  // Build query string from non-empty params
  const query = Object.entries(params)
    .filter(([, v]) => v !== undefined && v !== null && v !== "")
    .map(([k, v]) => `${encodeURIComponent(k)}=${encodeURIComponent(v)}`)
    .join("&");
  return api.get(`/hr/documents${query ? `?${query}` : ""}`).then(data => ({ data }));
};

// Get a single document by ID
export const getDocumentById = (documentId) =>
  api.get(`/hr/documents/${documentId}`).then(data => ({ data }));

async function fetchDocumentFile(path, fallbackName, { method = "GET", body } = {}) {
  const token = getAccessToken();
  const res = await fetch(`${API_BASE_URL}${path}`, {
    method,
    headers: {
      Authorization: `Bearer ${token}`,
      ...(body === undefined ? {} : { "Content-Type": "application/json" }),
    },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (!res.ok) {
    // Prefer the API's `detail` so the user is told *why* the preview failed.
    // 410 in particular means the record exists but the bytes are not on the
    // server — "Failed to load document: 410" told the user nothing (ZHR 44).
    let detail = null;
    let body = null;
    try {
      body = await res.clone().json();
      detail = typeof body?.detail === "string" ? body.detail : (body?.detail?.message || body?.message || null);
    } catch {
      detail = null;
    }
    if (res.status === 410) {
      // The record exists but its file is gone from the server (QA R1-17 / R1-22). `recovery` says what the viewer can do:
      // upload_version (admin, company document), request_reupload (admin, employee document), upload_again, ask_admin.
      const missing = new Error(detail || "This file is no longer stored on the server. Please upload it again.");
      Object.assign(missing, { status: 410, code: body?.error || "DOC_FILE_MISSING", recovery: body?.recovery || null });
      throw missing;
    }
    if (res.status === 403) {
      throw new Error(detail || "You do not have permission to open this document.");
    }
    if (res.status === 401) {
      throw new Error("Your session has expired. Sign in again to preview documents.");
    }
    throw new Error(detail || `Failed to load document: ${res.status}`);
  }
  const blob = await res.blob();
  const disposition = res.headers.get("Content-Disposition") || "";
  const match = disposition.match(/filename="?([^"]+)"?/);
  const filename = match ? match[1] : fallbackName;
  return { blob, filename };
}

/**
 * Fetch the raw file for a document (for viewing/downloading in the browser).
 * Returns { blob, filename } — build an object URL from `blob` to preview or
 * save it, since the endpoint requires an Authorization header a plain
 * <a href> / window.open can't attach.
 */
export const getDocumentFile = (documentId) =>
  fetchDocumentFile(`/hr/documents/${documentId}/file`, `document-${documentId}`);

/** Same as getDocumentFile, but for one historical version of a document. */
export const getDocumentVersionFile = (documentId, versionId) =>
  fetchDocumentFile(`/hr/documents/${documentId}/versions/${versionId}/file`, `document-${documentId}-v${versionId}`);

/**
 * Upload a new document (multipart/form-data).
 *
 * Uses native fetch (NOT the api wrapper) so the browser sets the correct
 * multipart/form-data Content-Type + boundary automatically.
 *
 * The api wrapper hard-codes Content-Type: application/json which corrupts
 * multipart uploads and causes FastAPI to return 422 "Field required".
 *
 * Build a FormData before calling:
 *   const fd = new FormData();
 *   fd.append("file", fileObject);
 *   fd.append("title", "Offer Letter");
 *   fd.append("category", "employee");        // optional, defaults to "other"
 *   fd.append("document_type", "offer_letter"); // optional
 *   fd.append("employee_id", 42);             // optional
 *   fd.append("expiry_date", "2026-12-31");   // optional, YYYY-MM-DD
 *   fd.append("tags", JSON.stringify(["onboarding"])); // optional
 */
export async function uploadDocument(formData) {
  const token = getAccessToken();
  // Do NOT set Content-Type — browser sets it automatically with the correct
  // multipart boundary when body is a FormData instance.
  const res = await fetch(`${API_BASE_URL}/hr/documents/upload`, {
    method: "POST",
    headers: { Authorization: `Bearer ${token}` },
    body: formData,
  });
  if (!res.ok) {
    const detail = await res.json().catch(() => ({}));
    const err = new Error(`Upload failed: ${res.status}`);
    err.response = { data: detail };
    throw err;
  }
  const data = await res.json();
  return { data };
}

// Soft-delete a document
export const deleteDocument = (documentId) =>
  api.delete(`/hr/documents/${documentId}`).then(data => ({ data }));

/**
 * Update document approval status.
 * @param {number} documentId
 * @param {string} newStatus         – "pending" | "approved" | "rejected" | "expired"
 * @param {string} [rejectionReason] – required when newStatus === "rejected"
 */
export const updateDocumentStatus = (documentId, newStatus, rejectionReason = undefined) =>
  api.patch(`/hr/documents/${documentId}/status`, {
    status: newStatus,
    ...(rejectionReason !== undefined && { rejection_reason: rejectionReason }),
  }).then(data => ({ data }));

// Edit document metadata (title, description, category, document_type, employee_id, expiry_date, tags)
export const updateDocument = (documentId, updateData) =>
  api.put(`/hr/documents/${documentId}`, updateData).then(data => ({ data }));

// ── DOCUMENT DASHBOARD STATS ──────────────────────────────────────────────
export const getDocumentDashboardStats = () =>
  api.get("/hr/documents/dashboard/stats").then(data => ({ data }));

// ── DOCUMENT VERSIONS ─────────────────────────────────────────────────────
export const getDocumentVersions = (documentId) =>
  api.get(`/hr/documents/${documentId}/versions`).then(data => ({ data }));

export async function uploadDocumentVersion(documentId, formData) {
  const token = getAccessToken();
  const res = await fetch(`${API_BASE_URL}/hr/documents/${documentId}/versions`, {
    method: "POST",
    headers: { Authorization: `Bearer ${token}` },
    body: formData,
  });
  if (!res.ok) {
    const detail = await res.json().catch(() => ({}));
    const err = new Error(`Version upload failed: ${res.status}`);
    err.response = { data: detail };
    throw err;
  }
  const data = await res.json();
  return { data };
}

// ── APPROVAL WORKFLOW ──────────────────────────────────────────────────────
export const getPendingApprovals = () =>
  api.get("/hr/documents/approvals/pending").then(data => ({ data }));

export const approveDocument = (documentId, comment) =>
  api.post(`/hr/documents/${documentId}/approve`, comment ? { comment } : {}).then(data => ({ data }));

export const rejectDocument = (documentId, comment) =>
  api.post(`/hr/documents/${documentId}/reject`, comment ? { comment } : {}).then(data => ({ data }));

export const getApprovalAuditLog = (documentId) => {
  const params = documentId ? `?document_id=${documentId}` : "";
  return api.get(`/hr/documents/approvals/audit-log${params}`).then(data => ({ data }));
};


// ── DOCUMENT-EMPLOYEE ASSIGNMENTS ──────────────────────────────────────────
export const assignDocumentToEmployees = (documentId, employeeIds, notes) =>
  api.post(`/hr/documents/${documentId}/assign`, { employee_ids: employeeIds, notes }).then(data => ({ data }));

export const getDocumentAssignments = (documentId) =>
  api.get(`/hr/documents/${documentId}/assignments`).then(data => ({ data }));

export const removeDocumentAssignment = (assignmentId) =>
  api.delete(`/hr/documents/assignments/${assignmentId}`).then(data => ({ data }));

export const getMyAssignedDocuments = () =>
  api.get("/hr/documents/assigned-to-me").then(data => ({ data }));


/// ── DEPARTMENT CRUD SPECIFIC ────────────────────────────────────────────────

// GET an individual department by its ID
export const getDepartmentById = (deptId) =>
  api.get(`/hr/departments/${deptId}`).then(data => ({ data }));

// POST - Create a new department
// Ensure payload contains: { name: "Engineering", code: "ENG", description: "..." }
export const createDepartment = (payload) =>
  api.post("/hr/departments", payload).then(data => ({ data }));

// PUT - Update an existing department
export const updateDepartment = (deptId, payload) =>
  api.put(`/hr/departments/${deptId}`, payload).then(data => ({ data }));

// DELETE - Deactivate/Remove a department
export const deleteDepartment = (deptId) =>
  api.delete(`/hr/departments/${deptId}`).then(data => ({ data }));


export const getDepartments = (params = {}) => api.get("/hr/departments", { params }).then(data => ({ data }));
export const getDepartmentSettings = (params = {}) => api.get("/hr/departments/settings", { params });
export const saveDepartmentSettings = (payload) => api.put("/hr/departments/settings", payload);
export const getDesignations = (params) => api.get("/hr/designations", { params });
// Server-computed report for the Designation Reports page (totals, per-department table, trends).
export const getDesignationSettings = (params = {}) => api.get("/hr/designations/settings", { params });
export const saveDesignationSettings = (payload) => api.put("/hr/designations/settings", payload);
export const getDesignationReport = (params) => api.get("/hr/designations/report", { params });

// ── DESIGNATIONS CRUD SPECIFIC ──────────────────────────────────────────────
export const getDesignationById = (id) =>
  api.get(`/hr/designations/${id}`).then(data => ({ data }));
export const createDesignation = (payload) =>
  api.post("/hr/designations", payload).then(data => ({ data }));
export const updateDesignation = (id, payload) =>
  api.put(`/hr/designations/${id}`, payload).then(data => ({ data }));
/** Delete a designation; `moveTo` (another designation's id) moves its people there first (BUG-25). */
export const deleteDesignation = (id, moveTo) =>
  api.delete(`/hr/designations/${id}`, moveTo ? { params: { move_to: moveTo } } : undefined).then(data => ({ data }));
/** Give a designation to existing people: { employee_ids, sync_job_title } → { assigned, unchanged, employees }. */
export const assignDesignation = (id, payload) => api.post(`/hr/designations/${id}/assign`, payload);
/** Who holds a designation (current people first): [{ id, name, employee_code, job_title, status }]. */
export const getDesignationHolders = (id) => api.get(`/hr/designations/${id}/employees`);

// ── ORGANIZATION CHART: one set of departments, teams, positions and reporting lines (hr/org_structure_router.py) ──
export const getOrgStructure = () => api.get("/hr/structure");
export const getStructurePerson = (id) => api.get(`/hr/structure/people/${id}`);
/** { department_id, team_id, designation_id, manager_id, employment_type_key, move_open_work, reason }: only what is sent changes. */
export const saveStructurePerson = (id, payload) => api.put(`/hr/structure/people/${id}`, payload);
export const getStructureMatches = () => api.get("/hr/structure/matches");
export const resolveStructureMatch = (payload) => api.post("/hr/structure/matches", payload);
export const getOwnEmploymentTypes = () => api.get("/hr/structure/employment-types");
export const getTeams = () => api.get("/hr/teams");
export const createTeam = (payload) => api.post("/hr/teams", payload);
export const updateTeam = (id, payload) => api.put(`/hr/teams/${id}`, payload);
export const deleteTeam = (id) => api.delete(`/hr/teams/${id}`);

// ── (Employee management endpoints moved to src/service/employee.js) ──────────

// ── Document Folders ──────────────────────────────────────────────────────────
export const getDocumentFolders = (parentId = null) => {
  const params = parentId !== null ? `?parent_id=${parentId}` : "";
  return api.get(`/hr/document-folders${params}`).then(data => ({ data }));
};
export const getFolderBreadcrumb = (folderId) =>
  api.get(`/hr/document-folders/${folderId}/breadcrumb`).then(data => ({ data }));
export const createDocumentFolder = (name, parentId = null) => {
  const fd = new FormData();
  fd.append("name", name);
  if (parentId !== null && parentId !== undefined) fd.append("parent_id", parentId);
  return api.post("/hr/document-folders", fd).then(data => ({ data }));
};
export const renameDocumentFolder = (folderId, name) => {
  const fd = new FormData();
  fd.append("name", name);
  return api.patch(`/hr/document-folders/${folderId}`, fd).then(data => ({ data }));
};
export const deleteDocumentFolder = (folderId) =>
  api.delete(`/hr/document-folders/${folderId}`).then(data => ({ data }));
export const assignFolderToEmployees = (folderId, employeeIds, notes = "") => {
  const fd = new FormData();
  fd.append("employee_ids", employeeIds.join(","));
  if (notes) fd.append("notes", notes);
  return api.post(`/hr/document-folders/${folderId}/assign`, fd).then(data => ({ data }));
};

/** Authenticated file download for any document-module path (ZIP exports, version files): `{ blob, filename }`. */
export { fetchDocumentFile as fetchAuthenticatedFile };
