/**
 * components/ui/KpiBox.jsx
 * ------------------------
 * The plain KPI box every dashboard uses when it has no special needs: soft fill in its tone, label and figure on the
 * left, a solid icon tile on the right, an optional hint line and an optional footer (trend, sparkline, small metrics).
 * Classes come from kpiTheme.js, so it matches KpiCard (recruitment), StatTile (module kit) and the shared StatCards.
 */
import { kpiTheme, KPI_CARD, KPI_GLOW, KPI_HINT, KPI_ICON, KPI_LABEL, KPI_VALUE } from "./kpiTheme";

export default function KpiBox({
  tone = "blue", icon: Icon, label, value, hint, badge, children, loading = false,
  to, linkAs: LinkAs, onClick, testId, iconTestId, valueClassName = "", className = "", title,
}) {
  const t = kpiTheme(tone);
  const shown = value === undefined || value === null || value === "" ? "–" : value;
  const body = (
    <>
      <span aria-hidden="true" className={KPI_GLOW} />
      <div className="relative flex items-start justify-between gap-3">
        <div className="min-w-0 text-left">
          <p className={`${KPI_LABEL} ${t.label}`} title={typeof label === "string" ? label : undefined}>{label}</p>
          <div className={`mt-1.5 ${KPI_VALUE} ${valueClassName}`} data-testid={testId} title={title}>
            {loading ? <span className="inline-block h-6 w-14 animate-pulse rounded bg-white/70 dark:bg-white/10" /> : shown}
          </div>
        </div>
        {Icon ? (
          <span className={`${KPI_ICON} ${t.icon}`} data-testid={iconTestId}>
            <Icon className="h-5 w-5" aria-hidden="true" />
          </span>
        ) : null}
      </div>
      {badge ? <div className="relative mt-2">{badge}</div> : null}
      {hint && !loading ? <div className={`relative mt-1.5 ${KPI_HINT}`}>{hint}</div> : null}
      {children ? <div className="relative mt-auto pt-3">{children}</div> : null}
    </>
  );
  const cls = `${KPI_CARD} ${t.card} ${className}`;
  // the page passes its own router link (Link / NavLink), so this file never imports the router
  if (to && LinkAs) return <LinkAs to={to} data-kpi="" className={`${cls} outline-none focus-visible:ring-2 focus-visible:ring-blue-400`}>{body}</LinkAs>;
  if (onClick) return <button type="button" data-kpi="" onClick={onClick} className={`${cls} w-full text-left`}>{body}</button>;
  return <div data-kpi="" className={cls}>{body}</div>;
}

/** "↑ +4% vs yesterday": the change line under a KPI figure. `trend` is up / down / flat (from the sign when left out). */
export function KpiTrend({ change, trend, label = "vs previous period", unit = "%" }) {
  if (change == null) return null;
  const dir = trend || (change > 0 ? "up" : change < 0 ? "down" : "flat");
  const cls = dir === "up" ? "bg-emerald-100/80 text-emerald-700 dark:bg-emerald-900/40 dark:text-emerald-300"
    : dir === "down" ? "bg-rose-100/80 text-rose-700 dark:bg-rose-900/40 dark:text-rose-300"
      : "bg-slate-100 text-slate-500 dark:bg-slate-800 dark:text-slate-400";
  const arrow = dir === "up" ? "↑" : dir === "down" ? "↓" : "→";
  return (
    <span className="inline-flex flex-wrap items-center gap-1.5">
      <span className={`inline-flex items-center gap-0.5 rounded-md px-1.5 py-0.5 text-[11px] font-bold ${cls}`}>
        {arrow} {change > 0 ? "+" : ""}{change}{unit}
      </span>
      {label ? <span className="text-[11px] font-medium text-slate-500 dark:text-slate-400">{label}</span> : null}
    </span>
  );
}
