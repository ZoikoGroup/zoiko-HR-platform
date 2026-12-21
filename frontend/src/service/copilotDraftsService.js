// D9 Copilot drafting API (backend app/modules/assistant/drafting/router.py). HR only; off unless the organization turned it
// on. Every change sends If-Match with the draft's etag (from its last read); errors carry .status and .code.
import { api } from "./api";

const base = "/assistant/drafts";

export const getDraftingCapabilities = () => api.get(`${base}/capabilities`);
export const listDrafts = (state) => api.get(base, state ? { params: { state } } : undefined);
export const getDraft = (id) => api.get(`${base}/${id}`);
export const getDraftRevisions = (id) => api.get(`${base}/${id}/revisions`);

export const createDraft = (body, idempotencyKey) =>
  api.post(base, body, { headers: { "Idempotency-Key": idempotencyKey } });

const ifMatch = (etag) => ({ headers: { "If-Match": etag } });
export const editDraft = (draft, slots) => api.patch(`${base}/${draft.id}`, { slots }, ifMatch(draft.etag));
export const submitDraft = (draft) => api.post(`${base}/${draft.id}/submit`, {}, ifMatch(draft.etag));
export const decideDraft = (draft, decision, extra = {}) =>
  api.post(`${base}/${draft.id}/decisions`, {
    decision, revision_id: draft.revision.id, content_hash: draft.revision.content_hash, ...extra,
  }, ifMatch(draft.etag));
export const cancelDraft = (draft, reason) => api.post(`${base}/${draft.id}/cancel`, reason ? { reason } : {}, ifMatch(draft.etag));
// the optional Legal review step: which types need it and who the Legal reviewers are (organization admins change it)
export const getReviewSettings = () => api.get(`${base}/review-settings`);
export const saveReviewSettings = (types, reviewerIds) =>
  api.put(`${base}/review-settings`, { types, reviewer_ids: reviewerIds });
export const handoffDraft = (draft) => api.post(`${base}/${draft.id}/handoff`, {}, ifMatch(draft.etag));

// One-step onboarding document setup (backend app/modules/hr/onboarding_letter_setup.py): an organization admin releases the
// unchanged starter welcome letter and onboarding checklist for a country, so approved drafts of those types can be handed off.
export const ONBOARDING_SETUP_TYPES = ["welcome_letter", "onboarding_checklist"];
export const ONBOARDING_SETUP_REASONS = ["NO_ACTIVE_VARIANT", "NO_ACTIVE_PACK"];
export const getOnboardingSetup = (country) =>
  api.get("/hr/onboarding/document-setup", country ? { params: { country } } : undefined);
export const runOnboardingSetup = (body) => api.post("/hr/onboarding/document-setup", body);

// What each refusal means for the person, in plain words (no policy internals).
const MESSAGES = {
  POLICY_DENIED: "Drafting is not available to you right now.",
  CATEGORY_B_DISABLED: "This kind of document (offers, contracts, pay or statutory letters) cannot be drafted by the Copilot yet. Use the document templates.",
  CATEGORY_C_DENIED: "The Copilot does not prepare this kind of document (for example warnings, dismissals, PIPs, grievance findings or legal opinions). Please handle it with the right specialist.",
  TYPE_NOT_REGISTERED: "This document type is not available for drafting.",
  JURISDICTION_UNRESOLVED: "The employee's employing entity or work country is missing or does not match. Fix the employee record, then try again.",
  MISSING_FACTS: "Some required details are missing from the employee record.",
  SUBJECT_RESTRICTED: "This employee has restricted processing of their data, so the Copilot cannot draft about them.",
  SUBJECT_NOT_JOINING: "A joining / welcome letter or onboarding checklist is only for someone who is joining.",
  NOT_FOUND: "That draft or employee was not found.",
  LIMIT_EXCEEDED: "A draft is already being prepared. Wait for it to finish, then try again.",
  DRAFT_EXISTS: "There is already an open draft of this document for this person. Open it from the list instead of starting a new one; to start again, cancel that draft first.",
  IDEMPOTENCY_CONFLICT: "This request was already sent with different details. Start a new draft.",
  PRECONDITION_REQUIRED: "Please reload the draft and try again.",
  STALE_VERSION: "Someone changed this draft in the meantime. It has been reloaded; check it and try again.",
  STALE_REVISION: "The draft changed since you opened it. It has been reloaded; review the latest version.",
  SOURCE_CHANGED: "The employee record changed since this was approved. The draft was updated with the current details and needs a fresh review.",
  SEPARATION_OF_DUTIES: "Someone other than the requester (and the last editor) has to review this draft.",
  LEGAL_REVIEW_REQUIRED: "This kind of draft also needs a Legal reviewer's approval. A named Legal reviewer has to approve it next.",
  ALREADY_APPROVED: "You have already approved this revision. A second, different person has to approve it.",
  INVALID_STATE: "This action is not possible in the draft's current state.",
  LOCKED_FIELD: "Facts from the employee record cannot be edited here. Change the record instead.",
  RESTRICTED_TERM: "The text contains something a Category A draft may not contain (pay, amounts, dates not given in the request, or restricted content).",
  UNSAFE_MARKUP: "The text contains markup or links, which drafts cannot contain.",
  VALIDATION_FAILED: "Some details are missing or invalid.",
  APPROVAL_INVALID: "The approval no longer matches the current draft. It needs a fresh review.",
  INTEGRITY_FAILED: "The stored draft failed its integrity check. Do not use it; start a new draft.",
  HANDOFF_NOT_INTEGRATED: "Handoff to the document workflow is not available.",
  NO_TEMPLATE_FOR_TYPE: "There is no document template for this type, so it cannot be handed off. Copy the reviewed text if you need it.",
  HANDOFF_REFUSED: "The document workflow refused the request. Check the template setup in Generated documents.",
  DEPENDENCY_UNAVAILABLE: "A service is temporarily unavailable. Try again shortly.",
};

