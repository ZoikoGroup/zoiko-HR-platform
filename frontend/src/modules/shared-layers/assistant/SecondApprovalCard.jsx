import { useEffect, useState } from "react";
import { ShieldCheck } from "lucide-react";
import { decideSecondApproval, getPendingApprovals } from "../../../service/assistantService";

/**
 * Changes another person asked Mira to make (a department or reporting-manager change) that need YOUR approval before they run.
 * Shown only to people who may approve them; nothing when nothing is waiting or the check fails. Approve or decline: the
 * person who asked can never approve their own request.
 */
// Waits a moment before asking, so the conversation itself loads first.
export default function SecondApprovalCard({ delayMs = 1500 }) {
  const [items, setItems] = useState([]);
  const [busy, setBusy] = useState(null);
  const [error, setError] = useState(null);
  useEffect(() => {
    let live = true;
    const timer = setTimeout(() => {
      getPendingApprovals().then((d) => { if (live) setItems(Array.isArray(d) ? d : []); }).catch(() => { if (live) setItems([]); });
    }, delayMs);
    return () => { live = false; clearTimeout(timer); };
  }, [delayMs]);
  if (!items.length) return null;
  const decide = async (id, approve) => {
    setBusy(id);
    setError(null);
    try {
      await decideSecondApproval(id, approve);
      setItems((list) => list.filter((w) => w.id !== id));
    } catch (e) {
      setError(e.message || "Something went wrong.");
    } finally {
      setBusy(null);
    }
  };
  return (
    <section aria-labelledby="zhr-second-approval-heading" className="rounded-2xl border border-indigo-200 bg-indigo-50 p-4">
      <h4 id="zhr-second-approval-heading" className="flex items-center gap-2 text-[15px] font-bold text-indigo-900">
        <ShieldCheck className="h-4 w-4" aria-hidden="true" /> {items.length} change{items.length === 1 ? "" : "s"} waiting for your approval
      </h4>
      <ul className="mt-2 space-y-3">
        {items.map((w) => (
          <li key={w.id} className="text-[13px] leading-snug text-indigo-950">
            <p><span className="font-semibold">{w.requested_by || "A colleague"}</span> asked: {(w.plan || [])[0] || w.title}</p>
            <div className="mt-1.5 flex gap-2">
              <button type="button" disabled={busy === w.id} onClick={() => decide(w.id, true)}
                className="rounded-full bg-indigo-900 px-3 py-1 text-xs font-bold text-white hover:bg-indigo-800 disabled:opacity-60">Approve</button>
              <button type="button" disabled={busy === w.id} onClick={() => decide(w.id, false)}
                className="rounded-full border border-indigo-300 px-3 py-1 text-xs font-bold text-indigo-900 disabled:opacity-60">Decline</button>
            </div>
          </li>
        ))}
      </ul>
      {error && <p className="mt-2 text-[11px] font-semibold text-rose-600">{error}</p>}
    </section>
  );
}
