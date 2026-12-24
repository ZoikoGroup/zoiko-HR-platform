/*
 * Onboarding › Settings: "Set up with AI", four cards showing how far the setup is, and the authorised signature upload.
 *
 * A document that is held back by a missing detail links to the one form that fills it ("…/settings#company-profile",
 * "…#clause-ip_assignment"): that form alone opens, with a way back. Every other address shows the page itself.
 */
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { ArrowLeft, Check, Eye } from "lucide-react";
import { getCompanyProfile } from "../../../service/hrService";
import { getDocsSetupStatus } from "../../../service/docsSetupService";
import MissingDetailsCard from "./MissingDetailsCard";
import CompanyProfileSettings from "./CompanyProfileSettings";
import OnboardingProfilesSettings from "./OnboardingProfilesSettings";
import OfferPackageSettings, { ImageCard } from "./OfferPackageSettings";
import CountersignSettings from "./CountersignSettings";
import CustomFieldsSettings from "./CustomFieldsSettings";
import OnboardingLayout from "./OnboardingLayout";
import DocumentsPreview from "./DocumentsPreview";
import SettingsKpiCards from "./SettingsKpiCards";
import { DocsSetupHero } from "./settingsDecor";
import { PrimaryButton, SecondaryButton } from "../recruitment/ui";
import { Banner } from "./docs-setup/shared";
import { SETTINGS_SAVED_EVENT, SettingsSaveContext, announceSettingsSaved, useSectionHash } from "./settingsUi";

export const DOCS_SETUP_PATH = "/zoiko-hr/onboarding/settings/docs-setup";

