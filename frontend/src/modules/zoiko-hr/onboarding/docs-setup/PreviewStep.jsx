// Step 2: everything we made of the uploaded files, in one place. While the analysis runs it shows the progress; then
//   Documents             each file: preview, convert to one of your documents, edit the wording
//   Details found         the company settings read from the files: edit, reject, or add one that is missing
//   Documents to collect  what new hires are asked to upload
import { useState } from "react";
import { FileText, FolderInput, ListChecks } from "lucide-react";
import { getDocsSetupSession } from "../../../../service/docsSetupService";
import AnalyseStep from "./AnalyseStep";
import MappingStep from "./MappingStep";
import PackageFormsStep from "./PackageFormsStep";
import ReviewStep, { REVIEW_TARGETS } from "./ReviewStep";

const TABS = [["documents", "Documents", FileText], ["details", "Details found", ListChecks], ["collect", "Documents to collect", FolderInput]];

export default function PreviewStep({ session, onSession, dirty, mayLeave }) {
  const [tab, setTab] = useState((session.unresolved_conflicts || []).length ? "details" : "documents");
  if (session.status === "analysing" || session.status === "failed") return <AnalyseStep session={session} onSession={onSession} />;

  const counts = session.counts || {};
  const total = { documents: (session.files || []).length, collect: counts.request_category?.total || 0,
    details: [...REVIEW_TARGETS].reduce((n, t) => n + (counts[t]?.total || 0), 0) };
  const check = [...REVIEW_TARGETS].reduce((n, t) => n + (counts[t]?.pending || 0), 0) + (session.unresolved_conflicts || []).length;
  const open = (id) => {
    if (id === tab || !mayLeave()) return;
    setTab(id);
    getDocsSetupSession(session.id).then(onSession).catch(() => {});      // the numbers on the tabs follow the decisions made
  };
  const onKey = (e) => {
    const move = { ArrowRight: 1, ArrowLeft: -1 }[e.key];
    if (!move) return;
    const next = TABS[(TABS.findIndex(([id]) => id === tab) + move + TABS.length) % TABS.length][0];
    open(next);
    document.getElementById(`ds-tab-${next}`)?.focus();
  };
  return (
    <div className="space-y-5">
      <p className="text-sm text-gray-600">Your documents are ready to check. Change anything you like; nothing is used until you release it in the next step.</p>
      <div role="tablist" aria-label="What to check" onKeyDown={onKey} className="zhr-tabs-scroll flex gap-1 overflow-x-auto border-b border-gray-200">
        {TABS.map(([id, label, Icon]) => (
          <button key={id} id={`ds-tab-${id}`} type="button" role="tab" aria-selected={tab === id} aria-controls="ds-panel" tabIndex={tab === id ? 0 : -1}
            onClick={() => open(id)}
            className={`-mb-px inline-flex shrink-0 items-center gap-2 whitespace-nowrap border-b-2 px-3 py-2.5 text-sm font-medium focus:outline-none focus-visible:bg-blue-50 ${
              tab === id ? "border-blue-600 text-blue-700" : "border-transparent text-gray-600 hover:text-gray-900"}`}>
            <Icon className="h-4 w-4" aria-hidden="true" />{label}
            <span className="rounded-full bg-gray-100 px-2 py-0.5 text-xs text-gray-700">{total[id]}</span>
            {id === "details" && check > 0 && <span className="rounded-full bg-amber-100 px-2 py-0.5 text-xs font-semibold text-amber-900">{check} to check</span>}
          </button>
        ))}
      </div>
      <div role="tabpanel" id="ds-panel" aria-labelledby={`ds-tab-${tab}`}>
        {tab === "documents" && <MappingStep session={session} onSession={onSession} dirty={dirty} mayLeave={mayLeave} />}
        {tab === "details" && <ReviewStep session={session} onSession={onSession} />}
        {tab === "collect" && <PackageFormsStep session={session} />}
      </div>
    </div>
  );
}
