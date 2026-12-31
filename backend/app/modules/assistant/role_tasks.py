"""
modules/assistant/role_tasks.py
-----------------------------------
What each role can really DO about the common people tasks (promotions, transfers, pay, probation, hiring …).

The screen map says which pages a role can open. It does not say what the person may do there, that a task is split over
two pages, or that a feature has no screen yet, and answers built from it alone went wrong: an organization admin asking
"Where do I find promotions?" was told to talk to HR or their manager. This module holds the missing facts:

- TASKS: per task and role, the steps with the exact menu path and button names, and what is not available yet.
  Menu paths are written as {/route} and filled in from the screen map, so a path can't be invented or go stale.
- VIEW_ONLY: pages a manager can open but where only HR admins and organization admins can make changes.
- role_brief(): who is asking, for the answer prompts.
- fix_referral(): removes "ask your manager / HR" from an answer to the person who IS the manager / HR.

tests/test_copilot_role_tasks.py checks all of it against the product: every route is in that role's menu, every **button**
exists in the frontend, and every view-only page is backed by an endpoint that refuses managers.
"""

import re

from app.modules.assistant import platform_guide

_STAFF = ("hr_admin", "admin")

REV, PROB = "/zoiko-hr/performance/reviews", "/zoiko-hr/performance/probation"
GOALS = "/zoiko-hr/performance/goals"
HR_USERS, ORG_USERS = "/hr-admin/settings", "/organization-admin/users"
HR_DASH = "/hr-admin/dashboard"
PAY = "/zoiko-hr/compensation/approvals"
TEAM, LIFE = "/zoiko-hr/employee-management/employees", "/zoiko-hr/employee-management/lifecycle"
REQ, CAND = "/zoiko-hr/recruitment/job-requisitions", "/zoiko-hr/recruitment/candidates"
INT, OFFERS = "/zoiko-hr/recruitment/interviews", "/zoiko-hr/recruitment/offers"
EXIT_NEW, EXIT_CASES = "/zoiko-hr/offboarding/new", "/zoiko-hr/offboarding/cases"
MY_PERF, MY_EXIT = "/employee/performance", "/employee/ess/exit"

POLICIES, COMPANY_DOCS = "/employee/documents/policies", "/zoiko-hr/documents/company-documents"
ASSETS, ASSET_REQ, MY_ASSETS = "/organization-admin/assets", "/organization-admin/assets/requests", "/employee/profile/assets"
RESIGN, DEPT_REPORT = "/zoiko-hr/offboarding/resignations", "/zoiko-hr/departments/reports"
OT_QUEUE, MY_TIME = "/zoiko-hr/attendance/approvals", "/employee/ess/time-requests"

_EDIT_EMPLOYEE_HR = "Open {%s} and choose **View employees**, then press **Edit** on the person's row." % HR_DASH
_LIST_LIMIT = ("That list shows only people with the Employee role. For a manager or HR admin, an organization admin makes the change in "
               "User Management.")
_TYPE_EXACT = "Type an existing department or designation exactly as it's written, because a new name creates a new one."
_AGREE_FIRST = ("Agree it with HR before you finalise, because the person sees the outcome and percentage straight away. If your organization "
                "requires calibration, someone else has to press **Calibrate** first.")


def _t(lead, steps=(), note=""):
    return {"lead": lead, "steps": tuple(steps), "note": note}


