import { CalendarDays, ClipboardList, UserCheck, Clock, FileText, ArrowRight } from "lucide-react";
import { KPI_CARD, KPI_GLOW, KPI_HINT, KPI_ICON, KPI_LABEL, KPI_VALUE, kpiTheme, toneFromClass } from "../../../components/ui/kpiTheme";

function StatsCard({ title, value, icon: Icon, color, change }) {
  const t = kpiTheme(toneFromClass(color, "blue"));
  return (
    <div className={`${KPI_CARD} ${t.card}`}>
      <span aria-hidden="true" className={KPI_GLOW} />
      <div className="relative flex items-start justify-between gap-3">
        <div className="min-w-0">
          <p className={`${KPI_LABEL} ${t.label}`}>{title}</p>
          <p className={`mt-1.5 ${KPI_VALUE}`}>{value}</p>
          {change !== undefined && (
            <p className={`mt-1 flex items-center gap-1 ${KPI_HINT}`}>
              <ArrowRight size={12} className="text-emerald-600" />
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

function PendingCard({ title, count, icon: Icon, color }) {
  const t = kpiTheme(toneFromClass(color, "amber"));
  return (
    <div className={`${KPI_CARD} ${t.card} flex-row items-center gap-3 p-3`}>
      <div className={`${KPI_ICON} h-9 w-9 ${t.icon}`}>
        <Icon size={18} />
      </div>
      <div className="relative min-w-0">
        <p className={`${KPI_LABEL} ${t.label}`}>{title}</p>
        <p className="font-['Sora',system-ui,sans-serif] text-lg font-bold text-slate-900 dark:text-white">{count}</p>
      </div>
    </div>
  );
}

function SimpleBar({ label, value, max, color }) {
  const pct = max > 0 ? Math.round((value / max) * 100) : 0;
  return (
    <div className="flex items-center gap-3">
      <span className="text-xs text-gray-500 w-10 shrink-0">{label}</span>
      <div className="flex-1 h-5 bg-gray-100 rounded-full overflow-hidden">
        <div className={`h-full rounded-full transition-all duration-500 ${color}`} style={{ width: `${pct}%` }} />
      </div>
      <span className="text-xs font-medium text-gray-600 w-8 text-right">{value}</span>
    </div>
  );
}

function PieSegment({ label, value, total, color }) {
  const pct = total > 0 ? Math.round((value / total) * 100) : 0;
  return (
    <div className="flex items-center gap-2">
      <div className="w-2 h-2 rounded-full" style={{ backgroundColor: color }} />
      <span className="text-xs text-gray-500 flex-1">{label}</span>
      <span className="text-xs font-medium text-gray-700">{pct}% ({value})</span>
    </div>
  );
}

export { StatsCard, PendingCard, SimpleBar, PieSegment };
