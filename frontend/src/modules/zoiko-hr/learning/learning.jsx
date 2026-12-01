import { useMemo } from "react";
import { useLocation, useNavigate } from "react-router-dom";
import { Award, BookOpen, ClipboardCheck, GraduationCap, LayoutDashboard, UserCheck } from "lucide-react";
import { getStoredUser } from "../../../service/api";
import { activeLearningTab, learningTabHref, learningTabsFor } from "../../../utils/learningAccess";
import { ModuleHero, heroTabClass } from "../../../components/ui/moduleKit";

import LearningDashboard from "./dashboard.jsx";
import LearningCourses from "./courses.jsx";
import LearningAssessments from "./assessments.jsx";
import LearningTrainingPrograms from "./training-programs.jsx";
import LearningEnrollments from "./enrollments.jsx";
import LearningCertifications from "./certifications.jsx";

const PAGES = {
  dashboard: LearningDashboard,
  courses: LearningCourses,
  enrollments: LearningEnrollments,
  "training-programs": LearningTrainingPrograms,
  assessments: LearningAssessments,
  certifications: LearningCertifications,
};

// each section's icon and the line under the heading while it is open
const SECTION = {
  dashboard: { icon: LayoutDashboard, subtitle: "How learning is going across the organization: courses, enrollments, completions and reviews." },
  courses: { icon: BookOpen, subtitle: "The course catalog: add courses, keep their details complete and assign them to people." },
  enrollments: { icon: UserCheck, subtitle: "Who is enrolled in which course, their progress and completion." },
  "training-programs": { icon: GraduationCap, subtitle: "Scheduled training sessions, their trainers, places and participants." },
  assessments: { icon: ClipboardCheck, subtitle: "Quizzes and their questions, attempts and answers waiting for a mark." },
  certifications: { icon: Award, subtitle: "Certifications your people hold, with their issue and expiry dates." },
};

function storedUser() {
  try { return getStoredUser(); } catch { return null; }
}

/**
 * Learning & Development with a tab bar to every sub-page (audit L16). HR Admin and Org Admin see every tab; anyone else
 * (a manager) gets no link to the admin-only dashboard, reports or record screens. The HR Admin portal has a single route
 * (/hr-admin/learning), so its tabs are kept in ?tab=.
 */
export default function Learning() {
  const location = useLocation();
  const navigate = useNavigate();
  const tabs = useMemo(() => learningTabsFor(storedUser()), []);
  const activeTab = activeLearningTab(location.pathname, location.search, tabs);
  const Page = PAGES[activeTab];
  const section = SECTION[activeTab] || SECTION.courses;
  const current = tabs.find((t) => t.key === activeTab);

  const nav = (
    <nav aria-label="Learning sections" className="-mb-px mt-5">
      <div role="tablist" className="flex gap-1 overflow-x-auto">
        {tabs.map((t) => {
          const Icon = SECTION[t.key]?.icon || BookOpen;
          return (
            <button key={t.key} type="button" role="tab" aria-selected={activeTab === t.key}
              onClick={() => navigate(learningTabHref(location.pathname, t.key))}
              className={heroTabClass(activeTab === t.key)}>
              <Icon className="h-4 w-4" aria-hidden="true" />{t.label}
            </button>
          );
        })}
      </div>
    </nav>
  );

  return (
    <div className="min-h-full">
      <ModuleHero crumbs={["Zoiko HR", "Learning", current?.label || "Learning"]} title="Learning & Development"
        subtitle={section.subtitle} icon={section.icon} nav={nav} patternId="learning-grid" />
      <div className="pt-6">{Page && <Page isTab />}</div>
    </div>
  );
}
