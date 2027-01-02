import { useState } from "react";
import { Check, Copy, ExternalLink } from "lucide-react";
import { linkedinApplyLink, linkedinShareUrl } from "../../../service/careersService";

/** LinkedIn's "in" mark (the icon set has no brand logos). */
export function LinkedinMark({ className = "h-4 w-4" }) {
  return (
    <svg viewBox="0 0 24 24" className={className} fill="currentColor" aria-hidden="true">
      <path d="M20.45 20.45h-3.56v-5.57c0-1.33-.02-3.04-1.85-3.04-1.86 0-2.14 1.45-2.14 2.94v5.67H9.34V9h3.42v1.56h.05c.48-.9 1.64-1.85 3.37-1.85 3.6 0 4.27 2.37 4.27 5.46v6.28zM5.34 7.43a2.06 2.06 0 1 1 0-4.13 2.06 2.06 0 0 1 0 4.13zM7.12 20.45H3.56V9h3.56v11.45zM22.22 0H1.77C.79 0 0 .77 0 1.73v20.54C0 23.23.79 24 1.77 24h20.45c.98 0 1.78-.77 1.78-1.73V1.73C24 .77 23.2 0 22.22 0z" />
    </svg>
  );
}

/** Copy a value to the clipboard; says "Copied" for two seconds. */
export function CopyButton({ value, label = "Copy", copiedLabel = "Copied", className = "" }) {
  const [done, setDone] = useState(false);
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(value);
    } catch {
      const el = document.createElement("textarea");
      el.value = value;
      document.body.appendChild(el);
      el.select();
      try { document.execCommand("copy"); } catch { /* the field below can still be selected by hand */ }
      el.remove();
    }
    setDone(true);
    setTimeout(() => setDone(false), 2000);
  };
  return (
    <button type="button" onClick={copy} disabled={!value} aria-label={`${label}: ${value}`}
      className={`inline-flex items-center gap-1.5 rounded-lg border border-gray-200 bg-white px-3 py-1.5 text-sm font-medium text-gray-700 hover:bg-gray-50 disabled:opacity-50 ${className}`}>
      {done ? <Check className="h-4 w-4 text-emerald-600" aria-hidden="true" /> : <Copy className="h-4 w-4" aria-hidden="true" />}
      <span aria-live="polite">{done ? copiedLabel : label}</span>
    </button>
  );
}

/** What publishing does and doesn't do on LinkedIn: nothing is posted there until someone signs in and posts it. */
export function LinkedinNote() {
  return (
    <div className="whitespace-normal rounded-lg border border-blue-100 bg-blue-50 p-3 text-xs text-blue-900">
      <p className="font-semibold">Publishing here does not post the job on LinkedIn. To put it there:</p>
      <ul className="mt-1 list-disc space-y-1 pl-4">
        <li><b>As a post:</b> click Share on LinkedIn, sign in, then press Post in the LinkedIn window.</li>
        <li><b>In LinkedIn Jobs:</b> create the job on LinkedIn and paste the link below as its "Apply on company website" address.</li>
      </ul>
    </div>
  );
}

/**
 * Where a live job can be shared: open the job page, share it on LinkedIn (LinkedIn's share dialog, with the job's preview),
 * and the link to paste into a LinkedIn job post as its "Apply" link. Applicants from either LinkedIn link are counted as
 * coming from LinkedIn.
 */
export default function ShareJobLinks({ jobUrl, shareUrl, compact = false }) {
  if (!jobUrl) return null;
  const applyLink = linkedinApplyLink(jobUrl);
  return (
    <div className={compact ? "space-y-2" : "space-y-3"}>
      <div className="flex flex-wrap items-center gap-2">
        <a href={jobUrl} target="_blank" rel="noopener noreferrer"
          className="inline-flex items-center gap-1.5 rounded-lg border border-gray-200 bg-white px-3 py-1.5 text-sm font-medium text-gray-700 hover:bg-gray-50">
          <ExternalLink className="h-4 w-4" aria-hidden="true" /> View job page
        </a>
        <a href={linkedinShareUrl(shareUrl || jobUrl)} target="_blank" rel="noopener noreferrer"
          className="inline-flex items-center gap-1.5 rounded-lg bg-[#0A66C2] px-3 py-1.5 text-sm font-semibold text-white hover:bg-[#004182]">
          <LinkedinMark /> Share on LinkedIn
        </a>
        <CopyButton value={jobUrl} label="Copy job link" />
      </div>
      <LinkedinNote />
      <div>
        <label className="block text-xs font-medium text-gray-600" htmlFor={`li-link-${jobUrl}`}>
          Link for a LinkedIn job post (paste it as the "Apply on company website" address)
        </label>
        <div className="mt-1 flex gap-2">
          <input id={`li-link-${jobUrl}`} readOnly value={applyLink} onFocus={(e) => e.target.select()}
            className="min-w-0 flex-1 rounded-lg border border-gray-200 bg-gray-50 px-3 py-1.5 font-mono text-xs text-gray-700" />
          <CopyButton value={applyLink} label="Copy" />
        </div>
      </div>
    </div>
  );
}
