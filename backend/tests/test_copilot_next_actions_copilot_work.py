"""M7.3 (docs/privacy/m7_offboarding_reports_plan.md, Part C): "What needs to be done next?" also lists what the Copilot
itself created and nobody finished — AI drafts waiting for review or approved but not handed off, documents the agent
prepared and nobody issued, the asker's own agent plans shown but not confirmed or with steps that did not complete.
Read only, with the rights of the screens that hold them: HR admins and organization admins, drafting / the agent on
for the organization, plans only the requester's own, never another organization's, never a draft's text."""
import datetime as dt

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import app.main  # noqa: F401  (every model registered)
from app.config import settings
from app.database import Base
from app.modules.assistant.adapters.zoiko_hr import work_items as wi
from app.modules.assistant.copilot_core import next_actions as na
from app.modules.assistant.models import (ChatAgentPlan, ChatAgentStep, ChatDraft, ChatOperationalControl, ControlType)
from app.modules.doc_templates import state as doc_state
from app.modules.doc_templates.models import GeneratedDocument
from app.modules.employee.models import Employee, EmployeeStatus, EmploymentType, UserRole
from app.modules.hr.models import OnboardingNewHire, Organization, OrganizationStatus

# expiry is set when each test builds its data, never at collection: a long test run must not expire the drafts first


def _person(org, key, role):
    return Employee(email=f"{key}@org{org}.example.com", hashed_password="x", employee_code=f"C-{org}-{key}", role=role,
                    first_name=key.title(), last_name="User", job_title="Staff", employment_type=EmploymentType.FULL_TIME,
                    status=EmployeeStatus.ACTIVE, date_of_joining=dt.date(2024, 1, 5), organization_id=org)


@pytest.fixture
def world(monkeypatch):
    monkeypatch.setattr(settings, "COPILOT_DRAFTING_RELEASED", True)
    monkeypatch.setattr(settings, "COPILOT_AGENT_RELEASED", True)
    eng = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(eng)
    db = sessionmaker(bind=eng, expire_on_commit=False)()
    for oid in (1, 2):
        db.add(Organization(id=oid, name=f"Org{oid}", organization_name=f"Org{oid} Ltd", status=OrganizationStatus.ACTIVE))
        for ct in (ControlType.DRAFTING_ENABLED, ControlType.AGENT_ENABLED):
            db.add(ChatOperationalControl(organization_id=oid, control_type=ct, is_enabled=True))
    db.commit()
    p = {"hana": _person(1, "hana", UserRole.HR_ADMIN), "adam": _person(1, "adam", UserRole.ADMIN),
         "mona": _person(1, "mona", UserRole.MANAGER), "eve": _person(1, "eve", UserRole.EMPLOYEE),
         "otto": _person(2, "otto", UserRole.HR_ADMIN)}
    db.add_all(p.values())
    db.commit()

    def draft(who, state, subject=None, expires=60, handoff=None, type_id="experience_letter"):
        db.add(ChatDraft(organization_id=who.organization_id, type_id=type_id, type_version="1", category="B", state=state,
                         requester_id=who.id, subject_employee_id=subject.id if subject else None, locale="en", row_version=1,
                         purpose_enc="secret purpose text", handoff_reference=handoff,
                         expires_at=dt.datetime.utcnow() + dt.timedelta(minutes=expires)))

    draft(p["adam"], "in_review", subject=p["eve"])                                  # waiting for review
    draft(p["hana"], "approved_for_handoff", subject=p["eve"], type_id="welcome_letter")   # approved, not handed off
    draft(p["hana"], "approved_for_handoff", handoff={"document_id": 9})            # handed off: finished
    draft(p["hana"], "in_review", expires=-5)                                       # expired: nothing to do
    draft(p["hana"], "draft")                                                       # still being written: not listed
    draft(p["hana"], "rejected")
    draft(p["otto"], "in_review")                                                   # another organization

    def doc(n, status, org=1, source="copilot-agent:plan-1-letter", subject=p["eve"]):
        g = GeneratedDocument(document_number=f"DOC-{n}", organization_id=org, canonical_id="HR-ONB-007", family_id="ONB",
                              title="Welcome letter", kind="letter", legal_risk="L", sensitivity="S2", output_mode="pdf",
                              execution_mode="NONE", audience="EMPLOYEE", approval_policy="A0", subject_type="employee",
                              subject_id=subject.id, source_ref=source, requested_by=p["hana"].id)
        doc_state._set(g, status)
        db.add(g)

    doc(1, "RENDERED_DRAFT")                                                        # prepared by the agent, not issued
    doc(2, "ISSUED")                                                                # issued: finished
    doc(3, "RENDERED_DRAFT", source="hr-screen")                                    # made by a person, not the Copilot
    doc(4, "RENDERED_DRAFT", org=2, subject=p["otto"])                              # another organization

    jane = OnboardingNewHire(organization_id=1, candidate_name="Jane Hire", email="jane@x.example.com", position="Analyst",
                             status="in_progress")
    db.add(jane)
    db.commit()

    def plan(who, state, expires=60, steps=()):
        pl = ChatAgentPlan(organization_id=who.organization_id, goal_id="prepare_onboarding", goal_version="1",
                           subject_type="new_hire", subject_id=jane.id, requester_id=who.id, state=state, snapshot_hash="s",
                           fingerprint="f", row_version=1, expires_at=dt.datetime.utcnow() + dt.timedelta(minutes=expires))
        db.add(pl)
        db.commit()
        for seq, (step_id, step_state, selected) in enumerate(steps):
            db.add(ChatAgentStep(organization_id=pl.organization_id, plan_id=pl.id, seq=seq, step_id=step_id, kind="internal",
                                 state=step_state, selected=selected, failure_message="The engine said no"))
        db.commit()
        return pl

    plan(p["hana"], "proposed")                                                     # shown, not confirmed
    plan(p["hana"], "proposed", expires=-1)                                         # expired: gone
    plan(p["hana"], "partial", steps=(("create_checklist", "done", True), ("prepare_welcome_letter", "failed", True),
                                      ("send_portal_invite", "not_run", False)))   # one selected step failed
    plan(p["hana"], "completed", steps=(("create_checklist", "done", True),))
    plan(p["adam"], "proposed")                                                     # Adam's plan: not Hana's work
    yield db, p
    db.close()
    eng.dispose()


