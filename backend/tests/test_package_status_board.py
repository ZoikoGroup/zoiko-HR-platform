"""Onboarding › Checklists: the state of the 10 package documents for every new hire of an organisation, in one request."""
from datetime import date

from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.database import Base


def _db():
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine, expire_on_commit=False)()


def test_the_board_lists_every_active_hire_with_all_ten_documents_in_a_few_queries():
    from app.modules.hr import onboarding_package as P
    from app.modules.hr import onboarding_package_content as C
    from app.modules.hr.models import OnboardingDocument, OnboardingNewHire, Organization, OrganizationStatus

    db = _db()
    db.add_all([Organization(id=1, name="Acme", status=OrganizationStatus.ACTIVE), Organization(id=2, name="B", status=OrganizationStatus.ACTIVE)])
    db.commit()
    hires = [OnboardingNewHire(organization_id=1, candidate_name=f"Hire {i}", email=f"h{i}@mail.com", position="Designer",
                               status=status, joining_date=date(2026, 12, i + 1))
             for i, status in enumerate(["in_progress", "pre_joining", "completed", "cancelled"])]
    other = OnboardingNewHire(organization_id=2, candidate_name="Elsewhere", email="e@mail.com", position="Designer", status="in_progress")
    db.add_all([*hires, other])
    db.commit()
    first = C.CATEGORIES[0]
    # an approved document that was issued through the package counts as completed
    db.add(OnboardingDocument(onboarding_new_hire_id=hires[0].id, organization_id=1, category=first, title="x",
                              file_path="x", status="approved"))
    hires[0].profile_details = {"_package_files": {first: "k"}}
    db.commit()

    statements = []
    event.listen(db.get_bind(), "before_cursor_execute", lambda *a: statements.append(a[2]))
    board = P.status_board(db, 1)
    assert len(statements) <= 4                                              # hires, documents (+ signing records): not per hire
    assert [h["candidate_name"] for h in board["hires"]] == ["Hire 0", "Hire 1"]       # still onboarding, this organisation only
    assert len(board["documents"]) == 10
    row = board["hires"][0]
    assert row["documents"][first]["state"] == "completed" and row["done"] == 1
    assert sum(row["counts"].values()) == 10 and row["counts"]["not_sent"] == 9
    assert board["totals"]["not_sent"] == 19

    with_finished = P.status_board(db, 1, include_finished=True)
    assert [h["candidate_name"] for h in with_finished["hires"]] == ["Hire 0", "Hire 1", "Hire 2"]   # cancelled never shows


def test_every_file_waiting_for_review_is_counted_whatever_kind_it_is():
    """HR Admin BUG-29: the board said 0 while the Documents page had uploads to review."""
    from app.modules.hr import onboarding_package as P
    from app.modules.hr.models import OnboardingDocument, OnboardingNewHire, Organization, OrganizationStatus

    db = _db()
    db.add_all([Organization(id=i, name=f"O{i}", status=OrganizationStatus.ACTIVE) for i in (1, 2)])
    db.commit()
    hires = [OnboardingNewHire(organization_id=1, candidate_name=n, email=f"{n}@mail.com", position="Designer", status=s)
             for n, s in (("active", "in_progress"), ("finished", "completed"), ("quiet", "completed"))]
    db.add_all(hires)
    db.commit()

    def doc(hire, org=1, **kw):
        db.add(OnboardingDocument(onboarding_new_hire_id=hire.id, organization_id=org, title="x", file_path="x",
                                  **{"category": "id_proof", "status": "pending", **kw}))
    doc(hires[0])
    doc(hires[0], category="bank_details")
    doc(hires[0], category="other", status="approved")
    doc(hires[1])
    doc(hires[0], org=2)
    db.commit()
    board = P.status_board(db, 1)
    assert {h["candidate_name"]: h["to_review"] for h in board["hires"]} == {"active": 2, "finished": 1}
    assert board["totals"]["to_review"] == 3
