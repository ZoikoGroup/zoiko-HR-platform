/*
 * Onboarding Checklists: the status of the onboarding documents for every new hire, and nothing else (2026-11-17, at the
 * organisation's request). One request (GET /hr/onboarding/package/status) returns every hire's documents; a hire's row opens
 * their New Hires panel, where the documents are sent, reviewed and downloaded.
 *
 * 2026-12-01: rebuilt for clarity.
 * - The layout follows the room the board actually has (a container query), not the screen: with the sidebar open a laptop
 *   gets the cards, not a squeezed 10-column grid.
 * - Each hire says what happens next ("2 need your attention", "Waiting on the new hire for 3", "All documents done").
 * - Cards fold their documents away (most urgent first) instead of listing all of them for every hire.
 * - "Documents completed" counts only the documents each hire actually gets (not those outside their package).
 */
import { useCallback, useEffect, useMemo, useState } from "react";
import { NavLink } from "react-router-dom";
import {
  AlertCircle, CheckCircle2, ChevronDown, ChevronRight, Circle, ClipboardCheck, Eye, FileSearch, Info, Loader2, PenLine, RefreshCw,
  RotateCcw, Send, Upload, XCircle,
} from "lucide-react";
import { getPackageStatusBoard } from "../../../service/hrService";
import { formatDate } from "../../../utils/dateTime";
import { Card, EmptyState, FilterSelect, PersonCell, SearchInput, SecondaryButton, StatusPill } from "../recruitment/ui";
import KpiBox from "../../../components/ui/KpiBox";
import OnboardingLayout from "./OnboardingLayout";
import useLiveRefresh from "../../../utils/useLiveRefresh";

// what each state means for HR, and how it looks (states: onboarding_package.BOARD_STATES on the server)
const STATES = {
  not_sent: { label: "Not sent", tone: "gray", icon: Circle, cell: "bg-gray-50 text-gray-400 ring-gray-200" },
  awaiting_signature: { label: "Awaiting signature", tone: "amber", icon: PenLine, cell: "bg-amber-50 text-amber-600 ring-amber-200" },
  awaiting_acknowledgement: { label: "Awaiting acknowledgement", tone: "amber", icon: Eye, cell: "bg-amber-50 text-amber-600 ring-amber-200" },
  awaiting_upload: { label: "Awaiting the filled form", tone: "amber", icon: Upload, cell: "bg-amber-50 text-amber-600 ring-amber-200" },
  needs_review: { label: "Needs your review", tone: "blue", icon: FileSearch, cell: "bg-blue-50 text-blue-600 ring-blue-200" },
  completed: { label: "Completed", tone: "green", icon: CheckCircle2, cell: "bg-emerald-50 text-emerald-600 ring-emerald-200" },
  available: { label: "Shared (no action needed)", tone: "teal", icon: Info, cell: "bg-teal-50 text-teal-600 ring-teal-200" },
  declined: { label: "Declined or expired", tone: "red", icon: XCircle, cell: "bg-rose-50 text-rose-600 ring-rose-200" },
  rejected: { label: "Returned to the new hire", tone: "red", icon: RotateCcw, cell: "bg-rose-50 text-rose-600 ring-rose-200" },
  // a document the organisation does not send to this hire's engagement profile
  not_included: { label: "Not in this hire's package", tone: "gray", icon: Circle, cell: "bg-white text-gray-300 ring-gray-100" },
};
const WAITING = ["awaiting_signature", "awaiting_acknowledgement", "awaiting_upload"];
const ATTENTION = ["needs_review", "declined", "rejected"];
const DONE = ["completed", "available"];
const STAGE_LABEL = { offer_sent: "Offer sent", offer_accepted: "Offer accepted", pre_joining: "Pre-joining", in_progress: "In progress",
  completed: "Completed" };

const stateOf = (s) => STATES[s] || STATES.not_sent;
const sum = (counts, keys) => keys.reduce((n, k) => n + (counts?.[k] || 0), 0);
const hireLink = (id) => `/zoiko-hr/onboarding/new-hires?open=${id}`;
const linesOf = (h) => [h.position, h.joining_date ? `Joins ${formatDate(h.joining_date)}` : null].filter(Boolean);
/** Files waiting for HR's review, uploads included – the number the Documents page shows (HR Admin BUG-29). */
const toReview = (x, counts) => Math.max(x?.to_review || 0, counts?.needs_review || 0);
const returned = (counts) => sum(counts, ["declined", "rejected"]);

