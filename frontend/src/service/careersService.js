/** Careers page: HR settings and postings, the public careers page and job page, and sharing on LinkedIn. */
import { api, API_BASE_URL } from "./api";

const enc = encodeURIComponent;

// ── HR ──────────────────────────────────────────────────────────────────────────────────────────────────────────────────
export const getCareersOverview = () => api.get("/hr/recruitment/careers");
export const saveCareersSite = (data) => api.put("/hr/recruitment/careers/site", data);
export const getCareersApplicationForm = () => api.get("/hr/recruitment/careers/application-form");
export const saveCareersApplicationForm = (form) => api.put("/hr/recruitment/careers/application-form", { form });
export const getCandidateCareersApplications = (candidateId) => api.get(`/hr/recruitment/careers/candidates/${candidateId}/applications`);
export const getCareersPosting = (requisitionId) => api.get(`/hr/recruitment/requisitions/${requisitionId}/careers-posting`);
export const saveCareersPosting = (requisitionId, data) => api.put(`/hr/recruitment/requisitions/${requisitionId}/careers-posting`, data);

// ── public (no sign-in) ─────────────────────────────────────────────────────────────────────────────────────────────────
export const getPublicCareers = (slug) => api.get(`/public/careers/${enc(slug)}`, { auth: false });
export const getPublicJob = (slug, jobSlug) => api.get(`/public/careers/${enc(slug)}/jobs/${enc(jobSlug)}`, { auth: false });
export const applyForJob = (slug, jobSlug, formData) =>
  api.post(`/public/careers/${enc(slug)}/jobs/${enc(jobSlug)}/apply`, formData, { auth: false });

// ── sharing ─────────────────────────────────────────────────────────────────────────────────────────────────────────────
/** LinkedIn's share dialog for a link. Give it the API's share page (`share_url`): LinkedIn reads that page's preview. */
export const linkedinShareUrl = (url) => `https://www.linkedin.com/sharing/share-offsite/?url=${enc(url)}`;
/** The link to paste into a LinkedIn job post ("Apply on company website"): the job page, tagged so applicants are counted. */
export const linkedinApplyLink = (jobUrl) => (jobUrl ? `${jobUrl}${jobUrl.includes("?") ? "&" : "?"}source=linkedin` : "");
/** A logo path served by the API (`/public/onboarding/email-logo/...`) as an address the browser can load. */
export const apiAsset = (path) => (path ? `${API_BASE_URL}${path}` : "");

/** The `?source=` / `utm_source=` the visitor arrived with, so HR sees which link brings applicants. */
export function arrivalSource(search) {
  try {
    const q = new URLSearchParams(search || "");
    return (q.get("source") || q.get("utm_source") || "").slice(0, 100);
  } catch {
    return "";
  }
}

export const WORK_MODES = [
  { value: "onsite", label: "On-site" },
  { value: "hybrid", label: "Hybrid" },
  { value: "remote", label: "Remote" },
];
export const PAY_PERIODS = [
  { value: "year", label: "per year" },
  { value: "month", label: "per month" },
  { value: "hour", label: "per hour" },
];
