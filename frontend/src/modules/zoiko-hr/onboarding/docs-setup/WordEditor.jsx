// The document as a page that is typed on like in Word: headings, paragraphs, lists, tables and page breaks, with a toolbar.
// It works on the blocks the server reads from the Word file (a PDF is converted to Word first) and gives the edited blocks
// back; the server writes them into that file, so fonts, colours and the letterhead stay.
import { useCallback, useEffect, useImperativeHandle, useLayoutEffect, useRef, useState } from "react";
import {
  AlignCenter, AlignLeft, AlignRight, ArrowDown, ArrowUp, Bold, Columns3, FileMinus2, Pilcrow, Plus, Redo2, Rows3, Table2, Trash2, Undo2,
} from "lucide-react";

let seq = 0;
const newId = () => `n${Date.now().toString(36)}${(seq += 1)}`;
const clone = (x) => JSON.parse(JSON.stringify(x));

/** Blocks → one row per paragraph, list item, table or page break (what the page shows). */
export function toRows(blocks) {
  return (blocks || []).flatMap((b) => {
    if (b.type === "list") return (b.items?.length ? b.items : [""]).map((text) => ({ key: newId(), kind: b.style === "number" ? "number" : "bullet", text: String(text ?? ""), id: b.id }));
    if (b.type === "table") return [{ key: newId(), kind: "table", id: b.id, grid: [b.columns || [], ...(b.rows || [])].map((r) => r.map((c) => String(c ?? ""))) }];
    if (b.type === "page_break") return [{ key: newId(), kind: "break", id: b.id }];
    return [{ key: newId(), kind: b.type === "heading" ? `h${b.level || 1}` : "p", text: String(b.text ?? ""), id: b.id, align: ["center", "right"].includes(b.style) ? b.style : "" }];
  });
}

/** Rows → blocks. Items that follow each other in the same list are one list again; empty parts are left out. */
export function toBlocks(rows) {
  const out = [];
  let list = null;
  const used = new Set();
  const idOf = (id) => { const mine = id && !used.has(id) ? id : newId(); used.add(mine); return mine; };
  for (const r of rows) {
    if (r.kind === "bullet" || r.kind === "number") {
      if (!list || list.style !== r.kind || list.from !== r.id) {
        list = { from: r.id, style: r.kind, block: { type: "list", id: idOf(r.id), style: r.kind, items: [] } };
        out.push(list.block);
      }
      if (r.text.replace(/<br\/>|\*\*/g, "").trim()) list.block.items.push(r.text);
      continue;
    }
    list = null;
    if (r.kind === "table") out.push({ type: "table", id: idOf(r.id), columns: r.grid[0], rows: r.grid.slice(1) });
    else if (r.kind === "break") out.push({ type: "page_break", id: idOf(r.id) });
    else if (r.text.replace(/<br\/>|\*\*/g, "").trim()) {
      const b = r.kind === "p" ? { type: "paragraph", id: idOf(r.id), text: r.text }
        : { type: "heading", id: idOf(r.id), level: Number(r.kind[1]), text: r.text.replace(/\*\*/g, "") };
      if (r.align) b.style = r.align;
      out.push(b);
    }
  }
  return out.filter((b) => b.type !== "list" || b.items.length);
}

// ── text ⇄ what is shown ────────────────────────────────────────────────────────────────────────────────────────────
const esc = (s) => s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
function toHtml(text, labels, hint) {
  let bold = false;
  return String(text || "").split(/(\*\*|<br\s*\/?>|\n|\{\{[^{}]*\}\})/i).map((part) => {
    if (part === "**") { bold = !bold; return ""; }
    if (/^(<br\s*\/?>|\n)$/i.test(part)) return "<br>";
    if (!part) return "";
    const field = /^\{\{\s*([^{}]*?)\s*\}\}$/.exec(part);
    const html = field
      ? `<span class="zhr-word-field" contenteditable="false" data-field="${esc(field[1])}" title="${esc(hint)}">${esc(labels?.[field[1]] || field[1])}</span>`
      : esc(part);
    return bold ? `<b>${html}</b>` : html;
  }).join("") + (/(<br\s*\/?>|\n)$/i.test(text || "") ? "<br>" : "");
}

