# M7 offboarding coordination and HR reports: mapping to the code and evidence

Plan and decisions: [m7_offboarding_reports_plan.md](m7_offboarding_reports_plan.md) (approved 2026-12-11). Source
requirements: "ZOIKOHR AI Copilot" Phase 3 (offboarding coordination) and Phase 4 (HR analytics), §3B and §3D. Sign-off
sheet: [m7_signoff.md](m7_signoff.md). Guiding rule: *let AI do the work, let the system enforce the rules, let people
remain in control.*

M7 has three parts:
- **Part A:** the workflow agent coordinates an approved exit ("Coordinate the offboarding for Sam").
- **Part B:** five read-only HR reports in the chat.
- **Part C:** "What needs to be done next?" also lists the Copilot's own unfinished work.

No new tables, so no migration.

## How it is switched on

**Part A** uses the M6 switches (see [m6_workflow_agent_mapping.md](m6_workflow_agent_mapping.md)):
- `HR_COPILOT_AGENT_RELEASED=true`;
- the organization control "Allow the Copilot to run confirmed workflow steps";
- "Disable actions" off (checked again before every step);
- the plan feature `hr.ai.workflow_assist`;
- the HR admin or organization admin role.

It also needs the offboarding plan feature `hr.lifecycle.offboarding`.

**Parts B and C** are read only and need no switch of their own (decision 2). They follow the rights of the screens
that hold the same records:
- **Part B:** the HR admin or organization admin role, the report screen in the asker's menu, and the screen's plan
  feature.
- **Part C:** AI drafts only when drafting is on for the organization; plans only when the agent is on.

## Part A: offboarding coordination (goal `coordinate_offboarding`)

| Requirement / decision | Code | Status |
|---|---|---|
| Only an exit HR has already approved (or past its last day). The agent never starts, approves, rejects or cancels an exit; a case waiting for a decision is refused with "the Copilot does not decide exits" | `adapters/zoiko_hr/agent_offboarding.py` (`ACTIVE`, `_resolve`) | Built |
| Only the gaps the product does not already fill: refresh the asset list, chase overdue owners, send the exit interview if not sent, e-mail a fresh document link after the last day, prepare an experience letter draft | `StepSpec` list in `agent_offboarding.py` | Built |
| Steps that e-mail or notify someone need their own "Yes, send it" | `OUTWARD` steps; panel checkbox | Built |
| Decision 4: overdue owners are chased at most once a day per task | `CHASE_EVERY` | Built |
| Overdue tasks with no owner are named in the plan, not chased | `_check_chase`; plan notes | Built |
| Decision 1: the experience letter is only an AI-assisted D9 draft, reviewed by someone else in AI Drafts; never issued | `_run_letter` → `drafting.service.create` (all D9 checks) | Built |
| What needs a person is listed, never done: unowned tasks, access still active, settlement status, what blocks closing | `notes` in the goal; shown in the panel as "Still for you to handle" (M7.4) | Built |
| Never: stopping access, the settlement, issuing letters, closing the case, the reason for leaving, exit-interview answers | not in any step; module docstring | Built |
| Each step re-checks before it runs that the case is still approved, in this organization, and the person is still HR | `agent/service.run()` (M6 engine) | Built |
| Chat: "Coordinate the offboarding for Sam", "Wrap up Sam's exit"; "my exit", "how do I…" and exit-interview questions do not reach the agent | `agent_intents.py` | Built |
| The plan panel links each done step to its screen, and an offboarding plan says the Copilot does not decide exits or close the case | `AgentPlanPanel.jsx` (`RESULT_LINK`, `GOAL_NOTE`) | Built |

## Part B: HR reports in the chat (read only)

