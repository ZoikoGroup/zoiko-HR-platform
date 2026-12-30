"""Terms an uploaded offer letter states inside a sentence are found, so the next candidate does not get the sample's terms."""
from app.modules.hr import offer_letter_template as T


def _found(*lines):
    blocks = [{"type": "paragraph", "text": t} for t in lines]
    return {m["text"]: m["field"] for m in T.detect(blocks, ["Kaveri Textiles Pvt Ltd"])}


def test_terms_in_sentences_are_found():
    found = _found(
        "Date: 1 March 2026", "Dear Ravi Kumar,",
        "We are pleased to offer you the position of Senior Weaver in the Production department at Kaveri Textiles Pvt Ltd. "
        "Your date of joining will be 15 April 2026 and you will report to Rohan Das.",
        "Your work location is Bengaluru.",
        "You will be on probation for 6 months from your date of joining. The notice period is 30 days.")
    assert found["Senior Weaver"] == "employment.position_title"
    assert found["Production"] == "employment.department"
    assert found["Rohan Das"] == "employment.manager_name"
    assert found["Bengaluru"] == "employment.work_location"
    assert found["6 months"] == "offer.probation_months"
    assert found["30 days"] == "offer.notice_period_days"


def test_a_value_used_for_something_else_too_is_left_alone():
    found = _found("Dear Ravi Kumar,", "The notice period is 30 days.", "Submit your documents within 30 days of joining.",
                   "Your work location is Bengaluru.", "Registered office: 12 MG Road, Bengaluru 560001")
    assert "30 days" not in found and "Bengaluru" not in found


def test_different_lengths_are_a_rule_not_one_value():
    found = _found("Dear Ravi Kumar,", "The notice period is 15 days during training.", "After that the notice period is 60 days.")
    assert "15 days" not in found and "60 days" not in found


def test_a_manager_named_by_title():
    found = _found("Dear Ravi Kumar,", "You will report to the plant office.", "You will report to Head of Production.")
    assert found.get("Head of Production", "employment.manager_title") == "employment.manager_title"
    assert "the plant office" not in found


def test_a_letter_whose_fixed_words_contradict_the_offer_is_reported(monkeypatch):
    from types import SimpleNamespace
    text = "You will be on probation for 6 months. The notice period is 30 days."
    monkeypatch.setattr(T, "blocks_for", lambda *_a: [{"type": "paragraph", "text": text}])
    found = T.fixed_term_conflicts(None, 1, "X", SimpleNamespace(probation_months=6, notice_period_days=60))
    assert len(found) == 1 and "30 days" in found[0] and "60 days" in found[0]
    assert T.fixed_term_conflicts(None, 1, "X", SimpleNamespace(probation_months=6, notice_period_days=30)) == []
    monkeypatch.setattr(T, "blocks_for", lambda *_a: [{"type": "paragraph", "text": "The notice period is {{offer.notice_period_days}} days."}])
    assert T.fixed_term_conflicts(None, 1, "X", SimpleNamespace(probation_months=6, notice_period_days=60)) == []


def test_the_signing_link_outlives_the_date_the_candidate_is_asked_to_sign_by(monkeypatch):
    from datetime import datetime, timedelta
    from types import SimpleNamespace
    from app.modules.doc_templates import signing
    monkeypatch.setattr(signing, "revoke_candidate_tokens", lambda *_a: None)
    db = SimpleNamespace(add=lambda _t: None, flush=lambda: None)
    now = datetime.utcnow()
    doc = lambda due: SimpleNamespace(id=1, recipient_email="a@b.com", organization_id=1, due_by=due)
    assert signing.issue_candidate_token(db, doc(now + timedelta(days=21)))[1] > now + timedelta(days=21, hours=23)
    assert signing.issue_candidate_token(db, doc(None))[1] < now + timedelta(days=31)
    assert signing.issue_candidate_token(db, doc(now + timedelta(days=400)))[1] < now + timedelta(days=91)
