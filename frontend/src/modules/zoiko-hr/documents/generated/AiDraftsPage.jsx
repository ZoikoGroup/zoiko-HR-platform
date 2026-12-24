// D9 AI-assisted drafts (Category A only): HR asks the Copilot for a first draft, reviews it, and someone else approves it.
// The Copilot never issues, sends or signs: an approved draft is handed to Generated documents, which keeps its own steps.
// Every view carries the label "AI-ASSISTED DRAFT — NOT APPROVED FOR ISSUE".
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { AlertTriangle, CheckCircle2, ClipboardCheck, FilePlus2, Scale, History, Inbox, RefreshCw, Search, Send, ShieldAlert, Sparkles, User, X, XCircle } from "lucide-react";
import HRPage from "../../../../components/HRPage";
import SandboxedHtmlPreview from "../../../../components/documents/SandboxedHtmlPreview";
import {
  cancelDraft, createDraft, decideDraft, draftErrorText, handoffReasonText, editDraft, failureText, getDraft, getDraftRevisions,
  getDraftingCapabilities, getOnboardingSetup, getReviewSettings, handoffDraft, listDrafts, ONBOARDING_SETUP_REASONS,
  ONBOARDING_SETUP_TYPES, runOnboardingSetup, saveReviewSettings, submitDraft,
} from "../../../../service/copilotDraftsService";
import { useAuth } from "../../../../context/AuthContext";
import { Card, EmployeePicker, ErrorBanner, PrimaryButton, SecondaryButton, Toast, fmtDate, fmtDateTime, inputCls, useToast } from "./docUi";

const STATE_TEXT = {
  requested: "Requested", generating: "Preparing", draft: "Draft", in_review: "In review",
  approved_for_handoff: "Approved for handoff", rejected: "Rejected", failed: "Failed", canceled: "Cancelled", expired: "Expired",
};
const STATE_TONE = {
  draft: "bg-slate-100 text-slate-700", in_review: "bg-amber-100 text-amber-800",
  approved_for_handoff: "bg-emerald-100 text-emerald-800", rejected: "bg-rose-100 text-rose-800",
  failed: "bg-rose-100 text-rose-800", canceled: "bg-gray-100 text-gray-500", expired: "bg-gray-100 text-gray-500",
};
const LIVE = ["draft", "in_review", "approved_for_handoff"];
const REJECT_REASONS = [
  ["inaccurate", "Inaccurate"], ["missing_information", "Missing information"], ["tone", "Tone or wording"],
  ["out_of_scope", "Out of scope"], ["not_needed", "No longer needed"], ["other", "Other"],
];
// why drafting is off, by the capabilities reason code (backend drafting/policy.denial, checked in this order)
const OFF_REASONS = {
  DRAFTING_SWITCHED_OFF: "AI-assisted drafting has been switched off (\"Disable AI-assisted drafts\" under Copilot → Operational controls, or by the platform). Existing drafts are kept.",
  DRAFTING_NOT_RELEASED: "AI-assisted drafting has not been released on this server yet. Ask your platform administrator to release it.",
  DRAFTING_NOT_ENABLED: "Your organization has not turned on AI-assisted drafting. An admin can turn it on under Copilot → Operational controls.",
  ROLE_NOT_PERMITTED: "Only HR admins and organization admins can use AI-assisted drafting.",
};
const SLOT_LABEL =(s) => s.replace(/_/g, " ").replace(/^\w/, (c) => c.toUpperCase());
const newKey = () => (globalThis.crypto?.randomUUID ? globalThis.crypto.randomUUID() : `${Date.now()}-${Math.random()}`);

