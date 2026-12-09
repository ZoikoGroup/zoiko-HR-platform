/**
 * modules/zoiko-hr/leave/reportTrend.js
 * -------------------------------------
 * BUG-28: the Monthly Trend needs one bar per month, split into approved / pending / rejected. The API returns only
 * months that have requests, so this fills the gaps with zero-count months (a quiet month still gets its label, and
 * the series do not jump over it). Pure helpers, so the report page and its tests share the same rules.
 */

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

const keyOf = (year, month) => `${year}-${String(month).padStart(2, "0")}`;
const monthNumber = (value) => Math.min(12, Math.max(1, Number(value) || 1));
const yearNumber = (value) => Number(value) || new Date().getFullYear();

/** "Nov" for a series inside one year; "Nov 25" when the range crosses a year boundary. */
function labelFor(year, month, spansYears) {
  return spansYears ? `${MONTHS[month - 1]} ${String(year).slice(-2)}` : MONTHS[month - 1];
}

/**
 * A continuous month series between the first and last month the API returned. No rows at all means the last six
 * months (a report should not be an empty box). Every entry keeps the API's `count` (all requests, cancelled included)
 * and the three status counts the bars and the legend use.
 */
export function buildMonthlySeries(rows = [], now = new Date()) {
  const clean = (Array.isArray(rows) ? rows : [])
    .map((r) => ({ ...r, year: Number(r?.year), month: Number(r?.month) }))
    .filter((r) => Number.isFinite(r.year) && r.year > 0 && Number.isFinite(r.month) && r.month >= 1 && r.month <= 12);

  let start;
  let end;
  if (clean.length) {
    const keys = clean.map((r) => yearNumber(r.year) * 12 + monthNumber(r.month) - 1);
    start = Math.min(...keys);
    end = Math.max(...keys);
  } else {
    const current = now.getFullYear() * 12 + now.getMonth();
    start = current - 5;
    end = current;
  }

  const byKey = new Map();
  for (const r of clean) {
    const year = yearNumber(r.year);
    const month = monthNumber(r.month);
    const key = keyOf(year, month);
    const entry = byKey.get(key) || { year, month, count: 0, approved: 0, pending: 0, rejected: 0 };
    entry.count += Math.max(0, Number(r.count) || 0);
    for (const status of ["approved", "pending", "rejected"]) {
      entry[status] += Math.max(0, Number(r[status]) || 0);
    }
    byKey.set(key, entry);
  }

  const series = [];
  for (let n = start; n <= end; n += 1) {
    const year = Math.floor(n / 12);
    const month = (n % 12) + 1;
    const found = byKey.get(keyOf(year, month));
    series.push(found || { year, month, count: 0, approved: 0, pending: 0, rejected: 0 });
  }

  const spansYears = new Set(series.map((m) => m.year)).size > 1;
  return series.map((m) => ({
    ...m,
    label: labelFor(m.year, m.month, spansYears),
    // what the stacked bars actually draw: cancelled requests have no colour of their own
    plotted: m.approved + m.pending + m.rejected,
  }));
}

/** The tallest stacked bar. Series visibility toggles must never change this, or the scale would jump. */
export function trendScale(series = []) {
  return Math.max(...series.map((m) => m.plotted || 0), 1);
}

export function trendTotals(series = []) {
  return series.reduce(
    (total, m) => ({
      approved: total.approved + (m.approved || 0),
      pending: total.pending + (m.pending || 0),
      rejected: total.rejected + (m.rejected || 0),
      requests: total.requests + (m.count || 0),
    }),
    { approved: 0, pending: 0, rejected: 0, requests: 0 },
  );
}
