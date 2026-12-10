"use client";

/*
 * The portal sidebar.
 *
 * - Sections can be folded (remembered per browser), groups slide open with a guide line, the current page carries an
 *   accent bar, and every row reacts to hover and keyboard focus.
 * - On desktop it can shrink to an icon rail (remembered): hovering an icon shows its name, hovering a group opens a
 *   flyout with its pages. The page area follows the width through the --sidebar-w CSS variable.
 * - "/" focuses the menu search from anywhere (except while typing in a field).
 * - Who sees which link is unchanged: useFilteredNavigation (role, products, entitlements) decides, as before.
 */
import { createContext, useCallback, useContext, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { Link, NavLink, useLocation } from "react-router-dom";
import { ChevronDown, ChevronRight, ChevronsLeft, ChevronsRight, Search, X } from "lucide-react";
import useFilteredNavigation from "../hooks/useFilteredNavigation";
import { collectNavMatches } from "../utils/navigationSearch";
import { ROLE_LABELS } from "../config/roles";
import { useAuth } from "../context/AuthContext";
import { prefetchRoute } from "../lib/prefetch";
import { useEntitlements } from "../hooks/useEntitlements";
import logo from "../assets/zoikohr-icon-svg.svg";

const COLLAPSED_KEY = "zhr.sidebar.collapsed";
const FOLDED_KEY = "zhr.sidebar.folded";
const GROUPS_KEY = "zhr.sidebar.groups";      // BUG-59: open / closed product groups (Zoiko HR), remembered per browser
const WIDE = "18rem";
const RAIL = "5rem";

function readStore(key, fallback) {
  try {
    const raw = window.localStorage.getItem(key);
    return raw == null ? fallback : JSON.parse(raw);
  } catch {
    return fallback;
  }
}
function writeStore(key, value) {
  try { window.localStorage.setItem(key, JSON.stringify(value)); } catch { /* private mode: not remembered */ }
}

function isActive(href, pathname, search = "") {
  if (!href) return false;
  const cleanHref = href.split(/[?#]/)[0];
  const hrefSearch = href.includes("?") ? `?${href.split("?")[1].split("#")[0]}` : "";
  if (cleanHref === "/") return pathname === "/";
  if (hrefSearch) return pathname === cleanHref && search === hrefSearch;
  return pathname === cleanHref || pathname.startsWith(`${cleanHref}/`);
}

// Only one link is "the current page": the most specific visible link that matches. Without this, Zoiko HR › Dashboard
// (/zoiko-hr) lit up on every /zoiko-hr/... page next to the real one.
const CurrentHref = createContext(null);

export function currentHrefFor(sections, pathname, search = "") {
  let best = null;
  let bestScore = -1;
  const visit = (items) => {
    for (const it of items || []) {
      if (it.sidebar === false) continue;
      if (it.href && isActive(it.href, pathname, search)) {
        const score = it.href.split(/[?#]/)[0].length + (it.href.includes("?") ? 10000 : 0);
        if (score > bestScore) { best = it.href; bestScore = score; }
      }
      visit(it.children);
    }
  };
  for (const s of sections || []) visit(s.items);
  return best;
}

function containsCurrent(item, current) {
  if (!current) return false;
  if (item.href === current) return true;
  return (item.children || []).some((c) => containsCurrent(c, current));
}

// Warm the page's code (and first data) when the person shows intent: pointer over, keyboard focus, or a touch.
const prefetchProps = (href) => ({
  onMouseEnter: () => prefetchRoute(href),
  onFocus: () => prefetchRoute(href),
  onTouchStart: () => prefetchRoute(href),
});

function initialsOf(user) {
  const name = [user?.first_name, user?.last_name].filter(Boolean).join(" ") || user?.name || user?.full_name || user?.email || "";
  const parts = String(name).trim().split(/\s+/).filter(Boolean);
  return { name: name || "Signed in", initials: ((parts[0]?.[0] || "") + (parts[1]?.[0] || "")).toUpperCase() || "?" };
}

// ── rows ──────────────────────────────────────────────────────────────────────────────────────────────────────────────
function Badge({ children }) {
  return (
    <span className="ml-auto min-w-[22px] rounded-full bg-blue-500 px-2 py-0.5 text-center text-[10px] font-semibold text-white shadow-[0_6px_16px_rgba(59,130,246,0.35)]">
      {children}
    </span>
  );
}

function IconTile({ icon: Icon, active, depth }) {
  if (!Icon) return null;
  const size = depth > 0 ? "h-7 w-7 rounded-lg" : "h-8 w-8 rounded-[10px]";
  return (
    <span className={`grid shrink-0 place-items-center transition-all duration-200 ${size} ${
      active ? "bg-gradient-to-br from-blue-500 to-indigo-500 text-white shadow-[0_6px_18px_rgba(59,130,246,0.45)]"
        : "bg-white/[0.04] text-slate-400 ring-1 ring-inset ring-white/[0.06] group-hover:bg-white/10 group-hover:text-white group-hover:ring-white/10"}`}>
      <Icon className={depth > 0 ? "h-3.5 w-3.5" : "h-4 w-4"} aria-hidden="true" />
    </span>
  );
}

function rowClass(active, depth) {
  return `group relative flex w-full items-center ${depth > 0 ? "gap-2.5 px-2 py-1.5" : "gap-3 px-2.5 py-2"} rounded-xl text-left text-[13.5px] font-medium
    outline-none transition-all duration-200 focus-visible:ring-2 focus-visible:ring-blue-400/60
    ${active ? "bg-gradient-to-r from-blue-500/20 via-blue-500/10 to-transparent text-white"
      : "text-slate-300 hover:translate-x-0.5 hover:bg-white/[0.06] hover:text-white"}`;
}

function AccentBar({ show }) {
  return (
    <span aria-hidden="true" className={`absolute -left-3 top-1/2 h-6 w-1 -translate-y-1/2 rounded-r-full bg-gradient-to-b from-[var(--zhr-accent-from)] to-[var(--zhr-accent-to)] shadow-[0_0_12px_var(--zhr-accent-glow)] transition-opacity duration-200 ${show ? "opacity-100" : "opacity-0"}`} />
  );
}

// ── sections and their pop-out page panel (desktop) ──────────────────────────────────────────────────────────────────
// On desktop the sidebar lists the main sections; a section's pages open in a panel just outside the sidebar, lined up
// with the section's row. A container whose children are themselves sections (a product such as Zoiko HR) stays inline.
const Flyout = createContext(null);

const visibleChildren = (item) => (item.children || []).filter((c) => c.sidebar !== false);
/** A section whose pages open in the pop-out panel: it holds only pages. (Zoiko HR holds sections: it stays inline.) */
function isSection(item) {
  const kids = visibleChildren(item);
  return kids.length > 0 && kids.every((c) => !c.children);
}
function findLabel(item, current) {
  for (const c of visibleChildren(item)) {
    if (c.href === current) return c.label;
    const deeper = c.children ? findLabel(c, current) : null;
    if (deeper) return deeper;
  }
  return null;
}
function countPages(item) {
  return visibleChildren(item).reduce((n, c) => n + (c.children ? countPages(c) : 1), 0);
}

function SectionRow({ item, depth }) {
  const current = useContext(CurrentHref);
  const fly = useContext(Flyout);
  const ref = useRef(null);
  const active = containsCurrent(item, current);
  const isOpen = fly.openKey === item.label;
  const here = active ? findLabel(item, current) : null;
  const open = (focusFirst = false) => fly.open(item, ref.current?.getBoundingClientRect(), focusFirst);
  return (
    <button ref={ref} type="button" aria-haspopup="menu" aria-expanded={isOpen} data-current={active ? "" : undefined}
      onMouseEnter={() => fly.hover(() => open())} onMouseLeave={fly.leave}
      onClick={() => (isOpen ? fly.close() : open())}
      onKeyDown={(e) => {
        if (e.key === "ArrowRight" || e.key === "Enter" || e.key === " ") { e.preventDefault(); open(true); }
        if (e.key === "Escape" || e.key === "ArrowLeft") fly.close();
      }}
      className={`${rowClass(false, depth)} ${isOpen ? "!translate-x-0 bg-white/[0.09] text-white ring-1 ring-inset ring-white/10" : ""}`}>
      {depth === 0 && <AccentBar show={active} />}
      {depth > 0 && (
        <span aria-hidden="true" className={`absolute ${depth === 1 ? "-left-[13.5px]" : "-left-[11.5px]"} top-1/2 h-1.5 w-1.5 -translate-y-1/2 rounded-full transition-colors ${active ? "bg-[var(--zhr-accent-to)] shadow-[0_0_8px_var(--zhr-accent-glow)]" : "bg-white/15 group-hover:bg-white/40"}`} />
      )}
      <IconTile icon={item.icon} active={active || isOpen} depth={depth} />
      <span className="min-w-0 flex-1">
        <span className={`block truncate ${active ? "text-white" : ""}`}>{item.label}</span>
        {here ? <span className="block truncate text-[11px] font-normal text-blue-200/80">{here}</span> : null}
      </span>
      <ChevronRight aria-hidden="true" className={`h-4 w-4 shrink-0 transition-all duration-200 ${isOpen ? "translate-x-0.5 text-white" : "text-slate-500 group-hover:translate-x-0.5 group-hover:text-slate-200"}`} />
    </button>
  );
}

function SectionFlyout({ state, asideRef, onEnter, onLeave, onClose }) {
  const current = useContext(CurrentHref);
  const panelRef = useRef(null);
  const [pos, setPos] = useState(null);
  const item = state?.item;

  // lined up with the section's row, kept inside the window, its pointer at the row's middle
  useLayoutEffect(() => {
    if (!state) { setPos(null); return; }
    const aside = asideRef.current?.getBoundingClientRect();
    const h = panelRef.current?.offsetHeight || 0;
    const rowMid = (state.rect?.top ?? 0) + (state.rect?.height ?? 0) / 2;
    const top = Math.max(12, Math.min(rowMid - 34, window.innerHeight - h - 12));
    setPos({ left: (aside?.right ?? 288) + 12, top, arrow: Math.max(18, Math.min(rowMid - top, h - 18)) });
  }, [state, asideRef]);

  useEffect(() => {
    if (state?.focusFirst) panelRef.current?.querySelector("a")?.focus();
  }, [state]);

  if (!item) return null;
  const rows = flatten(item.children);
  const pages = countPages(item);
  return (
    <div ref={panelRef} role="menu" aria-label={`${item.label} pages`} onMouseEnter={onEnter} onMouseLeave={onLeave}
      onKeyDown={(e) => {
        if (e.key === "Escape" || e.key === "ArrowLeft") { e.preventDefault(); onClose(true); }
        if (e.key === "ArrowDown" || e.key === "ArrowUp") {
          e.preventDefault();
          const links = [...(panelRef.current?.querySelectorAll("a") || [])];
          const i = links.indexOf(document.activeElement);
          links[(i + (e.key === "ArrowDown" ? 1 : -1) + links.length) % links.length]?.focus();
        }
      }}
      style={{ left: pos?.left ?? -9999, top: pos?.top ?? 0, maxHeight: "calc(100vh - 24px)" }}
      className={`fixed z-[60] flex w-72 flex-col rounded-2xl bg-white shadow-[0_24px_60px_-12px_rgba(10,17,40,0.35),0_0_0_1px_rgba(10,17,40,0.06)] transition-[opacity,transform] duration-150 dark:bg-slate-900 dark:shadow-[0_24px_60px_-12px_rgba(0,0,0,0.7),0_0_0_1px_rgba(255,255,255,0.08)] ${
        pos ? "translate-x-0 opacity-100" : "-translate-x-1 opacity-0"}`}>
      {/* the pointer towards the section's row */}
      <span aria-hidden="true" style={{ top: pos?.arrow ?? 24 }}
        className="absolute -left-[7px] h-3.5 w-3.5 -translate-y-1/2 rotate-45 rounded-[3px] bg-white shadow-[-2px_2px_3px_rgba(10,17,40,0.06)] dark:bg-slate-900" />
      <div className="relative overflow-hidden rounded-t-2xl bg-gradient-to-br from-[var(--zhr-band-from)] via-[var(--zhr-band-via)] to-[var(--zhr-band-to)] px-4 py-3.5 text-white">
        <span aria-hidden="true" className="pointer-events-none absolute -right-6 -top-8 h-24 w-24 rounded-full bg-white/10 blur-xl" />
        <div className="relative flex items-center gap-3">
          {item.icon ? (
            <span className="grid h-9 w-9 shrink-0 place-items-center rounded-xl bg-white/15 ring-1 ring-inset ring-white/20">
              <item.icon className="h-[18px] w-[18px]" aria-hidden="true" />
            </span>
          ) : null}
          <div className="min-w-0">
            <p className="truncate text-sm font-bold">{item.label}</p>
            <p className="text-[11px] text-white/70">{pages} page{pages === 1 ? "" : "s"}</p>
          </div>
        </div>
      </div>
      <div className="min-h-0 flex-1 space-y-0.5 overflow-y-auto p-2 [scrollbar-width:thin]">
        {rows.map((r, i) => r.heading ? (
          <p key={`h-${r.heading}-${i}`} className="px-2.5 pb-1 pt-3 text-[10px] font-bold uppercase tracking-[0.16em] text-slate-400 first:pt-1">{r.heading}</p>
        ) : (
          <NavLink key={`${r.href}-${i}`} to={r.href ?? "/"} {...prefetchProps(r.href)} end role="menuitem"
            onClick={() => onClose(false)}
            className={`group/item relative flex items-center gap-3 rounded-xl px-2.5 py-2 text-[13.5px] outline-none transition-all duration-150 focus-visible:ring-2 focus-visible:ring-blue-400/60 ${
              current === r.href
                ? "bg-blue-50 font-semibold text-blue-700 dark:bg-blue-500/15 dark:text-blue-200"
                : "text-slate-700 hover:translate-x-0.5 hover:bg-slate-50 hover:text-slate-950 dark:text-slate-200 dark:hover:bg-white/[0.06] dark:hover:text-white"}`}>
            {current === r.href && <span aria-hidden="true" className="absolute left-0 top-1/2 h-5 w-1 -translate-y-1/2 rounded-r-full bg-blue-600" />}
            <span className={`grid h-8 w-8 shrink-0 place-items-center rounded-lg transition-colors ${
              current === r.href ? "bg-blue-600 text-white shadow-md shadow-blue-600/25"
                : "bg-slate-100 text-slate-500 group-hover/item:bg-blue-100 group-hover/item:text-blue-700 dark:bg-white/[0.06] dark:text-slate-300"}`}>
              {r.icon ? <r.icon className="h-4 w-4" aria-hidden="true" /> : <span className="text-[10px] font-bold">{r.label.slice(0, 2)}</span>}
            </span>
            <span className="min-w-0 flex-1 truncate">{r.label}</span>
            {r.badge ? <Badge>{r.badge}</Badge> : (
              <ChevronRight aria-hidden="true" className="h-3.5 w-3.5 shrink-0 -translate-x-1 text-slate-300 opacity-0 transition-all group-hover/item:translate-x-0 group-hover/item:opacity-100" />
            )}
          </NavLink>
        ))}
      </div>
    </div>
  );
}

function MenuItem({ item, pathname, search, depth = 0 }) {
  const current = useContext(CurrentHref);
  const fly = useContext(Flyout);
  const hasActiveChild = item.children ? item.children.some((child) => containsCurrent(child, current)) : false;
  // BUG-59: a product container (Zoiko HR: its children are sections) starts open everywhere (desktop, drawer), so its
  // modules are in sight on first login; after that the person's own open / closed choice is remembered.
  const productGroup = depth === 0 && Boolean(item.children) && !isSection(item);
  const [expanded, setExpandedState] = useState(() => {
    if (hasActiveChild) return true;
    if (productGroup) {
      const saved = (readStore(GROUPS_KEY, {}) || {})[item.label];
      return typeof saved === "boolean" ? saved : true;
    }
    return false;
  });
  const setExpanded = (next) => {
    setExpandedState(next);
    if (productGroup) writeStore(GROUPS_KEY, { ...(readStore(GROUPS_KEY, {}) || {}), [item.label]: next });
  };

  useEffect(() => {
    if (hasActiveChild) setExpandedState(true);
  }, [hasActiveChild, pathname]);

  if (item.sidebar === false) return null;

  if (item.children && fly && isSection(item)) return <SectionRow item={item} depth={depth} />;

  if (item.children) {
    return (
      <div>
        <button type="button" aria-expanded={expanded} onClick={() => setExpanded(!expanded)} className={rowClass(false, depth)}>
          {depth === 0 && <AccentBar show={hasActiveChild} />}
          <IconTile icon={item.icon} active={hasActiveChild} depth={depth} />
          <span className={`flex-1 truncate ${hasActiveChild ? "text-white" : ""}`}>{item.label}</span>
          <ChevronDown aria-hidden="true" className={`h-4 w-4 shrink-0 transition-transform duration-300 ${expanded ? "rotate-180 text-white" : "text-slate-500 group-hover:text-slate-300"}`} />
        </button>
        {/* grid-rows animates the height of whatever the group holds */}
        <div className={`grid transition-[grid-template-rows,opacity] duration-300 ease-out ${expanded ? "grid-rows-[1fr] opacity-100" : "grid-rows-[0fr] opacity-0"}`}>
          <div className="overflow-hidden">
            <div className={`${depth === 0 ? "ml-[1.35rem] pl-2.5" : "ml-[0.85rem] pl-2"} mt-1 space-y-0.5 border-l border-white/10 ${expanded ? "" : "pointer-events-none"}`} inert={!expanded}>
              {item.children.map((child) => (
                <MenuItem key={child.label} item={child} pathname={pathname} search={search} depth={depth + 1} />
              ))}
            </div>
          </div>
        </div>
      </div>
    );
  }

  const isCur = current === item.href;
  return (
    <NavLink
      to={item.href ?? "/"}
      {...prefetchProps(item.href)}
      end
      data-current={isCur ? "" : undefined}
      className={rowClass(isCur, depth)}
    >
      {depth === 0 ? <AccentBar show={isCur} /> : (
        <span aria-hidden="true" className={`absolute ${depth === 1 ? "-left-[13.5px]" : "-left-[11.5px]"} top-1/2 h-1.5 w-1.5 -translate-y-1/2 rounded-full transition-colors ${isCur ? "bg-blue-400 shadow-[0_0_8px_rgba(96,165,250,0.9)]" : "bg-white/15 group-hover:bg-white/40"}`} />
      )}
      <IconTile icon={item.icon} active={isCur} depth={depth} />
      <span className="flex-1 truncate" title={item.label}>{item.label}</span>
      {item.badge ? <Badge>{item.badge}</Badge> : null}
    </NavLink>
  );
}

// ── the icon rail (collapsed, desktop) ────────────────────────────────────────────────────────────────────────────────
function flatten(children, depth = 0) {
  const out = [];
  for (const c of children || []) {
    if (c.sidebar === false) continue;
    if (c.children) {
      out.push({ heading: c.label, depth });
      out.push(...flatten(c.children, depth + 1));
    } else {
      out.push({ ...c, depth });
    }
  }
  return out;
}

function RailItem({ item, onHover }) {
  const ref = useRef(null);
  const current = useContext(CurrentHref);
  if (item.sidebar === false) return null;
  const active = containsCurrent(item, current);
  const show = () => onHover(item, ref.current?.getBoundingClientRect());
  const tile = (
    <span className={`grid h-11 w-11 place-items-center rounded-xl transition-all duration-200 ${
      active ? "bg-gradient-to-br from-blue-500 to-indigo-500 text-white shadow-[0_8px_22px_rgba(59,130,246,0.45)]"
        : "text-slate-400 hover:bg-white/10 hover:text-white"}`}>
      {item.icon ? <item.icon className="h-5 w-5" aria-hidden="true" /> : <span className="text-xs font-bold">{item.label.slice(0, 2)}</span>}
    </span>
  );
  return (
    <div ref={ref} className="relative flex justify-center" onMouseEnter={show} onFocus={show}>
      {active && <span aria-hidden="true" className="absolute left-0 top-1/2 h-7 w-1 -translate-y-1/2 rounded-r-full bg-gradient-to-b from-[var(--zhr-accent-from)] to-[var(--zhr-accent-to)] shadow-[0_0_12px_var(--zhr-accent-glow)]" />}
      {item.children ? (
        <button type="button" aria-label={item.label} aria-haspopup="menu" className="rounded-xl outline-none focus-visible:ring-2 focus-visible:ring-blue-400/60">{tile}</button>
      ) : (
        <NavLink to={item.href ?? "/"} {...prefetchProps(item.href)} end aria-label={item.label} className="rounded-xl outline-none focus-visible:ring-2 focus-visible:ring-blue-400/60">{tile}</NavLink>
      )}
    </div>
  );
}

function RailFlyout({ hover, onEnter, onLeave }) {
  const current = useContext(CurrentHref);
  if (!hover) return null;
  const { item, rect } = hover;
  const top = Math.max(8, Math.min(rect?.top ?? 0, window.innerHeight - 80));
  if (!item.children) {
    return (
      <div role="tooltip" style={{ top: (rect?.top ?? 0) + (rect?.height ?? 0) / 2, left: "calc(5rem + 6px)" }}
        className="pointer-events-none fixed z-[60] -translate-y-1/2 whitespace-nowrap rounded-lg bg-slate-900 px-3 py-1.5 text-xs font-semibold text-white shadow-xl ring-1 ring-white/10">
        {item.label}
      </div>
    );
  }
  const rows = flatten(item.children);
  return (
    <div role="menu" aria-label={item.label} onMouseEnter={onEnter} onMouseLeave={onLeave}
      style={{ top, left: "calc(5rem + 6px)", maxHeight: `calc(100vh - ${top + 16}px)` }}
      className="fixed z-[60] w-64 overflow-y-auto rounded-2xl bg-[var(--zhr-side-pop)]/95 p-2 shadow-[0_20px_50px_rgba(2,6,23,0.6)] ring-1 ring-white/10 backdrop-blur">
      <p className="px-3 pb-2 pt-1.5 text-[11px] font-bold uppercase tracking-[0.18em] text-slate-400">{item.label}</p>
      {rows.map((r, i) => r.heading ? (
        <p key={`h-${r.heading}-${i}`} className="px-3 pb-1 pt-2.5 text-[10px] font-semibold uppercase tracking-[0.16em] text-slate-500" style={{ paddingLeft: 12 + r.depth * 10 }}>{r.heading}</p>
      ) : (
        <NavLink key={`${r.href}-${i}`} to={r.href ?? "/"} {...prefetchProps(r.href)} end role="menuitem"
          style={{ paddingLeft: 12 + r.depth * 10 }}
          className={() => `flex items-center gap-2.5 rounded-lg py-2 pr-3 text-[13px] transition-colors ${
            current === r.href ? "bg-blue-500/20 font-semibold text-white" : "text-slate-300 hover:bg-white/[0.07] hover:text-white"}`}>
          {r.icon ? <r.icon className="h-4 w-4 shrink-0 opacity-80" aria-hidden="true" /> : null}
          <span className="truncate">{r.label}</span>
        </NavLink>
      ))}
    </div>
  );
}

// ── the sidebar ───────────────────────────────────────────────────────────────────────────────────────────────────────
export default function Sidebar({ open, onClose }) {
  const { pathname, search } = useLocation();
  const { role, product, products, user, getFirstAccessibleRoute, defaultRedirect } = useAuth();
  const home = getFirstAccessibleRoute?.() || defaultRedirect || "/";   // B14: the logo goes to this role's dashboard
  const { entitlements, loading: entitlementsLoading, error: entitlementsError, refetch: refetchEntitlements } = useEntitlements();
  const filteredSections = useFilteredNavigation(role, product, products, entitlementsLoading ? null : entitlements);
  const [searchQuery, setSearchQuery] = useState("");
  const [collapsed, setCollapsed] = useState(() => Boolean(readStore(COLLAPSED_KEY, false)));
  // Super Admin BUG-13: every group starts open. Folding a heading lasts for this visit only, so a group folded once
  // (often by an accidental click) no longer stays hidden behind an "N hidden" label on every later visit.
  const [folded, setFolded] = useState({});
  useEffect(() => { try { window.localStorage.removeItem(FOLDED_KEY); } catch { /* ignore */ } }, []);
  const [hover, setHover] = useState(null);
  const leaveTimer = useRef(null);
  const searchRef = useRef(null);
  const asideRef = useRef(null);
  const [section, setSection] = useState(null);         // the section whose pages are shown in the pop-out panel
  const sectionTimer = useRef(null);
  const sectionRowRef = useRef(null);

  // the rail only exists on desktop; the phone/tablet drawer is always full width
  const rail = collapsed && !open;
  // on desktop (not the phone drawer, not the icon rail) a section's pages open beside the sidebar
  const flyouts = !open && !rail;

  useEffect(() => { setSearchQuery(""); setHover(null); setSection(null); }, [pathname]);

  const flyout = useMemo(() => ({
    openKey: section?.item?.label || null,
    open(item, rect, focusFirst = false) {
      clearTimeout(sectionTimer.current);
      sectionRowRef.current = document.activeElement;
      setSection({ item, rect, focusFirst });
    },
    // a short pause before opening on hover, so passing over rows on the way somewhere doesn't flash panels
    hover(fn) { clearTimeout(sectionTimer.current); sectionTimer.current = setTimeout(fn, section ? 60 : 120); },
    leave() { clearTimeout(sectionTimer.current); sectionTimer.current = setTimeout(() => setSection(null), 220); },
    close() { clearTimeout(sectionTimer.current); setSection(null); },
  }), [section]);

  // the panel closes on Escape, a click elsewhere, or when the menu scrolls (it would no longer line up)
  useEffect(() => {
    if (!section) return undefined;
    const onKey = (e) => { if (e.key === "Escape") setSection(null); };
    const onDown = (e) => {
      if (asideRef.current?.contains(e.target) || e.target.closest?.('[role="menu"]')) return;
      setSection(null);
    };
    const nav = navRef.current;
    const onScroll = () => setSection(null);
    window.addEventListener("keydown", onKey);
    window.addEventListener("mousedown", onDown);
    window.addEventListener("resize", onScroll);
    nav?.addEventListener("scroll", onScroll, { passive: true });
    return () => {
      window.removeEventListener("keydown", onKey);
      window.removeEventListener("mousedown", onDown);
      window.removeEventListener("resize", onScroll);
      nav?.removeEventListener("scroll", onScroll);
    };
  }, [section]);
  useEffect(() => { if (!flyouts) setSection(null); }, [flyouts]);

  // before paint, so a remembered icon rail doesn't flash the wide layout first
  useLayoutEffect(() => {
    document.documentElement.style.setProperty("--sidebar-w", rail ? RAIL : WIDE);
    writeStore(COLLAPSED_KEY, collapsed);
  }, [collapsed, rail]);

  // "/" jumps to the menu search (not while typing somewhere)
  useEffect(() => {
    const onKey = (e) => {
      if (e.key !== "/" || e.metaKey || e.ctrlKey || e.altKey) return;
      const t = e.target;
      if (t && (t.isContentEditable || /^(input|textarea|select)$/i.test(t.tagName))) return;
      e.preventDefault();
      if (collapsed) setCollapsed(false);
      setTimeout(() => searchRef.current?.focus(), 30);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [collapsed]);

  const currentHref = useMemo(() => currentHrefFor(filteredSections, pathname, search), [filteredSections, pathname, search]);
  const navRef = useRef(null);

  // the current page is always in view when the menu opens or the page changes
  useEffect(() => {
    const el = navRef.current?.querySelector("[data-current]");
    if (el && typeof el.scrollIntoView === "function") {
      const t = setTimeout(() => el.scrollIntoView({ block: "center" }), 320);   // after the group has slid open
      return () => clearTimeout(t);
    }
    return undefined;
  }, [currentHref, collapsed, open]);

  const searchResults = useMemo(() => collectNavMatches(filteredSections, searchQuery), [filteredSections, searchQuery]);
  const searching = searchQuery.trim().length > 0;
  // where each link lives ("Zoiko HR › Leave"), so search results with the same name can be told apart
  const trails = useMemo(() => {
    const map = new Map();
    const walk = (items, trail) => {
      for (const it of items || []) {
        if (it.href && !map.has(it.href)) map.set(it.href, trail.join(" › "));
        if (it.children) walk(it.children, [...trail, it.label]);
      }
    };
    for (const sec of filteredSections) walk(sec.items, []);
    return map;
  }, [filteredSections]);
  const me = initialsOf(user);

  const toggleSection = (title) => {
    setFolded((f) => {
      return { ...f, [title]: !f[title] };
    });
  };
  const onRailHover = useCallback((item, rect) => {
    clearTimeout(leaveTimer.current);
    setHover({ item, rect });
  }, []);
  const scheduleLeave = () => { clearTimeout(leaveTimer.current); leaveTimer.current = setTimeout(() => setHover(null), 160); };
  const cancelLeave = () => clearTimeout(leaveTimer.current);

  return (
    <CurrentHref.Provider value={currentHref}>
      <div data-sidebar-backdrop="" aria-hidden={!open} className={`fixed inset-0 z-30 bg-slate-950/50 backdrop-blur-[2px] transition-opacity lg:hidden ${open ? "opacity-100" : "pointer-events-none opacity-0"}`} onClick={onClose} />

      <aside
        ref={asideRef}
        aria-label="Main navigation"
        // Closed on a phone/tablet: off-canvas and invisible, so its links are not reachable with Tab while it cannot be
        // seen. Docked from lg up, full width or as an icon rail.
        className={`fixed inset-y-0 left-0 z-40 flex w-72 max-w-[85vw] flex-col border-r border-white/[0.06] bg-[var(--zhr-side-bg)] transition-[transform,visibility,width] duration-300 lg:visible lg:max-w-none lg:translate-x-0 ${
          rail ? "lg:w-20" : "lg:w-72"} ${open ? "visible translate-x-0 shadow-[0_24px_80px_rgba(4,7,20,0.5)]" : "invisible -translate-x-full"}`}
      >
        {/* depth: a soft glow and a fine grid behind everything */}
        <div aria-hidden="true" className="pointer-events-none absolute inset-0 overflow-hidden">
          <div className="absolute -left-24 -top-24 h-64 w-64 rounded-full bg-[var(--zhr-glow-a)] blur-3xl" />
          <div className="absolute -bottom-32 -right-24 h-72 w-72 rounded-full bg-[var(--zhr-glow-b)] blur-3xl" />
          <div className="absolute inset-0 bg-gradient-to-b from-[var(--zhr-side-bg)] via-[var(--zhr-side-mid)] to-[var(--zhr-side-end)] opacity-90" />
        </div>

        {/* brand */}
        <div className={`relative flex items-center gap-3 border-b border-white/[0.06] ${rail ? "justify-center px-2 py-5" : "justify-between px-5 py-5"}`}>
          <Link to={home} className="group inline-flex min-w-0 items-center gap-2.5 rounded-xl outline-none focus-visible:ring-2 focus-visible:ring-blue-400/60" aria-label="Zoiko HR home">
            <span className="grid h-10 w-10 shrink-0 place-items-center rounded-xl bg-white/[0.06] ring-1 ring-inset ring-white/10 transition group-hover:bg-white/10">
              <img src={logo} alt="" className="h-7 w-7 object-contain" />
            </span>
            {!rail && (
              <span className="min-w-0">
                <span className="block text-[19px] font-extrabold leading-tight tracking-tight text-white">Zoiko<span className="text-blue-400">HR</span></span>
                {ROLE_LABELS[role] ? (
                  <span className="mt-0.5 inline-flex items-center gap-1.5 whitespace-nowrap rounded-full bg-blue-500/15 px-2 py-0.5 text-[10px] font-semibold uppercase tracking-[0.1em] text-blue-200 ring-1 ring-inset ring-blue-400/20">
                    <span className="h-1.5 w-1.5 rounded-full bg-emerald-400" aria-hidden="true" />{ROLE_LABELS[role]}
                  </span>
                ) : null}
              </span>
            )}
          </Link>
          <button type="button" onClick={onClose} aria-label="Close menu"
            className="inline-flex h-9 w-9 shrink-0 items-center justify-center rounded-xl border border-white/10 bg-white/5 text-white transition hover:bg-white/10 lg:hidden">
            <X className="h-4 w-4" />
          </button>
        </div>

        {/* search */}
        {!rail && (
          <div className="relative px-4 pt-4">
            <div className="group relative">
              <Search className="pointer-events-none absolute left-3.5 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-500 transition group-focus-within:text-blue-300" />
              <input ref={searchRef} type="text" enterKeyHint="search" value={searchQuery} onChange={(e) => setSearchQuery(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === "Escape") { setSearchQuery(""); e.currentTarget.blur(); }
                  if (e.key === "Enter" && searchResults[0]) { e.preventDefault(); navRef.current?.querySelector("a")?.click(); }
                }}
                placeholder="Search menu…" aria-label="Search the menu"
                className="w-full rounded-xl border border-white/[0.08] bg-white/[0.04] py-2.5 pl-10 pr-10 text-sm text-white placeholder:text-slate-500 transition-all duration-200 hover:border-white/15 hover:bg-white/[0.06] focus:border-blue-400/50 focus:bg-white/[0.08] focus:outline-none focus:ring-2 focus:ring-blue-500/20" />
              {searchQuery ? (
                <button type="button" onClick={() => setSearchQuery("")} aria-label="Clear search"
                  className="absolute right-3 top-1/2 -translate-y-1/2 text-slate-400 transition hover:text-white"><X className="h-4 w-4" /></button>
              ) : (
                <kbd className="pointer-events-none absolute right-3 top-1/2 hidden -translate-y-1/2 rounded-md border border-white/10 bg-white/5 px-1.5 text-[10px] font-semibold text-slate-400 lg:block">/</kbd>
              )}
            </div>
          </div>
        )}

        {entitlementsError && !rail && (
          <div role="alert" className="relative mx-4 mt-4 rounded-xl border border-amber-500/30 bg-amber-500/10 p-3 text-xs text-amber-100">
            <p>Feature access could not be loaded. Restricted links are hidden.</p>
            <button type="button" onClick={refetchEntitlements} className="mt-2 font-semibold underline underline-offset-2">Retry</button>
          </div>
        )}

        {/* the menu */}
        <nav ref={navRef} aria-label="Sections" onMouseLeave={rail ? scheduleLeave : undefined}
          className={`relative flex-1 overflow-y-auto overscroll-contain [mask-image:linear-gradient(to_bottom,transparent,#000_14px,#000_calc(100%-14px),transparent)] [scrollbar-color:rgba(255,255,255,0.12)_transparent] [scrollbar-width:thin] ${rail ? "px-2 py-4" : "px-4 py-4"}`}>
          {rail ? (
            <div className="space-y-5">
              {filteredSections.map((section, idx) => (
                <div key={`${section.title}-${idx}`} className="space-y-1.5">
                  {idx > 0 && <div aria-hidden="true" className="mx-auto mb-3 h-px w-8 bg-white/10" />}
                  {section.items.map((item) => (
                    <RailItem key={item.label} item={item} onHover={onRailHover} />
                  ))}
                </div>
              ))}
            </div>
          ) : searching ? (
            <div className="space-y-1">
              <p className="px-2.5 pb-2 text-[11px] font-semibold uppercase tracking-[0.16em] text-slate-500">
                {searchResults.length} result{searchResults.length === 1 ? "" : "s"}
              </p>
              {searchResults.length > 0 ? searchResults.map((item) => (
                <NavLink key={item.href} to={item.href ?? "/"} {...prefetchProps(item.href)} end
                  className={({ isActive: navActive }) => rowClass(navActive, 0)}>
                  {({ isActive: navActive }) => (
                    <>
                      <AccentBar show={navActive} />
                      <IconTile icon={item.icon} active={navActive} depth={0} />
                      <span className="min-w-0 flex-1">
                        <span className="block truncate" title={item.label}>{item.label}</span>
                        {trails.get(item.href) ? <span className="block truncate text-[11px] font-normal text-slate-500 group-hover:text-slate-400">{trails.get(item.href)}</span> : null}
                      </span>
                      {item.badge ? <Badge>{item.badge}</Badge> : null}
                    </>
                  )}
                </NavLink>
              )) : (
                <p className="px-2.5 py-3 text-sm text-slate-500">No results for &ldquo;{searchQuery.trim()}&rdquo;</p>
              )}
            </div>
          ) : (
            <div className="space-y-5">
              {filteredSections.map((section, idx) => {
                const title = section.title || `Section ${idx + 1}`;
                const isFolded = Boolean(folded[title]) && !section.items.some((it) => containsCurrent(it, currentHref));
                return (
                  <div key={`${title}-${idx}`}>
                    {section.title ? (
                      <button type="button" onClick={() => toggleSection(title)} aria-expanded={!isFolded}
                        className="group mb-1.5 flex w-full items-center justify-between rounded-lg px-2.5 py-1 text-[10.5px] font-bold uppercase tracking-[0.2em] text-slate-500 transition hover:text-slate-300">
                        <span>{section.title}</span>
                        {/* BUG-59: a folded section says so (always-visible arrow + how many entries it hides) */}
                        <span className="flex items-center gap-1.5">
                          {isFolded ? <span className="rounded-full bg-white/10 px-1.5 py-px text-[10px] font-semibold normal-case tracking-normal text-slate-300">{section.items.length} hidden</span> : null}
                          <ChevronRight aria-hidden="true" className={`h-3.5 w-3.5 transition-transform duration-200 ${isFolded ? "opacity-100 text-slate-300" : "rotate-90 opacity-0 group-hover:opacity-100"}`} />
                        </span>
                      </button>
                    ) : null}
                    <div className={`grid transition-[grid-template-rows,opacity] duration-300 ease-out ${isFolded ? "grid-rows-[0fr] opacity-0" : "grid-rows-[1fr] opacity-100"}`}>
                      <div className="overflow-hidden">
                        <div className="space-y-0.5 pl-3" inert={isFolded}>
                          <Flyout.Provider value={flyouts ? flyout : null}>
                            {section.items.map((item) => (
                              <MenuItem key={item.label} item={item} pathname={pathname} search={search} />
                            ))}
                          </Flyout.Provider>
                        </div>
                      </div>
                    </div>
                  </div>
                );
              })}
            </div>
          )}
        </nav>

        {/* who is signed in, and the rail toggle */}
        <div className={`relative border-t border-white/[0.06] ${rail ? "px-2 py-3" : "px-4 py-3"}`}>
          <div className={`flex items-center gap-3 ${rail ? "flex-col" : ""}`}>
            <span title={me.name} className="grid h-9 w-9 shrink-0 place-items-center rounded-full bg-gradient-to-br from-blue-500 to-indigo-600 text-xs font-bold text-white ring-2 ring-white/10">
              {me.initials}
            </span>
            {!rail && (
              <div className="min-w-0 flex-1">
                <p className="truncate text-sm font-semibold text-white">{me.name}</p>
                <p className="text-[10px] tracking-[0.18em] text-slate-500">POWERED BY <span className="font-extrabold text-slate-300">Zoiko<span className="text-blue-400">One</span></span></p>
              </div>
            )}
            <button type="button" onClick={() => setCollapsed((c) => !c)} aria-pressed={collapsed}
              aria-label={collapsed ? "Expand the menu" : "Collapse the menu to icons"} title={collapsed ? "Expand the menu" : "Collapse to icons"}
              className="hidden h-9 w-9 shrink-0 place-items-center rounded-xl border border-white/10 bg-white/[0.04] text-slate-300 transition hover:border-white/20 hover:bg-white/10 hover:text-white lg:grid">
              {collapsed ? <ChevronsRight className="h-4 w-4" /> : <ChevronsLeft className="h-4 w-4" />}
            </button>
          </div>
        </div>
      </aside>

      {rail && <RailFlyout hover={hover} onEnter={cancelLeave} onLeave={scheduleLeave} />}
      {flyouts && (
        <SectionFlyout state={section} asideRef={asideRef}
          onEnter={() => clearTimeout(sectionTimer.current)} onLeave={flyout.leave}
          onClose={(refocus) => {
            setSection(null);
            if (refocus) sectionRowRef.current?.focus?.();
          }} />
      )}
    </CurrentHref.Provider>
  );
}
