/**
 * /interview-response/:token?answer=accepted|maybe|declined (no sign-in): where the Yes / Maybe / No buttons of an interview
 * e-mail lead (HR Admin BUG-36). The answer is saved as the page opens, confirmed in words, and can be changed here.
 */
import { useEffect, useRef, useState } from "react";
import { useParams, useSearchParams } from "react-router-dom";
import { AlertCircle, CalendarDays, CheckCircle2, Loader2 } from "lucide-react";
import { api } from "../../service/api";

const CHOICES = [
  { value: "accepted", label: "Yes", done: "Thank you. You accepted the interview.", next: "We look forward to speaking with you." },
  { value: "maybe", label: "Maybe", done: "Thank you. You answered Maybe.", next: "Come back to this page when you know, and choose Yes or No." },
  { value: "declined", label: "No", done: "Thank you. You declined the interview.", next: "If another time would suit you, reply to the interview email." },
];

export default function InterviewResponsePage() {
  const { token } = useParams();
  const [params] = useSearchParams();
  const [data, setData] = useState(null);
  const [error, setError] = useState("");
  const [saving, setSaving] = useState("");
  const [saved, setSaved] = useState(false);
  const started = useRef(false);
  const url = `/public/interview-response/${encodeURIComponent(token || "")}`;

  const save = async (answer) => {
    setSaving(answer);
    setError("");
    try {
      setData(await api.post(url, { answer }, { auth: false }));
      setSaved(true);
    } catch (e) {
      setSaved(false);
      setError(e?.message || "Your answer could not be saved. Please try again.");
    } finally {
      setSaving("");
    }
  };

  useEffect(() => {
    if (started.current) return;
    started.current = true;
    document.title = "Interview response";
    (async () => {
      try {
        const iv = await api.get(url, { auth: false });
        setData(iv);
        const answer = params.get("answer");
        if (!iv.closed && CHOICES.some((c) => c.value === answer)) await save(answer);
      } catch (e) {
        setError(e?.message || "This page could not be opened. Please try again.");
      }
    })();
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  const choice = CHOICES.find((c) => c.value === data?.answer);
  return (
    <main className="flex min-h-screen items-center justify-center bg-slate-50 p-4">
      <div className="w-full max-w-lg rounded-2xl border border-gray-200 bg-white p-6 shadow-sm sm:p-8">
        {!data && !error && <p role="status" className="flex items-center justify-center gap-2 text-sm text-gray-500"><Loader2 className="h-5 w-5 animate-spin" aria-hidden="true" />Loading…</p>}
        {error && <p role="alert" className="mb-4 flex items-start gap-2 rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-700"><AlertCircle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />{error}</p>}
        {data && (
          <>
            {saved && choice && !saving && (
              <div role="status" className="mb-5 flex items-start gap-3 rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-3">
                <CheckCircle2 className="mt-0.5 h-5 w-5 shrink-0 text-emerald-600" aria-hidden="true" />
                <div><p className="font-semibold text-emerald-900">{choice.done}</p><p className="mt-0.5 text-sm text-emerald-800">{data.organization_name} has your answer. {choice.next}</p></div>
              </div>
            )}
            <p className="text-sm text-gray-500">{data.organization_name}</p>
            <h1 className="mt-1 text-xl font-bold text-gray-900">Interview for {data.position}</h1>
            <p className="mt-2 flex items-start gap-2 text-sm text-gray-700">
              <CalendarDays className="mt-0.5 h-4 w-4 shrink-0 text-gray-400" aria-hidden="true" />
              <span>{data.date_display}{data.time_display ? `, ${data.time_display}` : ""} · {data.interview_type_label}</span>
            </p>
            {data.closed ? (
              <p className="mt-5 rounded-xl bg-gray-50 px-4 py-3 text-sm text-gray-700">{data.closed}{choice ? ` Your answer was ${choice.label}.` : ""}</p>
            ) : (
              <fieldset className="mt-6" disabled={!!saving}>
                <legend className="text-sm font-semibold text-gray-900">{choice ? "Change your answer" : "Can you attend?"}</legend>
                <div className="mt-2 grid grid-cols-3 gap-2">
                  {CHOICES.map((c) => (
                    <button key={c.value} type="button" aria-pressed={data.answer === c.value} onClick={() => save(c.value)}
                      className={`inline-flex items-center justify-center gap-2 rounded-xl border px-4 py-2.5 text-sm font-semibold focus:outline-none focus:ring-2 focus:ring-blue-300 disabled:opacity-60 ${
                        data.answer === c.value ? "border-blue-600 bg-blue-600 text-white" : "border-gray-300 bg-white text-gray-800 hover:bg-gray-50"}`}>
                      {saving === c.value && <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" />}{c.label}
                    </button>
                  ))}
                </div>
              </fieldset>
            )}
          </>
        )}
      </div>
    </main>
  );
}
