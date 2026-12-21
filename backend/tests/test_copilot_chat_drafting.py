"""
tests/test_copilot_chat_drafting.py
------------------------------------
D9 from the Copilot chat: "Prepare a welcome letter for Ada" starts a draft through the SAME drafting service as the AI
Drafts page (HR only, organization opt-in, Category B/C refused before any model call, verified facts, jurisdiction), and the
answer only links to AI Drafts. The chat never shows the draft text and never approves, issues, sends or signs. The model is
a stub; no network.
"""
import datetime as dt

import pytest

from app.modules.assistant import analytics_service, conversation_service, draft_intents, orchestration_service as orch
from app.modules.assistant.models import ChatConversation, ChatDraft, ChatOperationalControl, ChatResponse, ControlType
from app.modules.assistant.schemas import TurnResponse
from app.modules.employee.models import Employee, EmployeeStatus, EmploymentType, UserRole
from tests.test_copilot_drafting_workflow import _reply, model, world  # noqa: F401  (fixtures)

WELCOME = "We are delighted you are joining us."
CHECKLIST = "Collect your laptop from IT."


@pytest.fixture
def chat(world, model, monkeypatch):  # noqa: F811
    db, p = world
    monkeypatch.setattr(analytics_service, "budget_status", lambda db, org: {"exhausted": False})
    model.reply = lambda messages: (_reply({"checklist_items": CHECKLIST}) if "checklist_items" in str(messages)
                                    else _reply({"welcome_message": WELCOME, "first_day_notes": "Arrive at 9."}))

    def ask(who, text):
        conv = ChatConversation(organization_id=p[who].organization_id, employee_id=p[who].id, title="t")
        db.add(conv)
        db.commit()
        turn = conversation_service.create_and_process_turn(db, conv, p[who], text)
        return turn, db.query(ChatResponse).filter_by(turn_id=turn.id).one()
    return ask


@pytest.mark.parametrize("text,intent", [
    ("Prepare a welcome letter for Ada", "draft_request"),
    ("Can you draft the onboarding documents for Jane HR?", "draft_request"),
    ("write a job description for a backend engineer", "draft_request"),
    ("draft an offer letter for Ada", "draft_request"),                  # refused by the drafting service, with its reason
    ("approve the welcome letter for Ada", "document_refused"),           # approving is never a chat action
    ("send the experience letter to Ada", "document_refused"),
    ("show me Priya's offer letter", "document_refused"),
])
def test_only_requests_to_prepare_a_registered_type_reach_drafting(text, intent):
    assert orch.classify_intent(text) == intent


def test_a_how_to_question_is_not_a_drafting_request():
    assert orch.classify_intent("how do I draft a welcome letter?") != "draft_request"
    assert orch.classify_intent("summarise the leave policy") != "draft_request"


def test_hr_prepares_a_welcome_letter_from_chat_and_gets_a_link_not_the_text(chat, world, model):
    db, p = world
    turn, answer = chat("hr", "Prepare a welcome letter for Joiner, warm and brief")
    d = db.query(ChatDraft).one()
    assert turn.intent == "draft_request"
    assert (d.type_id, d.state, d.requester_id, d.subject_employee_id) == ("welcome_letter", "draft", p["hr"].id, p["joiner"].id)
    assert answer.answer_text.startswith("I've prepared the draft.") and "NOT APPROVED FOR ISSUE" in answer.answer_text
    assert WELCOME not in answer.answer_text, "the draft is reviewed in AI Drafts, never shown in the chat"
    assert answer.next_actions == [{"type": "open_draft", "label": "Open in AI Drafts",
                                    "route": f"/zoiko-hr/documents/ai-drafts?draft={d.id}"}]
    out = TurnResponse(**conversation_service.serialize_turn(db, turn))
    assert out.next_actions[0].route.endswith(f"?draft={d.id}") and out.read_aloud_allowed is False
    assert len(model.calls) == 1


def test_onboarding_documents_prepares_the_welcome_letter_and_the_checklist(chat, world):
    db, p = world
    _, answer = chat("hr", "Prepare the onboarding documents for Joiner User")
    assert sorted(d.type_id for d in db.query(ChatDraft).all()) == ["onboarding_checklist", "welcome_letter"]
    assert len(answer.next_actions) == 2 and "Onboarding checklist" in answer.answer_text


def test_an_employee_cannot_draft_from_chat_and_no_name_is_looked_up(chat, world, model):
    db, p = world
    turn, answer = chat("employee", "Prepare a welcome letter for Joiner")
    assert answer.answer_type.value == "restricted" and "not available to you" in answer.answer_text
    assert "Joiner" not in answer.answer_text
    assert db.query(ChatDraft).count() == 0 and model.calls == []


def test_drafting_off_for_the_organization_is_refused_from_chat_too(chat, world, model):
    db, p = world
    db.query(ChatOperationalControl).filter_by(control_type=ControlType.DRAFTING_ENABLED).delete()
    db.commit()
    _, answer = chat("hr", "Prepare a welcome letter for Joiner")
    assert answer.answer_type.value == "restricted" and db.query(ChatDraft).count() == 0 and model.calls == []


