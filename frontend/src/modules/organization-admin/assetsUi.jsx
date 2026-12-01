/*
 * Assets design kit: the shared look of the Assets screens Org Admins and HR Admins use (Overview, Inventory, Requests).
 * A navy header band in the sidebar's colours with the section tabs (as in Recruitment, Onboarding and Offboarding), KPI
 * tiles that also filter, section cards, status badges, an icon per kind of asset and a status distribution bar. Data comes
 * from the pages; nothing here invents a number.
 *
 * The tab links use react-router's NavLink inside a router and plain links outside one (the page tests render the pages
 * on their own).
 */
import { useInRouterContext, NavLink } from "react-router-dom";
import {
  Armchair, Camera, Car, ChevronRight, ClipboardList, CreditCard, HardDrive, Headphones, KeyRound, Keyboard, Laptop,
  LayoutDashboard, Monitor, Mouse, Package, Printer, Router, Server, Smartphone, Tablet,
} from "lucide-react";

export const ASSETS_NAV = [
  { label: "Overview", href: "/zoiko-hr/assets", icon: LayoutDashboard },
  { label: "Inventory", href: "/organization-admin/assets", icon: Package },
  { label: "Requests", href: "/organization-admin/assets/requests", icon: ClipboardList },
];

// ── tones ───────────────────────────────────────────────────────────────────────────────────────────────────────────
export const TONES = {
  blue: { tile: "bg-blue-50 text-blue-600 dark:bg-blue-900/30 dark:text-blue-300", bar: "bg-blue-500", line: "#3b82f6", ring: "ring-blue-300" },
  green: { tile: "bg-emerald-50 text-emerald-600 dark:bg-emerald-900/30 dark:text-emerald-300", bar: "bg-emerald-500", line: "#10b981", ring: "ring-emerald-300" },
  amber: { tile: "bg-amber-50 text-amber-600 dark:bg-amber-900/30 dark:text-amber-300", bar: "bg-amber-500", line: "#f59e0b", ring: "ring-amber-300" },
  violet: { tile: "bg-violet-50 text-violet-600 dark:bg-violet-900/30 dark:text-violet-300", bar: "bg-violet-500", line: "#8b5cf6", ring: "ring-violet-300" },
  red: { tile: "bg-rose-50 text-rose-600 dark:bg-rose-900/30 dark:text-rose-300", bar: "bg-rose-500", line: "#f43f5e", ring: "ring-rose-300" },
  gray: { tile: "bg-slate-100 text-slate-600 dark:bg-slate-700/50 dark:text-slate-300", bar: "bg-slate-400", line: "#94a3b8", ring: "ring-slate-300" },
  slate: { tile: "bg-slate-900 text-white dark:bg-slate-100 dark:text-slate-900", bar: "bg-slate-700", line: "#0f172a", ring: "ring-slate-400" },
};

// asset statuses and request statuses: label, tone
export const ASSET_STATUS = {
  available: { label: "Available", tone: "green" },
  assigned: { label: "Assigned", tone: "blue" },
  maintenance: { label: "Maintenance", tone: "amber" },
  retired: { label: "Retired", tone: "gray" },
  lost: { label: "Lost", tone: "red" },
};
export const REQUEST_STATUS = {
  pending: { label: "Pending", tone: "amber" },
  approved: { label: "Approved", tone: "blue" },
  fulfilled: { label: "Fulfilled", tone: "green" },
  rejected: { label: "Rejected", tone: "red" },
  cancelled: { label: "Cancelled", tone: "gray" },
};

const BADGE = {
  blue: "bg-blue-50 text-blue-700 ring-blue-200 dark:bg-blue-900/30 dark:text-blue-300 dark:ring-blue-800",
  green: "bg-emerald-50 text-emerald-700 ring-emerald-200 dark:bg-emerald-900/30 dark:text-emerald-300 dark:ring-emerald-800",
  amber: "bg-amber-50 text-amber-700 ring-amber-200 dark:bg-amber-900/30 dark:text-amber-300 dark:ring-amber-800",
  violet: "bg-violet-50 text-violet-700 ring-violet-200 dark:bg-violet-900/30 dark:text-violet-300 dark:ring-violet-800",
  red: "bg-rose-50 text-rose-700 ring-rose-200 dark:bg-rose-900/30 dark:text-rose-300 dark:ring-rose-800",
  gray: "bg-slate-100 text-slate-600 ring-slate-200 dark:bg-slate-700/40 dark:text-slate-300 dark:ring-slate-600",
};
const DOT = { blue: "bg-blue-500", green: "bg-emerald-500", amber: "bg-amber-500", violet: "bg-violet-500", red: "bg-rose-500", gray: "bg-slate-400" };

