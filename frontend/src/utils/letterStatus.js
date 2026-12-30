/** An offer letter's state in words HR uses, not the document engine's ("RENDERED_DRAFT"). */
const WORDS = {
  REQUESTED: "Requested", PREFLIGHT: "Being checked", RENDERED_DRAFT: "Draft", HUMAN_REVIEW: "Waiting for approval", PENDING_APPROVAL: "Waiting for approval",
  HUMAN_APPROVED: "Approved", ISSUED: "Sent", EXECUTED: "Signed", WITHDRAWN: "Withdrawn", SUPERSEDED: "Replaced by a newer version",
  REVOKED: "Withdrawn", EXPIRED: "Expired", DECLINED: "Declined", REJECTED: "Rejected", CANCELLED: "Cancelled",
};

export function letterStatusText(status) {
  if (!status) return "";
  const words = String(status).replace(/_/g, " ").toLowerCase();
  return WORDS[String(status).toUpperCase()] || words.charAt(0).toUpperCase() + words.slice(1);
}
