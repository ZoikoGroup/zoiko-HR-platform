# M7 Offboarding coordination and HR reports: plan (for approval before coding)

Status: **approved 2026-12-11** (all five recommendations in §6 accepted). M7.1 done.

Source requirements: "ZOIKOHR AI Copilot" Phase 3 (onboarding *and offboarding* coordination; notifications) and
Phase 4 (HR analytics and recommendations), §3B (offboarding, HR reporting and analytics) and §3D (overdue tasks,
pending approvals). The M6 plan ([m6_workflow_agent_plan.md](m6_workflow_agent_plan.md), decision 3) moved
offboarding and reports to M7. The guiding rule is unchanged: *let AI do the work, let the system enforce the rules,
let people remain in control.*

## 1. What we found while planning

**Offboarding already does most of the routine work by itself.** When HR approves an exit
(`offboarding.service._approve`), the product already:
- creates the clearance tasks from the organization's checklist and notifies their owners;
- lists every asset assigned to the leaver for return (`sync_assets`);
- sends the exit interview (setting `interview_auto_send`, on by default);
- issues the resignation acknowledgement (setting `auto_issue_acknowledgement`);
- reminds owners of overdue clearance tasks every few days (`offboarding.jobs`, `reminder_every_days`);
- ticks clearance items that mirror another record (assets, settlement, interview, relieving letter).

"What is left for Jane?" (`person_status`) already covers leavers too: open clearance tasks, assets not returned,
the settlement, and what blocks closing the case.

So an offboarding agent that copies M6 step-for-step would mostly do what the product already does. M7 therefore
gives the agent **only the gaps**, and puts more weight on reports, which the Copilot cannot answer today beyond
headcount and the employee list.

## 2. What M7 delivers

### Part A: offboarding coordination (agent goal `coordinate_offboarding`)

An HR admin types **"Coordinate the offboarding for Jane"** (also "wrap up Jane's exit"). Jane must have an exit
case that HR has already **approved**. The agent never starts, approves or rejects an exit. It then works the same way
as M6: a plan saying "Nothing has been done yet", chosen steps, "Yes, send it" for anything outward, then results.

| Step | Existing function | Kind | Not needed when | Cannot run yet when |
|---|---|---|---|---|
| Refresh the asset return list | `offboarding.service.sync_assets` | internal | every assigned asset is already listed | — |
| Chase the owners of overdue clearance tasks now | `offboarding.service._notify` (the reminder the nightly job sends) | **notifies people** | nothing is overdue | an overdue task has no owner (named in the plan) |
| Send the exit interview | `offboarding.service.send_interview` | **notifies the leaver** | already sent or submitted | the exit type has no interview (e.g. death in service) |
| Send the leaver their document link | `offboarding.documents.send_link` | **e-mails the leaver** | no issued document, or already sent after the last issue | no e-mail address |
| Prepare the experience letter (unissued draft) | D9 drafting `service.create` (`experience_letter`) | internal | a live draft or issued experience letter exists | drafting off; facts missing (needs the last working day) |

The plan also **lists, without acting**, what needs a person: clearance tasks with no owner, the settlement status,
whether access has been stopped, and what still blocks closing the case (`close_blockers`).

Never in M7: starting an exit, approving / rejecting / cancelling one, stopping access, the final settlement,
issuing the relieving or experience letter, closing the case, or anything about the reason for leaving. These are
decisions with legal or pay effect and stay in Exit Cases.

### Part B: HR reports in the chat (read only)

HR admins and organization admins can ask for figures the product already computes on its report screens:

| Question (examples) | Existing source | Screen linked in the answer |
|---|---|---|
| "Headcount by department" | `employees` (as `data_answers.org_headcount`, grouped) | Employee Management → Reports |
| "Who joins this month / next month?" | the joining report (`hr.router.onboarding_joining_report` logic) | Onboarding → Reports |
| "Who is leaving this month?" "How many exits this quarter?" | `offboarding.service.dashboard`, `list_cases` | Exit Cases |
| "Leave taken this month by type" | the leave statistics behind Leave → Reports | Leave → Reports |
| "Attendance this week" (late, absent, on time) | `attendance` analytics summary | Attendance Analytics |

Rules for every report answer:
- **Same rights as the screen.** If the person cannot open the report screen, the Copilot does not answer the
  question either, and does not say whether the data exists.
