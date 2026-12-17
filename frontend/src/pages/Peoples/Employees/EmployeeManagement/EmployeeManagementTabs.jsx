import { Link, useLocation } from "react-router-dom";

/**
 * The Employees module's tabs (HR Admin BUG-6). Each tab is its own URL, so refreshing or sharing the link opens the same
 * section, and only the section on screen is underlined. HR admins reach the employee list from their sidebar at
 * /hr-admin/employees, which counts as the Employees tab.
 */
export const EMPLOYEE_TABS = [
  { label: "Dashboard", href: "/zoiko-hr/employee-management" },
  { label: "Employees", href: "/zoiko-hr/employee-management/employees", also: ["/hr-admin/employees"] },
  { label: "Organization Structure", href: "/zoiko-hr/employee-management/organization" },
  { label: "Employee Lifecycle", href: "/zoiko-hr/employee-management/lifecycle" },
  { label: "Reports", href: "/zoiko-hr/employee-management/reports", also: ["/hr-admin/reports"] },
];

export function activeEmployeeTab(pathname) {
  const path = (pathname || "").replace(/\/+$/, "");
  const hit = (base) => path === base || path.startsWith(`${base}/`);
  // the dashboard is only its own exact address; every other tab owns its sub-pages (an employee's profile is under Employees)
  return EMPLOYEE_TABS.find((t) => (t.href === "/zoiko-hr/employee-management" ? path === t.href : hit(t.href) || (t.also || []).some(hit)))?.href || null;
}

export default function SubNav() {
  const { pathname } = useLocation();
  const active = activeEmployeeTab(pathname);
  return (
    <nav aria-label="Employees sections" className="flex gap-1 overflow-x-auto pb-1 mb-6 border-b border-gray-100">
      {EMPLOYEE_TABS.map((item) => {
        const on = item.href === active;
        return (
          <Link key={item.href} to={item.href} aria-current={on ? "page" : undefined}
            className={`whitespace-nowrap px-3 py-2 text-sm font-medium rounded-t-lg transition-colors ${on ? "text-blue-600 border-b-2 border-blue-600 bg-blue-50/50" : "text-gray-500 hover:text-gray-700 hover:bg-gray-50"}`}>
            {item.label}
          </Link>
        );
      })}
    </nav>
  );
}
