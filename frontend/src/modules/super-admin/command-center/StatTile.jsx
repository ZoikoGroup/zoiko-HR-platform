import Sparkline from "../../../components/Sparkline";
import { formatDeltaPct, INK, INK_SOFT, EMERALD, RED } from "./format";
import KpiBox from "../../../components/ui/KpiBox";
import { kpiTheme, toneFromClass } from "../../../components/ui/kpiTheme";

export default function StatTile({ icon: Icon, iconGradient, title, valueDisplay, deltaPct, series, sparklineColor, tone }) {
  const deltaLabel = formatDeltaPct(deltaPct);
  const deltaPositive = (deltaPct ?? 0) >= 0;
  const k = tone || toneFromClass(iconGradient, "blue");
  const hasSeries = (series?.values?.length || 0) > 1;
  return (
    <KpiBox tone={k} icon={Icon} label={title} value={valueDisplay}
      hint={deltaLabel ? (
        <span className="font-semibold" style={{ color: deltaPositive ? EMERALD : RED }}>
          {deltaLabel} <span style={{ color: INK_SOFT, fontWeight: 500 }}>vs {hasSeries ? `${series.values.length}d ago` : "prior"}</span>
        </span>
      ) : null}>
      {hasSeries ? <div className="h-8 w-full"><Sparkline values={series.values} color={sparklineColor || kpiTheme(k).line} /></div> : null}
    </KpiBox>
  );
}
