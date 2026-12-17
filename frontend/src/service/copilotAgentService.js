// M6 Copilot workflow agent API (backend app/modules/assistant/agent/router.py). HR only; off unless the organization
// turned it on. A plan runs nothing until it is confirmed; steps that e-mail or notify someone are confirmed separately.
// Errors carry .status, .code and .fields (problem details).
import { api } from "./api";

const base = "/assistant/agent";

export const getAgentCapabilities = () => api.get(`${base}/capabilities`);
export const getPlan = (id) => api.get(`${base}/plans/${id}`);
export const confirmPlan = (plan, steps, outwardConfirmed) =>
  api.post(`${base}/plans/${plan.id}/confirm`, { fingerprint: plan.fingerprint, steps, outward_confirmed: outwardConfirmed });
export const runPlan = (plan) => api.post(`${base}/plans/${plan.id}/run`, {});
export const cancelPlan = (plan) => api.post(`${base}/plans/${plan.id}/cancel`, {});

const MESSAGES = {
  AGENT_NOT_RELEASED: "Running workflow steps from the Copilot is not available on this server yet.",
  AGENT_NOT_ENABLED: "Your organization has not allowed the Copilot to run workflow steps.",
  AGENT_SWITCHED_OFF: "Copilot actions are switched off for your organization right now.",
  ROLE_NOT_PERMITTED: "Only HR administrators and organization admins can run these steps.",
  NOT_FOUND: "This plan was not found.",
  PLAN_EXPIRED: "This plan expired. Ask the Copilot again for a fresh plan.",
  RECORD_CHANGED: "The person's record changed since this plan was made. Ask the Copilot again for a fresh plan.",
  STALE_PLAN: "This plan changed since you opened it. It has been reloaded; check it again.",
  INVALID_STATE: "This plan can't do that in its current state.",
  ALREADY_RUNNING: "This plan is already running.",
  OUTWARD_NOT_CONFIRMED: "Tick “Yes, send it” for each step that e-mails or notifies someone, or untick that step.",
  STEP_REQUIRES: "A chosen step needs another step that is not chosen.",
  VALIDATION_FAILED: "Choose at least one step.",
  SUBJECT_NOT_FOUND: "That person was not found in your organization.",
  ONBOARDING_NOT_ACTIVE: "Onboarding for this person is no longer active.",
  EXIT_NOT_APPROVED: "This exit is not approved, or it is already closed. Decide it in Offboarding → Exit Cases.",
  FEATURE_NOT_IN_PLAN: "This is not part of your organization's plan.",
};

export function agentErrorText(e) {
  return MESSAGES[e?.code] || e?.message || "Something went wrong. Try again.";
}

// What a stop code on a plan means (a run stopped before every step ran)
const STOPS = {
  AGENT_SWITCHED_OFF: "Stopped: Copilot actions were switched off while the plan was running.",
  AGENT_NOT_ENABLED: "Stopped: the organization turned the Copilot's workflow steps off.",
  AGENT_NOT_RELEASED: "Stopped: workflow steps are not available on this server.",
  ROLE_NOT_PERMITTED: "Stopped: your role no longer allows these steps.",
  ONBOARDING_NOT_ACTIVE: "Stopped: onboarding for this person is no longer active.",
  EXIT_NOT_APPROVED: "Stopped: the exit is no longer approved or open.",
  SUBJECT_NOT_FOUND: "Stopped: the person was not found any more.",
};
export const stopText = (code) => (code ? STOPS[code] || `Stopped (${code}).` : null);
