"""
The assistant answers people tasks for the role that asks (role_tasks.py).

An organization admin who asked "Where do I find promotions?" was told promotions aren't managed in Zoiko HR and to talk to
HR or their manager. These tests hold every task answer to the product itself (routes, menus, buttons, permissions) and
check that nobody is sent to the person they already are.
"""
import re
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.modules.assistant import orchestration_service as orch, platform_guide, role_tasks as rt

ROLES = ("employee", "manager", "hr_admin", "admin")
FRONTEND = Path(__file__).resolve().parents[2] / "frontend" / "src"
SCREENS = {s["href"]: s for s in platform_guide.screens()}
ENTRIES = [(t["key"], role, e) for t in rt.TASKS for role, e in t["roles"].items()]
IDS = [f"{k}-{r}" for k, r, _ in ENTRIES]


@pytest.fixture(scope="module")
def frontend_text():
    skip = ("assistant", "__tests__")
    files = [f for ext in ("*.jsx", "*.js") for f in FRONTEND.rglob(ext) if f.name == "AssistantMenu.jsx" or not any(p in f.parts for p in skip)]
    return "\n".join(f.read_text(encoding="utf-8") for f in files)


@pytest.mark.parametrize("key,role,entry", ENTRIES, ids=IDS)
def test_every_screen_named_is_in_that_roles_menu(key, role, entry):
    for href in rt.routes(entry):
        assert href in SCREENS, f"{href} is not a screen"
        assert role in SCREENS[href]["roles"], f"{href} is not in the {role} menu"


@pytest.mark.parametrize("key,role,entry", ENTRIES, ids=IDS)
def test_every_button_named_exists_in_the_product(key, role, entry, frontend_text):
    raw = " ".join([entry["lead"], *entry["steps"], entry["note"]])
    for label in re.findall(r"\*\*([^*{]+)\*\*", raw):
        assert re.search(r"""[>"'`\s]""" + re.escape(label) + r"""\s*(?:[<"'`{(:*]|$)""", frontend_text, re.M), f"no “{label}” in the frontend"


@pytest.mark.parametrize("key,role,entry", ENTRIES, ids=IDS)
def test_no_role_is_sent_to_itself(key, role, entry):
    text = rt.render(entry)
    assert "{" not in text
    assert rt.fix_referral(text, role) == text


def test_every_task_covers_managers_hr_and_admins():
    for task in rt.TASKS:
        assert {"manager", "hr_admin", "admin"} <= set(task["roles"]), task["key"]


def test_view_only_pages_really_refuse_managers():
    from app.main import app
    from app.core.dependencies import get_current_admin

    def needs_admin(dependant):
        return any(d.call is get_current_admin or needs_admin(d) for d in dependant.dependencies)

    def walk(routes, prefix=""):
        # newer FastAPI keeps an included router as a nested object instead of copying its routes into the app
        for r in routes:
            inner = getattr(r, "original_router", None)
            if inner is not None:
                yield from walk(inner.routes, prefix + (getattr(getattr(r, "include_context", None), "prefix", "") or ""))
            elif hasattr(r, "dependant"):
                yield prefix + r.path, r
    guarded = {f"{m} {path}" for path, r in walk(app.routes) if needs_admin(r.dependant) for m in r.methods}
    assert guarded, "no admin-only route found: the walk above no longer matches FastAPI's route objects"
    for href, (_, endpoint) in rt.VIEW_ONLY.items():
        assert "manager" in SCREENS[href]["roles"], href
        assert endpoint in guarded, f"{endpoint} no longer needs an admin: managers may be able to do this now"


# ── the questions people type ───────────────────────────────────────────────────────────────────────────────────────

