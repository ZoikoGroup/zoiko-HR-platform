import { useCallback, useEffect, useMemo, useState } from "react";
import { AlertCircle, CheckCircle2, Loader2, Save, X } from "lucide-react";
import useFlash from "../../../hooks/useFlash";
import HRPage from "../../../components/HRPage";
import { getRecruitmentPrivacySettings, updateRecruitmentPrivacySettings } from "../../../service/recruitmentDocumentsService";

const EMPTY = {
  privacy_contact_email: "",
  candidate_data_retention_months: "",
  uses_cv_parsing: true,
  talent_pool_opt_in_url: "",
  issue_confirmation_on_clearance: false,
  offer_letters_without_approval: false,
};

/** The settings as the form holds them: a detail that was never filled in comes back as null, and an input needs "". */
const forForm = (value) => ({
  ...EMPTY, ...value,
  privacy_contact_email: value?.privacy_contact_email ?? "",
  talent_pool_opt_in_url: value?.talent_pool_opt_in_url ?? "",
  candidate_data_retention_months: value?.candidate_data_retention_months ?? "",
});

const box = "mt-1 w-full rounded-lg border border-gray-300 bg-white px-3 py-2 text-sm text-gray-900 focus:border-blue-500 focus:outline-none focus:ring-2 focus:ring-blue-100 disabled:bg-gray-50";

function Card({ title, text, children }) {
  return (
    <section className="rounded-xl border border-gray-200 bg-white">
      <header className="border-b border-gray-200 px-5 py-4">
        <h2 className="text-base font-semibold text-gray-900">{title}</h2>
        <p className="mt-0.5 text-sm text-gray-600">{text}</p>
      </header>
      <div className="p-5">{children}</div>
    </section>
  );
}

function Field({ id, label, hint, children }) {
  return (
    <div>
      <label htmlFor={id} className="block text-sm font-medium text-gray-800">{label}</label>
      {children}
      <p className="mt-1 text-xs text-gray-600">{hint}</p>
    </div>
  );
}

function Switch({ label, hint, checked, onChange }) {
  return (
    <label className="flex cursor-pointer items-start justify-between gap-4 py-3 first:pt-0 last:pb-0">
      <span className="min-w-0">
        <span className="block text-sm font-medium text-gray-800">{label}</span>
        <span className="block text-xs text-gray-600">{hint}</span>
      </span>
      <span className="relative mt-0.5 inline-flex shrink-0">
        <input type="checkbox" role="switch" aria-label={label} checked={Boolean(checked)} onChange={(e) => onChange(e.target.checked)} className="peer sr-only" />
        <span aria-hidden="true" className="h-6 w-11 rounded-full bg-gray-300 transition peer-checked:bg-blue-600 peer-focus-visible:ring-2 peer-focus-visible:ring-blue-300" />
        <span aria-hidden="true" className="absolute left-0.5 top-0.5 h-5 w-5 rounded-full bg-white shadow transition peer-checked:translate-x-5" />
      </span>
    </label>
  );
}

