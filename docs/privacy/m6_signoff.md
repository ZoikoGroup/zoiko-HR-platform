# M6 workflow agent: sign-off sheet

M6 lets HR admins and organization admins ask the Copilot to prepare a new hire's onboarding ("Prepare the onboarding
for Jane"). The Copilot shows a plan of what is still needed. Nothing runs until the HR person confirms it, and steps
that e-mail or notify someone need their own "Yes, send it". Each confirmed step then runs through the product's own
onboarding and document services. The Copilot never issues, sends or signs a document.

Plan and decisions: [m6_workflow_agent_plan.md](m6_workflow_agent_plan.md). Code-to-requirement mapping and test list:
[m6_workflow_agent_mapping.md](m6_workflow_agent_mapping.md).

M6 is in production code but switched off. It runs only on a server with `HR_COPILOT_AGENT_RELEASED=true`, and only for
organizations that turn on "Allow the Copilot to run confirmed workflow steps". Release needs all three sign-offs below
(decision 4 of the plan: the same three as D9).

---

## 1. HR / Legal

**You are approving** what the Copilot may do in onboarding, and what it says to people.

| Check | Where to look | OK? |
|---|---|---|
| The four steps are acceptable for the Copilot to run after confirmation: assign the default checklists, request the required documents, prepare the welcome letter, send the pre-onboarding portal invite | mapping doc, "Steps in this release" | |
| Assigning checklists notifies the task owners, so it counts as a step that notifies people and needs its own "Yes, send it" | `agent_onboarding.py` (`OUTWARD`) | |
| The welcome letter is prepared in Generated documents and never issued by the Copilot; HR issues it there | `_run_letter()`; test `test_confirmed_steps_run_through_the_onboarding_services_and_the_letter_is_never_issued` | |
| The new hire is not e-mailed when documents are requested; only the portal invite e-mails them | `request_documents(notify=False)` | |
| The wording in the plan, refusals and "What is left for …" is acceptable | `agent_intents.py`, `agent_onboarding.py`, `copilotAgentService.js`, `person_status.py` | |
| Onboarding only. Offboarding and reports come in M7 with their own sign-off. | plan, decision 3 | |

---

## 2. Privacy / Security

**You are approving** who can use it, what it touches, and what is recorded.

| Check | Evidence | OK? |
|---|---|---|
| No model is called: the goal is recognised by fixed rules and the plan is built by code | `agent_intents.py`; `_NO_MODEL_INTENTS` | |
| HR admins and organization admins of the same organization only; a person without access learns nothing, not even whether a name exists | `agent/policy.py`; test `test_only_hr_of_the_organization_and_only_its_own_new_hires` | |
| Plans are the requester's own; anyone else gets a non-enumerating 404 | `service.get()`; engine tests | |
| Results hold references only; the portal link is never stored or shown | `service._references()`; test asserts no url/token in the result | |
| The audit trail holds metadata only (events and step states), never record content | `service._audit()` | |
| Tenant isolation: the two new tables carry the tenant row-level security policy | migration `b4d6f8a0c2e5` | |
| Five independent switches: server release flag, organization opt-in, organization or platform "Disable actions" (checked before every step), plan entitlement, role | mapping doc, "How it is switched on"; test kill switch mid-run | |
| Data classification updated for `chat_agent_plans` and `chat_agent_steps` | `docs/privacy/data_classification.md` | |

---

## 3. QA

**You are approving** that it behaves as specified and is safe to pilot.

| Check | Evidence | OK? |
|---|---|---|
| Automated tests pass: engine, onboarding goal against the real services, chat routing, plan panel, privacy suite | CI on the ravi-changes PR; test files listed in the mapping doc | |
| Live check on the pilot server: HR asks "Prepare the onboarding for <new hire>", confirms, and each step's result appears in Onboarding → Checklists / Documents / Pre-onboarding and Generated documents (letter unissued) | manual | |
| Live check: an employee and a manager asking are refused; a name from another organization is not found | manual | |
| Live check: "Disable actions" stops a plan before its next step, and the plan says why | manual | |
| Live check: asking again after everything is done says there is nothing to do; nothing runs twice | manual | |
| The live server timeouts seen on 2026-12-10 are fixed (chat requests answer within the app's 20-second limit) | server logs, a repeat of the live test | |

**Not done yet (accept or block):** load and soak testing.

---

## Decision

| Area | Name | Role | Decision (approve / approve with conditions / reject) | Conditions | Date |
|---|---|---|---|---|---|
| HR / Legal | | | | | |
| Privacy / Security | | | | | |
| QA | | | | | |

Once all three approve, set `HR_COPILOT_AGENT_RELEASED=true` on the pilot server. Then the pilot organization turns on
"Allow the Copilot to run confirmed workflow steps" under Copilot → Operational controls.
