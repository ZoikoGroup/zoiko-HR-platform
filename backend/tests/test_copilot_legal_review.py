"""D9 / IMP-07 / D-10: the optional Legal review step. For the draft types an organization admin chooses, a draft is
approved only after two approvals of the same revision by two different people, at least one of them a named Legal
reviewer. Neither may be the requester or the last editor; a rejection ends it; an edit supersedes every approval; the
handoff re-checks it; types without Legal review keep the single independent approval.
"""
import pytest
from fastapi import HTTPException

from app.modules.assistant.drafting import legal_review, service
from app.modules.assistant.drafting.service import DraftError
from app.modules.assistant.models import ChatOutboxEvent
from app.modules.employee.models import UserRole
from tests.test_copilot_drafting_workflow import _letter, _to_review, handoff, model, world  # noqa: F401  (fixtures)


def _configure(db, p, types=("experience_letter",), legal=("legal",)):
    if "legal" not in p:
        from app.modules.employee.models import Employee, EmployeeStatus, EmploymentType
        import datetime as dt
        e = Employee(email="legal@org1.example.com", hashed_password="x", employee_code="C-1-legal", role=UserRole.HR_ADMIN,
                     first_name="Lena", last_name="Legal", job_title="Counsel", employment_type=EmploymentType.FULL_TIME,
                     status=EmployeeStatus.ACTIVE, date_of_joining=dt.date(2021, 1, 1), organization_id=1)
        db.add(e)
        db.commit()
        p["legal"] = e
    return legal_review.save_settings(db, p["admin"], types=list(types), reviewer_ids_in=[p[k].id for k in legal])


def _approve(db, who, d):
    rev = service.current_revision(db, d)
    return service.decide(db, who, d.id, service.etag(d), decision="approved", revision_id=rev.id,
                          content_hash=rev.content_hash)


def test_without_legal_review_one_independent_approval_is_enough(world, model):
    db, p = world
    d = _approve(db, p["hr2"], _to_review(db, p, _letter(db, p)))
    assert d.state == "approved_for_handoff"
    assert service.serialize(db, p["hr2"], d)["review"] == {
        "required": False, "complete": True, "needs": None, "approvals": [{"reviewer_id": p["hr2"].id, "stage": "review"}]}


def test_legal_review_needs_a_second_approval_from_a_legal_reviewer(world, model, handoff):
    db, p = world
    _configure(db, p)
    d = _to_review(db, p, _letter(db, p))
    d = _approve(db, p["hr2"], d)                                  # HR review first
    assert d.state == "in_review"
    view = service.serialize(db, p["admin"], d)
    assert view["review"]["needs"] == "legal" and view["can_review"] is False     # admin is not a Legal reviewer
    with pytest.raises(DraftError) as e:
        _approve(db, p["admin"], d)
    assert e.value.code == "LEGAL_REVIEW_REQUIRED" and e.value.status == 403
    with pytest.raises(DraftError) as e:                           # the same person cannot approve twice
        _approve(db, p["hr2"], d)
    assert e.value.code in ("ALREADY_APPROVED", "LEGAL_REVIEW_REQUIRED")
    assert service.serialize(db, p["legal"], d)["can_review"] is True
    d = _approve(db, p["legal"], d)
    assert d.state == "approved_for_handoff"
    assert [a["stage"] for a in service.serialize(db, p["legal"], d)["review"]["approvals"]] == ["review", "legal"]
    d = service.handoff(db, p["admin"], d.id, service.etag(d))
    assert d.handoff_reference["document_id"] == 77
    stages = [e.attributes.get("review_stage") for e in db.query(ChatOutboxEvent)
              .filter(ChatOutboxEvent.event_type == "DraftDecisionRecorded").order_by(ChatOutboxEvent.id)]
    assert stages == ["review", "legal"]


def test_a_legal_reviewer_may_go_first_then_any_other_reviewer_completes_it(world, model):
    db, p = world
    _configure(db, p)
    d = _approve(db, p["legal"], _to_review(db, p, _letter(db, p)))
    assert d.state == "in_review" and service.serialize(db, p["admin"], d)["review"]["needs"] == "second"
    d = _approve(db, p["admin"], d)
    assert d.state == "approved_for_handoff"


