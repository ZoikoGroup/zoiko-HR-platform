import React from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter } from "react-router-dom";
import { QueryClientProvider } from "@tanstack/react-query";
import { queryClient } from "./lib/queryClient";
import App from "./App";
import { AuthProvider } from "./context/AuthContext";
import ErrorBoundary from "./components/ErrorBoundary";
import { installChunkRecovery } from "./lib/chunkRecovery";
import { initMonitoring } from "./lib/monitoring";
import "./index.css";

// Reload once when a lazy page chunk is missing after a deploy (vite:preloadError / failed dynamic import).
installChunkRecovery();
// Error reporting is opt-in: the Sentry SDK is only fetched when VITE_SENTRY_DSN was set at build time.
if (import.meta.env.VITE_SENTRY_DSN) initMonitoring();

createRoot(document.getElementById("root")).render(
  <React.StrictMode>
    <ErrorBoundary>
      <QueryClientProvider client={queryClient}>
        <BrowserRouter>
          <AuthProvider>
            <App />
          </AuthProvider>
        </BrowserRouter>
      </QueryClientProvider>
    </ErrorBoundary>
  </React.StrictMode>
);
