
import { joinValidationErrors } from "../utils/validationMessage.js";
import { withSessionNames } from "../utils/sessionUser.js";
import { queryClient } from "../lib/queryClient.js";
import { clearCachedLoads } from "../hooks/useCachedLoad";

const API_BASE_URL = import.meta.env?.VITE_API_BASE_URL || "http://localhost:8000";
const TOKEN_KEY = "zoiko_access_token";
const REFRESH_KEY = "zoiko_refresh_token";
const USER_KEY = "zoiko_user";
const AUTH_INVALID_EVENT = "zoiko-auth-session-invalid";
// A stalled request must never wedge a loading spinner forever.
const REQUEST_TIMEOUT_MS = 20000;

let refreshPromise = null;
let sessionInvalidNotified = false;

export function getAccessToken() {
  return localStorage.getItem(TOKEN_KEY);
}

export function getRefreshToken() {
  return localStorage.getItem(REFRESH_KEY);
}

export function getStoredUser() {
  const raw = localStorage.getItem(USER_KEY);
  if (!raw) return null;
  try {
    return withSessionNames(JSON.parse(raw));
  } catch {
    // a truncated/old session must not break every screen that reads the signed-in person
    localStorage.removeItem(USER_KEY);
    return null;
  }
}

// The signed-in person as the API sends it is camelCase (`organizationId`); older stored copies may be snake_case.
export function organizationIdOf(user) {
  return user?.organizationId ?? user?.organization_id ?? null;
}

export function setSession({ accessToken, refreshToken, user } = {}) {
  sharedGets.clear();
  // A different person signing in must not see the previous person's cached data. A token refresh for the same
  // person keeps the cache.
  if (user) {
    let previous = null;
    try { previous = getStoredUser()?.id ?? null; } catch { previous = null; }
    if (previous === null || previous !== user.id) { queryClient.clear(); clearCachedLoads(); }
  }
  if (accessToken) localStorage.setItem(TOKEN_KEY, accessToken);
  if (refreshToken) localStorage.setItem(REFRESH_KEY, refreshToken);
  if (user) localStorage.setItem(USER_KEY, JSON.stringify(user));
  if (accessToken || refreshToken || user) sessionInvalidNotified = false;
}

export function clearSession() {
  sharedGets.clear();
  queryClient.clear(); clearCachedLoads();               // signing out (or an invalid session) leaves no cached data behind
  localStorage.removeItem(TOKEN_KEY);
  localStorage.removeItem(REFRESH_KEY);
  localStorage.removeItem(USER_KEY);
}

function notifySessionInvalid(reason) {
  queryClient.clear(); clearCachedLoads();
  if (sessionInvalidNotified) return;
  sessionInvalidNotified = true;
  if (typeof window !== "undefined") {
    window.dispatchEvent(new CustomEvent(AUTH_INVALID_EVENT, { detail: { reason } }));
  }
}

// The organization's access stopped for a billing reason (evaluation over, subscription ended) and this admin may only
// use Billing & Plan to restore it. Any other page's request answers 402 BILLING_REQUIRED: go to Billing & Plan once,
// and keep the reason so the page can say why.
export const BILLING_REQUIRED_CODE = "BILLING_REQUIRED";
export const BILLING_REQUIRED_KEY = "zoiko_billing_required";
export const BILLING_PAGE_PATH = "/organization-admin/billing-and-plan";

function sendToBilling(reason) {
  try {
    if (reason) sessionStorage.setItem(BILLING_REQUIRED_KEY, reason);
    if (typeof window !== "undefined" && window.location && window.location.pathname !== BILLING_PAGE_PATH) {
      window.location.assign(BILLING_PAGE_PATH);
    }
  } catch {
    /* no window (tests) */
  }
}

function createApiError(message, status, extra = {}) {
  const error = new Error(message || `Request failed with status ${status}`);
  error.status = status;
  Object.assign(error, extra);
  return error;
}

/**
 * Low level request helper. Talks to the FastAPI backend at VITE_API_BASE_URL.
 * Automatically attaches the bearer token (if present) and JSON headers,
 * and attempts a single silent refresh on a 401 response.
 */
