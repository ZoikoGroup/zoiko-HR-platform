"""More HR reports: birthdays and work anniversaries, probation ending, documents expiring. Same rules as the first
reports: HR and admins see the organization, a manager their direct reports (except the expiry register, which is
HR's), an employee nothing. Birthdays never show a year or an age."""
import datetime as dt

import pytest

from app.modules.assistant import conversation_service, tool_registry
from app.modules.assistant import orchestration_service as orch
from app.modules.assistant.adapters.zoiko_hr import data_answers
from app.modules.assistant.models import ChatConversation
from app.modules.doc_templates.models import DocumentExpiryItem
from app.modules.hr.models import EmployeeLifecycle
from test_copilot_hr_reports import world  # noqa: F401  (Hana HR, Adam admin, Mona manager of Eve and Sid, Max manager, ...)

TODAY = dt.date.today()


def _soon(days):
    return TODAY + dt.timedelta(days=days)


@pytest.fixture
def more(world):
    db, p = world
    p["eve"].date_of_birth = dt.date(1990, _soon(5).month, _soon(5).day)          # Mona's team, birthday in 5 days
    p["lia"].date_of_birth = dt.date(1985, _soon(10).month, _soon(10).day)        # not in Mona's team
    p["sid"].date_of_birth = dt.date(1992, _soon(60).month, _soon(60).day)        # outside 30 days
    anniversary = _soon(7)
    p["sid"].date_of_joining = dt.date(anniversary.year - 3, anniversary.month, anniversary.day)
    for who, days, status in (("eve", 12, "pending"), ("lia", -4, "pending"), ("sid", 3, "completed")):
        db.add(EmployeeLifecycle(employee_id=p[who].id, organization_id=1, event_type="probation_end",
                                 event_date=_soon(days), status=status))
    db.add(EmployeeLifecycle(employee_id=p["otto"].id, organization_id=2, event_type="probation_end",
                             event_date=_soon(2), status="pending"))
    db.add_all([
        DocumentExpiryItem(organization_id=1, item_type="hr_document", ref_id=1, title="Data Protection Policy",
                           expiry_date=_soon(9), action_required="Review and republish", status="OPEN"),
        DocumentExpiryItem(organization_id=1, item_type="generated_document", ref_id=2, title="Fixed-term contract",
                           owner_employee_id=p["eve"].id, expiry_date=_soon(-1), action_required="Renew or end", status="OPEN"),
        DocumentExpiryItem(organization_id=1, item_type="hr_document", ref_id=3, title="Old handbook",
                           expiry_date=_soon(3), action_required="-", status="RENEWED"),
        DocumentExpiryItem(organization_id=2, item_type="hr_document", ref_id=4, title="Other org policy",
                           expiry_date=_soon(3), action_required="-", status="OPEN"),
    ])
    db.commit()
    return db, p


def ask(db, who, text):
    conv = ChatConversation(organization_id=who.organization_id, employee_id=who.id, title="t")
    db.add(conv)
    db.commit()
    turn = conversation_service.create_and_process_turn(db, conv, who, text)
    body = conversation_service.serialize_turn(db, turn)
    return turn.intent, body["answer_text"] or "", [a.get("route") for a in body["next_actions"] or []]


@pytest.mark.parametrize("text,intent", [
    ("upcoming birthdays", "hr_celebrations"), ("work anniversaries next month", "hr_celebrations"),
    ("who in my team has a birthday this month", "hr_celebrations"),
    ("whose probation is ending", "hr_probation_ending"), ("confirmations due", "hr_probation_ending"),
    ("who is on probation", "hr_probation_ending"),
    ("which documents are expiring", "hr_expiring_documents"), ("contracts due for renewal", "hr_expiring_documents"),
])
def test_the_new_report_questions_are_recognised(text, intent):
    assert orch.classify_intent(text) == intent


@pytest.mark.parametrize("text", ["when is my birthday", "is there leave on my birthday", "what is the probation policy",
                                  "how long is the probation period", "my documents expiring"])
def test_personal_and_policy_questions_stay_out(text):
    assert orch.classify_intent(text) not in tool_registry.HR_REPORT_INTENTS


def test_birthdays_show_day_and_month_never_the_year_or_age(more):
    db, p = more
    intent, text, routes = ask(db, p["hana"], "upcoming birthdays")
    assert intent == "hr_celebrations"
    assert "Eve User" in text and "Lia User" in text and "Sid User" not in text        # Sid's is 60 days away
    assert "1990" not in text and "1985" not in text and "age" not in text.lower()
    assert "anniversar" not in text.lower()                                             # only what was asked
    assert routes == []                                                                 # no page lists birthdays