TASKS = (
    {"key": "promotion", "match": r"\bpromot(?:e|es|ed|ing|ion|ions)\b|\bbump\w*\b.{0,20}\bup\b|\bmov(?:e|ing)\s+(?:her|him|them)\s+up\b"
                                  r"|\bnext\s+level\b|\b(?:make|give)\s+(?:her|him|them)\s+(?:an?\s+)?(?:senior|lead|higher\s+(?:role|position|title))\b",
     "not": r"\bpromot\w*\s+(?!me\b)[\w'’ ]{1,30}?\s+(?:to|as)\s+(?:an?\s+)?(?:manager|hr\s+admin|admin)\s+role\b", "roles": {
        "employee": _t(
            "Promotions are decided at your performance appraisal. There's no form to request one in Zoiko HR yet, but you "
            "can put your case forward:",
            ["Open {%s}." % MY_PERF,
             "When a review is open, fill in your self-assessment with your results and the role you're aiming for, then press "
             "**Submit self-assessment**.",
             "Keep your goals up to date there too, because your manager sees them when assessing you."],
            "Your manager can then recommend a promotion in your appraisal, so it's worth discussing it with them."),
        "manager": _t(
            "As a manager, you recommend a promotion for someone in your team through their appraisal:",
            ["Open {%s} and choose the review cycle." % REV,
             "Press **Assess** next to the person and write the promotion in **Overall recommendation**.",
             "When you press **Finalise**, set **Outcome** to **Promotion** (or **Promotion and bonus**)."],
            _AGREE_FIRST + " There's no separate promotion request or approval screen yet. An HR admin or organization admin "
            "records the new job title and pay. If there's no open review cycle, they launch one."),
        "hr_admin": _t(
            "As an HR admin, you can review promotion recommendations and record the promotion:",
            ["Review the recommendation: open {%s}, choose the cycle and view a completed "
             "appraisal to see its outcome. You can also **Finalise** an appraisal with the outcome **Promotion**." % REV,
             "Record the new role: open {%s} and choose **View employees**, press **Edit** on the person's row, then change "
             "**Job title**. The designation follows it." % HR_DASH,
             "If the pay changes, update **Basic salary** and **CTC** in the same form."],
            _LIST_LIMIT + " There's no promotion screen with its own request and approval steps yet."),
        "admin": _t(
            "As an organization admin, you can review promotion recommendations and record the promotion yourself:",
            ["Review the recommendation: open {%s}, choose the cycle and view a completed "
             "appraisal to see its outcome. You can also **Finalise** an appraisal with the outcome **Promotion**." % REV,
             "Record it: open {%s}, press **Edit** on the person, then change **Job title**. The designation follows it." % ORG_USERS,
             "If the pay changes, update **Basic salary** and **CTC** in the same form."],
            "There's no promotion screen with its own request and approval steps yet."),
    }},
    {"key": "transfer", "match": r"\b(?:mov(?:e|es|ing)|switch(?:ing)?)\b.{0,40}\b(?:to|into)\s+(?:the\s+|another\s+|a\s+different\s+|our\s+)?(?:\w+\s+)?(?:team|department|dept)\b"
              r"|\b(?:transfer(?:s|red|ring)?|(?:change|move|switch)\w*\b.{0,40}\bdepartment)\b", "not": r"\b(?:asset|laptop|equipment|knowledge|bank|money|data|shifts?|role)\b", "roles": {
        "employee": _t(
            "There's no form to request a transfer in Zoiko HR yet. An HR admin or organization admin records the change of "
            "department or manager.", [],
            "Talk to your manager first, or choose 'Talk to HR' here to send the request to HR. Your current department and "
            "manager are shown in {/employee/profile}."),
        "manager": _t(
            "Managers can't move someone to another department or manager in Zoiko HR, and there's no transfer request screen yet. "
            "An HR admin or organization admin records the change.", [],
            "What you can do: check the person's current department in {%s}. When you ask for the change, give the new department, the "
            "new manager and the start date." % TEAM),
        "hr_admin": _t(
            "You record a transfer on the employee's record:",
            [_EDIT_EMPLOYEE_HR, "Change **Department** and, if needed, **Job title** and **Reporting manager**, then save."],
            _LIST_LIMIT + " The **Reporting manager** list has the same limit, so a new manager may not be offered there. There's no separate "
            "transfer request or approval screen yet."),
        "admin": _t(
            "You record a change of department in User Management:",
            ["Open {%s} and press **Edit** on the person." % ORG_USERS,
             "Change **Department** and, if needed, **Job title**, then save."],
            _TYPE_EXACT + " The reporting manager isn't in that form; an HR admin changes it on the employee's record. There's no "
            "separate transfer request or approval screen yet."),
    }},
    {"key": "salary_change", "match": r"\b(?:salary\s+(?:revision|increase|raise|hike|change|review|increment)s?|(?:pay|wage)\s+(?:rise|raise|increase|"
                                      r"hike|change)s?|increments?|hikes?|(?:give|get|ask\s+for|request|recommend)\b.{0,30}\braise|"
                                      r"(?:change|increase|revise|update)\b.{0,30}\b(?:salary|salaries|pay)|bonus(?:es)?)\b",
     "not": r"\bsalary\s+(?:structures?|components?|bands?|slips?)\b|\bbank\b", "roles": {
        "employee": _t(
            "There's no form to request a pay increase in Zoiko HR yet. Pay is reviewed at your performance appraisal.",
            ["Open {%s}." % MY_PERF, "When a review is open, describe your results and press **Submit self-assessment**."],
            "Your manager can recommend a salary increase or bonus when finalising your appraisal."),
        "manager": _t(
            "As a manager, you recommend a pay increase or bonus through the person's appraisal:",
            ["Open {%s} and choose the review cycle." % REV,
             "Press **Assess** next to the person and submit your assessment.",
             "When you press **Finalise**, enter **Salary increase (%)** and set **Outcome** to **Bonus** if it applies."],
            _AGREE_FIRST + " It's a recommendation and doesn't change the pay; an HR admin or organization admin does that."),
        "hr_admin": _t(
            "You change someone's pay on their employee record:",
            [_EDIT_EMPLOYEE_HR, "Change **Basic salary** and **CTC**, then save."],
            _LIST_LIMIT + " That form has no approval step. For a change with an approval and a letter, create a salary revision in {%s}. "
            "It works only if the person already has a compensation record, an organization admin or authorised signatory has to approve it, "
            "and approving it doesn't update Basic salary on the record." % PAY),
        "admin": _t(
            "You can update someone's pay in User Management:",
            ["Open {%s} and press **Edit** on the person." % ORG_USERS, "Change **Basic salary** and **CTC**, then save."],
            "That form has no approval step. Salary revisions with an approval and a letter are prepared by an HR admin. Increases and bonuses recommended in appraisals are in {%s}." % REV),
    }},
    {"key": "probation", "match": r"\bprobation(?:s|ary)?\b", "not": r"\b(?:who|which\s+(?:employees|people|staff)|list)\b.{0,40}\bon\s+probation\b", "roles": {
        "employee": _t("Your probation reviews are in {%s}, under **Probation reviews**. You can add your comments there." % MY_PERF),
        "manager": _t(
            "You review your team's probation and recommend the outcome:",
            ["Open {%s} and stay on the **Probation reviews** tab." % PROB,
             "Submit a review for the person with your recommendation: confirm, extend or end."],
            "HR makes the final decision."),
        "hr_admin": _t(
            "You review probation and record the result:",
            ["Open {%s}. Managers' reviews and recommendations are on the **Probation reviews** tab." % PROB,
             _EDIT_EMPLOYEE_HR,
             "To confirm the person, set **Confirmation date** and save."],
            "The **Probation outcomes** tab can send a request to confirm, extend or end probation, but there's no screen to decide that "
            "request yet, so no letter follows from it."),
        "admin": _t(
            "You review probation and record the result:",
            ["Open {%s}. Managers' reviews and recommendations are on the **Probation reviews** tab." % PROB,
             "Open {%s} and press **Edit** on the person." % ORG_USERS,
             "To confirm the person, set **Confirmation date** and save."],
            "The **Probation outcomes** tab can send a request to confirm, extend or end probation, but there's no screen to decide that "
            "request yet, so no letter follows from it."),
    }},
    {"key": "improvement_plan", "match": r"\b(?:pips?|(?:performance\s+)?improvement\s+plans?|under-?perform\w*|poor\s+perform\w*)\b", "roles": {
        "employee": _t("If you have an improvement plan, it's in {%s}, under **Improvement plans**." % MY_PERF),
        "manager": _t(
            "You can start an improvement plan for someone in your team:",
            ["Open {%s} and choose the **Improvement plans** tab." % PROB,
             "Fill in the dates, the current performance with examples, the expected standard, how success is measured, the support "
             "you'll give and **Reasonable adjustments considered**, then press **Save draft**.",
             "Press **Send to HR**. The plan starts once HR approves it."],
            "While it's active you can use **Add review notes** after each meeting. HR records the final outcome."),
        "hr_admin": _t(
            "You can start, approve and close improvement plans:",
            ["Open {%s} and choose the **Improvement plans** tab." % PROB,
             "To start one, choose the person, fill in the form and press **Save draft**, then **Send to HR**.",
             "To decide one, press **Approve (HR)** on a plan waiting for approval, or **Return** it with a reason.",
             "At the end, record the outcome there."],
            "The approver can't be the person's manager or the one who created the plan, so someone else in HR approves a plan you start."),
        "admin": _t(
            "You can start, approve and close improvement plans:",
            ["Open {%s} and choose the **Improvement plans** tab." % PROB,
             "To start one, choose the person, fill in the form and press **Save draft**, then **Send to HR**.",
             "To decide one, press **Approve (HR)** on a plan waiting for approval, or **Return** it with a reason.",
             "At the end, record the outcome there."],
            "The approver can't be the person's manager or the one who created the plan, so someone else in HR approves a plan you start."),
    }},
    {"key": "appraisal", "match": r"\b(?:appraisals?|performance\s+reviews?|review\s+cycles?|self[- ]assessments?)\b", "roles": {
        "employee": _t("Your appraisals are in {%s}. When one is waiting for you, fill it in and press "
                       "**Submit self-assessment**." % MY_PERF),
        "manager": _t(
            "You assess your team's appraisals here:",
            ["Open {%s} and choose the review cycle." % REV,
             "Press **Assess** next to the person, rate the goals and give your **Overall recommendation**.",
             "Press **Finalise** to share the result with them."],
            "HR admins and organization admins launch the review cycles. Your own appraisal is in {%s}." % MY_PERF),
        "hr_admin": _t(
            "You run review cycles here:",
            ["Open {%s} and press **Launch a cycle**." % REV,
             "Open the cycle to follow each person's stage, and press **Send reminders** when steps are late.",
             "Use **Finalise** to complete an appraisal, or **Close cycle** when everyone is done."]),
        "admin": _t(
            "You run review cycles here:",
            ["Open {%s} and press **Launch a cycle**." % REV,
             "Open the cycle to follow each person's stage, and press **Send reminders** when steps are late.",
             "Use **Finalise** to complete an appraisal, or **Close cycle** when everyone is done."]),
    }},
    {"key": "end_employment", "match": r"\blet(?:ting)?\s+(?!me\b|us\b|you\b)\w+\s+(?:\w+\s+)?go\b|\bpart\s+ways\b|\bget\s+rid\s+of\s+(?:him|her|them|an?\s+employee|someone)\b|\b(?:(?:terminat|dismiss|fir(?:e|ing)\b|sack|off-?board|lay\s*off|exit)\w*\b.{0,40}\b(?:employees?|someone|person|staff|"
                                       r"member|people|worker|colleague|report)|terminations?|dismissals?)\b",
     "not": r"\b(?:interviews?|clearance|checklists?|documents?|letters?|unfair|my\s+exit|approv\w*|sick|ill|pregnan\w*|maternity|disab\w*|on\s+leave|injur\w*|complain\w*)\b", "roles": {
        "manager": _t(
            "Managers can't start an exit in Zoiko HR; an HR admin or organization admin does that.", [],
            "What you can do: record the concerns first. Start an improvement plan in {%s}, or submit a probation review there if the "
            "person is still on probation. If someone in your team wants to resign, they do it themselves from My Exit." % PROB),
        "hr_admin": _t(
            "You start an exit here:",
            ["Open {%s} and choose the **Employee** and the **Type of exit**." % EXIT_NEW,
             "Set the **Notice date** and **Last working day**, and who their direct reports move to, then press **Start exit**.",
             "Follow it to the end in {%s}." % EXIT_CASES],
            "If your organization requires a second approval, another person has to approve the exit."),
        "admin": _t(
            "You start an exit here:",
            ["Open {%s} and choose the **Employee** and the **Type of exit**." % EXIT_NEW,
             "Set the **Notice date** and **Last working day**, and who their direct reports move to, then press **Start exit**.",
             "Follow it to the end in {%s}." % EXIT_CASES],
            "If your organization requires a second approval, another person has to approve the exit."),
    }},
    {"key": "hiring", "match": r"\b(?:(?:job\s+|new\s+)?requisitions?|vacanc(?:y|ies)|job\s+(?:openings?|posts?|postings?)|headcount\s+request|"
                               r"(?:hire|recruit)\s+(?:a|an|someone|new|more|people|for))\b", "not": r"\bnew\s+hires?\b", "roles": {
        "manager": _t(
            "Managers can follow hiring in Zoiko HR, but an HR admin or organization admin creates the job requisition. There's no "
            "hiring request form for managers yet.",
            ["See open roles in {%s} and applicants in {%s}." % (REQ, CAND),
             "For interviews where you're the interviewer, open {%s} and submit your **Scorecard**." % INT],
            "To get a new role opened, send them the job title, department, number of people and start date."),
        "hr_admin": _t(
            "You open a role here:",
            ["Open {%s} and press **New Requisition**." % REQ, "Fill in the role and submit it. Someone other than the requester approves it from the row's actions menu, with **Approve**.",
             "Add applicants in {%s}, then use {%s} and {%s}." % (CAND, INT, OFFERS)]),
        "admin": _t(
            "You open a role here:",
            ["Open {%s} and press **New Requisition**." % REQ, "Fill in the role and submit it. Someone other than the requester approves it from the row's actions menu, with **Approve**.",
             "Add applicants in {%s}, then use {%s} and {%s}." % (CAND, INT, OFFERS)]),
    }},
    {"key": "interviews", "match": r"\b(?:schedul\w*|arrang\w*|book|set\s+up)\b.{0,30}\binterviews?\b", "roles": {
        "manager": _t(
            "HR admins and organization admins schedule interviews. As a manager, you can see them in {%s}, and submit your "
            "**Scorecard** for the ones where you're the interviewer." % INT),
        "hr_admin": _t("Open {%s} and press **Schedule Interview**." % INT),
        "admin": _t("Open {%s} and press **Schedule Interview**." % INT),
    }},
    {"key": "assign_training", "match": r"\b(?:assign|enrol\w*|give|put)\b.{0,40}\b(?:training|courses?|learning)\b", "roles": {
        "employee": _t("You can browse and enrol in courses in {/employee/learning/courses}."),
        "manager": _t(
            "Managers can't enrol other people in a course; an HR admin or organization admin does that.", [],
            "What you can do: look through the catalogue in {/zoiko-hr/learning/courses} and ask your team member to enrol themselves "
            "from their own Learning menu, or send HR the names and the course."),
        "hr_admin": _t("Open {/zoiko-hr/learning/enrollments} and press **Enroll Employee**. You can also press **Assign** on an active course in "
                       "{/zoiko-hr/learning/courses}."),
        "admin": _t("Open {/zoiko-hr/learning/enrollments} and press **Enroll Employee**. You can also press **Assign** on an active course in "
                    "{/zoiko-hr/learning/courses}."),
    }},
    {"key": "shifts", "match": r"\b(?:assign|change|create|add|edit|set)\b.{0,30}\b(?:shifts?|rosters?)\b", "roles": {
        "manager": _t(
            "You can change your team's shifts for given dates:",
            ["Open {/zoiko-hr/attendance/shifts} and choose the **Roster & notices** tab.",
             "Under **Change someone's shifts**, choose the person, the **New shift**, the dates and the reason.",
             "Press **Change shifts and send notice**."],
            "You can also publish a roster for your team there. HR admins and organization admins create shifts and make standing "
            "assignments."),
        "hr_admin": _t("Open {/zoiko-hr/attendance/shifts}. Create shifts on the **Shifts** tab, then use **Assignments** and press "
                       "**Assign shift**."),
        "admin": _t("Open {/zoiko-hr/attendance/shifts}. Create shifts on the **Shifts** tab, then use **Assignments** and press "
                    "**Assign shift**."),
    }},
    {"key": "warning", "match": r"\b(?:(?:written|verbal|formal|final|disciplinary)\s+(?:warnings?|actions?)|warning\s+letters?|"
                                r"(?:record|give|issue|add|send)\w*\b.{0,40}\bwarnings?)\b", "roles": {
        "manager": _t(
            "Zoiko HR doesn't have a screen for warnings or disciplinary action yet, so there's nowhere to record one.", [],
            "What you can do: if it's about performance, start an improvement plan in {%s}, on the **Improvement plans** tab. For "
            "misconduct, agree the next step with an HR admin before you give a warning, and keep dated notes of what happened." % PROB),
        "hr_admin": _t(
            "Zoiko HR doesn't have a screen for issuing or recording warnings yet.", [],
            "What to do now: write the warning outside Zoiko HR and keep the signed copy in your own secure HR files, because HR can't "
            "upload into an employee's folder. If it's about performance, use an improvement plan in {%s}, on the **Improvement plans** "
            "tab." % PROB),
        "admin": _t(
            "Zoiko HR doesn't have a screen for issuing or recording warnings yet.", [],
            "What to do now: write the warning outside Zoiko HR and keep the signed copy in your own secure HR files, because HR can't "
            "upload into an employee's folder. If it's about performance, use an improvement plan in {%s}, on the **Improvement plans** "
            "tab." % PROB),
    }},
    {"key": "run_payroll", "match": r"\b(?:run|process|start|do|manage)\b.{0,20}\bpayroll\b|\bpayroll\s+runs?\b", "roles": {
        "manager": _t("Zoiko HR doesn't run payroll, and managers don't have a payroll screen."),
        "hr_admin": _t(
            "Zoiko HR doesn't run payroll. It holds the information payroll depends on:", [],
            "Salary changes are in {%s}, and attendance corrections and overtime are in {/zoiko-hr/attendance/approvals}." % PAY),
        "admin": _t(
            "Zoiko HR doesn't run payroll itself.", [],
            "The records payroll depends on are kept here: pay in {%s}, and attendance corrections and overtime in "
            "{/zoiko-hr/attendance/approvals}." % ORG_USERS),
    }},
    {"key": "edit_employee", "order": True, "match": r"\b(?:edit|update|change|correct|fix)\b\s+(?!my\b|our\b|the\s+company)[\w'’]+(?:\s+[\w'’]+)?\s+(?:phone(?:\s+number)?|mobile(?:\s+number)?|address|surname|last\s+name|"
                                      r"date\s+of\s+birth)\b|\b(?:edit|update|change|correct)\b.{0,30}\b(?:employee(?:'?s)?|team\s+member(?:'?s)?|staff|someone(?:'?s)?)\b"
                                      r".{0,20}\b(?:records?|details?|profiles?|data|information|designations?|job\s+titles?|titles?)\b", "roles": {
        "employee": _t("You can only change your own details, in My Profile. An HR admin or organization admin changes someone else's record."),
        "manager": _t(
            "Managers can view their team's records in {%s}, but an HR admin or organization admin makes the changes. Each person can "
            "also update their own details in My Profile." % TEAM),
        "hr_admin": _t("You edit an employee's record here:", [_EDIT_EMPLOYEE_HR, "Make the change and save."], _LIST_LIMIT),
        "admin": _t("Open {%s} and press **Edit** on the person." % ORG_USERS),
    }},
    {"key": "letters", "match": r"\b(?:experience|service|relieving|(?:employment\s+)?verification)\s+(?:letters?|certificates?)\b|"
                                r"\bproof\s+of\s+employment\b", "roles": {
        "manager": _t("Managers can't create experience or employment letters in Zoiko HR; an HR admin or organization admin does that. Give "
                      "them the person's name and what the letter is for."),
        "hr_admin": _t(
            "It depends on whether the person is leaving:",
            ["Leaving: open their case in {%s}. The relieving and experience letters are on its **Documents** tab." % EXIT_CASES,
             "Still employed: open {/zoiko-hr/documents/ai-drafts}, press **New draft** and choose an employment verification letter. "
             "It's reviewed and approved there before it's issued."],
            "You can also ask me, for example \"Prepare an experience letter for Asha\"."),
        "admin": _t(
            "It depends on whether the person is leaving:",
            ["Leaving: open their case in {%s}. The relieving and experience letters are on its **Documents** tab." % EXIT_CASES,
             "Still employed: open {/zoiko-hr/documents/ai-drafts}, press **New draft** and choose an employment verification letter. "
             "It's reviewed and approved there before it's issued."],
            "You can also ask me, for example \"Prepare an experience letter for Asha\"."),
    }},
    {"key": "team_salaries", "match": r"\b(?:see|view|check|find|where|look\s+up)\b.{0,30}\b(?:team|employees?|staff|someone|people|person)\w*(?:['’]s|s['’])?"
                                      r".{0,20}\b(?:salar(?:y|ies)|pay|ctc|compensation|earnings)\b", "roles": {
        "employee": _t("You can't see other people's pay. It's visible only to HR admins and organization admins."),
        "manager": _t(
            "Managers can't see their team's salaries in Zoiko HR; only HR admins and organization admins can.", [],
            "What you can do: recommend an increase or bonus when you finalise an appraisal in {%s}." % REV),
        "hr_admin": _t(
            "Yes, you can see employees' pay:",
            ["For one person, open {%s}, choose **View employees** and open their record. It shows their salary and CTC." % HR_DASH,
             "For the organization, open {/zoiko-hr/compensation}. Salary revisions are in {%s}." % PAY]),
        "admin": _t("Yes. Open {%s}: the list shows each person's CTC, and their **Basic salary** is in the **Edit** form." % ORG_USERS),
    }},
    {"key": "working_hours", "match": r"\b(?:working\s+(?:hours|days)|work\s+(?:schedule|hours|timings?)|shift\s+(?:times?|timings?|hours))\b", "roles": {
        "manager": _t(
            "You can move someone in your team to another shift for given dates: open {/zoiko-hr/attendance/shifts}, choose **Roster & notices** "
            "and use **Change someone's shifts**. A permanent change of hours, or a new shift, is made by an HR admin or organization admin; tell "
            "them the person, the new hours and the start date."),
        "hr_admin": _t(
            "Working hours come from the person's shift, or from the work policy when they have no shift:",
            ["Open {/zoiko-hr/attendance/shifts}.",
             "For one person: on the **Assignments** tab, choose the shift and the person, then press **Assign shift**. If no shift has "
             "the right hours, press **New shift** on the **Shifts** tab first.",
             "For everyone without a shift: change **Required hours a day** on the **Work policy** tab."]),
        "admin": _t(
            "Working hours come from the person's shift, or from the work policy when they have no shift:",
            ["Open {/zoiko-hr/attendance/shifts}.",
             "For one person: on the **Assignments** tab, choose the shift and the person, then press **Assign shift**. If no shift has "
             "the right hours, press **New shift** on the **Shifts** tab first.",
             "For everyone without a shift: change **Required hours a day** on the **Work policy** tab."]),
    }},
    {"key": "system_access", "match": r"\b(?:give|grant|get|provide|set\s*up|create|add)\b.{0,40}\b(?:access|log-?in|account|new\s+user|users?)\b",
     "not": r"\b(?:knowledge|bank|document|file|support\s+access|payroll)\b|\b(?:not|never|didn['’]?t|hasn['’]?t)\s+(?:get|got|receiv\w+)\b", "roles": {
        "manager": _t("Managers can't create logins. An HR admin or organization admin adds the person; give them the name, work email, job "
                      "title and start date. You'll then see the person in {%s} once they report to you." % TEAM),
        "hr_admin": _t(
            "You create the person's login here:",
            ["Open {%s} and press **Add User**." % HR_USERS, "Enter their name and email, choose the **Role**, then press **Create User**."],
            "Someone who is joining is added in {/zoiko-hr/onboarding/new-hires} instead, so their onboarding starts too."),
        "admin": _t(
            "You create the person's login here:",
            ["Open {%s} and press **Add User**." % ORG_USERS, "Fill in the required details, choose the **Role**, then save."],
            "Someone who is joining is added in {/zoiko-hr/onboarding/new-hires} instead, so their onboarding starts too."),
    }},
    {"key": "leave_types", "match": r"\b(?:add|create|set\s*up|new|configure|change|edit)\b.{0,25}\bleave\s+(?:types?|polic(?:y|ies)|rules?|categor(?:y|ies))\b",
     "roles": {
        "manager": _t("Managers can't add or change leave types; an HR admin or organization admin does that. You can approve your team's "
                      "requests in {/zoiko-hr/leave/requests}."),
        "hr_admin": _t(
            "Leave types are set up from your leave policy document:",
            ["Open {/zoiko-hr/leave/policy} and upload the policy that includes the new leave type.",
             "Press **Analyse with AI**, then check each leave type: days a year, notice, carry forward and who approves.",
             "Press **Apply to leave set-up**."],
            "Nothing changes for employees until you apply it. There's no form to add one leave type by hand yet."),
        "admin": _t(
            "Leave types are set up from your leave policy document:",
            ["Open {/zoiko-hr/leave/policy} and upload the policy that includes the new leave type.",
             "Press **Analyse with AI**, then check each leave type: days a year, notice, carry forward and who approves.",
             "Press **Apply to leave set-up**."],
            "Nothing changes for employees until you apply it. There's no form to add one leave type by hand yet."),
    }},
    {"key": "lateness", "match": r"\b(?:always|often|frequently|keeps?|repeatedly|constantly)\b.{0,25}\b(?:late|absent|missing)\b|\blate\s+(?:comers?|coming|arrivals?)\b", "not": r"\bgrace\b",
     "roles": {
        "manager": _t(
            "You can deal with repeated lateness in your team like this:",
            ["Check the pattern in {/zoiko-hr/attendance/daily}.",
             "Talk to the person, agree what has to change and keep dated notes.",
             "If it continues, start an improvement plan in {%s}. HR approves it before it starts." % PROB],
            "Zoiko HR doesn't have a screen for warnings yet, so agree any formal step with an HR admin first."),
        "hr_admin": _t(
            "You can deal with repeated lateness like this:",
            ["Check the pattern in {/zoiko-hr/attendance/daily}, and that the person has the right shift in "
             "{/zoiko-hr/attendance/shifts}.",
             "Ask their manager to talk to them and agree what has to change.",
             "If it continues, use an improvement plan in {%s}." % PROB],
            "Zoiko HR doesn't have a screen for warnings yet."),
        "admin": _t(
            "You can deal with repeated lateness like this:",
            ["Check the pattern in {/zoiko-hr/attendance/daily}, and that the person has the right shift in "
             "{/zoiko-hr/attendance/shifts}.",
             "Ask their manager to talk to them and agree what has to change.",
             "If it continues, use an improvement plan in {%s}." % PROB],
            "Zoiko HR doesn't have a screen for warnings yet."),
    }},
    {"key": "contracts", "match": r"\b(?:(?:employees?|employment|team|staff|people|someone)(?:['’]s|s['’])?\s+contracts?|contracts?\s+(?:of|for)\s+(?:an?\s+|my\s+)?"
                                  r"(?:employees?|staff|team))\b", "roles": {
        "employee": _t("Your own documents, including an offer or contract shared with you, are in {/employee/documents/my-files}. Anything waiting "
                       "for your signature is in {/employee/documents/to-action}."),
        "manager": _t("Managers can't open their team's contracts; an HR admin or organization admin keeps them. Your own documents are in "
                      "{/employee/documents/my-files}."),
        "hr_admin": _t(
            "Contracts are in two places:",
            ["Files kept for a person: open {/zoiko-hr/documents/employees}, choose the person and open **Offer & Contracts**.",
             "Documents made from templates: search in {/zoiko-hr/documents/generated}."]),
        "admin": _t(
            "Contracts are in two places:",
            ["Files kept for a person: open {/zoiko-hr/documents/employees}, choose the person and open **Offer & Contracts**.",
             "Documents made from templates: search in {/zoiko-hr/documents/generated}."]),
    }},
    # ── asked in passing or as an order ("block her login asap"): `first` = decided before the other intents, `order` = the
    #    match alone is enough, no "how" or "where" needed ──────────────────────────────────────────────────────────────
    {"key": "demotion", "order": True, "match": r"\bdemot(?:e|es|ed|ing|ion|ions)\b|\b(?:downgrade|lower)\b.{0,30}\b(?:role|position|title|grade)\b", "roles": {
        "manager": _t(
            "Managers can't demote someone in Zoiko HR, and there's no demotion request screen yet. An HR admin or organization admin "
            "records any change of role or pay.", [],
            "What you can do: agree it with an HR admin before you say anything to the person, because it can change their contract. If the "
            "reason is performance, start an improvement plan in {%s}, on the **Improvement plans** tab." % PROB),
        "hr_admin": _t(
            "There's no demotion screen, so you record the new role on the employee's record. Agree it with the person in writing first, "
            "because it can change their contract:",
            [_EDIT_EMPLOYEE_HR, "Change **Job title**. The designation follows it.",
             "If the pay changes, update **Basic salary** and **CTC** in the same form, then save."],
            _LIST_LIMIT + " That form has no approval step."),
        "admin": _t(
            "There's no demotion screen, so you record the new role in User Management. Agree it with the person in writing first, "
            "because it can change their contract:",
            ["Open {%s} and press **Edit** on the person." % ORG_USERS, "Change **Job title**. The designation follows it.",
             "If the pay changes, update **Basic salary** and **CTC** in the same form, then save."],
            "That form has no approval step."),
    }},
    {"key": "make_manager", "order": True, "first": True,
     "match": r"\b(?:make|set|turn|promote)\s+(?!me\b)[\w'’ ]{1,30}?\s+(?:an?|as|into|to)\s+(?:an?\s+)?(?:manager|hr\s+admin|admin|hr\s+manager)\b"
              r"|\b(?:assign|give|grant|change|add)\b.{0,30}\b(?:manager|hr\s+admin|admin|user|system)\s+(?:role|rights?|permissions?)\b",
     "roles": {
        "manager": _t("Only an organization admin can give someone the Manager or HR Admin role. Send them the person's name and the role they "
                      "need; they change it in User Management. There's no request form for this."),
        "hr_admin": _t(
            "Only an organization admin can give someone the Manager or HR Admin role; as an HR admin you can assign the Employee role. They "
            "do it in their User Management, with **Edit** on the person and then **Role**."),
        "admin": _t(
            "You change someone's role in User Management:",
            ["Open {%s} and press **Edit** on the person." % ORG_USERS, "Set **Role** to Manager or HR Admin, then save."],
            "The role decides what the person can open. To make someone the manager of particular people, an HR admin sets **Reporting manager** on "
            "those people's records."),
    }},
    {"key": "reset_password", "order": True, "first": True,
     "match": r"\b(?:reset|resets|resetting|forgot|forgotten|lost|unlock|change)\b.{0,40}\bpass?words?\b|\bpass?words?\b.{0,40}\b(?:reset|forgot\w*|lost)\b"
              r"|\breset\s+it\b.{0,30}\blog-?\s?in\b", "not": r"\bmy\s+(?:own\s+)?pass?word\b|\bi\s+(?:forgot|lost)\b|\bpass?word\s+polic", "roles": {
        "employee": _t("Each person resets their own password with the forgot password link on the sign-in page. If the email doesn't arrive, "
                       "they contact their HR admin or organization admin. I can't reset it from here."),
        "manager": _t("Managers can't reset someone else's password, and I can't do it from here. Ask the person to use the forgot password link on "
                      "the sign-in page. If the email doesn't arrive, an HR admin or organization admin can reset it for them in User Management."),
        "hr_admin": _t(
            "You can reset it for them:", ["Open {%s} and find the person." % HR_USERS, "Press **Reset password** on their row and confirm."],
            "They can also do it themselves with the forgot password link on the sign-in page. For another HR admin, an organization admin "
            "does it. I can't reset it from here."),
        "admin": _t(
            "You can reset it for them:", ["Open {%s} and find the person." % ORG_USERS, "Press **Reset password** on their row and confirm."],
            "They can also do it themselves with the forgot password link on the sign-in page. I can't reset it from here."),
    }},
    {"key": "block_access", "order": True, "first": True,
     "match": r"\b(?:block|disable|deactivate|revoke|stop|remove|cut\s*(?:off)?|suspend|lock|close)\b.{0,30}\b(?:access|log-?\s?in|accounts?|sign-?\s?in|user)\b",
     "not": r"\b(?:my|bank|support\s+access|knowledge|document)\b", "roles": {
        "manager": _t(
            "Managers can't block a login, and I can't do it from here. Contact an HR admin or organization admin now; they can stop the person's "
            "access straight away. Give them the person's name and last working day."),
        "hr_admin": _t(
            "You can stop access straight away:",
            ["If the person is leaving: open their case in {%s} and press **Stop access now**. They're signed out everywhere and can't sign in "
             "again." % EXIT_CASES,
             "If there's no exit case: open {%s}, find the person and choose **Deactivate** from the row's menu." % HR_USERS],
            "If they've left and no exit was recorded, start one in {%s} too, so clearance and settlement are followed up." % EXIT_NEW),
        "admin": _t(
            "You can stop access straight away:",
            ["If the person is leaving: open their case in {%s} and press **Stop access now**. They're signed out everywhere and can't sign in "
             "again." % EXIT_CASES,
             "If there's no exit case: open {%s} and choose **Deactivate** in the person's actions." % ORG_USERS],
            "If they've left and no exit was recorded, start one in {%s} too, so clearance and settlement are followed up." % EXIT_NEW),
    }},
    {"key": "overtime", "first": True,
     "match": r"\b(?:approv\w*|sign\w*|request\w*|record\w*|log|submit\w*|claim\w*|add|enter|authori[sz]e)\b.{0,60}\b(?:over\s?time|extra\s+hours)\b"
              r"|\b(?:over\s?time|extra\s+hours|worked\s+(?:late|extra|the\s+weekend|all\s+weekend))\b.{0,140}\b(?:approv\w*|sign\w*|request\w*|record\w*|submit\w*|claim\w*)\b",
     "roles": {
        "employee": _t("Open {%s}, fill in the date, start time, end time and reason under **Overtime**, and send the request. It's decided by your "
                       "manager or HR. Ask before you work overtime unless it's an emergency; you can also ask for a past date." % MY_TIME),
        "manager": _t(
            "You approve your team's overtime, once each person has asked for it:",
            ["Ask each person to send a request from their own ESS → Time Requests menu, with the date, hours and reason. A past date is allowed.",
             "Open {%s} and press **Approve** on each overtime request." % OT_QUEUE],
            "Zoiko HR records the approved overtime but doesn't pay it; pay follows your organization's payroll process and overtime policy."),
        "hr_admin": _t(
            "You approve overtime once the person has asked for it:",
            ["Each person sends a request from their own ESS → Time Requests menu, with the date, hours and reason. A past date is allowed.",
             "Open {%s} and press **Approve** on each overtime request." % OT_QUEUE],
            "Zoiko HR records the approved overtime but doesn't pay it; pay follows your payroll process and overtime policy."),
        "admin": _t(
            "You approve overtime once the person has asked for it:",
            ["Each person sends a request from their own ESS → Time Requests menu, with the date, hours and reason. A past date is allowed.",
             "Open {%s} and press **Approve** on each overtime request." % OT_QUEUE],
            "Zoiko HR records the approved overtime but doesn't pay it; pay follows your payroll process and overtime policy."),
    }},
    {"key": "billing", "first": True, "order": True,
     "match": r"\b(?:our|the|credit|debit|company|payment)\s+card\b|\bcard\b.{0,20}\b(?:expired|declined|details)\b|\bpayment\s+(?:methods?|details|failed)\b"
              r"|\b(?:upgrade|downgrade|change|renew|cancel)\b.{0,25}\b(?:zoiko\s+hr\s+)?(?:plan|subscription)\b|\bupdate\s+(?:the\s+|our\s+)?payment\b"
              r"|\b(?:what|which)\s+(?:plan|subscription)\s+(?:are\s+we|do\s+we|am\s+i)\b|\bour\s+(?:current\s+)?subscription\b",
     "not": r"\b(?:id|identity|leave|improvement|succession|workforce|training|benefits?|travel|bank)\b", "roles": {
        "employee": _t("Your organization's plan and payments are managed by an organization admin, in Billing & Plan."),
        "manager": _t("Only an organization admin can manage the plan and payments, in Billing & Plan. Let them know what needs changing, for example "
                      "that the card has expired."),
        "hr_admin": _t("Only an organization admin can manage the plan and payments, in Billing & Plan. Let them know what needs changing, for example "
                       "that the card has expired."),
        "admin": _t(
            "You manage the plan and payments in {/organization-admin/billing-and-plan}. It shows your current plan, its status and renewal date, and "
            "the plans you can switch to.", [],
            "That page doesn't have a separate button to replace a saved card yet. If the last payment failed, the status there says so. To "
            "replace the card, contact Zoiko support and never send card numbers in this chat."),
    }},
    {"key": "team_payslips", "order": True, "first": True,
     "match": r"\b(?:team|employees?|staff|everyone|people|their|his|her|them|someone)\w*(?:['’]s|s['’])?\b.{0,30}\bpay\s?slips?\b|\bpay\s?slips?\b.{0,30}\b(?:team|"
              r"employees?|staff|everyone|people|them|someone)\b|\b(?:generate|create|issue|run|upload)\b.{0,20}\bpay\s?slips?\b", "roles": {
        "employee": _t("You can't see other people's payslips. Zoiko HR doesn't run payroll or produce payslips; your organization's payroll process does."),
        "manager": _t("Zoiko HR doesn't run payroll or produce payslips, and managers can't see their team's pay. Each person gets their payslip through "
                      "your organization's payroll process."),
        "hr_admin": _t("Zoiko HR doesn't run payroll or produce payslips, so there are none to download here. They come from your organization's payroll "
                       "system.", [], "What Zoiko HR does hold: each person's salary and CTC on their employee record (open {%s} and choose **View employees**), and "
                       "approved overtime and corrections in {%s}." % (HR_DASH, OT_QUEUE)),
        "admin": _t("Zoiko HR doesn't run payroll or produce payslips, so there are none to download here. They come from your organization's payroll "
                    "system.", [], "What Zoiko HR does hold: each person's pay in {%s}, and approved overtime and corrections in {%s}." % (ORG_USERS, OT_QUEUE)),
    }},
    {"key": "headcount_report", "first": True,
     "match": r"\b(?:headcount|department|employee|staff)\s+reports?\b.{0,80}\b(?:export|download|excel|csv|pdf|board|find|get)\b"
              r"|\b(?:export|download)\w*\b.{0,40}\b(?:headcount|department\s+reports?|employee\s+(?:list|reports?))\b"
              r"|\b(?:where|how)\b.{0,30}\bheadcount\s+reports?\b", "roles": {
        "employee": _t("Organization reports are for managers, HR admins and organization admins, so they aren't in your menu."),
        "manager": _t("Yes. Open {%s} and press **Export CSV Report**. It gives the headcount for each department as a CSV file, which opens in "
                      "Excel." % DEPT_REPORT),
        "hr_admin": _t("Yes. Open {%s} and press **Export CSV Report**. It gives the headcount for each department as a CSV file, which opens in "
                       "Excel." % DEPT_REPORT, [], "Planned and actual headcount are in {/zoiko-hr/workforce-planning/reports}."),
        "admin": _t("Yes. Open {%s} and press **Export CSV Report**. It gives the headcount for each department as a CSV file, which opens in "
                    "Excel." % DEPT_REPORT),
    }},
    {"key": "offers", "match": r"\b(?:send|sends|sending|issue|create|make|prepare|draft|write|generate|resend|approve|withdraw|share|find|where)\b.{0,40}\b(?:job\s+)?offers?(?:\s+letters?)?\b",
     "not": r"\boffers?\s+(?:training|benefits|insurance)\b|\b(?:declined|rejected|accepted\s+offers?|expired|withdrawn)\b", "roles": {
        "employee": _t("An offer shared with you is in {/employee/documents/my-files}. Anything waiting for your signature is in "
                       "{/employee/documents/to-action}."),
        "manager": _t("Managers can view offers in {%s}, but an HR admin or organization admin creates, approves and sends them. Tell them the "
                      "candidate has accepted and the agreed start date and pay." % OFFERS),
        "hr_admin": _t(
            "You create and send offers here:",
            ["Open {%s}. If there's no offer yet, press **New Offer** and fill it in." % OFFERS,
             "Choose **Preview offer** from the offer's actions menu and check the letter.",
             "Press **Approve offer** if it's waiting for approval, then **Send to candidate**."],
            "The candidate gets a secure link by email to sign it."),
        "admin": _t(
            "You create and send offers here:",
            ["Open {%s}. If there's no offer yet, press **New Offer** and fill it in." % OFFERS,
             "Choose **Preview offer** from the offer's actions menu and check the letter.",
             "Press **Approve offer** if it's waiting for approval, then **Send to candidate**."],
            "The candidate gets a secure link by email to sign it."),
    }},
    {"key": "resignation", "first": True,
     "match": r"\b(?:resign|resigns|resigning|resigned|resignations?|quits?|quitting|withdraw\s+my\s+resignation)\b|\bhand(?:ed|ing)?\s+in\s+(?:his|her|their|my)\s+notice\b"
              r"|\bmy\s+notice\s+period\b",
     "not": r"\b(?:who|how\s+many|report|letters?|attrition|settlement)\b", "roles": {
        "employee": _t(
            "You resign from your own menu:",
            ["Open {%s}. Under **Resign** it shows your notice period and your earliest last day." % MY_EXIT,
             "Choose the reason, add your requested last day if you need a different one, then press **Submit resignation**."],
            "HR reviews it, and you can follow it on the same page. You can withdraw it there too."),
        "manager": _t(
            "The person has to resign themselves; you can't record it for them:",
            ["Ask them to open My Exit in their own menu and press **Submit resignation**. It shows their notice period and earliest last day.",
             "Tell an HR admin or organization admin, who approves it and starts the clearance.",
             "Plan the handover: their open work, who takes over, and whether you need a replacement."],
            "HR may give you clearance tasks to complete; they appear in {/employee/ess/offboarding-tasks}."),
        "hr_admin": _t(
            "The person submits it themselves, then you decide it:",
            ["Ask them to open My Exit in their own menu and press **Submit resignation**.",
             "Open {%s} and press **Approve** on it." % RESIGN, "Follow the clearance and settlement in {%s}." % EXIT_CASES],
            "If they can't submit it, record the exit yourself in {%s}." % EXIT_NEW),
        "admin": _t(
            "The person submits it themselves, then you decide it:",
            ["Ask them to open My Exit in their own menu and press **Submit resignation**.",
             "Open {%s} and press **Approve** on it." % RESIGN, "Follow the clearance and settlement in {%s}." % EXIT_CASES],
            "If they can't submit it, record the exit yourself in {%s}." % EXIT_NEW),
    }},
    {"key": "equipment", "first": True,
     "match": r"\b(?:needs?|gets?|gives?|assign|issue|allocate|order|request|hand\s+out|provide)\b.{0,40}\b(?:laptops?|computers?|monitors?|(?:mobile\s+)?phones?|equipment|assets?|keyboard|headset)\b",
     "not": r"\b(?:phone\s+numbers?|return|recover\w*|my\s+phone|back)\b", "roles": {
        "employee": _t("Each person asks for their own equipment: open {%s} and press **Request Asset**. For someone who hasn't started yet, HR "
                       "arranges it." % MY_ASSETS),
        "manager": _t(
            "HR admins and organization admins hand out equipment. How to ask depends on the person:",
            ["Already working: they open Profile → Asset Details in their own menu and press **Request Asset**.",
             "Not started yet: give an HR admin the person's name, start date and what they need."],
            "For your own equipment, open {%s}." % MY_ASSETS),
        "hr_admin": _t(
            "You assign equipment yourself:",
            ["Open {%s} and find an available asset. If it isn't listed yet, press **Add Asset**." % ASSETS,
             "Use the assign action on its row and choose the person."],
            "Requests that people send are in {%s}." % ASSET_REQ),
        "admin": _t(
            "You assign equipment yourself:",
            ["Open {%s} and find an available asset. If it isn't listed yet, press **Add Asset**." % ASSETS,
             "Use the assign action on its row and choose the person."],
            "Requests that people send are in {%s}." % ASSET_REQ),
    }},
    {"key": "company_policies", "first": True, "policy": True,
     "match": r"\b(?:upload|add|publish|post|share|put\s+up)\b.{0,50}\b(?:polic(?:y|ies)|handbooks?)\b|\b(?:where|find|open|see)\b.{0,20}\b(?:company|hr|our|all(?:\s+the)?)\s+(?:polic(?:ies)|handbook)\b",
     "not": r"\bleave\s+(?:types?|polic(?:y|ies))\b|\bsay\b", "roles": {
        "employee": _t("Company policies are in {%s}. You can also ask me what a policy says." % POLICIES),
        "manager": _t("Company policies are in {%s}, and you can ask me what a policy says. Managers can't publish a policy; send the file to an HR "
                      "admin or organization admin, who uploads it." % POLICIES),
        "hr_admin": _t(
            "Company policies are kept in Company Documents, and you can add to them:",
            ["Open {%s} and choose the category." % COMPANY_DOCS, "Use the upload button at the top to add the file.",
             "Press **Publish** on the file and confirm. Until then only admins can see it."],
            "To let me answer questions from it, also add it in {/hr-admin/assistant-knowledge}."),
        "admin": _t(
            "Company policies are kept in Company Documents, and you can add to them:",
            ["Open {%s} and choose the category." % COMPANY_DOCS, "Use the upload button at the top to add the file.",
             "Press **Publish** on the file and confirm. Until then only admins can see it."],
            "To let me answer questions from it, also add it in {/hr-admin/assistant-knowledge}."),
    }},
    {"key": "add_holiday", "order": True, "first": True, "match": r"\b(?:add|create|declare)\b.{0,30}\bholidays?\b", "not": r"\bleave\b", "roles": {
        "employee": _t("Holidays are set by HR admins and organization admins. You can see them in {/employee/leaves/calendar}."),
        "manager": _t("Managers can see the holidays in {/zoiko-hr/attendance/holidays}, but an HR admin or organization admin adds them. Give them the "
                      "name and date."),
        "hr_admin": _t("Open {/zoiko-hr/attendance/holidays} and press **Add Holiday**, then enter its name and date and save. I can't add it from here."),
        "admin": _t("Open {/zoiko-hr/attendance/holidays} and press **Add Holiday**, then enter its name and date and save. I can't add it from here."),
    }},
    {"key": "approve_leave", "first": True,
     "match": r"\b(?:approve|reject|refuse|decline|ok|accept)\b.{0,40}\b(?:leaves?|time\s+off|holiday\s+request|vacation|pto)\b"
              r"|\b(?:leaves?|time\s+off|vacation)\b.{0,60}\b(?:pending|waiting)\b.{0,40}\b(?:approve|ok|accept)\b",
     "not": r"\bmy\s+(?:own\s+)?(?:leaves?|request|time\s+off)\b|\bwho\s+(?:approves?|will)\b", "roles": {
        "employee": _t("You can't decide other people's leave; their manager or HR does. You can follow your own requests in {/employee/leaves/history}."),
        "manager": _t("I can't approve it from here, but you can: open {/zoiko-hr/leave/requests}, find the request and press **Approve** or "
                      "**Reject**. You decide your team's requests; HR decides your own."),
        "hr_admin": _t("I can't approve it from here, but you can: open {/zoiko-hr/leave/requests}, find the request and press **Approve** or **Reject**."),
        "admin": _t("I can't approve it from here, but you can: open {/zoiko-hr/leave/requests}, find the request and press **Approve** or **Reject**."),
    }},
    {"key": "who_is_on_leave", "who": True, "order": True, "first": True,
     "match": r"\bwho(?:'?s|\s+is|\s+are|\s+will\s+be|\s+all)?\s+(?:all\s+)?(?:\w+\s+)?(?:on\s+(?:leave|holiday|vacation)|off\b|away\b|out\s+(?:today|tomorrow|this|next)\b)",
     "roles": {
        "employee": _t("You can't see other people's leave. Your own leave and the holidays are in {/employee/leaves/calendar}."),
        "manager": _t("Open {/zoiko-hr/leave/calendar} to see who in your team is on leave on each day. Requests still waiting are in "
                      "{/zoiko-hr/leave/requests}."),
        "hr_admin": _t("Open {/zoiko-hr/leave/calendar} to see who is on leave on each day. Requests still waiting are in {/zoiko-hr/leave/requests}."),
        "admin": _t("Open {/zoiko-hr/leave/calendar} to see who is on leave on each day. Requests still waiting are in {/zoiko-hr/leave/requests}."),
    }},
    {"key": "interview_feedback", "match": r"\b(?:feedback|scorecards?|scores?|rat(?:e|ing))\b.{0,40}\binterview\w*\b|\binterview\w*\b.{0,40}\b(?:feedback|scorecards?|scores?)\b",
     "not": r"\bexit\s+interview", "roles": {
        "manager": _t("Open {%s}, find the interview and fill in its **Scorecard**. You can do that for interviews where you're the interviewer." % INT),
        "hr_admin": _t("Open {%s}, find the interview and fill in its **Scorecard**." % INT),
        "admin": _t("Open {%s}, find the interview and fill in its **Scorecard**." % INT),
    }},
    {"key": "own_leave_approval", "self": True, "who": True, "order": True, "first": True, "policy": True,
     "match": r"\bwho\s+(?:approves?|decides?|signs?\s+off)\b.{0,20}\bmy\s+(?:own\s+)?(?:leaves?|time\s+off|vacation)\b|\bapprove\s+my\s+(?:own\s+)?(?:leaves?|time\s+off|vacation)\b", "roles": {
        "employee": _t("Your manager or HR decides your leave requests. You can follow each one in {/employee/leaves/history}."),
        "manager": _t("HR decides your own leave, because nobody can approve their own request. You can follow it in {/employee/leaves/history}."),
        "hr_admin": _t("Another HR admin or an organization admin decides your leave. Zoiko HR doesn't let anyone approve their own request."),
        "admin": _t("An HR admin or another organization admin decides your leave. Zoiko HR doesn't let anyone approve their own request."),
    }},
    {"key": "extend_contract",
     "match": r"\b(?:extend\w*|renew\w*|prolong)\b.{0,30}\b(?:contract|fixed[- ]term)\b|\bcontract\b.{0,30}\b(?:ends?|ending|expir\w+|runs?\s+out|extension|renewal)\b", "roles": {
        "manager": _t("Managers can't extend a contract in Zoiko HR, and there's no request form for it yet. Tell an HR admin or organization admin "
                      "the person's name and the new end date before the current one passes."),
        "hr_admin": _t(
            "You change the end date on the person's record:",
            ["Open {%s} and edit the person." % HR_USERS, "Under **Employment terms & work location**, press **Edit**, change **Contract end date** and save."],
            "This changes the date only. If the person needs a new or amended contract to sign, agree and prepare it separately."), "admin": _t(
            "You change the end date on the person's record:",
            ["Open {%s} and press **View** on the person." % ORG_USERS, "Under **Employment terms & work location**, press **Edit**, change **Contract end date** and save."],
            "This changes the date only. If the person needs a new or amended contract to sign, agree and prepare it separately."),
    }},
    {"key": "add_office", "match": r"\b(?:new|another|add|open\w*)\b.{0,25}\b(?:office|branch|location|site)\b", "not": r"\boffice\s+(?:hours|supplies|chair)\b", "roles": {
        "manager": _t("Zoiko HR doesn't have a screen for adding offices or branches yet. An organization admin manages the organization's details; "
                      "tell them the new address."),
        "hr_admin": _t("Zoiko HR doesn't have a screen for adding offices or branches yet.", [],
                       "What you can do now: enter the new place as the **Work location** when you create an offer in {%s}. If the office belongs to a "
                       "separate registered company, an organization admin adds that company in Legal Entities." % OFFERS),
        "admin": _t("Zoiko HR doesn't have a screen for adding offices or branches yet.", [],
                    "What you can do now: if the office belongs to a separate registered company, add that company in "
                    "{/organization-admin/legal-entities}. Otherwise, enter the new place as the **Work location** on each offer in {%s}." % OFFERS),
    }},
    {"key": "change_manager", "match": r"\bchang(?:e|ing)\b.{0,30}\bmanager\b|\breporting\s+(?:manager|line)\b|\b(?:report|reports)\s+to\s+(?:someone|a\s+different|another|a\s+new)\b",
     "not": r"\bwho\s+is\b|\bdepartment\b|\brole\b", "roles": {
        "employee": _t("You can't change a reporting manager yourself; an HR admin does it. Your current manager is shown in {/employee/profile}."),
        "manager": _t("Managers can't change who someone reports to; an HR admin does it on the employee's record. Give them the person's name, the new "
                      "manager and the start date."),
        "hr_admin": _t("You change it on the employee's record:", [_EDIT_EMPLOYEE_HR, "Choose the new **Reporting manager**, then save."],
                       "Both that list and the **Reporting manager** choices show only people with the Employee role, so a new manager may not be offered there."),
        "admin": _t("An HR admin changes the reporting manager, on the employee's record under View employees. Your **User Management** form doesn't "
                    "have that field yet. Give them the person's name and the new manager."),
    }},
    # ── from the live HR admin test: questions that were answered with the asker's own record, a bare count, or "no screen" ──
    {"key": "org_chart", "order": True, "match": r"\borg(?:ani[sz]ation(?:al)?)?\s*(?:chart|structure|hierarchy)\b|\breporting\s+(?:structure|hierarchy|tree)\b",
     "not": r"\bpolic", "roles": {
        "employee": _t("There's no organization chart in your menu. Your own department and manager are shown in {/employee/profile}."),
        "manager": _t("The reporting hierarchy is in {/zoiko-hr/employee-management/organization}, and the department structure is in "
                      "{/zoiko-hr/departments/structure}."),
        "hr_admin": _t("Open {/zoiko-hr/departments/structure}. It shows how the departments fit together and who heads each one."),
        "admin": _t("Open {/zoiko-hr/departments/structure}. It shows how the departments fit together and who heads each one."),
    }},
    {"key": "new_job_title", "match": r"\b(?:create|add|new|set\s*up)\b.{0,20}\b(?:job\s+titles?|designations?)\b", "roles": {
        "manager": _t("Managers can see job titles in {/zoiko-hr/designations/list}, but an HR admin or organization admin adds them."),
        "hr_admin": _t("Job titles are called designations. Open {/zoiko-hr/designations/list} and press **Add designation**, then fill it in and save."),
        "admin": _t("Job titles are called designations. Open {/zoiko-hr/designations/list} and press **Add designation**, then fill it in and save."),
    }},
    {"key": "create_quiz", "match": r"\b(?:create|add|make|set\s*up|new)\b.{0,20}\b(?:quiz(?:zes)?|assessments?|tests?)\b", "not": r"\bself[- ]assess", "roles": {
        "manager": _t("Managers can see quizzes in {/zoiko-hr/learning/assessments}, but an HR admin creates them."),
        "hr_admin": _t("Quizzes are called assessments. Open {/zoiko-hr/learning/assessments} and press **Add Assessment**."),
        "admin": _t("Quizzes are called assessments, and an HR admin creates them under Learning → Assessments in their own menu. You can manage the courses "
                    "in {/zoiko-hr/learning/courses}."),
    }},
    {"key": "certificates", "first": True, "match": r"\b(?:issue|add|create|give|record|award)\b.{0,25}\b(?:certificates?|certifications?)\b",
     "not": r"\b(?:experience|service|relieving|employment|verification|birth|marriage|medical)\b", "roles": {
        "manager": _t("An HR admin adds training certifications. Give them the person's name and the course."),
        "hr_admin": _t("For a training certification, open {/zoiko-hr/learning/certifications} and press **Add Certification**. For an experience or "
                       "employment letter, ask me \"Where do I create an experience letter?\"."),
        "admin": _t("An HR admin adds training certifications, under Learning → Certifications in their own menu. For an experience or employment letter, ask me "
                    "\"Where do I create an experience letter?\"."),
    }},
    {"key": "roster", "match": r"\b(?:make|publish|plan|prepare|build|do)\b.{0,20}\b(?:rosters?|rota|shift\s+(?:plan|schedule))\b", "roles": {
        "manager": _t("Open {/zoiko-hr/attendance/shifts} and choose the **Roster & notices** tab. You can publish a roster for your team there, and change "
                      "someone's shifts for given dates."),
        "hr_admin": _t("Open {/zoiko-hr/attendance/shifts} and choose the **Roster & notices** tab. You can publish a roster there, and change someone's "
                       "shifts for given dates. The shifts themselves are on the **Shifts** tab."),
        "admin": _t("Open {/zoiko-hr/attendance/shifts} and choose the **Roster & notices** tab. You can publish a roster there, and change someone's "
                    "shifts for given dates. The shifts themselves are on the **Shifts** tab."),
    }},
    {"key": "fix_attendance", "first": True,
     "match": r"\b(?:forgot|forgotten|missed|didn['’]?t)\b.{0,20}\b(?:clock|punch|check)(?:ed|ing)?[- ]?(?:in|out)\b|\b(?:fix|correct|edit|change)\b.{0,30}\b(?:attendance|clock[- ]?(?:in|out)|punch(?:es)?)\b",
     "roles": {
        "employee": _t("Open {%s} and fill in **Attendance correction** for that day. Your manager or HR approves it, and then your record changes." % MY_TIME),
        "manager": _t("The person sends a correction from ESS → Time Requests in their own menu. Then you approve it in {%s}. Managers can't edit the record "
                      "directly. For your own record, use {%s}." % (OT_QUEUE, MY_TIME)),
        "hr_admin": _t("You can correct it yourself: open {/zoiko-hr/attendance/daily}, find the person and day, and edit the record. If they send a "
                       "correction from ESS → Time Requests instead, approve it in {%s}." % OT_QUEUE),
        "admin": _t("You can correct it yourself: open {/zoiko-hr/attendance/daily}, find the person and day, and edit the record. If they send a "
                    "correction from ESS → Time Requests instead, approve it in {%s}." % OT_QUEUE),
    }},
    {"key": "attendance_import", "order": True, "first": True, "match": r"\b(?:import|upload)\w*\b.{0,25}\b(?:attendance|timesheets?)\b|\bbiometric\w*\b", "roles": {
        "employee": _t("There's no screen for that in Zoiko HR. Your own attendance is in {/employee/ess/attendance}."),
        "manager": _t("Zoiko HR doesn't have a screen for importing attendance from a file or connecting a biometric device yet. Your team's records are in "
                      "{/zoiko-hr/attendance/daily}."),
        "hr_admin": _t("Zoiko HR doesn't have a screen for importing attendance from a file or connecting a biometric device yet. You can add records one at a "
                       "time in {/zoiko-hr/attendance/daily}, with **Add Record**."),
        "admin": _t("Zoiko HR doesn't have a screen for importing attendance from a file or connecting a biometric device yet. You can add records one at a "
                    "time in {/zoiko-hr/attendance/daily}, with **Add Record**."),
    }},
    {"key": "asset_return", "first": True,
     "match": r"\b(?:get|collect|recover|return|take)\w*\b.{0,40}\b(?:laptops?|equipment|assets?|phones?|monitors?)\b.{0,30}\b(?:back|from|left|leaving|leaver)\b|\b(?:return|recover)\w*\b.{0,25}\b(?:laptops?|equipment|assets?)\b",
     "roles": {
        "employee": _t("Your assigned equipment is listed in {%s}. Hand it back to HR or IT, and they record the return." % MY_ASSETS),
        "manager": _t("HR records returned equipment. Collect the item if you've been asked to, then tell an HR admin; any clearance task given to you is in "
                      "{/employee/ess/offboarding-tasks}."),
        "hr_admin": _t("It depends on whether the person is leaving:",
                       ["Leaving or left: open {/zoiko-hr/offboarding/assets}, find the item and record it as **Returned**, **Damaged** or **Lost**.",
                        "Still working here: open {%s} and use the return action on the item's row." % ASSETS],
                       "An amount to recover is added to the final settlement as a deduction."),
        "admin": _t("It depends on whether the person is leaving:",
                    ["Leaving or left: open {/zoiko-hr/offboarding/assets}, find the item and record it as **Returned**, **Damaged** or **Lost**.",
                     "Still working here: open {%s} and use the return action on the item's row." % ASSETS],
                    "An amount to recover is added to the final settlement as a deduction."),
    }},
    {"key": "plan_headcount", "first": True, "match": r"\bplan\w*\b.{0,20}\bheadcount\b|\bheadcount\s+(?:plan\w*|budget|request)\b|\bheadcount\s+for\s+next\b", "roles": {
        "manager": _t("Managers can see planned headcount in {/zoiko-hr/workforce-planning/headcount}, but an HR admin adds or changes it. Send them the "
                      "department, the number of positions and the reason."),
        "hr_admin": _t("You plan headcount in Workforce Planning:",
                       ["Open {/zoiko-hr/workforce-planning/plans} and press **New Plan** for the year.",
                        "Open {/zoiko-hr/workforce-planning/headcount} and press **New Record** for each department, with its approved positions and cost."]),
        "admin": _t("An HR admin plans headcount, under Workforce Planning in their own menu. You can see the current headcount by department in {%s}." % DEPT_REPORT),
    }},
    {"key": "benefits", "match": r"\b(?:give|add|set\s*up|enrol\w*|manage|create)\b.{0,40}\b(?:health\s+insurance|insurance|benefits?|medical\s+cover)\b", "roles": {
        "manager": _t("Managers can't manage benefits in Zoiko HR; an HR admin does that."),
        "hr_admin": _t("You manage benefits in {/zoiko-hr/compensation/benefits}. Press **Add Benefit** to add one, such as health insurance."),
        "admin": _t("An HR admin manages benefits, under Compensation → Benefits in their own menu."),
    }},
    {"key": "onboarding_documents", "first": True,
     "match": r"\b(?:send|request|collect|approve|review)\b.{0,25}\b(?:onboarding|joining|new\s+(?:joiner|hire)(?:['’]?s)?)\s+(?:documents?|docs|paperwork)\b"
              r"|\b(?:send|request)\b.{0,20}\bdocuments?\b.{0,20}\b(?:new\s+(?:joiner|hire)|joiner)\b", "roles": {
        "employee": _t("HR sends and approves onboarding documents. Anything waiting for you is in {/employee/documents/to-action}."),
        "manager": _t("HR sends and approves onboarding documents; managers can't do that in Zoiko HR."),
        "hr_admin": _t("You handle a new hire's documents here:",
                       ["To ask for files such as ID proof: open {/zoiko-hr/onboarding/documents} and press **Request documents from a new hire**. They get "
                        "an email with a link to upload them.",
                        "To approve what they sent: open the same page and press **Approve** or **Reject** on each document.",
                        "To prepare company documents for them: open {/zoiko-hr/onboarding/new-hires}, choose the person and use **Generate onboarding "
                        "documents**."],
                       "To see who still has something open, use {/zoiko-hr/onboarding/checklists}."),
        "admin": _t("You handle a new hire's documents here:",
                    ["To ask for files such as ID proof: open {/zoiko-hr/onboarding/documents} and press **Request documents from a new hire**. They get "
                     "an email with a link to upload them.",
                     "To approve what they sent: open the same page and press **Approve** or **Reject** on each document.",
                     "To prepare company documents for them: open {/zoiko-hr/onboarding/new-hires}, choose the person and use **Generate onboarding "
                     "documents**."],
                    "To see who still has something open, use {/zoiko-hr/onboarding/checklists}."),
    }},
    {"key": "approve_documents", "match": r"\bwhere\b.{0,25}\bapprove\b.{0,15}\b(?:documents?|docs|files|uploads)\b", "not": r"\b(?:onboarding|new\s+hire|joiner|offers?)\b", "roles": {
        "manager": _t("HR admins and organization admins approve documents. Anything waiting for you is in {/employee/documents/to-action}."),
        "hr_admin": _t("Open {/zoiko-hr/documents/approvals}. For a new hire's documents, use {/zoiko-hr/onboarding/documents}. Nobody can decide on a document they "
                       "uploaded or that is about them."),
        "admin": _t("Open {/zoiko-hr/documents/approvals}. For a new hire's documents, use {/zoiko-hr/onboarding/documents}. Nobody can decide on a document they "
                    "uploaded or that is about them."),
    }},
    {"key": "bulk_employees", "first": True,
     "match": r"\b(?:bulk|mass|import|export|download)\b.{0,30}\b(?:employees?|staff|people|users)\b|\b(?:upload|add)\b.{0,20}\b(?:many|multiple|all)\b.{0,12}\b(?:employees?|staff|people|users)\b",
     "not": r"\b(?:headcount|payslips?|attendance|leave|report|documents?)\b", "roles": {
        "manager": _t("Only an HR admin or organization admin can import or export employees."),
        "hr_admin": _t("Open {%s} and choose **View employees**. There, **Import employees** adds many people from a file, and **Export CSV** downloads the list, "
                       "which opens in Excel. Download the template first, so the columns match." % HR_DASH, [], "That list shows only people with the Employee role."),
        "admin": _t("An HR admin does this on their View employees page, which has **Import employees** and **Export CSV**. In {%s} you can add people one at a "
                    "time with **Add User**." % ORG_USERS),
    }},
    {"key": "bank_details", "order": True, "first": True,
     "match": r"\b(?:someone|employee|her|his|their|\w+['’]?s)(?:['’]?s)?\s+bank\s+(?:details?|accounts?)\b.{0,60}\b(?:wrong|fix|change|update|correct)\b|\b(?:fix|change|update|correct)\b.{0,30}\b(?:someone|employee|her|his|their|\w+['’]s)(?:['’]?s)?\s+bank\b",
     "not": r"\bmy\s+(?:own\s+)?bank\b|\bapprove\b", "roles": {
        "employee": _t("Each person updates their own bank details. Yours are in {/employee/profile/bank-details}."),
        "manager": _t("Managers can't see or change someone's bank details. Ask the person to correct them in Profile → Bank Details, in their own menu."),
        "hr_admin": _t("Ask the person to correct them in Profile → Bank Details, in their own menu. If they can't, an organization admin can change them in their User "
                       "Management."),
        "admin": _t("Open {%s}, press **Edit** on the person and correct **Bank account number** and the bank code. The person can also do it in Profile → Bank "
                    "Details, in their own menu. Confirm any change with them by phone or in person first, because fake bank-change requests are a common fraud." % ORG_USERS),
    }},
    {"key": "travel_approval", "first": True, "match": r"\bapprov\w*\b.{0,30}\b(?:travel|trips?)\b|\b(?:travel|trips?)\b.{0,60}\bapprove\b", "not": r"\b(?:expenses?|claims?|who)\b", "roles": {
        "employee": _t("Your manager or HR approves trips. You can follow yours in {/employee/travel/approvals}."),
        "manager": _t("Open {/zoiko-hr/travel/approvals}, find the trip and press **Approve** or **Reject**."),
        "hr_admin": _t("Open {/zoiko-hr/travel/approvals}, find the trip and press **Approve** or **Reject**."),
        "admin": _t("Open {/zoiko-hr/travel/approvals}, find the trip and press **Approve** or **Reject**."),
    }},
    {"key": "company_logo", "match": r"\b(?:change|update|upload|add|set|replace)\b.{0,25}\blogo\b", "roles": {
        "manager": _t("An HR admin or organization admin changes the company logo, in My Organization."),
        "hr_admin": _t("Open {/hr-admin/my-organization} and upload the new file there. The logo appears at the top of every email and on offer documents."),
        "admin": _t("Open {/organization-admin/organization} and upload the new file there. The logo appears at the top of every email and on offer documents."),
    }},
    {"key": "delete_employee", "match": r"\b(?:delete|remove)\b.{0,20}\b(?:an?\s+|the\s+)?(?:employee|staff\s+member|person|user|someone)\b", "roles": {
        "manager": _t("Managers can't remove people. If someone is leaving, an HR admin or organization admin starts their exit."),
        "hr_admin": _t("It depends on why:",
                       ["Someone is leaving: start their exit in {%s}, so clearance and settlement are done and their record is kept." % EXIT_NEW,
                        "The account was added by mistake: open {%s}, find the person and choose **Deactivate**, which stops them signing in." % HR_USERS]),
        "admin": _t("It depends on why:",
                    ["Someone is leaving: start their exit in {%s}, so clearance and settlement are done and their record is kept." % EXIT_NEW,
                     "The account was added by mistake: open {%s} and choose **Deactivate** or **Archive** on the person." % ORG_USERS]),
    }},
    {"key": "death_in_service", "order": True, "first": True, "match": r"\b(?:employee|colleague|someone|staff\s+member|team\s+member|he|she)\b.{0,20}\b(?:died|passed\s+away|has\s+died|death)\b|\bdeath\s+in\s+service\b",
     "roles": {
        "manager": _t("I'm sorry. Contact an HR admin or organization admin straight away; they record it, stop access and settle what is owed to the family. Please let HR "
                      "make the first official contact with the family."),
        "hr_admin": _t("I'm sorry. In Zoiko HR, record it as an exit:",
                       ["Open {%s}, choose the person and the death in service type of exit. No notice period applies." % EXIT_NEW,
                        "In {%s}, open the case and press **Stop access now**." % EXIT_CASES,
                        "Follow the final settlement in {/zoiko-hr/offboarding/settlements}."],
                       "Payments to the family, insurance and any official reporting depend on local law, so check those with your legal or payroll adviser."),
        "admin": _t("I'm sorry. In Zoiko HR, record it as an exit:",
                    ["Open {%s}, choose the person and the death in service type of exit. No notice period applies." % EXIT_NEW,
                     "In {%s}, open the case and press **Stop access now**." % EXIT_CASES,
                     "Follow the final settlement in {/zoiko-hr/offboarding/settlements}."],
                    "Payments to the family, insurance and any official reporting depend on local law, so check those with your legal or payroll adviser."),
    }},
    {"key": "exit_settings", "match": r"\bset\b.{0,20}\bapprov\w*\b.{0,20}\b(?:exits?|resignations?|offboarding)\b|\bwho\s+approves\s+(?:exits?|resignations?)\b", "who": True, "first": True, "order": True, "roles": {
        "manager": _t("HR admins and organization admins decide who approves exits, in the offboarding settings."),
        "hr_admin": _t("Open {/zoiko-hr/offboarding/settings}. That page sets who decides resignations, and whether exits started by HR need a second person to approve them."),
        "admin": _t("Open {/zoiko-hr/offboarding/settings}. That page sets who decides resignations, and whether exits started by HR need a second person to approve them."),
    }},
    {"key": "copilot_voice", "match": r"\b(?:turn\s+on|enable|use|activate|switch\s+on)\b.{0,25}\b(?:voice|microphone|mic|read[- ]aloud|speech)\b", "roles": {
        "employee": _t("If your organization has turned voice on, you'll see the microphone next to the message box here. If you don't, an HR admin or organization admin "
                       "has to turn it on."),
        "manager": _t("If your organization has turned voice on, you'll see the microphone next to the message box here. If you don't, an HR admin or organization admin "
                      "has to turn it on."),
        "hr_admin": _t("Open {/hr-admin/assistant-knowledge} and go to the operational controls. Turn on speech input for the microphone and read aloud for spoken answers. "
                       "Both are off until you turn them on."),
        "admin": _t("Open {/hr-admin/assistant-knowledge} and go to the operational controls. Turn on speech input for the microphone and read aloud for spoken answers. "
                    "Both are off until you turn them on."),
    }},
    {"key": "offer_status", "match": r"\boffers?\b.{0,30}\b(?:declined|rejected|accepted|expired|pending|withdrawn)\b|\b(?:declined|rejected|accepted|expired|withdrawn)\s+offers?\b", "roles": {
        "manager": _t("Open {%s}. Its tabs show the offers by status, including accepted and declined ones." % OFFERS),
        "hr_admin": _t("Open {%s}. Its tabs show the offers by status, including accepted and declined ones." % OFFERS),
        "admin": _t("Open {%s}. Its tabs show the offers by status, including accepted and declined ones." % OFFERS),
    }},
    {"key": "integrations", "match": r"\b(?:integrat\w*|connect\w*|sync)\b.{0,30}\b(?:slack|teams|google|outlook|whatsapp|jira|zapier|quickbooks|tally|sap)\b", "roles": {
        "employee": _t("There's no screen in your menu for connecting other apps to Zoiko HR."),
        "manager": _t("There's no screen in your menu for connecting other apps to Zoiko HR."),
        "hr_admin": _t("There's no screen in your menu for connecting other apps to Zoiko HR yet. Zoiko support can tell you what's possible for your organization."),
        "admin": _t("There's no screen in your menu for connecting other apps to Zoiko HR yet. Zoiko support can tell you what's possible for your organization."),
    }},
    {"key": "rehire", "first": True,
     "match": r"\bre-?hir\w*\b|\b(?:bring|take|hire)\b.{0,30}\b(?:back|again)\b.{0,30}\b(?:left|resigned|ex-?employee|former)\b"
              r"|\b(?:bring|take|hire)\b.{0,20}\b(?:ex-?employee|former\s+(?:employee|staff|colleague))\b", "roles": {
        "employee": _t("An HR admin or organization admin brings former employees back; there's no screen for it in your menu."),
        "manager": _t("Managers can't bring a former employee back in Zoiko HR. Agree it with an HR admin; an organization admin then makes the old account active again."),
        "hr_admin": _t("If the person still has an old account here, don't add them again: the same email address is refused. Ask an organization admin to activate the "
                       "old account in User Management, which keeps their history.",
                       ["If the role needs approval first, create it in {%s}." % REQ,
                        "Once the account is active, check their job, manager and joining date: open {%s}, choose **View employees** and press **Edit**." % HR_DASH],
                       "If you add them with a different email address, they start as a new employee without their old history."),
        "admin": _t("Bring back their old account, so their history is kept:",
                    ["Open {%s} and find the person." % ORG_USERS,
                     "Press **Activate**. If the account is archived, press **Unarchive** first.",
                     "Press **Edit** and check their job, manager and joining date."],
                    "Adding them again with the same email address is refused."),
    }},
    {"key": "who_on_probation", "who": True, "order": True, "first": True, "policy": True,
     "match": r"\b(?:who|which\s+(?:employees|people|staff)|list)\b.{0,40}\bon\s+probation\b", "not": r"\b(?:approv\w*|decid\w*|leave|promot\w*)\b", "roles": {
        "employee": _t("You can't see who else is on probation. Your own reviews are in {%s}, under **Probation reviews**." % MY_PERF),
        "manager": _t("I can't list them in this chat. Open {/zoiko-hr/performance/probation}: your team's reviews are on the **Probation reviews** tab."),
        "hr_admin": _t("I can't list them in this chat. Open {/zoiko-hr/performance/probation}: the **Probation reviews** tab shows the people whose probation is being reviewed."),
        "admin": _t("I can't list them in this chat. Open {/zoiko-hr/performance/probation}: the **Probation reviews** tab shows the people whose probation is being reviewed."),
    }},
    {"key": "birthdays", "who": True, "order": True, "first": True,
     "match": r"\b(?:who(?:'?s|se)?|which|any|upcoming|list|show|team|employees?)\b.{0,30}\bbirthdays?\b|\bbirthdays?\b.{0,20}\b(?:today|tomorrow|this|next)\b",
     "not": r"\bmy\s+(?:own\s+)?birthday\b|\b(?:leave|holiday|off|polic\w*|gift|bonus)\b", "roles": {
        "employee": _t("I can't show other people's birthdays. Your own date of birth is in {/employee/profile}."),
        "manager": _t("I can't show birthdays, and there's no birthday list in your menu."),
        "hr_admin": _t("There's no birthday list yet. To see dates of birth, open {%s}, choose **View employees** and press **Export CSV**: the file has a date of birth "
                       "column you can sort." % HR_DASH, [], _LIST_LIMIT.split(". ")[0] + "."),
        "admin": _t("There's no birthday list yet. To see someone's date of birth, open {%s} and press **View** on the person." % ORG_USERS),
    }},
    {"key": "who_reports_to_whom", "who": True, "order": True, "first": True,
     "match": r"\bwho\s+reports\s+to\s+(?:whom|who)\b|\bwho\s+are\s+(?:all\s+)?(?:the\s+|our\s+)?managers\b"
              r"|\b(?:no|without|missing)\s+(?:an?\s+)?(?:reporting\s+)?managers?\b|\bmanagers?\s+(?:not\s+(?:set|assigned)|missing)\b", "roles": {
        "employee": _t("You can see your own manager in {/employee/profile}, but not everyone else's."),
        "manager": _t("Open {/zoiko-hr/employee-management/organization} to see who reports to whom."),
        "hr_admin": _t("I can't list this in the chat. Open {%s}, choose **View employees** and press **Export CSV**: the file has a reporting manager column, and it's empty for people without one. "
                       "To see who heads each department, open {/zoiko-hr/departments/structure}." % HR_DASH),
        "admin": _t("I can't list this in the chat. Open {%s}: each person's **Role** is there, and **Edit** shows their manager. To see who heads each department, "
                    "open {/zoiko-hr/departments/structure}." % ORG_USERS),
    }},
    {"key": "pending_leave_requests", "order": True, "first": True, "who": True,
     "match": r"\b(?:show|list|see|view|any|how\s+many|what|which)\b.{0,25}\b(?:pending|waiting|open)\s+(?:leaves?|time\s+off)(?:\s+requests?)?\b"
              r"|\bleave\s+requests?\b.{0,25}\b(?:pending|waiting)\b", "not": r"\bmy\s+(?!team)|\b(?:approve|reject|accept)\b", "policy": True, "roles": {
        "employee": _t("You can only see your own requests. They're in {/employee/leaves/history}."),
        "manager": _t("Open {/zoiko-hr/leave/requests} and set the status filter to **Pending**. It shows your team's requests, and you can decide them there."),
        "hr_admin": _t("Open {/zoiko-hr/leave/requests} and set the status filter to **Pending**. You can approve or reject each one there."),
        "admin": _t("Open {/zoiko-hr/leave/requests} and set the status filter to **Pending**. You can approve or reject each one there."),
    }},
    {"key": "recruitment_figures", "order": True, "first": True, "policy": True, "who": True,
     "match": r"\b(?:how\s+many|number\s+of|count\s+of|list|show)\b.{0,25}\b(?:open\s+(?:positions?|jobs?|roles|requisitions?)|openings|vacanc\w+|candidates?|applicants?)\b",
     "roles": {
        "employee": _t("Hiring figures are only for managers, HR admins and organization admins."),
        "manager": _t("I can't give that figure in the chat. Open {/zoiko-hr/recruitment}: it shows open requisitions by department and candidates at each stage."),
        "hr_admin": _t("I can't give that figure in the chat. Open {/zoiko-hr/recruitment}: it shows open requisitions by department and candidates at each stage. "
                       "Click a stage to see the candidates in it."),
        "admin": _t("I can't give that figure in the chat. Open {/zoiko-hr/recruitment}: it shows open requisitions by department and candidates at each stage. "
                    "Click a stage to see the candidates in it."),
    }},
    {"key": "adjust_leave_balance", "first": True, "order": True,
     "match": r"\b(?:change|adjust|update|edit|correct|fix|increase|reduce|add|set)\b.{0,30}\bleaves?\s+balances?\b|\bleaves?\s+balances?\b.{0,20}\b(?:is\s+)?(?:wrong|incorrect)\b",
     "roles": {
        "employee": _t("You can't change a leave balance yourself. If yours looks wrong, compare it with your requests in {/employee/leaves/history}, then ask HR to check it."),
        "manager": _t("Managers can't change leave balances. Ask an HR admin to check it."),
        "hr_admin": _t("There's no screen to change one person's leave balance by hand yet. The yearly days come from your leave policy: in {/zoiko-hr/leave/policy} you can "
                       "change the days for a leave type and update this year's balances, but that changes them for every employee."),
        "admin": _t("There's no screen to change one person's leave balance by hand yet. The yearly days come from your leave policy: in {/zoiko-hr/leave/policy} you can "
                    "change the days for a leave type and update this year's balances, but that changes them for every employee."),
    }},
    {"key": "policy_acknowledgement", "first": True, "policy": True,
     "match": r"\b(?:make|get|ask|have|track|see|check|send|collect|request)\b.{0,60}\b(?:acknowledg\w*|read\s+confirmations?|confirm\w*\s+(?:they|that\s+they)\b.{0,15}\bread)\b",
     "not": r"\bi\s+(?:have\s+to\s+)?acknowledge\b", "roles": {
        "employee": _t("Policies waiting for you to confirm are in {/employee/documents/policies}. HR decides which ones need it."),
        "manager": _t("An HR admin or organization admin asks people to confirm a policy, when they upload it."),
        "hr_admin": _t("You ask for it when you upload the policy:",
                       ["Open {/zoiko-hr/documents/company-documents}, choose the category and start the upload.",
                        "Tick **People must confirm “I have read this”**, then upload and publish the file.",
                        "To see who has confirmed, open **Read confirmations** in the file's actions menu."]),
        "admin": _t("You ask for it when you upload the policy:",
                    ["Open {/zoiko-hr/documents/company-documents}, choose the category and start the upload.",
                     "Tick **People must confirm “I have read this”**, then upload and publish the file.",
                     "To see who has confirmed, open **Read confirmations** in the file's actions menu."]),
    }},
    {"key": "give_feedback", "match": r"\b(?:give|add|write|record|leave)\b.{0,25}\b(?:performance\s+)?feedback\b",
     "not": r"\b(?:interview|candidate|zoiko|app|product|exit)\b", "roles": {
        "manager": _t("Open {/zoiko-hr/performance/reviews}, choose the **Feedback & one-off reviews** tab, go to the feedback list and press **Give Feedback**."),
        "hr_admin": _t("Open {/zoiko-hr/performance/reviews}, choose the **Feedback & one-off reviews** tab, go to the feedback list and press **Give Feedback**."),
        "admin": _t("Open {/zoiko-hr/performance/reviews}, choose the **Feedback & one-off reviews** tab, go to the feedback list and press **Give Feedback**."),
    }},
    {"key": "manager_rights", "who": True, "order": True, "first": True,
     "match": r"\bwhat\s+(?:can|do)\s+(?:a\s+|the\s+)?managers?\s+(?:do|see|access)\b|\bmanagers?['’]?s?\s+(?:permissions?|access|rights)\b", "roles": {
        r: _t("Managers look after their own team. They can:",
              ["Approve or reject the team's leave, attendance requests, trips and expense claims.",
               "Set goals, assess appraisals and review probation.",
               "Recommend promotions, pay increases and improvement plans."],
              "They can't change employee records, pay or settings, or see exit interview answers. HR admins and organization admins do those.")
        for r in ("employee", "manager", "hr_admin", "admin")}},
    {"key": "chat_privacy", "who": True, "order": True, "first": True, "policy": True,
     "match": r"\b(?:are|is)\s+(?:my|our|this|these|the)\s+(?:chats?|conversations?|messages?|questions?)\s+(?:private|confidential|secure|safe|visible|recorded|saved)\b"
              r"|\bwho\s+can\s+(?:see|read)\s+(?:my|our|this|these)\s+(?:chats?|conversations?|messages?|questions?)\b|\b(?:can|does|will)\s+(?:my\s+(?:manager|boss)|hr|admins?)\s+(?:see|read)\s+(?:my|this|these)\s+(?:chats?|conversations?|messages?)\b"
              r"|\bwhat\s+data\s+(?:do|does|are)\s+(?:you|copilot|the\s+(?:copilot|assistant))\s+(?:store|keep|collect|save|storing)\b", "roles": {
        r: _t("Your Copilot chats are saved so you can reopen them, and only you can open them here: managers and HR have no screen for reading them. "
              + ("A case you send through Talk to HR does go to HR." if r in ("employee", "manager") else ""),
              [], "To write some answers, your question is sent to an AI service. You can download or remove your chats with **Export my data** and "
              "**Delete my data** in the Copilot.")
        for r in ("employee", "manager", "hr_admin", "admin")}},
    {"key": "ai_generated", "who": True, "order": True, "first": True,
     "match": r"\b(?:is|are|was)\s+(?:this|that|these|your|the)\s+(?:answers?|repl(?:y|ies)|responses?)?\s*(?:ai|written\s+by\s+ai|ai[- ]generated|generated\s+by\s+ai)\b|\bare\s+you\s+(?:an?\s+)?(?:ai|bot|robot|human|real\s+person)\b", "roles": {
        r: _t("I'm an AI assistant, not a person. Your own records and the steps for known tasks come straight from Zoiko HR; other answers are written by AI, "
              "so check anything important before you act on it.")
        for r in ("employee", "manager", "hr_admin", "admin")}},
    {"key": "grace_time", "first": True, "order": True, "match": r"\bgrace\b.{0,15}\b(?:time|period|minutes?)\b", "not": r"\b(?:leave|notice|payment|billing|plan)\b", "roles": {
        "employee": _t("Your shift's grace time is shown in {/employee/ess/attendance}. HR sets it."),
        "manager": _t("An HR admin or organization admin sets the grace time on each shift."),
        "hr_admin": _t("Grace time is set on the shift: open {/zoiko-hr/attendance/shifts}, choose the **Shifts** tab, edit the shift and change **Grace (minutes)**."),
        "admin": _t("Grace time is set on the shift: open {/zoiko-hr/attendance/shifts}, choose the **Shifts** tab, edit the shift and change **Grace (minutes)**."),
    }},
    {"key": "weekend_days", "first": True, "match": r"\b(?:set|change|choose|define|configure)\b.{0,25}\b(?:weekends?|week[- ]?offs?|weekly\s+offs?|working\s+days)\b", "roles": {
        "manager": _t("An HR admin or organization admin sets the working days."),
        "hr_admin": _t("There are two places:",
                       ["For the whole organization: **Working days** in {/zoiko-hr/leave/policy}, under **Working days and rules**, then apply it to the leave set-up.",
                        "For one shift: **Working days** when you edit the shift in {/zoiko-hr/attendance/shifts}, on the **Shifts** tab."]),
        "admin": _t("There are two places:",
                    ["For the whole organization: **Working days** in {/zoiko-hr/leave/policy}, under **Working days and rules**, then apply it to the leave set-up.",
                     "For one shift: **Working days** when you edit the shift in {/zoiko-hr/attendance/shifts}, on the **Shifts** tab."]),
    }},
    {"key": "export_attendance", "first": True, "order": True, "match": r"\b(?:export|download)\w*\b.{0,30}\battendance\b|\battendance\b.{0,20}\b(?:excel|csv)\b", "not": r"\b(?:import|upload)\w*\b|\bmy\b", "roles": {
        "employee": _t("There's no export in your menu. Your own records are in {/employee/ess/attendance}."),
        "manager": _t("Open {/zoiko-hr/attendance/analytics} and press **Export CSV** or the Excel button."),
        "hr_admin": _t("Open {/zoiko-hr/attendance/analytics} and press **Export CSV** or the Excel button."),
        "admin": _t("Open {/zoiko-hr/attendance/analytics} and press **Export CSV** or the Excel button."),
    }},
    {"key": "resend_invite", "first": True, "order": True,
     "match": r"\b(?:resend|re-send|send\s+again)\b.{0,30}\b(?:invit\w*|links?|log-?in|welcome|e?-?mails?)\b"
              r"|\b(?:did\s+not|didn['’]?t|not|never|hasn['’]?t)\s+(?:get|got|receiv\w+)\b.{0,25}\b(?:invit\w*|log-?in|welcome|onboarding)\b",
     "not": r"\boffers?\b|\bi\s+(?:did\s+not|didn['’]?t|never|have\s+not|haven['’]?t)\b", "roles": {
        "manager": _t("An HR admin or organization admin sends these emails again. Give them the person's name."),
        "hr_admin": _t("It depends on which email they're missing:",
                       ["The pre-onboarding link: open {/zoiko-hr/onboarding/new-hires}, find the person and choose **Resend pre-onboarding link**.",
                        "Their login: open {/hr-admin/settings}, find the person and press **Reset password**. Share the new temporary password with them securely."],
                       "Check the email address first, and ask them to look in spam."),
        "admin": _t("It depends on which email they're missing:",
                    ["The pre-onboarding link: open {/zoiko-hr/onboarding/new-hires}, find the person and choose **Resend pre-onboarding link**.",
                     "Their login: open {%s}, find the person and press **Reset password**. Share the new temporary password with them securely." % ORG_USERS],
                    "Check the email address first, and ask them to look in spam."),
    }},
    {"key": "candidate_to_employee", "first": True,
     "match": r"\b(?:convert|turn|move|make|change)\b.{0,25}\b(?:candidate|applicant)\b.{0,20}\b(?:employee|new\s+hire|onboarding|staff)\b|\bhire\s+(?:a|the|this)\s+(?:candidate|applicant)\b", "roles": {
        "manager": _t("An HR admin or organization admin does this by sending the candidate an offer."),
        "hr_admin": _t("You do it with an offer, not by converting the record:",
                       ["Open {%s}, press **New Offer** and choose the candidate." % OFFERS, "Send the offer to the candidate."],
                       "When they accept, they're marked as hired and their onboarding starts in {/zoiko-hr/onboarding/new-hires}. This only works if the offer is linked to the candidate."),
        "admin": _t("You do it with an offer, not by converting the record:",
                    ["Open {%s}, press **New Offer** and choose the candidate." % OFFERS, "Send the offer to the candidate."],
                    "When they accept, they're marked as hired and their onboarding starts in {/zoiko-hr/onboarding/new-hires}. This only works if the offer is linked to the candidate."),
    }},
    {"key": "own_mfa", "first": True, "match": r"\b(?:mfa|2fa|two[- ]factor|multi[- ]factor|authenticator)\b", "not": r"\bpolic", "roles": {
        r: _t("There's no screen for turning on two-factor sign-in for your account yet. You can change your password in {/employee/profile/settings}.")
        for r in ("employee", "manager")} | {r: _t("There's no screen for turning on two-factor sign-in in your organization yet.") for r in ("hr_admin", "admin")}},
    {"key": "profile_photo", "first": True, "match": r"\bprofile\s+(?:photo|picture|pic|image)\b|\bmy\s+(?:photo|picture|avatar)\b", "roles": {
        r: _t("Zoiko HR doesn't have a place to upload a profile photo yet.") for r in ("employee", "manager", "hr_admin", "admin")}},
    {"key": "approve_expenses", "first": True,
     "match": r"\b(?:approve|reject|refuse|decline)\b.{0,40}\b(?:expenses?|reimbursements?|expense\s+claims?|travel\s+claims?)\b",
     "not": r"\bmy\s+(?:own\s+)?(?:expenses?|claims?|reimbursements?)\b|\bwho\b", "roles": {
        "employee": _t("You can't approve expenses; a manager or HR does. You can submit and follow your own claims in {/employee/travel/expenses}."),
        "manager": _t("Open {/zoiko-hr/travel/expenses}, find the claim and press **Approve** or **Reject**. You decide your team's claims, never your own."),
        "hr_admin": _t("Open {/zoiko-hr/travel/expenses}, find the claim and press **Approve** or **Reject**. You can't decide your own claim."),
        "admin": _t("Open {/zoiko-hr/travel/expenses}, find the claim and press **Approve** or **Reject**. You can't decide your own claim."),
    }},
)

