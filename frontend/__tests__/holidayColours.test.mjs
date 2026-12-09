/** Attendance QA BUG-35: every public holiday looks the same however its type was saved, each type has its own colour,
 *  and the calendar entries are buttons with a hover lift and a pointer. */
import "./support/setup-jsdom.mjs";
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

test("types are matched whatever their case; each type has its own look", async (t) => {
  t.mock.module("react-router-dom", { exports: { NavLink: () => null, useNavigate: () => () => {}, useLocation: () => ({ pathname: "/" }) } });
  const { holidayType, HOLIDAY_STYLE } = await import(`../src/modules/zoiko-hr/attendance/holidays.jsx?t=${Math.random()}`);
  for (const v of ["public", "PUBLIC", "Public", " public ", "", null]) assert.equal(holidayType(v), "Public", String(v));
  assert.equal(holidayType("company"), "Company");
  assert.equal(holidayType("optional"), "Optional");
  const dots = Object.values(HOLIDAY_STYLE).map((x) => x.dot);
  assert.equal(new Set(dots).size, 3, "Public, Company and Optional are told apart");
});

test("calendar entries are buttons with a pointer and a hover effect", () => {
  const src = readFileSync(new URL("../src/modules/zoiko-hr/attendance/holidays.jsx", import.meta.url), "utf8");
  assert.match(src, /data-testid="holiday-chip"/);
  assert.match(src, /cursor-pointer[^"]*hover:-translate-y-px hover:shadow/);
  assert.doesNotMatch(src, /TYPE_COLORS\[h\.type\]/, "no case-sensitive lookup left");
});
