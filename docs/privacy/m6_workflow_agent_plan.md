# M6 Workflow Agent: plan (for approval before coding)

Status: **approved 2026-12-07** (all four recommendations below accepted). M6.0–M6.5 done; waiting for the three sign-offs ([m6_signoff.md](m6_signoff.md)).

Source requirements: "ZOIKOHR AI Development Requirements" §4 and "ZOIKOHR AI Copilot" §5 (docs/ai-copilot/, not in git).
Guiding rule from both: *let AI do the work, let the system enforce the rules, let people remain in control.*

## 1. What M6 delivers

An HR admin types, for example, **"Prepare the onboarding for Jane"**. The Copilot:

1. finds Jane's onboarding record in the HR admin's own organization (asks again if the name is unknown or ambiguous);
2. checks what is already done and what is missing (record fields, checklist, documents, invite);
3. shows a **plan**: only the steps still needed, each with what it will do and what it will touch;
4. waits. Nothing runs until the HR admin confirms the plan;
5. runs each confirmed step through the **existing** Zoiko HR service, with that HR admin's permissions;
6. shows each step's result (done / skipped / failed with the reason), and records each in the audit trail;
7. later, "What is left for Jane?" lists what is outstanding (this already exists: `person_status`).

The model does **not** choose or run actions. The goal is recognised by fixed rules (as leave booking and drafting
are today), the plan is built by code from the record, and every step is checked again just before it runs.

## 2. Steps in the first release (onboarding)

| Step | Existing function it calls | Kind | Confirmation |
|---|---|---|---|
| Check missing information | `onboarding_flow.completion_blockers`, `progress` | read | none (shown in the plan) |
| Assign the organization's onboarding checklist(s) | `hr.service.assign_checklist_template` | internal write | plan confirmation |
| Request the required documents from the new hire | `onboarding_flow.request_documents(notify=False)` | internal write | plan confirmation |
| Prepare the welcome letter (unissued) | `doc_templates.service.generate` (HR-ONB-007) | internal write | plan confirmation |
| Send the pre-onboarding portal invite | `onboarding_flow.issue_portal_link(send=True)` | **e-mails the new hire** | its own explicit confirmation |
| Notify task owners (manager, IT, HR) | `onboarding_flow.notify_task_assignees` | **notifies people** | its own explicit confirmation |

Never in M6: issuing, sending or signing a document; creating or changing employee records; approving or rejecting
anything; hiring, termination, discipline or pay. Those remain human actions in their own screens.

Leave (spec §7 example) already works as a confirmed Copilot action (`book_leave`). M6 fixes one gap found while
planning: the Copilot's leave validation does **not** check for overlapping requests, while Leaves → Apply Leave does
(`hr.service.check_leave_application`). M6.0 makes the Copilot use the same checks.

## 3. How it is built

- **Reuse the existing action engine** (`assistant/action_service.py`: draft, validate, confirm with fingerprint,
  execute with idempotency key, evidence, reconciliation). Its docstring already says "the M6 workflow agent adds its
  actions the same way".
- **New: a plan** (`chat_agent_plans` + `chat_agent_steps`): the goal, subject, ordered steps, one fingerprint over all
  of them, a 24-hour expiry. Each step stores its status, result reference and evidence. Migration is idempotent and
  checked against main's alembic heads.
- **Each step is its own transaction.** The existing onboarding functions commit by themselves, and `start_onboarding`
  swallows errors and rolls back. The agent therefore calls the individual functions, never `start_onboarding`, and
  records a partial result honestly ("3 of 5 done; the invite failed because …"). A failed step can be retried; a
  completed step is never run twice (idempotency key = plan + step).
- **Stale check:** if the new hire's record changed after the plan was shown, confirmation fails and a fresh plan is
  built.
- **Permissions are checked in the step, not only in the route.** The onboarding services check roles in their routes
  only, so each agent step checks again that the user is an HR admin or org admin of the same organization.
- **Product code stays in the adapter** (`adapters/zoiko_hr/agent_actions.py`); the engine stays product-neutral, as
  the architecture rule requires. Each step is registered in the tool registry (the privacy suite requires it).
- **Frontend:** a new plan panel in the chat (the current `WorkflowPanel` only knows leave fields): steps with
  checkboxes, the two outward steps marked "sends to …", Confirm, then live step results and a link to the new hire.

## 4. Switches and controls (same pattern as D9)

