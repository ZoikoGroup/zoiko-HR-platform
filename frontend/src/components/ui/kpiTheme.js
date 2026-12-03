/**
 * components/ui/kpiTheme.js
 * -------------------------
 * The one look of every KPI / stat box in the platform: a soft fill of the card's own colour, a matching border, a solid
 * icon tile in that colour and a dark figure. All KPI components (module KpiCard, StatTile, StatCard, StatsCard,
 * MetricCard, …) take their classes from here, so a row of boxes always matches: same height, same padding, same type.
 *
 * Tones: blue, green, amber, red, violet, teal, pink, sky, slate; common aliases (emerald, success, orange, yellow,
 * warning, rose, danger, purple, indigo, cyan, gray, neutral, …) map onto them.
 */

export const KPI_THEME = {
  blue: {
    card: "border-blue-200/80 bg-gradient-to-br from-blue-100/70 via-blue-50 to-white dark:border-blue-800/60 dark:from-blue-950/50 dark:via-blue-950/25 dark:to-[#1e293b]",
    icon: "bg-blue-600 text-white shadow-blue-600/30", label: "text-blue-900/70 dark:text-blue-200/80", accent: "text-blue-700 dark:text-blue-300",
    bar: "bg-blue-500", track: "bg-blue-100 dark:bg-blue-900/40", line: "#2563eb",
  },
  green: {
    card: "border-emerald-200/80 bg-gradient-to-br from-emerald-100/70 via-emerald-50 to-white dark:border-emerald-800/60 dark:from-emerald-950/50 dark:via-emerald-950/25 dark:to-[#1e293b]",
    icon: "bg-emerald-600 text-white shadow-emerald-600/30", label: "text-emerald-900/70 dark:text-emerald-200/80", accent: "text-emerald-700 dark:text-emerald-300",
    bar: "bg-emerald-500", track: "bg-emerald-100 dark:bg-emerald-900/40", line: "#059669",
  },
  amber: {
    card: "border-amber-200/80 bg-gradient-to-br from-amber-100/70 via-amber-50 to-white dark:border-amber-800/60 dark:from-amber-950/50 dark:via-amber-950/25 dark:to-[#1e293b]",
    icon: "bg-amber-500 text-white shadow-amber-500/30", label: "text-amber-900/70 dark:text-amber-200/80", accent: "text-amber-700 dark:text-amber-300",
    bar: "bg-amber-500", track: "bg-amber-100 dark:bg-amber-900/40", line: "#d97706",
  },
  red: {
    card: "border-rose-200/80 bg-gradient-to-br from-rose-100/70 via-rose-50 to-white dark:border-rose-800/60 dark:from-rose-950/50 dark:via-rose-950/25 dark:to-[#1e293b]",
    icon: "bg-rose-600 text-white shadow-rose-600/30", label: "text-rose-900/70 dark:text-rose-200/80", accent: "text-rose-700 dark:text-rose-300",
    bar: "bg-rose-500", track: "bg-rose-100 dark:bg-rose-900/40", line: "#e11d48",
  },
  violet: {
    card: "border-violet-200/80 bg-gradient-to-br from-violet-100/70 via-violet-50 to-white dark:border-violet-800/60 dark:from-violet-950/50 dark:via-violet-950/25 dark:to-[#1e293b]",
    icon: "bg-violet-600 text-white shadow-violet-600/30", label: "text-violet-900/70 dark:text-violet-200/80", accent: "text-violet-700 dark:text-violet-300",
    bar: "bg-violet-500", track: "bg-violet-100 dark:bg-violet-900/40", line: "#7c3aed",
  },
  teal: {
    card: "border-teal-200/80 bg-gradient-to-br from-teal-100/70 via-teal-50 to-white dark:border-teal-800/60 dark:from-teal-950/50 dark:via-teal-950/25 dark:to-[#1e293b]",
    icon: "bg-teal-600 text-white shadow-teal-600/30", label: "text-teal-900/70 dark:text-teal-200/80", accent: "text-teal-700 dark:text-teal-300",
    bar: "bg-teal-500", track: "bg-teal-100 dark:bg-teal-900/40", line: "#0d9488",
  },
  pink: {
    card: "border-pink-200/80 bg-gradient-to-br from-pink-100/70 via-pink-50 to-white dark:border-pink-800/60 dark:from-pink-950/50 dark:via-pink-950/25 dark:to-[#1e293b]",
    icon: "bg-pink-600 text-white shadow-pink-600/30", label: "text-pink-900/70 dark:text-pink-200/80", accent: "text-pink-700 dark:text-pink-300",
    bar: "bg-pink-500", track: "bg-pink-100 dark:bg-pink-900/40", line: "#db2777",
  },
  sky: {
    card: "border-sky-200/80 bg-gradient-to-br from-sky-100/70 via-sky-50 to-white dark:border-sky-800/60 dark:from-sky-950/50 dark:via-sky-950/25 dark:to-[#1e293b]",
    icon: "bg-sky-600 text-white shadow-sky-600/30", label: "text-sky-900/70 dark:text-sky-200/80", accent: "text-sky-700 dark:text-sky-300",
    bar: "bg-sky-500", track: "bg-sky-100 dark:bg-sky-900/40", line: "#0284c7",
  },
  slate: {
    card: "border-slate-300/80 bg-gradient-to-br from-slate-100 via-slate-50 to-white dark:border-slate-600/60 dark:from-slate-800/70 dark:via-slate-800/40 dark:to-[#1e293b]",
    icon: "bg-slate-800 text-white shadow-slate-800/25 dark:bg-slate-200 dark:text-slate-900", label: "text-slate-600 dark:text-slate-300", accent: "text-slate-700 dark:text-slate-200",
    bar: "bg-slate-600", track: "bg-slate-200 dark:bg-slate-700", line: "#475569",
  },
};

