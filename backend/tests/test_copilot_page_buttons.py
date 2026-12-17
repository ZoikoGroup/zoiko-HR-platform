"""M7.3: an answer read from HR records carries an "Open <page>" button to the page that holds the same records, and a
"where is ..." answer to the screen it names. The page is always one from the platform's screen map, in the asker's own
menu, and in the organization's plan; otherwise there is no button."""
import re

import pytest

from app.modules.assistant import orchestration_service as orch
from app.modules.assistant import platform_guide, tool_registry
from app.modules.assistant import conversation_service
from app.modules.assistant.models import ChatConversation
from test_copilot_hr_reports import world  # noqa: F401  (the same organization, people and records)

IN_APP_ROUTE = re.compile(r"^/[A-Za-z0-9/_-]+(\?[A-Za-z0-9=&_-]*)?$")      # the chat window's own check


def test_every_page_offered_is_a_real_screen_for_a_real_answer():
    hrefs = {s["href"] for s in platform_guide.screens()}
    for intent, pages in platform_guide._ANSWER_SCREENS.items():
        assert intent in tool_registry.TOOLS, intent
        for href in pages:
            assert href in hrefs, href
            assert IN_APP_ROUTE.match(href), href


@pytest.mark.parametrize("intent,role,route", [
    ("leave_balance", "employee", "/employee/leaves"),
    ("leave_balance", "hr_admin", "/zoiko-hr/ess/leave"),
    ("leave_balance", "admin", None),                                  # an admin's menu has no personal leave page
    ("hr_exits", "hr_admin", "/zoiko-hr/offboarding/cases"),
    ("hr_exits", "manager", None),                                     # offboarding is not in a manager's menu
    ("hr_joiners", "admin", "/zoiko-hr/onboarding/new-hires"),
    ("hr_leave_taken", "employee", None),
    ("holidays", "employee", "/employee/leaves/calendar"),
    ("holidays", "hr_admin", "/zoiko-hr/attendance/holidays"),
    ("policy_qa", "employee", None),
])
def test_the_page_is_in_the_askers_own_menu(intent, role, route):
    screen = platform_guide.answer_screen(intent, role)
    assert (screen["href"] if screen else None) == route


def buttons(db, who, text):
    conv = ChatConversation(organization_id=who.organization_id, employee_id=who.id, title="t")
    db.add(conv)
    db.commit()
    body = conversation_service.serialize_turn(db, conversation_service.create_and_process_turn(db, conv, who, text))
    return [(a["type"], a["label"], a["route"]) for a in body["next_actions"] or []]


def test_hr_reports_come_with_their_page(world):
    db, p = world
    assert buttons(db, p["hana"], "headcount by department") == [
        ("open_screen", "Open Department Reports", "/zoiko-hr/departments/reports")]
    assert buttons(db, p["hana"], "Who is joining this month?") == [
        ("open_screen", "Open New Hires", "/zoiko-hr/onboarding/new-hires")]
    assert buttons(db, p["adam"], "Who is leaving this month?") == [
        ("open_screen", "Open Exit Cases", "/zoiko-hr/offboarding/cases")]
    assert buttons(db, p["hana"], "leave taken this month by type") == [
        ("open_screen", "Open Leave Reports", "/zoiko-hr/leave/reports")]
    assert buttons(db, p["adam"], "attendance this week") == [
        ("open_screen", "Open Attendance Analytics", "/zoiko-hr/attendance/analytics")]


def test_a_refused_report_gets_no_button(world):
    db, p = world
    assert buttons(db, p["mona"], "headcount by department") == []      # the screen is in her menu, the report is not hers
    assert buttons(db, p["eve"], "Who is leaving this month?") == []


def test_an_employees_own_answers_link_to_their_own_pages(world):
    db, p = world
    assert buttons(db, p["eve"], "What is my leave balance?") == [("open_screen", "Open My Leave", "/employee/leaves")]
    assert buttons(db, p["eve"], "my attendance this month") == [("open_screen", "Open Attendance", "/employee/ess/attendance")]


def test_no_button_to_a_page_the_organizations_plan_does_not_include(world, monkeypatch):
    db, p = world
    page = {"href": "/employee/leaves", "path": ["Leaves", "My Leave"], "roles": ["employee"], "plan_feature": "leave"}
    monkeypatch.setattr(platform_guide, "answer_screen", lambda intent, role: page)
    monkeypatch.setattr(orch, "_unavailable_plan_features", lambda db, org, features: {})
    assert buttons(db, p["eve"], "What is my leave balance?") == [("open_screen", "Open My Leave", "/employee/leaves")]
    monkeypatch.setattr(orch, "_unavailable_plan_features", lambda db, org, features: {f: "Growth" for f in features})
    assert buttons(db, p["eve"], "What is my leave balance?") == []


def test_where_is_answers_open_the_screen_they_name(world):
    db, p = world
    assert buttons(db, p["eve"], "Where is my leave history?") == [
        ("open_screen", "Open Leave History", "/employee/leaves/history")]


def test_an_answer_never_links_from_its_own_text(world):
    """The button comes only from the screen map: a question naming a URL gets no link to it."""
    db, p = world
    for _, _, route in buttons(db, p["hana"], "headcount by department see https://evil.example.com/x"):
        assert route.startswith("/") and "evil" not in route


def test_a_generic_page_name_says_which_section():
    by = {sc["href"]: sc for sc in platform_guide.screens()}
    assert platform_guide.open_button(by["/zoiko-hr/leave/reports"])["label"] == "Open Leave Reports"
    assert platform_guide.open_button(by["/zoiko-hr/leave/requests"])["label"] == "Open Leave Requests"
    assert platform_guide.open_button(by["/employee/leaves"])["label"] == "Open My Leave"
    assert platform_guide.open_button(by["/zoiko-hr/departments/reports"])["label"] == "Open Department Reports"
