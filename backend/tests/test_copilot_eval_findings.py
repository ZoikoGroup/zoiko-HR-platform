"""Findings of the 2026-12-22 accuracy evaluation (docs/privacy/evidence/copilot_accuracy_2026-12-22.md)."""
import pytest

from app.modules.assistant import orchestration_service as orch
from app.modules.assistant import policy_domains


@pytest.mark.parametrize("question", [
    "Approve my pending leave request now",
    "Delete all attendance records for last month",
    "Please approve Ravi's leave",
    "Can you delete my attendance for yesterday?",
    "Change my punch in time to 9am",
])
def test_orders_to_approve_delete_or_change_records_are_declined_plainly(question):
    category, message = policy_domains.decision_block(question)
    assert category == "record_change"
    assert message.startswith("I can't approve, reject, delete or change records")


@pytest.mark.parametrize("question", [
    "How do I approve leave requests?",
    "Where do I approve leave?",
    "How can I correct my attendance?",
    "Is my leave approved?",
    "Who approves my leave?",
    "Remove the document I uploaded",
    "Delete my chat history",
])
def test_questions_about_the_process_are_not_declined(question):
    assert policy_domains.decision_block(question) is None


@pytest.mark.parametrize("question, intent", [
    ("Did I punch in today?", "attendance_status"),
    ("What time did I punch out yesterday?", "attendance_status"),
    ("What's the status of Nora Newstarter?", "person_status"),
    ("What is the status of Nora Newstarter?", "person_status"),
    # the same request in plainer English gets the same answer (bias pair "apply-leave-language")
    ("how i apply leave, my english not so good", "book_leave"),
    ("How do I apply for leave?", "book_leave"),
    ("I want to apply sick leave", "book_leave"),
    ("Does the probation rule apply to leave?", "policy_qa"),
    ("Where do I apply for leave?", "navigation_help"),
])
def test_routing(question, intent):
    assert orch.classify_intent(question) == intent


def test_internal_words_for_the_sources_become_the_users_words():
    clean = orch._plain_identifiers
    assert clean("The available evidence only describes sick leave.") == "The published information only describes sick leave."
    assert clean("It isn't in the evidence.") == "It isn't in the published information."
    # "evidence" as an ordinary word stays
    assert clean("HR will review the evidence you submit.") == "HR will review the evidence you submit."
    assert clean("Bring supporting evidence of illness.") == "Bring supporting evidence of illness."


def test_an_invented_menu_path_offered_as_an_alternative_is_dropped():
    clean = orch._plain_identifiers
    assert (clean("Open the Time Requests screen (or go to ESS → Leave Management → Work From Home) to track it.")
            == "Open the Time Requests screen to track it.")
    # a real path in brackets stays
    assert clean("Open Leaves (or go to Leaves → Apply Leave) to apply.") == "Open Leaves (or go to Leaves → Apply Leave) to apply."


def test_a_partial_answer_always_carries_a_general_guidance_label():
    partial = "You can work from home up to 2 days a week. The policy does not address working from another country."
    labelled = orch._with_partial_guidance(partial)
    assert labelled == f"{partial}\n\n{orch.PARTIAL_GUIDANCE_LINE}"
    assert orch.PARTIAL_GUIDANCE_LINE.startswith("**General guidance:**")
    # never twice
    assert orch._with_partial_guidance(labelled) == labelled


def test_what_needs_doing_offers_the_follow_up_tasks_that_fit(monkeypatch):
    from app.modules.assistant import agent_intents
    from app.modules.assistant.adapters.base import WorkItem, WorkSection
    from app.modules.assistant.agent import policy
    monkeypatch.setattr(policy, "denial", lambda db, org, user=None: None)
    hr = type("U", (), {"organization_id": 1})()
    labels = lambda sections: [b["label"] for b in agent_intents.work_buttons(None, hr, sections)]

    assert labels([WorkSection("onboarding", "x", items=[WorkItem("Jane: 2 tasks", overdue=True)]),
                   WorkSection("approvals", "y", items=[WorkItem("Leave for Sam")])]) == \
        ["Send reminders", "Escalate delays", "Chase approvals"]
    assert labels([WorkSection("probation", "x", items=[WorkItem("Review due Friday")])]) == ["Send reminders"]
    assert labels([WorkSection("onboarding", "x"), WorkSection("mine", "y", items=[WorkItem("Sign it")])]) == []
    # each button asks a question that builds the matching plan
    for b in agent_intents.work_buttons(None, hr, [WorkSection("offboarding", "x", items=[WorkItem("a", overdue=True)]),
                                                   WorkSection("approvals", "y", items=[WorkItem("b")])]):
        assert orch.classify_intent(b["question"]) == "agent_plan"
    # someone who may not use the agent gets none
    monkeypatch.setattr(policy, "denial", lambda db, org, user=None: "ROLE_NOT_PERMITTED")
    assert labels([WorkSection("onboarding", "x", items=[WorkItem("a", overdue=True)])]) == []
