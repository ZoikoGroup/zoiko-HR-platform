import { useEffect, useState } from "react";
import { ClipboardList } from "lucide-react";
import { getCandidateCareersApplications } from "../../../service/careersService";

function formatDate(iso) {
  if (!iso) return "";
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? "" : d.toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" });
}

function AnswerValue({ answer }) {
  const v = answer.value;
  if (Array.isArray(v)) {
    return (
      <ul className="flex flex-wrap gap-1.5">
        {v.map((x) => <li key={x} className="rounded-full bg-gray-100 px-2 py-0.5 text-xs text-gray-700">{x}</li>)}
      </ul>
    );
  }
  if (answer.type === "url" && /^https?:\/\//i.test(String(v))) {
    return <a href={v} target="_blank" rel="noopener noreferrer" className="break-all text-blue-600 hover:underline">{v}</a>;
  }
  if (answer.type === "date") return <span>{formatDate(v) || String(v)}</span>;
  return <span className="whitespace-pre-wrap break-words">{String(v)}</span>;
}

/** The answers a candidate gave on the careers page's apply form, newest application first. Shows nothing for candidates
 *  who didn't apply from the careers page. */
export default function CareersApplications({ candidateId }) {
  const [apps, setApps] = useState(null);
  useEffect(() => {
    let live = true;
    getCandidateCareersApplications(candidateId)
      .then((rows) => { if (live) setApps(Array.isArray(rows) ? rows : []); })
      .catch(() => { if (live) setApps([]); });
    return () => { live = false; };
  }, [candidateId]);

  if (!apps || apps.length === 0) return null;
  return (
    <section className="mt-5 rounded-xl border border-gray-200 p-4" aria-labelledby="careers-answers-title" data-testid="careers-answers">
      <h3 id="careers-answers-title" className="flex items-center gap-2 text-sm font-semibold text-gray-900">
        <ClipboardList className="h-4 w-4 text-gray-400" aria-hidden="true" /> Application from the careers page
      </h3>
      <div className="mt-3 space-y-4">
        {apps.map((a) => (
          <div key={a.id} className="border-t border-gray-100 pt-3 first:border-0 first:pt-0">
            <p className="text-xs text-gray-500">
              {a.job_title || "A job no longer listed"} · applied {formatDate(a.applied_at)}
              {a.repeat ? " · applied again" : ""}{a.source && a.source !== "careers page" ? ` · via ${a.source}` : ""}
            </p>
            {a.answers.length === 0 ? (
              <p className="mt-2 text-sm text-gray-500">No extra questions were asked.</p>
            ) : (
              <dl className="mt-2 grid gap-3 sm:grid-cols-2">
                {a.answers.map((ans) => (
                  <div key={ans.key} className={ans.type === "long_text" ? "sm:col-span-2" : ""}>
                    <dt className="text-xs text-gray-400">{ans.label}</dt>
                    <dd className="mt-0.5 text-sm font-medium text-gray-800"><AnswerValue answer={ans} /></dd>
                  </div>
                ))}
              </dl>
            )}
          </div>
        ))}
      </div>
    </section>
  );
}
