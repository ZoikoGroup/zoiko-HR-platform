// The Zoiko HR loading symbol: the brand's wave of people drawn by a moving light, with the three heads rising one after
// another. `tile` (md / lg) puts it on the app-icon tile with a turning ring; `sm` is the bare mark for one line of text.
// The movement is in portal.css (zhr-loader-*) and stops for people who ask their device for less motion.
import { useId } from "react";

const WAVE = "M703.45,497.74c-29.46,0-53.44,30.11-53.44,67.13v75.8c0,30.87-18.97,55.98-42.29,55.98s-42.29-25.11-42.29-55.98v-195.71c0-37.02-23.97-67.13-53.44-67.13s-53.44,30.12-53.44,67.13v195.71c0,30.87-18.97,55.98-42.29,55.98s-42.29-25.11-42.29-55.98v-75.8c0-37.02-23.97-67.13-53.44-67.13s-53.44,30.11-53.44,67.13v42.64c0,3.08,2.5,5.58,5.58,5.58s5.58-2.5,5.58-5.58v-42.64c0-30.87,18.97-55.98,42.29-55.98s42.29,25.11,42.29,55.98v75.8c0,37.02,23.97,67.13,53.44,67.13s53.44-30.11,53.44-67.13v-195.71c0-30.87,18.97-55.98,42.29-55.98s42.29,25.11,42.29,55.98v195.71c0,37.02,23.97,67.13,53.44,67.13s53.44-30.11,53.44-67.13v-75.8c0-30.87,18.97-55.98,42.29-55.98s42.29,25.11,42.29,55.98v42.64c0,3.08,2.5,5.58,5.58,5.58s5.58-2.5,5.58-5.58v-42.64c0-37.02-23.97-67.13-53.44-67.13Z";
const HEADS = [[320.56, 417.93, "#4bc5d4"], [512, 303.57, "#eec23b"], [703.45, 432.79, "#4bc5d4"]];

function Mark({ onTile, className }) {
  const id = `zl${useId().replace(/[^a-zA-Z0-9]/g, "")}`;
  const base = onTile ? "rgba(255,255,255,.6)" : "#93b4e8";
  const light = onTile ? "#ffffff" : "#1d4ed8";
  return (
    <svg viewBox="220 200 590 560" className={className} aria-hidden="true" focusable="false">
      <defs>
        <clipPath id={`${id}c`}><path d={WAVE} /></clipPath>
        <linearGradient id={`${id}g`}>
          <stop offset="0" stopColor={light} stopOpacity="0" /><stop offset=".5" stopColor={light} /><stop offset="1" stopColor={light} stopOpacity="0" />
        </linearGradient>
      </defs>
      {/* the outline gives the thin wave enough weight at small sizes */}
      <path d={WAVE} fill={base} stroke={base} strokeWidth={onTile ? 14 : 22} />
      <g clipPath={`url(#${id}c)`}><rect className="zhr-loader-light" x="-120" y="200" width="340" height="560" fill={`url(#${id}g)`} /></g>
      {HEADS.map(([cx, cy, fill], i) => (
        <circle key={cx} className="zhr-loader-head" style={{ animationDelay: `${i * 0.18}s` }} cx={cx} cy={cy} r="38" fill={fill} />
      ))}
    </svg>
  );
}

const TILE = { md: ["m-2 h-14 w-14 rounded-2xl", "h-8 w-8"], lg: ["m-3 h-20 w-20 rounded-3xl", "h-12 w-12"] };

/** size: "sm" (inline), "md" or "lg" (centred, on the tile). `label` is announced; `detail` is a second, quieter line. */
export default function ZoikoLoader({ size = "md", label = "Loading…", detail, className = "" }) {
  if (size === "sm") {
    return (
      <span role="status" className={`inline-flex items-center gap-2 text-sm text-gray-600 ${className}`}>
        <Mark className="h-6 w-6 shrink-0" />{label}
      </span>
    );
  }
  const [tile, mark] = TILE[size] || TILE.md;
  return (
    <div role="status" className={`flex flex-col items-center justify-center gap-4 text-center ${className}`}>
      <span className="relative grid place-items-center p-2">
        <span className="zhr-loader-ring absolute inset-0 rounded-full" aria-hidden="true" />
        <span className={`relative grid place-items-center bg-gradient-to-br from-[#0b1b3f] to-[#0b5cab] shadow-lg shadow-blue-900/20 ${tile}`}>
          <Mark onTile className={mark} />
        </span>
      </span>
      <span>
        <span className="block text-sm font-semibold text-gray-900">{label}</span>
        {detail && <span className="mt-1 block text-xs text-gray-600">{detail}</span>}
      </span>
    </div>
  );
}
