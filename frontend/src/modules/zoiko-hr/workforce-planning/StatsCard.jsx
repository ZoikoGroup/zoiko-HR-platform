import { Briefcase, Target, Users, DollarSign, TrendingUp, UserPlus } from "lucide-react";
import { KPI_CARD, KPI_GLOW, KPI_HINT, KPI_ICON, KPI_LABEL, KPI_VALUE, kpiTheme, toneFromClass } from "../../../components/ui/kpiTheme";

function StatsCard({ title, value, icon: Icon, color, change }) {
  const t = kpiTheme(toneFromClass(color, "teal"));
  return (
    <div className={`${KPI_CARD} ${t.card}`}>
      <span aria-hidden="true" className={KPI_GLOW} />
      <div className="relative flex items-start justify-between gap-3">
        <div className="min-w-0">
          <p className={`${KPI_LABEL} ${t.label}`}>{title}</p>
          <p className={`mt-1.5 ${KPI_VALUE}`}>{value}</p>
          {change !== undefined && (
            <p className={`mt-1 flex items-center gap-1 ${KPI_HINT}`}>
              <svg className="h-3 w-3 text-emerald-600" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M5 10l7-7m0 0l7 7m-7 0v18m0-13H6" />
              </svg>
              {change} from last month
            </p>
          )}
        </div>
        {Icon && (
          <div className={`${KPI_ICON} ${t.icon}`}>
            <Icon size={20} />
          </div>
        )}
      </div>
    </div>
  );
}

function DataTable({ columns, data }) {
  if (!data || data.length ===0) {
    return <div className="text-center py-8 text-gray-400">No data available</div>;
  }

  return (
    <div className="bg-white rounded-xl border border-gray-200 overflow-hidden">
      <table className="w-full">
        <thead>
          <tr className="border-b border-gray-100 bg-gray-50">
            {columns.map((col) => (
              <th key={col.key} className="text-left px-4 py-3 text-xs font-semibold text-gray-600">
                {col.label}
              </th>
            ))}
          </tr>
        </thead>
        <tbody className="divide-y divide-gray-50">
          {data.map((row, idx) => (
            <tr key={idx} className="hover:bg-gray-50 transition-colors">
              {columns.map((col) => (
                <td key={col.key} className="px-4 py-3 text-sm">
                  {col.render ? col.render(row[col.key], row) : row[col.key]}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export { StatsCard, DataTable };
