import React from 'react';
import { KPI_CARD, KPI_GLOW, KPI_ICON, KPI_LABEL, KPI_VALUE, kpiTheme } from './ui/kpiTheme';

// the card's colour names → the shared KPI tones (components/ui/kpiTheme.js)
const TONE = {
  teal: 'teal', green: 'green', emerald: 'green', payroll: 'green',
  blue: 'blue', employee: 'blue',
  orange: 'amber', amber: 'amber', tax: 'amber',
  purple: 'violet', finance: 'violet', rose: 'pink', pink: 'pink',
  alert: 'red',
};

export default function StatCard({ icon: Icon, title, value, loading, color = 'teal', trend, suffix }) {
  const t = kpiTheme(TONE[color] || color);
  return (
    <div className={`${KPI_CARD} ${t.card}`}>
      <span aria-hidden="true" className={KPI_GLOW} />
      <div className="relative flex items-start justify-between gap-3">
        <div className="min-w-0 flex-1">
          <p className={`${KPI_LABEL} ${t.label}`} title={typeof title === 'string' ? title : undefined}>{title}</p>
          {loading ? (
            <div className="mt-1.5 h-7 w-16 animate-pulse rounded-[10px] bg-white/70 dark:bg-white/10" />
          ) : (
            <p className={`mt-1.5 ${KPI_VALUE}`}>
              {value ?? '—'}
              {suffix && <span className="ml-1 text-sm font-bold text-slate-500 dark:text-slate-400">{suffix}</span>}
            </p>
          )}
          {trend && !loading && (
            <div className="mt-1.5 flex items-center gap-1">
              <div className="h-1.5 w-1.5 rounded-full bg-emerald-500" />
              <span className="text-[11px] font-bold text-emerald-700 dark:text-emerald-300">{trend}</span>
            </div>
          )}
        </div>
        {Icon && (
          <div className={`${KPI_ICON} ${t.icon}`}>
            <Icon className="h-5 w-5" />
          </div>
        )}
      </div>
    </div>
  );
}