_NEVER = re.compile(r"(?!)")
for _task in TASKS:
    _task["match_re"] = re.compile(_task["match"], re.I)
    _task["not_re"] = re.compile(_task["not"], re.I) if _task.get("not") else _NEVER

# Pages in the manager's menu where only HR admins and organization admins can make changes: route -> (what they do there,
# an endpoint behind it that refuses managers).
VIEW_ONLY = {
    TEAM: ("add or edit employees", "PUT /hr/employee-management/employees/{employee_id}"),
    LIFE: ("record lifecycle changes", "POST /hr/employee-management/promote"),
    REQ: ("create or approve requisitions", "POST /hr/recruitment/requisitions"),
    CAND: ("add or move candidates", "POST /hr/recruitment/candidates"),
    INT: ("schedule interviews (the interviewer can submit their own scorecard)", "POST /hr/recruitment/interviews"),
    OFFERS: ("create or send offers", "POST /hr/recruitment/offers"),
    "/zoiko-hr/departments/list": ("add or edit departments", "POST /hr/departments"),
    "/zoiko-hr/designations/list": ("add, edit or assign designations", "POST /hr/designations"),
    "/zoiko-hr/learning/courses": ("add, edit or assign courses", "POST /hr/learning/courses"),
    "/zoiko-hr/learning/assessments": ("create or grade assessments", "POST /hr/learning/assessments"),
    "/zoiko-hr/attendance/daily": ("add or correct attendance records", "POST /hr/attendance/records"),
    "/zoiko-hr/attendance/shifts": ("create shifts or make standing assignments (a manager can publish a roster or change their team's shifts on the "
                                     "Roster & notices tab)", "POST /hr/attendance/shift-assignments"),
    "/zoiko-hr/attendance/holidays": ("add or edit holidays", "POST /hr/attendance/holidays"),
    "/zoiko-hr/travel/settings": ("change travel settings", "PUT /hr/travel/settings"),
    "/zoiko-hr/workforce-planning/plans": ("create or edit plans", "POST /hr/workforce/plans"),
    "/zoiko-hr/workforce-planning/headcount": ("add or edit headcount", "POST /hr/workforce/headcount"),
    "/zoiko-hr/workforce-planning/succession": ("add or edit succession plans", "POST /hr/workforce/succession"),
}