/** The wording of an edited element: **bold**, <br/> for a new line, {{field}} for a detail. */
export function fromDom(root, withBold = true) {
  const parts = [];                                   // [text, bold]
  const walk = (node, bold) => {
    if (node.nodeType === 3) { parts.push([node.nodeValue.replace(/\u200b/g, "").replace(/\u00a0/g, " ").replace(/\n/g, " "), bold]); return; }
    if (node.nodeType !== 1) return;
    if (node.dataset?.field) { parts.push([`{{${node.dataset.field}}}`, bold]); return; }
    if (node.tagName === "BR") { parts.push(["<br/>", bold]); return; }
    const weight = node.style?.fontWeight;
    const on = /^(B|STRONG)$/.test(node.tagName) || weight === "bold" || Number(weight) >= 600 || (bold && weight !== "normal" && weight !== "400");
    if (/^(DIV|P)$/.test(node.tagName) && parts.length) parts.push(["<br/>", bold]);
    node.childNodes.forEach((c) => walk(c, on));
  };
  root.childNodes.forEach((c) => walk(c, false));
  let out = "";
  let open = false;
  const seen = ([t]) => t.trim() && t !== "<br/>";      // a space or new line is bold only between bold words
  parts.forEach(([t, b], i) => {
    if (!t) return;
    const on = withBold && (seen([t]) ? b : open && !!parts.slice(i + 1).find(seen)?.[1]);
    if (on !== open) { out += "**"; open = on; }
    out += t;
  });
  if (open) out += "**";
  return out.replace(/(<br\/>)$/, "");                // the empty line the browser keeps at the end
}

/** What was selected in one element, split at the caret: [before, after]. */
function splitAtCaret(el, withBold) {
  const sel = window.getSelection();
  if (!sel?.rangeCount || !el.contains(sel.anchorNode)) return [fromDom(el, withBold), ""];
  const range = sel.getRangeAt(0);
  range.deleteContents();
  const side = (from) => {
    const r = document.createRange();
    r.selectNodeContents(el);
    if (from) r.setStart(range.endContainer, range.endOffset); else r.setEnd(range.startContainer, range.startOffset);
    const box = document.createElement("div");
    box.appendChild(r.cloneContents());
    return fromDom(box, withBold);
  };
  return [side(false), side(true)];
}

function caretAtStart(el) {
  const sel = window.getSelection();
  if (!sel?.rangeCount || !sel.isCollapsed || !el.contains(sel.anchorNode)) return false;
  const r = document.createRange();
  r.selectNodeContents(el);
  r.setEnd(sel.anchorNode, sel.anchorOffset);
  return !r.toString() && !r.cloneContents().querySelector?.("br,[data-field]");
}

function putCaret(el, at = "end") {
  el.focus();
  const sel = window.getSelection();
  if (!sel) return;
  const r = document.createRange();
  r.selectNodeContents(el);
  if (typeof at === "number") {                       // after `at` characters of text
    let left = at;
    const walker = document.createTreeWalker(el, 4);
    for (let n = walker.nextNode(); n; n = walker.nextNode()) {
      if (left <= n.nodeValue.length && !n.parentElement.closest("[data-field]")) { r.setStart(n, left); break; }
      left -= n.nodeValue.length;
    }
    r.collapse(true);
  } else r.collapse(at === "start");
  sel.removeAllRanges();
  sel.addRange(r);
}

function Editable({ value, onText, labels, hint, plain, className = "", ...rest }) {
  const ref = useRef(null);
  const shown = useRef(null);
  useLayoutEffect(() => {
    if (shown.current === value) return;              // typed here: the page already shows it
    ref.current.innerHTML = toHtml(value, labels, hint);
    shown.current = value;
  }, [value, labels, hint]);
  const read = () => {
    const text = fromDom(ref.current, !plain);
    shown.current = text;
    onText(text);
  };
  return (
    <div ref={ref} role="textbox" aria-multiline="true" contentEditable suppressContentEditableWarning spellCheck
      onInput={read}
      onPaste={(e) => {
        e.preventDefault();
        const text = (e.clipboardData.getData("text/plain") || "").replace(/\s*\r?\n\s*/g, " ");
        document.execCommand("insertText", false, text);
      }}
      onDrop={(e) => e.preventDefault()}
      className={`min-h-[1.4em] whitespace-pre-wrap break-words outline-none ${className}`} {...rest} />
  );
}