export default function RecruitmentPrivacySettings({ embedded = false }) {
  const [settings, setSettings] = useState(EMPTY);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  // BUG-13: the saved message closes itself; a slow save says it is still working; nothing to save = button off
  const [notice, setNotice, clearNotice] = useFlash(4000);
  const [saved, setSaved] = useState(EMPTY);
  const [slow, setSlow] = useState(false);
  // Only an organization admin can change these; HR admins see them read-only instead of a Save that is refused.
  const [canEdit, setCanEdit] = useState(true);

  const load = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      const value = await getRecruitmentPrivacySettings();
      setCanEdit(value?.can_edit !== false);
      const next = forForm(value);
      setSettings(next);
      setSaved(next);
    } catch (e) {
      setError(e?.message || "The settings could not be loaded.");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => { load(); }, [load]);

  const dirty = useMemo(() => Object.keys(EMPTY).some((k) => String(settings[k] ?? "") !== String(saved[k] ?? "")), [settings, saved]);
  useEffect(() => {
    if (!saving) { setSlow(false); return undefined; }
    const t = setTimeout(() => setSlow(true), 2000);
    return () => clearTimeout(t);
  }, [saving]);

  const save = async (event) => {
    event.preventDefault();
    if (saving || !dirty) return;
    setSaving(true);
    setError("");
    setNotice("");
    const body = {
      ...settings,
      candidate_data_retention_months: settings.candidate_data_retention_months === "" ? null : Number(settings.candidate_data_retention_months),
      privacy_contact_email: settings.privacy_contact_email.trim() || null,
      talent_pool_opt_in_url: settings.talent_pool_opt_in_url.trim() || null,
    };
    try {
      const updated = await updateRecruitmentPrivacySettings(body);
      const next = forForm(updated);
      setSettings(next);
      setSaved(next);
      setNotice("Settings saved.");
    } catch (e) {
      setError(e?.message || "Settings could not be saved.");
    } finally {
      setSaving(false);
    }
  };

  const set = (patch) => setSettings((now) => ({ ...now, ...patch }));
  const content = (
    <form onSubmit={save} className="space-y-6">
      {error && <div role="alert" className="flex items-center gap-2 rounded-lg border border-red-200 bg-red-50 p-3 text-sm text-red-700"><AlertCircle className="h-4 w-4 shrink-0" />{error}</div>}
      {loading ? <p role="status" className="rounded-xl border border-gray-200 bg-white p-6 text-sm text-gray-500">Loading settings…</p> : (
        <>
          {!canEdit && (
            <p data-testid="privacy-read-only" className="rounded-lg border border-blue-100 bg-blue-50 p-3 text-sm text-blue-800">
              Only your organization admin can change the settings below.
            </p>
          )}
          <Card title="Offer approval" text="What happens when an offer is saved and when its conditions are met.">
            <fieldset disabled={!canEdit} className="divide-y divide-gray-100 disabled:opacity-80">
              <Switch label="Offer letters without approval" checked={settings.offer_letters_without_approval} onChange={(v) => set({ offer_letters_without_approval: v })}
                hint="Saving an offer approves it and makes its letter. Nobody else reviews it; HR still sends it." />
              <Switch label="Issue a confirmation when offer conditions are cleared" checked={settings.issue_confirmation_on_clearance} onChange={(v) => set({ issue_confirmation_on_clearance: v })}
                hint="The candidate gets a confirmation letter once checks such as references are complete." />
            </fieldset>
          </Card>
          <Card title="Candidate privacy" text="Used in the privacy notice candidates receive.">
            <fieldset disabled={!canEdit} className="space-y-4 disabled:opacity-80">
              <div className="grid gap-4 sm:grid-cols-2">
                <Field id="privacy-contact" label="Privacy contact email" hint="Where candidates send privacy requests.">
                  <input id="privacy-contact" type="email" value={settings.privacy_contact_email || ""} onChange={(e) => set({ privacy_contact_email: e.target.value })} maxLength={255} className={box} />
                </Field>
                <Field id="privacy-retention" label="Candidate data retention (months)" hint="How long details of candidates not hired are kept.">
                  <input id="privacy-retention" type="number" min="1" max="120" value={settings.candidate_data_retention_months} onChange={(e) => set({ candidate_data_retention_months: e.target.value })} className={box} />
                </Field>
              </div>
              <Field id="privacy-pool" label="Talent pool link (optional)" hint="Where candidates can choose to be kept in mind for other roles.">
                <input id="privacy-pool" type="url" placeholder="https://" value={settings.talent_pool_opt_in_url || ""} onChange={(e) => set({ talent_pool_opt_in_url: e.target.value })} maxLength={500} className={box} />
              </Field>
              <Switch label="CV parsing is used to extract candidate details" checked={settings.uses_cv_parsing} onChange={(v) => set({ uses_cv_parsing: v })}
                hint="The privacy notice then tells candidates that their CV is read automatically." />
            </fieldset>
          </Card>
          {canEdit && (
            <div className="flex flex-wrap items-center justify-end gap-3">
              {notice ? (
                <span role="status" className="inline-flex items-center gap-1.5 text-sm text-green-700"><CheckCircle2 className="h-4 w-4 shrink-0" />{notice}
                  <button type="button" onClick={clearNotice} aria-label="Dismiss message" className="rounded p-1 hover:bg-green-100"><X className="h-3.5 w-3.5" /></button></span>
              ) : saving && slow ? <span role="status" className="text-sm text-gray-600">Still saving, this can take a few seconds…</span>
                : dirty && !saving ? <span className="text-sm text-amber-800">Changes not saved yet</span> : null}
              <button type="submit" disabled={saving || !dirty} aria-busy={saving} className="inline-flex items-center gap-2 rounded-lg bg-blue-600 px-4 py-2 text-sm font-semibold text-white hover:bg-blue-700 disabled:opacity-50">
                {saving ? <Loader2 className="h-4 w-4 animate-spin" /> : <Save className="h-4 w-4" />}
                {saving ? "Saving…" : "Save settings"}
              </button>
            </div>
          )}
        </>
      )}
    </form>
  );

  return embedded ? content : <HRPage title="Recruitment Privacy" subtitle="Candidate privacy and retention controls">{content}</HRPage>;
}
