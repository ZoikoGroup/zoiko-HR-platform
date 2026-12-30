/*
 * Zoiko HR › Company Profile: the one page for the organisation's own details. The form is the same Company Profile the
 * onboarding documents print from (onboarding/CompanyProfileSettings.jsx); the cards above it lead to the related
 * settings that live elsewhere.
 */
import { useContext } from "react";
import { Link } from "react-router-dom";
import { ArrowRight, Building2, Check, Landmark, Users } from "lucide-react";
import HRPage from "../../components/HRPage";
import { AuthContext } from "../../context/AuthContext";
import { ROLES } from "../../config/roles";
import CompanyProfileSettings from "./onboarding/CompanyProfileSettings";
import { SettingsSaveContext, useSettingsSave } from "./onboarding/settingsUi";
import { Banner } from "./onboarding/docs-setup/shared";
import { PrimaryButton, SecondaryButton } from "./recruitment/ui";

export const COMPANY_PROFILE_PATH = "/zoiko-hr/company-profile";

export function relatedLinks(role) {
  const orgAdmin = role === ROLES.ADMIN;
  return [
    { to: orgAdmin ? "/organization-admin/organization" : "/hr-admin/my-organization", icon: Building2, title: "My Organization",
      text: "Name and logo people see in the app and in emails" },
    ...(orgAdmin ? [{ to: "/organization-admin/legal-entities", icon: Landmark, title: "Legal Entities",
      text: "The registered employers and who signs for them" }] : []),
    { to: "/zoiko-hr/onboarding/settings#onboarding-profiles", icon: Users, title: "Employee categories",
      text: "The employee types your notice rules and offers use" },
  ];
}

export default function CompanyProfilePage() {
  const auth = useContext(AuthContext);
  const { ctx, anyDirty, saving, msg, save, discard } = useSettingsSave();
  const leave = (e) => {
    if (anyDirty && !window.confirm("Leave without saving your changes?")) e.preventDefault();
  };
  return (
    <HRPage title="Company Profile" subtitle="Your company's legal details, contacts, signatory and notice period rules."
      actions={(
        <>
          <SecondaryButton onClick={discard} disabled={!anyDirty || saving}>Discard changes</SecondaryButton>
          <PrimaryButton icon={Check} onClick={save} disabled={!anyDirty || saving}>{saving ? "Saving…" : "Save changes"}</PrimaryButton>
        </>
      )}>
      <div className="min-w-0 space-y-5">
        {msg && <Banner tone={msg.tone}>{msg.text}</Banner>}
        <nav aria-label="Related company settings" className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
          {relatedLinks(auth?.role || auth?.user?.role).map(({ to, icon: Icon, title, text }) => (
            <Link key={to} to={to} onClick={leave}
              className="flex items-center gap-3 rounded-2xl border border-gray-200 bg-white p-4 hover:border-blue-300 hover:bg-blue-50/40 focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-500">
              <Icon className="h-5 w-5 shrink-0 text-blue-600" aria-hidden="true" />
              <span className="min-w-0 flex-1">
                <span className="block text-sm font-semibold text-gray-900">{title}</span>
                <span className="block text-xs text-gray-500">{text}</span>
              </span>
              <ArrowRight className="h-4 w-4 shrink-0 text-gray-400" aria-hidden="true" />
            </Link>
          ))}
        </nav>
        <SettingsSaveContext.Provider value={ctx}><CompanyProfileSettings /></SettingsSaveContext.Provider>
      </div>
    </HRPage>
  );
}
