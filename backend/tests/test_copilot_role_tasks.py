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
    files = [f for ext in ("*.jsx", "*.js") for f in FRONTEND.rglob(ext) if not any(p in f.parts for p in skip)]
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
    "billing": ["our card expired where do i update payment for zoiko", "How do I upgrade our plan?"],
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
    "edit_employee": ["How do I update an employee's details?"],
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