// What happens next with this draft, in one sentence for the person looking at it
export function nextStep(d, mine) {
  switch (d.state) {
    case "requested": case "generating": return "The Copilot is preparing this draft. Refresh in a moment.";
    case "draft": return "Check every fact and the wording, edit if needed, then submit it for review.";
    case "in_review":
      if (d.review?.needs === "legal") {
        return d.can_review ? "One approval is in. Waiting for your Legal review: approve it or reject it with a reason."
                            : "One approval is in. Waiting for a Legal reviewer to approve it.";
      }
      if (d.review?.needs === "second") {
        return d.can_review ? "Legal has approved. Waiting for your review as the second approver."
                            : "Legal has approved. Waiting for a second reviewer.";
      }
      if (d.can_review) return "Waiting for your review: approve it or reject it with a reason.";
      return mine ? "Waiting for another HR reviewer. You asked for this draft, so someone else approves it."
                  : "Waiting for an HR reviewer who did not edit this revision.";
    case "approved_for_handoff":
      return d.handoff ? "Handed off to Generated documents, where it is approved and issued."
                       : "Approved. Hand it off to Generated documents to issue it there.";
    case "rejected": return "Rejected. Prepare a new draft if it is still needed.";
    case "failed": return "This draft could not be prepared.";
    case "canceled": return "Cancelled.";
    case "expired": return "Expired without being finished.";
    default: return "";
  }
}

// the list's tabs: which drafts each one shows
const OPEN_STATES = ["requested", "generating", "draft", "in_review", "approved_for_handoff"];
export const FILTERS = [
  { key: "open", label: "Open", match: (d) => OPEN_STATES.includes(d.state) && !d.handoff },
  { key: "review", label: "Needs your review", match: (d) => d.can_review },
  { key: "approved", label: "Approved", match: (d) => d.state === "approved_for_handoff" },
  { key: "closed", label: "Closed", match: (d) => ["rejected", "failed", "canceled", "expired"].includes(d.state) || !!d.handoff },
  { key: "all", label: "All", match: () => true },
];

export function filterDrafts(drafts, key, query) {
  const f = FILTERS.find((x) => x.key === key) || FILTERS[0];
  const q = (query || "").trim().toLowerCase();
  return drafts.filter((d) => f.match(d) && (!q || `${d.title} ${d.subject_name || ""} ${d.requester_name || ""} #${d.id}`
    .toLowerCase().includes(q)));
}

function StateChip({ state }) {
  return (
    <span className={`inline-flex rounded-full px-2 py-0.5 text-xs font-semibold ${STATE_TONE[state] || "bg-slate-100 text-slate-700"}`}>
      {STATE_TEXT[state] || state}
    </span>
  );
}

export function DraftLabel({ label, detail }) {
  return (
    <div role="note" className="flex gap-2 rounded-xl border border-amber-300 bg-amber-50 p-3 text-sm text-amber-900 dark:border-amber-700 dark:bg-amber-950/40 dark:text-amber-200">
      <ShieldAlert className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
      <p><strong>{label}</strong> {detail}</p>
    </div>
  );
}

function NewDraftForm({ types, onCreated, onError }) {
  const [typeId, setTypeId] = useState(types[0]?.type_id || "");
  const [person, setPerson] = useState({});
  const [purpose, setPurpose] = useState("");
  const [instructions, setInstructions] = useState("");
  const [busy, setBusy] = useState(false);
  const [key, setKey] = useState(newKey);
  const type = types.find((t) => t.type_id === typeId);
  const subjectId = Number(Object.keys(person)[0]) || null;

  const submit = async (e) => {
    e.preventDefault();
    setBusy(true);
    try {
      const d = await createDraft({
        type_id: typeId, subject_employee_id: type?.needs_subject ? subjectId : null,
        purpose: purpose.trim() || null, instructions: instructions.trim() || null, locale: "en",
      }, key);
      setPurpose(""); setInstructions(""); setPerson({}); setKey(newKey());
      onCreated(d);
    } catch (err) {
      onError(err);
    } finally {
      setBusy(false);
    }
  };

  return (
    <form onSubmit={submit} className="space-y-3">
      <label className="block text-sm font-medium text-gray-700 dark:text-gray-200">
        Document type
        <select value={typeId} onChange={(e) => { setTypeId(e.target.value); setKey(newKey()); }} className={`${inputCls} mt-1`}>
          {types.map((t) => <option key={t.type_id} value={t.type_id}>{t.title}</option>)}
        </select>
      </label>
      {type?.needs_subject && (
        <div>
          <p className="text-sm font-medium text-gray-700 dark:text-gray-200">Employee</p>
          <p className="text-xs text-gray-500">Names, job title and dates come from the employee record, never from the AI.</p>
          <div className="mt-1">
            <EmployeePicker
              idPrefix="ai-draft-emp"
              value={person}
              onChange={(v) => {
                const added = Object.keys(v).find((id) => person[id] === undefined);
                setPerson(added ? { [added]: v[added] } : v);
              }}
            />
          </div>
        </div>
      )}
      <label className="block text-sm font-medium text-gray-700 dark:text-gray-200">
        Purpose
        <input value={purpose} onChange={(e) => setPurpose(e.target.value)} maxLength={500} className={`${inputCls} mt-1`}
               placeholder="For example: requested by the employee for a bank" />
      </label>
      <label className="block text-sm font-medium text-gray-700 dark:text-gray-200">
        Instructions (optional)
        <textarea value={instructions} onChange={(e) => setInstructions(e.target.value)} maxLength={2000} rows={3}
                  className={`${inputCls} mt-1`} placeholder="Anything the text should cover. No pay, terms or judgments about anyone." />
      </label>
      <PrimaryButton type="submit" loading={busy} icon={FilePlus2} disabled={!typeId || (type?.needs_subject && !subjectId)}>
        Prepare draft
      </PrimaryButton>
    </form>
  );
}