def test_work_anniversaries_count_the_years(more):
    db, p = more
    _, text, _ = ask(db, p["hana"], "work anniversaries")
    assert "Sid User: 3 years on" in text and "Birthdays" not in text


def test_a_manager_sees_their_teams_birthdays_only(more):
    db, p = more
    _, text, _ = ask(db, p["mona"], "who in my team has a birthday")
    assert "Birthdays in your team" in text and "Eve User" in text and "Lia" not in text


def test_probation_ending_and_overdue_with_its_page(more):
    db, p = more
    intent, text, routes = ask(db, p["hana"], "whose probation is ending")
    assert intent == "hr_probation_ending"
    assert "Probation ending in the next 30 days (1)" in text and "Eve User: ends" in text
    assert "waiting for a decision (1)" in text and "Lia User: ended" in text
    assert "Sid" not in text and "Otto" not in text                                     # decided; other organization
    assert routes == ["/zoiko-hr/performance/probation"]


def test_a_managers_probation_report_is_their_team(more):
    db, p = more
    _, text, _ = ask(db, p["mona"], "whose probation is ending")
    assert "Probation ending in your team" in text and "Eve User" in text and "Lia" not in text


def test_expiring_documents_for_hr_with_owner_and_action(more):
    db, p = more
    intent, text, routes = ask(db, p["adam"], "which documents are expiring")
    assert intent == "hr_expiring_documents"
    assert text.startswith("2 items on the expiry register need a decision (1 already expired)")
    assert "Fixed-term contract (Eve User): expired" in text and "Renew or end" in text
    assert "Data Protection Policy: expires" in text
    assert "Old handbook" not in text and "Other org policy" not in text
    assert routes == ["/zoiko-hr/documents"]


@pytest.mark.parametrize("who", ["mona", "eve"])
def test_the_expiry_register_is_hr_only(more, who):
    db, p = more
    _, text, routes = ask(db, p[who], "which documents are expiring")
    assert text == tool_registry.HR_ONLY_REFUSAL and routes == []
    assert "managers" not in text                                  # no hint of a team version that does not exist


@pytest.mark.parametrize("question", ["upcoming birthdays", "whose probation is ending"])
def test_an_employee_gets_none_of_it(more, question):
    db, p = more
    _, text, _ = ask(db, p["eve"], question)
    assert text == tool_registry.HR_REPORT_REFUSAL


def test_29_february_birthdays_fall_on_the_28th_in_other_years():
    assert data_answers._next_on(2, 29, dt.date(2027, 2, 1)) == dt.date(2027, 2, 28)
    assert data_answers._next_on(2, 29, dt.date(2028, 2, 1)) == dt.date(2028, 2, 29)
    assert data_answers._next_on(1, 5, dt.date(2026, 12, 17)) == dt.date(2027, 1, 5)


def test_next_month_is_next_month():
    start, end, label = data_answers._period("work anniversaries next month", dt.date(2026, 12, 17))
    assert (start, end, label) == (dt.date(2027, 1, 1), dt.date(2027, 1, 31), "next month")


# ── "When is my birthday?": the asker's own profile ────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("text", ["when is my birthday", "what is my date of birth", "my DOB", "when was I born"])
def test_my_birthday_is_a_profile_question(text):
    assert orch.classify_intent(text) == "my_profile"


@pytest.mark.parametrize("text", ["is there leave on my birthday", "do we get a day off on my birthday"])
def test_leave_on_my_birthday_stays_a_leave_question(text):
    assert orch.classify_intent(text) != "my_profile"


def test_my_birthday_answers_with_my_own_date_and_the_next_one(more):
    db, p = more
    intent, text, routes = ask(db, p["eve"], "when is my birthday")
    assert intent == "my_profile"
    assert f"Your date of birth in Zoiko HR is {p['eve'].date_of_birth:%d %b %Y}" in text
    assert "(in 5 days)" in text
    assert routes == ["/employee/profile"]


def test_no_date_of_birth_says_where_to_add_it(more):
    db, p = more
    _, text, _ = ask(db, p["sam"] if "sam" in p else p["nora"], "what is my date of birth")
    assert "isn't in Zoiko HR yet" in text and "Profile → My Profile" in text


def test_a_date_of_birth_is_never_given_about_someone_else():
    class Person:
        id, full_name, date_of_birth = 7, "Eve User", dt.date(1990, 1, 2)
    answer = data_answers._own_birthday(Person(), is_self=False)
    assert "1990" not in answer.text and "only share a date of birth with the person themselves" in answer.text
    assert not answer.found


def test_on_the_day_it_says_happy_birthday():
    class Person:
        id, full_name, date_of_birth = 7, "Eve User", dt.date(1990, 12, 17)
    assert "today. Happy birthday!" in data_answers._own_birthday(Person(), True, today=dt.date(2026, 12, 17)).text
