/**
 * components/RefreshButton.jsx
 * ----------------------------
 * A Refresh button that always shows it did something (BUG-12): it spins and says "Refreshing…" for at least a moment
 * (a fast reload is otherwise invisible), then confirms "Updated" for two seconds. Screen readers hear both.
 *
 *   onRefresh  starts the reload; may return a promise (React Query's refetch does) — the button waits for it
 *   busy       the page's own loading flag (for reloads started by bumping a key); the button also waits for it
 *   tone       "hero" (white on the dark page header) or "plain" (a toolbar on a light background)
 *   compact    a small button for a line of text (e.g. "updated 04:43:12 PM · Refresh")
 */
import { useEffect, useRef, useState } from "react";
import { CheckCircle2, RefreshCw } from "lucide-react";

const MIN_SPIN_MS = 650;
const DONE_MS = 2000;

const TONES = {
  hero: "border-white/20 bg-white/10 text-white hover:bg-white/15 disabled:opacity-80",
  plain: "border-slate-200 bg-white text-slate-700 hover:bg-slate-50 disabled:opacity-80 dark:border-[#334155] dark:bg-[#1e293b] dark:text-[#cbd5e1]",
};

export default function RefreshButton({ onRefresh, busy = false, tone = "hero", label = "Refresh", className = "", size = 16, compact = false }) {
  const [phase, setPhase] = useState("idle");          // idle | spinning | done
  const [tick, setTick] = useState(0);
  const started = useRef(0);
  const pending = useRef(false);

  // finish once the reload is over (its promise settled and the page no longer loading) and the spin was visible
  useEffect(() => {
    if (phase !== "spinning" || busy || pending.current) return undefined;
    const t = setTimeout(() => setPhase("done"), Math.max(0, MIN_SPIN_MS - (Date.now() - started.current)));
    return () => clearTimeout(t);
  }, [phase, busy, tick]);

  useEffect(() => {
    if (phase !== "done") return undefined;
    const t = setTimeout(() => setPhase("idle"), DONE_MS);
    return () => clearTimeout(t);
  }, [phase]);

  const click = () => {
    started.current = Date.now();
    setPhase("spinning");
    let result;
    try {
      result = onRefresh?.();
    } catch {
      result = null;
    }
    if (result && typeof result.then === "function") {
      pending.current = true;
      Promise.resolve(result).catch(() => {}).finally(() => { pending.current = false; setTick((n) => n + 1); });
    }
  };

  const spinning = phase === "spinning" || (busy && phase !== "done");
  return (
    <>
      <button type="button" onClick={click} disabled={spinning} aria-busy={spinning}
        className={`inline-flex items-center rounded-xl border font-medium transition ${compact ? "gap-1.5 px-2.5 py-1 text-xs" : "gap-2 px-4 py-2.5 text-sm"} ${TONES[tone] || TONES.hero} ${className}`}>
        {phase === "done" ? (
          <CheckCircle2 size={size} className={tone === "hero" ? "text-emerald-300" : "text-emerald-600"} aria-hidden="true" />
        ) : (
          <RefreshCw size={size} className={spinning ? "animate-spin" : ""} aria-hidden="true" />
        )}
        {phase === "done" ? "Updated" : phase === "spinning" ? "Refreshing…" : label}
      </button>
      {phase !== "idle" && (                             // announced only while it says something (one status at a time)
        <span role="status" aria-live="polite" className="sr-only">{phase === "spinning" ? "Refreshing" : "Up to date"}</span>
      )}
    </>
  );
}
