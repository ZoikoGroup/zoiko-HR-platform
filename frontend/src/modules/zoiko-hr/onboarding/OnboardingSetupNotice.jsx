/*
 * "laxman accepted the offer. Set up onboarding documents.": a short notice with a button to Onboarding Settings (BUG-35).
 * Shown in Recruitment (Offers, offer letter settings) once a candidate has accepted an offer and while the onboarding
 * documents setup is not finished: only then is someone waiting for documents. It comes back when somebody else accepts. Hidden when the setup is done, when the check
 * cannot run, or when the user may not open the settings (the setup check is admin-only and answers 403 otherwise).
 */
import { useEffect, useState } from "react";
import { ArrowRight, FileStack, X } from "lucide-react";
import { Link } from "react-router-dom";
import { getSetupStatus } from "../../../service/onboardingSetupService";
import { getStoredUser } from "../../../service/api";

export const ONBOARDING_SETTINGS_PATH = "/zoiko-hr/onboarding/settings";
const DISMISS_KEY = "zhr.onboardingSetupNotice.dismissed";

/** What is still missing, in a few words, from the setup check's steps. */
export function missingSummary(status) {
  const open = (status?.steps || []).filter((s) => s.required && !s.done).map((s) => s.title);
  if (!open.length) return "";
  if (open.length <= 2) return open.join(" and ");
  return `${open.slice(0, 2).join(", ")} and ${open.length - 2} more`;
}

export default function OnboardingSetupNotice({ className = "" }) {
  const [status, setStatus] = useState(null);
  const [dismissed, setDismissed] = useState(() => {              // the accepted offer the notice was hidden for
    try { return sessionStorage.getItem(DISMISS_KEY) || ""; } catch { return ""; }
  });

  useEffect(() => {
    if (getStoredUser()?.role === "manager") return undefined;   // managers cannot open Onboarding Settings
    let live = true;
    getSetupStatus().then((s) => live && setStatus(s)).catch(() => {});
    return () => { live = false; };
  }, []);

  const accepted = status?.accepted_offers?.latest;
  if (!accepted || status.ready || status.enabled === false || dismissed === String(accepted.offer_id)) return null;
  const others = (status.accepted_offers.count || 1) - 1;
  const who = accepted.name || "A candidate";
  const missing = missingSummary(status);
  const dismiss = () => {
    setDismissed(String(accepted.offer_id));
    try { sessionStorage.setItem(DISMISS_KEY, String(accepted.offer_id)); } catch { /* storage unavailable */ }
  };

  return (
    <div role="status" aria-label="Onboarding documents are not set up yet"
      className={`flex flex-wrap items-start gap-3 rounded-2xl border border-amber-200 bg-amber-50/70 px-4 py-3 text-sm text-amber-900 ${className}`}>
      <span className="grid h-8 w-8 shrink-0 place-items-center rounded-full bg-amber-100 text-amber-700">
        <FileStack className="h-4 w-4" aria-hidden="true" />
      </span>
      <div className="min-w-0 flex-1">
        <p className="font-semibold">
          {others ? `${who} and ${others} other${others === 1 ? "" : "s"} accepted their offers.` : `${who} accepted the offer.`} Set up onboarding documents.
        </p>
        <p className="mt-0.5 leading-6 text-amber-800">
          Their offer letter is fine. The documents that follow it (contract, policies and forms) can be sent once the setup is
          finished: {status.percent}% done{missing ? `, still to do: ${missing}` : ""}.
        </p>
      </div>
      <div className="flex shrink-0 items-center gap-1">
        <Link to={ONBOARDING_SETTINGS_PATH}
          className="inline-flex items-center gap-1.5 rounded-lg bg-amber-600 px-3 py-2 text-xs font-semibold text-white shadow-sm hover:bg-amber-700">
          Go to Onboarding Settings<ArrowRight className="h-3.5 w-3.5" aria-hidden="true" />
        </Link>
        <button type="button" onClick={dismiss} aria-label="Hide this notice for now"
          className="rounded-lg p-1.5 text-amber-700 hover:bg-amber-100">
          <X className="h-4 w-4" aria-hidden="true" />
        </button>
      </div>
    </div>
  );
}
