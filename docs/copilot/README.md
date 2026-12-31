# Zoiko HR Copilot

The Copilot is the AI assistant built into Zoiko HR. People ask it questions in plain language, by typing or speaking. It answers from:

- the organization's own records,
- the policies the organization has published, and
- a map of the app's screens.

HR can also use it to prepare draft letters, to plan onboarding and offboarding steps, and to send reminders. A person always reviews and confirms these before anything happens. The only things that run by themselves are the daily reminders an admin has scheduled (see 1.4 and 2.2a).

This guide has two parts:

- **Part 1: Using the Copilot.** For employees, managers and HR.
- **Part 2: Operating the Copilot.** For HR admins, organization admins and the people who run the platform.

---

## Part 1: Using the Copilot

### 1.1 Opening it

- Click the **Zoiko HR Assistant** button at the bottom right of any page.
- Type in the box ("Ask about HR...") and press **Enter**.
- Click the **microphone** to speak instead, if your organization has turned speech input on (see 2.2). Your words appear in the box so you can check them before sending.
- Click the **paperclip** to attach a file to your question.
- Click **minimise** to tuck the assistant to the edge of the screen. Your conversation stays where it was.

The **⋯ menu** in the assistant has:

| Option | What it does |
|---|---|
| History | Shows your past conversations. You can reopen, rename or delete them. |
| New conversation | Starts a fresh chat. |
| Support request | Sends your issue to a person in HR (see 1.6). |
| My tickets | Shows the support requests you have sent and their status. |
| Turn off voice | Stops the microphone and read-aloud for you. |
| Export my data | Downloads your Copilot conversations. |
| Delete my data | Deletes your Copilot conversations. |

### 1.2 What everyone can ask

| Topic | Example questions |
|---|---|
| Your leave | "How much leave do I have left?" · "How many sick days do I have?" · "What's the status of my leave request?" |
| Booking leave | "Book casual leave from 5 to 7 January". The Copilot shows the request first, and nothing is booked until you confirm. |
| Your attendance | "Did I check in today?" · "Did I punch in today?" |
| Your profile | "What is my job title?" · "Who is my manager?" · "When did I join?" · "When is my birthday?" |
| Holidays | "What are the upcoming holidays?" |
| Company policies | "What is the work-from-home policy?" · "How do I claim travel expenses?" |
| Finding a screen | "Where do I upload my documents?" · "How do I apply for leave?" |
| Your to-do list | "What do I need to do next?" · "What's pending for me?" |
| Documents | "Which documents do I need to sign?" |
| The company | "How many employees do we have?" · "Who is in the Sales department?" |

**About policy answers**

- Policy answers come only from documents your organization has **published**. Each answer shows the source it used.
- If there is no published policy on a topic, the Copilot gives general HR guidance and labels it clearly as general guidance, not company policy.
- If it cannot answer reliably, it says so. You can then send a support request to HR.

**Buttons in answers**

Many answers include a button, such as **Open Leave**, **Open New Hires** or **Open AI Drafts**. It takes you straight to the screen with the full details.

### 1.3 Managers

Managers can ask everything in 1.2, plus:

- **"Who is on my team?"** · **"Who reports to me?"** lists your direct reports.
- **"What needs my attention?"** shows your team's pending leave requests, probation reviews and other open items.

**Asking about one team member**

- If you have direct reports, a **Scope: Me** selector appears at the top of the assistant.
- Pick a team member to ask about them, for example their leave balance.
- The selected person always stays visible.
- You can only pick your own direct reports.

Organization-wide reports (see 1.4) are for HR only, so the Copilot declines them for managers.

### 1.4 HR admins and organization admins

**Organization reports**

The Copilot shows the same figures as the report screens. Each answer has a button to the full screen.

| Ask | You get | Screen |
|---|---|---|
| "Headcount by department" | Active employees per department | Departments → Reports |
| "Who is joining this month / next month?" · "Who joined this month?" | New hires and their joining dates | Onboarding → New Hires |
| "Who is leaving this month?" · "Exits this quarter" | Leavers and their last working days | Offboarding → Cases |
| "Leave taken this month" | Days taken, by leave type | Leave → Reports |
| "Attendance this week" | Attendance totals for the week | Attendance → Analytics |

**Privacy rules for reports**

