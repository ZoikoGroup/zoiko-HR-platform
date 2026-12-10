/** Super Admin BUG-05: every Billing Overview card opens what it counts; the plans page honours ?pricing=. */
import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

const read = (p) => readFileSync(new URL(p, import.meta.url), "utf8");

test("BUG-05: every StatCard on Billing Overview navigates somewhere", () => {
  const src = read("../src/modules/super-admin/BillingOverviewPage.jsx");
  const cards = src.match(/<StatCard[\s\S]*?\/>/g) || [];
  assert.ok(cards.length >= 8, `expected the two rows of cards, got ${cards.length}`);
  for (const c of cards) assert.match(c, /onClick=\{\(\) => navigate\(/, c.slice(0, 80));
  assert.match(src, /billing\/plans\?pricing=self_serve/);
  assert.match(src, /billing\/plans\?pricing=contract/);
  assert.match(src, /navigate\("\/super-admin\/billing\/discounts"\)/);
  assert.match(src, /navigate\("\/super-admin\/organizations"\)/);
});

test("BUG-05: the plans page filters by ?pricing= and shows a removable chip", () => {
  const src = read("../src/modules/super-admin/BillingPlansPage.jsx");
  assert.match(src, /get\("pricing"\)/);
  assert.match(src, /pricingFilter === "self_serve" \? p\.is_self_serve_enabled/);
  assert.match(src, /is_contract_priced/);
  assert.match(src, /Clear the pricing filter/);
});
