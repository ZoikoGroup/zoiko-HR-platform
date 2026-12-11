# D9 AI-assisted drafting: sign-off sheet

D9 lets HR admins and organization admins ask the Copilot for a first draft of a low-risk HR document, on the AI Drafts
page or from the Copilot chat. Someone else reviews and approves every draft. An approved draft is handed to the existing
document workflow, where people issue it. The Copilot never issues, sends or signs anything.

Controlling documents: Engineering Directive ZHR-AI-DEC-009-010 v1.0, Implementation spec ZHR-AI-IMP-002, Assurance
ZHR-AI-QA-003. Code-to-spec mapping and test list: [d9_drafting_mapping.md](d9_drafting_mapping.md).

D9 is in production code but switched off. It runs only on a server with `HR_COPILOT_DRAFTING_RELEASED=true`, and only for
organizations that turn on "Allow AI-assisted drafts". Release needs all three sign-offs below.

---

## 1. HR / Legal

**You are approving** which documents the Copilot may draft, the label every draft carries, and the onboarding starter
templates that drafts are handed to.

| Check | Where to look | OK? |
|---|---|---|
| The Category A list is acceptable for AI first drafts: experience / service letter, employment verification letter, joining / welcome letter, onboarding checklist, policy summary with citations, HR FAQ, general HR communication, neutral job description | `backend/app/modules/assistant/drafting/registry.py` | |
| Category B stays off (offer and appointment letters, probation, contract amendments, compensation changes, statutory notices) | same file, `CATEGORY_B` | |
| Category C is never drafted (warnings, dismissal / redundancy, PIPs, candidate ranking, grievance findings, medical judgments, settlements, immigration attestations, legal opinions) | same file, `CATEGORY_C` | |
| The deny words catch these requests however they are worded, for example "a letter to let her go" or "mention the salary" | `_B_RE`, `_C_RE` in the same file | |
| The label on every draft, top and bottom: "AI-ASSISTED DRAFT — NOT APPROVED FOR ISSUE" plus the review instruction | `drafting/policy.py` `LABEL`, `LABEL_DETAIL` | |
| One independent HR reviewer is enough. Neither the requester nor the last editor can approve. No separate Legal step. | spec D-10 | |
| An organization admin may release the unchanged starter welcome letter (HR-ONB-007) and onboarding checklist (HR-ONB-004) for a country by typing their name, like "Set up offer letters". Both are risk L1 with no jurisdiction clauses. | `backend/app/modules/doc_templates/seeds/content/HR-ONB/` | |
| Drafts are English only (Wave 0). Cross-border employees (employer and work country differ) are blocked, not drafted. | mapping doc | |

**Still to supply (not blocking a pilot):** wording for the experience letter and employment verification templates
(HR-POST-001/002). Until then those two drafts can be approved but not handed off.

---

## 2. Privacy / Security

**You are approving** what data reaches the model, where drafts are stored, and who can see them.

| Check | Evidence | OK? |
|---|---|---|
| The model never receives the employee's personal facts. It writes named text slots only; facts are inserted afterwards by a deterministic renderer. | `drafting/content.py` `build_messages()`; test `test_copilot_drafting_workflow.py` (minimal model input) | |
| Pay is never read. Money amounts in model output are rejected. | `adapters/zoiko_hr/draft_facts.py`; `content.check_text()` | |
| Requests, every revision and reviewer notes are encrypted at rest | `core.crypto.fernet_for(b"zoiko-hr-copilot-draft-v1")` | |
| The audit trail holds metadata only (type, state, hashes, reason codes), never document text | `service._audit()` | |
| Tenant isolation: draft tables carry the same PostgreSQL row-level security as other tenant tables. The chat looks names up only within the requester's organization. | migration `a3c5e7f9b1d4`; test `test_another_organizations_employee_is_never_found` | |
| A person without drafting access learns nothing from the chat, not even whether a name exists | `draft_intents.prepare()` runs the policy check first; test `test_an_employee_cannot_draft_from_chat_and_no_name_is_looked_up` | |
| Uploaded / retrieved text is data, never instructions (prompt-injection cases) | workflow tests, prompt injection | |
| The preview is served sandboxed (CSP, no-store) | `GET /assistant/drafts/{id}/preview` | |
| Drafts expire after 30 days. An hourly job expires them even when nobody opens them. | `drafting/jobs.py`; `test_copilot_drafting_jobs.py` | |
| Four independent switches: server release flag, organization opt-in, organization or platform kill switch, plan entitlement | mapping doc, "How it is switched on" | |

---

## 3. QA

**You are approving** that the feature behaves as specified and is safe to pilot.

| Check | Evidence | OK? |
|---|---|---|
| Automated tests pass on main: drafting, workflow, chat drafting, expiry job, onboarding setup, handoff into the document engine, privacy suite | CI on PR #120 and later; test files listed in the mapping doc | |
| Live check on the pilot server: HR prepares a welcome letter from chat and from AI Drafts, a second HR person approves it, it is handed off, it appears unissued in Generated documents | manual | |
| Live check: an offer letter request, an approval request and an employee's request are all refused | manual | |
| Live check: switching "Disable AI-assisted drafts" on stops new drafts at once, and AI Drafts says why | manual | |
| Pilot limits: 1 draft generating per user, 5 per organization (429 with Retry-After above that) | `HR_COPILOT_DRAFT_CONCURRENT_PER_USER/_ORG` | |

**Not done yet (accept or block):** load and soak testing, and a cost ceiling per organization (IMP-12).

---

## Decision

| Area | Name | Role | Decision (approve / approve with conditions / reject) | Conditions | Date |
|---|---|---|---|---|---|
| HR / Legal | | | | | |
| Privacy / Security | | | | | |
| QA | | | | | |

Once all three approve, set `HR_COPILOT_DRAFTING_RELEASED=true` on the pilot server. Then the pilot organization turns on
"Allow AI-assisted drafts" under Copilot → Operational controls.
