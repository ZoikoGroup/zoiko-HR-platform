/** Recruitment QA BUG-12: once the interview is held the candidate's badge says so (green), not "Interview". */
import "./support/setup-jsdom.mjs";
import { test } from "node:test";
import assert from "node:assert/strict";

test("the Interview stage badge follows the interviews", async (t) => {
  t.mock.module("react-router-dom", { exports: { NavLink: () => null, useNavigate: () => () => {}, useParams: () => ({}), useSearchParams: () => [new URLSearchParams()] } });
  const { candidateBadge } = await import(`../src/modules/zoiko-hr/recruitment/candidates.jsx?t=${Math.random()}`);
  const b = (stage, status = "interview") => { const x = candidateBadge({ status, interview_stage: stage }); return [x.tone, x.label]; };
  assert.deepEqual(b("completed"), ["green", "Interview completed"]);
  assert.deepEqual(b("cleared"), ["green", "Interview cleared"]);
  assert.deepEqual(b("scheduled"), ["amber", "Interview scheduled"]);
  assert.deepEqual(b(null), ["amber", "Interview"]);
  assert.deepEqual(b("cleared", "offer"), ["teal", "Offer"], "later stages keep their own badge");
});