const SETUP_STATE = { released: "Released", ready_from_starter: "Ready to release", needs_wording: "Needs your own wording", unavailable: "Not available" };

// Shown when an approved welcome letter / checklist cannot be handed off because the template is not released for the
// employee's country. An organization admin releases the unchanged starters here by typing their name (the same attestation
// as "Set up offer letters"); HR admins are told who can do it.
export function OnboardingSetup({ country, onDone, onError }) {
  const [open, setOpen] = useState(false);
  const [info, setInfo] = useState(null);
  const [accepted, setAccepted] = useState(false);
  const [name, setName] = useState("");
  const [busy, setBusy] = useState(false);

  const load = async () => {
    setOpen(true);
    try { setInfo(await getOnboardingSetup(country)); } catch (err) { onError(err); setOpen(false); }
  };
  const release = async () => {
    setBusy(true);
    try {
      await runOnboardingSetup({ country: info.country, attestation_accepted: accepted, signed_name: name });
      setOpen(false);
      onDone();
    } catch (err) {
      onError(err);
    } finally {
      setBusy(false);
    }
  };

  if (!open) {
    return <SecondaryButton icon={FilePlus2} onClick={load}>Set up onboarding documents{country ? ` for ${country}` : ""}</SecondaryButton>;
  }
  if (!info) return <p className="text-sm text-gray-500">Loading…</p>;
  return (
    <Card title={`Set up onboarding documents${info.country ? ` for ${info.country}` : ""}`}>
      <ul className="mb-3 space-y-1 text-sm">
        {info.templates.map((t) => (
          <li key={t.canonical_id}>{t.title} <span className="text-gray-500">({t.canonical_id}) · {SETUP_STATE[t.state] || t.state}</span></li>
        ))}
      </ul>
      {!info.entity ? (
        <p className="text-sm text-gray-600">Add your employing legal entity first (Recruitment → Offer Management → Set up offer letters).</p>
      ) : !info.can_attest ? (
        <p className="text-sm text-gray-600">An organization admin can release these from the platform's starter wording. Ask one to open this draft and choose "Set up onboarding documents".</p>
      ) : (
        <div className="space-y-2 text-sm">
          <label className="flex items-start gap-2">
            <input type="checkbox" checked={accepted} onChange={(e) => setAccepted(e.target.checked)} className="mt-1" />
            <span>{info.attestation_text}</span>
          </label>
          <label className="block">
            <span className="text-xs text-gray-500">Type your full name ({info.attester_name})</span>
            <input value={name} onChange={(e) => setName(e.target.value)} maxLength={200} className={`${inputCls} mt-1`} />
          </label>
          <PrimaryButton loading={busy} disabled={!accepted || !name.trim()} onClick={release}>Release onboarding documents</PrimaryButton>
        </div>
      )}
    </Card>
  );
}

