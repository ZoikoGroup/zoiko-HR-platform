import { Search } from "lucide-react";
import KpiBox from "./ui/KpiBox";
import { toneFromColor } from "./ui/kpiTheme";

export function SearchInput({ placeholder = "Search..." }) {
  return (
    <div className="flex items-center gap-3 rounded-2xl border border-[#ECEBF5] bg-white px-3.5 py-2.5 shadow-sm">
      <Search className="w-4 h-4 text-[#847FA0]" />
      <input
        type="search"
        placeholder={placeholder}
        className="flex-1 bg-transparent text-[13px] text-[#170F35] outline-none placeholder:text-[#847FA0]"
      />
    </div>
  );
}

export function TopBarButton({ icon: Icon, label, primary = false }) {
  return (
    <button
      type="button"
      className={`flex items-center gap-2 px-3.5 py-2 rounded-xl text-[13px] font-medium border transition-colors whitespace-nowrap ${
        primary
          ? "bg-gradient-to-r from-[#4524B9] to-[#6E35DF] text-white border-transparent"
          : "bg-white text-[#170F35] border-[#ECEBF5] hover:bg-[#F5F4FB]"
      }`}
    >
      <Icon className="w-4 h-4" strokeWidth={2} />
      {label}
    </button>
  );
}

export function StatCard({ label, icon: Icon, iconBg = "#4C2CC5", value, sub, metrics, tone }) {
  return (
    <KpiBox tone={tone || toneFromColor(iconBg, "violet")} icon={Icon} label={label} value={value} hint={sub}>
      {metrics ? (
        <div className="flex flex-wrap gap-4 border-t border-black/5 pt-3 dark:border-white/10">
          {metrics.map((m) => (
            <div key={m.label}>
              <p className="text-[13px] font-bold" style={{ color: m.color }}>{m.value}</p>
              <p className="text-[10.5px] text-slate-500 dark:text-slate-400">{m.label}</p>
            </div>
          ))}
        </div>
      ) : null}
    </KpiBox>
  );
}
