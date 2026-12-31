"""Mira as a conversation partner, and the access rules around it: leave booked by chatting, dates read correctly, whose
record a question is about, caring fixed answers, and other people's attachments. From the 31 Dec 2026 test report."""
import datetime as dt
from types import SimpleNamespace

import pytest

from app.modules.assistant import (action_service, attachment_service, context_service, conversation_service, orchestration_service as orch,
                                   personal_moments, role_tasks)
from app.modules.assistant.adapters.zoiko_hr import actions, person_status, whose_record
from app.modules.assistant.copilot_core import next_actions
from app.modules.assistant.models import ChatAttachment, ChatWorkflow, WorkflowStatus
from app.modules.employee.models import Employee, EmployeeStatus, EmploymentType, UserRole
from app.modules.hr.models import LeaveRequest
from tests.test_copilot_leave_action import END, START, world  # noqa: F401  (fixture)

THU = dt.date(2026, 12, 31)


@pytest.mark.parametrize("text,start,end", [
    ("i need 2 days off from 5th to 6th january casual", "2027-01-05", "2027-01-06"),
    ("apply sick leave 10-12 feb", "2027-02-10", "2027-02-12"),
    ("leave between 5 and 6 Jan 2027", "2027-01-05", "2027-01-06"),
    ("annual leave feb 10 - 12", "2027-02-10", "2027-02-12"),
    ("sick leave January 5th to 7th 2027", "2027-01-05", "2027-01-07"),
    ("28 Dec to 2 Jan", "2027-12-28", "2028-01-02"),
    ("5 january to 7 february", "2027-01-05", "2027-02-07"),
    ("book sick leave tomorrow", "2027-01-01", "2027-01-01"),
    ("next monday to wednesday", "2027-01-04", "2027-01-06"),
    ("monday to friday next week", "2027-01-04", "2027-01-08"),
    ("I need leave for 3 days from 15 march 2027, annual", "2027-03-15", "2027-03-17"),
    ("2 days from tomorrow", "2027-01-01", "2027-01-02"),
    ("leave from 2027-02-09 to 2027-02-10", "2027-02-09", "2027-02-10"),
])
def test_leave_dates(text, start, end):
    assert actions._extract_dates(text, THU) == (start, end)


def test_no_date_is_never_guessed():
    for text in ("I want to apply for leave next week", "I want to take leave", "casual"):
        assert actions._extract_dates(text, THU) == (None, None)
    assert actions._extract_reason("annual leave from monday to friday next week") is None
    assert actions._extract_reason("leave for 3 days for a family trip") == "a family trip"


def _say(world, text):
    db, ada, conv = world
    turn = conversation_service.create_and_process_turn(db, conv, ada, text)
    return conversation_service.serialize_turn(db, turn)


def test_leave_is_booked_by_chatting(world):
    db, ada, _ = world
    assert "what type of leave" in _say(world, "I want to take leave")["answer_text"]
    second = _say(world, "annual")
    assert "which dates" in second["answer_text"] and "what type" not in second["answer_text"]
    review = _say(world, f"{START.isoformat()} to {END.isoformat()}")
    assert "Annual leave" in review["answer_text"] and f"{START.day} {START:%b %Y}" in review["answer_text"]
    assert "What should I put?" in review["answer_text"]                            # the company's rule, asked before it can fail
    assert "What should I put?" in _say(world, "yes")["answer_text"]
    review = _say(world, "attending a family function")
    assert "yes, submit it" in review["answer_text"]
    assert db.query(LeaveRequest).count() == 0                                      # nothing is sent before the yes
    done = _say(world, "yes, submit it")
    assert "submitted" in done["answer_text"] and done["workflow_id"] == review["next_actions"][0]["workflow_id"]
    booked = db.query(LeaveRequest).one()
    assert (booked.start_date, booked.end_date, booked.employee_id) == (START, END, ada.id)
    _say(world, "yes, submit it")                                                   # said twice: still one request
    assert db.query(LeaveRequest).count() == 1


def test_a_request_changed_in_the_form_is_said_back_before_it_is_sent(world):
    db, ada, _ = world
    offered = _say(world, f"Book annual leave {START.isoformat()} to {END.isoformat()} for a family trip")["next_actions"][0]
    action_service.update_fields(db, 1, ada.id, offered["workflow_id"], {"end_date": START.isoformat()})
    assert "Nothing has been sent yet" in _say(world, "yes")["answer_text"] and db.query(LeaveRequest).count() == 0
    _say(world, "yes")
    assert db.query(LeaveRequest).one().end_date == START


