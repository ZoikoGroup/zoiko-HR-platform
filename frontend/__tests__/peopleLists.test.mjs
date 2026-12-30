import { test } from "node:test";
import assert from "node:assert/strict";
import { peopleBothWays, bothSpellings } from "../src/utils/bothSpellings.js";
import { everyPage } from "../src/utils/everyPage.js";
import { withSessionNames } from "../src/utils/sessionUser.js";

test("a person from the employee list has a name under both spellings", () => {
  const [p] = peopleBothWays({ items: [{ id: 3, firstName: "Rohan", lastName: "Das", jobTitle: "Lead" }], total: 1 }).items;
  assert.equal(p.first_name, "Rohan");
  assert.equal(p.full_name, "Rohan Das");
  assert.equal(p.job_title, "Lead");
  assert.equal(p.firstName, "Rohan");
});

test("a value the server sent in snake_case is not replaced", () => {
  assert.equal(bothSpellings({ first_name: "A", firstName: "B" }).first_name, "A");
  assert.deepEqual(peopleBothWays([]), []);
  assert.equal(peopleBothWays(null), null);
});

test("an 'everyone' list of more than 200 people is complete, a paged screen gets its own page", async () => {
  const all = Array.from({ length: 450 }, (_, i) => ({ id: i + 1 }));
  const asked = [];
  const load = async (q) => {
    asked.push(q.page || 1);
    const page = q.page || 1, n = q.per_page;
    return { items: all.slice((page - 1) * n, page * n), total: all.length, per_page: n };
  };
  assert.equal((await everyPage({ per_page: 200 }, load)).items.length, 450);
  assert.deepEqual(asked, [1, 2, 3]);
  assert.equal((await everyPage({ per_page: 25 }, load)).items.length, 25);
  assert.equal((await everyPage({ per_page: 200, page: 2 }, load)).items[0].id, 201);
});

test("the signed-in person's name is read from either spelling", () => {
  assert.equal(withSessionNames({ firstName: "Asha", lastName: "Rao", organizationId: 1 }).full_name, "Asha Rao");
  assert.equal(withSessionNames({ organizationId: 1 }).organization_id, 1);
  assert.equal(withSessionNames(null), null);
});
