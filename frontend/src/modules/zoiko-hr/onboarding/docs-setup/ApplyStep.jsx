// Step 6: one summary of every change, one confirmation. Everything is applied together (or nothing is), templates are
// drafts waiting for legal approval, clause wording waits for counsel, and nothing is sent to any new hire.
import { useEffect, useMemo, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { AlertTriangle, CheckCircle2, Loader2, RotateCcw, ShieldCheck } from "lucide-react";
import { applyDocsSetup, getDocsSetupSummary, setDocsSetupOptions, undoDocsSetup } from "../../../../service/docsSetupService";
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

export default function ApplyStep({ session, onSession }) {
  const [summary, setSummary] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [undoMsg, setUndoMsg] = useState(null);
  const [released, setReleased] = useState(false);
  const applied = session.status === "applied";
  const [roleTitles, setRoleTitles] = useState({});
  const [roleErrors, setRoleErrors] = useState({});
  const [askedRoles, setAskedRoles] = useState(null);      // roles the server said still need a title
  const [showRoleErrors, setShowRoleErrors] = useState(false);
  const rolesBox = useRef(null);

  useEffect(() => {
    if (applied) { setSummary(session.applied_summary); return; }
    getDocsSetupSummary(session.id).then(setSummary).catch((e) => setError(errorText(e, "The summary could not be loaded.")));
  }, [session.id, applied]); // eslint-disable-line react-hooks/exhaustive-deps

  const rolesNeedingTitle = askedRoles || summary?.roles_needing_title || [];
  const focusRoles = () => setTimeout(() => {
    const box = rolesBox.current;
    box?.scrollIntoView?.({ block: "center", behavior: "smooth" });
    (box?.querySelector('input[aria-invalid="true"]') || box?.querySelector("input"))?.focus?.();
  }, 0);
  const apply = async () => {
    setError("");
    const titled = Object.fromEntries(rolesNeedingTitle.map((r) => [r.slug, (roleTitles[r.slug] || "").trim()]));
    if (rolesNeedingTitle.some((r) => !titled[r.slug])) { setShowRoleErrors(true); focusRoles(); return; }
    setBusy(true);
    try {
      onSession(await applyDocsSetup(session.id, idempotencyKey(session.id), titled));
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
    [summary.settings, "settings"], [summary.clauses, "clause wordings (waiting for counsel)"], [summary.draft_templates, "draft templates"],
    [summary.new_package_documents, "new package documents"], [summary.package_changes, "package changes"],
    [summary.form_fields, "form questions"], [summary.categories, "upload categories"],
  ] : [], [summary]);

  if (!summary) return error ? <Banner tone="error">{error}</Banner> : <p className="inline-flex items-center gap-2 text-sm text-gray-500"><Loader2 className="h-4 w-4 animate-spin" />Loading…</p>;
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
  return (
    <div className="space-y-4">
      {applied ? (
        <Banner tone="ok">Applied {session.applied_at ? new Date(session.applied_at).toLocaleString() : ""}. Your settings are updated. Nothing was sent to any new hire.</Banner>
      ) : (
        <p className="text-sm text-gray-600">Check what will change. Everything is applied together, or nothing is.</p>
      )}
      <p className="text-base font-semibold text-gray-900">
        {counts.filter(([n]) => n).map(([n, l]) => `${n} ${l}`).join(", ") || "No changes chosen yet."}
      </p>
      <ul className="space-y-1.5 text-sm">
        <li className="flex items-start gap-2"><ShieldCheck className="mt-0.5 h-4 w-4 shrink-0 text-emerald-600" />Templates are created as drafts. After applying, one click approves and releases them here; from then on new hires' documents are generated from them automatically.</li>
        <li className="flex items-start gap-2"><ShieldCheck className="mt-0.5 h-4 w-4 shrink-0 text-emerald-600" />Clause wording taken from your documents is approved together with the templates when you approve and release them.</li>
        <li className="flex items-start gap-2"><ShieldCheck className="mt-0.5 h-4 w-4 shrink-0 text-emerald-600" />No document is sent to anyone.</li>
      </ul>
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
            <ul className="mt-1 list-disc pl-5 text-sm text-gray-800">{pkg.sent.map((t) => <li key={t}>{t}</li>)}</ul>
          </div>
        </div>
      )}
      {notDocuments.length > 0 && (
        <Banner tone="warn">
          <span className="font-semibold">{notDocuments.length === 1 ? "1 uploaded template will not become a document" : `${notDocuments.length} uploaded templates will not become documents`}</span>
          <ul className="mt-1 list-disc pl-5">
            {notDocuments.map((f) => <li key={f.id}><span className="font-medium">{f.filename}</span>{f.mapping?.note ? ` – ${f.mapping.note}` : " – it is used only as a source of settings."}</li>)}
          </ul>
          {!applied && <span className="mt-1 block">To change this, go back to Map documents and choose what each file becomes.</span>}
        </Banner>
      )}
      {summary.pending > 0 && !applied && (
        <Banner tone="info">
          {summary.pending === 1 ? "1 suggestion has a value that does not pass a check, so it is left out."
            : `${summary.pending} suggestions have values that do not pass a check, so they are left out.`}
          {" "}To use {summary.pending === 1 ? "it" : "them"}, go back to Review settings and use Edit.
        </Banner>
      )}
      {blocked && <Banner tone="error">Settle the conflicting values in Review settings first.</Banner>}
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
            <li key={`t${i}`}><span className="text-gray-500">Draft template:</span> {t.file} → {t.action === "variant_of" ? `your version of ${t.category}` : `new document${t.title ? ` "${t.title}"` : ""}`}</li>
          ))}
        </ul>
      </details>
      {error && <Banner tone="error">{error}</Banner>}
      {!applied ? (
        <button type="button" onClick={apply} disabled={busy || blocked}
          className="inline-flex items-center gap-2 rounded-xl bg-blue-600 px-5 py-2.5 text-sm font-semibold text-white hover:bg-blue-700 disabled:opacity-50">
          {busy ? <Loader2 className="h-4 w-4 animate-spin" /> : <CheckCircle2 className="h-4 w-4" />}Apply these changes
        </button>
      ) : (
        <div className="space-y-3">
          {!session.undone_at && <ReleasePanel sessionId={session.id} variantIds={created.variants || []} onReleased={() => setReleased(true)} />}
          {/* once the templates are live, anything they still need is asked for right here, by name, with the documents it holds */}
          {!session.undone_at && <MissingDetailsCard key={released ? "after-release" : "applied"} />}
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
