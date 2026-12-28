// "Set up docs for your organisation", the organisation's onboarding package, portal forms and upload categories.
import { api, API_BASE_URL, getAccessToken } from "./api";
import { openFile } from "../utils/fileViewer";

const BASE = "/hr/onboarding/docs-setup";

// ── the wizard ──────────────────────────────────────────────────────────────────────────────────────────────────────
export const getDocsSetupStatus = () => api.get(`${BASE}/status`);
export const openDocsSetupSession = () => api.post(`${BASE}/sessions`);
export const getDocsSetupSession = (id) => api.get(`${BASE}/sessions/${id}`);
export const setDocsSetupStep = (id, step) => api.put(`${BASE}/sessions/${id}/step`, { step });
export const uploadDocsSetupFile = (id, file, label) => {
  const fd = new FormData();
  fd.append("file", file);
  if (label) fd.append("label", label);
  return api.post(`${BASE}/sessions/${id}/files`, fd, { timeoutMs: 180000 });
};
export const deleteDocsSetupFile = (id, fileId) => api.delete(`${BASE}/sessions/${id}/files/${fileId}`);
export const setDocsSetupFileLabel = (id, fileId, label) => api.put(`${BASE}/sessions/${id}/files/${fileId}`, { label });
export const getDocsSetupFileLink = (id, fileId, { page, chunk } = {}) =>
  api.get(`${BASE}/sessions/${id}/files/${fileId}/view`, { params: { page, chunk } });
export const analyseDocsSetup = (id) => api.post(`${BASE}/sessions/${id}/analyse`, undefined, { timeoutMs: 300000 });
export const cancelDocsSetup = (id) => api.post(`${BASE}/sessions/${id}/cancel`);
export const stopDocsSetupAnalysis = (id) => api.post(`${BASE}/sessions/${id}/stop-analysis`);
export const getDocsSetupProposals = (id, target) => api.get(`${BASE}/sessions/${id}/proposals`, { params: { target } });
export const decideDocsSetupProposal = (id, pid, decision, finalValue) =>
  api.patch(`${BASE}/sessions/${id}/proposals/${pid}`, { decision, final_value: finalValue });
export const bulkDocsSetupProposals = (id, target, minConfidence, decision = "accepted") =>
  api.post(`${BASE}/sessions/${id}/proposals/bulk`, { target, min_confidence: minConfidence, decision });
export const addDocsSetupChange = (id, change) => api.post(`${BASE}/sessions/${id}/proposals/manual`, change);
export const getDocsSetupMapping = (id, fileId) => api.get(`${BASE}/sessions/${id}/mapping/${fileId}`);
export const setDocsSetupMapping = (id, fileId, mapping) => api.put(`${BASE}/sessions/${id}/mapping/${fileId}`, mapping);
export const getDocsSetupMappingOptions = (id) => api.get(`${BASE}/sessions/${id}/mapping-options`);
export const getDocsSetupSummary = (id) => api.get(`${BASE}/sessions/${id}/summary`);
export const setDocsSetupOptions = (id, options) => api.put(`${BASE}/sessions/${id}/options`, options);
// roleTitles (BUG-18): titles typed on the review page for roles read from the documents without one, { slug: title }
export const applyDocsSetup = (id, key, roleTitles) => api.post(`${BASE}/sessions/${id}/apply`,
  roleTitles && Object.keys(roleTitles).length ? { role_titles: roleTitles } : undefined,
  { headers: { "Idempotency-Key": key }, timeoutMs: 180000 });
export const undoDocsSetup = (id) => api.post(`${BASE}/sessions/${id}/undo`);
export const approveReleaseDocsSetup = (id, body) => api.post(`${BASE}/sessions/${id}/approve-release`, body, { timeoutMs: 180000 });

/** The draft built from a mapped file, as a PDF blob (a watermarked preview). */
export async function getDocsSetupPreviewPdf(id, fileId) {
  const res = await fetch(`${API_BASE_URL}${BASE}/sessions/${id}/mapping/${fileId}/preview.pdf`, {
    headers: { Authorization: `Bearer ${getAccessToken()}` },
  });
  if (!res.ok) {
    let message = "The preview could not be made.";
    try { const body = await res.json(); message = body?.detail?.message || body?.detail || body?.message || message; } catch { /* not JSON */ }
    throw new Error(typeof message === "string" ? message : "The preview could not be made.");
  }
  return res.blob();
}