/** The documents this hire actually gets (documents outside their package don't count). */
const totalOf = (h, documents) => {
  if (typeof h.total === "number") return h.total;
  const own = Object.values(h.documents || {}).filter((d) => d?.state !== "not_included").length;
  return own || documents.length;
};
const groupsOf = (h) => ({ attention: toReview(h, h.counts) + returned(h.counts), waiting: sum(h.counts, WAITING), notSent: h.counts?.not_sent || 0 });

/** The one line that says what happens next for a hire. */
function nextStep(h, total) {
  const g = groupsOf(h);
  if (g.attention) return { tone: "text-rose-600 dark:text-rose-300", text: `${g.attention} need${g.attention === 1 ? "s" : ""} your attention` };
  if (g.notSent) return { tone: "text-gray-500 dark:text-slate-400", text: `${g.notSent} not sent yet` };
  if (g.waiting) return { tone: "text-amber-600 dark:text-amber-300", text: `Waiting on the new hire for ${g.waiting}` };
  if (total && (h.done || 0) >= total) return { tone: "text-emerald-600 dark:text-emerald-300", text: "All documents done" };
  return null;
}

/** One document's state as a small square (grid) with its name and state for screen readers and the tooltip. */
function StateCell({ title, state }) {
  const s = stateOf(state);
  const Icon = s.icon;
  return (
    <span title={`${title}: ${s.label}`} aria-label={`${title}: ${s.label}`} role="img"
      className={`inline-flex h-8 w-8 items-center justify-center rounded-lg ring-1 ring-inset ${s.cell}`}>
      <Icon className="h-4 w-4" aria-hidden="true" />
    </span>
  );
}

function Progress({ done, total }) {
  const pct = total ? Math.round(((done || 0) / total) * 100) : 0;
  return (
    <div className="flex items-center gap-2" title={`${done || 0} of ${total} documents done`}>
      <div className="h-1.5 w-16 overflow-hidden rounded-full bg-gray-100 dark:bg-slate-700" aria-hidden="true">
        <div className={`h-full rounded-full ${pct === 100 ? "bg-emerald-500" : "bg-blue-500"}`} style={{ width: `${pct}%` }} />
      </div>
      <span className="whitespace-nowrap text-xs font-semibold text-gray-700 dark:text-slate-200">{done || 0}/{total}</span>
    </div>
  );
}

function OpenLink({ id, name }) {
  return (
    <NavLink to={hireLink(id)} aria-label={`Open ${name || "new hire"}`}
      className="inline-flex items-center gap-1 whitespace-nowrap rounded-lg border border-gray-200 bg-white px-2.5 py-1.5 text-xs font-semibold text-blue-700 shadow-2xs transition hover:border-blue-300 hover:bg-blue-50 dark:border-slate-600 dark:bg-slate-800 dark:text-blue-300">
      Open <ChevronRight className="h-3.5 w-3.5" aria-hidden="true" />
    </NavLink>
  );
}