const LOOKS = [["p", "Normal text"], ["h1", "Heading 1"], ["h2", "Heading 2"], ["h3", "Heading 3"], ["bullet", "Bulleted list"], ["number", "Numbered list"]];
const NAMES = Object.fromEntries(LOOKS);
const CLASS = {
  p: "text-[0.95rem] leading-relaxed", bullet: "text-[0.95rem] leading-relaxed", number: "text-[0.95rem] leading-relaxed",
  h1: "text-2xl font-bold leading-tight", h2: "text-lg font-bold leading-snug", h3: "text-base font-bold leading-snug",
};
const isText = (r) => r && r.kind !== "table" && r.kind !== "break";

function Tool({ icon: Icon, label, active, ...rest }) {
  return (
    <button type="button" title={label} aria-label={label} aria-pressed={active === undefined ? undefined : !!active}
      onMouseDown={(e) => e.preventDefault()}         // the text keeps its selection
      className={`grid h-8 w-8 place-items-center rounded-lg focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-300 disabled:opacity-35 ${
        active ? "bg-blue-100 text-blue-800" : "text-gray-700 hover:bg-gray-100"}`} {...rest}>
      <Icon className="h-4 w-4" aria-hidden="true" />
    </button>
  );
}
const Line = () => <span className="mx-1 h-5 w-px bg-gray-200" aria-hidden="true" />;

