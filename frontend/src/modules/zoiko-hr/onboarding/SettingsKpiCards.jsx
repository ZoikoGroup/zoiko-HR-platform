/*
 * Onboarding Settings at a glance: where the onboarding documents stand, in four full-colour cards that follow a document's
 * way: ready to send, sent, waiting for the new hire, completed. Every figure is counted live from the organisation's own
 * documents, sent ones with the rule of the Documents page, so both pages agree. The two checks load and fail on their own, so a slow one never holds the other back.
 */
import { useEffect, useState } from "react";
import { ArrowRight, CheckCircle2, FileCheck2, PenLine, Send } from "lucide-react";
import { getOnboardingDocuments, getPackageStatusBoard } from "../../../service/hrService";
import { getSettingsGaps } from "../../../service/onboardingSetupService";
import { isSentToHire } from "./documentCounts";

const share = (part, all) => (all ? Math.max(0, Math.min(100, Math.round((100 * part) / all))) : 0);
const count = (n, one, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;
/** "Country, HR contact name +2 more" */
const names = (list, show = 2) => {
  const all = [...new Set(list.filter(Boolean))];
  return all.slice(0, show).join(", ") + (all.length > show ? ` +${all.length - show} more` : "");
};

function KpiCard({ color, icon: Icon, label, loading, failed, value, of, percent, note, action }) {
  return (
    <div data-kpi={label} className={`relative flex min-h-48 flex-col overflow-hidden rounded-2xl p-5 text-white shadow-sm ${color}`}>
      <Icon className="pointer-events-none absolute -bottom-5 -right-4 h-32 w-32 text-white/10" strokeWidth={1.25} aria-hidden="true" />
      <div className="relative flex items-center gap-2.5">
        <Icon className="h-5 w-5 shrink-0" aria-hidden="true" />
        <h2 className="text-sm font-semibold">{label}</h2>
        {!loading && !failed && action && <div className="-my-1.5 ml-auto text-sm">{action}</div>}
      </div>
      {loading ? (
        <div className="relative mt-5 animate-pulse space-y-4" role="status">
          <span className="sr-only">Loading</span>
          <span className="block h-10 w-20 rounded-lg bg-white/25" /><span className="block h-1.5 rounded-full bg-white/25" />
        </div>
      ) : (
        <>
          <p className="relative mt-4 text-5xl font-semibold leading-none tracking-tight tabular-nums">
            {failed ? "–" : value}{!failed && of !== undefined && <span className="text-lg font-medium tracking-normal"> of {of}</span>}
          </p>
          <span aria-hidden="true" className="relative mt-4 block h-1.5 overflow-hidden rounded-full bg-white/25">
            <span className="block h-full rounded-full bg-white transition-[width] duration-500" style={{ width: `${failed ? 0 : percent}%` }} />
          </span>
          <p className="relative mt-auto pt-4 text-sm">{failed ? "Could not be checked just now" : note}</p>
        </>
      )}
    </div>
  );
}

/** Loads once, and again (keeping the old figure on screen) each time `refreshKey` moves. */
function useCheck(load, refreshKey) {
  const [state, setState] = useState({ loading: true, failed: false, data: null });
  useEffect(() => {
    let live = true;
    load(refreshKey > 0).then((data) => live && setState({ loading: false, failed: !data, data }))
      .catch(() => live && setState((s) => ({ loading: false, failed: !s.data, data: s.data })));
    return () => { live = false; };
  }, [refreshKey]); // eslint-disable-line react-hooks/exhaustive-deps
  return state;
}

const AWAITING = [["awaiting_signature", "to sign"], ["awaiting_acknowledgement", "to read"], ["awaiting_upload", "to fill in"]];

export default function SettingsKpiCards({ refreshKey = 0 }) {
  const gaps = useCheck(() => getSettingsGaps(), refreshKey);
  const board = useCheck(() => Promise.all([getPackageStatusBoard(true), getOnboardingDocuments()])
    .then(([status, docs]) => status && Array.isArray(docs) && { totals: status.totals || {}, docs }), refreshKey);

  const g = gaps.data || {};
  const items = [...(g.fields || []), ...(g.links || [])];
  const missing = names(items.map((i) => (i.meaning || i.title || i.label || "").replace(/ \(image\)$/, "")), 1);
  const total = g.documents_total || 0;
  const ready = g.documents_ready || 0;

  const files = (board.data?.docs || []).filter(isSentToHire);
  const n = (k) => files.filter((d) => d.board_state === k).length;
  const sent = files.length;
  const all = sent + (board.data?.totals.not_sent || 0);         // with the documents still to be sent to these new hires
  const waiting = AWAITING.reduce((sum, [k]) => sum + n(k), 0);
  const done = files.filter((d) => ["completed", "available"].includes(d.board_state || d.status)).length;
  const reached = new Set(files.map((d) => d.onboarding_new_hire_id)).size;
  const review = (board.data?.docs || []).filter((d) => d.status === "pending").length;
  return (
    <section aria-label="Onboarding documents at a glance" className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
      <KpiCard color="bg-blue-700" icon={FileCheck2} label="Ready to send" {...gaps} value={ready} of={total} percent={share(ready, total)}
        note={!total ? "No documents yet" : items.length ? `Missing: ${missing}` : "All documents are ready"}
        action={items.length > 0 && (
          <a href="#missing-details" className="inline-flex shrink-0 items-center gap-1 rounded-lg bg-white px-3 py-1.5 font-semibold text-blue-700 hover:bg-blue-50 focus:outline-none focus-visible:ring-4 focus-visible:ring-white/50">
            Fill in<ArrowRight className="h-4 w-4" aria-hidden="true" />
          </a>
        )} />
      <KpiCard color="bg-violet-700" icon={Send} label="Sent to new hires" {...board} value={sent} of={all ? `${all} documents` : undefined} percent={share(sent, all)}
        note={sent ? `To ${count(reached, "new hire")}` : "Nothing sent yet"} />
      <KpiCard color="bg-orange-700" icon={PenLine} label="Waiting for new hires" {...board} value={waiting} of={sent ? `${sent} sent` : undefined} percent={share(waiting, sent)}
        note={waiting ? AWAITING.filter(([k]) => n(k)).map(([k, w]) => `${n(k)} ${w}`).join(", ") : "Nothing is waiting"} />
      <KpiCard color="bg-emerald-700" icon={CheckCircle2} label="Completed" {...board} value={done} of={sent ? `${sent} sent` : undefined} percent={share(done, sent)}
        note={review ? `${review} for you to review` : sent ? `${share(done, sent)}% of the documents sent` : "Signed and finished documents show here"} />
    </section>
  );
}
