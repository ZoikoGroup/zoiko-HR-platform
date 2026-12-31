// An onboarding document (numbered sections, notices, forms, signature rows, wording filled from the role) as the rows of the
// Word-like page, and back. Whatever is not changed on the page comes back exactly as it was, settings the page does not show
// (conditions, column widths, link targets) included.
let seq = 0;
export const rowId = () => `k${Date.now().toString(36)}${(seq += 1)}`;
const isStr = (x) => typeof x === "string";
const empty = (text) => !String(text || "").replace(/<br\s*\/?>|\*\*/gi, "").trim();
const SIDES = ["center", "right"];
const LOOKS = ["small", "note"];

function blockRows(b, inn) {
  const base = { id: rowId(), src: b, in: inn };
  const row = (kind, more) => ({ ...base, key: rowId(), kind, ...more });
  const part = () => [row("part", { block: b })];
  switch (b.type) {
    case "paragraph":
      return [row("p", { text: b.text || "", align: SIDES.includes(b.style) ? b.style : "", look: LOOKS.includes(b.style) ? b.style : "",
        block: true, blank: empty(b.text) })];
    case "heading": return [row(`h${b.level || 1}`, { text: b.text || "", align: b.style === "center" ? "center" : "" })];
    case "list":
      if (b.items_from || !Array.isArray(b.items)) return part();
      return (b.items.length ? b.items : [""]).map((text) => row(b.style === "number" ? "number" : "bullet", { text, blank: empty(text) }));
    case "table":
      if (b.rows_from || ![b.columns, ...(b.rows || [])].every((r) => Array.isArray(r) && r.every(isStr))) return part();
      return [row("table", { grid: [b.columns, ...b.rows] })];
    case "kv":
      if (!b.rows?.length || !b.rows.every((r) => r.every(isStr))) return part();
      return [row("table", { kv: true, grid: b.rows })];
    case "page_break": return [row("break")];
    case "section": {
      if (inn) return part();
      const head = row("sec", { num: String(b.num ?? ""), text: b.title || "" });
      return [head, ...inside(b.items, { type: "section", id: head.id, src: b })];
    }
    case "notice": {
      if (inn) return part();
      return inside(b.items?.length ? b.items : [""], { type: "notice", id: base.id, src: b });
    }
    default: return part();
  }
}
const inside = (items, group) => (items || []).flatMap((i) => (isStr(i)
  ? [{ key: rowId(), id: rowId(), kind: "p", text: i, align: "", look: "", in: group, blank: empty(i) }] : blockRows(i, group)));

export const toPackageRows = (blocks) => (blocks || []).flatMap((b) => blockRows(b, null));

/** A paragraph printed as plain text of its section ("4.2 …"), not as a block of its own. */
export const isSubclause = (r) => r.kind === "p" && !r.block && !r.align && !r.look && !r.when;

/** What belongs to which section and which number is printed before it: [{ section, label }] for each row. */
export function outline(rows) {
  let open = null;
  let n = 0;
  return rows.map((r) => {
    if (r.kind === "sec") { open = r; n = 0; return { section: r.key, label: "" }; }
    if (r.in?.type !== "section" || !open) { open = null; return { section: null, label: "" }; }
    const counted = isSubclause(r) || r.block?.type === "clause";
    if (counted && open.num.trim()) n += 1;
    return { section: open.key, label: counted && open.num.trim() ? `${open.num.trim()}.${n}` : "" };
  });
}

