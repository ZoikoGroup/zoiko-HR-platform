# Workflow Agent, remaining gaps: record changes with a second approver, task reminders, morning summary (AI-004, AI-007, AI-011)

Requirement: product brief — "let AI do the work, let the system enforce the rules, and let people remain in control": record
updates with second-person approval for sensitive changes, reminders for overdue tasks, and proactive alerts pushed to the people
who need them. A build baseline, not a release authorization. No database schema change; the shared database is untouched.

## 1. Second-person approval (engine, `assistant/action_service.py`)
An action may declare `second_approval` (adapters/zoiko_hr/actions.py `ActionSpec`). When it does, after the asker confirms, the
request cannot run until a **different** person who has the action's own authority approves the **exact same plan**.

- Recorded as `chat_action_evidence` rows (`second_approved` / `second_declined`) carrying the plan fingerprint, so a plan changed
  after approval is no longer approved. A decline cancels the request.
- The asker can never approve their own request; an employee or manager cannot approve; another organization's admin cannot see
  or approve it (organization-scoped lookups).
- `execute` raises `409 SECOND_APPROVAL_REQUIRED` without it. The API: `GET /assistant/workflows/approvals/pending` (what I may
  approve) and `POST /assistant/workflows/{id}/second-approval {approve, note}`. Each decision is audited.
- The second approver is told in "What needs to be done next?" (section "Changes waiting for your approval"), in the chat's
  approval card (`SecondApprovalCard.jsx`) and in the morning summary. The asker's card says it is waiting and offers "Check again".

## 2. Change an employee record (`adapters/zoiko_hr/employee_action.py`, intent `update_employee_record`)
"Change Jane Doe's job title to Senior Engineer", "Move Jane Doe to the Engineering department", "Set Jane Doe's reporting
manager to Max Boss", "Update the phone number of Jane Doe to …". One field of one employee per request, through the Employee
screen's own `update_employee` (department must belong to the organization; the change is recorded with who made it).

| Field | Second approver |
|---|---|
| job title, phone number | no |
| department, reporting manager | **yes** |

- HR admins and organization admins only (privacy policy `update` on `employees`); employees and managers are refused in words.
- Nothing is guessed: an unknown or ambiguous employee, department or manager asks again; a multi-word name never falls back to its
  last word; every lookup is limited to the asker's organization.
- A manager cannot be set to report to themselves or to someone in their own reporting chain; "no change" is refused.
- Pay (salary, CTC, bank) is deliberately **not** handled here and is not routed: it stays on the Employee screen.
- The request's evidence leaves out the new value; a phone number is never repeated in the result.
- "Change my phone number" is the person's own profile, not this action.

## 3. Task reminders (`adapters/zoiko_hr/reminders_action.py`, intent `send_task_reminders`)
"Remind everyone about the overdue onboarding tasks" / "Send reminders for overdue exit tasks". The plan lists who would be reminded
about how many tasks (onboarding checklist tasks on active new hires; clearance tasks on approved or exited cases). After approval
each owner gets one in-app notification. Nothing else changes: no task is closed, moved or edited and no e-mail is sent. An exit task
reminded in the last day is skipped. HR admins and organization admins only; exit tasks only if the asker may list offboarding cases.

## 4. Morning summary (`assistant/adapters/zoiko_hr/digest.py`, scheduled 08:30)
Each HR admin, organization admin and manager with something waiting gets one in-app notification of **counts only** ("5 things need
you across 3 areas, 1 area overdue"): no names, dates or amounts. It reads the same per-person-authorised records as the chat, so
nobody hears about what they could not open. Not sent: nothing to do; assistant plan gate off; assistant processing restricted for the
person; the person set `notification_preferences.assistant_digest = false`; already sent today (audit row `daily_digest_sent`).

## Still outside code
HR/Legal sign-off on document wording, the production switch of row-level security (M5, ready), and manual testing on the Zoiko
Industries tenant. Starting or approving exits from chat is deliberately **not** provided.

Tests: `backend/tests/test_copilot_agent_extras.py`, `frontend/__tests__/assistantSecondApproval.test.mjs`, `assistantWorkflowPlan.test.mjs`.
