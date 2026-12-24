// Step 2 while the files are being read. The analysis runs in the background; the admin can leave and come back.
import { useEffect, useState } from "react";
import { Check, Loader2, RefreshCw, Square } from "lucide-react";
import { analyseDocsSetup, getDocsSetupSession, stopDocsSetupAnalysis } from "../../../../service/docsSetupService";
import ZoikoLoader from "../../../../components/ZoikoLoader";
import { Banner, errorText } from "./shared";

/** "1 min 05 s" since the analysis started (BUG-12: the admin sees it is moving). */
export function elapsedText(startedAt, now = Date.now()) {
  const t = Date.parse(startedAt || "");
  if (!Number.isFinite(t)) return "";
  const secs = Math.max(0, Math.floor((now - t) / 1000));
  const m = Math.floor(secs / 60);
  return m ? `${m} min ${String(secs % 60).padStart(2, "0")} s` : `${secs} s`;
}

export default function AnalyseStep({ session, onSession }) {
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [now, setNow] = useState(() => Date.now());
  const running = session.status === "analysing";

  useEffect(() => {                                    // the elapsed time ticks while it runs
    if (!running) return undefined;
    const t = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(t);
  }, [running]);

  useEffect(() => {
    if (!running) return undefined;
    const timer = setInterval(async () => {
      try {
        onSession(await getDocsSetupSession(session.id));   // the server also marks a run that stopped responding as failed
      } catch { /* keep polling */ }
    }, 2000);
    return () => clearInterval(timer);
  }, [running, session.id, onSession]);

  const run = async (call, fallback) => {
    setBusy(true);
    setError("");
    try {
      onSession(await call(session.id));
    } catch (e) {
      setError(errorText(e, fallback));
    } finally {
      setBusy(false);
    }
  };

  const files = session.files || [];
  const pct = session.progress?.files || {};
  const done = (f) => Number(pct[String(f.id)] ?? 0);
  return (
    <div className="space-y-4">
      {session.status === "failed" && <Banner tone="error">{session.error || "The analysis stopped."}</Banner>}
      {error && <Banner tone="error">{error}</Banner>}
      {running && (
        <div data-testid="analysis-running" className="flex flex-col items-center gap-4 rounded-2xl border border-blue-100 bg-gradient-to-b from-blue-50/70 to-white px-4 py-8">
          <ZoikoLoader size="lg" label={`Analysis in progress${session.progress?.started_at ? ` · ${elapsedText(session.progress.started_at, now)}` : ""}`}
            detail={session.progress?.message} />
          <p className="max-w-lg text-center text-xs text-gray-600">
            {session.ai?.on ? "With AI suggestions this usually takes 1–5 minutes" : "This usually takes under a minute"}. You can leave this
            page; the analysis keeps going. {session.ai?.on ? "Personal details are masked before AI reads your documents." : ""}
          </p>
          <button type="button" onClick={() => run(stopDocsSetupAnalysis, "The analysis could not be stopped.")} disabled={busy}
            className="inline-flex items-center gap-2 rounded-xl border border-gray-300 bg-white px-3 py-1.5 text-sm font-medium text-gray-800 hover:bg-gray-50 disabled:opacity-50">
            {busy ? <Loader2 className="h-4 w-4 animate-spin" /> : <Square className="h-3.5 w-3.5" />}Stop analysis
          </button>
        </div>
      )}
      {!session.ai?.on && (
        <Banner tone="info">
          AI suggestions are off{session.ai?.reason ? `: ${session.ai.reason}` : "."} We still find standard details (registration numbers,
          notice periods, pay and leave rules) and prepare your templates.
        </Banner>
      )}
      <ul className="grid gap-2 sm:grid-cols-2">
        {files.map((f) => {
          const p = done(f);
          return (
            <li key={f.id} className="rounded-xl border border-gray-200 p-3">
              <div className="flex items-center justify-between gap-2 text-sm">
                <span className="min-w-0 truncate text-gray-800">{f.filename}</span>
                <span className="inline-flex shrink-0 items-center gap-1 text-xs text-gray-600">
                  {p >= 100 && <Check className="h-3.5 w-3.5 text-emerald-600" aria-hidden="true" />}
                  {p >= 100 ? "Done" : !running ? "Not finished" : p >= 50 ? "AI read · finishing…" : "Reading…"}
                </span>
              </div>
              <div className="mt-2 h-1.5 overflow-hidden rounded-full bg-gray-100" role="progressbar" aria-valuenow={p} aria-valuemin={0}
                aria-valuemax={100} aria-label={`${f.filename} progress`}>
                <div className="h-full rounded-full bg-blue-600 transition-all" style={{ width: `${p}%` }} />
              </div>
            </li>
          );
        })}
      </ul>
      {session.status === "failed" && (
        <button type="button" onClick={() => run(analyseDocsSetup, "The analysis could not start.")} disabled={busy}
          className="inline-flex items-center gap-2 rounded-xl bg-blue-600 px-4 py-2 text-sm font-semibold text-white hover:bg-blue-700 disabled:opacity-50">
          {busy ? <Loader2 className="h-4 w-4 animate-spin" /> : <RefreshCw className="h-4 w-4" />}Try again
        </button>
      )}
    </div>
  );
}