- Answers list at most 10 names. For more, open the screen.
- Groups of fewer than 5 people are not shown on their own. They are merged into "Other".
- Reports never include pay, exit reasons, exit-interview answers or the reason for a leave.
- The figures come straight from the database, not from the AI model.
- The joining report covers this month and next month only. For earlier joiners, use Onboarding → New Hires.

**Drafting letters (AI Drafts)**

You can ask in the chat, for example:

- "Prepare a welcome letter for Ada"
- "Draft an employment verification letter for Sam"

You can also use **Documents → AI Drafts** (`/zoiko-hr/documents/ai-drafts`).

The Copilot can draft these low-risk ("Category A") documents:

| Draft type | Notes |
|---|---|
| Experience / service letter | Verified facts only. No performance, pay or reason for leaving. |
| Employment verification letter | Employment facts only. Never pay. |
| Joining / welcome letter | Only for people who are joining: date of joining blank or within the last 30 days. |
| Onboarding checklist | Only for people who are joining. |
| Policy summary with citations | Every statement cites a published policy. |
| HR FAQ | Built from published policies. |
| General HR communication | Generic announcement. No personal data. |
| Neutral job description | Describes the role only. |

The Copilot **refuses** higher-risk documents. These must be written by a person:

- offer letters, contracts and contract amendments
- appointment and probation letters
- pay changes and statutory notices
- warnings, terminations and PIPs
- candidate rankings

**How a draft moves**

1. You ask for a draft. The Copilot fills it with **verified facts** from the employee record, and it writes the wording.
2. It appears in **AI Drafts** in **Draft** state. You can preview it, edit the wording, or regenerate it.
3. **Send for review.** Someone **other than the person who asked for it** must approve it. If your organization requires
   **Legal review** for that type, it needs two approvals from two different people, and one of them must be a named
   Legal reviewer (see 2.3a).
4. Once **approved for handoff**, it goes on to the normal Documents process to be issued. The Copilot never issues or sends a document itself.
5. You can **reject** or **cancel** a draft at any stage. A draft not finished within 30 days **expires**.

There is only **one open draft of each type per person**. If you ask again, the Copilot points you to the existing draft instead of making a second one. To start over, cancel the existing draft first.

**The AI Drafts page**

- The **left side** shows the list. It has search and tabs: *Open*, *Needs your review*, *Approved*, *Closed* and *All*.
- Each row shows the person, the state, the date and who asked for it.
- The **right side** shows the selected draft. The next step and the action buttons are at the top, and the letter preview is below them.

**Onboarding and offboarding plans**

You can ask:

- "Prepare the onboarding for Jane"
- "Coordinate the offboarding for Sam"

The Copilot builds a step-by-step **plan**, for example create the checklist, prepare letters and notify IT.

- **Nothing runs until you confirm each step.**
- Offboarding plans are only made for an **approved** exit. A pending exit is refused.
- An unconfirmed plan expires after 24 hours. Ask again to rebuild it from the current record.

**One person's progress**

Ask **"What's the status of Nora Newstarter?"** or **"What's left for Nora?"** to see that person's onboarding or exit,
item by item.

**Reminders, delays, approvals and record updates**

These plans work the same way. Nothing is sent or changed until you confirm the plan and tick "Yes, send it" for each step that notifies someone.

| Ask | What the plan does | Limits |
|---|---|---|
| "Send reminders for overdue tasks" | Reminds the owners of overdue onboarding tasks and clearance tasks, and the reviewers of overdue probation reviews. | At most once a day per item. Work with no owner is listed for you to assign. |
| "Escalate overdue work" | Tells the owner's manager about work that is 3 or more days overdue. | At most once a week per item. If the owner has no manager, the item is listed for you. |
| "Chase pending approvals" | Reminds approvers about leave requests waiting 2 or more days (or starting soon), and about documents waiting a day or more for review. | Never sent to the person who asked for the leave, or to you. Exits waiting for a decision are only listed. |
| "Update the employee record for Jane" | Fills **empty** fields (phone, address, emergency contact, department, manager) from what Jane gave during onboarding. It can also ask Jane to add contact details that are still missing. | It never overwrites a value. It never changes pay, job title, role or status. It never edits your own record. |

All reminders are in-app notifications.