/** The document as a Word file (its edits in it, its details as {{fields}}), saved to the computer. */
export async function downloadDocsSetupWord(id, fileId, filename) {
  const res = await fetch(`${API_BASE_URL}${BASE}/sessions/${id}/mapping/${fileId}/document.docx`, {
    headers: { Authorization: `Bearer ${getAccessToken()}` },
  });
  if (!res.ok) throw new Error("The Word file could not be made.");
  const url = URL.createObjectURL(await res.blob());
  const a = document.createElement("a");
  a.href = url;
  a.download = `${String(filename || "document").replace(/\.[^.]+$/, "")}.docx`;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

/** The document edited in Word, uploaded again: it is used from now on. */
export const replaceDocsSetupWord = (id, fileId, file) => {
  const fd = new FormData();
  fd.append("file", file);
  return api.post(`${BASE}/sessions/${id}/mapping/${fileId}/document`, fd, { timeoutMs: 180000 });
};

/** The API address of a fresh short-lived link to an uploaded file. */
async function sourceUrl(id, fileId, where) {
  const link = await getDocsSetupFileLink(id, fileId, where);
  return { link, url: (link?.url?.startsWith("http") ? link.url : `${API_BASE_URL}${link?.url || ""}`).split(/[?#]/)[0] };
}

/** The uploaded file itself, byte for byte (BUG-31). */
async function originalFile(id, fileId, where) {
  const { url } = await sourceUrl(id, fileId, where);           // links live for minutes: a new one for every download
  const res = await fetch(url);
  if (!res.ok) throw new Error("The source file could not be opened.");
  return res.blob();
}

/**
 * An uploaded file in the in-app viewer, at the cited paragraph, which is highlighted (BUG-30). A Word file is shown as a
 * PDF made for viewing; Download always saves the file as it was uploaded.
 */
export async function openDocsSetupSource(id, fileId, { page, chunk, filename } = {}) {
  const where = { page, chunk };
  const { link, url } = await sourceUrl(id, fileId, where);
  const name = filename || link?.filename || "Source document";
  const download = () => originalFile(id, fileId, where);
  const res = await fetch(`${url}/preview${chunk ? `?chunk=${encodeURIComponent(chunk)}` : ""}`).catch(() => null);
  if (res?.ok) {
    openFile(await res.blob(), name, "preview", { page: Number(res.headers.get("X-Preview-Page")) || page, download });
    return;
  }
  openFile(await download(), name, "preview", { page, download });
}

// ── Word template import ────────────────────────────────────────────────────────────────────────────────────────────
export const checkDocxTemplate = (file) => {
  const fd = new FormData();
  fd.append("file", file);
  return api.post(`${BASE}/docx-import/check`, fd, { timeoutMs: 120000 });
};
export const importDocxTemplate = (file, { title, target = "new", mapping = {} } = {}) => {
  const fd = new FormData();
  fd.append("file", file);
  fd.append("title", title || "");
  fd.append("target", target);
  fd.append("mapping", JSON.stringify(mapping));
  return api.post(`${BASE}/docx-import`, fd, { timeoutMs: 120000 });
};

// ── the organisation's package ──────────────────────────────────────────────────────────────────────────────────────
export const getPackageDocuments = () => api.get("/hr/onboarding/package/documents");
export const savePackageDocuments = (documents) => api.put("/hr/onboarding/package/documents", { documents });
export const addPackageDocument = (payload) => api.post("/hr/onboarding/package/documents", payload);
export const removePackageDocument = (category) => api.delete(`/hr/onboarding/package/documents/${encodeURIComponent(category)}`);
export const customisePackageDocument = (category) => api.post(`/hr/onboarding/package/documents/${encodeURIComponent(category)}/customise`);
export const createOrgTemplate = (payload) => api.post("/hr/onboarding/package/org-templates", payload);
export const decidePendingClause = (key, approve, counselReference) =>
  api.post(`/hr/onboarding/package/clauses/${encodeURIComponent(key)}/pending`, { approve, counsel_reference: counselReference });

// ── portal forms and upload categories ──────────────────────────────────────────────────────────────────────────────
export const getPortalFormSettings = (cid) => api.get(`/hr/onboarding/forms/${cid}/settings`);
export const savePortalFormSettings = (cid, payload) => api.put(`/hr/onboarding/forms/${cid}/settings`, payload);
export const getRequestCategories = () => api.get("/hr/onboarding/request-categories");
export const addRequestCategory = (payload) => api.post("/hr/onboarding/request-categories", payload);
export const updateRequestCategory = (id, payload) => api.put(`/hr/onboarding/request-categories/${id}`, payload);
export const deleteRequestCategory = (id) => api.delete(`/hr/onboarding/request-categories/${id}`);
export const reorderRequestCategories = (ids) => api.put("/hr/onboarding/request-categories/order", { ids });

