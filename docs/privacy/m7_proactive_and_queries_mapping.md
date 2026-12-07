# Proactive alerts and data queries (brief s.3D and s.5; AI-002)

Requirement: product brief "AI Product Copilot, Voice Intelligence & Autonomous HR Workflow Development Requirements",
s.3D (intelligent recommendations: incomplete employee records, missing acknowledgements, incomplete performance reviews,
upcoming probation reviews, overdue tasks) and the s.5 voice example ("Show me all employees whose probation reviews are due
this week"). A build baseline, not a release authorization.

## What it does
**Noticed without being asked.** `What needs to be done next?` now also covers three areas, and an attention card on the chat
shows them when it opens (`GET /assistant/attention`, the same records, counts and one line each):

| Area | Who sees it | What is read |
|---|---|---|
| Employee records incomplete | HR / organization admins | active employees with no department, reporting manager (not required of the org admin), work country or emergency contact: names and which detail, no values |
| Acknowledgements overdue | HR / organization admins | policy documents issued with a due date that has passed and not acknowledged, by person |
| Performance assessments overdue | HR / admins: everyone's; a manager: only what they owe | self or manager assessments past the active cycle's due date: person and cycle, never a score, rating or comment |

Probation (next 14 days or overdue), approvals, onboarding, offboarding, assigned tasks and setup were already there.

**Data queries.** A whole request for a list is answered from live records, without the model (`copilot_core/list_queries.py`
reads the words and the dates; `adapters/zoiko_hr/list_data.py` reads the rows):

- probation reviews due / overdue: "this week", "next week", "this month", "in the next N days", "overdue"
- who is on approved leave (today, tomorrow, a week, a month): names and dates only, never the type or reason
- who joined / who is joining in a window
- employees with incomplete records; overdue acknowledgements; overdue performance assessments

How-to and policy questions keep their own routes ("how do I schedule a probation review", "what is the probation policy").

## Limits by design
- Each list authorizes the asker with the privacy policy inside the adapter: HR / org admins see their organization; a manager
  sees only their own direct reports (each record checked); an employee is **refused in words**, never given an empty list that
  would read as "nobody".
- Every query is limited to the asker's organization.
- Names and dates only. No leave type or reason, pay, health, score, rating or comment is read into an answer.
- Nothing is decided: the answer points to work; a person acts on the screen.
- A failing attention check returns an empty list; the chat never shows an error for it.

## Code
| Part | Where |
|---|---|
| Question and date-window reading, rendering | `backend/app/modules/assistant/copilot_core/list_queries.py` |
| Rows, per-kind authorization | `backend/app/modules/assistant/adapters/zoiko_hr/list_data.py` |
| Proactive areas | `backend/app/modules/assistant/adapters/zoiko_hr/insights.py`, wired in `work_items.collect` |
| Routing / tool registry | `orchestration_service.classify_intent` (`list_query`), `tool_registry.DELEGATED_INTENTS` |
| Attention endpoint and card | `conversation_router.get_attention`, `frontend/.../assistant/AttentionCard.jsx` |
| Tests | `backend/tests/test_copilot_proactive.py` (26), `frontend/__tests__/assistantAttention.test.mjs`, 8 new eval cases |

## Not built / open
- Push-style alerts (e-mail or notification when something becomes overdue) and a schedule for them; today the Copilot
  notices when the person opens the chat or asks.
- Other proactive areas from the brief: missing onboarding documents per person beyond the existing onboarding section,
  overdue HR tasks beyond tasks assigned to the asker.
- Free-form analytics ("average tenure by department") and any list over pay.
- Not yet exercised against the Zoiko Industries test tenant; the Voice path (s.5 example spoken) reads the same chat route.