/**
 * The optional Legal review step, set by an organization admin: the draft types that need a Legal reviewer's approval
 * as well as the usual independent one, and who the Legal reviewers are (active HR admins or organization admins).
 */
export function ReviewSettings({ onSaved, onError, load = getReviewSettings, save = saveReviewSettings }) {
  const [info, setInfo] = useState(null);
  const [types, setTypes] = useState([]);
  const [people, setPeople] = useState([]);
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    let live = true;
    load().then((v) => {
      if (!live) return;
      setInfo(v);
      setTypes(v.types || []);
      setPeople((v.reviewers || []).map((r) => r.id));
    }).catch((err) => onError?.(err));
    return () => { live = false; };
  }, []);  // eslint-disable-line react-hooks/exhaustive-deps
  if (!info) return <p className="text-sm text-gray-500">Loading…</p>;
  const toggle = (list, setList, v) => setList(list.includes(v) ? list.filter((x) => x !== v) : [...list, v]);
  const missingReviewer = types.length > 0 && people.length === 0;
  const submit = async () => {
    setBusy(true);
    try {
      const v = await save(types, people);
      setInfo(v);
      onSaved?.(v);
    } catch (err) { onError?.(err); } finally { setBusy(false); }
  };
  return (
    <div className="space-y-4 text-sm">
      <p className="text-gray-600 dark:text-gray-300">
        For the types you tick, a draft needs two approvals from two different people, and one of them must be a Legal
        reviewer. The person who asked for the draft or last edited it can never approve it.
      </p>
      <fieldset>
        <legend className="mb-1 font-semibold text-slate-800 dark:text-gray-100">Draft types that need Legal review</legend>
        <div className="grid gap-1 sm:grid-cols-2">
          {info.available_types.map((t) => (
            <label key={t.type_id} className="flex items-center gap-2">
              <input type="checkbox" checked={types.includes(t.type_id)} onChange={() => toggle(types, setTypes, t.type_id)} />
              {t.title}
            </label>
          ))}
        </div>
      </fieldset>
      <fieldset>
        <legend className="mb-1 font-semibold text-slate-800 dark:text-gray-100">Legal reviewers</legend>
        {info.candidates.length === 0 ? <p className="text-gray-500">No active HR admins or organization admins.</p> : (
          <div className="grid gap-1 sm:grid-cols-2">
            {info.candidates.map((c) => (
              <label key={c.id} className="flex items-center gap-2">
                <input type="checkbox" checked={people.includes(c.id)} onChange={() => toggle(people, setPeople, c.id)} />
                {c.name || `Employee #${c.id}`}
              </label>
            ))}
          </div>
        )}
      </fieldset>
      {missingReviewer && (
        <p role="alert" className="text-amber-700">Name at least one Legal reviewer, or drafts of these types cannot be approved.</p>
      )}
      <PrimaryButton icon={CheckCircle2} loading={busy} onClick={submit}>Save review settings</PrimaryButton>
    </div>
  );
}

