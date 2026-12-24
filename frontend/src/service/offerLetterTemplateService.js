/**
 * service/offerLetterTemplateService.js
 * -------------------------------------
 * Recruitment › Settings › "Your offer letter": the organisation's own offer letter, made from an uploaded sample.
 */
import { API_BASE_URL, api, getAccessToken } from "./api";

const BASE = "/hr/recruitment/offer-letter-template";

export const getOfferLetterTemplate = () => api.get(BASE);
export const uploadOfferLetterSample = (file) => {
  const fd = new FormData();
  fd.append("file", file);
  return api.post(`${BASE}/upload`, fd, { timeoutMs: 180000 });
};
export const saveOfferLetterMappings = (mappings) => api.put(`${BASE}/draft/mappings`, { mappings });
// a Word template is converted to PDF for its preview: allow for it
export const previewOfferLetterTemplate = (which = "draft") => api.get(`${BASE}/preview`, { params: { which }, timeoutMs: 180000 });
// the letter as a Word document: its wording for the page editor, saving it back, and the Word file itself both ways
export const getOfferLetterDocument = () => api.get(`${BASE}/draft/document`, { timeoutMs: 120000 });
export const saveOfferLetterDocument = (blocks, version) => api.put(`${BASE}/draft/document`, { blocks, version }, { timeoutMs: 180000 });
export const replaceOfferLetterWord = (file) => {
  const fd = new FormData();
  fd.append("file", file);
  return api.post(`${BASE}/draft/document`, fd, { timeoutMs: 180000 });
};
export const restoreOfferLetterUpload = () => api.post(`${BASE}/draft/restore`, {}, { timeoutMs: 180000 });
export async function downloadOfferLetterWord(filename) {
  const res = await fetch(`${API_BASE_URL}${BASE}/draft/document.docx`, { headers: { Authorization: `Bearer ${getAccessToken()}` } });
  if (!res.ok) throw new Error("The Word file could not be made. Try again.");
  const url = URL.createObjectURL(await res.blob());
  const a = document.createElement("a");
  a.href = url;
  a.download = `${String(filename || "Offer letter").replace(/\.[^.]+$/, "")}.docx`;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}
export const activateOfferLetterTemplate = () => api.post(`${BASE}/activate`, {});
export const editOfferLetterTemplate = () => api.post(`${BASE}/edit`, {});
export const stopOfferLetterTemplate = () => api.delete(`${BASE}/active`);
export const discardOfferLetterDraft = () => api.delete(`${BASE}/draft`);
// the words of a spot no detail fills, in every letter ({ key: "text:<words>" }), or back to each offer ({ key: "" })
export const saveOfferLetterSpots = (spots) => api.put(`${BASE}/spots`, { spots });

/** Which of the offer form's details the organisation's own offer letter prints (BUG-17): { letter_in_use, printed: [...] }. */
export const getOfferLetterFormFields = () => api.get(`${BASE}/offer-fields`);
