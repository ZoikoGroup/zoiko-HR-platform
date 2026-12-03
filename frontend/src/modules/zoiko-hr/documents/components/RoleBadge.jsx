/**
 * Role badge for a person in Documents (Employee Documents list and an employee's page): managers, HR and admins stand
 * apart from employees at a glance. `role` / `label` come from the server row (role, role_label).
 */
const ROLE_TONES = {
  manager: "bg-indigo-50 text-indigo-700 border-indigo-200",
  hr_admin: "bg-fuchsia-50 text-fuchsia-700 border-fuchsia-200",
  admin: "bg-blue-50 text-blue-700 border-blue-200",
  super_admin: "bg-blue-50 text-blue-700 border-blue-200",
  billing_admin: "bg-cyan-50 text-cyan-700 border-cyan-200",
  employee: "bg-slate-50 text-slate-600 border-slate-200",
};

export default function RoleBadge({ role, label }) {
  return (
    <span className={`inline-flex items-center whitespace-nowrap rounded-full border px-2.5 py-0.5 text-xs font-semibold ${ROLE_TONES[role] || ROLE_TONES.employee}`}>
      {label || "Employee"}
    </span>
  );
}
