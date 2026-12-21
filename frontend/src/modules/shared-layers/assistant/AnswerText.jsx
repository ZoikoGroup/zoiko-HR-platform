// Renders the small formatting subset the assistant's prompt allows —
// paragraphs, "- " / "1. " lists, **bold** and simple "| a | b |" tables
// (report answers with more than three rows) — as React elements. Never
// HTML: the text is model output, so nothing in it can create markup, links
// or scripts (architecture spec: sanitize rich text, no active content).

const BULLET_RE = /^\s*[-*•]\s+(.*)$/;
const NUMBERED_RE = /^\s*\d+[.)]\s+(.*)$/;
const TABLE_ROW_RE = /^\s*\|(.*)\|\s*$/;
const TABLE_RULE_RE = /^\s*\|(\s*:?-{3,}:?\s*\|)+\s*$/;

function cells(line) {
  return line.trim().replace(/^\|/, "").replace(/\|$/, "").split("|").map((c) => c.trim());
}

function inline(text, keyPrefix) {
  return text.split(/(\*\*[^*]+\*\*)/g).map((part, i) =>
    part.startsWith("**") && part.endsWith("**") && part.length > 4
      ? <strong key={`${keyPrefix}-${i}`} className="font-semibold">{part.slice(2, -2)}</strong>
      : part
  );
}

function toBlocks(text) {
  const blocks = [];
  for (const line of text.split("\n")) {
    const last0 = blocks[blocks.length - 1];
    if (TABLE_ROW_RE.test(line)) {
      // a table is a header row, a rule (|---|---|), then rows; a lone "| x |" line stays text
      if (last0?.type === "table") {
        if (!TABLE_RULE_RE.test(line)) last0.rows.push(cells(line));
        continue;
      }
      if (last0?.type === "pending-table" && TABLE_RULE_RE.test(line)) {
        blocks[blocks.length - 1] = { type: "table", head: last0.head, rows: [] };
        continue;
      }
      blocks.push({ type: "pending-table", head: cells(line), raw: line });
      continue;
    }
    if (last0?.type === "pending-table") {
      blocks.pop();
      blocks.push({ type: "p", lines: [last0.raw] });
    }
    const bullet = line.match(BULLET_RE);
    const numbered = !bullet && line.match(NUMBERED_RE);
    const last = blocks[blocks.length - 1];
    if (bullet || numbered) {
      const type = bullet ? "ul" : "ol";
      const item = (bullet || numbered)[1];
      if (last?.type === type) last.items.push(item);
      else blocks.push({ type, items: [item] });
    } else if (!line.trim()) {
      if (last && last.type !== "gap") blocks.push({ type: "gap" });
    } else if (last?.type === "p") {
      last.lines.push(line);
    } else {
      blocks.push({ type: "p", lines: [line] });
    }
  }
  return blocks
    .map((b) => (b.type === "pending-table" ? { type: "p", lines: [b.raw] } : b))
    .filter((b) => b.type !== "gap");
}

export default function AnswerText({ text }) {
  if (!text) return null;
  return (
    <div className="space-y-2">
      {toBlocks(text).map((block, i) => {
        if (block.type === "table") {
          return (
            <div key={i} className="overflow-x-auto">
              <table className="min-w-full border-collapse text-left text-[0.92em]">
                <thead>
                  <tr>{block.head.map((h, j) => <th key={j} scope="col" className="border-b px-2 py-1 font-semibold">{inline(h, `${i}-h${j}`)}</th>)}</tr>
                </thead>
                <tbody>
                  {block.rows.map((row, r) => (
                    <tr key={r} className="border-b last:border-b-0">
                      {block.head.map((_, j) => <td key={j} className="px-2 py-1 align-top">{inline(row[j] ?? "", `${i}-${r}-${j}`)}</td>)}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          );
        }
        if (block.type === "p") {
          return <p key={i} className="whitespace-pre-line">{inline(block.lines.join("\n"), i)}</p>;
        }
        const List = block.type;
        return (
          <List key={i} className={`space-y-1 pl-5 ${List === "ul" ? "list-disc" : "list-decimal"}`}>
            {block.items.map((item, j) => <li key={j}>{inline(item, `${i}-${j}`)}</li>)}
          </List>
        );
      })}
    </div>
  );
}