export default function OnboardingChecklists() {
  const [board, setBoard] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [search, setSearch] = useState("");
  const [scope, setScope] = useState("");             // "" = hires still onboarding, "all" = with completed ones
  const [stateFilter, setStateFilter] = useState("");

  // `quiet`: a background refresh (focus, every 30 s, after an action) keeps the board on screen and its last error
  const load = useCallback((quiet = false) => {
    if (!quiet) { setLoading(true); setError(""); }
    return getPackageStatusBoard(scope === "all")
      .then((data) => { setBoard(data || { documents: [], hires: [], totals: {} }); setError(""); })
      .catch((e) => { if (!quiet) setError(e?.message || "The document status could not be loaded."); })
      .finally(() => { if (!quiet) setLoading(false); });
  }, [scope]);
  useEffect(() => { load(); }, [load]);
  // submissions, reviews and signatures happen elsewhere (the portal, Documents): follow them without a manual refresh
  useLiveRefresh(() => load(true), 30000);

  const documents = useMemo(() => board?.documents || [], [board]);
  const allHires = useMemo(() => board?.hires || [], [board]);
  const matches = useCallback((h, filter) => {
    const g = groupsOf(h);
    if (filter === "waiting") return g.waiting > 0;
    if (filter === "attention") return g.attention > 0;
    if (filter === "not_sent") return g.notSent > 0;
    if (filter === "done") { const t = totalOf(h, documents); return t > 0 && (h.done || 0) >= t; }
    return true;
  }, [documents]);
  const hires = useMemo(() => {
    const q = search.trim().toLowerCase();
    return allHires.filter((h) => (!q || `${h.candidate_name || ""} ${h.position || ""}`.toLowerCase().includes(q)) && matches(h, stateFilter));
  }, [allHires, search, stateFilter, matches]);
  const filterCount = (f) => allHires.filter((h) => matches(h, f)).length;

  const totals = board?.totals || {};
  const all = allHires.reduce((n, h) => n + totalOf(h, documents), 0);
  const doneAll = allHires.reduce((n, h) => n + (h.done || 0), 0);
  const kpiLoading = loading && !board;
  const hireWord = `${allHires.length} new hire${allHires.length === 1 ? "" : "s"}`;

  return (
    <OnboardingLayout title="Onboarding Checklists" subtitle="Where every new hire's onboarding documents stand, and what needs you next."
      actions={<SecondaryButton icon={RefreshCw} onClick={() => load()} disabled={loading}>Refresh</SecondaryButton>}>
      <div className="space-y-5">
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4">
          <KpiBox label="Documents completed" icon={CheckCircle2} tone="green" loading={kpiLoading}
            value={`${all ? Math.round((doneAll / all) * 100) : 0}%`} hint={`${doneAll} of ${all} documents · ${hireWord}`} />
          <KpiBox label="Waiting on new hires" icon={Send} tone="amber" loading={kpiLoading} value={sum(totals, WAITING)}
            hint="Sent to sign, acknowledge or fill in" />
          <KpiBox label="Needs your attention" icon={AlertCircle} tone="red" loading={kpiLoading} value={toReview(totals, totals) + returned(totals)}
            hint={`${toReview(totals, totals)} to review, ${returned(totals)} declined or returned`} />
          <KpiBox label="Not sent yet" icon={Circle} tone="slate" loading={kpiLoading} value={totals.not_sent || 0}
            hint="Send them from the hire's panel" />
        </div>

        <Card bodyClass="p-0">
          <div className="flex flex-col gap-3 border-b border-gray-100 p-4 sm:flex-row sm:flex-wrap sm:items-end dark:border-slate-700">
            <div className="min-w-0 flex-1 sm:min-w-[240px]">
              <SearchInput value={search} onChange={setSearch} placeholder="Search by name or position…" label="Search new hires" />
            </div>
            <div className="grid grid-cols-1 gap-3 min-[420px]:grid-cols-2 sm:flex">
              <FilterSelect label="Document status" value={stateFilter} onChange={setStateFilter} allLabel={`Any status (${allHires.length})`} options={[
                { value: "attention", label: `Needs your attention (${filterCount("attention")})` },
                { value: "waiting", label: `Waiting on the new hire (${filterCount("waiting")})` },
                { value: "not_sent", label: `Some not sent (${filterCount("not_sent")})` },
                { value: "done", label: `All done (${filterCount("done")})` }]} />
              <FilterSelect label="New hires" value={scope} onChange={setScope} allLabel="Still onboarding"
                options={[{ value: "all", label: "Include completed" }]} />
            </div>
          </div>

          {error ? (
            <div role="alert" className="m-4 flex flex-wrap items-center gap-3 rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-700">
              <AlertCircle className="h-4 w-4 shrink-0" aria-hidden="true" />
              <span className="min-w-0 flex-1 break-words">{error}</span>
              <button type="button" onClick={() => load()} className="font-semibold underline">Retry</button>
            </div>
          ) : loading && !board ? (
            <div className="flex items-center justify-center gap-2 py-16 text-sm text-gray-500">
              <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" /> Loading document status…
            </div>
          ) : hires.length === 0 ? (
            <EmptyState icon={ClipboardCheck} title={allHires.length ? "No new hire matches" : "No new hires being onboarded"}>
              {allHires.length ? "Try another search or filter." : "New hires appear here once they are added under New Hires."}
            </EmptyState>
          ) : (
            // the grid needs room for every document column: chosen by the space this card has, not the screen width
            <div className="@container">
              <div className="hidden overflow-x-auto @[980px]:block">
                <table className="w-full table-fixed text-sm">
                  <colgroup>
                    <col className="w-[270px]" />
                    {documents.map((d) => <col key={d.category} />)}
                    <col className="w-[104px]" />
                    <col className="w-[88px]" />
                  </colgroup>
                  <thead>
                    <tr className="border-b border-gray-100 bg-gray-50/70 text-left align-bottom text-[11px] font-semibold uppercase tracking-wide text-gray-500 dark:border-slate-700 dark:bg-slate-800/60 dark:text-slate-400">
                      <th scope="col" className="sticky left-0 z-10 bg-gray-50 px-4 py-3 dark:bg-slate-800">New hire</th>
                      {documents.map((d, i) => (
                        <th key={d.category} scope="col" className="px-1 py-3 text-center font-medium normal-case tracking-normal" title={`${d.title} · ${d.mode_label}`}>
                          <span className="mx-auto mb-1 grid h-5 w-5 place-items-center rounded-full bg-gray-200/70 text-[10px] font-bold text-gray-600 dark:bg-slate-700 dark:text-slate-300">{i + 1}</span>
                          <span className="line-clamp-2 break-words text-[10.5px] leading-tight text-gray-600 dark:text-slate-300">{d.title}</span>
                        </th>
                      ))}
                      <th scope="col" className="px-3 py-3">Done</th>
                      <th scope="col" className="px-3 py-3"><span className="sr-only">Open</span></th>
                    </tr>
                  </thead>
                  <tbody>
                    {hires.map((h) => {
                      const total = totalOf(h, documents);
                      const next = nextStep(h, total);
                      return (
                        <tr key={h.new_hire_id} className="group border-b border-gray-100 last:border-0 hover:bg-blue-50/40 dark:border-slate-700 dark:hover:bg-slate-800/50">
                          <th scope="row" className="sticky left-0 z-10 bg-white px-4 py-3 text-left font-normal group-hover:bg-blue-50 dark:bg-[#1e293b] dark:group-hover:bg-slate-800">
                            <NavLink to={hireLink(h.new_hire_id)} className="block rounded-lg focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-300">
                              <PersonCell name={h.candidate_name} lines={linesOf(h)} />
                            </NavLink>
                            <div className="mt-1.5 flex flex-wrap items-center gap-1.5 pl-11">
                              {STAGE_LABEL[h.status] && (
                                <span className="rounded-md bg-gray-100 px-1.5 py-0.5 text-[10.5px] font-semibold text-gray-600 dark:bg-slate-700 dark:text-slate-300">{STAGE_LABEL[h.status]}</span>
                              )}
                              {next && <span className={`text-[11px] font-semibold ${next.tone}`}>{next.text}</span>}
                            </div>
                          </th>
                          {documents.map((d) => (
                            <td key={d.category} className="px-1 py-3 text-center">
                              <StateCell title={d.title} state={h.documents?.[d.category]?.state} />
                            </td>
                          ))}
                          <td className="px-3 py-3"><Progress done={h.done} total={total} /></td>
                          <td className="px-3 py-3 text-right"><OpenLink id={h.new_hire_id} name={h.candidate_name} /></td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>

              {/* narrower: one card per new hire; the documents fold out, the ones that need something listed first */}
              <ul className="divide-y divide-gray-100 @[980px]:hidden dark:divide-slate-700">
                {hires.map((h) => {
                  const total = totalOf(h, documents);
                  const next = nextStep(h, total);
                  const g = groupsOf(h);
                  const rank = (st) => (ATTENTION.includes(st) ? 0 : st === "not_sent" ? 1 : WAITING.includes(st) ? 2 : DONE.includes(st) ? 3 : 4);
                  const docs = documents.map((d, i) => ({ ...d, n: i + 1, state: h.documents?.[d.category]?.state || "not_sent" }))
                    .sort((a, b) => rank(a.state) - rank(b.state) || a.n - b.n);
                  return (
                    <li key={h.new_hire_id} className="space-y-3 p-4">
                      <NavLink to={hireLink(h.new_hire_id)} className="block rounded-lg focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-300">
                        <PersonCell name={h.candidate_name} lines={linesOf(h)} />
                      </NavLink>
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <div className="flex flex-wrap items-center gap-2">
                          {STAGE_LABEL[h.status] && <StatusPill tone="gray">{STAGE_LABEL[h.status]}</StatusPill>}
                          <Progress done={h.done} total={total} />
                        </div>
                        <OpenLink id={h.new_hire_id} name={h.candidate_name} />
                      </div>
                      {next && <p className={`text-xs font-semibold ${next.tone}`}>{next.text}</p>}
                      <div className="flex flex-wrap gap-1.5 text-[11px] font-semibold">
                        {g.attention > 0 && <span className="rounded-full bg-rose-50 px-2 py-0.5 text-rose-700 ring-1 ring-inset ring-rose-200">{g.attention} attention</span>}
                        {g.waiting > 0 && <span className="rounded-full bg-amber-50 px-2 py-0.5 text-amber-700 ring-1 ring-inset ring-amber-200">{g.waiting} waiting</span>}
                        {g.notSent > 0 && <span className="rounded-full bg-gray-50 px-2 py-0.5 text-gray-600 ring-1 ring-inset ring-gray-200">{g.notSent} not sent</span>}
                        {(h.done || 0) > 0 && <span className="rounded-full bg-emerald-50 px-2 py-0.5 text-emerald-700 ring-1 ring-inset ring-emerald-200">{h.done} done</span>}
                      </div>
                      <details className="group/docs rounded-xl border border-gray-100 dark:border-slate-700">
                        <summary className="flex cursor-pointer list-none items-center justify-between gap-2 rounded-xl px-3 py-2 text-xs font-semibold text-gray-700 hover:bg-gray-50 dark:text-slate-200 dark:hover:bg-slate-800 [&::-webkit-details-marker]:hidden">
                          Show the {documents.length} documents
                          <ChevronDown className="h-4 w-4 transition-transform group-open/docs:rotate-180" aria-hidden="true" />
                        </summary>
                        <ol className="divide-y divide-gray-100 border-t border-gray-100 dark:divide-slate-700 dark:border-slate-700">
                          {docs.map((d) => {
                            const st = stateOf(d.state);
                            const Icon = st.icon;
                            return (
                              <li key={d.category} className="flex items-start gap-2.5 px-3 py-2">
                                <span role="img" aria-label={`${d.title}: ${st.label}`}
                                  className={`mt-0.5 inline-flex h-6 w-6 shrink-0 items-center justify-center rounded-md ring-1 ring-inset ${st.cell}`}>
                                  <Icon className="h-3.5 w-3.5" aria-hidden="true" />
                                </span>
                                <span className="min-w-0 flex-1">
                                  <span className="block break-words text-sm text-gray-800 dark:text-slate-100">{d.n}. {d.title}</span>
                                  <span className="block text-xs text-gray-500 dark:text-slate-400">{st.label}</span>
                                </span>
                              </li>
                            );
                          })}
                        </ol>
                      </details>
                    </li>
                  );
                })}
              </ul>
            </div>
          )}
        </Card>

        {/* what the squares mean */}
        <section aria-label="Legend" className="rounded-2xl border border-gray-100 bg-white p-4 dark:border-slate-700 dark:bg-[#1e293b]">
          <p className="mb-3 text-xs font-semibold uppercase tracking-wide text-gray-500 dark:text-slate-400">What the squares mean</p>
          <div className="grid grid-cols-1 gap-x-4 gap-y-2 text-xs text-gray-600 sm:grid-cols-2 lg:grid-cols-3 2xl:grid-cols-5 dark:text-slate-300">
            {Object.entries(STATES).map(([key, s]) => {
              const Icon = s.icon;
              return (
                <span key={key} className="inline-flex items-center gap-2">
                  <span className={`inline-flex h-5 w-5 shrink-0 items-center justify-center rounded-md ring-1 ring-inset ${s.cell}`}><Icon className="h-3 w-3" aria-hidden="true" /></span>
                  {s.label}
                </span>
              );
            })}
          </div>
          <p className="mt-3 text-xs text-gray-500 dark:text-slate-400">Select a new hire, or Open, to send, review or download their documents.</p>
        </section>
      </div>
    </OnboardingLayout>
  );
}
