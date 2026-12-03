import { ChevronRight } from "lucide-react";
import { KPI_CARD, KPI_GLOW, KPI_HINT, KPI_LABEL, KPI_VALUE, kpiTheme, toneFromClass } from "../ui/kpiTheme";

// accentColor (a text colour class, e.g. "text-emerald-600") picks the card's colour from the shared KPI theme.
// With onClick the whole card is a button that opens what it counts (BUG-26): pointer, hover lift and a "View" hint.
export default function StatCard({ label, value, sub, accentColor = "text-blue-600 dark:text-blue-300", onClick, ariaLabel }) {
  const t = kpiTheme(toneFromClass(accentColor, "blue"));
  const body = (
    <>
      <span aria-hidden="true" className={KPI_GLOW} />
      <p className={`relative ${KPI_LABEL} ${t.label}`}>{label}</p>
      <p className={`relative mt-1.5 ${KPI_VALUE}`}>{value}</p>
      {sub && <p className={`relative mt-1 ${KPI_HINT}`}>{sub}</p>}
      {onClick && (
        <span aria-hidden="true" className="relative mt-auto inline-flex items-center gap-1 self-end pt-1 text-[11px] font-semibold text-slate-500 opacity-0 transition group-hover:opacity-100 dark:text-slate-300">
          View <ChevronRight className="h-3.5 w-3.5" />
        </span>
      )}
    </>
  );
  if (!onClick) return <div className={`${KPI_CARD} ${t.card}`}>{body}</div>;
  return (
    <button type="button" onClick={onClick} aria-label={ariaLabel || `Open ${label}`}
      className={`${KPI_CARD} ${t.card} w-full cursor-pointer text-left outline-none focus-visible:ring-2 focus-visible:ring-blue-400 focus-visible:ring-offset-2`}>
      {body}
    </button>
  );
}