const cap = (s) => String(s || "").replace(/_/g, " ").replace(/^\w/, (c) => c.toUpperCase());

// ── page shell ──────────────────────────────────────────────────────────────────────────────────────────────────────
function TabLink({ item, active, children }) {
  const routed = useInRouterContext();
  const cls = (isActive) => `inline-flex items-center gap-2 whitespace-nowrap rounded-t-xl px-4 py-2.5 text-sm font-medium transition-colors ${
    isActive ? "bg-slate-50 text-[#0A1128] shadow-[0_-2px_8px_rgba(0,0,0,0.08)] dark:bg-[#0f172a] dark:text-white"
      : "text-slate-300 hover:bg-white/10 hover:text-white"}`;
  if (routed) {
    return <NavLink to={item.href} end className={({ isActive }) => cls(isActive || active)}>{children}</NavLink>;
  }
  return <a href={item.href} aria-current={active ? "page" : undefined} className={cls(active)}>{children}</a>;
}

/**
 * The Assets header band: breadcrumb, the page's icon, heading and subtitle, its actions, a few headline figures
 * (`highlights`: [{label, value}]) and the section tabs. `counts` puts a badge on a tab ({Requests: 4}).
 */
export function AssetsShell({ page, title, subtitle, icon: Icon = Package, actions, highlights = [], counts = {}, children }) {
  return (
    <div className="min-h-full">
      <header className="relative overflow-hidden rounded-3xl bg-gradient-to-r from-[#070D1E] via-[#0E1B38] to-[#142850] text-white shadow-[0_12px_36px_rgba(4,7,20,0.25)]">
        <div aria-hidden="true" className="pointer-events-none absolute -right-20 -top-28 h-72 w-72 rounded-full bg-blue-500/15 blur-3xl" />
        <div aria-hidden="true" className="pointer-events-none absolute -bottom-24 left-1/3 h-56 w-56 rounded-full bg-indigo-500/10 blur-3xl" />
        <svg aria-hidden="true" className="pointer-events-none absolute inset-0 h-full w-full opacity-[0.07]">
          <defs>
            <pattern id="assets-grid" width="28" height="28" patternUnits="userSpaceOnUse">
              <path d="M28 0H0V28" fill="none" stroke="white" strokeWidth="0.6" />
            </pattern>
          </defs>
          <rect width="100%" height="100%" fill="url(#assets-grid)" />
        </svg>
        <div className="relative px-4 pt-5 sm:px-6 lg:px-8">
          <nav aria-label="Breadcrumb" className="flex items-center gap-1.5 text-xs text-slate-400">
            <span>Organization</span><ChevronRight className="h-3 w-3" aria-hidden="true" />
            <span>Assets</span><ChevronRight className="h-3 w-3" aria-hidden="true" />
            <span className="text-slate-200">{page || title}</span>
          </nav>
          <div className="mt-3 flex flex-col gap-4 lg:flex-row lg:items-end lg:justify-between">
            <div className="flex min-w-0 items-start gap-4">
              <span className="grid h-12 w-12 shrink-0 place-items-center rounded-2xl bg-white/10 ring-1 ring-inset ring-white/15 backdrop-blur">
                <Icon className="h-6 w-6 text-blue-200" aria-hidden="true" />
              </span>
              <div className="min-w-0">
                <h1 className="font-['Sora',system-ui,sans-serif] text-2xl font-bold tracking-tight sm:text-[28px]">{title}</h1>
                {subtitle && <p className="mt-1 max-w-2xl text-sm text-slate-300">{subtitle}</p>}
              </div>
            </div>
            {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
          </div>
          {highlights.length > 0 && (
            <dl className="mt-5 flex flex-wrap gap-x-8 gap-y-2 border-t border-white/10 pt-4">
              {highlights.map((h) => (
                <div key={h.label} className="flex items-baseline gap-2">
                  <dt className="text-[11px] font-semibold uppercase tracking-wider text-slate-400">{h.label}</dt>
                  <dd className="font-['Sora',system-ui,sans-serif] text-lg font-semibold text-white">{h.value}</dd>
                </div>
              ))}
            </dl>
          )}
          <nav aria-label="Assets sections" className="-mb-px mt-5 flex gap-1 overflow-x-auto">
            {ASSETS_NAV.map((item) => {
              const TabIcon = item.icon;
              const count = counts[item.label] || 0;
              return (
                <TabLink key={item.href} item={item} active={item.label === page}>
                  <TabIcon className="h-4 w-4" aria-hidden="true" />{item.label}
                  {count > 0 && (
                    <span className="ml-0.5 min-w-[1.25rem] rounded-full bg-amber-500 px-1.5 text-center text-[11px] font-semibold leading-5 text-white"
                      aria-label={`${count} need attention`}>{count > 99 ? "99+" : count}</span>
                  )}
                </TabLink>
              );
            })}
          </nav>
        </div>
      </header>
      <div className="space-y-6 pt-6">{children}</div>
    </div>
  );
}

/** A header action: light on the navy band (primary) or glassy (secondary). */
export function HeaderButton({ icon: Icon, primary = false, children, ...props }) {
  return (
    <button type="button" {...props}
      className={`inline-flex items-center gap-2 rounded-xl px-4 py-2 text-sm font-semibold transition disabled:opacity-50 ${
        primary ? "bg-white text-[#0A1128] shadow-sm hover:bg-blue-50"
          : "bg-white/10 text-white ring-1 ring-inset ring-white/20 hover:bg-white/20"}`}>
      {Icon && <Icon size={16} aria-hidden="true" />}{children}
    </button>
  );
}

// ── KPI tiles ───────────────────────────────────────────────────────────────────────────────────────────────────────
/**
 * A figure with its icon, a coloured top edge and, when `of` is given, a bar showing its share of that total. With
 * `onClick` it is a filter button (`active` while that filter is on).
 */
export function StatTile({ label, value, icon: Icon, tone = "blue", of, hint, testId, onClick, active = false }) {
  const t = TONES[tone] || TONES.blue;
  const shown = value === undefined || value === null ? "..." : value;
  const pct = typeof value === "number" && typeof of === "number" && of > 0 ? Math.round((value / of) * 100) : null;
  const body = (
    <>
      <span aria-hidden="true" className="absolute inset-x-0 top-0 h-1 transition-all duration-300 group-hover:h-1.5" style={{ background: t.line }} />
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0 text-left">
          <p className="line-clamp-2 text-[11px] font-semibold uppercase leading-snug tracking-wide text-slate-400 sm:text-xs">{label}</p>
          <p className="mt-1 font-['Sora',system-ui,sans-serif] text-2xl font-bold text-slate-900 dark:text-slate-100" data-testid={testId}>{shown}</p>
        </div>
        {Icon && (
          <span className={`grid h-8 w-8 shrink-0 place-items-center rounded-xl transition-transform duration-300 group-hover:scale-105 sm:h-10 sm:w-10 ${t.tile}`}>
            <Icon className="h-4 w-4 sm:h-5 sm:w-5" aria-hidden="true" />
          </span>
        )}
      </div>
      {pct !== null ? (
        <div className="mt-3">
          <div className="h-1.5 overflow-hidden rounded-full bg-slate-100 dark:bg-slate-700">
            <div className={`h-full rounded-full ${t.bar} transition-all duration-500`} style={{ width: `${pct}%` }} />
          </div>
          <p className="mt-1.5 text-[11px] text-slate-400">{pct}% of {of}{hint ? ` · ${hint}` : ""}</p>
        </div>
      ) : hint ? <p className="mt-3 text-[11px] text-slate-400">{hint}</p> : null}
    </>
  );
  const cls = `group relative overflow-hidden rounded-2xl border bg-white p-4 shadow-[0_2px_10px_rgba(10,17,40,0.04)] transition-all duration-300 dark:bg-[#1e293b] ${
    active ? `border-transparent ring-2 ${t.ring}` : "border-slate-200/80 dark:border-[#334155]"}`;
  if (!onClick) return <div className={cls}>{body}</div>;
  return (
    <button type="button" onClick={onClick} aria-pressed={active} title={active ? "Show all" : `Show only: ${label}`}
      className={`${cls} w-full text-left hover:-translate-y-0.5 hover:shadow-[0_10px_24px_-8px_rgba(10,17,40,0.15)]`}>
      {body}
    </button>
  );
}

// ── cards ───────────────────────────────────────────────────────────────────────────────────────────────────────────
export function SectionCard({ title, subtitle, icon: Icon, actions, children, footer, bodyClass = "" }) {
  return (
    <section className="overflow-hidden rounded-2xl border border-slate-200/80 bg-white shadow-[0_2px_12px_rgba(10,17,40,0.04)] dark:border-[#334155] dark:bg-[#1e293b]">
      {(title || actions) && (
        <div className="flex flex-col gap-3 border-b border-slate-100 bg-gradient-to-r from-slate-50 to-white px-5 py-4 dark:border-[#334155] dark:from-[#1e293b] dark:to-[#1e293b] lg:flex-row lg:items-center lg:justify-between">
          <div className="flex items-center gap-3">
            {Icon && <span className="grid h-9 w-9 place-items-center rounded-xl bg-[#0E1B38] text-blue-200"><Icon size={17} aria-hidden="true" /></span>}
            <div>
              {title && <h2 className="text-base font-bold text-slate-900 dark:text-slate-100">{title}</h2>}
              {subtitle && <p className="text-xs text-slate-500 dark:text-slate-400">{subtitle}</p>}
            </div>
          </div>
          {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
        </div>
      )}
      <div className={bodyClass}>{children}</div>
      {footer}
    </section>
  );
}

export function StatusBadge({ status, map = ASSET_STATUS }) {
  const s = map[status] || { label: cap(status || "unknown"), tone: "gray" };
  return (
    <span className={`inline-flex items-center gap-1.5 whitespace-nowrap rounded-full px-2.5 py-1 text-xs font-semibold ring-1 ring-inset ${BADGE[s.tone]}`}>
      <span aria-hidden="true" className={`h-1.5 w-1.5 rounded-full ${DOT[s.tone]}`} />{s.label}
    </span>
  );
}

export function Pill({ tone = "gray", children, title }) {
  return <span title={title} className={`inline-flex items-center gap-1 whitespace-nowrap rounded-full px-2 py-0.5 text-[11px] font-semibold ring-1 ring-inset ${BADGE[tone] || BADGE.gray}`}>{children}</span>;
}

/** The kind of asset, as an icon: from its name, then its category. */
const GLYPHS = [
  [/laptop|notebook|macbook/i, Laptop], [/monitor|display|screen|tv/i, Monitor], [/phone|mobile|sim/i, Smartphone],
  [/tablet|ipad/i, Tablet], [/keyboard/i, Keyboard], [/mouse/i, Mouse], [/head(set|phone)|earphone/i, Headphones],
  [/print|scan/i, Printer], [/router|switch|network|wi-?fi/i, Router], [/server|desktop|computer|cpu|tower/i, Server],
  [/chair|desk|furniture|table|sofa|cabinet/i, Armchair], [/card|badge|access|\bid\b/i, CreditCard],
  [/licen[cs]e|software|subscription/i, KeyRound], [/vehicle|car|bike|van/i, Car], [/camera|webcam/i, Camera],
  [/drive|disk|storage|ssd|hdd/i, HardDrive], [/projector|av|audio|video|speaker/i, Monitor],
  [/it equipment|hardware|electronic/i, Laptop], [/peripheral/i, Keyboard],
];
export function assetGlyph(name, category) {
  for (const text of [name, category]) {
    const hit = GLYPHS.find(([re]) => re.test(String(text || "")));
    if (hit) return hit[1];
  }
  return Package;
}
const GLYPH_TONES = ["bg-blue-50 text-blue-600", "bg-violet-50 text-violet-600", "bg-emerald-50 text-emerald-600",
  "bg-amber-50 text-amber-600", "bg-sky-50 text-sky-600", "bg-rose-50 text-rose-600"];
export function AssetGlyph({ name, category, size = "md" }) {
  const Icon = assetGlyph(name, category);
  const key = String(category || name || "").split("").reduce((n, c) => n + c.charCodeAt(0), 0);
  const box = size === "sm" ? "h-8 w-8 rounded-lg" : "h-10 w-10 rounded-xl";
  return (
    <span aria-hidden="true" className={`grid shrink-0 place-items-center ${box} ${GLYPH_TONES[key % GLYPH_TONES.length]} dark:bg-slate-700/50 dark:text-slate-200`}>
      <Icon className={size === "sm" ? "h-4 w-4" : "h-5 w-5"} />
    </span>
  );
}

export function initialsOf(name) {
  const parts = String(name || "").trim().split(/\s+/).filter(Boolean);
  return ((parts[0]?.[0] || "") + (parts.length > 1 ? parts[parts.length - 1][0] : "")).toUpperCase() || "?";
}
export function PersonChip({ name, sub }) {
  return (
    <span className="inline-flex min-w-0 items-center gap-2.5">
      <span aria-hidden="true" className="grid h-8 w-8 shrink-0 place-items-center rounded-full bg-gradient-to-br from-[#142850] to-[#2b4a8a] text-[11px] font-bold text-white">
        {initialsOf(name)}
      </span>
      <span className="min-w-0">
        <span className="block truncate text-sm font-semibold text-slate-800 dark:text-slate-100">{name}</span>
        {sub && <span className="block truncate text-xs text-slate-400">{sub}</span>}
      </span>
    </span>
  );
}

/**
 * One bar split by status (status_breakdown from the asset dashboard: [{status, count}]) with a legend; clicking a part
 * of the legend filters by that status when `onPick` is given.
 */
export function StatusDistribution({ breakdown = [], total, onPick, active }) {
  const rows = (breakdown || []).filter((r) => r && r.count > 0);
  const sum = total || rows.reduce((n, r) => n + r.count, 0);
  if (!sum) return null;
  return (
    <div>
      <div className="flex h-3 overflow-hidden rounded-full bg-slate-100 dark:bg-slate-700" role="img"
        aria-label={rows.map((r) => `${ASSET_STATUS[r.status]?.label || cap(r.status)}: ${r.count}`).join(", ")}>
        {rows.map((r) => (
          <div key={r.status} className={`${DOT[ASSET_STATUS[r.status]?.tone || "gray"]} h-full transition-all duration-500`}
            style={{ width: `${(r.count / sum) * 100}%` }} />
        ))}
      </div>
      <div className="mt-3 flex flex-wrap gap-2">
        {rows.map((r) => {
          const s = ASSET_STATUS[r.status] || { label: cap(r.status), tone: "gray" };
          const content = (
            <>
              <span aria-hidden="true" className={`h-2 w-2 rounded-full ${DOT[s.tone]}`} />
              {s.label}<span className="font-bold text-slate-900 dark:text-slate-100">{r.count}</span>
              <span className="text-slate-400">{Math.round((r.count / sum) * 100)}%</span>
            </>
          );
          const cls = `inline-flex items-center gap-1.5 rounded-full px-3 py-1 text-xs font-medium ring-1 ring-inset transition ${
            active === r.status ? "bg-slate-900 text-white ring-slate-900 dark:bg-white dark:text-slate-900" : "bg-white text-slate-600 ring-slate-200 hover:bg-slate-50 dark:bg-transparent dark:text-slate-300 dark:ring-slate-600"}`;
          return onPick
            ? <button key={r.status} type="button" className={cls} onClick={() => onPick(active === r.status ? "" : r.status)}>{content}</button>
            : <span key={r.status} className={cls}>{content}</span>;
        })}
      </div>
    </div>
  );
}

export function EmptyState({ icon: Icon = Package, title, children, action }) {
  return (
    <div className="flex flex-col items-center px-6 py-16 text-center">
      <span className="relative grid h-16 w-16 place-items-center rounded-2xl bg-gradient-to-br from-blue-50 to-indigo-100 text-blue-500 dark:from-slate-700 dark:to-slate-800">
        <Icon className="h-8 w-8" aria-hidden="true" />
      </span>
      <p className="mt-4 text-base font-semibold text-slate-800 dark:text-slate-100">{title}</p>
      {children && <p className="mt-1 max-w-sm text-sm text-slate-500 dark:text-slate-400">{children}</p>}
      {action && <div className="mt-5">{action}</div>}
    </div>
  );
}

export function Notice({ tone = "amber", icon: Icon, children, onClose }) {
  const tones = {
    amber: "border-amber-200 bg-gradient-to-r from-amber-50 to-orange-50 text-amber-900 dark:border-amber-800 dark:from-amber-900/30 dark:to-amber-900/10 dark:text-amber-200",
    red: "border-red-200 bg-red-50 text-red-700 dark:border-red-800 dark:bg-red-900/30 dark:text-red-300",
  };
  return (
    <div className={`flex items-center gap-3 rounded-2xl border px-5 py-3 text-sm ${tones[tone]}`}>
      {Icon && <Icon size={16} className="shrink-0" aria-hidden="true" />}
      <div className="min-w-0 flex-1">{children}</div>
      {onClose && <button type="button" onClick={onClose} aria-label="Dismiss" className="font-bold opacity-60 hover:opacity-100">&times;</button>}
    </div>
  );
}

export const thCls = "px-5 py-3 text-left text-[11px] font-bold uppercase tracking-wider text-slate-400";
export const toolbarInput = "w-full rounded-xl border border-slate-200 bg-white py-2 pl-9 pr-4 text-sm focus:border-blue-400 focus:outline-none focus:ring-2 focus:ring-blue-300 dark:border-[#334155] dark:bg-[#0f172a] dark:text-slate-100";
export const toolbarSelect = "rounded-xl border border-slate-200 bg-white px-3 py-2 text-sm focus:border-blue-400 focus:outline-none focus:ring-2 focus:ring-blue-300 dark:border-[#334155] dark:bg-[#0f172a] dark:text-slate-100";
