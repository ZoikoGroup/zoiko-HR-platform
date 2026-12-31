// The parts of an onboarding document that are more than text (signature rows, questions, answer boxes, wording filled from the
// role), drawn on the Word-like page the way they are printed. `T("rows.0.1")` is the text at that place, typed on directly.
import { textAt } from "./packageRows";

const many = (v) => (Array.isArray(v) ? v : []);
const box = "rounded border border-gray-300 bg-white";

function RoleWording({ block, values }) {
  const items = many(values?.[block.items_from]);
  if (!items.length) {
    return (
      <p className="rounded bg-gray-50 px-3 py-2 text-sm text-gray-600">
        {values ? "Nothing is filled in for this role yet." : "Filled in for each new hire from their role."}
      </p>
    );
  }
  if (block.type === "list") {
    const Tag = block.style === "number" ? "ol" : "ul";
    return <Tag className={`space-y-1 pl-11 ${block.style === "number" ? "list-decimal" : "list-disc"}`}>{items.map((x, i) => <li key={i}>{String(x)}</li>)}</Tag>;
  }
  return items.map((g, i) => (
    <div key={i} className="mb-3">
      <p className="font-bold">{i + 1}. {g.heading || g.title}</p>
      <ul className="mt-1 list-disc space-y-1 pl-11">{many(g.bullets).map((x, j) => <li key={j}>{String(x)}</li>)}</ul>
      {g.success && <p className="mt-2 rounded border border-sky-300 bg-sky-50 px-3 py-2 text-sm"><b>Success looks like:</b> {g.success}</p>}
    </div>
  ));
}

function Child({ block, path, T }) {
  if (typeof textAt(block, "text") === "string") return <div className={block.type === "heading" ? "font-bold" : ""}>{T(`${path}.text`, "Text")}</div>;
  if (Array.isArray(block.items)) return <ul className="list-disc space-y-1 pl-5">{block.items.map((x, i) => (typeof x === "string" ? <li key={i}>{T(`${path}.items.${i}`, `Item ${i + 1}`)}</li> : null))}</ul>;
  return null;
}

export default function PackagePart({ block: b, T, values }) {
  switch (b.type) {
    case "letterhead":
      return <div className="border-b-2 border-gray-300 pb-3"><div className="text-base font-bold">{T("name", "Company name")}</div><div className="text-sm text-gray-700">{T("address", "Company address")}</div></div>;
    case "signature_block":
      return (
        <div>
          {b.statement !== undefined && <div className="mb-3">{T("statement", "Statement above the signatures", { rich: true })}</div>}
          <div className="overflow-x-auto">
            <table className="w-full border-collapse text-sm">
              <thead><tr>{["Party", "Name", "Title", "Signature", "Date"].map((h) => <th key={h} className="border border-gray-300 bg-gray-50 px-2 py-1.5 text-left font-semibold">{h}</th>)}</tr></thead>
              <tbody>
                {many(b.rows).map((r, i) => (
                  <tr key={i}>
                    {["Party", "Name", "Title"].map((h, c) => <td key={h} className="min-w-[6rem] border border-gray-300 px-2 py-2 align-top">{T(`rows.${i}.${c}`, `Signer ${i + 1} ${h.toLowerCase()}`)}</td>)}
                    <td className="min-w-[7rem] border border-gray-300 px-2 py-2 align-top text-xs text-gray-500">Signs here</td>
                    <td className="min-w-[5rem] border border-gray-300 px-2 py-2 align-top">{T(`rows.${i}.3`, `Signer ${i + 1} date`)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      );
    case "checks":
      return (
        <div>
          <div className="font-semibold">{T("label", "Question")}</div>
          <ul className="mt-1.5 grid gap-x-4 gap-y-1 sm:grid-cols-2">
            {many(b.options).map((o, i) => <li key={i} className="flex items-start gap-2"><span aria-hidden="true">☐</span><div className="min-w-0 flex-1">{T(`options.${i}`, `Choice ${i + 1}`)}</div></li>)}
          </ul>
        </div>
      );
    case "textbox":
      return (
        <div>
          <div className="mb-1 font-semibold">{T("label", "Question")}</div>
          <div className={`${box} px-2 py-1 text-xs italic text-gray-500`} style={{ minHeight: `${Math.max(1, Number(b.lines) || 3) * 1.25}rem` }}>
            {b.hint !== undefined && T("hint", "Hint in the answer box")}
          </div>
        </div>
      );
    case "consent":
      return (
        <div>
          <div className="flex items-start gap-2"><span aria-hidden="true">☐</span><div className="min-w-0 flex-1">{T("text", "Consent statement", { rich: true })}</div></div>
          {many(b.after).map((_, i) => <div key={i} className="mt-1 text-sm">{T(`after.${i}`, `Text below ${i + 1}`, { rich: true })}</div>)}
        </div>
      );
    case "fields":
      return (
        <div className={`grid gap-3 ${b.cols === 1 ? "" : "sm:grid-cols-2"}`}>
          {many(b.rows).map((r, i) => (
            <div key={i}>
              <div className="text-sm font-semibold">{T(`rows.${i}.0`, `Field ${i + 1} name`)}</div>
              <div className={`${box} mt-0.5 min-h-[1.9rem] px-2 py-1 text-sm`}>{T(`rows.${i}.1`, `Field ${i + 1} value`)}</div>
              {r[2] ? <div className="text-xs italic text-gray-500">{T(`rows.${i}.2`, `Field ${i + 1} example`)}</div> : null}
            </div>
          ))}
        </div>
      );
    case "toc":
      return (
        <div>
          <ol className="space-y-0.5 text-sm">{many(b.entries).map((e, i) => <li key={i} className="flex gap-3"><span className="w-6 shrink-0 text-right text-gray-600">{e[0]}</span>{e[1]}</li>)}</ol>
          <p className="mt-1 text-xs text-gray-500">Follows the section headings below when you save.</p>
        </div>
      );
    case "cover":
      return <div className="py-6 text-center">{many(b.lines).map((_, i) => <div key={i} className={i ? "" : "text-2xl font-bold"}>{T(`lines.${i}`, `Cover line ${i + 1}`)}</div>)}</div>;
    case "columns":
      return (
        <div className="grid gap-4 sm:grid-cols-2">
          {["left", "right"].map((side) => <div key={side} className="space-y-2">{many(b[side]).map((c, i) => <Child key={i} block={c} path={`${side}.${i}`} T={T} />)}</div>)}
        </div>
      );
    case "chart":
      return <div className={`${box} bg-gray-50 px-3 py-8 text-center`}><div className="font-semibold">{T("title", "Chart title")}</div><div className="text-sm text-gray-600">{T("note", "Chart note")}</div></div>;
    case "activities":
      return <p className="rounded bg-gray-50 px-3 py-2 text-sm text-gray-600">The table of outside activities the new hire declares is printed here.</p>;
    case "clause":
      return <p className="rounded bg-gray-50 px-3 py-2 text-sm text-gray-600">Your standard wording for “{String(b.key || "").replace(/_/g, " ")}” is printed here.</p>;
    case "list": case "groups": case "kpis": return <RoleWording block={b} values={values} />;
    default: return null;
  }
}
