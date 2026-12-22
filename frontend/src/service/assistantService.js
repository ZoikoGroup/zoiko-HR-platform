import { api, API_BASE_URL, getAccessToken } from "./api";

// ── Conversations ─────────────────────────────────────────────────────────
export const listConversations = () => api.get("/assistant/conversations");
export const createConversation = (title) => api.post("/assistant/conversations", { title });
export const getConversation = (id) => api.get(`/assistant/conversations/${id}`);
export const renameConversation = (id, title) => api.patch(`/assistant/conversations/${id}`, { title });
export const deleteConversation = (id) => api.delete(`/assistant/conversations/${id}`);
export const listTurns = (conversationId) => api.get(`/assistant/conversations/${conversationId}/turns`);

// ── Turns ─────────────────────────────────────────────────────────────────
// Creating a turn runs routing, the follow-up rewrite and retrieval before it
// returns, so it gets more than the default 20s request budget.
const TURN_TIMEOUT_MS = 60000;

// pageRoute: the app page the person has open (M1-13), so "What does this page do?" works. Only a hint: the server
// uses it only when that screen is in the person's own menu.
export const createTurn = (conversationId, text, subjectEmployeeId, attachmentId, pageRoute, inputMode) =>
  api.post(`/assistant/conversations/${conversationId}/turns`, {
    text, subject_employee_id: subjectEmployeeId || undefined, attachment_id: attachmentId || undefined,
    page_route: pageRoute || undefined, input_mode: inputMode || undefined,
  }, { timeoutMs: TURN_TIMEOUT_MS });
export const getTurn = (turnId) => api.get(`/assistant/turns/${turnId}`);

// ── Manager/delegated scope ──────────────────────────────────────────────────
export const getTeamScope = () => api.get("/assistant/scope/team");

// ── Attachments ──────────────────────────────────────────────────────────────
export const uploadAttachment = (conversationId, file) => {
  const formData = new FormData();
  formData.append("conversation_id", conversationId);
  formData.append("file", file);
  return api.post("/assistant/attachments", formData);
};
export const deleteAttachment = (id) => api.delete(`/assistant/attachments/${id}`);

// ── Data-subject rights (export / delete / restrict my assistant data) ──────
export const listPrivacyRequests = () => api.get("/assistant/privacy-requests");
export const createPrivacyRequest = (requestType) =>
  api.post("/assistant/privacy-requests", { request_type: requestType });
export const liftRestriction = () => api.post("/assistant/privacy-requests/unrestrict", {});

// ── Capabilities / feedback / handoff ───────────────────────────────────────
export const getCapabilities = () => api.get("/assistant/capabilities");
// D10: the person's choice for one voice mode ("input" | "playback"): "accepted" | "declined" | "revoked", against the
// notice version they were shown. Audit evidence only. Returns the voice capabilities.
export const recordVoiceAcknowledgment = (mode, noticeVersion, locale, choice) =>
  api.post("/assistant/voice/acknowledgments", { mode, notice_version: noticeVersion, locale: locale || "", choice });
// D10 speech input: one recording turned into text ({ text, language, seconds }). The server keeps no audio.
// `lease` is the signed voice lease from the capabilities answer (the server refuses a missing or expired one).
export const transcribeSpeech = (blob, language, signal, context = "", lease = "") => {
  const formData = new FormData();
  const ext = (blob.type || "").includes("mp4") ? "mp4" : (blob.type || "").includes("ogg") ? "ogg" : "webm";
  formData.append("audio", blob, `dictation.${ext}`);
  formData.append("language", language || "");
  formData.append("context", (context || "").slice(-300));   // the words already dictated in this message
  formData.append("lease", lease || "");
  return api.post("/assistant/voice/transcriptions", formData, { timeoutMs: 45000, signal });
};
export const submitFeedback = (turnId, rating, reasonCode, comment) =>
  api.post("/assistant/feedback", { turn_id: turnId, rating, reason_code: reasonCode, comment });
export const createHandoff = (conversationId, turnId, reason, issueSummary) =>
  api.post("/assistant/handoffs", {
    conversation_id: conversationId, turn_id: turnId, reason, issue_summary: issueSummary,
  });
export const getMyOpenHandoff = () => api.get("/assistant/handoffs/mine/open");
export const listMyHandoffs = () => api.get("/assistant/handoffs/mine");

// ── Workflows (action engine) ───────────────────────────────────────────────
export const getWorkflow = (id) => api.get(`/assistant/workflows/${id}`);
export const updateWorkflowFields = (id, updates) => api.patch(`/assistant/workflows/${id}`, updates);
export const validateWorkflow = (id) => api.post(`/assistant/workflows/${id}/validate`, {});
export const confirmWorkflow = (id, confirmationToken) =>
  api.post(`/assistant/workflows/${id}/confirm`, { confirmation_token: confirmationToken });