_BRIEFS = {
    "employee": "an EMPLOYEE. They manage only their own records (profile, leave, documents, learning, their own performance). "
                "They can't see or change other people's records. Their manager and HR are the right people for decisions about them.",
    "manager": "a MANAGER. They look after a team: they approve leave, attendance and travel for their direct reports, set goals, "
               "assess appraisals and probation, and recommend promotions, pay increases and improvement plans. They can't change "
               "employee records, pay or settings; HR admins and organization admins do. Never tell them to speak to a manager about "
               "their team: they ARE the manager.",
    "hr_admin": "an HR ADMIN. They ARE the HR team: they manage employee records, hiring, onboarding, exits, leave, attendance, "
                "performance and compensation. Never tell them to contact HR, 'Talk to HR' or ask a manager. Tell them how to do it. "
                "Only a few things belong to an organization admin (billing and plan, legal entities, approving salary revisions, giving someone the Manager or HR Admin role). In User Management an HR "
                "admin can only choose the Employee role: never say they can make someone a manager there.",
    "admin": "an ORGANIZATION ADMIN. They run the whole organization with the highest access in it: people, settings and billing. "
             "Never tell them to contact HR, 'Talk to HR', their manager or an administrator. Tell them how to do it, or, if the "
             "screen isn't in their menu, that an HR admin in their organization does it there.",
}


