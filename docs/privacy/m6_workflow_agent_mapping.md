# Workflow Agent: "Prepare the onboarding for <name>" (AI-004, AI-010, AI-011)

Requirement: product brief "AI Product Copilot, Voice Intelligence & Autonomous HR Workflow Development Requirements" (s.5, s.6),
tests AI-004, AI-010, AI-011, AI-014. A build baseline, not a release authorization.

## What it does
An HR admin or organization admin asks in chat ("Prepare the complete onboarding process for Jane HR"). The agent:

1. finds the new hire among people with onboarding in progress, **in the asker's organization only**; no match or several
   matches asks again, it never guesses;
2. shows the plan: the checklist it will assign, the documents it will ask the new hire for, the pre-onboarding link it will
   send, and the offer-package documents the organization set to be prepared automatically. Missing details (department,
   manager, work country, phone) are flagged; a missing joining date blocks;
3. does nothing until the person approves that exact plan (the engine's stale-proof confirmation token; any change
   invalidates it);
4. runs the same service calls the New Hires screen makes (`hr.onboarding_flow.start_onboarding`, `request_documents`,
   `issue_portal_link`, `notify_task_assignees`), once (idempotency key), and lists what was done.

## Limits by design
- It never issues, signs or approves a document, never creates the employee account, never completes onboarding.
- Employees and managers are refused before anything is drafted (privacy policy: `update` on `onboarding_new_hires` is HR/org admin only).
- Asking again when everything is in place says so and does nothing; if only some steps are missing, only those run.
- The plan's details cannot be edited (cancel and ask again).

## Code
| Part | Where |
|---|---|
| Action (find, validate, plan, run) | `backend/app/modules/assistant/adapters/zoiko_hr/onboarding_action.py` |
| Engine: generic `start_workflow`, authorization hook, result lines | `backend/app/modules/assistant/action_service.py`, `adapters/zoiko_hr/actions.py` (`ActionSpec`) |
| Routing | `orchestration_service.classify_intent` (`prepare_onboarding`, after the draft check); `tool_registry.DELEGATED_INTENTS` |
| Card | `frontend/src/modules/shared-layers/assistant/WorkflowPanel.jsx` |
| Evidence and audit | `chat_action_evidence` (draft, validated, confirmed, executed), `chat_audit_events` |
| Tests | `backend/tests/test_copilot_onboarding_action.py`, `frontend/__tests__/assistantWorkflowPlan.test.mjs` |

## Not built / open
- A second-person approval step for sensitive actions (today the asker approves their own plan; fine for onboarding preparation,
  not for pay, contract or termination actions, which the agent must never run).
- Other actions from the brief: create/update employee records, offboarding preparation, reminders, report preparation.
- Monitoring a hire's progress and escalating delays (needs the proactive layer).
- Not yet exercised against the Zoiko Industries test tenant.
