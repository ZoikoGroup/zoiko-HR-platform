/* The "Set up docs for your organisation" banner at the top of the Onboarding Settings page. */
import { Link } from "react-router-dom";
import { CheckCircle2, Sparkles, UploadCloud } from "lucide-react";
import { STEPS, fromServerStep } from "./docs-setup/shared";

/** The most visible entry point: upload the organisation's own documents and let the setup (AI-assisted) propose the rest.
 * A lean one-row banner: icon, title, one line of text, the last setup and the "Set up with AI" button. */
export function DocsSetupHero({ setupStatus, profileComplete, path }) {
  const last = setupStatus?.last_session;
  const inProgress = last && ["uploading", "analysing", "review"].includes(last.status);
  return (
    <section id="docs-setup" aria-labelledby="docs-setup-title"
      className="relative scroll-mt-24 overflow-hidden rounded-2xl bg-gradient-to-r from-blue-700 via-blue-600 to-sky-500 px-4 py-3.5 text-white shadow-md shadow-blue-900/10 sm:px-5">
      <div aria-hidden="true" className="pointer-events-none absolute -right-10 -top-16 h-40 w-40 rounded-full bg-white/10" />
      <div className="relative flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div className="flex min-w-0 items-center gap-3">
          <span className="grid h-9 w-9 shrink-0 place-items-center rounded-xl bg-white/15 ring-1 ring-white/25" aria-hidden="true">
            <UploadCloud className="h-5 w-5" />
          </span>
          <div className="min-w-0">
            <h2 id="docs-setup-title" className="text-base font-semibold leading-snug">Set up docs for your organisation</h2>
            <p className="text-sm text-blue-50">
              {profileComplete
                ? "Upload your offer letter, contract, NDA and forms – we draft your templates and settings from them."
                : "Your Company Profile is incomplete – upload your documents and we suggest the missing details."}
            </p>
            {last && last.status !== "cancelled" && (
              <p className="mt-0.5 inline-flex items-center gap-1 text-xs text-blue-100">
                <CheckCircle2 className="h-3.5 w-3.5" aria-hidden="true" />
                Last setup: {last.status === "applied" ? "applied" : `in progress (step ${fromServerStep(last.step)} of ${STEPS.length})`}
              </p>
            )}
          </div>
        </div>
        {setupStatus?.enabled !== false && (
          <Link to={path}
            className="inline-flex shrink-0 items-center justify-center gap-2 self-start rounded-xl bg-white px-4 py-2 text-sm font-semibold text-blue-700 shadow-sm transition hover:-translate-y-0.5 hover:bg-blue-50 hover:shadow-md focus:outline-none focus:ring-2 focus:ring-white/70 sm:self-center">
            <Sparkles className="h-4 w-4" aria-hidden="true" />
            {inProgress ? "Continue setting up with AI" : "Set up with AI"}
          </Link>
        )}
      </div>
    </section>
  );
}