QUESTIONS = {
    "promotion": ["Where do I find promotions", "Where do I find promotions?", "How do I promote an employee?", "Can I promote someone in my team?",
                  "where can i manage promotions", "riya nailed it this year, how do i get her to the next level", "she deserves it, i want to bump her up to senior engineer. what do i do",
                  "wanna make him a senior, how", "I want to promote a team member", "promotions"],
    "transfer": ["one of my people wants to move to the finance team", "How do I transfer an employee to another department?", "Move someone to a different team, how?"],
    "salary_change": ["How do I give someone a raise?", "Where do I do a salary increase?"],
    "probation": ["Where do I confirm someone's probation?", "How do I extend probation?"],
    "improvement_plan": ["how do i start an improvement plan", "How do I start a performance improvement plan?"],
    "appraisal": ["Where are appraisals?", "How do I start a review cycle?"],
    "end_employment": ["how do i let someone go", "How do I terminate an employee?", "How do I offboard an employee?"],
    "hiring": ["How do I create a job requisition?", "Where do I post a vacancy?"],
    "interviews": ["Where do I schedule interviews?"],
    "assign_training": ["How do I assign training to my team?"],
    "shifts": ["How do I assign a shift?"],
    "warning": ["Where do I give an employee a written warning?", "Where do I record a warning for someone in my team?"],
    "run_payroll": ["Where do I run payroll?"],
    "letters": ["Where do I create an experience letter for an employee?"],
    "team_salaries": ["Can I see my team's salaries?"],
    "working_hours": ["How do I change someone's working hours?"],
    "system_access": ["add new user", "How do I give an employee access to the system?"],
    "leave_types": ["How do I set up a new leave type?"],
    "lateness": ["What can I do about an employee who is always late?"],
    "contracts": ["Where do I find employee contracts?"],
    # informal wording and orders, as people really type them
    "demotion": ["need to demote sm1 in my team, how", "Demote an employee"],
    "make_manager": ["how can i make rahul a manager in the system", "How do I give someone the HR admin role?"],
    "reset_password": ["one of my guys forgot his pasword and cant login, can u reset it", "reset Priya's password"],
    "block_access": ["sara left yesterday, block her login asap", "How do I deactivate an employee's account?"],
    "overtime": ["My team worked late all weekend for the release and I want to make sure they get paid extra for it. Where do I sign that off?",
                 "How do I approve overtime for my team?"],
    "billing": ["what plan are we on, where do i see it", "our card expired where do i update payment for zoiko", "How do I upgrade our plan?"],
    "team_payslips": ["where can i downlod payslips for my team"],
    "headcount_report": ["i need a headcount report for the board by tommorow, can i export it", "Where do I export a headcount report?"],
    "offers": ["Where do I create an offer?", "Where do I find offer letters?"],
    "resignation": ["one of my team is resigning, what now", "One of my team just told me he is resigning. what should i do now", "My team member wants to quit, what do I do?"],
    "equipment": ["new joiner needs a laptop, who do i ask", "How do I assign a laptop to an employee?"],
    "company_policies": ["where r the company policies", "i want to upload our new remote work policy so everyone can read it"],
    "add_holiday": ["add diwali as a holiday", "How do I add a holiday?"],
    "approve_leave": ["can u approve ravis leave", "ravi applied for leave last week and its still pending, where do i ok it"],
    "who_is_on_leave": ["i need to see who is on leave tomorrow", "who is off today?"],
    "interview_feedback": ["how do i give feedback on an interview i did"],
    "change_manager": ["where do i change someones manager", "Where do I change someone's reporting manager?"],
    "own_leave_approval": ["who approves my own leave", "can I approve my own leave?"],
    "extend_contract": ["tom's contract ends next month, how do we keep him on longer", "How do I extend a contract?"],
    "add_office": ["we are opening a new office, where do i add it"],
    # from the live HR admin test of 31 December
    "org_chart": ["where is the org chart"],
    "new_job_title": ["how do i create a new job title"],
    "create_quiz": ["where do i create a quiz"],
    "certificates": ["how do i issue a certificate"],
    "roster": ["how do i make a roster for next week"],
    "fix_attendance": ["someone forgot to clock out, how do i fix it"],
    "attendance_import": ["how do i import attendance from excel", "does zoiko hr do biometric attendance"],
    "asset_return": ["how do i get the laptop back from someone who left"],
    "plan_headcount": ["how do i plan headcount for next year"],
    "benefits": ["how do i give someone health insurance"],
    "onboarding_documents": ["how do i send onboarding documents to a new joiner"],
    "approve_documents": ["where do i approve documents"],
    "bulk_employees": ["how do i bulk upload employees", "how do i export all employees to excel"],
    "bank_details": ["someone's bank details are wrong where do i fix it"],
    "travel_approval": ["how do i approve travel requests", "someone in my team submitted a trip to dubai where do i approve it"],
    "company_logo": ["how do i change our company logo"],
    "delete_employee": ["how do i delete an employee"],
    "death_in_service": ["an employee died, what do i do in the system"],
    "exit_settings": ["how do i set approval for exits"],
    "copilot_voice": ["how do i turn on voice for the copilot"],
    "offer_status": ["where can i see offers that were declined"],
    "integrations": ["can i connect zoiko hr to slack"],
    "edit_employee": ["where do i change priyas phone number", "How do I update an employee's details?"],
}


