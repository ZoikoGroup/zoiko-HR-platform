/**
 * service/offerLetterTemplateService.js
 * -------------------------------------
 * Recruitment › Settings › "Your offer letter": the organisation's own offer letter, made from an uploaded sample.
 */
import { api } from "./api";

const BASE = "/hr/recruitment/offer-letter-template";

export const getOfferLetterTemplate = () => api.get(BASE);
export const uploadOfferLetterSample = (file) => {
  const fd = new FormData();
  fd.append("file", file);
  return api.post(`${BASE}/upload`, fd, { timeoutMs: 120000 });
};
export const saveOfferLetterMappings = (mappings) => api.put(`${BASE}/draft/mappings`, { mappings });
// a Word template is converted to PDF for its preview: allow for it
export const previewOfferLetterTemplate = (which = "draft") => api.get(`${BASE}/preview`, { params: { which }, timeoutMs: 180000 });
export const activateOfferLetterTemplate = () => api.post(`${BASE}/activate`, {});
export const editOfferLetterTemplate = () => api.post(`${BASE}/edit`, {});
export const stopOfferLetterTemplate = () => api.delete(`${BASE}/active`);
export const discardOfferLetterDraft = () => api.delete(`${BASE}/draft`);
// the words of a spot no detail fills, in every letter ({ key: "text:<words>" }), or back to each offer ({ key: "" })
export const saveOfferLetterSpots = (spots) => api.put(`${BASE}/spots`, { spots });

/** Which of the offer form's details the organisation's own offer letter prints (BUG-17): { letter_in_use, printed: [...] }. */
export const getOfferLetterFormFields = () => api.get(`${BASE}/offer-fields`);