export default function WordEditor({ blocks, fields = [], fieldHint = "Filled in for each new hire", disabled, onDirty, onSave, ref }) {
  const [rows, setRows] = useState(() => toRows(blocks));
  const [at, setAt] = useState({ key: null });        // where the caret is: { key, r, c }
  const [, redraw] = useState(0);
  const page = useRef(null);
  const now = useRef(rows);
  const past = useRef([]);
  const future = useRef([]);
  const typing = useRef({ key: "", time: 0 });
  const go = useRef(null);                            // where the caret goes after the next draw
  const labels = useRef(Object.fromEntries(fields.map((f) => [f.key, f.label]))).current;

  useImperativeHandle(ref, () => ({ blocks: () => toBlocks(now.current) }), []);

  const commit = useCallback((next, focus, typed = "") => {
    const t = Date.now();
    if (!typed || typing.current.key !== typed || t - typing.current.time > 1200) {
      past.current = [...past.current.slice(-99), now.current];
      redraw((n) => n + 1);
    }
    typing.current = { key: typed, time: t };
    future.current = [];
    now.current = next;
    if (focus) go.current = focus;
    setRows(next);
    onDirty?.(true);
  }, [onDirty]);
  const step = (from, to) => {
    if (!from.current.length) return;
    to.current = [...to.current, now.current];
    now.current = from.current[from.current.length - 1];
    from.current = from.current.slice(0, -1);
    typing.current = { key: "", time: 0 };
    setRows(now.current);
    onDirty?.(true);
    redraw((n) => n + 1);
  };
  const undo = () => step(past, future);
  const redo = () => step(future, past);

  useEffect(() => {
    const f = go.current;
    go.current = null;
    if (!f) return;
    const el = page.current?.querySelector(`[data-row="${f.key}"]${f.r === undefined ? "" : `[data-cell="${f.r}-${f.c}"]`}`);
    if (el) putCaret(el, f.at);
  });

  const index = rows.findIndex((r) => r.key === at.key);
  const row = rows[index];
  const inTable = row?.kind === "table";
  const swap = (key, patch, focus, typed) => commit(now.current.map((r) => (r.key === key ? { ...r, ...patch } : r)), focus, typed);
  const insertAfter = (...extra) => {
    const next = [...now.current];
    next.splice((index < 0 ? next.length - 1 : index) + 1, 0, ...extra);
    return next;
  };

  const setLook = (kind) => {
    if (!isText(row)) return;
    const list = kind === "bullet" || kind === "number";
    // an item joins the list beside it
    const beside = list && [rows[index - 1], rows[index + 1]].find((r) => r?.kind === kind);
    const wasList = row.kind === "bullet" || row.kind === "number";
    swap(row.key, { kind, id: beside ? beside.id : wasList || list ? newId() : row.id, align: list ? "" : row.align || "" }, { key: row.key });
  };
  const move = (d) => {
    const j = index + d;
    if (index < 0 || j < 0 || j >= rows.length) return;
    const next = [...now.current];
    [next[index], next[j]] = [next[j], next[index]];
    commit(next, { key: row.key, r: at.r, c: at.c });
  };
  const remove = () => {
    if (index < 0) return;
    const next = now.current.filter((r) => r.key !== row.key);
    const near = next[Math.max(0, index - 1)];
    commit(next.length ? next : [{ key: newId(), kind: "p", text: "", id: newId() }], isText(near) ? { key: near.key } : null);
  };
  const addTable = () => {
    const key = newId();
    commit(insertAfter({ key, kind: "table", id: newId(), grid: [["", ""], ["", ""]] }), { key, r: 0, c: 0 });
  };
  const addParagraph = () => {
    const key = newId();
    commit(insertAfter({ key, kind: "p", text: "", id: newId() }), { key });
  };
  const grid = (fn, focus) => swap(row.key, { grid: fn(clone(row.grid)) }, { key: row.key, ...focus });
  const r0 = at.r ?? 0;
  const c0 = at.c ?? 0;

  const insertField = (key) => {
    if (!key || !row || row.kind === "break") return;
    const el = page.current.querySelector(`[data-row="${row.key}"]${inTable ? `[data-cell="${r0}-${c0}"]` : ""}`);
    const plain = inTable || row.kind[0] === "h";
    const [before, after] = el ? splitAtCaret(el, !plain) : [row.text || "", ""];
    const text = `${before}{{${key}}}${after || " "}`;
    if (inTable) grid((g) => { g[r0][c0] = text; return g; }, { r: r0, c: c0 });
    else swap(row.key, { text }, { key: row.key });
  };

  const onKeyDown = (e) => {
    const ctrl = e.ctrlKey || e.metaKey;
    const k = e.key.toLowerCase();
    if (ctrl && k === "z") { e.preventDefault(); (e.shiftKey ? redo : undo)(); return; }
    if (ctrl && k === "y") { e.preventDefault(); redo(); return; }
    if (ctrl && k === "s") { e.preventDefault(); onSave?.(); return; }
    if (ctrl && (k === "i" || k === "u")) { e.preventDefault(); return; }       // the file keeps its own italics
    const el = e.target.closest?.("[data-row]");
    const cur = now.current.find((r) => r.key === el?.dataset.row);
    if (!cur) return;
    const i = now.current.indexOf(cur);
    if (cur.kind === "table") {
      if (ctrl && k === "b") e.preventDefault();
      if (e.key === "Enter") { e.preventDefault(); document.execCommand("insertLineBreak"); }
      return;
    }
    if (ctrl && k === "b" && cur.kind[0] === "h") { e.preventDefault(); return; }
    const plain = cur.kind[0] === "h";
    if (e.key === "Enter" && !e.nativeEvent.isComposing) {
      e.preventDefault();
      if (e.shiftKey) { document.execCommand("insertLineBreak"); return; }
      const list = cur.kind === "bullet" || cur.kind === "number";
      if (list && !fromDom(el).trim()) { swap(cur.key, { kind: "p", id: newId(), align: "" }, { key: cur.key }); return; }   // Enter on an empty item ends the list
      const [a, b] = splitAtCaret(el, !plain);
      const key = newId();
      const next = [...now.current];
      next.splice(i, 1, { ...cur, text: a }, { key, kind: plain ? "p" : cur.kind, text: b, id: list ? cur.id : newId(), align: plain ? "" : cur.align });
      commit(next, { key, at: "start" });
      return;
    }
    if (e.key === "Backspace" && caretAtStart(el)) {
      const prev = now.current[i - 1];
      if (cur.kind === "bullet" || cur.kind === "number") { e.preventDefault(); swap(cur.key, { kind: "p", id: newId(), align: "" }, { key: cur.key, at: "start" }); return; }
      if (!prev) return;
      e.preventDefault();
      if (prev.kind === "break") { commit(now.current.filter((r) => r !== prev), { key: cur.key, at: "start" }); return; }
      if (prev.kind === "table") return;
      const before = page.current.querySelector(`[data-row="${prev.key}"]`)?.textContent.length || 0;
      const text = `${prev.text}${prev.kind[0] === "h" ? cur.text.replace(/\*\*/g, "") : cur.text}`.replace(/\*\*\*\*/g, "");
      commit(now.current.filter((r) => r !== cur).map((r) => (r === prev ? { ...prev, text } : r)), { key: prev.key, at: before });
      return;
    }
    if (e.key === "ArrowUp" || e.key === "ArrowDown") {
      const sel = window.getSelection();
      if (!sel?.isCollapsed || !sel.rangeCount) return;
      const box = el.getBoundingClientRect();
      const caret = sel.getRangeAt(0).getBoundingClientRect();
      const up = e.key === "ArrowUp";
      if (caret.height && (up ? caret.top - box.top > caret.height : box.bottom - caret.bottom > caret.height)) return;
      const all = [...page.current.querySelectorAll("[contenteditable=true][data-row]")];
      const to = all[all.indexOf(el) + (up ? -1 : 1)];
      if (to) { e.preventDefault(); putCaret(to, up ? "end" : "start"); }
    }
  };

  let count = 0;
  return (
    <div className="overflow-hidden rounded-2xl border border-gray-200 bg-gray-100">
      <div role="toolbar" aria-label="Document tools" className="sticky top-0 z-10 flex flex-wrap items-center gap-0.5 border-b border-gray-200 bg-white px-2 py-1.5">
        <Tool icon={Undo2} label="Undo (Ctrl+Z)" onClick={undo} disabled={disabled || !past.current.length} />
        <Tool icon={Redo2} label="Redo (Ctrl+Y)" onClick={redo} disabled={disabled || !future.current.length} />
        <Line />
        <select aria-label="Text style" value={isText(row) ? row.kind : ""} disabled={disabled || !isText(row)} onChange={(e) => setLook(e.target.value)}
          className="h-8 rounded-lg border border-gray-200 bg-white px-2 text-sm text-gray-800 disabled:opacity-50">
          {!isText(row) && <option value="">Text style</option>}
          {LOOKS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
        </select>
        <Tool icon={Bold} label="Bold (Ctrl+B)" onClick={() => document.execCommand("bold")} disabled={disabled || !isText(row) || row.kind[0] === "h"} />
        {[["", AlignLeft, "Align left"], ["center", AlignCenter, "Centre"], ["right", AlignRight, "Align right"]].map(([v, Icon, l]) => (
          <Tool key={l} icon={Icon} label={l} active={isText(row) && (row.align || "") === v} onClick={() => swap(row.key, { align: v }, { key: row.key })}
            disabled={disabled || !row || !(row.kind === "p" || row.kind[0] === "h")} />
        ))}
        <Line />
        <select aria-label="Insert a detail" value="" disabled={disabled || !row || row.kind === "break"} onChange={(e) => insertField(e.target.value)}
          className="h-8 w-40 rounded-lg border border-gray-200 bg-white px-2 text-sm text-gray-800 disabled:opacity-50">
          <option value="">Insert a detail…</option>
          {fields.map((f) => <option key={f.key} value={f.key}>{f.label}</option>)}
        </select>
        <Tool icon={Pilcrow} label="Add a paragraph below" onClick={addParagraph} disabled={disabled} />
        <Tool icon={Table2} label="Add a table below" onClick={addTable} disabled={disabled} />
        <Tool icon={FileMinus2} label="Start a new page below" onClick={() => commit(insertAfter({ key: newId(), kind: "break", id: newId() }))} disabled={disabled || index < 0} />
        <Line />
        <Tool icon={ArrowUp} label="Move up" onClick={() => move(-1)} disabled={disabled || index <= 0} />
        <Tool icon={ArrowDown} label="Move down" onClick={() => move(1)} disabled={disabled || index < 0 || index === rows.length - 1} />
        <Tool icon={Trash2} label={inTable ? "Remove the table" : "Remove this part"} onClick={remove} disabled={disabled || index < 0} />
        {inTable && (
          <span className="flex flex-wrap items-center gap-1 pl-1 text-xs font-medium text-gray-700" role="group" aria-label="Table">
            {[["Add row", Rows3, () => grid((g) => { g.splice(r0 + 1, 0, g[0].map(() => "")); return g; }, { r: r0 + 1, c: c0 }), false],
              ["Remove row", Rows3, () => grid((g) => { g.splice(r0, 1); return g; }, { r: Math.max(0, r0 - 1), c: c0 }), row.grid.length < 2],
              ["Add column", Columns3, () => grid((g) => g.map((x) => { x.splice(c0 + 1, 0, ""); return x; }), { r: r0, c: c0 + 1 }), row.grid[0].length >= 20],
              ["Remove column", Columns3, () => grid((g) => g.map((x) => { x.splice(c0, 1); return x; }), { r: r0, c: Math.max(0, c0 - 1) }), row.grid[0].length < 2],
            ].map(([l, Icon, fn, off]) => (
              <button key={l} type="button" onMouseDown={(e) => e.preventDefault()} onClick={fn} disabled={disabled || off}
                className="inline-flex h-8 items-center gap-1 rounded-lg border border-gray-200 px-2 hover:bg-gray-50 disabled:opacity-40">
                <Icon className="h-3.5 w-3.5" aria-hidden="true" />{l}
              </button>
            ))}
          </span>
        )}
      </div>
      <div className="max-h-[70vh] overflow-y-auto p-3 sm:p-6">
        <div ref={page} onKeyDown={onKeyDown} aria-label="Document" role="group"
          className={`mx-auto min-h-[30rem] max-w-[794px] bg-white px-5 py-8 text-gray-900 shadow-md ring-1 ring-black/5 sm:px-14 sm:py-12 ${disabled ? "pointer-events-none opacity-60" : ""}`}>
          {rows.map((r, i) => {
            count = r.kind === "number" ? (rows[i - 1]?.kind === "number" && rows[i - 1].id === r.id ? count + 1 : 1) : 0;
            const on = r.key === at.key;
            if (r.kind === "break") {
              return (
                <button key={r.key} type="button" onClick={() => setAt({ key: r.key })} aria-label="Page break"
                  className={`my-4 flex w-full items-center gap-3 rounded py-1 text-xs font-medium text-gray-500 ${on ? "bg-blue-50" : ""}`}>
                  <span className="h-px flex-1 border-t border-dashed border-gray-300" />New page<span className="h-px flex-1 border-t border-dashed border-gray-300" />
                </button>
              );
            }
            if (r.kind === "table") {
              return (
                <div key={r.key} className="my-3 overflow-x-auto">
                  <table className="w-full border-collapse text-sm">
                    <tbody>
                      {r.grid.map((cells, ri) => (
                        <tr key={ri}>{cells.map((c, ci) => (
                          <td key={ci} className={`min-w-[5rem] border border-gray-300 px-2 py-1.5 align-top ${ri === 0 ? "bg-gray-50 font-semibold" : ""}`}>
                            <Editable value={c} plain labels={labels} hint={fieldHint} data-row={r.key} data-cell={`${ri}-${ci}`} aria-label={`Table row ${ri + 1} column ${ci + 1}`}
                              onFocus={() => setAt({ key: r.key, r: ri, c: ci })}
                              onText={(text) => swap(r.key, { grid: now.current.find((x) => x.key === r.key).grid.map((row2, a) => (a === ri ? row2.map((x, b) => (b === ci ? text : x)) : row2)) }, null, `${r.key}-${ri}-${ci}`)} />
                          </td>
                        ))}</tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              );
            }
            const list = r.kind === "bullet" || r.kind === "number";
            return (
              <div key={r.key} className={`-mx-2 flex gap-2 rounded px-2 ${list ? "my-1 pl-6" : r.kind === "p" ? "my-2.5" : "mb-2 mt-4"} ${on ? "bg-blue-50/50" : ""}`}>
                {list && <span className="w-5 shrink-0 select-none text-right leading-relaxed text-gray-700" aria-hidden="true">{r.kind === "number" ? `${count}.` : "•"}</span>}
                <Editable value={r.text} plain={r.kind[0] === "h"} labels={labels} hint={fieldHint} data-row={r.key} aria-label={`${NAMES[r.kind]}, part ${i + 1}`}
                  className={`min-w-0 flex-1 ${CLASS[r.kind]}`} style={{ textAlign: r.align || undefined }}
                  onFocus={() => setAt({ key: r.key })} onText={(text) => swap(r.key, { text }, null, r.key)} />
              </div>
            );
          })}
          <button type="button" onClick={() => { const key = newId(); commit([...now.current, { key, kind: "p", text: "", id: newId() }], { key }); }} disabled={disabled}
            className="mt-4 inline-flex items-center gap-1 rounded-lg px-2 py-1 text-xs font-semibold text-blue-700 hover:bg-blue-50">
            <Plus className="h-3.5 w-3.5" aria-hidden="true" />Add text at the end
          </button>
        </div>
      </div>
    </div>
  );
}