| Requirement / decision | Code | Status |
|---|---|---|
| Five reports: headcount by department; who joins this month / next month; who is leaving this month and exits this quarter; leave taken this month by type; attendance this week | `adapters/zoiko_hr/reports.py` (one function each) | Built |
| Same rights as the screen: HR admin or organization admin, the report screen in their menu, the screen's plan feature. Anyone else gets "Reports like this are for HR admins and organization admins." with no figures | `reports.may_ask()`; `orchestration_service` authorization block; `tool_registry.HR_REPORT_*` | Built |
| Counts and short lists only, at most 10 names, then "…and N more on the screen" | `NAME_LIMIT`, `reports._rows()` | Built |
| Decision 3: a group of fewer than 5 people is merged ("Smaller departments", "Other types") or shown as "fewer than 5" | `SMALL_GROUP`, `merge_small_groups()` | Built |
| No pay, no exit reasons, no exit-interview answers, never a leave's reason. "Why are people leaving" gets a fixed "not reported" answer | `reports.exits()`; no such field is read | Built |
| Figures come from code, not the model; reports keep working when the AI allowance is used up | `_data_answer` (no model call); `conversation_service._NO_MODEL_INTENTS` | Built |
| Questions are recognised by fixed patterns; personal ("my attendance") and policy ("leave policy for new joiners") questions are not reports | `orchestration_service._hr_report_intent` | Built |
| Each answer links to its screen ("Open Department Reports", …) | `reports.SCREENS`, `platform_guide._ANSWER_SCREENS`, `_page_button` | Built |
| M7.4: more than three rows come as a simple table, drawn as plain React elements (never HTML from the text); read aloud as words | `reports._rows()`, `AnswerText.jsx`, `useVoice.speakableText` | Built |
| Registered in the tool registry, as the privacy suite requires | `tool_registry.TOOLS` (five report tools) | Built |

**Deviations from the plan's table (screens):**
- **Headcount** links to Departments → Reports, because Employee Management → Reports is not in the HR or admin menu.
- **Joiners** link to Onboarding → New Hires, because there is no onboarding reports screen.

## Part C: Copilot work in "What needs to be done next?"

| Requirement | Code | Status |
|---|---|---|
| AI drafts waiting for review, or approved but not handed off (drafting on; expired drafts left out) | `work_items.copilot_work` | Built |
| Documents the agent prepared (`source_ref` `copilot-agent:…`) and nobody issued | same | Built |
| The asker's own agent plans shown but not confirmed (not expired), or with chosen steps that did not complete (agent on) | same | Built |
| HR admins and organization admins only; names and titles only, never draft text or failure messages | same | Built |

## Fixes found during M7 testing (in the same release)

- **Joining letters:** a joining / welcome letter or onboarding checklist is only drafted for someone joining (starting
  soon or in the last 30 days, no exit case). Otherwise the Copilot says what to use instead.
  `drafting/service.create`, `draft_facts.not_joining`.
- **Exits counted per person:** a person with two exit cases is listed once, and quarter exits count people, not cases.
- **Document numbers:** a document number already in use is skipped instead of failing the generation
  (`doc_templates/service.next_document_number`).
- **AI allowance:** report and "my team" answers are no longer blocked when the daily AI allowance is used up.

## Tests

| Area | File | Tests |
|---|---|---|
| Part A: offboarding goal against the real offboarding services | `backend/tests/doc_templates/test_dt_agent_offboarding.py` | 9 |
| Part B: reports, rights, small groups, caps, tables, other organizations, AI allowance | `backend/tests/test_copilot_hr_reports.py` | 51 |
| Part B: page buttons | `backend/tests/test_copilot_page_buttons.py` | 18 |
| Part C: Copilot work | `backend/tests/test_copilot_next_actions_copilot_work.py` | 9 |
| Joining letters | `backend/tests/test_copilot_drafting_workflow.py` (joining tests) | 6 |
| Frontend: tables, plan panel notes and wording, refusal text | `frontend/__tests__/answerTextTables.test.mjs`, `agentPlanPanel.test.mjs`, `draftErrorText.test.mjs` | 4 + 7 + 3 |
| Privacy suite (tool registry, field levels, classification) | `backend/tests/privacy/` | full |

The full backend suite and the frontend suite are run before release; the results are recorded in the sign-off sheet.
