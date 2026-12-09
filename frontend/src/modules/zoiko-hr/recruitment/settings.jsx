/*
 * Recruitment → Settings (HR and organisation admins): the organisation's own offer letter ("Your offer letter": upload a
 * sample, confirm its details, use it for every offer) and the recruitment privacy settings — privacy contact, candidate
 * data retention, talent-pool opt-in, CV-parsing notice, the confirmation when offer conditions clear, and offer letters
 * without approval. The privacy settings used to open from a "Privacy settings" button on Candidates (QA bug 9).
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
      subtitle="Your offer letter, candidate privacy, data retention and how offer letters are approved.">
      <div className="mx-auto max-w-4xl space-y-6">
        <OfferLetterTemplateSettings />
        <RecruitmentPrivacySettings embedded />
      </div>
    </RecruitmentLayout>
  );
}
