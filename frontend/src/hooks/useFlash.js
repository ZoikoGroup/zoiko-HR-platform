import { useCallback, useEffect, useState } from "react";

/**
 * A message that closes itself (Recruitment QA BUG-4/13/14): `show(text)` puts it up, it clears after `ms` (a new
 * message restarts the timer), `clear()` closes it at once (the × button). Error text should not use this: errors stay
 * until the person acts on them.
 *
 *   const [notice, showNotice, clearNotice] = useFlash(4000);
 */
export default function useFlash(ms = 4000) {
  const [flash, setFlash] = useState(null);                       // { text, id }
  const show = useCallback((text) => setFlash(text ? { text, id: Date.now() + Math.random() } : null), []);
  const clear = useCallback(() => setFlash(null), []);
  useEffect(() => {
    if (!flash) return undefined;
    const t = setTimeout(() => setFlash((f) => (f && f.id === flash.id ? null : f)), ms);
    return () => clearTimeout(t);
  }, [flash, ms]);
  return [flash?.text || "", show, clear];
}