- **Counts and short lists only**, at most 10 names, with a link to the full screen. No export from the chat.
- **No pay or compensation**, ever. The existing compensation hard-block stays.
- **Small groups are not split.** A breakdown that would show a group of fewer than 5 people (for example exits
  by reason in a small department) is merged into "other" or refused. Exit reasons and exit-interview answers are not
  reported in M7 at all.
- **Figures come from code, not the model.** The answer is built from the query result. The model may only phrase
  it, and every number in the reply must match the query.
- Pending approvals and overdue tasks are not repeated here. "What needs to be done next?" already answers them (Part C).
- An employee asking for organization figures gets the usual "HR and admins only" answer.

### Part C: Copilot work in "What needs to be done next?" (§3D)

"What needs to be done next?" already exists (M2, `adapters/zoiko_hr/work_items.py`). It covers onboarding,
offboarding decisions and overdue clearance tasks, approvals, and probation reviews due in 14 days. M7 adds only what
the Copilot itself created and nobody finished:
- AI drafts waiting for review, or approved but not handed off;
- welcome letters the agent prepared and nobody issued;
- agent plans shown but not confirmed, and steps that failed.

It is read only, with the same rights as the existing sections.

## 3. How it is built

- **Same engine as M6.** The offboarding goal is a new entry in the M6 agent registry
  (`adapters/zoiko_hr/agent_offboarding.py`), with the same plan tables, fingerprint, stale check, 24-hour expiry,
  idempotency per step, audit and switches. **No new tables, so no migration.**
- **Each step re-checks right before it runs** that the case is still approved and still in this organization, and
  that the person is still HR.
- **Reports are a new read-only adapter** (`adapters/zoiko_hr/reports.py`) with one function per report. Each checks
  the screen's permission and plan feature first, and is registered in the tool registry, as the privacy suite
  requires. Questions are recognized by fixed patterns, as with leave and drafting. The model does not pick queries.
- **Frontend:** the M6 plan panel already shows steps, outward confirmations and results, so no new panel is needed.
  Report answers are text with a link. A simple table appears only where the answer has more than three rows.

## 4. Switches

- **Part A** uses the M6 switches: `HR_COPILOT_AGENT_RELEASED`, the organization control "Allow the Copilot to run
  confirmed workflow steps", the action kill switch, the HR role, and the plan feature `hr.ai.workflow_assist`. It also
  needs the offboarding feature `hr.lifecycle.offboarding`.
- **Parts B and C** are read only. They follow the same rights as the screens and need no new switch.
  Recommendation 2 below asks whether you want one anyway.

## 5. Delivery

| Part | Content | Estimate |
|---|---|---|
| M7.0 | This plan, approved | — |
| M7.1 | Offboarding goal: steps in the adapter, intent, re-checks, tests | 2 days |
| M7.2 | Report adapter: five reports, permission checks, small-group rule, tests | 2–3 days |
| M7.3 | Copilot work (drafts, prepared letters, plans) in "What needs to be done next?", tests | 0.5 day |
| M7.4 | Frontend: report tables in the chat, plan panel wording for offboarding, tests | 1 day |
| M7.5 | Full test suites, live test with screenshots, mapping and sign-off documents | 1 day |

About **7 working days**. Each part is committed separately on `ravi-changes`; push only when told.

## 6. Decisions (approved 2026-12-11, recommendation first)

1. **Experience letter step.** *Recommended:* the agent prepares a D9 **draft** only. A real hand-off is not possible
   until HR/Legal supply the HR-POST-001 template, and the offboarding module's own "issue" would issue at once, which
   the agent must never do. *Alternative:* leave the letter out of M7 entirely.
2. **Reports switch.** *Recommended:* no separate switch. Reports only show what the person can already see on the
   screens. *Alternative:* an organization control "Allow report answers in the Copilot", off by default.
3. **Small-group threshold.** *Recommended:* 5. HR/Legal and Privacy may want a different number.
4. **Chasing overdue owners.** *Recommended:* allowed at most once a day per task, and shown in the plan as "sends a
   reminder to N people".
5. **Release.** *Recommended:* the same three sign-offs as M6 and D9 (HR/Legal, Privacy/Security, QA) before Part A
   is switched on in live. Parts B and C go to the same reviewers in the same pack.

## 7. Not in M7