const FORMS = [
  { key: "missing", match: /^missing-details/, Form: MissingDetailsCard },
  { key: "company", match: /^(company-profile|cp-)/, Form: CompanyProfileSettings },
  { key: "profiles", match: /^onboarding-profiles/, Form: OnboardingProfilesSettings },
  { key: "wording", match: /^(offer-package|op-|clause-|cl-)/, Form: OfferPackageSettings },
  { key: "countersign", match: /^countersign/, Form: CountersignSettings },
  { key: "fields", match: /^custom-fields/, Form: CustomFieldsSettings },
];
const SIGNATURE_ID = "signatory-signature";           // on the page itself: a link to it only scrolls there
const idOf = (hash) => decodeURIComponent(String(hash || "").replace(/^#/, ""));
/** The form a "Fill in" link opens, or null for the page itself. */
export function settingsForm(hash) {
  return FORMS.find((f) => f.match.test(idOf(hash)))?.key || null;
}

export default function OnboardingSettings() {
  const [setupStatus, setSetupStatus] = useState(null);
  const [profileComplete, setProfileComplete] = useState(true);
  const [hasSignature, setHasSignature] = useState(null);       // null until known: the upload is not offered on a guess
  const [signatureMsg, setSignatureMsg] = useState(null);
  const [checkKey, setCheckKey] = useState(0);          // bumped after a save: the cards count again
  const [previewing, setPreviewing] = useState(false);
  const [saving, setSaving] = useState(false);
  const [msg, setMsg] = useState(null);

  useEffect(() => {
    let live = true;
    getDocsSetupStatus().then((v) => live && setSetupStatus(v)).catch(() => live && setSetupStatus({ enabled: false }));
    return () => { live = false; };
  }, []);
  useEffect(() => {
    let live = true;
    getCompanyProfile().then((v) => {
      if (!live) return;
      setProfileComplete(!!v?.completeness?.complete);
      setHasSignature(!!v?.has_signature);
    }).catch(() => {});
    return () => { live = false; };
  }, [checkKey]);
  useEffect(() => {
    const on = () => setCheckKey((k) => k + 1);
    window.addEventListener(SETTINGS_SAVED_EVENT, on);
    return () => window.removeEventListener(SETTINGS_SAVED_EVENT, on);
  }, []);

  const location = useSectionHash();
  const form = settingsForm(location.hash);
  const Form = FORMS.find((f) => f.key === form)?.Form;
  // the link's own field, once the form has loaded it
  useEffect(() => {
    setMsg(null);
    if (!settingsForm(location.hash) && idOf(location.hash) !== SIGNATURE_ID) return undefined;
    let tries = 0;
    const timer = setInterval(() => {
      const el = document.getElementById(idOf(location.hash));
      tries += 1;
      if (el) {
        const field = /^(INPUT|SELECT|TEXTAREA)$/.test(el.tagName);
        el.scrollIntoView?.({ behavior: "smooth", block: field ? "center" : "start" });
        if (field) setTimeout(() => el.focus({ preventScroll: true }), 400);
      }
      if (el || tries > 40) clearInterval(timer);
    }, 150);
    return () => clearInterval(timer);
  }, [location.hash, location.key]);

  // a form without its own Save button (the company profile) is saved by the buttons in the header
  const registry = useRef({});
  const [dirty, setDirty] = useState({});
  const saveCtx = useMemo(() => ({
    register: (id, handlers) => { registry.current[id] = handlers; },
    unregister: (id) => { delete registry.current[id]; setDirty((m) => ({ ...m, [id]: false })); },
    report: (id, on) => setDirty((m) => (!!m[id] === on ? m : { ...m, [id]: on })),
  }), []);
  const anyDirty = Object.values(dirty).some(Boolean);
  useEffect(() => {
    if (!anyDirty) return undefined;
    const warn = (e) => { e.preventDefault(); e.returnValue = ""; };
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [anyDirty]);
  const save = useCallback(async () => {
    setSaving(true);
    setMsg(null);
    let ok = true;
    try {
      for (const section of Object.values(registry.current)) ok = (await section.save()) && ok;
    } finally {
      setSaving(false);
    }
    setCheckKey((k) => k + 1);
    setMsg(ok ? { tone: "ok", text: "Saved. It applies to documents created from now on." } : { tone: "error", text: "Not saved. Fix the highlighted fields and save again." });
  }, []);
  const back = (e) => {
    if (anyDirty && !window.confirm("Leave without saving your changes?")) e.preventDefault();
  };

  const actions = form === "company" ? (
    <>
      <SecondaryButton onClick={() => Object.values(registry.current).forEach((s) => s.discard())} disabled={!anyDirty || saving}>Discard changes</SecondaryButton>
      <PrimaryButton icon={Check} onClick={save} disabled={!anyDirty || saving}>{saving ? "Saving…" : "Save changes"}</PrimaryButton>
    </>
  ) : form ? null : <SecondaryButton icon={Eye} onClick={() => setPreviewing(true)}>Preview documents</SecondaryButton>;

  return (
    <OnboardingLayout title="Onboarding Settings" subtitle="Upload your documents and let AI set up your onboarding." actions={actions}>
      {Form ? (
        <SettingsSaveContext.Provider value={saveCtx}>
          <div className="min-w-0 space-y-4">
            <a href="#overview" onClick={back} className="inline-flex items-center gap-1.5 rounded-lg text-sm font-semibold text-blue-700 hover:underline">
              <ArrowLeft className="h-4 w-4" aria-hidden="true" />Back to Settings
            </a>
            {msg && <Banner tone={msg.tone}>{msg.text}</Banner>}
            <Form />
          </div>
        </SettingsSaveContext.Provider>
      ) : (
        <div className="space-y-5" data-testid="settings-overview">
          {setupStatus?.enabled && <DocsSetupHero setupStatus={setupStatus} profileComplete={profileComplete} path={DOCS_SETUP_PATH} />}
          <SettingsKpiCards refreshKey={checkKey} />
          {hasSignature !== null && (
            <section id={SIGNATURE_ID} aria-label="Authorised signature" className="scroll-mt-24 space-y-3">
              {signatureMsg && <Banner tone={signatureMsg.tone}>{signatureMsg.text}</Banner>}
              <div className="rounded-2xl bg-white shadow-sm">
                <ImageCard kind="signature" hasImage={hasSignature} onMessage={setSignatureMsg}
                  onChanged={(res) => { setHasSignature(!!res?.settings?.has_signature); announceSettingsSaved(); }} />
              </div>
            </section>
          )}
        </div>
      )}
      {previewing && <DocumentsPreview onClose={() => setPreviewing(false)} />}
    </OnboardingLayout>
  );
}
