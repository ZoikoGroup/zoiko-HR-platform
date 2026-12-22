// After a deploy the old fingerprinted chunks are gone, so a tab opened before the deploy fails the next time it
// lazy-loads a page ("Failed to fetch dynamically imported module"). Reloading fetches the new index.html and its
// new chunk names. The reload happens at most once a minute (sessionStorage), so a chunk that is really broken shows
// the error page instead of reloading forever.
const KEY = "zhr:chunk-reload-at";
const WINDOW_MS = 60_000;

const CHUNK_ERROR =
  /Failed to fetch dynamically imported module|error loading dynamically imported module|Importing a module script failed|Unable to preload CSS|ChunkLoadError|Loading (?:CSS )?chunk [\w-]+ failed/i;

export function isChunkLoadError(error) {
  if (!error) return false;
  const text = typeof error === "string" ? error : `${error.name || ""} ${error.message || ""}`;
  return CHUNK_ERROR.test(text);
}

/** Reload the page once; returns true when a reload was started. */
export function reloadOnceForNewDeploy() {
  if (typeof window === "undefined") return false;
  let last = 0;
  try { last = Number(window.sessionStorage.getItem(KEY)) || 0; } catch { /* storage blocked: still allow one try */ }
  if (Date.now() - last < WINDOW_MS) return false;
  try { window.sessionStorage.setItem(KEY, String(Date.now())); } catch { /* ignore */ }
  window.location.reload();
  return true;
}

/** Listen for Vite's preload failures and unhandled lazy-import rejections. Call once at startup. */
export function installChunkRecovery() {
  if (typeof window === "undefined") return;
  window.addEventListener("vite:preloadError", (event) => {
    if (reloadOnceForNewDeploy()) event.preventDefault();   // preventDefault stops Vite rethrowing the error
  });
  window.addEventListener("unhandledrejection", (event) => {
    if (isChunkLoadError(event.reason)) reloadOnceForNewDeploy();
  });
}
