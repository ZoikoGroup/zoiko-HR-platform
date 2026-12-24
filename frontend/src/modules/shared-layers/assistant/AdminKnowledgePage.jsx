import { useEffect, useState } from "react";
import ScheduledFollowUps from "./ScheduledFollowUps";
import PageHeader from "../../../components/PageHeader";
import {
  BookOpen, CheckCircle2, Plus, ShieldOff, Search, ChevronDown, ChevronUp, Archive, PauseCircle,
  Pencil, Trash2, FilePlus2, Globe2,
} from "lucide-react";
import {
  listKnowledgeSources, createKnowledgeSource, publishKnowledgeSource, retireKnowledgeSource, suspendKnowledgeSource,
  listKnowledgeVersions, listControls, setControl, addKnowledgeSourceVersion, updateKnowledgeSource, deleteKnowledgeSource,
  getCopilotUsage,
} from "../../../service/assistantService";
import { formatDate } from "../../../utils/dateTime";
import { useAuth } from "../../../context/AuthContext";
import { ROLES } from "../../../config/roles";

// Public knowledge is shown to every organization and to website visitors, so only a Super Admin can make a source
// public (the server enforces this too). Anyone may still turn an existing public source off.
function useCanMakePublic() {
  const { user } = useAuth();
  return user?.role === ROLES.SUPER_ADMIN;
}

const SOURCE_TYPES = ["policy", "faq", "sop", "compliance", "handbook", "guide", "form"];
// Readable labels for the seven knowledge categories. The keys stay in sync
// with knowledge_sources.source_type (policy | faq | sop | compliance |
// handbook | guide | form) — those lowercase codes are what the API stores and
// filters on, so only the display side is spelled out here.
const SOURCE_TYPE_LABELS = {
  policy: "Policy",
  faq: "FAQs",
  sop: "SOPs",
  compliance: "Compliance",
  handbook: "Handbook",
  guide: "Guide",
  form: "Forms",
};
const typeLabel = (t) => SOURCE_TYPE_LABELS[t] || t;
const TIERS = ["A", "B", "C", "D"];
const STATUSES = ["draft", "review", "published", "superseded", "retired"];

const emptyForm = {
  title: "", source_type: "policy", authority_tier: "B", content_text: "",
  jurisdiction_code: "", worker_type: "", audience_role: "", is_public: false,
};

function VersionHistory({ sourceId, onSourceChanged }) {
  const [versions, setVersions] = useState(null);
  const [addingVersion, setAddingVersion] = useState(false);
  const [newContent, setNewContent] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);

  const loadVersions = () => {
    listKnowledgeVersions(sourceId).then(setVersions).catch(() => setVersions([]));
  };

  useEffect(() => { loadVersions(); }, [sourceId]);

  const submitVersion = async (e) => {
    e.preventDefault();
    if (!newContent.trim()) return;
    setBusy(true);
    setError(null);
    try {
      await addKnowledgeSourceVersion(sourceId, { content_text: newContent });
      setNewContent("");
      setAddingVersion(false);
      loadVersions();
      await onSourceChanged?.();
    } catch (err) {
      setError(err.message || "Failed to add a new version.");
    } finally {
      setBusy(false);
    }
  };

  if (versions === null) return <p className="px-3 py-2 text-[11px] text-slate-400">Loading versions...</p>;
  return (
    <div className="border-t border-slate-100 bg-white px-3 py-2 space-y-1.5">
      {versions.map((v) => (
        <div key={v.id} className="flex items-center justify-between text-[11px] text-slate-500">
          <span>
            Version {v.version_no} · hash {v.content_hash.slice(0, 8)}
            {v.effective_to ? ` · superseded ${formatDate(v.effective_to)}` : ""}
          </span>
          <span>{v.published_at ? `Published ${formatDate(v.published_at)}` : "Unpublished"}</span>
        </div>
      ))}
      {versions.length === 0 && <p className="text-[11px] text-slate-400">No versions found.</p>}

      {addingVersion ? (
        <form onSubmit={submitVersion} className="space-y-1.5 pt-1.5">
          <textarea
            autoFocus rows={5} placeholder="New version content — replaces the current content going forward..."
            value={newContent} onChange={(e) => setNewContent(e.target.value)}
            className="w-full rounded-lg border border-slate-200 px-2 py-1.5 text-xs"
          />
          {error && <p className="text-[11px] font-semibold text-rose-600">{error}</p>}
          <div className="flex gap-1.5">
            <button disabled={busy} className="rounded-full bg-[var(--zhr-action-primary)] px-3 py-1 text-[11px] font-bold text-white disabled:opacity-50">
              Save version
            </button>
            <button type="button" onClick={() => { setAddingVersion(false); setError(null); }} className="rounded-full border border-slate-300 px-3 py-1 text-[11px] font-bold text-slate-500">
              Cancel
            </button>
          </div>
        </form>
      ) : (
        <button
          onClick={() => setAddingVersion(true)}
          className="flex items-center gap-1 pt-1 text-[11px] font-bold text-slate-500 hover:text-[var(--zhr-action-primary)]"
        >
          <FilePlus2 className="h-3.5 w-3.5" /> Add new version
        </button>
      )}
    </div>
  );
}