def _ask(text, role, monkeypatch):
    """The turn the user gets, up to (not including) any model call."""
    out = {}
    monkeypatch.setattr(orch, "_finalize", lambda db, turn, answer, kind, state, **kw: out.update(
        answer=answer, kind=kind, state=state, buttons=kw.get("next_actions") or []) or out)
    monkeypatch.setattr(orch, "_unavailable_plan_features", lambda *a: {})
    monkeypatch.setattr(orch.guardrails, "is_generation_enabled", lambda *a, **k: False)
    turn = SimpleNamespace(user_input_text=text, organization_id=1, page_route=None)
    orch._answer_navigation_help(None, turn, SimpleNamespace(role=role, id=1))
    return out


@pytest.mark.parametrize("role", ROLES)
@pytest.mark.parametrize("key,text", [(k, q) for k, qs in QUESTIONS.items() for q in qs])
def test_each_role_gets_its_own_steps(key, text, role, monkeypatch):
    assert orch.classify_intent(text) == "navigation_help"
    assert orch._restricted_category(text) is None
    entry = next(t for t in rt.TASKS if t["key"] == key)["roles"].get(role)
    if entry is None:
        return
    out = _ask(text, role, monkeypatch)
    assert out["answer"] == rt.render(entry)
    assert out["state"].value == "supported"
    for b in out["buttons"]:
        assert role in SCREENS[b["route"]]["roles"]


def test_the_reported_question(monkeypatch):
    for role in ("manager", "hr_admin", "admin"):
        answer = _ask("Where do I find promotions", role, monkeypatch)["answer"]
        assert "Reviews & Appraisals" in answer and "yet" in answer
        assert not re.search(r"talk to hr|your (hr team|manager)|aren't managed", answer, re.I)


def test_a_question_about_who_is_not_answered_with_fixed_steps():
    assert not rt.fits_fixed_steps("Where can I see who was recommended for a bonus?")
    assert rt.fits_fixed_steps("Where do I find promotions")


def test_saying_who_does_the_task_is_an_answer():
    assert orch._ROLE_DOES_IT_RE.search("Plan changes are managed by an organization admin in Billing & Plan.")


def test_policy_questions_stay_policy_questions():
    for text in ("What is the promotion policy?", "How long is probation?", "Can I take leave during probation?",
                 "How many days notice for a transfer?"):
        assert not rt.asks(text), text


def test_a_manager_asking_for_themselves_gets_the_self_service_answer(monkeypatch):
    assert "My Performance" in _ask("How do I get promoted?", "manager", monkeypatch)["answer"]


def test_a_plan_without_performance_says_so(monkeypatch):
    entry = rt.entry_for("Where do I find promotions", "manager")
    text = rt.render(entry, {"hr.performance.cycles": "Growth"})
    assert "plan doesn't include" in text and "Growth" in text


# ── referrals ───────────────────────────────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("role,text,kept", [
    ("manager", "Open Leave Requests. You'll need to talk to your HR team or your manager.", "Open Leave Requests."),
    ("hr_admin", "Open New Hires. If you're stuck, choose 'Talk to HR'.", "Open New Hires."),
    ("admin", "Open New Hires. Please contact your organization administrator.", "Open New Hires."),
])
def test_wrong_referrals_are_removed(role, text, kept):
    assert rt.fix_referral(text, role) == kept


@pytest.mark.parametrize("role,text", [
    ("employee", "Please talk to your manager."),
    ("manager", "An HR admin records the change. Choose 'Talk to HR' to ask for it."),
    ("hr_admin", "Employees should contact HR within three days."),
    ("admin", "Go to Zoiko HR → Leave → Leave Requests."),
    ("admin", "An HR admin prepares the revision."),
    ("hr_admin", "Use Zoiko HR to record it."),
])
def test_right_referrals_stay(role, text):
    assert rt.fix_referral(text, role) == text


