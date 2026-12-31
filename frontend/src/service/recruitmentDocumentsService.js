import { api } from "./api";
import * as hrApi from "./hrService";

const BASE = "/hr/recruitment";
// Making an offer letter can take a while: an organisation's own Word template is converted to PDF (several seconds), and
// opening an offer replaces a letter made before the current wording. These calls get the same allowance as sending.
const LETTER_TIMEOUT_MS = 180000;

export const getOfferDocument = (id) => api.get(`${BASE}/offers/${id}/document`, { timeoutMs: LETTER_TIMEOUT_MS });
export const getOfferLetterPreflight = (id) => api.get(`${BASE}/offers/${id}/letter/preflight`);
// every prerequisite of the offer letter checked on its own (plan, entity, signatory, pack, template, clauses, approval), with fix links
export const getOfferLetterReadiness = (id) => api.get(`${BASE}/offers/${id}/letter/readiness`);
export const getOfferLetterDraftPreview = (id) => api.get(`${BASE}/offers/${id}/letter/draft-preview`, { timeoutMs: LETTER_TIMEOUT_MS });
// what HR types for the spots of the organisation's own letter that no detail fills ("[Percentage]"); every_offer: the same words in every letter
export const saveOfferLetterValues = (id, values, everyOffer = []) => api.put(`${BASE}/offers/${id}/letter-values`, { values, every_offer: everyOffer }, { timeoutMs: LETTER_TIMEOUT_MS });
// Offer letters are set up only in Recruitment Settings → "Your offer letter" (the per-country setup panel was removed).
export const approveOfferDocument = (id, comment = null) => api.post(`${BASE}/offers/${id}/approve`, { comment }, { timeoutMs: LETTER_TIMEOUT_MS });
export const generateOfferLetter = (id) => api.post(`${BASE}/offers/${id}/letter`, {}, { timeoutMs: LETTER_TIMEOUT_MS });
export const sendOfferLetter = (id) => api.post(`${BASE}/offers/${id}/letter/send`, {}, { timeoutMs: 180000 });
export const resendOfferLetter = (id) => api.post(`${BASE}/offers/${id}/letter/resend`, {}, { timeoutMs: 180000 });
export const issueOfferLetter = (id) => api.post(`${BASE}/offers/${id}/letter/issue`, {}, { timeoutMs: 180000 });
export const amendOffer = (id, changes) => api.post(`${BASE}/offers/${id}/amend`, { changes });
export const requestOfferWithdrawal = (id, body) => api.post(`${BASE}/offers/${id}/withdrawal`, body);
export const clearOfferCondition = (id, index) => api.post(`${BASE}/offers/${id}/conditions/${index}/clear`, {});

export const getCandidateDocumentsStatus = (id) => api.get(`${BASE}/candidates/${id}/documents-status`);
export const sendCandidatePrivacyNotice = (id) => api.post(`${BASE}/candidates/${id}/privacy-notice`, {});
export const bulkRejectCandidates = (candidateIds, notes = {}, preview = true) =>
  api.post(`${BASE}/candidates/bulk-reject`, { candidate_ids: candidateIds, notes, preview });

export const submitInterviewScorecard = (id, body) => api.post(`${BASE}/interviews/${id}/scorecard`, body);
export const getRequisitionScorecards = (id) => api.get(`${BASE}/requisitions/${id}/scorecards`);
export const getRequisitionAuthorization = (id) => api.get(`${BASE}/requisitions/${id}/authorization`);

export const getRecruitmentPrivacySettings = () => api.get(`${BASE}/privacy-settings`);
export const updateRecruitmentPrivacySettings = (body) => api.put(`${BASE}/privacy-settings`, body);

// one offer's own letter (Offer documents window): edited on the page or in Word, and signed. The company's letter stays as it is.
const letterEdit = (id) => `${BASE}/offers/${id}/letter-edit`;
const letterSignature = (id) => `${BASE}/offers/${id}/letter-signature`;
const long = { timeoutMs: LETTER_TIMEOUT_MS };
export const getOfferLetterEdit = (id) => api.get(letterEdit(id), long);
export const saveOfferLetterEdit = (id, blocks, version) => api.put(letterEdit(id), { blocks, version }, long);
export const resetOfferLetterEdit = (id) => api.delete(letterEdit(id), long);
export const downloadOfferLetterEditWord = (id) => hrApi.fetchAuthenticatedFile(`${letterEdit(id)}/word`, "offer-letter.docx");
export const uploadOfferLetterEditWord = (id, file) => {
  const fd = new FormData();
  fd.append("file", file);
  return api.post(`${letterEdit(id)}/word`, fd, long);
};
export const getOfferLetterSigner = (id) => api.get(letterSignature(id));
export const saveOfferLetterSigner = (id, { file, name, title, everyLetter }) => {
  const fd = new FormData();
  if (file) fd.append("file", file, "signature.png");
  fd.append("signatory_name", name || "");
  fd.append("signatory_title", title || "");
  fd.append("every_letter", everyLetter ? "true" : "false");
  return api.post(letterSignature(id), fd, long);
};
export const resetOfferLetterSigner = (id) => api.delete(letterSignature(id), long);
export const getOfferLetterSignatureImage = (id) => hrApi.fetchAuthenticatedFile(`${letterSignature(id)}/image`, "signature.png");
