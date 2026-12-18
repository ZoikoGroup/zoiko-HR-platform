# M7 offboarding coordination and HR reports: sign-off sheet

M7 adds three things to the Copilot, for HR admins and organization admins:
- **Part A:** coordinating an exit that HR has already approved ("Coordinate the offboarding for Sam"). It works like
  the M6 onboarding agent: a plan, nothing runs until HR confirms, and a separate "Yes, send it" for each step that
  e-mails or notifies someone.
- **Part B:** five read-only reports in the chat:
  - headcount by department;
  - who joins this month or next;
  - who is leaving this month, and exits this quarter;
  - leave taken this month by type;
  - attendance this week.
- **Part C:** "What needs to be done next?" also lists the Copilot's own unfinished work (drafts, prepared letters,
  plans).

Plan and decisions: [m7_offboarding_reports_plan.md](m7_offboarding_reports_plan.md). Code-to-requirement mapping and
test list: [m7_offboarding_reports_mapping.md](m7_offboarding_reports_mapping.md).

**Part A** runs only where M6 already runs: `HR_COPILOT_AGENT_RELEASED=true`, plus the organization control "Allow the
Copilot to run confirmed workflow steps". **Parts B and C** are read only and follow the rights of the screens. Release
needs all three sign-offs below (decision 5: the same three as M6 and D9).

---

## 1. HR / Legal

**You are approving** what the Copilot may do in offboarding, what the reports show, and what it says to people.

| Check | Where to look | OK? |
|---|---|---|
| Only an exit HR already approved can be coordinated; the Copilot never starts, approves, rejects or cancels an exit, stops access, pays the settlement, issues a letter or closes the case | mapping doc, Part A; test `test_an_exit_waiting_for_a_decision_is_not_coordinated` | |
| The five steps are acceptable after confirmation: refresh the asset list, remind owners of overdue clearance tasks (at most once a day per task), send the exit interview if not sent, e-mail a fresh document link after the last day, prepare an experience letter **draft** | `agent_offboarding.py`; tests `test_confirmed_steps_run_through_the_offboarding_services_and_nothing_runs_twice`, `test_overdue_owners_are_chased_again_only_after_a_day` | |
| The experience letter is only an AI-assisted draft, reviewed by someone else in AI Drafts, never issued by the Copilot (decision 1) | test `test_the_experience_letter_is_only_ever_an_ai_draft` | |
| The five reports, and their content, are acceptable for HR admins and organization admins | mapping doc, Part B | |
| A group of fewer than **5** people is never shown on its own (decision 3; confirm the number) | `reports.SMALL_GROUP`; tests `test_headcount_by_department_merges_small_departments`, `test_leave_taken_by_type_hides_small_types_and_every_reason`, `test_attendance_this_week_hides_figures_about_fewer_than_five_people` | |
| Exit reasons and exit-interview answers are never reported; "why are people leaving" gets a fixed answer | test `test_exit_reasons_are_never_reported` | |
| A joining / welcome letter is only drafted for someone joining (starts soon or joined in the last 30 days, no exit case); confirm the 30 days | `draft_facts.JOINING_WINDOW_DAYS`; tests in `test_copilot_drafting_workflow.py` | |
| The wording of the refusals ("Reports like this are for HR admins and organization admins.", "the Copilot does not decide exits"), the plan panel ("Still for you to handle") and the reports is acceptable | `tool_registry.py`, `agent_offboarding.py`, `AgentPlanPanel.jsx`, `reports.py` | |

---

## 2. Privacy / Security

**You are approving** who can see what, what is read, and what is recorded.

| Check | Evidence | OK? |
|---|---|---|
| No model is called for Part A, B or C: plans and figures are built by code. Reports keep working when the AI allowance is used up | `_NO_MODEL_INTENTS`; test `test_reports_keep_working_when_the_ai_allowance_is_used_up` | |
| Reports: HR admins and organization admins only, with the report screen in their menu and its plan feature. Managers and employees get the fixed refusal and no figures, and are not offered the screen | tests `test_managers_and_employees_are_told_it_is_for_hr_and_see_no_figures`, `test_not_in_the_plan_means_no_report`, `test_not_in_the_askers_menu_means_no_report` | |
| At most 10 names per answer, then the screen | test `test_at_most_ten_names_then_the_screen` | |
| No pay, leave reasons, exit reasons, HR notes or exit-interview answers are read into an answer | `reports.py` (no such field is queried); tests assert their absence | |
| Another organization's records never count | test `test_no_other_organizations_records_ever_count` | |
| Copilot work: names and titles only, never draft text or failure messages; plans only the asker's own | tests in `test_copilot_next_actions_copilot_work.py` | |
| A report table is drawn as plain text cells; nothing in an answer can create markup or links | `AnswerText.jsx`; test `a pipe table is drawn as a table with a header and rows` (an `<img onerror>` stays text) | |
| Part A uses the M6 engine unchanged: requester-only plans, references-only results, metadata-only audit, tenant row-level security, the five switches | [m6_signoff.md](m6_signoff.md) §2 | |
| No new tables; the five report tools are registered in the tool registry and pass the privacy suite | `tool_registry.TOOLS`; `backend/tests/privacy/` | |
| Decision 2: no separate switch for reports (they only show what the person can already see on the screens) | plan §6 | |

---

## 3. QA

**You are approving** that it behaves as specified and is safe to pilot.

| Check | Evidence | OK? |
|---|---|---|
| Full backend suite passes | 4 shards run locally on 2026-12-18; results below | |
| Frontend suite passes | `npm test` on 2026-12-18; results below | |
| CI passes on the ravi-changes PR to main | GitHub Actions | |
| Local live check (throwaway database), HR and admin: the five reports answer with the right figures and an "Open …" button; managers and employees are refused | screenshots in the review pack | |
| Local live check: "What needs to be done next?" shows Copilot work (a draft in review) | screenshots | |
| Live check on the pilot server: the same as above, plus "Coordinate the offboarding for <approved leaver>" → confirm → each step's result on its screen; a pending exit is refused | manual, **after production is back up** (the server was unreachable from 2026-12-15) | |

**Not done yet (accept or block):** load and soak testing; the live check on the pilot server.

### Results

| Suite | Date | Result |
|---|---|---|
| Backend, full (4 shards) | 2026-12-18 | 4,723 passed, 29 skipped, 4 failed. Shards 1–3 all passed (1188 / 1188 / 1185 passed, 1 / 1 / 4 skipped); shard 4: 1162 passed, 23 skipped, 4 failed. The 4 failures were all in `test_copilot_next_actions_copilot_work.py`, a test-setup fault, not a product fault: the test drafts expired 60 minutes after the tests were *collected*, and shard 4 took 2 h 15 min. The expiry is now set when each test builds its data; the file re-run: 9 passed |
| Frontend, full | 2026-12-18 | 1813 of 1813 passed |
| Copilot, assistant and drafting suites, after the "who joined" fix | 2026-12-18 | 671 passed (5 batches); routing tests for the tightened pattern: 35 passed |

---

## Decision

| Area | Name | Role | Decision (approve / approve with conditions / reject) | Conditions | Date |
|---|---|---|---|---|---|
| HR / Legal | | | | | |
| Privacy / Security | | | | | |
| QA | | | | | |

Once all three approve, Part A is used where the M6 agent is already switched on; Parts B and C are available to HR
admins and organization admins as soon as the release is deployed.
