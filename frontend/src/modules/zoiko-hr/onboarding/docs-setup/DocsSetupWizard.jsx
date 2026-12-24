/*
 * Onboarding › Settings › "Set up docs for your organisation" (/zoiko-hr/onboarding/settings/docs-setup).
 * Three steps: upload the documents, preview and edit what we made of them, release. The step is saved on the server, so
 * the admin can leave and resume (one open setup per organisation). The system proposes; the admin decides; nothing changes
 * before Release.
 */
import { useCallback, useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { ArrowLeft, ArrowRight, Check, Loader2, RefreshCw, Sparkles, X } from "lucide-react";
import { analyseDocsSetup, cancelDocsSetup, getDocsSetupStatus, openDocsSetupSession, setDocsSetupStep } from "../../../../service/docsSetupService";
import ZoikoLoader from "../../../../components/ZoikoLoader";
import OnboardingLayout from "../OnboardingLayout";
import PreviewStep from "./PreviewStep";
import ReleaseStep from "./ReleaseStep";
import UploadStep from "./UploadStep";
import { Banner, STEPS, errorText, fromServerStep, stepRange, toServerStep, unreadFiles } from "./shared";

/** May the admin move on from this step? Returns the reason when not. */
export function stepBlocker(step, session) {
  if (!session) return "Loading…";
  if (step === 1 && !(session.files || []).length) return "Upload at least one document.";
  // BUG-11: say what is happening while the analysis runs
  if (step === 2 && session.status === "analysing") return "Analysis in progress. Continue will be enabled when it finishes.";
  if (step === 2 && session.status === "failed") return "The analysis stopped. Select Try again.";
  if (step === 2 && (session.unresolved_conflicts || []).length) return "Choose a value for every conflict first (Details found).";
  return "";
}

function Stepper({ step, range, released, onGo }) {
  return (
    <nav aria-label="Setup steps" className="rounded-2xl border border-gray-200/80 bg-white p-3 shadow-sm sm:px-6 sm:py-4">
      <ol className="flex items-center">
        {STEPS.map((s, i) => {
          const state = s.n < step || released ? "done" : s.n === step ? "current" : "todo";
          return (
            <li key={s.n} className={`flex min-w-0 items-center ${i ? "flex-1" : ""}`}>
              {i > 0 && <span aria-hidden="true" className={`mx-2 h-0.5 min-w-3 flex-1 rounded-full sm:mx-4 ${s.n <= step ? "bg-blue-600" : "bg-gray-200"}`} />}
              <button type="button" onClick={() => onGo(s.n)} disabled={s.n < range[0] || s.n > range[1]} aria-label={`${s.n}. ${s.title}`}
                aria-current={s.n === step ? "step" : undefined}
                className="flex min-w-0 items-center gap-3 rounded-xl p-1.5 text-left focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-300 enabled:hover:bg-gray-50 disabled:cursor-not-allowed">
                <span className={`grid h-9 w-9 shrink-0 place-items-center rounded-full text-sm font-semibold ${
                  state === "done" ? "bg-emerald-600 text-white" : state === "current" ? "bg-blue-600 text-white ring-4 ring-blue-100" : "bg-gray-100 text-gray-600"}`}>
                  {state === "done" ? <Check className="h-4 w-4" aria-hidden="true" /> : s.n}
                </span>
                <span className="hidden min-w-0 md:block">
                  <span className={`block text-sm font-semibold ${state === "todo" ? "text-gray-600" : "text-gray-900"}`}>{s.title}</span>
                  <span className="block text-xs text-gray-500">{s.help}</span>
                </span>
              </button>
            </li>
          );
        })}
      </ol>
    </nav>
  );
}

const primary = "inline-flex items-center justify-center gap-2 rounded-xl bg-blue-600 px-5 py-2.5 text-sm font-semibold text-white hover:bg-blue-700 disabled:opacity-50";
const quiet = "inline-flex items-center justify-center gap-2 rounded-xl border border-gray-300 bg-white px-4 py-2.5 text-sm font-medium text-gray-800 hover:bg-gray-50 disabled:opacity-40";

export default function DocsSetupWizard() {
  const [session, setSession] = useState(null);
  const [wanted, setWanted] = useState(1);
  const [error, setError] = useState("");
  const [disabled, setDisabled] = useState(false);
  const [starting, setStarting] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [releasing, setReleasing] = useState(false);   // no way back or out while the release runs
  const dirty = useRef(false);                     // a document has edits that are not saved yet

  useEffect(() => {
    let live = true;
    (async () => {
      try {
        const status = await getDocsSetupStatus();
        if (!status?.enabled) { if (live) setDisabled(true); return; }
        const s = await openDocsSetupSession();
        if (!live) return;
        setSession(s);
        setWanted(["analysing", "failed"].includes(s.status) ? 2 : fromServerStep(s.step || 1));
      } catch (e) {
        if (live) setError(errorText(e, "The setup could not be opened."));
      }
    })();
    return () => { live = false; };
  }, []);

  const onSession = useCallback((s) => setSession((prev) => ({ ...prev, ...s })), []);
  const range = releasing ? [3, 3] : stepRange(session);
  const step = Math.min(Math.max(wanted, range[0]), range[1]);

  const mayLeave = useCallback(() => {
    if (dirty.current && !window.confirm("Leave without saving your edits to this document?")) return false;
    dirty.current = false;
    return true;
  }, []);

  const show = async (n) => {
    setWanted(n);
    setError("");
    window.scrollTo?.({ top: 0, behavior: "smooth" });
    try { onSession(await setDocsSetupStep(session.id, toServerStep(n))); } catch { /* the step is only remembered for resuming */ }
  };
  const go = (n) => { if (n !== step && mayLeave()) show(n); };

  const analyse = async () => {
    setStarting(true);
    setError("");
    try {
      onSession(await analyseDocsSetup(session.id));
      setWanted(2);
      window.scrollTo?.({ top: 0, behavior: "smooth" });
    } catch (e) {
      setError(errorText(e, "The analysis could not start."));
    } finally {
      setStarting(false);
    }
  };

  const restart = async () => {
    try {
      setSession(await openDocsSetupSession());
      setWanted(1);
      setError("");
    } catch (e) {
      setError(errorText(e, "A new setup could not be started."));
    }
  };

  const cancel = async () => {
    if (!window.confirm("Cancel this setup? Nothing is changed and the uploaded files are deleted after 30 days.")) return;
    try {
      await cancelDocsSetup(session.id);
      dirty.current = false;
      await restart();
    } catch (e) {
      setError(errorText(e, "The setup could not be cancelled."));
    }
  };

  const page = (body) => (
    <OnboardingLayout title="Set up docs for your organisation"
      subtitle="Upload your documents, check the preview, release. You decide what is used."
      actions={<Link to="/zoiko-hr/onboarding/settings" className="inline-flex items-center gap-2 rounded-xl border border-gray-300 bg-white px-3 py-2 text-sm font-medium text-gray-800 hover:bg-gray-50">
        <ArrowLeft className="h-4 w-4" />Back to Settings</Link>}>
      {body}
    </OnboardingLayout>
  );

  if (disabled) return page(<Banner tone="info">Setting up docs from your own files is not available for your organisation yet.</Banner>);
  if (error && !session) return page(<Banner tone="error">{error}</Banner>);
  if (!session) return page(<ZoikoLoader size="lg" label="Opening your setup…" className="py-20" />);

  const current = STEPS.find((s) => s.n === step);
  const blocker = stepBlocker(step, session);
  const unread = unreadFiles(session).length;
  const locked = !["uploading", "review"].includes(session.status);
  const finished = session.status === "applied" || !!session.undone_at;
  return page(
    <div className="space-y-5">
      <Stepper step={step} range={range} released={session.status === "applied"} onGo={go} />
      {error && <Banner tone="error">{error}</Banner>}
      <section aria-labelledby="docs-setup-step" className="rounded-2xl border border-gray-200/80 bg-white p-4 shadow-sm sm:p-6">
        <h2 id="docs-setup-step" className="mb-4 text-lg font-semibold text-gray-900">Step {step} of {STEPS.length}: {current.title}</h2>
        {step === 1 && <UploadStep session={session} onSession={onSession} onUploading={setUploading} locked={locked} />}
        {step === 2 && <PreviewStep session={session} onSession={onSession} dirty={dirty} mayLeave={mayLeave} />}
        {step === 3 && <ReleaseStep session={session} onSession={onSession} onBusy={setReleasing} />}
      </section>
      {releasing ? null : finished ? (
        <button type="button" onClick={restart} className={quiet}><RefreshCw className="h-4 w-4" />Set up more documents</button>
      ) : (
        <div className="flex flex-col-reverse gap-3 sm:flex-row sm:items-start sm:justify-between">
          <div className="flex flex-wrap gap-2">
            {step > 1 && <button type="button" onClick={() => go(step - 1)} className={quiet}><ArrowLeft className="h-4 w-4" />Back</button>}
            {["uploading", "review", "failed"].includes(session.status) && (
              <button type="button" onClick={cancel} className="inline-flex items-center gap-2 rounded-xl px-3 py-2.5 text-sm text-gray-600 hover:bg-gray-100">
                <X className="h-4 w-4" />Cancel setup
              </button>
            )}
          </div>
          {step < 3 && (
            <div className="flex flex-col items-stretch gap-1 sm:items-end">
              <div className="flex flex-col-reverse gap-2 sm:flex-row">
                {step === 1 && session.status === "review" && !unread && !blocker && (
                  <button type="button" onClick={analyse} disabled={starting || uploading} className={quiet}>
                    {starting ? <Loader2 className="h-4 w-4 animate-spin" /> : <RefreshCw className="h-4 w-4" />}Analyse again
                  </button>
                )}
                {step === 1 && !locked && (unread > 0 || blocker) ? (
                  <button type="button" onClick={analyse} disabled={!!blocker || starting || uploading} className={primary}>
                    {starting ? <Loader2 className="h-4 w-4 animate-spin" /> : <Sparkles className="h-4 w-4" />}Analyse documents
                  </button>
                ) : (
                  <button type="button" onClick={() => go(step + 1)} disabled={!!blocker || uploading} className={primary}>
                    {step === 1 ? "Continue to preview" : "Continue to release"}<ArrowRight className="h-4 w-4" />
                  </button>
                )}
              </div>
              {uploading ? <p className="text-xs text-gray-600" role="status">Wait until every file is uploaded.</p>
                : blocker ? <p className="text-xs text-gray-600" role="status">{blocker}</p>
                : step === 1 && session.status === "review" && (
                  <p className="text-xs text-gray-600">{unread ? `${unread} new file${unread === 1 ? "" : "s"} to read. ` : ""}Analysing again keeps your decisions and edits.</p>
                )}
            </div>
          )}
        </div>
      )}
    </div>
  );
}