export async function apiRequest(path, { method = "GET", body, headers = {}, auth = true, retry = true, params, signal, credentials,
  timeoutMs = REQUEST_TIMEOUT_MS } = {}) {
  let url = path.startsWith("http") ? path : `${API_BASE_URL}${path}`;
  if (params) {
    const query = Object.entries(params)
      .filter(([, v]) => v !== undefined && v !== null && v !== "")
      .map(([k, v]) => `${encodeURIComponent(k)}=${encodeURIComponent(v)}`)
      .join("&");
    if (query) url += `${url.includes("?") ? "&" : "?"}${query}`;
  }

  // a header explicitly set to undefined / null means "do not send it": fetch would otherwise send the text "undefined"
  // (that broke every multipart upload, which needs the browser to add its own Content-Type with the boundary)
  const finalHeaders = Object.fromEntries(Object.entries(headers).filter(([, v]) => v !== undefined && v !== null));
  if (body !== undefined && !(body instanceof FormData)) {
    finalHeaders["Content-Type"] = "application/json";
  }
  if (auth) {
    const token = getAccessToken();
    if (token) finalHeaders["Authorization"] = `Bearer ${token}`;
  }

  // A caller-supplied signal cancels a superseded request (newer search,
  // filter or page); the timeout keeps a stalled call from hanging forever.
  const timeoutSignal = AbortSignal.timeout(timeoutMs);
  const finalSignal =
    signal && typeof AbortSignal.any === "function" ? AbortSignal.any([signal, timeoutSignal]) : timeoutSignal;

  const res = await fetch(url, {
    method,
    headers: finalHeaders,
    body: body === undefined ? undefined : body instanceof FormData ? body : JSON.stringify(body),
    signal: finalSignal,
    // "include" only where a route needs its own cookie: the support-grant capability, and /auth/* where the server may keep
    // the refresh token in an HttpOnly cookie (HR_REFRESH_COOKIE; path /auth). Everything else stays bearer-only.
    ...(credentials ? { credentials } : isAuthPath(path) ? { credentials: "include" } : {}),
  }).catch((e) => {
    if (e?.name === "TimeoutError") throw createApiError("The server took too long to respond. Please try again.", 0);
    // Employee BUG-7: a request the browser could not complete surfaced as the bare "Failed to fetch". Say what happened
    // instead; a caller's own cancel (AbortError) passes through unchanged.
    if (e?.name === "TypeError" || /Failed to fetch|NetworkError|Load failed/i.test(e?.message || "")) {
      throw createApiError(
        method === "GET"
          ? "We couldn't reach Zoiko HR. Check your connection and try again."
          : "We couldn't reach Zoiko HR, so nothing was saved. Check your connection and try again.",
        0, { network: true });
    }
    throw e;
  });

  if (res.status === 401 && auth && retry) {
    const refreshResult = await tryRefreshToken();
    if (refreshResult.ok) {
      return apiRequest(path, { method, body, headers, auth, retry: false, params, signal, credentials, timeoutMs });
    }
    if (refreshResult.invalidSession) {
      clearSession();
      notifySessionInvalid(refreshResult.reason);
      throw createApiError("Your session has expired. Please sign in again.", 401, {
        authInvalid: true,
        refreshStatus: refreshResult.status,
      });
    }
  }

  if (!res.ok) {
    let detail;
    let extra = {};
    try {
      const data = await res.json();
      detail = data?.detail || data?.message || data?.error;
      if (Array.isArray(detail)) {
        // Handle FastAPI 422 validation errors nicely; the raw list stays on the error so a form can show each one
        // next to its own field.
        extra = { validation: detail };
        detail = joinValidationErrors(detail);
      } else if (typeof detail === "object" && detail !== null) {
        // A feature the plan does not include comes back as an object with a ready-to-show message.
        if (detail.entitlement_state) extra = { entitlement: detail };
        // Keep the structured body too (document engine: preflight reasons, missing fields, validation problems, codes).
        extra = { ...extra, detail, ...(typeof detail.code === "string" ? { code: detail.code } : {}) };
        detail = detail.message || (Array.isArray(detail.problems) ? detail.problems.join("; ") : JSON.stringify(detail));
      }
      if (typeof data?.error === "string") extra = { ...extra, code: data.error };
      // RFC 9457 problem details (Copilot drafting): {type, title, status, code, fields}
      if (!detail && typeof data?.title === "string") detail = data.title;
      if (typeof data?.code === "string" && !extra.code) extra = { ...extra, code: data.code };
      if (Array.isArray(data?.fields) && !extra.fields) extra = { ...extra, fields: data.fields };
      if (Number.isInteger(data?.draft_id)) extra = { ...extra, draft_id: data.draft_id };   // DRAFT_EXISTS: the open draft
      // Documents module details: the failed upload checks, who holds a review lock, which field is wrong.
      for (const key of ["checks", "locked_by_name", "locked_until", "field", "problems", "names", "employees", "files"]) {
        if (data?.[key] !== undefined) extra = { ...extra, [key]: data[key] };
      }
      if (data?.feature_key && data?.upgrade_url) {
        extra = { entitlement: { entitlement_state: data.state, feature_key: data.feature_key, required_plan: data.required_plan, upgrade_url: data.upgrade_url } };
      }
    } catch {
      detail = res.statusText;
    }
    if (res.status === 402 && extra.code === BILLING_REQUIRED_CODE) sendToBilling(detail);
    throw createApiError(detail, res.status, extra);
  }

  if (method !== "GET") announceMutation(path);

  if (res.status === 204) return null;

  const contentType = res.headers.get("content-type") || "";
  if (contentType.includes("application/json")) return res.json();
  return res.text();
}