def role_of(employee) -> str:
    role = getattr(employee, "role", None)
    role = str(getattr(role, "value", role) or "employee").lower()
    return role if role in _BRIEFS else "employee"


def role_brief(role: str | None) -> str:
    return f"<user_role>\nThe person asking is {_BRIEFS.get(role or '', _BRIEFS['employee'])}\n</user_role>"


# ── matching a question to a task ───────────────────────────────────────────────────────────────────────────────────

# asks how or where to do it (or says they want to), not what the rule is
_ASKS_HOW = re.compile(
    r"^\s*(?:please\s+)?(?:add|create)\s+(?:an?\s+)?(?:new\s+)?(?:user|log-?in|account)s?\b|\bwants?\s+to\b|"
    r"\bwhere\b|\bhow\s+(?:do|can|should|would|could|to)\b|\b(?:what|which)\s+(?:page|screen|menu|steps?)\b"
    r"|\b(?:can|could|may|am)\s+(?:i|we)\b|\b(?:want|need|needs|would\s+like|have|['’]d\s+like)\s+to\b|\b(?:wanna|gotta|trying\s+to)\b|\bneeds?\s+(?:an?|some|new)\b|\bcan\s+(?:u|you)\b|\bhow\s*\??$|\bwhat\s+(?:now|next)\b|\bnow\s+what\b|\bwho\s+(?:do|can|should)\s+(?:i|we)\b|\bis\s+there\s+(?:a|an|any)\b"
    r"|\bwhat\s+(?:can|should|do)\s+i\s+do\b|^\s*(?:open|show\s+me|take\s+me\s+to|find)\b", re.I)