def test_cancel_drops_the_draft_and_a_question_does_not(world):
    db, _, _ = world
    _say(world, f"Book annual leave {START.isoformat()} to {END.isoformat()}")
    assert db.query(ChatWorkflow).one().status == WorkflowStatus.DRAFT
    assert "Nothing was submitted" in _say(world, "cancel that, don't send anything")["answer_text"]
    assert db.query(ChatWorkflow).one().status == WorkflowStatus.CANCELLED
    _say(world, f"Book annual leave {START.isoformat()} to {END.isoformat()}")
    asked = _say(world, "how many annual leaves do I have left?")
    assert "remaining" in asked["answer_text"] and db.query(LeaveRequest).count() == 0
    # the draft is no longer the last thing said: a later "yes" must not send it
    assert db.query(LeaveRequest).count() == 0 and "submitted" not in (_say(world, "yes")["answer_text"] or "")


@pytest.mark.parametrize("text,yes,no", [
    ("yes", True, False), ("yes confirm it", True, False), ("ok go ahead", True, False), ("Submit it please", True, False),
    ("ok", False, False), ("yes but change the dates", False, False), ("no", False, True), ("cancel", False, True),
    ("never mind", False, True), ("don't submit it", False, True), ("no don't send", False, True), ("don't book", False, True),
    ("yes, don't submit it", False, False), ("confirm my probation", False, False),
])
def test_yes_and_no_are_only_whole_answers(text, yes, no):
    assert bool(action_service._YES_RE.match(text)) is yes
    assert bool(action_service._NO_RE.match(text)) is no


def test_cancelling_a_submitted_request_is_explained():
    assert orch.classify_intent("cancel my leave request for 12 january") == "cancel_leave"
    assert orch.classify_intent("has my leave been cancelled?") != "cancel_leave"
    assert orch.classify_intent("what is the leave cancellation policy") != "cancel_leave"


# ── whose record ──
def _person(db, code, first, last, role=UserRole.EMPLOYEE, boss=None, org=1):
    e = Employee(email=f"{code}@org{org}.example.com", hashed_password="x", employee_code=code, role=role, first_name=first, last_name=last,
                 job_title="Engineer", employment_type=EmploymentType.FULL_TIME, status=EmployeeStatus.ACTIVE,
                 date_of_joining=dt.date(2024, 3, 4), organization_id=org, reporting_manager_id=boss)
    db.add(e)
    db.commit()
    return e


def test_whose_leave_and_attendance(world):
    db, ada, _ = world
    boss = _person(db, "m1", "Mona", "Manager", UserRole.MANAGER)
    esha = _person(db, "e1", "Esha", "Worker", boss=boss.id)
    asked = lambda who, text: whose_record.asked_about(db, who, text)  # noqa: E731
    assert asked(boss, "how many leaves does Esha have left").person.id == esha.id
    assert asked(boss, "how do I see their attendance").kind == whose_record.TEAM
    assert asked(boss, "how many leaves do I have left").kind == whose_record.SELF
    refused = asked(boss, "how many leaves does Ada have left")
    assert refused.kind == whose_record.REFUSED and refused.person is None
    assert asked(ada, "what is Esha's attendance").kind == whose_record.REFUSED
    nobody = asked(ada, "how many leaves does Zelda have left")
    assert nobody.kind == whose_record.REFUSED and "Zelda" in nobody.message
    assert asked(ada, "how many leaves does an employee have").kind == whose_record.SELF
    assert asked(ada, "how many sick days are left").kind == whose_record.SELF
    _person(db, "w1", "Will", "Smith", boss=boss.id)
    assert asked(boss, "how many leaves will be left").kind == whose_record.SELF


def test_a_managers_question_about_a_colleague_never_shows_their_own(world):
    db, _, _ = world
    boss = _person(db, "m1", "Mona", "Manager", UserRole.MANAGER)
    _person(db, "e1", "Esha", "Worker", boss=boss.id)
    conv = conversation_service.create_conversation(db, 1, boss.id, None)
    turn = conversation_service.create_and_process_turn(db, conv, boss, "how many leaves does Esha have left")
    text = conversation_service.serialize_turn(db, turn)["answer_text"]
    assert "Esha Worker" in text and "You " not in text


def test_person_facts_for_those_who_may_see_them(world):
    db, ada, _ = world
    boss = _person(db, "m1", "Mona", "Manager", UserRole.MANAGER)
    _person(db, "o1", "Omar", "Local", boss=boss.id)
    _person(db, "o2", "Omar", "Local P")
    hr = _person(db, "h1", "Hana", "Hr", UserRole.HR_ADMIN)
    _person(db, "x1", "Zed", "Other", org=2)
    q = "when did Omar Local join?"
    assert next_actions.person_name_in(q) == "Omar Local"
    for who in (hr, boss):
        said = person_status.lookup(db, who, "Omar Local", question=q)               # the exact name, not "Omar Local P"
        assert said.found and "4 Mar 2024" in next_actions.render_person(said) and "Mona Manager" in next_actions.render_person(said)
    assert not person_status.lookup(db, ada, "Omar Local", question=q).found
    assert not person_status.lookup(db, boss, "Ada User", question="who is Ada User's manager").found
    assert not person_status.lookup(db, hr, "Zed Other", question="who is Zed Other's manager").found
    assert "active employee" in person_status.lookup(db, hr, "Hana Hr", question="what is Hana Hr's status").heading