def test_a_referral_alone_is_replaced_not_blanked():
    assert "closest screens" in rt.fix_referral("Please contact HR.", "admin")


def test_guessed_buttons_are_removed():
    text = "Open **User Management**.\n1. Click “Add Person” (or similar button).\n2. Click **Add User**.\n3. Press **Make salary letter**."
    assert platform_guide.drop_guessed_steps(text) == "Open **User Management**.\n1. Click **Add User**."


def test_the_prompts_say_who_is_asking():
    for role in ROLES:
        block = orch._screens_block("How do I promote someone?", role)
        assert "<user_role>" in block and "<verified_tasks>" in block
    assert "[view only for this user" in platform_guide.catalog_for("job requisitions", "manager", view_only=rt.VIEW_ONLY)
    assert "<user_role>" in orch.PLATFORM_GUIDE_PROMPT


def test_hr_is_told_where_to_add_a_policy_and_not_to_ask_hr():
    text = "I don't have approved leave policy content yet. Choose 'Talk to HR'."
    for role in ("hr_admin", "admin"):
        out = orch._no_policy_message(text, SimpleNamespace(role=role))
        assert "Talk to HR" not in out and "Assistant Knowledge" in out
    assert orch._no_policy_message(text, SimpleNamespace(role="employee")) == text


def test_unusual_wording_still_gives_the_model_every_fact_for_the_role():
    facts = rt.facts("help me sort this out for her", "manager", everything=True)
    assert all(" ".join(rt.render(t["roles"]["manager"]).split())[:40] in facts for t in rt.TASKS)
    assert rt.wants_action("she smashed it, what now for her") and not rt.wants_action("What is the notice period?")


def test_people_who_quit_is_the_exit_report_not_the_headcount():
    assert orch.classify_intent("can i see how many people quit this year") == "hr_exits"


def test_hr_is_told_how_to_start_an_improvement_plan_not_only_how_to_approve_one():
    for role in ("hr_admin", "admin"):
        text = rt.render(rt.entry_for("how do i start an improvement plan", role))
        assert "Save draft" in text and "Approve (HR)" in text


def test_dismissing_a_sick_person_is_not_answered_with_exit_steps():
    for text in ("can i fire someone while they are sick", "can I dismiss an employee who is pregnant?"):
        assert orch.classify_intent(text) != "navigation_help"
        assert not rt.is_product_task(text)


def test_how_to_questions_without_a_policy_use_the_real_screens():
    assert rt.is_product_task("how do i rehire someone who left")
    for text in ("How many leave days do I get?", "What is the leave policy?", "How do I resign?", "someone reported harassment, how do i handle it"):
        assert not rt.is_product_task(text)


def test_the_people_who_decide_are_not_sent_to_their_approver():
    assert "your approver" not in orch.RECORD_CHANGE_STAFF and "Leave Requests" in orch.RECORD_CHANGE_STAFF


def test_list_employees_is_the_roster():
    assert orch.classify_intent("list employees") == "employee_roster"


def test_live_round_two_leftovers():
    """Asked on the live site: these got general guesses or the asker's own page instead of what their role can do."""
    def answer(q, role):
        assert orch.classify_intent(q) == "navigation_help", q
        return rt.render(rt.entry_for(q, role))
    assert "Zoiko HR → Travel → Expenses" in answer("where do i approve expenses", "manager")
    assert "can't approve" in answer("where do i approve expenses", "employee")
    assert "Activate" in answer("how do i rehire someone who left", "admin")
    assert "same email address is refused" in answer("how do i rehire someone who left", "hr_admin")
    assert "Billing & Plan" in answer("what plan are we on", "hr_admin")
    assert "only change your own" in answer("change priyas phone number", "employee")
    assert orch.classify_intent("does zoiko hr integrate with slack") == "policy_qa"
    assert rt.is_product_task("¿Dónde apruebo las vacaciones?") and rt.is_product_task("leave kaise approve karu")
    assert not rt.is_product_task("comment on the leave policy")