_RULE = re.compile(r"\bpolic(?:y|ies)\b|\bhow\s+(?:many|much|long|often)\b|\bentitle\w*|\beligib\w*|\blaw(?:s|ful)?\b|\blegal\w*|\bcriteria\b"
                   r"|\bduring\s+(?:my\s+|the\s+)?probation\b|\bwhile\s+on\s+probation\b|\bon\s+probation\b|\breports?\b.{0,20}\bharass", re.I)
_BARE = re.compile(r"^\W*(?:the\s+|my\s+|our\s+)?([a-z][a-z\- ]{2,30}?)\W*$", re.I)
# "My own …": the person asks for themselves, whatever their role
_OWN = re.compile(r"\bmyself\b|\bmy\s+(?:own|next|probation|appraisals?|performance|promotion|salary|pay|raise|bonus|transfer|self)\b"
                  r"|\b(?:get|be|getting|being)\s+(?:promoted|transferred|a\s+(?:raise|promotion|bonus|transfer))\b"
                  r"|\b(?:ask\s+for|request)\s+(?:a|my)\s+(?:raise|promotion|bonus|transfer)\b"
                  r"|\bmy\s+(?:resignation|notice(?:\s+period)?|overtime|laptop|equipment|assets?)\b|\bi\s+(?:(?:want|need|would\s+like|have|plan)\s+to\s+)?(?:resign|quit)\b"
                  r"|\bi\s+need\s+an?\s+(?:new\s+)?(?:laptop|computer|monitor|phone|keyboard|headset)\b|\brequest\s+(?:over\s?time|an?\s+(?:asset|laptop))\b"
                  r"|\bmy\s+(?!team|people|staff|reports|employees?)\w+\s+(?:promotion|raise)\b", re.I)


