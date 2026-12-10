# M6 workflow agent: mapping to the code and evidence

Plan and decisions: [m6_workflow_agent_plan.md](m6_workflow_agent_plan.md) (approved 2026-12-07). Source requirements:
"ZOIKOHR AI Development Requirements" §4 and "ZOIKOHR AI Copilot" §5. Sign-off sheet: [m6_signoff.md](m6_signoff.md).
Guiding rule: *let AI do the work, let the system enforce the rules, let people remain in control.*

M6 covers onboarding only ("Prepare the onboarding for Jane"). Offboarding and reports are M7.

## How it is switched on

The agent is off unless all of the following hold:
1. `HR_COPILOT_AGENT_RELEASED=true` in the environment (default false).
2. The organization has turned on "Allow the Copilot to run confirmed workflow steps" in Copilot → Operational controls
   (`AGENT_ENABLED`; no row means off).
3. "Disable actions (bookings and workflow steps)" (`ACTION_KILL_SWITCH`) is not on, for the organization or
   platform-wide. It overrides 1 and 2 and is checked again before every step, so it also stops a plan mid-run.
4. The plan includes `hr.ai.workflow_assist` (`plan_gate.AGENT`).
5. The user is an HR admin or organization admin of that organization, and their own processing is not restricted by a
   privacy request.

Order of the refusal reasons: `agent/policy.py` `denial()` (kill switch → not released → not enabled → role).

## What the HR person sees

1. Chat: "Prepare the onboarding for Jane". The policy check runs first, so a person without access learns nothing, not
   even whether the name exists. The name is looked up among the organization's new hires with onboarding in progress.
2. The answer lists the plan and says "Nothing has been done yet". The plan panel (`AgentPlanPanel.jsx`) shows each step:
   what it will do, or why it is not needed, or why it cannot be done yet.
3. The person chooses the steps. Steps that e-mail or notify someone need their own "Yes, send it".
4. "Confirm and run": each step runs through the product's own service, one by one, and shows its result.
5. Steps that did not complete can be retried; a done step never runs twice. The plan can be cancelled.
6. Later, "What is left for Jane?" shows overdue items first, the welcome letter if prepared but not issued, and what the
   Copilot can still prepare (checked read only), with how the asker's last plan went.

## Decisions as built

| Requirement / decision | Code | Status |
|---|---|---|
| The model does not choose or run actions. The goal is recognised by fixed rules; the plan is built by code from the record | `assistant/agent_intents.py` (`is_agent_request`), `agent/registry.py`, `adapters/zoiko_hr/agent_onboarding.py` | Built |
| Only the steps still needed are proposed; a step that cannot run yet says why (no default checklist, template not released, no employee account, bounced e-mail) | `StepCheck(needed, detail, unavailable)` per step | Built |
| Nothing runs before confirmation. Confirmation is bound to the plan fingerprint and to a snapshot of the record; a changed record makes the plan stale | `agent/service.py` `confirm()` (`STALE_PLAN`, `RECORD_CHANGED`) | Built |
| Decision 1: one confirmation for internal steps, plus a separate confirmation for each step that e-mails or notifies someone | `confirm(outward_confirmed=...)` → `OUTWARD_NOT_CONFIRMED`; panel "Yes, send it" | Built |
| Each step is checked again just before it runs: switches, still needed, prerequisites, still possible | `service.run()` | Built |
| Steps run through the product's own services, as the HR person, each once (idempotency key `agent-plan-{id}-{step}`) | `agent_onboarding.py` `_run_*` | Built. `start_onboarding` is not used: it hides errors. |
| A refusal by the product ends that step only, with the product's reason; any other error ends the step with a generic message (no internal detail) | `ActionRefused` → `refused`; other exceptions → `failed` | Built |
| Results hold references only (ids, numbers), never content; the portal invite result never holds the link | `service._references()`; `_run_invite()` returns `{"invited": true}` | Built |
| Decision 2: the welcome letter is prepared in Generated documents and never issued, sent or signed by the agent | `_run_letter()` → `doc_templates.service.generate` (stops before ISSUED) | Built. Prepared for the employee account (the letter carries the employee number); unavailable before the account exists. |
| Plans expire after 24 hours unconfirmed; an older open plan for the same person is replaced | `HR_COPILOT_AGENT_PLAN_EXPIRY_HOURS`; `create()` | Built |
| Plans are the requester's own: anyone else gets a non-enumerating 404 | `service.get()` | Built |
| Audit: metadata only (plan created / confirmed / stale / expired / cancelled, each step's state, plan finished) | `service._audit()` → `chat_audit_events` | Built |
| Tenant isolation | `chat_agent_plans`, `chat_agent_steps` carry the tenant RLS policy (migration `b4d6f8a0c2e5`, re-runnable; checked on PostgreSQL: upgrade, repeat, downgrade, upgrade) | Built |
| API: strict schemas (unknown fields → 422), problem details, no-store, Idempotency-Key on create | `agent/router.py` (`/assistant/agent`: capabilities, plans, confirm, run, cancel) | Built |
| Chat turns that build a plan use no model tokens | `conversation_service._NO_MODEL_INTENTS` | Built |
| M6.0: the Copilot's leave booking runs the same checks as Leaves → Apply Leave, again at execution | `adapters/zoiko_hr/actions.py` `_application_problem()` | Built |

## Steps in this release (goal `prepare_onboarding`)

| Step | Kind | Product service | Not needed when | Cannot run yet when |
|---|---|---|---|---|
| Assign onboarding checklists | outward (task owners are notified) | `hr.service.assign_checklist_template` | the default templates are already assigned | no default checklist is set |
| Request documents from the new hire | internal (the new hire is not e-mailed) | `onboarding_flow.request_documents(notify=False)` | the required documents are already requested | no required documents are set |
| Prepare the welcome letter | internal | `doc_templates.service.generate` (HR-ONB-007) | a live welcome letter exists | no employee account; the template is not released for the country; a fact is missing |
| Send the pre-onboarding portal invite | outward (e-mails the new hire) | `onboarding_flow.issue_portal_link(send=True)` | a valid invite was already sent | no e-mail address, or it bounced |

## Not built / open

- **Offboarding and reports (M7):** not in this release.
- **A per-step "undo":** steps are not reversed automatically; the product screens are used to change them.
- **Load and soak testing; cost:** no model is called, but plans run synchronous product services. QA/SRE to confirm.
- **The live server timeouts seen on 2026-12-10** (chat requests over 20 s) must be fixed before a pilot.

## Tests

- `backend/tests/test_copilot_agent_engine.py`: switches and their order, role, organization, fingerprint, outward
  confirmation, prerequisites, stale record, idempotency, expiry, requester only, run, refusal, error, retry, skip,
  kill switch mid-run, cancel, API.
- `backend/tests/doc_templates/test_dt_agent_onboarding.py`: routing (onboarding vs onboarding documents), the plan and
  the reasons a step cannot run, the full run against the real onboarding and document services (letter not issued,
  e-mails captured, nothing runs twice), HR only and own organization only, completed onboarding refused, a chat turn's
  plan reaching the panel, and "What is left for …" (what the Copilot can prepare, open plan, last attempt, agent off,
  overdue first).
- `backend/tests/test_copilot_leave_action.py`: M6.0 checks; a request of a removed action type is refused plainly.
- `backend/tests/privacy/test_mira.py`: every routed intent has a tool or is delegated.
- `frontend/__tests__/agentPlanPanel.test.mjs`: nothing has run; done and impossible steps cannot be chosen; "Yes, send
  it"; unticking; partial run and retry; a changed record.