export function toPackageBlocks(rows) {
  const used = new Set();
  // the settings of the part a row came from; a part made into another kind keeps only its condition
  const from = (r, type) => {
    const src = r.src?.type === type ? { ...r.src } : { type };
    const when = r.when || (r.src?.type !== type && r.src?.include_when);
    if (when) src.include_when = when;
    if (src.id !== undefined) { if (used.has(src.id)) delete src.id; else used.add(src.id); }
    return src;
  };
  const same = (r, type) => r.src?.type === type && r.src;
  const out = [];
  let group = null;                                   // the section or notice being filled
  let list = null;
  const put = (block) => (group ? group.items : out).push(block);

  for (const r of rows) {
    if (r.kind === "sec") {
      const block = { ...from(r, "section"), num: r.num, title: r.text.replace(/\*\*/g, "").replace(/<br\s*\/?>/gi, " "), items: [] };
      if (same(r, "section") && r.num === String(r.src.num ?? "")) block.num = r.src.num;
      group = { kind: "section", items: block.items };
      list = null;
      out.push(block);
      continue;
    }
    if (r.in?.type === "section" && group?.kind === "section") { /* stays in the open section */ }
    else if (r.in?.type === "notice") {
      if (group?.id !== r.in.id) {
        const block = { ...from({ src: r.in.src }, "notice"), items: [] };
        group = { kind: "notice", id: r.in.id, items: block.items };
        list = null;
        out.push(block);
      }
    } else { if (group) list = null; group = null; }

    if (r.kind === "bullet" || r.kind === "number") {
      if (!list || list.style !== r.kind || list.from !== r.id) {
        list = { style: r.kind, from: r.id, block: { ...from(r, "list"), style: r.kind, items: [] } };
        put(list.block);
      }
      if (!empty(r.text) || r.blank) list.block.items.push(r.text);
      continue;
    }
    list = null;
    if (r.kind === "part") put(r.block);
    else if (r.kind === "break") put(from(r, "page_break"));
    else if (r.kind === "table" && r.kv) put({ ...from(r, "kv"), rows: r.grid });
    else if (r.kind === "table") {
      const block = { ...from(r, "table"), columns: r.grid[0], rows: r.grid.slice(1) };
      if (r.src?.columns && r.src.columns.length !== block.columns.length) { delete block.widths; delete block.total; }
      put(block);
    } else if (!empty(r.text) || r.blank) {
      if (r.kind === "p") {
        if (group && (group.kind === "notice" || isSubclause(r))) { put(r.text); continue; }
        const style = r.align || r.look;
        const block = { ...from(r, "paragraph"), text: r.look === "note" && r.text !== r.src?.text ? r.text.replace(/\*\*/g, "") : r.text };
        if (style) block.style = style;
        else if ([...SIDES, ...LOOKS].includes(block.style)) delete block.style;
        put(block);
      } else {
        const block = { ...from(r, "heading"), level: r.align === "center" ? 1 : Number(r.kind[1]), text: r.text };
        if (same(r, "heading") && r.src.level === undefined && block.level === 1) delete block.level;
        if (r.align === "center") block.style = "center"; else delete block.style;
        put(block);
      }
    }
  }
  return contents(out.filter((b) => !(b.type === "list" && !b.items_from && !b.items?.length) && !(b.type === "notice" && !b.items.length))
    .map((b) => (b.type === "section" ? { ...b, items: b.items.filter((i) => !(i?.type === "list" && !i.items_from && !i.items?.length)) } : b)), rows);
}

/** The table of contents follows the section headings: a renamed or renumbered section is renamed there, a new one is added. */
function contents(blocks, rows) {
  const at = blocks.findIndex((b) => b.type === "toc");
  if (at < 0) return blocks;
  const was = (e, r) => String(e[0]) === String(r.src?.num ?? "") && e[1] === r.src?.title;
  const heads = rows.filter((r) => r.kind === "sec" && r.num.trim());
  const listed = blocks[at].entries || [];
  const known = (e) => heads.find((r) => r.src && was(e, r));
  if (!listed.some(known)) return blocks;
  const numbered = heads.map((r) => listed.find((e) => r.src && was(e, r) && String(e[0]) === r.num && e[1] === r.text) || [r.num, r.text]);
  const entries = [...numbered, ...listed.filter((e) => !String(e[0] ?? "").trim())];
  return JSON.stringify(entries) === JSON.stringify(listed) ? blocks : blocks.map((b, i) => (i === at ? { ...b, entries } : b));
}

/** Text of a part at "rows.0.1", and the part with that text changed. */
export const textAt = (block, path) => path.split(".").reduce((v, k) => v?.[k], block);
export function withText(block, path, text) {
  const [head, ...rest] = path.split(".");
  const copy = Array.isArray(block) ? [...block] : { ...block };
  copy[head] = rest.length ? withText(copy[head], rest.join("."), text) : text;
  return copy;
}

const list = (v) => (Array.isArray(v) ? v : []);
/** The blocks to type on, instead of wording that is filled in from the role ("Type over this"). */
export function ownWording(block, values) {
  const items = list(values?.[block.items_from]);
  const when = block.include_when ? { include_when: block.include_when } : {};
  const bullets = (x) => (list(x).length ? [{ type: "list", style: "bullet", items: list(x).map(String), ...when }] : []);
  if (block.type === "list") return [{ type: "list", style: block.style || "bullet", items: items.map(String), ...when }];
  if (block.type === "groups") return items.flatMap((g, i) => [{ type: "heading", level: 3, text: `${i + 1}. ${g.heading || ""}`, ...when }, ...bullets(g.bullets)]);
  return items.flatMap((g, i) => [{ type: "heading", level: 2, text: `${i + 1}. ${g.title || ""}`, ...when }, ...bullets(g.bullets),
    ...(g.success ? [{ type: "notice", items: [`**Success looks like:** ${g.success}`], ...when }] : [])]);
}
