/**
 * The employee lists answer in camelCase (firstName, jobTitle); the people pickers read snake_case (first_name, job_title),
 * so they showed an e-mail address or nothing in place of the person's name. Each row keeps both spellings.
 */
const snake = (key) => key.replace(/[A-Z]/g, (c) => `_${c.toLowerCase()}`);

export function bothSpellings(row) {
  if (!row || typeof row !== "object" || Array.isArray(row)) return row;
  const out = { ...row };
  for (const [key, value] of Object.entries(row)) {
    const other = snake(key);
    if (other !== key && out[other] === undefined) out[other] = value;
  }
  if (out.full_name == null) {
    const full = [out.first_name, out.last_name].filter(Boolean).join(" ");
    if (full) out.full_name = full;
  }
  return out;
}

/** The same for a list answer: an array, or a page ({ items, total }). */
export function peopleBothWays(answer) {
  if (Array.isArray(answer)) return answer.map(bothSpellings);
  return Array.isArray(answer?.items) ? { ...answer, items: answer.items.map(bothSpellings) } : answer;
}
