// Step 3: one summary, one confirmation, one button. Release saves every setting and template together (or nothing), then
// approves and releases the templates on the organisation admin's attestation. An HR admin saves them as drafts, which an
// organisation admin releases. If only the second half fails, the settings stay saved and ReleasePanel offers it again.
import { useEffect, useMemo, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { AlertTriangle, CheckCircle2, FileCheck2, RotateCcw, Rocket } from "lucide-react";
import { getStoredUser } from "../../../../service/api";
import ZoikoLoader from "../../../../components/ZoikoLoader";
import { applyDocsSetup, approveReleaseDocsSetup, getDocsSetupSummary, setDocsSetupOptions, undoDocsSetup } from "../../../../service/docsSetupService";
import { Banner, errorText, formatValue } from "./shared";
import ReleasePanel from "./ReleasePanel";
import MissingDetailsCard from "../MissingDetailsCard";

function idempotencyKey(sessionId) {
  const name = `docs-setup-apply-${sessionId}`;
  try {
    const existing = window.sessionStorage.getItem(name);
    if (existing) return existing;
    const key = (window.crypto?.randomUUID?.() || `${Date.now()}-${Math.random()}`).slice(0, 80);
    window.sessionStorage.setItem(name, key);
    return key;
  } catch {
    return `docs-setup-${sessionId}`;
  }
}

// BUG-18: a role read from the documents without a title is shown here with its Title field, instead of Apply failing on it
function RoleTitles({ roles, titles, onChange, errors, showErrors, boxRef, disabled }) {
  return (
    <div ref={boxRef} tabIndex={-1} data-testid="role-titles" className="space-y-3 rounded-xl border border-rose-200 bg-rose-50/60 p-3 sm:p-4 outline-none">
      <p className="flex items-start gap-2 text-sm font-semibold text-rose-800">
        <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
        {roles.length === 1 ? "A role from your documents needs a title" : `${roles.length} roles from your documents need a title`}
      </p>
      <p className="text-xs text-gray-700">Your documents describe {roles.length === 1 ? "this role" : "these roles"} but never name {roles.length === 1 ? "it" : "them"}. Type the job title (for example Software Tester); it is used in offers and job descriptions.</p>
      {roles.map((r) => {
        const value = titles[r.slug] || "";
        const problem = errors[r.slug] || (showErrors && !value.trim() ? "Type the job title." : "");
        return (
          <div key={r.slug}>
            <label htmlFor={`role-title-${r.slug}`} className="block text-sm font-medium text-gray-800">
              Title of {r.name}<span className="text-rose-600"> *</span>
            </label>
            {r.fields?.length > 0 && <p className="text-xs text-gray-500">It holds: {r.fields.join(", ")}.</p>}
            <input id={`role-title-${r.slug}`} value={value} disabled={disabled} maxLength={200} placeholder="e.g. Software Tester"
              onChange={(e) => onChange(r.slug, e.target.value)} aria-invalid={!!problem} aria-describedby={problem ? `role-title-${r.slug}-error` : undefined}
              className={`mt-1 w-full rounded-lg border bg-white px-3 py-2 text-sm focus:outline-none focus:ring-2 ${problem ? "border-rose-400 focus:ring-rose-200" : "border-gray-300 focus:ring-blue-200"}`} />
            {problem && <p id={`role-title-${r.slug}-error`} className="mt-1 text-xs text-rose-700">{problem}</p>}
          </div>
        );
      })}
    </div>
  );
}

const NOT_TRIED = { result: null, error: "" };

export default function ReleaseStep({ session, onSession, onBusy }) {
  const [summary, setSummary] = useState(null);
  const [busy, setBusy] = useState(false);
  const [phase, setPhase] = useState("");                 // "saving" then "releasing" while Release runs
  const [agree, setAgree] = useState(false);
  const [outcome, setOutcome] = useState(NOT_TRIED);      // what the approval answered, for the panel after it
  const [error, setError] = useState("");
  const [undoMsg, setUndoMsg] = useState(null);
  const [released, setReleased] = useState(false);
  const applied = session.status === "applied";
  const [roleTitles, setRoleTitles] = useState({});
  const [roleErrors, setRoleErrors] = useState({});
  const [askedRoles, setAskedRoles] = useState(null);      // roles the server said still need a title
  const [showRoleErrors, setShowRoleErrors] = useState(false);
  const rolesBox = useRef(null);

  const undone = !!session.undone_at;
  const canRelease = getStoredUser()?.role !== "hr_admin";        // the server lets only an organisation admin approve

  useEffect(() => {
    if (undone) return;
    if (applied) { setSummary(session.applied_summary); return; }
    getDocsSetupSummary(session.id).then(setSummary).catch((e) => setError(errorText(e, "The summary could not be loaded.")));
  }, [session.id, applied, undone]); // eslint-disable-line react-hooks/exhaustive-deps

  const rolesNeedingTitle = askedRoles || summary?.roles_needing_title || [];
  const focusRoles = () => setTimeout(() => {
    const box = rolesBox.current;
    box?.scrollIntoView?.({ block: "center", behavior: "smooth" });
    (box?.querySelector('input[aria-invalid="true"]') || box?.querySelector("input"))?.focus?.();
  }, 0);
  const release = async () => {
    const needsApproval = summary.draft_templates > 0 || summary.clauses > 0;
    setError("");
    const titled = Object.fromEntries(rolesNeedingTitle.map((r) => [r.slug, (roleTitles[r.slug] || "").trim()]));
    if (rolesNeedingTitle.some((r) => !titled[r.slug])) { setShowRoleErrors(true); focusRoles(); return; }
    setBusy(true);
    setPhase("saving");
    onBusy?.(true);
    try {
      const saved = await applyDocsSetup(session.id, idempotencyKey(session.id), titled);
      if (needsApproval && canRelease) {
        setPhase("releasing");
        try {
          const result = await approveReleaseDocsSetup(session.id, { attestation_accepted: true });
          setOutcome({ result, error: "" });
          setReleased(result.released === result.total);
        } catch (e) {                                     // the settings are saved: only the approval is left to repeat
          setOutcome({ result: null, error: errorText(e, "Your settings are saved, but the templates could not be released. Try again.") });
        }
      }
      onSession(saved);
    } catch (e) {
      const d = e?.detail;
      if (d && (d.code === "ROLE_TITLE_REQUIRED" || d.code === "ROLE_TITLE_INVALID") && Array.isArray(d.roles)) {
        setAskedRoles(d.roles);
        setRoleErrors(d.errors || {});
        setShowRoleErrors(true);
        setError(d.message || "");
        focusRoles();
      } else {
        setError(errorText(e, "Nothing was changed. Try again."));
      }
    } finally {
      setPhase("");
      onBusy?.(false);
      setBusy(false);
    }
  };
  const setRoleTitle = (slug, value) => {
    setRoleTitles((prev) => ({ ...prev, [slug]: value }));
    setRoleErrors((prev) => (prev[slug] ? { ...prev, [slug]: "" } : prev));
  };

  const undo = async () => {
    if (!window.confirm("Undo this setup? Your earlier settings come back and the drafts it created are retired.")) return;
    setBusy(true);
    try {
      const res = await undoDocsSetup(session.id);
      setUndoMsg({ tone: res.undone ? "ok" : "warn", text: res.message });
      if (res.undone) onSession({ ...session, status: "cancelled", undo_available: false, undone_at: new Date().toISOString() });
    } catch (e) {
      setUndoMsg({ tone: "error", text: errorText(e, "The setup could not be undone.") });
    } finally {
      setBusy(false);
    }
  };

  const counts = useMemo(() => summary ? [
    [summary.settings, "settings"], [summary.clauses, "clause wordings"], [summary.draft_templates, "documents"],
    [summary.package_changes, "package changes"],
    [summary.form_fields, "form questions"], [summary.categories, "upload categories"],
  ] : [], [summary]);

  if (undone) return <Banner tone={undoMsg?.tone || "ok"}>{undoMsg?.text || "This setup was undone. Your earlier settings are back."}</Banner>;
  if (!summary) return error ? <Banner tone="error">{error}</Banner> : <ZoikoLoader label="Preparing your summary…" className="py-16" />;
  if (phase) {
    return <ZoikoLoader size="lg" className="py-20" label={phase === "saving" ? "Saving your settings and documents…" : "Approving and releasing your documents…"}
      detail="This can take a minute. Keep this page open." />;
  }
  const needsApproval = summary.draft_templates > 0 || summary.clauses > 0;
  const blocked = !applied && (summary.unresolved_conflicts?.length > 0);
  const pkg = summary.package;
  const toggleOnly = async (value) => {
    setBusy(true);
    try { setSummary(await setDocsSetupOptions(session.id, { only_uploaded: value })); }
    catch (e) { setError(errorText(e, "The option could not be saved.")); }
    finally { setBusy(false); }
  };
  const created = summary.created || {};
  // uploaded as a template, yet it will not become a document of its own (e.g. the platform does not allow it): said plainly
  const notDocuments = (session.files || []).filter((f) => f.role === "template" && f.mapping?.action === "source_only");
  const chosen = counts.filter(([n]) => n);
  return (
    <div className="space-y-5">
      {applied ? (
        <Banner tone="ok">
          {released ? "Released. Your documents are live and your settings are updated."
            : `Your settings are saved${session.applied_at ? ` (${new Date(session.applied_at).toLocaleString()})` : ""}.`}
        </Banner>
      ) : (
        <p className="text-sm text-gray-600">Check what will change, then release. Your settings and documents are saved together, or nothing is.</p>
      )}
      {chosen.length ? (
        <dl className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-4">
          {chosen.map(([n, l]) => (
            <div key={l} className="flex flex-col-reverse justify-end rounded-xl border border-gray-200 p-3">
              <dt className="text-xs text-gray-600">{n === 1 ? l.replace(/ies$/, "y").replace(/s$/, "") : l}</dt>
              <dd className="text-2xl font-semibold tabular-nums text-gray-900">{n}</dd>
            </div>
          ))}
        </dl>
      ) : <Banner tone="info">No changes chosen yet. Go back to Preview &amp; edit to convert a document or accept a detail.</Banner>}
      {pkg && !applied && (
        <div className="space-y-3 rounded-xl border border-gray-200 p-3 sm:p-4">
          <label className="flex items-start gap-2 text-sm text-gray-800">
            <input type="checkbox" className="mt-0.5 h-4 w-4 accent-blue-600" checked={!!pkg.only_uploaded} disabled={busy}
              onChange={(e) => toggleOnly(e.target.checked)} />
            <span>
              <span className="font-semibold">Send new hires only the documents I uploaded</span>
              <span className="block text-xs text-gray-600">Every other onboarding document is switched off. You can switch any back on later in Settings.</span>
            </span>
          </label>
          <div>
            <p className="text-xs font-semibold text-emerald-700">New hires will get ({pkg.sent.length})</p>
            <ul className="mt-2 grid gap-1.5 text-sm text-gray-800 sm:grid-cols-2">
              {pkg.sent.map((t) => <li key={t} className="flex items-start gap-2"><FileCheck2 className="mt-0.5 h-4 w-4 shrink-0 text-emerald-600" aria-hidden="true" />{t}</li>)}
            </ul>
          </div>
        </div>
      )}
      {notDocuments.length > 0 && (
        <Banner tone="warn">
          <span className="font-semibold">{notDocuments.length === 1 ? "1 uploaded template will not become a document" : `${notDocuments.length} uploaded templates will not become documents`}</span>
          <ul className="mt-1 list-disc pl-5">
            {notDocuments.map((f) => <li key={f.id}><span className="font-medium">{f.filename}</span>{f.mapping?.note ? ` – ${f.mapping.note}` : " – it is read for details only."}</li>)}
          </ul>
          {!applied && <span className="mt-1 block">To change this, go back to Preview & edit and choose what each file becomes.</span>}
        </Banner>
      )}
      {summary.pending > 0 && !applied && (
        <Banner tone="info">
          {summary.pending === 1 ? "1 suggestion has a value that does not pass a check, so it is left out."
            : `${summary.pending} suggestions have values that do not pass a check, so they are left out.`}
          {" "}To use {summary.pending === 1 ? "it" : "them"}, go back to Preview & edit › Details found and use Edit.
        </Banner>
      )}
      {blocked && <Banner tone="error">Settle the conflicting values in Preview & edit › Details found first.</Banner>}
      {!applied && rolesNeedingTitle.length > 0 && (
        <RoleTitles roles={rolesNeedingTitle} titles={roleTitles} onChange={setRoleTitle} errors={roleErrors} showErrors={showRoleErrors}
          boxRef={rolesBox} disabled={busy} />
      )}
      <details className="rounded-xl border border-gray-200 p-3 text-sm">
        <summary className="cursor-pointer font-medium text-gray-800">Every change ({(summary.changes || []).length + (summary.templates || []).length})</summary>
        <ul className="mt-2 space-y-1">
          {(summary.changes || []).map((c, i) => (
            <li key={i} className="break-words"><span className="text-gray-500">{c.area}:</span> {c.label} → <strong>{formatValue(c.value)}</strong></li>
          ))}
          {(summary.templates || []).map((t, i) => (
            <li key={`t${i}`}><span className="text-gray-500">Document:</span> {t.file} → {t.action === "variant_of" ? `your version of ${t.category}` : `new document${t.title ? ` "${t.title}"` : ""}`}</li>
          ))}
        </ul>
      </details>
      {error && <Banner tone="error">{error}</Banner>}
      {!applied ? (
        <div className="space-y-4 rounded-2xl border border-blue-200 bg-blue-50/50 p-4 sm:p-5">
          <p className="text-sm text-gray-700">
            {!needsApproval ? "Your settings are updated. Nothing is sent to anyone."
              : canRelease ? "From now on, new hires' documents are made from these. Hires whose package is already sent and waiting for one of them receive it on release; no one else is sent anything."
                : "Your settings are updated and the documents are saved as drafts. An organisation admin then approves and releases them. Nothing is sent to anyone."}
          </p>
          {needsApproval && canRelease && (
            <label className="flex items-start gap-2 text-sm text-gray-800">
              <input type="checkbox" className="mt-0.5 h-4 w-4 shrink-0 accent-blue-600" checked={agree} onChange={(e) => setAgree(e.target.checked)} />
              I have reviewed these documents (including any contract or NDA) and accept responsibility for their content on behalf of my organisation.
            </label>
          )}
          <button type="button" onClick={release} disabled={busy || blocked || !chosen.length || (needsApproval && canRelease && !agree)}
            className="inline-flex items-center gap-2 rounded-xl bg-blue-600 px-6 py-2.5 text-sm font-semibold text-white hover:bg-blue-700 disabled:opacity-50">
            {needsApproval && canRelease ? <Rocket className="h-4 w-4" /> : <CheckCircle2 className="h-4 w-4" />}
            {!needsApproval ? "Save settings" : canRelease ? "Approve and release" : "Save for approval"}
          </button>
        </div>
      ) : (
        <div className="space-y-3">
          <ReleasePanel sessionId={session.id} variantIds={created.variants || []} canRelease={canRelease}
            initialResult={outcome.result} initialError={outcome.error} onReleased={() => setReleased(true)} />
          {!(created.variants || []).length && outcome.error && <Banner tone="error">{outcome.error}</Banner>}
          {/* once the templates are live, anything they still need is asked for right here, by name, with the documents it holds */}
          <MissingDetailsCard key={released ? "after-release" : "applied"} />
          <div className="flex flex-wrap gap-2">
            {/* next step after the setup: Settings › Missing details lists anything the documents still need */}
            <Link to="/zoiko-hr/onboarding/settings#missing-details"
              className={released ? "rounded-xl bg-blue-600 px-4 py-2 text-sm font-semibold text-white shadow-sm hover:bg-blue-700"
                : "rounded-xl border border-gray-300 bg-white px-3 py-2 text-sm font-medium text-gray-800 hover:bg-gray-50"}>
              {released ? "Next: check for missing details" : "Open Settings"}
            </Link>
            {(created.clauses_pending || []).length > 0 && !released && (
              <Link to="/zoiko-hr/onboarding/settings#offer-package" className="rounded-xl border border-gray-300 bg-white px-3 py-2 text-sm font-medium text-gray-800 hover:bg-gray-50">
                Clause wording waiting for counsel ({created.clauses_pending.length})
              </Link>
            )}
          </div>
          {session.undo_available && (
            <div className="rounded-xl border border-gray-200 p-3">
              <p className="text-sm text-gray-700">Changed your mind? You can undo this setup until {session.undo_until ? new Date(session.undo_until).toLocaleDateString() : "30 days after applying"}, as long as no new hire has received a document made from it.</p>
              <button type="button" onClick={undo} disabled={busy}
                className="mt-2 inline-flex items-center gap-2 rounded-xl border border-rose-200 px-3 py-2 text-sm font-medium text-rose-700 hover:bg-rose-50 disabled:opacity-50">
                <RotateCcw className="h-4 w-4" />Undo this setup
              </button>
            </div>
          )}
          {undoMsg && <Banner tone={undoMsg.tone}>{undoMsg.text}</Banner>}
        </div>
      )}
    </div>
  );
}