const ALIASES = {
  emerald: "green", success: "green", positive: "green", lime: "green",
  orange: "amber", yellow: "amber", warning: "amber", gold: "amber",
  rose: "red", danger: "red", error: "red", negative: "red",
  purple: "violet", indigo: "violet", fuchsia: "violet",
  cyan: "teal", sky: "sky", info: "sky", primary: "blue", navy: "blue",
  gray: "slate", grey: "slate", neutral: "slate", zinc: "slate", stone: "slate", default: "slate",
};

/** The KPI classes for a tone name (any alias; unknown → blue). */
export function kpiTheme(tone) {
  const key = String(tone || "blue").toLowerCase();
  return KPI_THEME[key] || KPI_THEME[ALIASES[key]] || KPI_THEME.blue;
}

/** Guess a tone from a Tailwind colour class someone passed in ("text-emerald-600", "bg-orange-100" …). */
export function toneFromClass(cls, fallback = "blue") {
  const m = /(?:text|bg|from|border)-([a-z]+)-\d{2,3}/.exec(String(cls || ""));
  return m ? (KPI_THEME[m[1]] ? m[1] : ALIASES[m[1]] || fallback) : fallback;
}

/** Guess a tone from a hex colour ("#10B981" → green), or from a Tailwind class / tone name as a fallback. */
export function toneFromColor(color, fallback = "blue") {
  const s = String(color || "").trim();
  const m = /^#?([0-9a-f]{6}|[0-9a-f]{3})$/i.exec(s);
  if (!m) return KPI_THEME[s.toLowerCase()] ? s.toLowerCase() : ALIASES[s.toLowerCase()] || toneFromClass(s, fallback);
  let h = m[1];
  if (h.length === 3) h = h.split("").map((c) => c + c).join("");
  const [r, g, b] = [0, 2, 4].map((i) => parseInt(h.slice(i, i + 2), 16) / 255);
  const max = Math.max(r, g, b);
  const min = Math.min(r, g, b);
  if (max === 0 || (max - min) / max < 0.35) return "slate";     // greys and near-greys
  let hue;
  if (max === r) hue = ((g - b) / (max - min)) % 6;
  else if (max === g) hue = (b - r) / (max - min) + 2;
  else hue = (r - g) / (max - min) + 4;
  hue = (hue * 60 + 360) % 360;
  if (hue < 15 || hue >= 345) return "red";
  if (hue < 55) return "amber";
  if (hue < 165) return "green";
  if (hue < 186) return "teal";
  if (hue < 205) return "sky";
  if (hue < 240) return "blue";
  if (hue < 290) return "violet";
  return "pink";
}

// shared structure, so every KPI box lines up with every other one
export const KPI_CARD = "group relative flex h-full min-w-0 flex-col overflow-hidden rounded-2xl border p-4 shadow-[0_2px_10px_rgba(10,17,40,0.05)] transition-all duration-300 hover:-translate-y-0.5 hover:shadow-[0_12px_26px_-10px_rgba(10,17,40,0.18)]";
export const KPI_ICON = "grid h-10 w-10 shrink-0 place-items-center rounded-xl shadow-md transition-transform duration-300 group-hover:scale-105";
export const KPI_LABEL = "text-xs font-semibold uppercase leading-snug tracking-wide line-clamp-2";
export const KPI_VALUE = "font-['Sora',system-ui,sans-serif] text-2xl font-bold leading-tight tracking-tight text-slate-900 dark:text-white";
export const KPI_HINT = "text-[11px] leading-snug text-slate-500 dark:text-slate-400";
export const KPI_GLOW = "pointer-events-none absolute -right-8 -top-10 h-24 w-24 rounded-full bg-white/50 blur-2xl dark:bg-white/5";