- Starting or deciding exits, stopping access, settlements, closing cases (human decisions).
- Exit reasons, exit-interview analytics, attrition prediction, or any per-person risk score.
- Pay, compensation or payroll figures.
- Multilingual answers and voice for reports (Phase 2 and 4 items, later).
- The four Zoiko documents named in §3C (Job Description, NDA, Affidavit of Employment Exclusivity, Daily KPI). The
  Job Description template is blocked pending counsel sign-off, and there are no templates for the other three.
  HR/Legal must supply wording first; this is tracked separately.

## 8. Progress

- **M7.1 done.** `adapters/zoiko_hr/agent_offboarding.py`, goal `coordinate_offboarding`, registered beside the
  onboarding goal (no new tables, no migration). Only an approved or exited case of the requester's own organization,
  with the plan's offboarding feature; a case waiting for a decision is refused with "the Copilot does not decide
  exits". Steps: update the asset return list (`sync_assets`); remind owners of overdue clearance tasks (outward, at
  most once a day per task, the nightly job's notification; tasks with no owner are named, not chased); send the exit
  interview when it was not sent (outward; declined, started or answered interviews are left alone); after the last
  day, e-mail a fresh link for issued documents whose link is missing or expired (outward); an experience letter as a
  D9 draft only (never issued; not needed when one is issued or a live draft exists). The plan's new `notes` list what
  needs a person: unowned tasks, access still active, settlement status, and what blocks closing. Chat: "Coordinate the
  offboarding for Sam", "Wrap up Sam's exit", "Handle the exit process for Sam"; "my exit", "how do I…" and exit
  interview or exit document questions do not reach the agent. The plan panel links each done step to its screen.
  Tests: `backend/tests/doc_templates/test_dt_agent_offboarding.py` (9).
- **M7.2 done.** `adapters/zoiko_hr/reports.py`: the five Part B reports, read only, for HR admins and organization
  admins whose menu and plan include the report screen; anyone else gets "Reports like this are for HR admins and
  organization admins." and no figures. Headcount by department (active employees; departments under 5 merged into
  "Smaller departments"); who joins this month or next (new hires, not cancelled or deleted); who is leaving this month
  (approved, exited or closed cases, by last working day) and exits this quarter; leave taken this month by type
  (approved leave, days in the month; types taken by fewer than 5 people merged into "Other types"); attendance this
  week (on time, late, absent; a figure about fewer than 5 people shows as "fewer than 5"). At most 10 names, then the
  screen. Exit reasons and exit-interview answers are refused with a fixed answer; leave reasons, pay and HR notes never
  appear. Each answer carries an "Open …" button to its screen (M7.3-style). Two screens differ from the table above:
  headcount links to Departments → Reports (Employee Management → Reports is not in the HR or admin menu) and joiners
  link to Onboarding → New Hires (there is no onboarding reports screen). Tests: `backend/tests/test_copilot_hr_reports.py`.
- **M7.3 done.** `work_items.copilot_work`: a "Copilot work" section in "What needs to be done next?", read only, for
  HR admins and organization admins. AI drafts waiting for review, or approved and not handed off (only when drafting
  is on for the organization, as on the AI Drafts screen; expired drafts are left out); documents the agent prepared
  (`source_ref` `copilot-agent:…`) that are not issued yet; the asker's own agent plans shown but not confirmed (not
  expired), or with selected steps that did not complete (only when the agent is on). Names and titles only, never draft
  text or failure messages. With nothing unfinished it is listed as checked. Opening AI Drafts puts the section first.
  Tests: `backend/tests/test_copilot_next_actions_copilot_work.py` (9).
- **M7.4 done.** Report answers with more than three rows come as a simple table (`reports._rows`: header, rule, at
  most 10 rows, then "…and N more on the screen"; a `|` inside a name cannot break the table); three or fewer stay a
  list. The chat draws the table as plain React elements (`AnswerText.jsx`, never HTML from the answer); read aloud, a
  row is its cells. The plan panel shows the plan's notes as "Still for you to handle (the Copilot does not do these)",
  and an offboarding plan says the Copilot does not decide exits and never closes the case. Tests:
  `frontend/__tests__/answerTextTables.test.mjs` (4), `agentPlanPanel.test.mjs` (+2), `backend/tests/test_copilot_hr_reports.py` (+3).
