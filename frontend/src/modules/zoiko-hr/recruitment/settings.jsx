/*
 * Recruitment → Settings (HR and organisation admins): the offer letter every offer is made from, how offers are approved,
 * and candidate privacy (contact, how long data is kept, talent pool, CV reading).
 */
import { useEffect } from "react";
import { useLocation } from "react-router-dom";
import { RecruitmentLayout } from "./ui";
import RecruitmentPrivacySettings from "./PrivacySettings";
import OfferLetterTemplateSettings from "./OfferLetterTemplateSettings";

export default function RecruitmentSettings() {
  // "Offer letter setup" on Offer Management links here (#own-offer-letter): bring that section into view
  const { hash } = useLocation();
  useEffect(() => {
    if (!hash) return undefined;
    const t = setTimeout(() => document.getElementById(hash.slice(1))?.scrollIntoView?.({ behavior: "smooth", block: "start" }), 150);
    return () => clearTimeout(t);
  }, [hash]);
  return (
    <RecruitmentLayout title="Recruitment Settings" breadcrumbTitle="Settings"
      subtitle="Offer letter, offer approval and candidate privacy.">
      <div className="mx-auto max-w-4xl space-y-6">
        <OfferLetterTemplateSettings />
        <RecruitmentPrivacySettings embedded />
      </div>
    </RecruitmentLayout>
  );
}