def tasks_in(text: str) -> list[dict]:
    text = text or ""
    return [t for t in TASKS if t["match_re"].search(text) and not t["not_re"].search(text)]


# "How do I resign?" is about the person's own notice and rights: the policy answer covers it, with the My Exit steps in its facts
_OWN_RESIGNATION = re.compile(r"\b(?:do|can|should|could|if)\s+i\s+(?:resign|quit)\b|\bmy\s+(?:notice|resignation)\b", re.I)


def asks(text: str) -> bool:
    """The question is how or where to do one of the known tasks: product help, not a policy question."""
    text = text or ""
    if _OWN_RESIGNATION.search(text):
        return False
    found = tasks_in(text)
    if not found or (_RULE.search(text) and not all(t.get("policy") for t in found)):
        return False
    return (any(t.get("order") for t in found) or bool(_ASKS_HOW.search(text) or _ASKS_HOW_ELSEWHERE.search(text))
            or bool(_BARE.match(text) and len(text.split()) <= 2))


def asks_first(text: str) -> bool:
    """A task whose words also belong to another intent ("export a headcount report", "she resigned, what do I do"): the
    task is meant, so it is decided before the reports and personal records."""
    return any(t.get("first") for t in tasks_in(text)) and asks(text)


# asks for people, dates or a list ("who was recommended for a bonus?"), so the fixed steps may not be the answer: the model
# answers those from the same verified facts
_ASKS_WHO = re.compile(r"(?:^\W*|\b(?:see|know|show\s+me|tell\s+me|find(?:\s+out)?|check|list)\s+)(?:who|whom|when|why)\b"
                       r"|\b(?:which\s+(?:people|employees|one)|status\s+of|history|list\s+of|past|previous)\b", re.I)


