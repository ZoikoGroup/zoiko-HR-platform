// Every page of a paged list endpoint ({items, total, page, per_page}), collected into one answer of the same shape.
// The recruitment screens search, filter and pick from the whole list, so none of them may stop at the first page:
// an organisation with more than one page of candidates must still find, schedule and offer the oldest ones.
export const PAGE_SIZE = 200;          // the most the server gives per page
export const MAX_PAGES = 50;           // a safety stop: 10,000 rows

export async function fetchAllPages(fetchPage, params = {}, { pageSize = PAGE_SIZE, maxPages = MAX_PAGES } = {}) {
  const first = await fetchPage({ ...params, page: 1, per_page: pageSize });
  if (Array.isArray(first)) return first;                                  // a plain list: nothing to page
  const items = Array.isArray(first?.items) ? [...first.items] : [];
  const total = Number(first?.total);
  if (!Number.isFinite(total)) return { ...(first || {}), items };      // not a paged answer: use it as it is
  // the server may give fewer rows per page than asked for: page by its own page size until everything is in
  const size = Number(first?.per_page) > 0 ? Math.min(Number(first.per_page), pageSize) : pageSize;
  let page = 1;
  while (items.length < total && page < maxPages) {
    page += 1;
    const next = await fetchPage({ ...params, page, per_page: size });
    const rows = Array.isArray(next?.items) ? next.items : [];
    if (!rows.length) break;
    items.push(...rows);
  }
  // a row created or deleted between two pages can shift the pages: keep each record once
  const seen = new Set();
  const unique = items.filter((r) => {
    const key = r && r.id != null ? r.id : null;
    if (key == null) return true;
    if (seen.has(key)) return false;
    seen.add(key);
    return true;
  });
  return { ...first, items: unique, page: 1, per_page: unique.length, total: Math.max(total, unique.length) };
}