**One-click buttons.** When you ask **"What needs to be done next?"** and there is overdue or pending work, the answer has
**Send reminders**, **Escalate delays** and **Chase approvals** buttons. A button asks that question for you and builds
the plan. Nothing is sent until you confirm it.

**Scheduled follow-ups (run by themselves).** An admin can have the Copilot send reminders, escalate delays or chase
approvals **every day at a set time**, without anyone asking (see 2.2a). Each scheduled run is the same plan as above,
with the same limits, and it is listed with your other plans.

### 1.4a Answers for each role

The Copilot knows who is asking and answers for that role. "Where do I find promotions?" gives:

| Role | Answer |
|---|---|
| Employee | My Performance: self-assessment and goals, and that there is no promotion request form yet |
| Manager | Recommend it in the person's appraisal (Performance → Reviews & Appraisals), with the outcome Promotion |
| HR admin | Review the recommendation, then change the job title and pay on the employee's record |
| Organization admin | Review the recommendation, then change the job title and pay in User Management |

- The same applies to transfers, pay changes, probation, improvement plans, appraisals, exits, hiring, interviews, training, warnings, payroll,
  shifts, employee records, demotions, logins and passwords, blocking access, giving someone the Manager role, overtime, billing, payslips,
  headcount reports, offers, resignations, equipment, company policies, holidays, leave approval, who is on leave,
  contract end dates, new offices and changing someone's manager.
- Everyday wording works too: "bump her up to senior" is a promotion, "block her login asap" is about stopping access.
- If a feature has no screen yet, the Copilot says so and shows what is available now.
- Managers are told when a page is view-only for them. HR admins and organization admins are never told to contact HR.

**For developers:** the steps are in `backend/app/modules/assistant/role_tasks.py`. When a screen, button or permission behind
one of them changes, `tests/test_copilot_role_tasks.py` fails until the text is updated.

### 1.5 Voice

- **Speech input:** your recording is turned into text by the speech service and then discarded. No audio is stored.
- **Read aloud:** answers are read out by your own device.
- Both are off until your organization turns them on (see 2.2). The first time you use the microphone, you are asked to agree.
- You can switch voice off at any time from the ⋯ menu.
- Voice works in one Zoiko HR tab at a time. If it is on in another tab, stop it there first.

### 1.6 Talking to a person

Use either of these:

- ⋯ → **Support request**
- Ask "I want to talk to HR"

Describe the issue and send it. HR sees it under **HR Admin → Assistant Handoffs**, and you can follow it under ⋯ → **My tickets**.

### 1.7 Feedback

Every answer has thumbs up and thumbs down. With thumbs down you can choose *Incorrect*, *Outdated*, *Not enough detail* or *Other*. HR reviews this feedback to improve the knowledge base.

### 1.8 What the Copilot will not do

- Show you anything you could not see on the screens yourself. It uses exactly the same permissions as the app.
- Show other people's pay, exit reasons, leave reasons or personal details.
- Make decisions about people: hiring, ranking, discipline or termination.
- Approve, reject, delete or change records, such as leave requests or attendance. Ask "Approve my leave" and it tells
  you where that is done and by whom.
- Issue, sign or send documents, or run workflow steps without a person confirming. Scheduled follow-ups (2.2a) are
  the one exception, and only after an admin turns them on.
- Make up company policy. General guidance is always labelled as such.

### 1.9 Tips

- **Ask one thing at a time:** "How much sick leave do I have?" works better than three questions in one message.
- **Use names:** "Prepare a welcome letter for Swamy Ayyappa".
- **Give dates and periods:** "this month", "next month", "this quarter".
- **If an answer looks wrong,** use thumbs down and say why, or open the screen the button links to.

---

## Part 2: Operating the Copilot

### 2.1 Where things are

| Screen | Path | Who |
|---|---|---|
| Assistant Knowledge Admin | `/hr-admin/assistant-knowledge` | HR admin / org admin |
| Assistant Handoffs | `/hr-admin/assistant-handoffs` | HR admin / org admin |
| AI Drafts | `/zoiko-hr/documents/ai-drafts` | HR admin / org admin |

### 2.2 Organization switches

These are in **Assistant Knowledge Admin → Operational controls**. Each organization sets its own.