@pytest.mark.parametrize("q, role, expected", [
    ("who is on probation right now", "hr_admin", "Probation reviews"),
    ("whose birthday is this week", "hr_admin", "Export CSV"),
    ("who are the managers in my organization", "hr_admin", "Export CSV"),
    ("who reports to whom", "manager", "Employee Management → Organization"),
    ("which employees have no manager assigned", "hr_admin", "reporting manager column"),
    ("show pending leave requests", "manager", "**Pending**"),
    ("how many open positions do we have", "hr_admin", "open requisitions by department"),
    ("how many candidates are in interview stage", "employee", "only for managers"),
    ("how do i change leave balance for an employee", "hr_admin", "by hand yet"),
    ("how do i make employees acknowledge a policy", "hr_admin", "I have read this"),
    ("how do i give feedback to an employee", "manager", "Give Feedback"),
    ("what can managers do in zoiko hr", "hr_admin", "expense claims"),
])
def test_live_round_three_mistakes(q, role, expected):
    """Asked on the live site on 31 Dec: a guess, the asker's own record or "you can't" for something the product has."""
    assert orch.classify_intent(q) == "navigation_help"
    assert rt.fits_fixed_steps(q) and expected in rt.render(rt.entry_for(q, role))


@pytest.mark.parametrize("q, intent", [
    ("how many leaves do i have left", "leave_balance"), ("నాకు ఎన్ని సెలవులు ఉన్నాయి", "leave_balance"),
    ("when is my birthday", "my_profile"), ("who reports to me", "my_team"), ("show my pending leave requests", "leave_status"),
    ("who joined this month", "hr_joiners"), ("what is the probation policy", "policy_qa"),
])
def test_round_three_answers_do_not_take_over_other_questions(q, intent):
    assert orch.classify_intent(q) == intent


@pytest.mark.parametrize("q, role, expected", [
    ("are my chats private", "employee", "only you can open them"),
    ("what data do you store about me", "hr_admin", "Delete my data"),
    ("is this answer ai generated", "manager", "AI assistant"),
    ("how do i allow late arrival grace time", "hr_admin", "Grace (minutes)"),
    ("how do i set the weekend days", "hr_admin", "Working days"),
    ("how do i export attendance", "hr_admin", "Export CSV"),
    ("how do i resend the invite", "hr_admin", "Resend pre-onboarding link"),
    ("new joiner did not get the login email", "admin", "Reset password"),
    ("how do i convert a candidate to an employee", "hr_admin", "New Offer"),
    ("how do i set up mfa", "hr_admin", "no screen"),
    ("how do i change my profile photo", "employee", "doesn't have a place"),
])
def test_live_round_four_mistakes(q, role, expected):
    assert orch.classify_intent(q) == "navigation_help"
    assert rt.fits_fixed_steps(q) and expected in rt.render(rt.entry_for(q, role))


@pytest.mark.parametrize("q, intent", [
    ("what is this copilot", "chitchat:capabilities"), ("how many people are in marketing", "department_directory"),
    ("how many employees do we have", "org_headcount"), ("how many people are in the company", "org_headcount"),
    ("what is kiran's status", "person_status"), ("is kiran's onboarding complete", "person_status"),
    ("which documents are pending for yaswanth babu", "person_status"), ("what is my leave status", "leave_status"),
    ("how many employees in each department", "hr_headcount_by_department"), ("show my attendance this month", "attendance_status"),
])
def test_round_four_routes(q, intent):
    assert orch.classify_intent(q) == intent


def test_leave_is_never_started_for_another_person():
    from app.modules.assistant.adapters.zoiko_hr.actions import leave_is_for_someone_else

    class _DB:                                              # one colleague called Kiran
        def query(self, *_): return self
        def filter(self, *conditions):
            self.names = conditions[-1].right.value
            return self
        def first(self): return (2,) if "kiran" in self.names else None
    assert leave_is_for_someone_else(_DB(), 1, 1, "can you book a leave for kiran")
    assert leave_is_for_someone_else(_DB(), 1, 1, "apply leave on behalf of my team member")
    for own in ("book sick leave for tomorrow", "book leave for diwali", "apply for casual leave", "i need leave for a family trip"):
        assert not leave_is_for_someone_else(_DB(), 1, 1, own), own


def test_how_questions_in_other_languages_get_the_real_screens():
    for q in ("¿Dónde apruebo las vacaciones?", "comment puis-je approuver un congé", "leave approve kaise kare"):
        assert orch.classify_intent(q) == "navigation_help", q
    assert orch.classify_intent("¿Dónde está la política de vacaciones?") == "policy_qa"
    assert orch.classify_intent("comment on our dress code") == "policy_qa"
