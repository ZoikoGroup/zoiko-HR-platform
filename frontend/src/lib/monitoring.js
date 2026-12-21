// Opt-in error reporting (Sentry). Nothing is loaded unless VITE_SENTRY_DSN is set at build time: the SDK is a
// dynamic import, so builds without a DSN ship no Sentry code in any chunk the app actually requests.
//
//   VITE_SENTRY_DSN                 enables reporting
//   VITE_SENTRY_ENVIRONMENT         defaults to the Vite mode (production / development)
//   VITE_APP_VERSION                release name, when set
//   VITE_SENTRY_TRACES_SAMPLE_RATE  0..1, default 0.05
//
// Every event passes through scrubEvent() first: no Authorization/Cookie headers, no request bodies, no tokens in
// URLs (query strings or the long opaque path segments used by portal / signing links) and no e-mail addresses.

let sentry = null;          // the loaded SDK module, once init has finished
const pending = [];         // errors reported before the SDK finished loading

const EMAIL = /[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}/g;
const BEARER = /\b(Bearer|Basic)\s+[A-Za-z0-9._~+/=-]+/gi;
const JWT = /\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\b/g;
const SECRET_PARAM = /([?&#](?:[^=&#]*(?:token|code|key|secret|password|signature|session|auth)[^=&#]*)=)[^&#]*/gi;
const OPAQUE_SEGMENT = /\/[A-Za-z0-9_-]{24,}(?=\/|$|\?|#)/g;
const SENSITIVE_KEY = /authorization|cookie|token|password|secret|session|otp|mfa|email|phone|ssn|iban|account/i;

export function scrubString(value) {
  if (typeof value !== "string") return value;
  return value
    .replace(BEARER, "$1 [Filtered]")
    .replace(JWT, "[Filtered]")
    .replace(SECRET_PARAM, "$1[Filtered]")
    .replace(OPAQUE_SEGMENT, "/[id]")
    .replace(EMAIL, "[email]");
}

function scrubValue(value, depth = 0) {
  if (depth > 6 || value == null) return value;
  if (typeof value === "string") return scrubString(value);
  if (Array.isArray(value)) return value.map((v) => scrubValue(v, depth + 1));
  if (typeof value === "object") {
    const out = {};
    for (const [k, v] of Object.entries(value)) out[k] = SENSITIVE_KEY.test(k) ? "[Filtered]" : scrubValue(v, depth + 1);
    return out;
  }
  return value;
}

export function scrubBreadcrumb(crumb) {
  if (!crumb) return crumb;
  const out = { ...crumb };
  if (out.message) out.message = scrubString(out.message);
  if (out.data) out.data = scrubValue(out.data);
  return out;
}

export function scrubEvent(event) {
  if (!event) return event;
  const out = { ...event };
  if (out.request) {
    const req = { ...out.request };
    delete req.cookies;
    delete req.data;
    if (req.headers) {
      const headers = {};
      for (const [k, v] of Object.entries(req.headers)) if (!SENSITIVE_KEY.test(k)) headers[k] = scrubString(v);
      req.headers = headers;
    }
    if (req.url) req.url = scrubString(req.url);
    if (typeof req.query_string === "string") req.query_string = scrubString(req.query_string);
    else if (req.query_string) req.query_string = "[Filtered]";
    out.request = req;
  }
  if (out.user) out.user = out.user.id != null ? { id: out.user.id } : undefined;
  if (out.message) out.message = scrubString(out.message);
  if (out.transaction) out.transaction = scrubString(out.transaction);
  if (out.exception?.values) {
    out.exception = {
      ...out.exception,
      values: out.exception.values.map((v) => ({ ...v, value: scrubString(v.value) })),
    };
  }
  if (Array.isArray(out.breadcrumbs)) out.breadcrumbs = out.breadcrumbs.map(scrubBreadcrumb);
  if (out.extra) out.extra = scrubValue(out.extra);
  if (out.contexts) out.contexts = scrubValue(out.contexts);
  return out;
}

function sampleRate(raw) {
  const n = Number(raw);
  return Number.isFinite(n) && n >= 0 && n <= 1 ? n : 0.05;
}

/** Start Sentry when a DSN was configured at build time. Safe to call more than once. */
export async function initMonitoring(env = import.meta.env) {
  const dsn = env?.VITE_SENTRY_DSN;
  if (!dsn || sentry) return false;
  try {
    const Sentry = await import("./sentryClient.js");
    Sentry.init({
      dsn,
      environment: env.VITE_SENTRY_ENVIRONMENT || env.MODE,
      release: env.VITE_APP_VERSION || undefined,
      sendDefaultPii: false,
      integrations: [Sentry.browserTracingIntegration()],
      tracesSampleRate: sampleRate(env.VITE_SENTRY_TRACES_SAMPLE_RATE),
      beforeSend: (event) => scrubEvent(event),
      beforeSendTransaction: (event) => scrubEvent(event),
      beforeBreadcrumb: (crumb) => scrubBreadcrumb(crumb),
    });
    sentry = Sentry;
    while (pending.length) {
      const [error, context] = pending.shift();
      Sentry.captureException(error, context);
    }
    return true;
  } catch (err) {
    console.warn("Error reporting could not start:", err);
    return false;
  }
}

/** Report an error caught by an error boundary. Does nothing when reporting is not enabled. */
export function reportError(error, componentStack) {
  if (!import.meta.env?.VITE_SENTRY_DSN) return;
  const context = componentStack ? { contexts: { react: { componentStack } } } : undefined;
  if (sentry) sentry.captureException(error, context);
  else if (pending.length < 20) pending.push([error, context]);
}
