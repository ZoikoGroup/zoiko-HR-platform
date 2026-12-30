import { NavLink } from "react-router-dom";
import HRPage from "../../../components/HRPage";
import { useAuth } from "../../../context/AuthContext";
import { isAllowedPathForRole } from "../../../hooks/useFilteredNavigation";

const NAV_ITEMS = [
  { label: "Dashboard", href: "/zoiko-hr/travel" },
  { label: "Requests", href: "/zoiko-hr/travel/requests" },
  { label: "Approvals", href: "/zoiko-hr/travel/approvals" },
  { label: "Expenses", href: "/zoiko-hr/travel/expenses" },
  { label: "Settings", href: "/zoiko-hr/travel/settings" },
];

function SubNav() {
  const role = useAuth()?.user?.role;
  return (
    <div className="flex gap-1 overflow-x-auto pb-1 mb-6 border-b border-gray-100 dark:border-[#334155]">
      {NAV_ITEMS.filter((item) => isAllowedPathForRole(item.href, role)).map((item) => (
        <NavLink
          key={item.href}
          to={item.href}
          end={item.href === "/zoiko-hr/travel"}
          className={({ isActive }) =>
            `whitespace-nowrap px-4 py-2.5 text-sm font-semibold rounded-t-xl transition-all duration-200 ${
              isActive ? "text-blue-600 border-b-2 border-blue-600 bg-blue-50/40 dark:bg-blue-950/40" : "text-gray-500 dark:text-slate-400 hover:text-gray-700 dark:hover:text-slate-200 hover:bg-gray-50 dark:hover:bg-[#334155]/50"
            }`
          }
        >
          {item.label}
        </NavLink>
      ))}
    </div>
  );
}

export default function TravelLayout({ title, subtitle, children }) {
  return (
    <HRPage title={title} subtitle={subtitle}>
      <SubNav />
      {children}
    </HRPage>
  );
}