@pytest.mark.parametrize("text", ["who is my manager", "when did i join", "what is my role", "what is the leave policy's role",
                                  "Where do I confirm someone's probation?", "how do I change Esha's manager"])
def test_own_facts_are_not_someone_elses(text):
    assert next_actions.person_name_in(text) is None


def test_she_is_not_the_manager_asking():
    assert role_tasks._view_role("how would she get a transfer to another department", "manager") == "manager"
    assert role_tasks._view_role("how do I get a transfer", "manager") == "employee"


# ── care ──
@pytest.mark.parametrize("text,kind", [
    ("my grandmother passed away last night", "loss"), ("I lost my father", "loss"), ("there was a death in my family", "loss"),
    ("my manager keeps shouting at me and touched me inappropriately, i am scared", "harm"), ("I am being harassed", "harm"),
    ("a colleague threatened me", "harm"), ("what is the bereavement policy when my father died", None),
    ("what is the harassment policy", None), ("how do I report harassment", None), ("I lost my laptop", None), ("remind me about leave", None),
])
def test_caring_answers(text, kind):
    assert personal_moments.kind_of(text) == kind


def test_a_disclosure_gets_help_first(world):
    text = _say(world, "my manager keeps shouting at me and touched me, i am scared")["answer_text"]
    assert text.startswith("I'm sorry") and "emergency" in text and "without going through your manager" in text


# ── follow-ups, allowance ──
def test_a_follow_up_keeps_its_subject(world, monkeypatch):
    db, _, _ = world
    hr = _person(db, "h1", "Hana", "Hr", UserRole.HR_ADMIN)
    conv = conversation_service.create_conversation(db, 1, hr.id, None)
    monkeypatch.setattr(context_service, "standalone_query", lambda q, h, always=False: "List all employees with their roles" if h else q)
    conversation_service.create_and_process_turn(db, conv, hr, "how many employees do we have")
    turn = conversation_service.create_and_process_turn(db, conv, hr, "list them with their roles")
    assert turn.intent == "employee_roster" and "Ada User" in conversation_service.serialize_turn(db, turn)["answer_text"]


def test_verified_steps_work_when_the_allowance_is_used_up(world, monkeypatch):
    from app.modules.assistant import analytics_service
    db, _, _ = world
    admin = _person(db, "a1", "Ann", "Admin", UserRole.ADMIN)
    monkeypatch.setattr(analytics_service, "budget_status", lambda *a, **k: {"exhausted": True})
    conv = conversation_service.create_conversation(db, 1, admin.id, None)
    said = lambda t: conversation_service.serialize_turn(db, conversation_service.create_and_process_turn(db, conv, admin, t))["answer_text"]  # noqa: E731
    assert "allowance" not in said("how do I approve overtime")
    assert "allowance" in said("explain what makes a good team")


# ── access and input ──
def test_another_persons_attachment_is_not_found(world):
    from app.core.exceptions import NotFoundException
    db, ada, conv = world
    ben = _person(db, "b1", "Ben", "Other")
    columns = {c.name for c in ChatAttachment.__table__.columns}
    values = {"conversation_id": conv.id, "organization_id": 1, "uploaded_by": ada.id, "file_name": "a.pdf", "filename": "a.pdf",
              "original_filename": "a.pdf", "file_path": "/none/a.pdf", "content_type": "application/pdf", "mime_type": "application/pdf",
              "file_size": 1, "size_bytes": 1, "status": "ready"}
    row = ChatAttachment(**{k: v for k, v in values.items() if k in columns})
    db.add(row)
    db.commit()
    assert attachment_service.get_attachment(db, 1, row.id, ada.id).id == row.id
    with pytest.raises(NotFoundException):
        attachment_service.get_attachment(db, 1, row.id, ben.id)


def test_conversation_titles_are_limited():
    from pydantic import ValidationError
    from app.modules.assistant.schemas import ConversationCreate, ConversationRename
    with pytest.raises(ValidationError):
        ConversationCreate(title="x" * 201)
    assert ConversationCreate(title="a\x00b").title == "ab" and ConversationRename(title="a\x00b").title == "ab"
    assert ConversationCreate().title is None


def test_every_reply_carries_the_browser_protections():
    from fastapi.testclient import TestClient
    from app.main import app
    reply = TestClient(app).get("/api/v1/assistant/conversations")
    assert reply.status_code in (401, 403, 404)
    assert reply.headers["x-content-type-options"] == "nosniff" and reply.headers["x-frame-options"] == "SAMEORIGIN"
    assert "strict-transport-security" in reply.headers


def test_the_daily_notification_is_really_registered():
    """It may visit every organization only if the privacy allowlist names it: without that the job never ran."""
    from app.modules.assistant.adapters.zoiko_hr import daily_brief
    jobs = {}
    daily_brief.register(SimpleNamespace(add_job=lambda f, *a, **k: jobs.setdefault(k["id"], f)))
    assert "copilot_daily_work_brief" in jobs