1. Server release flag `HR_COPILOT_AGENT_RELEASED` (off by default).
2. Organization opt-in "Allow the Copilot to run onboarding steps" (Copilot → Operational controls).
3. The existing action kill switch (platform and organization) stops new plans and unstarted steps at once.
4. Role: HR admin or organization admin. Plan entitlement: the onboarding feature the steps belong to.
5. Audit: plan created / confirmed / each step done or failed / cancelled. Metadata only, no document text.
6. Limits: one running plan per user, plans expire after 24 hours unconfirmed.

## 5. Delivery

| Part | Content | Estimate |
|---|---|---|
| M6.0 | Leave booking uses the full Apply Leave checks (overlap) + test | 0.5 day |
| M6.1 | Plan engine: tables, migration, service, API, switches, audit, tests | 2–3 days |
| M6.2 | Onboarding steps in the adapter, "prepare onboarding for …" intent, tests | 2 days |
| M6.3 | Chat plan panel, step results, frontend tests | 2 days |
| M6.4 | "What is left for …" uses the plan's results; overdue items surfaced | 1 day |
| M6.5 | Mapping and sign-off documents (like D9) | 0.5 day |

About **8–9 working days**. Each part is committed separately on `ravi-changes`; push only when told.

## 6. Decisions (approved 2026-12-07)

1. **Confirmation:** one confirmation for the internal steps, plus a separate confirmation for each step that e-mails or
   notifies someone.
2. **Welcome letter step:** prepared unissued in Generated documents; never issued, sent or signed by the agent.
3. **Scope:** onboarding only in M6; offboarding and reports in M7.
4. **Release:** the same three sign-offs as D9 (HR/Legal, Privacy/Security, QA) before it is switched on.

## 7. Progress

- **M6.0 done.** The Copilot's leave booking now validates with `hr.service.check_leave_application`, the same function
  as Leaves → Apply Leave. This closes two gaps: overlapping requests, and the reason Apply Leave requires (10+
  characters for most leave types). The check runs again at execution; a clash created after confirmation ends the
  request as *failed* with the reason (nothing written, no reconciliation case) instead of booking a duplicate.
- **M6.1 done.** Plan engine in `assistant/agent/` (policy, registry, service, router `/assistant/agent`), tables
  `chat_agent_plans` and `chat_agent_steps` (migration `b4d6f8a0c2e5`, re-runnable, tenant isolation policy; checked on
  PostgreSQL: upgrade, repeat, downgrade, upgrade). Switches: `HR_COPILOT_AGENT_RELEASED`, organization opt-in
  `agent_enabled`, the existing action kill switch (checked again before every step), HR role, plan feature
  `hr.ai.workflow_assist`. Plans expire after `HR_COPILOT_AGENT_PLAN_EXPIRY_HOURS` (24) unconfirmed.
- **M6.2 done.** `adapters/zoiko_hr/agent_onboarding.py`: assign checklists (outward: assigning notifies the task
  owners, so there is no separate "notify task owners" step), request documents (the new hire is not e-mailed),
  prepare the welcome letter (HR-ONB-007, for the employee account created at offer acceptance, because the letter
  carries the employee number; never issued), send the portal invite (outward). A step that cannot run yet is shown as
  unavailable with the reason (missing setting, template not released, no employee account, bounced e-mail).
  "Prepare the onboarding for Jane" routes to the agent; "the onboarding documents / checklist" stays a D9 draft.
- **M6.3 done.** Chat plan panel (`AgentPlanPanel.jsx`): choose steps, "Yes, send it" for each outward step, confirm and
  run, results with links, retry of what did not complete, cancel.
- **M6.4 done.** "What is left for Jane?" (`person_status`) lists overdue items first (checklist and clearance items past
  their due date; documents still awaited from a new hire after the joining date) and counts them in the heading. For a
  new hire it also shows the welcome letter when it is prepared but not issued, and, for people who may use the agent,
  "The Copilot can prepare": what a plan would hold now (checked read only through the same step checks; no plan is
  stored, nothing is audited or sent), the reason for anything that cannot be done yet, and how the asker's own last
  plan for this person went (a step that did not complete, or a plan waiting for confirmation). Plans stay the
  requester's own: another HR person does not see them.
- **M6.5 done.** Mapping to the code and evidence: [m6_workflow_agent_mapping.md](m6_workflow_agent_mapping.md).
  Sign-off sheet for HR/Legal, Privacy/Security and QA: [m6_signoff.md](m6_signoff.md).
- **2026-12-10: PR #122 (4bce18c) reverted on ravi-changes.** It added a second, unplanned "prepare the onboarding" path
  on the leave request engine (through `start_onboarding`, which hides errors) and M7–M9 features without the agreed plan,
  sign-offs or release switches. Those features return through this plan.