function EditMetadataForm({ source, onCancel, onSaved }) {
  const [form, setForm] = useState({
    title: source.title, source_type: source.source_type, authority_tier: source.authority_tier,
    is_public: source.is_public,
  });
  const canMakePublic = useCanMakePublic();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);

  const submit = async (e) => {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await updateKnowledgeSource(source.id, form);
      await onSaved();
    } catch (err) {
      setError(err.message || "Failed to update this source.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <form onSubmit={submit} className="space-y-2 border-t border-slate-100 bg-white px-3 py-2.5">
      <input
        required value={form.title} onChange={(e) => setForm((f) => ({ ...f, title: e.target.value }))}
        className="w-full rounded-lg border border-slate-200 px-2 py-1.5 text-xs"
      />
      <div className="flex gap-2">
        <select value={form.source_type} onChange={(e) => setForm((f) => ({ ...f, source_type: e.target.value }))} className="flex-1 rounded-lg border border-slate-200 px-2 py-1.5 text-xs">
          {SOURCE_TYPES.map((t) => <option key={t} value={t}>{typeLabel(t)}</option>)}
        </select>
        <select value={form.authority_tier} onChange={(e) => setForm((f) => ({ ...f, authority_tier: e.target.value }))} className="w-24 rounded-lg border border-slate-200 px-2 py-1.5 text-xs">
          {TIERS.map((t) => <option key={t} value={t}>Tier {t}</option>)}
        </select>
      </div>
      {(canMakePublic || source.is_public) && (
        <label className="flex items-center gap-1.5 text-[11px] font-semibold text-slate-600">
          <input type="checkbox" checked={form.is_public}
            disabled={!canMakePublic && !form.is_public}
            onChange={(e) => setForm((f) => ({ ...f, is_public: e.target.checked }))} />
          Visible on zoikohr.com (public, unauthenticated assistant)
        </label>
      )}
      {error && <p className="text-[11px] font-semibold text-rose-600">{error}</p>}
      <div className="flex gap-1.5">
        <button disabled={busy} className="rounded-full bg-[var(--zhr-action-primary)] px-3 py-1 text-[11px] font-bold text-white disabled:opacity-50">
          Save
        </button>
        <button type="button" onClick={onCancel} className="rounded-full border border-slate-300 px-3 py-1 text-[11px] font-bold text-slate-500">
          Cancel
        </button>
      </div>
    </form>
  );
}

// "today at 11:30 PM (in 2 h 5 min)" / "tomorrow, 29 Nov at 5:30 AM (in 9 h 40 min)", in the viewer's own time zone.
// The allowance resets at midnight UTC, which is a different clock time — and sometimes a different day — locally.
export function describeReset(isoUtc, now = new Date()) {
  const at = new Date(isoUtc);
  if (Number.isNaN(at.getTime())) return "";
  const dayStart = (d) => new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime();
  const days = Math.round((dayStart(at) - dayStart(now)) / 86400000);
  const time = at.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
  const date = at.toLocaleDateString([], { day: "numeric", month: "short" });
  const day = days === 0 ? "today" : days === 1 ? `tomorrow, ${date}` : date;
  const mins = Math.max(0, Math.round((at - now) / 60000));
  const left = mins >= 60 ? `${Math.floor(mins / 60)} h ${mins % 60} min` : `${mins} min`;
  return `${day} at ${time} (in ${left})`;
}

