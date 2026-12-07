import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { MoreHorizontal } from "lucide-react";

const MENU_WIDTH = 200;
const GAP = 4;
const EDGE = 8;

/**
 * The "⋯" menu for a file or folder row. Items: `{ label, icon?, onSelect, danger?, hidden? }`. Closes on Escape, on a
 * click outside, and after an item is chosen; focus goes back to the "⋯" button.
 *
 * BUG-60: the list is drawn in a layer of its own (a portal on <body>, position: fixed, solid background, above
 * everything). Inside the card it inherited the card's hover lift (a transform makes a new stacking layer, so the card
 * below painted over the menu and it flickered as the pointer moved) and a hidden folder's 75% opacity (faded items).
 * It opens below the button, or above when there is no room, follows scrolling, and stays on screen.
 *
 * `buttonClassName` restyles the "⋯" button (e.g. on a dark page header).
 *
 * @param {{ label: string, buttonClassName?: string, items: Array<{label: string, icon?: any, onSelect: () => void, danger?: boolean, hidden?: boolean}> }} props
 */
export default function ActionMenu({ label, items, buttonClassName }) {
  const [open, setOpen] = useState(false);
  const [pos, setPos] = useState(null);
  const wrap = useRef(null);
  const button = useRef(null);
  const menu = useRef(null);
  const visible = items.filter((i) => !i.hidden);

  const place = useCallback(() => {
    const b = button.current?.getBoundingClientRect();
    if (!b) return;
    const height = menu.current?.offsetHeight || visible.length * 36 + 8;
    const vw = window.innerWidth || document.documentElement.clientWidth;
    const vh = window.innerHeight || document.documentElement.clientHeight;
    const below = b.bottom + GAP;
    const top = below + height > vh - EDGE && b.top - GAP - height >= EDGE ? b.top - GAP - height : below;
    const left = Math.min(Math.max(EDGE, b.right - MENU_WIDTH), Math.max(EDGE, vw - MENU_WIDTH - EDGE));
    setPos((p) => (p && p.top === top && p.left === left ? p : { top, left }));
  }, [visible.length]);

  useLayoutEffect(() => {
    if (!open) { setPos(null); return undefined; }
    place();
    const raf = typeof requestAnimationFrame === "function" ? requestAnimationFrame(place) : null;   // once the list has its height
    window.addEventListener("resize", place);
    window.addEventListener("scroll", place, true);
    return () => {
      if (raf != null && typeof cancelAnimationFrame === "function") cancelAnimationFrame(raf);
      window.removeEventListener("resize", place);
      window.removeEventListener("scroll", place, true);
    };
  }, [open, place]);

  useEffect(() => {
    if (!open) return undefined;
    const inside = (t) => wrap.current?.contains(t) || menu.current?.contains(t);
    const onDown = (e) => { if (!inside(e.target)) setOpen(false); };
    const onKey = (e) => { if (e.key === "Escape") { setOpen(false); button.current?.focus(); } };
    document.addEventListener("mousedown", onDown);
    document.addEventListener("keydown", onKey);
    menu.current?.querySelector('[role="menuitem"]')?.focus({ preventScroll: true });
    return () => { document.removeEventListener("mousedown", onDown); document.removeEventListener("keydown", onKey); };
  }, [open]);

  const onMenuKey = (e) => {
    if (e.key === "Tab") { setOpen(false); return; }
    if (e.key !== "ArrowDown" && e.key !== "ArrowUp") return;
    e.preventDefault();
    const nodes = [...menu.current.querySelectorAll('[role="menuitem"]')];
    const at = nodes.indexOf(document.activeElement);
    nodes[(at + (e.key === "ArrowDown" ? 1 : -1) + nodes.length) % nodes.length]?.focus();
  };

  if (!visible.length) return null;
  const list = open ? (
    <ul ref={menu} role="menu" aria-label={label} onKeyDown={onMenuKey} data-testid="action-menu"
      style={{ position: "fixed", top: pos?.top ?? -9999, left: pos?.left ?? -9999, width: MENU_WIDTH, visibility: pos ? "visible" : "hidden" }}
      className="z-[130] rounded-xl border border-slate-200 bg-white py-1 text-left opacity-100 shadow-xl ring-1 ring-black/5 dark:border-[#334155] dark:bg-[#1e293b]">
      {visible.map(({ label: text, icon: Icon, onSelect, danger }) => (
        <li key={text} role="none">
          <button type="button" role="menuitem" tabIndex={-1}
            onClick={() => { setOpen(false); button.current?.focus(); onSelect(); }}
            className={`flex w-full items-center gap-2 px-3 py-2 text-sm font-medium focus:outline-none ${danger
              ? "text-rose-700 hover:bg-rose-50 focus:bg-rose-50"
              : "text-slate-800 hover:bg-slate-100 focus:bg-slate-100 dark:text-slate-100 dark:hover:bg-slate-700 dark:focus:bg-slate-700"}`}>
            {Icon && <Icon size={15} aria-hidden="true" />}{text}
          </button>
        </li>
      ))}
    </ul>
  ) : null;

  return (
    <div ref={wrap} className="relative inline-block">
      <button ref={button} type="button" aria-label={label} title={label} aria-haspopup="menu" aria-expanded={open}
        onClick={() => setOpen((v) => !v)} className={buttonClassName || "rounded-lg p-1.5 text-slate-600 hover:bg-slate-100 dark:text-slate-300 dark:hover:bg-slate-700"}>
        <MoreHorizontal size={16} aria-hidden="true" />
      </button>
      {list && (typeof document !== "undefined" ? createPortal(list, document.body) : list)}
    </div>
  );
}
