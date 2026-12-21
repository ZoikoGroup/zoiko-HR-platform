// The only file that imports the Sentry SDK. monitoring.js loads it with a dynamic import, so the SDK is a separate
// chunk fetched only when VITE_SENTRY_DSN is set; named imports let the bundler drop the parts we do not use
// (session replay, feedback widget, ...), which a namespace import of "@sentry/react" would keep.
export { init, browserTracingIntegration, captureException } from "@sentry/react";
