/*
 * A plain text box that suggests existing values while you type (e.g. locations already in use), in the platform's own
 * styled list. It replaces <input list> + <datalist>, which browsers draw with a dropdown arrow inside the box and open
 * as their own unstyled popup. Typing a new value is always allowed: the suggestions only help.
 *
 * Keyboard: ↓ / ↑ move through the suggestions, Enter picks the highlighted one, Escape closes the list.
 */
import { useEffect, useId, useMemo, useRef, useState } from "react";

const MAX_SHOWN = 8;

/** The suggestions for what is typed: values containing it (those starting with it first), never the exact value typed. */
export function matchSuggestions(suggestions, typed, max = MAX_SHOWN) {
  const q = String(typed || "").trim().toLowerCase();
  const seen = new Set();
  const list = [];
  for (const s of suggestions || []) {
    const v = String(s ?? "").trim();
    const k = v.toLowerCase();
    if (!v || seen.has(k)) continue;
    seen.add(k);
    if (q && (k === q || !k.includes(q))) continue;
    list.push(v);
  }
  if (q) list.sort((a, b) => Number(!a.toLowerCase().startsWith(q)) - Number(!b.toLowerCase().startsWith(q)));
  return list.slice(0, max);
}

export default function SuggestInput({ id, value, onChange, onBlur, suggestions = [], className = "", ...rest }) {
  const autoId = useId();
  const listId = `${id || autoId}-suggestions`;
  const [open, setOpen] = useState(false);
  const [active, setActive] = useState(-1);
  const wrap = useRef(null);
  const shown = useMemo(() => matchSuggestions(suggestions, value), [suggestions, value]);
  const visible = open && shown.length > 0;

  useEffect(() => { setActive(-1); }, [value]);
  useEffect(() => {
    if (!open) return undefined;
    const close = (e) => { if (wrap.current && !wrap.current.contains(e.target)) setOpen(false); };
    document.addEventListener("mousedown", close);
    return () => document.removeEventListener("mousedown", close);
  }, [open]);

  const pick = (v) => { onChange?.(v); setOpen(false); };
  const onKeyDown = (e) => {
    if (e.key === "ArrowDown" && shown.length) {
      e.preventDefault();
      setOpen(true);
      setActive((i) => (i + 1) % shown.length);
    } else if (e.key === "ArrowUp" && shown.length) {
      e.preventDefault();
      setOpen(true);
      setActive((i) => (i <= 0 ? shown.length - 1 : i - 1));
    } else if (e.key === "Enter" && visible && active >= 0) {
      e.preventDefault();
      pick(shown[active]);
    } else if (e.key === "Escape" && visible) {
      e.preventDefault();
      setOpen(false);
    }
  };

  return (
    <div ref={wrap} className="relative">
      <input
        {...rest}
        id={id}
        type="text"
        value={value}
        autoComplete="off"
        role="combobox"
        aria-autocomplete="list"
        aria-expanded={visible}
        aria-controls={visible ? listId : undefined}
        aria-activedescendant={visible && active >= 0 ? `${listId}-${active}` : undefined}
        onChange={(e) => { onChange?.(e.target.value); setOpen(true); }}
        onFocus={() => setOpen(true)}
        onBlur={(e) => { setOpen(false); onBlur?.(e); }}
        onKeyDown={onKeyDown}
        className={className}
      />
      {visible && (
        <ul id={listId} role="listbox"
          className="absolute left-0 right-0 top-full z-30 mt-1 max-h-60 overflow-auto rounded-xl border border-gray-200 bg-white py-1 text-sm shadow-lg">
          {shown.map((s, i) => (
            <li key={s} id={`${listId}-${i}`} role="option" aria-selected={i === active}
              onMouseDown={(e) => { e.preventDefault(); pick(s); }}
              onMouseEnter={() => setActive(i)}
              className={`cursor-pointer px-3 py-2 ${i === active ? "bg-blue-50 text-blue-800" : "text-gray-800 hover:bg-gray-50"}`}>
              {s}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