| Switch | Effect | Default |
|---|---|---|
| Disable AI answers | Kill switch. The Copilot stops generating answers. | Off |
| Disable actions (bookings and workflow steps) | Kill switch. No leave booking and no plan steps. This also stops the workflow agent. | Off |
| Disable voice | Kill switch. Overrides both voice options below. | Off |
| Allow speech input | Turns on the microphone. Recordings go to the speech service and are not stored. | Off |
| Allow read aloud | Turns on read-aloud on the device. | Off |
| Allow AI-assisted drafts | Turns on Category A drafting, for HR only. | Off |
| Disable AI-assisted drafts | Kill switch. Overrides the option above. | Off |
| Allow the Copilot to run confirmed workflow steps | Turns on the workflow agent for HR only: onboarding and offboarding plans, reminders, escalations, approval chasing, record updates and scheduled follow-ups. | Off |

**In an incident**, turn on the matching **Disable** switch. It takes effect on the next question, with no deploy needed.

### 2.2a Scheduled follow-ups

Below the switches, the **Scheduled follow-ups** card lets an HR admin or organization admin make three tasks run by
themselves once a day:

| Task | What each run does |
|---|---|
| Send reminders for overdue work | Reminds the owners of overdue onboarding tasks, clearance tasks and probation reviews |
| Escalate work 3 or more days overdue | Tells the owner's manager |
| Remind approvers about pending approvals | Reminds approvers about waiting leave requests and documents |