def test_the_requester_cannot_be_the_legal_reviewer_of_their_own_draft(world, model):
    db, p = world
    _configure(db, p, legal=("hr",))                               # the requester is also named a Legal reviewer
    d = _approve(db, p["hr2"], _to_review(db, p, _letter(db, p)))
    with pytest.raises(DraftError) as e:
        _approve(db, p["hr"], d)
    assert e.value.code == "SEPARATION_OF_DUTIES"
    assert d.state == "in_review"                                  # still needs a Legal reviewer who did not ask


def test_with_no_legal_reviewer_named_it_cannot_complete(world, model):
    db, p = world
    legal_review.save_settings(db, p["admin"], types=["experience_letter"], reviewer_ids_in=[])
    d = _approve(db, p["hr2"], _to_review(db, p, _letter(db, p)))
    with pytest.raises(DraftError) as e:
        _approve(db, p["admin"], d)
    assert e.value.code == "LEGAL_REVIEW_REQUIRED" and d.state == "in_review"


def test_a_rejection_at_either_stage_ends_it_and_an_edit_supersedes_both_approvals(world, model):
    db, p = world
    _configure(db, p)
    d = _approve(db, p["hr2"], _to_review(db, p, _letter(db, p)))
    d = service.edit(db, p["admin"], d.id, service.etag(d), slots={"closing_note": "Issued at the employee's request."})
    assert d.state == "draft" and legal_review.status(db, d)["approvals"] == []
    d = service.submit(db, p["hr"], d.id, service.etag(d))
    rev = service.current_revision(db, d)
    d = service.decide(db, p["legal"], d.id, service.etag(d), decision="rejected", revision_id=rev.id,
                       content_hash=rev.content_hash, reason_code=sorted(service.REJECT_REASONS)[0])
    assert d.state == "rejected"


def test_the_handoff_rechecks_legal_review_added_after_approval(world, model, handoff):
    db, p = world
    d = _approve(db, p["hr2"], _to_review(db, p, _letter(db, p)))
    assert d.state == "approved_for_handoff"
    _configure(db, p)                                              # the admin adds Legal review afterwards
    with pytest.raises(DraftError) as e:
        service.handoff(db, p["admin"], d.id, service.etag(d))
    assert e.value.code == "LEGAL_REVIEW_REQUIRED" and handoff == []


def test_settings_are_organization_admin_only_and_validated(world):
    db, p = world
    with pytest.raises(HTTPException) as e:
        legal_review.save_settings(db, p["hr"], types=["experience_letter"], reviewer_ids_in=[])
    assert e.value.status_code == 403
    with pytest.raises(HTTPException) as e:
        legal_review.save_settings(db, p["admin"], types=["offer_letter"], reviewer_ids_in=[])          # Category B
    assert e.value.status_code == 422
    with pytest.raises(HTTPException) as e:
        legal_review.save_settings(db, p["admin"], types=["not_a_type"], reviewer_ids_in=[])
    assert e.value.status_code == 422
    for who in ("employee", "other_hr"):                           # not HR/admin, or another organization
        with pytest.raises(HTTPException) as e:
            legal_review.save_settings(db, p["admin"], types=[], reviewer_ids_in=[p[who].id])
        assert e.value.status_code == 422
    view = legal_review.save_settings(db, p["admin"], types=["welcome_letter", "experience_letter"],
                                      reviewer_ids_in=[p["hr2"].id])
    assert view["types"] == ["experience_letter", "welcome_letter"]
    assert view["reviewers"] == [{"id": p["hr2"].id, "name": "Hrtwo User"}]
    assert all(t["type_id"] != "offer_letter" for t in view["available_types"])


def test_a_reviewer_who_lost_the_hr_role_no_longer_counts(world, model):
    db, p = world
    _configure(db, p)
    p["legal"].role = UserRole.EMPLOYEE
    db.commit()
    assert p["legal"].id not in legal_review.reviewer_ids(db, 1)