// Why the document workflow cannot take an approved draft yet (draft.handoff_disabled_reason): the draft's own codes above,
// or the document engine's preflight reason. Unknown engine codes still say where to look, never "Something went wrong".
const HANDOFF_REASONS = {
  NO_ACTIVE_VARIANT: `The document template for this letter is not released for this employee's country yet. An organization admin can release it with "Set up onboarding documents" below.`,
  NO_ACTIVE_PACK: "Documents are not set up for this employee's work country yet.",
  NO_EMPLOYER_ENTITY: "No employing legal entity is set up for this employee.",
  EMPLOYER_ENTITY_INCOMPLETE: "The employing legal entity is missing details the template needs.",
  NO_AUTHORISED_SIGNATORY: "No authorised signatory is set up for the employing entity.",
  WORK_COUNTRY_UNKNOWN: "The employee's work country is not set.",
  CROSS_BORDER_UNRESOLVED: "The employer and the work country are in different countries, which this template does not cover.",
  VARIANT_EXPIRED: "The released template for this country has expired. Release a current version.",
  TENANT_VARIANTS_DISABLED: "Organization-released templates are switched off in the document settings.",
  NOT_ENTITLED: "Your plan does not include document generation.",
  ROLE_NOT_ALLOWED: "Your role cannot create this document.",
  NOT_IMPLEMENTED: "This document template is not available yet.",
  HANDOFF_UNAVAILABLE: "The document workflow could not be checked. Try again shortly.",
};

export function handoffReasonText(code) {
  return MESSAGES[code] || HANDOFF_REASONS[code]
    || `The document workflow cannot create this document yet (${code}). Check the template setup for this employee's country.`;
}

// Why generation failed (draft.failure_code)
const FAILURES = {
  NO_APPROVED_SOURCES: "No published policy covers this, so nothing could be cited.",
  MODEL_REFUSED: "The request was outside what this document type allows.",
  SCHEMA_INVALID: "The AI's answer could not be used. Try again or rephrase the request.",
  UNKNOWN_SLOT: "The AI's answer could not be used. Try again.",
  UNKNOWN_SOURCE: "The AI cited something that was not an approved source, so the answer was discarded.",
  UNSUPPORTED_CLAIM: "The AI wrote something without citing an approved source, so the answer was discarded.",
  RESTRICTED_TERM: "The AI's answer contained something a Category A draft may not contain, so it was discarded.",
  UNSAFE_MARKUP: "The AI's answer contained markup, so it was discarded.",
  MISSING_FACTS: "The AI said information was missing.",
  DEPENDENCY_UNAVAILABLE: "The AI service was unavailable. Try again shortly.",
  POLICY_REVOKED: "Drafting was switched off while the draft was being prepared.",
};

// The record fields a refusal names (problem details `fields`), in the words HR sees on the employee record.
const FACT_LABELS = {
  full_name: "name", employee_code: "employee ID", job_title: "job title", department: "department",
  date_of_joining: "date of joining", employment_status: "employment status", work_location: "work location",
  organization_name: "employer legal name",
  date_of_leaving: "last working day (from an approved or completed offboarding case)",
};

// Which part of the employer / work-country record is wrong (backend draft_facts.JURISDICTION_PROBLEMS), and where to fix it.
const RECORD = "User Management → open the employee (View for organization admins, Edit for HR) → Work location & employer → Edit";
const ENTITIES = "Organization Admin → Legal Entities (an organization admin does this)";
const JURISDICTION_TEXT = {
  no_employing_entity: `No employing legal entity is set for this employee, and your organization has no active default one. Add one in ${ENTITIES}, or choose it in ${RECORD}.`,
  entity_country: `The employee's employing legal entity has no country. Add it in ${ENTITIES}.`,
  entity_legal_name: `The employee's employing legal entity has no legal name. Add it in ${ENTITIES}.`,
  work_country: `The employee's work country is not set. Set it in ${RECORD}.`,
  cross_border: `The employee's employing legal entity is in a different country from their work country. The Copilot cannot draft for cross-border employees yet. If one of them is wrong, correct it in ${RECORD}.`,
};

const NOT_JOINING_TEXT = {
  leaving: "This employee has an exit case, so an experience / service letter is probably what you need.",
  joined_earlier: "This employee joined more than 30 days ago. For someone already working here, an employment verification letter may be what you need.",
};

export function draftErrorText(e) {
  const fields = Array.isArray(e?.fields) ? e.fields : [];
  if (e?.code === "SUBJECT_NOT_JOINING") {
    return `${MESSAGES.SUBJECT_NOT_JOINING} ${NOT_JOINING_TEXT[fields[0]] || ""}`.trim();
  }
  if (e?.code === "JURISDICTION_UNRESOLVED" && fields.some((f) => JURISDICTION_TEXT[f])) {
    return `${fields.filter((f) => JURISDICTION_TEXT[f]).map((f) => JURISDICTION_TEXT[f]).join(" ")} Then try again.`;
  }
  const base = MESSAGES[e?.code] || e?.message || "Something went wrong.";
  if (e?.code !== "MISSING_FACTS"|| !Array.isArray(e?.fields) || !e.fields.length) return base;
  return `${base} Missing: ${e.fields.map((f) => FACT_LABELS[f] || f.replace(/_/g, " ")).join(", ")}.`;
}

export function failureText(code) {
  return FAILURES[code] || "The draft could not be prepared.";
}