function DraftDetail({ draft, me, onChanged, onError }) {
  const [edits, setEdits] = useState({});
  const [busy, setBusy] = useState("");
  const [reason, setReason] = useState("inaccurate");
  const [note, setNote] = useState("");
  const [history, setHistory] = useState(null);
  const slots = draft.content?.slots || {};
  const dirty = Object.keys(edits).some((k) => edits[k] !== slots[k]);
  const canEdit = LIVE.includes(draft.state);

  useEffect(() => { setEdits({}); setHistory(null); }, [draft.id, draft.revision?.id]);

  const run = async (name, fn) => {
    setBusy(name);
    try {
      onChanged(await fn());
    } catch (err) {
      onError(err);
      if ([409, 412].includes(err?.status)) onChanged(await getDraft(draft.id).catch(() => draft));
    } finally {
      setBusy("");
    }
  };

  const showHistory = async () => {
    try { setHistory(await getDraftRevisions(draft.id)); } catch (err) { onError(err); }
  };

  const mine = draft.requester_id === me?.id;
  return (
    <div className="space-y-4">
      <section className="rounded-xl border border-gray-200 bg-white p-4 dark:border-gray-700 dark:bg-gray-900">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div className="min-w-0">
            <h2 className="text-lg font-semibold text-slate-900 dark:text-white">{draft.title}</h2>
            <p className="mt-0.5 text-sm text-gray-600 dark:text-gray-300">
              {draft.subject_name ? <>For <strong>{draft.subject_name}</strong> · </> : null}
              Asked by {draft.requester_id === me?.id ? "you" : (draft.requester_name || "HR")} · {fmtDateTime(draft.created_at)}
              {draft.revision?.seq ? ` · revision ${draft.revision.seq}` : ""}
            </p>
          </div>
          <StateChip state={draft.state} />
        </div>
        <p className="mt-3 text-sm text-gray-700 dark:text-gray-200">{nextStep(draft, mine)}</p>
        <div className="mt-3 flex flex-wrap gap-2">
          {draft.state === "draft" && (
            <PrimaryButton icon={Send} loading={busy === "submit"} disabled={dirty} onClick={() => run("submit", () => submitDraft(draft))}>
              Submit for review
            </PrimaryButton>
          )}
          {draft.state === "approved_for_handoff" && !draft.handoff && (
            draft.handoff_disabled_reason
              ? <p className="text-sm text-gray-600">{handoffReasonText(draft.handoff_disabled_reason)}</p>
              : (
                <PrimaryButton icon={Send} loading={busy === "handoff"} onClick={() => run("handoff", () => handoffDraft(draft))}>
                  Hand off to Generated documents
                </PrimaryButton>
              )
          )}
          {draft.handoff && (
            <p className="text-sm text-emerald-800">
              Handed off as {draft.handoff.document_number || `document #${draft.handoff.document_id}`}.{" "}
              {!draft.handoff.narrative_included && "The document uses its approved template text; copy reviewed wording across if needed. "}
              <Link className="font-semibold underline" to={`/zoiko-hr/documents/generated?id=${draft.handoff.document_id}`}>Open it</Link>
              {" "}to approve and issue it there.
            </p>
          )}
          {LIVE.includes(draft.state) && !draft.handoff && (
            <SecondaryButton tone="danger" icon={XCircle} loading={busy === "cancel"} onClick={() => run("cancel", () => cancelDraft(draft))}>
              Cancel draft
            </SecondaryButton>
          )}
          {draft.revision && (
            <SecondaryButton icon={History} onClick={showHistory}>Compare revisions</SecondaryButton>
          )}
        </div>
      </section>
      <DraftLabel label={draft.label} detail={draft.label_detail} />
      {draft.state === "failed" && (
        <div role="alert" className="flex gap-2 rounded-xl border border-rose-200 bg-rose-50 p-3 text-sm text-rose-800">
          <AlertTriangle className="mt-0.5 h-4 w-4" aria-hidden="true" /> {failureText(draft.failure_code)}
        </div>
      )}
      {draft.state === "in_review" && (
        draft.can_review ? (
          <Card title="Review">
            <p className="mb-2 text-xs text-gray-500">Check every fact against the record and the wording against policy before approving.</p>
            <div className="flex flex-wrap items-end gap-2">
              <PrimaryButton icon={CheckCircle2} loading={busy === "approve"} onClick={() => run("approve", () => decideDraft(draft, "approved"))}>
                Approve for handoff
              </PrimaryButton>
              <label className="text-sm">
                <span className="sr-only">Reason</span>
                <select value={reason} onChange={(e) => setReason(e.target.value)} className={inputCls}>
                  {REJECT_REASONS.map(([v, t]) => <option key={v} value={v}>{t}</option>)}
                </select>
              </label>
              <input value={note} onChange={(e) => setNote(e.target.value)} maxLength={1000} placeholder="Note (optional)" className={`${inputCls} max-w-xs`} />
              <SecondaryButton tone="danger" loading={busy === "reject"}
                               onClick={() => run("reject", () => decideDraft(draft, "rejected", { reason_code: reason, note: note || null }))}>
                Reject
              </SecondaryButton>
            </div>
          </Card>
        ) : null
      )}

      {draft.state === "approved_for_handoff" && !draft.handoff && ONBOARDING_SETUP_TYPES.includes(draft.type_id)
        && ONBOARDING_SETUP_REASONS.includes(draft.handoff_disabled_reason) && (
        <OnboardingSetup key={draft.id} country={draft.country} onError={onError}
                         onDone={() => run("setup", () => getDraft(draft.id))} />
      )}

      {draft.preview_html && <SandboxedHtmlPreview html={draft.preview_html} title="AI-assisted draft preview" height={460} />}
      {canEdit && draft.editable_slots?.length > 0 && draft.content && (
        <Card title="Edit the text">
          <p className="mb-2 text-xs text-gray-500">
            Saving creates a new revision. Any review or approval of the earlier revision no longer counts.
          </p>
          {draft.editable_slots.map((s) => (
            <label key={s} className="mb-3 block text-sm font-medium text-gray-700 dark:text-gray-200">
              {SLOT_LABEL(s)}
              <textarea rows={4} maxLength={4000} className={`${inputCls} mt-1`} value={edits[s] ?? slots[s] ?? ""}
                        onChange={(e) => setEdits({ ...edits, [s]: e.target.value })} />
            </label>
          ))}
          <SecondaryButton disabled={!dirty} loading={busy === "edit"}
                           onClick={() => run("edit", () => editDraft(draft, Object.fromEntries(Object.entries(edits).filter(([k, v]) => v !== slots[k]))))}>
            Save as new revision
          </SecondaryButton>
        </Card>
      )}

      {history && (
        <Card title="Revisions (oldest first)">
          <ol className="space-y-3">
            {history.map((r) => (
              <li key={r.id} className="rounded-lg border border-gray-200 p-3 text-sm dark:border-gray-700">
                <p className="font-semibold">
                  Revision {r.seq} · {r.author_kind === "model" ? "AI original" : r.author_kind === "system" ? "Record update" : "Edited by HR"} · {fmtDateTime(r.created_at)}
                </p>
                {Object.entries(r.slots).map(([k, v]) => (
                  <div key={k} className="mt-1">
                    <p className="text-xs font-medium text-gray-500">{SLOT_LABEL(k)}</p>
                    <p className="whitespace-pre-wrap">{v}</p>
                  </div>
                ))}
              </li>
            ))}
          </ol>
        </Card>
      )}
    </div>
  );
}

