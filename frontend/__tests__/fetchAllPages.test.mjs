/** Recruitment lists load every page, not only the newest 100: the server caps a page, the helper keeps asking. */
import test from "node:test";
import assert from "node:assert/strict";
import { fetchAllPages } from "../src/service/fetchAllPages.js";

const server = (total, cap = 100) => {
  const rows = Array.from({ length: total }, (_, i) => ({ id: i + 1 }));
  const calls = [];
  const fetchPage = async (params) => {
    calls.push(params);
    const per = Math.min(params.per_page, cap);
    const start = (params.page - 1) * per;
    return { items: rows.slice(start, start + per), total, page: params.page, per_page: per };
  };
  return { fetchPage, calls };
};

test("150 candidates arrive in full although the server sends at most 100 a page", async () => {
  const { fetchPage, calls } = server(150);
  const out = await fetchAllPages(fetchPage, { search: "x" });
  assert.equal(out.items.length, 150);
  assert.equal(out.total, 150);
  assert.deepEqual(out.items.map((r) => r.id).slice(-1), [150]);
  assert.equal(calls.length, 2);
  assert.ok(calls.every((c) => c.search === "x"));            // filters go with every page
});

test("a short list is one request; a plain array answer is returned as it is", async () => {
  const { fetchPage, calls } = server(3);
  assert.equal((await fetchAllPages(fetchPage)).items.length, 3);
  assert.equal(calls.length, 1);
  assert.deepEqual(await fetchAllPages(async () => [{ id: 1 }]), [{ id: 1 }]);
});

test("an empty page stops the loop, and a record seen twice is kept once", async () => {
  let n = 0;
  const out = await fetchAllPages(async ({ page }) => {
    n += 1;
    if (page === 1) return { items: [{ id: 1 }, { id: 2 }], total: 10, per_page: 2 };
    if (page === 2) return { items: [{ id: 2 }, { id: 3 }], total: 10, per_page: 2 };
    return { items: [], total: 10, per_page: 2 };
  });
  assert.deepEqual(out.items.map((r) => r.id), [1, 2, 3]);
  assert.equal(n, 3);
});