For each task, choose:
- **on or off**;
- **the time** (00:00 to 23:00, in the organization's own time zone, shown on the card);
- **Monday to Friday** or **Every day**.

How it behaves:
- **Turning a task on is the confirmation for every run.** Each run builds, confirms and runs the same plan as asking
  in the chat, and it runs **as the admin who turned it on**.
- Before every run, the Copilot checks that this admin can still use the agent. A run is **skipped** if:
  - "Allow the Copilot to run confirmed workflow steps" is off;
  - "Disable actions" is on;
  - the admin is no longer an HR admin or organization admin; or
  - the admin has left, or their account is suspended or locked.

  The card then says why. To fix it, turn the task off and on again, so it runs as you.
- If you turn a task on after today's time, the **first run is the next day**, not straight away.
- Each task runs **at most once a day**, and the usual limits still apply: the same item is reminded at most once a day,
  and escalated at most once a week.
- The card shows **who it runs as**, **the last run date** and **what happened** (for example "Followed up 4 item(s)" or
  "Nothing needed doing").
- Every run is an ordinary plan, kept and audited like any other. Changes to a schedule are audited too.
- The server checks for due tasks every 15 minutes, so a 09:00 task runs between 09:00 and about 09:15.

### 2.3 Managing the knowledge base

The Copilot answers policy questions only from **published** knowledge sources. In **Assistant Knowledge Admin**:

1. **Add a source.** Give it a title, a category and the text, or upload a document.
   - The categories are *Policy, FAQs, SOPs, Compliance, Handbook, Guide* and *Forms*.
   - Optional fields: jurisdiction, worker type and audience.
2. Tick **public** only for content that may be shown on the public (signed-out) assistant.
3. **Publish** it. Draft sources are never used in answers.
4. When a policy changes, publish the new version. Answers then cite the new version.
5. Check thumbs-down feedback and handoffs regularly. They show which questions are missing a good source.

The **usage card** at the top of the page shows today's Copilot use and how much of the daily budget is left.

### 2.3a Legal review for AI drafts

An **organization admin** opens **AI Drafts → Review settings** to choose:
- **which draft types need Legal review**, and
- **who the Legal reviewers are.** They must be active HR admins or organization admins.

For those types, a draft is approved only after two approvals of the same version by two different people, and one of
them must be a Legal reviewer. If no Legal reviewer is named, drafts of those types cannot be approved. If you add Legal
review after a draft was approved, that draft cannot be handed off until a Legal reviewer approves it.

### 2.3b Copilot events feed

Every AI draft change, voice choice and switch turned off is recorded as an event with no text and no names. Your own
admins can read your organization's events in order at `GET /assistant/admin/controls/events?after=<cursor>`, for
example to feed another system. Each event has a unique `event_id` so duplicates can be ignored. Platform staff cannot
read them.

### 2.4 Environment settings (server)

These are set in the backend environment (`backend/.env` on the server). The names are in `backend/app/config.py`.

**Model and speech**

| Setting | Purpose | Default |
|---|---|---|
| `HR_LLM_PROVIDER` | Model provider | `groq` |
| `HR_GROQ_API_KEY` | Provider key. Keep it secret and never commit it. | none |
| `HR_GROQ_MODEL` | Main answer model | `openai/gpt-oss-120b` |
| `HR_GROQ_FAST_MODEL` / `HR_GROQ_FALLBACK_MODEL` | Small helper model, and the backup when the main model fails | `openai/gpt-oss-20b` |
| `HR_GROQ_REASONING_EFFORT` | Model thinking time. `low` gives a faster first word. | `low` |
| `HR_STT_MODEL` | Speech-to-text model | `whisper-large-v3` |
| `HR_STT_MAX_SECONDS` / `HR_STT_MAX_BYTES` | Recording limits | 120 s / 10 MB |
| `HR_EMBEDDING_MODEL` | Local search model for the knowledge base | `BAAI/bge-small-en-v1.5` |
| `HR_EMBEDDING_CACHE_DIR` | A lasting folder for the search model files. Set this so the files are not lost when temp folders are cleaned. | blank |

**Answer behaviour**

| Setting | Purpose | Default |
|---|---|---|
| `HR_ASSISTANT_CONTEXT_TURNS` | Earlier messages remembered in a conversation. `0` = none. | 4 |
| `HR_ASSISTANT_GENERAL_GUIDANCE` | Give labelled general guidance when no policy is published | true |
| `HR_ASSISTANT_USE_SPEC_DOCS` | Use the engineering wireframe documents as evidence. Keep this off. | false |

**Limits and cost**

| Setting | Purpose | Default |
|---|---|---|
| `HR_COPILOT_USER_RATE_LIMIT` | Questions per person | `20/minute;300/day` |
| `HR_COPILOT_ORG_RATE_LIMIT` | Questions per organization | `120/minute` |
| `HR_COPILOT_DAILY_TOKEN_BUDGET_PER_ORG` | Model tokens per organization per UTC day. This is about 500 answers. `0` = no cap. | 2,000,000 |

**Release flags**

When a flag is off, the feature is off for every organization, whatever its own switch says. When it is on, each organization still has to turn the feature on (see 2.2).

| Setting | Purpose | Default |
|---|---|---|
| `HR_COPILOT_DRAFTING_RELEASED` | Allows AI Drafts in this environment | false |
| `HR_COPILOT_DRAFT_CONCURRENT_PER_USER` / `_PER_ORG` | Drafts being generated at the same time | 1 / 5 |
| `HR_COPILOT_DRAFT_EXPIRY_DAYS` | Days before an unfinished draft expires | 30 |
| `HR_COPILOT_AGENT_RELEASED` | Allows the workflow agent (plans, reminders and scheduled follow-ups) in this environment | false |
| `HR_COPILOT_AGENT_PLAN_EXPIRY_HOURS` | Hours an unconfirmed plan stays open | 24 |

**Monitoring thresholds**

| Setting | Alert when (last 24 h) | Default |
|---|---|---|
| `HR_COPILOT_ALERT_MIN_ANSWERS` | Rate alerts only fire after this many answers | 20 |
| `HR_COPILOT_ALERT_ERROR_RATE_PCT` | Error rate is above this | 5% |
| `HR_COPILOT_ALERT_P95_FIRST_WORD_MS` | Slowest 5% take longer than this to show the first word | 2500 ms |
| `HR_COPILOT_ALERT_FALLBACK_RATE_PCT` | Backup model is used more often than this | 10% |
| `HR_COPILOT_ALERT_PROVIDER_ERRORS` | Provider errors are above this count | 5 |
| `HR_COPILOT_ALERT_DAILY_SPEND_USD` | Estimated spend is above this | $5 |
| `HR_COPILOT_PRICES_USD_PER_MTOK` | Model prices used for the spend estimate. Update them when the provider changes prices. | Groq list prices |

After changing a setting, restart the backend for it to take effect.

### 2.5 Monitoring and reports

| What | How |
|---|---|
| Daily health check | The GitHub Actions workflow `copilot-monitor.yml` runs daily at 03:30 UTC (09:00 IST). It fails, and GitHub notifies you, when any threshold in 2.4 is crossed. |
| Run the health check by hand | From `backend/`: `python scripts/copilot_monitor.py` (last 24 h) or `python scripts/copilot_monitor.py --hours 6 --json` |
| Weekly usage report | From `backend/`: `python scripts/copilot_weekly_report.py`, or add `--org <id>` or `--days 30 --json` |

**Accuracy evaluation**

| What | How |
|---|---|
| Quick routing check (no AI calls; also runs in CI) | From `backend/`: `python evals/run_eval.py` |
| Full check against a running server (185 questions, real AI calls) | `python evals/run_eval.py --live --base-url <server>`, with test accounts in `EVAL_ACCOUNTS` |
| Re-ask only some questions | add `--only <case ids>` |
| Accuracy report and reviewer sheet | `python evals/report.py evals/results/live-<time>.json`. It writes `docs/privacy/evidence/copilot_accuracy_<date>.md` and a scoring sheet for two human reviewers. |

Run the live check only against a test server with test data, never production. The latest report is
`docs/privacy/evidence/copilot_accuracy_2026-12-22.md`.

Both monitoring scripts are read-only and connect to the database in `HR_DATABASE_URL`. They read `copilot_events`, which hold **no message text and no names**. Make sure `HR_DATABASE_URL` points to the database you mean to read.

### 2.6 Troubleshooting

| Symptom | Likely cause | What to do |
|---|---|---|
| "The assistant is temporarily unavailable" | Provider error, missing or invalid `HR_GROQ_API_KEY`, or "Disable AI answers" is on | Check the switch, the key and the backend logs |
| "Try again tomorrow" | The organization's daily token budget is used up | Wait until 00:00 UTC, or raise `HR_COPILOT_DAILY_TOKEN_BUDGET_PER_ORG` |
| "Too many requests" | Rate limit reached | Wait a minute, or adjust the rate limits |
| Policy question gets only general guidance | No **published** source covers it | Publish a source (see 2.3) |
| "Reports like this are for HR admins…" | The person is not an HR admin or org admin, or the report screen is not in the organization's plan | Expected. Check the role and the plan. |
| Draft refused | Drafting not released or not turned on, the type is Category B or C, facts are missing (for example date of joining), or the person is not joining (welcome letter) | Read the refusal message. It names the reason. |
| "There is already a … draft for this person" | An open draft of that type already exists | Open it in AI Drafts, or cancel it first |
| Offboarding plan refused | The exit is not approved, the agent is not released or not turned on, or "Disable actions" is on | Approve the exit, or check the flags and switches |
| Scheduled follow-up says "Not run: …" | The agent switch is off, actions are disabled, or the admin it runs as can no longer use the agent | Fix the switch, or turn the task off and on again so it runs as you |
| Scheduled follow-up never runs | It is off, it is the weekend and "Monday to Friday" is chosen, or it was turned on after today's time | Check the card. The first run is the next scheduled time. |
| "I can't approve, reject, delete or change records" | Expected. The Copilot never changes records. | Use the screen it names, such as Leave → Leave Requests or ESS → Time Requests |
| Microphone missing | Speech input is off, or the voice kill switch is on | Check the switches in 2.2 |
| Daily monitor job failing | A threshold was crossed, or the job cannot reach the database or server | Open the workflow run log. The `::error::` lines name the alert. |

### 2.7 Safety design (summary)

- **Same permissions as the app:**
  - Every Copilot request is checked against the person's role, their organization and the organization's plan.
  - If a check fails, the request is refused.
- **Data stays in its organization:** one organization's data is never used for another.
- **Figures come from code, not the model:** counts, balances and dates are read from the database.
- **A person stays in the loop:**
  - Drafts need a second person's approval.
  - Bookings and workflow steps need confirmation.
  - Scheduled follow-ups run only after an admin turns them on, as that admin, and only while they may use the agent.
  - Nothing is issued automatically, and the Copilot never approves, rejects or deletes records.
- **Privacy:**
  - No audio is stored.
  - Monitoring events hold no message text.
  - People can export or delete their own Copilot data.
- **Kill switches:** one switch per area, per organization, effective immediately.

More detail is in `docs/privacy/`. See `llm_dataflow.md`, `roles_matrix.md`, `threat_model.md`, `d9_drafting_mapping.md` and `m7_offboarding_reports_mapping.md`.
