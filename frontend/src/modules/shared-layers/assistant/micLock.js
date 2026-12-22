/**
 * D10 / IMP-03 session integrity (test V-14): one dictation at a time across every Zoiko HR tab of this browser.
 *
 *  - Web Locks (navigator.locks) when the browser has them: the lock is held until the dictation ends, and the browser
 *    frees it by itself if the tab closes or crashes.
 *  - Otherwise a lease in localStorage, renewed every 2 s while the dictation runs; a tab that closed without
 *    releasing it stops renewing, so the lease lapses after 6 s.
 *  - With neither, voice is refused (the documents: "deny when coordination unavailable"). Typing always works.
 *
 * acquireMicLock() resolves to a release function, or null when another tab is dictating or no lock is available.
 * This is a lock within one browser profile, not across the whole computer.
 */

export const LOCK_NAME = "zhr-voice-mic";
const LEASE_MS = 6000;
const RENEW_MS = 2000;

function webLock(locks) {
  return new Promise((resolve) => {
    let settled = false;
    const done = (v) => { if (!settled) { settled = true; resolve(v); } };
    try {
      locks.request(LOCK_NAME, { ifAvailable: true }, (lock) => {
        if (!lock) { done(null); return undefined; }
        // keep the lock until the dictation calls release()
        return new Promise((releaseLock) => {
          let released = false;
          done(() => { if (!released) { released = true; releaseLock(); } });
        });
      }).catch(() => done(null));
    } catch {
      done(null);
    }
  });
}

function storageLease(storage, now = () => Date.now()) {
  const owner = `${now()}-${Math.random().toString(36).slice(2)}`;
  const read = () => {
    try { return JSON.parse(storage.getItem(LOCK_NAME) || "null"); } catch { return null; }
  };
  const current = read();
  if (current && current.owner !== owner && Number(current.until) > now()) return null;
  const write = () => storage.setItem(LOCK_NAME, JSON.stringify({ owner, until: now() + LEASE_MS }));
  try { write(); } catch { return null; }
  if (read()?.owner !== owner) return null;           // another tab wrote at the same moment
  const timer = setInterval(() => {
    if (read()?.owner === owner) { try { write(); } catch { /* storage full: the lease lapses */ } }
  }, RENEW_MS);
  let released = false;
  return () => {
    if (released) return;
    released = true;
    clearInterval(timer);
    try { if (read()?.owner === owner) storage.removeItem(LOCK_NAME); } catch { /* storage gone */ }
  };
}

export async function acquireMicLock({
  locks = typeof navigator !== "undefined" ? navigator.locks : undefined,
  storage = typeof window !== "undefined" ? window.localStorage : undefined,
} = {}) {
  if (locks?.request) return webLock(locks);
  if (storage) {
    try { return storageLease(storage); } catch { return null; }
  }
  return null;
}