def texts(section):
    return [i.text for i in section.items] if section else []


def test_hr_sees_the_copilot_work_nobody_finished(world):
    db, p = world
    s = wi.copilot_work(db, p["hana"])
    t = "\n".join(texts(s))
    assert s.key == "copilot" and s.title == "Copilot work: 5 things not finished" and s.total == 5
    assert "AI draft **Experience / service letter** for **Eve User** waiting for review" in t
    assert "AI draft **Joining / welcome letter** for **Eve User** approved, not handed off to Documents yet" in t
    assert "**Welcome letter** for **Eve User** prepared by the Copilot, not issued yet" in t
    assert "Plan **Prepare the onboarding** for **Jane Hire** shown, not confirmed yet" in t
    assert "Plan **Prepare the onboarding** for **Jane Hire**: 1 step did not complete (Prepare the welcome letter)" in t
    assert s.screen == "Zoiko HR → Documents → AI Drafts"


def test_nothing_finished_handed_off_expired_or_from_another_organization(world):
    db, p = world
    t = "\n".join(texts(wi.copilot_work(db, p["hana"])))
    assert t.count("waiting for review") == 1                    # the expired and the other organization's are not listed
    assert t.count("approved, not handed off") == 1              # the handed-off one is finished
    assert t.count("prepared by the Copilot") == 1               # issued, person-made and other-org documents are not
    assert "Otto" not in t and "secret purpose" not in t and "engine said no" not in t


def test_plans_are_only_the_askers_own(world):
    db, p = world
    t = "\n".join(texts(wi.copilot_work(db, p["adam"])))
    assert t.count("shown, not confirmed") == 1                  # Adam's own plan, not Hana's
    assert "did not complete" not in t
    assert "waiting for review (yours: another HR person reviews it)" in t


@pytest.mark.parametrize("who", ["mona", "eve"])
def test_managers_and_employees_get_no_copilot_work(world, who):
    db, p = world
    assert wi.copilot_work(db, p[who]) is None


def test_drafting_off_hides_the_drafts_and_agent_off_hides_the_plans(world, monkeypatch):
    db, p = world
    monkeypatch.setattr(settings, "COPILOT_DRAFTING_RELEASED", False)
    t = "\n".join(texts(wi.copilot_work(db, p["hana"])))
    assert "AI draft" not in t and "Plan **" in t
    monkeypatch.setattr(settings, "COPILOT_AGENT_RELEASED", False)
    t = "\n".join(texts(wi.copilot_work(db, p["hana"])))
    assert "Plan **" not in t and "prepared by the Copilot" in t     # the letters stay: they are in Generated documents


def test_it_is_part_of_what_needs_to_be_done_next(world):
    db, p = world
    answer = na.render(wi.collect(db, p["hana"]))
    assert "**Copilot work: 5 things not finished** — Zoiko HR → Documents → AI Drafts" in answer
    assert "(overdue)" not in answer.split("Copilot work", 1)[1].split("\n\n", 1)[0]


def test_nothing_unfinished_is_said_as_checked():
    eng = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(eng)
    db = sessionmaker(bind=eng, expire_on_commit=False)()
    db.add(Organization(id=1, name="O", organization_name="O Ltd", status=OrganizationStatus.ACTIVE))
    hr = _person(1, "solo", UserRole.HR_ADMIN)
    db.add(hr)
    db.commit()
    s = wi.copilot_work(db, hr)
    assert s.title == "Copilot work: nothing unfinished" and s.items == []
    assert "Copilot work" in na.render([s])


def test_the_drafts_page_puts_copilot_work_first(world):
    db, p = world
    assert wi.collect(db, p["hana"], page_route="/zoiko-hr/documents/ai-drafts")[0].key == "copilot"