function DraftRow({ d, active, me, onOpen }) {
  return (
    <li>
      <button type="button" onClick={() => onOpen(d.id)} aria-current={active ? "true" : undefined}
              className={`w-full rounded-xl border px-3 py-2.5 text-left transition hover:border-blue-300 hover:bg-blue-50/50 focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-500 dark:hover:bg-blue-950/30 ${active ? "border-blue-400 bg-blue-50 dark:border-blue-600 dark:bg-blue-950/40" : "border-gray-200 bg-white dark:border-gray-700 dark:bg-gray-900"}`}>
        <div className="flex items-start justify-between gap-2">
          <span className="min-w-0 truncate text-sm font-semibold text-slate-900 dark:text-white">{d.title}</span>
          <StateChip state={d.state} />
        </div>
        <div className="mt-1 flex flex-wrap items-center gap-x-2 gap-y-0.5 text-xs text-gray-500 dark:text-gray-400">
          {d.subject_name && <span className="inline-flex items-center gap-1"><User className="h-3 w-3" aria-hidden="true" />{d.subject_name}</span>}
          <span>{fmtDate(d.created_at)}</span>
          <span>by {d.requester_id === me?.id ? "you" : (d.requester_name || "HR")}</span>
          {d.can_review && <span className="rounded-full bg-amber-100 px-1.5 py-0.5 font-semibold text-amber-800">Your review</span>}
        </div>
      </button>
    </li>
  );
}