// M1-10: today's AI assistant usage against the organization's daily allowance. When the allowance is used up the
// assistant answers "try again after the reset" until midnight UTC; this card is where HR sees that happening.
function CopilotUsageCard() {
  const [usage, setUsage] = useState(null);
  useEffect(() => {
    let active = true;
    getCopilotUsage().then((u) => { if (active) setUsage(u); }).catch(() => {});
    return () => { active = false; };
  }, []);
  if (!usage) return null;
  const pct = usage.percent_used ?? 0;
  const bar = usage.exhausted ? "bg-red-500" : pct >= 80 ? "bg-amber-500" : "bg-emerald-500";
  const resets = describeReset(usage.resets_at);
  return (
    <section className="mb-6 rounded-2xl border border-[var(--zhr-border-default)] bg-[var(--zhr-surface-overlay)] p-4" aria-label="AI assistant usage today">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h2 className="text-sm font-bold text-[var(--zhr-text-primary)]">AI assistant usage today</h2>
        <span className="text-xs text-[var(--zhr-text-muted)]">
          {usage.answers} answers · resets at {resets}
        </span>
      </div>
      {usage.budget ? (
        <>
          <div className="mt-3 h-2 w-full overflow-hidden rounded-full bg-[var(--zhr-border-default)]" role="progressbar"
               aria-valuenow={Math.min(100, pct)} aria-valuemin={0} aria-valuemax={100}>
            <div className={`h-full ${bar}`} style={{ width: `${Math.min(100, pct)}%` }} />
          </div>
          <p className="mt-2 text-xs text-[var(--zhr-text-secondary)]">
            {usage.tokens_used.toLocaleString()} of {usage.budget.toLocaleString()} tokens used ({pct}%).
            {usage.exhausted && (
              <strong className="ml-1 text-red-600">
                Today's allowance is used up: the assistant is telling people to try again after the reset
                {usage.capped_answers ? ` (${usage.capped_answers} questions so far)` : ""}.
              </strong>
            )}
          </p>
        </>
      ) : (
        <p className="mt-2 text-xs text-[var(--zhr-text-secondary)]">
          {usage.tokens_used.toLocaleString()} tokens used. No daily limit is set.
        </p>
      )}
    </section>
  );
}

