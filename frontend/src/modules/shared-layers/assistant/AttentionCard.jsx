import { useEffect, useState } from "react";
import { AlertCircle, ChevronRight } from "lucide-react";
import { getAttention } from "../../../service/assistantService";

/**
 * What needs your attention, shown when the chat opens (before you ask). One line per area from live records, the same
 * records "What needs to be done next?" reads, for this person only. Nothing is shown when nothing is waiting or when the
 * check fails: the chat must never look broken because a badge could not load.
 */
// Waits a moment before asking, so the conversation itself loads first (this card is a nicety, never the priority).
export const LOAD_AFTER_MS = 1500;

export default function AttentionCard({ onAsk, ready = true, pageRoute, delayMs = LOAD_AFTER_MS }) {
  const [data, setData] = useState(null);
  useEffect(() => {
    let live = true;
    const timer = setTimeout(() => {
      getAttention(pageRoute).then((d) => { if (live) setData(d); }).catch(() => { if (live) setData(null); });
    }, delayMs);
    return () => { live = false; clearTimeout(timer); };
  }, [pageRoute, delayMs]);
  if (!data || !data.total || !data.sections?.length) return null;
  return (
    <section aria-labelledby="zhr-attention-heading" className="rounded-2xl border border-amber-200 bg-amber-50 p-4">
      <h4 id="zhr-attention-heading" className="flex items-center gap-2 text-[15px] font-bold text-amber-900">
        <AlertCircle className="h-4 w-4" aria-hidden="true" /> {data.total} thing{data.total === 1 ? "" : "s"} need{data.total === 1 ? "s" : ""} your attention
      </h4>
      <ul className="mt-2 space-y-1.5">
        {data.sections.map((s) => (
          <li key={s.key} className="text-[13px] leading-snug text-amber-950">
            <span className="font-semibold">{s.title}</span>
            {s.overdue && <span className="ml-1 rounded-full bg-rose-100 px-1.5 py-0.5 text-[10px] font-bold uppercase text-rose-700">overdue</span>}
          </li>
        ))}
      </ul>
      <button
        type="button"
        disabled={!ready}
        onClick={() => onAsk("What needs to be done next?")}
        className="mt-3 inline-flex items-center gap-1 rounded-full bg-amber-900 px-3.5 py-1.5 text-xs font-bold text-white hover:bg-amber-800 disabled:opacity-60"
      >
        Show me what to do next <ChevronRight className="h-3.5 w-3.5" aria-hidden="true" />
      </button>
    </section>
  );
}
