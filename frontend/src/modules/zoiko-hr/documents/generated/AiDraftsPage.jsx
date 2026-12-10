// D9 AI-assisted drafts (Category A only): HR asks the Copilot for a first draft, reviews it, and someone else approves it.
// The Copilot never issues, sends or signs: an approved draft is handed to Generated documents, which keeps its own steps.
// Every view carries the label "AI-ASSISTED DRAFT — NOT APPROVED FOR ISSUE".
import { useCallback, useEffect, useMemo, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { AlertTriangle, CheckCircle2, FilePlus2, History, RefreshCw, Send, ShieldAlert, XCircle } from "lucide-react";
import HRPage from "../../../../components/HRPage";
import SandboxedHtmlPreview from "../../../../components/documents/SandboxedHtmlPreview";
import {
  cancelDraft, createDraft, decideDraft, draftErrorText, handoffReasonText, editDraft, failureText, getDraft, getDraftRevisions,
  getDraftingCapabilities, getOnboardingSetup, handoffDraft, listDrafts, ONBOARDING_SETUP_REASONS, ONBOARDING_SETUP_TYPES,
  runOnboardingSetup, submitDraft,
} from "../../../../service/copilotDraftsService";
import { useAuth } from "../../../../context/AuthContext";
import { Card, EmployeePicker, ErrorBanner, PrimaryButton, SecondaryButton, Toast, fmtDateTime, inputCls, useToast } from "./docUi";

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
      <DraftLabel label={draft.label} detail={draft.label_detail} />
      <div className="flex flex-wrap items-center gap-2 text-sm">
        <StateChip state={draft.state} />
        <span className="text-gray-500">{draft.title} · revision {draft.revision?.seq ?? "—"} · created {fmtDateTime(draft.created_at)}</span>
      </div>
      {draft.state === "failed" && (
        <div role="alert" className="flex gap-2 rounded-xl border border-rose-200 bg-rose-50 p-3 text-sm text-rose-800">
          <AlertTriangle className="mt-0.5 h-4 w-4" aria-hidden="true" /> {failureText(draft.failure_code)}
        </div>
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

      <div className="flex flex-wrap gap-2">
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

      {draft.state === "approved_for_handoff" && !draft.handoff && ONBOARDING_SETUP_TYPES.includes(draft.type_id)
        && ONBOARDING_SETUP_REASONS.includes(draft.handoff_disabled_reason) && (
        <OnboardingSetup key={draft.id} country={draft.country} onError={onError}
                         onDone={() => run("setup", () => getDraft(draft.id))} />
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
        ) : (
          <p className="text-sm text-gray-600">
            {mine ? "Waiting for another HR reviewer: you asked for this draft, so you cannot approve it." : "Waiting for an HR reviewer who did not edit this revision."}
          </p>
        )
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

export default function AiDraftsPage() {
  const { user } = useAuth();
  const [caps, setCaps] = useState(null);
  const [drafts, setDrafts] = useState([]);
  const [selected, setSelected] = useState(null);
  const [error, setError] = useState(null);
  const [loading, setLoading] = useState(true);
  const [toast, showToast] = useToast();
  const show = (msg, type = "success") => showToast(type, msg);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const c = await getDraftingCapabilities();
      setCaps(c);
      if (c.enabled) setDrafts(await listDrafts());
    } catch (err) {
      setError(err);
    } finally {
      setLoading(false);
    }
  }, []);
  useEffect(() => { load(); }, [load]);

  const open = async (id) => {
    try { setSelected(await getDraft(id)); } catch (err) { show(draftErrorText(err), "error"); }
  };
  // "Open in AI Drafts" from the Copilot chat links here with ?draft=<id>: open that draft once drafting is known to be on
  const [params] = useSearchParams();
  const linked = Number(params.get("draft")) || null;
  useEffect(() => {
    if (caps?.enabled && linked) open(linked);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [caps?.enabled, linked]);
  const changed = (d) => {
    setSelected(d);
    setDrafts((list) => [d, ...list.filter((x) => x.id !== d.id)]);
  };
  const onError = (err) => show(draftErrorText(err), "error");
  const rows = useMemo(() => drafts, [drafts]);

  return (
    <HRPage title="AI-assisted drafts" subtitle="First drafts of low-risk HR documents, reviewed and approved by people before anything is issued.">
      <Toast toast={toast} />
      {error && <ErrorBanner error={error} />}
      {loading && <p className="text-sm text-gray-500">Loading…</p>}
      {caps && !caps.enabled && (
        <Card title="Drafting is off">
          <p className="text-sm text-gray-600">
            {OFF_REASONS[caps.reason] || "AI-assisted drafting is not available right now."}
          </p>
        </Card>
      )}
      {caps?.enabled && (
        <div className="grid gap-4 lg:grid-cols-[minmax(0,1fr)_minmax(0,1.6fr)]">
          <div className="space-y-4">
            <Card title="New draft">
              <NewDraftForm types={caps.types} onCreated={(d) => { changed(d); if (d.state === "failed") show(failureText(d.failure_code), "error"); }} onError={onError} />
              <p className="mt-3 text-xs text-gray-500">
                Offers, contracts, pay letters, warnings, dismissals and similar documents are not drafted by the Copilot.
              </p>
            </Card>
            <Card title="Drafts" actions={<SecondaryButton icon={RefreshCw} onClick={load}>Refresh</SecondaryButton>}>
              {rows.length === 0 ? <p className="text-sm text-gray-500">No drafts yet.</p> : (
                <ul className="divide-y divide-gray-100 dark:divide-gray-800">
                  {rows.map((d) => (
                    <li key={d.id}>
                      <button type="button" onClick={() => open(d.id)}
                              className={`flex w-full items-center justify-between gap-2 px-1 py-2 text-left text-sm hover:bg-gray-50 dark:hover:bg-gray-800 ${selected?.id === d.id ? "bg-blue-50 dark:bg-blue-950/40" : ""}`}>
                        <span className="min-w-0 truncate">{d.title} <span className="text-gray-400">#{d.id}</span></span>
                        <StateChip state={d.state} />
                      </button>
                    </li>
                  ))}
                </ul>
              )}
            </Card>
          </div>
          <div>
            {selected
              ? <DraftDetail draft={selected} me={user} onChanged={changed} onError={onError} />
              : <Card title="Draft"><p className="text-sm text-gray-500">Choose a draft, or prepare a new one.</p></Card>}
          </div>
        </div>
      )}
    </HRPage>
  );
}