export const executeWorkflow = (id, idempotencyKey) =>
  api.post(`/assistant/workflows/${id}/execute`, {}, { headers: { "Idempotency-Key": idempotencyKey } });
export const cancelWorkflow = (id) => api.post(`/assistant/workflows/${id}/cancel`, {});

// ── Admin tools (knowledge base, tickets, controls) ─────────────────────────
// A Super Admin has no organization of their own, so they pick one and every
// admin call below carries it as ?organization_id=. Organization admins never
// set it: the server scopes them to their own organization.
let adminOrganizationId = null;
export const setAdminOrganization = (id) => { adminOrganizationId = id || null; };
const scoped = (params) => (adminOrganizationId ? { ...(params || {}), organization_id: adminOrganizationId } : params);
const adminGet = (path, params) => api.get(path, { params: scoped(params) });
const adminSend = (method, path, body) => api[method](path, body, { params: scoped() });

export const listKnowledgeSources = (params) => adminGet("/assistant/admin/knowledge/sources", params);
export const createKnowledgeSource = (payload) => adminSend("post", "/assistant/admin/knowledge/sources", payload);
export const publishKnowledgeSource = (id) => adminSend("post", `/assistant/admin/knowledge/sources/${id}/publish`, {});
export const retireKnowledgeSource = (id) => adminSend("post", `/assistant/admin/knowledge/sources/${id}/retire`, {});
export const suspendKnowledgeSource = (id) => adminSend("post", `/assistant/admin/knowledge/sources/${id}/suspend`, {});
export const listKnowledgeVersions = (id) => adminGet(`/assistant/admin/knowledge/sources/${id}/versions`);
export const addKnowledgeSourceVersion = (id, payload) => adminSend("post", `/assistant/admin/knowledge/sources/${id}/versions`, payload);
export const updateKnowledgeSource = (id, payload) => adminSend("patch", `/assistant/admin/knowledge/sources/${id}`, payload);
export const deleteKnowledgeSource = (id) => api.delete(`/assistant/admin/knowledge/sources/${id}`, { params: scoped() });

export const listHandoffTickets = (status) => adminGet("/assistant/admin/handoffs", status ? { status } : undefined);
export const resolveHandoffTicket = (id, resolutionNote) =>
  adminSend("post", `/assistant/admin/handoffs/${id}/resolve`, { resolution_note: resolutionNote || undefined });

export const listControls = () => adminGet("/assistant/admin/controls");
// M1-10: today's AI usage against the organization's daily token budget
export const getCopilotUsage = () => adminGet("/assistant/admin/controls/usage");
export const setControl = (controlType, isEnabled) =>
  adminSend("post", "/assistant/admin/controls", { control_type: controlType, is_enabled: isEnabled });

// Scheduled follow-ups: the workflow agent sends reminders (or escalates delays, chases approvals) once a day by itself.
export const listAgentSchedules = () => adminGet("/assistant/admin/controls/schedules");
export const setAgentSchedule = (goalId, { isEnabled, runHour, weekdaysOnly }) =>
  adminSend("put", `/assistant/admin/controls/schedules/${encodeURIComponent(goalId)}`,
    { is_enabled: isEnabled, run_hour: runHour, weekdays_only: weekdaysOnly });

/**
 * Streams a turn's answer via SSE. `onEvent(eventName, data)` is called for
 * each server-sent event. Returns an abort function.
 *
 * `apiRequest` (service/api.js) always resolves the whole response body, so
 * this uses a raw fetch + ReadableStream reader instead — the first
 * streaming consumer in the frontend.
 */
export function streamTurn(turnId, onEvent) {
  const controller = new AbortController();

  (async () => {
    const token = getAccessToken();
    const res = await fetch(`${API_BASE_URL}/assistant/turns/${turnId}/stream`, {
      headers: token ? { Authorization: `Bearer ${token}` } : {},
      signal: controller.signal,
    });
    if (!res.ok || !res.body) {
      onEvent("error", { message: `Stream failed with status ${res.status}` });
      return;
    }

    const reader = res.body.getReader();
    const decoder = new TextDecoder();
    let buffer = "";

    try {
      while (true) {
        const { done, value } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });

        let boundary;
        while ((boundary = buffer.indexOf("\n\n")) !== -1) {
          const rawEvent = buffer.slice(0, boundary);
          buffer = buffer.slice(boundary + 2);

          let eventName = "message";
          let dataLine = "";
          for (const line of rawEvent.split("\n")) {
            if (line.startsWith("event:")) eventName = line.slice(6).trim();
            else if (line.startsWith("data:")) dataLine += line.slice(5).trim();
          }
          if (dataLine) {
            try {
              onEvent(eventName, JSON.parse(dataLine));
            } catch {
              onEvent(eventName, dataLine);
            }
          }
        }
      }
    } catch (err) {
      if (err.name !== "AbortError") onEvent("error", { message: err.message });
    }
  })();

  return () => controller.abort();
}
