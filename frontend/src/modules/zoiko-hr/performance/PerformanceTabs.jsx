// Performance has four sub-sections; every Performance page shows the same tab bar.
import { NavLink } from "react-router-dom";

export const PERFORMANCE_TABS = [
  { label: "Overview", href: "/zoiko-hr/performance" },
  { label: "Goals & OKRs", href: "/zoiko-hr/performance/goals" },
  { label: "Reviews & Appraisals", href: "/zoiko-hr/performance/reviews" },
  { label: "Probation & PIPs", href: "/zoiko-hr/performance/probation" },
];

export default function PerformanceTabs() {
  return (
    <nav aria-label="Performance sections" className="mb-6 flex gap-1 overflow-x-auto border-b border-gray-100 pb-1">
      {PERFORMANCE_TABS.map((t) => (
        <NavLink key={t.href} to={t.href} end={t.href === "/zoiko-hr/performance"}
          className={({ isActive }) => `whitespace-nowrap rounded-t-lg px-3 py-2 text-sm font-medium transition-colors ${
            isActive ? "border-b-2 border-indigo-600 bg-indigo-50/50 text-indigo-600" : "text-gray-500 hover:bg-gray-50 hover:text-gray-700"}`}>
          {t.label}
        </NavLink>
      ))}
    </nav>
  );
}
