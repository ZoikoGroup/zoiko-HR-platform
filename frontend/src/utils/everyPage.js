/**
 * "Everyone" lists (people pickers, User Management) ask for the largest page the server allows (200). An organization
 * with more people than that must still see all of them: the remaining pages are fetched and joined into one answer.
 * A screen that pages by itself (it passes `page`, or a smaller per_page) gets exactly the page it asked for.
 */
export const EVERYONE = 200;
const AT_ONCE = 4;

export async function everyPage(params = {}, load) {
  const first = await load(params);
  const items = Array.isArray(first?.items) ? first.items : null;
  if (!items || params.page || Number(params.per_page) < EVERYONE || !params.per_page) return first;
  const size = first.per_page || items.length;
  const pages = size ? Math.ceil((first.total || 0) / size) : 1;
  if (pages <= 1) return first;
  const all = [...items];
  for (let p = 2; p <= pages; p += AT_ONCE) {
    const batch = await Promise.all(Array.from({ length: Math.min(AT_ONCE, pages - p + 1) }, (_, i) => load({ ...params, page: p + i })));
    batch.forEach((r) => all.push(...(r?.items || [])));
  }
  const seen = new Set();
  return { ...first, items: all.filter((e) => (e?.id == null || !seen.has(e.id)) && seen.add(e?.id)) };
}
