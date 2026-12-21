/**
 * __tests__/draftErrorText.test.mjs
 * ----------------------------------
 * A joining / welcome letter asked for someone who is not joining is refused with SUBJECT_NOT_JOINING; the AI Drafts page
 * says why, and what to use instead, in the same words as the chat.
 */
import "./support/setup-jsdom.mjs";
import { test } from "node:test";
import assert from "node:assert/strict";

const { draftErrorText } = await import("../src/service/copilotDraftsService.js");

test("someone leaving: suggests an experience letter", () => {
  const text = draftErrorText({ code: "SUBJECT_NOT_JOINING", fields: ["leaving"] });
  assert.match(text, /only for someone who is joining/);
  assert.match(text, /experience \/ service letter/);
});

test("someone employed for a while: suggests an employment verification letter", () => {
  assert.match(draftErrorText({ code: "SUBJECT_NOT_JOINING", fields: ["joined_earlier"] }), /employment verification letter/);
});

test("other refusals are unchanged", () => {
  assert.match(draftErrorText({ code: "MISSING_FACTS", fields: ["job_title"] }), /Missing: /);
});

test("an open draft already exists: open it instead of starting a second", () => {
  assert.match(draftErrorText({ code: "DRAFT_EXISTS", fields: ["in_review"], draft_id: 7 }), /already an open draft/);
});
