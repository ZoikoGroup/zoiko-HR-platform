import { KPI_CARD, KPI_GLOW, KPI_HINT, KPI_LABEL, KPI_VALUE, kpiTheme, toneFromClass } from "../ui/kpiTheme";

// accentColor (a text colour class, e.g. "text-emerald-600") picks the card's colour from the shared KPI theme
export default function StatCard({ label, value, sub, accentColor = "text-blue-600 dark:text-blue-300" }) {
  const t = kpiTheme(toneFromClass(accentColor, "blue"));
  return (
    <div className={`${KPI_CARD} ${t.card}`}>
      <span aria-hidden="true" className={KPI_GLOW} />
      <p className={`relative ${KPI_LABEL} ${t.label}`}>{label}</p>
      <p className={`relative mt-1.5 ${KPI_VALUE}`}>{value}</p>
      {sub && <p className={`relative mt-1 ${KPI_HINT}`}>{sub}</p>}
    </div>
  );
}
