""""When is my birthday?" reads the asker's own profile and nobody else's. Leave on a birthday stays a leave question."""
import datetime as dt

import pytest

from app.modules.assistant import conversation_service
from app.modules.assistant import orchestration_service as orch
from app.modules.assistant.adapters.zoiko_hr import data_answers
from app.modules.assistant.models import ChatConversation
from test_copilot_hr_reports import world  # noqa: F401

TODAY = dt.date.today()


@pytest.fixture
def more(world):
    db, p = world
    soon = TODAY + dt.timedelta(days=5)
    p["eve"].date_of_birth = dt.date(1990, soon.month, soon.day) if (soon.month, soon.day) != (2, 29) else dt.date(1992, 2, 29)
    db.commit()
    return db, p


def ask(db, who, text):
    conv = ChatConversation(organization_id=who.organization_id, employee_id=who.id, title="t")
    db.add(conv)
    db.commit()
    turn = conversation_service.create_and_process_turn(db, conv, who, text)
    body = conversation_service.serialize_turn(db, turn)
    return turn.intent, body["answer_text"] or "", [a.get("route") for a in body["next_actions"] or []]


def test_29_february_birthdays_fall_on_the_28th_in_other_years():
    assert data_answers._next_on(2, 29, dt.date(2027, 2, 1)) == dt.date(2027, 2, 28)
    assert data_answers._next_on(2, 29, dt.date(2028, 2, 1)) == dt.date(2028, 2, 29)
    assert data_answers._next_on(1, 5, dt.date(2026, 12, 17)) == dt.date(2027, 1, 5)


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
    _, text, _ = ask(db, p["lia"], "what is my date of birth")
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
