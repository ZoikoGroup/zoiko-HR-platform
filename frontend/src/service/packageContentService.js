// Onboarding Settings › Preview documents › Edit: one document's wording for the whole organisation. Everyone in HR can read
// it; only an organisation admin saves it (the server checks).
import { api, API_BASE_URL, getAccessToken } from "./api";

const contentPath = (category) => `/hr/onboarding/package/documents/${encodeURIComponent(category)}/content`;
export const getPackageDocumentContent = (category) => api.get(contentPath(category), { timeoutMs: 60000 });
/** `version` is the one that was opened: the server refuses the save when someone else saved a newer one meanwhile. */
export const savePackageDocumentContent = (category, content, version) => api.put(contentPath(category), { content, version }, { timeoutMs: 120000 });
export const resetPackageDocumentContent = (category, version) => api.delete(`${contentPath(category)}?version=${version}`);

/** The unsaved wording drawn for a sample new hire: { blob }. */
export async function previewPackageDocumentContent(category, content) {
  const res = await fetch(`${API_BASE_URL}${contentPath(category)}/preview.pdf`, {
    method: "POST", headers: { Authorization: `Bearer ${getAccessToken()}`, "Content-Type": "application/json" }, body: JSON.stringify({ content }),
  });
  if (!res.ok) {
    let message = "";
    try { const body = await res.json(); message = body?.detail?.message || body?.detail || body?.message; } catch { /* not JSON */ }
    throw new Error(typeof message === "string" && message ? message : "The preview could not be made.");
  }
  return { blob: await res.blob() };
}