def test_an_offer_letter_from_chat_is_refused_before_any_model_call(chat, world, model):
    db, p = world
    _, answer = chat("hr", "Draft an offer letter for Joiner")
    assert answer.answer_type.value == "restricted" and "offers, contracts" in answer.answer_text
    assert db.query(ChatDraft).count() == 0 and model.calls == []


def test_pay_inside_a_category_a_request_is_refused(chat, world, model):
    db, p = world
    _, answer = chat("hr", "Prepare a welcome letter for Joiner and mention the salary")
    assert answer.answer_type.value == "restricted" and db.query(ChatDraft).count() == 0 and model.calls == []


def test_missing_record_details_are_named(chat, world, model):
    db, p = world
    _, answer = chat("hr", "Prepare an experience letter for Joiner")           # still employed: no last working day
    assert "Missing: last working day" in answer.answer_text and answer.next_actions == []
    assert db.query(ChatDraft).count() == 0 and model.calls == []


def test_unknown_and_ambiguous_names_ask_again(chat, world, model):
    db, p = world
    _, answer = chat("hr", "Prepare a welcome letter for Zebedee")
    assert "couldn't find an employee called \"Zebedee\"" in answer.answer_text
    db.add(Employee(email="j2@org1.example.com", hashed_password="x", employee_code="C-1-J2", role=UserRole.EMPLOYEE,
                    first_name="Joiner", last_name="Second", job_title="Analyst", date_of_joining=dt.date(2026, 1, 5), employment_type=EmploymentType.FULL_TIME,
                    status=EmployeeStatus.ACTIVE, organization_id=1))
    db.commit()
    _, answer = chat("hr", "Prepare a welcome letter for Joiner")
    assert "More than one employee matches" in answer.answer_text and "C-1-J2" in answer.answer_text
    _, answer = chat("hr", "Prepare a welcome letter for C-1-J2")                 # the employee ID settles who it is...
    assert "work country is not set" in answer.answer_text                          # ...and they have no country on record
    assert db.query(ChatDraft).count() == 0 and model.calls == []


def test_another_organizations_employee_is_never_found(chat, world, model):
    db, p = world
    _, answer = chat("hr", "Prepare a welcome letter for Ohr")                     # Ohr works for organization 2
    assert "couldn't find" in answer.answer_text and db.query(ChatDraft).count() == 0


def test_the_same_turn_never_creates_a_second_draft(world, model):  # noqa: F811
    db, p = world
    model.reply = _reply({"welcome_message": WELCOME, "first_day_notes": "Arrive at 9."})
    first = draft_intents.prepare(db, p["hr"], 99, "Prepare a welcome letter for Joiner")
    again = draft_intents.prepare(db, p["hr"], 99, "Prepare a welcome letter for Joiner")
    assert first.draft_ids == again.draft_ids and db.query(ChatDraft).count() == 1


def test_asking_again_points_to_the_open_draft_instead_of_making_a_second(chat, world, model):
    db, p = world
    chat("hr", "Prepare a welcome letter for Joiner")
    first = db.query(ChatDraft).one()
    first.state = "in_review"                                                       # submitted, waiting for a reviewer
    db.commit()
    _, answer = chat("hr", "prepare a welcome letter for Joiner")
    assert db.query(ChatDraft).count() == 1 and len(model.calls) == 1               # no second draft, no second model call
    assert "already" in answer.answer_text and "waiting for review" in answer.answer_text
    assert answer.next_actions == [{"type": "open_draft", "label": "Open in AI Drafts",
                                    "route": f"/zoiko-hr/documents/ai-drafts?draft={first.id}"}]


@pytest.mark.parametrize("state", ["rejected", "canceled", "failed", "expired"])
def test_a_closed_draft_does_not_stop_a_new_one(chat, world, model, state):
    db, p = world
    chat("hr", "Prepare a welcome letter for Joiner")
    db.query(ChatDraft).one().state = state
    db.commit()
    _, answer = chat("hr", "Prepare a welcome letter for Joiner")
    assert db.query(ChatDraft).count() == 2 and answer.answer_text.startswith("I've prepared the draft.")


def test_the_api_refuses_a_second_open_draft_and_names_the_first(world, model):  # noqa: F811
    from app.modules.assistant.drafting import service
    db, p = world
    model.reply = _reply({"welcome_message": WELCOME, "first_day_notes": "Arrive at 9."})
    first = service.create(db, p["hr"], type_id="welcome_letter", subject_employee_id=p["joiner"].id)
    with pytest.raises(service.DraftError) as e:
        service.create(db, p["hr"], type_id="welcome_letter", subject_employee_id=p["joiner"].id)
    assert (e.value.status, e.value.code, e.value.draft.id) == (409, "DRAFT_EXISTS", first.id)