// A5: after the person changes something (approves a leave, submits a claim, …) the notification bell re-checks its count
// right away instead of waiting for the next poll. Debounced so a burst of saves causes one check. The notifications API
// itself, the AI assistant and support tickets are left out, so their requests behave exactly as before.
export const MUTATION_EVENT = "zoiko-api-mutation";
const MUTATION_QUIET_PATHS = /^\/(notifications|assistant|super-admin\/support|support)(\/|$|\?)/;
let mutationTimer = null;
function announceMutation(path) {
  if (typeof window === "undefined" || typeof path !== "string") return;
  const relative = path.startsWith("http") ? path.replace(/^https?:\/\/[^/]+/, "") : path;
  if (MUTATION_QUIET_PATHS.test(relative)) return;
  clearTimeout(mutationTimer);
  mutationTimer = setTimeout(() => {
    try { window.dispatchEvent(new window.CustomEvent(MUTATION_EVENT, { detail: { path: relative } })); } catch { /* no window */ }
  }, 800);
}

async function tryRefreshToken() {
  if (refreshPromise) return refreshPromise;
  refreshPromise = refreshAccessToken().finally(() => {
    refreshPromise = null;
  });
  return refreshPromise;
}

/** Silent token refresh for callers outside apiRequest (e.g. XHR uploads). */
export async function refreshSession() {
  const result = await tryRefreshToken();
  return result.ok;
}

function isAuthPath(path) {
  const p = path.startsWith("http") ? path.slice(API_BASE_URL.length) : path;
  return p.startsWith("/auth/");
}