export default function AdminKnowledgePage() {
  const canMakePublic = useCanMakePublic();
  const [sources, setSources] = useState([]);
  const [typeCounts, setTypeCounts] = useState({});
  const [form, setForm] = useState(emptyForm);
  const [showApplicability, setShowApplicability] = useState(false);
  const [controls, setControlsState] = useState([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const [controlError, setControlError] = useState(null);
  const [search, setSearch] = useState("");
  const [statusFilter, setStatusFilter] = useState("");
  const [typeFilter, setTypeFilter] = useState("");
  const [expandedId, setExpandedId] = useState(null);
  const [editingId, setEditingId] = useState(null);

  // The visible list is fetched with the category filter applied, and a second
  // fetch without it feeds the per-category counts — otherwise selecting one
  // category would collapse every other chip to 0 and hide that it exists.
  // Always reads the current filters so a post-action refresh (publish, retire,
  // delete) can't silently drop the filter the admin is looking through.
  const reload = async () => {
    const searchParam = search || undefined;
    const statusParam = statusFilter || undefined;
    const [srcs, ctrls, all] = await Promise.all([
      listKnowledgeSources({ search: searchParam, status: statusParam, source_type: typeFilter || undefined }),
      listControls(),
      listKnowledgeSources({ search: searchParam, status: statusParam }),
    ]);
    setSources(srcs);
    setControlsState(ctrls);
    const counts = {};
    for (const s of Array.isArray(all) ? all : []) {
      counts[s.source_type] = (counts[s.source_type] || 0) + 1;
    }
    setTypeCounts(counts);
  };

  useEffect(() => { reload(); }, []);

  useEffect(() => {
    const handle = setTimeout(() => { reload(); }, 300);
    return () => clearTimeout(handle);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [search, statusFilter, typeFilter]);

  const submit = async (e) => {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await createKnowledgeSource({
        ...form,
        jurisdiction_code: form.jurisdiction_code || undefined,
        worker_type: form.worker_type || undefined,
        audience_role: form.audience_role || undefined,
      });
      setForm(emptyForm);
      await reload();
    } catch (err) {
      setError(err.message || "Failed to create knowledge source.");
    } finally {
      setBusy(false);
    }
  };

  const publish = async (id) => {
    setBusy(true);
    try { await publishKnowledgeSource(id); await reload(); } finally { setBusy(false); }
  };

  const retire = async (id) => {
    setBusy(true);
    try { await retireKnowledgeSource(id); await reload(); } finally { setBusy(false); }
  };

  const suspend = async (id) => {
    setBusy(true);
    try { await suspendKnowledgeSource(id); await reload(); } finally { setBusy(false); }
  };

  const remove = async (id) => {
    if (!window.confirm("Permanently delete this draft source? This cannot be undone.")) return;
    setBusy(true);
    try { await deleteKnowledgeSource(id); await reload(); } finally { setBusy(false); }
  };

  const toggleControl = async (controlType, isEnabled) => {
    setBusy(true);
    setControlError(null);
    try {
      await setControl(controlType, isEnabled);
      await reload();
    } catch (e) {
      setControlError(e.message || "Could not change the control. Please try again.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="space-y-6 font-sans">
      <PageHeader
        title="Assistant Knowledge Admin"
        description="Author and publish the seven knowledge categories the HR assistant retrieves answers from — Policy, FAQs, SOPs, Compliance, Handbook, Guide and Forms — and control its kill switches."
      />

      <CopilotUsageCard />

      <div className="rounded-3xl border border-slate-200 bg-white p-6 shadow-sm">
        <h3 className="mb-4 flex items-center gap-2 text-lg font-bold text-slate-800">
          <ShieldOff className="h-5 w-5 text-[var(--zhr-action-primary)]" /> Operational controls
        </h3>
        <div className="flex flex-wrap gap-4">
          {controls.map((c) => (
            <label key={c.control_type} className="flex items-center gap-2 rounded-2xl border border-slate-100 bg-slate-50 px-4 py-3">
              <input
                type="checkbox"
                checked={c.is_enabled}
                disabled={busy}
                onChange={(e) => toggleControl(c.control_type, e.target.checked)}
              />
              <span className="text-xs font-semibold text-slate-600">
                {{
                  generation_kill_switch: "Disable AI answers",
                  action_kill_switch: "Disable actions (bookings and workflow steps)",
                  voice_kill_switch: "Disable voice (overrides the two voice options)",
                  voice_input_enabled: "Allow speech input (sent to our speech recognition service, not stored)",
                  voice_playback_enabled: "Allow read aloud (on-device only)",
                  drafting_enabled: "Allow AI-assisted drafts (Category A, HR only)",
                  drafting_kill_switch: "Disable AI-assisted drafts (overrides the option above)",
                  agent_enabled: "Allow the Copilot to run confirmed workflow steps (HR only; stopped by “Disable actions”)",
                }[c.control_type] || c.control_type}
              </span>
            </label>
          ))}
        </div>
        {controlError && <p role="alert" className="mt-3 text-xs font-semibold text-rose-600">{controlError}</p>}
      </div>

      <ScheduledFollowUps />

      <div className="grid gap-6 lg:grid-cols-2">
        <div className="rounded-3xl border border-slate-200 bg-white p-6 shadow-sm">
          <h3 className="mb-4 flex items-center gap-2 text-lg font-bold text-slate-800">
            <Plus className="h-5 w-5 text-[var(--zhr-action-primary)]" /> New knowledge source
          </h3>
          <form onSubmit={submit} className="space-y-3">
            <input
              required placeholder="Title (e.g. Annual Leave Policy)"
              value={form.title} onChange={(e) => setForm((f) => ({ ...f, title: e.target.value }))}
              className="w-full rounded-lg border border-slate-200 px-3 py-2 text-sm"
            />
            <div className="flex gap-2">
              <select value={form.source_type} onChange={(e) => setForm((f) => ({ ...f, source_type: e.target.value }))} className="flex-1 rounded-lg border border-slate-200 px-3 py-2 text-sm">
                {SOURCE_TYPES.map((t) => <option key={t} value={t}>{typeLabel(t)}</option>)}
              </select>
              <select value={form.authority_tier} onChange={(e) => setForm((f) => ({ ...f, authority_tier: e.target.value }))} className="w-28 rounded-lg border border-slate-200 px-3 py-2 text-sm">
                {TIERS.map((t) => <option key={t} value={t}>Tier {t}</option>)}
              </select>
            </div>
            <textarea
              required rows={8} placeholder="Full policy content..."
              value={form.content_text} onChange={(e) => setForm((f) => ({ ...f, content_text: e.target.value }))}
              className="w-full rounded-lg border border-slate-200 px-3 py-2 text-sm"
            />

            <button
              type="button"
              onClick={() => setShowApplicability((v) => !v)}
              className="flex items-center gap-1 text-[11px] font-bold text-slate-500 hover:text-[var(--zhr-action-primary)]"
            >
              {showApplicability ? <ChevronUp className="h-3.5 w-3.5" /> : <ChevronDown className="h-3.5 w-3.5" />}
              Applicability (optional — restricts who this source answers for)
            </button>
            {showApplicability && (
              <div className="grid grid-cols-3 gap-2 rounded-lg bg-slate-50 p-3">
                <input placeholder="Jurisdiction code" value={form.jurisdiction_code}
                  onChange={(e) => setForm((f) => ({ ...f, jurisdiction_code: e.target.value }))}
                  className="rounded-lg border border-slate-200 px-2 py-1.5 text-xs" />
                <input placeholder="Worker type" value={form.worker_type}
                  onChange={(e) => setForm((f) => ({ ...f, worker_type: e.target.value }))}
                  className="rounded-lg border border-slate-200 px-2 py-1.5 text-xs" />
                <input placeholder="Audience role" value={form.audience_role}
                  onChange={(e) => setForm((f) => ({ ...f, audience_role: e.target.value }))}
                  className="rounded-lg border border-slate-200 px-2 py-1.5 text-xs" />
              </div>
            )}

            {canMakePublic && (
              <label className="flex items-center gap-1.5 text-xs font-semibold text-slate-600">
                <input type="checkbox" checked={form.is_public} onChange={(e) => setForm((f) => ({ ...f, is_public: e.target.checked }))} />
                Visible on zoikohr.com (public, unauthenticated assistant)
              </label>
            )}

            {error && <p className="text-xs font-semibold text-rose-600">{error}</p>}
            <button disabled={busy} className="rounded-full bg-[var(--zhr-action-primary)] px-4 py-2 text-sm font-bold text-white hover:bg-[var(--zhr-action-primary-hover)] disabled:opacity-50">
              Create draft
            </button>
          </form>
        </div>

        <div className="rounded-3xl border border-slate-200 bg-white p-6 shadow-sm">
          <h3 className="mb-3 flex items-center gap-2 text-lg font-bold text-slate-800">
            <BookOpen className="h-5 w-5 text-[var(--zhr-action-primary)]" /> Sources
          </h3>
          <div className="mb-3 flex gap-2">
            <div className="relative flex-1">
              <Search className="pointer-events-none absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-slate-400" />
              <input
                placeholder="Search sources..."
                value={search} onChange={(e) => setSearch(e.target.value)}
                className="w-full rounded-lg border border-slate-200 py-1.5 pl-8 pr-2 text-xs"
              />
            </div>
            <select value={statusFilter} onChange={(e) => setStatusFilter(e.target.value)} className="rounded-lg border border-slate-200 px-2 py-1.5 text-xs">
              <option value="">All statuses</option>
              {STATUSES.map((s) => <option key={s} value={s}>{s}</option>)}
            </select>
          </div>
          {/* All seven categories are always on screen with their live counts,
              so each one can be seen and filtered directly rather than only
              appearing as an option buried in the create/edit dropdown. */}
          <div className="mb-3 flex flex-wrap gap-1.5" role="group" aria-label="Filter by category">
            <button
              type="button"
              onClick={() => setTypeFilter("")}
              aria-pressed={typeFilter === ""}
              className={`rounded-full border px-2.5 py-1 text-[11px] font-bold transition ${
                typeFilter === ""
                  ? "border-[var(--zhr-action-primary)] bg-[var(--zhr-action-primary)] text-white"
                  : "border-slate-200 bg-white text-slate-600 hover:border-slate-300"
              }`}
            >
              All categories · {Object.values(typeCounts).reduce((a, b) => a + b, 0)}
            </button>
            {SOURCE_TYPES.map((t) => {
              const active = typeFilter === t;
              const n = typeCounts[t] || 0;
              return (
                <button
                  key={t}
                  type="button"
                  onClick={() => setTypeFilter(active ? "" : t)}
                  aria-pressed={active}
                  title={`${typeLabel(t)} — ${n} source${n === 1 ? "" : "s"}`}
                  className={`rounded-full border px-2.5 py-1 text-[11px] font-bold transition ${
                    active
                      ? "border-[var(--zhr-action-primary)] bg-[var(--zhr-action-primary)] text-white"
                      : n === 0
                        ? "border-slate-200 bg-white text-slate-400"
                        : "border-slate-200 bg-white text-slate-600 hover:border-slate-300"
                  }`}
                >
                  {typeLabel(t)} · {n}
                </button>
              );
            })}
          </div>
          <div className="space-y-2 max-h-[380px] overflow-y-auto pr-1">
            {sources.map((s) => (
              <div key={s.id} className="rounded-xl border border-slate-100 bg-slate-50">
                <div className="flex items-center justify-between px-3 py-2.5">
                  <button className="flex-1 text-left" onClick={() => setExpandedId(expandedId === s.id ? null : s.id)}>
                    <p className="flex items-center gap-1.5 text-sm font-bold text-slate-800">
                      {s.title}
                      {s.is_public && (
                        <span title="Visible on zoikohr.com" className="flex items-center gap-0.5 rounded-full bg-sky-50 px-1.5 py-0.5 text-[10px] font-bold text-sky-600">
                          <Globe2 className="h-3 w-3" /> Public
                        </span>
                      )}
                    </p>
                    <p className="text-[11px] text-slate-500">{typeLabel(s.source_type)} · Tier {s.authority_tier} · {s.status}</p>
                  </button>
                  <div className="flex items-center gap-1.5">
                    {s.status !== "published" && s.status !== "retired" && (
                      <button disabled={busy} onClick={() => publish(s.id)} className="rounded-full border border-[var(--zhr-action-primary)] px-3 py-1 text-[11px] font-bold text-[var(--zhr-action-primary)]">
                        Publish
                      </button>
                    )}
                    {s.status === "published" && (
                      <>
                        <span className="flex items-center gap-1 text-[11px] font-bold text-emerald-600"><CheckCircle2 className="h-3.5 w-3.5" /> Live</span>
                        <button disabled={busy} onClick={() => suspend(s.id)} title="Suspend (reversible — publish again to reactivate)" className="rounded-full border border-slate-300 p-1.5 text-slate-500 hover:text-amber-600 hover:border-amber-300">
                          <PauseCircle className="h-3.5 w-3.5" />
                        </button>
                        <button disabled={busy} onClick={() => retire(s.id)} title="Retire (permanent)" className="rounded-full border border-slate-300 p-1.5 text-slate-500 hover:text-rose-600 hover:border-rose-300">
                          <Archive className="h-3.5 w-3.5" />
                        </button>
                      </>
                    )}
                    {s.status === "retired" && <span className="text-[11px] font-bold text-slate-400">Retired</span>}
                    <button
                      disabled={busy}
                      onClick={() => { setEditingId(editingId === s.id ? null : s.id); setExpandedId(null); }}
                      title="Edit title / type / tier"
                      className="rounded-full border border-slate-300 p-1.5 text-slate-500 hover:text-[var(--zhr-action-primary)] hover:border-[var(--zhr-action-primary)]"
                    >
                      <Pencil className="h-3.5 w-3.5" />
                    </button>
                    {s.status === "draft" && (
                      <button disabled={busy} onClick={() => remove(s.id)} title="Delete draft (never published)" className="rounded-full border border-slate-300 p-1.5 text-slate-500 hover:text-rose-600 hover:border-rose-300">
                        <Trash2 className="h-3.5 w-3.5" />
                      </button>
                    )}
                  </div>
                </div>
                {editingId === s.id && (
                  <EditMetadataForm
                    source={s}
                    onCancel={() => setEditingId(null)}
                    onSaved={async () => { setEditingId(null); await reload(); }}
                  />
                )}
                {expandedId === s.id && <VersionHistory sourceId={s.id} onSourceChanged={reload} />}
              </div>
            ))}
            {sources.length === 0 && <p className="text-xs text-slate-400">No knowledge sources match your filters.</p>}
          </div>
        </div>
      </div>
    </div>
  );
}