def fits_fixed_steps(text: str) -> bool:
    return len((text or "").split()) <= 30 and (not _ASKS_WHO.search(text or "") or any(t.get("who") for t in tasks_in(text)))


_ABOUT_ANOTHER = re.compile(r"\b(?:he|she|they|him|her|them|his|their|someone|my\s+(?:team|people|staff|reports?|reportees?|employees?))\b", re.I)
_FIRST_PERSON = re.compile(r"\b(?:myself|for\s+me|my\s+own|(?:do|can|could|would|should|will|am)\s+i\s+(?:get|be|resign|quit|ask|request))\b", re.I)


def _view_role(text: str, role: str) -> str:
    """A manager asking about their OWN promotion or pay gets the self-service answer (their menu has those pages)."""
    if role != "manager" or any(t.get("self") for t in tasks_in(text)):      # `self`: already answers for the asker's own case
        return role
    if _ABOUT_ANOTHER.search(text or "") and not _FIRST_PERSON.search(text or ""):      # "how would she get a transfer": theirs, not the asker's
        return role
    return "employee" if _OWN.search(text or "") else role


def _path(href: str) -> str:
    screen = next(s for s in platform_guide.screens() if s["href"] == href)
    label = platform_guide._label(screen)
    # several menus have a "Dashboard": say whose
    return f"{screen['section'].title().replace('Hr ', 'HR ')} → {label}" if label == "Dashboard" else label


def _fill(text: str) -> str:
    return re.sub(r"\{(/[^}]+)\}", lambda m: f"**{_path(m.group(1))}**", text)


def routes(entry: dict) -> list[str]:
    return re.findall(r"\{(/[^}]+)\}", " ".join([entry["lead"], *entry["steps"], entry["note"]]))


def entry_for(text: str, role: str) -> dict | None:
    """The one task the question is about, for this role; None when none or several match."""
    found = [e for e in (t["roles"].get(_view_role(text, role)) for t in tasks_in(text)) if e]
    return found[0] if len(found) == 1 else None


def render(entry: dict, plan_states: dict | None = None) -> str:
    parts = [_fill(entry["lead"])]
    if entry["steps"]:
        parts.append("\n".join(f"{i}. {_fill(s)}" for i, s in enumerate(entry["steps"], 1)))
    if entry["note"]:
        parts.append(_fill(entry["note"]))
    missing = [s for s in platform_guide.screens() if s["href"] in routes(entry) and platform_guide.plan_note(s, plan_states)]
    if missing:
        plan = plan_states[missing[0]["plan_feature"]]
        names = " and ".join(dict.fromkeys(f"**{platform_guide._label(s)}**" for s in missing))
        parts.append(f"Your organization's plan doesn't include {names} at the moment"
                     + (f"; it's available on the {plan} plan" if plan else "")
                     + ". An organization admin can upgrade under Billing & Plan.")
    return "\n\n".join(parts)


def button(entry: dict) -> dict | None:
    hrefs = routes(entry)
    screen = next((s for s in platform_guide.screens() if hrefs and s["href"] == hrefs[0]), None)
    return platform_guide.open_button(screen) if screen else None


def facts(text: str, role: str, everything: bool = False) -> str:
    """Verified facts for the answer prompt: the tasks the question matches, for this role. With `everything`, all of the
    role's tasks (matches first), so an unusual wording the patterns miss still meets the right facts."""
    view = _view_role(text, role)
    found = tasks_in(text)
    rest = [t for t in TASKS if t not in found] if everything else []
    blocks = [f"- {t['key'].replace('_', ' ')}: " + render(t["roles"][view]).replace("\n\n", " ").replace("\n", " ")
              for t in found + rest if view in t["roles"]]
    return "<verified_tasks>\n" + "\n".join(blocks) + "\n</verified_tasks>" if blocks else ""


_ABOUT_SOMEONE = re.compile(r"\bhow\b|\b(?:my|our)\s+(?:team|people|guys|reports)\b|\b(?:one|some)\s+of\s+my\b|\bsomeone\b|\b(?:he|she|him|her)\b", re.I)


# law and health decide these, not a menu: never answered with product steps alone
_DELICATE = re.compile(r"\b(?:sick|ill|pregnan\w*|maternity|disab\w*|injur\w*|harass\w*|discriminat\w*|complain\w*|bully\w*|religio\w*|legal\w*|law)\b", re.I)


# "Where do I …" / "How do I …" in other common languages: the patterns above are English, the model reads any language
_ASKS_HOW_ELSEWHERE = re.compile(r"\b(?:d[oó]nde|c[oó]mo\s+(?:puedo|apruebo|hago|se)|où|comment\s+(?:puis|faire|je)|wo\s+(?:kann|finde)|wie\s+(?:kann|mache)"
                                 r"|onde|como\s+(?:posso|fa[cç]o|eu)|kaise|kahan|kaha)\b|कैसे|कहाँ|कहां", re.I)


def asks_in_another_language(text: str) -> bool:
    """"¿Dónde apruebo las vacaciones?": a how/where question about the product that the English patterns can't read."""
    return bool(_ASKS_HOW_ELSEWHERE.search(text or "")) and not re.search(r"\bpol[ií]ti|\bpolic|\bley\b|\bloi\b|नीति", text, re.I) and not _DELICATE.search(text)


def is_product_task(text: str) -> bool:
    """"How do I …" about using the product, for when no company policy covers it: answered from the real screens."""
    text = text or ""
    return bool(_ASKS_HOW.search(text) or _ASKS_HOW_ELSEWHERE.search(text)) and not (_RULE.search(text) or _DELICATE.search(text) or _OWN_RESIGNATION.search(text))


def wants_action(text: str) -> bool:
    """About getting something done or about someone else, rather than what a rule says."""
    return bool(_ASKS_HOW.search(text or "") or _ABOUT_SOMEONE.search(text or ""))


_CHANGES = re.compile(r"\b(?:add|create|edit|change|update|delete|remove|schedule|assign|approve|post|open\s+a|set\s*up|send|make|raise|grade|import)\b", re.I)


def view_only_note(text: str, screen: dict, role: str) -> str:
    """For a manager asking to CHANGE something on a page they can only view."""
    entry = VIEW_ONLY.get(screen["href"]) if role == "manager" else None
    if not entry or not _CHANGES.search(text or ""):
        return ""
    return f" As a manager you can view it; an HR admin or organization admin can {entry[0]}."


# ── referrals that make no sense for this role ──────────────────────────────────────────────────────────────────────

_ASK = (r"(?:talk|speak|reach\s+out|ask|contact|check|consult|discuss|get\s+in\s+touch|refer|go|raise|work|confirm|choose|use|select|click|try)")
_TO_HR = re.compile(rf"\b{_ASK}\b[^.!?\n]{{0,60}}(?:(?<!Zoiko )\bHR\b(?!\s+admin)(?!\s*→)|['‘\"“]?Talk to HR|human\s+resources)", re.I)
_TO_MANAGER = re.compile(rf"\b{_ASK}\b[^.!?\n]{{0,60}}\byour\s+(?:own\s+|line\s+|direct\s+|reporting\s+)?(?:manager|supervisor)\b", re.I)
_TO_ADMIN = re.compile(rf"\b{_ASK}\b[^.!?\n]{{0,60}}\byour\s+(?:organi[sz]ation(?:'s)?\s+)?(?:admin|administrator)\b", re.I)
# "Employees should contact HR" is a rule about other people, not a referral of the asker
_OTHERS = re.compile(r"\b(?:employees?|staff|workers?|they|them|colleagues?|team\s+members?|(?:the|a|any)\s+(?:person|manager|individual))\b"
                     r"[^.!?\n]{0,40}\b(?:should|must|can|may|need|needs|to|are|will|would|usually)\b", re.I)
_SENTENCE = re.compile(r"(?<=[.!?])\s+(?=[A-Z'‘\"“*])")


def fix_referral(text: str | None, role: str, question: str = "") -> str | None:
    """Drops sentences that send the asker to themselves: a manager to "your manager" (unless they ask about their own
    matters), an HR admin to HR, an organization admin to HR, a manager or an admin. If nothing would be left, says what
    the role can do instead."""
    if not text or role == "employee" or (role == "manager" and _OWN.search(question)):
        return text
    wrong = {"manager": (_TO_MANAGER,), "hr_admin": (_TO_HR, _TO_MANAGER), "admin": (_TO_HR, _TO_MANAGER, _TO_ADMIN)}[role]
    lines, changed = [], False
    for line in text.split("\n"):
        sentences = _SENTENCE.split(line)
        kept = [s for s in sentences if "→" in s or _OTHERS.search(s) or not any(p.search(s) for p in wrong)]
        if len(kept) == len(sentences):
            lines.append(line)
            continue
        changed = True
        if kept:
            lines.append(" ".join(kept))
    if not changed:
        return text
    out = re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()
    return out or ("I couldn't find a Zoiko HR screen for that. Tell me the task you want to finish, and I'll show you the "
                   "closest screens in your menu.")