async function refreshAccessToken() {
  // Each refresh token works once: the reply carries the next one (stored below). With the server keeping it in an
  // HttpOnly cookie instead (HR_REFRESH_COOKIE), nothing is stored here and the cookie alone is sent.
  const refreshToken = getRefreshToken();
  if (!refreshToken && !getAccessToken()) {
    return { ok: false, invalidSession: true, reason: "missing_refresh_token" };
  }

  try {
    const res = await fetch(`${API_BASE_URL}/auth/refresh`, {
      method: "POST",
      headers: refreshToken ? { "Content-Type": "application/json" } : {},
      body: refreshToken ? JSON.stringify({ refresh_token: refreshToken }) : undefined,
      credentials: "include",
      signal: AbortSignal.timeout(REQUEST_TIMEOUT_MS),
    }).catch((e) => {
      if (e?.name === "TimeoutError") return { ok: false, invalidSession: false, reason: "refresh_timeout" };
      throw e;
    });

    if (res.status === 401 || res.status === 403) {
      return {
        ok: false,
        invalidSession: true,
        status: res.status,
        reason: refreshToken ? "refresh_rejected" : "missing_refresh_token",
      };
    }

    if (!res.ok) {
      return {
        ok: false,
        invalidSession: false,
        status: res.status,
        reason: "refresh_transient_failure",
      };
    }

    const data = await res.json();
    if (data?.access_token) {
      setSession({
        accessToken: data.access_token,
        refreshToken: data.refresh_token || refreshToken,
        user: data.employee || data.user,
      });
      return { ok: true };
    }
    return { ok: false, invalidSession: false, reason: "refresh_missing_access_token" };
  } catch (error) {
    return { ok: false, invalidSession: false, reason: "refresh_network_error", error };
  }
}

// Reference lists that many pages load at once (every performance/assets/recruitment page asks for the same
// 200 employees). Identical GETs in flight share one request, and the answer is reused for a few seconds.
// Any write, login or logout clears it, so a page never shows data older than the user's own last change.
const SHARED_GET = /^\/(hr\/(employees|departments|designations|attendance\/shifts|regions)|billing\/me\/entitlements)(\?|$)/;
const SHARED_GET_TTL_MS = 10000;
const sharedGets = new Map(); // key -> { promise, expires }
// Any other GET: identical requests in flight at the same moment (several cards of one page asking for the same thing)
// share one network call. Nothing is kept once the answer arrives, so a later call always asks the server again.
const inflightGets = new Map(); // key -> promise

export function clearApiCache() {
  sharedGets.clear();
  inflightGets.clear();
  clearCachedLoads();          // pages showing saved answers (hooks/useCachedLoad.js) ask again after any write
}

const copyOf = (data) => (data && typeof data === "object" ? structuredClone(data) : data);

function sharedKey(path, opts) {
  const query = opts?.params
    ? Object.entries(opts.params).filter(([, v]) => v !== undefined && v !== null && v !== "").sort(([a], [b]) => a.localeCompare(b)).map(([k, v]) => `${k}=${v}`).join("&")
    : "";
  return `${getAccessToken() || ""}|${path}?${query}`;
}

function cachedGet(path, opts) {
  const request = () => apiRequest(path, { ...opts, method: "GET" });
  // a caller-supplied abort signal means "this answer may be thrown away": never share those
  if (opts?.signal) return request();
  const key = sharedKey(path, opts);
  if (!SHARED_GET.test(path)) {
    const pending = inflightGets.get(key);
    if (pending) return pending.then(copyOf);
    const promise = request();
    inflightGets.set(key, promise);
    const done = () => { if (inflightGets.get(key) === promise) inflightGets.delete(key); };
    promise.then(done, done);
    return promise.then(copyOf);
  }
  const hit = sharedGets.get(key);
  if (hit && hit.expires > Date.now()) return hit.promise.then((data) => (data && typeof data === "object" ? structuredClone(data) : data));
  const promise = request();
  sharedGets.set(key, { promise, expires: Date.now() + SHARED_GET_TTL_MS });
  promise.catch(() => sharedGets.delete(key));
  return promise.then((data) => (data && typeof data === "object" ? structuredClone(data) : data));
}

const writing = (fn) => (...args) => {
  clearApiCache();
  return fn(...args).finally(clearApiCache);
};

export const api = {
  get: cachedGet,
  post: writing((path, body, opts) => apiRequest(path, { ...opts, method: "POST", body })),
  put: writing((path, body, opts) => apiRequest(path, { ...opts, method: "PUT", body })),
  patch: writing((path, body, opts) => apiRequest(path, { ...opts, method: "PATCH", body })),
  delete: writing((path, opts) => apiRequest(path, { ...opts, method: "DELETE" })),
};

export { API_BASE_URL, AUTH_INVALID_EVENT };
