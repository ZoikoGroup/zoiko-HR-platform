import { Briefcase, ShieldCheck, User, Users } from "lucide-react";

/**
 * Role badge for a person in Documents (Employee Documents list and an employee's page): managers, HR and admins stand
 * apart from employees at a glance (BUG-3: colour + icon, so it doesn't rely on colour alone). `role` / `label` come
 * from the server row (role, role_label).
 */
const ROLE_STYLES = {
  manager: { tone: "bg-indigo-50 text-indigo-700 border-indigo-200", icon: Users },
  hr_admin: { tone: "bg-fuchsia-50 text-fuchsia-700 border-fuchsia-200", icon: ShieldCheck },
  admin: { tone: "bg-blue-50 text-blue-700 border-blue-200", icon: ShieldCheck },
  super_admin: { tone: "bg-blue-50 text-blue-700 border-blue-200", icon: ShieldCheck },
  billing_admin: { tone: "bg-cyan-50 text-cyan-700 border-cyan-200", icon: Briefcase },
  employee: { tone: "bg-slate-50 text-slate-600 border-slate-200", icon: User },
};

/** Managers, HR and admins (everyone who isn't a plain employee) — the "Managers & admins" group. */
export const isManagerRole = (role) => Boolean(role) && role !== "employee";

export default function RoleBadge({ role, label }) {
  const { tone, icon: Icon } = ROLE_STYLES[role] || ROLE_STYLES.employee;
  return (
    <span className={`inline-flex items-center gap-1 whitespace-nowrap rounded-full border px-2.5 py-0.5 text-xs font-semibold ${tone}`}>
      <Icon size={12} aria-hidden="true" />
      {label || "Employee"}
    </span>
  );
}
