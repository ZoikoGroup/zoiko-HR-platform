// Which onboarding documents count as "sent to a new hire": one rule for the Documents page and the Settings cards, so both
// always show the same number (HR Admin BUG-32).

// The 10 offer-package documents are generated and issued from the Offer package panel, never requested as uploads.
export const PACKAGE_CATEGORIES = [
  { value: "offer_letter", label: "Offer Letter" },
  { value: "job_description", label: "Job Description" },
  { value: "daily_kpi", label: "Daily Key Performance Indicators" },
  { value: "nda", label: "Non-Disclosure Agreement" },
  { value: "employment_contract", label: "Employment Contract" },
  { value: "exclusivity_affidavit", label: "Affidavit of Employment Exclusivity" },
  { value: "self_disclosure", label: "Voluntary Self-Disclosure Form" },
  { value: "job_application", label: "Job Application Form" },
  { value: "daily_work_report", label: "Daily Work Report (DWR)" },
  { value: "velocity_report", label: "Project Velocity Report" },
];

/**
 * "Files sent": a document HR sent to a new hire — a package document that has been issued (any state but "not sent"),
 * or a file shared with them as "Sent – no action needed". Upload requests and HR's own uploads are not counted.
 */
export function isSentToHire(doc) {
  if (!doc?.onboarding_new_hire_id) return false;
  if (doc.status === "available") return true;
  const isPackage = doc.kind ? doc.kind === "package" : PACKAGE_CATEGORIES.some((c) => c.value === doc.category);
  if (!isPackage) return false;
  return doc.board_state ? doc.board_state !== "not_sent" : Boolean(doc.package_mode || doc.document_id);
}
