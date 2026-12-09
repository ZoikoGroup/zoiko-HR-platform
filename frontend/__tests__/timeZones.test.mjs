/** Recruitment QA BUG-9: time zones read "(UTC+05:30) India Standard Time – Kolkata", sorted by offset, searchable. */
import { test } from "node:test";
import assert from "node:assert/strict";
import { formatOffset, matchTimeZone, offsetMinutes, timeZoneOption, timeZoneOptions, timeZoneShort, zoneCity }
  from "../src/utils/timeZones.js";

const AT = new Date("2026-12-08T12:00:00Z");

test("a zone reads with its UTC offset and real name, not the raw IANA id", () => {
  assert.equal(timeZoneOption("Asia/Kolkata", { at: AT, mine: "" }).label, "(UTC+05:30) India Standard Time – Kolkata");
  assert.equal(timeZoneOption("Indian/Maldives", { at: AT, mine: "" }).label, "(UTC+05:00) Maldives Time – Maldives");
  assert.equal(timeZoneOption("America/New_York", { at: AT, mine: "" }).label, "(UTC−05:00) Eastern Standard Time – New York");
  assert.equal(timeZoneOption("Asia/Kolkata", { at: AT, mine: "Asia/Kolkata" }).label, "(UTC+05:30) India Standard Time – Kolkata · your time zone");
  assert.equal(timeZoneOption("Asia/Kolkata", { at: AT }).value, "Asia/Kolkata", "the stored value stays the IANA id");
});

test("offsets, cities and the short form shown beside a time", () => {
  assert.equal(offsetMinutes("Asia/Kathmandu", AT), 345);
  assert.equal(offsetMinutes("UTC", AT), 0);
  assert.equal(formatOffset(-210), "UTC−03:30");
  assert.equal(zoneCity("America/Argentina/Buenos_Aires"), "Buenos Aires");
  assert.equal(timeZoneShort("Asia/Kolkata", AT), "Kolkata, UTC+05:30");
  assert.equal(timeZoneShort("Not/AZone", AT), "Not/AZone");
});

test("the person's own zone comes first, then every zone by offset; a saved unknown id is kept", () => {
  const list = timeZoneOptions({ at: AT, mine: "Asia/Kolkata", extra: ["Asia/Calcutta"] });
  assert.equal(list[0].value, "Asia/Kolkata");
  const rest = list.slice(1).map((o) => o.offset);
  assert.deepEqual(rest, [...rest].sort((a, b) => a - b));
  assert.ok(list.length > 300);
  assert.equal(new Set(list.map((o) => o.value)).size, list.length);
});

test("search finds a zone by city, country, name, abbreviation or offset", () => {
  const kolkata = timeZoneOption("Asia/Kolkata", { at: AT, mine: "" });
  for (const q of ["kolkata", "India", "india standard", "IST", "+5:30", "utc+05:30", "Asia/Kolkata", "mumbai", "india kolkata"]) {
    assert.ok(matchTimeZone(kolkata, q), q);
  }
  assert.equal(matchTimeZone(kolkata, "london"), false);
  const maldives = timeZoneOption("Indian/Maldives", { at: AT, mine: "" });
  assert.ok(matchTimeZone(maldives, "indian ocean"));
  assert.ok(matchTimeZone(timeZoneOption("America/New_York", { at: AT, mine: "" }), "-5"));
});

test("Schedule interview: the Time zone field is a searchable list of readable zones", async (t) => {
  await import("./support/setup-jsdom.mjs");
  const React = (await import("react")).default;
  const { render, screen, fireEvent, act, cleanup, within } = await import("@testing-library/react");
  t.after(() => cleanup());
  const ok = async () => ({});
  t.mock.module("react-router-dom", { exports: { NavLink: ({ children }) => React.createElement("a", null, typeof children === "function" ? children({ isActive: false }) : children) } });
  t.mock.module("../src/components/HRPage.jsx", { exports: { default: ({ children }) => React.createElement("div", null, children) } });
  t.mock.module("../src/service/hrService.js", { exports: { getInterviews: async () => ({ items: [] }), createInterview: ok, updateInterview: ok,
    updateInterviewFeedback: ok, deleteInterview: ok, getCandidates: async () => ({ items: [] }) } });
  t.mock.module("../src/service/employee.js", { exports: { getEmployees: async () => ({ items: [] }) } });
  const { default: Page } = await import(`../src/modules/zoiko-hr/recruitment/interviews.jsx?t=${Math.random()}`);
  render(React.createElement(Page));
  const settle = () => act(async () => { await new Promise((r) => setTimeout(r, 30)); });
  for (let i = 0; i < 6; i++) await settle();
  fireEvent.click(screen.getAllByRole("button", { name: /Schedule Interview/i })[0]);
  await settle();
  const field = document.getElementById("iv-tz");
  assert.equal(field.tagName, "BUTTON", "a searchable list, not a native select of raw ids");
  assert.match(field.textContent, /^\(UTC[+−]\d{2}:\d{2}\) /, "defaults to the person's own zone, shown with its offset");
  fireEvent.mouseDown(field);
  await settle();
  const search = screen.getByLabelText("Search time zones");
  fireEvent.change(search, { target: { value: "maldives" } });
  await settle();
  const list = screen.getByRole("listbox");
  const options = within(list).getAllByRole("option").map((o) => o.textContent);
  assert.ok(options.some((o) => /\(UTC\+05:00\) Maldives Time – Maldives/.test(o)), options.join(" | "));
  assert.ok(!options.some((o) => o === "Indian/Maldives"));
});
