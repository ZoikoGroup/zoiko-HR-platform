/*
 * Recruitment → Settings (HR and organisation admins): the organisation's own offer letter ("Your offer letter": upload a
 * sample, confirm its details, use it for every offer) and the recruitment privacy settings — privacy contact, candidate
 * data retention, talent-pool opt-in, CV-parsing notice, the confirmation when offer conditions clear, and offer letters
 * without approval. The privacy settings used to open from a "Privacy settings" button on Candidates (QA bug 9).
 */
import { RecruitmentLayout } from "./ui";
import RecruitmentPrivacySettings from "./PrivacySettings";
import OfferLetterTemplateSettings from "./OfferLetterTemplateSettings";

export default function RecruitmentSettings() {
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
