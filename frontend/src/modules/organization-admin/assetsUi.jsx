/*
 * Assets design kit: the Assets screens Org Admins and HR Admins use (Overview, Inventory, Requests), built on the shared
 * module kit (components/ui/moduleKit.jsx): the navy header with the Assets section tabs, asset and request statuses, an
 * icon per kind of asset and a status distribution bar.
 *
 * The tab links use react-router's NavLink inside a router and plain links outside one (the page tests render the pages
 * on their own).
 */
import { useInRouterContext, NavLink } from "react-router-dom";
import {
  Armchair, Camera, Car, ClipboardList, CreditCard, HardDrive, Headphones, KeyRound, Keyboard, Laptop,
  LayoutDashboard, Monitor, Mouse, Package, Printer, Router, Server, Smartphone, Tablet,
} from "lucide-react";
import { DOT, ModuleHero, StatusBadge as KitStatusBadge, cap, heroTabClass } from "../../components/ui/moduleKit";

export {
  TONES, BADGE, DOT, HeaderButton, StatTile, SectionCard, Pill, initialsOf, PersonChip, EmptyState, Notice, thCls,
  toolbarInput, toolbarSelect,
} from "../../components/ui/moduleKit";

export const ASSETS_NAV = [
  { label: "Overview", href: "/zoiko-hr/assets", icon: LayoutDashboard },
  { label: "Inventory", href: "/organization-admin/assets", icon: Package },
  { label: "Requests", href: "/organization-admin/assets/requests", icon: ClipboardList },
];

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


// ── page shell ──────────────────────────────────────────────────────────────────────────────────────────────────────
function TabLink({ item, active, children }) {
  const routed = useInRouterContext();
  if (routed) {
    return <NavLink to={item.href} end className={({ isActive }) => heroTabClass(isActive || active)}>{children}</NavLink>;
  }
  return <a href={item.href} aria-current={active ? "page" : undefined} className={heroTabClass(active)}>{children}</a>;
}

/**
 * The Assets header band: breadcrumb, the page's icon, heading and subtitle, its actions, a few headline figures
 * (`highlights`: [{label, value}]) and the section tabs. `counts` puts a badge on a tab ({Requests: 4}).
 */
export function AssetsShell({ page, title, subtitle, icon = Package, actions, highlights = [], counts = {}, children }) {
  const nav = (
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
  );
  return (
    <div className="min-h-full">
      <ModuleHero crumbs={["Organization", "Assets", page || title]} title={title} subtitle={subtitle} icon={icon}
        actions={actions} highlights={highlights} nav={nav} patternId="assets-grid" />
      <div className="space-y-6 pt-6">{children}</div>
    </div>
  );
}

/** An asset's status (or, with `map`, a request's). */
export function StatusBadge({ status, map = ASSET_STATUS }) {
  return <KitStatusBadge status={status} map={map} />;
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