export default function AiDraftsPage() {
  const { user } = useAuth();
  const [caps, setCaps] = useState(null);
  const [drafts, setDrafts] = useState([]);
  const [selected, setSelected] = useState(null);
  const [creating, setCreating] = useState(false);
  const [settingsOpen, setSettingsOpen] = useState(false);
  const orgAdmin = (user?.role?.value || user?.role) === "admin";
  const [filter, setFilter] = useState("open");
  const [query, setQuery] = useState("");
  const [error, setError] = useState(null);
  const [loading, setLoading] = useState(true);
  const [toast, showToast] = useToast();
  const detailRef = useRef(null);
  const show = (msg, type = "success") => showToast(type, msg);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const c = await getDraftingCapabilities();
      setCaps(c);
      if (c.enabled) {
        const list = await listDrafts();
        setDrafts(list);
        if (list.some((d) => d.can_review)) setFilter((f) => (f === "open" ? "review" : f));
      }
    } catch (err) {
      setError(err);
    } finally {
      setLoading(false);
    }
  }, []);
  useEffect(() => { load(); }, [load]);

  const reveal = () => {
    // on narrow screens the detail sits under the list: bring it into view
    if (typeof window !== "undefined" && window.innerWidth < 1024) detailRef.current?.scrollIntoView?.({ behavior: "smooth", block: "start" });
  };
  const open = async (id) => {
    try {
      const d = await getDraft(id);
      setCreating(false);
      setSettingsOpen(false);
      setSelected(d);
      reveal();
    } catch (err) { show(draftErrorText(err), "error"); }
  };
  // "Open in AI Drafts" from the Copilot chat links here with ?draft=<id>: open that draft once drafting is known to be on
  const [params] = useSearchParams();
  const linked = Number(params.get("draft")) || null;
  useEffect(() => {
    if (caps?.enabled && linked) { setFilter("all"); open(linked); }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [caps?.enabled, linked]);
  const changed = (d) => {
    setSelected(d);
    setDrafts((list) => [d, ...list.filter((x) => x.id !== d.id)]);
  };
  const onError = (err) => {
    show(draftErrorText(err), "error");
    if (err?.code === "DRAFT_EXISTS" && err?.draft_id) { setFilter("all"); open(err.draft_id); }
  };
  const counts = useMemo(() => Object.fromEntries(FILTERS.map((f) => [f.key, drafts.filter(f.match).length])), [drafts]);
  const rows = useMemo(() => filterDrafts(drafts, filter, query), [drafts, filter, query]);
  const startNew = () => { setSelected(null); setSettingsOpen(false); setCreating(true); reveal(); };
  const openSettings = () => { setSelected(null); setCreating(false); setSettingsOpen(true); reveal(); };

  return (
    <HRPage title="AI Drafts"
            subtitle="First drafts of low-risk HR letters. People review and approve them before anything is issued."
            actions={caps?.enabled ? (
              <div className="flex flex-wrap gap-2">
                {orgAdmin && <SecondaryButton icon={Scale} onClick={openSettings}>Review settings</SecondaryButton>}
                <PrimaryButton icon={FilePlus2} onClick={startNew}>New draft</PrimaryButton>
              </div>
            ) : null}>
      <Toast toast={toast} />
      {error && <ErrorBanner error={error} />}
      {loading && !caps && <p className="text-sm text-gray-500">Loading…</p>}
      {caps && !caps.enabled && (
        <Card title="Drafting is off">
          <p className="text-sm text-gray-600">
            {OFF_REASONS[caps.reason] || "AI-assisted drafting is not available right now."}
          </p>
        </Card>
      )}
      {caps?.enabled && (
        <div className="grid items-start gap-4 lg:grid-cols-[minmax(300px,380px)_minmax(0,1fr)]">
          <section aria-label="Drafts" className="rounded-xl border border-gray-200 bg-gray-50/60 p-3 lg:sticky lg:top-4 dark:border-gray-700 dark:bg-gray-900/60">
            <div className="flex items-center gap-2">
              <label className="relative flex-1">
                <span className="sr-only">Search drafts</span>
                <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-gray-400" aria-hidden="true" />
                <input value={query} onChange={(e) => setQuery(e.target.value)} placeholder="Search by person or document"
                       className={`${inputCls} pl-9`} />
              </label>
              <SecondaryButton icon={RefreshCw} loading={loading} onClick={load} aria-label="Refresh drafts" title="Refresh" />
            </div>
            <div role="tablist" aria-label="Filter drafts" className="mt-3 flex flex-wrap gap-1.5">
              {FILTERS.map((f) => (
                <button key={f.key} type="button" role="tab" aria-selected={filter === f.key} onClick={() => setFilter(f.key)}
                        className={`rounded-full px-3 py-1 text-xs font-semibold transition ${filter === f.key
                          ? "bg-blue-600 text-white" : "bg-white text-slate-700 ring-1 ring-gray-200 hover:bg-gray-100 dark:bg-gray-800 dark:text-gray-200 dark:ring-gray-700"}`}>
                  {f.label} <span className={filter === f.key ? "text-blue-100" : "text-gray-400"}>{counts[f.key]}</span>
                </button>
              ))}
            </div>
            <div className="mt-3 max-h-[calc(100vh-260px)] min-h-[160px] overflow-y-auto pr-1">
              {rows.length === 0 ? (
                <div className="flex flex-col items-center gap-2 py-10 text-center text-sm text-gray-500">
                  <Inbox className="h-8 w-8 text-gray-300" aria-hidden="true" />
                  {drafts.length === 0 ? "No drafts yet. Ask the Copilot (\"prepare a welcome letter for …\") or choose New draft."
                                       : "Nothing here. Try another tab or search."}
                </div>
              ) : (
                <ul className="space-y-2">
                  {rows.map((d) => <DraftRow key={d.id} d={d} me={user} active={selected?.id === d.id} onOpen={open} />)}
                </ul>
              )}
            </div>
          </section>

          <div ref={detailRef} className="min-w-0 scroll-mt-4">
            {settingsOpen ? (
              <Card title="Review settings" actions={<SecondaryButton icon={X} onClick={() => setSettingsOpen(false)}>Close</SecondaryButton>}>
                <ReviewSettings onError={onError} onSaved={() => { show("Review settings saved."); load(); }} />
              </Card>
            ) : creating ? (
              <Card title="New draft" actions={<SecondaryButton icon={X} onClick={() => setCreating(false)}>Close</SecondaryButton>}>
                <NewDraftForm types={caps.types}
                              onCreated={(d) => { changed(d); setCreating(false); if (d.state === "failed") show(failureText(d.failure_code), "error"); }}
                              onError={onError} />
                <p className="mt-3 text-xs text-gray-500">
                  Offers, contracts, pay letters, warnings, dismissals and similar documents are not drafted by the Copilot.
                </p>
              </Card>
            ) : selected ? (
              <DraftDetail draft={selected} me={user} onChanged={changed} onError={onError} />
            ) : (
              <section className="flex flex-col items-center gap-3 rounded-xl border border-dashed border-gray-300 bg-white px-6 py-14 text-center dark:border-gray-700 dark:bg-gray-900">
                <span className="rounded-full bg-blue-50 p-3 text-blue-600 dark:bg-blue-950/50"><Sparkles className="h-6 w-6" aria-hidden="true" /></span>
                <h2 className="text-base font-semibold text-slate-900 dark:text-white">Choose a draft from the list</h2>
                <p className="max-w-md text-sm text-gray-600 dark:text-gray-300">
                  {counts.review > 0
                    ? `${counts.review} draft${counts.review === 1 ? " is" : "s are"} waiting for your review.`
                    : "Review, edit and approve AI-assisted drafts here, or prepare a new one."}
                </p>
                <div className="flex flex-wrap justify-center gap-2">
                  {counts.review > 0 && <SecondaryButton icon={ClipboardCheck} onClick={() => setFilter("review")}>Show drafts to review</SecondaryButton>}
                  <PrimaryButton icon={FilePlus2} onClick={startNew}>New draft</PrimaryButton>
                </div>
              </section>
            )}
          </div>
        </div>
      )}
    </HRPage>
  );
}
